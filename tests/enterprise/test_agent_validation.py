from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.enterprise.agent_validation import validate_finalist
from dv_platform.physical_design import file_digest, write_document
from dv_platform.release import _copy_files
from dv_platform.signoff import read_document
from tests.support.signoff import project_v2

BACKEND = "dv_platform.enterprise.agent_validation"


class AgentValidationTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.project_path, self.project, _ = project_v2(self.root / "source")
        self.work = self.root / "measured"
        _copy_files(self.project_path.parent, self.work, self.project["inputs"])
        artifacts = {
            self.project["deliverables"]["odb"],
            self.project["deliverables"]["netlist"],
            "mapped.v",
            *(view["parasitics"] for view in self.project["scenarios"]),
        }
        for name in artifacts:
            target = self.work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("synthetic measured artifact\n")
        self.analysis_path = self.work / "analysis.json"
        write_document(
            self.analysis_path,
            {
                "scenarios": {view["name"]: {} for view in self.project["scenarios"]},
                "artifacts": {name: file_digest(self.work / name) for name in artifacts},
            },
        )
        self.output = self.root / "summary"
        pinned = patch("dv_platform.signoff._pinned_sky130_files", return_value={})
        pinned.start()
        self.addCleanup(pinned.stop)
        self.native = {}
        returns = {
            "stream_layout": ["results/design.gds"],
            "klayout_drc": {"violations": 0},
            "magic_extract": {"complete": True, "drc_violations": 0, "antenna_violations": 0},
            "netgen_lvs": {"matched_uniquely": True},
            "electrical_connectivity": {"violations": 0},
            "density_check": {"complete": True, "violations": 0},
        }
        for name, result in returns.items():
            context = patch(f"{BACKEND}.{name}", return_value=result)
            self.native[name] = context.start()
            self.addCleanup(context.stop)
        context = patch("dv_platform.enterprise.signoff.prove_equivalence", side_effect=self.proof)
        self.prove = context.start()
        self.addCleanup(context.stop)

    def proof(self, reference, candidate, libraries, design, output, *, timeout, memory_mb):
        self.assertTrue(reference.is_relative_to(self.work))
        self.assertTrue(candidate.is_relative_to(self.work))
        self.assertTrue(output.is_relative_to(self.work / "agent-validation"))
        self.assertEqual(memory_mb, 4096)
        self.assertEqual(design, self.project["design"])
        output.mkdir(parents=True)
        (output / "proof.log").write_text("synthetic complete proof\n")
        return {"status": "passed", "proven_output_bits": 3, "proven_next_state_bits": 4}

    def validate(self):
        return validate_finalist(self.project_path, self.analysis_path, self.output)

    def test_complete_proof_failure_prevents_layout_and_acceptance(self):
        self.prove.side_effect = [ValueError("complete transition proof failed"), {"status": "passed"}]
        result = self.validate()
        self.assertFalse(result["passed"])
        self.assertEqual(result["logical_equivalence"], "failed")
        self.assertEqual(result["checks"]["equivalence_source"]["status"], "failed")
        for native in self.native.values():
            native.assert_not_called()
        self.assertFalse(result["signoff_approved"])

    def test_magic_antenna_failure_blocks_acceptance_when_both_drc_checks_pass(self):
        self.native["magic_extract"].return_value["antenna_violations"] = 7
        result = self.validate()
        self.assertFalse(result["passed"])
        self.assertEqual(result["logical_equivalence"], "passed")
        self.assertEqual(result["checks"]["drc_magic"]["status"], "passed")
        self.assertEqual(result["checks"]["drc_klayout"]["status"], "passed")
        self.assertEqual(result["checks"]["antenna"]["status"], "failed")

    def test_unknown_density_is_not_a_passing_layout(self):
        self.native["density_check"].side_effect = RuntimeError("block below density deck window")
        result = self.validate()
        self.assertFalse(result["passed"])
        self.assertEqual(result["checks"]["density"]["status"], "unknown")
        self.assertEqual(result["independent_layout"], "incomplete_or_failed")

    def test_missing_layout_checks_after_stream_failure_cannot_pass(self):
        self.native["stream_layout"].side_effect = RuntimeError("GDS streaming unavailable")
        result = self.validate()
        self.assertFalse(result["passed"])
        self.assertNotIn("density", result["checks"])
        self.assertEqual(result["independent_layout"], "incomplete_or_failed")
        for name, native in self.native.items():
            if name != "stream_layout":
                native.assert_not_called()

    def test_full_suite_passes_without_signoff_and_retains_only_a_summary_outside_work(self):
        result = self.validate()
        self.assertTrue(result["passed"])
        self.assertEqual(self.prove.call_count, 2)
        for name in (
            "equivalence_source",
            "equivalence_final",
            "drc_klayout",
            "drc_magic",
            "antenna",
            "lvs",
            "erc",
            "density",
        ):
            self.assertEqual(result["checks"][name]["status"], "passed")
        for native in self.native.values():
            work, _, stage = native.call_args.args
            self.assertEqual(work, self.work)
            self.assertEqual(stage, self.work / "agent-validation")
        self.assertEqual(result["analysis_sha256"], file_digest(self.analysis_path))
        self.assertFalse(result["signoff_approved"])
        self.assertEqual([path.name for path in self.output.iterdir()], ["validation.json"])
        self.assertEqual(read_document(self.output / "validation.json"), result)
        self.assertTrue((self.work / "agent-validation/equivalence_source/proof.log").is_file())

    def test_measured_artifact_mutation_during_verification_prevents_a_success_summary(self):
        def mutate(*_args):
            (self.work / self.project["deliverables"]["odb"]).write_text("mutated measured database\n")
            return {"violations": 0}

        self.native["klayout_drc"].side_effect = mutate
        with self.assertRaisesRegex(ValueError, "artifact changed"):
            self.validate()
        self.assertFalse((self.output / "validation.json").exists())
