import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.checks.compatibility import compare, fingerprints
from scripts.checks.repository_contracts import check_evidence, check_internal_links, check_workflow


class RepositoryContractTests(TestCase):
    def test_link_check_detects_missing_target_and_anchor(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text("# Title\n[bad](missing.md)\n[anchor](#absent)\n")
            errors = check_internal_links(root)
            self.assertEqual(len(errors), 2)

    def test_private_evidence_is_optional_for_public_checkout_checks(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "README.md").write_text("[local evidence](qualification/evidence/PHYS-01/local.json)\n")
            for name in ("AGENTS.md", "docs/README.md", "docs/verification.md", "src/dv_platform/physical_design.tcl"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("")
            self.assertEqual(check_internal_links(root), [])
            with patch("scripts.checks.repository_contracts.ROOT", root):
                self.assertEqual(check_workflow(), [])
            self.assertEqual(check_evidence(root), [])
            self.assertIn(
                "missing local qualification evidence manifests", check_evidence(root, require_artifacts=True)
            )

    def test_evidence_check_rejects_changes_and_path_escapes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "qualification/evidence/PHYS-01"
            evidence.mkdir(parents=True)
            asset = root / "asset.txt"
            asset.write_text("original")
            record = {"artifacts": [{"path": "asset.txt", "sha256": hashlib.sha256(asset.read_bytes()).hexdigest()}]}
            manifest = evidence / "local.json"
            manifest.write_text(json.dumps(record))
            with patch.object(Path, "read_bytes", side_effect=AssertionError("artifact must be streamed")):
                self.assertEqual(check_evidence(root), [])
            asset.write_text("changed")
            self.assertIn("changed artifact", check_evidence(root)[0])
            record["artifacts"][0]["path"] = "../outside"
            manifest.write_text(json.dumps(record))
            self.assertIn("unsafe artifact", check_evidence(root)[0])

    def test_secret_scan_includes_new_files_and_ignores_local_environment_files(self):
        import subprocess
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        from scripts.checks import secrets

        with TemporaryDirectory() as directory:
            root = Path(directory)
            subprocess.run(("git", "init", "--quiet", str(root)), check=True, capture_output=True)
            (root / ".gitignore").write_text(".env\n")
            token = "sk-" + "a" * 48
            (root / ".env").write_text(token)
            source = root / "new.py"
            source.write_text(token)
            with patch.object(secrets, "ROOT", root), redirect_stdout(StringIO()):
                self.assertEqual(secrets.main(), 1)
                source.unlink()
                self.assertEqual(secrets.main(), 0)

    def test_clean_checkout_manifest_checks_and_required_local_artifact_checks_are_distinct(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "qualification/evidence/PHYS-01"
            evidence.mkdir(parents=True)
            manifest = evidence / "local.json"
            manifest.write_text(json.dumps({"artifacts": [{"path": "missing.txt", "sha256": "a" * 64}]}))
            self.assertEqual(check_evidence(root), [])
            self.assertIn("missing artifact", check_evidence(root, require_artifacts=True)[0])
            manifest.write_text(json.dumps({"artifacts": []}))
            self.assertIn("missing artifact records", check_evidence(root)[0])

    def test_shared_inputs_do_not_make_an_absent_execution_retained_but_their_hashes_are_checked(self):
        for shared in (
            "qualification/evidence/PHYS-01/reference.json",
            "qualification/fixtures/rtl/mux.sv",
            "scripts/qualification/rtl.py",
            ".dv-platform/sky130/pdk/cells.lib",
        ):
            with self.subTest(shared=shared), TemporaryDirectory() as directory:
                root = Path(directory)
                evidence = root / "qualification/evidence/PHYS-01"
                evidence.mkdir(parents=True)
                source = root / shared
                source.parent.mkdir(parents=True, exist_ok=True)
                if source.parent == evidence:
                    source.write_text(
                        json.dumps({"artifacts": [{"path": ".dv-platform/old/reference.log", "sha256": "b" * 64}]})
                    )
                else:
                    source.write_text("shared input")
                digest = hashlib.sha256(source.read_bytes()).hexdigest()
                manifest = evidence / "run.json"
                manifest.write_text(
                    json.dumps(
                        {
                            "artifacts": [
                                {"path": shared, "sha256": digest},
                                {"path": ".dv-platform/old/result.json", "sha256": "a" * 64},
                            ]
                        }
                    )
                )
                self.assertEqual(check_evidence(root), [])
                self.assertTrue(
                    any("missing artifact" in error for error in check_evidence(root, require_artifacts=True))
                )
                source.write_text("changed shared input" if source.suffix != ".json" else source.read_text() + "\n")
                self.assertTrue(any("changed artifact" in error for error in check_evidence(root)))

    def test_partial_retained_execution_still_requires_every_output_and_input(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "qualification/evidence/PHYS-01"
            evidence.mkdir(parents=True)
            output = root / ".dv-platform/run/first.log"
            output.parent.mkdir(parents=True)
            output.write_text("retained execution")
            manifest = evidence / "run.json"
            manifest.write_text(
                json.dumps(
                    {
                        "artifacts": [
                            {
                                "path": str(output.relative_to(root)),
                                "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                            },
                            {"path": ".dv-platform/run/second.log", "sha256": "a" * 64},
                            {"path": "qualification/fixtures/input.v", "sha256": "b" * 64},
                        ]
                    }
                )
            )
            for strict in (False, True):
                errors = check_evidence(root, require_artifacts=strict)
                self.assertTrue(any("missing artifact second.log" in error for error in errors))
                self.assertTrue(any("missing artifact input.v" in error for error in errors))

    def test_shared_input_symlinks_are_rejected_even_when_execution_is_absent(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            evidence = root / "qualification/evidence/PHYS-01"
            evidence.mkdir(parents=True)
            source = root / "scripts/linked.py"
            source.parent.mkdir()
            target = root / "target.py"
            target.write_text("data")
            source.symlink_to(target)
            (evidence / "run.json").write_text(
                json.dumps(
                    {
                        "artifacts": [
                            {"path": "scripts/linked.py", "sha256": hashlib.sha256(target.read_bytes()).hexdigest()},
                            {"path": ".dv-platform/old/result.json", "sha256": "a" * 64},
                        ]
                    }
                )
            )
            self.assertTrue(any("unsafe artifact" in error for error in check_evidence(root)))

    def test_compatibility_tracks_project_enums_without_python_standard_library_drift(self):
        from scripts.checks.compatibility import _normalized_text, capture_module_contracts

        contracts = capture_module_contracts()
        state = contracts["dv_platform.physical"]["ClosureState"]
        self.assertEqual(state["signature"], "(value)")
        self.assertEqual(state["members"], {"PASSED": "passed", "FAILED": "failed", "UNKNOWN": "unknown"})
        self.assertNotIn("StrEnum", contracts["dv_platform.physical"])
        self.assertEqual(
            _normalized_text("(choose from 'init', 'status')"), _normalized_text("(choose from init, status)")
        )

    def test_compatibility_fingerprints_detect_api_and_driver_changes(self):
        manifest = {
            "format": "v1",
            "modules": {},
            "dataclasses": {},
            "cli": {},
            "entry_points": {},
            "schemas": {},
            "artifacts": [],
        }
        before = fingerprints(manifest)
        self.assertEqual(compare(before, fingerprints(manifest)), ())
        manifest["artifacts"] = [{"sha256": "changed"}]
        self.assertEqual(compare(before, fingerprints(manifest)), ("artifacts compatibility fingerprint changed",))
