# OpenROAD agent contract

One reasoning manager plans a run using a traversable, content-addressed graph of
the project's requirements, documentation, Python/Tcl code, design inputs, PDK
files, tool identities, checkpoints and past observations. A separate, cheaper
worker executes the plan and chooses supported stage parameters. Worker context
and output budgets are smaller than the manager's. Workers use medium reasoning
effort and a 1600-token output allowance; the manager uses high effort and 2400
tokens. Workers diagnose timing and physical failures and choose local repairs.
Only the manager may rewind to an earlier stage or start a fresh physical flow.

Workers can request deterministic parametric relocations of existing instances.
Macro relocation belongs to floorplan and requires exact names in the immutable
project `relocatable_macros` allowlist; fixed status is preserved. Standard cells
relocate at placement/CTS, protecting fixed, dont-touch, physical-only and post-CTS
clock-connected instances. Requests contain 1-8 explicit lower-left positions and
orientations, a maximum per-axis displacement of 0.1-100 microns, and macro halo
0-20 microns (zero for cells). Data is encoded separately from the fixed Tcl.
Native checks enforce core bounds, regions, blockages, macro halos, master symmetry,
manufacturing grid, legalization, unchanged cell masters/logical connectivity and
bounded collateral motion. Macro moves rebuild PDN and check power connectivity.
Illegal/no-op trials remain measured failures on isolated branches, without
modifying accepted checkpoints. Resulting geometry, requests and placement diffs
are hashed and bound to the existing three-worker/Sol evidence gate. Geometry
profiles may use move_limit_um and floorplan halo_um; they never relax acceptance
targets. Macro floorplan success does not establish downstream timing closure.

The default manager is GPT Sol 6.1 (`gpt-6.1-sol`) and workers use GPT6 Luna
(`gpt-6-luna`). LiteLLM Router maps these role aliases to developer-supplied APIs
or compatible agent endpoints using `models.model_list`. Each route can use its
own provider, endpoint and environment-based credentials. Developer route/model
choices do not change the physical-design input identity. The graph records the
route configuration hash, role aliases, provider model IDs and LiteLLM version.
The host keeps its generation limits, JSON contract and one-attempt policy;
automatic router/provider retries and fallbacks cannot silently spend extra calls.

Each floorplan, placement, CTS, global-route and detailed-route invocation ends
at a measured checkpoint. A worker gets `limits.worker_trials` attempts on one
stage, including its initial run: default 3, integer range 1–10. An unsuccessful
native invocation or an unmet timing/area/routing target consumes a trial. The
worker can retry that stage or incrementally repair its available checkpoint.
It cannot execute upstream work without the manager's decision. Successful
stage goals return to the manager; unresolved issues automatically escalate at
the trial limit. A worker may alert earlier if the evidence rules out useful
local repairs. No next stage starts until the manager accepts an intermediate
result or requests another strategy; final timing gates cannot be waived.
An acceptance hands the worker its next-stage assignment and the manager's
reason, superseding instructions about the completed stage.

Between trials the worker receives compact native warnings/utilization details,
parameter changes, measured slack/TNS/area deltas and its previous assessment.
Failed or incomplete native measurements never produce inferred timing deltas.
Before another run/repair or an early escalation, the same worker decision must
include `assessment: {report, observation, hypothesis, expected_effect}`. The
report must reference the latest trial; each summary field is nonempty and at
most 400 characters. This is a concise decision summary, not a separate model
call. The initial trial and graph inspection requests omit this field.
The graph links each assessment to its evidence, proposed configuration and
resulting trial, and passes the assessments to the manager on stage review.
Missing/stale assessments and identical full-stage configurations already tried
under the assignment escalate without executing another native trial. The
worker can choose only the assigned stage's exposed parameters or supported
checkpoint repairs; upstream changes still require the manager.

The escalation links all trials, parameters, input/checkpoint identities,
measurements, remaining issues and log artifacts. The manager uses those issues
to revise an upstream stage or replace the worker and start a fresh flow branch
at floorplan. A revision can retain an earlier placement/CTS checkpoint for local
repair, while invalidating its descendants. Replacement first records all
rejected trial evidence and the manager's explanation, revokes that worker,
invalidates descendants and starts a fresh worker with the failure evidence.
An observation applies under its recorded conditions, not as a universal ban.

