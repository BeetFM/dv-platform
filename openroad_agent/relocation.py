from pathlib import Path

from .config import AgentError, PARAMETERS, canonical, file_hash, number


RELOCATION_STAGES = {"macro": ("floorplan",), "cell": ("placement", "cts")}
ORIENTATIONS = ("R0", "R90", "R180", "R270", "MX", "MY", "MXR90", "MYR90")
MAX_MOVES = 8


def relocation_bounds(stage):
    if stage not in ("floorplan", "placement", "cts"):
        return {}
    return {"move_limit_um": (0.1, 100.0), **({"halo_um": (0.0, 20.0)} if stage == "floorplan" else {})}


def profile_bounds(stage):
    return {**{key: bounds[:2] for key, bounds in PARAMETERS.items() if bounds[2] == stage},
            **relocation_bounds(stage)}


def validate_relocation(value, stage):
    fields = {"kind", "max_displacement_um", "halo_um", "moves"}
    if not isinstance(value, dict) or value.keys() != fields:
        raise AgentError("Relocation requires kind, max_displacement_um, halo_um and moves")
    kind = value["kind"]
    if not isinstance(kind, str) or stage not in RELOCATION_STAGES.get(kind, ()):
        raise AgentError("Macros relocate at floorplan; cells relocate at placement or CTS")
    limit = number(value["max_displacement_um"], 0.1, 100.0, "move displacement limit")
    halo = number(value["halo_um"], 0.0, 20.0, "macro halo")
    if kind == "cell" and halo != 0:
        raise AgentError("Cell relocation requires halo_um=0; placement blockages remain mandatory")
    if not isinstance(value["moves"], list) or not 1 <= len(value["moves"]) <= MAX_MOVES:
        raise AgentError(f"A relocation trial needs 1-{MAX_MOVES} explicit instance moves")
    moves, seen = [], set()
    for move in value["moves"]:
        if not isinstance(move, dict) or move.keys() != {"instance", "x_um", "y_um", "orientation"}:
            raise AgentError("Each move needs instance, x_um, y_um and orientation")
        name = move["instance"]
        try:
            encoded = name.encode() if isinstance(name, str) else b""
        except UnicodeError as error:
            raise AgentError("Instance names must be valid UTF-8") from error
        if (not isinstance(name, str) or not name.strip() or len(encoded) > 256 or
                any(ord(char) < 32 or ord(char) == 127 for char in name) or name in seen):
            raise AgentError("Relocation instances must be distinct, nonempty names without control characters")
        if not isinstance(move["orientation"], str) or move["orientation"] not in ORIENTATIONS:
            raise AgentError("Unknown placement orientation")
        x = number(move["x_um"], 0.0, 1000000.0, "move x_um")
        y = number(move["y_um"], 0.0, 1000000.0, "move y_um")
        seen.add(name)
        moves.append({"instance": name, "x_um": float(x), "y_um": float(y), "orientation": move["orientation"]})
    return {"kind": kind, "max_displacement_um": float(limit), "halo_um": float(halo),
            "moves": sorted(moves, key=lambda move: move["instance"])}


def request_text(value):
    lines = [f"relocation_v1\t{value['kind']}\t{value['max_displacement_um']:.17g}\t{value['halo_um']:.17g}"]
    for move in value["moves"]:
        lines.append("\t".join((move["instance"].encode().hex(), format(move["x_um"], ".17g"),
                                format(move["y_um"], ".17g"), move["orientation"])))
    return "\n".join(lines) + "\n"


