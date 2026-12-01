import copy
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openroad_agent.config import AgentError, STAGES, canonical, file_hash
from openroad_agent.native import NativeFlow
from openroad_agent.team import CooperativeStage
from openroad_agent.team_evidence import StageEvidence, VALIDATE_SYSTEM, approved_evidence, validate_review, verify_approval, verify_packet
from tests.test_core import mock_native, settings
from tests import test_team as team_support


class EvidencePolicy(team_support.TeamPolicy):
    def __init__(self, deny=None, wrong_hash=False, invalid_plan=False, hook=None):
        super().__init__()
        self.deny, self.wrong_hash, self.invalid_plan, self.hook = deny, wrong_hash, invalid_plan, hook

    def __call__(self, payload):
        answer = super().__call__(payload)
        context = json.loads(payload["messages"][-1]["content"])
        if self.hook:
            self.hook(context)
        if context["task"] == "validate_evidence":
            role = context["role"]
            reject = self.deny == "manager" and role == "manager" or self.deny == "worker" and context.get("worker") == 2
            if reject:
                answer.update(approved=False, issues=["The measurements need another check"])
            if self.wrong_hash and context.get("worker") == 2:
                answer["sha256"] = "0" * 64
        if context["task"] == "select" and self.invalid_plan:
            answer["next_run"]["evidence"] = "unapproved draft"
        return answer


