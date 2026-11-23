# Bounded AES and Matrix development

Updated 2026-11-22. This is the current development scope and supersedes the older
comparison, sign-off and release work queues.

## Why we reset

The initial task was to improve AES and the complete Matrix tile using OpenROAD,
OpenSTA and custom algorithms. The work expanded into a ten-design comparison,
four strategies, deterministic repeats, three AutoTuner seeds, full physical
qualification, archive recovery and clean-environment release preparation.

That answered useful correctness and comparison questions, but it consumed too
much work and storage without demonstrating a better custom optimizer. Matrix
formal qualification alone produced about 3,900 artifacts per run. Separate working
and release copies, repeated proofs and retained failed experiments compounded the
storage. About 126 GiB of generated work accumulated under `.dv-platform/`.

The user requested a written summary and deletion of all historical raw evidence.
Cleanup completed: 227,655 historical files and 27,442 directories removed,
including the obsolete AutoTuner environment. Filesystem free space increased by
133,273,034,752 bytes (about 124.1 GiB). No raw archive was retained.

## Historical conclusions

These are summaries of the results inspected before deletion. The raw runs
and manifests have been removed; these numbers are historical context and cannot be
independently verified from this checkout. They do not certify current code or inputs.

| Question | Recorded conclusion |
| --- | --- |
| Did the custom repair method justify adoption? | No. Qualified closure was native repair 3/10, custom repair 2/10, AutoTuner 2/10 and model-off 1/10. Custom repair had no unique held-out recovery. |
| Did custom repair outperform native repair on Matrix? | It closed the original electrical requirements but took 4.22% more end-to-end time in the frozen development comparison. |
| Did AES engineering verification progress? | A separate repaired revision passed timing, both complete equivalence stages, both DRC decks, LVS, ERC, antenna and density. Owner requirements and power-integrity approval remained unresolved. |
| Did Matrix engineering verification finish? | Electrical closure was demonstrated. A later six-via repair reported zero findings in 16 native DRC windows and in KLayout; its complete timing, proofs and remaining independent qualification were unfinished when stopped. |
| Did we establish an optimal implementation? | No. We demonstrated feasible repairs and rejected the current custom method's adoption claim. Global area, speed and power optimality was not established. |

The frozen comparison used its original workflow. Subsequent DRC/ERC fixes are
retained in source; the old scores must not be presented as a fresh comparison of
the current implementation. The native reference remains the development baseline.

## What is removed and preserved

Removed historical run directories, proof models and logs, routed checkpoints,
qualification/release bundles, comparison outputs, old progress queues and all
`qualification/evidence/` manifests. The old Matrix qualification and its native
children were stopped before deletion. There is no known external backup.

Preserved application and algorithm source, tests, schemas, source fixtures,
technology assets, installed native tools, `.code-review-graph/`, RTK and Headroom.
The pinned `.dv-platform/openroad-live/fixture/` remains unchanged. The cleanup
verified 676 preserved source, fixture, input and selected technology-file hashes.

The new `.dv-platform/development/` workspace contains only the declared original
AES/Matrix project inputs, their RTL project manifests and source copies. It has no
historical routed databases, proof results, qualifications or releases. These input
copies preserve the original baseline bytes; fresh measurements are required.

## Active loop

1. Work on AES encryption (`aes_cipher_top`) and the full 8x8 INT8/INT32 Matrix tile
   (`tpu`, N=8, DW=8, ACCW=32). Compare each with its own native baseline.
2. Keep the original 100 ns clock, nine PVT/RC views, ports, state, behavior,
   35% starting utilization and 0.3 routing-capacity adjustment fixed.
3. Establish a fresh native baseline. Choose one algorithm hypothesis before
   preparing candidates. First target electrical closure without regressions;
   after closure, target lower routed cell area under the same requirements.
4. Try at most three candidates per design and hypothesis, serially. Use a
   7,200-second total execution budget per design, including its baseline and
   candidates. Preserve the original 4 GiB native-process limit; Matrix full
   equivalence may use its existing 8 GiB bound. Stop on resource failure and
   record the blocker; do not enlarge budgets automatically.
5. Use routed timing, electrical margins, cell area, native DRC and elapsed time
   for early screening. A measurement-only result is provisional. Require complete
   applicable equivalence and independent layout checks before accepting a winner;
   run the expensive final qualification on the finalist rather than every
   exploratory candidate. Never report an omitted check as passed.
6. Stop after the candidate limit or execution budget and make one explicit
   decision: retain the native baseline, keep a validated improvement, or reject
   the hypothesis. No automatic follow-on repair or benchmark campaign.

Run one heavy native job at a time. AI was off for the completed margin experiment;
the user authorized an AI specialist implementation and AES validation next.
Do not reopen the ten-design comparison, AutoTuner seed sweeps, manufacturing
sign-off, archive recovery or clean-host release qualification in this window.
Custom synthesis and Electron/DREAMPlace remain later experiments, after a measured
development improvement gives a reason to evaluate them.

## Storage and results

