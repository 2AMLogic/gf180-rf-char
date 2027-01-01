# `rf_char_block` v2 — Shared-Die Run-3 RF Characterization Macro (`GF180MCU-D`)

Deterministic Python/KLayout (`klayout.db`) physical generator and verification suite for
`rf_char_block` v2 (**`1,400 × 2,200 µm` = `3.0800 mm²`**, fitting inside `gf180-ws-run3`'s
West core bay `x_die = [500..1980] µm, y_die = [520..2820] µm`, strictly `≤ 1,450 × 2,250 µm`)
on `GF180MCU-D` (`5LM`, `1.1 µm` `Metal5` `tm11k`, Option-B `2.0 fF/µm²` MIM
`cap_mim_2f0_m4m5_noshield`).

Shared-die v2 scope adaptations relative to standalone `spec/structure-map.md` (opt-in `--include-ldmos`
gating for `10v0_asym` LDMOS, `3` shared-die `RF-T` `DUT-omitted` reference rings, constant `Din = 80 µm`
`RF-L` spiral sweep, and `3.08 mm²` process/continuity monitor window scaling for `DEF-*`) are documented in
[`spec/decision-records/DR-0001-run3-shared-die-v2-scope.md`](../../spec/decision-records/DR-0001-run3-shared-die-v2-scope.md)
(`Status: proposed`).

## Reconciled Interface to `gf180-ws-run3`

| Interface | `gf180-ws-run3` Endpoint | `rf_char_block` / Companion RTL Port | Edge & Layer |
|---|---|---|---|
| Dedicated SPI CS | `south 13` (`bidir[9]`, `CS_N_RF`) + shared `SPI_SCLK/MOSI/MISO`, `CLK`, `RST_N` | Companion `rtl/rf_sel_reg.sv` (`RF_ID = 0x52`) drives `meas_en`, `ro3v3_en`, `ro6v0_en`, `cal_en`, `dut_sel[7:0]` | West / East (`Metal3`) |
| Shared 250 MHz frequency counter | `i_freq_counter.osc_in[2:1]` & post-divider `rf_osc_out` (`src/freq_counter.sv`, `CS_N_AUX` `0x00..0x0A`) | `ro3v3_out` -> `osc_in[1]`, `ro6v0_out` -> `osc_in[2]`, `rf_osc_out` (`32:1` mux + optional `÷4` prescaler) | East (`Metal3`) |
| Shared non-overlapping CBCM clocks | `i_cbcm_drive.phi1, phi2` (`src/cbcm_drive.sv`, `CS_N_AUX` `0x10..0x13`, `190.7 Hz..6.25 MHz`, active-high `{0,0}` in `IDLE`/`DEAD`) | `cbcm_phi1`, `cbcm_phi2` into per-bank `dut_sel`-decoded `VDD`-powered phase conditioners (`1:1` single-DUT vs. single co-located `no-DUT` reference branch) | East (`Metal3`) |
| Shared North guarded Kelvin bus | `north 1..8, 10` (`F1..F4, S1..S4, GUARD`) + internal `v_cbcm_dut`/`v_cbcm_ref` & analog bias/sense pins | `F1/S1, F2/S2` (`RF-INFRA` blank-vs-blank CBCM ref pair); `F3/S3, F4/S4` (`RF-M` `1.25 pF` MIM DUT vs. matched no-DUT ref); `GUARD`, `GUARD_SENSE`, `v_ctrl`, `v_bias_s`, `v_sub_bias`, `sub_det_out`, `gm_rep_*`, `t3v_gm_*`, `t6v_gm_*`, `r_ppoly_*`, `r_1k_*` | North / West / East (`Metal3`) |
| Core power/ground | `VDD` (`3.3 V`), `VSS` (`0 V`) | `VDD` (`USE POWER`), `VSS` (`USE GROUND`) full-height West & East straps (`x < 42 µm` and `x > 1,358 µm` kept `100%` free of `Metal5` for LibreLane `pdngen`) | West & East (`Metal4`) |

## Complete `dut_sel[7:0]` Address Map (Per-DUT 1:1 CBCM, Oscillator Banks, & Per-Pair `RF-SUB`)

