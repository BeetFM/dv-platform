"""Specialist AI decisions over verified native physical-design actions."""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dv_platform.ai.code_graph import code_graph_context
from dv_platform.ai.gateway import LiteLLMGateway
from dv_platform.ai.physical_specialists import propose_physical_actions
from dv_platform.enterprise.flow_actions import flow_action_options, prepare_flow_action
from dv_platform.enterprise.native import snapshot_workflow, verify_current_workflow
from dv_platform.enterprise.physical_actions import physical_action_options, prepare_action_candidate
from dv_platform.enterprise.physical_design import _run_physical_optimization, _validate_request
from dv_platform.enterprise.physical_evidence import (
    _verify_analysis,
    export_physical_evidence,
    validate_native_geometry,
    verify_physical_evidence,
)
from dv_platform.entitlement_leases import acquire_capability_lease
from dv_platform.physical_design import (
    assess_physical_requirements,
    evaluate_physical_candidate,
    file_digest,
    load_physical_project,
    physical_requirements,
    write_document,
)
from dv_platform.signoff import read_document, verify_artifacts


def run_physical_agents(
    config,
    evidence_path: Path,
    baseline_analysis: Path,
    output: Path,
    *,
    source_project: Path,
    max_candidates: int = 3,
    model_client=None,
) -> dict[str, Any]:
    plan = _validate_request(config, True, max_candidates)
    evidence_path, baseline_analysis, output = evidence_path.resolve(), baseline_analysis.resolve(), output.resolve()
    if output == config.work_dir.resolve() or not output.is_relative_to(config.work_dir.resolve()):
        raise ValueError("specialist output must be a fresh directory inside the configured workspace")
    with acquire_capability_lease(plan, config.work_dir, "cli.enterprise.physical-agents"):
        return _run(config, evidence_path, baseline_analysis, output, source_project, max_candidates, model_client)


def _run(config, evidence_path, baseline_path, output, source_project, limit, client):
    evidence = verify_physical_evidence(evidence_path)
    baseline = read_document(baseline_path)
    verify_artifacts(baseline_path.parent, baseline["artifacts"])
    incumbent = read_document(evidence_path.parent / "snapshot/analysis.json")
    evaluate_physical_candidate(baseline, baseline, incumbent)
    source_project = source_project.resolve()
    _verify_lineage(evidence_path, source_project, baseline_path, baseline)
    options = _options(evidence_path, source_project, incumbent)
    _check_storage(output)
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    record = {
        "schema_version": 1,
        "design": evidence["design"],
        "status": "running",
        "model_transport": "injected_client" if client is not None else "configured_provider",
        "model_call_count": 0,
        "model_accepted_responses": 0,
        "candidate_budget": limit,
        "baseline_analysis": str(baseline_path),
        "baseline_analysis_sha256": file_digest(baseline_path),
        "initial_evidence": str(evidence_path),
        "initial_evidence_sha256": file_digest(evidence_path),
        "initial_checkpoint_sha256": evidence["checkpoint"]["sha256"],
        "requirements": physical_requirements(baseline),
        "selected": "incumbent",
        "best": incumbent,
        "assessment": assess_physical_requirements(physical_requirements(baseline), incumbent),
        "iterations": [],
        "decisions": [],
        "logical_equivalence": "not_checked",
        "independent_layout": "not_checked",
        "accepted": False,
        "signoff_approved": False,
        "workflow_files": snapshot_workflow(output / "workflow"),
    }
    write_document(output / "run.json", record)
    try:
        _iterations(config, evidence_path, source_project, output, baseline, record, options, client)
        if file_digest(baseline_path) != record["baseline_analysis_sha256"]:
            raise ValueError("original baseline changed during specialist execution")
        if file_digest(evidence_path) != record["initial_evidence_sha256"]:
            raise ValueError("initial specialist evidence changed during execution")
        verify_physical_evidence(evidence_path)
        verify_current_workflow(record["workflow_files"])
    except (OSError, ValueError, RuntimeError) as error:
        record.update(status="error", stop_reason="execution_error", error=str(error))
        raise
    finally:
        write_document(output / "run.json", record)
    return record


def _options(evidence_path, source_project, analysis):
    options = physical_action_options(evidence_path)[:21]
    if source_project is not None:
        options.extend(flow_action_options(source_project, analysis))
    if len(options) > 24 or len({option["id"] for option in options}) != len(options):
        raise ValueError("specialist action menu is not uniquely bounded")
    return options


def _verify_lineage(evidence_path, source_project, baseline_path, baseline):
    source = load_physical_project(source_project)
    snapshot = evidence_path.parent / "snapshot"
    current = load_physical_project(snapshot / "project.json")
    if {name: value for name, value in source.items() if name != "inputs"} != {
        name: value for name, value in current.items() if name != "inputs"
    } or not set(source["inputs"]) <= set(current["inputs"]):
        raise ValueError("specialist incumbent changed the original project contract or input inventory")
    for name in source["inputs"]:
        if name != source["flow"] and file_digest(source_project.parent / name) != file_digest(snapshot / name):
            raise ValueError("specialist incumbent changed a protected original input: " + name)
    _verify_analysis(source_project.parent, source, baseline_path.parent, baseline)