Keep one active experiment per design, one baseline, one selected incumbent and at
most three temporary candidate directories. Limit the complete development
workspace to 10 GiB; check its size before starting another native job and stop
when the budget is exhausted. Do not create a dated directory for every retry.

Keep a compact decision table with the hypothesis, source/constraint/tool identities,
candidate settings, timing/electrical margins, routed cell area, runtime, verification
status and selection reason. Preserve enough current inputs and the selected result
to reproduce the active decision. Remove rejected bulky outputs after recording
their result and cause. No duplicate release bundles during exploration.

## Starting state and next action

- AES input: `.dv-platform/development/aes/physical/project.json`.
- Matrix input: `.dv-platform/development/matrix/physical/project.json`.
- AES's fresh baseline and its first margin experiment are complete; its three
  candidates did not close all original requirements. The subsequent AI specialist
  experiment achieves electrical closure and complete equivalence. Independent
  antenna/density remain unresolved as recorded below. Matrix's baseline was
  stopped before completion because its unchanged full-chip DRC path has the known
  4 GiB blocker. No new Matrix memory failure or accepted candidate is claimed.
- Matrix's existing full-chip native DRC can exhaust its original 4 GiB limit.
  Windowed diagnostics previously helped, but the general bounded production
  integration remains unfinished. Treat a recurrence as a blocker, not closure.
- Do not invoke the old full-qualification repair/comparison scripts as the default
  development loop; they recreate the work this reset removes.

Input regeneration from the preserved fixtures is available through
`scripts.qualification.aes` and `scripts.qualification.tpu`; their `--output` paths
must be fresh. Native execution continues through the existing guarded OpenROAD
runner. `max_iterations`/candidate counts must remain within 1..3.

## Current experiment

Completed: extracted-route electrical repair across SS/TT/FF with 0%, 10% and 20%
capacitance/slew safety margins, starting each candidate from the same baseline.
Every original requirement stayed fixed. None of the three settings closes all
91 checks, so there is no accepted candidate or qualified area winner. The result
applies to this tested range; margins above 20% were not evaluated. There were no
model calls or release bundles.

| Design / stage | Cell area um2 | Setup / hold slack ns | Cap / slew margin | Native DRC / antenna | Original checks |
| --- | ---: | --- | --- | --- | --- |
| AES baseline | 86,307.78 | 88.4694 / 0.2214 | -18.6805% / -47.8222% | 0 / 0 | 78/91 met across all nine views |
| AES candidate 1, 0% margins | 86,347.82 | 88.4694 / 0.2215 | -18.6815% / -18.5911% | 0 / 0 | 83/91 met; rejected for capacitance regression |
| AES candidate 2, 10% margins | 86,357.83 | 88.4696 / 0.2214 | -18.6672% / -12.7350% | 0 / 0 | 83/91 met; partial screening improvement, still unclosed |
| AES candidate 3, 20% margins | 87,246.18 | 89.2210 / 0.2215 | -14.7191% / -9.1495% | 0 / 0 | 83/91 met; best partial result, still unclosed |
| Matrix baseline | Unmeasured | Unmeasured | Unmeasured | Unmeasured | Deferred: known native DRC memory blocker |

AES baseline execution used 1,479.08 seconds of its 7,200-second design budget.
Matrix's attempt was stopped after 183.83 seconds, with all native children reaped;
there is no new completed Matrix baseline or fresh OOM result. Do not repeat the
unchanged Matrix routing run; a separately bounded native DRC memory fix is needed
before resuming that design. The margin hypothesis completed on AES as recorded below.
The full AES experiment, including its baseline, electrical export and one
worst-corner diagnostic, used 3,238.60 seconds (53.98 minutes) and 1.71 CPU hours.
Peak aggregate RSS was about 1.82 GiB. The experiment stopped after three candidates.
The 20% candidate adds 938.40 um2 (1.087%) of cell area without achieving closure.

Raw outputs for candidates 1 and 2 were removed after retaining their metrics,
identities and decisions. Only the baseline and best partial candidate remain,
alongside the compact records; the complete workspace is about 785 MiB. This
partial candidate is unaccepted. Formal and independent layout checks were not
run because no candidate passed the original electrical screening requirements.

The compact table is `.dv-platform/development/results.csv`. AES's `decision.json`
records the outcome, costs and source/checkpoint identities; `baseline.json` and
`candidate-3.json` identify the current native analyses. `diagnostic.json` binds
the remaining failures to the exact analysis and worst corner.

The SS/100 C/1.60 V/max-RC replay reports two capacitance failures and 18 slew
violations. Its two capacitance-limited drivers are:

| Driver | Current cell | Load pF | Limit pF |
| --- | --- | ---: | ---: |
| `_20665_/Y` | `sky130_fd_sc_hd__xnor2_1` | 0.046224 | 0.040293 |
| `_20986_/X` | `sky130_fd_sc_hd__xor2_1` | 0.047211 | 0.045786 |

