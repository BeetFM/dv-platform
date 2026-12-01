import json

from .config import AgentError, PARAMETERS, canonical, validate_stage
from .orchestrator import stage_failures, text_field
from .team_evidence import StageEvidence, verify_approval
from .team_prompts import ASSIGN_SYSTEM, SELECT_SYSTEM
from .team_profiles import FOCI, validate_profiles
from .relocation import profile_bounds
from .team_collective import best_candidate


def assign_stage(team):
    feedback = {}
    for revision in range(2):
        value = team.client.ask("manager", ASSIGN_SYSTEM,
                               {**team.manager_context(), "task": "assign", **feedback}, team.manager_id)
        errors, fields = [], {}
        if value.keys() != {"action", "instructions", "reason", "profiles"} or value.get("action") != "assign":
            errors.append("Return action=assign with only instructions, reason and profiles")
        else:
            for name, limit in (("instructions", 1200), ("reason", 800)):
                try:
                    fields[name] = text_field(value, name, limit)
                except AgentError as error:
                    errors.append(str(error))
            try:
                profiles = validate_profiles(value["profiles"], team.stage, team.flow.current)
            except AgentError as error:
                errors.append(str(error))
        if not errors:
            team.instructions, team.profiles = fields["instructions"], profiles
            return
        node = team.graph.put("team_assignment_rejection", {"run": team.flow.id, "revision": revision,
                              "errors": errors, "assignment": value})
        team.graph.link(team.flow.run_node, "assignment_rejection", node)
        feedback = {"assignment_feedback": errors, "previous_assignment": value}
    raise AgentError("Sol assignment remained invalid after one targeted correction: " + "; ".join(errors))


def validate_next_run(value, evidence_id, current, checkpoints):
    fields = {"stage", "parameters", "instructions", "profiles", "evidence"}
    if not isinstance(value, dict) or value.keys() != fields or value["evidence"] != evidence_id:
        raise AgentError("Next run must cite the validated stage evidence")
    if value["stage"] not in ("floorplan", "placement", "cts"):
        raise AgentError("Next multicandidate run needs an assigned stage with local controls")
    updated = validate_stage(value["stage"], value["parameters"], current, checkpoints)
    text_field(value, "instructions", 1200)
    profiles = validate_profiles(value["profiles"], value["stage"], updated)
    return {**value, "profiles": profiles}


def save_next_run(flow, evidence, manager, workers, plan):
    approved = flow.graph.node(evidence)["data"]
    verify_approval(flow.graph, approved)
    if any(worker.active or not flow.graph.children(worker.node_id, "revoked") for worker in workers):
        raise AgentError("Retire all Luna workers before planning another run")
    call = flow.graph.children(manager, "called")[-1]
    parameter_base = call["data"]["decision"].get("report", approved["packet"]["collective"]["best_measured"])
    data = {**plan, "run": flow.id, "project": flow.project_id, "manager_call": call["id"],
            "parameter_base": parameter_base,
            "retired_workers": [worker.node_id for worker in workers]}
    node = flow.graph.put("multicandidate_plan", data)
    flow.graph.link(evidence, "next_run", node)
    flow.graph.link(flow.run_node, "next_run", node)
    (flow.folder / "next-run.json").write_text(json.dumps({"id": node, **data}, indent=2) + "\n")
    return node


