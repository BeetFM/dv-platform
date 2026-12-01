import math

from .config import AgentError


def _metric(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise AgentError(f"Invalid candidate metric: {name}")
    return value


def candidate_score(report, targets):
    """Return a lexicographic quality score, or None for incomplete evidence."""
    if (not isinstance(report, dict) or report.get("success") is not True or
            not isinstance(report.get("metrics"), dict) or report["metrics"].get("complete") is not True):
        return None
    metrics = report["metrics"]
    if "cell_area_um2" not in metrics:
        return None
    try:
        area = _metric(metrics["cell_area_um2"], "cell_area_um2")
        area_cap = _metric(targets["max_cell_area_um2"], "max_cell_area_um2")
        if area < 0 or area_cap < 0:
            return None
        violations = int(area > area_cap)
        if "hold_slack_ns" in metrics:
            violations += int(_metric(metrics["hold_slack_ns"], "hold_slack_ns") < _metric(targets["hold_slack_ns"], "hold_slack_ns"))
        has_timing = "setup_slack_ns" in metrics
        if has_timing:
            if "hold_slack_ns" not in metrics or "tns_ns" not in metrics:
                return None
            setup = _metric(metrics["setup_slack_ns"], "setup_slack_ns")
            tns = _metric(metrics["tns_ns"], "tns_ns")
        else:
            setup = tns = 0
        return -violations, setup, tns, -area
    except (AgentError, KeyError, TypeError):
        return None


def best_candidate(incumbent, reports, targets):
    best_score = candidate_score(incumbent, targets)
    best = incumbent if best_score is not None else None
    for report in reports:
        score = candidate_score(report, targets)
        if score is not None and (best_score is None or score > best_score):
            best, best_score = report, score
    return best


def goal_for(report, targets):
    if not isinstance(report, dict) or not isinstance(report.get("metrics"), dict):
        raise AgentError("Cannot set a goal without measured baseline metrics")
    metrics = report["metrics"]
    if "cell_area_um2" in metrics and _metric(metrics["cell_area_um2"], "cell_area_um2") > _metric(targets["max_cell_area_um2"], "max_cell_area_um2"):
        return {"metric": "cell_area_um2", "baseline": metrics["cell_area_um2"], "direction": "decrease"}
    if ("hold_slack_ns" in metrics and
            _metric(metrics["hold_slack_ns"], "hold_slack_ns") < _metric(targets["hold_slack_ns"], "hold_slack_ns")):
        return {"metric": "hold_slack_ns", "baseline": metrics["hold_slack_ns"], "direction": "increase"}
    if "setup_slack_ns" in metrics:
        return {"metric": "setup_slack_ns", "baseline": _metric(metrics["setup_slack_ns"], "setup_slack_ns"), "direction": "increase"}
    return {"metric": "cell_area_um2", "baseline": _metric(metrics["cell_area_um2"], "cell_area_um2"), "direction": "decrease"}


def validate_baseline_vote(value, round_number, broadcast_id, expected_report_id):
    fields = {"action", "round", "broadcast", "report", "ideas", "reason"}
    if not isinstance(value, dict) or value.keys() != fields or value["action"] != "select_baseline":
        raise AgentError("Invalid baseline selection vote")
    if type(value["round"]) is not int or value["round"] != round_number or value["broadcast"] != broadcast_id:
        raise AgentError("Stale baseline selection vote")
    if not isinstance(expected_report_id, str) or not expected_report_id or value["report"] != expected_report_id:
        raise AgentError("Baseline selection vote does not select the best report")
    ideas = value["ideas"]
    if not isinstance(ideas, list) or not 2 <= len(ideas) <= 3 or any(
            not isinstance(idea, str) or not idea.strip() or len(idea) > 240 for idea in ideas):
        raise AgentError("Baseline vote requires two or three bounded ideas")
    reason = value["reason"]
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 1200:
        raise AgentError("Invalid baseline vote reason")
    return {"action": "select_baseline", "round": round_number, "broadcast": broadcast_id,
            "report": expected_report_id, "ideas": list(ideas), "reason": reason}
