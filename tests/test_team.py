import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from openroad_agent.config import Project, STAGES, canonical
from openroad_agent.graph import Graph
from openroad_agent.native import NativeFlow, verify_artifacts
from openroad_agent.team import CooperativeStage
from tests.support import ModelServer
from tests.test_core import ROOT, mock_native, settings


def profiles(stage="placement"):
    bounds = ({"density": [0.30, 0.50]}, {"padding": [0, 4]}, {"density": [0.50, 0.80]})
    if stage == "cts":
        bounds = ({"repair_hold": [False, False]}, {"repair_hold": [False, True]}, {"repair_hold": [True, True]})
    mixes = (["setup", "wirelength"], ["hold", "legalization"], ["area", "electrical"])
    return [{"worker": i + 1, "thresholds": bounds[i], "idea_mix": mixes[i]} for i in range(3)]


class TeamPolicy:
    def __init__(self, dissent=False, duplicate=False, recover_once=False, collide_once=False):
        self.contexts, self.reviewed = [], {}
        self.dissent, self.duplicate = dissent, duplicate
        self.recover_once = recover_once
        self.collide_once = collide_once
        self.lock = threading.Lock()
        self.barrier = threading.Barrier(3)

    def __call__(self, payload):
        context = json.loads(payload["messages"][-1]["content"])
        with self.lock:
            self.contexts.append(context)
        task = context["task"]
        if task == "assign":
            return {"action": "assign", "profiles": profiles(), "instructions": "Compare timing, whitespace and electrical tradeoffs using distinct experiments.", "reason": "Exercise cooperative stage trials"}
        if task == "select_baseline":
            return {"action": "select_baseline", "round": context["round"], "broadcast": context["broadcast"],
                    "report": context["best_measured_report"],
                    "ideas": ["Refine density around the shared incumbent to improve setup.",
                              "Repair the incumbent's critical paths while preserving hold and area."],
                    "reason": "Retain the best measured candidate, including the incumbent when the round regresses"}
        if task == "validate_evidence":
            result = {"action": "validate_evidence", "sha256": context["sha256"], "approved": True,
                      "issues": [], "endorsed_trends": [t["id"] for t in context["packet"]["candidate_trends"]]}
            if context["role"] == "manager":
                return {**result, "reason": "The three workers reviewed the exact measured packet"}
            return {**result, "observation": "All measured trials and remaining violations are recorded.",
                    "recommendation": "Plan the next stage using verified evidence and retire this team."}
        if task == "select":
            evidence = context["validated_evidence"]
            if not evidence["packet"]["trials"]:
                return {"action": "stop", "evidence": evidence["id"], "reason": "No unanimously approved physical result is available"}
            return {"action": "select", "report": context["best_measured_report"],
                    "next_run": {"evidence": evidence["id"], "stage": "cts", "parameters": {},
                                 "instructions": "Use the validated placement evidence to investigate CTS setup and hold.", "profiles": profiles("cts")},
                    "reason": "Select the first successful measured candidate, preserving all other evidence"}
        index, round_number = context["worker"], context["round"]
        if task == "propose":
            if round_number == 1 and not context["peer_feedback"]:
                self.barrier.wait(timeout=8)
            changes = ({"density": 0.32 + 0.04 * round_number, "timing_driven": True} if index == 1 else
                       {"padding": (0, 2, 3)[round_number - 1]} if index == 2 else
                       {"repair_design": False, "density": 0.5 + 0.04 * round_number})
            if self.duplicate:
                changes = {"timing_driven": True}
            if self.collide_once and round_number == 2 and index == 2 and not context["peer_feedback"]:
                changes = {"density": 0.32 + 0.04 * round_number, "timing_driven": True}
            reports = context["shared"]["reports"]
            claim = "Successful and failed configurations are distinguished by native measurements" if any(not r["success"] for r in reports) else "Measured placements remain below the area budget"
            trends = [{"claim": claim, "evidence": [reports[0]["id"], reports[1]["id"]]}] if reports else []
            idea = ("Explore wirelength and timing", "Test legalization whitespace", "Measure electrical repair area")[index - 1]
            assigned = context["assigned_profiles"][index - 1]
            profile = {"thresholds": assigned["thresholds"], "idea_mix": assigned["idea_mix"],
                       "based_on": context["previous_round_decision"], "evidence": []}
            if reports:
                latest = [r for r in reports if r["round"] == max(item["round"] for item in reports)]
                profile["evidence"] = [next(r["id"] for r in latest if r["worker"] == index),
                                       next(r["id"] for r in latest if r["worker"] != index)]
            return {"action": "propose", "round": round_number, "broadcast": context["broadcast"],
                    "base_report": context["baseline_report"],
                    "goal": {key: context["collective_goal"][key] for key in ("metric", "direction")},
                    "operation": "run", "parameters": changes, "repairs": [], "source": None,
                    "profile": profile,
                    "idea": idea, "assessment": {"observation": "Prior measured evidence is shared by every worker.",
                    "hypothesis": idea, "expected_effect": "Measure the predicted timing/area tradeoff before accepting it."}, "trends": trends}
        if task == "review":
            with self.lock:
                self.reviewed.setdefault(round_number, set()).add(index)
            reject = self.dissent and index == 3
            if reject and self.recover_once:
                self.dissent = False
            return {"action": "review", "round": round_number, "broadcast": context["broadcast"],
                    "worthwhile": [] if reject else [p["id"] for p in context["proposals"]],
                    "diverse": not reject,
                    "endorsed_trends": [t["id"] for t in context["trend_catalog"]],
                    "reason": "The three proposals test different concrete settings and hypotheses"}
        raise AssertionError(f"Unexpected cooperative task: {task}")


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="team-unit-", dir=ROOT / ".dv-platform")
        self.state = Path(self.temp.name)
        self.project = Project(ROOT, "fixtures/counter/project.json")
        self.graph = Graph(self.state / "truth.sqlite3")
        self.project_id = self.graph.register(self.project, [])
        with patch("openroad_agent.native.run_process", side_effect=mock_native):
            baseline = NativeFlow(self.project, self.graph, self.project_id, self.state, "baseline")
            baseline.synthesize()
            for stage in STAGES:
                baseline.accept(baseline.execute(stage, {}))
            self.baseline = baseline.finish("completed")

    def tearDown(self):
        self.graph.close()
        self.temp.cleanup()

    def run_team(self, policy, fail_middle=False, optimum=None):
        physical = []

        def native(*args, **kwargs):
            env = args[4] if len(args) > 4 else kwargs.get("env")
            if env:
                round_number = len(physical) // 3 + 1
                self.assertEqual(policy.reviewed.get(round_number), {1, 2, 3})
                physical.append(Path(env["ORA_OUTPUT"]))
            result = mock_native(*args, **kwargs)
            if optimum is not None and env:
                path = Path(args[2]).parent / "metrics.json"
                metrics = json.loads(path.read_text())
                setup = (2.0 - 5 * abs(float(env["ORA_DENSITY"]) - optimum)
                         - 0.1 * abs(int(env["ORA_PADDING"]) - 1)
                         - 0.7 * (1 - int(env["ORA_TIMING_DRIVEN"]))
                         - 0.4 * (1 - int(env["ORA_REPAIR_DESIGN"])))
                metrics.update(setup_slack_ns=setup, tns_ns=min(setup, 0.0))
                path.write_text(json.dumps(metrics))
            return {**result, "returncode": 1} if fail_middle and len(physical) == 2 else result

        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "cooperate")
        with ModelServer(policy) as server, patch("openroad_agent.native.run_process", side_effect=native):
            controller = CooperativeStage(flow, self.baseline, {**settings(server.url), "max_total_tokens": 192000}, {"AGENT_API_KEY": "team-test-key", "SUBAGENT_API_KEY": "team-test-key"})
            result = controller.run()
        self.assertFalse(server.errors)
        return flow, controller, result, physical

    def test_three_agents_complete_three_rounds_with_peer_agreement_and_shared_evidence(self):
        policy = TeamPolicy()
        flow, controller, result, physical = self.run_team(policy)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(result["team_summary"]["trials_per_worker"], {"1": 3, "2": 3, "3": 3})
        self.assertEqual(len(physical), 9)
        self.assertEqual(len(set(physical)), 9)
        self.assertEqual(len(controller.workers), 3)
        self.assertTrue(all(not worker.active for worker in controller.workers))
        self.assertEqual(result["model_usage"]["calls"], 33)
        self.assertEqual(len(result["team_summary"]["common_trends"]), 1)
        broadcasts = self.graph.children(flow.run_node, "broadcast")
        self.assertEqual([len(node["data"]["reports"]) for node in broadcasts], [0, 3, 6, 9])
        for node in broadcasts:
            self.assertEqual(len(self.graph.children(node["id"], "delivered_to")), 3)
        for round_number in (1, 2, 3):
            contexts = [c for c in policy.contexts if c["task"] == "propose" and c["round"] == round_number]
            self.assertEqual(len(contexts), 3)
            self.assertEqual(len({canonical(c["shared"]) for c in contexts}), 1)
        self.assertEqual(flow.checkpoints["placement"]["node_id"], controller.collective["node_id"])
        self.assertEqual(flow.checkpoints["floorplan"]["node_id"], self.baseline["checkpoints"]["floorplan"]["node_id"])
        verify_artifacts(self.baseline["synthesis"])
        for report in self.baseline["checkpoints"].values():
            verify_artifacts(report)
        outcome = json.loads((flow.folder / "team.json").read_text())
        self.assertFalse(outcome["complete_asic_flow"])

    def test_one_dissent_blocks_all_native_trials_and_escalates(self):
        flow, _, result, physical = self.run_team(TeamPolicy(dissent=True))
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(physical)
        self.assertEqual(len(self.graph.children(flow.run_node, "consensus")), 3)
        self.assertTrue(all(not n["data"]["unanimous"] for n in self.graph.children(flow.run_node, "consensus")))

    def test_invalid_sol_assignment_reports_all_errors_then_continues_after_correction(self):
        class AssignmentPolicy(TeamPolicy):
            def __call__(self, payload):
                answer = super().__call__(payload)
                context = json.loads(payload["messages"][-1]["content"])
                if context["task"] == "assign" and "assignment_feedback" not in context:
                    answer["instructions"] = "x" * 1226
                    answer["profiles"][0]["thresholds"]["repair_hold"] = [True, True]
                return answer
        policy = AssignmentPolicy()
        flow, team, result, physical = self.run_team(policy)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        self.assertEqual(result["model_usage"]["calls"], 34)
        assignments = [context for context in policy.contexts if context["task"] == "assign"]
        self.assertEqual(len(assignments), 2)
        self.assertEqual(len(assignments[1]["assignment_feedback"]), 2)
        self.assertEqual(len(assignments[1]["previous_assignment"]["instructions"]), 1226)
        self.assertEqual(len(self.graph.children(flow.run_node, "assignment_rejection")), 1)
        self.assertEqual(len(team.workers), 3)

    def test_persistent_invalid_sol_assignment_is_bounded_before_worker_creation(self):
        class InvalidAssignment(TeamPolicy):
            def __call__(self, payload):
                answer = super().__call__(payload)
                answer["instructions"] = "x" * 1226
                return answer
        flow, team, result, physical = self.run_team(InvalidAssignment())
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["model_usage"]["calls"], 2)
        self.assertEqual(len(self.graph.children(flow.run_node, "assignment_rejection")), 2)
        self.assertFalse(physical)
        self.assertFalse(team.workers)

    def test_duplicate_experiments_do_not_reach_peer_approval_or_native_execution(self):
        flow, _, result, physical = self.run_team(TeamPolicy(duplicate=True))
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(physical)
        self.assertFalse(self.graph.children(flow.run_node, "consensus"))
        self.assertEqual(len(self.graph.children(flow.run_node, "disagreed")), 3)

    def test_two_targeted_profile_corrections_preserve_valid_peers_before_native_trials(self):
        class ProfilePolicy(TeamPolicy):
            def __init__(self):
                super().__init__()
                self.initial_proposals = 0

            def __call__(self, payload):
                answer = super().__call__(payload)
                context = json.loads(payload["messages"][-1]["content"])
                if context["task"] == "assign":
                    answer["profiles"][1]["thresholds"]["timing_driven"] = [True, True]
                if context["task"] == "propose" and context["worker"] == 2:
                    answer["profile"]["thresholds"]["timing_driven"] = [True, True]
                    if context["round"] == 1:
                        self.initial_proposals += 1
                        if self.initial_proposals == 2:
                            answer["profile"]["thresholds"]["timing_driven"] = [False, True]
                        elif self.initial_proposals == 3:
                            answer["parameters"]["timing_driven"] = True
                    else:
                        answer["parameters"]["timing_driven"] = True
                return answer
        policy = ProfilePolicy()
        _, _, result, physical = self.run_team(policy)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        self.assertEqual(result["model_usage"]["calls"], 35)
        proposals = [context for context in policy.contexts if context["task"] == "propose" and context["round"] == 1]
        self.assertEqual(sorted(context["worker"] for context in proposals), [1, 2, 2, 2, 3])
        for correction in (context for context in proposals if context["peer_feedback"]):
            self.assertEqual([peer["worker"] for peer in correction["reserved_experiments"]], [1, 3])

    def test_native_budget_stops_before_a_partial_three_agent_round(self):
        self.project.data["limits"]["max_stage_runs"] = 5
        _, _, result, physical = self.run_team(TeamPolicy())
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(len(physical), 3)
        self.assertEqual(result["team_summary"]["trials_per_worker"], {"1": 1, "2": 1, "3": 1})
        self.assertIn("complete three-agent native round", result["error"])

    def test_failed_branch_is_broadcast_and_does_not_damage_siblings_or_seed(self):
        flow, controller, result, physical = self.run_team(TeamPolicy(), fail_middle=True)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        failed = controller.records[1]["report"]
        self.assertFalse(failed["success"])
        first_broadcast = self.graph.children(flow.run_node, "broadcast")[1]
        self.assertEqual([r["success"] for r in first_broadcast["data"]["reports"]], [True, False, True])
        verify_artifacts(self.baseline["checkpoints"]["floorplan"])

    def test_revised_agreement_clears_stale_feedback_before_later_rounds(self):
        policy = TeamPolicy(dissent=True, recover_once=True)
        flow, _, result, physical = self.run_team(policy)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        consensuses = self.graph.children(flow.run_node, "consensus")
        self.assertEqual([node["data"]["unanimous"] for node in consensuses], [False, True, True, True])
        selection = next(context for context in policy.contexts if context["task"] == "select")
        self.assertNotIn("last_peer_feedback", selection)
        self.assertIsNone(selection["validated_evidence"]["packet"]["interruption"])
        self.assertIn("create_clock", selection["validated_evidence"]["packet"]["timing_constraints"])

    def test_duplicate_revision_targets_only_colliding_owner_and_retains_peers(self):
        policy = TeamPolicy(collide_once=True)
        _, _, result, physical = self.run_team(policy)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        self.assertEqual(result["model_usage"]["calls"], 34)
        contexts = [c for c in policy.contexts if c["task"] == "propose" and c["round"] == 2]
        self.assertEqual(sorted(c["worker"] for c in contexts), [1, 2, 2, 3])
        correction = next(c for c in contexts if c["peer_feedback"])
        self.assertEqual(correction["worker"], 2)
        self.assertEqual([p["worker"] for p in correction["reserved_experiments"]], [1, 3])
        self.assertEqual(correction["peer_feedback"][0]["validation_errors"][0]["worker"], 2)

    def test_luna1_round1_becomes_everyones_base_and_survives_a_worse_round2(self):
        policy = TeamPolicy()
        flow, controller, result, physical = self.run_team(policy, optimum=0.36)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        winner = controller.records[0]["report"]
        self.assertEqual(controller.collective["node_id"], winner["node_id"])
        for record in controller.records[3:]:
            self.assertEqual(record["proposal"]["base_report"], winner["node_id"])
            self.assertTrue(record["report"]["parameters"]["timing_driven"])
            self.assertEqual(record["proposal"]["goal"]["baseline"], winner["metrics"]["setup_slack_ns"])
        for round_number in (2, 3):
            contexts = [c for c in policy.contexts if c["task"] == "propose" and c["round"] == round_number]
            self.assertEqual({c["baseline_report"] for c in contexts}, {winner["node_id"]})
            self.assertTrue(all(len(c["shared_brainstorm"]) == 3 for c in contexts))
        self.assertEqual(flow.checkpoints["placement"]["node_id"], winner["node_id"])

    def test_round2_improvement_becomes_shared_round3_base(self):
        _, controller, result, _ = self.run_team(TeamPolicy(), optimum=0.4)
        self.assertEqual(result["status"], "stage_complete")
        first, improved = controller.records[0]["report"], controller.records[3]["report"]
        self.assertGreater(improved["metrics"]["setup_slack_ns"], first["metrics"]["setup_slack_ns"])
        self.assertTrue(all(record["proposal"]["base_report"] == improved["node_id"] for record in controller.records[6:]))

    def test_baseline_is_selected_when_all_new_candidates_tie_or_regress(self):
        flow, controller, result, _ = self.run_team(TeamPolicy())
        self.assertEqual(result["status"], "stage_complete")
        original = self.baseline["checkpoints"]["placement"]["node_id"]
        self.assertEqual(controller.collective["node_id"], original)
        self.assertEqual(flow.checkpoints["placement"]["node_id"], original)

    def test_noncollective_base_or_unrelated_goal_cannot_execute(self):
        class BadPolicy(TeamPolicy):
            bad_field = "base_report"

            def __call__(self, payload):
                value = super().__call__(payload)
                if value["action"] == "propose":
                    value[self.bad_field] = "another report" if self.bad_field == "base_report" else {"metric": "cell_area_um2", "direction": "decrease"}
                return value
        for field in ("base_report", "goal"):
            with self.subTest(field=field):
                policy = BadPolicy()
                policy.bad_field = field
                _, _, result, physical = self.run_team(policy)
                self.assertEqual(result["status"], "incomplete")
                self.assertFalse(physical)

    def test_failed_collective_vote_blocks_the_next_native_round(self):
        class RejectWinner(TeamPolicy):
            def __call__(self, payload):
                value = super().__call__(payload)
                context = json.loads(payload["messages"][-1]["content"])
                if value["action"] == "select_baseline" and context["worker"] == 3:
                    value["report"] = context["previous_incumbent"]
                return value
        _, controller, result, physical = self.run_team(RejectWinner(), optimum=0.36)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(len(physical), 3)
        self.assertFalse(controller.collective_decisions)
        self.assertIsNotNone(controller.approved)

    def test_repair_uses_the_same_collective_checkpoint_as_every_other_candidate(self):
        class RepairWinner(TeamPolicy):
            def __call__(self, payload):
                value = super().__call__(payload)
                context = json.loads(payload["messages"][-1]["content"])
                if value["action"] == "propose" and context["round"] == 2 and context["worker"] == 1:
                    value.update(operation="repair", parameters={}, source=context["baseline_report"], repairs=["setup"])
                return value
        _, controller, result, _ = self.run_team(RepairWinner(), optimum=0.36)
        self.assertEqual(result["status"], "stage_complete")
        report = controller.records[3]["report"]
        self.assertEqual(report["operation"], "repair")
        self.assertEqual(report["predecessor"], controller.records[0]["report"]["node_id"])

    def test_repair_cannot_fork_a_losing_peer_branch(self):
        class RepairLoser(TeamPolicy):
            def __call__(self, payload):
                value = super().__call__(payload)
                context = json.loads(payload["messages"][-1]["content"])
                if value["action"] == "propose" and context["round"] == 2 and context["worker"] == 1:
                    value.update(operation="repair", parameters={}, source=context["shared"]["reports"][1]["id"], repairs=["setup"])
                return value
        _, _, result, physical = self.run_team(RepairLoser(), optimum=0.36)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(len(physical), 3)
