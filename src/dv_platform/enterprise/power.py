"""Single-domain SKY130 power connectivity, static IR, and conservative grid EM bounds."""

from __future__ import annotations

import csv
import math
import shutil
from pathlib import Path
from typing import Any

from dv_platform.enterprise.native import run_native
from dv_platform.physical_design import file_digest, finite_metric, project_input, tcl_string, write_document
from dv_platform.signoff import number, read_document
from dv_platform.sky130 import validate_tool_fingerprints


def electrical_connectivity(work: Path, project: dict[str, Any], stage: Path) -> dict[str, Any]:
    validate_tool_fingerprints(work, project, ("openroad", "klayout"))
    script = stage / "electrical.py"
    report = stage / "electrical-pins.json"
    geometry = stage / "fixed-supply.csv"
    script.write_text(
        _ELECTRICAL.replace("@ODB@", repr(str(work / project["deliverables"]["odb"])))
        .replace("@REPORT@", repr(str(report)))
        .replace("@GEOMETRY@", repr(str(geometry)))
    )
    executable = shutil.which("openroad")
    if executable is None:
        raise FileNotFoundError("OpenROAD is unavailable")
    run_native(
        (executable, "-no_init", "-exit", "-python", str(script)),
        work,
        stage.name + "-erc",
        expected=(report.relative_to(work).as_posix(), geometry.relative_to(work).as_posix()),
    )
    data = read_document(report)
    if type(data.get("checked_power_pins")) is not int or data["checked_power_pins"] < 1:
        raise ValueError("electrical analysis inspected no power pins")
    if type(data.get("violations")) is not int or data["violations"] < 0:
        raise ValueError("invalid electrical violation count")
    fixed = _fixed_supply_geometry(work, stage, data)
    data["violations"] += len(fixed["shorted_layers"])
    data["fixed_supply_geometry"] = fixed
    write_document(stage / "electrical.json", data)
    return data


def _fixed_supply_geometry(work: Path, stage: Path, data: dict[str, Any]) -> dict[str, Any]:
    geometry = stage / "fixed-supply.csv"
    counts = data.get("fixed_supply_rectangles")
    if (
        type(data.get("dbu_per_micron")) is not int
        or data["dbu_per_micron"] <= 0
        or not isinstance(counts, dict)
        or set(counts) != {"VPWR", "VGND"}
        or any(type(count) is not int or count < 1 for count in counts.values())
        or geometry.stat().st_size > 512 * 1024 * 1024
    ):
        raise ValueError("fixed supply geometry is incomplete or exceeds its bound")
    geometry_digest = file_digest(geometry)
    script = stage / "fixed-supply.rb"
    script.write_text(_FIXED_SUPPLY)
    fixed_report, markers = stage / "fixed-supply.json", stage / "fixed-supply-markers.csv"
    executable = shutil.which("klayout")
    if executable is None:
        raise FileNotFoundError("KLayout is unavailable")
    run_native(
        (
            executable,
            "-b",
            "-r",
            str(script),
            "-rd",
            f"mask={geometry}",
            "-rd",
            f"report={fixed_report}",
            "-rd",
            f"markers={markers}",
        ),
        work,
        stage.name + "-fixed-supply",
        expected=(fixed_report.relative_to(work).as_posix(), markers.relative_to(work).as_posix()),
    )
    fixed = read_document(fixed_report)
    layers, shorted = fixed.get("checked_layers"), fixed.get("shorted_layers")
    if (
        fixed.get("status") != "complete"
        or fixed.get("shape_counts") != counts
        or any(type(count) is not int for count in fixed["shape_counts"].values())
        or not isinstance(layers, list)
        or layers != data.get("fixed_supply_layers")
        or not layers
        or any(not isinstance(layer, str) or not layer for layer in layers)
        or not isinstance(shorted, list)
        or any(not isinstance(layer, str) or layer not in layers for layer in shorted)
        or sorted(set(shorted)) != shorted
        or type(fixed.get("marker_count")) is not int
        or fixed["marker_count"] < len(shorted)
        or bool(shorted) != bool(fixed["marker_count"])
        or file_digest(geometry) != geometry_digest
    ):
        raise ValueError("fixed supply geometry verification is incomplete or inconsistent")
    if _fixed_supply_markers(markers, shorted, fixed["marker_count"]) != fixed.get("markers"):
        raise ValueError("fixed supply marker summary differs from the complete native report")
    return {
        **fixed,
        "input_sha256": geometry_digest,
        "report_sha256": file_digest(fixed_report),
        "markers_sha256": file_digest(markers),
    }


