import json
import os
import shlex
import shutil
import uuid
from pathlib import Path

from .config import AgentError, BudgetExhausted, REPAIRS, STAGES, canonical, file_hash, final_failures, number, parameters, read_json, validate_repairs, validate_stage
from .process import run_process
from .relocation import read_result, request_text, validate_relocation, verify_relocation


def artifacts(folder):
    return [{"path": str(path.resolve()), "sha256": file_hash(path)}
            for path in sorted(Path(folder).iterdir()) if path.is_file()]


def verify_artifacts(record):
    for item in record["artifacts"]:
        path = Path(item["path"])
        if not path.is_file() or file_hash(path) != item["sha256"]:
            raise AgentError("Recorded native input or artifact is missing or changed")


def validate_metrics(metrics, stage):
    if not isinstance(metrics, dict) or metrics.get("complete") is not True or metrics.get("stage") != stage:
        raise AgentError("Native metrics are incomplete or for the wrong stage")
    number(metrics.get("cell_area_um2"), 0.000001, 1e9, "measured cell area")
    number(metrics.get("instances"), 1, 10000000, "instance count", integer=True)
    number(metrics.get("clocks"), 1, 100000, "clock count", integer=True)
    if stage != "floorplan":
        for name in ("setup_slack_ns", "hold_slack_ns", "tns_ns"):
            number(metrics.get(name), -1e6, 1e6, f"measured {name}")
    if stage == "detailed_route":
        number(metrics.get("route_drc"), 0, 1e9, "measured route DRC", integer=True)
        if type(metrics.get("routed")) is not bool:
            raise AgentError("Missing native routed-net check")


