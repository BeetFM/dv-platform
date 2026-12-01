import json
import tempfile
import threading
import unittest
from pathlib import Path
from threading import get_ident
from types import SimpleNamespace
from unittest.mock import patch

from openroad_agent.config import AgentError, BudgetExhausted
from openroad_agent.graph import Graph
from openroad_agent.models import ModelClient


ROOT = Path(__file__).resolve().parent.parent


def settings():
    return {"manager": "gpt-6.1-sol", "worker": "gpt-6-luna",
            "model_list": [{"model_name": alias, "litellm_params": {"model": f"openai/{alias}",
                            "api_base": "http://127.0.0.1:1/v1", "api_key": f"os.environ/{prefix}_API_KEY"}}
                           for alias, prefix in zip(("gpt-6.1-sol", "gpt-6-luna"), ("AGENT", "SUBAGENT"))],
            "manager_output_tokens": 2400, "worker_output_tokens": 700,
            "max_calls": 8, "max_total_tokens": 48000}


class BatchModelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="model-batch-", dir=ROOT / ".dv-platform")
        self.graph = Graph(Path(self.temp.name) / "truth.sqlite3")
        self.run = self.graph.put("run", {"test": "batch"})
        self.agents = [self.graph.put("agent", {"index": index}) for index in range(3)]

    def tearDown(self):
        self.graph.close()
        self.temp.cleanup()

    def client(self, router, max_calls=8):
        config = settings() | {"max_calls": max_calls}
        fake_litellm = SimpleNamespace(Router=lambda **_: router, suppress_debug_info=False,
                                       telemetry=True, set_verbose=True)
        with patch.dict("sys.modules", {"litellm": fake_litellm}), \
                patch("openroad_agent.models.importlib.metadata.version", return_value="test"):
            return ModelClient(config, {"AGENT_API_KEY": "batch-test-key", "SUBAGENT_API_KEY": "batch-test-key"}, self.graph, self.run)

    @staticmethod
    def response(decision, usage=None, finish="stop", content=None):
        result = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(decision)}}],
                  "usage": usage or {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}}
        if finish != "stop":
            result["choices"][0]["finish_reason"] = finish
        if content is not None:
            result["choices"][0]["message"]["content"] = content
        return SimpleNamespace(model_dump=lambda **_: result)

    def test_overlaps_transport_and_keeps_graph_writes_on_caller_thread(self):
        barrier = threading.Barrier(3)
        caller = get_ident()
        graph_threads = []

        class Router:
            def completion(inner, **_):
                barrier.wait(timeout=5)
                return BatchModelTests.response({"action": "review", "reason": "parallel response"})

        client = self.client(Router())
        for name in ("put", "link"):
            original = getattr(self.graph, name)

            def tracked(*args, _original=original, **kwargs):
                graph_threads.append(get_ident())
                return _original(*args, **kwargs)

            setattr(self.graph, name, tracked)
        answers = client.ask_many("worker", "Return JSON", [{"round": 1, "peer": n} for n in range(3)], self.agents)

        self.assertEqual([answer["action"] for answer in answers], ["review"] * 3)
        self.assertEqual(client.usage(), {"calls": 3, "total_tokens": 450, "by_role": {"manager": 0, "worker": 450}})
        calls = self.graph.children(self.run, "called")
        self.assertEqual(sorted(node["data"]["call"] for node in calls), [1, 2, 3])
        self.assertEqual({node["data"]["agent"] for node in calls}, set(self.agents))
        self.assertTrue(graph_threads)
        self.assertEqual(set(graph_threads), {caller})

    def test_json_mode_instructions_reach_both_roles_without_caller_reminders(self):
        test = self

        class Router:
            def completion(inner, **kwargs):
                test.assertEqual(kwargs["response_format"], {"type": "json_object"})
                test.assertIn("json", kwargs["messages"][0]["content"].lower())
                test.assertTrue(kwargs["messages"][0]["content"].startswith("Assign workers."))
                return BatchModelTests.response({"action": "ready"})

        client = self.client(Router())
        for role in ("manager", "worker"):
            with self.subTest(role=role):
                self.assertEqual(client.ask(role, "Assign workers.", {}, self.agents[0]), {"action": "ready"})

    def test_batch_admission_is_all_or_none_and_reserves_one_manager_slot(self):
        class Router:
            def completion(self, **_):
                raise AssertionError("batch must be rejected before transport")

        client = self.client(Router(), max_calls=3)
        with self.assertRaises(BudgetExhausted):
            client.ask_many("worker", "Return JSON", [{"i": i} for i in range(3)], self.agents,
                            reserve_tokens=1000)
        self.assertEqual(client.usage()["calls"], 0)

    def test_token_budget_rejects_the_whole_batch_before_transport(self):
        class Router:
            def completion(self, **_):
                raise AssertionError("batch must be rejected before transport")

        client = self.client(Router())
        client.settings = client.settings | {"max_total_tokens": 1024}
        with self.assertRaises(BudgetExhausted):
            client.ask_many("worker", "Return JSON", [{"i": i} for i in range(3)], self.agents)
        self.assertEqual(client.usage()["calls"], 0)
        self.assertEqual(client.usage()["total_tokens"], 0)

    def test_future_call_reserve_rejects_over_budget_batch_and_allows_exact_boundary(self):
        class Router:
            def __init__(inner):
                inner.calls = 0

            def completion(inner, **_):
                inner.calls += 1
                return BatchModelTests.response({"action": "review", "reason": "boundary"})

        router = Router()
        client = self.client(router, max_calls=4)
        args = ("worker", "Return JSON", [{"i": i} for i in range(3)], self.agents)
        with self.assertRaises(BudgetExhausted):
            client.ask_many(*args, reserve_tokens=1000, reserve_calls=2)
        self.assertEqual(router.calls, 0)
        self.assertEqual(client.usage()["calls"], 0)

        client.settings = client.settings | {"max_calls": 5}
        answers = client.ask_many(*args, reserve_tokens=1000, reserve_calls=2)
        self.assertEqual(len(answers), 3)
        self.assertEqual(router.calls, 3)
        audits = sorted((node["data"] for node in self.graph.children(self.run, "called")), key=lambda item: item["call"])
        self.assertEqual([item["reserved_calls"] for item in audits], [2, 0, 0])
        self.assertEqual([item["manager_reserve_tokens"] for item in audits], [1000, 0, 0])

    def test_reserve_calls_validation_and_zero_token_reserve_preserve_old_admission(self):
        class Router:
            def completion(inner, **_):
                return BatchModelTests.response({"action": "review", "reason": "no reserve"})

        client = self.client(Router(), max_calls=3)
        args = ("worker", "Return JSON", [{"i": i} for i in range(3)], self.agents)
        for invalid in (True, -1, 1001):
            with self.subTest(reserve_calls=invalid), self.assertRaises(AgentError):
                client.ask_many(*args, reserve_tokens=1, reserve_calls=invalid)
        self.assertEqual(client.usage()["calls"], 0)
        with self.assertRaises(BudgetExhausted):
            client.ask("worker", "Return JSON", {}, self.agents[0], reserve_tokens=1, reserve_calls=3)
        self.assertEqual(client.usage()["calls"], 0)
        client.ask_many(*args, reserve_tokens=0)
        audits = [node["data"] for node in self.graph.children(self.run, "called")]
        self.assertEqual(len(audits), 3)
        self.assertEqual({item["reserved_calls"] for item in audits}, {0})

    def test_failure_is_sanitized_and_every_response_is_audited(self):
        secret = "private-provider-error-key"
        entered = []
        lock = threading.Lock()

        class Router:
            def completion(inner, **kwargs):
                with lock:
                    entered.append(True)
                if '"bad"' in kwargs["messages"][-1]["content"]:
                    class Unauthorized(Exception):
                        status_code = 401
                    raise Unauthorized(secret)
                return BatchModelTests.response({"action": "review", "reason": "response succeeded"})

        client = self.client(Router())
        with self.assertRaises(AgentError) as caught:
            client.ask_many("worker", "Return JSON", [{"bad": True}, {"ok": 1}, {"ok": 2}], self.agents)
        self.assertNotIn(secret, str(caught.exception))
        self.assertEqual(len(entered), 3)
        calls = self.graph.children(self.run, "called")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sum("error" in node["data"] for node in calls), 1)
        self.assertEqual(client.usage()["calls"], 3)
        failed = next(node["data"] for node in calls if "error" in node["data"])
        self.assertGreaterEqual(client.usage()["total_tokens"], failed["reserved_tokens"] + 300)
        self.assertNotIn(secret, json.dumps([node["data"] for node in calls]))

    def test_truncated_usage_settles_but_oversized_response_keeps_reservation(self):
        class Router:
            def completion(inner, **kwargs):
                context = kwargs["messages"][-1]["content"]
                if '"truncated"' in context:
                    return BatchModelTests.response({}, {"prompt_tokens": 200, "completion_tokens": 133,
                                                          "total_tokens": 333}, finish="length")
                if '"oversized"' in context:
                    return BatchModelTests.response({}, {"prompt_tokens": 200, "completion_tokens": 50,
                                                          "total_tokens": 250}, content="x" * 1048577)
                return BatchModelTests.response({"action": "review", "reason": "valid"})

        client = self.client(Router())
        with self.assertRaisesRegex(AgentError, "incomplete"):
            client.ask_many("worker", "Return JSON", [{"valid": 1}, {"truncated": 1}, {"oversized": 1}], self.agents)
        calls = {node["data"]["agent"]: node["data"] for node in self.graph.children(self.run, "called")}
        self.assertEqual(calls[self.agents[1]]["usage"]["total_tokens"], 333)
        self.assertIn("incomplete", calls[self.agents[1]]["error"])
        self.assertEqual(calls[self.agents[2]]["error"], "Model response exceeds size limit")
        self.assertNotIn("usage", calls[self.agents[2]])
        self.assertEqual(client.usage()["total_tokens"], 150 + 333 + calls[self.agents[2]]["reserved_tokens"])

    def test_cancellation_drains_and_audits_without_disclosing_thread_error(self):
        secret = "private-cancellation-detail"
        barrier = threading.Barrier(3)

        class Router:
            def completion(inner, **kwargs):
                content = kwargs["messages"][-1]["content"]
                barrier.wait(timeout=5)
                if '"cancel"' in content:
                    raise KeyboardInterrupt(secret)
                return BatchModelTests.response({"action": "review", "reason": "completed"})

        client = self.client(Router())
        with self.assertRaises(KeyboardInterrupt):
            client.ask_many("worker", "Return JSON", [{"cancel": 1}, {"ok": 2}, {"ok": 3}], self.agents)
        calls = self.graph.children(self.run, "called")
        self.assertEqual(len(calls), 3)
        self.assertEqual(sum("error" in node["data"] for node in calls), 1)
        self.assertNotIn(secret, json.dumps([node["data"] for node in calls]))
        self.assertEqual(client.usage()["calls"], 3)

    def test_cooperative_context_allowance_is_explicit_and_preserves_default_limit(self):
        class Router:
            def completion(inner, **_):
                return BatchModelTests.response({"action": "review", "reason": "shared evidence fits"})

        client = self.client(Router())
        shared = {"reports": "x" * 17000}
        with self.assertRaisesRegex(BudgetExhausted, "context budget"):
            client.ask("worker", "Return JSON", shared, self.agents[0])
        self.assertEqual(client.usage()["calls"], 0)
        client.settings = {**client.settings, "worker_context_bytes": 32000}
        self.assertEqual(client.ask("worker", "Return JSON", shared, self.agents[0])["action"], "review")


if __name__ == "__main__":
    unittest.main()
