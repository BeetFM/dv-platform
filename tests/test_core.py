import contextlib
import io
import json
import logging
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from openroad_agent.config import AgentError, Project, STAGES, canonical, final_failures, parameters, read_json, validate_stage
from openroad_agent.graph import Graph
from openroad_agent.models import ModelClient, load_environment
from openroad_agent.native import NativeFlow, load_baseline, validate_metrics
from openroad_agent.orchestrator import Orchestrator
from openroad_agent.process import run_process
from tests.support import LocalRepairPolicy, ModelServer, ReplacementPolicy


ROOT = Path(__file__).resolve().parent.parent


def settings(base_url="http://127.0.0.1:1/v1"):
    return {"manager": "gpt-6.1-sol", "worker": "gpt-6-luna",
            "model_list": [{"model_name": alias, "litellm_params": {"model": f"openai/{alias}", "api_base": base_url,
                            "api_key": f"os.environ/{prefix}_API_KEY"}}
                           for alias, prefix in zip(("gpt-6.1-sol", "gpt-6-luna"), ("AGENT", "SUBAGENT"))],
            "manager_output_tokens": 2400, "worker_output_tokens": 700, "max_calls": 48, "max_total_tokens": 48000}


def mock_native(argv, cwd, log, seconds, env=None):
    folder = Path(log).parent
    Path(log).write_text("Scripted native output for unit tests only\n")
    if env is None:
        (folder / "design.v").write_text("module counter; endmodule\n")
    else:
        stage = env["ORA_STAGE"]
        metrics = {"stage": stage, "cell_area_um2": 140.0, "instances": 130, "clocks": 1, "complete": True}
        if stage != "floorplan":
            metrics.update(setup_slack_ns=1.0, hold_slack_ns=0.05, tns_ns=0.0)
        if stage == "detailed_route":
            metrics.update(route_drc=0, routed=True)
            (folder / "design.spef").write_text("Scripted SPEF\n")
        (folder / "design.odb").write_text(stage)
        (folder / "design.sdc").write_text("Scripted constraints\n")
        (folder / "metrics.json").write_text(json.dumps(metrics))
        layout = "layout_v1\t1000\t10000\t10000\t50000\t50000\t1\n"
        rows = {f"inst_{index}": ["cell", f"inst_{index}".encode().hex(), "4255465f5831", str(20000 + index * 1000),
                                    "20000", "500", "1000", "R0", "1", "1", "0", "R0,MX,MY,R180"] for index in range(1, 9)}
        if env["ORA_OPERATION"] == "relocate":
            request = (folder / "relocation-request.tsv").read_text().splitlines()
            source = Path(env["ORA_CHECKPOINT"]).parent / "layout.tsv"
            if source.exists():
                rows = {bytes.fromhex(fields[1]).decode(): fields for fields in
                        (line.split("\t") for line in source.read_text().splitlines()[1:])}
            moves, diff, maximum = [], [], 0
            for line in request[1:]:
                name, x, y, orient = line.split("\t")
                fields = rows[bytes.fromhex(name).decode()]
                before = [float(fields[3]) / 1000, float(fields[4]) / 1000, fields[7]]
                after = [float(x), float(y), orient]
                row = "\t".join(map(str, [name, *before, *after]))
                moves.append(row)
                if before != after:
                    diff.append(row)
                maximum = max(maximum, abs(after[0] - before[0]), abs(after[1] - before[1]))
                fields[3:5], fields[7] = [str(round(after[0] * 1000)), str(round(after[1] * 1000))], orient
            (folder / "relocation-result.tsv").write_text(f"relocation_result_v1\t{len(diff)}\t0\t{maximum}\n" + "\n".join(moves) + "\n")
            (folder / "relocation-diff.tsv").write_text("\n".join(diff) + "\n")
        (folder / "layout.tsv").write_text(layout + "\n".join("\t".join(row) for row in rows.values()) + "\n")
    return {"returncode": 0, "timed_out": False, "seconds": 0.001}


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="agent-unit-", dir=ROOT / ".dv-platform")
        self.state = Path(self.temp.name)
        self.project = Project(ROOT, "fixtures/counter/project.json")
        self.graph = Graph(self.state / "truth.sqlite3")
        self.project_id = self.graph.register(self.project, [])

    def tearDown(self):
        self.graph.close()
        self.temp.cleanup()

    def baseline(self):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "baseline")
        flow.synthesize()
        for stage in STAGES:
            flow.accept(flow.execute(stage, {}))
        return flow.finish("completed")

    def test_parameter_bounds_and_dependencies(self):
        for changes in ({"density": True}, {"density": float("nan")}, {"padding": 1.5}, {"command": "exit"}, {"repair_setup": 1}):
            with self.subTest(changes=changes), self.assertRaises(AgentError):
                parameters(changes, self.project.defaults)
        with self.assertRaisesRegex(AgentError, "floorplan"):
            validate_stage("placement", {"core_size_um": 60}, self.project.defaults, {"floorplan": {}})
        with self.assertRaisesRegex(AgentError, "predecessor"):
            validate_stage("cts", {}, self.project.defaults, {})
        self.assertEqual(validate_stage("placement", {"density": 0.6}, self.project.defaults, {"floorplan": {}})["density"], 0.6)

    def test_nonfinite_duplicate_and_incomplete_evidence_rejected(self):
        for raw in ('{"a":NaN}', '{"a":1,"a":2}', '{"a":Infinity}', '{"a":1e999}'):
            with self.subTest(raw=raw), self.assertRaises(AgentError):
                read_json(raw)
        with self.assertRaises(AgentError):
            validate_metrics({"stage": "placement", "complete": True}, "placement")
        with self.assertRaises(AgentError):
            validate_metrics({"stage": "placement", "complete": True, "cell_area_um2": 1, "instances": 1,
                              "clocks": 1, "setup_slack_ns": float("inf"), "hold_slack_ns": 0, "tns_ns": 0}, "placement")

    def test_graph_links_all_input_categories_and_stores_snapshots(self):
        nodes = self.graph.walk(self.project_id, 1)
        resources = [node for node in nodes if node["kind"] == "resource"]
        self.assertEqual({node["data"]["category"] for node in resources}, {"pdk", "design_input", "code", "documentation"})
        rtl = next(node for node in resources if node["data"]["path"].endswith("counter.v"))
        self.assertIn("posedge clk", rtl["data"]["text"])
        self.assertEqual(self.project_id, self.graph.register(self.project, []))
        with self.assertRaises(AgentError):
            self.project.path(".env")
        with self.assertRaises(AgentError):
            self.project.path("../outside")

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_baseline_artifact_and_identity_checks(self, _):
        baseline = self.baseline()
        loaded = load_baseline(self.state, baseline["run"], self.graph, self.project_id)
        self.assertEqual(loaded["result_id"], baseline["result_id"])
        with self.assertRaisesRegex(AgentError, "identical"):
            load_baseline(self.state, baseline["run"], self.graph, "project:different")
        Path(loaded["checkpoints"]["placement"]["folder"], "design.odb").write_text("tampered")
        with self.assertRaisesRegex(AgentError, "changed"):
            load_baseline(self.state, baseline["run"], self.graph, self.project_id)

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_native_inputs_are_rechecked_before_execution(self, process):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "baseline")
        flow.inputs["artifacts"][0]["sha256"] = "changed-snapshot"
        with self.assertRaisesRegex(AgentError, "changed"):
            flow.synthesize()
        process.assert_not_called()

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_worker_replacement_rewinds_and_preserves_negative_evidence(self, _):
        baseline = self.baseline()
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        policy = ReplacementPolicy()
        with ModelServer(policy) as server:
            orchestrator = Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"})
            result = orchestrator.run()
        self.assertFalse(server.errors)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([item["stage"] for item in flow.reports], ["floorplan", "placement", *STAGES])
        old_worker, new_worker = flow.reports[0]["worker"], flow.reports[2]["worker"]
        self.assertNotEqual(old_worker, new_worker)
        self.assertTrue(self.graph.children(old_worker, "revoked"))
        self.assertTrue(self.graph.children(flow.run_node, "invalidated"))
        failure_order = self.graph.db.execute("SELECT rowid FROM edges WHERE source=? AND relation='observed_failure'", (self.project_id,)).fetchone()[0]
        killed_order = self.graph.db.execute("SELECT rowid FROM edges WHERE source=? AND relation='revoked'", (old_worker,)).fetchone()[0]
        spawned_order = self.graph.db.execute("SELECT rowid FROM edges WHERE target=? AND relation='spawned'", (new_worker,)).fetchone()[0]
        self.assertLess(failure_order, killed_order)
        self.assertLess(killed_order, spawned_order)
        failures = self.graph.failures(self.project_id)
        self.assertEqual(failures[-1]["data"]["parameters"]["core_size_um"], 50)
        self.assertEqual(failures[-1]["data"]["new_parameters"]["core_size_um"], 60)
        fresh = next(context for context in policy.contexts if context["task"] == "choose_stage" and context["failure_evidence"])
        self.assertEqual(fresh["recent_results"], [])
        self.assertEqual(fresh["next_stage"], "floorplan")
        self.assertEqual(fresh["accepted_stages"], [])
        self.assertEqual(len(self.graph.children(flow.run_node, "manager")), 1)
        for context in policy.contexts:
            if context["task"] == "review_stage":
                self.assertNotIn(context["report"]["stage"], context["accepted_stages"])
        self.assertLess(result["model_usage"]["by_role"]["worker"], result["model_usage"]["by_role"]["manager"])
        self.assertTrue(all(request["path"] == "/v1/chat/completions" for request in server.requests))

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_models_can_inspect_graph_snapshots(self, _):
        baseline = self.baseline()
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        policy = ReplacementPolicy()
        policy.replaced = True
        inspected = False

        def inspect_policy(payload):
            nonlocal inspected
            context = read_json(payload["messages"][-1]["content"])
            if context["task"] == "plan" and not inspected:
                inspected = True
                node = next(node for node in context["source_graph"] if node["data"].get("path") == "docs/requirements.md")
                return {"action": "inspect", "nodes": [node["id"]], "offset": 0, "reason": "Read the requirements before planning"}
            if context["task"] == "plan":
                self.assertIn("One reasoning manager", context["inspected"][0]["data"]["text"])
                self.assertNotIn("source_graph", context)
            return policy(payload)

        with ModelServer(inspect_policy) as server:
            result = Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}).run()
        self.assertEqual(result["status"], "completed")
        self.assertTrue(inspected)
        self.assertFalse(server.errors)

    def test_inspection_preserves_prior_slices_and_exposes_the_read_limit(self):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "test")
        baseline = {"result_id": self.graph.put("test_baseline", {})}
        source = next(node for node in self.graph.children(self.project_id, "uses") if node["data"]["path"] == "openroad_agent/native.py")
        requirements = self.graph.node(self.project_id)["data"]["requirements"]
        contexts = []

        class Client:
            def ask(inner, role, system, context, agent_id):
                contexts.append(context)
                remaining = context["inspection_reads_remaining"]
                if remaining:
                    return {"action": "inspect", "nodes": [requirements if remaining == 1 else source["id"]],
                            "offset": 5000 if remaining == 2 else 0, "reason": "Read one more source slice"}
                return {"action": "plan", "parameters": {}, "instructions": "Use the accumulated evidence", "reason": "Read budget is exhausted"}

        controller = Orchestrator(flow, baseline, settings(), client=Client())
        decision = controller.ask("manager", {"task": "plan", "source_graph": controller.source_context()}, controller.manager_id)
        self.assertEqual(decision["action"], "plan")
        self.assertEqual([context["inspection_reads_remaining"] for context in contexts], [3, 2, 1, 0])
        self.assertEqual(len(contexts[-1]["inspected"]), 3)
        slices = {node["data"].get("text_offset"): node["data"].get("text") for node in contexts[-1]["inspected"] if node["id"] == source["id"]}
        self.assertEqual(slices[0], source["data"]["text"][:5000])
        self.assertEqual(slices[5000], source["data"]["text"][5000:10000])
        self.assertTrue(any(node["id"] == source["id"] for node in contexts[-1]["source_index"]))
        self.assertNotIn("source_graph", contexts[-1])

    def test_inspection_cannot_exceed_three_reads(self):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "test")
        baseline = {"result_id": self.graph.put("test_baseline", {})}
        calls = []

        class Client:
            def ask(inner, role, system, context, agent_id):
                calls.append(context)
                return {"action": "inspect", "nodes": [self.project_id], "reason": "Keep reading"}

        controller = Orchestrator(flow, baseline, settings(), client=Client())
        with self.assertRaisesRegex(AgentError, "inspection round budget"):
            controller.ask("manager", {"task": "plan"}, controller.manager_id)
        self.assertEqual(len(calls), 4)

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_local_revision_retries_with_the_same_worker(self, _):
        baseline = self.baseline()
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        policy = ReplacementPolicy()
        policy.replaced = True
        revised = False

        def revise_policy(payload):
            nonlocal revised
            context = read_json(payload["messages"][-1]["content"])
            if context["task"] == "review_stage" and context["report"]["stage"] == "placement" and not revised:
                revised = True
                return {"action": "revise", "stage": "placement", "parameters": {"density": 0.5},
                        "instructions": "Retry placement at the new density before CTS", "reason": "Exercise a local stage revision"}
            return policy(payload)

        with ModelServer(revise_policy) as server:
            result = Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}).run()
        self.assertEqual([report["stage"] for report in flow.reports], ["floorplan", "placement", "placement", *STAGES[2:]])
        self.assertEqual(len(self.graph.children(flow.run_node, "worker")), 1)
        self.assertTrue(self.graph.children(flow.reports[0]["worker"], "instructed"))
        self.assertEqual(result["parameters"]["density"], 0.5)

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_incremental_repairs_preserve_checkpoint_lineage_and_stage_reviews(self, _):
        baseline = self.baseline()
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        with ModelServer(LocalRepairPolicy()) as server:
            result = Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}).run()
        self.assertFalse(server.errors)
        self.assertFalse(result["target_failures"])
        self.assertEqual([(report["stage"], report["operation"]) for report in flow.reports], [
            ("floorplan", "run"), ("placement", "run"), ("placement", "repair"),
            ("cts", "run"), ("cts", "repair"), ("global_route", "run"), ("detailed_route", "run"),
        ])
        for index in (2, 4):
            self.assertEqual(flow.reports[index]["predecessor"], flow.reports[index - 1]["node_id"])
        self.assertEqual(len(self.graph.children(flow.run_node, "worker")), 1)
        reviews = [request for request in server.requests if read_json(request["payload"]["messages"][-1]["content"])["task"] == "review_stage"]
        self.assertEqual(len(reviews), len(flow.reports))
        self.assertTrue(all(node["data"]["operation"] == "run" for node in self.graph.failures(self.project_id)))

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_repair_rejects_invalid_or_changed_sources_before_running(self, process):
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "baseline")
        flow.synthesize()
        for stage in STAGES[:2]:
            flow.accept(flow.execute(stage, {}))
        process.reset_mock()
        for stage, repairs in (("placement", []), ("placement", ["hold"]), ("cts", ["remove_buffers"]),
                               ("placement", ["setup", "setup"]), ([], ["setup"]), ("floorplan", ["setup"])):
            with self.subTest(stage=stage, repairs=repairs), self.assertRaises(AgentError):
                flow.execute(stage, {}, operation="repair", repairs=repairs)
        with self.assertRaisesRegex(AgentError, "cannot change"):
            flow.execute("placement", {"density": 0.5}, operation="repair", repairs=["setup"])
        flow.current["density"] = 0.5
        self.assertIsNone(flow.repair_candidate("placement"))
        flow.current["density"] = self.project.defaults["density"]
        source = flow.checkpoints["placement"]
        Path(source["folder"], "design.odb").write_text("changed")
        with self.assertRaisesRegex(AgentError, "changed"):
            flow.execute("placement", {}, operation="repair", repairs=["setup"])
        process.assert_not_called()
        self.assertEqual(flow.checkpoints["placement"], source)

    @patch("openroad_agent.native.run_process", side_effect=mock_native)
    def test_manager_cannot_override_final_timing_gate(self, _):
        baseline = self.baseline()
        flow = NativeFlow(self.project, self.graph, self.project_id, self.state, "optimize")
        policy = ReplacementPolicy()
        policy.replaced = True
        actual_execute = flow.execute

        def failing_final(*args, **kwargs):
            report = actual_execute(*args, **kwargs)
            if report["stage"] == "detailed_route":
                report["metrics"]["setup_slack_ns"] = -1.0
            return report

        with ModelServer(policy) as server, patch.object(flow, "execute", side_effect=failing_final):
            with self.assertRaisesRegex(AgentError, "final gates"):
                Orchestrator(flow, baseline, settings(server.url), {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}).run()
        self.assertNotIn("detailed_route", flow.checkpoints)

    def test_model_transport_budgets_and_error_redaction(self):
        agent = self.graph.put("agent", {"role": "manager"})
        run = self.graph.put("run", {"test": "transport"})
        with ModelServer(lambda _: {"action": "accept", "reason": "test"}) as server:
            client = ModelClient(settings(server.url), {"AGENT_API_KEY": "never-print-this-key", "SUBAGENT_API_KEY": "never-print-this-key"}, self.graph, run)
            self.assertEqual(client.ask("manager", "Return JSON", {}, agent)["action"], "accept")
            request = server.requests[0]["payload"]
            self.assertEqual(request["response_format"], {"type": "json_object"})
            self.assertEqual(request["max_completion_tokens"], 2400)
            self.assertEqual(client.usage()["total_tokens"], 150)
            client.settings = client.settings | {"max_calls": 1}
            with self.assertRaisesRegex(AgentError, "budget"):
                client.ask("manager", "Return JSON", {}, agent)
            self.assertEqual(len(server.requests), 1)
        with ModelServer(lambda _: {"choices": [{"finish_reason": "length", "message": {"content": "{}"}}]}) as server:
            client = ModelClient(settings(server.url), {"AGENT_API_KEY": "never-print-this-key", "SUBAGENT_API_KEY": "never-print-this-key"}, self.graph, run)
            with self.assertRaises(AgentError) as caught:
                client.ask("manager", "Return JSON", {}, agent)
            self.assertNotIn("never-print", str(caught.exception))
            self.assertEqual(len(server.requests), 1)
        self.assertNotIn("never-print", canonical(self.graph.walk(run, 2)))

    def test_default_models_and_reasoning_effort_go_through_litellm(self):
        agent = self.graph.put("agent", {"test": "selected-models"})
        run = self.graph.put("run", {"test": "selected-models"})
        with ModelServer(lambda _: {"action": "accept", "reason": "test"}) as server:
            environment = {"AGENT_API_BASE": server.url, "SUBAGENT_API_BASE": server.url,
                           "AGENT_API_KEY": "manager-test-secret", "SUBAGENT_API_KEY": "worker-test-secret"}
            client = ModelClient(self.project.data["models"], environment, self.graph, run)
            for role in ("manager", "worker"):
                client.ask(role, "Return JSON", {}, agent)
        manager, worker = [request["payload"] for request in server.requests]
        self.assertEqual((manager["model"], worker["model"]), ("gpt-6.1-sol", "gpt-6-luna"))
        self.assertEqual((manager["reasoning_effort"], worker["reasoning_effort"]), ("high", "medium"))
        self.assertEqual((manager["max_completion_tokens"], worker["max_completion_tokens"]), (2400, 1600))
        self.assertEqual([request["authorization"] for request in server.requests],
                         ["Bearer manager-test-secret", "Bearer worker-test-secret"])
        profile = self.graph.children(run, "models")[0]["data"]
        self.assertEqual(profile["router"], "litellm")
        self.assertEqual(profile["router_version"], "1.111.0")

    def test_developers_can_map_each_role_to_their_own_agent_endpoint(self):
        agent = self.graph.put("agent", {"test": "developer-routes"})
        run = self.graph.put("run", {"test": "developer-routes"})
        with ModelServer(lambda _: {"action": "accept", "reason": "manager"}) as manager, ModelServer(lambda _: {"action": "run", "reason": "worker"}) as worker:
            config = settings()
            for role, prefix, route in zip(("manager", "worker"), ("AGENT", "SUBAGENT"), config["model_list"]):
                route["litellm_params"] = {"model": f"openai/{role}-agent", "api_base": f"os.environ/{prefix}_API_BASE",
                                          "api_key": f"os.environ/{prefix}_API_KEY"}
            environment = {"AGENT_API_BASE": manager.url, "SUBAGENT_API_BASE": worker.url,
                           "AGENT_API_KEY": "manager-test-secret", "SUBAGENT_API_KEY": "worker-test-secret"}
            client = ModelClient(config, environment, self.graph, run)
            for role in ("manager", "worker"):
                client.ask(role, "Return JSON", {}, agent)
        self.assertEqual(manager.requests[0]["payload"]["model"], "manager-agent")
        self.assertEqual(worker.requests[0]["payload"]["model"], "worker-agent")
        self.assertEqual(manager.requests[0]["authorization"], "Bearer manager-test-secret")
        self.assertEqual(worker.requests[0]["authorization"], "Bearer worker-test-secret")
        self.assertNotIn("test-secret", canonical(self.graph.walk(run, 2)))

    def test_default_routes_require_each_role_endpoint_and_key(self):
        run = self.graph.put("run", {"test": "required-role-environment"})
        for path in sorted((ROOT / "fixtures").glob("*/*.json")):
            config = read_json(path.read_text())
            if "models" not in config:
                continue
            environment = {"AGENT_API_BASE": "https://manager.example/v1", "AGENT_API_KEY": "manager-test-secret",
                           "SUBAGENT_API_BASE": "https://worker.example/v1", "SUBAGENT_API_KEY": "worker-test-secret"}
            for name in environment:
                missing = {key: value for key, value in environment.items() if key != name}
                missing["API_KEY"] = "legacy-test-secret"
                with self.subTest(project=path.name, variable=name), self.assertRaisesRegex(AgentError, name):
                    ModelClient(config["models"], missing, self.graph, run)

    def test_routing_rejects_missing_credentials_and_generation_overrides(self):
        agent = self.graph.put("agent", {"test": "route-validation"})
        for field, value in (("num_retries", 2), ("max_tokens", 100000), ("drop_params", True), ("api_key", "inline-test-secret")):
            config = settings()
            config["model_list"][0]["litellm_params"][field] = value
            with self.subTest(field=field), self.assertRaises(AgentError) as caught:
                ModelClient(config, {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}, self.graph, agent)
            self.assertNotIn("inline-test-secret", str(caught.exception))
        with self.assertRaisesRegex(AgentError, "API_KEY"):
            ModelClient(settings(), {}, self.graph, agent)
        config = settings()
        config["model_list"].pop()
        with self.assertRaisesRegex(AgentError, "both"):
            ModelClient(config, {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}, self.graph, agent)

    def test_agent_endpoint_without_usage_keeps_the_conservative_reservation(self):
        agent = self.graph.put("agent", {"test": "agent-without-usage"})
        run = self.graph.put("run", {"test": "agent-without-usage"})
        response = {"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"action": "accept", "reason": "custom agent"})}}], "usage": None}
        with ModelServer(lambda _: response) as server:
            client = ModelClient(settings(server.url), {"AGENT_API_KEY": "unit-test-key", "SUBAGENT_API_KEY": "unit-test-key"}, self.graph, run)
            self.assertEqual(client.ask("manager", "Return JSON", {}, agent)["action"], "accept")
        call = self.graph.children(run, "called")[0]["data"]
        self.assertEqual(call["usage"], {"estimated_upper_bound": call["reserved_tokens"]})
        self.assertEqual(client.usage()["total_tokens"], call["reserved_tokens"])

    def test_router_error_has_one_attempt_and_does_not_disclose_provider_body(self):
        agent = self.graph.put("agent", {"test": "router-failure"})
        run = self.graph.put("run", {"test": "router-failure"})
        key = "fake-sensitive-router-test-key"
        captured = io.StringIO()
        handler = logging.StreamHandler(captured)
        loggers = [logging.getLogger(name) for name in ("LiteLLM", "LiteLLM Router", "openai", "httpx")]
        with ModelServer(lambda _: {"_http_status": 401, "error": {"message": key, "type": "authentication_error"}}) as server:
            config = settings(server.url)
            config["model_list"].append({"model_name": config["manager"], "litellm_params": {
                "model": "openai/alternative-manager", "api_base": server.url, "api_key": "os.environ/AGENT_API_KEY"}})
            client = ModelClient(config, {"AGENT_API_KEY": key, "SUBAGENT_API_KEY": key}, self.graph, run)
            for logger in loggers:
                logger.addHandler(handler)
            try:
                with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured), self.assertRaises(AgentError) as caught:
                    client.ask("manager", "Return JSON", {}, agent)
            finally:
                for logger in loggers:
                    logger.removeHandler(handler)
        self.assertEqual(len(server.requests), 1)
        self.assertNotIn(key, str(caught.exception))
        self.assertNotIn(key, captured.getvalue())
        self.assertNotIn(key, canonical(self.graph.walk(run, 2)))

    def test_final_physical_gates(self):
        metrics = {"setup_slack_ns": -0.1, "hold_slack_ns": -0.1, "cell_area_um2": 1001, "route_drc": 1, "routed": False}
        self.assertEqual(len(final_failures(metrics, self.project.data["targets"])), 5)

    def test_environment_file_is_literal_isolated_and_exported_values_take_priority(self):
        path = self.state / "private.env"
        path.write_text("AGENT_API_BASE=https://manager.example/v1\nAGENT_API_KEY='literal$(not-a-command)'\n"
                        "SUBAGENT_API_BASE=https://worker.example/v1\nSUBAGENT_API_KEY=worker-test-secret\n")
        with patch.dict(os.environ, {}, clear=True):
            values = load_environment(path)
            self.assertEqual(values["AGENT_API_KEY"], "literal$(not-a-command)")
            self.assertEqual(values["SUBAGENT_API_KEY"], "worker-test-secret")
            self.assertEqual(values["AGENT_API_BASE"], "https://manager.example/v1")
            self.assertEqual(values["SUBAGENT_API_BASE"], "https://worker.example/v1")
            self.assertFalse(values.keys() & os.environ.keys())
        with patch.dict(os.environ, {"AGENT_API_KEY": "existing"}, clear=True):
            values = load_environment(path)
            self.assertEqual(values["AGENT_API_KEY"], "existing")
            self.assertEqual(values["SUBAGENT_API_KEY"], "worker-test-secret")

    def test_native_processes_strip_role_credentials_from_inherited_and_explicit_environment(self):
        credentials = {"API_KEY": "legacy-test-secret", "AGENT_API_KEY": "manager-test-secret",
                       "SUBAGENT_API_KEY": "worker-test-secret"}
        script = ("import json,os; print(json.dumps({name: os.environ.get(name) for name in "
                  "('API_KEY', 'AGENT_API_KEY', 'SUBAGENT_API_KEY', 'ORA_STAGE', 'NATIVE_TEST_MARKER')}))")
        with patch.dict(os.environ, credentials | {"NATIVE_TEST_MARKER": "kept"}):
            for explicit in (False, True):
                environment = dict(os.environ, ORA_STAGE="placement") if explicit else None
                log = self.state / f"environment-{explicit}.log"
                with self.subTest(explicit=explicit):
                    result = run_process(["rtk", "proxy", sys.executable, "-c", script], ROOT, log, 10, environment)
                    self.assertEqual(result["returncode"], 0)
                    values = read_json(log.read_text())
                    self.assertTrue(all(values[name] is None for name in credentials))
                    self.assertEqual(values["NATIVE_TEST_MARKER"], "kept")
                    self.assertEqual(values["ORA_STAGE"], "placement" if explicit else os.environ.get("ORA_STAGE"))
                    self.assertTrue(all(os.environ[name] == value for name, value in credentials.items()))
                    if explicit:
                        self.assertTrue(all(environment[name] == value for name, value in credentials.items()))

    def test_timeout_kills_descendant_processes(self):
        pid_file = self.state / "child.pid"
        script = "import subprocess,sys,time; from pathlib import Path; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); Path(sys.argv[1]).write_text(str(p.pid)); time.sleep(60)"
        result = run_process(["rtk", "proxy", sys.executable, "-c", script, str(pid_file)], ROOT, self.state / "timeout.log", 0.3)
        self.assertTrue(result["timed_out"])
        pid = pid_file.read_text()
        for _ in range(20):
            status = Path(f"/proc/{pid}/stat")
            try:
                child_state = status.read_text().split()[2]
            except (FileNotFoundError, ProcessLookupError):
                break
            if child_state == "Z":
                break
            time.sleep(0.01)
        else:
            self.fail("Descendant still running after timeout")