## Cooperative assigned-stage experiment

The `cooperate` command keeps three Luna worker identities for three synchronized
rounds on one assigned floorplan, placement or CTS stage. Each worker proposes
one improvement per round to the same shared incumbent, preserving immutable
upstream lineage. After each round all three workers vote for the best measured
candidate and brainstorm changes to it before proposals resume. Ranking prefers
native success, fewer hold/area guard violations, higher setup slack, higher TNS
and lower area; exact ties retain the incumbent. A worse round cannot replace it.
Failed/incomplete reports cannot win. Missing timing is never inferred as zero
slack. Models reason
in parallel through LiteLLM; only network transport leaves the coordinator thread.
Batch admission reserves every requested worker and manager review headroom
before any request is sent. Corrections target only invalid or challenged owners;
valid distinct proposals remain reserved and all three peers review the complete
set again. SQLite writes and accounting stay on the coordinator
thread; every response is audited even if another peer fails.

Three distinct concrete parameter/repair configurations and distinct ideas must
receive explicit approval from every worker before a native round. Semantic idea
diversity is also reviewed by the peers. There are at most two targeted proposal correction exchanges;
unresolved disagreement escalates with no unapproved native execution. Repair
sources must be the selected collective incumbent, a successful same-stage report with verified artifact
hashes and the same accepted upstream lineage. Changing an upstream stage remains
Sol's decision. Native execution is serial in isolated output folders; a failed
branch cannot invalidate the shared seed or another worker's trial.

Each worker has distinct, host-validated stage-control threshold ranges and a
distinct set of 2-3 idea foci. Sol supplies initial profiles. Later proposals must
name the preceding collective-baseline consensus and cite 2-3 latest-round reports including
their own worker and a peer. Candidate parameters must fit the profile, and all
three peers approve its continuation or adaptation. Search ranges never change
immutable timing, area or routing acceptance targets.
Profiles are distinct ways to improve the collective goal, not independent area
or hold trajectories. Every proposal binds its base report and primary goal; full
parameter runs inherit unchanged incumbent settings and rerun from the fixed
accepted predecessor. Repairs fork the incumbent ODB/SDC. Trial and proposal graph
edges preserve that derivation. Sol may retain the original baseline if every
measured trial regresses. Ballot reasons retain valid text up to 1200 characters;
the prompt's 360-character request is a brevity hint, not the hard bound.

Every round produces a shared broadcast of all measured results, parameters,
ideas and compact diagnostics. Trends need evidence from at least two different
workers and unanimous endorsement to be called common. A baseline may be a third
evidence reference but never counts as a worker. Missing measurements never
count as improvement. Every stage creates an immutable, canonical JSON evidence
file capped at 24 KB for validation, preserving every trial including failures,
collective bases, selection receipts, changes, goals, profiles, parameters,
assessments, ideas, measurements, violations and diagnostic
excerpts. Compact ODB/SDC paths and hashes and a full artifact-manifest digest bind
native outputs; full logs remain reachable through report and proposal IDs.
The three final peer reviews approve that exact file hash; Sol then
validates the same packet and peer receipts. Only unanimous approval creates a
trusted `validated_stage_evidence` node. Model-call identities, file hashes,
canonical graph records and referenced native artifacts are checked before
promotion and future retrieval. Raw audit nodes and rejected drafts are never
auto-loaded as approved evidence. A rejection, malformed/stale approval, changed
artifact or insufficient budget retains an incomplete draft; there is no fallback
that plans from unapproved reports. Sol's validation reserves one final planning
call, and peer validation reserves both Sol calls within the shared caps.
Final peer review may serialize after an atomic batch-admission rejection, with
the same packet and caps. A paid request is never retried by that fallback.