def _fixed_supply_markers(path: Path, layers: list[str], count: int) -> list[dict[str, Any]]:
    if path.stat().st_size > 512 * 1024 * 1024 or count > 5_000_000:
        raise ValueError("fixed supply markers exceed their bound")
    preview: list[dict[str, Any]] = []
    seen: set[str] = set()
    actual = 0
    with path.open(newline="") as stream:
        rows = csv.reader(stream)
        if next(rows, None) != ["layer", "kind", "xl", "yl", "xh", "yh"]:
            raise ValueError("invalid fixed supply marker header")
        for row in rows:
            if len(row) != 6 or row[0] not in layers or row[1] not in ("overlap", "contact") or actual >= count:
                raise ValueError("invalid fixed supply marker")
            box = [int(value) for value in row[2:]]
            if any(abs(value) >= 2**30 for value in box) or box[0] > box[2] or box[1] > box[3]:
                raise ValueError("invalid fixed supply marker bounds")
            if row[1] == "overlap" and (box[0] == box[2] or box[1] == box[3]):
                raise ValueError("overlap marker has no area")
            seen.add(row[0])
            actual += 1
            if len(preview) < 64:
                preview.append({"layer": row[0], "kind": row[1], "nets": ["VPWR", "VGND"], "box_dbu": box})
    if actual != count or seen != set(layers):
        raise ValueError("incomplete fixed supply markers")
    return preview


def analyze_power(work: Path, project: dict[str, Any], policy: dict[str, Any], stage: Path) -> dict[str, Any]:
    validate_tool_fingerprints(work, project, ("openroad",))
    supplies = policy["supplies"]
    if set(supplies) != {"VPWR", "VGND"} or any(supply["sources"] is None for supply in supplies.values()):
        raise FileNotFoundError("approved VPWR/VGND source locations are required for power integrity analysis")
    if number(supplies["VPWR"]["voltage"]) != 1.8 or number(supplies["VGND"]["voltage"]) != 0:
        raise ValueError("SKY130 HD power analysis requires a nominal 1.8 V supply and 0 V ground")
    for supply in supplies.values():
        if supply["sources"] not in project["inputs"]:
            raise ValueError("power source locations must be immutable project inputs")
        project_input(work, supply["sources"])
    views = {view["name"]: _analyze_power_view(work, project, supplies, view, stage) for view in project["scenarios"]}
    return {
        "worst_ir_drop_v": max(view["worst_ir_drop_v"] for view in views.values()),
        "max_current_a": max(view["max_current_a"] for view in views.values()),
        "em_segments": sum(view["em_segments"] for view in views.values()),
        "scenarios": views,
    }


