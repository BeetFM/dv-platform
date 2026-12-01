import re

from .config import AgentError, PARAMETERS, canonical, digest, parameters, validate_repairs, validate_stage
from .relocation import validate_relocation


def _text(value, name, limit, nonempty=True):
    if not isinstance(value, str) or (nonempty and not value.strip()) or len(value) > limit:
        raise AgentError(f"Invalid {name}")
    return value


def _ids(value, name, allowed=None):
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise AgentError(f"Invalid {name}")
    if len(value) != len(set(value)) or (allowed is not None and not set(value) <= set(allowed)):
        raise AgentError(f"Invalid {name}")
    return value


def trend_id(trend):
    return f"team_trend:{digest(trend)}"


def validate_proposal(value, round_number, broadcast_id, stage, current, checkpoints, sources, report_owners):
    fields = {"action", "round", "broadcast", "operation", "parameters", "repairs", "source", "idea", "assessment", "trends"}
    if isinstance(value, dict) and value.get("operation") == "relocate":
        fields.add("relocation")
    if not isinstance(value, dict) or value.keys() != fields or value["action"] != "propose":
        raise AgentError("Invalid team proposal schema")
    if type(value["round"]) is not int or value["round"] != round_number or value["broadcast"] != broadcast_id:
        raise AgentError("Stale team proposal")
    if value["operation"] not in ("run", "repair", "relocate"):
        raise AgentError("Unsupported team operation")
    idea = _text(value["idea"], "proposal idea", 180)
    assessment = value["assessment"]
    if not isinstance(assessment, dict) or assessment.keys() != {"observation", "hypothesis", "expected_effect"}:
        raise AgentError("Invalid proposal assessment")
    assessment = {key: _text(assessment[key], f"assessment {key}", 240) for key in assessment}
    trends = value["trends"]
    if not isinstance(trends, list) or len(trends) > 1:
        raise AgentError("Invalid proposal trends")
    if not isinstance(sources, dict) or not isinstance(report_owners, dict):
        raise AgentError("Broadcast sources and report owners must be objects")
    allowed_sources = set(sources)
    normalized_trends = []
    for trend in trends:
        if not isinstance(trend, dict) or trend.keys() != {"claim", "evidence"}:
            raise AgentError("Invalid trend schema")
        claim = _text(trend["claim"], "trend claim", 240)
        evidence = _ids(trend["evidence"], "trend evidence", allowed_sources)
        owners = [report_owners[item] for item in evidence if item in report_owners]
        if (len(evidence) < 2 or len(evidence) > 3 or
                any(not isinstance(owner, str) or not owner for owner in owners) or len(set(owners)) < 2):
            raise AgentError("Trend evidence must span two or three reports from at least two workers")
        normalized_trends.append({"claim": claim, "evidence": evidence})
    if not allowed_sources and normalized_trends:
        raise AgentError("Initial broadcast cannot contain trends")

    if value["operation"] == "run":
        repairs = value["repairs"]
        source = value["source"]
        if repairs != [] or source is not None:
            raise AgentError("Run proposals cannot name repair sources or operations")
        if not isinstance(value["parameters"], dict):
            raise AgentError("Run parameters must be an object")
        updated = validate_stage(stage, value["parameters"], current, checkpoints)
        changed = [key for key in updated if updated[key] != current[key]]
        if not changed or any(PARAMETERS[key][2] != stage for key in changed):
            raise AgentError("Run proposals must change a control owned by the assigned stage")
        normalized_repairs = []
    else:
        if value["parameters"] != {} or not isinstance(value["source"], str):
            raise AgentError("Repair proposals require empty parameters and a source report")
        normalized_repairs = validate_repairs(stage, value["repairs"]) if value["operation"] == "repair" else []
        if value["operation"] == "relocate" and value["repairs"] != []:
            raise AgentError("Relocation cannot combine geometry edits with repair operations")
        source = value["source"]
        if source not in allowed_sources:
            raise AgentError("Repair source is not in the shared broadcast")
        source_data = sources[source]
        if not isinstance(source_data, dict) or source_data.get("stage") != stage or source_data.get("success") is not True:
            raise AgentError("Repair source must be a successful report from the assigned stage")
        updated = parameters({}, source_data.get("parameters", current))

    signature = canonical({"operation": value["operation"], "parameters": updated,
                           "repairs": normalized_repairs,
                           **({"relocation": validate_relocation(value["relocation"], stage)} if value["operation"] == "relocate" else {})})
    return {"parameters": updated, "operation": value["operation"], "repairs": normalized_repairs,
            "source": source, "idea": idea, "assessment": assessment, "trends": normalized_trends,
            "signature": signature,
            **({"relocation": validate_relocation(value["relocation"], stage)} if value["operation"] == "relocate" else {})}


def validate_diversity(proposals):
    if not isinstance(proposals, list) or len(proposals) != 3:
        raise AgentError("Exactly three proposals are required")
    signatures = [proposal["signature"] for proposal in proposals]
    normalize = lambda value: " ".join(re.findall(r"[a-z0-9]+", value.casefold()))
    ideas = [normalize(proposal["idea"]) for proposal in proposals]
    if len(set(signatures)) != 3 or any(not idea for idea in ideas) or len(set(ideas)) != 3:
        raise AgentError("Team proposals must have distinct experiments and ideas")


def validate_ballot(value, round_number, broadcast_id, proposal_ids, trend_ids):
    fields = {"action", "round", "broadcast", "worthwhile", "diverse", "endorsed_trends", "reason"}
    if not isinstance(value, dict) or value.keys() != fields or value["action"] != "review":
        raise AgentError("Invalid team ballot schema")
    if type(value["round"]) is not int or value["round"] != round_number or value["broadcast"] != broadcast_id:
        raise AgentError("Stale team ballot")
    worthwhile = _ids(value["worthwhile"], "worthwhile proposals", proposal_ids)
    endorsed = _ids(value["endorsed_trends"], "endorsed trends", trend_ids)
    if type(value["diverse"]) is not bool:
        raise AgentError("Ballot diversity vote must be boolean")
    reason = _text(value["reason"], "ballot reason", 1200)
    return {"worthwhile": worthwhile, "diverse": value["diverse"], "endorsed_trends": endorsed, "reason": reason}


def agreement(proposal_ids, ballots):
    return (len(proposal_ids) == 3 and len(set(proposal_ids)) == 3 and len(ballots) == 3 and
            all(ballot["diverse"] and set(ballot["worthwhile"]) == set(proposal_ids) for ballot in ballots))


def common_trends(ballots):
    if len(ballots) != 3:
        return []
    common = set(ballots[0]["endorsed_trends"])
    for ballot in ballots[1:]:
        common &= set(ballot["endorsed_trends"])
    return [item for item in ballots[0]["endorsed_trends"] if item in common]


def validate_reflection(value, round_number, broadcast_id, trend_ids):
    fields = {"action", "round", "broadcast", "endorsed_trends", "observation", "recommendation"}
    if not isinstance(value, dict) or value.keys() != fields or value["action"] != "summarize":
        raise AgentError("Invalid team reflection schema")
    if type(value["round"]) is not int or value["round"] != round_number or value["broadcast"] != broadcast_id:
        raise AgentError("Stale team reflection")
    return {"endorsed_trends": _ids(value["endorsed_trends"], "reflection trends", trend_ids),
            "observation": _text(value["observation"], "reflection observation", 480),
            "recommendation": _text(value["recommendation"], "reflection recommendation", 480)}
