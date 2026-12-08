# `rf_char_block` — MVP Slice v1 Macro Generator & Verification (`GF180MCU-D`)

Deterministic Python/KLayout (`klayout.db`) physical generator and verification suite for
`rf_char_block` (**`540 × 560 µm` = `0.3024 mm²`**, fitting inside `gf180-ws-run3`'s
`[0..1748, 0..2100] µm` `rf-char` core region) on `GF180MCU-D` (5LM, `1.1 µm` `Metal5`
`tm11k`, Option-B `2.0 fF/µm²` MIM `cap_mim_2f0_m4m5_noshield`).

## Reconciled Interface to `gf180-ws-run3`

| Interface | `gf180-ws-run3` Endpoint | `rf_char_block` / Companion RTL Port | Edge & Layer |
|---|---|---|---|
| Dedicated SPI CS | `south 13` (`bidir[9]`, `CS_N_RF`) + shared `SPI_SCLK/MOSI/MISO`, `CLK`, `RST_N` | Companion `rtl/rf_sel_reg.sv` (`RF_ID = 0x52`) drives `ro3v3_en`, `ro6v0_en` | East (`Metal3`) |
| Shared 250 MHz frequency counter | `i_freq_counter.osc_in[2:1]` (`src/freq_counter.sv`, `CS_N_AUX` `0x00..0x0A`) | `ro3v3_out` -> `osc_in[1]`, `ro6v0_out` -> `osc_in[2]` | East (`Metal3`) |
| Shared non-overlapping CBCM clocks | `i_cbcm_drive.phi1, phi2` (`src/cbcm_drive.sv`, `CS_N_AUX` `0x10..0x13`, `190.7 Hz..6.25 MHz`, active-high `{0,0}` in `IDLE`/`DEAD`) | `cbcm_phi1`, `cbcm_phi2` into local `VDD`-powered phase conditioner (`pmos_gate = ~phi1`, `nmos_gate = ~~phi2`, zero shoot-through) | East (`Metal3`) |
| Shared North guarded Kelvin bus | `north 1..8, 10` (`F1..F4, S1..S4, GUARD`) | `F1/S1, F2/S2` (`RF-INFRA` blank-vs-blank CBCM ref pair); `F3/S3, F4/S4` (`RF-M` `1.25 pF` MIM DUT vs. matched no-DUT ref); `GUARD`, `GUARD_SENSE` | North (`Metal3`) |
| Core power/ground | `VDD` (`3.3 V`), `VSS` (`0 V`) | `VDD` (`USE POWER`), `VSS` (`USE GROUND`) vertical straps | West/East (`Metal4`) |

## Structure Inventory (MVP Slice v1)

1. **`DEF-MS` (`rf-def-met`)**: 4-terminal Kelvin serpentines `def_ms_m2`, `def_ms_m3`, `def_ms_m4` (`0.28/0.28 µm`, 72 runs) and `def_ms_m5` (`0.44/0.46 µm`, `1.1 µm` `tm11k`, 45 runs).
2. **`DEF-MC` (`rf-def-met`)**: minimum-pitch interdigitated short-screen combs `def_mc_m2`..`def_mc_m5` with Kelvin busbar continuity taps.
3. **`RF-M` + `DEF-MIM` (`rf-cap`, `rf-def-cap`)**: `rf_mim_bank` pairing `10×10 µm` (`0.20 pF`) and `25×25 µm` (`1.25 pF`) Option-B MIM scaling cells with a `3,750 µm²` (`6 × 25×25 µm`) `DEF-MIM` section using isolated per-unit `Metal4` bottom plates (`< 10,000 µm²` `MIMTM.8b`/`11`, bottom-plate `Via3` tap outside `FuseTop` per `MIMTM.10`).
4. **`RF-T-3V` & `RF-T-6V` (`rf-t-3v`, `rf-t-6v`)**: 21-stage gate-enabled reference ring oscillators `ro21_3v3` (`nfet_03v3`/`pfet_03v3`, `L = 0.54 µm`) and `ro21_6v0` (`Dualgate` `nfet_06v0`/`pfet_06v0`, `L = 0.70 µm`) with 2-stage output isolation buffers.
5. **`RF-INFRA` & `RF-M` CBCM (`rf-infra`, `rf-cap`)**: `cbcm_blank_pair` (`F1..S2`) and `cbcm_mim_pair` (`1.25 pF` MIM DUT vs. matched no-DUT ref on `F3..S4`) + driven `GUARD` shield.

## Committed Macro Deliverables (`layout/rf_char_mvp/build/`)

- `rf_char_block.gds`: deterministic GDSII (`0` `37/*` passivation shapes for `--cob`, `0` `klt drc` violations across top + 13 standalone subcells, `0` native `open_pdks` KLayout DRC + Antenna `all,-density,-cup` markers, foundry density window compliant).
- `rf_char_block.lef`: LEF 5.8 `CLASS BLOCK` abstract exposing full-height (`y = 16..544 µm`) West & East `Metal4` `VDD`/`VSS` PDN ports + 52 perimeter `Metal3` signal pins.
- `rf_char_block.lib`: Liberty blackbox matching `gf180mcu_fd_sc_mcu7t5v0` units (`1ns`, `1V`, `1mA`, `1ohm`, `1uW`, `1pf`, `30%/70%` slew, `0.5` derate), verified across 10 `gf180mcu_fd_sc_mcu7t5v0` STA corners + OpenROAD `pdngen`.
- `rf_char_block.v`: `(* blackbox *)` Verilog stub with `` `ifdef USE_POWER_PINS `` (compatible with Yosys, OpenROAD, and Icarus Verilog).
- `rf_char_block.spice` & `rf_char_block.socket.json`: LVS reference netlist (`150/150` devices, `110/110` nets, `54/54` pins `klt lvs` match + open/short fault-injection controls) and `klt.socket/1` pin contract.

## Build Provenance (`build/rf_char_block.gds`)

Current committed `deterministic_gds_sha256`: `f41943064c32f8342ee9e2d0d4e2b490d666402ba5111c5e1dfa97cfe005a908`, produced by
`klt 0.10.1.dev1094+g0cd2c1665f3b` / klayout `0.30.14` (`build/verification_report.json` → `toolchain`).

**Superseded hash** `032343d0bd1c964d318251d1994a2abb9525a6fc023df96a586d2b2a4ac86285` (issue #17): the first committed build,
whose klayout version was never recorded. On klayout `0.30.14` the same generator reproduced the same geometry but hashed
`f2aff98926226196db4da6d747d3935e1a69cbb37a4e8aad05860b54ad4e360a`. A record-level diff of the two GDS streams showed the same
structure order, 14 of 15 structures byte-identical, and `rf_char_block__density_fill` holding the same 24,828 shapes in a
different order: the fill was written with `Shapes.insert(db.Region)`, which keeps the Region's internal iteration order, and
that order is a KLayout-build detail. `add_density_fill` now inserts fill shapes through `insert_canonical` (sorted by
`left, bottom, right, top`), and `verify.py` proves the fill stream no longer depends on Region order
(`density_fill_order_independence` in the report). DRC (`0` violations, `13` cells) and LVS (`match`, `150/110/54`) are unchanged.
Within the fill, stream order is KLayout's spatial shape traversal with shapes sorted inside it, so the hash still pins the
klayout build recorded above.

## Reproduction & Verification

```bash
python3 layout/rf_char_mvp/generate.py
python3 layout/rf_char_mvp/verify.py
pytest -q
```
