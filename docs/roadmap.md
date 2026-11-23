# ASIC optimization roadmap

> **Current scope, 2026-11-22:** return to the
> [bounded AES/Matrix development loop](development/README.md). Historical raw
> evidence was deleted at the user's request. The milestones and execution
> history below describe the previous plan; M3/sign-off/archive work no longer
> gates algorithm development. Historical numbers are not current qualification claims.

Build an ASIC optimizer with custom physical-repair and synthesis
algorithms, reproducible measurements, and complete equivalence checks. Keep OpenROAD/OpenSTA
as the implementation and timing backend, with Yosys/ABC and the existing layout-verification
tools. The immediate scope is digital-block optimization and research benchmarks.

The milestone schedule is proposed; the status below records the delivered starter work. Estimates
assume two dedicated engineers covering physical design and compiler/formal work. Gates
determine progress; elapsed time does not establish readiness.

**Active work: M2 development verification. M1 comparisons are complete.** Customer discovery,
commercial pilots, and licensing review are deferred and do not gate engineering work.
Manufacturing feasibility is not an upfront milestone. Production qualification remains
separate from optimization. The [M1 benchmark protocol](benchmark-protocol.md) defines the first batch.

| Milestone | Current state | Next gate |
| --- | --- | --- |
| M1 comparisons | Complete; custom repair fails adoption | Retain the full ten-design result and native baseline. |
| M2 repair and verification | In progress | Complete AES and Matrix physical verification, fresh nine-view timing and complete proofs under the original 100 ns constraints. |
| M3 reproducible release | Open | Install on a clean supported host and independently reproduce the retained current evidence; keep the missing historical archive explicit. |
| M4 custom synthesis | Deferred until M3 | Measure one bounded Yosys transformation against routed results and full equivalence. |
| M5 placement engines | Deferred until M3 | Evaluate Electron or DREAMPlace through routing and verification within a frozen comparison. |

The AES/matrix starter measurements, native assessments, and checked physical exports are complete.
The initial M2 buffering concept has selected one native measured AES improvement through the
complete repair CLI. Independent replay reproduces the exact routed checkpoint, netlist, and
all nine-view metrics, with complete equivalence and no verification regressions. A subsequent
engineer-guided four-driver resize and local 2× buffer closes all nine original electrical/timing
views, passes complete equivalence, DRC, LVS and ERC, and repeats with identical metrics,
routed ODB and netlist. The follow-on deterministic runner now selects those operations in two
native candidates without an operator choice between them, reproducing the closed margins
and passing complete proofs, DRC, LVS and ERC. A separate twelve-diode engineering trial
eliminates the AES antenna findings and passes eight native gates; density remains open.
The same deterministic solver now closes the complete matrix tile in one eight-net,
sixteen-buffer candidate, with complete source/final proofs and no verification regression.
Matrix's independent regeneration and complete native replay reproduce the exact routed
checkpoint, netlist, DEF and all nine-view metrics. It retains 75 antenna and 259 density findings.
The frozen held-out physical evaluation and AutoTuner comparison are now complete and
independently replayed. Native repair closes 3/10 designs, custom repair 2/10, AutoTuner
2/10 and model-off 1/10. Custom repair has no unique held-out recovery and fails the M2
adoption gate. These results do not establish production readiness.