class EvidenceTests(unittest.TestCase):
    setUp = team_support.TeamTests.setUp
    tearDown = team_support.TeamTests.tearDown

    def run_stage(self, policy=None, negative=False, max_calls=48, validation_pressure=False):
        policy = policy or EvidencePolicy()

        def transport(payload):
            answer = policy(payload)
            prompt = len(canonical(payload["messages"]).encode()) // 4 + 1
            result = {"choices": [{"finish_reason": "stop", "message": {"content": canonical(answer)}}],
                      "usage": {"prompt_tokens": prompt, "completion_tokens": 100, "total_tokens": prompt + 100}}
            return SimpleNamespace(model_dump=lambda **_: result), None

        def native(argv, cwd, log, seconds, env=None):
            result = mock_native(argv, cwd, log, seconds, env)
            if negative and env:
                path = Path(log).parent / "metrics.json"
                metrics = json.loads(path.read_text())
                metrics.update(setup_slack_ns=-0.25, tns_ns=-1.0)
                path.write_text(json.dumps(metrics))
                Path(log).write_text("[WARNING RSZ-0000] Simulated unmet setup target for protocol tests\n")
            return result

        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "cooperate")
        if negative:
            def negative_baseline(*args, **kwargs):
                result = mock_native(*args, **kwargs)
                env = args[4] if len(args) > 4 else kwargs.get("env")
                if env and env["ORA_STAGE"] != "floorplan":
                    path = Path(args[2]).parent / "metrics.json"
                    metrics = json.loads(path.read_text())
                    metrics.update(setup_slack_ns=-1.0, tns_ns=-5.0)
                    path.write_text(json.dumps(metrics))
                return result
            with patch("openroad_agent.native.run_process", side_effect=negative_baseline):
                baseline = NativeFlow(self.project, self.graph, self.project_id, self.state, "baseline")
                baseline.synthesize()
                for stage in STAGES:
                    baseline.accept(baseline.execute(stage, {}))
                self.baseline = baseline.finish("completed")
        original = StageEvidence.certify

        def certify(evidence, client, workers):
            if validation_pressure:
                size = len(canonical(evidence.packet).encode())
                future = 2 * (size + client.settings["manager_output_tokens"] + 5000)
                one_worker = size + len(VALIDATE_SYSTEM.encode()) + client.settings["worker_output_tokens"] + 1000
                client.settings["max_total_tokens"] = client.usage()["total_tokens"] + future + 2 * one_worker
            return original(evidence, client, workers)

        with patch("openroad_agent.models.ModelClient._transport", side_effect=transport), \
                patch("openroad_agent.native.run_process", side_effect=native), \
                patch("openroad_agent.team_evidence.StageEvidence.certify", new=certify):
            controller = CooperativeStage(flow, self.baseline, {**settings(), "max_calls": max_calls,
                                          "max_total_tokens": 192000}, {"AGENT_API_KEY": "evidence-test-key", "SUBAGENT_API_KEY": "evidence-test-key"})
            result = controller.run()
        return controller, result, policy

    def test_unresolved_stage_is_reviewed_promoted_then_workers_retire_before_planning(self):
        team, result, policy = self.run_stage(negative=True)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(result["model_usage"]["calls"], 33)
        self.assertIsNotNone(team.next_plan)
        self.assertTrue(result["team_summary"]["stage_goal_failures"])
        packet = team.approved["packet"]
        self.assertEqual(len(packet["trials"]), 9)
        self.assertLessEqual(Path(team.evidence.file["path"]).stat().st_size, 24000)
        self.assertEqual(file_hash(team.evidence.file["path"]), team.evidence.file["sha256"])
        self.assertTrue(all(row["violations"] and row["diagnostics"] for row in packet["trials"]))
        self.assertTrue(all("profile" in row and "proposal" in row and "assessment" in row and "artifacts" in row
                            for row in packet["trials"]))
        self.assertEqual([c["task"] for c in policy.contexts][-5:],
                         ["validate_evidence"] * 4 + ["select"])
        peer_contexts = [c for c in policy.contexts if c["task"] == "validate_evidence" and c["role"] == "worker"]
        self.assertEqual({c["sha256"] for c in peer_contexts}, {team.evidence.file["sha256"]})
        self.assertEqual({c["worker"] for c in peer_contexts}, {1, 2, 3})
        self.assertEqual(len({canonical(c["packet"]) for c in peer_contexts}), 1)
        plan = self.graph.node(team.next_plan)["data"]
        self.assertEqual(plan["evidence"], team.approved["id"])
        self.assertEqual(len(plan["profiles"]), 3)
        approval_row = self.graph.db.execute("SELECT rowid FROM nodes WHERE id=?", (team.approved["id"],)).fetchone()[0]
        planning_row = self.graph.db.execute("SELECT rowid FROM nodes WHERE id=?", (plan["manager_call"],)).fetchone()[0]
        for worker in team.workers:
            self.assertFalse(worker.active)
            revocations = self.graph.children(worker.node_id, "revoked")
            self.assertEqual(len(revocations), 1)
            row = self.graph.db.execute("SELECT rowid FROM nodes WHERE id=?", (revocations[0]["id"],)).fetchone()[0]
            self.assertLess(approval_row, row)
            self.assertLess(row, planning_row)

    def test_luna_rejection_preserves_draft_and_cannot_reach_sol_or_next_plan(self):
        team, result, policy = self.run_stage(EvidencePolicy(deny="worker"))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(team.approved)
        self.assertTrue(Path(team.evidence.file["path"]).is_file())
        self.assertEqual(len(team.records), 9)
        self.assertFalse(any(c["task"] == "select" or c["task"] == "validate_evidence" and c["role"] == "manager" for c in policy.contexts))
        self.assertFalse(self.graph.children(team.flow.run_node, "validated_stage_evidence"))
        self.assertTrue(all(not worker.active for worker in team.workers))

    def test_sol_rejection_cannot_promote_or_plan(self):
        team, result, policy = self.run_stage(EvidencePolicy(deny="manager"))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(team.approved)
        self.assertFalse(any(c["task"] == "select" for c in policy.contexts))
        self.assertFalse(self.graph.children(self.project_id, "validated_stage_evidence"))

    def test_wrong_hash_approval_is_not_accepted(self):
        team, result, policy = self.run_stage(EvidencePolicy(wrong_hash=True))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(team.approved)
        self.assertFalse(any(c["task"] == "select" for c in policy.contexts))

    def test_budget_cannot_bypass_validation_and_exact_call_boundary_succeeds(self):
        team, result, policy = self.run_stage(max_calls=32)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(len(team.records), 9)
        self.assertIsNone(team.approved)
        self.assertTrue(Path(team.evidence.file["path"]).exists())
        self.assertFalse(any(c["task"] == "validate_evidence" for c in policy.contexts))
        _, result, _ = self.run_stage(max_calls=33)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(result["model_usage"]["calls"], 33)

    def test_packet_tampering_during_peer_review_prevents_promotion(self):
        def tamper(context):
            if context["task"] == "validate_evidence" and context.get("worker") == 2:
                folder = self.state / "runs" / context["packet"]["run"]
                path = next(folder.glob("stage-evidence-*.json"))
                path.write_text(path.read_text() + " ")
        team, result, policy = self.run_stage(EvidencePolicy(hook=tamper))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(team.approved)
        self.assertFalse(any(c["task"] == "select" for c in policy.contexts))

    def test_final_reviews_serialize_after_atomic_admission_rejection_without_paid_retries(self):
        team, result, _ = self.run_stage(validation_pressure=True)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(result["model_usage"]["calls"], 33)
        calls = [node["data"] for node in self.graph.children(team.flow.run_node, "called")]
        reviews = [call for call in calls if call["role"] == "worker" and call.get("decision", {}).get("action") == "validate_evidence"]
        self.assertEqual([call["reserved_calls"] for call in reviews], [4, 3, 2])
        self.assertEqual(len({call["agent"] for call in reviews}), 3)

    def test_native_artifact_tampering_during_sol_review_prevents_promotion(self):
        def tamper(context):
            if context["task"] == "validate_evidence" and context["role"] == "manager":
                report_id = context["packet"]["trials"][0]["report"]
                for path in (self.state / "runs").glob("*/trial.json"):
                    report = json.loads(path.read_text())
                    if report["node_id"] == report_id:
                        (Path(report["folder"]) / "design.odb").write_text("changed after peer review")
        team, result, policy = self.run_stage(EvidencePolicy(hook=tamper))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNone(team.approved)
        self.assertFalse(any(c["task"] == "select" for c in policy.contexts))

    def test_future_assignments_load_only_verified_project_matching_evidence(self):
        team, result, _ = self.run_stage()
        self.assertEqual(result["status"], "stage_complete")
        raw = self.graph.put("stage_evidence_draft", {"project": self.project_id, "claim": "unvalidated"})
        self.graph.link(self.project_id, "audit_draft", raw)
        prior = approved_evidence(self.graph, self.project_id)
        self.assertEqual([value["id"] for value in prior], [team.approved["id"]])
        self.assertEqual(prior[0]["plans"][0]["id"], team.next_plan)
        other = self.graph.put("project", {"different": True})
        self.graph.link(other, "validated_stage_evidence", team.approved["id"])
        with self.assertRaises(AgentError):
            approved_evidence(self.graph, other)
        path = Path(team.evidence.file["path"])
        path.write_text(path.read_text() + " ")
        with self.assertRaises(AgentError):
            approved_evidence(self.graph, self.project_id)

    def test_duplicate_worker_receipt_or_changed_model_audit_is_rejected(self):
        team, _, _ = self.run_stage()
        evidence = copy.deepcopy(team.approved)
        evidence["worker_reviews"][2] = evidence["worker_reviews"][1]
        with self.assertRaises(AgentError):
            verify_approval(self.graph, evidence)
        call_id = team.approved["manager_review"]["call"]
        data = self.graph.node(call_id)["data"]
        data["decision"]["approved"] = False
        with self.graph.db:
            self.graph.db.execute("UPDATE nodes SET data=? WHERE id=?", (canonical(data), call_id))
        with self.assertRaises(AgentError):
            verify_approval(self.graph, team.approved)

    def test_invalid_next_plan_does_not_undo_validated_evidence_or_dispatch(self):
        team, result, _ = self.run_stage(EvidencePolicy(invalid_plan=True))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNotNone(team.approved)
        self.assertIsNone(team.next_plan)
        self.assertEqual(len(team.records), 9)
        self.assertTrue(all(not worker.active for worker in team.workers))

    def test_packet_tampering_while_sol_plans_blocks_any_plan_commit(self):
        def tamper(context):
            if context["task"] == "select":
                path = Path(context["validated_evidence"]["file"]["path"])
                path.write_text(path.read_text() + " ")
        team, result, _ = self.run_stage(EvidencePolicy(hook=tamper))
        self.assertEqual(result["status"], "incomplete")
        self.assertIsNotNone(team.approved)
        self.assertIsNone(team.next_plan)
        self.assertNotIn("placement", team.flow.checkpoints)

    def test_future_retrieval_rejects_a_plan_linked_to_the_wrong_evidence(self):
        team, _, _ = self.run_stage()
        data = copy.deepcopy(self.graph.node(team.next_plan)["data"])
        data["evidence"] = "foreign evidence"
        stray = self.graph.put("multicandidate_plan", data)
        self.graph.link(team.approved["id"], "next_run", stray)
        with self.assertRaisesRegex(AgentError, "bound"):
            approved_evidence(self.graph, self.project_id)

    def test_packet_requires_the_agreed_parameters_to_match_native_measurements(self):
        team, _, _ = self.run_stage()
        packet = copy.deepcopy(team.approved["packet"])
        row = packet["trials"][0]
        previous = row["proposal"]
        proposal = copy.deepcopy(self.graph.node(previous)["data"])
        proposal["proposal"]["parameters"]["repair_design"] = False
        replacement = self.graph.put("team_proposal", proposal)
        with self.graph.db:
            self.graph.db.execute("DELETE FROM edges WHERE source=? AND relation='motivated_by'", (row["report"],))
        self.graph.link(row["report"], "motivated_by", replacement)
        row["proposal"] = replacement
        first = self.graph.children(team.flow.run_node, "consensus")[0]
        decision = copy.deepcopy(first["data"])
        decision["proposals"] = [replacement if value == previous else value for value in decision["proposals"]]
        new_decision = self.graph.put("team_consensus", decision)
        with self.graph.db:
            self.graph.db.execute("DELETE FROM edges WHERE source=? AND relation='consensus' AND target=?", (team.flow.run_node, first["id"]))
        self.graph.link(team.flow.run_node, "consensus", new_decision)
        packet["consensuses"] = [node["id"] for node in self.graph.children(team.flow.run_node, "consensus")]
        path = self.state / "intent-mismatch.json"
        path.write_text(canonical(packet))
        with self.assertRaisesRegex(AgentError, "agreed experiment"):
            verify_packet(self.graph, {"path": str(path), "sha256": file_hash(path)}, packet)

    def test_collective_provenance_cannot_be_rewritten_in_the_packet(self):
        team, result, _ = self.run_stage()
        self.assertEqual(result["status"], "stage_complete")
        original = team.approved["packet"]
        loser = original["trials"][0]["report"]
        changes = [
            ("base", lambda packet: packet["trials"][0].update(base_report=loser)),
            ("delta", lambda packet: packet["trials"][0].update(changes={})),
            ("goal", lambda packet: packet["trials"][0]["goal"].update(baseline=99)),
            ("incumbent", lambda packet: packet["collective"].update(incumbent=loser)),
            ("best", lambda packet: packet["collective"].update(best_measured=loser)),
            ("ideas", lambda packet: packet["collective"].update(brainstorm=[])),
        ]
        for label, mutate in changes:
            with self.subTest(label=label):
                packet = copy.deepcopy(original)
                mutate(packet)
                path = self.state / "collective-mismatch.json"
                path.write_text(canonical(packet))
                with self.assertRaises(AgentError):
                    verify_packet(self.graph, {"path": str(path), "sha256": file_hash(path)}, packet)

    def test_retrieved_plan_cannot_replace_the_winner_with_a_weaker_candidate(self):
        team, result, _ = self.run_stage()
        self.assertEqual(result["status"], "stage_complete")
        plan = copy.deepcopy(self.graph.node(team.next_plan)["data"])
        previous = self.graph.node(plan["manager_call"])
        call = copy.deepcopy(previous["data"])
        loser = team.records[0]["report"]["node_id"]
        self.assertNotEqual(loser, team.approved["packet"]["collective"]["best_measured"])
        call["decision"]["report"] = loser
        plan.update(manager_call=self.graph.put(previous["kind"], call), parameter_base=loser)
        replacement = self.graph.put("multicandidate_plan", plan)
        self.graph.link(team.approved["id"], "next_run", replacement)
        with self.assertRaisesRegex(AgentError, "best measured"):
            approved_evidence(self.graph, self.project_id)

    def test_validation_rejects_approval_with_issues_and_oversized_file(self):
        value = {"action": "validate_evidence", "sha256": "abc", "approved": True,
                 "issues": ["Not verified"], "endorsed_trends": [], "reason": "Cannot approve"}
        with self.assertRaises(AgentError):
            validate_review(value, "abc", [], "manager")
        path = self.state / "oversized.json"
        path.write_text(" " * 24001)
        with self.assertRaisesRegex(AgentError, "size limit"):
            verify_packet(self.graph, {"path": str(path), "sha256": file_hash(path)}, {})