The XNOR driver also has the worst slew failure. The proposed next hypothesis is
explicit selection of legal stronger XOR2/XNOR2 cells using measured load and
corner limits, followed by rerouting and all nine original views. Check placement
legality and upstream input-load effects before accepting a change. This next
work is included in the separately authorized specialist experiment below; the
margin study is finished.

## AI specialist experiment

The user authorized this new hypothesis after the completed margin study: specialist
selection of legal cell sizing, buffering and native placement/clock recipes can
close AES's remaining electrical failures under the same original requirements.
The implementation reuses the existing model gateway, native applicators and
OpenROAD/OpenSTA measurement path. Separate cell-sizing, buffering and
placement/clock specialists nominate verified action IDs; a coordinator chooses
the next trial. The existing RTL-edit agent remains a separate mode.

All specialists share at most three native candidates and a 7,200-second design
execution budget, including fresh evidence export, model calls and any finalist
validation. The original 4 GiB per-native-process limit, two execution threads and
10 GiB workspace limit remain. The initial incumbent is the retained 20% AES
partial checkpoint; the original baseline defines every acceptance gate. Selected
partial improvements receive fresh timing/geometry exports before another action.
No failed/unknown formal or independent layout check may become an accepted result.

Fresh export and native geometry validation completed in 93.59 seconds. The XNOR
driver `_20665_/Y` has ten loads and no legal in-place stronger cell. The XOR
driver `_20986_/X` can legally use `xor2_2`. The action menu also contains legal
small-buffer alternatives for both nets. Source-flow recipes preserve the original
35% floorplan utilization, 0.50 placement density, libraries, clocks and constraints,
and 0.3 routing adjustment.

The live configured-provider run made 13 requests and received 11 accepted
responses from the specialists and coordinator. It selected buffering in all three
native trials, using refreshed measured failures rather than a fixed margin sweep:

| AES stage | Cell area um2 | Cap / slew margin | Original screening checks |
| --- | ---: | --- | --- |
| Initial 20% partial incumbent | 87,246.18 | -14.7191% / -9.1495% | 83/91 met |
| AI trial 1: two `buf_2` branches on `_20665_/Y` | 87,256.19 | -3.1116% / -1.6638% | 83/91 met |
| AI trial 2: local `buf_6` on `_20986_/X` | 87,267.45 | -0.5836% / +3.6169% | 87/91 met |
| AI trial 3: local `buf_2` on `_16232_/Y` | 87,272.46 | +16.5846% / +15.3518% | 91/91 met |

The final candidate has setup/hold slack +89.362587/+0.221460 ns, native DRC zero
and native antenna zero at the unchanged 100 ns clock across all nine original
views. It adds 26.28125 um2 (0.03012%) over the initial partial incumbent and is
1.11772% larger than the original unrepaired baseline. No global optimality or
held-out comparison is claimed. The candidate search stopped after three trials.

Both complete equivalence stages passed all 129 output and 530 next-state bits.
KLayout and Magic full-layout DRC passed with zero findings. Transistor LVS matched
uniquely, and ERC checked 149,476 power-pin shapes with zero findings. Magic's
independent antenna analysis found 169 findings despite OpenROAD's zero count.
Density is unknown because the block is below the pinned deck's 700x700 um window.
The native execution completed normally, but acceptance and sign-off remain false:
this is an electrically closed, formally proven development candidate with
incomplete layout validation.

The experiment used 1,803.39 execution seconds (30.06 minutes), 0.602 CPU hours and
1.96 GiB peak aggregate RSS, including the initial export, model calls and one
finalist validation. Every native child exited; both budget records have empty
cleanup lists. Superseded trial 1/2 and refreshed intermediate evidence copies
were removed after preserving metrics and identities, reclaiming 1,780.74 MiB.
The complete development workspace retains about 2,002 MiB, including the original
baseline, initial partial input and current finalist. There are no release bundles.

`agents/decision.json` and `agents/results.csv` under the AES workspace contain
the compact outcome; `agents/cleanup.json` records discarded outputs. The retained
final checkpoint SHA-256 is
`8cc850888b558114ccea5c87bf2cc4bdd897410a29f7968b14c6740161d90852`.
The experiment is finished. Antenna closure requires a separately authorized,
bounded hypothesis; compatible density context remains unresolved. Matrix was
not run. Legal cell-sizing and placement/CTS choices were offered and unit-tested;
the AES coordinator selected only buffer operations for native execution. The
portable suite passed 424 tests with one existing skip, and `make check` passed.

Use `make check` and `make test` for portable development verification. They do not
establish native closure. `make verify-evidence` must fail after the historical
manifests are deleted, until a new complete local evidence set is deliberately
created. Keep that strict check intact.

## Reset verification

`make check` passed. `make test` ran 381 tests successfully with one existing native
frontend skip. Both preserved physical projects and RTL manifests validate, with
nine timing views each and no old routed results copied into the new workspace.
Strict `make verify-evidence` reports missing local manifests as expected. At the
reset, fresh native baselines had not yet run; the current experiment table above
records subsequent measurements. No sign-off approval is claimed.