def _analyze_power_view(
    work: Path, project: dict[str, Any], supplies: dict[str, Any], view: dict[str, Any], stage: Path
) -> dict[str, Any]:
    stage = stage / view["name"]
    stage.mkdir()
    lines = [f"read_liberty {tcl_string(name)}" for name in view["libraries"]]
    lines += [f"read_db {tcl_string(project['deliverables']['odb'])}"]
    lines += [f"read_sdc {tcl_string(name)}" for name in view["constraints"]]
    lines += [
        "set_propagated_clock [all_clocks]",
        f"read_spef {tcl_string(view['parasitics'])}",
        "set_wire_rc -signal -layer met2",
        "set_wire_rc -clock -layer met3",
    ]
    if project["activity"] is not None:
        activity = project["activity"]
        lines.append(f"read_vcd -scope {tcl_string(activity['scope'])} {tcl_string(activity['file'])}")
    for net, supply in supplies.items():
        voltage = number(supply["voltage"])
        if net == "VPWR":
            voltage = {"tt_025C_1v80": 1.8, "ss_100C_1v60": 1.6, "ff_n40C_1v95": 1.95}[view["pvt"]]
        source = stage / f"{net}.loc"
        locations = _source_locations(project_input(work, supply["sources"]), number(supply["voltage"]))
        with source.open("w", newline="") as stream:
            csv.writer(stream).writerows([*position, voltage] for position in locations)
        lines += [
            f"check_power_grid -net {net}",
            f"set_pdnsim_net_voltage -net {net} -voltage {voltage}",
            f"analyze_power_grid -net {net} -vsrc {tcl_string(str(source))} -enable_em "
            f"-em_outfile {tcl_string(str(stage / (net + '.em.csv')))}",
        ]
    lines += ["utl::metric signoff_power_complete 1", "exit"]
    script, metrics_path = stage / "power.tcl", stage / "power.json"
    script.write_text("\n".join(lines) + "\n")
    executable = shutil.which("openroad")
    if executable is None:
        raise FileNotFoundError("OpenROAD is unavailable")
    expected = tuple(
        p.relative_to(work).as_posix() for p in (metrics_path, stage / "VPWR.em.csv", stage / "VGND.em.csv")
    )
    run_native(
        (executable, "-no_init", "-exit", "-metrics", str(metrics_path), str(script)),
        work,
        stage.parent.name + "-" + stage.name + "-power",
        timeout=86400,
        expected=expected,
    )
    raw = read_document(metrics_path)
    if finite_metric(raw, "signoff_power_complete") != 1:
        raise ValueError("power-grid analysis did not complete")
    drops = {net: _net_metric(raw, "design_powergrid__drop__worst", net) for net in supplies}
    currents = {net: read_em_current(stage / f"{net}.em.csv") for net in supplies}
    return {
        "worst_ir_drop_v": max(drops.values()),
        "nets": drops,
        "max_current_a": max(item["max_current_a"] for item in currents.values()),
        "em_segments": sum(item["segments"] for item in currents.values()),
    }


def _source_locations(path: Path, voltage: float) -> list[list[float]]:
    if path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("supply source locations exceed their parsing bound")
    positions: list[list[float]] = []
    with path.open(newline="") as stream:
        for row in csv.reader(stream):
            if len(row) != 4 or len(positions) >= 1_000_000:
                raise ValueError("supply locations require x,y,bump-edge-length,nominal-voltage CSV rows")
            x, y, size, actual = (number(float(value)) for value in row)
            if size == 0 or abs(actual - voltage) > 1e-9:
                raise ValueError("supply location size or voltage differs from the approved nominal supply")
            positions.append([x, y, size])
    if not positions:
        raise ValueError("supply source locations are empty")
    return positions


def _net_metric(metrics: dict[str, Any], prefix: str, net: str) -> float:
    keys = [key for key in metrics if key.startswith(f"{prefix}__net:{net}__corner:")]
    if not keys:
        raise ValueError("power analysis is missing a net/corner result")
    values = [finite_metric(metrics, key) for key in keys]
    if any(value < 0 for value in values):
        raise ValueError("power analysis contains negative physical magnitudes")
    return max(values)


