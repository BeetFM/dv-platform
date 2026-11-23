"""Fixed placement and CTS recipes bound to an unchanged SKY130 source project."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from dv_platform.physical_design import file_digest, load_physical_project, project_input, write_document
from dv_platform.release import _copy_files
from dv_platform.sky130 import validate_tool_fingerprints

_PLACEMENT = ("global_placement -density 0.50 -skip_io", "global_placement -density 0.50")
_CTS = (
    "clock_tree_synthesis -apply_ndr none -root_buf sky130_fd_sc_hd__clkbuf_16 "
    "-buf_list {sky130_fd_sc_hd__clkbuf_2 sky130_fd_sc_hd__clkbuf_4 sky130_fd_sc_hd__clkbuf_8}"
)
_ANCHORS = (
    *_PLACEMENT,
    _CTS,
    "  initialize_floorplan -utilization 35 -aspect_ratio 1 -core_space 10 -site unithd",
    "set_placement_padding -global -left 1 -right 1",
    "set_global_routing_layer_adjustment met1-met5 0.3",
)
_RECIPES = {
    "timing_driven_placement": "Replay timing-driven global placement with the original density, floorplan and CTS.",
    "clock_sink_clustering": "Rebuild CTS with native sink clustering in groups of 16 using the original clock buffers.",
    "timing_placement_clock_clustering": "Combine timing-driven global placement and native CTS sink clustering of 16.",
}


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _source(source_project: Path) -> dict[str, Any]:
    if source_project.is_symlink():
        raise ValueError("flow actions require an unlinked source project")
    project = load_physical_project(source_project)
    if project["schema_version"] != 2:
        raise ValueError("flow actions require a v2 SKY130 source project")
    protected = {project["reference_netlist"], *project["constraints"], *project["libraries"]}
    protected.update(name for view in project["scenarios"] for name in (*view["constraints"], *view["libraries"]))
    if project["flow"] in protected:
        raise ValueError("flow actions cannot edit a protected constraint, library or logical input")
    root = source_project.resolve().parent
    hashes = {name: file_digest(project_input(root, name)) for name in project["inputs"]}
    flow = project_input(root, project["flow"]).read_bytes().decode("utf-8")
    if "\r" in flow or not flow.startswith("# Operator-authored SKY130 HD characterization flow."):
        raise ValueError("flow actions require the original SKY130 characterization flow")
    lines = flow.splitlines()
    if any(lines.count(anchor) != 1 for anchor in _ANCHORS):
        raise ValueError("flow actions require unique pinned placement, CTS, floorplan and routing anchors")
    commands = [line.strip().split(maxsplit=1)[0] for line in lines if line.strip()]
    if commands.count("global_placement") != 2 or commands.count("clock_tree_synthesis") != 1:
        raise ValueError("flow actions reject additional placement or clock-tree stages")
    return {"project": project, "project_sha256": file_digest(source_project), "inputs": hashes, "flow": flow}


def _options(source: dict[str, Any], evidence_ids: list[str]) -> list[dict[str, Any]]:
    options = []
    for recipe, description in _RECIPES.items():
        plan = {
            "kind": "flow_recipe",
            "recipe": recipe,
            "source_project_sha256": source["project_sha256"],
            "source_inputs_sha256": _digest(source["inputs"]),
        }
        options.append(
            {
                "id": "flow-" + _digest(plan),
                "specialist": "placement_clock",
                "description": description,
                "evidence_ids": evidence_ids,
                "plan": plan,
            }
        )
    return options


def flow_action_options(source_project: Path, analysis: dict[str, Any]) -> list[dict[str, Any]]:
    metrics = {"setup_wns_ns", "hold_wns_ns", "cap_slack_percent", "slew_slack_percent", "fanout_slack_percent"}
    evidence_ids = sorted("metric:" + name for name in analysis.get("metrics", {}) if name in metrics)
    return _options(_source(source_project), evidence_ids)


def _edited_flow(flow: str, recipe: str) -> str:
    if recipe in {"timing_driven_placement", "timing_placement_clock_clustering"}:
        for anchor in _PLACEMENT:
            # Replace whole lines so the shorter placement anchor cannot match the skip_io stage.
            flow = flow.replace("\n" + anchor + "\n", "\n" + anchor + " -timing_driven\n")
    if recipe in {"clock_sink_clustering", "timing_placement_clock_clustering"}:
        flow = flow.replace(_CTS, _CTS + " -sink_clustering_enable -sink_clustering_size 16")
    return flow


def prepare_flow_action(source_project: Path, option_id: str, output: Path) -> Path:
    source = _source(source_project)
    option = next((item for item in _options(source, []) if item["id"] == option_id), None)
    if option is None:
        raise ValueError("flow action is absent from the current source-bound menu")
    root, project = source_project.resolve().parent, source["project"]
    validate_tool_fingerprints(root, project, ("openroad", "sta", "yosys"))
    prefix = option["id"][:17] + "-"
    original, receipt = prefix + "original-flow.tcl", prefix + "action.json"
    if {original, receipt} & set(project["inputs"]):
        raise ValueError("source project overlaps reserved flow-action inputs")
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    _copy_files(root, output, project["inputs"])
    if any(file_digest(project_input(output, name)) != digest for name, digest in source["inputs"].items()):
        raise ValueError("source inputs changed while copying a flow action")
    shutil.copyfile(output / project["flow"], output / original)
    (output / project["flow"]).write_text(_edited_flow(source["flow"], option["plan"]["recipe"]))
    write_document(
        output / receipt,
        {"status": "prepared", "option": option, "source_inputs": source["inputs"], "signoff_approved": False},
    )
    project["inputs"].extend((original, receipt))
    write_document(output / "project.json", project)
    load_physical_project(output / "project.json")
    if file_digest(source_project) != source["project_sha256"] or any(
        file_digest(project_input(root, name)) != digest for name, digest in source["inputs"].items()
    ):
        raise ValueError("source project changed while preparing a flow action")
    return output / "project.json"
