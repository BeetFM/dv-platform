"""Bounded deterministic resizing and buffering from verified physical evidence."""

from __future__ import annotations

import heapq
import itertools
import math
from pathlib import Path
from typing import Any

from dv_platform.enterprise.physical_evidence import placement_gaps, verify_physical_evidence
from dv_platform.physical_design import file_digest


def propose_buffering(evidence_path: Path) -> dict[str, Any]:
    before = file_digest(evidence_path)
    solver = file_digest(Path(__file__))
    evidence = verify_physical_evidence(evidence_path)
    candidates = _buffer_candidates(evidence)
    if file_digest(evidence_path) != before or file_digest(Path(__file__)) != solver:
        raise ValueError("physical evidence changed while constructing buffering proposals")
    return {
        "schema_version": 1,
        "status": "proposed" if candidates else "no_supported_candidate",
        "evidence_sha256": before,
        "project_sha256": evidence["project_sha256"],
        "checkpoint_sha256": evidence["checkpoint"]["sha256"],
        "solver_sha256": solver,
        "candidates": candidates,
        "model_calls": 0,
        "signoff_approved": False,
    }


def _buffer_candidates(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    eligible = [
        net
        for net in evidence["nets"]
        if net["sinks"] and net["violations"] and not any(view["is_clock"] for view in net["timing"].values())
    ]
    eligible.sort(key=lambda net: (min(row["slack"] / row["limit"] for row in net["violations"]), net["name"]))
    replacements = []
    for net in eligible:
        geometry = net["driver"].get("resize", {})
        choices = geometry.get("replacements", [])
        if len(net["sinks"]) < 8 and choices:
            cell = min(choices, key=lambda cell: (int(cell["cell"].rsplit("_", 1)[1]), cell["cell"]))
            replacements.append(
                {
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
            )
    candidates = [{"kind": "resize", "replacements": replacements}] if replacements else []
    buffers = sorted(
        (cell for cell in evidence["buffers"] if cell["cell"].rsplit("_", 1)[-1] in {"8", "12", "16"}),
        key=lambda cell: (-int(cell["cell"].rsplit("_", 1)[-1]), cell["cell"]),
    )
    high_fanout = [net for net in eligible if len(net["sinks"]) >= 8]
    if len(high_fanout) > 1:
        candidates.extend(_batch_candidates(high_fanout, buffers, evidence))
        if candidates:
            return candidates[:3]
    for net in eligible:
        net = _prioritize_sinks(net)
        local = len(net["sinks"]) < 8
        cells = (
            sorted(
                (cell for cell in evidence["buffers"] if cell["cell"].rsplit("_", 1)[-1] in {"2", "4", "6"}),
                key=lambda cell: (int(cell["cell"].rsplit("_", 1)[-1]), cell["cell"]),
            )
            if local
            else buffers
        )
        for cell in cells:
            choices = [
                proposal
                for axis in (("local",) if local else ("x", "y"))
                if (proposal := _branch_candidate(net, cell, evidence, axis)) is not None
            ]
            if choices:
                best = min(choices, key=lambda item: (item["proxy_cost_pf_dbu"], item["axis"]))
                candidates.append(best)
        if candidates:
            return candidates[:3]
    return []


def _batch_candidates(
    nets: list[dict[str, Any]], buffers: list[dict[str, Any]], evidence: dict[str, Any]
) -> list[dict[str, Any]]:
    candidates = []
    for cell in buffers:
        available = {**evidence, "placement_gaps": list(evidence["placement_gaps"])}
        repairs = []
        for net in nets:
            weighted = _prioritize_sinks(net)
            choices = [
                choice
                for axis in ("x", "y")
                if (choice := _branch_candidate(weighted, cell, available, axis)) is not None
            ]
            if not choices:
                break
            choice = min(choices, key=lambda item: (item["proxy_cost_pf_dbu"], item["axis"]))
            repairs.append(choice)
            boxes = [
                [
                    branch["location_dbu"][0],
                    branch["location_dbu"][1],
                    branch["location_dbu"][0] + branch["width_dbu"],
                    branch["location_dbu"][1] + branch["height_dbu"],
                ]
                for branch in choice["branches"]
            ]
            available["placement_gaps"] = placement_gaps(available["placement_gaps"], boxes)
        if len(repairs) == len(nets):
            candidates.append({"kind": "buffer_batch", "repairs": repairs})
    return candidates


def _split_sinks(net: dict[str, Any], axis: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    sinks = sorted(net["sinks"], key=lambda sink: (sink[axis], sink["y" if axis == "x" else "x"], sink["pin"]))
    weights = [_sink_cap(net, sink["pin"]) for sink in sinks]
    if not any(weights):
        weights = [1.0] * len(sinks)
    total, prefix = math.fsum(weights), 0.0
    cuts = []
    for index, weight in enumerate(weights[:-1], 1):
        prefix += weight
        cuts.append((abs(total - 2 * prefix), index))
    index = min(cuts)[1]
    return sinks[:index], sinks[index:]


def _sink_cap(net: dict[str, Any], pin: str) -> float:
    return max(view["sinks"][pin]["capacitance_pf"] for view in net["timing"].values())


def _prioritize_sinks(net: dict[str, Any]) -> dict[str, Any]:
    slacks = {sink["pin"]: _cluster_slack(net, [sink]) for sink in net["sinks"]}
    known = [value for value in slacks.values() if value is not None]
    low, high = (min(known), max(known)) if known else (0.0, 0.0)
    weights = {}
    for sink in net["sinks"]:
        slack = slacks[sink["pin"]]
        # Relative slack ranks wire costs; it does not predict a native delay improvement.
        priority = 2.0 if slack is None else 1 + (high - slack) / (high - low) if high > low else 1.0
        weights[sink["pin"]] = _sink_cap(net, sink["pin"]) * priority
    return {**net, "_weights": weights}


def _sink_weight(net: dict[str, Any], pin: str) -> float:
    return net["_weights"][pin] if "_weights" in net else _sink_cap(net, pin)


def _branch_candidate(
    net: dict[str, Any], cell: dict[str, Any], evidence: dict[str, Any], axis: str
) -> dict[str, Any] | None:
    clusters = (net["sinks"],) if axis == "local" else _split_sinks(net, axis)
    slots = [_nearby_slots(net, cluster, cell, evidence) for cluster in clusters]
    pairs = [pair for pair in itertools.product(*slots) if len(pair) == 1 or not _overlap(pair[0], pair[1], cell)]
    if not pairs:
        return None
    pair = min(
        pairs,
        key=lambda pair: (
            _wire_proxy(net, clusters, pair, cell),
            pair[0]["x"],
            pair[0]["y"],
            pair[-1]["x"],
            pair[-1]["y"],
        ),
    )
    return {
        "net": net["name"],
        "driver": net["driver"]["pin"],
        "axis": axis,
        "proxy_cost_pf_dbu": _wire_proxy(net, clusters, pair, cell),
        "evidence_ids": sorted(row["evidence_id"] for row in net["violations"]),
        "branches": [
            {
                "cell": cell["cell"],
                "location_dbu": [slot["x"], slot["y"]],
                "orient": slot["orient"],
                "width_dbu": cell["width"],
                "height_dbu": cell["height"],
                "sinks": sorted(sink["pin"] for sink in cluster),
                "sink_capacitance_pf": {
                    view: math.fsum(values["sinks"][sink["pin"]]["capacitance_pf"] for sink in cluster)
                    for view, values in net["timing"].items()
                },
                "worst_setup_slack_ns": _cluster_slack(net, cluster),
            }
            for cluster, slot in zip(clusters, pair, strict=True)
        ],
    }


def _cluster_slack(net: dict[str, Any], cluster: list[dict[str, Any]]) -> float | None:
    values = [view["sinks"][sink["pin"]]["setup_slack_ns"] for view in net["timing"].values() for sink in cluster]
    known = [value for value in values if value is not None]
    return min(known) if known else None


def _nearby_slots(
    net: dict[str, Any], cluster: list[dict[str, Any]], cell: dict[str, Any], evidence: dict[str, Any]
) -> list[dict[str, Any]]:
    weights = [_sink_weight(net, sink["pin"]) for sink in cluster]
    if not any(weights):
        weights = [1.0] * len(cluster)
    total = math.fsum(weights)
    x = math.fsum(sink["x"] * weight for sink, weight in zip(cluster, weights, strict=True)) / total
    y = math.fsum(sink["y"] * weight for sink, weight in zip(cluster, weights, strict=True)) / total
    slots = []
    for gap in evidence["placement_gaps"]:
        if gap["height"] != cell["height"]:
            continue
        site = gap["site_width"]
        # The existing global placement padding reserves one site on both neighboring cells.
        left, right = gap["x"] + 2 * site, gap["x"] + gap["width"] - cell["width"] - 2 * site
        if right < left:
            continue
        target = gap["x"] + round((x - cell["width"] / 2 - gap["x"]) / site) * site
        location = gap["x"] + (min(right, max(left, target)) - gap["x"]) // site * site
        distance = abs(location + cell["width"] / 2 - x) + abs(gap["y"] + cell["height"] / 2 - y)
        # shortcut: single-height branches within 55 um of their load centroid, expand after native evaluation.
        if distance <= 55 * evidence["units"]["dbu_per_um"]:
            slots.append(
                {"x": location, "y": gap["y"], "orient": gap["orient"], "distance": distance, "padding": 2 * site}
            )
    return heapq.nsmallest(8, slots, key=lambda slot: (slot["distance"], slot["x"], slot["y"], slot["orient"]))


def _overlap(first: dict[str, Any], second: dict[str, Any], cell: dict[str, Any]) -> bool:
    padding = max(first["padding"], second["padding"])
    return abs(first["x"] - second["x"]) < cell["width"] + padding and abs(first["y"] - second["y"]) < cell["height"]


def _wire_proxy(
    net: dict[str, Any],
    clusters: tuple[list[dict[str, Any]], ...],
    slots: tuple[dict[str, Any], ...],
    cell: dict[str, Any],
) -> float:
    values = []
    cap = max(cell["input_capacitance_pf"].values())
    for cluster, slot in zip(clusters, slots, strict=True):
        x, y = slot["x"] + cell["width"] / 2, slot["y"] + cell["height"] / 2
        values.append(cap * (abs(net["driver"]["x"] - x) + abs(net["driver"]["y"] - y)))
        values.extend(_sink_weight(net, sink["pin"]) * (abs(sink["x"] - x) + abs(sink["y"] - y)) for sink in cluster)
    return math.fsum(values)
