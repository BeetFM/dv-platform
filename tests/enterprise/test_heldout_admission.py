from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import verify_artifacts
from scripts.qualification.heldout_admission import admit


class HeldoutAdmissionTests(TestCase):
    def fixture(self, root):
        source = root / "fixture/uart"
        source.mkdir(parents=True)
        (source / "uart.v").write_text("module uart(); endmodule\n")
        (source / "vectors.sv").write_text("module vectors(); endmodule\n")
        write_document(
            source.parent / "upstream.json",
            {
                "blocks": {
                    "uart": {
                        "top": "uart",
                        "origin_group": "UART origin",
                        "parameters": {"DATA_WIDTH": 8},
                        "sources": ["uart.v"],
                        "sha256": {name: file_digest(source / name) for name in ("uart.v", "vectors.sv")},
                        "testbenches": [{"file": "vectors.sv", "top": "vectors", "marker": "vectors complete"}],
                    }
                }
            },
        )
        return source.parent

    def test_complete_functional_admission_retains_scope_parameters_and_hashes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = self.fixture(root)

            def native(_command, work, stage, **kwargs):
                for name in kwargs.get("expected", ()):
                    (work / name).write_text("synthetic simulation binary\n")
                (work / (stage + ".stdout.log")).write_text("vectors complete\n")

            with (
                patch("scripts.qualification.heldout_admission.FIXTURE", fixture),
                patch("scripts.qualification.heldout_admission.run_native", side_effect=native),
            ):
                result = admit("uart", root / "admission")
            self.assertEqual(result["status"], "functional_checks_passed")
            self.assertEqual(result["parameters"], {"DATA_WIDTH": 8})
            self.assertEqual(result["sources"], ["source/uart.v"])
            self.assertIsNone(result["physical_project"])
            self.assertFalse(result["evaluation_started"])
            self.assertFalse(result["signoff_approved"])
            verify_artifacts(root / "admission", result["artifacts"])

    def test_unknown_or_modified_sources_stop_before_native_execution(self):
        for kind in ("unknown", "changed"):
            with TemporaryDirectory() as directory, self.subTest(kind=kind):
                root = Path(directory)
                fixture = self.fixture(root)
                if kind == "changed":
                    (fixture / "uart/uart.v").write_text("changed source\n")
                with (
                    patch("scripts.qualification.heldout_admission.FIXTURE", fixture),
                    patch("scripts.qualification.heldout_admission.run_native") as native,
                    self.assertRaises(ValueError),
                ):
                    admit("missing" if kind == "unknown" else "uart", root / "admission")
                native.assert_not_called()
                self.assertFalse((root / "admission").exists())

    def test_explicit_development_fixture_keeps_the_reserved_fixture_independent(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = self.fixture(root)

            def native(command, work, stage, **kwargs):
                if stage == "compile":
                    self.assertEqual(command[command.index("-I") + 1], str((root / "admission/source").resolve()))
                for name in kwargs.get("expected", ()):
                    (work / name).write_text("synthetic simulation binary\n")
                (work / (stage + ".stdout.log")).write_text("vectors complete\n")

            with (
                patch("scripts.qualification.heldout_admission.FIXTURE", root / "unused-reserved-fixture"),
                patch("scripts.qualification.heldout_admission.run_native", side_effect=native),
            ):
                result = admit("uart", root / "admission", fixture_root=fixture)
            self.assertEqual(result["status"], "functional_checks_passed")
            verify_artifacts(root / "admission", result["artifacts"])

    def test_missing_completion_error_output_and_mutated_snapshot_cannot_be_admitted(self):
        for kind in ("missing", "error", "snapshot", "manifest"):
            with TemporaryDirectory() as directory, self.subTest(kind=kind):
                root = Path(directory)
                fixture = self.fixture(root)

                def native(_command, work, stage, kind=kind, fixture=fixture, **kwargs):
                    for name in kwargs.get("expected", ()):
                        (work / name).write_text("synthetic simulation binary\n")
                    text = "" if kind == "missing" else "vectors complete\n"
                    if kind == "error":
                        text += "ERROR: wrong output\n"
                    elif kind == "snapshot":
                        (work.parent / "source/uart.v").write_text("modified during simulation\n")
                    elif kind == "manifest":
                        (fixture / "upstream.json").write_text("{}\n")
                    (work / (stage + ".stdout.log")).write_text(text)

                with (
                    patch("scripts.qualification.heldout_admission.FIXTURE", fixture),
                    patch("scripts.qualification.heldout_admission.run_native", side_effect=native),
                    self.assertRaises(ValueError),
                ):
                    admit("uart", root / "admission")
                self.assertFalse((root / "admission/admission.json").exists())
