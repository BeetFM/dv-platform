import importlib.metadata
import logging
import os
import re
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from .config import AgentError, BudgetExhausted, canonical, digest, number, read_json


def load_environment(env_file=None):
    values = dict(os.environ)
    if env_file:
        for index, line in enumerate(env_file.read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, separator, value = line.removeprefix("export ").partition("=")
            name, value = name.strip(), value.strip()
            if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
                raise AgentError(f"Invalid literal environment assignment on line {index}")
            if value[:1] in ("\"", "'"):
                if len(value) < 2 or value[-1] != value[0]:
                    raise AgentError(f"Unclosed environment quote on line {index}")
                value = value[1:-1]
            values.setdefault(name, value)
    return values


def resolve_environment(value, environment):
    if isinstance(value, str) and value.startswith("os.environ/"):
        name = value.removeprefix("os.environ/")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise AgentError("Invalid os.environ/NAME reference in model_list")
        if not environment.get(name):
            raise AgentError(f"Set environment variable {name} required by model_list")
        return environment[name]
    if isinstance(value, dict):
        return {key: resolve_environment(item, environment) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_environment(item, environment) for item in value]
    return value


class ModelClient:
    def __init__(self, settings, environment, graph, run_node):
        required = {"model_list", "manager", "worker", "manager_output_tokens", "worker_output_tokens", "max_calls", "max_total_tokens"}
        optional = {"manager_reasoning_effort", "worker_reasoning_effort", "worker_context_bytes"}
        if not isinstance(settings, dict) or not required <= settings.keys() or settings.keys() - required - optional:
            raise AgentError("Incomplete or unknown model settings")
        for role in ("manager", "worker"):
            if not isinstance(settings[role], str) or not settings[role].strip():
                raise AgentError("Choose the manager and worker models before optimization")
            number(settings[f"{role}_output_tokens"], 128, 32000, f"{role} output budget", integer=True)
            effort = settings.get(f"{role}_reasoning_effort")
            if effort is not None and effort not in ("none", "minimal", "low", "medium", "high", "xhigh", "max"):
                raise AgentError("Invalid reasoning effort")
        if settings["manager"] == settings["worker"] or settings["worker_output_tokens"] >= settings["manager_output_tokens"]:
            raise AgentError("Use distinct models and a smaller worker output budget")
        number(settings["max_calls"], 1, 1000, "model call budget", integer=True)
        number(settings["max_total_tokens"], 1024, 10000000, "total token budget", integer=True)
        number(settings.get("worker_context_bytes", 16000), 4000, 40000, "worker context byte limit", integer=True)
        routes = settings["model_list"]
        if not isinstance(routes, list) or not routes:
            raise AgentError("Provide a LiteLLM model_list with manager and worker routes")
        controlled = {"messages", "stream", "max_tokens", "max_completion_tokens", "max_output_tokens", "response_format",
                      "reasoning_effort", "num_retries", "max_retries", "fallbacks", "timeout", "drop_params", "mock_response"}
        for route in routes:
            if not isinstance(route, dict) or not isinstance(route.get("model_name"), str) or not isinstance(route.get("litellm_params"), dict):
                raise AgentError("Invalid LiteLLM deployment; expected model_name and litellm_params")
            params = route["litellm_params"]
            if not isinstance(params.get("model"), str) or not params["model"]:
                raise AgentError("Each LiteLLM deployment needs a provider model ID")
            if params.keys() & controlled:
                raise AgentError("Use role settings for generation limits; routing cannot override host budgets, retries or response format")
            for name, value in params.items():
                if isinstance(value, str) and name.lower().endswith(("key", "token", "password", "secret")) and not value.startswith("os.environ/"):
                    raise AgentError("Model credentials must use os.environ/NAME references")
        names = {route["model_name"] for route in routes}
        if not {settings["manager"], settings["worker"]} <= names:
            raise AgentError("model_list must map both the manager and worker aliases")
        resolved = resolve_environment(routes, environment if environment is not None else os.environ)
        for route in resolved:
            base = route["litellm_params"].get("api_base")
            if base is not None:
                if not isinstance(base, str):
                    raise AgentError("LiteLLM api_base must be a URL")
                try:
                    url = urllib.parse.urlsplit(base)
                    url.port
                except ValueError:
                    raise AgentError("Invalid LiteLLM api_base URL") from None
                local_http = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
                if not url.hostname or (url.scheme != "https" and not local_http) or url.username or url.password or url.query or url.fragment:
                    raise AgentError("LiteLLM api_base must be HTTPS (or local HTTP) without URL credentials")
        try:
            # The bundled price map keeps native/offline testing independent of network lookup.
            os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
            import litellm
        except ImportError:
            raise AgentError("Install AI routing with: python -m pip install -r requirements-ai.txt") from None
        litellm.suppress_debug_info = True
        litellm.telemetry = False
        litellm.set_verbose = False
        # SDK error logs include provider bodies; only the sanitized audit below is retained.
        for name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy"):
            logging.getLogger(name).disabled = True
        try:
            self.router = litellm.Router(model_list=resolved, num_retries=0, max_fallbacks=0, timeout=60,
                                         fallbacks=[], context_window_fallbacks=[], content_policy_fallbacks=[],
                                         fallback_on_unsupported_params=False, set_verbose=False)
        except Exception:
            raise AgentError("LiteLLM could not initialize the configured routes; check provider IDs and deployment settings") from None
        self.settings, self.graph, self.run_node = settings, graph, run_node
        self.calls = self.tokens = 0
        self.role_tokens = {"manager": 0, "worker": 0}
        self._budget_lock = threading.Lock()
        profile = graph.put("model_profile", {**{key: value for key, value in settings.items() if key != "model_list"},
                            "router": "litellm", "router_version": importlib.metadata.version("litellm"),
                            "model_list_sha256": digest(routes),
                            "routes": [{"model_name": route["model_name"], "model": route["litellm_params"]["model"]} for route in resolved]})
        graph.link(run_node, "models", profile)

    def usage(self):
        with self._budget_lock:
            return {"calls": self.calls, "total_tokens": self.tokens, "by_role": dict(self.role_tokens)}

    def ask(self, role, system, context, agent_id, reserve_tokens=0, reserve_calls=1):
        return self.ask_many(role, system, [context], [agent_id], reserve_tokens, reserve_calls)[0]

    def _prepare(self, role, system, context, agent_id, reserve_tokens):
        messages = [{"role": "system", "content": system + "\nReturn one JSON object."},
                    {"role": "user", "content": canonical(context)}]
        content_bytes = len(canonical(messages).encode())
        context_limit = 48000 if role == "manager" else self.settings.get("worker_context_bytes", 16000)
        if content_bytes > context_limit:
            raise BudgetExhausted(f"{role} context budget exceeded; checkpoints retained")
        output_budget = self.settings[f"{role}_output_tokens"]
        number(reserve_tokens, 0, 10000000, "manager token reserve", integer=True)
        # Reserve a conservative byte-token upper bound before sending a paid request.
        reservation = content_bytes + output_budget
        payload = {"model": self.settings[role], "messages": messages, "stream": False,
                   "max_completion_tokens": output_budget, "response_format": {"type": "json_object"}}
        effort = self.settings.get(f"{role}_reasoning_effort")
        if effort is not None:
            payload["reasoning_effort"] = effort
        return payload, reservation

    def _transport(self, payload):
        try:
            return self.router.completion(**payload, num_retries=0, max_retries=0, max_fallbacks=0,
                                          fallbacks=[], context_window_fallbacks=[], content_policy_fallbacks=[],
                                          timeout=60, drop_params=False), None
        except Exception as error:
            status = getattr(error, "status_code", None)
            detail = f" (HTTP {status})" if type(status) is int and 100 <= status <= 599 else ""
            return None, AgentError(f"Model router request failed{detail}; no automatic retry")

    def _decode(self, response, reservation, audit):
        try:
            raw = canonical(response.model_dump(mode="json"))
            if len(raw.encode()) > 1048576:
                raise AgentError("Model response exceeds size limit")
            result = read_json(raw)
            usage = result.get("usage")
            used = usage.get("total_tokens") if isinstance(usage, dict) else None
            if used is not None:
                number(used, 0, 10000000, "provider token usage", integer=True)
            if used:
                audit["usage"] = {name: number(usage[name], 0, 10000000, f"provider {name}", integer=True)
                                  for name in ("prompt_tokens", "completion_tokens", "total_tokens") if usage.get(name) is not None}
            else:
                audit["usage"] = {"estimated_upper_bound": reservation}
            choices = result.get("choices")
            if not isinstance(choices, list) or len(choices) != 1 or choices[0].get("finish_reason") != "stop":
                raise AgentError("Model response is incomplete, refused, or truncated")
            decision = read_json(choices[0].get("message", {}).get("content"))
            if not isinstance(decision, dict):
                raise AgentError("Model decision must be a JSON object")
            audit["decision"] = decision
            return decision
        except AgentError as error:
            audit["error"] = str(error)
            raise
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            audit["error"] = "Invalid model response"
            raise AgentError("Model returned an invalid decision or usage record") from None
    def _audit(self, audit, agent_id):
        node = self.graph.put("model_call", audit)
        self.graph.link(self.run_node, "called", node)
        self.graph.link(agent_id, "called", node)

    def ask_many(self, role, system, contexts, agent_ids, reserve_tokens=0, reserve_calls=1):
        if (not isinstance(contexts, (list, tuple)) or not 1 <= len(contexts) <= 3 or
                not isinstance(agent_ids, (list, tuple)) or len(contexts) != len(agent_ids)):
            raise AgentError("Model batch requires one to three matching contexts and agent IDs")
        number(reserve_calls, 0, 1000, "model call reserve", integer=True)
        prepared = [self._prepare(role, system, context, agent_id, reserve_tokens)
                    for context, agent_id in zip(contexts, agent_ids)]
        batch_reserve = reserve_tokens
        reserved_calls = reserve_calls if batch_reserve else 0
        with self._budget_lock:
            if (self.calls + len(prepared) + reserved_calls > self.settings["max_calls"] or
                    self.tokens + sum(item[1] for item in prepared) + batch_reserve > self.settings["max_total_tokens"]):
                raise BudgetExhausted("Model call/token budget reached; preserving manager escalation headroom" if batch_reserve
                                      else "Model call/token budget exhausted before request")
            first_call = self.calls + 1
            self.calls += len(prepared)
            reserved = sum(item[1] for item in prepared)
            self.tokens += reserved
            self.role_tokens[role] += reserved
        audits = [{"role": role, "agent": agent_id, "model": self.settings[role], "request_sha256": digest(payload),
                   "call": first_call + index, "reserved_tokens": reservation,
                   "manager_reserve_tokens": batch_reserve if index == 0 else 0,
                   "reserved_calls": reserved_calls if index == 0 else 0}
                  for index, ((payload, reservation), agent_id) in enumerate(zip(prepared, agent_ids))]
        results, errors = [None] * len(prepared), []
        # Only the network call runs off-thread; SQLite and shared accounting stay on this thread.
        cancellation = None
        with ThreadPoolExecutor(max_workers=len(prepared)) as pool:
            futures = []
            for payload, _ in prepared:
                try:
                    futures.append(pool.submit(self._transport, payload))
                except BaseException as error:
                    cancellation = error
                    break
            outcomes = []
            for future in futures:
                try:
                    outcomes.append(future.result())
                except BaseException as error:
                    cancellation = cancellation or error
                    outcomes.append((None, AgentError("Model batch interrupted; paid request reservation retained")))
            outcomes.extend([(None, AgentError("Model batch interrupted; request reservation retained"))] *
                            (len(prepared) - len(outcomes)))
        # Decode once, reconcile each valid usage record, and retain reservations when usage is unknown.
        # SQLite writes stay on this coordinator thread after every transport has drained.
        for index, (response, error) in enumerate(outcomes):
            audit = audits[index]
            if error:
                audit["error"] = str(error)
                errors.append(error)
                continue
            try:
                try:
                    results[index] = self._decode(response, prepared[index][1], audit)
                except AgentError as error:
                    audit["error"] = str(error)
                    errors.append(error)
            finally:
                used = audit.get("usage", {}).get("total_tokens")
                if used is not None:
                    delta = used - prepared[index][1]
                    with self._budget_lock:
                        self.tokens += delta
                        self.role_tokens[role] += delta
        with self._budget_lock:
            over_budget = self.tokens > self.settings["max_total_tokens"]
        if over_budget:
            error = AgentError("Provider reported usage above the total token budget")
            audits[-1].setdefault("error", str(error))
            errors.append(error)
        for audit, agent_id in zip(audits, agent_ids):
            self._audit(audit, agent_id)
        if cancellation is not None:
            raise cancellation
        if errors:
            raise errors[0]
        return results
