# M1 benchmark protocol

> **Historical protocol:** the active plan is the
> [bounded AES/Matrix development loop](development/README.md). The old ten-design
> comparison is finished and its raw evidence was deleted at the user's request.
> Do not restart the commands or retention policy below as the default development loop.

M1 is active. Establish reproducible implementation baselines and the physical evidence needed
by the deterministic repair solver in the [roadmap](roadmap.md). Customer discovery, licensing
review, and manufacturing feasibility are outside this window.

The first implementation batch contains two development fixtures. Ten complete blocks now
pass functional admission; six of the seven development projects are prepared, while AES
decryption retains a strict lowering failure. Held-out physical evaluation and the AutoTuner
comparison remain pending. The bounded failing-net exporter is implemented below.

The [next engineering window](closure-signoff-comparisons.md) records the electrical and
sign-off gaps, fresh development trials, and pinned prospective held-out source reservations.

The local batch `m1-baselines-20261119` completed source simulation, technology mapping,
routing, and nine-view timing replay for both fixtures. The source preparation record is
`.dv-platform/m1-baselines-20261119/preparation.json`. The initial measurements are:

| Case | Setup slack ns | Hold slack ns | Capacitance margin percent | Slew margin percent | Routing DRC findings |
| --- | --- | --- | --- | --- | --- |
| AES | 88.469399 | 0.221412 | -18.680510 | -47.822177 | 0 |
| Matrix | 78.473619 | 0.106351 | 6.522728 | -15.391547 | 0 |

These are unchanged provisional-constraint measurements, not frequency or sign-off claims.
AES completed both full equivalence stages, Magic/KLayout DRC, LVS and ERC; timing and Magic
antenna fail, while density and power/owner requirements remain unknown. Both matrix equivalence
stages passed, covering all 257 output bits and 4,015 next-state bits. Source-to-mapped proof
required 642 unique cones; mapped-to-final required one. The proof artifacts and input identities
are verified in `matrix-equivalence-audit.json`. Matrix Magic/KLayout DRC, LVS and ERC pass.
Its timing, 75 Magic antenna findings, and 259 density findings fail under the original settings.
Both baseline qualification commands therefore exit unsuccessfully while retaining complete
native results. Requirements, activity, power-grid, IR-drop and EM remain unknown.

## Platform tracks

| Platform | Role | Repository status and next action |
| --- | --- | --- |
| SKY130 HD | Initial implementation and verification baseline | Existing pinned preparation and nine-view workflow; run AES and the complete matrix tile first. |
| Nangate45 | Synthetic regression control | Existing single-view GCD fixture; retain its original scope and constraints. |
| GF12LP | Manufacturing-capable process with demonstrated upstream OpenROAD implementation | Add a separate benchmark when the required technology assets and platform setup are available; no local GF12LP qualification is claimed. |
| ASAP7 | Predictive 7 nm implementation and analysis | Bring up the upstream research platform after the starter baseline is reproducible. |
| GT2N | 2 nm nanosheet research and implementation analysis | Bring up separately after ASAP7, including its width/Vt variants and backside-power assumptions. |

