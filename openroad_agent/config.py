import hashlib
import json
import math
import re
from pathlib import Path


STAGES = ("floorplan", "placement", "cts", "global_route", "detailed_route")
REPAIRS = {
    "placement": ("remove_buffers", "electrical", "setup"),
    "cts": ("electrical", "setup", "hold"),
}
PARAMETERS = {
    "core_size_um": (40, 400, "floorplan"),
    "density": (0.30, 0.80, "placement"),
    "padding": (0, 4, "placement"),
    "timing_driven": (None, None, "placement"),
    "repair_design": (None, None, "placement"),
    "repair_setup": (None, None, "placement"),
    "repair_hold": (None, None, "cts"),
}


class AgentError(ValueError):
    pass


class BudgetExhausted(AgentError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def read_json(text):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise AgentError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def bad_number(value):
        raise AgentError(f"Non-finite JSON number: {value}")

    def finite_float(value):
        result = float(value)
        if not math.isfinite(result):
            raise AgentError("Non-finite JSON number")
        return result

    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=bad_number, parse_float=finite_float)
    except (TypeError, ValueError) as error:
        raise AgentError("Expected valid JSON") from error


def number(value, low, high, label, integer=False):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise AgentError(f"{label} must be between {low} and {high}")
    if integer and type(value) is not int:
        raise AgentError(f"{label} must be an integer")
    return value


def parameters(changes, current):
    if not isinstance(changes, dict) or not isinstance(current, dict) or changes.keys() - PARAMETERS.keys():
        raise AgentError("Unknown native parameter")
    result = current | changes
    if result.keys() != PARAMETERS.keys():
        raise AgentError("Incomplete native parameters")
    for key, value in result.items():
        low, high, _ = PARAMETERS[key]
        if low is None:
            if type(value) is not bool:
                raise AgentError(f"{key} must be a boolean")
        else:
            number(value, low, high, key, integer=key == "padding")
    return result


def validate_stage(stage, changes, current, checkpoints):
    if stage not in STAGES:
        raise AgentError("Unknown stage")
    updated = parameters(changes, current)
    index = STAGES.index(stage)
    for key, value in updated.items():
        if value != current[key] and STAGES.index(PARAMETERS[key][2]) < index:
            raise AgentError(f"Changing {key} requires rerunning {PARAMETERS[key][2]}")
    if index and STAGES[index - 1] not in checkpoints:
        raise AgentError(f"Missing accepted predecessor for {stage}")
    return updated


def validate_repairs(stage, repairs):
    allowed = REPAIRS.get(stage, ()) if type(stage) is str else ()
    if not isinstance(repairs, list) or not repairs or any(type(item) is not str or item not in allowed for item in repairs):
        raise AgentError("Unsupported local repair for this stage")
    if len(repairs) != len(set(repairs)):
        raise AgentError("Local repairs must not be repeated")
    return [item for item in allowed if item in repairs]


class Project:
    def __init__(self, root, config):
        self.root = Path(root).resolve()
        self.config_path = self.path(config)
        self.data = read_json(self.config_path.read_text())
        expected = {"name", "top", "rtl", "sdc", "platform", "runner", "parameters", "targets", "limits", "models"}
        if not isinstance(self.data, dict) or not expected <= self.data.keys() or self.data.keys() - expected - {"relocatable_macros"}:
            raise AgentError("Project configuration has missing or unknown fields")
        macros = self.data.setdefault("relocatable_macros", [])
        if (not isinstance(macros, list) or len(macros) > 64 or
                any(not isinstance(name, str) or not name.strip() or len(name) > 256 or
                    any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in name) for name in macros) or
                len(set(macros)) != len(macros)):
            raise AgentError("relocatable_macros must contain up to 64 distinct exact instance names")
        if not isinstance(self.data["models"], dict):
            raise AgentError("Model settings must be an object")
        for key in ("name", "top"):
            if not isinstance(self.data[key], str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.data[key]):
                raise AgentError(f"Invalid {key}")
        self.defaults = parameters({}, self.data["parameters"])
        rtl = self.data["rtl"]
        if isinstance(rtl, str):
            rtl = [rtl]
        if not isinstance(rtl, list) or not rtl or any(not isinstance(path, str) for path in rtl):
            raise AgentError("rtl must be a path or a nonempty list of paths")
        self.rtl_files = [self.path(path) for path in rtl]
        if len(set(self.rtl_files)) != len(self.rtl_files) or any(not path.is_file() for path in self.rtl_files):
            raise AgentError("RTL inputs must be distinct existing files")
        for key in ("sdc", "runner"):
            if not self.path(self.data[key]).is_file():
                raise AgentError(f"Missing project {key}")
        platform = self.path(self.data["platform"])
        if not (platform / "Nangate45.vars").is_file():
            raise AgentError("This native recipe requires the retained Nangate45 platform")
        targets = self.data["targets"]
        if not isinstance(targets, dict) or targets.keys() != {"setup_slack_ns", "hold_slack_ns", "max_cell_area_um2", "max_route_drc"}:
            raise AgentError("Incomplete measurement targets")
        number(targets["setup_slack_ns"], -100, 100, "setup target")
        number(targets["hold_slack_ns"], -100, 100, "hold target")
        number(targets["max_cell_area_um2"], 1, 1e9, "area target")
        number(targets["max_route_drc"], 0, 0, "DRC target", integer=True)
        limits = self.data["limits"]
        if not isinstance(limits, dict) or not {"stage_seconds", "max_stage_runs"} <= limits.keys() or limits.keys() - {"stage_seconds", "max_stage_runs", "worker_trials"}:
            raise AgentError("Incomplete process limits")
        number(limits["stage_seconds"], 1, 3600, "stage timeout", integer=True)
        number(limits["max_stage_runs"], 5, 100, "stage budget", integer=True)
        number(limits.setdefault("worker_trials", 3), 1, 10, "worker trial limit", integer=True)

    def path(self, relative):
        if not isinstance(relative, (str, Path)):
            raise AgentError("Expected a project path")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root) or any(part.startswith(".env") for part in path.parts):
            raise AgentError("Project inputs must stay in the workspace and exclude environment files")
        return path

    def resources(self):
        paths = {*self.rtl_files, self.path(self.data["sdc"]), self.path(self.data["runner"])}
        paths.update(self.config_path.parent / name for name in ("README.md", "LICENSE", "upstream.json"))
        for folder, pattern in (("openroad_agent", "*.py"), ("native", "*.tcl"), ("docs", "*.md")):
            paths.update((self.root / folder).glob(pattern))
        paths.update(self.root / name for name in ("README.md", "THIRD_PARTY_NOTICES.md", "requirements-ai.txt"))
        paths.update(self.path(self.data["platform"]).glob("*"))
        return sorted(path for path in paths if path.is_file())

    def native_config(self):
        return {key: value for key, value in self.data.items() if key not in ("models", "limits")}


def final_failures(metrics, targets):
    problems = []
    for name in ("setup_slack_ns", "hold_slack_ns"):
        if metrics[name] < targets[name]:
            problems.append(f"{name} {metrics[name]:.6g} < {targets[name]}")
    if metrics["cell_area_um2"] > targets["max_cell_area_um2"]:
        problems.append("Cell area exceeds target")
    if metrics["route_drc"] > targets["max_route_drc"]:
        problems.append("Detailed routing has DRC violations")
    if metrics["routed"] is not True:
        problems.append("Design has unrouted nets")
    return problems
