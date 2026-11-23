import hashlib
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from scripts.qualification import comparison_report as reports
from scripts.qualification.comparison_protocol import DEVELOPMENT, HELDOUT, RULES
from scripts.qualification.sky130 import ROOT

PROTOCOL_BYTES = b"comparison protocol fixture\n"
PROTOCOL_SHA = hashlib.sha256(PROTOCOL_BYTES).hexdigest()


class ComparisonReportTests(TestCase):
    def cases(self):
        return {
            name: {
                "common": {"closed": False},
                "arms": {arm: {"closed": False, "end_to_end_seconds": None} for arm in RULES["arms"]},
            }
            for name in DEVELOPMENT | HELDOUT
        }

    def closed(self, cases, name, arm, seconds=100):
        cases[name]["arms"][arm] = {"closed": True, "end_to_end_seconds": seconds}

    def test_unique_recovery_requires_every_reference_to_fail_and_no_lower_corpus_rate(self):
        cases = self.cases()
        for name in ("uart", "spi"):
            self.closed(cases, name, "custom")
        result = reports.adoption(cases, complete=True)
        self.assertTrue(result["adoption_gate_met"])
        self.assertEqual(result["qualified_closure_rates"]["custom"], 0.2)
        self.closed(cases, "spi", "native")
        self.assertFalse(reports.adoption(cases, complete=True)["adoption_gate_met"])
        for name in ("aes", "matrix", "gcd"):
            self.closed(cases, name, "native")
        self.assertFalse(reports.adoption(cases, complete=True)["no_lower_full_corpus_closure_rate"])

    def test_time_gate_uses_matched_heldout_failures_and_all_available_repair_references(self):
        cases = self.cases()
        for name in HELDOUT:
            for arm, seconds in (("custom", 70), ("native", 100), ("tuner", 110)):
                self.closed(cases, name, arm, seconds)
        result = reports.adoption(cases, complete=True)
        self.assertTrue(result["adoption_gate_met"])
        self.assertAlmostEqual(result["median_end_to_end_time_ratios"]["native"], 0.7)
        for name in HELDOUT:
            cases[name]["common"]["closed"] = True
        self.assertFalse(reports.adoption(cases, complete=True)["adoption_gate_met"])
        for name in HELDOUT:
            cases[name]["common"]["closed"] = False
            self.closed(cases, name, "tuner", 60)
        self.assertFalse(reports.adoption(cases, complete=True)["adoption_gate_met"])

    def test_partial_empty_or_unmeasured_results_cannot_establish_adoption(self):
        cases = self.cases()
        self.assertFalse(reports.adoption(cases, complete=True)["adoption_gate_met"])
        for name in HELDOUT:
            self.closed(cases, name, "custom")
        partial = reports.adoption(cases, complete=False)
        self.assertIsNone(partial["adoption_gate_met"])
        self.assertTrue(all(value is None for value in partial["qualified_closure_rates"].values()))
        with self.assertRaisesRegex(ValueError, "entire frozen corpus"):
            reports.adoption({"uart": cases["uart"]}, complete=True)
        cases["uart"]["arms"]["custom"]["end_to_end_seconds"] = 0
        with self.assertRaisesRegex(ValueError, "positive"):
            reports.adoption(cases, complete=True)

    def phase(self, root, name="gcd", *, failed=False):
        root.mkdir(parents=True)
        protocol = root / "protocol.json"
        protocol.write_bytes(PROTOCOL_BYTES)
        budget_root = root / "budget"
        budget_root.mkdir()
        (budget_root / "stdout.log").write_text("native attempt retained\n")
        document = {
            "python": sys.executable,
            "limits": {"wall_seconds": 60, "cpu_seconds": 60, "memory_mb": 4096, "threads": 1},
            "cpu_affinity": [0],
            "equivalence_memory_mb": 4096,
            "files": {str(ROOT / "scripts/qualification/compute_budget.py"): "a" * 64},
        }
        budget = {
            "status": "command_failed" if failed else "passed",
            "returncode": 1 if failed else 0,
            "remaining_processes": [],
            "limits": document["limits"],
            "cpu_affinity": [0],
            "runner_sha256": "a" * 64,
            "artifacts": {"stdout.log": file_digest(budget_root / "stdout.log")},
            "elapsed_seconds": 3,
            "accounting": {"cpu_seconds": 2, "peak_rss_kib": 1000},
        }
        budget["command"] = reports._command(document, protocol, PROTOCOL_SHA, name, "common", root, None, None)
        write_document(budget_root / "execution.json", budget)
        qualification = root / "qualification.json"
        write_document(
            qualification, {"qualification_scope": "full_native", "equivalence_memory_mb": 4096, "model_calls": 0}
        )
        identity = {key: "b" * 64 for key in ("pd-final.odb", "pd-export.v", "pd-final.def")}
        qualified = {
            "path": str(qualification),
            "root": root,
            "analysis": {
                "artifacts": identity,
                "metrics": {"setup_wns_ns": 1},
                "clocks": {"clk": 100},
                "scenarios": {str(i): {} for i in range(9)},
            },
            "release": {
                "release_sha256": "c" * 64,
                "checks": {
                    key: {"status": "passed", "metrics": {"comparison_scope": "matched_ports_and_internal_signals"}}
                    for key in ("equivalence_source", "equivalence_final")
                },
            },
        }
        decision = {"assessment": {"timing_closed": True}, "regressions": [], "verification_regressions": []}
        worker = {
            "status": "failed" if failed else "completed",
            "source_validation": "passed",
            "model_calls": 0,
            "case": name,
            "arm": "common",
            "seed": None,
            "protocol_sha256": PROTOCOL_SHA,
            "qualification": str(qualification),
            "release_sha256": "c" * 64,
            "identity": identity,
            "metrics": qualified["analysis"]["metrics"],
            "assessment": decision,
            "electrical_closed": True,
            "error": "unproven source" if failed else None,
        }
        result_path = root / "result.json"
        write_document(result_path, worker)
        entry = {
            "status": "command_failed" if failed else "completed",
            "case": name,
            "arm": "common",
            "seed": None,
            "protocol_sha256": PROTOCOL_SHA,
            "budget": str(budget_root / "execution.json"),
            "budget_sha256": file_digest(budget_root / "execution.json"),
            "result": str(result_path),
            "result_sha256": file_digest(result_path),
            "elapsed_seconds": 4,
            "cpu_seconds": 3,
            "workload_elapsed_seconds": 3,
            "workload_cpu_seconds": 2,
            "dispatch_cpu_seconds": 0.1,
            "peak_rss_kib": 1000,
            "electrical_closed": not failed,
        }
        return document, entry, qualified, decision

    def test_failed_budget_never_salvages_a_closed_partial_qualification(self):
        with TemporaryDirectory() as directory:
            document, entry, _, _ = self.phase(Path(directory) / "phase", failed=True)
            with patch.object(reports, "load_qualification") as load:
                summary, qualified = reports._phase(entry, document, PROTOCOL_SHA, "gcd", "common", None)
                load.assert_not_called()
            self.assertFalse(summary["closed"])
            self.assertIsNone(qualified)
            self.assertEqual(summary["resources"]["cpu_seconds"], 3)

    def test_report_rechecks_native_proofs_identity_metrics_scope_and_resource_accounting(self):
        for failure in (
            None,
            "budget_sha",
            "worker_sha",
            "accounting",
            "identity",
            "metrics",
            "ports",
            "source_proof",
            "command",
        ):
            with TemporaryDirectory() as directory, self.subTest(failure=failure):
                document, entry, qualified, decision = self.phase(Path(directory) / "phase")
                worker = read_document(Path(entry["result"]))
                if failure == "command":
                    budget_path = Path(entry["budget"])
                    budget = read_document(budget_path)
                    budget["command"].append("--changed-clock")
                    write_document(budget_path, budget)
                    entry["budget_sha256"] = file_digest(budget_path)
                if failure == "budget_sha":
                    entry["budget_sha256"] = "f" * 64
                if failure == "worker_sha":
                    entry["result_sha256"] = "f" * 64
                if failure == "accounting":
                    entry["workload_cpu_seconds"] = 0
                if failure == "identity":
                    worker["identity"]["pd-final.odb"] = "f" * 64
                if failure == "metrics":
                    worker["metrics"]["setup_wns_ns"] = 2
                if failure == "ports":
                    qualified["release"]["checks"]["equivalence_source"]["metrics"]["comparison_scope"] = "ports"
                if failure == "source_proof":
                    qualified["release"]["checks"]["equivalence_source"]["status"] = "failed"
                if failure in {"identity", "metrics"}:
                    write_document(Path(entry["result"]), worker)
                    entry["result_sha256"] = file_digest(Path(entry["result"]))
                with (
                    patch.object(reports, "load_qualification", return_value=qualified),
                    patch.object(reports, "compare_candidate", return_value=decision),
                    patch.object(reports, "verify_project"),
                ):
                    if failure is None:
                        summary, _ = reports._phase(entry, document, PROTOCOL_SHA, "gcd", "common", None)
                        self.assertTrue(summary["closed"])
                    else:
                        with self.assertRaises(ValueError):
                            reports._phase(entry, document, PROTOCOL_SHA, "gcd", "common", None)

    def test_native_clock_report_precision_still_requires_original_period_and_one_clock(self):
        for clocks, valid in (
            ({"clk": 99.99999717180685}, True),
            ({"clk": 100.00002}, False),
            ({"clk": 100.0, "other": 100.0}, False),
            ({}, False),
        ):
            with TemporaryDirectory() as directory, self.subTest(clocks=clocks):
                document, entry, qualified, decision = self.phase(Path(directory) / "phase")
                qualified["analysis"]["clocks"] = clocks
                worker = read_document(Path(entry["result"]))
                with (
                    patch.object(reports, "load_qualification", return_value=qualified),
                    patch.object(reports, "compare_candidate", return_value=decision),
                    patch.object(reports, "verify_project"),
                ):
                    if valid:
                        summary, _ = reports._qualified(worker, entry, document, "gcd", None, None)
                        self.assertTrue(summary["closed"])
                    else:
                        with self.assertRaises(ValueError):
                            reports._qualified(worker, entry, document, "gcd", None, None)

    def test_complete_failed_corpus_is_reported_and_dispatch_cpu_is_not_counted_twice(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cases = {}
            for name in sorted(DEVELOPMENT | HELDOUT):
                document, common, _, _ = self.phase(root / name, name, failed=True)
                arms = {
                    arm: [
                        {"status": "blocked_by_common", "seed": seed, "electrical_closed": False}
                        for seed in (RULES["seeds"] if arm == "tuner" else [None])
                    ]
                    for arm in RULES["arms"]
                }
                cases[name] = {"common": common, "arms": arms}
            document.update(
                purpose="heldout_evaluation",
                cases={
                    name: {"split": "heldout" if name in HELDOUT else "development", "origin_group": name}
                    for name in cases
                },
            )
            comparison = root / "comparison.json"
            write_document(
                comparison,
                {
                    "status": "completed",
                    "protocol_sha256": PROTOCOL_SHA,
                    "cases": cases,
                    "driver_cpu_seconds": 5,
                    "driver_elapsed_seconds": 100,
                },
            )
            with patch.object(reports, "verify_protocol", return_value=document):
                result = reports.report(root / "protocol", PROTOCOL_SHA, comparison, root / "report.json")
            self.assertEqual(result["completed_cases"], 10)
            self.assertFalse(result["adoption"]["adoption_gate_met"])
            self.assertAlmostEqual(result["actual_resources"]["cpu_seconds_total"], 34)
            self.assertIsNone(result["manual_interventions"])
            self.assertIsNone(result["gpu_hours"])

    def test_one_missing_seed_or_unreproduced_result_cannot_count_as_a_closed_case(self):
        entry = {"status": "completed", "result": "fixture", "elapsed_seconds": 1, "cpu_seconds": 1}
        measured = {"status": "completed", "closed": True, "resources": {"elapsed_seconds": 1, "cpu_seconds": 1}}
        with (
            patch.object(reports, "_phase", return_value=(measured, {})),
            patch.object(reports, "_same_result", return_value=True),
        ):
            tuner = reports._arm("tuner", [entry, entry], {}, PROTOCOL_SHA, "gcd", entry, {}, None, None)
            self.assertFalse(tuner["closed"])
            self.assertFalse(tuner["complete"])
        with (
            patch.object(reports, "_phase", side_effect=lambda *a, **k: (deepcopy(measured), {})),
            patch.object(reports, "_same_result", return_value=False),
        ):
            custom = reports._arm("custom", [entry], {}, PROTOCOL_SHA, "gcd", entry, {}, entry, {})
            self.assertFalse(custom["closed"])
