# OpenROAD reasoning manager and workers

A Python orchestrator runs OpenROAD one checkpoint at a time. One reasoning
manager plans from a SQLite graph of documentation, code, PDK files, RTL, SDC,
tools and measured evidence. A separate cheaper model chooses native stage
parameters and repairs. A worker gets a bounded set of trials on its assigned
stage before returning to the manager. The manager can keep the worker, move
upstream or replace it with a fresh worker carrying the failed trials' evidence.

Workers can choose a full stage rerun or an incremental repair from an existing
placement/CTS checkpoint. Local repairs select electrical/setup/hold work or
pre-CTS buffer removal and then legalize the cells. The default
`limits.worker_trials` is 3 (range 1–10), including the initial stage run.
Unresolved timing, area or native failures trigger another local trial. Workers
can alert the manager early when no useful local repair remains; the host alerts
it automatically at the trial limit. The alert links every attempt, its metrics,
parameters, log artifacts, checkpoint lineage and remaining violations.

Before every additional trial, Luna reviews the latest measurements, parameter
changes, earlier hypothesis and compact diagnostics, including utilization and
legalization warnings that a log tail can hide. Its next decision must include
an `assessment` with the latest report ID, observation, hypothesis and expected
effect. The same call chooses a stage-local reconfiguration, checkpoint repair
or escalation. The graph links this assessment to its evidence and resulting
trial, so Sol can judge the reasoning and outcome. Missing/stale assessments or
repeated full-stage configurations escalate before another native run.

Only the manager may move upstream or start a fresh physical flow. It can revise
an upstream stage using downstream failure evidence, including incremental repair
of the earlier placement/CTS checkpoint. A `replace` decision at `floorplan`
revokes the worker and starts a fresh flow branch. Upstream changes discard
dependent checkpoints; all failed measurements remain in the graph. A stage that
meets its targets returns to the manager for acceptance before advancing.
Acceptance passes the manager's reason and explicit next-stage assignment to
the worker, superseding instructions about the completed stage.

Native execution uses Python 3.11+ and its standard library; AI execution uses
LiteLLM Router. The first native
recipe is a new 16-bit counter on the retained Nangate45 library. See the explicit
[requirements and limits](docs/requirements.md). This experiment does not qualify
an ASIC or demonstrate that model-guided changes improve physical results.

## Run a native baseline

From this directory, using the retained OpenROAD, OpenSTA and Yosys installation:

```bash
rtk proxy python3 -m openroad_agent baseline
```

This synthesizes RTL and executes floorplan, placement, CTS, global routing and
detailed routing in separate processes. Each checkpoint includes an ODB, SDC,
measured metrics and logs; final timing uses extracted SPEF. The printed run ID
identifies the baseline. Runs and `truth.sqlite3` live in `.dv-platform/agent/`.
An unchanged baseline can be rerun to compare metrics and artifact hashes.

## Configure the models and optimize

The selected defaults in [project.json](fixtures/counter/project.json) are
`gpt-6.1-sol` for the reasoning manager and `gpt-6-luna` for workers, with high and
medium reasoning effort respectively. Output allowances are 2400 and 1600 tokens;
worker contexts and output limits remain smaller.

Install the pinned AI dependency in a local environment:

```bash
rtk proxy python3 -m venv .venv
rtk proxy .venv/bin/python -m pip install -r requirements-ai.txt
```

