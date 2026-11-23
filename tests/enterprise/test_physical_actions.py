import hashlib
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.enterprise.buffer_candidate import _prepare_candidate, prepare_buffer_candidate
from dv_platform.enterprise.physical_actions import physical_action_options, prepare_action_candidate
from dv_platform.physical_design import file_digest
from tests.enterprise.test_electrical_repair import electrical_fixture


def action_fixture():
    evidence = electrical_fixture()
    net = evidence["nets"][0]
    net["violations"][0].update(kind="capacitance", actual=1.25)
    net["driver"]["resize"] = {
        "cell": "sky130_fd_sc_hd__xnor2_1",
        "location_dbu": [0, 40],
        "orient": "R0",
        "replacements": [
            {"cell": "sky130_fd_sc_hd__xnor2_2", "width": 20, "height": 20},
            {"cell": "sky130_fd_sc_hd__xnor2_4", "width": 30, "height": 20},
        ],
    }
    return evidence


class PhysicalActionTests(TestCase):
    def test_high_fanout_resize_and_buffer_choices_are_both_offered_without_mutating_the_export(self):
        evidence = action_fixture()
        original = deepcopy(evidence)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("verified export\n")
            with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence):
                options = physical_action_options(path)
        resizing = [option for option in options if option["specialist"] == "cell_sizing"]
        self.assertEqual(len(resizing), 2)
        self.assertEqual(len(resizing[0]["plan"]["replacements"][0]["sinks"]), 8)
        self.assertEqual(resizing[0]["plan"]["replacements"][0]["cell"], "sky130_fd_sc_hd__xnor2_2")
        self.assertTrue(any(option["specialist"] == "buffering" for option in options))
        self.assertIn("source/Y", resizing[0]["description"])
        self.assertIn("sky130_fd_sc_hd__xnor2_2", resizing[0]["description"])
        self.assertIn("measured capacitance 1.25 pF, limit 1 pF", resizing[0]["description"])
        self.assertEqual(resizing[0]["evidence_ids"], ["electrical:loaded"])
        self.assertEqual(evidence, original)

    def test_options_and_ids_are_deterministic_and_order_independent(self):
        evidence = action_fixture()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("verified export\n")
            with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence):
                expected = physical_action_options(path)
                evidence["buffers"].reverse()
                evidence["placement_gaps"].reverse()
                evidence["nets"][0]["sinks"].reverse()
                evidence["nets"][0]["driver"]["resize"]["replacements"].reverse()
                self.assertEqual(physical_action_options(path), expected)
        self.assertEqual(len({option["id"] for option in expected}), len(expected))

    def test_individual_and_combined_resize_plans_are_bounded(self):
        evidence = action_fixture()
        first = evidence["nets"][0]
        evidence["buffers"] = []
        evidence["nets"] = []
        for index in range(40):
            net = deepcopy(first)
            net["name"], net["driver"]["pin"] = f"net{index:02}", f"driver{index:02}/Y"
            net["violations"][0]["evidence_id"] = f"electrical:{index}"
            evidence["nets"].append(net)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("verified export\n")
            with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence):
                options = physical_action_options(path)
        self.assertLessEqual(len(options), 21)
        self.assertEqual(len(options), 12)
        self.assertTrue(any(len(option["plan"]["replacements"]) == 16 for option in options))
        self.assertTrue(any(len(option["plan"]["replacements"]) == 1 for option in options))
        self.assertTrue(all(len(option["plan"]["replacements"]) <= 16 for option in options))

    def test_smaller_legal_buffers_can_repair_a_high_fanout_net_without_a_large_cell_site(self):
        evidence = action_fixture()
        evidence["nets"][0]["driver"]["resize"]["replacements"] = []
        small = deepcopy(evidence["buffers"][0])
        small.update(cell="sky130_fd_sc_hd__buf_2", width=10)
        evidence["buffers"].append(small)
        for gap in evidence["placement_gaps"]:
            gap["width"] = 50
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("verified export\n")
            with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence):
                options = physical_action_options(path)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["specialist"], "buffering")
        branches = options[0]["plan"]["branches"]
        self.assertEqual(len(branches), 2)
        self.assertTrue(all(branch["cell"] == "sky130_fd_sc_hd__buf_2" for branch in branches))
        self.assertEqual({pin for branch in branches for pin in branch["sinks"]}, {f"sink{i}/D" for i in range(8)})

    def test_prompt_evidence_is_bounded_without_dropping_native_plan_provenance(self):
        evidence = action_fixture()
        row = evidence["nets"][0]["violations"][0]
        evidence["nets"][0]["violations"] = [{**row, "evidence_id": f"electrical:{i:03}"} for i in range(50)]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("verified export\n")
            with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence):
                options = physical_action_options(path)
        self.assertEqual(len(options[0]["evidence_ids"]), 32)
        self.assertEqual(len(options[0]["plan"]["replacements"][0]["evidence_ids"]), 50)

    def test_clocks_and_missing_legal_choices_never_produce_resize_options(self):
        for clock in (False, True):
            evidence = action_fixture()
            evidence["buffers"] = []
            if clock:
                evidence["nets"][0]["timing"]["view0"]["is_clock"] = True
            else:
                evidence["nets"][0]["driver"]["resize"]["replacements"] = []
            with self.subTest(clock=clock), TemporaryDirectory() as directory:
                path = Path(directory) / "evidence.json"
                path.write_text("verified export\n")
                with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence):
                    self.assertEqual(physical_action_options(path), [])

    def test_same_family_and_stronger_drive_are_required_even_for_exported_choices(self):
        for cell in ("sky130_fd_sc_hd__xor2_2", "sky130_fd_sc_hd__xnor2_1"):
            evidence = action_fixture()
            evidence["nets"][0]["driver"]["resize"]["replacements"][0]["cell"] = cell
            with self.subTest(cell=cell), TemporaryDirectory() as directory:
                path = Path(directory) / "evidence.json"
                path.write_text("verified export\n")
                with (
                    patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence),
                    self.assertRaisesRegex(ValueError, "same-family"),
                ):
                    physical_action_options(path)

    def test_preparation_uses_only_the_regenerated_offered_plan(self):
        evidence = action_fixture()
        with TemporaryDirectory() as directory:
            path, output = Path(directory) / "evidence.json", Path(directory) / "candidate"
            path.write_text("verified export\n")
            with (
                patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence),
                patch("dv_platform.enterprise.physical_actions._prepare_candidate", return_value=output) as prepare,
            ):
                option = physical_action_options(path)[0]
                self.assertEqual(prepare_action_candidate(path, option["id"], output), output)
            args = prepare.call_args.args
            self.assertEqual(args[0], path)
            self.assertEqual(args[1]["candidates"], [option["plan"]])
            self.assertEqual(args[1]["evidence_sha256"], file_digest(path))
            self.assertEqual(args[1]["checkpoint_sha256"], evidence["checkpoint"]["sha256"])
            self.assertEqual(args[2:], (0, output))

    def test_stale_swapped_and_fabricated_plan_ids_fail_before_mutation(self):
        evidence = action_fixture()
        with TemporaryDirectory() as directory:
            path, other = Path(directory) / "evidence.json", Path(directory) / "other.json"
            path.write_text("verified export\n")
            other.write_text("different export\n")
            with (
                patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", return_value=evidence),
                patch("dv_platform.enterprise.physical_actions._prepare_candidate") as prepare,
            ):
                option = physical_action_options(path)[0]
                fabricated = deepcopy(option["plan"])
                fabricated["replacements"][0]["cell"] = "sky130_fd_sc_hd__xnor2_999"
                identity = json.dumps(
                    {"evidence_sha256": file_digest(path), "plan": fabricated}, sort_keys=True, separators=(",", ":")
                )
                forged = "physical-" + hashlib.sha256(identity.encode()).hexdigest()
                for target, option_id in ((other, option["id"]), (path, forged)):
                    with self.subTest(option_id=option_id), self.assertRaisesRegex(ValueError, "unknown|stale"):
                        prepare_action_candidate(target, option_id, Path(directory) / "candidate")
                path.write_text("changed export\n")
                with self.assertRaisesRegex(ValueError, "unknown|stale"):
                    prepare_action_candidate(path, option["id"], Path(directory) / "candidate")
                prepare.assert_not_called()

    def test_injected_id_and_plan_objects_fail_before_reading_inputs(self):
        with patch("dv_platform.enterprise.physical_actions.verify_physical_evidence") as verify:
            for value in (None, True, {"plan": {}}, "physical-0;exec bad", "physical-" + "g" * 64):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "action ID"):
                    prepare_action_candidate(Path("absent"), value, Path("unused"))
            verify.assert_not_called()

    def test_change_during_planning_is_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text("original export\n")

            def changed(_):
                path.write_text("changed export\n")
                return action_fixture()

            with (
                patch("dv_platform.enterprise.physical_actions.verify_physical_evidence", side_effect=changed),
                self.assertRaisesRegex(ValueError, "changed"),
            ):
                physical_action_options(path)

    def test_legacy_preparation_preserves_its_original_signature_and_planner(self):
        report = {"candidates": [{"legacy": True}]}
        with (
            patch("dv_platform.enterprise.buffer_candidate.propose_buffering", return_value=report),
            patch(
                "dv_platform.enterprise.buffer_candidate._prepare_candidate", return_value=Path("project")
            ) as prepare,
        ):
            self.assertEqual(prepare_buffer_candidate(Path("evidence"), 2, Path("output")), Path("project"))
        prepare.assert_called_once_with(Path("evidence"), report, 2, Path("output"))

    def test_shared_native_preparation_rejects_stale_source_identity_before_creating_output(self):
        evidence = action_fixture()
        with TemporaryDirectory() as directory:
            path, output = Path(directory) / "evidence.json", Path(directory) / "output"
            path.write_text("verified export\n")
            original = {
                "candidates": [{}],
                "evidence_sha256": file_digest(path),
                "project_sha256": evidence["project_sha256"],
                "checkpoint_sha256": evidence["checkpoint"]["sha256"],
            }
            with (
                patch("dv_platform.enterprise.buffer_candidate.verify_physical_evidence", return_value=evidence),
                patch("dv_platform.enterprise.buffer_candidate.load_physical_project") as load,
            ):
                for field in ("evidence_sha256", "project_sha256", "checkpoint_sha256"):
                    report = {**original, field: "0" * 64}
                    with self.subTest(field=field), self.assertRaisesRegex(ValueError, "verified physical export"):
                        _prepare_candidate(path, report, 0, output)
                load.assert_not_called()
            self.assertFalse(output.exists())
