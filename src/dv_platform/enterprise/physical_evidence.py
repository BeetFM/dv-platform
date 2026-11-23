"""Checkpoint-bound electrical violations and placement geometry for native repair."""

from __future__ import annotations

import math
import re
import shutil
from pathlib import Path
from typing import Any

from dv_platform.enterprise.native import run_native
from dv_platform.enterprise.resize_candidate import RESIZE_GEOMETRY
from dv_platform.physical_design import (
    file_digest,
    finite_metric,
    load_physical_project,
    project_input,
    tcl_string,
    write_document,
)
from dv_platform.signoff import closed, read_document, verify_artifacts
from dv_platform.sky130 import validate_tool_fingerprints

_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_VIOLATION = re.compile(rf"^(.+?)\s+({_NUMBER})\s+({_NUMBER})\s+({_NUMBER})\s+\(VIOLATED\)$")
_KINDS = {"max slew": "slew", "max capacitance": "capacitance", "max fanout": "fanout"}


def parse_electrical_report(text: str, scales: dict[str, float]) -> list[dict[str, Any]]:
    if set(scales) != set(_KINDS.values()) or any(not math.isfinite(value) or value <= 0 for value in scales.values()):
        raise ValueError("invalid electrical report unit scales")
    result, kind = [], None
    for line in text.splitlines():
        line = line.strip()
        if line in _KINDS:
            kind = _KINDS[line]
        elif "(VIOLATED)" in line:
            match = _VIOLATION.fullmatch(line)
            if kind is None or match is None:
                raise ValueError("unrecognized native electrical violation")
            limit, actual, slack = [float(value) * scales[kind] for value in match.groups()[1:]]
            if not all(math.isfinite(value) for value in (limit, actual, slack)) or limit <= 0 or slack >= 0:
                raise ValueError("invalid native electrical violation")
            if abs(limit - actual - slack) > max(1e-6, 1e-6 * actual):
                raise ValueError("native electrical slack disagrees with limit and measurement")
            result.append({"pin": match[1], "kind": kind, "limit": limit, "actual": actual, "slack": slack})
    return result


def export_physical_evidence(project_path: Path, analysis_path: Path, output: Path) -> dict[str, Any]:
    project = load_physical_project(project_path)
    if project["schema_version"] != 2:
        raise ValueError("electrical export requires a v2 physical project")
    validate_tool_fingerprints(project_path.parent, project, ("openroad", "sta"))
    analysis = read_document(analysis_path)
    _verify_analysis(project_path.parent, project, analysis_path.parent, analysis)
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    snapshot = output / "snapshot"
    snapshot.mkdir()
    names = set(project["inputs"]) | {project["deliverables"][key] for key in ("odb", "netlist")}
    names.update(view["parasitics"] for view in project["scenarios"])
    for name in sorted(names):
        destination = snapshot / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(project_input(analysis_path.parent, name), destination)
    shutil.copyfile(project_path, snapshot / "project.json")
    shutil.copyfile(analysis_path, snapshot / "analysis.json")
    shutil.copyfile(__file__, snapshot / "exporter.py")
    violations = _electrical_reports(snapshot, project, analysis)
    write_document(snapshot / "violations.json", {"violations": violations})
    geometry = _export_geometry(snapshot, project)
    nets = _annotate_nets(snapshot, project, geometry)
    _verify_native_connectivity(snapshot, project, nets)
    evidence = {
        "schema_version": 1,
        "design": project["design"],
        "units": {"distance": "dbu", "dbu_per_um": geometry["dbu_per_um"], "time": "ns", "capacitance": "pF"},
        "project_sha256": file_digest(snapshot / "project.json"),
        "analysis_sha256": file_digest(snapshot / "analysis.json"),
        "exporter_sha256": file_digest(snapshot / "exporter.py"),
        "checkpoint": {
            "path": "snapshot/" + project["deliverables"]["odb"],
            "sha256": file_digest(snapshot / project["deliverables"]["odb"]),
        },
        "nets": nets,
        "skipped_nets": geometry["skipped_nets"],
        "buffers": geometry["buffers"],
        "placement_gaps": placement_gaps(geometry["rows"], geometry["obstacles"]),
        "violations": violations,
        "scenarios": list(analysis["scenarios"]),
        "signoff_approved": False,
    }
    evidence["artifacts"] = {
        path.relative_to(output).as_posix(): file_digest(path) for path in sorted(snapshot.rglob("*")) if path.is_file()
    }
    pending = output / "pending-evidence.json"
    write_document(pending, evidence)
    _verify_analysis(project_path.parent, project, analysis_path.parent, analysis)
    if (
        file_digest(project_path) != evidence["project_sha256"]
        or file_digest(analysis_path) != evidence["analysis_sha256"]
    ):
        raise ValueError("physical evidence source documents changed during export")
    verify_physical_evidence(pending)
    pending.rename(output / "evidence.json")
    return evidence


