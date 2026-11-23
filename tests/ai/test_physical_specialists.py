import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dv_platform.ai.gateway import LiteLLMGateway
from dv_platform.ai.physical_specialists import propose_physical_actions
from dv_platform.core.config import default_config
from dv_platform.domain.models import AIConfig
from dv_platform.physical_design import physical_requirements
from tests.ai.test_physical_design import Client, analysis


def options():
    return [
        {
            "id": identifier,
            "specialist": role,
            "description": "Native-verified " + identifier,
            "evidence_ids": ["electrical:" + identifier],
            "plan": {"directory": "/private/native/checkpoint", "tcl": "never send native implementation"},
        }
        for identifier, role in (
            ("resize-a", "cell_sizing"),
            ("resize-b", "cell_sizing"),
            ("buffer-a", "buffering"),
            ("clock-a", "placement_clock"),
        )
    ]


def selection(identifier):
    return {
        "option_id": identifier,
        "reason": "Address the measured capacitance failure.",
        "evidence_ids": ["metric:cap_slack_percent"],
    }


def coordinated(identifiers):
    return {
        "candidate_ids": identifiers,
        "reason": "Measure the smallest targeted repair first.",
        "evidence_ids": ["metric:cap_slack_percent"],
    }


class PhysicalSpecialistTests(TestCase):
    def run_team(self, directory, replies, *, menu=None, history=None, network=True, **ai_settings):
        config = replace(
            default_config(Path(directory)),
            allow_network=network,
            ai=AIConfig(
                model="fixture/physical", allowed_stages=("physical_design",), max_repair_attempts=0, **ai_settings
            ),
        )
        client = Client(replies)
        observed = analysis()
        result, decisions = propose_physical_actions(
            LiteLLMGateway(config, client),
            observed,
            physical_requirements(observed),
            options() if menu is None else menu,
            history or [],
        )
        return result, decisions, client

    def test_roles_nominate_only_their_tools_and_coordinator_orders_actual_nominations(self):
        with TemporaryDirectory() as directory:
            result, decisions, client = self.run_team(
                directory,
                [
                    selection("resize-a"),
                    selection("buffer-a"),
                    selection("clock-a"),
                    coordinated(["buffer-a", "resize-a"]),
                ],
            )
            self.assertEqual(result["candidate_ids"], ["buffer-a", "resize-a"])
            self.assertEqual([item["status"] for item in result["specialists"]], ["proposed"] * 3)
            self.assertEqual(len(decisions), 4)
            self.assertTrue(all(item.status == "accepted" and item.run_record_path.is_file() for item in decisions))
            self.assertEqual(sum(item.attempts for item in decisions), 4)
            roles = ["cell_sizing", "buffering", "placement_clock", "coordinator"]
            for request, role in zip(client.requests, roles, strict=True):
                context = json.loads(request.user_prompt)
                self.assertEqual(context["specialist"], role)
                self.assertEqual(context["requirements"]["clocks"], {"core": 0.485})
                self.assertEqual(context["requirements"]["resolved_constraints_sha256"], "unchanged")
                self.assertNotIn("/private/", request.user_prompt)
                self.assertNotIn("never send native implementation", request.user_prompt)
                self.assertTrue(all("plan" not in option for option in context["options"]))
                if role != "coordinator":
                    self.assertTrue(all(option["specialist"] == role for option in context["options"]))
            coordinator = json.loads(client.requests[-1].user_prompt)
            self.assertEqual({item["id"] for item in coordinator["options"]}, {"resize-a", "buffer-a", "clock-a"})

    def test_forged_cross_role_and_executable_specialist_responses_fail_closed(self):
        invalid = [
            selection("invented"),
            selection("buffer-a"),
            selection(True),
            {**selection("resize-a"), "tcl": "set_false_path -from [all_inputs]"},
            {**selection("resize-a"), "evidence_ids": ["invented:pin"]},
            {**selection("resize-a"), "evidence_ids": ["setup:0", "setup:0"]},
            {**selection("resize-a"), "reason": " "},
        ]
        for reply in invalid:
            with self.subTest(reply=reply), TemporaryDirectory() as directory:
                result, decisions, client = self.run_team(directory, [reply])
                self.assertIsNone(result)
                self.assertEqual(len(decisions), 1)
                self.assertEqual(decisions[0].fallback_reason, "repair_attempts_exhausted")
                self.assertEqual(len(client.requests), 1)

    def test_coordinator_cannot_invent_repeat_or_select_an_unnominated_action(self):
        invalid = [
            coordinated(["resize-b"]),
            coordinated(["invented"]),
            coordinated(["resize-a", "resize-a"]),
            coordinated(None),
            coordinated(["resize-a", "buffer-a", "clock-a", "resize-b"]),
            {**coordinated(["resize-a"]), "repair": {"clock_period": 200}},
        ]
        for reply in invalid:
            with self.subTest(reply=reply), TemporaryDirectory() as directory:
                result, decisions, client = self.run_team(
                    directory,
                    [selection("resize-a"), selection("buffer-a"), selection("clock-a"), reply],
                )
                self.assertIsNone(result)
                self.assertEqual(len(decisions), 4)
                self.assertEqual(decisions[-1].fallback_reason, "repair_attempts_exhausted")
                self.assertEqual(len(client.requests), 4)

    def test_tried_choices_are_removed_and_results_are_supplied_to_next_decision(self):
        with TemporaryDirectory() as directory:
            history = [
                {
                    "option_id": "resize-a",
                    "directory": "/private/history",
                    "metrics": {"cap_slack_percent": -3},
                    "evaluation": {
                        "improvements": ["cap_slack_percent"],
                        "regressions": [],
                        "directory": "/private/evaluation",
                    },
                }
            ]
            result, decisions, client = self.run_team(
                directory,
                [selection("resize-b"), selection(None), selection(None), coordinated(["resize-b"])],
                history=history,
            )
            self.assertEqual(result["candidate_ids"], ["resize-b"])
            self.assertEqual(len(decisions), 4)
            context = json.loads(client.requests[0].user_prompt)
            self.assertEqual([item["id"] for item in context["options"]], ["resize-b"])
            self.assertEqual(context["history"][0]["metrics"], {"cap_slack_percent": -3})
            self.assertNotIn("/private/", client.requests[0].user_prompt)
        with TemporaryDirectory() as directory:
            result, decisions, _ = self.run_team(directory, [selection("resize-a")], history=history)
            self.assertIsNone(result)
            self.assertEqual(len(decisions), 1)

    def test_network_denial_and_provider_error_stop_before_following_roles(self):
        with TemporaryDirectory() as directory:
            result, decisions, client = self.run_team(directory, [], network=False)
            self.assertIsNone(result)
            self.assertEqual(decisions[0].fallback_reason, "network_denied")
            self.assertEqual(decisions[0].attempts, 0)
            self.assertEqual(client.requests, [])
        with TemporaryDirectory() as directory:
            result, decisions, client = self.run_team(directory, [selection("resize-a")])
            self.assertIsNone(result)
            self.assertEqual(len(decisions), 2)
            self.assertEqual(len(client.requests), 2)
            self.assertNotEqual(decisions[1].status, "accepted")

    def test_absent_options_and_specialist_abstention_do_not_invent_native_work(self):
        with TemporaryDirectory() as directory:
            result, decisions, client = self.run_team(directory, [], menu=[])
            self.assertEqual(result["candidate_ids"], [])
            self.assertEqual(decisions, [])
            self.assertEqual(client.requests, [])
            self.assertTrue(all(item["status"] == "no_supported_option" for item in result["specialists"]))
        with TemporaryDirectory() as directory:
            result, decisions, client = self.run_team(directory, [selection(None)], menu=options()[:1])
            self.assertEqual(result["candidate_ids"], [])
            self.assertEqual(result["specialists"][0]["status"], "stopped")
            self.assertEqual(len(decisions), 1)
            self.assertEqual(len(client.requests), 1)

    def test_duplicate_menus_history_and_context_overflow_fail_before_a_model_call(self):
        for menu, history in (
            ([options()[0], options()[0]], []),
            (options(), [{"option_id": "resize-a"}, {"option_id": "resize-a"}]),
            (options() * 7, []),
        ):
            with self.subTest(menu=len(menu), history=history), TemporaryDirectory() as directory:
                with self.assertRaises(ValueError):
                    self.run_team(directory, [], menu=menu, history=history)
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "max_context_chars"):
                self.run_team(directory, [], max_context_chars=1024)

    def test_nine_view_constraints_and_failures_survive_factoring(self):
        with TemporaryDirectory() as directory:
            observed = analysis()
            observed["scenarios"] = {}
            for index in range(9):
                name = "view" + str(index)
                observed["scenarios"][name] = {
                    "metrics": {"setup_wns_ns": index, "cap_slack_percent": -6},
                    "clocks": {"core": 0.485},
                }
                observed["metrics"][f"scenario:{name}:cap_slack_percent"] = -6
            observed["production_limits"] = {"area_max_um2": None, "power_max_watts": None}
            config = replace(
                default_config(Path(directory)),
                allow_network=True,
                ai=AIConfig(model="fixture/physical", allowed_stages=("physical_design",)),
            )
            client = Client([selection("resize-a"), coordinated(["resize-a"])])
            result, _ = propose_physical_actions(
                LiteLLMGateway(config, client), observed, physical_requirements(observed), options()[:1], []
            )
            self.assertEqual(result["candidate_ids"], ["resize-a"])
            context = json.loads(client.requests[0].user_prompt)
            self.assertEqual(set(context["analysis"]["scenarios"]), set(observed["scenarios"]))
            self.assertEqual(context["requirements"]["scenario_metrics"]["scenarios"], sorted(observed["scenarios"]))
            self.assertEqual(context["requirements"]["scenario_metrics"]["metrics"]["cap_slack_percent"]["target"], 0)
            self.assertIn("scenario:view8:cap_slack_percent", context["unmet_requirements"])

    def test_input_options_are_not_mutated(self):
        with TemporaryDirectory() as directory:
            menu = options()
            before = deepcopy(menu)
            self.run_team(directory, [selection(None)] * 3, menu=menu)
            self.assertEqual(menu, before)