def read_em_current(path: Path) -> dict[str, Any]:
    expected = [
        "Node0 Layer",
        "Node0 X location",
        "Node0 Y location",
        "Node1 Layer",
        "Node1 X location",
        "Node1 Y location",
        "Current",
    ]
    largest, count = 0.0, 0
    with path.open(newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != expected:
            raise ValueError("EM CSV does not match the pinned PDNSim report format")
        for row in rows:
            if count >= 5_000_000 or None in row or any(value is None for value in row.values()):
                raise ValueError("EM CSV is truncated or exceeds its bound")
            values = [float(row[field]) for field in (*expected[1:3], *expected[4:])]
            if not all(math.isfinite(value) for value in values):
                raise ValueError("EM CSV contains non-finite values")
            largest = max(largest, abs(values[-1]))
            count += 1
    if count == 0:
        raise ValueError("EM analysis contains no conductor segments")
    return {"max_current_a": largest, "segments": count}


def current_density_bound(electrical: dict[str, Any], power: dict[str, Any], policy: dict[str, Any]) -> float:
    widths, thickness = electrical["minimum_width_um"], policy["metal_thickness_um"]
    if not widths or set(widths) - set(thickness):
        raise FileNotFoundError("approved conductor thickness is missing for analyzed power-grid layers")
    areas = [number(width, positive=True) * number(thickness[layer], positive=True) for layer, width in widths.items()]
    if electrical["via_count"]:
        areas.append(number(electrical["minimum_via_cut_area_um2"], positive=True))
    # The largest segment current over the smallest cross-section bounds every segment conservatively.
    return number(number(power["max_current_a"]) / number(min(areas), positive=True))


_ELECTRICAL = r"""
import csv
import json
import odb
db = odb.dbDatabase.create()
odb.read_db(db, @ODB@)
block = db.getChip().getBlock()
dbu = block.getDbUnitsPerMicron()
result = {"checked_power_pins": 0, "violations": 0, "minimum_width_um": {}, "via_count": 0,
          "minimum_via_cut_area_um2": None, "dbu_per_micron": dbu,
          "fixed_supply_rectangles": {"VPWR": 0, "VGND": 0},
          "scope": "single-domain PG pins/body ties, conductor sizes, and fixed supply routing-metal contacts"}
layers = set()
mask = open(@GEOMETRY@, "w", newline="")
writer = csv.writer(mask)
writer.writerow(("net", "layer", "xl", "yl", "xh", "yh"))
def rectangle(net, layer, box, origin=(0, 0)):
    if layer is None:
        raise ValueError("supply geometry has no layer; fixed geometry is incomplete")
    if str(layer.getType()) != "ROUTING":
        return
    coords = (box.xMin() + origin[0], box.yMin() + origin[1],
              box.xMax() + origin[0], box.yMax() + origin[1])
    if coords[0] >= coords[2] or coords[1] >= coords[3] or any(abs(value) >= 2**30 for value in coords):
        raise ValueError("invalid supply routing rectangle")
    if sum(result["fixed_supply_rectangles"].values()) >= 5_000_000:
        raise ValueError("fixed supply geometry exceeds its rectangle bound")
    writer.writerow((net, layer.getName(), *coords))
    result["fixed_supply_rectangles"][net] += 1
    layers.add(layer.getName())
def record_width(shape):
    layer = shape.getTechLayer()
    if layer is None or str(layer.getType()) != "ROUTING":
        return
    width = min(shape.xMax() - shape.xMin(), shape.yMax() - shape.yMin()) / dbu
    name = layer.getName()
    result["minimum_width_um"][name] = min(result["minimum_width_um"].get(name, width), width)
for inst in block.getInsts():
    for term in inst.getITerms():
        master = term.getMTerm()
        if str(master.getSigType()) not in ("POWER", "GROUND"):
            continue
        result["checked_power_pins"] += 1
        net = term.getNet()
        expected = "VPWR" if master.getName() in ("VPWR", "VPB") else "VGND"
        if master.getName() not in ("VPWR", "VPB", "VGND", "VNB") or net is None or net.getName() != expected:
            result["violations"] += 1
        for pin in master.getMPins():
            if hasattr(pin, "getPolygons") and list(pin.getPolygons()):
                raise ValueError("unsupported polygonal PG master pin")
            for shape in pin.getGeometry():
                record_width(shape)
        if net is not None and net.getName() in result["fixed_supply_rectangles"]:
            for layer, box in term.getGeometries():
                rectangle(net.getName(), layer, box)
if any(net.isSpecial() and str(net.getSigType()) in ("POWER", "GROUND")
       and net.getName() not in ("VPWR", "VGND") for net in block.getNets()):
    raise ValueError("unsupported additional fixed supply domain")
for net_name in ("VPWR", "VGND"):
    net = block.findNet(net_name)
    if net is None:
        result["violations"] += 1
        continue
    # shortcut: reject regular supply dbWire records; add a complete decoder when a target uses them.
    if net.getWire() is not None:
        raise ValueError("unsupported regular supply wire; fixed geometry is incomplete")
    for term in net.getBTerms():
        for pin in term.getBPins():
            if hasattr(pin, "getPolygons") and list(pin.getPolygons()):
                raise ValueError("unsupported polygonal PG boundary pin")
            for box in pin.getBoxes():
                rectangle(net_name, box.getTechLayer(), box)
    for wire in net.getSWires():
        for shape in wire.getWires():
            if shape.isVia():
                via = shape.getTechVia() or shape.getBlockVia()
                if via is None:
                    raise ValueError("missing supply via definition")
                origin = shape.getViaXY()
                boxes = list(via.getBoxes())
                if not boxes:
                    raise ValueError("empty supply via geometry")
                bounds = (min(box.xMin() for box in boxes) + origin[0], min(box.yMin() for box in boxes) + origin[1],
                          max(box.xMax() for box in boxes) + origin[0], max(box.yMax() for box in boxes) + origin[1])
                if bounds != (shape.xMin(), shape.yMin(), shape.xMax(), shape.yMax()):
                    raise ValueError("unsupported supply via transform")
                for box in boxes:
                    rectangle(net_name, box.getTechLayer(), box, origin)
                    if str(box.getTechLayer().getType()) == "CUT":
                        area = (box.xMax() - box.xMin()) * (box.yMax() - box.yMin()) / (dbu * dbu)
                        previous = result["minimum_via_cut_area_um2"]
                        result["minimum_via_cut_area_um2"] = area if previous is None else min(previous, area)
                        result["via_count"] += 1
            else:
                record_width(shape)
                rectangle(net_name, shape.getTechLayer(), shape)
mask.close()
result["fixed_supply_layers"] = sorted(layers)
with open(@REPORT@, "w") as stream:
    json.dump(result, stream, allow_nan=False)
"""


_FIXED_SUPPLY = r"""
require "csv"
require "json"
regions = Hash.new { |h, layer| h[layer] = {"VPWR" => RBA::Region.new, "VGND" => RBA::Region.new} }
counts = {"VPWR" => 0, "VGND" => 0}
CSV.foreach($mask).with_index do |row, index|
  if index == 0
    raise "invalid supply mask header" unless row == ["net", "layer", "xl", "yl", "xh", "yh"]
    next
  end
  raise "invalid supply mask row" unless row.length == 6 && counts.key?(row[0]) && row[1] && !row[1].empty?
  xy = row.drop(2).map { |v| Integer(v, 10) }
  raise "invalid supply rectangle" unless xy[0] < xy[2] && xy[1] < xy[3] && xy.all? { |v| v.abs < 2**30 }
  raise "supply mask exceeds its bound" if counts.values.sum >= 5_000_000
  counts[row[0]] += 1
  regions[row[1]][row[0]].insert(RBA::Box.new(*xy))
end
raise "empty supply geometry" unless counts.values.all? { |n| n > 0 }
result = {"status" => "complete", "shape_counts" => counts, "checked_layers" => regions.keys.sort,
          "shorted_layers" => [], "marker_count" => 0, "markers" => []}
CSV.open($markers, "w") do |csv|
  csv << ["layer", "kind", "xl", "yl", "xh", "yh"]
  emit = lambda do |layer, kind, box|
    raise "supply markers exceed their bound" if result["marker_count"] >= 5_000_000
    xy = [box.left, box.bottom, box.right, box.top]
    csv << [layer, kind, *xy]
    result["marker_count"] += 1
    if result["markers"].length < 64
      result["markers"] << {"layer" => layer, "kind" => kind, "nets" => ["VPWR", "VGND"], "box_dbu" => xy}
    end
  end
  regions.keys.sort.each do |layer|
    pwr, gnd = regions[layer].values_at("VPWR", "VGND")
    pwr.merge
    gnd.merge
    next if pwr.interacting(gnd).is_empty?
    result["shorted_layers"] << layer
    before = result["marker_count"]
    (pwr & gnd).each_merged { |poly| emit.call(layer, "overlap", poly.bbox) }
    pwr.separation_check(gnd, 1).each { |pair| emit.call(layer, "contact", pair.bbox) }
    raise "supply contact has no marker" if result["marker_count"] == before
  end
end
File.write($report, JSON.generate(result))
"""
