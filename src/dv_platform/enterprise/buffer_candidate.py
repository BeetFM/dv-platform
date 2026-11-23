"""Materialize bounded electrical repairs as fresh, verified native projects."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from dv_platform.enterprise.electrical_repair import propose_buffering
from dv_platform.enterprise.native import run_native
from dv_platform.enterprise.physical_evidence import verify_physical_evidence
from dv_platform.enterprise.resize_candidate import RESIZE_APPLY
from dv_platform.physical_design import file_digest, load_physical_project, project_input, tcl_string, write_document
from dv_platform.release import _copy_files
from dv_platform.signoff import read_document
from dv_platform.sky130 import validate_tool_fingerprints


def prepare_buffer_candidate(evidence_path: Path, index: int, output: Path) -> Path:
    report = propose_buffering(evidence_path)
    return _prepare_candidate(evidence_path, report, index, output)


def _prepare_candidate(evidence_path: Path, report: dict[str, Any], index: int, output: Path) -> Path:
    if type(index) is not int or not 0 <= index < len(report["candidates"]):
        raise ValueError("buffer candidate index is outside the bounded proposal set")
    evidence = verify_physical_evidence(evidence_path)
    if (
        file_digest(evidence_path) != report["evidence_sha256"]
        or evidence["project_sha256"] != report["project_sha256"]
        or evidence["checkpoint"]["sha256"] != report["checkpoint_sha256"]
    ):
        raise ValueError("candidate proposal differs from the verified physical export")
    snapshot = evidence_path.parent / "snapshot"
    project = load_physical_project(snapshot / "project.json")
    validate_tool_fingerprints(snapshot, project, ("openroad", "sta", "yosys"))
    original = project_input(snapshot, project["flow"]).read_text()
    if (
        original.count("set_placement_padding -global -left 1 -right 1") != 1
        or original.count("set_global_routing_layer_adjustment met1-met5 0.3") != 1
    ):
        raise ValueError("initial buffer repair requires the pinned SKY130 benchmark placement/routing strategy")
    prefix = "buffer-" + report["checkpoint_sha256"][:12] + "-"
    additions = {
        "buffer-input.odb",
        "buffer-source.odb",
        "buffer-plan.json",
        "buffer-apply.py",
        "buffer-delta.json",
        "buffer-original-flow.tcl",
        "buffer-apply.receipt.json",
        "buffer-apply.stdout.log",
        "buffer-apply.stderr.log",
    }
    additions = {name.replace("buffer-", prefix) for name in additions}
    if additions & set(project["inputs"]):
        raise ValueError("buffer project already contains reserved candidate input names")
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    _copy_files(snapshot, output, project["inputs"])
    plan = report["candidates"][index]
    write_document(output / (prefix + "plan.json"), {"proposal": report, "candidate": plan})
    shutil.copyfile(
        project_input(evidence_path.parent, evidence["checkpoint"]["path"]), output / (prefix + "input.odb")
    )
    script = RESIZE_APPLY if plan.get("kind") == "resize" else _APPLY
    instance_prefix = "dvp_buffer_" + report["checkpoint_sha256"][:12] + "_"
    (output / (prefix + "apply.py")).write_text(
        script.replace("buffer-", prefix).replace("dvp_buffer_", instance_prefix)
    )
    executable = shutil.which("openroad")
    if executable is None:
        raise FileNotFoundError("openroad")
    run_native(
        (executable, "-no_init", "-exit", "-python", prefix + "apply.py"),
        output,
        prefix + "apply",
        expected=(prefix + "source.odb", prefix + "delta.json"),
    )
    shutil.copyfile(output / project["flow"], output / (prefix + "original-flow.tcl"))
    nets = read_document(output / (prefix + "delta.json"))["changed_signal_nets"]
    (output / project["flow"]).write_text(
        _FLOW.replace("buffer-", prefix).replace("@NETS@", "[list " + " ".join(tcl_string(name) for name in nets) + "]")
    )
    project["inputs"].extend(sorted(additions))
    write_document(output / "project.json", project)
    load_physical_project(output / "project.json")
    if file_digest(evidence_path) != report["evidence_sha256"]:
        raise ValueError("source evidence changed while materializing a buffer candidate")
    return output / "project.json"


_APPLY = r"""
import json
import re
import odb

with open("buffer-plan.json") as stream:
    plan = json.load(stream)["candidate"]
db = odb.dbDatabase.create()
odb.read_db(db, "buffer-input.odb")
block = db.getChip().getBlock()
def pin_name(term):
    return term.getInst().getName() + "/" + term.getMTerm().getName()
def state(inst):
    box = inst.getBBox()
    return (inst.getMaster().getName(), [box.xMin(), box.yMin(), box.xMax(), box.yMax()], str(inst.getOrient()),
            {term.getMTerm().getName(): term.getNet().getName() if term.getNet() is not None else None for term in inst.getITerms()})