### 1. Per-DUT `1:1` CBCM Branch Selection (`dut_sel[7] == 0`, `0x00..0x7F`; parked static OFF when `dut_sel[7] == 1`)

Only the single addressed DUT branch switches on `v_cbcm_dut`, and only its single co-located matched
`no-DUT` reference branch switches on `v_cbcm_ref` (`1:1` ratio; all unselected branches hold PMOS OFF & NMOS ON):

| `dut_sel[7:0]` | Bank | Addressed CBCM DUT (`v_cbcm_dut`) | Co-Located Matched `no-DUT` Reference (`v_cbcm_ref`) |
|---|---|---|---|
| `0x00..0x01` | Bank 0 (`rf_passives_mux_bay`) | `RF-S` `cap_nmos_03v3` (`10×10`, `25×25 µm`) | `s3_ref` (`1:1` `03v3` MOSCAP ref) |
| `0x02..0x03` | Bank 0 (`rf_passives_mux_bay`) | `RF-S` `cap_nmos_06v0` (`10×10`, `25×25 µm`) | `s6_ref` (`1:1` `06v0` MOSCAP ref) |
| `0x04..0x07` | Bank 0 (`rf_lc_v_cal_bank`) | `RF-V` varactors (`n3_20f`, `n3_40f`, `p3_40f`, `n6_40f`) | `v_ref` (`1:1` varactor ref) |
| `0x08..0x0C` | Bank 0 (`rf_passives_mux_bay`) | `RF-R` unsalicided resistors (`ppolyf_u`, `ppolyf_u_1k`, `npolyf_u`, `nplus_u`, `pplus_u`) | `r_ref_a` (`0x08..0x0B`), `r_ref_b` (`0x0C`) |
| `0x0E` | Bank 0 (`rf_lc_v_cal_bank`) | `RF-L` `ΔC_ref` (`2 × 15×15 µm` Option-B MIM replica) | `lc_ref` (`1:1` `ΔC_ref` ref) |
| `0x10..0x17` | Bank 1 (`rf_t_bay`) | `nfet_03v3` CBCM DUTs `#0..#7` (`8` geometries) | `b1_n3_ref` (`1:1` Bank-1 ref) |
| `0x20..0x29` | Bank 2 (`rf_t_bay`) | `pfet_03v3` CBCM DUTs `#0..#9` (`10` geometries) | `b2_p3_refa` (`0x20..0x27`), `b2_p3_refb` (`0x28..0x29`) |
| `0x30..0x37` | Bank 3 (`rf_t_bay`) | `nfet_06v0` CBCM DUTs `#0..#7` (`8` geometries) | `b3_n6_ref` (`1:1` Bank-3 ref) |
| `0x40..0x49` | Bank 4 (`rf_t_bay`) | `pfet_06v0` CBCM DUTs `#0..#9` (`10` geometries) | `b4_p6_refa` (`0x40..0x47`), `b4_p6_refb` (`0x48..0x49`) |
| `0x50..0x59` | Bank 5 (`rf_t_bay`) | `nfet_06v0_nvt` CBCM DUTs `#0..#9` (`10` geometries) | `b5_nvt_refa` (`0x50..0x57`), `b5_nvt_refb` (`0x58..0x59`) |
| `0x60..0x6B` | Bank 6 (`--include-ldmos` only) | `nfet_10v0_asym` CBCM DUTs `#0..#11` (`12` geometries) | `b6_n10_refa` (`0x60..0x67`), `b6_n10_refb` (`0x68..0x6B`) |
| `0x70..0x7B` | Bank 7 (`--include-ldmos` only) | `pfet_10v0_asym` CBCM DUTs `#0..#11` (`12` geometries) | `b7_p10_refa` (`0x70..0x77`), `b7_p10_refb` (`0x78..0x7B`) |

### 2. Oscillator Bank Decoder (`dut_sel[7:6]`), `32:1` Mux (`dut_sel[4:0]`), & Per-Pair `RF-SUB` (`0xC0..0xC7` / `0xE0..0xE7`)

