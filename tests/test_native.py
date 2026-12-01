import os
import shutil
import tempfile
import unittest
from pathlib import Path

from openroad_agent.config import Project, STAGES, file_hash
from openroad_agent.graph import Graph
from openroad_agent.native import NativeFlow, artifacts, load_baseline
from openroad_agent.orchestrator import Orchestrator
from openroad_agent.process import run_process
from tests.support import LocalRepairPolicy, ModelServer, ReplacementPolicy, UpstreamRepairPolicy
from tests.test_core import settings


ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.environ.get("OPENROAD_AGENT_NATIVE_TESTS") == "1", "Set OPENROAD_AGENT_NATIVE_TESTS=1 to run installed tools")
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="agent-native-", dir=ROOT / ".dv-platform")
        cls.state = Path(cls.temp.name)
        cls.project = Project(ROOT, "fixtures/counter/project.json")
        cls.graph = Graph(cls.state / "truth.sqlite3")
        cls.tools = NativeFlow.tools(cls.project, cls.state)
        cls.project_id = cls.graph.register(cls.project, cls.tools)
        cls.baseline = cls.run_baseline()

    @classmethod
    def tearDownClass(cls):
        cls.graph.close()
        cls.temp.cleanup()

    @classmethod
    def run_baseline(cls):
        flow = NativeFlow(cls.project, cls.graph, cls.project_id, cls.state, "baseline")
        flow.synthesize()
        for stage in STAGES:
            report = flow.execute(stage, {})
            if not report["success"]:
                raise AssertionError(Path(report["folder"], "tool.log").read_text())
            flow.accept(report)
        return flow.finish("completed")

    def test_baseline_reproduces_native_metrics_and_checkpoints(self):
        second = self.run_baseline()
        self.assertFalse(second["target_failures"])
        self.assertEqual(self.baseline["final_metrics"], second["final_metrics"])
        for stage in STAGES:
            first_folder = Path(self.baseline["checkpoints"][stage]["folder"])
            second_folder = Path(second["checkpoints"][stage]["folder"])
            self.assertEqual(file_hash(first_folder / "design.odb"), file_hash(second_folder / "design.odb"))
            self.assertNotIn("STA-0345", (second_folder / "tool.log").read_text())
        self.assertEqual(NativeFlow.tools(self.project, self.state), self.tools)

    def test_real_stages_with_scripted_manager_and_worker_replacement(self):
        baseline = load_baseline(self.state, self.baseline["run"], self.graph, self.project_id)
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        policy = ReplacementPolicy()
        with ModelServer(policy) as server:
            result = Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "local-test-key", "SUBAGENT_API_KEY": "local-test-key"}).run()
        self.assertFalse(server.errors)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["target_failures"])
        self.assertEqual([report["stage"] for report in flow.reports], ["floorplan", "placement", *STAGES])
        self.assertEqual(len(self.graph.children(flow.run_node, "worker")), 2)
        self.assertTrue(self.graph.failures(self.project_id))
        self.assertEqual(result["parameters"]["core_size_um"], 60.0)

    def test_local_repairs_use_existing_native_checkpoints(self):
        baseline = load_baseline(self.state, self.baseline["run"], self.graph, self.project_id)
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        with ModelServer(LocalRepairPolicy()) as server:
            result = Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "local-test-key", "SUBAGENT_API_KEY": "local-test-key"}).run()
        self.assertFalse(server.errors)
        self.assertFalse(result["target_failures"])
        self.assertEqual(len(flow.reports), 7)
        for index, forbidden in ((2, "[INFO GPL-"), (4, "[INFO CTS-")):
            report = flow.reports[index]
            self.assertEqual(report["operation"], "repair")
            self.assertEqual(report["predecessor"], flow.reports[index - 1]["node_id"])
            self.assertNotIn(forbidden, Path(report["folder"], "tool.log").read_text())
        self.assertEqual(flow.reports[2]["repairs"], ["remove_buffers", "electrical", "setup"])
        self.assertEqual(flow.reports[4]["repairs"], ["electrical", "setup", "hold"])

    def test_upstream_repair_loads_the_earlier_placement_checkpoint(self):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        with ModelServer(UpstreamRepairPolicy()) as server:
            result = Orchestrator(flow, self.baseline, settings(server.url), {"AGENT_API_KEY": "local-test-key", "SUBAGENT_API_KEY": "local-test-key"}).run()
        self.assertFalse(server.errors)
        self.assertFalse(result["target_failures"])
        self.assertEqual([r["stage"] for r in flow.reports], ["floorplan", "placement", "cts", *STAGES[1:]])
        repaired = flow.reports[3]
        self.assertEqual(repaired["operation"], "repair")
        self.assertEqual(repaired["predecessor"], flow.reports[1]["node_id"])
        self.assertNotIn("[INFO GPL-", Path(repaired["folder"], "tool.log").read_text())

    def test_routing_removes_only_an_unused_constant_stub(self):
        folder = self.state / "constant-stub"
        folder.mkdir()
        source = self.baseline["checkpoints"]["cts"]
        script = folder / "inject.tcl"
        script.write_text(f'''read_liberty {self.project.path(self.project.data["platform"]) / "Nangate45_typ.lib"}
read_db {Path(source["folder"]) / "design.odb"}
set stub [odb::dbNet_create [ord::get_db_block] unused_constant_regression]
$stub setSigType GROUND
write_db {folder / "design.odb"}
''')
        runner = str(self.project.path(self.project.data["runner"]))
        result = run_process(["rtk", "proxy", runner, "openroad", "-no_init", "-exit", str(script)], ROOT, folder / "inject.log", 30)
        self.assertEqual(result["returncode"], 0)
        shutil.copyfile(Path(source["folder"]) / "design.sdc", folder / "design.sdc")
        fixture = {**source, "folder": str(folder), "artifacts": artifacts(folder)}
        fixture["node_id"] = self.graph.put("test_checkpoint", {"folder": str(folder)})
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "test")
        flow.synthesis = self.baseline["synthesis"]
        flow.netlist = Path(next(item["path"] for item in flow.synthesis["artifacts"] if item["path"].endswith("/design.v")))
        flow.checkpoints = {stage: self.baseline["checkpoints"][stage] for stage in STAGES[:3]}
        flow.checkpoints["cts"] = fixture
        report = flow.execute("global_route", {})
        self.assertTrue(report["success"], Path(report["folder"], "tool.log").read_text())
        self.assertIn("Removing unused constant net unused_constant_regression", Path(report["folder"], "tool.log").read_text())
        check_script = folder / "check.tcl"
        check_script.write_text(f'''read_liberty {self.project.path(self.project.data["platform"]) / "Nangate45_typ.lib"}
read_db {Path(report["folder"]) / "design.odb"}
set block [ord::get_db_block]
if {{[$block findNet unused_constant_regression] ne "NULL"}} {{error "Unused constant remains"}}
foreach name {{VDD VSS}} {{
  set net [$block findNet $name]
  if {{$net eq "NULL" || ![$net isSpecial] || [llength [$net getITerms]] == 0}} {{error "Power grid was changed"}}
}}
foreach inst [$block getInsts] {{
  foreach term [$inst getITerms] {{
    if {{[$term getSigType] in {{POWER GROUND}} && [$term getNet] eq "NULL"}} {{error "Cell power pin is unconnected"}}
  }}
}}
''')
        result = run_process(["rtk", "proxy", runner, "openroad", "-no_init", "-exit", str(check_script)], ROOT, folder / "check.log", 30)
        self.assertEqual(result["returncode"], 0, (folder / "check.log").read_text())