class NativeFlow:
    def __init__(self, project, graph, project_id, state, mode):
        self.project, self.graph, self.project_id = project, graph, project_id
        self.id = uuid.uuid4().hex
        self.folder = Path(state).resolve() / "runs" / self.id
        self.folder.mkdir(parents=True)
        self.mode = mode
        self.run_node = graph.put("run", {"id": self.id, "mode": mode, "project": project_id,
                                          "limits": dict(project.data["limits"])})
        graph.link(self.run_node, "uses", project_id)
        graph.link(project_id, "has_run", self.run_node)
        self.current = dict(project.defaults)
        self.checkpoints = {}
        self.repair_sources = {}
        self.reports = []
        self.netlist = None
        self.synthesis = None
        self.result_id = None
        identity = graph.node(project_id)["data"]
        self.inputs = {"artifacts": []}
        for node_id in identity["resources"]:
            data = graph.node(node_id)["data"]
            self.inputs["artifacts"].append({"path": str(project.path(data["path"])), "sha256": data["sha256"]})
        for node_id in identity["tools"]:
            self.inputs["artifacts"].extend(graph.node(node_id)["data"]["files"])

    @staticmethod
    def tools(project, state):
        probe = Path(state).resolve() / "probes" / uuid.uuid4().hex
        probe.mkdir(parents=True)
        identities = []
        runner = str(project.path(project.data["runner"]))
        for tool, args in (("openroad", ["-version"]), ("yosys", ["-V"]), ("sta", ["-version"])):
            executable = shutil.which(tool)
            if not executable:
                raise AgentError(f"Missing native tool: {tool}")
            path = Path(executable).resolve()
            files = [{"path": str(path), "sha256": file_hash(path)}]
            with path.open("rb") as source:
                is_script = source.read(2) == b"#!"
            if is_script:
                for line in path.read_text().splitlines():
                    if line.startswith("exec "):
                        candidate = Path(shlex.split(line)[1])
                        if candidate.is_absolute() and candidate.is_file():
                            files.append({"path": str(candidate), "sha256": file_hash(candidate)})
            log = probe / f"{tool}.txt"
            result = run_process(["rtk", "proxy", runner, tool, *args], project.root, log, 15)
            if result["returncode"] != 0:
                raise AgentError(f"Cannot identify native tool: {tool}")
            version = log.read_text().strip()
            identities.append({"name": tool, "version": version, "files": files})
        return identities

    def synthesize(self):
        verify_artifacts(self.inputs)
        folder = self.folder / "synthesis"
        folder.mkdir()
        self.netlist = folder / "design.v"
        q = lambda value: json.dumps(str(value))
        liberty = self.project.path(self.project.data["platform"]) / "Nangate45_typ.lib"
        includes = " ".join(f"-I{q(path)}" for path in sorted({path.parent for path in self.project.rtl_files}))
        rtl = " ".join(q(path) for path in self.project.rtl_files)
        script = folder / "synth.ys"
        script.write_text("\n".join([
            f"read_liberty -lib {q(liberty)}", f"read_verilog {includes} {rtl}",
            f"hierarchy -check -top {self.project.data['top']}",
            f"synth -flatten -top {self.project.data['top']}", f"dfflibmap -liberty {q(liberty)}",
            f"abc -liberty {q(liberty)}", "hilomap -hicell LOGIC1_X1 Z -locell LOGIC0_X1 Z",
            "clean", "check -assert", f"write_verilog -noattr -noexpr {q(self.netlist)}", "",
        ]))
        command = ["rtk", "proxy", str(self.project.path(self.project.data["runner"])), "yosys", "-s", str(script)]
        result = run_process(command, self.project.root, folder / "tool.log", self.project.data["limits"]["stage_seconds"])
        self.synthesis = {"process": result, "artifacts": artifacts(folder)}
        node = self.graph.put("synthesis", self.synthesis)
        self.graph.link(self.run_node, "synthesized", node)
        if result["returncode"] != 0 or not self.netlist.is_file():
            raise AgentError(f"Synthesis failed; inspect {folder / 'tool.log'}")

    def fork(self, stage, source=None):
        if stage not in STAGES or STAGES.index(stage) and STAGES[STAGES.index(stage) - 1] not in self.checkpoints:
            raise AgentError("Branch requires an accepted upstream prefix")
        if self.synthesis is None or self.netlist is None:
            raise AgentError("Branch requires completed synthesis")
        verify_artifacts(self.inputs)
        verify_artifacts(self.synthesis)
        branch = NativeFlow(self.project, self.graph, self.project_id, self.folder.parent.parent, "cooperative_trial")
        branch.current = dict(self.current)
        branch.checkpoints = {name: report for name, report in self.checkpoints.items()
                              if STAGES.index(name) < STAGES.index(stage)}
        branch.synthesis, branch.netlist = self.synthesis, self.netlist
        self.graph.link(branch.run_node, "forked_from", self.run_node)
        synthesis_node = self.synthesis_node()
        self.graph.link(branch.run_node, "synthesized", synthesis_node)
        self.graph.link(branch.run_node, "seeded", synthesis_node)
        if source is not None:
            self._verify_stage_source(source, stage)
            expected = branch.checkpoints.get(STAGES[STAGES.index(stage) - 1]) if STAGES.index(stage) else None
            self._verify_lineage(source, expected, stage)
            branch.current = dict(source["parameters"])
            branch.repair_sources[stage] = source
            self.graph.link(branch.run_node, "seeded", source["node_id"])
        else:
            expected = branch.checkpoints.get(STAGES[STAGES.index(stage) - 1]) if STAGES.index(stage) else None
            if expected:
                verify_artifacts(expected)
                self.graph.link(branch.run_node, "seeded", expected["node_id"])
        branch.branch_stage = stage
        return branch

    def synthesis_node(self):
        nodes = self.graph.children(self.run_node, "synthesized")
        if not nodes:
            raise AgentError("Synthesis provenance is missing")
        return nodes[-1]["id"]

    def _verify_stage_source(self, report, stage):
        if not isinstance(report, dict) or report.get("stage") != stage or report.get("project") != self.project_id or report.get("success") is not True:
            raise AgentError("Branch source must be a successful report for this project and stage")
        node_id = report.get("node_id")
        node = self.graph.node(node_id)
        if node["kind"] != "stage_report" or canonical(node["data"]) != canonical({key: value for key, value in report.items() if key != "node_id"}):
            raise AgentError("Branch source differs from its recorded report")
        if not isinstance(report.get("parameters"), dict):
            raise AgentError("Stage report has invalid parameters")
        parameters({}, report["parameters"])
        validate_metrics(report.get("metrics"), stage)
        verify_artifacts(report)
        if report["operation"] == "relocate":
            verify_relocation(report)

    def _verify_lineage(self, report, expected, stage):
        upstream = expected["node_id"] if expected else None
        current = report
        seen = set()
        while current and current.get("stage") == stage:
            if current.get("project") != self.project_id or current.get("success") is not True:
                raise AgentError("Stage report lineage is not valid for this project")
            if current["node_id"] in seen:
                raise AgentError("Cyclic stage report lineage")
            seen.add(current["node_id"])
            predecessor_id = current.get("predecessor")
            if not predecessor_id:
                current = None
                break
            node = self.graph.node(predecessor_id)
            if node["kind"] != "stage_report":
                raise AgentError("Invalid stage report lineage")
            current = {**node["data"], "node_id": node["id"]}
        if (current["node_id"] if current else None) != upstream:
            raise AgentError("Stage report does not descend from the current accepted predecessor")

    def adopt(self, report):
        stage = self.next_stage()
        if stage is None or not isinstance(report, dict) or report.get("stage") != stage or report.get("project") != self.project_id:
            raise AgentError("Only a report for the current next stage may be adopted")
        verify_artifacts(self.inputs)
        verify_artifacts(self.synthesis)
        self._verify_stage_source(report, stage)
        predecessor = self.checkpoints.get(STAGES[STAGES.index(stage) - 1]) if STAGES.index(stage) else None
        if predecessor:
            verify_artifacts(predecessor)
        self._verify_lineage(report, predecessor, stage)
        if not isinstance(report.get("parameters"), dict):
            raise AgentError("Stage report has invalid parameters")
        changes = {key: value for key, value in report["parameters"].items() if value != self.current.get(key)}
        updated = validate_stage(stage, changes, self.current, self.checkpoints)
        self.current = updated
        self.reports.append(report)
        self.accept(report)
        return report

    def repair_candidate(self, stage):
        return self.local_candidate(stage) if stage in REPAIRS else None

    def local_candidate(self, stage):
        if stage not in STAGES or (STAGES.index(stage) and STAGES[STAGES.index(stage) - 1] not in self.checkpoints):
            return None
        latest = self.reports[-1] if self.reports else None
        candidate = latest if latest and latest["stage"] == stage and latest["success"] else self.checkpoints.get(stage, self.repair_sources.get(stage))
        if candidate and candidate["success"] and candidate["parameters"] == self.current:
            return candidate
        return None

    def execute(self, stage, changes, worker_id=None, reason="Fixed baseline", operation="run", repairs=None, relocation=None):
        verify_artifacts(self.inputs)
        if len(self.reports) >= self.project.data["limits"]["max_stage_runs"]:
            raise BudgetExhausted("Native stage budget exhausted")
        if operation == "run" and repairs is None and relocation is None:
            updated = validate_stage(stage, changes, self.current, self.checkpoints)
            index = STAGES.index(stage)
            predecessor = self.checkpoints.get(STAGES[index - 1]) if index else None
            repairs = []
        elif operation == "repair" and changes == {} and relocation is None:
            repairs = validate_repairs(stage, repairs)
            predecessor = self.repair_candidate(stage)
            if predecessor is None:
                raise AgentError("Local repair requires a successful checkpoint with unchanged parameters and an accepted upstream stage")
            updated = dict(self.current)
        elif operation == "relocate" and changes == {} and repairs is None:
            relocation = validate_relocation(relocation, stage)
            if relocation["kind"] == "macro" and any(move["instance"] not in self.project.data["relocatable_macros"] for move in relocation["moves"]):
                raise AgentError("Macro relocation requires its exact name in project.relocatable_macros")
            predecessor = self.local_candidate(stage)
            if predecessor is None:
                raise AgentError("Relocation requires a successful same-stage checkpoint with unchanged parameters")
            repairs, updated = [], dict(self.current)
        else:
            raise AgentError("Local repairs cannot change stage parameters")
        if predecessor:
            verify_artifacts(predecessor)
        verify_artifacts(self.synthesis)
        self.invalidate(stage)
        if operation in ("repair", "relocate"):
            self.repair_sources[stage] = predecessor
        self.current = updated
        folder = self.folder / f"{len(self.reports) + 1:03d}_{stage}"
        folder.mkdir()
        (folder / "relocation-policy.tsv").write_text("macro_policy_v1\n" + "".join(name.encode().hex() + "\n" for name in self.project.data["relocatable_macros"]))
        if relocation:
            (folder / "relocation-request.tsv").write_text(request_text(relocation))
        env = os.environ.copy()
        values = {
            "STAGE": stage, "OPERATION": operation, "REPAIRS": " ".join(repairs),
            "OUTPUT": folder, "PLATFORM": self.project.path(self.project.data["platform"]),
            "NETLIST": self.netlist, "TOP": self.project.data["top"],
            "SDC": Path(predecessor["folder"]) / "design.sdc" if predecessor else self.project.path(self.project.data["sdc"]),
            "CHECKPOINT": Path(predecessor["folder"]) / "design.odb" if predecessor else "",
            "RELOCATION": folder / "relocation-request.tsv" if relocation else "",
            "RELOCATION_POLICY": folder / "relocation-policy.tsv",
            **{key.upper(): int(value) if type(value) is bool else value for key, value in updated.items()},
        }
        env.update({f"ORA_{key}": str(value) for key, value in values.items()})
        command = ["rtk", "proxy", str(self.project.path(self.project.data["runner"])), "openroad", "-no_init", "-exit",
                   str(self.project.root / "native" / "stage.tcl")]
        process = run_process(command, folder, folder / "tool.log", self.project.data["limits"]["stage_seconds"], env)
        metrics, error, relocation_result = None, None, None
        try:
            if process["returncode"] != 0:
                raise AgentError("OpenROAD timed out" if process["timed_out"] else "OpenROAD exited unsuccessfully")
            metrics = read_json((folder / "metrics.json").read_text())
            validate_metrics(metrics, stage)
            for name in ("design.odb", "design.sdc"):
                if not (folder / name).is_file() or (folder / name).stat().st_size == 0:
                    raise AgentError("Native checkpoint is missing")
            if stage == "detailed_route" and not (folder / "design.spef").is_file():
                raise AgentError("Final extracted parasitics are missing")
            if relocation:
                relocation_result = read_result(folder, relocation)
        except (AgentError, OSError) as failure:
            error = str(failure)
        report = {"run": self.id, "project": self.project_id, "stage": stage, "worker": worker_id,
                  "operation": operation, "repairs": repairs,
                  "reason": reason, "parameters": dict(updated), "predecessor": predecessor["node_id"] if predecessor else None,
                  "process": process, "metrics": metrics, "error": error, "success": error is None,
                  "folder": str(folder), "artifacts": artifacts(folder)}
        if relocation:
            report.update(relocation=relocation, relocation_result=relocation_result)
        report["node_id"] = self.graph.put("stage_report", report)
        self.graph.link(self.run_node, "reported", report["node_id"])
        if predecessor:
            self.graph.link(report["node_id"], "continues", predecessor["node_id"])
        if worker_id:
            self.graph.link(worker_id, "produced", report["node_id"])
        self.reports.append(report)
        print(f"{stage} {operation}: {'complete' if report['success'] else 'failed'} ({process['seconds']}s)", flush=True)
        return report

    def invalidate(self, stage):
        if stage in {"floorplan", "placement", "cts"} and stage in self.checkpoints:
            self.repair_sources[stage] = self.checkpoints[stage]
        for descendant in STAGES[STAGES.index(stage) + 1:]:
            self.repair_sources.pop(descendant, None)
        invalidated = [self.checkpoints.pop(name)["node_id"] for name in STAGES[STAGES.index(stage):] if name in self.checkpoints]
        if invalidated:
            event = self.graph.put("invalidation", {"run": self.id, "stage": stage, "checkpoints": invalidated, "attempt": len(self.reports) + 1})
            self.graph.link(self.run_node, "invalidated", event)

    def accept(self, report):
        if not report["success"] or report is not self.reports[-1]:
            raise AgentError("Only the latest successful stage may be accepted")
        verify_artifacts(report)
        self.checkpoints[report["stage"]] = report
        self.repair_sources.pop(report["stage"], None)
        event = self.graph.put("acceptance", {"report": report["node_id"], "run": self.id})
        self.graph.link(self.run_node, "accepted", event)

    def next_stage(self):
        return next((stage for stage in STAGES if stage not in self.checkpoints), None)

    def finish(self, status, usage=None, error=None):
        final = self.checkpoints.get("detailed_route", {}).get("metrics")
        failures = final_failures(final, self.project.data["targets"]) if final else ["No accepted final routing result"]
        result = {"run": self.id, "run_node": self.run_node, "project": self.project_id, "mode": self.mode,
                  "status": status, "error": error, "parameters": self.current, "synthesis": self.synthesis,
                  "checkpoints": self.checkpoints, "reports": [report["node_id"] for report in self.reports],
                  "escalations": [node["id"] for node in self.graph.children(self.run_node, "escalated")],
                  "final_metrics": final, "target_failures": failures, "model_usage": usage}
        self.result_id = self.graph.put("run_result", result)
        self.graph.link(self.run_node, "finished", self.result_id)
        (self.folder / "run.json").write_text(json.dumps({"result_id": self.result_id, **result}, indent=2) + "\n")
        return {"result_id": self.result_id, **result}


def load_baseline(state, run_id, graph, project_id):
    if len(run_id) != 32 or any(char not in "0123456789abcdef" for char in run_id):
        raise AgentError("Baseline must be a run ID printed by the baseline command")
    manifest = read_json((Path(state) / "runs" / run_id / "run.json").read_text())
    result_id = manifest.pop("result_id")
    if canonical(graph.node(result_id)["data"]) != canonical(manifest):
        raise AgentError("Baseline manifest differs from the source of truth")
    if manifest["run"] != run_id or manifest["mode"] != "baseline" or manifest["status"] != "completed" or manifest["project"] != project_id:
        raise AgentError("A completed baseline with identical inputs, scripts and tools is required")
    if set(manifest["checkpoints"]) != set(STAGES):
        raise AgentError("Baseline does not contain all native stages")
    verify_artifacts(manifest["synthesis"])
    for checkpoint in manifest["checkpoints"].values():
        verify_artifacts(checkpoint)
    return {"result_id": result_id, **manifest}
