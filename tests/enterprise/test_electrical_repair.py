from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.enterprise.buffer_candidate import prepare_buffer_candidate
from dv_platform.enterprise.electrical_repair import _buffer_candidates, _overlap, _prioritize_sinks, propose_buffering
from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from scripts.qualification.electrical_repair import _verify_prepared_plan, compare_candidate, run
from tests.ai.test_physical_design import analysis
from tests.enterprise.test_physical_optimization import candidate


def electrical_fixture():
    sinks = [
        {"pin": f"sink{index}/D", "x": 100 + index * 10 if index < 4 else 800 + index * 10, "y": 50}
        for index in range(8)
    ]
    views = [f"view{index}" for index in range(9)]
    net = {
        "name": "loaded",
        "driver": {"pin": "source/Y", "x": 0, "y": 50},
        "sinks": sinks,
        "violations": [{"evidence_id": "electrical:loaded", "slack": -0.25, "limit": 1.0}],
        "timing": {
            view: {
                "is_clock": False,
                "load_pf": 0.1,
                "sinks": {
                    sink["pin"]: {"capacitance_pf": 0.01, "setup_slack_ns": float(index)}
                    for index, sink in enumerate(sinks)
                },
            }
            for view in views
        },
    }
    return {
        "project_sha256": "a" * 64,
        "checkpoint": {"sha256": "b" * 64},
        "units": {"dbu_per_um": 1000},
        "nets": [net],
        "buffers": [
            {
                "cell": f"sky130_fd_sc_hd__buf_{drive}",
                "width": drive * 5,
                "height": 20,
                "input_capacitance_pf": {view: 0.01 for view in views},
            }
            for drive in (8, 12, 16)
        ],
        "placement_gaps": [
            {"x": 10, "y": y, "width": 1000, "height": 20, "site_width": 10, "spacing": 10, "orient": "R0"}
            for y in (40, 80)
        ],
    }