`models.model_list` uses the native [LiteLLM Router deployment format](https://docs.litellm.ai/docs/routing).
Each `model_name` is the alias selected by `manager` or `worker`; its
`litellm_params.model` is the actual provider-qualified ID, such as
`openai/gpt-6.1-sol`. Set the provider's `api_base`, `api_key`, `api_version` and
other deployment parameters there. Developers can change these mappings, add
deployments, or select different role aliases without editing the orchestrator.
Endpoints must support the JSON decision contract and output-token limits.

The supplied routes use separate environment variables for each role:

- Manager: `AGENT_API_BASE` and `AGENT_API_KEY`.
- Workers/subagents: `SUBAGENT_API_BASE` and `SUBAGENT_API_KEY`.

Set both pairs in the private environment file or exported environment. They can
point to the same provider or separate services. The process environment takes
precedence over literal assignments read with `--env-file`. File values are not
expanded as shell commands or stored in the graph. Native tool subprocesses do
not receive these API keys. See [.env.example](.env.example); keep real credentials
out of project JSON.

```bash
rtk proxy .venv/bin/python -m openroad_agent optimize --baseline RUN_ID --env-file .env
```

For a custom agent server, map a role alias to `openai/<agent-model-name>` and
the server's compatible `api_base`. That agent must return the same decision
objects as the role it replaces; the contracts are in
[orchestrator.py](openroad_agent/orchestrator.py) and [worker.py](openroad_agent/worker.py). Provider and agent adapters
stay in LiteLLM. No separate proxy service is required.

The host owns generation limits, response format, retries and fallbacks; these
cannot be overridden inside deployment parameters. Optional role-level
`manager_reasoning_effort` and `worker_reasoning_effort` are passed to LiteLLM.
Router and provider SDK retries and model fallbacks are disabled so each paid
attempt stays within the recorded call/token budgets. Provider exceptions are
reported without their response bodies or credentials. LiteLLM's raw SDK logs
are suppressed; sanitized errors and call usage stay available in the graph.

Model/route changes do not invalidate a baseline. Changes to native inputs, PDK,
requirements, code or tools require a fresh baseline. Before each stage the host
checks predecessor artifacts. Models can change only bounded native parameters;
upstream changes invalidate every dependent checkpoint. There is no shell/Tcl
generation. A rejected worker has its context revoked before a replacement is
created. Processes have timeouts and cancellation kills their process groups.

The graph keeps immutable, content-addressed evidence and explicit relationships.
Failure observations are scoped to the exact project identity, with the rejected
worker, decision, parameters, upstream checkpoint, measurements, log hashes and
manager explanation. The manager and workers can request graph nodes during a
decision. Workers receive smaller contexts and output budgets. Calls, decisions,
provider usage, LiteLLM version, route identities and conservative reservations
for missing usage are recorded.
Worker calls reserve token and call headroom for a manager escalation decision.
The trial counter resets after a manager decision; global native/model budgets
continue across upstream rewinds and fresh flow branches. Budget exhaustion or
an explicit manager stop saves an `incomplete` result with all checkpoints and
unmet targets (CLI exit 2), rather than treating a timing miss as a crashed run.
This does not increase budgets automatically or resume a stopped process; there
is currently no resume command. HTTP errors and malformed decisions remain
errors without automatic API retries. A baseline may miss the targets; an
optimized run cannot complete unless final measured gates pass.

## Inspect and test

```bash
rtk proxy python3 -m openroad_agent graph --depth 1
rtk proxy python3 -m openroad_agent graph --node NODE_ID --depth 2
rtk proxy .venv/bin/python -m unittest discover -s tests -v
rtk proxy env OPENROAD_AGENT_NATIVE_TESTS=1 .venv/bin/python -m unittest discover -s tests -v
```

Normal tests exercise graph traversal, model transport, validation, bounded
worker trials, escalation, stage review, upstream repairs, fresh flows, budgets
and process cleanup. Routing
tests exercise the actual LiteLLM SDK against local scripted model/agent services.
Native tests additionally rerun real OpenROAD through those routed services.
Scripted decisions test the protocol, not model quality.
No paid model calls are made by tests.

The [AES timing experiment](docs/aes-experiment.md) adds the pinned OpenCores
AES-128 benchmark with a fixed 0.50 ns clock to exercise timing-violation handling.
It has its own project configuration and run/graph store; its results must report
timing misses and stops explicitly.

## Deterministic relocation actions

Luna workers can request direct instance relocation through fixed
[relocation Tcl](native/relocate.tcl). Requests contain data only; the host writes
a hex-encoded instance/coordinate table, never model-generated Tcl. Workers see
current coordinates, dimensions, allowed orientations, halos and critical-path
candidates in `relocation.layout`. This bounded catalog is a sample; exact names
are checked against the actual checkpoint before any move.

Inside the usual cooperative proposal, a geometry trial supplies:

```json
{
  "operation": "relocate",
  "source": "CURRENT_COLLECTIVE_REPORT_ID",
  "parameters": {},
  "repairs": [],
  "relocation": {
    "kind": "cell",
    "max_displacement_um": 5.5,
    "halo_um": 0,
    "moves": [
      {"instance": "EXACT_INSTANCE_NAME", "x_um": 20.14, "y_um": 30.8, "orientation": "R0"}
    ]
  }
}
```

The usual round, broadcast, base, goal, idea, assessment, profile and trend fields
remain required. Single-worker mode uses `action=relocate`, its assigned `stage`,
the same `relocation` object and a reason/assessment.

Coordinates are the oriented bounding-box lower-left in microns. A request moves
1-8 named instances; `max_displacement_um` is 0.1-100 microns per axis from the
original checkpoint, including any collateral standard-cell motion. Standard
cells relocate at placement or CTS, with row/site legalization and measured
realized coordinates. Fixed cells, physical-only/dont-touch instances and
post-CTS clock-connected cells are protected. Cell requests require `halo_um=0`;
existing blockages, regions and macro halos remain binding.

Macros relocate only at floorplan. A project must explicitly declare
`"relocatable_macros": ["u_sram0"]`; other macros cannot be moved. An allowlisted
macro may be temporarily unlocked, and its original placement status is restored.
Macro poses must satisfy LEF symmetry, manufacturing grid, core/region limits,
existing placement blockages and non-overlap. `halo_um` (0-20) can enlarge a
keepout; an existing halo is conservatively preserved. Blockages and region
definitions are not rewritten. The recipe rebuilds PDN geometry, checks macro
power-pin geometry/net connections and runs native power-grid connectivity checks.
Synthetic macro regression fixtures test these mechanisms; they do not qualify
a real macro's power delivery or timing.

The host preserves cell masters and logical connectivity. Illegal, protected,
out-of-scope or unrealized moves fail their isolated native trial and leave the
source checkpoint untouched and available for a retry within the same trial budget.
Moving a macro invalidates downstream stages;
floorplan geometry alone never establishes a timing improvement.

Relocations use the same three-trial worker limits, peer agreement and shared
incumbent as other experiments. A relocation always forks that incumbent; it
cannot chain from a same-round peer or combine unrelated parameter/repair edits.
Profiles may use `move_limit_um` and floorplan `halo_um` ranges from
`profile_parameters`, alongside ordinary stage controls. A geometry profile must
be exercised by a relocation proposal. The evidence binds each approved request
to its native input, realized poses, collateral placement diff and timing metrics.
`relocation-request.tsv`, `relocation-result.tsv`, `relocation-diff.tsv` and
`layout.tsv` remain hashed artifacts. SDC output omits timestamps for reproducibility.

## Three-agent cooperative stage

`cooperate` assigns one floorplan, placement or CTS stage to three Luna cloud
workers. Each has three trials, executed in three synchronized rounds. Cloud
proposals and peer reviews run in parallel; native OpenROAD trials run serially
in separate branch folders from a verified common predecessor. After every round,
all three Lunas select the best measured candidate and share improvement ideas.
Every next-round proposal names that one collective baseline and the same primary
goal. Unchanged settings inherit the incumbent; a parameter change reruns the
assigned stage from its fixed upstream checkpoint, while incremental repair forks
the incumbent's ODB/SDC. Workers do not continue separate lower-quality branches.
The incumbent advances only on measured improvement; a worse round retains the
previous best, including the original baseline if all new trials regress. Ranking
prefers native success and fewer hold/area guard violations, then setup slack,
TNS and area. Missing floorplan timing does not become an improvement claim.

Before each round all three workers must endorse all three concrete experiments
and their idea diversity. Duplicate configurations or renamed copies of the same
idea are rejected. Each worker can identify a common trend with measured evidence
from at least two workers; only trends endorsed by all three become peer agreement.
Sol assigns each worker a distinct set of stage-control threshold ranges and a
distinct mix of timing, hold, area, wirelength, legalization or electrical ideas.
Candidates must fit their ranges. After the first round, every profile cites the
collective-baseline decision plus an own-worker and peer result from the latest
round. Profiles re-center around that incumbent rather than forcing its settings
back into old ranges. The team unanimously reviews distinct improvement proposals. These
search thresholds never relax the shared hardware acceptance targets.
After each round every result, including native failures, is posted to the shared
broadcast. At stage end a compact `stage-evidence-SHA.json` captures every attempted
configuration, collective base, changes, goal, profile, assessment, experiment idea, measurement, violation and
diagnostic excerpt, with compact native artifact references. All three Lunas validate
the same file hash, then Sol validates it and their reviews. Only four explicit
approvals promote it to reusable `validated_stage_evidence` in the source of truth.
Rejection, tampering or exhausted review budget retains an incomplete draft.
Raw tool reports and model calls remain audit records, not approved planning evidence.
If the final three-review batch exceeds available admission headroom, reviews run
one at a time under the same caps; already-paid requests are never repeated.
An invalid initial Sol assignment gets one targeted correction listing all detected
text and profile errors, within the same budget. Two targeted proposal corrections are allowed per round.
Only invalid or challenged owners revise;
valid distinct peer proposals remain reserved, and every peer votes again on the
complete set. Continued dissent spends no native trials
and returns the evidence for validation. After promotion the Luna workers are
revoked, then Sol selects a checkpoint and writes `next-run.json`, or records an
upstream plan. This plan cites the approved evidence and includes three new search
profiles. Later assignments automatically receive verified, project-matching
evidence and its plans. Sol never infers closure from consensus.
Ballot rationales are requested in 360 characters for brevity; valid text up to
1200 characters is retained without discarding the substantive vote.

The dedicated [AES team configuration](fixtures/aes/cooperative.json) allows nine
native stage attempts and a shared 192,000-token/48-call pool, including Sol and
peer reviews and nine collective-baseline votes (33 calls on the normal path).
Reply allowances are 4,800 for Sol and 3,200 for Luna. The single-agent
configuration remains at 96,000 tokens. Trial
timeouts remain 900 seconds. Team worker contexts allow 32 KB for shared results
and proposals by default; single-worker contexts remain at 16 KB. Budgets never reset per worker or round, and a
complete three-worker batch must fit before it starts.

```bash
rtk proxy .venv/bin/python -m openroad_agent baseline --project fixtures/aes/cooperative.json --state .dv-platform/aes-team
rtk proxy .venv/bin/python -m openroad_agent cooperate --project fixtures/aes/cooperative.json --state .dv-platform/aes-team --baseline RUN_ID --stage placement --env-file .env
```

`team.json` records the three workers, broadcasts, ballots, common trends, nine
trial reports, evidence validation state, next-run plan and Sol's selection. `stage_complete` means the assigned-stage
experiment finished; `stage_goal_failures` and `complete_asic_flow: false` keep
its limits explicit. This command does not run the downstream ASIC flow or an
upstream reassignment automatically. Those instructions remain in the result.

## Retained installations

- SKY130 PDK: `.dv-platform/sky130/pdk/sky130A/`
- Native SDK/dependencies and provenance: `.dv-platform/sky130/`
- Retained OpenROAD/Nangate45 assets: `.dv-platform/openroad-live/fixture/`
- Pinned upstream flow-tool snapshot: `.dv-platform/orfs-autotuner-pinned/`
- OpenROAD launcher: `/home/varrahan/.local/bin/openroad`
- OpenSTA: `/usr/local/bin/sta`; Yosys: `/usr/bin/yosys`

The SDK includes Magic, KLayout, Netgen and local runtime dependencies. Keep its
absolute-path installation in place. The workspace graph and RTK/Headroom
integration are retained.