- `dut_sel[7:6]` mutually exclusive oscillator bank enables (`meas_en`-gated):
  - `2'b00` (`0x00..0x3F`): `en_lc` active (`RF-L` `L1..L6` + `RF-V` VCO, mux channels `0..6`)
  - `2'b01` (`0x40..0x7F`): `en_tl` active (`RF-TL` transmission-line delay rings, mux channels `8..16`)
  - `2'b10` (`0x80..0xBF`): `en_t` active (`RF-T` MOSFET gate-loaded & reference delay rings, mux channels `17..31`; CBCM static OFF)
  - `2'b11` (`0xC0..0xFF`): `RF-SUB` substrate-coupling aggressor ring active (`sub_div_out` on mux channel `7`) + **per-pair aggressor & victim detector selection** via `dut_sel[2:0] = k ∈ {0..7}`:
    - `k = 0..3` (`0xC0..0xC3` direct / `0xE0..0xE3` `÷4`): baseline `50, 100, 200, 500 µm` pairs
    - `k = 4..7` (`0xC4..0xC7` direct / `0xE4..0xE7` `÷4`): `p+` guard-ring + `DNWELL + LVPWELL` isolated `50, 100, 200, 500 µm` pairs
    - Only pair `k`'s aggressor buffer drives its `p+` tap (all `7` unselected aggressors hold static `0 V`) and only pair `k`'s victim detector pass-switch connects to `sub_det_out` (`cal_en = 1` parks the aggressor ring for zero-RF baseline DC calibration).
- `dut_sel[5]`: `rf_osc_out` prescaler select (`0` = direct `32:1` mux output, `1` = additional `÷4` CMOS prescaler).
- `dut_sel[4:0]` (`32:1` mux channels `0..31`):
  - **`0..5` (`RF-L`)**: `rf_lc_l1_base` (`4.5t`, `W=15`, `S=4`), `rf_lc_l2_t3p5` (`3.5t`, `W=15`, `S=4`), `rf_lc_l3_t6p5` (`6.5t`, `W=10`, `S=2`), `rf_lc_l4_w10` (`4.5t`, `W=10`, `S=4`), `rf_lc_l5_w20` (`3.5t`, `W=20`, `S=4`), `rf_lc_l6_s2` (`4.5t`, `W=15`, `S=2`) — all at constant inner diameter **`Din = 80 µm`** (`÷32` divider; `cal_en` switches matched `ΔC_ref` MIM step)
  - **`6` (`RF-V`)**: `rf_v_lc_vco` varactor-tuned (`v_ctrl`) `LC` VCO (`Din = 80 µm`, `÷32` + `cal_en` `ΔC_ref` step)
  - **`7` (`RF-SUB`)**: `rf_sub_bay` substrate-coupling aggressor ring (`÷32`)
  - **`8..16` (`RF-TL`)**: 8 folded `1,000 µm` & `3,000 µm` (`w = 2.0 µm`) `Metal4`/`Metal5` transmission-line-loaded `K = 1` 21-stage delay rings (`8..15`) + matched `line-omitted` reference ring (`16`)
  - **`17..22` (`RF-T` `3.3 V` core stage class)**: matched `3.3 V` `DUT-omitted` reference ring (**`ch 17`**) + 5 `3.3 V` loaded rings (`ch 18..22`: `nfet_03v3` `10u/0.28u×32`, `20u/0.28u×32`, `20u/1.00u×32`; `pfet_03v3` `10u/0.28u×32`, `20u/0.28u×32`)
  - **`23..28` (`RF-T` `6.0 V` `Dualgate` stage class)**: matched `6.0 V` `DUT-omitted` reference ring (**`ch 23`**) + 5 `6.0 V` loaded rings (`ch 24..28`: `nfet_06v0` `10u/0.70u×32`, `20u/0.70u×32`, `20u/2.00u×32`; `pfet_06v0` `10u/0.55u×32`, `20u/0.55u×32`)
  - **`29..31` (`RF-T` `3.3 V`-stage `nfet_06v0_nvt` loaded class)**: matched `3.3 V` `DUT-omitted` reference ring (**`ch 29`**) + 2 `nfet_06v0_nvt` loaded rings (`ch 30`: `20u/1.80u×16`, `ch 31`: `20u/4.00u×16`)

## Shared-Die Family Coverage (`98` Default Shuttle-Safe RF DUTs / `122` Opt-In `--include-ldmos`)

