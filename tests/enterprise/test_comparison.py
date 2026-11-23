import os
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from scripts.qualification import comparison


class ComparisonTests(TestCase):
    def test_serial_runs_keep_all_seeds_and_independently_regenerate_accepted_results(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            document = {"cases": {"gcd": {}}, "purpose": "development_control"}
            seen = []

            def execute(document, protocol, digest, name, arm, output, common=None, seed=None):
                progress = read_document(root / "run/comparison.json")
                self.assertEqual(progress["status"], "running")
                seen.append((arm, seed))
                output.mkdir(parents=True)
                result = output / "result.json"
                write_document(
                    result,
                    {
                        "identity": {"pd-final.odb": "same"},
                        "metrics": {"setup_wns_ns": 1.0},
                        "verification": {"equivalence_source": {"status": "passed", "metrics": {}}},
                    },
                )
                return {
                    "status": "completed",
                    "electrical_closed": True,
                    "result": str(result),
                    "result_sha256": file_digest(result),
                }

            with (
                patch.object(comparison, "verify_protocol", return_value=document),
                patch.object(comparison, "_execute", side_effect=execute),
            ):
                result = comparison.run(root / "protocol.json", "0" * 64, root / "run", ["gcd"])
            self.assertEqual(result["status"], "completed")
            self.assertEqual([seed for arm, seed in seen if arm == "tuner"], [1, 7, 42])
            self.assertEqual(sum(arm == "common" for arm, _ in seen), 2)
            case = result["cases"]["gcd"]
            for arm in ("model_off", "native", "custom"):
                self.assertEqual(len(case["arms"][arm]), 2)
                self.assertTrue(case["arms"][arm][0]["independent_repeat_matches"])

    def test_failed_common_case_is_retained_for_every_arm_and_all_tuner_seeds(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            document = {"cases": {"picorv32": {}}, "purpose": "development_control"}
            with (
                patch.object(comparison, "verify_protocol", return_value=document),
                patch.object(comparison, "_execute", return_value={"status": "command_failed"}) as execute,
            ):
                result = comparison.run(root / "protocol", "0" * 64, root / "run")
            execute.assert_called_once()
            arms = result["cases"]["picorv32"]["arms"]
            self.assertEqual(set(arms), {"model_off", "native", "custom", "tuner"})
            self.assertEqual([item["seed"] for item in arms["tuner"]], [1, 7, 42])
            self.assertTrue(all(not item["electrical_closed"] for values in arms.values() for item in values))

    def test_a_closed_partial_result_cannot_survive_a_budget_failure_or_wrong_identity(self):
        for kind in ("wall_budget_exhausted", "wrong_protocol", "cleanup_failed", "supervision_overhead"):
            with TemporaryDirectory() as directory, self.subTest(kind=kind):
                root = Path(directory)
                output = root / "arm"
                document = {
                    "python": sys.executable,
                    "limits": {"wall_seconds": 1, "cpu_seconds": 1, "memory_mb": 256, "threads": 1},
                    "cpu_affinity": [0],
                }

                def process(*args, output=output, kind=kind, **kwargs):
                    passed = kind in {"wrong_protocol", "supervision_overhead"}
                    budget = output / "budget"
                    budget.mkdir()
                    (budget / "stdout.log").write_text("partial native closure\n")
                    write_document(
                        budget / "execution.json",
                        {
                            "status": "passed" if passed else kind,
                            "returncode": 0 if passed else -15,
                            "remaining_processes": [424242] if kind == "cleanup_failed" else [],
                            "artifacts": {"stdout.log": file_digest(budget / "stdout.log")},
                            "elapsed_seconds": 1.1,
                            "accounting": {"cpu_seconds": 0.8, "peak_rss_kib": 1000},
                        },
                    )
                    (output / "worker").mkdir()
                    write_document(
                        output / "worker/result.json",
                        {
                            "status": "completed",
                            "electrical_closed": True,
                            "case": "gcd",
                            "arm": "custom",
                            "seed": None,
                            "protocol_sha256": "1" * 64 if kind == "wrong_protocol" else "0" * 64,
                            "source_validation": "passed",
                            "model_calls": 0,
                        },
                    )
                    return SimpleNamespace(returncode=0 if passed else 1)

                with (
                    patch.object(comparison, "_command", return_value=["fixture"]),
                    patch.object(comparison.subprocess, "run", side_effect=process),
                    patch.object(comparison.time, "monotonic", side_effect=[100, 101.1])
                    if kind == "supervision_overhead"
                    else nullcontext(),
                ):
                    if kind == "cleanup_failed":
                        with self.assertRaisesRegex(RuntimeError, "live descendants"):
                            comparison._execute(document, root / "protocol", "0" * 64, "gcd", "custom", output)
                        result = read_document(output / "execution.json")
                    else:
                        result = comparison._execute(document, root / "protocol", "0" * 64, "gcd", "custom", output)
                self.assertFalse(result["electrical_closed"])
                self.assertNotEqual(result["status"], "completed")
                self.assertTrue((output / "worker/result.json").is_file())
                if kind == "supervision_overhead":
                    self.assertEqual(result["status"], "budget_exhausted")

    def test_real_phase_accounts_for_reaped_native_children_and_supervision(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "phase"
            document = {
                "python": sys.executable,
                "limits": {"wall_seconds": 10, "cpu_seconds": 4, "memory_mb": 512, "threads": 1},
                "cpu_affinity": sorted(os.sched_getaffinity(0))[:1],
            }
            child = "import time\nstart=time.process_time()\nwhile time.process_time()-start < 0.15: pass"
            worker = (
                "import json,subprocess,sys\nfrom pathlib import Path\n"
                + f"subprocess.run([sys.executable,'-c',{child!r}],check=True)\n"
                + f"p=Path({str(output / 'worker')!r});p.mkdir()\n"
                + "data={'status':'completed','electrical_closed':False,'source_validation':'passed','model_calls':0,'case':'gcd','arm':'model_off','seed':None,'protocol_sha256':'0'*64}\n(p/'result.json').write_text(json.dumps(data))\n"
            )
            with patch.object(comparison, "_command", return_value=[sys.executable, "-c", worker]):
                result = comparison._execute(document, root / "protocol", "0" * 64, "gcd", "model_off", output)
            self.assertEqual(result["status"], "completed")
            self.assertGreaterEqual(result["workload_cpu_seconds"], 0.15)
            self.assertGreaterEqual(result["cpu_seconds"] + 1e-6, result["workload_cpu_seconds"])
            self.assertGreaterEqual(result["elapsed_seconds"], result["workload_elapsed_seconds"])
            self.assertGreaterEqual(result["dispatch_cpu_seconds"], 0)

    def test_development_control_cannot_start_heldout_even_with_a_valid_protocol(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch.object(
                    comparison,
                    "verify_protocol",
                    return_value={"purpose": "development_control", "cases": {"uart": {}}},
                ),
                patch.object(comparison, "_execute") as execute,
            ):
                with self.assertRaisesRegex(ValueError, "cannot start held-out"):
                    comparison.run(root / "protocol", "0" * 64, root / "run", ["uart"])
                execute.assert_not_called()
            self.assertFalse((root / "run").exists())

    def test_already_closed_baseline_stops_every_arm_without_loading_a_controller(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            common = root / "result.json"
            qualification = root / "evidence.json"
            write_document(common, {"qualification": str(qualification)})
            for arm in ("native", "custom", "tuner"):
                with (
                    self.subTest(arm=arm),
                    patch.object(comparison.electrical_repair, "load_qualification", return_value={}),
                    patch.object(
                        comparison.electrical_repair,
                        "compare_candidate",
                        return_value={"assessment": {"timing_closed": True}},
                    ),
                    patch.object(comparison.native_repair, "run") as native,
                    patch.object(comparison.electrical_repair, "run") as custom,
                    patch.object(comparison.tuner_repair, "run") as tuner,
                ):
                    self.assertEqual(
                        comparison._repair({}, arm, common, root / arm, 1 if arm == "tuner" else None), qualification
                    )
                    native.assert_not_called()
                    custom.assert_not_called()
                    tuner.assert_not_called()

    def test_failed_native_work_still_checks_frozen_sources_and_retains_both_errors(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            document = {"cases": {"gcd": {}}, "purpose": "development_control"}
            with (
                patch.object(comparison, "verify_protocol", side_effect=[document, ValueError("source changed")]),
                patch.object(comparison, "_common", side_effect=ValueError("source equivalence unproven")),
            ):
                result = comparison.worker(root / "protocol", "0" * 64, "gcd", "common", root / "worker", None, None)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["source_validation"], "failed")
            self.assertIn("equivalence unproven", result["error"])
            self.assertIn("source changed", result["source_validation_error"])
            self.assertFalse(result["electrical_closed"])
