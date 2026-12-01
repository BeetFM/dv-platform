import json
import threading
from contextlib import AbstractContextManager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def with_assessment(decision, context):
    if context.get("trials_used"):
        decision["assessment"] = {"report": context["trial_feedback"]["latest_report"],
                                  "observation": "The measured stage still has unresolved issues.",
                                  "hypothesis": "A different supported local action may improve this result.",
                                  "expected_effect": "Improve timing or legalization and measure the area tradeoff; escalate if it stalls."}
    return decision


class ModelServer(AbstractContextManager):
    """A local scripted service, used only to test the model protocol."""

    def __init__(self, policy):
        self.policy, self.requests, self.errors = policy, [], []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append({"path": self.path, "payload": payload,
                                       "authorization": self.headers.get("Authorization")})
                try:
                    decision = owner.policy(payload)
                    if "choices" in decision or "_http_status" in decision:
                        response = decision
                    else:
                        response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(decision)}}],
                                    "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}}
                    response = {"id": "test-completion", "object": "chat.completion", "created": 0,
                                "model": payload["model"], **response}
                    for index, choice in enumerate(response.get("choices", [])):
                        choice.setdefault("index", index)
                        choice.get("message", {}).setdefault("role", "assistant")
                    status = response.pop("_http_status", 200)
                    body = json.dumps(response).encode()
                    self.send_response(status)
                except Exception as error:
                    owner.errors.append(error)
                    body = b'{"error":"scripted service failed"}'
                    self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class ReplacementPolicy:
    def __init__(self):
        self.replaced = False
        self.contexts = []

    def __call__(self, payload):
        context = json.loads(payload["messages"][-1]["content"])
        self.contexts.append(context)
        if context["task"] == "plan":
            return {"action": "plan", "parameters": {}, "instructions": "Exercise stage review and worker replacement.", "reason": "Protocol test"}
        if context["task"] == "choose_stage":
            return with_assessment({"action": "run", "stage": context["next_stage"], "parameters": {}, "reason": "Execute the next checkpoint"}, context)
        if context["report"]["stage"] == "placement" and not self.replaced:
            self.replaced = True
            return {"action": "replace", "stage": "floorplan", "parameters": {"core_size_um": 60.0},
                    "instructions": "Use the recorded rejection; rerun the larger floorplan and every descendant.",
                    "reason": "Scripted protocol test: reject the first placement to exercise an upstream restart"}
        return {"action": "accept", "reason": "Accept measured evidence for this protocol test"}


class LocalRepairPolicy(ReplacementPolicy):
    def __init__(self):
        super().__init__()
        self.replaced = True
        self.requested = set()
        self.pending = None

    def __call__(self, payload):
        context = json.loads(payload["messages"][-1]["content"])
        if context["task"] == "choose_stage" and self.pending:
            stage, self.pending = self.pending, None
            return {"action": "repair", "stage": stage,
                    "repairs": ["remove_buffers", "electrical", "setup"] if stage == "placement" else ["electrical", "setup", "hold"],
                    "reason": "Exercise local repair from the measured checkpoint"}
        if context["task"] == "review_stage":
            stage = context["report"]["stage"]
            if stage in ("placement", "cts") and stage not in self.requested:
                self.requested.add(stage)
                self.pending = stage
                return {"action": "revise", "stage": stage, "parameters": {},
                        "instructions": "Apply a local repair to this checkpoint, then return its report",
                        "reason": "Scripted protocol test: exercise an on-stage repair before advancing"}
        return super().__call__(payload)


class UpstreamRepairPolicy(ReplacementPolicy):
    def __init__(self):
        super().__init__()
        self.replaced = True
        self.requested = self.pending = False

    def __call__(self, payload):
        context = json.loads(payload["messages"][-1]["content"])
        if context["task"] == "review_stage" and context["report"]["stage"] == "cts" and not self.requested:
            self.requested = self.pending = True
            return {"action": "revise", "stage": "placement", "parameters": {},
                    "instructions": "Use the CTS evidence to perform setup repair on the earlier placement checkpoint.",
                    "reason": "Exercise an upstream checkpoint repair without repeating global placement"}
        if context["task"] == "choose_stage" and self.pending:
            self.pending = False
            return {"action": "repair", "stage": "placement", "repairs": ["setup"],
                    "reason": "Repair the upstream placement checkpoint using the recorded CTS evidence"}
        return super().__call__(payload)