1. **`RF-L` (`6` spirals)**: `6` Manhattan on-grid `Metal5` spiral-inductor differential `LC` oscillators (`Din = 80 µm`, `194..262 µm` OD) with `≥ 50 µm` fill-free & metal-free `IND_MK (151/5)` keepout halos, `Metal4` underpasses, `Via4` arrays, switched `ΔC_ref` Option-B MIM step, AC-coupled (`240 fF` Option-B MIM + matched `tank_n` dummy MIM) self-biased (`22 kΩ` `ppolyf_u_1k` feedback) CMOS prescaler + `÷32` TSPC divider, `1:1` selectable `ΔC_ref` CBCM replica (`0x0E`), and Kelvin DC `gm` replica (`gm_rep_d`, `gm_rep_g`).
2. **`RF-V` (`5` DUTs + `80.0 pF` decap)**: `1` varactor-tuned `LC` VCO + `4` `1:1` selectable accumulation-mode varactor CBCM C–V cells (`0x04..0x07`) + `80.0 pF` (`8×8 × 25×25 µm`) segmented Option-B MIM local `V_ctrl` decoupling bank.
3. **`RF-TL` (`8` lines + `9` rings)**: `4` shielded lines over `MSLOT2.1`-clean `7 µm`-strip slotted `Metal2` ground plane + `4 µm` coplanar flanking ground rails (`12 µm` pitch) and `4` unshielded wide-pitch lines (`22 µm` / `18 µm` pitch, `gap ≥ 3h`) across full LVS-verified `1,000 µm` and `3,000 µm` (`w = 2.0 µm`) meanders on `Metal4` (`rm4`) & `Metal5` (`tm11k`), driven by `8` `K = 1` line-loaded 21-stage rings + `1` matched `line-omitted` reference ring.
4. **`RF-SUB` (`8` pairs)**: `50, 100, 200, 500 µm` unobstructed line-of-sight substrate-coupling pairs comparing baseline vs. `p+` guard ring + `DNWELL + LVPWELL` isolation, with per-pair `dut_sel` (`0xC0..0xC7` / `0xE0..0xE7`) aggressor buffer gating and victim detector pass-switch multiplexing onto `sub_det_out`.
5. **`RF-T` (`60` default / `84` `--include-ldmos` MOSFET DUTs + `15` rings)**: full width/length/finger matrices across `nfet_03v3`, `pfet_03v3`, `nfet_06v0`, `pfet_06v0`, and `nfet_06v0_nvt` (`0` `226/0` or `210/0` LDMOS shapes by default for `56-magic-streamout` and zero-waiver `wafer-space/gf180mcu-precheck` DRC; `24` `nfet_10v0_asym` + `pfet_10v0_asym` DUTs opt-in via `--include-ldmos` at `1,400 × 2,390 µm`, see `DR-0001`), per-DUT `1:1` selectable CBCM (`0x10..0x59`, plus `0x60..0x7B` with `--include-ldmos`), `12` `K = 1` gate-loaded + `3` `DUT-omitted` 21-stage rings (`ch 17..31`), and Kelvin DC `gm,sat` taps (`t3v_gm_*`, `t6v_gm_*`).
6. **`RF-M`, `RF-S`, `RF-R`, `RF-INFRA`, & `DEF-*` Process/Continuity Monitor Windows**: `10×10` & `25×25 µm` Option-B MIM cells + `1.25 pF` North-bus CBCM pair (`F3..S4`); `4` `1:1` selectable `cap_nmos_03v3`/`06v0` MOSCAPs (`0x00..0x03`) + `250.0 pF` segmented Option-B MIM `v_bias_s` decap; all `5` unsalicided resistors (`ppolyf_u`, `ppolyf_u_1k`, `npolyf_u`, `nplus_u`, `pplus_u`, `1:1` selectable on `0x08..0x0C` and verified 5/5 against foundry `gf180mcu.lvs`); `RF-INFRA` blank-vs-blank CBCM pair (`F1..S2`) + driven `GUARD`/`GUARD_SENSE`; compact shared-die `DEF-MS` (`0.40–0.44 mm` `Metal2..Metal5` serpentines), `DEF-MC` (`Metal2..Metal5` combs), `DEF-MIM` (`3,750 µm²` isolated-bottom-plate MIM window), and `DEF-GO` (`3,750 µm²` `03v3` & `06v0` gate-oxide windows) process/continuity monitors (`DR-0001` §4); plus direct Run-3 `ro21_3v3` & `ro21_6v0` reference rings.

