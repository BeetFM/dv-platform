# OpenROAD workspace

The platform implementation and generated AES/Matrix designs, runs, proofs and
reports were deleted at the user's request on 2026-11-27. No replacement platform
or design has been created. Git history and workspace context-tool integration remain.

## Retained installations

- SKY130 PDK: `.dv-platform/sky130/pdk/sky130A/`
- Native SDK and dependencies: `.dv-platform/sky130/tools/`
- Tool provenance: `.dv-platform/sky130/provisioning.json`
- Pinned OpenROAD/Nangate45 fixture: `.dv-platform/openroad-live/fixture/`
- Pinned upstream OpenROAD flow-tool snapshot: `.dv-platform/orfs-autotuner-pinned/`
- OpenROAD launcher: `/home/varrahan/.local/bin/openroad`
- OpenSTA: `/usr/local/bin/sta`
- Yosys: `/usr/bin/yosys`

The SDK includes Magic, KLayout, Netgen and their local runtime dependencies.
Keep these installations in place: the SDK runner contains absolute paths.

```bash
rtk proxy .dv-platform/sky130/tools/run openroad -version
rtk proxy .dv-platform/sky130/tools/run sta -no_init -exit /dev/null
rtk proxy .dv-platform/sky130/tools/run yosys -V
```

The reset inventory and preservation checks are under `.dv-platform/reset-*/`.
Private environment files remain confidential. No old qualification or selected
design result remains in the active working tree. Tool smoke checks establish
tool availability only; there is no current qualified ASIC design.