class DeterministicBufferingTests(TestCase):
    def test_proposals_cover_every_sink_once_and_use_disjoint_legal_sites(self):
        evidence = electrical_fixture()
        plans = _buffer_candidates(evidence)
        self.assertEqual(len(plans), 3)
        expected = {sink["pin"] for sink in evidence["nets"][0]["sinks"]}
        for plan in plans:
            first, second = plan["branches"]
            self.assertEqual(set(first["sinks"]) | set(second["sinks"]), expected)
            self.assertFalse(set(first["sinks"]) & set(second["sinks"]))
            self.assertEqual(plan["evidence_ids"], ["electrical:loaded"])
            self.assertTrue(
                abs(first["location_dbu"][0] - second["location_dbu"][0]) >= first["width_dbu"]
                or abs(first["location_dbu"][1] - second["location_dbu"][1]) >= first["height_dbu"]
            )
            for branch in plan["branches"]:
                x, y = branch["location_dbu"]
                self.assertEqual((x - 10) % 10, 0)
                self.assertGreaterEqual(x, 30)
                self.assertLessEqual(x + branch["width_dbu"], 990)
                self.assertIn(y, (40, 80))

    def test_input_order_does_not_change_the_plan(self):
        evidence = electrical_fixture()
        expected = _buffer_candidates(evidence)
        evidence["buffers"].reverse()
        evidence["placement_gaps"].reverse()
        evidence["nets"][0]["sinks"].reverse()
        self.assertEqual(_buffer_candidates(evidence), expected)

    def test_low_fanout_resizing_precedes_local_buffering_and_includes_single_loads(self):
        evidence = electrical_fixture()
        original = evidence["nets"][0]
        original["sinks"] = original["sinks"][:1]
        original["driver"]["resize"] = {
            "cell": "sky130_fd_sc_hd__o21ai_0",
            "location_dbu": [0, 40],
            "orient": "R0",
            "replacements": [{"cell": "sky130_fd_sc_hd__o21ai_1", "width": 20, "height": 20}],
        }
        other = deepcopy(original)
        other["name"], other["driver"]["pin"] = "second", "another/Y"
        evidence["nets"].append(other)
        local = deepcopy(evidence["buffers"][0])
        local.update(cell="sky130_fd_sc_hd__buf_2", width=10)
        evidence["buffers"].append(local)
        plans = _buffer_candidates(evidence)
        self.assertEqual(plans[0]["kind"], "resize")
        self.assertEqual(len(plans[0]["replacements"]), 2)
        self.assertTrue(all(len(item["sinks"]) == 1 for item in plans[0]["replacements"]))
        self.assertEqual(len(plans[1]["branches"]), 1)
        self.assertEqual(plans[1]["branches"][0]["cell"], "sky130_fd_sc_hd__buf_2")
        self.assertEqual(plans[1]["branches"][0]["sinks"], [original["sinks"][0]["pin"]])
        evidence["nets"].reverse()
        evidence["buffers"].reverse()
        self.assertEqual(_buffer_candidates(evidence), plans)

    def test_obstructed_low_fanout_driver_can_use_a_small_local_buffer(self):
        evidence = electrical_fixture()
        net = evidence["nets"][0]
        net["sinks"] = net["sinks"][:2]
        net["driver"]["resize"] = {"replacements": []}
        cell = deepcopy(evidence["buffers"][0])
        cell.update(cell="sky130_fd_sc_hd__buf_2", width=10)
        evidence["buffers"] = [cell]
        plans = _buffer_candidates(evidence)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["axis"], "local")
        self.assertEqual(plans[0]["branches"][0]["sinks"], sorted(sink["pin"] for sink in net["sinks"]))
        for timing in net["timing"].values():
            timing["is_clock"] = True
        self.assertEqual(_buffer_candidates(evidence), [])

    def test_high_fanout_batch_reserves_sites_between_nets_and_preserves_each_sink_set(self):
        evidence = electrical_fixture()
        other = deepcopy(evidence["nets"][0])
        other["name"], other["driver"]["pin"] = "second", "another/Y"
        for sink in other["sinks"]:
            sink["pin"] = "other_" + sink["pin"]
        for timing in other["timing"].values():
            timing["sinks"] = {"other_" + pin: value for pin, value in timing["sinks"].items()}
        other["violations"][0]["evidence_id"] = "electrical:second"
        evidence["nets"].append(other)
        plans = _buffer_candidates(evidence)
        self.assertEqual(len(plans), 3)
        for plan in plans:
            self.assertEqual(plan["kind"], "buffer_batch")
            self.assertEqual(len(plan["repairs"]), 2)
            branches = [branch for repair in plan["repairs"] for branch in repair["branches"]]
            for index, first in enumerate(branches):
                for second in branches[index + 1 :]:
                    left = {"x": first["location_dbu"][0], "y": first["location_dbu"][1], "padding": 20}
                    right = {"x": second["location_dbu"][0], "y": second["location_dbu"][1], "padding": 20}
                    self.assertFalse(
                        _overlap(left, right, {"width": first["width_dbu"], "height": first["height_dbu"]})
                    )
            for repair in plan["repairs"]:
                net = next(net for net in evidence["nets"] if net["name"] == repair["net"])
                actual = [pin for branch in repair["branches"] for pin in branch["sinks"]]
                self.assertEqual(len(actual), len(set(actual)))
                self.assertEqual(set(actual), {pin["pin"] for pin in net["sinks"]})
        evidence["nets"].reverse()
        self.assertEqual(_buffer_candidates(evidence), plans)

    def test_buffer_pairs_respect_each_others_placement_padding(self):
        first = {"x": 0, "y": 0, "padding": 20}
        cell = {"width": 80, "height": 20}
        self.assertTrue(_overlap(first, {"x": 80, "y": 0, "padding": 20}, cell))
        self.assertFalse(_overlap(first, {"x": 100, "y": 0, "padding": 20}, cell))

    def test_clock_nets_small_fanout_and_missing_sites_do_not_produce_candidates(self):
        original = electrical_fixture()
        for kind in ("clock", "small", "no_sites", "outside_radius", "no_violations"):
            evidence = deepcopy(original)
            if kind == "clock":
                evidence["nets"][0]["timing"]["view0"]["is_clock"] = True
            elif kind == "small":
                evidence["nets"][0]["sinks"] = evidence["nets"][0]["sinks"][:7]
            elif kind == "no_sites":
                evidence["placement_gaps"] = []
            elif kind == "outside_radius":
                for gap in evidence["placement_gaps"]:
                    gap["x"] += 1000000
            else:
                evidence["nets"][0]["violations"] = []
            with self.subTest(kind=kind):
                self.assertEqual(_buffer_candidates(evidence), [])

    def test_slack_prioritizes_critical_loads_and_preserves_unknown_values(self):
        net = electrical_fixture()["nets"][0]
        weighted = _prioritize_sinks(net)
        self.assertGreater(weighted["_weights"]["sink0/D"], weighted["_weights"]["sink7/D"])
        for view in net["timing"].values():
            for sink in view["sinks"].values():
                sink["setup_slack_ns"] = None
        evidence = electrical_fixture()
        evidence["nets"] = [net]
        plans = _buffer_candidates(evidence)
        self.assertIsNone(plans[0]["branches"][0]["worst_setup_slack_ns"])

    def test_proposal_binds_the_export_and_makes_no_model_calls(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("synthetic export for proposal testing\n")
            with patch(
                "dv_platform.enterprise.electrical_repair.verify_physical_evidence", return_value=electrical_fixture()
            ):
                proposal = propose_buffering(path)
                self.assertEqual(proposal, propose_buffering(path))
            self.assertEqual(proposal["status"], "proposed")
            self.assertEqual(proposal["model_calls"], 0)
            self.assertFalse(proposal["signoff_approved"])
            self.assertEqual(len(proposal["evidence_sha256"]), 64)

    def test_export_change_during_planning_is_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("original\n")

            def changed(_):
                path.write_text("changed\n")
                return electrical_fixture()

            with (
                patch("dv_platform.enterprise.electrical_repair.verify_physical_evidence", side_effect=changed),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                propose_buffering(path)

    def test_candidate_indices_are_checked_before_any_native_mutation(self):
        with patch("dv_platform.enterprise.buffer_candidate.propose_buffering", return_value={"candidates": [{}]}):
            for index in (-1, 1, True, "0"):
                with self.subTest(index=index), self.assertRaises(ValueError):
                    prepare_buffer_candidate(Path("unused"), index, Path("unused-output"))

    def test_solver_budget_rejects_unbounded_requests_before_reading_inputs(self):
        for count in (0, 4, True, 1.5):
            with self.subTest(count=count), self.assertRaises(ValueError):
                run(Path("unused"), Path("unused"), Path("unused"), max_candidates=count)

    def test_wrong_baseline_or_incomplete_proof_stops_before_any_native_work(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "project").mkdir()
            (root / "artifacts").mkdir()
            project, measured = root / "project/project.json", root / "artifacts/analysis.json"
            project.write_text("original project\n")
            measured.write_text("original measurement\n")
            evidence = {"project_sha256": file_digest(project), "analysis_sha256": file_digest(measured)}
            checks = {name: {"status": "passed"} for name in ("equivalence_source", "equivalence_final")}
            baseline = {"root": root, "release": {"checks": checks}}
            for kind in ("wrong_project", "wrong_analysis", "source_unknown", "final_failed"):
                current, exported = deepcopy(baseline), dict(evidence)
                if kind.startswith("wrong_"):
                    exported["project_sha256" if kind == "wrong_project" else "analysis_sha256"] = "0" * 64
                else:
                    name = "equivalence_source" if kind == "source_unknown" else "equivalence_final"
                    current["release"]["checks"][name]["status"] = "unknown" if kind == "source_unknown" else "failed"
                output = root / kind
                with (
                    self.subTest(kind=kind),
                    patch("scripts.qualification.electrical_repair.load_qualification", return_value=current),
                    patch("scripts.qualification.electrical_repair.verify_physical_evidence", return_value=exported),
                    patch("scripts.qualification.electrical_repair.validate_native_geometry") as native,
                    self.assertRaises(ValueError),
                ):
                    run(Path("unused"), Path("unused"), output)
                native.assert_not_called()
                self.assertFalse(output.exists())

    def test_bounded_run_retains_failed_proofs_and_does_not_replace_a_better_incumbent(self):
        checks = {name: {"status": "passed", "metrics": {}} for name in ("equivalence_source", "equivalence_final")}
        baseline = {"analysis": analysis(), "release": {"checks": checks}}
        unknown = {"path": "unknown-proof", "analysis": candidate(), "release": {"checks": deepcopy(checks)}}
        unknown["release"]["checks"]["equivalence_final"]["status"] = "unknown"
        best = {"path": "best", "analysis": candidate(), "release": {"checks": deepcopy(checks)}}
        worse = {"path": "worse", "analysis": candidate(wns=-0.02), "release": {"checks": deepcopy(checks)}}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence.json"
            evidence.write_text("fixture identity\n")
            for result in (unknown, best, worse):
                result["root"] = root
            with (
                patch(
                    "scripts.qualification.electrical_repair.load_qualification",
                    side_effect=[baseline, unknown, best, worse],
                ),
                patch("scripts.qualification.electrical_repair._verify_baseline"),
                patch("scripts.qualification.electrical_repair._verify_prepared_plan"),
                patch("scripts.qualification.electrical_repair._next_evidence", return_value=evidence),
                patch("scripts.qualification.electrical_repair.verify_candidate_sources"),
                patch(
                    "scripts.qualification.electrical_repair.propose_buffering",
                    return_value={"candidates": [{}, {}, {}]},
                ),
                patch("scripts.qualification.electrical_repair.validate_native_geometry"),
                patch(
                    "scripts.qualification.electrical_repair.prepare_buffer_candidate",
                    return_value=root / "project.json",
                ),
                patch("scripts.qualification.electrical_repair.qualify") as native,
            ):
                record = run(evidence, root / "baseline.json", root / "run")
            self.assertEqual(native.call_count, 3)
            self.assertEqual(record["status"], "improved")
            self.assertEqual(record["selected"], "candidate-2")
            self.assertEqual([step["selected"] for step in record["iterations"]], [False, True, False])
            self.assertEqual(record["iterations"][0]["evaluation"]["verification_regressions"], ["equivalence_final"])
            self.assertIn("setup_wns_ns", record["iterations"][2]["evaluation"]["regressions"])
            self.assertEqual(read_document(root / "run/run.json"), record)
            self.assertEqual(record["model_calls"], 0)
            self.assertFalse(record["signoff_approved"])

    def test_measured_improvement_requires_complete_proofs_and_no_layout_regression(self):
        checks = {
            "equivalence_source": {"status": "passed", "metrics": {}},
            "equivalence_final": {"status": "passed", "metrics": {}},
            "drc_magic": {"status": "passed", "metrics": {"drc_violations": 0}},
            "antenna": {"status": "failed", "metrics": {"antenna_violations": 10}},
        }
        baseline = {"analysis": analysis(), "release": {"checks": checks}}
        improved = {"analysis": candidate(), "release": {"checks": deepcopy(checks)}}
        self.assertTrue(compare_candidate(baseline, baseline, improved)["selected"])
        for name, status, metrics in (
            ("equivalence_source", "unknown", {}),
            ("equivalence_final", "failed", {}),
            ("drc_magic", "failed", {"drc_violations": 1}),
            ("antenna", "failed", {"antenna_violations": 11}),
            ("antenna", "unknown", {}),
        ):
            changed = deepcopy(improved)
            changed["release"]["checks"][name] = {"status": status, "metrics": metrics}
            with self.subTest(name=name, status=status):
                result = compare_candidate(baseline, baseline, changed)
                self.assertFalse(result["selected"])
                self.assertTrue(result["verification_regressions"])

    def test_selected_intermediate_is_reexported_and_closed_result_stops_within_the_total_candidate_limit(self):
        checks = {name: {"status": "passed", "metrics": {}} for name in ("equivalence_source", "equivalence_final")}
        partial = candidate(wns=0.2, tns=0)
        closed = deepcopy(partial)
        closed["metrics"]["cap_slack_percent"] = 4.3
        for refresh_error in (None, ValueError("selected export is incomplete")):
            with TemporaryDirectory() as directory, self.subTest(refresh_error=refresh_error):
                root = Path(directory)
                evidence, refreshed = root / "evidence.json", root / "refreshed.json"
                evidence.write_text("initial checkpoint\n")
                refreshed.write_text("qualified intermediate checkpoint\n")
                baseline = {"analysis": analysis(), "release": {"checks": checks}, "root": root}
                middle = {"path": "intermediate", "analysis": partial, "release": {"checks": checks}, "root": root}
                final = {"path": "closed", "analysis": closed, "release": {"checks": checks}, "root": root}
                with (
                    patch(
                        "scripts.qualification.electrical_repair.load_qualification",
                        side_effect=[baseline, middle, final],
                    ),
                    patch("scripts.qualification.electrical_repair._verify_baseline") as verify,
                    patch("scripts.qualification.electrical_repair._verify_prepared_plan"),
                    patch("scripts.qualification.electrical_repair.verify_candidate_sources") as sources,
                    patch("scripts.qualification.electrical_repair.validate_native_geometry"),
                    patch(
                        "scripts.qualification.electrical_repair.propose_buffering", return_value={"candidates": [{}]}
                    ),
                    patch(
                        "scripts.qualification.electrical_repair.prepare_buffer_candidate",
                        return_value=root / "project.json",
                    ) as prepare,
                    patch("scripts.qualification.electrical_repair.qualify") as native,
                    patch(
                        "scripts.qualification.electrical_repair._next_evidence",
                        return_value=refreshed,
                        side_effect=refresh_error,
                    ) as export,
                ):
                    record = run(evidence, root / "baseline.json", root / "run", max_candidates=3)
                export.assert_called_once_with(middle, root / "run/evidence-1")
                self.assertEqual(record["status"], "improved")
                self.assertTrue(record["iterations"][0]["selected"])
                self.assertNotIn("status", record["iterations"][0])
                if refresh_error:
                    self.assertEqual(native.call_count, 1)
                    self.assertEqual(record["selected"], "candidate-1")
                    self.assertEqual(record["iterations"][0]["continuation_error"], str(refresh_error))
                    self.assertFalse(record["electrical_closed"])
                else:
                    self.assertEqual(native.call_count, 2)
                    self.assertEqual(record["selected"], "candidate-2")
                    self.assertTrue(record["electrical_closed"])
                    self.assertEqual(verify.call_args.args, (refreshed, middle))
                    self.assertEqual(sources.call_args.args, (refreshed, middle, final))
                    self.assertEqual(
                        [call.args[:2] for call in prepare.call_args_list], [(evidence, 0), (refreshed, 0)]
                    )
                    self.assertNotEqual(
                        record["iterations"][0]["evidence_sha256"], record["iterations"][1]["evidence_sha256"]
                    )
                self.assertEqual(read_document(root / "run/run.json"), record)

    def test_native_failure_and_incomplete_qualification_keep_the_baseline(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence.json"
            evidence.write_text("fixture identity\n")
            with (
                patch(
                    "scripts.qualification.electrical_repair.load_qualification",
                    return_value={
                        "analysis": analysis(),
                        "release": {
                            "checks": {
                                name: {"status": "passed", "metrics": {}}
                                for name in ("equivalence_source", "equivalence_final")
                            }
                        },
                    },
                ) as load,
                patch("scripts.qualification.electrical_repair._verify_baseline"),
                patch("scripts.qualification.electrical_repair._verify_prepared_plan"),
                patch(
                    "scripts.qualification.electrical_repair.propose_buffering", return_value={"candidates": [{}, {}]}
                ),
                patch("scripts.qualification.electrical_repair.validate_native_geometry"),
                patch(
                    "scripts.qualification.electrical_repair.prepare_buffer_candidate",
                    return_value=root / "project.json",
                ),
                patch(
                    "scripts.qualification.electrical_repair.qualify",
                    side_effect=[
                        ValueError("native routing failed"),
                        AssertionError("incomplete native qualification"),
                    ],
                ) as native,
            ):
                record = run(evidence, root / "baseline.json", root / "run", max_candidates=2)
            self.assertEqual(native.call_count, 2)
            self.assertEqual(load.call_count, 1)
            self.assertEqual(record["status"], "no_improvement")
            self.assertEqual(record["selected"], "baseline")
            self.assertEqual([step["status"] for step in record["iterations"]], ["rejected", "rejected"])
            self.assertEqual(
                [step["error"] for step in record["iterations"]],
                ["native routing failed", "incomplete native qualification"],
            )
            self.assertEqual(read_document(root / "run/run.json"), record)
            self.assertFalse(any(step["selected"] for step in record["iterations"]))

    def test_already_closed_baseline_is_reported_without_spending_a_native_candidate(self):
        closed = candidate(wns=0.2, tns=0)
        closed["metrics"]["cap_slack_percent"] = 4.3
        checks = {name: {"status": "passed", "metrics": {}} for name in ("equivalence_source", "equivalence_final")}
        baseline = {"analysis": closed, "release": {"checks": checks}}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence.json"
            evidence.write_text("closed native checkpoint identity\n")
            with (
                patch("scripts.qualification.electrical_repair.load_qualification", return_value=baseline),
                patch("scripts.qualification.electrical_repair._verify_baseline"),
                patch("scripts.qualification.electrical_repair.validate_native_geometry"),
                patch(
                    "scripts.qualification.electrical_repair.propose_buffering", return_value={"candidates": [{}, {}]}
                ),
                patch("scripts.qualification.electrical_repair.prepare_buffer_candidate") as prepare,
                patch("scripts.qualification.electrical_repair.qualify") as native,
            ):
                result = run(evidence, root / "baseline.json", root / "run")
            self.assertEqual(result["status"], "already_closed")
            self.assertEqual(result["selected"], "baseline")
            self.assertTrue(result["electrical_closed"])
            self.assertEqual(result["iterations"], [])
            self.assertFalse(result["signoff_approved"])
            self.assertEqual(read_document(root / "run/run.json"), result)
            prepare.assert_not_called()
            native.assert_not_called()

    def test_started_candidate_is_persisted_before_an_external_interruption(self):
        checks = {name: {"status": "passed", "metrics": {}} for name in ("equivalence_source", "equivalence_final")}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence.json"
            evidence.write_text("native checkpoint identity\n")

            def interrupt(*_args):
                saved = read_document(root / "run/run.json")
                self.assertEqual(saved["status"], "running")
                self.assertEqual(len(saved["iterations"]), 1)
                self.assertEqual(saved["iterations"][0]["candidate"], 1)
                self.assertFalse(saved["iterations"][0]["selected"])
                raise KeyboardInterrupt("external execution interrupted")

            with (
                patch(
                    "scripts.qualification.electrical_repair.load_qualification",
                    return_value={"analysis": analysis(), "release": {"checks": checks}},
                ),
                patch("scripts.qualification.electrical_repair._verify_baseline"),
                patch("scripts.qualification.electrical_repair.validate_native_geometry"),
                patch("scripts.qualification.electrical_repair.propose_buffering", return_value={"candidates": [{}]}),
                patch("scripts.qualification.electrical_repair.prepare_buffer_candidate", side_effect=interrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                run(evidence, root / "baseline.json", root / "run")
            saved = read_document(root / "run/run.json")
            self.assertEqual(len(saved["iterations"]), 1)
            self.assertFalse(saved["electrical_closed"])

    def test_candidate_generation_cannot_change_the_frozen_run_evidence_solver_or_choice(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "evidence.json"
            evidence.write_text("original evidence\n")
            project = root / "project.json"
            proposal = {
                "evidence_sha256": file_digest(evidence),
                "checkpoint_sha256": "c" * 64,
                "solver_sha256": "a" * 64,
                "candidates": [{"net": "original"}],
            }
            expected = {"proposal": proposal, "candidate": proposal["candidates"][0]}
            plan_path = root / ("buffer-" + "c" * 12 + "-plan.json")
            write_document(plan_path, expected)
            _verify_prepared_plan(evidence, project, proposal, 0)
            for kind in ("evidence", "solver", "choice"):
                changed = deepcopy(expected)
                if kind == "choice":
                    changed["candidate"] = {"net": "another"}
                else:
                    changed["proposal"][kind + "_sha256"] = "b" * 64
                write_document(plan_path, changed)
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "frozen run proposal"):
                    _verify_prepared_plan(evidence, project, proposal, 0)
            write_document(plan_path, expected)
            evidence.write_text("replaced evidence\n")
            with self.assertRaisesRegex(ValueError, "frozen run proposal"):
                _verify_prepared_plan(evidence, project, proposal, 0)

    def test_failing_baseline_equivalence_and_relaxed_constraints_cannot_support_selection(self):
        checks = {name: {"status": "passed", "metrics": {}} for name in ("equivalence_source", "equivalence_final")}
        baseline = {"analysis": analysis(), "release": {"checks": checks}}
        improved = {"analysis": candidate(), "release": {"checks": deepcopy(checks)}}
        baseline["release"]["checks"]["equivalence_source"]["status"] = "unknown"
        self.assertFalse(compare_candidate(baseline, baseline, improved)["selected"])
        improved["analysis"]["clocks"] = {"core": 1000}
        with self.assertRaisesRegex(ValueError, "timing specification"):
            compare_candidate(baseline, baseline, improved)