## Committed Macro Deliverables (`layout/rf_char_mvp/build/`)

- `rf_char_block.gds`: deterministic GDSII (`1,400 × 2,200 µm`, explicit `0/0` `PR_bndry` + `63/0` border, `0` `37/*` passivation shapes, `0` `226/*`/`210/*` LDMOS shapes, `0` `klt drc` violations across top + 17 standalone cells, **`0` raw unwaived `open_pdks` KLayout DRC + Antenna + Density violations**, all 7 FEOL/BEOL layers inside GF180D density windows).
- `rf_char_block.lef`: LEF 5.8 `CLASS BLOCK` abstract exposing full-height West & East `Metal4` `VDD`/`VSS` PDN trunks (`0` `Metal5` in `x < 42 µm` or `x > 1,358 µm`) + `81` perimeter `Metal3` signal pins (`83` pins total).
- `rf_char_block.lib`: Liberty blackbox (`type (bus_8)` + `bus (dut_sel)` + scalar signal & `pg_pin` ports) matching `gf180mcu_fd_sc_mcu7t5v0` units, verified across 10 STA corners + OpenROAD `pdngen` in a `3,880 × 5,070 µm` Run-3 floorplan.
- `rf_char_block.v` & `rf_char_block.pnl.v`: `(* blackbox *)` Verilog stub (`` `ifdef USE_POWER_PINS ``) and powered gate-level netlist stub (`inout VDD; inout VSS;`) for LibreLane synthesis, STA, and Netgen LVS.
- `rf_char_block.spice` & `rf_char_block.socket.json`: full 5-resistor LVS reference netlist (`6,803/6,803` extracted `klt lvs` devices, strict un-projected match including the `NPOLYF_U` / `NPLUS_U` / `PPLUS_U` resistor classes that `klayout-tools#9403` once left undeclared, also verified 5/5 by foundry `gf180mcu.lvs` on `cells/rf_r_bank.{gds,spice}`, `2,455/2,455` nets, `83/83` pins `compare_mos_flavour=True` match + comb-short, serpentine-open, and `RF-TL` `1000u` meander-length fault controls, plus `100%` deep Foundry `gf180mcu.lvs` match across all `4,730` post-combine devices) and `klt.socket/1` pin contract.

## Build Provenance (`build/rf_char_block.gds` & `build_slot_b/rf_char_block.gds`)

Current committed `deterministic_gds_sha256`:
- **Slot A (`build/rf_char_block.gds`, `1,400 × 2,200 µm` v2)**: `07153ac1178b92f6aeb3fe3736a4afdc76fe871d4990dcb490c68074c6734e37` (recorded in `build/verification_report.json`), superseding `264c959e46d608b34a3547f1d2ddba28f79cb30ba003b96f407b365f4c46b5b9` after fixing `rf_div2_stage` TSPC feedback & speed-balancing (`qn -> Xmp1/Xmn1`, `s2 -> Xmn5`, `Mn2..Mn5 = 3.6 µm` for `SS 125 °C` $f_{\max} > 4.0\text{ GHz}$), adding AC-coupled (`240 fF` Option-B MIM + symmetric `tank_n` dummy MIM) self-biased (`22 kΩ` `ppolyf_u_1k`) CMOS prescalers to all `7` `RF-L` / `RF-V` LC tiles, enforcing exact `0.220 µm` `SAB`-to-`Contact` spacing (`PRES/LRES/HRES.7`, `0` Magic 8.3 DRC errors), and extending `IND_MK (151/5)` + `< 1.20 µm`-sliver-pruned waffle BEOL fill + `4 × 4 µm` `COMP_dummy` `DCF.1a` infill to Slot A.
- **Slot B (`build_slot_b/rf_char_block.gds`, `1,500 × 2,800 µm` v3-slot-b)**: `c868dc2dde93650bd39dd82d41608d738256f84c92a06285c1db76d6fe7b626b` (recorded in `build_slot_b/verification_report.json`, `9,784/9,784` `klt lvs` devices, `3,669/3,669` nets (strict un-projected match), `7,138/7,138` post-combine Foundry `gf180mcu.lvs` devices), superseding `dc7c3827dca31b0821673b82f9dede4816c4226650bcdc55f9bad13be2019b24` after fixing `rf_div2_stage` TSPC feedback & speed-balancing (`qn -> Xmp1/Xmn1`, `s2 -> Xmn5`, `Mn2..Mn5 = 3.6 µm`), adding AC-coupled (`200–240 fF` Option-B MIM + symmetric `tank_n` dummy MIM) self-biased (`22 kΩ` `ppolyf_u_1k`) CMOS prescalers across all `11` `RF-L` / `RF-V` LC tiles (`L1..L10` + `VCO`), and enforcing exact `0.220 µm` `SAB`-to-`Contact` spacing (`0` Magic 8.3 DRC errors).

Both streams reproduce byte-for-byte from `generate.py` (`--variant slot_a` / `--variant slot_b`) on `klt 0.10.1.dev1136+g8a40b3279f3b` / klayout `0.30.14` (`verification_report.json` → `toolchain`).

`build/verification_report_strict_lvs.json` and `build_slot_b/verification_report_strict_lvs.json` supersede the `blocked_by: 2AMLogic/klayout-tools#9403` `lvs.full_5res_accounting` records in the sibling `verification_report.json` files, which are kept unedited as evidence. `klayout-tools#9403` is fixed (`klt 0.10.1.dev1568+gc368018503c3`), so the `NPOLYF_U` / `NPLUS_U` / `PPLUS_U` classes extract and match strictly instead of being projected out; the net/device counts rose by `3` / `3` (Slot A `2,455` / `6,803`) and (Slot B `3,669` / `9,784`) because the resistor nets and devices are now compared. Regenerate with `verify.py --build <scratch> [--variant slot_b] --report <new-name>.json`.

**Superseded hashes** (append-only record, issue #17). The v1 build `032343d0bd1c964d318251d1994a2abb9525a6fc023df96a586d2b2a4ac86285`
was committed without its klayout version. On klayout `0.30.14` the same v1 generator reproduced the same geometry but hashed
`f2aff98926226196db4da6d747d3935e1a69cbb37a4e8aad05860b54ad4e360a`. A record-level diff of the two streams showed the same
structure order, 14 of 15 structures byte-identical, and `rf_char_block__density_fill` holding the same 24,828 shapes in a
different order: the fill was written with `Shapes.insert(db.Region)`, which keeps the Region's internal iteration order, a
KLayout-build detail. `primitives.insert_region_sorted` (used by `add_density_fill`) inserts in sorted order, so the fill stream no
longer depends on Region order, and `verify.py` proves it (`density_fill_order_independence` in the report, boxes and non-box
polygons, forward vs reverse insertion). The v2 macro then replaced v1 (PR #16), giving the chain
`032343d0…` → `f2aff989…` → `5421529437885cd1…` → `264c959e46d608b3…` → `07153ac1178b92f6…`. Within the fill, stream order is KLayout's spatial shape traversal, so the hash
still pins the klayout build recorded above; the DRC/LVS census is v2's, not v1's `13` cells / `150/110/54`.

## Reproduction & Verification

Run `generate.py` and `verify.py` under the Python interpreter paired with `klt` (carrying `klayout.db` pinned in `layout/toolchain.json`):

```bash
KLT_PY="$(dirname "$(command -v klt)")/python"
# Slot A default (1,400 x 2,200 um = 3.0800 mm^2 -> layout/.scratch/slot_a/)
"$KLT_PY" layout/rf_char_mvp/generate.py
"$KLT_PY" layout/rf_char_mvp/verify.py

# Slot B Extended expansion (1,500 x 2,800 um = 4.2000 mm^2 -> layout/.scratch/slot_b/)
"$KLT_PY" layout/rf_char_mvp/generate.py --variant slot_b
"$KLT_PY" layout/rf_char_mvp/verify.py --variant slot_b

ruff check --isolated layout/rf_char_mvp/ verification/test_rf_char_mvp.py
pytest -v
```

Both commands leave `build/` and `build_slot_b/` intact. See
[layout revisions](../README.md#layout-revisions) to record or replay a new
GDS and LEF pair.

## Slot B Extended Expansion (`--variant slot_b` / `--profile slot-b`, `1,500.0 × 2,800.0 µm` = `4.2000 mm²`)

Passing `--variant slot_b` (or `--profile slot-b`) preserves the exact 83-pin `rf_char_block` socket and
`CS_N_RF` SPI protocol while expanding the macro to **`1,500.0 × 2,800.0 µm` (`4.2000 mm²`, `146` RF DUTs,
`48` post-divider oscillator mux channels)** for Slot B (`[464.80, 482.16] .. [1964.80, 3282.16] µm`):

1. **Expanded `RF-L` Spiral Matrix (`10` `RF-L` + `1` `RF-V` = `11` `Metal5` LC Oscillators, `≥ 75 µm` Keepout)**:
   adds `rf_lc_l9_pgs_ref` (`4.5t, w=15 µm, s=4 µm, d_in=120 µm` unshielded baseline), `rf_lc_l10_pgs`
   (matched spiral over slotted orthogonal `Poly2` + `Metal1` Patterned Ground Shield tied to `VSS`),
   `rf_lc_l7_din140` (`3.5t, w=10 µm, s=3 µm, d_in=140 µm`), and `rf_lc_l8_sym_din180` (`3.0t`
   mirror-symmetric center-tapped differential QVCO spiral, `w=10 µm, s=3 µm, d_in=180 µm`) on
   `dut_sel = 0xC8..0xCB` (direct `÷32`) / `0xE8..0xEB` (`÷128`).
2. **Single-Sided vs. Double-Sided Gate-Contact RF MOSFET Split (`R_g`)**:
   `16` `1:1` per-DUT selectable CBCM geometries (`0x60..0x6F`) across `nfet_03v3`, `pfet_03v3`,
   `nfet_06v0`, `pfet_06v0` (`5 µm × 8` and `10 µm × 16`, `1-sided` vs `2-sided` gate ring) plus
   `8` dedicated `K = 1` gate-loaded 21-stage delay rings + `2` co-located `DUT-omitted` reference
   rings (`0xCC..0xD5` / `0xEC..0xF5`).
3. **Stacked `Metal4 + Via4-Array + Metal5` Shielded LO/Clock Transmission Lines (`1.0 mm` & `3.0 mm`)**:
   parallel-strapped `w = 2.0 µm` `rm4 || tm11k` meanders over `MSLOT2.1`-clean slotted `Metal2`
   ground plane + coplanar `M4+M5` `VSS` shields on `K = 1` 21-stage delay rings + `1` co-located
   `line-omitted` reference ring (`0xD6..0xD8` / `0xF6..0xF8`).
4. **OpenRCX R+C Extraction Benchmarks & `60 × 60 µm` Pad/ESD `C(V)` Replica Coupons**:
   `12` `Metal2..Metal5` interdigitated combs at `1x, 2x, 4x` min spacing (`0x70..0x7B`), `3` ILD
   parallel-plate overlap capacitors (`M2/M3`, `M3/M4`, `M4/M5`, `0x7C..0x7E`), and `3` internal
   bondpad/ESD coupons (`0x7F` `pad_bare_60x60` with `0` `37/0` passivation shapes, `0x18`
   `pad_esd_60x60` with `10×10 µm` `diode_nd2ps_06v0` + `diode_pd2nw_06v0`, and `0x19`
   `esd_only_witness`).
5. **Whole-Die `ANT.16_ii_ANT.4` (`Metal3`) Protection**:
   all `17` digital `Metal3` boundary pins (`ro3v3_out`, `ro3v3_en`, `ro6v0_out`, `ro6v0_en`,
   `rf_osc_out`, `cbcm_phi1`, `cbcm_phi2`, `meas_en`, `cal_en`, `dut_sel[0..7]`) include both a
   boundary `Metal4` jumper (`≤ 21 µm` stub) and a direct `Contact -> M1 -> Via1 -> M2 -> Via2 -> M3`
   `2 × 2 µm` (`4.0 µm²`) `diode_nd2ps_06v0` clamp + layer-qualified LEF 5.8 `ANTENNAPARTIALMETALAREA`,
   `ANTENNAPARTIALMETALSIDEAREA`, and `ANTENNADIFFAREA` attributes.
