# Fresh OpenROAD workspace

The user explicitly requested deletion of all platform code while retaining the
PDK and OpenROAD tools on 2026-11-27. This reset supersedes earlier requirements
to preserve selected AES/Matrix results and their generated evidence. Those
designs, proofs and runs have been removed; no platform implementation is active.

- Prefix shell commands with `rtk`; use `rtk proxy` for unfiltered output.
- Follow `/home/varrahan/.codex/RTK.md`.
- Preserve `.code-review-graph/` and the installed RTK/Headroom integrations.
- Preserve `.dv-platform/sky130/`, `.dv-platform/openroad-live/fixture/`, and
  `.dv-platform/orfs-autotuner-pinned/`. They contain retained PDK/tool assets.
- Never print `.env` or API credentials. The local application key is `API_KEY`.
- Keep the OpenROAD/OpenSTA ASIC workflow; do not restore proprietary or FPGA adapters.
- Do not restore the deleted platform or old results unless the user requests it.
- Establish explicit requirements and a reproducible native baseline before a new
  optimization effort. Never infer ASIC qualification from tool or software tests.
- Do not rewrite Git history or delete preserved installations without explicit instruction.
