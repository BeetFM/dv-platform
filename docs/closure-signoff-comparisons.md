# Electrical closure, sign-off, and held-out comparisons

> **Historical record, 2026-11-22:** raw runs and manifests were deleted at
> the user's request. Results below preserve context and cannot be independently
> verified from this checkout. The
> [bounded AES/Matrix development loop](development/README.md) supersedes all
> unfinished work queues in this document.

Continue toward engineering readiness under the current provisional 100 ns constraints.
Keep the original SDC, nine PVT/RC views, functional scope, technology assets, and acceptance
rules. Customer discovery, licensing review, and manufacturing feasibility remain deferred.
This work extends the [roadmap](roadmap.md) and [benchmark protocol](benchmark-protocol.md).

The frozen ten-design evaluation is complete and fails the custom-repair adoption gate.
Next are final-layout repair, complete development verification and clean-host replay.
Each step has its own evidence gate; an electrical improvement does not establish sign-off
or an algorithmic advantage.

## Starting evidence

The current local evidence is the `m1-baselines-20261119` batch. The AES incumbent is the
12× buffer candidate selected by the complete deterministic repair CLI. Matrix retains its
unchanged complete 8×8 INT8/INT32 baseline. Both have complete source-to-mapped and
mapped-to-final equivalence. No owner-approved mission-power or production approval is claimed.

| Check | AES incumbent | Matrix baseline |
| --- | --- | --- |
| Worst setup slack, ns | 88.469392 | 78.473619 |
| Worst hold slack, ns | 0.221412 | 0.106351 |
| Worst capacitance margin, percent | −18.680460, fails | 6.522728, passes |
| Worst slew margin, percent | −18.570756, fails | −15.391547, fails |
| OpenROAD routing DRC / antenna findings | 0 / 0 | 0 / 0 |
| KLayout / Magic DRC | Passed / passed | Passed / passed |
| Magic antenna findings | 256, fails | 75, fails |
| Density | Unknown: die below the deck's minimum window | Failed: 259 findings |
| Source and final equivalence / LVS / ERC | Passed | Passed |
| Requirements / activity / power grid / IR drop / EM | Unknown | Unknown |

The aggregate electrical margins come from the native timing metrics; they are not the
normalized ratios computed from rounded electrical-report rows. OpenROAD antenna success
does not override the separately measured Magic antenna result.

Historical records describe engineer-repaired AES and matrix implementations passing nine
native gates. Their referenced local release bundles are currently missing. Use those records
as procedure references, not as verified closure evidence for this batch. Preserve the records
and their hashes; new experiments use fresh directories.

No backup is known. `historical-evidence-backup-availability-v1.json` records that availability
limit. The recovery inventory identifies 137,177 unique missing artifacts across 324 manifests.
Adding twelve completed proof records to the current raw-analysis/input indexes still leaves
no complete recoverable manifest group. Historical hashes remain intact, and archive-wide
verification remains unresolved; current engineering claims use the fresh verified batch.

## Electrical closure

A fresh export of the selected AES checkpoint identifies four remaining failing nets:

| Net | Driver | Loads | Development experiment |
| --- | --- | --- | --- |
| `_06861_` | `_15459_/Y`, `sky130_fd_sc_hd__o21ai_0` | 3 | Pin-compatible `o21ai_1`, same footprint. |
| `_12558_` | `_21338_/Y`, `sky130_fd_sc_hd__mux2i_1` | 4 | Pin-compatible `mux2i_2`, fits after removing one ordinary filler. |
| `_11890_` | `_20665_/Y`, `sky130_fd_sc_hd__xnor2_1` | 1 | Pin-compatible `xnor2_2`, fits after removing one ordinary filler. |
| `_12357_` | `_21135_/Y`, `sky130_fd_sc_hd__o21ai_0` | 1 | Pin-compatible `o21ai_1`, same footprint. |

The initial custom planner required at least eight loads and therefore excluded all four nets.
The initial exporter also excluded single-load nets from its geometry. It retained their
violations and skipped-net names, but this omitted the worst failures from repair candidates.
The exporter now admits single-load nets. A fresh native export checks all four against the
identical checkpoint, project, analysis, and 51 original scenario violation rows; independent
OpenROAD validation passes. Existing frozen exports remain unchanged.

The four-driver trial exposes another reporting boundary: native violator lists and counts
can be empty while the worst-pin report and aggregate margin are negative. Its remaining
`_16232_/Y` capacitance is approximately 0.040516 pF against a 0.040293 pF limit, leaving a
−0.553118 percent margin. The exporter now obtains the native worst-pin row when an empty
count disagrees with a negative margin. Both engines must reproduce that row; missing or
disagreeing results fail export. Original acceptance metrics and limits remain unchanged.

Measure targeted resizing before extending the solver. Check replacement pin roles, cell
geometry, row legality, supply/body connections, and all unrelated objects. Reroute every
signal net touching a replaced cell because its input-pin geometry can also change.