The next engineering work is tracked in
[electrical closure, sign-off, and held-out comparisons](closure-signoff-comparisons.md):
retain the current 100 ns constraints and finish development verification after the
completed budget-controlled evaluation. Antenna/density and power analysis remain separate engineering
work. Ten complete blocks
have passed functional admission: seven development blocks and reserved SHA-256, UART and SPI
blocks. Six development projects are prepared; AES decryption fails strict memory lowering
and remains in the corpus with that failure. All three held-out physical outcomes are now retained.
The resource supervisor and guarded upstream AutoTuner controller are tested. Native resizer
controls now repair SS/TT/FF scenes. A development native ECO passes source-load replay,
complete proofs, DRC, LVS and ERC, and closes all nine electrical/timing views. Its route-guide
initialization fix is now shared by buffer, resize and native repair. Its generated commands
match the fully qualified development variant.
The separate AES 750 micrometre fill experiment passes density, KLayout DRC and physical
PG connectivity, but fresh native checkpoint DRC reports 167 findings. Its rerouted revision
retains two router DRC, six Magic DRC, seven KLayout DRC and seven antenna findings, and fails
LVS. Independent saved-mask checks find 15 external signal ports connected to supplies before
ground-fill growth and 14 in the filled layout, versus zero in the qualified original. Repair
the expanded supply source before regenerating fill. Neither revision completes engineering
closure. GCD passes nine-view electrical/
timing checks and final equivalence, but its source proof fails. The earlier both-proofs-pass
status was incorrect; the verified retained release and a fresh control reproduce that failure.
PicoRV32 retains a native routing failure. RV32I remains unproven after an 8192 MiB proof replay;
Mock ALU's replay at the same proof bound completes with 64 source-equivalence cells unproven
and final equivalence passed. The serial equal-budget harness, frozen-protocol guards and
independent full-corpus reporter are implemented. The reporter rechecks complete proofs,
artifact identities, phase budgets, all three tuner seeds and deterministic repeats before
scoring. Native operational controls have passed, the evaluation protocol is frozen, and the
serial ten-block comparison has started with AES.
The fresh canonical AES baseline passes both complete proofs, DRC, LVS and ERC; its original
electrical violations remain. Its independent rerun reproduces the exact native geometry,
nine-view metrics and gate statuses. The tuner-interpreter startup mismatch is fixed. In the
development control, the first real native tuner candidate completes full proofs, DRC, LVS
and ERC with 45 calibrated source-load comparisons across all nine views. Its second, 30/30
candidate closes all nine
electrical/timing views and passes complete proofs, DRC, LVS and ERC. Independent release,
source-load and selection replay pass; antenna remains failed and density unknown.
No paid model API is required.