After promotion, all three workers are revoked before Sol's planning request.
Sol's next multicandidate plan cites that approved node and supplies stage,
parameters, instructions and three distinct profiles in `next-run.json`. New
assignments receive only verified project-matching approved evidence and plans.
Sol can select any successful branch result,
including one from an earlier round, after lineage/hash/parameter validation.
Detailed-route final gates remain mandatory for complete-flow claims.

The cooperative AES configuration uses a nine-native-trial stage cap and a shared
192000-token/48-call model pool, with per-reply allowances of 4800 for Sol and 3200
for Luna. The single-worker configuration keeps its 96000-token pool and
2400/1600-token reply allowances. A complete three-worker batch must fit both
budgets before execution.
`stage_complete` denotes completion of this experiment only, not ASIC closure;
its selected metrics, unmet stage goals and next assignment are explicit in
`team.json`. Upstream/downstream assignments are retained, not automatically run
by this single-stage command. A new experiment still requires a completed native
baseline with identical source, native inputs and tool identities.

The host enforces stage dependencies, parameter bounds, input identities, model
and process budgets, cancellation, checkpoint validity and final measurement
gates. Models cannot execute arbitrary shell/Tcl or change RTL, SDC, tools, PDK
files, targets or budgets during optimization. A changed floorplan reexecutes
placement and every later stage; a placement change reexecutes CTS and routing.
Each worker request reserves call/token headroom for one manager review. A local
trial counter resets after a manager decision, but global native/model limits
cover every revision and fresh flow branch. Resource exhaustion or a manager
stop preserves an `incomplete` run, accepted checkpoints, failed trials and unmet
targets; it never claims closure. The CLI returns 2 for this retained incomplete
state. There is no automatic budget increase or process resume command.

Before optimization a fixed-parameter native baseline must finish all five stages
with hashed inputs, scripts, tools and outputs. A baseline can miss a timing
target; that miss remains visible. Optimization must use the same input identity
and may only claim success when extracted final timing, cell area, routing
completion and routing DRC measurements satisfy the configured targets.

## Initial reproducible experiment

This is a new 16-bit synchronous counter with enable and synchronous reset,
mapped by Yosys to the retained Nangate45 typical library. The clock is 2 ns;
input/output delays are 0.2 ns, uncertainty is 0.05 ns and output load is 0.005 pF.
Targets are setup/hold slack >= 0 ns, cell area <= 1000 um², complete routing and
zero detailed-router DRCs. OpenROAD uses one thread through global routing and
four for detailed routing; OpenSTA stays at one thread. Detailed routing reuses
the pin access stored by global routing. Fixed settings make the native baseline
reproducible on the retained tool installation. These are harness
requirements, not a user design's ASIC requirements.

This flow is an orchestration experiment. It does not establish foundry signoff,
multi-corner closure, DRC/LVS/antenna qualification, IR/EM, silicon correctness or
SKY130 readiness. The retained SKY130 installation stays untouched. A real design
needs its own input manifest, constraints, technology recipe and qualification.

## Supported native decisions

- Floorplan core size: 40–400 um (square core, fixed 10 um margin).
- Global placement density: 0.30–0.80; detailed-placement padding: 0–4 sites.
- Timing-driven placement, electrical repair, setup repair and hold repair.
  OpenROAD performs gate sizing, buffering and cell moves within these commands.
- A local `repair` action loads a successful placement or CTS checkpoint and
  performs only selected repairs plus legalization. Placement supports buffer
  removal, electrical repair and setup repair; CTS supports electrical, setup
  and hold repair. It does not repeat global placement or clock-tree synthesis.
  Changed stage parameters require a full stage run. Each repair has its own
  measured report and input-checkpoint link, consumes one local trial, and
  invalidates dependent checkpoints before execution. The manager reviews the
  trial batch on success or escalation.
- Retry a stage from its predecessor or rewind upstream; downstream artifacts
  from the superseded branch cannot be reused.

OpenROAD command references: [placement](https://openroad.readthedocs.io/en/latest/main/openroad/gpl/README.html)
and [resizer](https://openroad.readthedocs.io/en/latest/main/openroad/rsz/README.html).
The installed executable, rather than changing online documentation, determines
the actual supported commands; native baseline execution verifies that contract.
