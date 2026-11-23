import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from dv_platform.ai.gateway import LiteLLMGateway
from dv_platform.core.config import default_config
from dv_platform.domain.models import AIConfig
from dv_platform.enterprise.physical_agents import run_physical_agents
from dv_platform.physical_design import file_digest, write_document
from dv_platform.signoff import read_document
from tests.ai.test_physical_design import Client, analysis
from tests.enterprise.test_physical_optimization import candidate
from tests.support.entitlements import issue_test_entitlement

BACKEND = "dv_platform.enterprise.physical_agents"


class PhysicalAgentRunnerTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config = replace(
            default_config(self.root),
            work_dir=self.root / "work",
            allow_network=True,
            ai=AIConfig(model="fixture/physical", allowed_stages=("physical_design",)),
            product=issue_test_entitlement(self.root, ("cli.enterprise", "adapter.enterprise")),
        )
        self.source_project = self.root / "source/project.json"
        write_document(self.source_project, {})
        self.output = self.config.work_dir / "specialists"
        self.baseline_path = self.root / "baseline/analysis.json"
        self.baseline_path.parent.mkdir()
        self.artifact = self.baseline_path.parent / "final.odb"
        self.artifact.write_text("original checkpoint\n")
        self.baseline = analysis()
        self.baseline["artifacts"] = {"final.odb": file_digest(self.artifact)}
        write_document(self.baseline_path, self.baseline)
        self.evidence_path = self.root / "evidence/evidence.json"
        self.snapshot = self.evidence_path.parent / "snapshot/analysis.json"
        write_document(self.snapshot, self.baseline)
        self.evidence = {"design": "fixture", "checkpoint": {"sha256": "b" * 64}}
        write_document(self.evidence_path, self.evidence)
        self.menu = [
            {
                "id": f"resize-{index}",
                "specialist": "cell_sizing",
                "description": "Legal cell repair",
                "evidence_ids": ["metric:cap_slack_percent"],
                "plan": {},
            }
            for index in range(3)
        ]
        self.validation = Mock(
            return_value={"passed": True, "logical_equivalence": "passed", "independent_layout": "passed"}
        )
        patches = {
            "verify_physical_evidence": {"return_value": self.evidence},
            "_verify_lineage": {},
            "snapshot_workflow": {"return_value": {}},
            "verify_current_workflow": {},
            "code_graph_context": {"return_value": SimpleNamespace(status="disabled", calls=0, provenance={}, text="")},
            "_options": {"return_value": self.menu},
            "_refresh_evidence": {"return_value": self.root / "refreshed/evidence.json"},
        }
        self.mocks = {}
        for name, arguments in patches.items():
            context = patch(f"{BACKEND}.{name}", **arguments)
            self.mocks[name] = context.start()
            self.addCleanup(context.stop)
        module = SimpleNamespace(validate_finalist=self.validation)
        context = patch.dict(sys.modules, {"dv_platform.enterprise.agent_validation": module})
        context.start()
        self.addCleanup(context.stop)

    def decision(self, *, available=True):
        gateway = LiteLLMGateway(replace(self.config, allow_network=available), Client([{}] if available else []))
        return gateway.execute(
            stage="physical_design",
            system_prompt="Fixture specialist",
            user_prompt="fixture",
            response_schema={"type": "object"},
            context="fixture",
        )

    def step(self, measured, index):
        return {
            "iteration": index,
            "option_id": self.menu[index - 1]["id"],
            "specialist": "cell_sizing",
            "project": str(self.root / f"candidate-{index}/project.json"),
            "analysis_path": str(self.root / f"candidate-{index}/analysis.json"),
            "analysis": measured,
            "logical_equivalence": "not_checked",
            "independent_layout": "not_checked",
        }

    def run_cases(self, cases, *, limit=3, decision=None, proposal=True):
        def select(gateway, incumbent, requirements, options, history, **kwargs):
            selected = {"candidate_ids": [options[len(history)]["id"]], "specialists": [], "reason": "Measured repair"}
            return selected if proposal else None, [decision or self.decision(available=proposal)]

        with (
            patch(f"{BACKEND}.propose_physical_actions", side_effect=select) as select_action,
            patch(
                f"{BACKEND}._execute_action",
                side_effect=[self.step(value, index) for index, value in enumerate(cases, 1)],
            ) as execute,
        ):
            record = run_physical_agents(
                self.config,
                self.evidence_path,
                self.baseline_path,
                self.output,
                source_project=self.source_project,
                max_candidates=limit,
                model_client=Client([]),
            )
        return record, select_action, execute

    def test_changed_baseline_artifact_or_incumbent_clock_stops_before_planning_or_execution(self):
        for change in ("artifact", "clock"):
            with self.subTest(change=change):
                self.artifact.write_text("changed\n" if change == "artifact" else "original checkpoint\n")
                incumbent = deepcopy(self.baseline)
                if change == "clock":
                    incumbent["clocks"] = {"core": 100}
                write_document(self.snapshot, incumbent)
                with (
                    patch(f"{BACKEND}.propose_physical_actions") as select_action,
                    patch(f"{BACKEND}._execute_action") as execute,
                    self.assertRaises(ValueError),
                ):
                    run_physical_agents(
                        self.config,
                        self.evidence_path,
                        self.baseline_path,
                        self.output,
                        source_project=self.source_project,
                    )
                select_action.assert_not_called()
                execute.assert_not_called()
                self.mocks["_options"].assert_not_called()
                self.assertFalse(self.output.exists())

    def test_selected_partial_refreshes_evidence_and_legal_options_before_next_proposal(self):
        first = candidate()
        second = candidate(wns=-0.005, tns=-0.05)
        record, select_action, execute = self.run_cases([first, second], limit=2)
        self.assertEqual([step["selected"] for step in record["iterations"]], [True, True])
        self.mocks["_refresh_evidence"].assert_called_once()
        refreshed = self.mocks["_refresh_evidence"].return_value
        self.assertEqual(self.mocks["_options"].call_args_list[1].args[0], refreshed)
        self.assertEqual(execute.call_args_list[1].args[1], refreshed)
        self.assertIs(select_action.call_args_list[1].args[1], first)
        self.assertEqual(record["selected"], "candidate-2")
        self.assertFalse(record["accepted"])
        self.assertEqual(record["logical_equivalence"], "not_checked")
        self.validation.assert_not_called()

    def test_rejected_candidate_preserves_incumbent_and_does_not_refresh_geometry(self):
        record, select_action, execute = self.run_cases([candidate(tns=-0.5), candidate()], limit=2)
        self.assertEqual([step["selected"] for step in record["iterations"]], [False, True])
        self.assertEqual(record["iterations"][0]["evaluation"]["regressions"], ["setup_tns_ns"])
        self.assertEqual(select_action.call_args_list[1].args[1]["metrics"], self.baseline["metrics"])
        self.assertEqual(execute.call_args_list[1].args[1], self.evidence_path.resolve())
        self.mocks["_refresh_evidence"].assert_not_called()
        self.validation.assert_not_called()

    def test_shared_three_candidate_budget_cannot_become_three_candidates_per_specialist(self):
        record, select_action, execute = self.run_cases(
            [candidate(wns=-0.02, tns=-0.2), candidate(wns=-0.015, tns=-0.15), candidate()]
        )
        self.assertEqual(record["candidate_budget"], 3)
        self.assertEqual(len(record["iterations"]), 3)
        self.assertEqual(execute.call_count, 3)
        self.assertEqual(select_action.call_count, 3)
        self.assertEqual(record["status"], "no_closed_candidate")
        self.assertEqual(record["stop_reason"], "candidate_budget_exhausted")
        self.assertFalse(record["accepted"])
        self.assertEqual(record["model_call_count"], 3)
        self.validation.assert_not_called()

    def test_setup_closure_still_needs_electrical_closure_before_finalist_validation(self):
        setup_only = candidate(wns=0.1, tns=0)
        closed = deepcopy(setup_only)
        closed["metrics"]["cap_slack_percent"] = 10
        record, _, execute = self.run_cases([setup_only, closed])
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(
            record["iterations"][0]["evaluation"]["assessment"]["unmet_requirements"], ["cap_slack_percent"]
        )
        self.assertEqual(record["assessment"]["unmet_requirements"], [])
        self.validation.assert_called_once_with(
            Path(record["iterations"][1]["project"]),
            Path(record["iterations"][1]["analysis_path"]),
            self.output / "validation",
        )
        self.assertTrue(record["accepted"])
        self.assertEqual(record["status"], "validated_improvement")
        self.assertFalse(record["signoff_approved"])

    def test_failed_finalist_validation_never_accepts_a_screening_winner(self):
        closed = candidate(wns=0.1, tns=0)
        closed["metrics"]["cap_slack_percent"] = 10
        self.validation.return_value = {
            "passed": False,
            "logical_equivalence": "passed",
            "independent_layout": "failed",
        }
        record, _, execute = self.run_cases([closed])
        self.assertEqual(execute.call_count, 1)
        self.assertTrue(record["iterations"][0]["selected"])
        self.assertEqual(record["status"], "closed_validation_failed")
        self.assertFalse(record["accepted"])
        self.assertFalse(record["signoff_approved"])
        self.assertEqual(record["independent_layout"], "failed")
        persisted = read_document(self.output / "run.json")
        self.assertFalse(persisted["accepted"])

    def test_unavailable_model_records_fallback_and_runs_no_native_candidate(self):
        record, _, execute = self.run_cases([], proposal=False)
        execute.assert_not_called()
        self.assertEqual(record["status"], "ai_unavailable")
        self.assertEqual(record["model_call_count"], 0)
        self.assertEqual(record["decisions"][0]["fallback_reason"], "network_denied")
        self.assertFalse(record["accepted"])
        self.mocks["_refresh_evidence"].assert_not_called()

    def test_missing_escaping_and_malformed_provenance_stop_before_native_execution(self):
        original = self.decision()
        outside = self.root / "outside-receipt.json"
        outside.write_text("{}")
        link = self.config.work_dir / "linked-receipt.json"
        link.symlink_to(original.run_record_path)
        malformed = self.config.work_dir / "malformed-receipt.json"
        malformed.write_text("not-json")
        mismatched = self.config.work_dir / "mismatched-receipt.json"
        write_document(mismatched, {**read_document(original.run_record_path), "attempts": 99})
        for receipt in (None, outside, link, malformed, mismatched):
            with self.subTest(receipt=receipt):
                self.output = self.config.work_dir / f"bad-receipt-{str(receipt).rsplit('/', 1)[-1]}"
                decision = replace(original, run_record_path=receipt)
                with (
                    patch(
                        f"{BACKEND}.propose_physical_actions",
                        return_value=({"candidate_ids": [self.menu[0]["id"]]}, [decision]),
                    ),
                    patch(f"{BACKEND}._execute_action") as execute,
                    self.assertRaises(ValueError),
                ):
                    run_physical_agents(
                        self.config,
                        self.evidence_path,
                        self.baseline_path,
                        self.output,
                        source_project=self.source_project,
                        max_candidates=1,
                        model_client=Client([]),
                    )
                execute.assert_not_called()
                persisted = read_document(self.output / "run.json")
                self.assertEqual(persisted["status"], "error")
                self.assertFalse(persisted["accepted"])


