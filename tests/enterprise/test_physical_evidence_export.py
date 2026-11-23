from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.enterprise.physical_evidence import (
    _electrical_reports,
    _pin_timing,
    parse_electrical_report,
    placement_gaps,
    verify_physical_evidence,
)
from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from tests.support.signoff import project_v2


def synthetic_export(root):
    snapshot = root / "snapshot"
    _, project, _ = project_v2(snapshot)
    (snapshot / "pd-final.odb").write_text("synthetic database; not native evidence\n")
    (snapshot / "exporter.py").write_text("# synthetic exporter\n")
    write_document(snapshot / "analysis.json", {})
    rows = [{"x": 0, "y": 0, "width": 100, "height": 10, "site_width": 5, "spacing": 5, "orient": "R0"}]
    net = {
        "name": "signal",
        "driver": {"pin": "driver/Y", "x": 0, "y": 0},
        "sinks": [{"pin": "sink/D", "x": 50, "y": 0}],
    }
    buffer = {"cell": "buffer", "width": 10, "height": 10}
    geometry = {
        "dbu_per_um": 1000,
        "nets": [net],
        "buffers": [buffer],
        "rows": rows,
        "obstacles": [],
        "skipped_nets": [],
    }
    write_document(snapshot / "geometry.json", geometry)
    write_document(snapshot / "violations.json", {"violations": []})
    metrics = {
        "requireds_complete": "1",
        "clock/0": "0",
        "load/0": "0.2",
        "cap/0/0": "0.01",
        "constrained/0/0": "0",
        "buffer/0/cap": "0.01",
        "buffer/0/valid": "1",
    }
    scenarios = [view["name"] for view in project["scenarios"]]
    for scenario in scenarios:
        write_document(snapshot / ("pins-" + scenario + ".json"), metrics)
    evidence = {
        "schema_version": 1,
        "design": project["design"],
        "units": {"distance": "dbu", "dbu_per_um": 1000, "time": "ns", "capacitance": "pF"},
        "project_sha256": file_digest(snapshot / "project.json"),
        "analysis_sha256": file_digest(snapshot / "analysis.json"),
        "exporter_sha256": file_digest(snapshot / "exporter.py"),
        "checkpoint": {"path": "snapshot/pd-final.odb", "sha256": file_digest(snapshot / "pd-final.odb")},
        "nets": [{**net, "timing": {scenario: _pin_timing(metrics, 0, net) for scenario in scenarios}}],
        "skipped_nets": [],
        "buffers": [{**buffer, "input_capacitance_pf": {scenario: 0.01 for scenario in scenarios}}],
        "placement_gaps": placement_gaps(rows, []),
        "violations": [],
        "scenarios": scenarios,
        "signoff_approved": False,
        "artifacts": {
            path.relative_to(root).as_posix(): file_digest(path) for path in snapshot.rglob("*") if path.is_file()
        },
    }
    write_document(root / "evidence.json", evidence)
    return evidence


