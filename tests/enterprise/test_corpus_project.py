from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from dv_platform.physical_design import file_digest, write_document
from scripts.qualification.corpus_project import prepare


class CorpusProjectTests(TestCase):
    def fixture(self, root, *, split="development"):
        source = root / "admission/source"
        source.mkdir(parents=True)
        (source / "block.v").write_text("module block(input clk);endmodule\n")
        write_document(
            source / "upstream.json",
            {
                "split": split,
                "blocks": {
                    "block": {
                        "top": "block",
                        "parameters": {},
                        "sources": ["block.v"],
                        "sha256": {"block.v": file_digest(source / "block.v")},
                    }
                },
            },
        )
        admission = source.parent / "admission.json"
        write_document(
            admission,
            {
                "block": "block",
                "top": "block",
                "parameters": {},
                "sources": ["source/block.v"],
                "status": "functional_checks_passed",
                "fixture_manifest_sha256": file_digest(source / "upstream.json"),
                "artifacts": {"source/" + path.name: file_digest(path) for path in source.iterdir()},
            },
        )
        return admission

    def test_heldout_cannot_start_physical_preparation_before_protocol_freeze(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            admission = self.fixture(root, split="heldout")
            with patch("scripts.qualification.corpus_project.lower_rtl_sources") as lower:
                with self.assertRaisesRegex(ValueError, "frozen comparison protocol"):
                    prepare(admission, root / "pdk", root / "project")
                lower.assert_not_called()
            self.assertFalse((root / "project").exists())

    def test_modified_source_or_false_admission_scope_stops_before_native_tools(self):
        for kind in ("source", "top", "parameters", "status"):
            with TemporaryDirectory() as directory, self.subTest(kind=kind):
                root = Path(directory)
                admission = self.fixture(root)
                if kind == "source":
                    (admission.parent / "source/block.v").write_text("changed after admission\n")
                else:
                    from dv_platform.signoff import read_document

                    record = read_document(admission)
                    record[kind] = {"width": 1} if kind == "parameters" else "changed"
                    write_document(admission, record)
                with patch("scripts.qualification.corpus_project.lower_rtl_sources") as lower:
                    with self.assertRaises(ValueError):
                        prepare(admission, root / "pdk", root / "project")
                    lower.assert_not_called()
                self.assertFalse((root / "project").exists())
