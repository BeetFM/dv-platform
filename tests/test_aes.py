import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from openroad_agent.config import AgentError, Project
from openroad_agent.graph import Graph


ROOT = Path(__file__).resolve().parent.parent


class AesTests(unittest.TestCase):
    def test_pinned_sources_and_multifile_project_are_registered(self):
        project = Project(ROOT, "fixtures/aes/project.json")
        self.assertEqual(len(project.rtl_files), 5)
        self.assertEqual(project.defaults["core_size_um"], 220)
        manifest = json.loads((ROOT / "fixtures/aes/upstream.json").read_text())
        for source in manifest["files"]:
            data = (ROOT / source["local_path"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), source["sha256"])
            self.assertEqual(hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest(), source["git_blob_sha1"])
        with tempfile.TemporaryDirectory(prefix="aes-inputs-", dir=ROOT / ".dv-platform") as folder:
            graph = Graph(Path(folder) / "truth.sqlite3")
            try:
                project_id = graph.register(project, [])
                resources = graph.walk(project_id, 1)
                inputs = [node for node in resources if node["kind"] == "resource" and node["data"]["category"] == "design_input"]
                self.assertEqual(len(inputs), 6)
                self.assertTrue(any(node.get("data", {}).get("path") == "fixtures/aes/upstream.json" for node in resources))
            finally:
                graph.close()

    def test_multifile_rtl_rejects_empty_duplicate_and_missing_inputs(self):
        data = json.loads((ROOT / "fixtures/aes/project.json").read_text())
        with tempfile.TemporaryDirectory(prefix="aes-config-", dir=ROOT / ".dv-platform") as folder:
            config = Path(folder) / "project.json"
            for value in ([], None, [123], [data["rtl"][0], data["rtl"][0]], ["fixtures/aes/missing.v"]):
                config.write_text(json.dumps({**data, "rtl": value}))
                with self.subTest(rtl=value), self.assertRaises(AgentError):
                    Project(ROOT, config)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus Verilog is not installed")
    def test_aes128_known_answer(self):
        project = Project(ROOT, "fixtures/aes/project.json")
        with tempfile.TemporaryDirectory(prefix="aes-kat-", dir=ROOT / ".dv-platform") as folder:
            output = Path(folder) / "aes_kat.vvp"
            compile_result = subprocess.run(["rtk", "proxy", "iverilog", "-g2012", "-s", "aes_kat", "-I", str(ROOT / "fixtures/aes/rtl"),
                                             "-o", str(output), str(ROOT / "fixtures/aes/aes_kat.v"), *map(str, project.rtl_files)],
                                            cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(compile_result.returncode, 0, compile_result.stdout + compile_result.stderr)
            simulation = subprocess.run(["rtk", "proxy", "vvp", str(output)], cwd=ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(simulation.returncode, 0, simulation.stdout + simulation.stderr)
            self.assertIn("AES-128 known-answer vector passed", simulation.stdout)