class PhysicalEvidenceExportTests(TestCase):
    def test_native_violations_keep_pin_names_and_convert_units(self):
        report = """max slew
Pin Limit Slew Slack
scope/reg[12]/D 1.5 2.25 -0.75 (VIOLATED)
max capacitance
driver/Y 40 44 -4 (VIOLATED)
max fanout
driver/Y 16 18 -2 (VIOLATED)
"""
        rows = parse_electrical_report(report, {"slew": 1, "capacitance": 0.001, "fanout": 1})
        self.assertEqual(rows[0]["pin"], "scope/reg[12]/D")
        self.assertAlmostEqual(rows[1]["actual"], 0.044)
        self.assertEqual(rows[2]["kind"], "fanout")
        self.assertEqual(rows[2]["slack"], -2)

    def test_malformed_or_contradictory_native_rows_fail(self):
        scales = {"slew": 1, "capacitance": 1, "fanout": 1}
        for report in (
            "pin/D 1 2 -1 (VIOLATED)",
            "max slew\npin/D unknown 2 -1 (VIOLATED)",
            "max slew\npin/D 1 2 1 (VIOLATED)",
            "max slew\npin/D 1 2 -0.5 (VIOLATED)",
            "max slew\npin/D 0 2 -2 (VIOLATED)",
        ):
            with self.subTest(report=report), self.assertRaises(ValueError):
                parse_electrical_report(report, scales)
        for value in (0, -1, float("nan"), float("inf")):
            with self.subTest(scale=value), self.assertRaises(ValueError):
                parse_electrical_report("", {**scales, "slew": value})

    def test_empty_violation_list_is_valid_but_does_not_establish_closure(self):
        self.assertEqual(parse_electrical_report("", {"slew": 1, "capacitance": 1, "fanout": 1}), [])

    def test_negative_margin_with_zero_native_count_requires_a_matching_worst_pin(self):
        metrics = {
            "time_to_ns": 1,
            "cap_to_pf": 1,
            "slew_slack_percent": 10,
            "cap_slack_percent": -0.5,
            "fanout_slack_percent": 100,
            "slew_count": 0,
            "capacitance_count": 0,
            "fanout_count": 0,
        }
        project = {"scenarios": [{"name": "view"}]}
        analysis = {"scenarios": {"view": {"metrics": metrics}}}
        for failure in (None, "missing", "disagrees", "incomplete"):
            with TemporaryDirectory() as directory, self.subTest(failure=failure):
                work = Path(directory)

                def native(_command, native_work, stem, *, expected, failure=failure):
                    (native_work / expected[0]).write_text("electrical_analysis_complete=1\n")
                    write_document(native_work / expected[1], metrics)
                    row = "driver/Y 1 1.005 -0.005 (VIOLATED)\n"
                    if failure == "missing":
                        row = ""
                    elif failure == "disagrees" and stem.endswith("-sta"):
                        row = "driver/Y 1 1.006 -0.006 (VIOLATED)\n"
                    complete = "" if failure == "incomplete" else "electrical_analysis_complete=1\n"
                    (native_work / expected[2]).write_text("max capacitance\n" + row + complete)

                with (
                    patch("dv_platform.enterprise.physical_evidence._timing_prelude", return_value=""),
                    patch("dv_platform.enterprise.physical_evidence.shutil.which", return_value="native"),
                    patch("dv_platform.enterprise.physical_evidence.run_native", side_effect=native),
                ):
                    if failure is not None:
                        with self.assertRaises(ValueError):
                            _electrical_reports(work, project, analysis)
                    else:
                        rows = _electrical_reports(work, project, analysis)
                        self.assertEqual(len(rows), 1)
                        self.assertEqual(rows[0]["pin"], "driver/Y")
                        self.assertEqual(rows[0]["kind"], "capacitance")
                        self.assertEqual(rows[0]["slack"], -0.005)
                        self.assertEqual(rows[0]["evidence_id"], "scenario:view:electrical:capacitance:driver/Y")

    def test_placement_gaps_merge_obstacles_and_round_to_the_row_site_grid(self):
        rows = [{"x": 10, "y": 20, "width": 100, "height": 10, "site_width": 5, "spacing": 5, "orient": "R0"}]
        obstacles = [[0, 20, 17, 30], [25, 10, 35, 31], [30, 20, 48, 30], [70, 30, 80, 40]]
        gaps = placement_gaps(rows, obstacles)
        self.assertEqual([(row["x"], row["width"]) for row in gaps], [(20, 5), (50, 60)])
        for gap in gaps:
            for left, bottom, right, top in obstacles:
                self.assertFalse(left < gap["x"] + gap["width"] and right > gap["x"] and bottom < 30 and top > 20)

    def test_unsupported_rows_fail_instead_of_inventing_legal_sites(self):
        row = {"x": 0, "y": 0, "width": 100, "height": 10, "site_width": 5, "spacing": 5, "orient": "R0"}
        for changes in ({"orient": "R90"}, {"spacing": 10}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                placement_gaps([{**row, **changes}], [])

    def test_numeric_string_flags_preserve_clock_and_unknown_slack(self):
        metrics = {
            "requireds_complete": "1",
            "clock/0": "0",
            "load/0": "0.2",
            "cap/0/0": "0.03",
            "constrained/0/0": "0",
        }
        net = {"sinks": [{"pin": "sink/D"}]}
        result = _pin_timing(metrics, 0, net)
        self.assertFalse(result["is_clock"])
        self.assertIsNone(result["sinks"]["sink/D"]["setup_slack_ns"])
        changed = {**metrics, "clock/0": "1", "constrained/0/0": "1", "slack/0/0": "-0.1"}
        self.assertTrue(_pin_timing(changed, 0, net)["is_clock"])
        self.assertEqual(_pin_timing(changed, 0, net)["sinks"]["sink/D"]["setup_slack_ns"], -0.1)
        for key, value in (
            ("requireds_complete", "0"),
            ("clock/0", "2"),
            ("constrained/0/0", "-1"),
            ("cap/0/0", "-0.1"),
            ("load/0", "nan"),
        ):
            malformed = deepcopy(metrics)
            malformed[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                _pin_timing(malformed, 0, net)

    def test_export_body_is_checked_against_native_artifacts(self):
        # These tests isolate artifact consistency from the separately tested technology pin.
        with (
            TemporaryDirectory() as directory,
            patch("dv_platform.enterprise.physical_evidence.load_physical_project", side_effect=read_document),
        ):
            root = Path(directory)
            evidence = synthetic_export(root)
            self.assertEqual(verify_physical_evidence(root / "evidence.json"), evidence)
            for field in ("coordinate", "timing", "gap", "buffer", "scope"):
                changed = deepcopy(evidence)
                if field == "coordinate":
                    changed["nets"][0]["driver"]["x"] = 5
                elif field == "timing":
                    changed["nets"][0]["timing"][changed["scenarios"][0]]["load_pf"] = 9
                elif field == "gap":
                    changed["placement_gaps"][0]["width"] = 105
                elif field == "buffer":
                    changed["buffers"][0]["width"] = 5
                else:
                    changed["signoff_approved"] = True
                write_document(root / "evidence.json", changed)
                with self.subTest(field=field), self.assertRaises(ValueError):
                    verify_physical_evidence(root / "evidence.json")

    def test_stale_checkpoint_and_path_escape_are_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = synthetic_export(root)
            (root / "snapshot/pd-final.odb").write_text("changed\n")
            with self.assertRaisesRegex(ValueError, "artifact digest mismatch"):
                verify_physical_evidence(root / "evidence.json")
            evidence["artifacts"] = {"../outside": "0" * 64}
            write_document(root / "evidence.json", evidence)
            with self.assertRaises(ValueError):
                verify_physical_evidence(root / "evidence.json")
