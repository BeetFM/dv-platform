import os
import tempfile
import unittest
from pathlib import Path

from openroad_agent.config import Project, STAGES, file_hash
from openroad_agent.graph import Graph
from openroad_agent.native import NativeFlow, verify_artifacts
from openroad_agent.team import CooperativeStage
from tests.support import ModelServer
from tests.test_core import ROOT, settings
from tests.test_team import TeamPolicy


@unittest.skipUnless(os.environ.get("OPENROAD_AGENT_NATIVE_TESTS") == "1", "Set OPENROAD_AGENT_NATIVE_TESTS=1 to run installed tools")
class NativeTeamTests(unittest.TestCase):
    def test_nine_isolated_real_placement_trials_and_shared_incumbent_promotion(self):
        with tempfile.TemporaryDirectory(prefix="team-native-", dir=ROOT / ".dv-platform") as folder:
            state = Path(folder)
            project = Project(ROOT, "fixtures/counter/project.json")
            graph = Graph(state / "truth.sqlite3")
            try:
                project_id = graph.register(project, NativeFlow.tools(project, state))
                baseline_flow = NativeFlow(project, graph, project_id, state, "baseline")
                baseline_flow.synthesize()
                for stage in STAGES:
                    report = baseline_flow.execute(stage, {})
                    self.assertTrue(report["success"])
                    baseline_flow.accept(report)
                baseline = baseline_flow.finish("completed")
                seed = Path(baseline["checkpoints"]["floorplan"]["folder"]) / "design.odb"
                seed_hash = file_hash(seed)
                flow = NativeFlow(project, graph, project_id, state, "cooperate")
                with ModelServer(TeamPolicy()) as server:
                    controller = CooperativeStage(flow, baseline, {**settings(server.url), "max_total_tokens": 192000}, {"AGENT_API_KEY": "team-native-test-key", "SUBAGENT_API_KEY": "team-native-test-key"})
                    result = controller.run()
                self.assertFalse(server.errors)
                self.assertEqual(result["status"], "stage_complete")
                self.assertEqual(len(controller.records), 9)
                self.assertTrue(all(record["report"]["success"] for record in controller.records))
                self.assertEqual(file_hash(seed), seed_hash)
                self.assertEqual(flow.checkpoints["placement"]["node_id"], controller.collective["node_id"])
                self.assertEqual(len({record["report"]["folder"] for record in controller.records}), 9)
                for record in controller.records:
                    verify_artifacts(record["report"])
                    base = graph.node(record["proposal"]["base_report"])["data"]
                    for key, value in base["parameters"].items():
                        if key not in record["proposal"]["changes"]:
                            self.assertEqual(record["report"]["parameters"][key], value)
                self.assertFalse(result["team_summary"]["complete_asic_flow"])
            finally:
                graph.close()
