import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openroad_agent.config import AgentError, Project, canonical, file_hash
from openroad_agent.native import NativeFlow
from openroad_agent.orchestrator import Orchestrator
from openroad_agent.relocation import layout_context, read_result, request_text, validate_relocation
from openroad_agent.team_evidence import verify_packet
from openroad_agent.worker import report_summary
from tests import test_team as team_support
from tests.support import LocalRepairPolicy, ModelServer
from tests.test_core import ROOT, mock_native, settings


def relocation(name="inst_1", x=22.0, y=20.0, limit=5.0, kind="cell", orientation="R0"):
    return {"kind": kind, "max_displacement_um": limit, "halo_um": 0,
            "moves": [{"instance": name, "x_um": x, "y_um": y, "orientation": orientation}]}


class RelocationValidationTests(unittest.TestCase):
    def test_schema_rejects_commands_wrong_stages_and_invalid_geometry(self):
        value = relocation()
        bad = [value | {"script": "exec injected"}, value | {"kind": "other"},
               value | {"max_displacement_um": True}, value | {"max_displacement_um": float("nan")},
               value | {"max_displacement_um": 101}, value | {"halo_um": 1}, value | {"moves": []},
               value | {"moves": value["moves"] * 2}, value | {"moves": value["moves"] * 9},
               relocation(name="bad\nname"), relocation(name="\ud800"), relocation(x=float("inf")),
               relocation(y=-1), relocation(orientation="bad")]
        for candidate in bad:
            with self.subTest(candidate=repr(candidate)), self.assertRaises(AgentError):
                validate_relocation(candidate, "placement")
        for stage, candidate in (("floorplan", value), ("cts", relocation(kind="macro")),
                                 ("global_route", value), ("detailed_route", value)):
            with self.subTest(stage=stage), self.assertRaises(AgentError):
                validate_relocation(candidate, stage)

    def test_instance_names_are_encoded_as_data_and_order_is_canonical(self):
        name = "u;[exec touch SHOULD_NOT_EXIST]$data"
        value = validate_relocation(relocation(name=name), "placement")
        text = request_text(value)
        self.assertNotIn(name, text)
        self.assertNotIn("exec", text)
        self.assertEqual(bytes.fromhex(text.splitlines()[1].split("\t")[0]).decode(), name)
        reverse = value | {"moves": [relocation(name="z")["moves"][0], relocation(name="a")["moves"][0]]}
        self.assertEqual([item["instance"] for item in validate_relocation(reverse, "placement")["moves"]], ["a", "z"])

    def test_macro_allowlist_is_explicit_and_part_of_native_requirements(self):
        data = json.loads((ROOT / 'fixtures/counter/project.json').read_text())
        with tempfile.TemporaryDirectory(dir=ROOT / '.dv-platform') as folder:
            path = Path(folder) / 'project.json'
            path.write_text(json.dumps(data | {'relocatable_macros': ['u_mem']}))
            self.assertEqual(Project(ROOT, path).native_config()['relocatable_macros'], ['u_mem'])
            for bad in (True, 'u_mem', ['u_mem', 'u_mem'], [123], ['bad\nname'], [{}]):
                path.write_text(json.dumps(data | {'relocatable_macros': bad}))
                with self.subTest(value=bad), self.assertRaises(AgentError):
                    Project(ROOT, path)

    def test_result_parser_rejects_false_counts_displacements_and_collateral_diffs(self):
        request = validate_relocation(relocation(x=22), 'placement')
        name = 'inst_1'.encode().hex()
        line = f'{name}\t21\t20\tR0\t22\t20\tR0\n'
        with tempfile.TemporaryDirectory(dir=ROOT / '.dv-platform') as folder:
            result = Path(folder) / 'relocation-result.tsv'
            diff = Path(folder) / 'relocation-diff.tsv'
            result.write_text('relocation_result_v1\t1\t0\t1\n' + line)
            diff.write_text(line)
            self.assertEqual(read_result(folder, request)['changed'], 1)
            for header, row, changes in [
                ('relocation_result_v1\t0\t0\t1\n', line, line),
                ('relocation_result_v1\t1\t0\t1\n', line.replace('\t22\t', '\t99\t'), line),
                ('relocation_result_v1\t1\t1\t1\n', line, line),
                ('relocation_result_v1\t1\t0\t1\n', line, ''),
            ]:
                result.write_text(header + row)
                diff.write_text(changes)
                with self.subTest(header=header, row=row, changes=changes), self.assertRaises(AgentError):
                    read_result(folder, request)


