"""Finite, checkpoint-bound physical operations for AI specialist selection."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from dv_platform.enterprise.buffer_candidate import _prepare_candidate
from dv_platform.enterprise.electrical_repair import _branch_candidate, _buffer_candidates, _prioritize_sinks
from dv_platform.enterprise.physical_evidence import verify_physical_evidence
from dv_platform.physical_design import file_digest


def physical_action_options(evidence_path: Path) -> list[dict[str, Any]]:
    digest, solver = file_digest(evidence_path), file_digest(Path(__file__))
    evidence = verify_physical_evidence(evidence_path)
    plans = _resize_plans(evidence)
    plans.extend(_buffer_plans(evidence))
    options = [_option(digest, plan, evidence) for plan in plans][:21]
    if file_digest(evidence_path) != digest or file_digest(Path(__file__)) != solver:
        raise ValueError("physical evidence or action generator changed during planning")
    return options


def prepare_action_candidate(evidence_path: Path, option_id: str, output: Path) -> Path:
    if not isinstance(option_id, str) or re.fullmatch(r"physical-[a-f0-9]{64}", option_id) is None:
        raise ValueError("physical action ID must identify an offered checkpoint-bound option")
    digest = file_digest(evidence_path)
    options = physical_action_options(evidence_path)
    selected = next((option for option in options if option["id"] == option_id), None)
    if selected is None:
        raise ValueError("physical action ID is unknown or belongs to stale evidence")
    evidence = verify_physical_evidence(evidence_path)
    if file_digest(evidence_path) != digest:
        raise ValueError("physical evidence changed before candidate preparation")
    report = {
        "schema_version": 1,
        "status": "proposed",
        "evidence_sha256": digest,
        "project_sha256": evidence["project_sha256"],
        "checkpoint_sha256": evidence["checkpoint"]["sha256"],
        "solver_sha256": file_digest(Path(__file__)),
        "candidates": [selected["plan"]],
        "model_calls": 0,
        "signoff_approved": False,
    }
    return _prepare_candidate(evidence_path, report, 0, output)


def _resize_plans(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    nets = [net for net in _eligible_nets(evidence) if net["driver"].get("resize", {}).get("replacements")]
    choices = [
        [
            _replacement(net, cell)
            for cell in sorted(
                net["driver"]["resize"]["replacements"],
                key=lambda cell: (int(cell["cell"].rsplit("_", 1)[1]), cell["cell"]),
            )
        ]
        for net in nets[:16]
    ]
    groups = [[items[index] for items in choices] for index in (0, -1)] if len(choices) > 1 else []
    groups.extend([item] for items in choices for item in items)
    plans = []
    for replacements in groups:
        plan = {"kind": "resize", "replacements": replacements}
        if plan not in plans:
            plans.append(plan)
    return plans[:12]


def _eligible_nets(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    nets = [
        net
        for net in evidence["nets"]
        if net["sinks"] and net["violations"] and not any(view["is_clock"] for view in net["timing"].values())
    ]
    return sorted(nets, key=lambda net: (min(row["slack"] / row["limit"] for row in net["violations"]), net["name"]))


def _buffer_plans(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    buffering = deepcopy(evidence)
    for net in buffering["nets"]:
        net["driver"].setdefault("resize", {})["replacements"] = []
    original = _buffer_candidates(buffering)
    covered = {operation["net"] for plan in original for operation in plan.get("repairs", [plan])}
    cells = sorted(
        (cell for cell in evidence["buffers"] if cell["cell"].rsplit("_", 1)[-1] in {"2", "4", "6"}),
        key=lambda cell: (int(cell["cell"].rsplit("_", 1)[-1]), cell["cell"]),
    )
    fallback = []
    for net in _eligible_nets(evidence):
        if net["name"] in covered:
            continue
        weighted = _prioritize_sinks(net)
        for cell in cells:
            alternatives = [
                plan
                for axis in (("local",) if len(net["sinks"]) < 8 else ("x", "y"))
                if (plan := _branch_candidate(weighted, cell, evidence, axis)) is not None
            ]
            if alternatives:
                fallback.append(min(alternatives, key=lambda plan: (plan["proxy_cost_pf_dbu"], plan["axis"])))
        if len(fallback) + len(original) >= 9:
            break
    return (fallback + original)[:9]


def _replacement(net: dict[str, Any], cell: dict[str, Any]) -> dict[str, Any]:
    geometry = net["driver"]["resize"]
    family, _, strength = geometry["cell"].rpartition("_")
    replacement_family, _, replacement_strength = cell["cell"].rpartition("_")
    if (
        not family.startswith("sky130_fd_sc_hd__")
        or replacement_family != family
        or not strength.isdigit()
        or not replacement_strength.isdigit()
        or int(replacement_strength) <= int(strength)
        or cell not in geometry["replacements"]
    ):
        raise ValueError("replacement is outside the exported stronger same-family cell choices")
    return {
        "net": net["name"],
        "driver": net["driver"]["pin"],
        "old_cell": geometry["cell"],
        "cell": cell["cell"],
        "location_dbu": geometry["location_dbu"],
        "orient": geometry["orient"],
        "width_dbu": cell["width"],
        "height_dbu": cell["height"],
        "sinks": sorted(sink["pin"] for sink in net["sinks"]),
        "evidence_ids": sorted(row["evidence_id"] for row in net["violations"]),
    }


def _option(digest: str, plan: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
    identity = json.dumps({"evidence_sha256": digest, "plan": plan}, sort_keys=True, separators=(",", ":"))
    resizing = plan.get("kind") == "resize"
    operations = plan["replacements"] if resizing else plan.get("repairs", [plan])
    nets = {net["name"]: net for net in evidence["nets"]}
    descriptions, evidence_ids = [], set()
    for operation in operations:
        evidence_ids.update(operation["evidence_ids"])
        cells = (
            operation["old_cell"] + " -> " + operation["cell"]
            if resizing
            else "buffer with " + ", ".join(sorted({branch["cell"] for branch in operation["branches"]}))
        )
        descriptions.append(f"{operation['driver']}: {cells}; {_measured_limits(nets[operation['net']])}")
    return {
        "id": "physical-" + hashlib.sha256(identity.encode()).hexdigest(),
        "specialist": "cell_sizing" if resizing else "buffering",
        "description": "; ".join(descriptions),
        "evidence_ids": sorted(evidence_ids)[:32],
        "plan": plan,
    }


def _measured_limits(net: dict[str, Any]) -> str:
    kinds = sorted({row["kind"] for row in net["violations"]})
    descriptions = []
    for kind in kinds:
        row = min(
            (row for row in net["violations"] if row["kind"] == kind), key=lambda row: row["slack"] / row["limit"]
        )
        unit = {"capacitance": "pF", "slew": "ns", "fanout": "loads"}[kind]
        descriptions.append(f"measured {kind} {row['actual']:.6g} {unit}, limit {row['limit']:.6g} {unit}")
    return ", ".join(descriptions)