OpenROAD documents [OpenTitan physical implementation on GF12LP](https://openroad.readthedocs.io/en/latest/main/README.html#opentitan-soc-on-gf12lp-physical-design-and-optimization-using-openroad).
The upstream flow includes [ASAP7](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/master/flow/platforms/asap7)
and [GT2N](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/master/flow/platforms/gt2n).
GT2N's [platform notes](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/blob/master/flow/platforms/gt2n/README.md)
describe nanosheet-width/Vt choices, backside power, and LEF/GDS corrections relevant to bring-up.
Pin actual revisions before executing either research platform.

Evaluate changes within each platform. Do not rank algorithms by comparing raw area, delay,
or power between nodes. Predictive-node results describe implementation under those models;
they do not establish manufacturing readiness. The current v2 validation and release path is
SKY130-specific and must not silently accept other technologies under SKY130 labels.

## Starter fixtures and fixed assumptions

| Case | Top and scope | Source check | Optimization direction |
| --- | --- | --- | --- |
| AES | `aes_cipher_top`, complete pinned encryption block | Three known-answer vectors | Setup margin and electrical repair under fixed timing constraints. |
| Matrix | `tpu`, complete 8×8 INT8/INT32 tile | Four tiles and all 256 scalar results | Area under fixed timing and electrical requirements. |

Use the existing [AES preparation](../scripts/qualification/aes.py),
[matrix preparation](../scripts/qualification/tpu.py), and
[shared benchmark strategy](../scripts/qualification/benchmark.py). Preserve upstream source
hashes, parameters, ports, state, and cycle behavior. Keep both fixtures in the development
set; reserve independently sourced designs for held-out evaluation.

Fresh preparation currently uses the existing provisional 100 ns clock, 35% utilization,
0.3 routing-capacity adjustment, and the pinned SKY130 HD libraries and extraction rules.
Keep every SDC command and all nine PVT/RC timing views identical within a comparison.
Do not substitute the historical 750 micrometre qualification floorplan or another hand-repaired
flow for a fresh baseline. Treat a changed floorplan or strategy as a separate experimental group.

Preparation runs source simulation, RTL lowering, and technology mapping with the existing
4096 MiB address-space limit. That limit applies to the bounded synthesis processes; it is
not an aggregate RAM reservation for later concurrent verification. Native receipt and log
files remain beside their outputs. Preparation makes no model calls.

## Prepare the first batch

With the existing provisioned toolchain, run:

```bash
rtk proxy .dv-platform/sky130/tools/run uv run python -m scripts.qualification.aes --output .dv-platform/m1-baselines-20261119/aes
rtk proxy .dv-platform/sky130/tools/run uv run python -m scripts.qualification.tpu --output .dv-platform/m1-baselines-20261119/matrix
```

Each output directory must be fresh. Use a new batch directory for subsequent executions;
the preparation scripts reject existing case directories. They produce `rtl-project.json`,
`physical/project.json`, source snapshots, simulation results, mapped netlists, and native receipts.

Before implementation, validate both generated projects using the existing project loaders
and record hashes of the manifests and every declared input. Retain executable fingerprints,
technology locks, generated scripts, and the exact benchmark strategy. A source, constraint,
tool, or library change starts a new comparison group.

## Execute and compare

Use the existing [physical runner](../src/dv_platform/enterprise/physical_design.py) for
measurement without AI, and the [qualification workflow](sky130-signoff.md#native-tool-smoke-and-full-qualification)
for complete applicable verification. Full qualification commands for this batch are:

```bash
rtk proxy .dv-platform/sky130/tools/run uv run python -m scripts.qualification.sky130 qualify --project .dv-platform/m1-baselines-20261119/aes/physical/project.json --output .dv-platform/m1-baselines-20261119/aes-qualification
rtk proxy .dv-platform/sky130/tools/run uv run python -m scripts.qualification.sky130 qualify --project .dv-platform/m1-baselines-20261119/matrix/physical/project.json --output .dv-platform/m1-baselines-20261119/matrix-qualification
```

Keep `--tool-smoke` and `--live-ai` off for these baseline qualifications. The qualification
wrapper supplies its existing fixture-scoped execution credentials; it does not issue
production approvals. Fresh default floorplans can fail density or electrical checks.
Keep those results as failures or unknowns; do not relax the constraints to turn them into passes.

First reproduce the unchanged flow. Then compare the current bounded agent and OpenROAD
AutoTuner using the same inputs and scoring. The pinned upstream controller now has a guarded
local adapter; its controls pass, but the complete ASIC comparison remains open. Keep all SDC
tuning dimensions fixed. The development native resizer control replays 27 source-load samples
across all nine views and repairs SS/TT/FF scenes. With route-guide initialization before
antenna repair, its complete native qualification closes AES with complete proofs and no
verification regression. The shared repair flow now uses that validated routing fix.
Native operational controls and the final comparison freeze remain open. This result does
not establish an algorithmic advantage.

Before optimization comparisons, freeze an explicit total compute/time budget, per-process
memory/time limits, thread count, allowed candidate count, and seed list. Retain the current
one-to-three candidate bound until a separately validated change introduces another budget.
Repeat stochastic methods with three fixed seeds and independently repeat accepted
deterministic results. Include proof, routing, extraction, and verification in runtime accounting.
The [protocol verifier](../scripts/qualification/comparison_protocol.py),
[serial execution harness](../scripts/qualification/comparison.py) and
[independent report](../scripts/qualification/comparison_report.py) implement the source,
resource and acceptance boundaries. Their development controls retain an electrically closed
GCD baseline as failed because its source-equivalence proof is incomplete. Native operational
controls must finish before the held-out evaluation freeze.

The protocol pins the complete project source, both Python interpreters, controller archives,
environment locks, native tools and technology. A successful phase must fit its declared wall/
CPU budget including startup, supervision and phase dispatch. The live supervisor bounds the
workload; the caller checks the complete phase cost again before accepting it. The report
keeps workload cost and supervision overhead visible and avoids counting dispatch CPU twice
in the total. Shared common costs are charged to every logical run; actual compute counts
each executed common phase once. Installation, engineer time and GPU use remain unmeasured.

An accepted deterministic result must independently regenerate the common baseline and
repeat the repair, reproducing routed ODB, DEF, netlist, scenario metrics and verification
statuses/findings. Its first execution supplies the headline time; repeats remain included
in actual compute. AutoTuner uses all three declared seeds, requires every seed to close,
and reports the median of their end-to-end times. A missing seed or failed repeat cannot
count as a successful case. Unsupported and failed cases stay in the full ten-block denominator.

The precise adoption rule is frozen before held-out work: custom repair must have no lower
qualified closure rate than any reference across the complete corpus, plus either two
held-out recoveries where every reference fails, or at least 25 percent lower median time
on matched held-out failures. Time comparisons use baseline-unclosed cases jointly closed
by custom repair and the reference, with identical case sets for each ratio. A native joint
population is required; AutoTuner must also meet the time-improvement threshold where joint
successes exist. Closed baselines exercise the universal no-op rule and do not establish a
repair speed advantage. Partial evaluations produce no adoption decision.

For each attempt, retain:

- Input/project, workflow, technology, executable, and generated-script hashes; strategy,
  candidate settings, seed, resource limits, and native receipts.
- Status, selected candidate, reason for stopping, all required scenario results, setup/hold
  slack, electrical margins, routed area, DRC and antenna findings, and proof outcomes.
- Elapsed time, CPU/GPU usage, peak memory, model calls/cost, and manual interventions.
  If a quantity was not captured, report it as unavailable rather than inferring it from a
  successful native exit or reusing a measurement from another execution.
- Workload and activity coverage for power estimates. Known-answer stimulus and vectorless
  estimates remain distinct from representative mission power.

Count every failed, timed-out, unsupported, or interrupted attempt in the comparison. Report
closure rate within budget and absolute timing changes. Never convert percentage slack gains
into a frequency claim. Retain the original acceptance rules and all applicable proof obligations.

## Physical evidence export and completion gate

The [export command](../scripts/qualification/physical_evidence.py) now replays every electrical
violation in both OpenROAD and standalone OpenSTA, binds the snapshot and artifacts by hash,
and queries per-pin capacitance and setup slack after native required-time propagation.
A separate OpenROAD process checks connectivity, pin coordinates, buffer dimensions, and every
exported placement gap against the routed database. Unknown setup slack remains unknown.

```bash
rtk proxy .dv-platform/sky130/tools/run uv run python -m scripts.qualification.physical_evidence --project /path/to/project.json --analysis /path/to/measured/analysis.json --output /path/to/fresh/export
```

Accepted local exports are `aes-evidence-v3/evidence.json` and `matrix-evidence/evidence.json`
under `.dv-platform/m1-baselines-20261119/`. They contain 3 and 8 eligible nets, respectively,
with 1,730 and 3,522 scenario-specific violations and 13,640 and 57,181 placement gaps.
The earlier AES exports remain rejected controls, recorded in `export-rejection-controls.json`.
Exports examine at most the sixteen worst violating nets, reject unsupported multi-driver or
port-connected nets, and support the current single-height SKY130 core rows without placement regions.

The initial [deterministic planner](../src/dv_platform/enterprise/electrical_repair.py) now
constructs two load-balanced spatial branches, ranks legal sites using load and relative timing
criticality, and emits at most three drive-strength candidates without a model call. The
[native project builder](../src/dv_platform/enterprise/buffer_candidate.py) inserts those
buffers into a copy, checks every unrelated instance/connection, and uses fresh routing and
extraction. The [qualification runner](../scripts/qualification/electrical_repair.py) requires
full equivalence, unchanged source/constraint inputs, and no measured or verification regressions
before selection. A completed native assessment selected the `buf_12` trial as a measured
improvement against those unchanged gates. That initial batch did not achieve electrical closure.
The [follow-on development window](closure-signoff-comparisons.md#automated-repair-and-comparison-preparation)
now automatically closes AES in two additional native candidates under the original constraints,
with complete proofs and no verification regressions. Antenna/density verification and the larger
benchmark qualification continue; no manufacturing approval is claimed.

All three strengths have completed routed nine-view measurement on the frozen AES checkpoint:

| Trial | Worst slew margin | Worst capacitance margin | Current assessment |
| --- | ---: | ---: | --- |
| Unchanged baseline | −47.822177% | −18.680510% | Reference; electrical closure fails. |
| Two `buf_16` branches | −18.570756% | −18.680661% | Reject: capacitance regresses. Native checks completed; a relative-path wrapper failure was assessed separately without rerouting. |
| Two `buf_12` branches | −18.570756% | −18.680460% | Selected measured improvement: no physical or verification regressions. |
| Two `buf_8` branches | −18.570756% | −18.680670% | Reject: capacitance regresses. Native assessment completed without verification regressions. |

Complete source-to-mapped and mapped-to-final equivalence passed for these trials. A separate
wrong-connection control changes only `dvp_buffer_0/A` to the primary input `text_in[0]` and
produced a native Yosys SAT counterexample. Its models, assertion diagnostic, and receipt are
bound in `buffer-wrong-signal-control/control.json`. The earlier tie-low control was interrupted
after falling back to clock-event proof and remains inconclusive. Neither outcome is inferred
from a tool timeout or setup error. Local progress is recorded in
`.dv-platform/m1-baselines-20261119/electrical-repair-concept-progress.json`.
A separate native application control assigns both buffers to the same site. OpenROAD rejects
the overlap before publishing a modified checkpoint; its unchanged inputs and native failure
are bound in `buffer-overlap-native-control/control.json`.

The selected trial has zero Magic/KLayout DRC findings and passing LVS/ERC. Its 256 Magic
antenna findings match the baseline, while density, activity, power-grid, IR-drop, EM, and
approved requirements remain unknown. Thus the full qualification command still exits as a
failure. The improvement decision is bound to the verified baseline/export/release hashes in
`buffer-12-selection.json`; it records the first execution. The independent replay reproduced
all reported metrics in all nine views and produced identical routed ODB and logical netlist
hashes, recorded in `buffer-12-repeat-measurement.json`. Its completed native assessment is
recorded in `buffer-12-repeat-assessment.json`: check statuses and finding counts match the
first trial, with no verification regressions. No held-out adoption gate is claimed.
The bounded three-candidate assessment is recorded in `buffer-concept-selection.json`.
The matrix baseline's native assessment is complete, including the reported antenna and density failures.
The independent regeneration and full replay of the selected 12× candidate completed under
`buffer-12-repeat-plan.json`; it repeats an existing candidate without adding a search choice.

Run the bounded concept against a completed, matching baseline qualification and a fresh directory:

```bash
rtk proxy .dv-platform/sky130/tools/run uv run python -m scripts.qualification.electrical_repair --evidence /path/to/export/evidence.json --baseline-qualification /path/to/baseline/evidence.json --output /path/to/fresh/repair --max-candidates 3
```

The runner rejects mismatched exports and incomplete baseline equivalence before native work.
It checks the prepared and measured candidate against the run's frozen evidence, solver identity,
and exact proposal, so an input or algorithm change between iterations cannot enter the same run.
It retains rejected attempts, compares each candidate with the incumbent, and returns a nonzero
exit when none improves the original requirements. It can select an improvement while electrical
closure remains incomplete; the selection does not grant sign-off approval.

The complete CLI was also executed with `--max-candidates 2`. It exited successfully after
rejecting the 16× trial and selecting 12×. `native-cli-audit.json` verifies both native releases,
the frozen proposals, unchanged sources/constraints, and the recorded selection decisions.
The selected result reproduces every prior nine-view metric and the exact routed ODB/netlist.
The default budget remains three; this verification adds two retained native executions of
existing candidates, without establishing a held-out algorithmic advantage.

The completed starter batch and initial concept are consolidated in
`.dv-platform/m1-baselines-20261119/initial-concept-result.json`. It retains failed/unknown
checks, all candidate decisions and controls, independent replay, source identities, and
captured resource records. Older repository archives still have missing local artifacts;
the current batch's releases and evidence are verified separately.

After baseline execution, export a bounded failing-net record tied to the exact routed
checkpoint and relevant scenario evidence IDs. Include driver/sink identities, connectivity,
cell types, coordinates and units, load, transition, timing criticality, and available legal
buffer sites. Use native database information; missing source correspondence stays unknown.
Check the export independently against that same database before using it to generate repairs.

M1 completes when both starter baselines are independently reproducible, the larger corpus and
held-out split are frozen, the comparison budgets and AutoTuner path are operational, and the
failing-net export passes its native consistency checks. Source simulation and mapping alone
complete the preparation step, not M1, timing closure, equivalence, or sign-off.
