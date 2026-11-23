import os
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from scripts.qualification import comparison_protocol
from scripts.qualification.comparison_protocol import DEVELOPMENT, HELDOUT, admit_physical_case, freeze, verify_protocol
from scripts.qualification.corpus_project import prepare


class ComparisonProtocolTests(TestCase):
    def fixture(self, root):
        cases = {}
        for name in sorted(DEVELOPMENT | HELDOUT):
            split = "heldout" if name in HELDOUT else "development"
            case = {"split": split, "origin_group": name, "family": "serial" if name in HELDOUT else "arithmetic"}
            cases[name] = case
            if name in {"aes", "matrix"}:
                continue
            source = root / name / "source"
            source.mkdir(parents=True)
            rtl = source / "block.v"
            rtl.write_text("module block(input clk); endmodule\n")
            manifest = {
                "blocks": {
                    name: {
                        "top": "block",
                        "parameters": {},
                        "sources": ["block.v"],
                        "sha256": {"block.v": file_digest(rtl)},
                    }
                }
            }
            if split == "development":
                manifest["split"] = split
            write_document(source / "upstream.json", manifest)
            admission = source.parent / "admission.json"
            write_document(
                admission,
                {
                    "block": name,
                    "top": "block",
                    "parameters": {},
                    "sources": ["source/block.v"],
                    "status": "functional_checks_passed",
                    "origin_group": name,
                    "fixture_manifest_sha256": file_digest(source / "upstream.json"),
                    "physical_project": None,
                    "evaluation_started": False,
                    "artifacts": {"source/" + path.name: file_digest(path) for path in source.iterdir()},
                },
            )
            case["admission"] = str(admission)
        runtime = root / "runtime.lock"
        runtime.write_text("pinned native environment\n")
        settings = root / "settings.json"
        write_document(
            settings,
            {
                "cases": cases,
                "purpose": "heldout_evaluation",
                "limits": {"wall_seconds": 60, "cpu_seconds": 60, "memory_mb": 4096, "threads": 1},
                "cpu_affinity": sorted(os.sched_getaffinity(0))[:1],
                "equivalence_memory_mb": 1024,
                "pdk": str(root / "pdk"),
                "reference_project": str(root / "reference.json"),
                "tuner_source": str(root / "tuner"),
                "tuner_python": str(root / "tuner-python"),
            },
        )
        return settings, runtime

    def test_only_the_exact_frozen_admission_can_reach_physical_tools(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings, runtime = self.fixture(root)
            with patch(
                "scripts.qualification.comparison_protocol._environment_files",
                return_value={runtime, Path(comparison_protocol.__file__)},
            ):
                protocol = freeze(settings, root / "freeze")
                digest = file_digest(protocol)
                admission = root / "uart/admission.json"
                self.assertEqual(admit_physical_case(protocol, digest, admission)["status"], "frozen")
                with patch(
                    "scripts.qualification.corpus_project.lower_rtl_sources",
                    side_effect=RuntimeError("native sentinel"),
                ) as lower:
                    with self.assertRaisesRegex(RuntimeError, "native sentinel"):
                        prepare(admission, root / "pdk", root / "physical", protocol=protocol, protocol_sha256=digest)
                    lower.assert_called_once()
                self.assertTrue((root / "physical/source/block.v").is_file())

    def test_tampered_rules_corpus_workflow_sources_and_budgets_stop_before_native(self):
        for kind in (
            "digest",
            "status",
            "rules",
            "corpus",
            "origin",
            "workflow",
            "runtime",
            "rtl",
            "admission",
            "memory",
            "affinity",
            "approval",
        ):
            with TemporaryDirectory() as directory, self.subTest(kind=kind):
                root = Path(directory)
                settings, runtime = self.fixture(root)
                with patch(
                    "scripts.qualification.comparison_protocol._environment_files",
                    return_value={runtime, Path(comparison_protocol.__file__)},
                ):
                    protocol = freeze(settings, root / "freeze")
                    document = read_document(protocol)
                    changes = {
                        "status": (document, "status", "draft"),
                        "rules": (document["rules"], "candidate_budget", 4),
                        "origin": (document["cases"]["aes"], "origin_group", "uart"),
                        "workflow": (document["workflow"], next(iter(document["workflow"])), "0" * 64),
                        "memory": (document, "equivalence_memory_mb", 8192),
                        "affinity": (document, "cpu_affinity", document["cpu_affinity"] * 2),
                        "approval": (document, "signoff_approved", True),
                    }
                    if kind in changes:
                        destination, key, value = changes[kind]
                        destination[key] = value
                    if kind == "corpus":
                        del document["cases"]["picorv32"]
                    write_document(protocol, document)
                    digest = "0" * 64 if kind == "digest" else file_digest(protocol)
                    if kind == "runtime":
                        runtime.write_text("modified environment\n")
                    if kind == "rtl":
                        (root / "uart/source/block.v").write_text("modified function\n")
                    if kind == "admission":
                        admission = read_document(root / "uart/admission.json")
                        admission["parameters"] = {"WIDTH": 1}
                        write_document(root / "uart/admission.json", admission)
                    with patch("scripts.qualification.corpus_project.lower_rtl_sources") as lower:
                        with self.assertRaises(ValueError):
                            prepare(
                                root / "uart/admission.json",
                                root / "pdk",
                                root / "physical",
                                protocol=protocol,
                                protocol_sha256=digest,
                            )
                        lower.assert_not_called()
                    self.assertFalse((root / "physical").exists())

    def test_copied_admission_is_not_the_reserved_case_and_freeze_is_immutable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            settings, runtime = self.fixture(root)
            with patch(
                "scripts.qualification.comparison_protocol._environment_files",
                return_value={runtime, Path(comparison_protocol.__file__)},
            ):
                protocol = freeze(settings, root / "freeze")
                before = file_digest(protocol)
                copied = root / "copied.json"
                copied.write_bytes((root / "uart/admission.json").read_bytes())
                with self.assertRaisesRegex(ValueError, "not a case"):
                    admit_physical_case(protocol, before, copied)
                with self.assertRaisesRegex(ValueError, "fresh directory"):
                    freeze(settings, root / "freeze")
                self.assertEqual(file_digest(protocol), before)
                self.assertEqual(len(verify_protocol(protocol, before)["cases"]), 10)

    def test_project_flow_changes_only_the_admitted_top_and_preserves_strategy_and_technology(self):
        for name, design in (("aes", "aes_cipher_top"), ("matrix", "tpu"), ("gcd", "gcd"), ("mock-alu", "alu")):
            for failure in (None, "top", "strategy", "technology", "constraints", "duplicate_link"):
                with TemporaryDirectory() as directory, self.subTest(name=name, failure=failure):
                    root = Path(directory)
                    reference_path, project_path = root / "reference/project.json", root / "candidate/project.json"
                    reference = {
                        "schema_version": 2,
                        "design": "gcd",
                        "flow": "flow.tcl",
                        "constraints": ["functional.sdc"],
                        "libraries": {"tt": "technology/cells.lef"},
                        "parasitics": {},
                        "scenarios": [
                            {"pvt": pvt, "rc": rc}
                            for pvt in ("tt_025C_1v80", "ss_100C_1v60", "ff_n40C_1v95")
                            for rc in ("min", "nom", "max")
                        ],
                        "inputs": ["technology/cells.lef", "tracks.tcl", "technology-lock.json", "flow.tcl"],
                    }
                    project = {**deepcopy(reference), "design": design}
                    for path, top in ((reference_path, "gcd"), (project_path, design)):
                        path.parent.mkdir()
                        for filename in reference["inputs"]:
                            target = path.parent / filename
                            target.parent.mkdir(exist_ok=True)
                            target.write_text(
                                f"read_verilog mapped.v\nlink_design {top}\nglobal_route\n"
                                if filename == "flow.tcl"
                                else "fixed technology\n"
                            )
                        (path.parent / "functional.sdc").write_text(comparison_protocol._CHARACTERIZATION_SDC)
                    if name == "mock-alu":
                        (project_path.parent / "functional.sdc").write_text(
                            comparison_protocol._CHARACTERIZATION_SDC.replace(
                                "[get_ports clk]", "[get_ports clock]"
                            ).replace('ne "clk"', 'ne "clock"')
                        )
                    admission = root / "admission.json"
                    write_document(admission, {"top": design})
                    document = {
                        "reference_project": str(reference_path),
                        "cases": {name: {"admission": str(admission)}},
                    }
                    if failure == "top":
                        project["design"] = "wrong_top"
                        (project_path.parent / "flow.tcl").write_text(
                            "read_verilog mapped.v\nlink_design wrong_top\nglobal_route\n"
                        )
                    if failure == "strategy":
                        with (project_path.parent / "flow.tcl").open("a") as stream:
                            stream.write("set_global_routing_layer_adjustment met1-met5 0.9\n")
                    if failure == "technology":
                        (project_path.parent / "technology/cells.lef").write_text("changed cells\n")
                    if failure == "constraints":
                        (project_path.parent / "functional.sdc").write_text("create_clock -period 200\n")
                    if failure == "duplicate_link":
                        with (reference_path.parent / "flow.tcl").open("a") as stream:
                            stream.write("link_design gcd\n")
                    with patch.object(comparison_protocol, "load_physical_project", side_effect=[project, reference]):
                        if failure is None:
                            comparison_protocol.verify_project(document, project_path, name)
                        else:
                            with self.assertRaises(ValueError):
                                comparison_protocol.verify_project(document, project_path, name)