Compare this operation with native repair on the same development checkpoint. The stock
flow already runs `repair_design` with 10 percent margins before and after global routing;
an instrumented `repair_design_calls=0` does not mean the stock flow omitted repair.
The new broader native control uses 20 percent margins. It reads the incumbent SPEF, but
OpenROAD logs a fallback to wire-load models; do not describe that operation as a validated
repair driven by routed parasitics. Fresh routed extraction and all nine views decide its result.
The pinned [native resizer documentation](https://github.com/The-OpenROAD-Project/OpenROAD/blob/08f67ee5ec/src/rsz/README.md#repair-design)
requires an appropriate parasitic estimate before repair. Calibrate the native estimate and
corner setup before held-out comparisons; this diagnostic does not establish the strongest
available native repair baseline.

Fresh trials and their declared operations are retained under
`.dv-platform/closure-window-20261119/`. These are development experiments starting after the
custom buffering result, not independent custom-versus-stock benchmark arms. Retain both
successful and rejected trials, source identities, preparation assertions, native receipts,
resource records, and complete qualification results.

One four-driver attempt failed during antenna repair because the input checkpoint still
contained ordinary fillers. The shared checkpoint-repair flow now removes fillers before
antenna repair needs placement space, then restores fillers after routing. The failed attempt
is retained separately from its fresh rerun. Earlier candidates did not exercise this branch.

Select only with the existing physical-candidate and verification regression rules. Require
complete proofs and native layout checks even when the timing metrics improve. An attempt
that introduces a new DRC or worsens antenna findings must not replace the incumbent.
Electrical closure requires nonnegative setup, hold, capacitance, slew, fanout, and applicable
special-check margins in every original view. Independently replay an accepted result.

After the AES decision, export the matrix failures and apply the same evidence-first process.
Do not use its development outcomes as held-out evaluation. The measured cases justify the
bounded pin-compatible resize operation described below; keep the current one-to-three
candidate limit and zero-model deterministic path.

## Measured development trials

The fresh measurements below preserve the original constraints. These are engineer-guided
experiments, not a completed automatic low-fanout solver or held-out evaluation.

| Trial | Capacitance margin, percent | Slew margin, percent | Magic antenna findings | Decision |
| --- | --- | --- | --- | --- |
| Broader native repair, 20 percent margins | −47.985719 | −39.313560 | 42 | Rejected: electrical regression despite fewer antenna findings. |
| Two eligible drivers resized | −18.680435 | −18.570548 | 256 | Rejected: one scenario's capacitance margin regresses; single-load failures remain. |
| Four drivers resized, filler handling fixed | −0.553118 | 3.644635 | 195 | Selected improvement; one near-limit capacitance failure remains. |
| Four-driver result plus one local 2× buffer | 4.278428 | 5.482613 | 195 | Selected: electrical closure with no verification regression. |

All four completed trials pass both complete equivalence stages, KLayout/Magic DRC,
LVS, and ERC. The selected buffer trial has worst setup slack 89.290630 ns, hold slack
0.221412 ns, cell area 86,386.601562 square micrometres, and zero OpenROAD DRC/antenna
findings. Magic antenna remains failed at 195 findings and density remains unknown, so the
full qualification command correctly exits unsuccessfully while retaining complete evidence.
The selection improves the original requirements without a verification regression; it does
not grant engineering or production approval.

`.dv-platform/closure-window-20261119/closure-window-report.json` consolidates the current
selection, hash-verified releases, protected-input checks, and the retained failed attempt.
Each qualification keeps its native receipts and full results. Resource records are retained
beside the trials. Runs overlapped on this development host; no equal-budget speed comparison
is claimed. A fresh routing/extraction/timing repeat reproduces every metric and the exact
routed ODB/netlist. The repeat reuses the prepared input checkpoint; a second full layout
qualification and clean-host replay remain separate work.

The closed-result export independently replays all nine views in embedded and standalone
OpenSTA, finds zero negative electrical rows, and passes native geometry validation. Its
`electrical-closure-audit.json` also requires all original physical requirements to pass;
an empty report alone is insufficient.

`make check` and 326 tests pass, with one test skipped. The new regression covers native
zero-count/negative-margin disagreement, missing or incomplete worst-pin reports, and
disagreement between the two timing executions. Native export also checks the single-load
nets and the electrically closed checkpoint. `make verify-evidence` still fails archive-wide:
142,433 missing-artifact messages reference older retained records. The current batch's
verified release hashes and this archive gap are recorded separately; historical hashes
and missing records were not changed.

## Automated repair and comparison preparation

The follow-on batch `.dv-platform/priority-work-20261119/` automates the measured low-fanout
operations. Native export records legal same-family replacement cells at the current site,
excluding protected, fixed, sequential, and obstructed instances. The planner batches eligible
upsizes and supports small single-branch buffers. Application checks preserve unrelated
instances, connections and supplies; every signal net touching a resized cell is rerouted.
Candidate artifacts and inserted names are checkpoint-specific so a later repair preserves
the earlier candidate's inputs and provenance.

The bounded qualification runner now re-exports an accepted intermediate checkpoint and
constructs its next proposal under the original requirements. Its total limit remains three
native candidates. It freezes the implementation sources and runner, retains failed attempts,
and stops when the original electrical requirements pass. A failed continuation keeps the
already qualified incumbent and records the export error separately.

The fresh AES execution selected four resizes, then one local 2× buffer, without an operator
choice between candidates or a model call. Both complete qualifications pass source/final
equivalence, DRC, LVS and ERC. Its final capacitance margin is 4.278428 percent and slew margin
5.482613 percent across the original nine views; Magic antenna remains at 195 findings and
density remains unknown. This is an automated development result, not a held-out advantage.
The complete result is `aes-automated-repair/run.json` in the new batch. Matrix's refreshed
export independently validates eight high-fanout failures and 3,522 electrical-report rows;
the deterministic planner now repairs all eight nets in one sixteen-buffer candidate.
Full qualification accepts electrical closure with setup/hold slack 78.480866/0.106354 ns,
capacitance margin 6.522728 percent and slew margin 0.091741 percent. Complete proofs cover
all 257 output and 4,015 next-state bits; DRC, LVS and ERC pass, and the 75 antenna/259 density
findings do not regress. `matrix-automatic-closure-audit.json` verifies this result and
`matrix-closed-evidence/` independently validates the closed physical export. An independent
regeneration and complete native replay uses the first execution's frozen runner and now passes.
`matrix-independent-repeat-audit.json` verifies identical routed ODB, netlist, DEF, all nine-view
metrics and gate statuses, including the remaining antenna/density findings. This is a repeat
on the same host; clean-host replay remains M3 work.

A subsequent AES engineering trial adds twelve approved diodes and eliminates all Magic
antenna findings without changing the closed nine-view margins. Eight native gates pass,
bound in `aes-antenna-repair-audit.json`. Density remains unknown on the original small die.
The separately declared 750 micrometre experiment passes diffusion and local-interconnect
density after measured physical-cell redistribution. Its first applied ground-metal expansion
passes native density, but fails KLayout DRC with 340 findings. Independent metal/via extraction
checks all 199,000 PG-pin shapes and every added rectangle: the pins remain connected, while
one added rectangle floats. A subsequent revision still passes density, but has 295 DRC
findings and 315 disconnected rectangles. Removing exactly the independently extracted
ungrounded regions produces a fresh revision that passes density and physical grounding:
all 199,000 PG-pin shapes and 16,031 planned rectangles are connected correctly. A deliberately
isolated metal rectangle fails the same native witness at the intended location. Full DRC
reported 14 remaining findings. Native diagnostics identify seven original PG metal patches
left at the removed via anchors and one gap between grounded shapes. A new declared revision
removes those patches and closes that gap: density and full KLayout DRC now both pass with
zero findings. The final grounding witness passes all 199,000 PG-pin shapes, 16,031 planned
rectangles and 78,035 PG-metal rectangles including via enclosures. The deliberately isolated
metal control fails at exactly the intended location; all expected metal is checked against
the correct supply cluster. `grounded-fill-v7-connectivity-controls.json` retains both results.
Fresh timing, equivalence, Magic DRC, antenna, LVS and ERC qualification remain pending.
The first complete replay reaches extraction, then stops because the reloaded checkpoint
does not initialize TritonRoute's live DRC counter. The pinned
[native implementation](https://github.com/The-OpenROAD-Project/OpenROAD/blob/08f67ee5ec/src/drt/src/TritonRoute.cpp#L238)
rejects that unavailable result. A separately declared revision replays native global/detail
routing before complete qualification. That revision completes both proofs and density/ERC,
but retains two router DRC, six Magic DRC, seven KLayout DRC and seven antenna findings, and
fails LVS. Positive setup/hold and electrical margins do not pass the timing gate with router
DRC findings. A fresh read-only native DRC control preserves the exact source checkpoint and
DEF while measuring zero findings on the original qualified layout, two on that rerouted
revision, and 167 on the filled source layout. `native-checkpoint-drc-controls-v4/controls.json`
retains the native counts, reports and geometry identities. Its successful execution validates
the control, not the filled layout. Resolve those native findings and their disagreement with
KLayout before claiming final-layout closure; the earlier partial results do not qualify a
changed implementation. Actual final PG connectivity also requires a fresh check after repair.
A prepared checkpoint-DRC patch in `checkpoint-drc-fix-v1/preparation.json` replaces the
non-restored router counter with a fresh native check and retains its report. Its isolated
source and fixture changes pass 24 portable tests, including seven negative controls, and
`git apply --check`. It has not been applied to the frozen benchmark sources. Native integration
qualification and a fresh compatibility baseline remain required after that comparison ends.
Saved native DEF records confirm that all 10,945 non-supply nets, 388 signal ports and 10,875
non-spacer/tap instance placements remain identical to the qualified incumbent. The retained
`grounded-fill-v7-native-short-attribution-v1.json` binds those inputs and intersects each native
marker box with the declared fill and supply geometry: 131 markers intersect planned ground
fill, 25 intersect new or changed cell supply pins, and 11 intersect other supply metal.
`grounded-fill-v7-functional-placement-audit-v1.json` separately verifies every retained
functional master, position, orientation and placement status. These are diagnostic
attributions, not a repair or complete isolation proof. Preserve the signal implementation
while repairing supply geometry and physical filler placement; regenerate and verify the
ground expansion from a source with no native signal-to-supply shorts.
The independent `signal-port-supply-mask-controls-audit-v2.json` now verifies that prerequisite
using the saved native KLayout extraction masks and retained metal at all 388 external signal
ports. The qualified original has zero supply aliases. The pre-fill expanded source has 15;
the final filled layout has 14, matching every distinct signal/supply pair in the native DRC
report, with no unclassified ports. `text_in[96]` already belongs to the ground cluster in the
exact mask used as the growth seed. Repair the pre-fill supply grid and physical-cell
placement, then regenerate the ground mask and fill. The probe covers external ports;
internal-only nets and device/substrate conduction still require the applicable full checks.
The first diagnostic attempt's native-object lifetime failure is retained; the passing
revision retains layout/region owners across forced Ruby garbage collection.
A geometry-only corridor plan in `pg-source-corridor-fix-v1/preparation.json` preserves all
77,320 original power-contact regions and predicts removal of contacts at the 36 retained
source-only short markers; its control without the corridor retains all 36. The plan selects
1,962 added physical cells and 171 follow-pin rail edits. It requires clearing lower-layer
power metal and complete via stacks from the old I/O corridor while retaining the original
contact envelope. The current preparation passes geometry assertions, lint and formatting.
Those geometric predictions required native application, preservation, fresh DRC and physical
connectivity/isolation before fill regeneration. The source-admission results below now
establish those checks on the repaired pre-fill source; full final-layout qualification remains open.
The isolated applicator is now prepared in
`pg-source-corridor-fix-v1/native-application-preparation-v2.json`. The retained source has
7,263 lower-via assemblies, each with three via tiers and two companion metal patches.
Individual clipping would retain 172 partial pad fragments. The revised plan removes complete
assemblies at 154 affected origins and excludes every original qualified anchor. Twenty-four
portable tests cover whole-assembly removal, original-anchor protection, incomplete assemblies,
plan/helper identities, physical-cell and supply restrictions, retained instances/ports/net
membership, and saved power geometry including via cuts and signal routes. Lint/format checks
pass and the API is checked against pinned OpenDB source. Earlier plans and source remain retained.
The first native applicator attempt stops at a DEF preservation guard: the two supply-net
records contain intentional physical-cell membership changes. All 10,945 other records are
identical. Version 3 checks those regular records separately while retaining exact supply
membership checks against the permitted cell removals. All 27 applicator controls pass,
including malformed-record rejection and the exact native exports. Both versions and the
failed attempt remain retained.
The retained expanded DEF still has the original 68-by-68 GCellGrid ending at 462.3 micrometres
on a 750 micrometre die. This does not establish a checker blind spot. The retained
`drc-grid-source-review-v1/audit.json` verifies five upstream source snapshots at the pinned
OpenROAD commit. Its replay of the
[edge-cell bounds](https://github.com/The-OpenROAD-Project/OpenROAD/blob/08f67ee5ecd14db5a42be8c610bbfd1ccf079299/src/drt/src/db/obj/frBlock.h#L188)
places the last worker at 434.7–750 micrometres on each axis, containing the planned
711 micrometre short. Boundary-count checks and a deliberately clipped countermodel pass;
the native planted-short controls remain required to establish actual marker coverage. The prepared
`expanded-drc-coverage-v1/preparation-v2.json` uses disposable copies of the qualified original:
expand the die while retaining its grid, then compare a clean control with two planted supply
shorts, one inside the grid and one near 711 micrometres outside it. Each negative must produce
a met1 VPWR/VGND short marker at its planted intersection. Eight parser controls, three retained
native reports, and the unfinished-comparison execution guard pass. The native controls
have now run after the comparison/report gate and failed: the planted outside-grid
supply short produces zero router markers. A separate bounded diagnostic completes all
three cases and an explicit-region replay. Both planted supply shorts return zero,
including the in-grid short; the clean case correctly returns zero. Every probe preserves
its full DEF, and both supervisors finish with empty cleanup. Enlarging the explicit
query region does not resolve the missed supply overlap.

The pinned checker
[skips fixed-to-fixed short checks](https://github.com/The-OpenROAD-Project/OpenROAD/blob/08f67ee5ecd14db5a42be8c610bbfd1ccf079299/src/drt/src/gc/FlexGC_main.cpp#L733).
This is consistent with the observed misses and does not establish a GCellGrid blind spot.
`checkpoint-drc-integration-v1/portable-and-fixed-shape-gap-v1.json` retains the failed
controls, all receipt/input/script/report identities and this source reference.
The fresh-checkpoint router-DRC patch and independent fixed-supply ERC are applied.
Current compatibility v6 records the new verifier symbols; v4/v5 remain preserved.
`make check` and all 381 tests pass with one existing skip.
`fixed-supply-geometry-v1/integration-audit-v1.json` verifies 23 native receipts and
172 retained artifacts. The complete original control databases retain 149,264 inspected
power/body pins each: clean ERC is zero, and both planted negatives produce one exact
met1 overlap. Eight cell orientations and fifteen valid/invalid native mask controls
cover area overlaps, edge/corner contacts, a one-DBU gap, layer separation, bounded previews
and malformed inputs. Full CSV markers and input hashes are checked; native receipt-bound
pin reports remain unchanged. Regular supply wires, polygonal PG pins, unsupported via
transforms and extra supply domains fail closed. The original router controls remain failed.

`pg-source-corridor-fix-v1/source-admission-audit-v1.json` now admits the repaired pre-fill
source `3b636db55f8ff817482c21c8b8dc04f53c557bcb2133339fbc1d492c1f61d5d6`.
The intended 1,962 added physical-cell removals, 154 whole lower-via assemblies and 308
companion patches preserve every retained instance, connection, port and regular DEF route.
Native serialization checks include all PG geometry and via cuts. Fresh router DRC and
independent ERC are zero across 365,286 inspected power/body pins. Streamed-layout extraction
checks all 195,076 PG pin shapes and 60,332 PG special-wire metal rectangles, including
via enclosures, with no missing/disconnected PG metal. All 388 external signal ports are
isolated from supplies; the original passes and the prior expanded source retains all 15
aliases as a negative control. Ten native receipts, original inputs and empty supervisor
cleanup verify. Fresh fill must use this source; earlier plans remain bound to the aliased
source and cannot be reused. No complete-qualification claim follows from source admission.

Fresh ground growth and grid normalization now use the admitted source and newly measured
density/masks. The pre-fill density diagnostic completes with 30 findings. The first fill
application preserves every admitted instance, port, net, route and PG object but fails
fresh router DRC with 12 met4 spacing markers. A new plan clips only added fill around
those complete marker regions; the rejected attempt remains retained. The corrected
source `5e143b6989a151934e7dcd9656abaf4f84031d8efe9da4ec1c0503440de2bf6a`
passes fresh router DRC/ERC. `pg-source-corridor-fix-v1/fill-admission-audit-v2.json`
verifies 365 retained artifacts and 16 current native receipts, including exact source
preservation and serialization, all 195,076 PG pin shapes, 77,228 PG metal rectangles,
and every one of the 16,242 planned fill rectangles. All 388 external signal ports remain
isolated; the 15-alias negative control still fails as expected. Copied historical provenance
receipts are pinned as original inputs; current phase receipts are checked against their
actual generated artifacts.

`filled-nine-view-timing-audit-v1.json` independently reparses 180 raw metric values,
18 native timing receipts, original resolved constraints and paths. All 91 original checks
pass in nine views at 100 ns: setup/hold slack is 89.276043/0.221364 ns and capacitance/slew
margins are 2.535320/3.870249 percent. `filled-complete-proofs-audit-v1.json` verifies
both complete source/final proofs over all 129 outputs and 530 state bits, including
raw-model state-bijection/cut-model replay, 36 proof artifacts, six native receipts and
the original 4 GiB proof bound.

Full layout qualification has not passed. The complete KLayout deck
reports 298 width/spacing findings: three m2.1, 253 m2.2, 21 m3.2, four m4.2 and 17 m4.5ab.
`filled-full-klayout-diagnostic-v1.json` preserves every marker and exact DBU conversion.
The attempt is interrupted before the final Magic report, antenna result, density and
supervisor accounting. Its original running records remain preserved alongside
`filled-qualification-interruption-v1.json`; the old tool handle and bound processes
are absent. Completed timing/proof audits remain valid, but no full-run success or final
budget/cleanup attestation is inferred.

The repaired pre-fill source now passes the identical complete KLayout deck with zero
findings. A separate native XOR compares all 41 layer/datatypes between the physically
checked filled GDS and the qualification GDS: every polygon/path region is equal, with
zero difference area. These controls isolate the 298 KLayout findings to added fill.
The completed transistor extraction before the interrupted antenna step also matches
uniquely in an independent Netgen diagnostic; this does not replace the missing completed
Magic receipt. Its retained DRC list contains 1,171 marker rectangles across six metal
width/spacing rules, rather than a completed aggregate Magic count. All 392 extracted
port shapes, including every one of the 388 signal ports, match native pin boxes at a
uniquely calibrated five DBU per Magic unit. The source-only full Magic DRC replay now
completes with zero findings, matching the source-only KLayout result.

Clipping only added fill around the combined full-deck markers leaves 309 disconnected
added rectangles; that failed grounding result remains retained. Removing exactly those
rectangles preserves all 60,332 source PG metal rectangles and restores complete grounding.
The resulting V4 full diagnostic completes with five KLayout findings, ten Magic DRC
findings (22 retained marker rectangles) and five active-silicon density failures.
Its native supervisor completes with empty cleanup. All metal-density checks pass.

The next correction removes seven whole added M4 rectangles around the measured spacing
markers. The existing native-calibrated density model selects 794 added filler masters
for equal-footprint decap replacement, with predicted FOM/LI bounds checked in every
window. A failed greedy selection and missing-package startup remain recorded; the
existing linear solver runs from cached packages without changing project dependencies.
The first application guard rejects older source DRCFILL rather than deleting it. The
corrected application identifies the unique added-fill special wire and verifies that
its parent PG geometry equals the admitted clean source plus the exact declared additions.
All source PG geometry, ports, net members and 10,945 regular DEF records remain unchanged;
only the named physical filler masters change, with identical footprints and M1 PG pins.

Current checkpoint `d7456d056e58889faf756995b307a6f9d02ea32efc4f94cb650b3d67f0529eef`
passes fresh native router DRC/ERC and independent full-layout grounding/isolation:
195,076 PG pin shapes, 76,653 PG metal rectangles and all 15,681 planned fill rectangles
pass, with zero aliases on all 388 signal ports. The 15-alias negative control still fails.
`pg-source-corridor-fix-v1/fill-admission-audit-v6.json`
(`cb230c68b1d4ead66d3fb4e99e0a85d8b13677886f712867d523af4a83fe5840`)
verifies ten native receipts and 341 artifacts, including the rejected attempts and their
completed resource ledgers. Complete KLayout DRC, Magic DRC and supported density diagnostics
now finish with zero findings in `layout-filled-v6`. Native density measures whole-chip
FOM at 33.303676 percent and LI at 59.675844 percent; all four supported windows also pass.
`filled-layout-audit-v6.json`
(`46d98b0ae162715bb761f836836c089ea7b5eddd8de5a7b75e82608826c27053`)
verifies three native receipts, all 121 raw density tiles per layer, report/source hashes
and empty supervisor cleanup. Prior timing/proof/LVS results do not approve this geometry.
Fresh complete requalification finishes in `filled-qualification-v6` under the original
100 ns, nine-view constraints and 4 GiB proof bound. All nine native engineering checks
pass, including both complete proofs, both DRC decks, LVS, ERC, antenna and density.
`filled-nine-view-timing-audit-v6.json` independently verifies all 91 checks and 180 raw
engine metric values; setup/hold slack is 89.276014/0.221364 ns and capacitance/slew margins
are 2.536487/3.871388 percent. `filled-complete-proofs-audit-v6.json` independently replays
the complete raw-model state correspondence and verifies both 129-output/530-state SAT
proofs, six receipts and 36 artifacts. Every one of the 41 physical geometry layer/datatype
regions equals the previously checked GDS.

The post-run release audit finds 319 empty copied files, while every recorded original
byte remains available in the run/project/workflow trees. The original bundle and manifest
stay unchanged. A separate complete reconstruction verifies all 445 original manifest
hashes and the unchanged release identity. Its final-controller output is reconstructed
only after matching the original recorded SHA-256 exactly. The complete audit is
`filled-release-recovery-v6/audit.json`
(`3e59218b003f940603d1d78ebc1fd156a93169763355815cff5f06e394b63b07`).
The whole-phase supervisor finishes in 1,562.51 seconds, with empty descendant cleanup
under the original 14,400-second wall, 86,400-second CPU, 12,288 MiB and six-CPU limits.
Five owner-dependent checks remain unknown; policy engineering readiness and sign-off
approval remain false. Development verification and clean-host native replay remain open.

The extraction excludes device/substrate conduction, and the
pinned placer does not model the added DRCFILL shapes; full-layout DRC remains required.

The [resource supervisor](../scripts/qualification/compute_budget.py) applies one wall/CPU
budget to each complete benchmark phase, pins CPU affinity, restricts per-process address space,
and samples aggregate RSS every 50 ms. Final CPU accounting includes reaped descendants.
Aggregate memory is sampled rather than enforced by a kernel cgroup, so short memory peaks
can be missed. Its Linux [child-subreaper](https://man7.org/linux/man-pages/man2/PR_SET_CHILD_SUBREAPER.2const.html)
keeps detached descendants available for cleanup and accounting. Tests cover concurrent CPU
and memory use, nonzero exits, detached grandchildren ignoring termination, and a successful
parent leaving a child behind. This execution status does not establish functional or physical
acceptance. The [serial harness](../scripts/qualification/comparison.py) gives common preparation
and each repair run the same respective phase limits, charges the common measurement to
every arm, and does not transfer unused common budget into repair. It retains blocked cases,
all three tuner seeds and independent repeats of accepted deterministic results. A completed
controller is insufficient for acceptance when its supervisor failed or its source guard changed.
The [protocol guard](../scripts/qualification/comparison_protocol.py) binds all ten cases,
source groups, workflow, controller archives, tools, technology, constraints and resources.
Development controls cannot authorize held-out physical preparation. The final evaluation
freeze remains pending. The [independent reporter](../scripts/qualification/comparison_report.py)
is implemented: it reloads complete release evidence, rejects partial qualifications after
budget failure, verifies worker commands and resource receipts, and requires every tuner seed
and accepted deterministic repeat. Whole-phase accounting includes supervisor and dispatch
cost. The [benchmark protocol](benchmark-protocol.md) defines recovery, matched time-to-closure
and no-lower-closure-rate scoring; actual full-corpus native evaluation remains pending.

The [functional admission command](../scripts/qualification/heldout_admission.py) checks pinned
complete sources, parameters, completion markers and retained artifact hashes. SHA passes the
three unchanged upstream tests plus ten SHA-256/SHA-224 vectors including ten-block messages.
UART passes nine loopback transfers, backpressure, overrun, framing and reset checks. SPI
passes ten full-duplex transfers, continuous selection and reset checks. Wrong-output native
controls fail the intended assertions for all three blocks. Results are in the new batch's
`functional-admissions/` directory; the physical projects and held-out evaluation are not yet
executed. The source fixtures and testbenches are pinned in `qualification/fixtures/heldout/`.

The five additional development blocks pass pinned functional admission: AES decryption,
GCD, the complete RV32I core, PicoRV32 with all upstream defaults, and the complete 64-bit
Mock ALU. Together with AES encryption, the full matrix tile and the three reserved blocks,
this supplies ten source-admitted cases. GCD, RV32I, PicoRV32 and Mock ALU have fresh SKY130
projects. AES decryption retains a strict lowering failure on 640 undriven memory-padding
bits; neither its state nor its undefined reads are replaced to force a pass. Mock ALU's
embedded ASAP7 cell functions are adapted for parsing with complete four-state native
comparison for all eight instantiated stateless cells and a rejected wrong-inverter control.
This does not constitute ASAP7 physical-platform bring-up or ISA certification.
GCD's baseline passes all nine electrical/timing views and final equivalence, but fails source
equivalence. The earlier claim that both proofs passed was incorrect. Its verified retained
release and a fresh harness control have identical reference, mapped and source netlists and
reproduce the failure. The prepared transition models have 34 source and 35 mapped state bits,
so the supported bijective transition method rejects the correspondence; the clock-event
fallback leaves 49 equivalence cells unproven. No out-of-memory diagnostic establishes the
cause of that failure. The control retains GCD as blocked for every arm and all three tuner
seeds, without treating electrical closure as a verified success.
PicoRV32's baseline fails in detailed routing: TritonRoute rejects the
`zero_` ground signal net as unroutable. The full source is retained, including its undefined
values; the failure remains in the corpus. RV32I and Mock ALU complete their first native
assessments with electrical violations. RV32I's final-equivalence stage and Mock ALU's
source-equivalence stage run out of Minisat memory at the original 4096 MiB bound; these are
unproven implementations. Verification replays use copies of the exact measured checkpoints
and an 8192 MiB proof bound, retaining the complete original proof scope. RV32I's complete replay
still exhausts Minisat memory in final equivalence. Mock ALU's fresh replay uses an isolated
copy of its archived verifier: all 43 original workflow files and the 64-file package snapshot
are checked before execution. It now completes with final equivalence passed and 64 source
equivalence cells unproven. The source transition checker does not support its initialized
registers, and the complete clock-event fallback exits with that unproven result; this replay
does not report an out-of-memory exception. Its supervisor exits successfully and cleans all
descendants, which does not establish proof success. The original cancelled retry remains
retained. These engineering runs are terminal; performance comparisons must still run serially
with identical declared CPU and memory allocations.

The pinned upstream AutoTuner search and Trainable run locally through the guarded native
executor, without a Ray cluster or model call. Controller controls retain failed trials and
reject clock tuning and command injection. The first native operational trial was cancelled
after a raw-metrics reader rejected legitimate repeated route-overhead keys; its incomplete
trial, resource record and manual intervention are retained. The corrected reader requires
unique activation evidence and native repair in SS, TT and FF. That complete 20/20 control
still fails electrical closure without verification regressions. No equal-budget advantage
or held-out result is claimed. A separate native development control
now replays 27 loads against the original nine-view extracted evidence. Placement estimates
underestimate those loads by 2.69–19.43%. Repair starts from the original extracted loads and
uses placement estimates for changed nets; native preparation preserves 6,823 unaffected DEF
net records and marks 4,224 nets for fresh routing. Routing completes with zero router DRC
findings, but OpenROAD then crashes during antenna-diode insertion. A fresh development
variant reloads route guides to initialize the complete native net table before that step;
its complete native qualification now passes both proofs, DRC, LVS and ERC, and closes all
nine electrical/timing views. Worst capacitance/slew margins are 3.754610/7.576948 percent and
setup/hold slack is 89.210701/0.221530 ns. Magic antenna remains failed at 89 findings and
density remains unknown. `native-antenna-map-qualification-audit.json` verifies the protected
inputs, source-load calibration, release hashes and successful supervisor cleanup.
The guide initialization is now shared by buffer, resize and native repair.
`shared-antenna-flow-integration-audit.json` verifies that its generated command sequence
matches the fully qualified development variant, excluding that variant's debug checkpoint
write and comments. Both native and custom repair now close this development case; advantage remains
unmeasured. The failed attempt and stack trace remain retained.
An earlier incremental global-route control failed inside the resizer with RSZ-0074 and is
retained as a failed development attempt.
The guarded native executor now reproduces that exact prepared checkpoint and routing flow.
Its native receipts, protected inputs and 27 source-load samples pass a separate audit.
Multi-scene electrical-report aggregation is explicitly excluded from per-corner replay
claims; complete final acceptance still requires the nine extracted views. The real pinned
AutoTuner controller passes new controls for stopping after the first accepted closure and
retaining an uncalibrated trial and an intentional execution failure before a later closure.
Those controls mock the native callback and do not constitute ASIC comparisons.

The canonical common AES measurement in `native-aes-tuner-control-v4/` completes with both
full proofs, nine-view timing replay, zero router DRC, Magic/KLayout DRC, LVS and ERC passed.
Its release SHA-256 is `69b6af1c7f04a96b6ff7270a833ab8085db5f9ff43e07710df5e0c20d82078b5`.
Electrical margins remain negative, Magic antenna fails and density remains unknown. Tuner
startup then fails because its Python build lacks `pidfd_open`; the handoff correctly stops
before any held-out execution. The parent supervisor uses a Python build with that support.
Resource-policy validation now works in both interpreters, while actual supervision still
requires pidfd opening/signaling and `/proc` before starting a child. The real tuner interpreter
passes protocol validation and pinned upstream imports under that supervisor in
`tuner-worker-startup-preflight-v1/`; this preflight makes no ASIC candidate.

A fresh canonical common measurement and real seed-7 callback control now run under
`native-aes-tuner-control-v5/`, using `comparison-control-protocol-v6/`. The project guard
permits only the admitted top substitution and preserves every other flow byte, technology
asset and original constraint. The reporter accepts OpenSTA's single-precision representation
of the frozen 100 ns clock while rejecting a changed period or additional clock. All earlier
attempts, source archives and resource records remain retained; none changes the SDC or
establishes a comparative-performance advantage.
The fresh common measurement now completes and exactly reproduces the previous canonical
routed ODB, netlist, DEF, all nine-view metrics and verification gate statuses. Its release is
`b68f6d3a4c15c3a43d298b2c379858f6db25fa36d2fb6935f50a199429243933`, bound in
`canonical-aes-common-independent-repeat-audit-v1.json`. This development repeat does not
replace the required repeats in the eventual frozen evaluation. The real upstream seed-7
controller completes its first 20/20 native candidate with both full proofs, zero router DRC,
Magic/KLayout DRC, LVS and ERC passed. Its 45 sampled source-load comparisons across nine
views and three SS/TT/FF repair calls are independently recalibrated from retained artifacts.
`real-upstream-tuner-trial1-qualification-audit-v1.json` verifies the protected sources, complete
release and absence of verification regressions. The candidate improves the baseline but
remains electrically unclosed: capacitance/slew margins are -14.719096/-9.149516 percent,
with setup/hold slack 89.221032/0.221460 ns. The real controller retains that partial improvement
and then selects its second, 30/30 candidate after complete qualification. This candidate closes
all nine electrical/timing views: capacitance/slew margins are 3.754610/7.576948 percent,
with setup/hold slack 89.210701/0.221530 ns. Both complete proofs, native router DRC,
Magic/KLayout DRC, LVS and ERC pass. Antenna remains failed and density unknown.
`real-upstream-tuner-trial2-qualification-audit-v1.json` independently verifies the release,
protected sources, calibration and selection against both the original baseline and trial 1.
The complete development control passes its phase budget with zero model calls or manual
interventions; this establishes controller operation, not comparative advantage.
The declared `comparison-handoff-v3.json` has independently rechecked the completed control,
source identities and descendant cleanup. It froze the ten-case evaluation as
`heldout-comparison-protocol-v3/protocol.json` (SHA-256
`82a02a2fa4945570562f79de0321b05134591a0792bccc7b714fa41288338edc`)
and started the serial comparison with AES. Physical evaluation and the independent
full-corpus report are now complete, as recorded below. Its isolated negative control
confirms that a failed development control creates neither held-out settings nor a comparison.

Within that frozen batch, the fresh AES common and declared no-repair model-off phases are
fully audited. The first native 30/30 phase closes all nine original electrical/timing views
and passes complete source/final proofs, DRC, LVS and ERC without verification regressions.
Its whole-phase budget and descendant cleanup pass.
`benchmark-aes-native-qualification-audit-v1.json` binds the independent audit to release
`79107a37a4269ebeb8ec44f59868ab4a2cba356aa6205934ea882eb7d7826ef5`.
The fresh common repeat now passes complete qualification and independently reproduces the
exact geometry, netlist, DEF, nine-view metrics and gate outcomes. Its budget and cleanup pass;
`benchmark-aes-common-repeat-audit-v1.json` retains the audit. The native repair replay now
passes complete qualification, budget and cleanup checks and exactly reproduces the first
native geometry, netlist, DEF, nine-view metrics and gate outcomes.
`benchmark-aes-native-independent-repeat-audit-v1.json` independently verifies both baselines
and both repaired native phases. The first custom candidate passes complete proofs, DRC, LVS
and ERC but is rejected for six per-view slew regressions under the original acceptance rules.
Its capacitance improvement does not establish closure. The solver retains the baseline;
`benchmark-aes-custom-candidate1-rejection-audit-v1.json` independently verifies the rejection.
Candidate 2 also passes both complete proofs, DRC, LVS and ERC, but is rejected for aggregate
and three SS-view capacitance regressions. Its improved slew remains negative.
`benchmark-aes-custom-candidate2-rejection-audit-v1.json` independently verifies the complete
qualification, original constraints and rejection. Candidate 3 passes complete proofs, DRC,
LVS and ERC and is selected without regression, but its capacitance/slew margins remain
negative at -18.680460/-18.570756 percent. The custom arm finishes its original three-candidate
budget with a partial improvement and no electrical closure. Its whole-phase wall/CPU times
are 2,452.596/3,333.121 seconds; budget and descendant-cleanup checks pass.
`benchmark-aes-custom-qualification-audit-v1.json` independently verifies the selected release,
all three decisions, complete proofs, source identities and original nine-view constraints.
This partial result has not been independently repeated and is not a scored closure.
Native repair reproducibly closes this AES baseline; custom repair does not close it within
the frozen candidate budget. Real AutoTuner seed 1 now closes all nine original views in two
native trials. Its selected 30/20 candidate has capacitance/slew margins of
47.326815/16.437535 percent and passes complete proofs, DRC, LVS, ERC and timing.
`benchmark-aes-tuner-seed1-qualification-audit-v1.json` independently verifies both decisions,
source-load replay, complete proofs, the upstream score, early stopping, whole-seed resource
budget and descendant cleanup. Repair-phase wall/CPU times are 2,899.937/4,874.884 seconds;
the common baseline's cost is accounted separately under the frozen protocol. Seed 7 also
closes all nine original views in two trials, selecting 30/30 margins. Its complete proofs,
selection history, calibrated replay, score, early stop, resource budget and cleanup pass the
independent `benchmark-aes-tuner-seed7-qualification-audit-v1.json`. Its routed ODB, DEF,
netlist, metrics and gate outcomes exactly match the qualified native reference. Repair-phase
wall/CPU times are 2,964.723/4,920.401 seconds. Seed 42's second trial, with 10/30 margins,
passes complete proofs, DRC, LVS and ERC. Its capacitance/slew margins are
-0.577487/3.622652 percent, so it remains unclosed and receives the upstream error score.
`benchmark-aes-tuner-seed42-trial2-qualification-audit-v1.json` independently verifies the
full qualification, protected inputs, all nine views, 45 source-load comparisons and selection
as a partial improvement. The third and final allowed trial, with 30/10 margins, passes
all nine electrical/timing views, complete proofs, DRC, LVS and ERC. Its capacitance/slew
margins are 47.326815/16.467101 percent, but antenna findings increase from the incumbent's
133 to 147. Both antenna metric regression checks reject it. The selected result remains
the unclosed second trial, and all three trials receive the upstream error score.
`benchmark-aes-tuner-seed42-qualification-audit-v1.json` independently verifies every trial's
complete qualification, original inputs, source calibration, selection and score, plus the
whole-seed budget and cleanup. Repair-phase wall/CPU times are 4,330.478/6,935.813 seconds.
`benchmark-aes-whole-case-audit-v1.json` verifies all four arms, all three seeds, the fresh
common repeat and the native repair's exact repeat. AutoTuner closes two of three seeds;
the native reference is the only AES arm satisfying the frozen closure/repeat gate.
Fresh failure-retention audits preserve AES decryption and GCD in the ten-case denominator
with every arm blocked, including all three tuner seeds. The diagnostics independently
confirm 640 undriven lowering bits for AES decryption and 49 unproven source-equivalence
obligations for GCD. GCD passes final equivalence and all nine electrical/timing views but
remains unproven at the source boundary. Matrix's common baseline has a verified nine-view
analysis under the original 100 ns constraints. Capacitance/slew margins are
6.522728/-15.391547 percent, with setup/hold slack of 78.473619/0.106351 ns; only slew fails,
in all three slow-corner RC views. `benchmark-matrix-common-analysis-audit-v1.json` verifies
202 native artifacts, 18 replay receipts, all 31 prepared/runtime input identities and the
original raw and normalized executable constraints. Its complete source proof now passes
257 outputs and 4,015 next-state bits across 642 unique cones.
`benchmark-matrix-common-source-proof-audit-v1.json` verifies all 3,879 proof artifacts,
642 successful native cone receipts, the bijective state correspondence, checker/library
identities and the original reference/mapped bytes. Final equivalence also passes the same
complete output/state scope, with one unique cone. The combined
`benchmark-matrix-common-proofs-audit-v1.json` verifies all 33 final-proof artifacts and its
native receipt, the complete source-to-mapped-to-implemented netlist chain, and matching
clock, normalization and checker/library identities. The completed native layout receipts also
pass independent artifact verification: KLayout/Magic DRC report zero violations and Netgen
matches uniquely. Antenna retains 75 findings and density completes with 259 findings.
`benchmark-matrix-common-qualification-audit-v1.json` verifies the full common-phase and
model-off qualification, original nine views, complete proofs, resource policy and terminal
cleanup. ERC passes. The common phase uses 11,188.67 seconds wall time, 38,275.58 CPU seconds
and 3,932,440 KiB peak memory within its original limits. Model-off retains the identical,
electrically unclosed baseline. Native repair passes independent calibration replay for 72
source-load comparisons across eight exported nets and all nine views, with three SS/TT/FF
repair calls using 30/30 margins. Its routed analysis passes all 91 original electrical/timing
checks without gap regressions: capacitance/slew margins are 24.118901/23.906410 percent and
setup/hold slack is 78.492150/0.055843 ns. The independent
`benchmark-matrix-native-analysis-audit-v1.json` verifies 202 native artifacts, 18 timing
receipts, all 53 prepared/runtime inputs, the protected source contract and unchanged
constraints. Both complete candidate proofs now pass independent audit over all 257 output
and 4,015 matched next-state bits. `benchmark-matrix-native-proofs-audit-v1.json` verifies
3,879 source-proof and 33 final-proof artifacts, 642 source and one final native cone receipts,
bijective state correspondence, the complete source-to-mapped-to-routed netlist chain and
pinned checker/library/clock/normalization identities. Formal verification uses the pinned TT
library under the existing workflow; all three PVT libraries remain bound to the nine-view
timing analysis. `benchmark-matrix-native-qualification-audit-v1.json` now verifies the complete
first native phase and its selection against the common baseline. All nine original
electrical/timing views close; complete proofs, KLayout/Magic DRC, LVS and ERC pass, with no
gap or verification regressions. Antenna and density retain the baseline's 75/259 findings.
The phase uses 10,720.39 seconds wall time, 39,479.49 CPU seconds and 3,989,932 KiB peak memory;
the original limits and descendant cleanup pass. Its release is
`6c118761c6bf392580925d5ac5fe36d5e3dfdfe1d7439fc56ac3b23ce0c2bef0`.
The fresh common run independently reproduces the exact routed ODB, DEF, netlist and all
nine-view metrics. `benchmark-matrix-common-repeat-analysis-audit-v1.json` verifies 202 native
artifacts, 18 timing receipts and all 31 local prepared/runtime input hashes. Thirty input
files are identical across runs. The fresh unsigned requirements draft reissues its generation
and expiry timestamps with the same seven-day duration; every other field, including limits,
boundary conditions and all nine scenarios, is identical. Both original file hashes and this
metadata difference are retained. Both complete common source/final proofs now pass
independent audit over all 257 outputs and 4,015 matched next-state bits.
`benchmark-matrix-common-repeat-proofs-audit-v1.json` verifies all 3,912 proof artifacts and
643 native cone receipts, bijective state correspondence, pinned checker/library/clock
identities and the same original-source-to-mapped-to-routed netlist chain as the first common
run. `benchmark-matrix-common-repeat-qualification-audit-v1.json` now verifies the complete
common repeat: exact geometry, nine-view metrics and verification outcomes, with both complete
proofs, KLayout/Magic DRC, LVS and ERC passed. Antenna/density retain 75/259 findings and the
original slow-corner slew failure remains. The phase uses 13,627.28 seconds wall time,
50,199.03 CPU seconds and 3,935,156 KiB peak memory within the original limits, with no
remaining worker descendants. The required independent native repair replay now reproduces
the first native phase's exact routed ODB, DEF, netlist and all nine-view metrics, with all
91 original electrical/timing checks passing and no gap regressions.
`benchmark-matrix-native-repeat-analysis-audit-v1.json` verifies 202 native artifacts, 18
timing receipts, all 53 prepared/runtime input hashes and the unchanged source/resolved SDC.
`benchmark-matrix-native-repeat-calibration-audit-v1.json` independently replays all 72
source-load comparisons across eight nets and nine views, with three SS/TT/FF repair calls.
The three source SPEFs differ from the first run only in their date headers; every other byte
and all calibrated load values match. Both original file hashes and the metadata differences
are retained. `benchmark-matrix-native-repeat-proofs-audit-v1.json` now verifies both complete
proofs over all 257 outputs and 4,015 next-state bits: 3,912 retained artifacts, 643 native
cone receipts, bijective state correspondence and the original source-to-mapped-to-routed
netlist chain, with the pinned checker/library/clock identities.
`benchmark-matrix-native-independent-repeat-audit-v1.json` now verifies both common baselines
and both native repair phases through the frozen reporter's complete arm gate. The common
measurements match, and both native repairs reproduce the exact geometry, all nine-view
metrics and verification outcomes. Fresh KLayout/Magic DRC, LVS and ERC pass; antenna/density
retain 75/259 findings. The repeat phase uses 12,221.80 seconds wall time, 49,984.79 CPU seconds
and 3,979,420 KiB peak memory within the original limits, with no remaining worker descendants.
The native arm meets its frozen deterministic electrical closure and repeat gate. Engineering
sign-off remains unapproved, and the custom arm is running.
The first custom candidate independently passes all 91 original electrical/timing checks
across nine views, without gap regressions. Its eight-net batch inserts sixteen buffers and
rewires 2,029 sinks; capacitance/slew margins are 6.522728/0.091741 percent, with setup/hold
slack of 78.480866/0.106354 ns. `benchmark-matrix-custom-candidate1-analysis-audit-v1.json`
verifies the frozen proposal, solver and runner, application receipt and delta, all 202 native
analysis artifacts, eighteen timing receipts, forty prepared/runtime input hashes and all
thirty-one protected original inputs. The input ODB matches the frozen checkpoint; the applied
buffered ODB and generated native flow are bound to the receipt and frozen templates.
`benchmark-matrix-custom-candidate1-proofs-audit-v1.json` now independently verifies both
complete proofs over all 257 outputs and 4,015 matched next-state bits: 642 source cones and
one final cone, all 3,912 retained artifacts and 643 native cone receipts, bijective state
correspondence, the unchanged original source/mapped inputs and custom routed netlist, and
pinned checker/library/clock identities.
`benchmark-matrix-custom-candidate1-klayout-audit-v1.json` independently verifies zero fresh
KLayout DRC violations, all six completed native artifacts, all forty prepared/runtime inputs,
the exact frozen streaming script/map and the custom routed DEF-to-GDS binding.
`benchmark-matrix-custom-candidate1-layout-audit-v1.json` now verifies all eighteen artifacts
and five completed stream/KLayout/Magic/CDL/Netgen receipts. KLayout/Magic DRC report zero
violations, LVS matches uniquely, and the baseline's 75 antenna findings remain without
regression. `benchmark-matrix-custom-qualification-audit-v1.json` now independently verifies
the complete first custom phase: all 91 original electrical/timing checks across nine views,
both complete proofs, DRC/LVS/ERC, protected proposal/source identities and selection of the
first candidate with immediate stopping. Density completes with the baseline's 259 findings
retained; antenna remains at 75. The phase uses 11,645.36 seconds wall time, 47,642.14 CPU
seconds and 3,970,576 KiB peak memory within the original limits, with empty terminal cleanup.
Its release is `e4be9709c333b6754f518f80a15ddd36d27a628d7653ed14a86b7b29301ef9b1`.
The required independent custom repeat has started from the already-qualified second common
baseline. `benchmark-matrix-custom-repeat-analysis-audit-v1.json` now independently verifies
the repeated native application, all 202 analysis artifacts, eighteen timing receipts, forty
local prepared/runtime input hashes and the protected own-baseline source contract. Routed
ODB, DEF and netlist hashes and all nine-view metrics exactly reproduce the first custom
phase; all 91 original checks pass without gap regressions. Both runs retain their own
baseline input hashes, including the declared requirements-draft timestamp difference.
`benchmark-matrix-custom-repeat-proofs-audit-v1.json` now independently verifies both complete
repeated proofs over all 257 outputs and 4,015 next-state bits, all 3,912 artifacts and 643
native cone receipts, bijective state correspondence, the exact first custom source/mapped/
final netlist identities and pinned checker/library/clock bindings.
`benchmark-matrix-custom-repeat-klayout-audit-v1.json` independently verifies zero repeated
KLayout DRC violations, all six completed native artifacts, all forty local prepared/runtime
input hashes, the exact frozen streaming script/map and the repeated custom DEF-to-GDS
binding. `benchmark-matrix-custom-repeat-layout-audit-v1.json` now verifies all eighteen
artifacts and five completed stream/KLayout/Magic/CDL/Netgen receipts. KLayout/Magic DRC are
zero, LVS matches uniquely, and the first custom phase's 75 antenna findings reproduce exactly.
`benchmark-matrix-custom-independent-repeat-audit-v1.json` now independently verifies both
common baselines and both custom repairs through the frozen reporter's complete arm gate.
The repairs reproduce exact routed ODB/DEF/netlist hashes, all nine-view metrics and
verification outcomes. Both complete proofs, DRC/LVS/ERC, first-candidate selection and
immediate stopping pass; antenna/density retain 75/259 findings. The repeated phase uses
11,581.19 seconds wall time, 47,278.66 CPU seconds and 3,971,016 KiB peak memory within the
original limits, with empty terminal cleanup. Its release is
`4c2651a5ef84b8c58a8b2b66859a3611ba3b732991b44024c77cef5c53cb5023`.
The custom arm meets its frozen deterministic electrical closure and repeat gate; engineering
sign-off remains unapproved. The first real Matrix AutoTuner seed has completed. Its initial
20/20 native trial now independently passes all 91 original electrical/timing checks across
nine views. `benchmark-matrix-tuner-seed1-trial1-analysis-audit-v1.json` verifies 202 native
artifacts, 18 timing receipts, all 53 prepared/runtime inputs and the protected original
source/constraints. Capacitance/slew margins are 18.961521/15.221084 percent; setup/hold
slack is 78.489443/0.001725 ns. The prior calibration audit verifies 72 extracted-load
comparisons and three repair calls. Both complete proofs now pass independent audit over
all 257 outputs and 4,015 next-state bits. The source proof verifies 4,272 obligations across
642 unique cones; the final proof verifies all obligations with one unique cone. The
`benchmark-matrix-tuner-seed1-trial1-proofs-audit-v1.json` record verifies all 3,912 proof
artifacts and 643 native cone receipts, bijective state correspondence and the original
source-to-mapped-to-routed chain, clock, checker and library identities. Complete layout
qualification now passes DRC/LVS/ERC, with antenna/density retaining 75/259 findings.
`benchmark-matrix-tuner-seed1-qualification-audit-v1.json` independently verifies the complete
seed, upstream HyperOpt initial point and AutoTuner score of 2151.055467, selected trial 1,
immediate stopping and empty cleanup. The phase uses 13,914.49 seconds wall time, 57,566.81
CPU seconds and 4,361,884 KiB peak memory within its original limits. Its release is
`570e1a2cd2d75a8dda6f8583a60fc8a69b88bb6f0ec072cbb5989566a6fd85a6`.
Seed 7's initial 20/20 trial now independently passes all 91 original electrical/timing
checks across nine views. `benchmark-matrix-tuner-seed7-trial1-analysis-audit-v1.json`
verifies 202 native artifacts, 18 timing receipts, all 53 prepared/runtime inputs and the
protected source/constraints. Capacitance/slew margins are 18.961521/15.221084 percent;
setup/hold slack is 78.489443/0.001725 ns. Both complete proofs now independently verify all
257 outputs and 4,015 next-state bits. `benchmark-matrix-tuner-seed7-trial1-proofs-audit-v1.json`
verifies all 3,912 proof artifacts and 643 native cone receipts, bijective state correspondence
and the complete source-to-mapped-to-routed chain, clock, checker and library identities.
KLayout DRC independently passes with zero violations. The
`benchmark-matrix-tuner-seed7-trial1-klayout-audit-v1.json` record verifies six native
artifacts, the frozen streaming script/map, actual routed DEF/GDS and all 53 inputs.
The complete stream/KLayout/Magic/CDL/LVS audit verifies 18 artifacts and five receipts,
with zero DRC violations in both decks and uniquely matched LVS. The complete seed now
passes independent comparison qualification in
`benchmark-matrix-tuner-seed7-qualification-audit-v1.json`: ERC has zero violations,
upstream HyperOpt search and score replay pass, trial 1 is selected with immediate stopping,
and the whole-seed resource budget and empty cleanup verify. It uses 12,094.57 seconds wall
time, 48,010.22 CPU seconds and 4,360,284 KiB peak memory. Its release is
`ee51459718fbf10fad36135bc464ec37730bf58936a227d49223caff7d020795`.
Antenna/density remain failed at 75/259 findings, unchanged from the baseline; sign-off is
unapproved. Seed 42's initial 20/20 trial now independently passes all 91 original
electrical/timing checks across nine views. The
`benchmark-matrix-tuner-seed42-trial1-analysis-audit-v1.json` record verifies 202 artifacts,
18 native timing receipts, all 53 prepared/runtime inputs and the protected original
source/constraints. Capacitance/slew margins are 18.961521/15.221084 percent; setup/hold
slack is 78.489443/0.001725 ns. Its complete source-to-mapped proof now independently
verifies all 257 outputs and 4,015 state bits, bijective state correspondence, 3,879
artifact hashes and 642 native cone receipts in
`benchmark-matrix-tuner-seed42-trial1-source-proof-audit-v1.json`. Both complete proofs now
independently verify all 257 outputs and 4,015 state bits, 3,912 artifact hashes and 643
native receipts in `benchmark-matrix-tuner-seed42-trial1-proofs-audit-v1.json`. KLayout DRC
passes with zero violations; `benchmark-matrix-tuner-seed42-trial1-klayout-audit-v1.json`
verifies six native artifacts, frozen streaming templates/map, the actual routed DEF/GDS
and all 53 inputs. `benchmark-matrix-tuner-seed42-trial1-layout-audit-v1.json` verifies all
18 stream/KLayout/Magic/CDL/LVS artifacts and five receipts, zero DRC violations in both
decks and uniquely matched LVS. The complete seed passes independent comparison
qualification in `benchmark-matrix-tuner-seed42-qualification-audit-v1.json`: ERC checks
664,146 power pins with zero violations, upstream search/score replay passes, trial 1 is
selected with immediate stopping, and the original whole-seed budget and empty cleanup
verify. It uses 10,469.88 seconds wall time, 39,800.52 CPU seconds and 4,372,544 KiB peak
memory. Its release is `56758e18a1ed8656dc884dcdc1e3f5e630d0bed73faf30348472aaa533ea8ddc`.
Antenna/density retain 75/259 findings; sign-off remains unapproved.

`benchmark-matrix-whole-case-audit-v1.json` independently verifies the complete Matrix
development comparison, including all four arms, matching common/native/custom repeats
and tuner seeds 1/7/42. End-to-end costs include the shared checkpoint; native/custom use
the first qualified run and tuner uses the median of all three declared seeds.

| Arm | Electrical closure | Runs | End-to-end seconds |
| --- | --- | ---: | ---: |
| Model-off | Unclosed | 1 | — |
| Native repair | Closed | 2 | 21,909.06 |
| Custom repair | Closed | 2 | 22,834.04 |
| AutoTuner | Closed | 3 | 23,283.25 |

Custom repair takes 4.22 percent more end-to-end time than native repair here. The
completed full-corpus comparison below does not meet the custom repair adoption gate.

`matrix-antenna-feedback-inventory-v1.json` verifies that all 75 Magic antenna marker
locations and feedback bytes are identical across the common checkpoint, native repair,
custom repair and tuner seed 1, despite four different routed checkpoints. Four native
Magic receipts and 24 artifact hashes verify; 22 markers are on metal1 and 53 on metal2.
The separate native-closed Matrix engineering copy now has exact ownership for all 75
markers. Its 393 extracted port boxes uniquely calibrate five DBU per Magic unit; the
mapper covers 1,174,051 native wire/via shapes, 1,745 routed RECT patches, 702,263 connected
master-pin shapes and 535 boundary-pin shapes. A metal-only interpretation leaves six
unmapped markers and two false projected supply intersections. Magic's [official antenna
documentation](https://github.com/RTimothyEdwards/magic/blob/1d42dfcdf6cd91df7a59198477324c2ca78ba439/doc/html/antennacheck.html)
explains that feedback includes both gates and offending metal. Exact poly/diff gate
rectangles and cell-local conductor connectivity identify eight gate markers; full
reported-plane coverage identifies the other 67 metal markers. All belong to `w_data[40]`,
`w_data[44]`, `w_data[45]` and `w_data[47]`, at receivers `hold422/A`, `hold387/A`,
`hold397/A` and `hold395/A`. Native pin geometry calibrates both R0/MX orientations.
`matrix-antenna-ownership-audit-v1.json`
(`8505e55fd7b224325091b19efd0e556bd1596bc08c2c945900603c0364365740`)
binds the complete mapping and retains its earlier incomplete interpretation.

`matrix-antenna-diode-plan-v1/plan.json` proposes one legal `diode_2` site per affected
receiver, each 1.835 micrometres away by Manhattan distance. It reuses the existing legal-site
search and checks all obstacles and site reservations. The native application now adds
the four diodes and removes seven ordinary fillers, preserving all 391 original port
geometries, 43,846 unrelated regular routed-net records and all fixed PG geometry through
serialization. The four target nets are deliberately unrouted for the next native routing
step. `matrix-antenna-diode-application-audit-v1.json`
(`8a1ff024ed41b5b5915f102ed24b8249975d8a7d5dc82dbe35b28f0d21ccf286`)
binds 75 artifacts, the native receipt and completed resource ledger. It preserves all
53 original inputs in the new 67-input engineering project. Fresh routing, all original
nine-view checks, complete proofs and full layout verification remain required. The frozen
comparison is unchanged, and independent antenna closure has not yet been measured on the new trial.

The first fresh Matrix qualification completes detailed rerouting and reports zero native
antenna violations, then aborts with `std::bad_alloc` in full-chip `drt::check_drc` under
the unchanged 4 GiB implementation limit. The complete routed checkpoint remains saved
as `scenario-initial-extraction.odb`; no analysis/proof/independent-layout success follows
from this failed run. A fresh two-thread DRC process on the exact checkpoint also exhausts
4 GiB. A one-thread full-chip control also exhausts the same limit. All failures and
completed supervisor cleanup remain retained. The complete 16-window die partition
finishes at the original limit, reporting six LI1 findings. Five fixtures pass 25 native
checks for clean layers, window boundaries, outside-window isolation, native worker
boundaries and coincident multi-net shorts; each full result equals the union of its
window results. The marker counts are not summed across shared boundaries.
`matrix-window-drc-inherited-v1/result.json` reproduces the six reported findings
byte-for-byte on the original checkpoint. All six routed-net records are unchanged;
only the four diode-target input routes differ. The findings remain unmet while their
pin-access geometry is inspected. These controls do not waive native or independent DRC.

Current public/private wheel replay passes 80 source/runtime byte checks, all 91 wheel
RECORD entries, both CLI helps and the inactive-entitlement negative control. A second
replay passes offline in an isolated Ubuntu Base 24.04 userspace; the source checkout
and host library trees are absent. The [official Ubuntu archive and checksum list](https://cdimage.ubuntu.com/ubuntu-base/releases/noble/release/)
pin image SHA-256 `e77b6f10c2590cef872b33ee9f635a0e3fd1f57fb074c0e52b5c7f56147a0c86`.
`m3-package-replay-v1/report.json` and `m3-ubuntu-rootfs-v2/report.json` retain the wheel,
package, runtime and command identities. Docker's WSL integration is unavailable; the
working replay uses user namespaces. The first read-only extraction mount rejection
remains recorded. Native EDA installation and exact design replay in this environment
have not yet run, so this does not complete M3.
The frozen comparison's AES antenna remains failed and density unknown. The completed full-corpus evaluation
does not meet the custom repair adoption gate.

`benchmark-mock-alu-common-analysis-audit-v1.json`
independently verifies 202 analysis artifacts, 18 native timing receipts, 32 runtime inputs
and 100 preparation artifacts, including the admitted top, default parameters and source
bindings. OpenROAD and standalone OpenSTA outputs match exactly across all nine views;
162 numeric values replay against the cached analysis under the original 100 ns constraints.
The baseline meets 83 of 91 raw checks. Eight capacitance/slew checks remain unmet across
the three slow-corner RC views and aggregate limits: worst margins are -11.956419/-9.710353
percent. Setup/hold slack is 55.504525/0.100733 ns.
`benchmark-mock-alu-common-equivalence-audit-v1.json` independently verifies the complete
mapped-to-routed proof over all 64 outputs and 1,413 state bits, bijective state
correspondence, 1,477 obligations, 33 artifact hashes and one native cone receipt. The
source proof remains unproven: the transition checker declines initialized registers,
and the native clock-event attempt ends with 64 unproven cells. Seven source preparation,
validation and equivalence receipts verify, including the failed native assertion. The
full source-to-layout chain remains unqualified.
`benchmark-mock-alu-whole-case-audit-v1.json` independently verifies the complete failed
case, all four blocked arms and tuner seeds 1/7/42, 390 release artifacts, and 23 layout
artifact references across seven native receipts. KLayout reports one `m2.x` DRC
violation; Magic reports zero DRC violations and 33 antenna findings. LVS matches
uniquely and ERC checks 160,844 power pins with zero violations. Density is unknown:
the pinned deck rejects this block below its 700 um by 700 um supported window.
The phase uses 6,465.75 seconds wall time, 8,102.04 CPU seconds and 4,490,728 KiB peak
memory, within its original limits, with empty cleanup. Its release is
`87cde8e8839bc3c1a38511c5006571b0757b18d5673e007dfe7d4e4620e34de8`.
The case remains in the full ten-design denominator; sign-off is unapproved.

`benchmark-picorv32-whole-case-audit-v1.json` independently verifies PicoRV32's complete
failed-common case with the full admitted top, all 26 parameter values, 29 runtime inputs,
46 preparation artifacts and the original nine-view/100 ns implementation strategy.
TritonRoute rejects net `zero_` of signal type `GROUND` with `DRT-0305`. Timing analysis
does not complete and functional/layout qualification is unavailable. All four arms and
tuner seeds 1/7/42 remain blocked by that common failure. The phase uses 163.17 seconds
wall time, 304.72 CPU seconds and 694,400 KiB peak memory, within the original limits,
with empty cleanup. The failed case remains in the full ten-design denominator.
`benchmark-riscv32i-common-analysis-audit-v1.json` independently verifies 202 analysis
artifacts, 18 native timing receipts, 52 runtime inputs and 115 preparation artifacts.
The admitted top, default parameters, original source and 100 ns constraints remain
unchanged. OpenROAD and standalone OpenSTA outputs match across all nine views, with
162 numeric values independently replayed. The baseline meets 83 of 91 raw checks;
eight capacitance/slew checks remain unmet, with worst margins of -20.776736/-17.793223
percent. Setup/hold slack is 65.115977/0.110512 ns.
`benchmark-riscv32i-common-source-proof-audit-v1.json` independently verifies the
source-to-mapped proof using native Yosys staged clock-event lowering and sequential
induction: all 1,153 equivalence obligations are proven, zero remain unproven, and all
99 output bits are covered. All 39 proof artifact hashes and seven native receipts
verify, including full-model preparation, blackbox rejection and the original 8 GiB
proof limit. This method does not emit a separate next-state-bit count.
`benchmark-riscv32i-common-equivalence-audit-v1.json` independently verifies all 37
final-attempt artifacts and seven native receipts. Six preparation/validation receipts
pass; the final native Yosys command aborts with `Minisat::OutOfMemoryException` and
return code -6 under the original 8 GiB address-space limit. Exact full-model scripts,
blackbox rejection, original mapped/routed inputs and normalization limited to
disconnected physical-only cells verify. All 66 input bits and 99 output bits remain
present. No final proof or final obligation counts were emitted; the full source-to-layout
chain remains unproven. `benchmark-riscv32i-whole-case-audit-v1.json` now independently
verifies the complete failed case, all four blocked arms and tuner seeds 1/7/42,
416 release artifacts, 23 layout artifact references and seven layout receipts. Both
DRC decks report zero violations; Magic antenna retains 83 findings, LVS/ERC pass and
density remains unknown below the deck's supported window. The phase uses 5,487.64
seconds wall time, 7,123.06 CPU seconds and 8,287,104 KiB peak memory within the original
limits, with empty cleanup. Its release is
`ed44ad53f6dc08747b245a537608a9783e61d4576f720361ec4b623bf807d1b2`.

`heldout-comparison-completion-audit-v1.json` verifies all ten cases and the complete
independent report, including every required deterministic repeat and tuner seed.
The report SHA-256 is
`f5505e03c436b57b0e248b973490a495e42233087469157fb182ed5c7d236b89`;
an independent replay matches every field except verification runtime. All failures
remain in the ten-design denominator.

| Arm | Qualified electrical closures | Full-corpus rate |
| --- | ---: | ---: |
| Model-off | 1/10 | 10% |
| Native repair | 3/10 | 30% |
| Custom repair | 2/10 | 20% |
| AutoTuner | 2/10 | 20% |

Custom repair fails the declared adoption gate: no unique held-out recoveries, fewer
full-corpus closures than native repair, and no eligible matched held-out repair-speedup
population. SPI is already closed at the common checkpoint. Its independent common
repeat preserves all 91 original checks and complete source/final proofs over 10 outputs
and 25 state bits. The additional audit replays 324 native timing values and 36 timing
receipts and verifies all 708 release artifacts across both runs. DRC/LVS/ERC/antenna
pass; small-block density and owner requirements remain unknown.

Held-out SHA-256 stops at `GRT-0116` global-routing congestion with its original source
and defaults. UART retains `DATA_WIDTH=8` and fails standalone OpenSTA power agreement
in the TT/min view: OpenROAD reports 0.0001322466996498 W and OpenSTA
0.0001335079723503 W. Both remain failed-common cases with all four arms blocked;
neither reaches complete timing/functional/layout qualification. Source/preparation,
runtime inputs, original budgets and empty cleanup verify for both.
The comparison makes zero model calls. Mission power, GPU hours, engineer time and
manual interventions are not measured globally. Sign-off remains unapproved.

The frozen implementation passed `make check` and its 378-test suite (one skipped), including source-RC calibration,
unaffected-route preservation, immutable protocol admission, failed-source guards, complete
seed retention, budget-failure rejection, independent scoring and stopping on an already
closed baseline. Thirty comparison/protocol/supervisor tests pass, including worker-command
tampering, native clock precision, admitted-top substitution, unchanged implementation strategy,
and rejection of missing supervisor capabilities before any native child starts.
Missing historical archive artifacts remain unresolved. Remaining work is complete development
verification, final-layout repairs and clean-host replay. Native operational controls have
passed. The completed comparison and verified independent report allowed the
fresh-checkpoint router-DRC patch to be applied. Independent supply geometry ERC is now
natively calibrated with current compatibility v6, and the repaired PG source passes
complete pre-fill connectivity and external signal isolation. Regenerate fill from that
new source, then complete exact nine-view/function/layout qualification and clean-host replay.
Power analysis still requires the declared owner inputs.

## Engineering sign-off

| Work | Evidence required to finish |
| --- | --- |
| Timing and electrical checks | All original views pass after final extraction and standalone OpenSTA replay. |
| Functional correctness | Complete source-to-mapped and mapped-to-final proofs, plus retained failing negative controls. |
| Antenna | Zero unwaived findings from the enabled Magic deck, with fresh routing, extraction, proof, and DRC after repair. |
| Density | A complete enabled density analysis on an explicitly declared floorplan and fill strategy; check floating-metal/ERC implications. |
| Layout and connectivity | KLayout/Magic DRC, LVS, and ERC pass on the exact final implementation. |
| Power, IR drop, and EM | Explicit workload/activity coverage, area/power/IR/EM limits, supply locations, and conductor geometry sufficient for the existing analyses. |
| Reproducibility | Digest-verified final release, independently repeated native result, and a clean-host replay. |

AES currently cannot receive a complete density result under its small default floorplan.
If a larger die or grounded fill is required, declare a separate implementation experiment
before running it. Preserve the original benchmark result and compare algorithms within the
same new floorplan. Do not waive missing density analysis, use floating fill without checking
connectivity, or substitute historical large-floorplan measurements.

Keep unknown requirements and analyses visible while engineering proceeds. Representative
activity, physical supply locations, power/IR/EM limits, and independent approval data cannot
be invented from known-answer tests or vectorless estimates. The
[existing sign-off workflow](sky130-signoff.md) defines the owner inputs and independent
approval roles needed for a production release; they remain outside this engineering claim.

## Prospective held-out sources

Seven RTL files have been fetched at pinned commits and verified against both Git blob
identities and SHA-256 content hashes. Their local reservation manifest is
`.dv-platform/closure-window-20261119/heldout-reserved/source-reservation.json`.
No synthesis, routing, proof, or repair outcomes have been measured for these reservations.

| Reserved block | Pinned source | Remaining work |
| --- | --- | --- |
| SHA-256/SHA-224 core | [secworks/sha256 at `837c5cc`](https://github.com/secworks/sha256/tree/837c5cc396f001d18f2c765721c585716eb439ae/src/rtl) | Functional admission passed for the complete core and both modes; freeze the comparison before physical preparation and evaluation. |
| UART | [ORFS UART at `95bfc77`](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/95bfc77c9e323a71ce5b57c03cfae6a17fd098d8/flow/designs/src/uart) | Complete TX/RX functional admission passed; physical preparation and evaluation pending after the freeze. |
| SPI slave | [ORFS SPI at `95bfc77`](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/95bfc77c9e323a71ce5b57c03cfae6a17fd098d8/flow/designs/src/spi) | Complete-block functional admission passed; physical preparation and evaluation pending after the freeze. |

All three blocks now pass functional admission, including deliberately wrong-output controls;
none has undergone held-out physical evaluation. The separate
`origin-audit.json` records three provenance groups: Secworks, Alex Forencich's UART, and
Embedded Micro's SPI, using the pinned repository and source-header attributions. UART and
SPI are mirrored in the same ORFS collection; keep derivatives with their original group.
The seven development blocks and these three held-out blocks complete the ten-block corpus.
AES, matrix, existing CPU/GCD fixtures, and their related revisions stay in development.
Group related designs and derivatives together.

Freeze admission rules before executing any held-out implementation. Once admitted, preserve
each complete top, parameters, functional tests, SDC, floorplan, libraries, extraction models,
and views. Freeze algorithm/comparator source hashes and scoring before exposing their results
to tuning. If results inform an algorithm change, move those cases to development and reserve
fresh designs for the next held-out claim.

Use two explicitly separate comparisons:

1. **Repair comparison:** start stock native repair and the custom solver from the identical
   frozen routed checkpoint. Charge preparation, every candidate, rerouting, extraction,
   complete proofs, verification, and failures to each arm's budget.
2. **End-to-end comparison:** start stock flow, bounded agent, custom solver, and AutoTuner
   from the same source/project and technology assets. Keep Yosys/ABC synthesis pinned;
   switching upstream synthesis engines creates a separate group. Integrate AutoTuner with
   the same inputs and scoring before including it as an executed arm.

Before either comparison, declare and enforce total wall/CPU budgets, thread/memory limits,
allowed candidates, stochastic seeds, and model-call policy. Existing per-process timeouts
and candidate bounds are insufficient to claim an equal total compute budget. Verify deadline
cleanup terminates native descendants and retains partial/failed results before evaluation.
Repeat stochastic strategies with three fixed seeds and independently repeat accepted
deterministic results. Record manual interventions and unmeasured resource fields explicitly.

Report the entire admitted corpus: closure rate within budget, worst electrical margins,
setup/hold slack, routed area, verification findings, elapsed/CPU time, peak memory, and
qualified power only where the activity and requirements support it. Keep timeouts,
unsupported cases, and failures in the denominator. The roadmap's repair adoption gate remains
at least two recovered held-out failures or 25 percent lower median time to closure on jointly
successful cases, with no lower overall closure rate. No held-out advantage is established yet.
