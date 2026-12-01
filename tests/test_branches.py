import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openroad_agent.config import AgentError, file_hash, Project
from openroad_agent.graph import Graph
from openroad_agent.native import NativeFlow, artifacts
from tests.test_core import ROOT


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.project = Project(ROOT, "fixtures/counter/project.json")
        self.graph = Graph(self.state / "truth.sqlite3")
        self.project_id = self.graph.put("project", {"resources": [], "tools": []})
        self.flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        synth = self.flow.folder / "synthesis"
        synth.mkdir()
        self.flow.netlist = synth / "design.v"
        self.flow.netlist.write_text("module counter; endmodule\n")
        self.flow.synthesis = {"artifacts": artifacts(synth)}
        synth_id = self.graph.put("synthesis", self.flow.synthesis)
        self.graph.link(self.flow.run_node, "synthesized", synth_id)
        self.floorplan = self.report("floorplan")
        self.flow.checkpoints["floorplan"] = self.floorplan

    def tearDown(self):
        self.graph.close()
        self.temp.cleanup()

    def report(self, stage, predecessor=None, params=None, success=True):
        folder = self.state / f"fixture-{stage}-{len(list(self.state.glob('fixture-*')))}"
        folder.mkdir()
        for name in ("design.odb", "design.sdc"):
            (folder / name).write_text(f"{stage}:{name}\n")
        data = {"run": self.flow.id, "project": self.project_id, "stage": stage, "worker": None,
                "operation": "run", "repairs": [], "reason": "fixture", "parameters": params or dict(self.flow.current),
                "predecessor": predecessor["node_id"] if predecessor else None,
                "process": {"returncode": 0, "timed_out": False, "seconds": 0},
                "metrics": self.metrics(stage), "error": None, "success": success,
                "folder": str(folder), "artifacts": artifacts(folder)}
        node_id = self.graph.put("stage_report", data)
        self.graph.link(self.flow.run_node, "reported", node_id)
        return {**data, "node_id": node_id}

    @staticmethod
    def metrics(stage):
        metrics = {"complete": True, "stage": stage, "cell_area_um2": 100, "instances": 10, "clocks": 1}
        if stage != "floorplan":
            metrics.update(setup_slack_ns=0.1, hold_slack_ns=0.1, tns_ns=0)
        if stage == "detailed_route":
            metrics.update(route_drc=0, routed=True)
        return metrics

    def native(self, command, cwd, log, timeout, env):
        folder = Path(env["ORA_OUTPUT"])
        (folder / "design.odb").write_text("trial odb\n")
        (folder / "design.sdc").write_text("trial sdc\n")
        (folder / "metrics.json").write_text(json.dumps(self.metrics(env["ORA_STAGE"])))
        Path(log).write_text("mock native run\n")
        return {"returncode": 0, "timed_out": False, "seconds": 0}

    def test_forks_have_independent_maps_and_output_directories(self):
        first = self.flow.fork("placement")
        second = self.flow.fork("placement")
        self.assertNotEqual(first.folder, second.folder)
        self.assertEqual(first.checkpoints, {"floorplan": self.floorplan})
        self.assertIsNot(first.checkpoints, self.flow.checkpoints)
        first.current["density"] = 0.5
        first.checkpoints.clear()
        self.assertIn("floorplan", self.flow.checkpoints)
        self.assertIn("floorplan", second.checkpoints)
        hashes = {item["path"]: item["sha256"] for item in self.floorplan["artifacts"]}
        self.assertEqual(file_hash(Path(self.floorplan["folder"]) / "design.odb"), hashes[str(Path(self.floorplan["folder"]) / "design.odb")])
        with patch("openroad_agent.native.run_process", side_effect=self.native):
            report = second.execute("placement", {})
        self.assertTrue(report["success"])
        self.assertEqual(second.checkpoints, {"floorplan": self.floorplan})
        self.assertEqual(self.flow.checkpoints["floorplan"]["node_id"], self.floorplan["node_id"])

    def test_source_repair_can_be_adopted_and_stale_lineage_is_rejected(self):
        source = self.report("placement", self.floorplan)
        branch = self.flow.fork("placement", source)
        self.assertEqual(branch.repair_sources["placement"]["node_id"], source["node_id"])
        with patch("openroad_agent.native.run_process", side_effect=self.native):
            repair = branch.execute("placement", {}, operation="repair", repairs=["setup"])
        self.flow.adopt(repair)
        self.assertEqual(self.flow.checkpoints["placement"]["node_id"], repair["node_id"])

        stale = self.flow.fork("placement")
        with patch("openroad_agent.native.run_process", side_effect=self.native):
            stale_report = stale.execute("placement", {})
        # The accepted placement checkpoint is changed after the branch was seeded.
        replacement_floorplan = self.report("floorplan")
        self.flow.checkpoints = {"floorplan": replacement_floorplan}
        self.flow.current["core_size_um"] = 60
        with self.assertRaisesRegex(AgentError, "current accepted predecessor"):
            self.flow.adopt(stale_report)

    def test_adopt_rejects_failed_or_tampered_foreign_and_wrong_stage_reports(self):
        branch = self.flow.fork("placement")
        with patch("openroad_agent.native.run_process", side_effect=self.native):
            good = branch.execute("placement", {})
        failed = {**good, "success": False}
        with self.assertRaises(AgentError):
            self.flow.adopt(failed)
        wrong = {**good, "stage": "cts"}
        with self.assertRaises(AgentError):
            self.flow.adopt(wrong)
        foreign = {**good, "project": "project:foreign"}
        with self.assertRaises(AgentError):
            self.flow.adopt(foreign)
        Path(good["folder"], "design.odb").write_text("tampered\n")
        with self.assertRaisesRegex(AgentError, "missing or changed"):
            self.flow.adopt(good)


if __name__ == "__main__":
    unittest.main()