before = {inst.getName(): state(inst) for inst in block.getInsts()}
removed, replacements, created, changed_nets = set(), {}, [], set()
operations = plan["repairs"] if plan.get("kind") == "buffer_batch" else [plan]
for operation in operations:
 net = block.findNet(operation["net"])
 if net is None or net.isDoNotTouch():
    raise ValueError("buffer proposal touches a missing or protected net")
 terms = {pin_name(term): term for term in net.getITerms()}
 if any(term.getInst().isDoNotTouch() for term in net.getITerms()):
    raise ValueError("buffer proposal touches a protected instance")
 loads = [pin for branch in operation["branches"] for pin in branch["sinks"]]
 if len(loads) != len(set(loads)) or set(terms) != {operation["driver"], *loads} or list(net.getBTerms()) or str(net.getSigType()) != "SIGNAL":
    raise ValueError("buffer proposal does not exactly cover the original signal net")
 if str(terms[operation["driver"]].getMTerm().getIoType()) != "OUTPUT" or any(str(terms[pin].getMTerm().getIoType()) != "INPUT" for pin in loads):
    raise ValueError("buffer proposal changed driver/load roles")
 changed_nets.add(operation["net"])
 for number, branch in enumerate(operation["branches"], len(created)):
    master = db.findMaster(branch["cell"])
    if master is None or master.getWidth() != branch["width_dbu"] or master.getHeight() != branch["height_dbu"]:
        raise ValueError("buffer geometry differs from the approved master")
    x, y = branch["location_dbu"]
    width, height = master.getWidth(), master.getHeight()
    for inst in list(block.getInsts()):
        box = inst.getBBox()
        if box.xMin() < x + width and box.xMax() > x and box.yMin() < y + height and box.yMax() > y:
            if re.fullmatch(r"sky130_fd_sc_hd__fill_(1|2|4|8)", inst.getMaster().getName()) is None:
                raise ValueError("buffer slot overlaps a non-filler instance")
            removed.add(inst.getName())
            odb.dbInst_destroy(inst)
    name, net_name = f"dvp_buffer_{number}", f"dvp_buffer_net_{number}"
    if block.findInst(name) is not None or block.findNet(net_name) is not None:
        raise ValueError("buffer instance or net name already exists")
    instance = odb.dbInst_create(block, master, name)
    instance.setOrient(branch["orient"])
    instance.setLocation(x, y)
    instance.setPlacementStatus("PLACED")
    box = instance.getBBox()
    if [box.xMin(), box.yMin(), box.xMax(), box.yMax()] != [x, y, x + width, y + height]:
        raise ValueError("buffer placement changed the planned footprint")
    branch_net = odb.dbNet_create(block, net_name)
    branch_net.setSigType("SIGNAL")
    for term in instance.getITerms():
        port = term.getMTerm().getName()
        if port in ("VPWR", "VPB"):
            term.connect(block.findNet("VPWR"))
        elif port in ("VGND", "VNB"):
            term.connect(block.findNet("VGND"))
        elif port == "A":
            term.connect(net)
        elif port == "X":
            term.connect(branch_net)
        else:
            raise ValueError("unsupported buffer terminal")
    for pin in branch["sinks"]:
        terms[pin].disconnect()
        terms[pin].connect(branch_net)
        replacements[pin] = net_name
    created.append(name)
    changed_nets.add(net_name)
 wire = net.getWire()
 if wire is not None:
    odb.dbWire_destroy(wire)
for name, original in before.items():
    if name in removed:
        continue
    master, box, orient, connections = original
    expected = {port: replacements.get(name + "/" + port, connected) for port, connected in connections.items()}
    instance = block.findInst(name)
    if instance is None or state(instance) != (master, box, orient, expected):
        raise ValueError("buffer application changed an unrelated instance, placement, or connection")
if {inst.getName() for inst in block.getInsts()} != (set(before) - removed) | set(created):
    raise ValueError("unexpected buffer application instance delta")
odb.write_db(db, "buffer-source.odb")
with open("buffer-delta.json", "w") as stream:
    json.dump({"status": "passed", "created_buffers": created, "removed_fillers": sorted(removed),
               "rewired_sinks": sorted(replacements), "preserved_instances": len(before) - len(removed),
               "changed_signal_nets": sorted(changed_nets)}, stream)
"""


_FLOW = r"""set_thread_count 2
file mkdir results
define_corners tt ss ff
read_liberty -corner tt technology/lib/tt_025C_1v80.lib
read_liberty -corner ss technology/lib/ss_100C_1v60.lib
read_liberty -corner ff technology/lib/ff_n40C_1v95.lib
read_db buffer-source.odb
read_sdc functional.sdc
set_propagated_clock [all_clocks]
set_wire_rc -signal -layer met2
set_wire_rc -clock -layer met3
set_routing_layers -signal met1-met5 -clock met3-met5
set_placement_padding -global -left 1 -right 1
check_placement -verbose
set_global_routing_layer_adjustment met1-met5 0.3
set_nets_to_route @NETS@
global_route -congestion_iterations 50 -guide_file buffer-antenna.guide
detailed_route
for {set antenna_pass 0} {$antenna_pass < 5} {incr antenna_pass} {
  check_antennas
  if {[ant::antenna_violation_count] == 0} {break}
  # Rebuild the complete native net table before inserting diodes outside the partial route selection.
  read_guides buffer-antenna.guide
  remove_fillers
  repair_antennas sky130_fd_sc_hd__diode_2 -iterations 1 -ratio_margin 30
  global_connect
  detailed_route
}
filler_placement {sky130_fd_sc_hd__fill_1 sky130_fd_sc_hd__fill_2 sky130_fd_sc_hd__fill_4 sky130_fd_sc_hd__fill_8}
global_connect
check_antennas
write_db scenario-initial-extraction.odb
set extraction_script [open scenario-initial-extraction.tcl w]
puts $extraction_script {
  set_thread_count 2
  read_db scenario-initial-extraction.odb
  extract_parasitics -ext_model_file technology/rules.nom
  write_spef results/design.nom.spef
  exit
}
close $extraction_script
exec [info nameofexecutable] -no_init -exit scenario-initial-extraction.tcl > scenario-initial-extraction.stdout.log 2> scenario-initial-extraction.stderr.log
read_spef results/design.nom.spef
"""
