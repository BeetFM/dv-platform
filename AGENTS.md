# OpenROAD agent workspace

The Python manager/worker orchestrator lives in `openroad_agent/`, with native Tcl
in `native/`, counter/AES fixtures in `fixtures/` and tests in `tests/`.

- Prefix shell commands with `rtk`; use `rtk proxy` for unfiltered output.
- Follow `/home/varrahan/.codex/RTK.md`.
- Preserve `.code-review-graph/` and the installed RTK/Headroom integrations.
- Preserve `.dv-platform/sky130/`, `.dv-platform/openroad-live/fixture/`, and
  `.dv-platform/orfs-autotuner-pinned/`. They contain retained PDK/tool assets.
- Never print `.env` or API credentials. Manager settings use `AGENT_API_BASE`
  and `AGENT_API_KEY`; workers use `SUBAGENT_API_BASE` and `SUBAGENT_API_KEY`.
- Keep the OpenROAD/OpenSTA ASIC workflow; do not restore proprietary or FPGA adapters.
- Do not restore the deleted platform or old results unless the user requests it.
- Establish explicit requirements and a reproducible native baseline before a new
  optimization effort. Never infer ASIC qualification from tool or software tests.
- Do not rewrite Git history or delete preserved installations without explicit instruction.
