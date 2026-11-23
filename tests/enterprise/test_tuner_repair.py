from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.qualification.tuner_repair import run, score_metrics, validate_point, verify_upstream
from tests.enterprise.test_physical_optimization import candidate


class TunerRepairTests(TestCase):
    def test_closed_baseline_stops_before_loading_the_search_or_running_native_candidates(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "upstream"
            source.mkdir()
            (source / "source-lock.json").write_text("{}")
            (root / "uv.lock").write_text("synthetic environment lock")
            evidence, baseline_path = root / "evidence.json", root / "baseline.json"
            evidence.write_text("synthetic source")
            baseline_path.write_text("synthetic baseline")
            closed = candidate(wns=0.2, tns=0)
            closed["metrics"]["cap_slack_percent"] = 4.3
            baseline = {
                "analysis": closed,
                "release": {
                    "checks": {
                        name: {"status": "passed", "metrics": {}}
                        for name in ("equivalence_source", "equivalence_final")
                    }
                },
            }
            with (
                patch("scripts.qualification.tuner_repair.verify_upstream"),
                patch("scripts.qualification.tuner_repair.sys.prefix", str(root / ".venv")),
                patch("scripts.qualification.tuner_repair.load_qualification", return_value=baseline),
                patch("scripts.qualification.tuner_repair._verify_baseline"),
                patch("scripts.qualification.tuner_repair._load_upstream") as load,
                patch("scripts.qualification.tuner_repair.run_native_repair") as native,
            ):
                record = run(evidence, baseline_path, source, root / "run", seed=7)
            self.assertEqual(record["status"], "already_closed")
            self.assertTrue(record["electrical_closed"])
            self.assertEqual(record["trials"], [])
            self.assertEqual(record["selected"], "baseline")
            load.assert_not_called()
            native.assert_not_called()

    def test_search_controls_cannot_change_constraints_or_inject_commands(self):
        validate_point({"CAP_MARGIN": 20, "SLEW_MARGIN": 10})
        for invalid in (
            {"CAP_MARGIN": 20, "SLEW_MARGIN": 20, "_SDC_CLK_PERIOD": 1000},
            {"CAP_MARGIN": True, "SLEW_MARGIN": 20},
            {"CAP_MARGIN": "0;exec bad", "SLEW_MARGIN": 20},
            {"CAP_MARGIN": 15, "SLEW_MARGIN": 20},
            {"CAP_MARGIN": float("nan"), "SLEW_MARGIN": 20},
        ):
            with self.subTest(point=invalid), self.assertRaises(ValueError):
                validate_point(invalid)

    def test_unadmitted_source_lock_is_rejected_before_loading_its_paths(self):
        with TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "source-lock.json").write_text('{"files":[{"path":"../outside"}]}')
            with patch("scripts.qualification.tuner_repair.read_document") as read:
                with self.assertRaisesRegex(ValueError, "source lock"):
                    verify_upstream(source)
                read.assert_not_called()

    def test_incomplete_closure_uncalibrated_execution_or_regression_cannot_get_a_score(self):
        allowed = {"assessment": {"timing_closed": True}, "regressions": [], "verification_regressions": []}
        for failure in ("calibration", "closure", "requirements", "proof"):
            decision = deepcopy(allowed)
            measured = {"status": "measured"}
            if failure == "calibration":
                measured["status"] = "uncalibrated"
            elif failure == "closure":
                decision["assessment"]["timing_closed"] = False
            elif failure == "requirements":
                decision["regressions"] = ["scenario:worst:cap_slack_percent"]
            else:
                decision["verification_regressions"] = ["equivalence_final"]
            with self.subTest(failure=failure):
                self.assertEqual(score_metrics(measured, {}, decision), {"worst_slack": "ERR"})

    def test_score_uses_fixed_native_clock_worst_view_and_actual_die_area(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            definition = root / "pd-final.def"
            definition.write_text("UNITS DISTANCE MICRONS 1000 ;\nDIEAREA ( 10 20 ) ( 200010 300020 ) ;\n")
            candidate = {
                "analysis": {
                    "directory": str(root),
                    "clocks": {"clk": 100.0},
                    "metrics": {"setup_wns_ns": 85.0, "drc_violations": 0.0},
                }
            }
            decision = {"assessment": {"timing_closed": True}, "regressions": [], "verification_regressions": []}
            measured = {"status": "measured"}
            self.assertEqual(
                score_metrics(measured, candidate, decision),
                {"clk_period": 100.0, "worst_slack": 85.0, "num_drc": 0.0, "die_area": 60000.0},
            )
            for malformed in ("", "UNITS DISTANCE MICRONS 0 ;\nDIEAREA ( 0 0 ) ( 20 20 ) ;\n"):
                definition.write_text(malformed)
                with self.assertRaises(ValueError):
                    score_metrics(measured, candidate, decision)