Within the frozen comparison, native AES repair has independently reproduced closure with
complete proofs, DRC, LVS and ERC. The first two custom candidates pass those verification
checks but are rejected under the original per-view electrical regression rules. The third
candidate is selected as a partial improvement; capacitance and slew still fail after the
three-candidate budget. The custom arm's full qualification, selection history, resource
budget and cleanup are independently verified. Real AutoTuner seed 1 closes all nine views
in two native trials, selecting 30/20 margins. Its complete qualification, selection history,
score, early stop, whole-seed budget and cleanup are independently verified. Seed 7 also
closes in two trials with 30/30 margins, passes the same complete audit, and exactly matches
the qualified native reference's geometry, metrics and gates. Seed 42's final trial passes
all nine electrical/timing views and complete proofs, DRC, LVS and ERC, but increases antenna
findings from the selected incumbent's 133 to 147. The original regression rules reject it;
the retained second trial still fails capacitance. The complete three-trial execution, decisions,
budget and cleanup pass independent audit. AutoTuner closes two of three seeds, so its AES arm
does not meet the frozen all-seed closure gate. The complete AES comparison and required native
repeat are independently verified. Fresh AES decryption lowering and GCD source-proof failures
remain in the corpus with all arms blocked. Matrix's common phase has independently verified
both complete proofs: 257 output bits and 4,015 matched next-state bits, with 642 source cones
and one final cone. Its complete common-phase and model-off qualification, resource accounting
and terminal cleanup pass independent audit. KLayout/Magic DRC, LVS and ERC pass; the original
nine-view timing analysis still fails slow-corner slew, with 75 antenna and 259 density findings
retained. Model-off uses the unchanged common baseline. The first native repair phase is
selected as electrically closed: all 91 original checks across nine views pass without gap or
verification regressions. Complete source/final proofs, DRC, LVS and ERC pass, and the
whole-phase budget and cleanup are independently verified. Antenna/density counts remain
75/259. The fresh common run independently reproduces the exact routed ODB, DEF, netlist,
all nine-view metrics and verification outcomes. Both complete proofs, the full qualification,
resource accounting and terminal cleanup are independently verified. The independent native
repair replay now reproduces the exact repaired geometry and all nine-view metrics, with all
91 original checks passing. Both complete source/final proofs now pass independent audit.
Complete qualification, phase resources and terminal cleanup are now independently verified.
The native arm passes the frozen electrical closure and repeat gate, with identical
verification outcomes and the 75/259 antenna/density failures retained.
The first custom comparison candidate now passes independent raw analysis of all 91 original
checks across nine views, using sixteen buffers across eight nets and 2,029 sinks. Its frozen
plan, native application, original sources and constraints are verified. Both complete
source/final proofs now pass independent audit over all 257 outputs and 4,015 next-state bits,
including 3,912 retained proof artifacts and 643 native cone receipts. Fresh KLayout/Magic
DRC and LVS now pass independent artifact verification, with zero DRC violations and the
baseline's 75 antenna findings retained. The complete first custom phase now passes independent
qualification, original-budget and cleanup checks. All 91 original electrical/timing checks
pass; the controller selects its first candidate and stops. ERC passes, and density completes
with the baseline's 259 findings retained. The required independent custom repeat has started
from the second common baseline. Its routed ODB, DEF, netlist and all nine-view metrics now
match the first custom result under independent raw analysis audit. Complete repeat proofs,
now independently verified over all 257 outputs and 4,015 next-state bits, preserve the same
original, mapped and final netlist identities. All 3,912 proof artifacts and 643 native cone
receipts verify. Repeated KLayout DRC also independently passes with zero violations.
The complete custom arm now passes the frozen electrical closure and independent-repeat
gate. Both one-candidate repairs reproduce exact routed identities, all nine-view metrics
and verification outcomes, with complete proofs, DRC/LVS/ERC, immediate stopping, original
budgets and empty cleanup independently verified. Antenna/density remain at 75/259. The first
real Matrix AutoTuner seed now passes independent raw analysis of all 91 original checks
across nine views. Its 202 native artifacts, 18 timing receipts, 53 prepared/runtime inputs
and original source/constraints verify. Both complete proofs now independently verify all
257 outputs and 4,015 next-state bits, all 3,912 proof artifacts and 643 native cone receipts.
The complete first seed now passes independent qualification, including DRC/LVS/ERC,
upstream search/score replay, first-trial selection, immediate stopping and empty cleanup.
It uses 13,914.49 seconds wall time, 57,566.81 CPU seconds and 4,361,884 KiB peak memory,
within its original phase limits. Antenna/density remain at 75/259. Seed 7 now independently
passes all 91 original electrical/timing checks in nine views and both complete equivalence
proofs over 257 outputs and 4,015 next-state bits. All 3,912 proof artifacts and 643 native
cone receipts verify. The complete seed 7 phase now passes independent comparison
qualification: DRC/LVS/ERC, upstream search/score replay, first-trial selection, immediate
stopping, original resource limits and empty cleanup. It uses 12,094.57 seconds wall time,
48,010.22 CPU seconds and 4,360,284 KiB peak memory. Antenna/density retain 75/259 findings.
Seed 42 now passes complete independent comparison qualification in its initial 20/20
trial: all 91 original checks across nine views, both complete proofs, DRC/LVS/ERC,
upstream search/score replay, immediate stopping, original resource limits and empty
cleanup. It uses 10,469.88 seconds wall time, 39,800.52 CPU seconds and 4,372,544 KiB peak
memory. Antenna/density retain 75/259 findings. The complete Matrix case now independently
verifies all four arms, common/native/custom deterministic repeats and all three tuner
seeds. Model-off remains unclosed; native repair, custom repair and AutoTuner close.
Custom repair takes 4.22 percent more end-to-end time than native repair on this
development case. The completed full-corpus comparison does not meet the custom
repair adoption gate.

