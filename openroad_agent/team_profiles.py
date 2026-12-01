from .config import AgentError, PARAMETERS, canonical, number, parameters
from .relocation import relocation_bounds


FOCI = ("setup", "hold", "area", "wirelength", "legalization", "electrical")


def _normalize_thresholds(value, stage):
    allowed = {name: bounds for name, bounds in PARAMETERS.items() if bounds[2] == stage}
    allowed.update({name: (*bounds, stage) for name, bounds in relocation_bounds(stage).items()})
    if not isinstance(value, dict) or not value or value.keys() - allowed.keys():
        raise AgentError("Thresholds must name controls owned by the assigned stage")
    result = {}
    for name, bounds in value.items():
        low, high, _ = allowed[name]
        if not isinstance(bounds, list) or len(bounds) != 2:
            raise AgentError(f"Invalid threshold range for {name}")
        minimum, maximum = bounds
        if low is None:
            if type(minimum) is not bool or type(maximum) is not bool or minimum > maximum:
                raise AgentError(f"Invalid boolean threshold range for {name}")
        else:
            number(minimum, low, high, f"{name} threshold minimum", integer=name == "padding")
            number(maximum, low, high, f"{name} threshold maximum", integer=name == "padding")
            if minimum > maximum:
                raise AgentError(f"Reversed threshold range for {name}")
            if name != "padding":
                minimum, maximum = float(minimum), float(maximum)
        result[name] = [minimum, maximum]
    return result


def _normalize_mix(value):
    if not isinstance(value, list) or not 2 <= len(value) <= 3 or any(type(item) is not str or item not in FOCI for item in value):
        raise AgentError("Idea mix must contain two or three known foci")
    if len(value) != len(set(value)):
        raise AgentError("Idea mix entries must be unique")
    return list(value)


def _profile(value, stage):
    if not isinstance(value, dict) or value.keys() != {"worker", "thresholds", "idea_mix"}:
        raise AgentError("Invalid assigned worker profile")
    if type(value["worker"]) is not int or value["worker"] not in (1, 2, 3):
        raise AgentError("Unknown team worker")
    return {"worker": value["worker"], "thresholds": _normalize_thresholds(value["thresholds"], stage),
            "idea_mix": _normalize_mix(value["idea_mix"])}


def validate_profiles(values, stage, current):
    parameters({}, current)
    if not isinstance(values, list) or len(values) != 3:
        raise AgentError("Exactly three worker profiles are required")
    profiles = [_profile(value, stage) for value in values]
    if {profile["worker"] for profile in profiles} != {1, 2, 3}:
        raise AgentError("Profiles must assign worker1, worker2, and worker3 exactly once")
    if len({canonical(profile["thresholds"]) for profile in profiles}) != 3:
        raise AgentError("Worker thresholds must be distinct")
    if len({tuple(sorted(profile["idea_mix"])) for profile in profiles}) != 3:
        raise AgentError("Worker idea mixes must be distinct")
    return sorted(profiles, key=lambda profile: profile["worker"])


def profile_keys(profile):
    return canonical(profile["thresholds"]), canonical(sorted(profile["idea_mix"]))


def validate_trial_profile(value, stage, current, parameters_value, assigned_profile,
                           previous_decision, reports, worker_index, relocation=None):
    fields = {"thresholds", "idea_mix", "based_on", "evidence"}
    if not isinstance(value, dict) or value.keys() != fields:
        raise AgentError("Invalid trial profile schema")
    current = parameters({}, current)
    assigned = _profile(assigned_profile, stage)
    if type(worker_index) is not int or worker_index not in (1, 2, 3):
        raise AgentError("Invalid worker index")
    if assigned["worker"] != worker_index:
        raise AgentError("Assigned profile does not belong to this worker")
    thresholds = _normalize_thresholds(value["thresholds"], stage)
    idea_mix = _normalize_mix(value["idea_mix"])
    based_on, evidence = value["based_on"], value["evidence"]

    if previous_decision is None:
        if based_on is not None or evidence != []:
            raise AgentError("Initial trial profile cannot cite prior evidence")
        if thresholds != assigned["thresholds"] or set(idea_mix) != set(assigned["idea_mix"]):
            raise AgentError("Initial trial profile must match its assignment; keep its ranges and idea mix, and change candidate parameters to fit")
    else:
        if not isinstance(previous_decision, str) or not previous_decision or based_on != previous_decision:
            raise AgentError("Trial profile must cite the previous accepted consensus")
        if not isinstance(reports, list):
            raise AgentError("Latest round reports must be a list")
        if any(not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"] or
               type(item.get("round")) is not int or type(item.get("worker")) is not int or item["worker"] not in (1, 2, 3)
               for item in reports):
            raise AgentError("Invalid latest round reports")
        by_id = {item["id"]: item for item in reports}
        if len(by_id) != len(reports) or not reports:
            raise AgentError("Invalid latest round reports")
        latest_round = max(item.get("round") for item in reports)
        latest = {item["id"]: item for item in reports if item.get("round") == latest_round}
        if (not isinstance(evidence, list) or not 2 <= len(evidence) <= 3 or
                any(type(item) is not str for item in evidence) or len(set(evidence)) != len(evidence) or
                not set(evidence) <= latest.keys()):
            raise AgentError("Evidence must cite two or three distinct latest-round reports")
        owners = {latest[item].get("worker") for item in evidence}
        own = worker_index
        if own not in owners or not any(type(owner) is int and owner in (1, 2, 3) and owner != own for owner in owners):
            raise AgentError("Evidence must include this worker and a peer from the latest round")

    if not isinstance(parameters_value, dict):
        raise AgentError("Trial parameters must be an object")
    actual = parameters(parameters_value, current)
    stage_keys = {name for name, bounds in PARAMETERS.items() if bounds[2] == stage}
    if any(actual[name] != current[name] for name in PARAMETERS.keys() - stage_keys):
        raise AgentError("Trial parameters cannot change controls outside the assigned stage")
    controls = {**actual, **({"move_limit_um": relocation["max_displacement_um"], "halo_um": relocation["halo_um"]} if relocation else {})}
    for name, bounds in thresholds.items():
        if name not in controls or not bounds[0] <= controls[name] <= bounds[1]:
            if name not in controls:
                raise AgentError(f"Profile control {name} requires a relocation proposal")
            raise AgentError(f"Trial parameter {name}={controls[name]} is outside {bounds}; set the candidate parameter within its declared profile range")
    if not (stage_keys | relocation_bounds(stage).keys()) & thresholds.keys():
        raise AgentError("Trial profile has no assigned-stage threshold")
    return {"worker": assigned["worker"], "thresholds": thresholds, "idea_mix": idea_mix,
            "based_on": based_on, "evidence": list(evidence)}
