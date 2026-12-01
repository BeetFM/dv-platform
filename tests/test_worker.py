import tempfile
import unittest
from pathlib import Path

from openroad_agent.config import AgentError
from openroad_agent.worker import report_summary, trial_feedback, validate_assessment


class WorkerTests(unittest.TestCase):
    def test_legalization_diagnostics_survive_a_long_list_of_unplaced_cells(self):
        with tempfile.TemporaryDirectory() as folder:
            text = ("[INFO DPL-0006] Core area: 31991.55 um^2, Instances area: 21092.20 um^2, Utilization: 65.9%\n"
                    "[WARNING RSZ-0062] Unable to repair all setup violations.\n"
                    "[INFO DPL-0034] Detailed placement failed on the following 315 instances:\n")
            text += "".join(f"[INFO DPL-0035] unplaced_{i}\n" for i in range(600))
            text += "[ERROR DPL-0036] Detailed placement failed inside DPL.\n"
            Path(folder, "tool.log").write_text(text)
            report = dict.fromkeys(("node_id", "stage", "operation", "repairs", "worker", "parameters", "metrics", "success", "error", "predecessor", "reason"))
            summary = report_summary({**report, "folder": folder})
            signals = "\n".join(summary["diagnostics"])
            self.assertNotIn("Utilization", summary["log_tail"])
            self.assertIn("Utilization: 65.9%", signals)
            self.assertIn("315 instances", signals)
            self.assertIn("RSZ-0062", signals)
            self.assertIn("DPL-0036", signals)
            self.assertNotIn("unplaced_", signals)
            self.assertLessEqual(len(summary["diagnostics"]), 6)

    def test_comparisons_use_measured_trials_and_expose_parameter_changes(self):
        first = {"node_id": "first", "parameters": {"density": 0.6}, "success": True,
                 "metrics": {"setup_slack_ns": -0.5, "hold_slack_ns": 0.05, "tns_ns": -20, "cell_area_um2": 140}}
        failed = {"node_id": "failed", "parameters": {"density": 0.55}, "success": False, "metrics": None}
        latest = {"node_id": "latest", "parameters": {"density": 0.5}, "success": True,
                  "metrics": {"setup_slack_ns": -0.45, "hold_slack_ns": 0.04, "tns_ns": -18, "cell_area_um2": 145}}
        result = trial_feedback([first, failed, latest])
        self.assertEqual(result["comparison_report"], "first")
        self.assertEqual(result["parameter_changes"], {"density": {"from": 0.55, "to": 0.5}})
        self.assertAlmostEqual(result["metric_deltas"]["setup_slack_ns"], 0.05)
        self.assertAlmostEqual(result["metric_deltas"]["hold_slack_ns"], -0.01)
        self.assertEqual(result["metric_deltas"]["tns_ns"], 2)
        self.assertEqual(result["metric_deltas"]["cell_area_um2"], 5)
        self.assertIsNone(trial_feedback([first, failed])["metric_deltas"])
        self.assertIsNone(trial_feedback([])["latest_report"])

    def test_assessment_requires_current_evidence_and_bounded_nonempty_summaries(self):
        valid = {"report": "latest", "observation": "DPL failed after resizing.",
                 "hypothesis": "Padding limits legal placement space.",
                 "expected_effect": "Remove padding to recover a legal checkpoint, then measure setup."}
        validate_assessment(valid, "latest")
        for bad in (None, {}, {**valid, "report": "stale"}, {**valid, "observation": " "},
                    {**valid, "hypothesis": "x" * 401}, {**valid, "expected_effect": []}, {**valid, "command": "exit"}):
            with self.subTest(bad=bad), self.assertRaises(AgentError):
                validate_assessment(bad, "latest")