Mock ALU's complete failed-common case is now independently verified. Its baseline meets
83 of 91 raw checks across nine original views, retaining eight capacitance/slew failures.
The mapped-to-routed proof verifies all 64 outputs and 1,413 state bits; the source check
ends with 64 unproven cells. KLayout reports one DRC violation, Magic reports zero DRC
violations and 33 antenna findings, and LVS/ERC pass. Density remains unknown below the
deck's 700 um window. All four arms, including tuner seeds 1/7/42, remain blocked by the
common failure. Original resource limits and empty cleanup verify. The baseline remains
unqualified.

PicoRV32's complete failed-common case is independently verified with all 26 admitted
parameter values, 29 runtime inputs and the original implementation strategy retained.
TritonRoute rejects GROUND net `zero_` with `DRT-0305`; all four arms and tuner seeds
1/7/42 remain blocked by that common failure. Resource limits and empty cleanup verify.
RISC-V32I's raw baseline independently meets 83 of
91 checks across nine original views, retaining eight capacitance/slew failures. Its
source-to-mapped proof independently verifies all 1,153 equivalence obligations, with
all 99 output bits covered. The mapped-to-routed attempt now ends with a native memory
exception under the original 8 GiB proof limit; its full equivalence chain remains
unproven. Its complete failed-common case now independently verifies all four blocked
arms, tuner seeds 1/7/42, 416 release artifacts, original resource limits and empty cleanup.
Both DRC decks report zero violations and LVS/ERC pass; 83 antenna findings remain and
density is unknown below the deck's supported window.

All ten cases and the independent report now verify, including every required repeat
and tuner seed. SHA-256 stops at global-routing congestion; UART fails independent
power replay agreement. SPI is already closed and repeats all 91 original checks and
complete source/final proofs over 10 outputs and 25 state bits. It provides no eligible
repair-speedup comparison. Every failed case remains in the ten-design denominator.

The fresh-checkpoint router-DRC fix and independent fixed-supply geometry ERC are now
applied. Compatibility v6 is current; v4/v5 remain preserved. `make check` and all 381
tests pass with one existing skip. The original router controls remain failed because
the pinned router skips fixed-to-fixed shorts. The independent ERC accepts the exact
clean database and detects both planted supply overlaps at their exact coordinates.
Eight cell orientations and fifteen valid/invalid mask controls also pass native calibration.

