#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`RF-T` (72 default / 84 `--include-ldpmos` MOSFET geometries across 3.3V, 6.0V, 6.0V NVT,
and 10V asymmetric LDMOS + 15 K=1 gate-loaded & matched DUT-omitted 21-stage delay rings +
CBCM & Kelvin DC gm taps), `RF-S` (4 multi-finger 3.3V/6.0V MOSCAPs + 250 pF segmented Option-B
MIM V_b decap), `RF-R` (all 5 unsalicided resistor flavors), `DEF-GO` (3,750 um^2 thin & thick
gate-oxide defect sections), and the 32:1 post-divider CMOS digital oscillator mux + /4 prescaler.
"""

from __future__ import annotations

import klayout.db as db

from primitives import (
    L_COMP,
    L_CONTACT,
    L_M1,
    L_M2,
    L_M3,
    L_M4,
    L_NPLUS,
    L_NWELL,
    L_POLY2,
    L_PPLUS,
    L_VIA1,
    Pen,
    build_div2_stage_cell,
    build_mim_decap_bank_cell,
    build_mux2_cell,
    draw_mos_array,
    draw_moscap_array,
    draw_unsalicided_resistor,
    mos_spice_cards,
    moscap_spice_cards,
    snap5,
)
from rf_tl_sub import build_k1_ro21_cell

# Full ratified `RF-T` geometry matrix (`spec/structure-map.md` rows `RF-T-3V`, `RF-T-6V`, `RF-T-NVT`, `RF-T-10V`):
RF_T_3V_GEOMS = tuple(
    (model, wf, l_nm, nf)
    for model in ("nfet_03v3", "pfet_03v3")
    for wf in (5_000, 10_000, 20_000)
    for l_nm in (280, 1_000)
    for nf in (8, 32)
)  # 24 DUTs

RF_T_6V_GEOMS = tuple(
    (model, wf, l_nm, nf)
    for model, l_min in (("nfet_06v0", 700), ("pfet_06v0", 550))
    for wf in (5_000, 10_000, 20_000)
    for l_nm in (l_min, 2_000)
    for nf in (8, 32)
)  # 24 DUTs

RF_T_NVT_GEOMS = tuple(
    ("nfet_06v0_nvt", wf, l_nm, nf)
    for wf in (5_000, 10_000, 20_000)
    for l_nm in (1_800, 4_000)
    for nf in (4, 16)
)  # 12 DUTs

RF_T_10V_NFET_GEOMS = tuple(
    ("nfet_10v0_asym", wf, l_nm, nf)
    for wf in (5_000, 10_000, 25_000)
    for l_nm in (600, 2_000)
    for nf in (4, 16)
)  # 12 DUTs

RF_T_10V_PFET_GEOMS = tuple(
    ("pfet_10v0_asym", wf, l_nm, nf)
    for wf in (5_000, 10_000, 25_000)
    for l_nm in (600, 2_000)
    for nf in (4, 16)
)  # 12 DUTs (gated behind `include_ldpmos`)

# 12 designated `(model, wf, l_nm, nf)` DUTs hard-wired as `K = 1` gate loads (`V_ds = 0`)
# on dedicated 21-stage delay rings (`spec/structure-map.md:49`):
RF_T_RING_LOAD_SPECS: tuple[tuple[str, str, int, int, int, str], ...] = (
    # (tag, model, wf, l_nm, nf, ring_stage_volt)
    ("n3_w10_l0p28_f32", "nfet_03v3", 10_000, 280, 32, "3v3"),
    ("n3_w20_l0p28_f32", "nfet_03v3", 20_000, 280, 32, "3v3"),
    ("n3_w20_l1p00_f32", "nfet_03v3", 20_000, 1_000, 32, "3v3"),
    ("p3_w10_l0p28_f32", "pfet_03v3", 10_000, 280, 32, "3v3"),
    ("p3_w20_l0p28_f32", "pfet_03v3", 20_000, 280, 32, "3v3"),
    ("n6_w10_l0p70_f32", "nfet_06v0", 10_000, 700, 32, "6v0"),
    ("n6_w20_l0p70_f32", "nfet_06v0", 20_000, 700, 32, "6v0"),
    ("p6_w20_l0p55_f32", "pfet_06v0", 20_000, 550, 32, "6v0"),
    ("nvt_w20_l1p80_f16", "nfet_06v0_nvt", 20_000, 1_800, 16, "3v3"),
    ("nvt_w20_l4p00_f16", "nfet_06v0_nvt", 20_000, 4_000, 16, "3v3"),
    ("n10_w10_l0p60_f16", "nfet_10v0_asym", 10_000, 600, 16, "3v3"),
    ("n10_w25_l2p00_f16", "nfet_10v0_asym", 25_000, 2_000, 16, "3v3"),
)

# 2 designated `(model, wf, l_nm, nf)` DUTs wired directly to Kelvin DC `gm,sat` pins:
RF_T_GM_KELVIN_MAP = {
    ("nfet_03v3", 10_000, 280, 8): ("t3v_gm_d", "t3v_gm_g"),
    ("nfet_06v0", 10_000, 700, 8): ("t6v_gm_d", "t6v_gm_g"),
}


# ---------------------------------------------------------------------------
# 1. `DEF-GO` Bank (`3,750 um^2` Thin `03v3` + `3,750 um^2` Thick `06v0` Gate Oxide)
# ---------------------------------------------------------------------------


def build_def_go_bank(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `DEF-GO` (`def_go_bank`, `~300 x 88 um`):
      - `3,750 um^2` `cap_nmos_03v3` (`6 x 25f` of `1 x 25 um`) -> `def_go3_top` vs `vss`
      - `3,750 um^2` `cap_nmos_06v0` (`6 x 25f` of `1 x 25 um`) -> `def_go6_top` vs `vss`
    """
    cname = "def_go_bank"
    c = ly.create_cell(cname)
    p = Pen(ly, c)

    vss_y = 4_000
    go3_y = 8_000
    go6_y = 12_000
    bank_w, bank_h = 316_000, 86_000

    p.route(L_M3, [(4_000, vss_y), (bank_w - 4_000, vss_y)], 1_400)
    p.route(L_M3, [(4_000, go3_y), (bank_w - 4_000, go3_y)], 1_000)
    p.route(L_M3, [(4_000, go6_y), (bank_w - 4_000, go6_y)], 1_000)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 500)
        p.via_stack(tx, py, 42, 46, pad=700)
        p.route(L_M4, [(tx, py), (tx, ty)], 500)
        p.via_stack(tx, ty, 42, 46, pad=700)

    sp_cards: list[str] = []
    # 6 units of 25 fingers (`25 * 1.56 + 0.56 = 39.56 um` COMP width -> 46 um X pitch):
    # Place 3 cols x 2 rows for 03v3 (`x = 10k, 58k, 106k`, `y = 22k, 56k`? Wait: W=25u is 25 um tall -> 34 um Y pitch!)
    # Even simpler: 6 cols x 1 row for 03v3? `6 * 48 = 288 um`! Let's place 3 cols (`03v3`) + 3 cols (`06v0`) x 2 rows?
    #Wait: 2 rows of W=25u (`25 um` COMP + `6 um` overhead = `32 um` tall -> `2 * 34 + 20 = 88 um`!) would cross M4 drops unless offset!
    # 1 SINGLE ROW of 12 units (`6` `03v3` + `6` `06v0`) at `47 um` pitch is ONLY `12 * 47 + 16 = 580 um` wide x `54 um` tall — ZERO row-to-row M4 crossings!
    bank_w, bank_h = 584_000, 56_000
    p.route(L_M3, [(4_000, vss_y), (bank_w - 4_000, vss_y)], 1_400)
    p.route(L_M3, [(4_000, go3_y), (bank_w - 4_000, go3_y)], 1_000)
    p.route(L_M3, [(4_000, go6_y), (bank_w - 4_000, go6_y)], 1_000)

    for idx in range(6):
        m3 = draw_moscap_array(ly, c, 8_000 + idx * 46_000, 22_000, "cap_nmos_03v3", 25_000, 1_000, 25)
        tie_m4(m3["A"], go3_y)
        tie_m4(m3["B"], vss_y)
        tie_m4(m3["VSS"], vss_y)
        sp_cards.extend(moscap_spice_cards(f"go3_{idx}", "def_go3_top", "vss", "cap_nmos_03v3", 25_000, 1_000, 25))

    for idx in range(6):
        m6 = draw_moscap_array(ly, c, 290_000 + idx * 48_000, 22_000, "cap_nmos_06v0", 25_000, 1_000, 25)
        tie_m4(m6["A"], go6_y)
        tie_m4(m6["B"], vss_y)
        tie_m4(m6["VSS"], vss_y)
        sp_cards.extend(moscap_spice_cards(f"go6_{idx}", "def_go6_top", "vss", "cap_nmos_06v0", 25_000, 1_000, 25))

    pins: dict[str, object] = {
        "def_go3_top": (4_000, go3_y),
        "def_go6_top": (4_000, go6_y),
        "vss": (4_000, vss_y),
        "size_nm": (bank_w, bank_h),
    }
    spice = [
        f".subckt {cname} def_go3_top def_go6_top vss",
        *sp_cards,
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# 2. 32:1 Digital Post-Divider Oscillator Mux + `/4` Prescaler (`rf_osc_mux32`)
# ---------------------------------------------------------------------------


def build_osc_mux32_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build 32:1 static CMOS digital oscillator mux tree (`31 x rf_mux2_cell` controlled by
    `sel_0..sel_4`) + `/4` TSPC prescaler (`2 x rf_div2_stage`) + raw-vs-`/4` output mux
    (`1 x rf_mux2_cell` controlled by `sel_5`) -> `osc_out` (`34` cells total, `480 x 176 um`).
    """
    cname = "rf_osc_mux32"
    mux_cell, mux_pins, mux_sp = build_mux2_cell(ly)
    div_cell, div_pins, div_sp = build_div2_stage_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)

    # Arrange 34 cells (`46 x 20 um` each) in 5 clean levels by column so signals flow West -> East!
    #   Col 0 (x = 16_000):  16 Level-0 muxes (Wait: 16 rows * 22 um = 352 um tall; or 2 cols x 8 rows = 184 um tall!)
    #   Let's use 5 rows x 7 cols (`7 * 68 = 476 um` wide, `5 * 44 = 220 um` tall) with non-overlapping X offsets per row!
    #   Wait: inside `rf_passives_mux_bay` (`254 um` tall, right bay `x = 760..1290 um` = `530 um` wide),
    #   `520 x 244 um` fits 100%! Wait: we ALSO fit `RF-S` (4 MOSCAPs) + `RF-R` (5 resistors) in `rf_passives_mux_bay`,
    #   so making `rf_osc_mux32` `510 x 118 um` (or `8 cols x 5 rows`? `5 * 23 = 115 um`!) leaves `125 um` height for `RF-S` + `RF-R`!
    #   Check: `rf_mux2_cell` is `46 x 20 um`. With 4 rows (`y = 38k, 62k, 86k, 110k` -> top = `130 um`!) x 9 cols (`9 * 55 = 495 um`!):
    #   `9 * 4 = 36 >= 34` cells in **`516 x 136 um`**!!
    cell_w, cell_h = 524_000, 142_000

    # Dedicated horizontal Metal3 routing channel at bottom `y = 4_000 .. 84_000`?
    # Even cleaner: give EVERY inter-cell net and EVERY input/select/power rail its own unique horizontal Metal3 Y track,
    # and make EVERY cell's 6 pins (`vss, d0, d1, sel, vdd, y`) drop on `Metal4` at 6 unique X coordinates across all 4 rows!
    # Look at `rf_mux2_cell` pin X offsets:
    #   `vss=(1200, 2000), d0=(1200, 8400), d1=(1200, 10000), sel=(1200, 13400), vdd=(1200, 18000), y=(44600, 10000)`
    # Notice the 5 left pins of `rf_mux2_cell` are at `x_rel = 1_200` at 5 different Ys (`2000, 8400, 10000, 13400, 18000`)!
    # If each cell in a column `col` (`0..8`) and row `row` (`0..3`) is placed at:
    #   `ox = 22_000 + col * 55_000 + row * 1_600` (Wait: if we jog the 6 pins of cell `(col, row)` to `base_x + slot * 1_300`?),
    #   Wait: `34` cells * `6` pins = `204` vertical `Metal4` wires; `204 * 1_300 nm = 265_200 nm` (`265 um` < `524 um`!).
    #   Wait: we don't even need 204 global X slots if `vdd` and `vss` connect horizontally along each row's own `y_row + 2_000` and `y_row + 18_000` `Metal3` power rails!!
    #   YES!! Look at `primitives.py:1374,1382`: `rf_mux2_cell` and `rf_div2_stage` ALREADY have full-width `Metal3` `VDD` (`y_rel = 18_000`) and `VSS` (`y_rel = 2_000`) rails!
    #   Connecting all cells in `row` horizontally on `Metal3` at `y_row + 2_000` (`VSS`) and `y_row + 18_000` (`VDD`) to a single West `Metal4` `VSS` spine (`x = 6_000`) and `VDD` spine (`x = 9_000`) eliminates `68` `Metal4` wires immediately!

    # Now only `4` signal pins per mux (`d0, d1, sel, y`) and `2` per div2 (`clk, q_out`) remain = `32 * 4 + 2 * 2 = 132` vertical `Metal4` wires!
    # Let's place the 34 cells in `9 cols x 4 rows` (`pitch_x = 55_000`, `y_rows = [92_000, 116_000, 140_000, 164_000]`),
    # and put a clean horizontal `Metal3` crossbar channel at `y = 4_000 .. 88_000` (`72` tracks on `1_150 nm` pitch -> `>= 650 nm` M3 space >> `280 nm`!):
    #   - Tracks `0..31` (`y = 6_000 + i * 1_200`): `in_0 .. in_31` (`32` oscillator inputs entering from West/East!)
    #   - Tracks `32..37` (`y = 44_400 + s * 1_200`): `sel_0 .. sel_5` (`6` select bits entering from West!)
    #   - Tracks `38..70` (`y = 51_600 + m * 1_200`): `m_0 .. m_30` (31 internal mux outputs) + `d_div1`, `d_div2` (`33` internal nets, max `y = 90_000`)!
    # Let's check max Y: `51_600 + 32 * 1_200 = 90_000`, so start `y_rows` at **`[96_000, 120_000, 144_000, 168_000]`** (`cell_h = 192_000`, `192 um` tall)!
    # Wait: let's check if EVERY ONE of the `132` vertical `Metal4` wires has a strictly unique X coordinate across ALL 4 rows!
    # In column `col` (`0..8`), there are at most `4` cells (`row = 0..3`), so at most `4 * 4 = 16` signal pins in that `55_000 nm`-wide column!
    # Look! In a `55_000 nm`-wide column:
    #   Place all 4 cells (`row = 0..3`) at the SAME `ox = 26_000 + col * 55_000` (`ox .. ox + 46_000`).
    #   In the `9_000 nm` gap to the left of `ox` (`ox - 8_400 .. ox + 3_600`, `12` X slots at `1_050 nm` pitch: `ox - 8_400 + k * 1_050` for `k = 0..11`, covers all `4 rows * 3 left pins = 12` left signal pins!)
    #   AND at the right end of `ox` (`ox + 44_600 + row * 1_050` for `row = 0..3`, covers all `4` right output `y` pins)!
    #   Check X spacing between adjacent `Metal4` slots: `1_050 nm` center-to-center with `640 nm` `Via3/M4` pads -> `410 nm >= 280 nm` (`M4.2a` & `V3.2a` 100% clean!), and `ox + 44_600 + 3 * 1_050 = ox + 47_750`, while next column's `ox_next - 8_400 = ox + 55_000 - 8_400 = ox + 46_600` -> widen `pitch_x` to **`58_000 nm`** (`9 * 58 + 26 = 548 um` wide!) so `ox_next - 8_400 = ox + 49_600` (`1,850 nm` clear gap between columns)!!

    # 7 cols x 5 rows = 35 >= 34 cells! All 15 left M4 slots sit strictly LEFT of `ox + 1_200` (`ox - 16_200 .. ox - 1_500`)
    # so zero M3 pads ever enter `rf_mux2_cell` (`0` M3.2a violations!).
    pitch_x = 67_000
    y_rows = (84_000, 107_000, 130_000, 153_000, 176_000)
    cell_w, cell_h = 30_000 + 7 * pitch_x + 4_000, 198_000

    vss_spine_x, vdd_spine_x = 6_000, 9_000
    p.route(L_M3, [(3_000, 2_500), (vss_spine_x, 2_500)], 1_200)
    p.via_stack(vss_spine_x, 2_500, 42, 46, pad=900)
    p.route(L_M4, [(vss_spine_x, 2_500), (vss_spine_x, y_rows[-1] + 2_000)], 1_000)

    p.route(L_M3, [(3_000, 4_200), (vdd_spine_x, 4_200)], 1_200)
    p.via_stack(vdd_spine_x, 4_200, 42, 46, pad=900)
    p.route(L_M4, [(vdd_spine_x, 4_200), (vdd_spine_x, y_rows[-1] + 18_000)], 1_000)

    for yr in y_rows:
        p.route(L_M3, [(vss_spine_x, yr + 2_000), (cell_w - 8_000, yr + 2_000)], 900)
        p.via_stack(vss_spine_x, yr + 2_000, 42, 46, pad=800)
        p.route(L_M3, [(vdd_spine_x, yr + 18_000), (cell_w - 8_000, yr + 18_000)], 900)
        p.via_stack(vdd_spine_x, yr + 18_000, 42, 46, pad=800)

    def tr_in(i: int) -> int:
        return 6_000 + i * 1_050

    def tr_sel(s: int) -> int:
        return 39_600 + s * 1_050

    def tr_int(m: int) -> int:
        return 45_900 + m * 1_050

    pins: dict[str, object] = {}
    # Expose `in_0..in_16` on East edge (`cell_w - 3_000`), `in_17..in_31` & `sel_0..sel_5` on West edge (`3_000`)!
    track_spans: dict[int, list[int]] = {}
    for i in range(32):
        ty = tr_in(i)
        edge_x = (cell_w - 3_000) if i < 17 else 3_000
        pins[f"in_{i}"] = (edge_x, ty)
        track_spans[ty] = [edge_x]
    for s in range(6):
        ty = tr_sel(s)
        pins[f"sel_{s}"] = (3_000, ty)
        track_spans[ty] = [3_000]

    def drop_pin_to_track(pt: tuple[int, int], slot_x: int, track_y: int) -> None:
        if slot_x != pt[0]:
            p.route(L_M3, [pt, (slot_x, pt[1])], 400)
        p.via_stack(slot_x, pt[1], 42, 46, pad=620)
        p.route(L_M4, [(slot_x, pt[1]), (slot_x, track_y)], 440)
        p.via_stack(slot_x, track_y, 42, 46, pad=620)
        track_spans.setdefault(track_y, []).append(slot_x)

    # Build list of 34 logical cell ops:
    #   idx 0..15:  L0 muxes (`in_{2k}, in_{2k+1}, sel_0 -> m_{k}`)
    #   idx 16..23: L1 muxes (`m_{2k}, m_{2k+1}, sel_1 -> m_{16+k}`)
    #   idx 24..27: L2 muxes (`m_{16+2k}, m_{16+2k+1}, sel_2 -> m_{24+k}`)
    #   idx 28..29: L3 muxes (`m_{24+2k}, m_{24+2k+1}, sel_3 -> m_{28+k}`)
    #   idx 30:     L4 root mux (`m_28, m_29, sel_4 -> m_30`)
    #   idx 31:     div2 stage 0 (`m_30 -> m_31`)
    #   idx 32:     div2 stage 1 (`m_31 -> m_32`)
    #   idx 33:     prescale select mux (`m_30` when sel_5=0, `m_32` when sel_5=1 -> `osc_out`)
    sp_inst: list[str] = []
    out_track_y = tr_int(33)

    for idx in range(34):
        col = idx // 5
        row = idx % 5
        ox = 30_000 + col * pitch_x
        oy = y_rows[row]

        left_x0 = ox - 16_200 + (row * 3 + 0) * 1_050
        left_x1 = ox - 16_200 + (row * 3 + 1) * 1_050
        left_x2 = ox - 16_200 + (row * 3 + 2) * 1_050
        right_x = ox + 44_600 + row * 1_050

        if idx < 16:
            c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
            d0_t, d1_t, sel_t, y_t = tr_in(2 * idx), tr_in(2 * idx + 1), tr_sel(0), tr_int(idx)
            d0_n, d1_n, sel_n, y_n = f"in_{2 * idx}", f"in_{2 * idx + 1}", "sel_0", f"m_{idx}"
            is_mux = True
        elif idx < 24:
            k = idx - 16
            c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
            d0_t, d1_t, sel_t, y_t = tr_int(2 * k), tr_int(2 * k + 1), tr_sel(1), tr_int(idx)
            d0_n, d1_n, sel_n, y_n = f"m_{2 * k}", f"m_{2 * k + 1}", "sel_1", f"m_{idx}"
            is_mux = True
        elif idx < 28:
            k = idx - 24
            c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
            d0_t, d1_t, sel_t, y_t = tr_int(16 + 2 * k), tr_int(16 + 2 * k + 1), tr_sel(2), tr_int(idx)
            d0_n, d1_n, sel_n, y_n = f"m_{16 + 2 * k}", f"m_{16 + 2 * k + 1}", "sel_2", f"m_{idx}"
            is_mux = True
        elif idx < 30:
            k = idx - 28
            c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
            d0_t, d1_t, sel_t, y_t = tr_int(24 + 2 * k), tr_int(24 + 2 * k + 1), tr_sel(3), tr_int(idx)
            d0_n, d1_n, sel_n, y_n = f"m_{24 + 2 * k}", f"m_{24 + 2 * k + 1}", "sel_3", f"m_{idx}"
            is_mux = True
        elif idx == 30:
            c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
            d0_t, d1_t, sel_t, y_t = tr_int(28), tr_int(29), tr_sel(4), tr_int(30)
            d0_n, d1_n, sel_n, y_n = "m_28", "m_29", "sel_4", "m_30"
            is_mux = True
        elif idx == 31:
            c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(ox, oy)))
            drop_pin_to_track((ox + div_pins["clk"][0], oy + div_pins["clk"][1]), left_x1, tr_int(30))
            drop_pin_to_track((ox + div_pins["q_out"][0], oy + div_pins["q_out"][1]), right_x, tr_int(31))
            sp_inst.append("Xdiv0 m_30 m_31 vdd vss rf_div2_stage")
            is_mux = False
        elif idx == 32:
            c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(ox, oy)))
            drop_pin_to_track((ox + div_pins["clk"][0], oy + div_pins["clk"][1]), left_x1, tr_int(31))
            drop_pin_to_track((ox + div_pins["q_out"][0], oy + div_pins["q_out"][1]), right_x, tr_int(32))
            sp_inst.append("Xdiv1 m_31 m_32 vdd vss rf_div2_stage")
            is_mux = False
        else:
            c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
            d0_t, d1_t, sel_t, y_t = tr_int(30), tr_int(32), tr_sel(5), out_track_y
            d0_n, d1_n, sel_n, y_n = "m_30", "m_32", "sel_5", "osc_out"
            is_mux = True

        if is_mux:
            drop_pin_to_track((ox + mux_pins["d0"][0], oy + mux_pins["d0"][1]), left_x0, d0_t)
            drop_pin_to_track((ox + mux_pins["d1"][0], oy + mux_pins["d1"][1]), left_x1, d1_t)
            drop_pin_to_track((ox + mux_pins["sel"][0], oy + mux_pins["sel"][1]), left_x2, sel_t)
            drop_pin_to_track((ox + mux_pins["y"][0], oy + mux_pins["y"][1]), right_x, y_t)
            sp_inst.append(f"Xmux_{idx} {d0_n} {d1_n} {sel_n} {y_n} vdd vss rf_mux2_cell")

    track_spans.setdefault(out_track_y, []).append(cell_w - 3_000)
    for ty, xs in track_spans.items():
        if len(xs) >= 2:
            p.route(L_M3, [(min(xs), ty), (max(xs), ty)], 440)

    pins["osc_out"] = (cell_w - 3_000, out_track_y)
    pins["vdd"] = (3_000, 4_200)
    pins["vss"] = (3_000, 2_500)
    pins["size_nm"] = (cell_w, cell_h)

    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *mux_sp,
        "",
        *div_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_inst,
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# Reusable Continuous CMOS CBCM Strip Helper (`_draw_cbcm_strip_and_branches`)
# ---------------------------------------------------------------------------


def _draw_cbcm_strip(
    p: Pen,
    x_lo: int,
    x_hi: int,
    y_base: int,
    branch_specs: list[tuple[str, int, bool]],
) -> tuple[dict[str, tuple[int, int]], dict[str, tuple[int, int]], list[str]]:
    """Draw a continuous 3.3 V CMOS CBCM strip at `y_base` across `[x_lo .. x_hi]` with:
      - Local VDD-powered phase conditioner (`phi1 -> phi1_n`, `phi2 -> phi2_n -> phi2_b`) at `x_lo + 600`
      - Arbitrary list of `(tag, target_drain_x, is_ref)` branches placed so branch `tag`'s drain
        rises to `Metal4` at `(target_drain_x, y_base + 14_600)` (`Metal3` pin)!
    Requires consecutive `target_drain_x` sorted ascending with `>= 5_200 nm` spacing and
    `target_drain_x[0] >= x_lo + 19_000`.
    """
    # Rails at y_base + 0 (VSS) and y_base + 12_400 (VDD)
    p.box(L_M1, x_lo, y_base - 450, x_hi, y_base + 450)
    p.box(L_COMP, x_lo + 400, y_base - 270, x_hi - 400, y_base + 270)
    p.box(L_PPLUS, x_lo + 100, y_base - 570, x_hi - 100, y_base + 570)
    cx = x_lo + 1_000
    while cx <= x_hi - 1_000:
        p.square(L_CONTACT, cx, y_base, 220)
        cx += 2_000

    p.box(L_NWELL, x_lo - 600, y_base + 5_800, x_hi + 600, y_base + 13_600)
    p.box(L_M1, x_lo, y_base + 11_950, x_hi, y_base + 12_850)
    p.box(L_COMP, x_lo + 400, y_base + 12_130, x_hi - 400, y_base + 12_670)
    p.box(L_NPLUS, x_lo + 100, y_base + 11_830, x_hi - 100, y_base + 12_970)
    cx = x_lo + 1_000
    while cx <= x_hi - 1_000:
        p.square(L_CONTACT, cx, y_base + 12_400, 220)
        cx += 2_000

    def sd_col(x: int, y0: int, y1: int) -> None:
        cy = y0 + 260
        while cy + 260 <= y1:
            p.square(L_CONTACT, x, cy, 220)
            cy += 520

    def inv_cell(x0: int) -> tuple[tuple[int, int], tuple[int, int]]:
        p.box(L_COMP, x0 + 700, y_base + 1_600, x0 + 3_500, y_base + 3_600)
        p.box(L_NPLUS, x0 + 440, y_base + 1_340, x0 + 3_760, y_base + 3_860)
        p.box(L_COMP, x0 + 700, y_base + 6_800, x0 + 3_500, y_base + 10_800)
        p.box(L_PPLUS, x0 + 440, y_base + 6_540, x0 + 3_760, y_base + 11_060)
        gx = x0 + 2_100
        p.box(L_POLY2, gx - 270, y_base + 1_300, gx + 270, y_base + 11_100)
        p.square(L_CONTACT, gx, y_base + 5_000, 220)
        p.square(L_M1, gx, y_base + 5_000, 540)
        p.square(L_VIA1, gx, y_base + 5_000, 260)
        p.square(L_M2, gx, y_base + 5_000, 600)
        sx, dx = x0 + 1_060, x0 + 3_140
        sd_col(sx, y_base + 1_600, y_base + 3_600)
        p.box(L_M1, sx - 240, y_base, sx + 240, y_base + 3_600)
        sd_col(sx, y_base + 6_800, y_base + 10_800)
        p.box(L_M1, sx - 240, y_base + 6_800, sx + 240, y_base + 12_400)
        sd_col(dx, y_base + 1_600, y_base + 3_600)
        sd_col(dx, y_base + 6_800, y_base + 10_800)
        p.box(L_M1, dx - 240, y_base + 1_600, dx + 240, y_base + 10_800)
        p.square(L_VIA1, dx, y_base + 5_000, 260)
        p.square(L_M2, dx, y_base + 5_000, 600)
        return (gx, y_base + 5_000), (dx, y_base + 5_000)

    p1_in, p1_out = inv_cell(x_lo + 600)
    p2a_in, p2a_out = inv_cell(x_lo + 5_400)
    p2b_in, p2b_out = inv_cell(x_lo + 10_200)
    p.route(L_M2, [p2a_out, p2b_in], 400)

    # Horizontal Metal3 buses across the strip:
    #   y_base + 4_000: phi2_b (NMOS gates)
    #   y_base + 6_000: phi1_n (PMOS gates)
    #   y_base + 8_400: v_cbcm_dut (DUT branch PMOS sources)
    #   y_base + 10_200: v_cbcm_ref (reference branch PMOS sources)
    ng_y = y_base + 4_000
    pg_y = y_base + 6_000
    vdut_y = y_base + 8_400
    vref_y = y_base + 10_200

    p.via_stack(p1_out[0], p1_out[1], 36, 42, pad=600)
    p.route(L_M3, [p1_out, (p1_out[0], pg_y), (x_hi - 800, pg_y)], 560)

    p.via_stack(p2b_out[0], p2b_out[1], 36, 42, pad=600)
    p.route(L_M3, [p2b_out, (p2b_out[0], ng_y), (x_hi - 800, ng_y)], 560)

    p.route(L_M3, [(x_lo - 1_500, vdut_y), (x_hi - 800, vdut_y)], 560)
    p.route(L_M3, [(x_lo - 1_500, vref_y), (x_hi - 800, vref_y)], 560)

    # Bring phi1, phi2 south on Metal2 -> Metal3 at y_base - 1_800
    phi1_pt = (p1_in[0], y_base - 1_800)
    phi2_pt = (p2a_in[0], y_base - 1_800)
    p.route(L_M2, [p1_in, phi1_pt], 440)
    p.route(L_M2, [p2a_in, phi2_pt], 440)
    p.via_stack(phi1_pt[0], phi1_pt[1], 36, 42, pad=620)
    p.via_stack(phi2_pt[0], phi2_pt[1], 36, 42, pad=620)

    vss_pt = (x_lo - 1_500, y_base)
    p.box(L_M1, x_lo - 1_800, y_base - 450, x_lo, y_base + 450)
    p.via_stack(vss_pt[0], vss_pt[1], 34, 42, pad=680)

    vdd_pt = (x_lo - 3_500, y_base + 12_400)
    p.box(L_M1, x_lo - 3_800, y_base + 11_950, x_lo, y_base + 12_850)
    p.via_stack(vdd_pt[0], vdd_pt[1], 34, 42, pad=680)

    sp = [
        f"Xmp_p1_{y_base} phi1_n_{y_base} phi1 vdd vdd pfet_03v3 w=4u l=0.54u",
        f"Xmn_p1_{y_base} phi1_n_{y_base} phi1 vss vss nfet_03v3 w=2u l=0.54u",
        f"Xmp_2a_{y_base} phi2_n_{y_base} phi2 vdd vdd pfet_03v3 w=4u l=0.54u",
        f"Xmn_2a_{y_base} phi2_n_{y_base} phi2 vss vss nfet_03v3 w=2u l=0.54u",
        f"Xmp_2b_{y_base} phi2_b_{y_base} phi2_n_{y_base} vdd vdd pfet_03v3 w=4u l=0.54u",
        f"Xmn_2b_{y_base} phi2_b_{y_base} phi2_n_{y_base} vss vss nfet_03v3 w=2u l=0.54u",
    ]

    drains: dict[str, tuple[int, int]] = {}
    for tag, dx_target, is_ref in branch_specs:
        x0 = dx_target - 3_140
        p.box(L_COMP, x0 + 700, y_base + 1_600, x0 + 3_500, y_base + 3_600)
        p.box(L_NPLUS, x0 + 440, y_base + 1_340, x0 + 3_760, y_base + 3_860)
        p.box(L_COMP, x0 + 700, y_base + 6_800, x0 + 3_500, y_base + 10_800)
        p.box(L_PPLUS, x0 + 440, y_base + 6_540, x0 + 3_760, y_base + 11_060)

        gx = x0 + 2_100
        p.box(L_POLY2, gx - 270, y_base + 1_300, gx + 270, y_base + 4_450)
        p.box(L_POLY2, gx - 270, y_base + 5_550, gx + 270, y_base + 11_100)
        for gy in (ng_y, pg_y):
            p.square(L_CONTACT, gx, gy, 220)
            p.square(L_M1, gx, gy, 540)
            p.via_stack(gx, gy, 34, 42, pad=580)

        sx = x0 + 1_060
        sd_col(sx, y_base + 1_600, y_base + 3_600)
        p.box(L_M1, sx - 240, y_base, sx + 240, y_base + 3_600)

        sd_col(sx, y_base + 6_800, y_base + 10_800)
        p.box(L_M1, sx - 240, y_base + 6_800, sx + 240, y_base + 10_800)
        sup_y = vref_y if is_ref else vdut_y
        sup_net = "v_cbcm_ref" if is_ref else "v_cbcm_dut"
        p.via_stack(sx, sup_y, 34, 42, pad=580)

        # Common drain at `dx_target`: route NORTH on Metal2 (`w=440`) over M3 buses to `y_base + 14_800` -> Metal3!
        sd_col(dx_target, y_base + 1_600, y_base + 3_600)
        sd_col(dx_target, y_base + 6_800, y_base + 10_800)
        p.box(L_M1, dx_target - 240, y_base + 1_600, dx_target + 240, y_base + 10_800)
        p.via_stack(dx_target, y_base + 7_400, 34, 36, pad=560)
        d_north = (dx_target, y_base + 14_800)
        p.route(L_M2, [(dx_target, y_base + 7_400), d_north], 440)
        p.via_stack(d_north[0], d_north[1], 36, 42, pad=620)
        drains[tag] = d_north

        sp.append(f"Xmp_{tag} nd_{tag} phi1_n_{y_base} {sup_net} vdd pfet_03v3 w=4u l=0.54u")
        sp.append(f"Xmn_{tag} nd_{tag} phi2_b_{y_base} vss vss nfet_03v3 w=2u l=0.54u")

    ctrl = {
        "phi1": phi1_pt,
        "phi2": phi2_pt,
        "v_cbcm_dut": (x_lo - 1_500, vdut_y),
        "v_cbcm_ref": (x_lo - 1_500, vref_y),
        "vdd": vdd_pt,
        "vss": vss_pt,
    }
    return ctrl, drains, sp


# ---------------------------------------------------------------------------
# 3. `RF-S` + `RF-R` + `250 pF` MIM Decap + `32:1` Oscillator Mux Bay (`1,300 x 254 um`)
# ---------------------------------------------------------------------------


def build_rf_passives_mux_bay(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `rf_passives_mux_bay` (`1,300 x 254 um`) housing:
      - `250.0 pF` (`25 x 8 = 200 x 25x25 um`) segmented Option-B MIM `V_b` (`v_bias_s`) decap (`MIMTM.8b`/`11`).
      - `RF-S`: 4 multi-finger MOSCAPs (`cap_nmos_03v3` & `cap_nmos_06v0`, `10x10` & `25x25 um`) + 2 no-DUT CBCM refs.
      - `RF-R`: all 5 unsalicided resistors (`ppolyf_u` 20x56, `ppolyf_u_1k` 35x35, `npolyf_u` 20x60,
        `nplus_u` 6x95, `pplus_u` 6x32 in `VDD`-tied `Nwell`) + CBCM & Kelvin taps + matched no-DUT ref.
      - `rf_osc_mux32`: 32:1 post-divider digital CMOS oscillator mux + `/4` prescaler.
    """
    cname = "rf_passives_mux_bay"
    decap_cell, decap_pins, decap_sp = build_mim_decap_bank_cell(ly, "rf_s_decap_250pf", 25, 8, 25_000)
    mux_cell, mux_pins, mux_sp = build_osc_mux32_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, 296_000

    # Global horizontal M3 rails at very bottom (`y = 3_000 .. 15_000`):
    vss_y = 3_000
    vdd_y = 6_000
    vbias_y = 9_000
    vdut_y = 12_000
    vref_y = 15_000
    for ry, rw in ((vss_y, 1_400), (vdd_y, 1_400), (vbias_y, 1_200), (vdut_y, 800), (vref_y, 800)):
        p.route(L_M3, [(6_000, ry), (bay_w - 6_000, ry)], rw)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 500)
        p.via_stack(tx, py, 42, 46, pad=700)
        p.route(L_M4, [(tx, py), (tx, ty)], 500)
        p.via_stack(tx, ty, 42, 46, pad=700)

    # 1. Left half (`x = 12_000, y = 20_000`): `250.0 pF` segmented MIM decap (`733 x 244 um` -> `x = 12k..745k, y = 20k..264k`)
    dec_ox, dec_oy = 12_000, 20_000
    c.insert(db.CellInstArray(decap_cell.cell_index(), db.Trans(dec_ox, dec_oy)))
    dec_bx, dec_by = dec_ox + decap_pins["bias_node"][0], dec_oy + decap_pins["bias_node"][1]
    tie_m4((dec_bx, dec_by), vbias_y)
    tie_m4((dec_ox + decap_pins["vss"][0], dec_oy + decap_pins["vss"][1]), vss_y)

    # 2. Upper-right (`x = 772_000, y = 95_500`): `rf_osc_mux32` (`503 x 198 um` -> `x = 772k..1275k, y = 95.5k..293.5k`)
    mux_ox, mux_oy = 772_000, 95_500
    c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(mux_ox, mux_oy)))
    tie_m4((mux_ox + mux_pins["vss"][0], mux_oy + mux_pins["vss"][1]), vss_y, x_jog=745_500)
    tie_m4((mux_ox + mux_pins["vdd"][0], mux_oy + mux_pins["vdd"][1]), vdd_y, x_jog=747_800)

    # 3. Lower-right (`x = 758_000 .. 1_290_000, y = 24_000 .. 94_000`):
    #    Place `RF-S` (4 MOSCAPs) + `RF-R` (5 unsalicided resistors) at `y = 50_000` AND their aligned CMOS CBCM strip at `y = 24_000`!
    s3_10 = draw_moscap_array(ly, c, 778_000, 50_000, "cap_nmos_03v3", 10_000, 1_000, 10)   # w ~ 17u -> 778..795k
    s3_25 = draw_moscap_array(ly, c, 804_000, 50_000, "cap_nmos_03v3", 25_000, 1_000, 25)   # w ~ 40u -> 804..844k
    s6_10 = draw_moscap_array(ly, c, 854_000, 50_000, "cap_nmos_06v0", 10_000, 1_000, 10)   # 854..871k
    s6_25 = draw_moscap_array(ly, c, 882_000, 50_000, "cap_nmos_06v0", 25_000, 1_000, 25)   # 882..922k

    r_pp = draw_unsalicided_resistor(ly, c, 934_000, 50_000, "ppolyf_u", 20_000, 56_000)    # 934..990k
    r_1k = draw_unsalicided_resistor(ly, c, 1_002_000, 50_000, "ppolyf_u_1k", 35_000, 35_000)  # 1002..1037k
    r_np = draw_unsalicided_resistor(ly, c, 1_048_000, 50_000, "npolyf_u", 20_000, 60_000)  # 1048..1108k
    r_nd = draw_unsalicided_resistor(ly, c, 1_118_000, 54_000, "nplus_u", 6_000, 95_000)    # 1118..1213k
    r_pd = draw_unsalicided_resistor(ly, c, 1_226_000, 54_000, "pplus_u", 6_000, 32_000)    # 1226..1258k

    # Aligned CBCM branches at `y_cbcm = 24_000` (`x_lo = 758_000 .. x_hi = 1_292_000`):
    branch_specs = [
        ("s3_10", s3_10["A"][0], False),
        ("s3_25", s3_25["A"][0], False),
        ("s3_ref", 832_000, True),
        ("s6_10", s6_10["A"][0], False),
        ("s6_25", s6_25["A"][0], False),
        ("s6_ref", 912_000, True),
        ("r_pp", r_pp["A"][0], False),
        ("r_1k", r_1k["A"][0], False),
        ("r_np", r_np["A"][0], False),
        ("r_nd", r_nd["A"][0], False),
        ("r_pd", r_pd["A"][0], False),
        ("r_ref", 1_278_000, True),
    ]
    cb_ctrl, cb_drains, cb_sp = _draw_cbcm_strip(p, 758_000, 1_292_000, 24_000, branch_specs)
    tie_m4(cb_ctrl["vss"], vss_y)
    tie_m4(cb_ctrl["vdd"], vdd_y)
    tie_m4(cb_ctrl["v_cbcm_dut"], vdut_y, x_jog=752_000)
    tie_m4(cb_ctrl["v_cbcm_ref"], vref_y, x_jog=750_000)

    phi1_y, phi2_y = 17_400, 19_200
    p.route(L_M3, [(6_000, phi1_y), (cb_ctrl["phi1"][0], phi1_y)], 500)
    tie_m4(cb_ctrl["phi1"], phi1_y)
    p.route(L_M3, [(6_000, phi2_y), (cb_ctrl["phi2"][0], phi2_y)], 500)
    tie_m4(cb_ctrl["phi2"], phi2_y)

    # Wire the 4 `RF-S` MOSCAPs (straight vertical M4 from `cb_drains[tag]` to `mc["A"]`, `B -> vbias_y`, `VSS -> vss_y`)!
    for tag, mc in (("s3_10", s3_10), ("s3_25", s3_25), ("s6_10", s6_10), ("s6_25", s6_25)):
        dpt = cb_drains[tag]
        p.via_stack(dpt[0], dpt[1], 42, 46, pad=620)
        p.route(L_M4, [dpt, mc["A"]], 500)
        p.via_stack(mc["A"][0], mc["A"][1], 42, 46, pad=620)
        tie_m4(mc["B"], vbias_y)
        tie_m4(mc["VSS"], vss_y)

    # Wire the 5 `RF-R` unsalicided resistors:
    for tag, res in (("r_pp", r_pp), ("r_1k", r_1k), ("r_np", r_np), ("r_nd", r_nd), ("r_pd", r_pd)):
        dpt = cb_drains[tag]
        p.via_stack(dpt[0], dpt[1], 42, 46, pad=620)
        p.route(L_M4, [dpt, res["A"]], 500)
        p.via_stack(res["A"][0], res["A"][1], 42, 46, pad=620)

    # For `npolyf_u`, `nplus_u`, `pplus_u`: tie terminal B to terminal A (`CBCM test node` per `spec/structure-map.md:77`)
    for res in (r_np, r_nd, r_pd):
        by_shunt = res["A"][1] - 2_400
        p.route(L_M3, [res["A"], (res["A"][0], by_shunt), (res["B"][0], by_shunt), res["B"]], 500)
    tie_m4(r_nd["VSS"], vss_y)
    tie_m4(r_pd["VSS"], vss_y)
    tie_m4(r_pd["WELL"], vdd_y, x_jog=r_pd["WELL"][0] + 2_200)

    # Expose Kelvin terminals `r_ppoly_a/b` and `r_1k_a/b` to East edge (`bay_w - 6_000`) on clean M3 tracks `y = 86k..95k`
    rpp_ay, rpp_by, r1k_ay, r1k_by = 87_000, 89_500, 92_000, 94_500
    for rpt, ty in ((r_pp["A"], rpp_ay), (r_pp["B"], rpp_by), (r_1k["A"], r1k_ay), (r_1k["B"], r1k_by)):
        tie_m4(rpt, ty, x_jog=rpt[0] + 1_600)
        p.route(L_M3, [(rpt[0] + 1_600, ty), (bay_w - 6_000, ty)], 500)

    pins: dict[str, object] = {
        "phi1": (6_000, phi1_y),
        "phi2": (6_000, phi2_y),
        "v_bias_s": (6_000, vbias_y),
        "v_cbcm_dut": (6_000, vdut_y),
        "v_cbcm_ref": (6_000, vref_y),
        "r_ppoly_a": (bay_w - 6_000, rpp_ay),
        "r_ppoly_b": (bay_w - 6_000, rpp_by),
        "r_1k_a": (bay_w - 6_000, r1k_ay),
        "r_1k_b": (bay_w - 6_000, r1k_by),
    }
    mux_port_args: list[str] = []
    west_idx = 0
    for k, v in mux_pins.items():
        if k in ("size_nm", "vdd", "vss"):
            continue
        gx, gy = mux_ox + v[0], mux_oy + v[1]
        if k == "osc_out":
            p.route(L_M3, [(gx, gy), (bay_w - 6_000, gy)], 600)
            pins["rf_osc_out"] = (bay_w - 6_000, gy)
            mux_port_args.append("rf_osc_out")
        elif k.startswith("in_") and int(k.split("_")[1]) < 17:
            # East-exiting mux inputs `in_0..in_16`: straight East on M3 to `bay_w - 6_000`!
            p.route(L_M3, [(gx, gy), (bay_w - 6_000, gy)], 440)
            pins[k] = (bay_w - 6_000, gy)
            mux_port_args.append(k)
        else:
            # West-exiting mux inputs `in_17..in_31` and `sel_0..sel_5` (21 wires):
            # Rise on M4 at `x_slot = 749_800 + west_idx * 1_050` (`749.8k..770.8k`, clear of decap `<=745k`)
            # up to `y_west = 266_500 + west_idx * 1_300` (above decap `<=264k`) and run West on M3 to `x = 6_000`!
            x_slot = 749_800 + west_idx * 1_050
            y_west = 266_500 + west_idx * 1_300
            west_idx += 1
            tie_m4((gx, gy), y_west, x_jog=x_slot)
            p.route(L_M3, [(6_000, y_west), (x_slot, y_west)], 460)
            pins[k] = (6_000, y_west)
            mux_port_args.append(k)
    mux_port_args.extend(["vdd", "vss"])
    pins["vdd"] = (6_000, vdd_y)
    pins["vss"] = (6_000, vss_y)
    pins["size_nm"] = (bay_w, bay_h)

    # Replace `nd_r_pp` and `nd_r_1k` in `cb_sp` with `r_ppoly_a` and `r_1k_a`
    cb_sp_fixed = [
        ln.replace(" nd_r_pp ", " r_ppoly_a ").replace(" nd_r_1k ", " r_1k_a ")
        for ln in cb_sp
    ]

    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *decap_sp,
        "",
        *mux_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        "Xdec250 v_bias_s vss rf_s_decap_250pf",
        f"Xmux32 {' '.join(mux_port_args)} rf_osc_mux32",
        *cb_sp_fixed,
        *moscap_spice_cards("cs3_10", "nd_s3_10", "v_bias_s", "cap_nmos_03v3", 10_000, 1_000, 10),
        *moscap_spice_cards("cs3_25", "nd_s3_25", "v_bias_s", "cap_nmos_03v3", 25_000, 1_000, 25),
        *moscap_spice_cards("cs6_10", "nd_s6_10", "v_bias_s", "cap_nmos_06v0", 10_000, 1_000, 10),
        *moscap_spice_cards("cs6_25", "nd_s6_25", "v_bias_s", "cap_nmos_06v0", 25_000, 1_000, 25),
        "Rr_ppoly r_ppoly_a r_ppoly_b vss ppolyf_u l=56u w=20u",
        "Rr_1k r_1k_a r_1k_b vss ppolyf_u_1k l=35u w=35u",
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# 4. Expanded `RF-T` Bay (`72` default / `84` `--include-ldpmos` DUTs + `15` K=1 Rings)
# ---------------------------------------------------------------------------


