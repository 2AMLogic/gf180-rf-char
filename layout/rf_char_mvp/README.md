# `rf_char_block` v2 — Full Ratified RF Characterization Macro (`GF180MCU-D`)

Deterministic Python/KLayout (`klayout.db`) physical generator and verification suite for
`rf_char_block` v2 (**`1,400 × 2,200 µm` = `3.0800 mm²`**, fitting inside `gf180-ws-run3`'s
West core bay `x_die = [500..1980] µm, y_die = [520..2820] µm`, strictly `≤ 1,450 × 2,250 µm`)
on `GF180MCU-D` (`5LM`, `1.1 µm` `Metal5` `tm11k`, Option-B `2.0 fF/µm²` MIM
`cap_mim_2f0_m4m5_noshield`).

## Reconciled Interface to `gf180-ws-run3`

| Interface | `gf180-ws-run3` Endpoint | `rf_char_block` / Companion RTL Port | Edge & Layer |
|---|---|---|---|
| Dedicated SPI CS | `south 13` (`bidir[9]`, `CS_N_RF`) + shared `SPI_SCLK/MOSI/MISO`, `CLK`, `RST_N` | Companion `rtl/rf_sel_reg.sv` (`RF_ID = 0x52`) drives `meas_en`, `ro3v3_en`, `ro6v0_en`, `cal_en`, `dut_sel[7:0]` | West / East (`Metal3`) |
| Shared 250 MHz frequency counter | `i_freq_counter.osc_in[2:1]` & post-divider `rf_osc_out` (`src/freq_counter.sv`, `CS_N_AUX` `0x00..0x0A`) | `ro3v3_out` -> `osc_in[1]`, `ro6v0_out` -> `osc_in[2]`, `rf_osc_out` (`32:1` mux + optional `÷4` prescaler) | East (`Metal3`) |
| Shared non-overlapping CBCM clocks | `i_cbcm_drive.phi1, phi2` (`src/cbcm_drive.sv`, `CS_N_AUX` `0x10..0x13`, `190.7 Hz..6.25 MHz`, active-high `{0,0}` in `IDLE`/`DEAD`) | `cbcm_phi1`, `cbcm_phi2` into local `VDD`-powered phase conditioners (`pmos_gate = ~phi1`, `nmos_gate = ~~phi2`, zero shoot-through) | East (`Metal3`) |
| Shared North guarded Kelvin bus | `north 1..8, 10` (`F1..F4, S1..S4, GUARD`) + internal `v_cbcm_dut`/`v_cbcm_ref` & analog bias/sense pins | `F1/S1, F2/S2` (`RF-INFRA` blank-vs-blank CBCM ref pair); `F3/S3, F4/S4` (`RF-M` `1.25 pF` MIM DUT vs. matched no-DUT ref); `GUARD`, `GUARD_SENSE`, `v_ctrl`, `v_bias_s`, `v_sub_bias`, `sub_det_out`, `gm_rep_*`, `t3v_gm_*`, `t6v_gm_*`, `r_ppoly_*`, `r_1k_*` | North / West / East (`Metal3`) |
| Core power/ground | `VDD` (`3.3 V`), `VSS` (`0 V`) | `VDD` (`USE POWER`), `VSS` (`USE GROUND`) full-height West & East straps (`x < 42 µm` and `x > 1,358 µm` kept `100%` free of `Metal5` for LibreLane `pdngen`) | West & East (`Metal4`) |

## `DUT_SEL[7:0]` Bank & `32:1` Post-Divider Oscillator Mux Map (`rf_osc_out`)

- `dut_sel[7:6]`: Active oscillator bank gate (`meas_en` gated):
  - `dut_sel[6] = 0`: `en_lc_sub = meas_en` (enables `RF-L`, `RF-V`, and `RF-SUB` oscillators)
  - `dut_sel[6] = 1`: `en_tl = meas_en` (enables `RF-TL` transmission-line `K = 1` delay rings)
  - `dut_sel[7] = 1`: `en_t = meas_en` (enables `RF-T` `3.3 V` and `6.0 V` `K = 1` gate-loaded & reference delay rings)