def read_result(folder, request):
    try:
        lines = (Path(folder) / "relocation-result.tsv").read_text().splitlines()
        header = lines[0].split("\t")
        if len(header) != 4 or header[0] != "relocation_result_v1":
            raise ValueError("Missing relocation result header")
        records = []
        for line in lines[1:]:
            name, old_x, old_y, old_o, new_x, new_y, new_o = line.split("\t")
            records.append({"instance": bytes.fromhex(name).decode(),
                            "before": [float(old_x), float(old_y), old_o],
                            "after": [float(new_x), float(new_y), new_o]})
        records.sort(key=lambda row: row["instance"])
        if [row["instance"] for row in records] != [move["instance"] for move in request["moves"]]:
            raise ValueError("Relocation result changed the requested instance list")
        maximum = number(float(header[3]), 0.0, request["max_displacement_um"] + 0.000001, "realized displacement")
        changed, collateral = int(header[1]), int(header[2])
        if changed < 1 or changed > len(records) or collateral < 0:
            raise ValueError("No requested relocation was realized")
        realized = 0
        for row, move in zip(records, request["moves"]):
            for position in (row["before"], row["after"]):
                number(position[0], 0.0, 1000000.0, "measured x_um")
                number(position[1], 0.0, 1000000.0, "measured y_um")
                if position[2] not in ORIENTATIONS:
                    raise ValueError("Invalid realized orientation")
            distance = max(abs(row["after"][axis] - row["before"][axis]) for axis in (0, 1))
            if distance > request["max_displacement_um"] + 0.000001:
                raise ValueError("Realized move exceeds scope")
            realized += row["before"] != row["after"]
            if request["kind"] == "macro" and (abs(row["after"][0] - move["x_um"]) > 0.000001 or
                    abs(row["after"][1] - move["y_um"]) > 0.000001 or row["after"][2] != move["orientation"]):
                raise ValueError("Macro move did not realize its requested position")
        if realized != changed:
            raise ValueError("Relocation change count disagrees with positions")
        diff = {}
        for line in (Path(folder) / "relocation-diff.tsv").read_text().splitlines():
            name, old_x, old_y, old_o, new_x, new_y, new_o = line.split("\t")
            name = bytes.fromhex(name).decode()
            before, after = [float(old_x), float(old_y), old_o], [float(new_x), float(new_y), new_o]
            if name in diff or before == after or old_o not in ORIENTATIONS or new_o not in ORIENTATIONS:
                raise ValueError("Invalid collateral move")
            distance = max(abs(after[axis] - before[axis]) for axis in (0, 1))
            number(distance, 0.0, maximum + 0.000001, "collateral displacement")
            diff[name] = {"instance": name, "before": before, "after": after}
        if len(diff) != changed + collateral:
            raise ValueError("Collateral move count differs from the placement diff")
        for row in records:
            if row["before"] != row["after"] and row != diff.get(row["instance"]):
                raise ValueError("Requested and realized placement diffs disagree")
        return {"changed": changed, "collateral": collateral, "max_displacement_um": maximum, "moves": records}
    except (OSError, ValueError, IndexError, UnicodeError) as error:
        raise AgentError("Native relocation result is missing or invalid") from error


def verify_relocation(report):
    request = validate_relocation(report["relocation"], report["stage"])
    folder = Path(report["folder"])
    if (folder / "relocation-request.tsv").read_text() != request_text(request):
        raise AgentError("Native relocation input differs from the agreed moves")
    if report["success"] and canonical(read_result(folder, request)) != canonical(report["relocation_result"]):
        raise AgentError("Native relocation measurements differ from the stored result")


def layout_context(report):
    if not report:
        return {}
    artifact = next((item for item in report["artifacts"] if Path(item["path"]).name == "layout.tsv"), None)
    if artifact is None:
        return {}
    path = Path(artifact["path"])
    if file_hash(path) != artifact["sha256"]:
        raise AgentError("Layout catalog differs from its checkpoint")
    try:
        lines = path.read_text().splitlines()
        header = lines[0].split("\t")
        if len(header) != 7 or header[0] != "layout_v1":
            raise ValueError("Invalid layout header")
        dbu = int(header[1])
        if dbu <= 0:
            raise ValueError("Invalid layout units")
        instances = []
        for line in lines[1:]:
            kind, name, master, x, y, width, height, orient, movable, critical, halo, orientations = line.split("\t")
            instances.append({"kind": kind, "instance": bytes.fromhex(name).decode(),
                              "master": bytes.fromhex(master).decode(), "x_um": int(x) / dbu,
                              "y_um": int(y) / dbu, "width_um": int(width) / dbu, "height_um": int(height) / dbu,
                              "orientation": orient, "orientations": orientations.split(","), "movable": movable == "1",
                              "critical_path": critical == "1", "halo_um": int(halo) / dbu})
        eligible = [item for item in instances if item["movable"]]
        return {"source": report["node_id"], "core_um": [int(value) / dbu for value in header[2:6]],
                "manufacturing_grid_um": int(header[6]) / dbu,
                "instances": [item for item in eligible if item["kind"] == "macro"][:8]
                             + [item for item in eligible if item["kind"] == "cell"][:12],
                "catalog_sample": True, "coordinates": "oriented bounding-box lower-left, microns"}
    except (ValueError, IndexError, UnicodeError) as error:
        raise AgentError("Native layout catalog is malformed") from error


def relocation_context(report, stage):
    return {"kinds": [kind for kind, stages in RELOCATION_STAGES.items() if stage in stages],
            "max_moves": MAX_MOVES, "profile_bounds": relocation_bounds(stage),
            "orientations": ORIENTATIONS, "layout": layout_context(report)}
