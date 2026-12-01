from .config import AgentError, STAGES, canonical, parameters
from .team_collective import best_candidate, goal_for, validate_baseline_vote


def verify_collective(graph, packet, checked_node):
    node = lambda node_id: checked_node(graph, node_id)
    baseline = node(packet["baseline"])["data"]
    state = packet["collective"]
    incumbent = baseline["checkpoints"][packet["stage"]]
    if state["initial"] != incumbent["node_id"]:
        raise AgentError("Collective search changed its original baseline")
    decisions = graph.children(packet["run_node"], "collective_baseline")
    if [item["id"] for item in decisions] != state["decisions"]:
        raise AgentError("Collective baseline decisions differ from the source of truth")
    by_round = {}
    for item in decisions:
        data = node(item["id"])["data"]
        if data["round"] in by_round or data["round"] > packet["completed_rounds"]:
            raise AgentError("Repeated or premature collective baseline decision")
        by_round[data["round"]] = {"id": item["id"], **data}
    predecessor = baseline["checkpoints"].get(STAGES[STAGES.index(packet["stage"]) - 1]) if packet["stage"] != "floorplan" else None
    upstream = predecessor["node_id"] if predecessor else None
    previous_decision = None
    brainstorm = []
    all_reports = []
    rounds = sorted({row["round"] for row in packet["trials"]})
    for round_number in rounds:
        if round_number != 1 and round_number - 1 not in by_round:
            raise AgentError("A native round ran without a shared incumbent decision")
        reports = []
        for row in (row for row in packet["trials"] if row["round"] == round_number):
            proposal = node(row["proposal"])["data"]["proposal"]
            report = {"node_id": row["report"], **node(row["report"])["data"]}
            goal = goal_for(incumbent, packet["targets"])
            if (row["base_report"] != incumbent["node_id"] or proposal["base_report"] != row["base_report"] or
                    row["goal"] != goal or proposal["goal"] != goal or row["changes"] != proposal["changes"] or
                    row["profile"]["based_on"] != previous_decision):
                raise AgentError("A trial did not improve the agreed collective baseline")
            derived = graph.children(row["report"], "derived_from")
            if [item["id"] for item in derived] != [incumbent["node_id"]]:
                raise AgentError("Trial lost its collective baseline provenance")
            if row["operation"] in ("repair", "relocate"):
                if row["changes"] or proposal["source"] != incumbent["node_id"] or report["predecessor"] != incumbent["node_id"]:
                    raise AgentError("A repair did not fork the collective checkpoint")
                expected = incumbent["parameters"]
            else:
                expected = parameters(row["changes"], incumbent["parameters"])
                if not row["changes"] or report["predecessor"] != upstream:
                    raise AgentError("A stage rerun lost its fixed upstream checkpoint")
            if canonical(row["parameters"]) != canonical(expected):
                raise AgentError("A candidate discarded unchanged incumbent settings")
            reports.append(report)
        all_reports.extend(reports)
        decision = by_round.get(round_number)
        if decision is None:
            continue
        best = best_candidate(incumbent, reports, packet["targets"])
        if (decision["run"] != packet["run"] or decision["stage"] != packet["stage"] or
                decision["previous"] != incumbent["node_id"] or decision["selected"] != best["node_id"] or
                decision["goal"] != goal_for(best, packet["targets"]) or not decision["unanimous"]):
            raise AgentError("Collective baseline regressed or selected an unmeasured candidate")
        shared = node(decision["broadcast"])["data"]
        if shared["run"] != packet["run"] or shared["round"] != round_number:
            raise AgentError("Collective baseline used a stale broadcast")
        votes = decision["votes"]
        if len(votes) != 3 or {vote["agent"] for vote in votes} != set(packet["workers"]):
            raise AgentError("Collective baseline needs three distinct Luna votes")
        for vote in votes:
            checked = validate_baseline_vote(vote["decision"], round_number, decision["broadcast"], best["node_id"])
            call = node(vote["call"])["data"]
            if (call.get("agent") != vote["agent"] or call.get("role") != "worker" or
                    call.get("model") != node(vote["agent"])["data"]["model"] or
                    canonical(call.get("decision")) != canonical(checked)):
                raise AgentError("Collective baseline vote differs from its model audit")
        incumbent, previous_decision = best, decision["id"]
        brainstorm = [{"worker": packet["workers"].index(vote["agent"]) + 1, "ideas": vote["decision"]["ideas"]}
                      for vote in votes]
    best = best_candidate(incumbent, all_reports, packet["targets"])
    if state["incumbent"] != incumbent["node_id"] or state["best_measured"] != best["node_id"]:
        raise AgentError("Stage summary changed the retained or best measured candidate")
    if state["brainstorm"] != brainstorm:
        raise AgentError("Shared brainstorming differs from the three Luna selections")
