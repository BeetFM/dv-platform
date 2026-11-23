from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.enterprise.flow_actions import flow_action_options, prepare_flow_action
from dv_platform.physical_design import file_digest, load_physical_project
from dv_platform.signoff import read_document
from tests.support.signoff import project_v2

_FLOW = """# Operator-authored SKY130 HD characterization flow. Inputs and requirements are immutable.
read_verilog reference.v
read_sdc functional.sdc
if {$pd_cell_area < 1800} {
  initialize_floorplan -die_area {0 0 80 80} -core_area {10 10 70 70} -site unithd
} else {
  initialize_floorplan -utilization 35 -aspect_ratio 1 -core_space 10 -site unithd
}
set_placement_padding -global -left 1 -right 1
global_placement -density 0.50 -skip_io
place_pins -hor_layers met3 -ver_layers met2
global_placement -density 0.50
clock_tree_synthesis -apply_ndr none -root_buf sky130_fd_sc_hd__clkbuf_16 -buf_list {sky130_fd_sc_hd__clkbuf_2 sky130_fd_sc_hd__clkbuf_4 sky130_fd_sc_hd__clkbuf_8}
set_propagated_clock [all_clocks]
set_global_routing_layer_adjustment met1-met5 0.3
global_route -congestion_iterations 50
"""
_ANALYSIS = {"metrics": {"setup_wns_ns": 89, "cap_slack_percent": -14, "slew_slack_percent": -9}}


def fixture(root):
    path, project, _ = project_v2(root)
    (root / project["flow"]).write_text(_FLOW)
    return path, project


class FlowActionsTests(TestCase):
    def setUp(self):
        pinned = patch("dv_platform.signoff._pinned_sky130_files", return_value={})
        pinned.start()
        self.addCleanup(pinned.stop)

    def test_recipes_change_only_reviewed_lines_and_preserve_all_protected_inputs(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path, original = fixture(root / "source")
            before = {name: file_digest(path.parent / name) for name in original["inputs"]}
            project_hash = file_digest(path)
            options = flow_action_options(path, _ANALYSIS)
            self.assertEqual(len(options), 3)
            self.assertEqual({item["specialist"] for item in options}, {"placement_clock"})
            self.assertEqual(
                options[0]["evidence_ids"],
                ["metric:cap_slack_percent", "metric:setup_wns_ns", "metric:slew_slack_percent"],
            )
            for index, option in enumerate(options):
                with patch("dv_platform.enterprise.flow_actions.validate_tool_fingerprints"):
                    candidate = prepare_flow_action(path, option["id"], root / f"candidate-{index}")
                result = load_physical_project(candidate)
                flow = (candidate.parent / result["flow"]).read_text()
                recipe = option["plan"]["recipe"]
                self.assertEqual(flow.count("-timing_driven"), 0 if recipe == "clock_sink_clustering" else 2)
                self.assertEqual(
                    flow.count("-sink_clustering_size 16"), 0 if recipe == "timing_driven_placement" else 1
                )
                restored = flow.replace(" -timing_driven", "").replace(
                    " -sink_clustering_enable -sink_clustering_size 16", ""
                )
                self.assertEqual(restored, _FLOW)
                self.assertEqual(
                    {key: value for key, value in result.items() if key != "inputs"},
                    {key: value for key, value in original.items() if key != "inputs"},
                )
                for name, digest in before.items():
                    if name != original["flow"]:
                        self.assertEqual(file_digest(candidate.parent / name), digest)
                    self.assertEqual(file_digest(path.parent / name), digest)
                additions = set(result["inputs"]) - set(original["inputs"])
                self.assertEqual(len(additions), 2)
                saved = next(name for name in additions if name.endswith("original-flow.tcl"))
                receipt = next(name for name in additions if name.endswith("action.json"))
                self.assertEqual((candidate.parent / saved).read_text(), _FLOW)
                self.assertEqual(read_document(candidate.parent / receipt)["status"], "prepared")
                self.assertFalse(read_document(candidate.parent / receipt)["signoff_approved"])
            self.assertEqual(file_digest(path), project_hash)

    def test_stale_or_invented_ids_stop_before_creating_output(self):
        for changed in (None, "functional.sdc", "reference.v", "flow.tcl", "project.json"):
            with TemporaryDirectory() as directory, self.subTest(changed=changed):
                root = Path(directory)
                path, _ = fixture(root / "source")
                option_id = flow_action_options(path, _ANALYSIS)[0]["id"]
                if changed is None:
                    option_id = "flow-0; exec forbidden"
                elif changed == "project.json":
                    path.write_text(path.read_text() + "\n")
                else:
                    target = path.parent / changed
                    target.write_text(target.read_text() + "\n# changed source\n")
                with self.assertRaises(ValueError):
                    prepare_flow_action(path, option_id, root / "output")
                self.assertFalse((root / "output").exists())

    def test_unsupported_incremental_or_duplicate_stages_are_not_offered(self):
        for flow in (
            "read_db buffer-source.odb\n",
            _FLOW + "global_placement -density 0.50\n",
            _FLOW.replace("met1-met5 0.3", "met1-met5 0.4"),
            _FLOW + "clock_tree_synthesis\n",
        ):
            with TemporaryDirectory() as directory, self.subTest(flow=flow):
                path, project = fixture(Path(directory))
                (path.parent / project["flow"]).write_text(flow)
                with self.assertRaises(ValueError):
                    flow_action_options(path, _ANALYSIS)

    def test_copy_mutation_is_detected_and_existing_output_is_never_overwritten(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path, _ = fixture(root / "source")
            option = flow_action_options(path, _ANALYSIS)[0]
            output = root / "existing"
            output.mkdir()
            (output / "keep").write_text("keep")
            with (
                patch("dv_platform.enterprise.flow_actions.validate_tool_fingerprints"),
                self.assertRaises(FileExistsError),
            ):
                prepare_flow_action(path, option["id"], output)
            self.assertEqual((output / "keep").read_text(), "keep")
            from dv_platform.release import _copy_files

            def mutate(source, destination, names):
                _copy_files(source, destination, names)
                (destination / "reference.v").write_text("changed during copy")

            with (
                patch("dv_platform.enterprise.flow_actions.validate_tool_fingerprints"),
                patch("dv_platform.enterprise.flow_actions._copy_files", side_effect=mutate),
                self.assertRaisesRegex(ValueError, "changed while copying"),
            ):
                prepare_flow_action(path, option["id"], root / "mutated")
