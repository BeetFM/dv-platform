"""One finalist's complete proofs and independent layout checks, without a release."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dv_platform.enterprise.layout import density_check, klayout_drc, magic_extract, netgen_lvs, stream_layout
from dv_platform.enterprise.physical_evidence import _verify_analysis
from dv_platform.enterprise.power import electrical_connectivity
from dv_platform.enterprise.signoff import _equivalence_checks, _perform, _result
from dv_platform.physical_design import file_digest, load_physical_project, write_document
from dv_platform.signoff import read_document


def validate_finalist(project_path: Path, analysis_path: Path, output: Path) -> dict[str, Any]:
    identities = {path: file_digest(path) for path in (project_path, analysis_path)}
    project = load_physical_project(project_path)
    work, analysis = analysis_path.parent, read_document(analysis_path)
    _verify_analysis(project_path.parent, project, work, analysis)
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    stage = work / "agent-validation"
    stage.mkdir(mode=0o700, exist_ok=False)
    checks: dict[str, Any] = {}
    _equivalence_checks(work, project, stage, checks, 4096)
    proofs = all(checks[name]["status"] == "passed" for name in ("equivalence_source", "equivalence_final"))
    if proofs:
        _layout_checks(work, project, stage, checks)
    layout = [checks.get(name, {}).get("status", "not_checked") for name in _LAYOUT_CHECKS]
    result = {
        "analysis_sha256": identities[analysis_path],
        "logical_equivalence": "passed" if proofs else "failed",
        "independent_layout": "passed" if all(state == "passed" for state in layout) else "incomplete_or_failed",
        "checks": checks,
        "passed": proofs and all(state == "passed" for state in layout),
        "signoff_approved": False,
    }
    _verify_analysis(project_path.parent, project, work, analysis)
    if any(file_digest(path) != digest for path, digest in identities.items()):
        raise ValueError("finalist project or analysis changed during independent validation")
    write_document(output / "validation.json", result)
    return result


_LAYOUT_CHECKS = ("drc_klayout", "drc_magic", "antenna", "lvs", "erc", "density")


def _layout_checks(work, project, stage, checks):
    streamed = _perform(work, stage, "stream", "KLayout", lambda: {"files": stream_layout(work, project, stage)})
    checks["stream"] = streamed
    if streamed["status"] != "passed":
        return
    checks["drc_klayout"] = _perform(work, stage, "drc_klayout", "KLayout", lambda: klayout_drc(work, project, stage))
    magic = _perform(work, stage, "drc_magic", "Magic", lambda: magic_extract(work, project, stage))
    checks["drc_magic"] = magic
    if magic["metrics"].get("complete") is True:
        checks["antenna"] = _result(
            "passed" if magic["metrics"]["antenna_violations"] == 0 else "failed",
            "Magic",
            "final-layout antenna analysis",
            magic["artifacts"],
            magic["metrics"],
        )
        checks["lvs"] = _perform(work, stage, "lvs", "Netgen", lambda: netgen_lvs(work, project, stage))
    checks["erc"] = _perform(
        work, stage, "erc", "OpenROAD/OpenDB + KLayout", lambda: electrical_connectivity(work, project, stage)
    )
    checks["density"] = _perform(work, stage, "density", "Magic", lambda: density_check(work, project, stage))