The separate AES pre-fill source is repaired and admitted: fresh DRC/ERC are zero,
195,076 PG pin shapes and 60,332 PG metal rectangles pass physical connectivity, and all
388 signal ports have zero supply aliases. The earlier source's 15 aliases remain as a
negative control. All 10,945 signal/clock/constant DEF records remain unchanged.
The pre-fill source passes both complete KLayout and Magic DRC decks with zero findings.
An earlier filled revision passes all 91 original electrical checks and both complete proofs
over 129 outputs and 530 state bits, but retains 298 KLayout findings and an interrupted
Magic qualification. Those results remain bound to that revision.
The next completed layout diagnostic reduces KLayout/Magic DRC to 5/10 findings; all five
density failures concern active silicon. Its subsequent correction removes seven added M4
rectangles and replaces 794 added filler masters with equal-footprint decap masters.
Current checkpoint `d7456d056e58889faf756995b307a6f9d02ea32efc4f94cb650b3d67f0529eef`
passes native DRC/ERC, all 195,076 PG pin shapes and 76,653 PG metal rectangles, and grounds
all 15,681 retained fill rectangles. All 388 signal ports remain isolated from supplies.
`fill-admission-audit-v6.json` verifies ten native receipts and 341 artifacts, including
the rejected attempts. The complete KLayout/Magic DRC and supported density diagnostics
now pass with zero findings. `filled-layout-audit-v6.json` verifies their three native
receipts, all 121 density tiles per layer and empty supervisor cleanup.
Fresh complete qualification now passes all nine native engineering checks on this exact
revision: timing, both proofs, both DRC decks, LVS, ERC, antenna and density. Independent
audits cover all 91 original checks, nine views, 129 outputs and 530 state bits at the
original 100 ns and 4 GiB proof bound. The complete recovered release verifies all 445
original artifact hashes; the original empty copied files remain retained as a diagnostic.
Owner-dependent requirements/activity/power-integrity checks remain unknown, and the
policy's engineering-ready and sign-off approval fields remain false.
Resolve final-layout antenna/density/DRC/connectivity disagreements in the separate engineering
group; an electrical repair result does not imply that those gates passed. Matrix's 75 Magic
antenna markers now map exactly to four input nets: eight gate-channel markers and 67 metal
markers. The mapping checks 393 extracted port boxes, full route/via/RECT/pin geometry and
178 native orientation-transformed pin boxes. Four diodes are now applied at the exact
affected gate receivers. Native serialization preserves all 391 ports, fixed PG geometry
and 43,846 unrelated routed-net records. Detailed rerouting completes with zero native
antenna violations, but full-chip native DRC exhausts its original 4 GiB limit before
analysis completes. Fresh one- and two-thread full-chip checks also exhaust the same limit.
All 16 windows of the complete die now finish under 4 GiB, reporting six LI1 findings.
Twenty-five native controls validate boundary coverage and full-check versus window-union
results on five fixtures. The same six findings reproduce byte-for-byte on the original
checkpoint, on unchanged nets. Their pin-access geometry still needs repair and complete
qualification; independent antenna/layout verification remains open.
Finish M3 before expanding to custom synthesis or optional placement engines.

M3's current wheels pass offline installation, 80 source/runtime byte checks, both CLIs
and the inactive-entitlement guard. The same checks also pass with networking disabled
inside a fresh, hash-pinned Ubuntu 24.04 userspace, with the checkout and host library trees
absent. Native EDA toolchain provisioning and exact design replay in that environment remain open.

## Starting point and boundaries

The [current workflow](README.md) already freezes inputs, proves RTL changes, measures physical
candidates, and preserves the original constraints. Physical repair currently tunes margins
and cloning through fixed native commands, with at most three candidate iterations. The
[verification record](verification.md) describes more targeted engineer-guided AES repairs,
including two-branch buffering that closed all nine timing views. Automating that decision
is the first algorithm project. Those historical repaired release bundles are unavailable locally,
and no backup is known. Current recovery indexes cannot restore a complete historical manifest
group; use the verified current batch for readiness claims. Archive-wide verification remains open.

Preserve these boundaries throughout the roadmap:

- Keep the original clocks, SDC, operating modes, PVT/RC views, and functional contract fixed
  within each comparison. Preserve existing regression and acceptance rules.
- Bind decisions to exact source, netlist, technology, tool, checkpoint, and evidence identities.
  Preserve retained evidence and the pinned fixtures; create fresh experiment directories.
- Require complete applicable equivalence and native checks. A timeout, missing requirement,
  unsupported analysis, or resource failure remains failed or unknown.
- Keep optimization, timing closure, engineering approval, and manufacturing acceptance
  separate under the [existing sign-off workflow](sky130-signoff.md).
- Make deterministic optimization work without a paid model API. Keep AI optional and retain
  explicit network authorization, bounded context, evidence IDs, and immutable requirements.

## Sequence and ownership

