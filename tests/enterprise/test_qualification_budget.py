from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.core.config import default_config
from dv_platform.physical_design import write_document
from scripts.qualification import electrical_repair, native_repair, sky130, tuner_repair


class QualificationBudgetTests(TestCase):
    def test_the_declared_memory_reaches_complete_release_verification(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project.json"
            write_document(project, {"activity": None})
            config = default_config(root)
            run = {
                "best": {"scenarios": {str(i): {} for i in range(9)}},
                "output": str(root / "physical"),
                "iterations": [],
                "ai_invoked": False,
                "model_accepted_responses": 0,
                "model_call_count": 0,
                "status": "timing_closed",
            }
            release = {
                "signoff_approved": False,
                "checks": {
                    name: {"status": "passed"}
                    for name in (
                        "timing",
                        "equivalence_source",
                        "equivalence_final",
                        "drc_magic",
                        "drc_klayout",
                        "lvs",
                        "antenna",
                        "erc",
                        "density",
                    )
                },
            }
            with (
                patch.object(sky130, "load_config", return_value=config),
                patch.object(sky130, "default_config", return_value=config),
                patch.object(sky130, "issue_test_entitlement", return_value=config.product),
                patch.object(sky130, "run_physical_optimization", return_value=run),
                patch.object(sky130, "check_release", return_value=release) as check,
                patch.object(sky130, "formal_controls", return_value={}),
            ):
                result = sky130.qualify(project, root / "qualification", equivalence_memory_mb=8192)
            self.assertEqual(check.call_args.kwargs["equivalence_memory_mb"], 8192)
            self.assertEqual(result["equivalence_memory_mb"], 8192)
            self.assertEqual(result["qualification_scope"], "full_native")
            self.assertFalse(result["live_ai_requested"])

    def test_bad_memory_stops_all_controllers_before_loading_or_creating_artifacts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            calls = (
                (sky130.qualify, (root / "project", root / "qualification"), {}),
                (electrical_repair.run, (root / "evidence", root / "baseline", root / "custom"), {}),
                (native_repair.run, (root / "evidence", root / "baseline", root / "native", 30, 30), {}),
                (
                    tuner_repair.run,
                    (root / "evidence", root / "baseline", root / "source", root / "tuner"),
                    {"seed": 1},
                ),
            )
            for function, args, kwargs in calls:
                for value in (True, 0, 255, 262145, 8192.0):
                    with (
                        self.subTest(function=function.__module__, value=value),
                        self.assertRaisesRegex(ValueError, "proof memory"),
                    ):
                        function(*args, **kwargs, equivalence_memory_mb=value)
            self.assertEqual(list(root.iterdir()), [])
