"""Run a bounded configured-provider physical specialist experiment."""

from __future__ import annotations

import argparse
import json
import resource
import signal
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

from dv_platform.ai.model_client import ai_readiness
from dv_platform.core.config import load_config, normalize_config
from dv_platform.enterprise.native import address_space_limit
from dv_platform.enterprise.physical_agents import run_physical_agents
from dv_platform.physical_design import write_document
from scripts.qualification.compute_budget import Limits, run
from tests.support.entitlements import issue_test_entitlement


def _worker(args) -> dict[str, Any]:
    ceiling = address_space_limit(4096)
    resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))
    config = normalize_config(load_config(args.config), args.config.parent)
    config = replace(
        config,
        work_dir=args.output / "work",
        allow_network=True,
        ai=replace(
            config.ai,
            allowed_stages=("physical_design",),
            max_context_chars=100000,
            max_repair_attempts=1,
            max_retries=0,
            timeout_seconds=min(config.ai.timeout_seconds, 90),
        ),
        product=issue_test_entitlement(args.output, ("cli.enterprise", "adapter.enterprise")),
    )
    if not ai_readiness(config)["ready_for_live_request"]:
        raise ValueError("configured live provider is not ready")
    result = run_physical_agents(
        config,
        args.evidence,
        args.baseline_analysis,
        args.output / "work/run",
        source_project=args.source_project,
        max_candidates=args.max_candidates,
    )
    summary = {
        "status": result["status"],
        "model": config.ai.model,
        "model_transport": result["model_transport"],
        "model_call_count": result["model_call_count"],
        "model_accepted_responses": result["model_accepted_responses"],
        "native_candidate_count": len(result["iterations"]),
        "selected": result["selected"],
        "metrics": result["best"]["metrics"],
        "unmet_requirements": result["assessment"]["unmet_requirements"],
        "electrical_closed": result["assessment"]["timing_closed"],
        "accepted": result["accepted"],
        "logical_equivalence": result["logical_equivalence"],
        "independent_layout": result["independent_layout"],
        "signoff_approved": False,
        "run": str(args.output / "work/run/run.json"),
    }
    write_document(args.output / "result.json", summary)
    return summary


def _stop(signum, frame):
    raise SystemExit(128 + signum)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("config", "evidence", "baseline-analysis", "source-project", "output"):
        parser.add_argument("--" + name, type=lambda value: Path(value).resolve(), required=True)
    parser.add_argument("--max-candidates", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--wall-seconds", type=int, default=7200)
    parser.add_argument("--allow-network", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.allow_network or not 1 <= args.wall_seconds <= 7200:
        raise ValueError("live specialist run requires --allow-network and a wall budget within 1..7200 seconds")
    if args.worker:
        result = _worker(args)
        print(
            json.dumps(
                {key: result[key] for key in ("status", "model_call_count", "native_candidate_count", "accepted")}
            )
        )
        return int(result["model_call_count"] == 0 or result["native_candidate_count"] == 0)
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, _stop)
    command = (sys.executable, "-m", "scripts.qualification.physical_agents", *sys.argv[1:], "--worker")
    # The budget supervisor drops credentials; load the existing private env file inside its worker.
    command = ("uv", "run", "--env-file", str(args.config.parent / ".env"), *command)
    budget = run(
        command,
        args.config.parent,
        args.output / "budget",
        Limits(wall_seconds=args.wall_seconds, cpu_seconds=2 * args.wall_seconds, memory_mb=6144, threads=2),
    )
    print(json.dumps({key: budget[key] for key in ("status", "elapsed_seconds", "remaining_processes")}))
    return int(budget["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