| Milestone | Indicative window | Lead | Deliverable and exit gate |
| --- | --- | --- | --- |
| M1 Reproducible benchmark and physical evidence | Weeks 1–3, active | Compiler/formal engineer with physical-design engineer | Repeatable baselines, a frozen comparison protocol, and checkpoint-bound driver/sink evidence. |
| M2 Deterministic physical repair | Weeks 4–8 | Physical-design engineer | A bounded repair solver that passes native proof and regression controls and meets the held-out benchmark gate. |
| M3 Reproducible engineering release | Weeks 9–12 | Both engineers | A clean-host installation and independently replayable optimization results. |
| M4 Physically informed synthesis | Weeks 13–20 | Compiler/formal engineer | One custom synthesis-pass family with demonstrated routed benefit and complete proofs. |
| M5 Optional placement experiments | After M1, separately timeboxed | Physical-design engineer | Evaluate Electron or DREAMPlace against compatibility and end-to-end benefit gates. |

M3 depends on M1–M2. M4 depends on the benchmark and repair foundations. M5 is optional and
does not block the core algorithms. If an algorithm misses its gate,
record the result and revisit the approach before adding another engine or enlarging its scope.

## Platform scope

OpenROAD documents [OpenTitan physical implementation on GF12LP](https://openroad.readthedocs.io/en/latest/main/README.html#opentitan-soc-on-gf12lp-physical-design-and-optimization-using-openroad).
Its upstream flow also includes [ASAP7](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/master/flow/platforms/asap7)
and [GT2N](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/master/flow/platforms/gt2n)
for predictive-node implementation and analysis. These provide advanced-node research targets
without making manufacturing approval a prerequisite for algorithm development.

Use SKY130 AES and the complete 8×8 matrix tile for the first reproducibility batch because the
repository already prepares and verifies them. Add ASAP7 and then GT2N as separate research
bring-up tasks. Include GF12LP when its required technology assets are available. Upstream
support does not mean this repository's SKY130-specific v2 workflow already supports those kits.

Pin each research platform's tool and technology assets, libraries, constraints, extraction
models, and actually available views. Report missing analyses explicitly. Do not reuse SKY130
cell names, nine-view assumptions, or production-approval labels for predictive-node results.

## M1 Reproducible benchmark and physical evidence

Reuse the qualification scripts, native receipts, immutable projects, and release artifacts.
Start with files and the existing execution model; a distributed service or new graph database
is unnecessary for this milestone.

- Assemble a proposed ten-block corpus spanning at least three design families, including
  AES and the full matrix tile. Reserve at least three independently sourced blocks for
  held-out evaluation; keep related revisions together when splitting development and evaluation.
  Admit CPU-scale designs after their memory and proof limits are understood.
- Compare stock OpenROAD execution, the current agent, and OpenROAD's existing
  [AutoTuner](https://openroad-flow-scripts.readthedocs.io/en/latest/user/InstructionsForAutoTuner.html).
  Freeze SDC-related tuning dimensions. Use identical inputs, corners, acceptance rules,
  hardware allocations, and total compute budgets; retain each strategy's tool/version locks.
- Repeat stochastic strategies with three fixed seeds. Independently repeat accepted
  deterministic results. Include all failures, timeouts, unsupported cases, model calls, and
  human interventions in the report, not only successful candidates.
- Report closure rate within budget, routed timing and area, workload-based power where
  qualified, wall time, CPU/GPU hours, peak memory, model cost, and engineer time. Distinguish
  algorithm runtime from installation, synthesis, proof, routing, and verification overhead.
  Report timing changes as absolute slack and critical-path delay; do not infer frequency
  gains from a percentage change in slack.
- Export a bounded physical view of each failing driver and its sinks: connectivity, cell
  types, coordinates and units, capacitance, transition, criticality, available legal sites,
  and the relevant scenario evidence IDs. Bind instance/pin references to the exact checkpoint.
  Carry proven state/source correspondence where available; mark missing attribution unknown.

Freeze the corpus, budgets, scoring, and proposed adoption thresholds before held-out runs.
If an evaluation result informs a later algorithm change, treat it as development data and
reserve fresh designs for the next held-out claim.
Exit when another engineer can reproduce the baselines and verify the physical evidence against
the native database. Embedded and standalone OpenSTA replay check execution consistency; they
share an engine and do not establish independent timing-algorithm or foundry correlation.

## M2 Deterministic physical repair

Implement one bounded algorithm for high-fanout slew/capacitance repair, using the recorded AES
two-branch repair as a development case. Run it without a model call.

1. Identify failing nets and collect all relevant corner constraints and physical evidence.
2. Cluster sinks using distance, load, and timing criticality. Enumerate a small set of branch
   assignments, approved buffer strengths, and legal insertion sites.
3. Reject candidates that violate site, cell, connectivity, power-domain, or resource rules.
   Preserve supply connections and unrelated objects. Estimate electrical improvement to
   prioritize a bounded number of native experiments.
4. Apply fixed, validated operations. Reuse OpenROAD legalization, routing, extraction, and
   timing. Start with complete reruns; introduce checkpoint reuse only after invalidation and
   equivalence tests establish that it is safe.
5. Require complete applicable mapped-to-final equivalence, all nine timing views, and the
   existing regression checks before selection. Use the full sign-off workflow for release
   claims. Reject an unsuccessful candidate and retain the measured incumbent.

Reuse native repair capabilities where they suffice. The custom contribution is candidate
construction and selection from physical evidence; benchmark it against the existing resizer
before claiming an algorithmic advantage. Add cloning/resizing alternatives only when measured
failures justify them.

Tests must cover wrong sink connections, invalid/stale checkpoint identities, illegal sites,
unit conversion, corner regressions, and failed native execution. Negative controls use fresh
artifacts and must fail acceptance. Preserve the current iteration defaults and validate any
new search budget, timeout, memory limit, or CLI/schema change explicitly.

Proposed repair gate: recover at least two held-out baseline failures within the same compute
budget, or reduce median time to closure by at least 25% on jointly successful cases. In either
case, require no lower closure rate across the full corpus. Report the complete corpus and
worst cases. These are planning targets to freeze in M1, not achieved results.

## M3 Reproducible engineering release

Deliver a pinned, reproducible installation on a clean supported host.
Exercise offline deterministic optimization, resource
limits, resume behavior, evidence verification, and export of the selected implementation.

Each replay gets a fixed design scope, baseline, constraints, compute budget, supported analyses,
and success criteria. Deliver the source/netlist or physical change, measured comparison,
complete applicable proofs, rejection history, and remaining qualification findings.

Exit when another engineer can install the toolchain, reproduce selected results from the
declared inputs, reject the negative controls, and verify every retained artifact hash.

## M4 Physically informed synthesis

Implement one custom [Yosys pass](https://yosyshq.readthedocs.io/projects/yosys/en/latest/yosys_internals/extending_yosys/extensions.html)
for mux/Boolean factoring, guided by the existing AES cofactor experiments. Reuse the RTL
optimization proof and measurement chain. Add arithmetic transformations after this family
demonstrates value.

- Preserve enough source-to-RTLIL-to-mapped-cell correspondence to identify the selected cone
  and explain the transformation. Treat unmatched attribution as unsupported.
- Generate bounded alternatives for factoring, sharing, or duplication using library delay,
  fanout, and physical-distance estimates. Preserve widths, signedness, resets, and cycle behavior.
- Use synthesis statistics for screening. Select using actual routed results and complete
  source/mapped/final proofs under the unchanged constraints.
- Retain candidate failures and learn simple prioritization from authorized experiment history
  only when it improves the measured baseline. Keep deterministic operation available.

Proposed expansion gate: at least 5% median improvement in the preselected routed cell-area or
critical-path-delay metric across the held-out evaluation set, within the same total budget,
with no new acceptance regressions. Publish coverage and failures; one AES rewrite is
insufficient evidence of general synthesis improvement.

## M5 Optional placement experiments

After M1, timebox each native evaluation
to ten engineer-days. Preserve OpenROAD as the implementation/timing baseline and use fresh
experiment artifacts. Use separate capacity or schedule after M3 so evaluations do not displace
repair and reproducibility work.

| Candidate | Question to answer | Evaluation boundary |
| --- | --- | --- |
| [Electron](https://github.com/SiliconAgents/electron) | Does its hierarchical placement improve supported block outcomes or resource use? | Pin the build and dependencies; validate LEF/DEF interchange, hierarchy, units, connectivity, and legal placement before completing routing and verification in the baseline flow. |
| [DREAMPlace](https://github.com/limbo018/DREAMPlace) | Does CPU/GPU placement reduce total runtime or improve routed quality? | Validate supported cells and constraints; include conversion, legalization, routing, extraction, proof, verification, and GPU cost in the comparison. |

Proposed adoption gate: at least 20% less end-to-end runtime or 5% improvement in the frozen
routed cell-area or critical-path-delay metric on the held-out set, with unchanged acceptance
gates, acceptable maintenance effort, and reproducible installation.
Faster placement alone, lower estimated wirelength, or advanced-node file parsing does not
establish production benefit.
If a candidate misses the gate, retain the evaluation and defer integration.

## Implementation scope and first sprint

Keep changes in existing layers. Each implementation ticket must inspect all callers and
update the affected tests, fixtures, CLI/schema contracts, and documentation together.

| Area | Existing starting points |
| --- | --- |
| Validation and acceptance | [physical_design.py](../src/dv_platform/physical_design.py), [native Tcl](../src/dv_platform/physical_design.tcl), [domain tests](../tests/domain/) |
| Physical execution and repair | [enterprise runner](../src/dv_platform/enterprise/physical_design.py), [native receipts](../src/dv_platform/enterprise/native.py), [physical tests](../tests/enterprise/test_physical_optimization.py) |
| Synthesis and proofs | [RTL optimization](../src/dv_platform/enterprise/rtl_optimization.py), [mapping and measurement](../src/dv_platform/enterprise/rtl_physical.py), [equivalence](../src/dv_platform/enterprise/transition_equivalence.py) |
| Benchmark and release evidence | [qualification scripts](../scripts/qualification/), [release construction](../src/dv_platform/release.py), [repository contracts](../scripts/checks/repository_contracts.py) |
| Optional AI proposals | [physical proposals](../src/dv_platform/ai/physical_design.py), [proposal tests](../tests/ai/test_physical_design.py) |

The first engineering sprint starts with M1 and should produce these reviewable results:

1. An AES/matrix baseline protocol, pinned inputs, and the held-out corpus selection plan.
2. Fresh source simulation and technology mapping for both complete starter fixtures.
3. A reproducible native baseline report using existing receipts, including failures and engineer effort.
4. A checkpoint-bound failing-net export and an independent check against the native database.
5. A fresh replay of the known AES branch-repair case, with a deliberately misconnected negative
   control that fails proof. This validates the measurement path before developing the search.

Run `make check` and `make test` for implementation changes, plus native qualification for each
affected tool path. Verify newly retained evidence with `make verify-evidence`. Never alter
historical artifacts to make a new check pass.

## Manufacturing gate and deferred work

Production readiness follows the existing sign-off workflow: owner-approved operating and
boundary constraints, area/power/IR/EM budgets, representative activity, supply and conductor
models, complete timing/equivalence/layout/power results, and independent engineering and
manufacturing approval bound to the exact release. Establish process-specific model/deck
acceptance and the required correlation or silicon validation with the manufacturing owner.
Qualify DFT, IO/ESD, memory macros, and package interfaces separately when expanding to full chips.

Customer discovery, licensing review, and commercial pilots remain outside the current windows.
Defer a complete synthesis/router rewrite, a generic backend plugin framework, large-scale RL
training, automatic pipeline/latency changes, and advanced-node production claims. Revisit each
when measured engineering results justify the implementation and validation cost.
