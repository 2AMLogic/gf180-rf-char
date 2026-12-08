# DR-0001 — Shared Run-3 Shuttle `rf_char_block` v2 (`3.0800 mm²`, 83-Pin Socket) Scope & Toolchain Accommodations

- **Status:** proposed
- **Date:** 2026-12-08
- **Issue / PR:** `2AMLogic/gf180-rf-char#3` / `2AMLogic/gf180-rf-char#16`
- **Integration Target:** `2AMLogic/gf180-ws-run3` shared Run-3 shuttle die (`x_die = [500..1900] µm, y_die = [520..2720] µm`, `1,400 × 2,200 µm = 3.0800 mm²`, `83`-pin macro boundary socket; GDS freeze `2026-12-13`, tapeout `2026-12-16`)

> **Process note (`CLAUDE.md`):** This decision record is proposed (`Status: proposed`); merging the `rf_char_block` v2 implementation PR does not ratify this decision record. Ratification of any spec-bound adjustment requires a dedicated ratifying PR with independent EE review, market review, and operator approval. Existing ratified documents in `spec/` (`spec/structure-map.md`, `spec/0001-rf-structure-list.md`, `spec/0002-reuse.md`, `spec/0003-die-plan.md`) remain unmodified.

## Context

`spec/structure-map.md` and `spec/0003-die-plan.md` ratify the full v1 structure inventory (`3.55 mm²` RF + `2.90 mm²` standalone defect arrays = `6.45 mm²` before shared-die cut order). On the shared Run-3 shuttle die (`gf180-ws-run3`), `rf_char_block` v2 occupies the fixed `1,400.0 × 2,200.0 µm` (`3.0800 mm²`) West core bay with a frozen `83`-pin boundary socket (shared SPI `CS_N_RF`, `CLK`, `dut_sel[7:0]`, `meas_en`, `cal_en`, `cbcm_phi1/phi2`, `ro3v3`/`ro6v0` reference rings, `rf_osc_out`, and guarded Kelvin force/sense bus taps) and must pass **unwaived** `wafer-space/gf180mcu-precheck` (`open_pdks 90e033b` KLayout DRC + Magic GDS stream-out `56-magic-streamout`).

This proposed decision record documents the exact scope partitions, toolchain accommodations, and readout mappings implemented by `layout/rf_char_mvp/generate.py` for the shared Run-3 shuttle slot.

## Proposed Scope & Implementation Decisions

### 1. Opt-In `--include-ldmos` Gating of `10v0_asym` LDMOS (`98` Default / `122` Opt-In RF DUTs)

- **Technical root cause (confirmed by both local KLayout DRC and live LibreLane `56-magic-streamout`):**
  1. Stock `open_pdks 90e033b`'s Magic tech file (`gf180mcuD.tech`) used by LibreLane `56-magic-streamout` on `gf180-ws-run3` does not define GDS layers `226/0` (`LDNMOS`) or `210/0` (`MVPSD`), emitting `[E] Error while reading cell "rf_char_block__unit_ldnmos_w*": Unknown layer/datatype in boundary, layer=226 type=0`.
  2. Stock `open_pdks 90e033b`'s `ldnmos.rb` (`MDN.17`) and `f6eeac7`'s `comp.drc`/`poly2.drc`/`ldnmos.drc` (`DF.6_MV`, `PL.4_MV`, `MDN.5c`, `MDN.10c`) raise DRC markers on `nfet_10v0_asym` and `pfet_10v0_asym`, and `wafer-space/gf180mcu-precheck` permits zero DRC waivers.
- **Proposed accommodation:** Both `10 V` asymmetric LDMOS classes (`12` `nfet_10v0_asym` + `12` `pfet_10v0_asym` = `24` DUTs) are implemented and LVS/klt-DRC verified behind `generate.py --include-ldmos` (default `False`). The default shuttle macro (`1,400 × 2,200 µm`, `98` RF DUTs across `RF-L`, `RF-V`, `RF-TL`, `RF-SUB`, `RF-T-3V`, `RF-T-6V`, `RF-T-NVT`, `RF-M`, `RF-S`, `RF-R`) emits **zero** `226/0` or `210/0` shapes, includes a `0/0` (`PR_bndry`) boundary alongside `63/0`, and passes native `open_pdks` KLayout DRC + Antenna + Density (`decks=all,-cup`, `deep`) with **zero waivers and zero violations**.