- `dut_sel[5]`: Output prescaler select (`0` = direct mux output, `1` = additional `÷4` CMOS prescaler)
- `dut_sel[4:0]`: `32:1` digital CMOS mux channel (`0..31`):
  - **`0..5` (`RF-L`)**: `rf_lc_l1_base` (`4.5t`, `W=15`, `S=4`, `Din=80 µm`), `rf_lc_l2_t3p5` (`3.5t`), `rf_lc_l3_t6p5` (`6.5t`), `rf_lc_l4_w10` (`W=10`), `rf_lc_l5_w20` (`W=20`), `rf_lc_l6_s2` (`S=2`), each divided `÷32` (`cal_en` switches matched `ΔC_ref` MIM calibration step)
  - **`6` (`RF-V`)**: `rf_v_lc_vco` varactor-tuned (`v_ctrl`) `LC` VCO (`÷32` + `cal_en` `ΔC_ref` step)
  - **`7` (`RF-SUB`)**: `rf_sub_bay` substrate-coupling aggressor ring oscillator (`÷32`)
  - **`8..15` (`RF-TL`)**: 8 folded `1.0 mm` & `3.0 mm` `Metal4`/`Metal5` transmission-line-loaded `K = 1` 21-stage delay rings (`m5_s_1mm`, `m5_s_3mm`, `m5_u_1mm`, `m5_u_3mm`, `m4_s_1mm`, `m4_s_3mm`, `m4_u_1mm`, `m4_u_3mm`)
  - **`16` (`RF-TL` ref)**: matched `line-omitted` attach-path reference 21-stage ring
  - **`17..23` (`RF-T` `3.3 V` stage class)**: `K = 1` gate-loaded 21-stage `3.3 V` rings (`nfet_03v3` `L=0.28/1.0`, `pfet_03v3` `L=0.28/1.0`, `nfet_10v0_asym` `L=0.60/2.0`) + matched `3.3 V` `DUT-omitted` reference ring (`ch 23`)
  - **`24..31` (`RF-T` `6.0 V` stage class)**: `K = 1` gate-loaded 21-stage `6.0 V` `Dualgate` rings (`nfet_06v0` `L=0.70/2.0`, `pfet_06v0` `L=0.70/2.0`, `nfet_06v0_nvt` `L=1.80/4.0`) + 2 matched `6.0 V` `DUT-omitted` reference rings (`ch 30, 31`)

## Ratified Family Coverage (`spec/structure-map.md`, `110` Default / `122` `--include-ldpmos` RF DUTs)