def _verify_analysis(root: Path, project: dict[str, Any], work: Path, analysis: dict[str, Any]) -> None:
    if set(analysis["scenarios"]) != {view["name"] for view in project["scenarios"]}:
        raise ValueError("electrical export is missing a declared timing view")
    required = {project["deliverables"][key] for key in ("odb", "netlist")}
    required.update(view["parasitics"] for view in project["scenarios"])
    if not required <= set(analysis["artifacts"]):
        raise ValueError("physical analysis is missing required artifact hashes")
    for name in project["inputs"]:
        if file_digest(project_input(root, name)) != file_digest(project_input(work, name)):
            raise ValueError(f"physical input differs from the measured project: {name}")
    for name, digest in analysis["artifacts"].items():
        if file_digest(project_input(work, name)) != digest:
            raise ValueError(f"physical analysis artifact changed: {name}")


def _electrical_reports(work: Path, project: dict[str, Any], analysis: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for view in project["scenarios"]:
        compared = []
        for kind in ("openroad", "sta"):
            stem = f"electrical-{view['name']}-{kind}"
            script = _timing_prelude(project, view, embedded=kind == "openroad")
            script += f"\nreport_check_types -max_slew -max_capacitance -max_fanout -violators -format end -digits 12 -no_line_splits > {stem}.rpt\n"
            script += (
                f'set complete [open {stem}.rpt a]; puts $complete "electrical_analysis_complete=1"; close $complete\n'
            )
            script += f"report_check_types -max_slew -max_capacitance -max_fanout -format end -digits 12 -no_line_splits > {stem}-worst.rpt\n"
            script += f'set complete [open {stem}-worst.rpt a]; puts $complete "electrical_analysis_complete=1"; close $complete\n'
            script += _COUNTS.replace("@REPORT@", stem + ".json")
            (work / f"{stem}.tcl").write_text(script)
            executable = shutil.which(kind)
            if executable is None:
                raise FileNotFoundError(kind)
            run_native(
                (executable, "-no_init", "-exit", f"{stem}.tcl"),
                work,
                stem,
                expected=(stem + ".rpt", stem + ".json", stem + "-worst.rpt"),
            )
            metrics = read_document(work / f"{stem}.json")
            for field in ("slew", "cap", "fanout"):
                name = field + "_slack_percent"
                if abs(finite_metric(metrics, name) - analysis["scenarios"][view["name"]]["metrics"][name]) > 1e-5:
                    raise ValueError("electrical replay differs from the measured analysis")
            scales = {"slew": float(metrics["time_to_ns"]), "capacitance": float(metrics["cap_to_pf"]), "fanout": 1.0}
            report = (work / f"{stem}.rpt").read_text()
            worst_report = (work / f"{stem}-worst.rpt").read_text()
            if not all(text.endswith("electrical_analysis_complete=1\n") for text in (report, worst_report)):
                raise ValueError("incomplete electrical report")
            parsed = parse_electrical_report(report, scales)
            missing = {
                field
                for field, prefix in (("slew", "slew"), ("capacitance", "cap"), ("fanout", "fanout"))
                if int(metrics[field + "_count"]) == 0 and finite_metric(metrics, prefix + "_slack_percent") < 0
            }
            if missing:
                # Native violator lists can omit a negative worst-pin margin near the limit.
                recovered = [row for row in parse_electrical_report(worst_report, scales) if row["kind"] in missing]
                if sorted(row["kind"] for row in recovered) != sorted(missing):
                    raise ValueError("negative native margin has no unique worst-pin violation")
                parsed.extend(recovered)
            for field in _KINDS.values():
                if sum(row["kind"] == field for row in parsed) != int(metrics[field + "_count"]) + (field in missing):
                    raise ValueError("native electrical report omitted violations")
            compared.append(sorted(parsed, key=lambda row: (row["kind"], row["pin"])))
        if compared[0] != compared[1]:
            raise ValueError("OpenROAD and standalone OpenSTA electrical violations disagree")
        rows.extend(
            {
                **row,
                "scenario": view["name"],
                "evidence_id": f"scenario:{view['name']}:electrical:{row['kind']}:{row['pin']}",
            }
            for row in compared[0]
        )
    return rows


def verify_physical_evidence(path: Path) -> dict[str, Any]:
    evidence = read_document(path, maximum=64 * 1024 * 1024)
    closed(
        evidence,
        {
            "schema_version",
            "design",
            "units",
            "project_sha256",
            "analysis_sha256",
            "exporter_sha256",
            "checkpoint",
            "nets",
            "skipped_nets",
            "buffers",
            "placement_gaps",
            "violations",
            "scenarios",
            "signoff_approved",
            "artifacts",
        },
        "physical repair evidence",
    )
    if (
        type(evidence["schema_version"]) is not int
        or evidence["schema_version"] != 1
        or evidence["signoff_approved"] is not False
    ):
        raise ValueError("invalid physical repair evidence scope")
    root, snapshot = path.parent, path.parent / "snapshot"
    verify_artifacts(root, evidence["artifacts"])
    if set(evidence["artifacts"]) != {
        item.relative_to(root).as_posix() for item in snapshot.rglob("*") if item.is_file()
    }:
        raise ValueError("physical evidence artifact coverage changed")
    if file_digest(project_input(root, evidence["checkpoint"]["path"])) != evidence["checkpoint"]["sha256"]:
        raise ValueError("physical evidence checkpoint changed")
    if evidence["analysis_sha256"] != file_digest(snapshot / "analysis.json"):
        raise ValueError("physical evidence analysis identity changed")
    if evidence["project_sha256"] != file_digest(snapshot / "project.json"):
        raise ValueError("physical evidence project identity changed")
    if evidence["exporter_sha256"] != file_digest(snapshot / "exporter.py"):
        raise ValueError("physical evidence exporter identity changed")
    project = load_physical_project(snapshot / "project.json")
    closed(evidence["checkpoint"], {"path", "sha256"}, "physical checkpoint")
    if evidence["checkpoint"]["path"] != "snapshot/" + project["deliverables"]["odb"]:
        raise ValueError("physical evidence changed its canonical checkpoint")
    if (
        evidence["design"] != project["design"]
        or len(evidence["scenarios"]) != len(project["scenarios"])
        or set(evidence["scenarios"]) != {view["name"] for view in project["scenarios"]}
    ):
        raise ValueError("physical evidence design or scenario identity changed")
    _verify_export_geometry(evidence, snapshot)
    return evidence


def validate_native_geometry(path: Path, output: Path) -> dict[str, Any]:
    evidence = verify_physical_evidence(path)
    before = file_digest(path)
    snapshot = path.parent / "snapshot"
    project = load_physical_project(snapshot / "project.json")
    validate_tool_fingerprints(snapshot, project, ("openroad",))
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    checkpoint = project_input(path.parent, evidence["checkpoint"]["path"]).resolve()
    script = (
        _VERIFY_GEOMETRY.replace("@EVIDENCE@", repr(str(path.resolve())))
        .replace("@ODB@", repr(str(checkpoint)))
        .replace("@RESIZE_GEOMETRY@", RESIZE_GEOMETRY)
    )
    (output / "verify.py").write_text(script)
    executable = shutil.which("openroad")
    if executable is None:
        raise FileNotFoundError("openroad")
    run_native(
        (executable, "-no_init", "-exit", "-python", "verify.py"), output, "verify", expected=("geometry-check.json",)
    )
    verify_physical_evidence(path)
    if file_digest(path) != before:
        raise ValueError("physical evidence changed during native validation")
    result = {**read_document(output / "geometry-check.json"), "evidence_sha256": before, "signoff_approved": False}
    result["artifacts"] = {item.name: file_digest(item) for item in output.iterdir() if item.is_file()}
    write_document(output / "validation.json", result)
    return result


def _verify_export_geometry(evidence: dict[str, Any], snapshot: Path) -> None:
    geometry = read_document(snapshot / "geometry.json", maximum=64 * 1024 * 1024)
    if evidence["units"] != {
        "distance": "dbu",
        "dbu_per_um": geometry["dbu_per_um"],
        "time": "ns",
        "capacitance": "pF",
    }:
        raise ValueError("physical evidence units changed")
    if evidence["placement_gaps"] != placement_gaps(geometry["rows"], geometry["obstacles"]):
        raise ValueError("physical evidence legal placement gaps changed")
    if evidence["violations"] != read_document(snapshot / "violations.json")["violations"]:
        raise ValueError("physical evidence violations changed")
    if evidence["skipped_nets"] != geometry["skipped_nets"]:
        raise ValueError("physical evidence skipped-net coverage changed")
    if len(evidence["nets"]) != len(geometry["nets"]):
        raise ValueError("physical evidence net coverage changed")
    for i, (net, raw) in enumerate(zip(evidence["nets"], geometry["nets"], strict=True)):
        if {key: value for key, value in net.items() if key != "timing"} != raw:
            raise ValueError("physical evidence connectivity or pin geometry changed")
        expected = {
            view: _pin_timing(read_document(snapshot / ("pins-" + view + ".json")), i, raw)
            for view in evidence["scenarios"]
        }
        if net["timing"] != expected:
            raise ValueError("physical evidence pin timing changed")
    _verify_export_buffers(evidence, geometry["buffers"], snapshot)


def _verify_export_buffers(evidence: dict[str, Any], buffers: list[dict[str, Any]], snapshot: Path) -> None:
    if len(evidence["buffers"]) != len(buffers):
        raise ValueError("physical evidence buffer coverage changed")
    for i, (buffer, raw) in enumerate(zip(evidence["buffers"], buffers, strict=True)):
        if {key: value for key, value in buffer.items() if key != "input_capacitance_pf"} != raw:
            raise ValueError("physical evidence buffer geometry changed")
        expected_caps = {
            view: finite_metric(read_document(snapshot / ("pins-" + view + ".json")), f"buffer/{i}/cap")
            for view in evidence["scenarios"]
        }
        if any(
            finite_metric(read_document(snapshot / ("pins-" + view + ".json")), f"buffer/{i}/valid") != 1
            or expected_caps[view] <= 0
            for view in evidence["scenarios"]
        ):
            raise ValueError("physical evidence contains an unverified buffer cell")
        if buffer["input_capacitance_pf"] != expected_caps:
            raise ValueError("physical evidence buffer capacitance changed")


def _timing_prelude(project: dict[str, Any], view: dict[str, Any], *, embedded: bool) -> str:
    lines = [f"read_liberty {tcl_string(name)}" for name in view["libraries"]]
    if embedded:
        lines.append(f"read_db {tcl_string(project['deliverables']['odb'])}")
    else:
        lines.extend(
            (
                f"read_verilog {tcl_string(project['deliverables']['netlist'])}",
                f"link_design {tcl_string(project['design'])}",
            )
        )
    lines.extend(f"read_sdc {tcl_string(name)}" for name in view["constraints"])
    lines.extend(("set_propagated_clock [all_clocks]", f"read_spef {tcl_string(view['parasitics'])}"))
    return "\n".join(lines) + "\n"


def _export_geometry(work: Path, project: dict[str, Any]) -> dict[str, Any]:
    script = _GEOMETRY.replace("@ODB@", repr(project["deliverables"]["odb"])).replace(
        "@RESIZE_GEOMETRY@", RESIZE_GEOMETRY
    )
    (work / "geometry.py").write_text(script)
    executable = shutil.which("openroad")
    if executable is None:
        raise FileNotFoundError("openroad")
    run_native(
        (executable, "-no_init", "-exit", "-python", "geometry.py"), work, "geometry", expected=("geometry.json",)
    )
    return read_document(work / "geometry.json", maximum=64 * 1024 * 1024)


def _verify_native_connectivity(work: Path, project: dict[str, Any], nets: list[dict[str, Any]]) -> None:
    script = _timing_prelude(project, project["scenarios"][0], embedded=False)
    for net in nets:
        expected = [net["driver"]["pin"], *(sink["pin"] for sink in net["sinks"])]
        script += f"set net [get_nets {tcl_string(net['name'])}]\nset connected [list]\n"
        script += "foreach pin [get_pins -of_objects $net] {lappend connected [get_full_name $pin]}\n"
        script += f"set expected [list {' '.join(tcl_string(pin) for pin in expected)}]\n"
        script += 'if {[lsort $connected] ne [lsort $expected]} {error "physical and logical connectivity disagree"}\n'
    script += 'set report [open connectivity.rpt w]; puts $report "connectivity_complete=1"; close $report\n'
    (work / "connectivity.tcl").write_text(script)
    executable = shutil.which("sta")
    if executable is None:
        raise FileNotFoundError("sta")
    run_native(
        (executable, "-no_init", "-exit", "connectivity.tcl"), work, "connectivity", expected=("connectivity.rpt",)
    )


def _annotate_nets(work: Path, project: dict[str, Any], geometry: dict[str, Any]) -> list[dict[str, Any]]:
    nets = geometry["nets"]
    for net in nets:
        net["timing"] = {}
    for view in project["scenarios"]:
        stem = "pins-" + view["name"]
        script = (
            _timing_prelude(project, view, embedded=True) + "sta::find_requireds\nutl::metric requireds_complete 1\n"
        )
        script += "set scene [lindex [get_scenes *] 0]\n"
        for i, net in enumerate(nets):
            script += f"set pin [lindex [get_pins {tcl_string(net['driver']['pin'])}] 0]\n"
            script += f"utl::metric clock/{i} [sta::is_clock $pin]\n"
            script += f"utl::metric load/{i} [expr {{[sta::Net_capacitance [lindex [get_nets -of_objects $pin] 0] $scene max] * 1e12}}]\n"
            for j, sink in enumerate(net["sinks"]):
                script += f"set pin [lindex [get_pins {tcl_string(sink['pin'])}] 0]\n"
                script += "set cell [lindex [get_lib_cells -of_objects [get_cells -of_objects $pin]] 0]\n"
                script += f"utl::metric cap/{i}/{j} [expr {{[sta::LibertyPort_capacitance [$cell find_liberty_port {tcl_string(sink['port'])}] $scene max] * 1e12}}]\n"
                script += f"set path [sta::vertex_worst_slack_path [lindex [$pin vertices] 0] max]\nutl::metric constrained/{i}/{j} [expr {{$path ne {{NULL}}}}]\n"
                script += f"if {{$path ne {{NULL}}}} {{utl::metric slack/{i}/{j} [expr {{[$path slack] * 1e9}}]}}\n"
        for i, buffer in enumerate(geometry["buffers"]):
            script += f"set cell [lindex [get_lib_cells {tcl_string('*/' + buffer['cell'])}] 0]\n"
            script += f"utl::metric buffer/{i}/valid [sta::LibertyCell_is_buffer $cell]\n"
            script += f"utl::metric buffer/{i}/cap [expr {{[sta::LibertyPort_capacitance [$cell find_liberty_port A] $scene max] * 1e12}}]\n"
        (work / f"{stem}.tcl").write_text(script)
        executable = shutil.which("openroad")
        if executable is None:
            raise FileNotFoundError("openroad")
        run_native(
            (executable, "-no_init", "-exit", "-metrics", stem + ".json", stem + ".tcl"),
            work,
            stem,
            expected=(stem + ".json",),
        )
        metrics = read_document(work / f"{stem}.json")
        for i, net in enumerate(nets):
            net["timing"][view["name"]] = _pin_timing(metrics, i, net)
        for i, buffer in enumerate(geometry["buffers"]):
            if finite_metric(metrics, f"buffer/{i}/valid") != 1:
                raise ValueError("repair cell is not a noninverting Liberty buffer")
            buffer.setdefault("input_capacitance_pf", {})[view["name"]] = finite_metric(metrics, f"buffer/{i}/cap")
    return nets


def _pin_timing(metrics: dict[str, Any], index: int, net: dict[str, Any]) -> dict[str, Any]:
    if finite_metric(metrics, "requireds_complete") != 1:
        raise ValueError("native pin timing did not propagate required times")
    clock = finite_metric(metrics, f"clock/{index}")
    load = finite_metric(metrics, f"load/{index}")
    if clock not in (0, 1) or load < 0:
        raise ValueError("invalid clock or load measurement")
    result: dict[str, Any] = {"is_clock": clock == 1, "load_pf": load, "sinks": {}}
    for j, sink in enumerate(net["sinks"]):
        constrained = finite_metric(metrics, f"constrained/{index}/{j}")
        cap = finite_metric(metrics, f"cap/{index}/{j}")
        if constrained not in (0, 1) or cap < 0:
            raise ValueError("invalid sink timing annotation")
        result["sinks"][sink["pin"]] = {
            "capacitance_pf": cap,
            "setup_slack_ns": finite_metric(metrics, f"slack/{index}/{j}") if constrained == 1 else None,
        }
    return result


def placement_gaps(rows: list[dict[str, Any]], obstacles: list[list[int]]) -> list[dict[str, Any]]:
    gaps = []
    for row in rows:
        if row["orient"] not in {"R0", "MX"} or row["spacing"] != row["site_width"]:
            raise ValueError("unsupported placement row orientation or spacing")
        x, y, width, height = (row[key] for key in ("x", "y", "width", "height"))
        occupied = sorted((box[0], box[2]) for box in obstacles if box[1] < y + height and box[3] > y)
        cursor = x
        for left, right in [*occupied, (x + width, x + width)]:
            start = x + -(-(cursor - x) // row["site_width"]) * row["site_width"]
            end = min(left, x + width)
            if end - start >= row["site_width"]:
                gaps.append({**row, "x": start, "width": end - start})
            cursor = max(cursor, right)
    return gaps


_COUNTS = r"""
set fields [list]
foreach {name value} [list time_to_ns [expr {[sta::time_ui_sta 1.0] * 1e9}] \
    cap_to_pf [expr {[sta::capacitance_ui_sta 1.0] * 1e12}] \
    slew_slack_percent [expr {[sta::max_slew_check_slack_limit] * 100}] \
    cap_slack_percent [expr {[sta::max_capacitance_check_slack_limit] * 100}] \
    fanout_slack_percent [expr {[sta::max_fanout_check_slack_limit] * 100}] \
    slew_count [sta::max_slew_violation_count] \
    capacitance_count [sta::max_capacitance_violation_count] \
    fanout_count [sta::max_fanout_violation_count]] {
  lappend fields "\"$name\":$value"
}
set report [open @REPORT@ w]
puts $report "\{[join $fields ,]\}"
close $report
"""


_GEOMETRY = r"""
import json
import re
import odb

db = odb.dbDatabase.create()
odb.read_db(db, @ODB@)
block = db.getChip().getBlock()
if list(block.getRegions()):
    raise ValueError("placement regions are not supported by the initial repair exporter")
with open("violations.json") as stream:
    violations = json.load(stream)["violations"]
terms = {term.getInst().getName() + "/" + term.getMTerm().getName(): term
         for inst in block.getInsts() for term in inst.getITerms()}
ranked = {}
for row in violations:
    term = terms.get(row["pin"])
    if term is None:
        continue
    net = term.getNet()
    if net is not None:
        ranked[net.getName()] = min(ranked.get(net.getName(), 0), row["slack"] / row["limit"])
result = {"dbu_per_um": block.getDbUnitsPerMicron(), "nets": [], "skipped_nets": [],
          "rows": [], "obstacles": [], "buffers": []}
for name in sorted(ranked, key=lambda name: (ranked[name], name))[:16]:
    net = block.findNet(name)
    connections = list(net.getITerms())
    drivers = [term for term in connections if str(term.getMTerm().getIoType()) == "OUTPUT"]
    sinks = [term for term in connections if str(term.getMTerm().getIoType()) == "INPUT"]
    if (str(net.getSigType()) != "SIGNAL" or net.isDoNotTouch()
        or any(term.getInst().isDoNotTouch() for term in connections)
        or list(net.getBTerms()) or len(drivers) != 1 or len(connections) != 1 + len(sinks) or not 1 <= len(sinks) <= 4096):
        result["skipped_nets"].append(name)
        continue
    def pin_record(term):
        located, x, y = term.getAvgXY()
        if not located:
            raise ValueError("unplaced repair terminal")
        return {"pin": term.getInst().getName() + "/" + term.getMTerm().getName(), "port": term.getMTerm().getName(), "x": x, "y": y}
    related = [row for row in violations if terms.get(row["pin"]) is not None and terms[row["pin"]].getNet().getName() == name]
    result["nets"].append({"name": name, "driver": pin_record(drivers[0]),
                           "sinks": sorted((pin_record(term) for term in sinks), key=lambda row: row["pin"]),
                           "violations": related})
for row in block.getRows():
    x, y = row.getOrigin()
    site = row.getSite()
    result["rows"].append({"x": x, "y": y, "width": row.getSiteCount() * row.getSpacing(),
                           "height": site.getHeight(), "site_width": site.getWidth(),
                           "spacing": row.getSpacing(), "orient": str(row.getOrient())})
for inst in block.getInsts():
    if re.fullmatch(r"sky130_fd_sc_hd__fill_(1|2|4|8)", inst.getMaster().getName()):
        continue
    box = inst.getBBox()
    result["obstacles"].append([box.xMin(), box.yMin(), box.xMax(), box.yMax()])
for blockage in block.getBlockages():
    box = blockage.getBBox()
    result["obstacles"].append([box.xMin(), box.yMin(), box.xMax(), box.yMax()])
for lib in db.getLibs():
    for master in lib.getMasters():
        if re.fullmatch(r"sky130_fd_sc_hd__buf_(1|2|4|6|8|12|16)", master.getName()):
            result["buffers"].append({"cell": master.getName(), "width": master.getWidth(), "height": master.getHeight()})
@RESIZE_GEOMETRY@
for record in result["nets"]:
    record["driver"]["resize"] = resize_geometry(record, block)
with open("geometry.json", "w") as stream:
    json.dump(result, stream, allow_nan=False)
"""


_VERIFY_GEOMETRY = r"""
import bisect
import json
import re
import odb

with open(@EVIDENCE@) as stream:
    evidence = json.load(stream)
db = odb.dbDatabase.create()
odb.read_db(db, @ODB@)
block = db.getChip().getBlock()
if block.getDbUnitsPerMicron() != evidence["units"]["dbu_per_um"]:
    raise ValueError("native geometry unit mismatch")
@RESIZE_GEOMETRY@
for record in evidence["nets"]:
    if "resize" in record["driver"] and record["driver"]["resize"] != resize_geometry(record, block):
        raise ValueError("native geometry replacement cells mismatch")
for buffer in evidence["buffers"]:
    master = db.findMaster(buffer["cell"])
    if master is None or master.getWidth() != buffer["width"] or master.getHeight() != buffer["height"]:
        raise ValueError("native geometry buffer master mismatch")
for record in evidence["nets"]:
    net = block.findNet(record["name"])
    expected = {record["driver"]["pin"], *(pin["pin"] for pin in record["sinks"])}
    connected = {term.getInst().getName() + "/" + term.getMTerm().getName() for term in net.getITerms()}
    if expected != connected:
        raise ValueError("native geometry net connectivity mismatch")
    for pin in [record["driver"], *record["sinks"]]:
        instance, port = pin["pin"].rsplit("/", 1)
        term = block.findInst(instance).findITerm(port)
        if list(term.getAvgXY()) != [True, pin["x"], pin["y"]]:
            raise ValueError("native geometry pin location mismatch")
rows = {}
for row in block.getRows():
    x, y = row.getOrigin()
    rows.setdefault(y, []).append((x, x + row.getSpacing() * row.getSiteCount(),
                                   row.getSite().getWidth(), row.getSite().getHeight(), str(row.getOrient())))
boxes = []
for inst in block.getInsts():
    if re.fullmatch(r"sky130_fd_sc_hd__fill_(1|2|4|8)", inst.getMaster().getName()):
        continue
    box = inst.getBBox()
    boxes.append((box.xMin(), box.yMin(), box.xMax(), box.yMax()))
for blockage in block.getBlockages():
    box = blockage.getBBox()
    boxes.append((box.xMin(), box.yMin(), box.xMax(), box.yMax()))
indices = {}
for gap in evidence["placement_gaps"]:
    x, y, width, height = (gap[key] for key in ("x", "y", "width", "height"))
    if not any(left <= x and x + width <= right and (x - left) % site == 0 and site == gap["site_width"]
               and row_height == height and orient == gap["orient"] for left, right, site, row_height, orient in rows.get(y, [])):
        raise ValueError("native geometry row/site mismatch")
    if (y, height) not in indices:
        occupied = sorted((left, right) for left, bottom, right, top in boxes if bottom < y + height and top > y)
        starts, ends = [], []
        for left, right in occupied:
            starts.append(left)
            ends.append(max(right, ends[-1] if ends else right))
        indices[y, height] = starts, ends
    starts, ends = indices[y, height]
    index = bisect.bisect_left(starts, x + width) - 1
    if index >= 0 and ends[index] > x:
        raise ValueError("native geometry exported a blocked placement gap")
with open("geometry-check.json", "w") as stream:
    json.dump({"status": "passed", "checked_nets": len(evidence["nets"]),
               "checked_gaps": len(evidence["placement_gaps"])}, stream)
"""