def final_review(team, interruption=None):
    if not team.approved or any(worker.active or not team.graph.children(worker.node_id, "revoked") for worker in team.workers):
        raise AgentError("Planning requires validated evidence and retired Luna workers")
    node = team.graph.node(team.approved["id"])
    if (node["kind"] != "validated_stage_evidence" or
            canonical(node["data"]) != canonical({key: value for key, value in team.approved.items() if key != "id"}) or
            node["data"]["packet"]["run"] != team.flow.id):
        raise AgentError("Planning requires this run's promoted evidence")
    verify_approval(team.graph, team.approved)
    packet = team.approved["packet"]
    context = {"task": "select", "interruption": interruption, "stage": team.stage,
               "best_measured_report": packet["collective"]["best_measured"],
               "validated_evidence": {"id": team.approved["id"], "file": team.approved["file"], "packet": packet,
                                      "common_trends": team.approved["common_trends"], "peer_reflections": team.reflections},
               "retired_workers": [worker.node_id for worker in team.workers],
               "stage_controls": {name: bounds for name, bounds in PARAMETERS.items()},
               "profile_parameters": {stage: profile_bounds(stage) for stage in ("floorplan", "placement", "cts")},
               "idea_foci": FOCI,
               "remaining_budget": team.remaining()}
    decision = team.client.ask("manager", SELECT_SYSTEM, context, team.manager_id)
    verify_approval(team.graph, team.approved)
    text_field(decision, "reason", 1200)
    action = decision.get("action")
    if action == "select" and decision.keys() == {"action", "report", "reason", "next_run"}:
        report = team.sources.get(decision["report"])
        if report is None or not report["success"]:
            raise AgentError("Sol must select a successful report from this team experiment")
        if report["node_id"] != packet["collective"]["best_measured"]:
            raise AgentError("Sol must preserve the best measured candidate")
        if team.stage == "detailed_route" and stage_failures(report, team.flow.project.data["targets"]):
            raise AgentError("Sol cannot select failing final gates")
        plan = validate_next_run(decision["next_run"], team.approved["id"], report["parameters"],
                                 {**team.flow.checkpoints, team.stage: report})
        team.flow.adopt(report)
        team.next_plan = save_next_run(team.flow, team.approved["id"], team.manager_id, team.workers, plan)
        return team.finish("stage_complete" if team.completed_rounds == 3 and not interruption else "incomplete",
                           reason=interruption, decision=decision)
    if action == "revise" and decision.keys() == {"action", "stage", "parameters", "instructions", "profiles", "evidence", "reason"}:
        base = team.sources[packet["collective"]["best_measured"]]
        plan = validate_next_run({key: value for key, value in decision.items() if key not in ("action", "reason")},
                                 team.approved["id"], base["parameters"], team.flow.checkpoints)
        updated = validate_stage(decision["stage"], decision["parameters"], base["parameters"], team.flow.checkpoints)
        text_field(decision, "instructions", 2400)
        team.flow.invalidate(decision["stage"])
        team.flow.current = updated
        team.next_plan = save_next_run(team.flow, team.approved["id"], team.manager_id, team.workers, plan)
        return team.finish("incomplete", decision["reason"], decision)
    if action == "stop" and decision.keys() == {"action", "reason", "evidence"} and decision["evidence"] == team.approved["id"]:
        return team.finish("incomplete", decision["reason"], decision)
    raise AgentError("Invalid cooperative-stage manager decision")

def complete_stage(team, interruption=None):
    team.validation_started = True
    last = team.graph.node(team.broadcasts[-1])["data"] if team.broadcasts else None
    if last is None or len(last["reports"]) != len(team.records):
        team.broadcast(team.completed_rounds)
    team.evidence = StageEvidence(team.flow, team.baseline, team.stage, team.workers, team.manager_id,
        team.records, team.consensuses, list(team.catalog.values()), team.completed_rounds, interruption,
        {"initial": team.baseline["checkpoints"][team.stage]["node_id"], "incumbent": team.collective["node_id"],
         "decisions": team.collective_decisions, "brainstorm": team.brainstorm,
         "best_measured": best_candidate(team.collective, [record["report"] for record in team.records],
                                          team.flow.project.data["targets"])["node_id"]})
    team.approved = team.evidence.certify(team.client, team.workers)
    team.catalog = {trend["id"]: trend for trend in team.approved["common_trends"]}
    team.reflections = [receipt["decision"] for receipt in team.approved["worker_reviews"]]
    team.close("Stage evidence validated; retiring workers before Sol plans the next run")
    return final_review(team, interruption)

