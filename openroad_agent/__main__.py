import argparse
import json
import signal
from pathlib import Path

from .config import AgentError, Project, STAGES
from .graph import Graph
from .models import load_environment
from .native import NativeFlow, load_baseline
from .orchestrator import Orchestrator
from .team import CooperativeStage


def main():
    parser = argparse.ArgumentParser(prog="openroad-agent", description="Checkpointed OpenROAD manager/worker orchestrator")
    parser.add_argument("command", choices=("baseline", "optimize", "cooperate", "graph"))
    parser.add_argument("--project", default="fixtures/counter/project.json")
    parser.add_argument("--state", default=".dv-platform/agent")
    parser.add_argument("--node", help="Graph node to traverse; defaults to current project")
    parser.add_argument("--depth", type=int, choices=range(4), default=1)
    parser.add_argument("--baseline", help="Completed native baseline run ID; required for optimize/cooperate")
    parser.add_argument("--env-file", type=Path, help="Read literal provider environment values; never included in the graph")
    parser.add_argument("--stage", choices=("floorplan", "placement", "cts"), help="Assigned stage for cooperate (default: placement)")
    args = parser.parse_args()
    if args.stage and args.command != "cooperate":
        parser.error("--stage is only supported by cooperate")
    root = Path(__file__).resolve().parent.parent
    graph = flow = orchestrator = None
    try:
        project = Project(root, args.project)
        state = project.path(args.state)
        graph = Graph(state / "truth.sqlite3")
        tools = NativeFlow.tools(project, state)
        project_id = graph.register(project, tools)
        if args.command == "graph":
            print(json.dumps(graph.walk(args.node or project_id, args.depth), indent=2))
            return 0
        baseline = None
        if args.command in ("optimize", "cooperate"):
            if not args.baseline:
                raise AgentError(f"{args.command} requires --baseline RUN_ID")
            baseline = load_baseline(state, args.baseline, graph, project_id)
        flow = NativeFlow(project, graph, project_id, state, args.command)
        print(f"Run: {flow.id}", flush=True)
        if baseline:
            if args.command == "cooperate":
                orchestrator = CooperativeStage(flow, baseline, project.data["models"], load_environment(args.env_file), stage=args.stage or "placement")
            else:
                orchestrator = Orchestrator(flow, baseline, project.data["models"], load_environment(args.env_file))
            result = orchestrator.run()
        else:
            flow.synthesize()
            for stage in STAGES:
                report = flow.execute(stage, {})
                if not report["success"]:
                    raise AgentError(f"{stage} failed; inspect {report['folder']}/tool.log")
                flow.accept(report)
            result = flow.finish("completed")
        print(json.dumps({key: result[key] for key in ("run", "result_id", "status", "error", "final_metrics", "target_failures")}, indent=2))
        if "team_summary" in result:
            print(json.dumps(result["team_summary"], indent=2))
        return 2 if result["status"] == "incomplete" else 0
    except (AgentError, OSError) as error:
        if orchestrator:
            orchestrator.close("Flow failed")
        if flow:
            flow.finish("failed", orchestrator.client.usage() if orchestrator else None, error=str(error))
        print(f"Error: {error}")
        return 1
    except KeyboardInterrupt:
        if orchestrator:
            orchestrator.close("Flow cancelled")
        if flow:
            flow.finish("cancelled", orchestrator.client.usage() if orchestrator else None)
        print("Cancelled; native process group stopped")
        return 130
    finally:
        if graph:
            graph.close()


if __name__ == "__main__":
    def cancel(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    raise SystemExit(main())