def _iterations(config, evidence_path, source_project, output, baseline, record, options, client):
    gateway = LiteLLMGateway(config, client)
    graph = code_graph_context(config, SimpleNamespace(name=record["design"], source=None))
    record["code_graph"] = {"status": graph.status, "calls": graph.calls, "provenance": graph.provenance}
    record.update(status="no_closed_candidate", stop_reason="candidate_budget_exhausted")
    for index in range(1, record["candidate_budget"] + 1):
        _check_storage(output)
        if record["assessment"]["timing_closed"]:
            record.update(status="incumbent_closed", stop_reason="incumbent_already_closed")
            return
        write_document(output / f"options-{index}.json", {"options": options})
        proposal, decisions = propose_physical_actions(
            gateway, record["best"], record["requirements"], options, record["iterations"], advisory_context=graph.text
        )
        _retain_decisions(config, output, record, index, decisions)
        write_document(output / "run.json", record)
        if proposal is None:
            record.update(status="ai_unavailable", stop_reason="specialist_decision_unavailable")
            return
        write_document(output / f"proposal-{index}.json", proposal)
        if not proposal["candidate_ids"]:
            record["stop_reason"] = "agents_stopped"
            return
        option = next(item for item in options if item["id"] == proposal["candidate_ids"][0])
        step = _execute_action(config, evidence_path, source_project, output, index, option)
        evaluation = evaluate_physical_candidate(baseline, record["best"], step["analysis"])
        step.update(evaluation=evaluation, selected=evaluation["selected"], metrics=step["analysis"]["metrics"])
        record["iterations"].append(step)
        if evaluation["selected"]:
            record.update(best=step["analysis"], selected=f"candidate-{index}", assessment=evaluation["assessment"])
        write_document(output / "run.json", record)
        if record["assessment"]["timing_closed"]:
            _validate_finalist(output, step, record)
            return
        if step["selected"] and index < record["candidate_budget"]:
            evidence_path = _refresh_evidence(output, index, step)
        options = _options(evidence_path, source_project, record["best"])


def _execute_action(config, evidence_path, source_project, output, index, option):
    _check_storage(output)
    candidate = output / f"candidate-{index}"
    candidate.mkdir(mode=0o700)
    if option["specialist"] == "placement_clock":
        project = prepare_flow_action(source_project, option["id"], candidate / "project")
    else:
        project = prepare_action_candidate(evidence_path, option["id"], candidate / "project")
    # The parent holds the entitlement lease across model decisions and native execution.
    measured = _run_physical_optimization(
        replace(config, work_dir=candidate / "measurement", allow_network=False), project, False, 1, None
    )
    analysis = measured["best"]
    _check_storage(output)
    return {
        "iteration": index,
        "option_id": option["id"],
        "specialist": option["specialist"],
        "description": option["description"],
        "evidence_ids": option["evidence_ids"],
        "project": str(project),
        "analysis_path": str(Path(analysis["directory"]) / "analysis.json"),
        "analysis_sha256": file_digest(Path(analysis["directory"]) / "analysis.json"),
        "checkpoint_sha256": analysis["artifacts"][load_physical_project(project)["deliverables"]["odb"]],
        "analysis": analysis,
        "model_calls_in_measurement": measured["model_call_count"],
        "logical_equivalence": "not_checked",
        "independent_layout": "not_checked",
    }


def _refresh_evidence(output, index, step):
    _check_storage(output)
    destination = output / f"evidence-{index}"
    export_physical_evidence(Path(step["project"]), Path(step["analysis_path"]), destination)
    path = destination / "evidence.json"
    validate_native_geometry(path, destination / "native-validation")
    _check_storage(output)
    return path


def _check_storage(output):
    workspace = next(
        (path for path in output.parents if path.name == "development" and path.parent.name == ".dv-platform"), output
    )
    allocated = sum(
        getattr(path.stat(), "st_blocks", 0) * 512 or path.stat().st_size
        for path in workspace.rglob("*")
        if path.is_file()
    )
    if allocated >= 10 * 1024**3:
        raise ValueError("physical development workspace exhausted its 10 GiB storage budget")


def _retain_decisions(config, output, record, index, decisions):
    destination = output / "decisions"
    destination.mkdir(mode=0o700, exist_ok=True)
    for number, decision in enumerate(decisions, 1):
        source = decision.run_record_path
        if source is None or source.is_symlink() or not source.resolve().is_relative_to(config.work_dir.resolve()):
            raise ValueError("specialist decision has no contained provenance receipt")
        payload = read_document(source)
        expected = {
            "purpose": "physical_design",
            **{
                name: getattr(decision, name)
                for name in ("status", "attempts", "context_hash", "prompt_hash", "proposal_hash", "run_id")
            },
        }
        if any(payload.get(name) != value for name, value in expected.items()):
            raise ValueError("specialist provenance receipt disagrees with its decision")
        receipt = destination / f"round-{index}-{number}.json"
        shutil.copyfile(source, receipt)
        record["model_call_count"] += decision.attempts
        record["model_accepted_responses"] += int(decision.status == "accepted")
        record["decisions"].append(
            {
                "round": index,
                "status": decision.status,
                "attempts": decision.attempts,
                "fallback_reason": decision.fallback_reason,
                "receipt": str(receipt.relative_to(output)),
                "receipt_sha256": file_digest(receipt),
            }
        )


def _validate_finalist(output, step, record):
    from dv_platform.enterprise.agent_validation import validate_finalist

    validation = validate_finalist(Path(step["project"]), Path(step["analysis_path"]), output / "validation")
    step.update(
        logical_equivalence=validation["logical_equivalence"], independent_layout=validation["independent_layout"]
    )
    record.update(
        status="validated_improvement" if validation["passed"] else "closed_validation_failed",
        stop_reason="native_closure",
        logical_equivalence=validation["logical_equivalence"],
        independent_layout=validation["independent_layout"],
        accepted=validation["passed"],
        validation=validation,
    )
