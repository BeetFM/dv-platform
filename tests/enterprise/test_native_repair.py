import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from scripts.qualification.native_repair import _calibration, _def_nets, prepare, run
from tests.enterprise.test_physical_optimization import candidate
from tests.support.signoff import project_v2


class NativeRepairTests(TestCase):
    def test_invalid_controls_stop_before_reading_sources_or_starting_native_work(self):
        for cap, slew in ((True, 20), (31, 20), (20, -1), (float("nan"), 20), (20, float("inf"))):
            with (
                self.subTest(cap=cap, slew=slew),
                patch("scripts.qualification.native_repair.run_native") as native,
                patch("scripts.qualification.native_repair.load_qualification") as load,
            ):
                with self.assertRaises(ValueError):
                    prepare(Path("unused"), Path("unused-output"), cap, slew)
                with self.assertRaises(ValueError):
                    run(Path("unused"), Path("unused"), Path("unused-output"), cap, slew)
                native.assert_not_called()
                load.assert_not_called()

    def test_native_eco_replays_source_rc_and_only_reroutes_declared_nets(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            snapshot = root / "snapshot"
            _, project, _ = project_v2(snapshot)
            flow = snapshot / project["flow"]
            flow.write_text(
                "set_placement_padding -global -left 1 -right 1\nset_global_routing_layer_adjustment met1-met5 0.3\n"
            )
            (snapshot / "pd-final.odb").write_text("synthetic checkpoint\n")
            (snapshot / "results").mkdir()
            for rc in ("min", "nom", "max"):
                (snapshot / f"results/design.{rc}.spef").write_text("synthetic source RC\n")
            evidence = root / "evidence.json"
            evidence.write_text("synthetic evidence identity\n")
            exported = {
                "checkpoint": {"sha256": file_digest(snapshot / "pd-final.odb"), "path": "snapshot/pd-final.odb"},
                "nets": [],
            }

            def native(_command, work, stage, *, expected):
                for name in expected:
                    (work / name).write_text("synthetic native output\n")
                if stage.endswith("apply"):
                    write_document(work / expected[1], {"dirty_nets": ["dirty"], "changed_nets": ["dirty"]})
                else:
                    for name in expected:
                        if name.endswith(".def"):
                            (work / name).write_text(
                                "VERSION 5.8 ;\nNETS 2 ;\n- keep ( u A ) ;\n- dirty ( u Y ) ;\nEND NETS\n"
                            )

            with (
                patch("scripts.qualification.native_repair.verify_physical_evidence", return_value=exported),
                patch("scripts.qualification.native_repair.load_physical_project", side_effect=read_document),
                patch("scripts.qualification.native_repair.validate_tool_fingerprints"),
                patch("scripts.qualification.native_repair._calibration", return_value={"status": "passed"}),
                patch("scripts.qualification.native_repair.run_native", side_effect=native),
            ):
                result = prepare(evidence, root / "candidate", 20, 10)
            prefix = "buffer-" + exported["checkpoint"]["sha256"][:12] + "-"
            repair = (result.parent / (prefix + "repair.tcl")).read_text()
            generated = (result.parent / project["flow"]).read_text()
            self.assertLess(repair.index("estimate_parasitics -placement"), repair.index("repair_design"))
            self.assertIn("foreach native_scene {ss tt ff}", repair)
            self.assertIn("set_scene $native_scene", repair)
            self.assertIn("native_extracted_repair_scene=$native_scene", repair)
            self.assertIn("repair_design -cap_margin 20.0 -slew_margin 10.0", repair)
            self.assertIn('set_nets_to_route [list "dirty"]', generated)
            self.assertNotIn("repair_design", generated)
            self.assertIn("global_route -congestion_iterations 50 -guide_file " + prefix + "antenna.guide", generated)
            self.assertLess(
                generated.index("read_guides " + prefix + "antenna.guide"), generated.index("repair_antennas")
            )
            self.assertIn("repair_antennas sky130_fd_sc_hd__diode_2 -iterations 1", generated)
            for scene in ("ss", "tt", "ff"):
                self.assertIn(f"read_spef -corner {scene} {prefix}max.spef", repair)
            self.assertNotIn("@NETS@", generated)
            for name in project["inputs"]:
                copied = prefix + "original-flow.tcl" if name == project["flow"] else name
                self.assertEqual(file_digest(snapshot / name), file_digest(result.parent / copied))

    def test_unaffected_route_comparison_preserves_exact_contents(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            before, after = root / "before.def", root / "after.def"
            before.write_text("VERSION 5.8 ;\nNETS 2 ;\n- keep ( u A ) ;\n- changed ( u Y ) ;\nEND NETS\n")
            after.write_text(before.read_text().replace("changed ( u Y )", "changed ( b Y )"))
            self.assertEqual(_def_nets(before, ["changed"]), _def_nets(after, ["changed"]))
            after.write_text(after.read_text().replace("keep ( u A )", "keep ( wrong A )"))
            self.assertNotEqual(_def_nets(before, ["changed"]), _def_nets(after, ["changed"]))

    def test_calibration_requires_every_view_exact_source_rc_and_unique_native_measurements(self):
        for failure in (
            None,
            "marker",
            "view",
            "counter",
            "metric",
            "fallback",
            "duplicate_marker",
            "duplicate_metric",
            "load",
            "spef",
        ):
            with TemporaryDirectory() as directory, self.subTest(failure=failure):
                root = Path(directory)
                snapshot = root / "snapshot"
                _, project, _ = project_v2(snapshot)
                evidence = root / "evidence.json"
                evidence.write_text("synthetic evidence identity\n")
                work = root / "work"
                work.mkdir()
                (snapshot / "results").mkdir()
                for rc in ("min", "nom", "max"):
                    (snapshot / f"results/design.{rc}.spef").write_text("synthetic RC " + rc)
                    (work / ("buffer-" + rc + ".spef")).write_text("synthetic RC " + rc)
                exported = {
                    "nets": [
                        {"name": "signal", "timing": {view["name"]: {"load_pf": 3.0} for view in project["scenarios"]}}
                    ]
                }
                write_document(work / "buffer-repair.receipt.json", {"status": "passed", "returncode": 0})
                text = "".join(
                    "native_extracted_repair_scene=" + scene + "\n"
                    for scene in ("ss", "tt", "ff")
                    if not (failure == "marker" and scene == "ss")
                )
                text += "".join(
                    "native_source_rc_replay_complete=" + view["name"] + "\n"
                    for view in project["scenarios"][1 if failure == "view" else 0 :]
                )
                if failure == "duplicate_marker":
                    text += "native_extracted_repair_scene=ss\n"
                if failure == "fallback":
                    text += "No estimated parasitics. Using wire load models.\n"
                (work / "buffer-repair.stdout.log").write_text(text)
                metrics = {"native_control__repair_design_calls": 0 if failure == "counter" else 3}
                metrics.update({"native_control__estimate_" + scene + "/0": 2.5 for scene in ("ss", "tt", "ff")})
                metrics.update(
                    {
                        "native_control__replay_" + view["name"] + "/0": 4.0 if failure == "load" else 3.0
                        for view in project["scenarios"]
                    }
                )
                if failure == "metric":
                    del metrics["native_control__estimate_ss/0"]
                if failure == "spef":
                    (work / "buffer-max.spef").write_text("changed source RC")
                raw = '{"route_overhead":1,"route_overhead":2,'
                if failure == "duplicate_metric":
                    raw += '"native_control__estimate_ss/0":2.5,'
                (work / "buffer-repair-metrics.json").write_text(raw + json.dumps(metrics)[1:])
                with (
                    patch("scripts.qualification.native_repair.verify_physical_evidence", return_value=exported),
                    patch("scripts.qualification.native_repair.load_physical_project", side_effect=read_document),
                ):
                    if failure is None:
                        result = _calibration(work, evidence, "buffer-")
                        self.assertEqual(result["status"], "passed")
                        self.assertEqual(len(result["load_comparisons"]), 9)
                        self.assertEqual(len(result["source_spefs_sha256"]), 3)
                    else:
                        message = {
                            "view": "omitted or repeated a timing view",
                            "metric": "metric is absent or repeated",
                            "duplicate_metric": "metric is absent or repeated",
                            "load": "extracted load differs",
                            "spef": "source SPEF differs",
                        }.get(failure, "complete calibrated repair execution")
                        with self.assertRaisesRegex(ValueError, message):
                            _calibration(work, evidence, "buffer-")

    def test_already_closed_baseline_runs_zero_native_candidates(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence.json"
            evidence.write_text("synthetic evidence identity")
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
                patch("scripts.qualification.native_repair.load_qualification", return_value=baseline),
                patch("scripts.qualification.native_repair._verify_baseline"),
                patch("scripts.qualification.native_repair.validate_native_geometry"),
                patch("scripts.qualification.native_repair.prepare") as prepare_native,
                patch("scripts.qualification.native_repair.qualify") as qualify,
            ):
                result = run(evidence, root / "baseline.json", root / "run", 20, 20)
            self.assertEqual(result["status"], "already_closed")
            self.assertEqual(result["native_candidates"], 0)
            self.assertEqual(read_document(root / "run/run.json"), result)
            prepare_native.assert_not_called()
            qualify.assert_not_called()