1. **`RF-L` (`6` spirals)**: `6` Manhattan on-grid `Metal5` spiral-inductor differential `LC` oscillators (`222..262 µm` OD) with `≥ 50 µm` fill-free & metal-free keepout halos, `Metal4` underpasses, `Via4` arrays, switched `ΔC_ref` Option-B MIM step, CMOS prescaler + `÷32` TSPC divider, matched `ΔC_ref` CBCM replica, and Kelvin DC `gm` replica (`gm_rep_d`, `gm_rep_g`).
2. **`RF-V` (`5` DUTs + `80.0 pF` decap)**: `1` varactor-tuned `LC` VCO + `4` accumulation-mode varactor CBCM C–V cells (`cap_nmos_03v3_b`, `cap_pmos_03v3_b` in isolated `DNWELL+LVPWELL`, `cap_nmos_06v0_b`) + `80.0 pF` (`8×8 × 25×25 µm`) segmented Option-B MIM local `V_ctrl` decoupling bank (`MIMTM.8b`/`11` & `MSLOT5.1` clean).
3. **`RF-TL` (`8` lines + `9` rings)**: `4` shielded lines over `MSLOT2.1`-clean `7 µm`-strip slotted `Metal2` ground plane + `4 µm` coplanar flanking ground rails (`12 µm` pitch) and `4` unshielded wide-pitch lines (`22 µm` / `18 µm` pitch, `gap ≥ 3h`) across `1.0 mm` and `3.0 mm` lengths on `Metal4` & `Metal5`, driven by `8` `K = 1` line-loaded 21-stage rings + `1` matched `line-omitted` reference ring.
4. **`RF-SUB` (`8` pairs)**: `50, 100, 200, 500 µm` unobstructed line-of-sight substrate-coupling pairs comparing baseline vs. `p+` guard ring + `DNWELL + LVPWELL` isolation, AC-coupled reverse-biased (`v_sub_bias`) aggressor + `÷32` divider + calibrated (`cal_en`) square-law victim envelope power detectors (`sub_det_out`).
5. **`RF-T` (`72` default / `84` `--include-ldpmos` MOSFET DUTs + `15` rings)**: full width/length/finger matrices across `nfet_03v3`, `pfet_03v3`, `nfet_06v0`, `pfet_06v0`, `nfet_06v0_nvt`, and `nfet_10v0_asym` (`pfet_10v0_asym` `12` DUTs gated behind `--include-ldpmos` due to stock `open_pdks 90e033b` `ldnmos.rb` `MDN.17` bug; expands height to `1,400 × 2,250 µm`), `12` `K = 1` gate-loaded + `3` `DUT-omitted` 21-stage rings, CBCM branches & no-DUT references, and Kelvin DC `gm,sat` taps (`t3v_gm_*`, `t6v_gm_*`).
6. **`RF-M`, `RF-S`, `RF-R`, `RF-INFRA`, & `DEF-*`**: `10×10` & `25×25 µm` Option-B MIM cells + `1.25 pF` North-bus CBCM pair (`F3..S4`); `4` `cap_nmos_03v3`/`06v0` MOSCAPs + `250.0 pF` (`25×8 × 25×25 µm`) segmented Option-B MIM `v_bias_s` decap; all `5` unsalicided resistors (`ppolyf_u`, `ppolyf_u_1k`, `npolyf_u`, `nplus_u`, `pplus_u`); `RF-INFRA` blank-vs-blank CBCM pair (`F1..S2`) + driven `GUARD`/`GUARD_SENSE`; `DEF-MS` & `DEF-MC` `Metal2..Metal5` serpentines & combs; `DEF-MIM` `3,750 µm²` isolated-bottom-plate section; `DEF-GO` `3,750 µm²` `03v3` & `06v0` gate-oxide sections (`def_go3_top`, `def_go6_top`); and direct Run-3 `ro21_3v3` & `ro21_6v0` reference rings.

## Committed Macro Deliverables (`layout/rf_char_mvp/build/`)

- `rf_char_block.gds`: deterministic GDSII (`1,400 × 2,200 µm`, `0` `37/*` passivation shapes for `--cob`, `0` `klt drc` violations across top + 16 standalone cells, `0` stock `open_pdks 90e033b` KLayout DRC + Antenna + Density violations, all 7 FEOL/BEOL layers inside GF180D density windows).
- `rf_char_block.lef`: LEF 5.8 `CLASS BLOCK` abstract exposing full-height West & East `Metal4` `VDD`/`VSS` PDN trunks (`0` `Metal5` in `x < 42 µm` or `x > 1,358 µm`) + `81` perimeter `Metal3` signal pins.
- `rf_char_block.lib`: Liberty blackbox (`type (bus_8)` + `bus (dut_sel)` + scalar signal & `pg_pin` ports) matching `gf180mcu_fd_sc_mcu7t5v0` units, verified across 10 STA corners + OpenROAD `pdngen` in a `3,880 × 5,070 µm` Run-3 floorplan.
- `rf_char_block.v` & `rf_char_block.pnl.v`: `(* blackbox *)` Verilog stub (`` `ifdef USE_POWER_PINS ``) and powered gate-level netlist stub (`inout VDD; inout VSS;`) for LibreLane synthesis, STA, and Netgen LVS.
- `rf_char_block.spice` & `rf_char_block.socket.json`: LVS reference netlist (`4,831/4,831` devices, `1,410/1,410` nets, `83/83` pins `klt lvs` `compare_mos_flavour=True` match + open/short fault-injection controls) and `klt.socket/1` pin contract.

## Reproduction & Verification

```bash
python3 layout/rf_char_mvp/generate.py
python3 layout/rf_char_mvp/verify.py
pytest -v
```
