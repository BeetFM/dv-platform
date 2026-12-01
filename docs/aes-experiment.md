# AES timing-violation experiment

Run the pinned OpenCores AES-128 encryption benchmark (`aes_cipher_top`) from
OpenROAD-flow-scripts on the retained Nangate45 typical library. The fixed clock
is 0.50 ns, deliberately tighter than upstream's 0.82 ns. The purpose is to observe
real placement/CTS/routing timing violations and the live manager/worker response;
closure is an outcome to measure, not a promised result.

Sources are pinned to upstream revision
`95bfc77c9e323a71ce5b57c03cfae6a17fd098d8`; exact Git blob and SHA-256 identities
are in `fixtures/aes/upstream.json`. The four encryption modules and their
`timescale.v` include are unmodified. The upstream license and README are retained.
The inverse-cipher modules are not instantiated by this top and are omitted.

The local constraints use 0.025 ns uncertainty, 0.10 ns input/output delays and
5 fF output loads. The initial square core is 220 um, placement density is 0.65
and padding is zero. Electrical and hold repair are enabled. Setup repair is
disabled in the fixed baseline so its timing miss is visible before the agent
chooses whether to repair locally or rewind upstream.

The agent can change the supported physical parameters and invoke local setup,
electrical, buffer-removal or post-CTS hold repairs. It cannot change RTL, clocks,
SDC, technology, limits or targets. Targets remain setup/hold slack >= 0 ns,
cell area <= 50000 um², complete routing and zero detailed-router DRCs.
The experiment is bounded to 12 native stage invocations, 900 seconds per stage,
48 model calls and 96000 total model tokens. A worker gets 3 trials per stage
(`limits.worker_trials`, including the initial run) with medium reasoning effort
and a 1600-token output allowance. Unresolved stage issues escalate to Sol with
the measured attempts; Sol chooses an upstream revision, fresh flow, intermediate
acceptance or checkpointed stop. Fresh flow branches share the global budgets.
A failure to close timing must retain its actual measurements and unmet targets.
Budget exhaustion or a manager stop leaves an `incomplete` checkpointed result;
only a final routed result that passes all gates can complete optimization.
Detailed routing uses four threads and reuses pin access from global routing;
placement, CTS, global routing and OpenSTA remain single-threaded. Graph inspection
retains previous slices and a source index, with an explicit three-read countdown.

Before live optimization, establish a complete native baseline with the same
input/script/tool hashes. Run the supplied AES known-answer test separately; it
checks source-level encryption behavior, not post-layout equivalence or signoff.
The stage timeline, manager instructions, worker actions, rejected observations,
revocations and final gates are retained under `.dv-platform/aes-agent/`.

```bash
rtk proxy .venv/bin/python -m openroad_agent baseline --project fixtures/aes/project.json --state .dv-platform/aes-agent
rtk proxy .venv/bin/python -m openroad_agent optimize --project fixtures/aes/project.json --state .dv-platform/aes-agent --baseline RUN_ID --env-file .env
```

This is a single-corner orchestration experiment. It does not establish foundry
DRC/LVS, antenna, multi-corner timing, IR/EM, cryptographic security or ASIC signoff.

Upstream: [AES RTL and license](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/tree/95bfc77c9e323a71ce5b57c03cfae6a17fd098d8/flow/designs/src/aes)
and [Nangate45 constraints](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/blob/95bfc77c9e323a71ce5b57c03cfae6a17fd098d8/flow/designs/nangate45/aes/constraint.sdc).
