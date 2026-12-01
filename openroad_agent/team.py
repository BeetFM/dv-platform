import json
import re
import uuid
from pathlib import Path

from .config import AgentError, BudgetExhausted, PARAMETERS, REPAIRS, STAGES, canonical
from .models import ModelClient
from .native import verify_artifacts
from .orchestrator import stage_failures
from .relocation import profile_bounds, relocation_context
from .team_collective import goal_for
from .team_evidence import approved_evidence
from .team_incumbent import select_collective
from .team_planning import assign_stage, complete_stage
from .team_profiles import FOCI, profile_keys, validate_trial_profile
from .team_prompts import SELECT_SYSTEM, TEAM_SYSTEM
from .team_protocol import (agreement, common_trends, trend_id, validate_ballot,
                            validate_diversity, validate_proposal)
from .worker import Worker, report_summary


class CooperativeStage:
    def __init__(self, flow, baseline, settings, environment=None, stage="placement", client=None):
        self.flow, self.graph, self.baseline = flow, flow.graph, baseline
        settings = {"worker_context_bytes": 32000, **settings}
        self.settings, self.stage = settings, stage
        if flow.project.data["limits"]["worker_trials"] != 3:
            raise AgentError("Cooperative stages require three trials per worker")
        if stage not in STAGES or not any(bounds[2] == stage for bounds in PARAMETERS.values()):
            raise AgentError("Assign a stage with local controls: floorplan, placement or CTS")
        self.manager_id = self.graph.put("agent", {"id": uuid.uuid4().hex, "role": "manager", "model": settings["manager"]})
        self.graph.link(flow.run_node, "manager", self.manager_id)
        self.graph.link(flow.run_node, "compares_to", baseline["result_id"])
        self.client = client or ModelClient(settings, environment, self.graph, flow.run_node)
        self.workers, self.records, self.consensuses, self.broadcasts = [], [], [], []
        self.sources = {baseline["checkpoints"][stage]["node_id"]: baseline["checkpoints"][stage]}
        self.collective = baseline["checkpoints"][stage]
        self.collective_decisions, self.brainstorm = [], []
        self.seen, self.catalog, self.reflections = set(), {}, []
        self.instructions = ""
        self.last_feedback = []
        self.completed_rounds = 0
        self.profiles, self.last_consensus = [], None
        self.evidence, self.approved, self.next_plan = None, None, None
        self.validation_started = False
        self.prior_evidence = approved_evidence(self.graph, flow.project_id)

    def close(self, reason):
        for worker in self.workers:
            if worker.active:
                worker.kill(self.graph, reason)

    def remaining(self):
        usage = self.client.usage()
        return {"native_trials": self.flow.project.data["limits"]["max_stage_runs"] - len(self.records),
                "model_calls": self.settings["max_calls"] - usage["calls"],
                "model_tokens": self.settings["max_total_tokens"] - usage["total_tokens"]}

    def common(self):
        return {"stage": self.stage, "targets": self.flow.project.data["targets"],
                "timing_constraints": self.flow.project.path(self.flow.project.data["sdc"]).read_text(),
                "common_parameters": self.flow.current,
                "stage_parameters": {key: bounds[:2] for key, bounds in PARAMETERS.items() if bounds[2] == self.stage},
                "profile_parameters": profile_bounds(self.stage),
                "relocation": relocation_context(self.collective, self.stage),
                "repair_operations": REPAIRS.get(self.stage, ()), "worker_count": 3, "trials_per_worker": 3,
                "baseline_report": self.collective["node_id"], "baseline_metrics": self.collective["metrics"],
                "original_baseline_report": self.baseline["checkpoints"][self.stage]["node_id"],
                "collective_goal": goal_for(self.collective, self.flow.project.data["targets"]),
                "shared_brainstorm": self.brainstorm,
                "idea_foci": FOCI, "assigned_profiles": self.profiles,
                "previous_round_decision": self.last_consensus,
                "remaining_budget": self.remaining()}

    def compact_report(self, record, latest):
        report = record["report"]
        metrics = report["metrics"] or {}
        return {"id": report["node_id"], "worker": record["worker"], "round": record["round"],
                "base_report": record["proposal"]["base_report"],
                "operation": report["operation"], "repairs": report["repairs"],
                **({"relocation": report["relocation"], "relocation_result": report["relocation_result"]} if report["operation"] == "relocate" else {}),
                "parameters": {key: value for key, value in report["parameters"].items() if PARAMETERS[key][2] == self.stage},
                "idea": record["proposal"]["idea"], "success": report["success"], "error": report["error"],
                "metrics": {key: metrics[key] for key in ("setup_slack_ns", "hold_slack_ns", "tns_ns", "cell_area_um2") if key in metrics},
                "diagnostics": report_summary(report)["diagnostics"] if latest else []}

    def broadcast(self, round_number):
        data = {"run": self.flow.id, "stage": self.stage, "round": round_number,
                "round_baseline": self.collective["node_id"],
                "reports": [self.compact_report(record, record["round"] == round_number) for record in self.records]}
        node = self.graph.put("team_broadcast", data)
        self.graph.link(self.flow.run_node, "broadcast", node)
        for worker in self.workers:
            self.graph.link(node, "available_to", worker.node_id)
        for record in self.records:
            self.graph.link(node, "evidence", record["report"]["node_id"])
        self.broadcasts.append(node)
        print(f"Team broadcast round {round_number}: {len(self.records)} measured trials", flush=True)
        return {"id": node, "data": data}

    def manager_context(self):
        return {**self.common(), "reports": [self.compact_report(record, False) for record in self.records],
                "baseline_flow_metrics": {stage: report["metrics"] for stage, report in self.baseline["checkpoints"].items()},
                "common_trends": list(self.catalog.values()), "peer_reflections": self.reflections,
                "completed_rounds": self.completed_rounds, "instructions": self.instructions,
                "last_peer_feedback": self.last_feedback, "prior_validated_evidence": self.prior_evidence}

    def batch(self, task, round_number, broadcast, worker_indexes=None, **extra):
        shared = {**self.common(), "task": task, "round": round_number, "broadcast": broadcast["id"],
                  "shared": broadcast["data"], "instructions": self.instructions,
                  "available_sources": [self.collective["node_id"]], **extra}
        perspectives = ("Timing and setup repair", "Legalization, whitespace and hold", "Area and electrical repair")
        indexes = list(range(3)) if worker_indexes is None else worker_indexes
        contexts = [{**shared, "worker": index + 1, "perspective": perspectives[index]} for index in indexes]
        reserve = max(12000, len(canonical(self.manager_context()).encode()) + len(SELECT_SYSTEM.encode())
                      + self.settings["manager_output_tokens"] + 2000)
        replies = self.client.ask_many("worker", TEAM_SYSTEM, contexts,
                                       [self.workers[index].node_id for index in indexes], reserve_tokens=reserve, reserve_calls=2)
        for index, reply in zip(indexes, replies):
            worker = self.workers[index]
            if reply.get("broadcast") == broadcast["id"]:
                self.graph.link(broadcast["id"], "delivered_to", worker.node_id)
                self.graph.link(worker.node_id, "received", broadcast["id"])
        return replies

    def experiment_key(self, proposal):
        if proposal["operation"] == "run":
            return proposal["signature"]
        source = self.sources[proposal["source"]]
        hashes = {Path(item["path"]).name: item["sha256"] for item in source["artifacts"]
                  if Path(item["path"]).name in ("design.odb", "design.sdc")}
        return canonical([proposal["signature"], hashes])

    def agree_round(self, round_number, broadcast):
        feedback = []
        raw, proposals, pending = [None] * 3, [None] * 3, list(range(3))
        report_owners = {record["report"]["node_id"]: str(record["worker"]) for record in self.records}
        for revision in range(3):
            reserved = [{"worker": index + 1, **{key: proposal[key] for key in
                         ("operation", "parameters", "repairs", "source", "idea", "profile", "base_report", "goal")},
                         **({"relocation": proposal["relocation"]} if proposal["operation"] == "relocate" else {})}
                        for index, proposal in enumerate(proposals) if proposal is not None and index not in pending]
            replies = self.batch("propose", round_number, broadcast, worker_indexes=pending,
                                 peer_feedback=feedback, reserved_experiments=reserved) if pending else []
            errors = {}
            for index, value in zip(pending, replies):
                raw[index] = value
                try:
                    core = {key: item for key, item in value.items() if key not in ("profile", "base_report", "goal")} if isinstance(value, dict) else value
                    proposal = validate_proposal(core, round_number, broadcast["id"], self.stage,
                                                 self.flow.current, self.flow.checkpoints, self.sources, report_owners)
                    goal = goal_for(self.collective, self.flow.project.data["targets"])
                    if value.get("base_report") != self.collective["node_id"]:
                        raise AgentError(f"base_report must exactly equal the collective baseline {self.collective['node_id']}")
                    if value.get("goal") != {key: goal[key] for key in ("metric", "direction")}:
                        raise AgentError("Every worker must target the collective improvement goal")
                    if proposal["operation"] in ("repair", "relocate") and proposal["source"] != self.collective["node_id"]:
                        raise AgentError("Incremental repairs must start from the collective baseline checkpoint")
                    proposal.update(base_report=self.collective["node_id"], goal=goal,
                        changes={key: val for key, val in proposal["parameters"].items()
                                 if val != self.collective["parameters"][key]} if proposal["operation"] == "run" else {})
                    proposal["profile"] = validate_trial_profile(value.get("profile"), self.stage, self.flow.current,
                        proposal["parameters"], {key: self.profiles[index][key] for key in ("worker", "thresholds", "idea_mix")},
                        self.last_consensus, broadcast["data"]["reports"], index + 1, proposal.get("relocation"))
                    if self.experiment_key(proposal) in self.seen:
                        raise AgentError("A proposed experiment repeats an already measured configuration/input")
                    proposals[index] = proposal
                except AgentError as error:
                    proposals[index] = None
                    errors[index] = str(error)
            experiments, ideas, thresholds, mixes = {}, {}, {}, {}
            for index in [i for i in range(3) if i not in pending] + pending:
                proposal = proposals[index]
                if proposal is None:
                    continue
                idea = " ".join(re.findall(r"[a-z0-9]+", proposal["idea"].casefold()))
                threshold, mix = profile_keys(proposal["profile"])
                owner = experiments.get(proposal["signature"], ideas.get(idea, thresholds.get(threshold, mixes.get(mix))))
                if owner is not None:
                    errors[index] = f"Worker {owner + 1} retains this experiment, thresholds or idea mix; choose a distinct worthwhile attempt"
                    proposals[index] = None
                else:
                    experiments[proposal["signature"]], ideas[idea] = index, index
                    thresholds[threshold], mixes[mix] = index, index
            if not errors:
                try:
                    validate_diversity(proposals)
                except AgentError as error:
                    errors = {index: str(error) for index in range(3)}
            if errors:
                pending = sorted(errors)
                feedback = [{"validation_errors": [{"worker": index + 1, "error": errors[index]} for index in pending],
                             "proposals": [{"worker": index + 1, "proposal": value} for index, value in enumerate(raw)]}]
                self.record_exchange(round_number, revision, broadcast, feedback)
                continue
            proposal_nodes, trends = [], {}
            for index, proposal in enumerate(proposals):
                node = self.graph.put("team_proposal", {"run": self.flow.id, "worker": self.workers[index].node_id,
                                      "round": round_number, "revision": revision, "broadcast": broadcast["id"], "proposal": proposal})
                self.graph.link(self.workers[index].node_id, "proposed", node)
                self.graph.link(node, "uses", broadcast["id"])
                self.graph.link(node, "base_report", proposal["base_report"])
                proposal_nodes.append({"id": node, "worker": index + 1, **{key: value for key, value in proposal.items() if key != "signature"}})
                for trend in proposal["trends"]:
                    trend_node = self.graph.put("team_trend", trend)
                    trends[trend_id(trend)] = {"id": trend_node, **trend}
                    for evidence in trend["evidence"]:
                        self.graph.link(trend_node, "evidence", evidence)
            ids = [node["id"] for node in proposal_nodes]
            votes = self.batch("review", round_number, broadcast, proposals=proposal_nodes, trend_catalog=list(trends.values()))
            try:
                ballots = [validate_ballot(value, round_number, broadcast["id"], ids, trends) for value in votes]
            except AgentError as error:
                feedback = [{"validation_error": str(error), "proposals": proposal_nodes, "reviews": votes}]
                pending = []
                self.record_exchange(round_number, revision, broadcast, feedback)
                continue
            ballot_ids = []
            for index, ballot in enumerate(ballots):
                node = self.graph.put("team_ballot", {"worker": self.workers[index].node_id, "round": round_number,
                                      "revision": revision, "broadcast": broadcast["id"], "proposals": ids, **ballot})
                self.graph.link(self.workers[index].node_id, "reviewed", node)
                for proposal_id in ids:
                    self.graph.link(node, "reviewed", proposal_id)
                ballot_ids.append(node)
            accepted = agreement(ids, ballots)
            consensus = self.graph.put("team_consensus", {"run": self.flow.id, "round": round_number,
                                       "revision": revision, "broadcast": broadcast["id"], "proposals": ids, "ballots": ballot_ids,
                                       "unanimous": accepted, "common_trends": common_trends(ballots)})
            self.graph.link(self.flow.run_node, "consensus", consensus)
            for ballot in ballot_ids:
                self.graph.link(consensus, "evidence", ballot)
            self.consensuses.append(consensus)
            if accepted:
                self.last_feedback = []
                self.catalog = {key: trends[key] for key in common_trends(ballots)}
                print(f"Team round {round_number}: three distinct proposals unanimously endorsed", flush=True)
                return list(zip(proposals, ids)), consensus
            feedback = [{"proposals": proposal_nodes, "reviews": ballots}]
            pending = [index for index, proposal_id in enumerate(ids)
                       if any(proposal_id not in ballot["worthwhile"] for ballot in ballots)]
            if not pending:
                pending = list(range(3))
            for index in pending:
                proposals[index] = None
            self.record_exchange(round_number, revision, broadcast, feedback)
        raise AgentError("The three workers did not agree after two targeted corrections")

    def record_exchange(self, round_number, revision, broadcast, feedback):
        self.last_feedback = feedback
        node = self.graph.put("team_disagreement", {"run": self.flow.id, "round": round_number,
                              "revision": revision, "broadcast": broadcast["id"], "feedback": feedback})
        self.graph.link(self.flow.run_node, "disagreed", node)
        for worker in self.workers:
            self.graph.link(node, "available_to", worker.node_id)

    def execute_round(self, round_number, approved, consensus):
        if self.remaining()["native_trials"] < 3:
            raise BudgetExhausted("A complete three-agent native round does not fit the remaining trial budget")
        for index, (proposal, proposal_id) in enumerate(approved):
            if proposal["base_report"] != self.collective["node_id"]:
                raise AgentError("The shared baseline changed after peer approval")
            self.flow._verify_stage_source(self.collective, self.stage)
            source = self.sources.get(proposal["source"]) if proposal["source"] else None
            branch = self.flow.fork(self.stage, source)
            self.graph.link(self.flow.run_node, "branch", branch.run_node)
            self.graph.link(branch.run_node, "approved_by", consensus)
            self.graph.link(branch.run_node, "derived_from", self.collective["node_id"])
            reason = proposal["idea"] + ": " + proposal["assessment"]["expected_effect"]
            report = branch.execute(self.stage, proposal["parameters"] if proposal["operation"] == "run" else {},
                                    self.workers[index].node_id, reason, operation=proposal["operation"],
                                    repairs=proposal["repairs"] if proposal["operation"] == "repair" else None,
                                    relocation=proposal.get("relocation"))
            self.graph.link(report["node_id"], "motivated_by", proposal_id)
            self.graph.link(report["node_id"], "derived_from", self.collective["node_id"])
            self.graph.link(self.flow.run_node, "trial", report["node_id"])
            self.graph.link(branch.run_node, "finished_trial", report["node_id"])
            (branch.folder / "trial.json").write_text(json.dumps(report, indent=2) + "\n")
            self.records.append({"worker": index + 1, "round": round_number, "proposal": proposal, "report": report})
            self.sources[report["node_id"]] = report
            self.seen.add(self.experiment_key(proposal))
            verify_artifacts(self.flow.synthesis)
            for checkpoint in self.flow.checkpoints.values():
                verify_artifacts(checkpoint)
            if source:
                verify_artifacts(source)
            verify_artifacts(self.collective)
        self.completed_rounds = round_number
        self.profiles = [proposal["profile"] for proposal, _ in approved]

    def finish(self, status, reason=None, decision=None):
        self.close(reason or "Assigned-stage experiment finished")
        result = self.flow.finish(status, self.client.usage(), error=reason)
        outcome = {"run": self.flow.id, "result_id": result["result_id"], "stage": self.stage,
                   "status": status, "complete_asic_flow": False, "completed_rounds": self.completed_rounds,
                   "workers": [worker.node_id for worker in self.workers],
                   "trials_per_worker": {str(index): sum(record["worker"] == index for record in self.records) for index in range(1, 4)},
                   "native_trials": len(self.records), "broadcasts": self.broadcasts, "consensuses": self.consensuses,
                   "collective_report": self.collective["node_id"], "collective_decisions": self.collective_decisions,
                   "common_trends": list(self.catalog.values()), "peer_reflections": self.reflections,
                   "manager_decision": decision, "model_usage": self.client.usage(), "error": reason}
        outcome["evidence_file"] = self.evidence.file if self.evidence else None
        outcome["validated_evidence"] = self.approved["id"] if self.approved else None
        outcome["next_run_plan"] = self.next_plan
        selected = self.flow.checkpoints.get(self.stage)
        outcome["selected_report"] = selected["node_id"] if selected else None
        outcome["selected_metrics"] = selected["metrics"] if selected else None
        outcome["stage_goal_failures"] = stage_failures(selected, self.flow.project.data["targets"]) if selected else ["No selected stage result"]
        outcome["next_stage"] = self.flow.next_stage()
        node = self.graph.put("cooperative_outcome", outcome)
        self.graph.link(self.flow.run_node, "cooperative_outcome", node)
        (self.flow.folder / "team.json").write_text(json.dumps({"outcome_id": node, **outcome}, indent=2) + "\n")
        return {**result, "team_summary": outcome}

    def run(self):
        try:
            self.flow.current = dict(self.baseline["parameters"])
            self.seen.add(canonical({"operation": "run", "parameters": self.collective["parameters"], "repairs": []}))
            self.flow.synthesis = self.baseline["synthesis"]
            self.flow.netlist = Path(next(item["path"] for item in self.flow.synthesis["artifacts"] if Path(item["path"]).name == "design.v"))
            verify_artifacts(self.flow.synthesis)
            self.flow.checkpoints = {name: report for name, report in self.baseline["checkpoints"].items()
                                     if STAGES.index(name) < STAGES.index(self.stage)}
            synthesis = self.graph.children(self.baseline["run_node"], "synthesized")[-1]["id"]
            self.graph.link(self.flow.run_node, "synthesized", synthesis)
            for report in self.flow.checkpoints.values():
                verify_artifacts(report)
                self.graph.link(self.flow.run_node, "seeded", report["node_id"])
            assign_stage(self)
            self.workers = [Worker(self.graph, self.flow.run_node, self.manager_id, self.instructions, self.settings["worker"]) for _ in range(3)]
            broadcast = self.broadcast(0)
            for round_number in range(1, 4):
                if self.remaining()["native_trials"] < 3:
                    raise BudgetExhausted("A complete three-agent native round does not fit the remaining trial budget")
                approved, consensus = self.agree_round(round_number, broadcast)
                self.execute_round(round_number, approved, consensus)
                broadcast = self.broadcast(round_number)
                select_collective(self, round_number, broadcast)
            return complete_stage(self)
        except (AgentError, OSError) as error:
            try:
                if len(self.workers) == 3 and self.records and not self.validation_started:
                    return complete_stage(self, interruption=str(error))
            except (AgentError, OSError):
                pass
            return self.finish("incomplete", str(error))