def build_rf_t_bay(
    ly: db.Layout, *, include_ldpmos: bool = False
) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `rf_t_bay` (`1,300 x 312 um`) containing all `72` default (`84` when `include_ldpmos=True`)
    `RF-T` MOSFET geometries across `3.3 V`, `6.0 V`, `6.0 V NVT`, and `10 V` asymmetric LDMOS,
    instrumented with aligned CBCM branches + 4 matched no-DUT CBCM reference branches +
    `15` `K = 1` gate-loaded & matched `DUT-omitted` 21-stage delay rings + Kelvin DC `gm,sat` taps.
    """
    cname = "rf_t_bay"
    ro3_cell, ro3_pins, ro3_sp = build_k1_ro21_cell(ly, "3v3")
    ro6_cell, ro6_pins, ro6_sp = build_k1_ro21_cell(ly, "6v0")

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, (376_000 if include_ldpmos else 316_000)

    # Clear West vertical M4 spine (`x = 5k .. 15k`) stitching per-band M3 power/CBCM rails!
    spine_xs = {
        "vss": 5_000,
        "vdd": 7_200,
        "phi1": 9_400,
        "phi2": 11_200,
        "vdut": 13_000,
        "vref": 14_800,
    }
    base_ys = {
        "vss": 3_000,
        "vdd": 5_500,
        "phi1": 8_000,
        "phi2": 9_800,
        "vdut": 11_600,
        "vref": 13_400,
    }
    for key, ry in base_ys.items():
        p.route(L_M3, [(4_000, ry), (bay_w - 6_000, ry)], 900)
        sx = spine_xs[key]
        p.via_stack(sx, ry, 42, 46, pad=760)
        p.route(L_M4, [(sx, ry), (sx, bay_h - 6_000)], 640)

    def tie_spine(key: str, y_rail: int, x_end: int = bay_w - 6_000) -> None:
        sx = spine_xs[key]
        p.route(L_M3, [(sx, y_rail), (x_end, y_rail)], 900)
        p.via_stack(sx, y_rail, 42, 46, pad=760)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 500)
        p.via_stack(tx, py, 42, 46, pad=660)
        p.route(L_M4, [(tx, py), (tx, ty)], 480)
        p.via_stack(tx, ty, 42, 46, pad=660)

    ring_load_lookup = {(m, wf, l_nm, nf): (tag, rvolt) for tag, m, wf, l_nm, nf, rvolt in RF_T_RING_LOAD_SPECS}

    # Separate the 12 ring-loaded geometries (placed in the upper Ring Band!) from the CBCM/Kelvin Bands!
    band1_geoms = [g for g in (*RF_T_3V_GEOMS, *RF_T_NVT_GEOMS) if g not in ring_load_lookup]   # 24 - 5 + 12 - 2 = 29 DUTs
    band2_geoms = [g for g in RF_T_6V_GEOMS if g not in ring_load_lookup]                       # 24 - 3 = 21 DUTs
    band3_geoms = [g for g in RF_T_10V_NFET_GEOMS if g not in ring_load_lookup]                 # 12 - 2 = 10 DUTs

    sp_body: list[str] = []
    gm_pins: dict[str, tuple[int, int]] = {}

    def build_cbcm_dut_band(
        band_tag: str,
        geoms: list[tuple[str, int, int, int]],
        y_cbcm: int,
        y_dut: int,
        y_sup_lo: int,
        y_sup_hi: int,
        n_refs: int,
    ) -> None:
        vss_ry = y_sup_hi
        vdd_ry = y_sup_hi + 2_600
        tie_spine("vss", vss_ry)
        tie_spine("vdd", vdd_ry)

        placed: list[tuple[str, tuple[str, int, int, int], dict[str, object]]] = []
        x_cur = 42_000
        for idx, (m, wf, l_nm, nf) in enumerate(geoms):
            # Compute left margin so `bbox[0] >= x_cur`
            margin_l = 4_200 if m == "nfet_06v0_nvt" else (2_800 if "06v0" in m else 2_000)
            ox = snap5(x_cur + margin_l)
            t = draw_mos_array(ly, c, ox, y_dut, m, wf, l_nm, nf)
            bx0, _by0, bx1, _by1 = t["bbox"]
            tag = f"{band_tag}_{idx}"
            placed.append((tag, (m, wf, l_nm, nf), t))
            x_cur = snap5(bx1 + 3_400)

        # Build aligned CBCM branches for every non-Kelvin DUT in this band + `n_refs` matched no-DUT reference branches!
        branch_specs: list[tuple[str, int, bool]] = []
        for tag, gtuple, t in placed:
            if gtuple in RF_T_GM_KELVIN_MAP:
                continue
            branch_specs.append((tag, t["G"][0], False))
        for r_i in range(n_refs):
            branch_specs.append((f"{band_tag}_ref{r_i}", x_cur + 8_000 + r_i * 6_400, True))

        x_hi = max(x_cur + 8_000 + n_refs * 6_400 + 6_000, 120_000)
        cb_ctrl, cb_drains, cb_sp = _draw_cbcm_strip(p, 22_000, x_hi, y_cbcm, branch_specs)
        sp_body.extend(cb_sp)

        # Connect CBCM strip rails to West spine
        p.route(L_M3, [(spine_xs["vss"], cb_ctrl["vss"][1]), cb_ctrl["vss"]], 700)
        p.via_stack(spine_xs["vss"], cb_ctrl["vss"][1], 42, 46, pad=720)
        p.route(L_M3, [(spine_xs["vdd"], cb_ctrl["vdd"][1]), cb_ctrl["vdd"]], 700)
        p.via_stack(spine_xs["vdd"], cb_ctrl["vdd"][1], 42, 46, pad=720)
        p.route(L_M3, [(spine_xs["vdut"], cb_ctrl["v_cbcm_dut"][1]), cb_ctrl["v_cbcm_dut"]], 600)
        p.via_stack(spine_xs["vdut"], cb_ctrl["v_cbcm_dut"][1], 42, 46, pad=720)
        p.route(L_M3, [(spine_xs["vref"], cb_ctrl["v_cbcm_ref"][1]), cb_ctrl["v_cbcm_ref"]], 600)
        p.via_stack(spine_xs["vref"], cb_ctrl["v_cbcm_ref"][1], 42, 46, pad=720)

        tie_spine("phi1", y_sup_lo, cb_ctrl["phi1"][0] + 1_000)
        tie_spine("phi2", y_sup_lo + 1_800, cb_ctrl["phi2"][0] + 1_000)
        tie_m4(cb_ctrl["phi1"], y_sup_lo)
        tie_m4(cb_ctrl["phi2"], y_sup_lo + 1_800)

        gm_track_cursor = y_sup_hi + 5_200
        for tag, gtuple, t in placed:
            m, wf, l_nm, nf = gtuple
            is_p = m.startswith("pfet")
            sup_ry = vdd_ry if is_p else vss_ry
            sup_net = "vdd" if is_p else "vss"

            if gtuple in RF_T_GM_KELVIN_MAP:
                d_name, g_name = RF_T_GM_KELVIN_MAP[gtuple]
                tie_m4(t["S"], vss_ry)
                tie_m4(t["B"], vss_ry)
                d_ty, g_ty = gm_track_cursor, gm_track_cursor + 2_000
                gm_track_cursor += 4_000
                tie_m4(t["D"], d_ty)
                p.route(L_M3, [(t["D"][0], d_ty), (bay_w - 6_000, d_ty)], 500)
                tie_m4(t["G"], g_ty)
                p.route(L_M3, [(t["G"][0], g_ty), (bay_w - 6_000, g_ty)], 500)
                gm_pins[d_name] = (bay_w - 6_000, d_ty)
                gm_pins[g_name] = (bay_w - 6_000, g_ty)
                sp_body.extend(mos_spice_cards(f"m_{tag}", d_name, g_name, "vss", "vss", m, wf, l_nm, nf))
                continue

            # Straight vertical M4 from CBCM drain `cb_drains[tag]` directly into `t["G"]` (`dx == gx`!)
            dpt = cb_drains[tag]
            p.via_stack(dpt[0], dpt[1], 42, 46, pad=620)
            p.route(L_M4, [dpt, t["G"]], 480)
            p.via_stack(t["G"][0], t["G"][1], 42, 46, pad=620)

            # Tie S, D, B to `sup_ry` (`V_ds = 0` per `spec/structure-map.md:44-45`);
            # Note for `10v0_asym`, `D[0] == G[0]`, so jog `D` by `+1_500 nm` before M4 drop!
            d_jog = t["D"][0] + 1_500 if "10v0_asym" in m else None
            tie_m4(t["S"], sup_ry)
            tie_m4(t["D"], sup_ry, x_jog=d_jog)
            tie_m4(t["B"], sup_ry)
            if t["PSUB"] is not None:
                tie_m4(t["PSUB"], vss_ry, x_jog=t["PSUB"][0] - 1_500)
            sp_body.extend(mos_spice_cards(f"m_{tag}", sup_net, f"nd_{tag}", sup_net, sup_net, m, wf, l_nm, nf))

    # Band 1 (`RF-T-3V` + `RF-T-NVT`, 29 DUTs + 2 matched no-DUT refs: `y = 15k .. 74k`)
    build_cbcm_dut_band("b1", band1_geoms, y_cbcm=21_500, y_dut=41_500, y_sup_lo=15_400, y_sup_hi=69_000, n_refs=2)
    # Band 2 (`RF-T-6V`, 21 DUTs + 1 matched no-DUT ref: `y = 77k .. 138k`)
    build_cbcm_dut_band("b2", band2_geoms, y_cbcm=83_500, y_dut=103_500, y_sup_lo=77_400, y_sup_hi=131_000, n_refs=1)
    # Band 3 (`RF-T-10V` nfet_10v0_asym, 10 DUTs + 1 matched no-DUT ref: `y = 140k .. 200k`)
    build_cbcm_dut_band("b3", band3_geoms, y_cbcm=146_000, y_dut=166_000, y_sup_lo=139_900, y_sup_hi=197_000, n_refs=1)

    ring_y_base = 202_000
    if include_ldpmos:
        build_cbcm_dut_band(
            "b3p",
            list(RF_T_10V_PFET_GEOMS),
            y_cbcm=206_500,
            y_dut=227_500,
            y_sup_lo=200_400,
            y_sup_hi=265_000,
            n_refs=1,
        )
        ring_y_base = 270_000

    # Band 4 (`y = ring_y_base .. bay_h_final`): `15` `k1_ro21` rings (`Left`: `x = 24k..760k`, `3 rows x 5 cols`)
    # + `12` `K = 1` ring-loaded DUTs (`Right`: `x = 770k..1285k`, `2 sub-rows of 6 DUTs`)!
    en_ry = ring_y_base
    vss_r4 = ring_y_base + 2_200
    vdd_r4 = ring_y_base + 4_400
    p.route(L_M3, [(4_000, en_ry), (760_000, en_ry)], 800)
    tie_spine("vss", vss_r4)
    tie_spine("vdd", vdd_r4)

    ring_entries: list[tuple[str, str, tuple[str, str, int, int, int, str] | None]] = [
        ("t_ro_0", "3v3", None),
        *((f"t_ro_{1 + i}", "3v3", RF_T_RING_LOAD_SPECS[i]) for i in range(5)),
        ("t_ro_6", "6v0", None),
        *((f"t_ro_{7 + i}", "6v0", RF_T_RING_LOAD_SPECS[5 + i]) for i in range(3)),
        ("t_ro_10", "3v3", None),
        *((f"t_ro_{11 + i}", "3v3", RF_T_RING_LOAD_SPECS[8 + i]) for i in range(4)),
    ]

    vss_r4_top = ring_y_base + 86_000
    vdd_r4_top = ring_y_base + 88_400
    tie_spine("vss", vss_r4_top)
    tie_spine("vdd", vdd_r4_top)

    dut_gate_pts: dict[str, tuple[int, int]] = {}
    used_gate_xs: set[int] = set()
    for s_row, subset in ((0, RF_T_RING_LOAD_SPECS[:6]), (1, RF_T_RING_LOAD_SPECS[6:])):
        x_d = 776_000 + s_row * 2_300
        y_d = ring_y_base + (10_000 if s_row == 0 else 48_000)
        sup_vss = vss_r4 if s_row == 0 else vss_r4_top
        sup_vdd = vdd_r4 if s_row == 0 else vdd_r4_top
        for ltag, m, wf, l_nm, nf, _rv in subset:
            margin_l = 4_200 if m == "nfet_06v0_nvt" else (2_800 if "06v0" in m else 2_000)
            ox = snap5(x_d + margin_l)
            while any(abs((ox + 100) - ux) < 1_500 for ux in used_gate_xs):
                ox += 1_500
            t = draw_mos_array(ly, c, ox, y_d, m, wf, l_nm, nf)
            used_gate_xs.add(t["G"][0])
            dut_gate_pts[ltag] = t["G"]
            is_p = m.startswith("pfet")
            sup_ry = sup_vdd if is_p else sup_vss
            sup_net = "vdd" if is_p else "vss"
            d_jog = t["D"][0] + 1_500 if "10v0_asym" in m else None
            tie_m4(t["S"], sup_ry)
            tie_m4(t["D"], sup_ry, x_jog=d_jog)
            tie_m4(t["B"], sup_ry)
            x_d = snap5(t["bbox"][2] + 3_200)
            sp_body.extend(mos_spice_cards(f"m_rl_{ltag}", sup_net, f"rtap_{ltag}", sup_net, sup_net, m, wf, l_nm, nf))

    # Place 15 `k1_ro21` rings (`x = 24k..760k`, `y = +6.5k, +27.5k, +48.5k` -> top of Row 2 = `+66.5k`).
    # Route `t_ro_0..14` outputs WEST (`x = 4_000 .. ox_pt[0] <= 750_000`) at `y = +68.5k .. +85.3k` (strictly left of x=760k, clear of right DUTs!),
    # and route the 12 `load_tap -> dut_gate` tracks at `y = +91.0k .. +104.2k` (strictly above `vdd_r4_top = +88.4k`!)!
    ro_out_pins: dict[str, tuple[int, int]] = {}
    bay_h_final = ring_y_base + 108_000
    for sx in spine_xs.values():
        p.route(L_M4, [(sx, bay_h - 6_000), (sx, bay_h_final - 4_000)], 640)

    load_idx = 0
    for idx, (out_name, rvolt, lspec) in enumerate(ring_entries):
        col = idx % 5
        row = idx // 5
        rcell, rpins = (ro6_cell, ro6_pins) if rvolt == "6v0" else (ro3_cell, ro3_pins)
        cname_ro = f"k1_ro21_{rvolt}"
        rx = 24_000 + col * 144_000 + row * 6_500
        ry = ring_y_base + 6_500 + row * 21_000
        c.insert(db.CellInstArray(rcell.cell_index(), db.Trans(rx, ry)))

        tie_m4((rx + rpins["vss"][0], ry + rpins["vss"][1]), vss_r4)
        tie_m4((rx + rpins["vdd"][0], ry + rpins["vdd"][1]), vdd_r4)
        tie_m4((rx + rpins["en"][0], ry + rpins["en"][1]), en_ry, x_jog=rx + rpins["en"][0] - 1_600)

        out_ty = ring_y_base + 68_500 + idx * 1_150
        ox_pt = (rx + rpins["out"][0], ry + rpins["out"][1])
        tie_m4(ox_pt, out_ty)
        p.route(L_M3, [(4_000, out_ty), (ox_pt[0], out_ty)], 460)
        ro_out_pins[out_name] = (4_000, out_ty)

        lt_pt = (rx + rpins["load_tap"][0], ry + rpins["load_tap"][1])
        if lspec is None:
            p.via_stack(lt_pt[0], lt_pt[1], 42, 46, pad=660)
            p.route(L_M4, [lt_pt, (lt_pt[0], lt_pt[1] + 2_000)], 480)
            sp_body.append(f"X{out_name} osc_en ref_stub_{idx} {out_name} vdd vss {cname_ro}")
        else:
            ltag = lspec[0]
            gpt = dut_gate_pts[ltag]
            l_ty = ring_y_base + 91_000 + load_idx * 1_200
            load_idx += 1
            tie_m4(lt_pt, l_ty)
            p.route(L_M3, [(lt_pt[0], l_ty), (gpt[0], l_ty)], 500)
            tie_m4(gpt, l_ty)
            sp_body.append(f"X{out_name} osc_en rtap_{ltag} {out_name} vdd vss {cname_ro}")

    pins: dict[str, object] = {
        "osc_en": (4_000, en_ry),
        "phi1": (4_000, base_ys["phi1"]),
        "phi2": (4_000, base_ys["phi2"]),
        "v_cbcm_dut": (4_000, base_ys["vdut"]),
        "v_cbcm_ref": (4_000, base_ys["vref"]),
        **gm_pins,
        **ro_out_pins,
        "vdd": (4_000, base_ys["vdd"]),
        "vss": (4_000, base_ys["vss"]),
        "size_nm": (bay_w, bay_h_final),
    }
    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *ro3_sp,
        "",
        *ro6_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_body,
        ".ends",
    ]
    return c, pins, spice
