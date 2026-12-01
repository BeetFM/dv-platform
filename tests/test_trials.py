import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openroad_agent.config import AgentError, BudgetExhausted, Project, STAGES
from openroad_agent.__main__ import main
from openroad_agent.graph import Graph
from openroad_agent.models import ModelClient
from openroad_agent.native import NativeFlow
from openroad_agent.orchestrator import Orchestrator
from tests.support import ModelServer, with_assessment
from tests.test_core import ROOT, mock_native, settings


class TrialPolicy:
    def __init__(self, restart="placement", early=False, stop=False, upstream_repair=False):
        self.restart, self.early, self.stop = restart, early, stop
        self.upstream_repair, self.pending = upstream_repair, None
        self.recovered = False
        self.contexts = []

    def __call__(self, payload):
        context = json.loads(payload["messages"][-1]["content"])
        self.contexts.append(context)
        if context["task"] == "plan":
            return {"action": "plan", "parameters": {}, "instructions": "Repair the assigned stage and escalate unresolved issues.",
                    "reason": "Exercise bounded local trials and upstream evidence"}
        if context["task"] == "choose_stage":
            stage = context["active_trial_stage"]
            if self.pending == stage:
                self.pending = None
                return {"action": "repair", "stage": stage, "repairs": ["setup"],
                        "reason": "Repair upstream placement using the CTS failure evidence"}
            if context["trials_used"] and self.early:
                return with_assessment({"action": "escalate", "reason": "The measured CTS setup path needs an upstream placement change"}, context)
            if context["trials_used"] and stage in context["available_repair_checkpoints"]:
                return with_assessment({"action": "repair", "stage": stage, "repairs": ["setup"],
                                        "reason": "Try local sizing using the last measured setup violation"}, context)
            changes = {"repair_hold": not context["parameters"]["repair_hold"]} if context["trials_used"] else {}
            return with_assessment({"action": "run", "stage": stage, "parameters": changes, "reason": "Execute the assigned stage"}, context)
        if context["worker_escalation"]:
            self.recovered = True
            if self.stop:
                return {"action": "stop", "reason": "Retain all checkpoints for a later timing strategy"}
            if self.upstream_repair:
                self.pending = self.restart
            changes = {"core_size_um": 60} if self.restart == "floorplan" else {"density": 0.5}
            return {"action": "replace" if self.restart == "floorplan" else "revise", "stage": self.restart,
                    "parameters": {} if self.upstream_repair else changes,
                    "instructions": "Use the failed CTS setup path as evidence for the upstream repair, then rerun descendants.",
                    "reason": "Local CTS repairs stalled; change the upstream physical flow"}
        return {"action": "accept", "reason": "Accept this measured checkpoint"}


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="agent-trials-", dir=ROOT / ".dv-platform")
        self.state = Path(self.temp.name)
        self.project = Project(ROOT, "fixtures/counter/project.json")
        self.graph = Graph(self.state / "truth.sqlite3")
        self.project_id = self.graph.register(self.project, [])
        with patch("openroad_agent.native.run_process", side_effect=mock_native):
            flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "baseline")
            flow.synthesize()
            for stage in STAGES:
                flow.accept(flow.execute(stage, {}))
            self.baseline = flow.finish("completed")

    def tearDown(self):
        self.graph.close()
        self.temp.cleanup()

    def optimize(self, policy, pass_after=None, native_failure=False, max_calls=48):
        attempts = 0

        def native(*args, **kwargs):
            nonlocal attempts
            result = mock_native(*args, **kwargs)
            env = kwargs.get("env") if "env" in kwargs else args[4] if len(args) > 4 else None
            if env and env["ORA_STAGE"] == "cts" and not policy.recovered:
                attempts += 1
                if pass_after is None or attempts < pass_after:
                    if native_failure:
                        return {**result, "returncode": 1}
                    metrics_file = Path(env["ORA_OUTPUT"]) / "metrics.json"
                    metrics = json.loads(metrics_file.read_text())
                    metrics.update(setup_slack_ns=-1 + attempts / 10, tns_ns=-10)
                    metrics_file.write_text(json.dumps(metrics))
            return result

        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        with ModelServer(policy) as server, patch("openroad_agent.native.run_process", side_effect=native):
            controller = Orchestrator(flow, self.baseline, {**settings(server.url), "max_calls": max_calls}, {"AGENT_API_KEY": "trial-test-key", "SUBAGENT_API_KEY": "trial-test-key"})
            result = controller.run()
        self.assertFalse(server.errors)
        return controller, flow, result

    def test_exhausted_trials_escalate_then_repair_upstream_with_all_evidence(self):
        policy = TrialPolicy()
        controller, flow, result = self.optimize(policy)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([r["stage"] for r in flow.reports], ["floorplan", "placement", "cts", "cts", "cts", *STAGES[1:]])
        alerts = self.graph.children(flow.run_node, "escalated")
        self.assertEqual(len(alerts), 1)
        alert = alerts[0]
        self.assertEqual(alert["data"]["trigger"], "trial_limit")
        self.assertEqual(alert["data"]["trials"], [r["node_id"] for r in flow.reports[2:5]])
        self.assertEqual(len(self.graph.children(alert["id"], "evidence")), 3)
        cts_reviews = [c for c in policy.contexts if c["task"] == "review_stage" and c["report"]["stage"] == "cts"]
        self.assertEqual([len(c["trial_reports"]) for c in cts_reviews], [3, 1])
        self.assertEqual([r["metrics"]["setup_slack_ns"] for r in cts_reviews[0]["trial_reports"]], [-0.9, -0.8, -0.7])
        upstream = next(c for c in policy.contexts if c["task"] == "choose_stage" and c["active_trial_stage"] == "placement" and c["failure_evidence"])
        self.assertEqual(upstream["failure_evidence"][-1]["stage"], "cts")
        self.assertEqual(upstream["failure_evidence"][-1]["escalation"], alert["id"])
        self.assertEqual(upstream["accepted_stages"], ["floorplan"])
        self.assertEqual(upstream["trials_used"], 0)
        self.assertEqual(upstream["remaining_budget"]["native_runs"], 11)
        failure = self.graph.failures(self.project_id)[-1]
        self.assertEqual(failure["data"]["restart_stage"], "placement")
        self.assertEqual(len(self.graph.children(failure["id"], "evidence")), 3)
        self.assertEqual(len(self.graph.children(flow.run_node, "worker")), 1)
        self.assertFalse(controller.worker.active)
        decisions = [c for c in policy.contexts if c["task"] == "choose_stage" and c["active_trial_stage"] == "cts" and c["trials_used"] == 2]
        self.assertEqual(decisions[0]["trial_feedback"]["latest_report"], flow.reports[3]["node_id"])
        self.assertAlmostEqual(decisions[0]["trial_feedback"]["metric_deltas"]["setup_slack_ns"], 0.1)
        self.assertEqual(decisions[0]["last_assessment"]["report"], flow.reports[2]["node_id"])
        assessments = self.graph.children(flow.run_node, "assessed")
        self.assertEqual(len(assessments), 2)
        self.assertEqual(len(cts_reviews[0]["worker_assessments"]), 2)
        self.assertEqual(self.graph.children(flow.reports[4]["node_id"], "motivated_by")[0]["id"], assessments[-1]["id"])

    def test_manager_can_start_a_fresh_flow_with_failed_stage_evidence(self):
        policy = TrialPolicy(restart="floorplan")
        _, flow, result = self.optimize(policy)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([r["stage"] for r in flow.reports], ["floorplan", "placement", "cts", "cts", "cts", *STAGES])
        old, fresh = self.graph.children(flow.run_node, "worker")
        self.assertTrue(self.graph.children(old["id"], "revoked"))
        self.assertNotEqual(old["id"], fresh["id"])
        fresh_context = next(c for c in policy.contexts if c["task"] == "choose_stage" and c["failure_evidence"])
        self.assertEqual(fresh_context["accepted_stages"], [])
        self.assertEqual(fresh_context["recent_results"], [])
        self.assertEqual(fresh_context["failure_evidence"][-1]["metrics"]["setup_slack_ns"], -0.7)

    def test_upstream_repair_preserves_its_source_but_discards_descendants(self):
        policy = TrialPolicy(upstream_repair=True)
        _, flow, result = self.optimize(policy)
        self.assertEqual(result["status"], "completed")
        upstream = flow.reports[5]
        self.assertEqual((upstream["stage"], upstream["operation"]), ("placement", "repair"))
        self.assertEqual(upstream["predecessor"], flow.reports[1]["node_id"])
        context = next(c for c in policy.contexts if c["task"] == "choose_stage" and c["failure_evidence"])
        self.assertEqual(context["available_repair_checkpoints"]["placement"]["node_id"], flow.reports[1]["node_id"])
        self.assertNotIn("cts", context["available_repair_checkpoints"])
        flow.invalidate("placement")
        self.assertEqual(flow.repair_candidate("placement")["node_id"], upstream["node_id"])
        flow.invalidate("floorplan")
        self.assertEqual(set(flow.repair_sources), {"floorplan"})
        self.assertIsNotNone(flow.local_candidate("floorplan"))
        self.assertIsNone(flow.repair_candidate("floorplan"))
        self.assertIsNone(flow.repair_candidate("placement"))

    def test_success_within_trial_limit_returns_one_review_and_no_alert(self):
        policy = TrialPolicy()
        _, flow, result = self.optimize(policy, pass_after=2)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["escalations"])
        reviews = [c for c in policy.contexts if c["task"] == "review_stage" and c["report"]["stage"] == "cts"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(len(reviews[0]["trial_reports"]), 2)
        self.assertEqual(flow.reports[3]["predecessor"], flow.reports[2]["node_id"])
        routing = next(c for c in policy.contexts if c["task"] == "choose_stage" and c["active_trial_stage"] == "global_route")
        self.assertEqual(routing["manager_handoff"]["next_stage"], "global_route")
        self.assertEqual(routing["manager_handoff"]["accepted_report"], flow.reports[3]["node_id"])
        self.assertEqual(routing["manager_handoff"]["reason"], "Accept this measured checkpoint")

    def test_worker_can_escalate_early_but_cannot_move_upstream_itself(self):
        policy = TrialPolicy(early=True)
        _, flow, result = self.optimize(policy)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(self.graph.children(flow.run_node, "escalated")[0]["data"]["trials"]), 1)
        self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["trigger"], "worker")
        honest_policy = TrialPolicy()

        def rewind(payload):
            context = json.loads(payload["messages"][-1]["content"])
            if context["task"] == "choose_stage" and context["trials_used"]:
                return {"action": "run", "stage": "floorplan", "parameters": {}, "reason": "Bypass the manager"}
            return honest_policy(payload)

        rewind.recovered = False
        with self.assertRaisesRegex(AgentError, "Only the manager"):
            self.optimize(rewind)

    def test_native_failure_trials_are_bounded_and_retain_failed_reports(self):
        _, flow, result = self.optimize(TrialPolicy(), native_failure=True)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([r["success"] for r in flow.reports[2:4]], [False, False])
        self.assertEqual([r["operation"] for r in flow.reports[2:4]], ["run", "run"])
        self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["trigger"], "repeated_configuration")
        self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["remaining_issues"], ["OpenROAD exited unsuccessfully"])

    def test_missing_or_stale_assessment_escalates_before_another_native_run(self):
        for stale in (False, True):
            class InvalidPolicy(TrialPolicy):
                def __call__(inner, payload):
                    decision = super().__call__(payload)
                    if "assessment" in decision:
                        if stale:
                            decision["assessment"]["report"] = "stage_report:stale"
                        else:
                            del decision["assessment"]
                    return decision

            _, flow, result = self.optimize(InvalidPolicy())
            with self.subTest(stale=stale):
                self.assertEqual(result["status"], "completed")
                self.assertEqual([r["stage"] for r in flow.reports], ["floorplan", "placement", "cts", *STAGES[1:]])
                self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["trigger"], "invalid_assessment")
                self.assertFalse(self.graph.children(flow.run_node, "assessed"))

    def test_unchanged_full_stage_retry_escalates_instead_of_spending_another_trial(self):
        class RepeatPolicy(TrialPolicy):
            def __call__(inner, payload):
                context = json.loads(payload["messages"][-1]["content"])
                if context["task"] == "choose_stage" and context["trials_used"]:
                    return with_assessment({"action": "run", "stage": context["active_trial_stage"], "parameters": {},
                                            "reason": "Repeat without changing the full-stage input"}, context)
                return super().__call__(payload)

        _, flow, result = self.optimize(RepeatPolicy())
        self.assertEqual(result["status"], "completed")
        self.assertEqual([r["stage"] for r in flow.reports], ["floorplan", "placement", "cts", *STAGES[1:]])
        self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["trigger"], "repeated_configuration")

    def test_worker_reconfigures_placement_from_legalization_evidence_without_a_manager_call(self):
        class ReconfigurePolicy(TrialPolicy):
            def __call__(inner, payload):
                context = json.loads(payload["messages"][-1]["content"])
                if context["task"] == "choose_stage" and context["trials_used"]:
                    inner.contexts.append(context)
                    self.assertIn("Utilization: 65.9%", "\n".join(context["recent_results"][-1]["diagnostics"]))
                    self.assertIn("padding", context["stage_parameters"])
                    self.assertNotIn("core_size_um", context["stage_parameters"])
                    return with_assessment({"action": "run", "stage": "placement", "parameters": {"padding": 0, "repair_setup": False},
                                            "reason": "Remove padding and defer sizing until a legal placement exists"}, context)
                return super().__call__(payload)

        def native(*args, **kwargs):
            result = mock_native(*args, **kwargs)
            env = args[4] if len(args) > 4 else kwargs.get("env")
            if env and env["ORA_STAGE"] == "placement" and env["ORA_PADDING"] == "1":
                Path(args[2]).write_text("[INFO DPL-0006] Core area: 31991.55 um^2, Instances area: 21092.20 um^2, Utilization: 65.9%\n"
                                         "[ERROR DPL-0036] Detailed placement failed inside DPL.\n")
                return {**result, "returncode": 1}
            return result

        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        policy = ReconfigurePolicy()
        with ModelServer(policy) as server, patch("openroad_agent.native.run_process", side_effect=native):
            result = Orchestrator(flow, self.baseline, settings(server.url), {"AGENT_API_KEY": "trial-test-key", "SUBAGENT_API_KEY": "trial-test-key"}).run()
        self.assertFalse(server.errors)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([r["stage"] for r in flow.reports], ["floorplan", "placement", *STAGES[1:]])
        self.assertEqual(flow.reports[2]["parameters"]["padding"], 0)
        self.assertFalse(flow.reports[2]["parameters"]["repair_setup"])
        self.assertEqual(len([c for c in policy.contexts if c["task"] == "review_stage" and c["report"]["stage"] == "placement"]), 1)
        self.assertEqual(len(self.graph.children(flow.run_node, "assessed")), 1)
        self.assertEqual(len(server.requests), 12)

    def test_global_budgets_retain_incomplete_run_and_reserve_a_manager_alert(self):
        policy = TrialPolicy(stop=True)
        controller, flow, result = self.optimize(policy, max_calls=7)
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(result["final_metrics"])
        self.assertEqual(result["model_usage"]["calls"], 7)
        self.assertEqual(list(flow.checkpoints), ["floorplan", "placement"])
        self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["trigger"], "model_headroom")
        alert_review = next(c for c in policy.contexts if c["task"] == "review_stage" and c["worker_escalation"])
        self.assertEqual(alert_review["inspection_reads_remaining"], 0)
        self.assertFalse(controller.worker.active)
        self.project.data["limits"]["max_stage_runs"] = 5
        self.project.data["limits"]["worker_trials"] = 5
        controller, flow, result = self.optimize(TrialPolicy())
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(len(flow.reports), 5)
        self.assertIn("stage budget", result["error"])
        self.assertEqual(self.graph.children(flow.run_node, "escalated")[0]["data"]["trigger"], "native_budget")
        self.assertFalse(controller.worker.active)

    def test_token_reserve_prevents_worker_spending_the_manager_budget(self):
        agent = self.graph.put("agent", {"test": "manager-reserve"})
        run = self.graph.put("run", {"test": "manager-reserve"})
        with ModelServer(lambda _: {"action": "accept", "reason": "reserved manager call"}) as server:
            client = ModelClient({**settings(server.url), "max_total_tokens": 5000}, {"AGENT_API_KEY": "trial-test-key", "SUBAGENT_API_KEY": "trial-test-key"}, self.graph, run)
            with self.assertRaises(BudgetExhausted):
                client.ask("worker", "Return JSON", {}, agent, reserve_tokens=4500)
            with self.assertRaisesRegex(BudgetExhausted, "context budget"):
                client.ask("worker", "Return JSON", {"logs": "x" * 16000}, agent)
            self.assertFalse(server.requests)
            client.ask("manager", "Return JSON", {}, agent)
            self.assertEqual(len(server.requests), 1)

    def test_worker_trial_configuration_is_bounded_and_defaults_to_three(self):
        config = json.loads((ROOT / "fixtures/counter/project.json").read_text())
        path = self.state / "project.json"
        for value in (0, 11, True, 2.5, None):
            path.write_text(json.dumps({**config, "limits": {**config["limits"], "worker_trials": value}}))
            with self.subTest(value=value), self.assertRaisesRegex(AgentError, "worker trial limit"):
                Project(ROOT, path)
        del config["limits"]["worker_trials"]
        path.write_text(json.dumps(config))
        self.assertEqual(Project(ROOT, path).data["limits"]["worker_trials"], 3)

    def test_single_trial_limit_escalates_without_a_second_native_attempt(self):
        self.project.data["limits"]["worker_trials"] = 1
        _, flow, result = self.optimize(TrialPolicy())
        self.assertEqual(result["status"], "completed")
        alert = self.graph.children(flow.run_node, "escalated")[0]["data"]
        self.assertEqual(alert["trial_limit"], 1)
        self.assertEqual(len(alert["trials"]), 1)

    def test_cli_reports_incomplete_with_exit_two_and_retains_the_manifest(self):
        def incomplete(flow, *_):
            return SimpleNamespace(run=lambda: flow.finish("incomplete", error="Native stage budget exhausted"), worker=None)

        output = io.StringIO()
        argv = ["openroad-agent", "optimize", "--state", str(self.state), "--baseline", self.baseline["run"]]
        with patch.object(sys, "argv", argv), patch("openroad_agent.__main__.NativeFlow.tools", return_value=[]), \
                patch("openroad_agent.__main__.Orchestrator", side_effect=incomplete), contextlib.redirect_stdout(output):
            self.assertEqual(main(), 2)
        self.assertIn('"status": "incomplete"', output.getvalue())
        self.assertIn("Native stage budget exhausted", output.getvalue())
        self.assertNotIn("Error:", output.getvalue())