### 2. Per-DUT `1:1` Selectable CBCM & Per-Pair `RF-SUB` Addressing Within the 83-Pin Socket

- **`0x00..0x7F` (`dut_sel[7] == 0`, 1:1 Per-DUT CBCM Mode):** Every CBCM-instrumented DUT across `RF-S` (`0x00..0x03`), `RF-V` (`0x04..0x07`), `RF-R` (`0x08..0x0C`), `RF-L` `ΔC_ref` (`0x0E`), `RF-T-3V` (`0x10..0x17`, `0x20..0x29`), `RF-T-6V` (`0x30..0x37`, `0x40..0x49`), `RF-T-NVT` (`0x50..0x59`), and opt-in `RF-T-10V` (`0x60..0x6B`, `0x70..0x7B`) has its own static-CMOS-gated `cbcm_sel_branch` paired **1:1** with a co-located `no-DUT` reference branch on `v_cbcm_ref` (all unselected branches parked static OFF: PMOS gate `= VDD`, NMOS gate `= VSS`). Codes `0x80..0xFF` park all internal CBCM branches static OFF.
- **`0xC0..0xC7` / `0xE0..0xE7` (`dut_sel[7:6] == 2'b11`, Per-Pair `RF-SUB` Mode):** `dut_sel[2:0] = k ∈ {0..7}` individually selects substrate-coupling pair `k` (`b50, b100, b200, b500, i50, i100, i200, i500`), gating **only** pair `k`'s AC-coupled aggressor driver (`adrv_k`; unselected aggressors held static `0 V`) and **only** pair `k`'s series NMOS envelope-detector pass-switch (`msel_k`) onto `sub_det_out` (`meas_en = 0` measures pair `k`'s dark DC baseline; `meas_en = 1, cal_en = 0` measures pair `k`'s substrate-coupled envelope; `meas_en = 1, cal_en = 1` calibrates pair `k`'s conversion gain via local `C_cal`).

### 3. `RF-TL`, `RF-R`, and `RF-T` Readout & LVS Coverage Within the 83-Pin Socket

- **`RF-TL` (`8` folded `1.0 mm` & `3.0 mm` `Metal4`/`Metal5` lines, shielded & unshielded):**
  - Each meander's full `1,000 µm` or `3,000 µm` `w = 2.0 µm` serpentine body is marked on `M4_RES` (`110/14`, `rm4`) or `M5_RES` (`110/15`, `tm11k`) so KLayout LVS extracts and verifies exact `L = 1000u` / `3000u`, `W = 2u` against `rf_char_block.spice`.
  - Within the frozen `83`-pin socket (which has no spare 32-pad 4-wire Kelvin bank for `8` lines), `RF-TL` is read out via `8` dedicated `K = 1` line-loaded 21-stage delay rings (`osc_ch_8..15`) paired against a co-located `line-omitted` attach-path reference ring (`osc_ch_16`, `Δt_d = 1/(2 f_loaded) − 1/(2 f_ref)`). Direct 4-wire Kelvin `R/mm` and per-line CBCM `C/mm` pads are deferred to a standalone pad-rich revision.
- **`RF-R` (`5` unsalicided resistor flavors):**
  - All `5` ratified resistor geometries (`ppolyf_u` `20×56 µm`, `ppolyf_u_1k` `35×35 µm`, `npolyf_u` `20×60 µm`, `nplus_u` `6×95 µm` in `VSS` p-sub, `pplus_u` `6×32 µm` in `VDD`-tied `Nwell`) are drawn unshorted so every resistor body extracts as a distinct LVS resistor device (`Rr_ppoly`, `Rr_1k`, `Rr_npoly`, `Rr_nplus`, `Rr_pplus` in `rf_char_block.spice`).
  - Because `klt`'s `gf180mcu` Python deck currently declares only `ppolyf_u` and `ppolyf_u_1k` (`2AMLogic/klayout-tools#9403`), `verify.py` verifies all `5` unsalicided resistor classes directly against the foundry `gf180mcu.lvs` runset on standalone `rf_r_bank` (`Netlists match.` + open/short fault control) in addition to `klt lvs` on `rf_char_block`.
  - On the 83-pin socket, `ppolyf_u` (`r_ppoly_a/b`) and `ppolyf_u_1k` (`r_1k_a/b`) expose direct DC terminals alongside per-DUT CBCM (`0x08..0x0C`; terminal `B` floats during CBCM while `C_sub`/`C_j` charges through the `~1 kΩ` body with `RC < 1 ns << T_CBCM/2`), while 4-wire Kelvin DC resistance pads for `npolyf_u`, `nplus_u`, and `pplus_u` are deferred beyond the 83-pin socket.
- **`RF-T` (`60` default / `84` `--include-ldmos` MOSFET geometries):**
  - Every `RF-T` geometry is instrumented on die via either: (a) `12` dedicated `K = 1` gate-loaded 21-stage delay rings (`osc_ch_18..22`, `24..28`, `30..31`) paired with `3` matched `DUT-omitted` attach-path reference rings (`osc_ch_17`, `23`, `29`); (b) `2` direct Kelvin DC `gm,sat` anchor FETs (`t3v_gm_d/g` on `nfet_03v3` `10u/0.28u×8`, `t6v_gm_d/g` on `nfet_06v0` `10u/0.70u×8`); or (c) `46` default (`70` `--include-ldmos`) individually selectable `1:1` CBCM `C̄_gg` branches (`0x10..0x59`, plus `0x60..0x7B`). Per-device switched DC Kelvin `gm,sat` force/sense multiplexing across all `60`/`84` FETs is deferred beyond the unswitched 83-pin socket.

### 4. `RF-L` Controlled Single-Parameter Spiral Sweep (`d_in = 80 µm`)

- To keep all `6` `RF-L` spirals (`L1..L6`, up to `6.5` turns) inside the `320 × 410 µm` tile pitch with an unbroken `≥ 50.0 µm` FEOL/BEOL keepout (`max OD ≤ 266 µm`), `L1..L6` and `RF-V` VCO use a uniform `d_in = 80 µm` (`L1`: `4.5t, w=15, s=4`; `L2`: `3.5t, w=15, s=4` 1-var turns delta vs `L1`; `L3`: `6.5t, w=10, s=2` high-turn corner within `266 µm` OD cap; `L4`: `4.5t, w=10, s=4` 1-var width delta vs `L1`; `L5`: `3.5t, w=20, s=4` 1-var width delta vs `L2`; `L6`: `4.5t, w=15, s=2` 1-var spacing delta vs `L1`). Holding `d_in = 80 µm` constant across `L1..L6` eliminates simultaneous `d_in` co-variation across the turns, width, and spacing comparisons.

### 5. `DEF-*` Representative Monitor Windows Inside `3.0800 mm²` (`spec/0003-die-plan.md` Cut Order)

- Full-area defect-density qualification arrays (`DEF-MS`/`DEF-MC` `0.80 mm²`, `DEF-VIA` `0.40 mm²`, `DEF-GO` `0.90 mm²`, `DEF-MIM` `0.80 mm²` = `2.90 mm²` alone in `spec/structure-map.md:99-105`) exceed the remaining area of the `3.0800 mm²` West core bay once the `~2.95 mm²` RF families are placed, consistent with `spec/0003-die-plan.md`'s cut order prioritizing RF characterization experiments over large Poisson defect-screening arrays on a shared shuttle die.
- In `rf_char_block` v2 (`Band 0`), `DEF-MS` (`m2..m5`, `40 × 40 µm` Kelvin serpentines), `DEF-MC` (`m2..m5`, `40 × 40 µm` interdigitated combs), `DEF-MIM` (`3,750 µm²` Option-B MIM), and `DEF-GO` (`3,750 µm²` `03v3` + `3,750 µm²` `06v0` gate oxide) are explicitly scoped and reported as **process/continuity monitor windows** (not `0.1` vs `0.5 /cm²` Poisson defect-density qualification arrays), and `DEF-VIA` (`Via1..Via4` 10k-via chains) is omitted on the shared Run-3 slot.
