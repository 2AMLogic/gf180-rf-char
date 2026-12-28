# layout

GDS and DRC/LVS reports, one deterministic generator per structure family, each
cell passing `klt drc` on its own and `klt lvs` where it has devices. `toolchain.json`
is the `klt` pin every runner checks first (`toolchain_pin.py`); `rf_t` holds its own
build there (`klt_evidence_pins.rf_t`), the one its record reproduces under. `netlist.py` holds
the netlist readers every `verify.py` and bench `render.py` import: `subckt_blocks`
(a generator netlist's `.subckt` blocks by name) and `simulation_form` (the `klt lvs`
marked-resistor card as the PDK subcircuit call ngspice elaborates).

- [`rf_char_mvp/`](rf_char_mvp/README.md) — the `rf_char_block` MVP slice v1 macro
- [`rf_infra/`](rf_infra/README.md) — the `RF-INFRA` analog cells (issue #8)
- [`rf_t/`](rf_t/README.md) — the `RF-T` MOSFET structure generators (84 DUTs as DC Kelvin, CBCM and `K = 1` ring cells, 252/252 DRC-clean and LVS-matched)
- [`rf_lc/`](rf_lc/README.md) — the `RF-L` `Metal5` octagonal spirals and `RF-V` accumulation-mode varactors (`spiral_l1..l6`, `varcap_*`), each `klt drc`-clean standalone, the varactors `klt lvs`-matched
- [`def_arrays/`](def_arrays/README.md) — the `DEF-MC` / `DEF-MS` / `DEF-GO` / `DEF-MIM` defect arrays (13 arrays × 16 sections of `3,750 µm²`, each with its on-die reference member; 13/13 DRC-clean and LVS-matched)