class RelocationPolicy(team_support.TeamPolicy):
    def __call__(self, payload):
        answer = super().__call__(payload)
        context = json.loads(payload["messages"][-1]["content"])
        if context["task"] == "assign":
            for index, profile in enumerate(answer["profiles"]):
                profile["thresholds"] = {"move_limit_um": [[1, 3], [3, 6], [6, 9]][index]}
        if context["task"] == "propose":
            worker, round_number = context["worker"], context["round"]
            source = next(item for item in context["relocation"]["layout"]["instances"] if item["instance"] == f"inst_{worker}")
            answer.update(operation="relocate", parameters={}, repairs=[], source=context["baseline_report"],
                          relocation=relocation(name=source["instance"], x=source["x_um"] + round_number * 0.1,
                                                y=source["y_um"], limit=[2, 5, 8][worker - 1]))
            answer["idea"] = f"Relocate instance inst_{worker} to test its local timing hypothesis"
        return answer


class RelocationTeamTests(unittest.TestCase):
    setUp = team_support.TeamTests.setUp
    tearDown = team_support.TeamTests.tearDown
    run_team = team_support.TeamTests.run_team

    def test_failed_move_retries_the_healthy_checkpoint_without_resetting_trial_count(self):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, 'optimize')
        flow.checkpoints['floorplan'] = self.baseline['checkpoints']['floorplan']
        with patch('openroad_agent.native.run_process', side_effect=mock_native):
            flow.synthesize()
            healthy = flow.execute('placement', {})
        seed_hash = file_hash(Path(healthy['folder']) / 'design.odb')

        def fail(argv, cwd, log, *args, **kwargs):
            Path(log).write_text('Error: stage.tcl, 130 Requested displacement exceeds scope\n')
            return {'returncode': 1, 'timed_out': False, 'seconds': 0.001}

        with patch('openroad_agent.native.run_process', side_effect=fail):
            failed = flow.execute('placement', {}, operation='relocate', relocation=relocation())
        self.assertFalse(failed['success'])
        self.assertEqual(flow.local_candidate('placement')['node_id'], healthy['node_id'])
        self.assertTrue(any('exceeds scope' in line for line in report_summary(failed)['diagnostics']))
        with patch('openroad_agent.native.run_process', side_effect=mock_native):
            retried = flow.execute('placement', {}, operation='relocate', relocation=relocation())
        self.assertTrue(retried['success'])
        self.assertEqual(retried['predecessor'], healthy['node_id'])
        self.assertEqual(len(flow.reports), 3)
        self.assertEqual(file_hash(Path(healthy['folder']) / 'design.odb'), seed_hash)

    def test_single_worker_can_request_a_checkpoint_relocation(self):
        class Policy(LocalRepairPolicy):
            def __call__(self, payload):
                answer = super().__call__(payload)
                if answer.get('action') == 'repair' and answer.get('stage') == 'placement':
                    context = json.loads(payload['messages'][-1]['content'])
                    instance = context['relocation']['layout']['instances'][0]
                    answer.pop('repairs')
                    answer.update(action='relocate', relocation=relocation(instance['instance'], instance['x_um'] + 0.1, instance['y_um']))
                return answer
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, 'optimize')
        with ModelServer(Policy()) as server, patch('openroad_agent.native.run_process', side_effect=mock_native):
            result = Orchestrator(flow, self.baseline, {**settings(server.url), 'max_total_tokens': 192000}, {'AGENT_API_KEY': 'local-test-key', 'SUBAGENT_API_KEY': 'local-test-key'}).run()
        self.assertFalse(server.errors)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len([report for report in flow.reports if report['operation'] == 'relocate']), 1)

    def test_nine_relocations_share_one_incumbent_and_pass_the_existing_evidence_gate(self):
        policy = RelocationPolicy()
        _, team, result, physical = self.run_team(policy)
        self.assertEqual(result["status"], "stage_complete")
        self.assertEqual(len(physical), 9)
        self.assertEqual(result["model_usage"]["calls"], 33)
        self.assertTrue(all(row["report"]["operation"] == "relocate" for row in team.records))
        self.assertTrue(all(row["report"]["relocation_result"]["changed"] == 1 for row in team.records))
        self.assertLessEqual(Path(team.evidence.file["path"]).stat().st_size, 24000)
        self.assertTrue(all(record["proposal"]["base_report"] == team.baseline["checkpoints"]["placement"]["node_id"]
                            for record in team.records))
        self.assertTrue(layout_context(team.records[0]["report"])["instances"])
        packet = copy.deepcopy(team.approved["packet"])
        packet["trials"][0]["relocation"]["moves"][0]["x_um"] += 1
        path = self.state / "changed-move.json"
        path.write_text(canonical(packet))
        with self.assertRaisesRegex(AgentError, "relocation"):
            verify_packet(self.graph, {"path": str(path), "sha256": file_hash(path)}, packet)
        report = team.records[0]["report"]
        artifact = Path(report["folder"]) / "relocation-request.tsv"
        artifact.write_text(artifact.read_text() + "modified")
        with self.assertRaises(AgentError):
            verify_packet(self.graph, team.evidence.file, team.approved["packet"])


if __name__ == "__main__":
    unittest.main()