class PhysicalAgentLineageTests(TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source/project.json"
        self.evidence_path = self.root / "evidence/evidence.json"
        self.snapshot = self.evidence_path.parent / "snapshot/project.json"
        self.baseline_path = self.root / "baseline/analysis.json"
        self.baseline = analysis()
        self.project = {
            "schema_version": 2,
            "design": "aes_cipher_top",
            "flow": "flow.tcl",
            "inputs": ["flow.tcl", "mapped.v", "reference.v", "cells.lib", "functional.sdc", "technology.json"],
            "libraries": ["cells.lib"],
            "constraints": ["functional.sdc"],
            "reference_netlist": "reference.v",
            "technology_lock": "technology.json",
            "deliverables": {"odb": "final.odb", "netlist": "final.v"},
        }
        write_document(self.source, self.project)
        snapshot = {**self.project, "inputs": [*self.project["inputs"], "repair.odb"]}
        write_document(self.snapshot, snapshot)
        for name in self.project["inputs"]:
            for directory in (self.source.parent, self.snapshot.parent):
                (directory / name).write_text(name + "\n")
        (self.snapshot.parent / "flow.tcl").write_text("supported repair flow\n")
        (self.snapshot.parent / "repair.odb").write_text("repair checkpoint\n")

    def verify_lineage(self):
        from dv_platform.enterprise.physical_agents import _verify_lineage

        with (
            patch(f"{BACKEND}.load_physical_project", side_effect=read_document),
            patch(f"{BACKEND}._verify_analysis") as verify_baseline,
        ):
            _verify_lineage(self.evidence_path, self.source, self.baseline_path, self.baseline)
        return verify_baseline

    def test_repair_flow_and_additive_inputs_preserve_original_design_and_baseline_binding(self):
        verify_baseline = self.verify_lineage()
        verify_baseline.assert_called_once_with(
            self.source.parent, self.project, self.baseline_path.parent, self.baseline
        )

    def test_changed_mapped_reference_library_sdc_and_technology_inputs_are_rejected(self):
        for name in ("mapped.v", "reference.v", "cells.lib", "functional.sdc", "technology.json"):
            with self.subTest(input=name):
                target = self.snapshot.parent / name
                target.write_text("unrelated design input\n")
                try:
                    with self.assertRaises(ValueError):
                        self.verify_lineage()
                finally:
                    target.write_text(name + "\n")

    def test_missing_original_inventory_and_changed_manifest_contract_are_rejected(self):
        original = read_document(self.snapshot)
        invalid = [
            {**original, "inputs": [name for name in original["inputs"] if name != "mapped.v"]},
            {**original, "design": "different_design"},
            {**original, "libraries": ["different.lib"]},
            {**original, "constraints": ["different.sdc"]},
            {**original, "deliverables": {"odb": "different.odb", "netlist": "final.v"}},
        ]
        for manifest in invalid:
            with self.subTest(manifest=manifest):
                write_document(self.snapshot, manifest)
                with self.assertRaises(ValueError):
                    self.verify_lineage()
