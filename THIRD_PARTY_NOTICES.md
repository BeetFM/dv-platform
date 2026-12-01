# Third-party notices

The native orchestrator uses the Python standard library. AI routing uses
LiteLLM, pinned in `requirements-ai.txt`, and its dependencies. LiteLLM is
MIT-licensed; upstream package notices and dependency licenses apply. These
separately installed packages are not bundled in the project sources. The
counter RTL and Tcl stage recipe are project sources.

The AES-128 benchmark under `fixtures/aes/rtl/` is sourced from
OpenCores via the pinned OpenROAD-flow-scripts revision in
`fixtures/aes/upstream.json`. Preserve the ASICs World Services/Authors copyright,
license conditions and disclaimer in `fixtures/aes/LICENSE` and the source files
for source, netlist, binary and silicon redistribution. The local timing-stress
SDC and known-answer testbench are project additions.

OpenROAD, OpenSTA, Yosys, Magic, KLayout and Netgen are separately installed tools;
their upstream licenses apply. SKY130/open_pdks and Nangate45/FreePDK45 assets are
retained local installations, not bundled with these Python sources. Preserve
their upstream notices and technology licenses. The graph records the hashes of
the actual assets and tool executables used by each run.

The retained `.dv-platform/openroad-live/fixture/` contains upstream OpenROAD
flow examples and Nangate45 files. The agent reads the Nangate45 technology
configuration, LEF, Liberty, PDN, tracks, RC and extraction rules in place; it does
not run or redistribute the retained GCD design. OpenROAD flow sources carry
BSD-3-Clause notices in the retained files.

Retained tool/PDK provenance is in `.dv-platform/sky130/provisioning.json` and the
upstream flow snapshot lock is `.dv-platform/orfs-autotuner-pinned/source-lock.json`.
