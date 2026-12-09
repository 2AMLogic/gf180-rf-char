#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`RF-T` (60 default / 84 `--include-ldmos` MOSFET geometries across 3.3 V, 6.0 V, 6.0 V NVT,
and opt-in 10 V asymmetric LDMOS + 15 K=1 gate-loaded & matched DUT-omitted 21-stage delay rings +
per-DUT selectable 1:1 CBCM & Kelvin DC gm taps), `RF-S` (4 multi-finger 3.3 V/6.0 V MOSCAPs +
250 pF segmented Option-B MIM V_b decap), `RF-R` (all 5 unsalicided resistor flavors), `DEF-GO`
(3,750 um^2 thin & thick gate-oxide defect sections), and the 32:1 post-divider CMOS digital
oscillator mux + /4 prescaler.
"""

from __future__ import annotations

import klayout.db as db

from primitives import (
    L_COMP,
    L_M1,
    L_M3,
    L_M3_LBL,
    L_M4,
    L_PPLUS,
    Pen,
    build_div2_stage_cell,
    build_mim_decap_bank_cell,
    build_mux2_cell,
    cbcm_code_literals,
    draw_mos_array,
    draw_moscap_array,
    draw_unsalicided_resistor,
    mos_spice_cards,
    moscap_spice_cards,
    place_cbcm_logic_grid,
    snap5,
)
from rf_tl_sub import build_k1_ro21_cell

# Ratified `RF-T` geometry matrix (`spec/structure-map.md` rows `RF-T-3V`, `RF-T-6V`, `RF-T-NVT`, `RF-T-10V`):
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
)  # 12 DUTs (gated behind `--include-ldmos`; see `DR-0001`)

RF_T_10V_PFET_GEOMS = tuple(
    ("pfet_10v0_asym", wf, l_nm, nf)
    for wf in (5_000, 10_000, 25_000)
    for l_nm in (600, 2_000)
    for nf in (4, 16)
)  # 12 DUTs (gated behind `--include-ldmos`; see `DR-0001`)

# 12 designated `(model, wf, l_nm, nf)` DUTs hard-wired as `K = 1` gate loads (`V_ds = 0`)
# on dedicated 21-stage delay rings (`spec/structure-map.md:49`):
RF_T_RING_LOAD_SPECS: tuple[tuple[str, str, int, int, int, str], ...] = (
    ("n3_w10_l0p28_f32", "nfet_03v3", 10_000, 280, 32, "3v3"),
    ("n3_w20_l0p28_f32", "nfet_03v3", 20_000, 280, 32, "3v3"),
    ("n3_w20_l1p00_f32", "nfet_03v3", 20_000, 1_000, 32, "3v3"),
    ("p3_w10_l0p28_f32", "pfet_03v3", 10_000, 280, 32, "3v3"),
    ("p3_w20_l0p28_f32", "pfet_03v3", 20_000, 280, 32, "3v3"),
    ("n6_w10_l0p70_f32", "nfet_06v0", 10_000, 700, 32, "6v0"),
    ("n6_w20_l0p70_f32", "nfet_06v0", 20_000, 700, 32, "6v0"),
    ("n6_w20_l2p00_f32", "nfet_06v0", 20_000, 2_000, 32, "6v0"),
    ("p6_w10_l0p55_f32", "pfet_06v0", 10_000, 550, 32, "6v0"),
    ("p6_w20_l0p55_f32", "pfet_06v0", 20_000, 550, 32, "6v0"),
    ("nvt_w20_l1p80_f16", "nfet_06v0_nvt", 20_000, 1_800, 16, "3v3"),
    ("nvt_w20_l4p00_f16", "nfet_06v0_nvt", 20_000, 4_000, 16, "3v3"),
)

# 2 designated `(model, wf, l_nm, nf)` DUTs wired directly to Kelvin DC `gm,sat` pins:
RF_T_GM_KELVIN_MAP = {
    ("nfet_03v3", 10_000, 280, 8): ("t3v_gm_d", "t3v_gm_g"),
    ("nfet_06v0", 10_000, 700, 8): ("t6v_gm_d", "t6v_gm_g"),
}


def _pack_m3_intervals(
    p: Pen,
    pairs: list[tuple[tuple[int, int], tuple[int, int]]],
    y_start: int,
    *,
    pitch: int = 1_020,
) -> int:
    """Connect `(pt_south, pt_north)` point pairs via greedy left-edge horizontal `Metal3`
    interval packing and vertical `Metal4` risers. Caller ensures `pt_south[0]` and `pt_north[0]`
    columns across distinct nets are separated by `>= 1,100 nm`. Returns highest track Y used.
    """
    if not pairs:
        return y_start
    indexed = sorted(
        enumerate(pairs),
        key=lambda item: (min(item[1][0][0], item[1][1][0]), max(item[1][0][0], item[1][1][0])),
    )
    track_ends: list[int] = []
    assigned: dict[int, int] = {}
    for idx, (pa, pb) in indexed:
        x_lo = min(pa[0], pb[0])
        x_hi = max(pa[0], pb[0])
        placed_tr = None
        for t_idx, end_x in enumerate(track_ends):
            if x_lo >= end_x + 1_300:
                track_ends[t_idx] = x_hi
                placed_tr = t_idx
                break
        if placed_tr is None:
            placed_tr = len(track_ends)
            track_ends.append(x_hi)
        assigned[idx] = placed_tr

    for idx, (pa, pb) in enumerate(pairs):
        ty = y_start + assigned[idx] * pitch
        for pt in (pa, pb):
            p.via_stack(pt[0], pt[1], 42, 46, pad=580)
            p.route(L_M4, [pt, (pt[0], ty)], 420)
            p.via_stack(pt[0], ty, 42, 46, pad=580)
        if pa[0] != pb[0]:
            p.route(L_M3, [(min(pa[0], pb[0]), ty), (max(pa[0], pb[0]), ty)], 380)

    return y_start + (len(track_ends) - 1) * pitch


# ---------------------------------------------------------------------------
# 1. `DEF-GO` Bank (`3,750 um^2` Thin `03v3` + `3,750 um^2` Thick `06v0` Gate Oxide)
# ---------------------------------------------------------------------------


def build_def_go_bank(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `DEF-GO` (`def_go_bank`, `584 x 56 um`):
      - `3,750 um^2` `cap_nmos_03v3` (`6 x 25f` of `1 x 25 um`) -> `def_go3_top` vs `vss`
      - `3,750 um^2` `cap_nmos_06v0` (`6 x 25f` of `1 x 25 um`) -> `def_go6_top` vs `vss`
    """
    cname = "def_go_bank"
    c = ly.create_cell(cname)
    p = Pen(ly, c)

    vss_y = 4_000
    go3_y = 8_000
    go6_y = 12_000
    bank_w, bank_h = 584_000, 56_000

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
# 1b. Standalone 5-Resistor `RF-R` Verification Bank (`rf_r_bank` for Foundry `gf180mcu.lvs`)
# ---------------------------------------------------------------------------


def build_rf_r_bank(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build standalone `rf_r_bank` containing the exact 5 ratified `RF-R` unsalicided resistor
    geometries (`ppolyf_u` 20x56, `ppolyf_u_1k` 35x35, `npolyf_u` 20x60, `nplus_u` 6x95,
    `pplus_u` 6x32 in `VDD`-tied `Nwell`) for direct verification against foundry `gf180mcu.lvs`.
    """
    cname = "rf_r_bank"
    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bank_w, bank_h = 372_000, 66_000

    vss_y, vdd_y = 4_000, 7_500
    p.route(L_M3, [(3_000, vss_y), (bank_w - 3_000, vss_y)], 1_200)
    p.route(L_M3, [(3_000, vdd_y), (bank_w - 3_000, vdd_y)], 1_200)
    p.label("vss", 4_000, vss_y, L_M3_LBL)
    p.label("vdd", 4_000, vdd_y, L_M3_LBL)

    # Global p+ substrate tie on `vss`
    p.box(L_COMP, 8_000, 3_700, 12_000, 4_300)
    p.box(L_PPLUS, 7_800, 3_500, 12_200, 4_500)
    p.contacts_row(8_400, 11_600, vss_y)
    p.box(L_M1, 8_000, 3_600, 12_000, 4_400)
    p.via_stack(10_000, vss_y, 34, 42)

    specs = (
        ("r_pp", "ppolyf_u", 20_000, 56_000, 16_000, "vss"),
        ("r_1k", "ppolyf_u_1k", 35_000, 35_000, 86_000, "vss"),
        ("r_np", "npolyf_u", 20_000, 60_000, 136_000, "vss"),
        ("r_nd", "nplus_u", 6_000, 95_000, 212_000, "vss"),
        ("r_pd", "pplus_u", 6_000, 32_000, 322_000, "vdd"),
    )
    pins: dict[str, object] = {}
    sp_lines: list[str] = []
    for tag, kind, w_nm, l_nm, x0, bulk in specs:
        r = draw_unsalicided_resistor(ly, c, x0, 20_000, kind, w_nm, l_nm)
        p.label(f"{tag}_a", r["A"][0], r["A"][1], L_M3_LBL)
        p.label(f"{tag}_b", r["B"][0], r["B"][1], L_M3_LBL)
        pins[f"{tag}_a"] = r["A"]
        pins[f"{tag}_b"] = r["B"]
        if r["VSS"] is not None:
            p.via_stack(r["VSS"][0], r["VSS"][1], 42, 46, pad=660)
            p.route(L_M4, [r["VSS"], (r["VSS"][0], vss_y)], 480)
            p.via_stack(r["VSS"][0], vss_y, 42, 46, pad=660)
        if r["WELL"] is not None:
            wx = r["WELL"][0] + 2_200
            p.route(L_M3, [r["WELL"], (wx, r["WELL"][1])], 500)
            p.via_stack(wx, r["WELL"][1], 42, 46, pad=660)
            p.route(L_M4, [(wx, r["WELL"][1]), (wx, vdd_y)], 480)
            p.via_stack(wx, vdd_y, 42, 46, pad=660)
        sp_lines.append(f"R{tag} {tag}_a {tag}_b {bulk} {kind} l={l_nm // 1_000}u w={w_nm // 1_000}u")

    pins["vdd"] = (4_000, vdd_y)
    pins["vss"] = (4_000, vss_y)
    pins["size_nm"] = (bank_w, bank_h)
    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        f".subckt {cname} {' '.join(port_order)}",
        *sp_lines,
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# 2. 32:1 Digital Post-Divider Oscillator Mux + `/4` Prescaler (`rf_osc_mux32`)
# ---------------------------------------------------------------------------


def build_osc_mux32_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build 32:1 static CMOS digital oscillator mux tree (`31 x rf_mux2_cell` controlled by
    `sel_0..sel_4`) + `/4` TSPC prescaler (`2 x rf_div2_stage`) + raw-vs-`/4` output mux
    (`1 x rf_mux2_cell` controlled by `sel_5`) -> `osc_out` (`34` cells total, `503 x 178 um`).
    """
    cname = "rf_osc_mux32"
    mux_cell, mux_pins, mux_sp = build_mux2_cell(ly)
    div_cell, div_pins, div_sp = build_div2_stage_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)

    # 7 cols x 5 rows = 35 >= 34 cells; all 15 left M4 slots sit strictly left of `ox + 1_200`.
    pitch_x = 67_000
    tr_pitch = 890
    y_rows = (72_600, 93_400, 114_200, 135_000, 155_800)
    cell_w, cell_h = 30_000 + 7 * pitch_x + 4_000, 176_000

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
        return 6_000 + i * tr_pitch

    def tr_sel(s: int) -> int:
        return 6_000 + (32 + s) * tr_pitch

    def tr_int(m: int) -> int:
        return 6_000 + (38 + m) * tr_pitch

    pins: dict[str, object] = {}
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
            p.route(L_M3, [pt, (slot_x, pt[1])], 380)
        p.via_stack(slot_x, pt[1], 42, 46, pad=560)
        p.route(L_M4, [(slot_x, pt[1]), (slot_x, track_y)], 420)
        p.via_stack(slot_x, track_y, 42, 46, pad=560)
        track_spans.setdefault(track_y, []).append(slot_x)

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
            p.route(L_M3, [(min(xs), ty), (max(xs), ty)], 380)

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
# 3. `RF-S` + `RF-R` + `250 pF` MIM Decap + `32:1` Oscillator Mux Bay (`1,300 x 312 um`)
# ---------------------------------------------------------------------------


def build_rf_passives_mux_bay(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `rf_passives_mux_bay` (`1,300 x 312 um`) housing:
      - `250.0 pF` (`25 x 8 = 200 x 25x25 um`) segmented Option-B MIM `V_b` (`v_bias_s`) decap (`MIMTM.8b`/`11`).
      - `RF-S`: 4 multi-finger MOSCAPs (`cap_nmos_03v3` & `cap_nmos_06v0`, `10x10` & `25x25 um`,
        `dut_sel = 0x00..0x03`) + 2 per-oxide 1:1 no-DUT CBCM refs (`s3_ref`, `s6_ref`).
      - `RF-R`: all 5 unsalicided resistors (`ppolyf_u` 20x56, `ppolyf_u_1k` 35x35, `npolyf_u` 20x60,
        `nplus_u` 6x95, `pplus_u` 6x32 in `VDD`-tied `Nwell`, `dut_sel = 0x08..0x0C`) + Kelvin taps
        + 1:1 matched no-DUT CBCM refs (`r_ref_a`, `r_ref_b`), with all 5 resistors extracted in LVS.
      - `rf_osc_mux32`: 32:1 post-divider digital CMOS oscillator mux + `/4` prescaler.
    """
    cname = "rf_passives_mux_bay"
    decap_cell, decap_pins, decap_sp = build_mim_decap_bank_cell(ly, "rf_s_decap_250pf", 25, 8, 25_000)
    mux_cell, mux_pins, mux_sp = build_osc_mux32_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, 304_000

    vss_y = 3_000
    vdd_y = 5_800
    vbias_y = 8_600
    vdut_y = 11_400
    vref_y = 14_200
    for ry, rw in ((vss_y, 1_400), (vdd_y, 1_400), (vbias_y, 1_200), (vdut_y, 800), (vref_y, 800)):
        p.route(L_M3, [(6_000, ry), (bay_w - 6_000, ry)], rw)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 440)
        p.via_stack(tx, py, 42, 46, pad=620)
        p.route(L_M4, [(tx, py), (tx, ty)], 440)
        p.via_stack(tx, ty, 42, 46, pad=620)

    # 1. Left half (`x = 12_000, y = 20_500`): `250.0 pF` segmented MIM decap (`733 x 244 um` -> `12k..745k, 20.5k..264.5k`)
    dec_ox, dec_oy = 12_000, 20_500
    c.insert(db.CellInstArray(decap_cell.cell_index(), db.Trans(dec_ox, dec_oy)))
    dec_bx, dec_by = dec_ox + decap_pins["bias_node"][0], dec_oy + decap_pins["bias_node"][1]
    tie_m4((dec_bx, dec_by), vbias_y)
    tie_m4((dec_ox + decap_pins["vss"][0], dec_oy + decap_pins["vss"][1]), vss_y)

    # 2. Lower-right (`x = 776_000 .. 1_292_000, y = 16_800 .. 87_000`):
    #    Self-contained `8 cols x 2 rows` Bank-0 per-DUT selectable CBCM grid (`16` cells -> `506 x 70 um`).
    #    Keep `cb_ox = 776_000` strictly east of the `23` West M4 riser slots (`748_000 .. 771_100`).
    cb_branches = [
        ("s3_10", 0, cbcm_code_literals(0), False),
        ("s3_25", 0, cbcm_code_literals(1), False),
        ("s3_ref", 0, ("s3_n", "s2_n", "s1_n", "vdd"), True),
        ("s6_10", 0, cbcm_code_literals(2), False),
        ("s6_25", 0, cbcm_code_literals(3), False),
        ("s6_ref", 0, ("s3_n", "s2_n", "s1", "vdd"), True),
        ("r_pp", 0, cbcm_code_literals(8), False),
        ("r_1k", 0, cbcm_code_literals(9), False),
        ("r_np", 0, cbcm_code_literals(10), False),
        ("r_nd", 0, cbcm_code_literals(11), False),
        ("r_ref_a", 0, ("s3", "s2_n", "vdd", "vdd"), True),
        ("r_pd", 0, cbcm_code_literals(12), False),
        ("r_ref_b", 0, cbcm_code_literals(12), True),
    ]
    cb_ox, cb_oy = 776_000, 16_800
    cb_grid = place_cbcm_logic_grid(
        ly,
        c,
        cb_ox,
        cb_oy,
        n_cols=8,
        include_predec=True,
        bank_ids=[0],
        branches=cb_branches,
    )
    cb_wp = cb_grid["west_pins"]
    cb_drains = cb_grid["drains"]
    tie_m4(cb_wp["vss"], vss_y, x_jog=772_400)
    tie_m4(cb_wp["vdd"], vdd_y, x_jog=773_500)
    tie_m4(cb_wp["vdut"], vdut_y, x_jog=774_600)
    tie_m4(cb_wp["vref"], vref_y, x_jog=775_700)

    phi1_y, phi2_y = 16_800, 18_400
    p.route(L_M3, [(6_000, phi1_y), (746_400, phi1_y)], 460)
    tie_m4(cb_wp["phi1"], phi1_y, x_jog=746_400)
    p.route(L_M3, [(6_000, phi2_y), (747_500, phi2_y)], 460)
    tie_m4(cb_wp["phi2"], phi2_y, x_jog=747_500)

    # 3. Middle-right (`x = 776_000 .. 1_285_000, y = 94_500 .. 127_000`):
    #    `RF-S` (4 MOSCAPs) + `RF-R` (all 5 unsalicided resistors, unshorted terminal B for true LVS extraction!).
    drain_xs = {pt[0] for pt in cb_drains.values()}

    def safe_x(x_nom: int, pin_dx: int) -> int:
        x_val = snap5(x_nom)
        while any(abs((x_val + pin_dx) - dx) < 1_100 for dx in drain_xs):
            x_val += 550
        return x_val

    y_dev = 94_000
    s3_10 = draw_moscap_array(ly, c, safe_x(778_000, 1_600), y_dev, "cap_nmos_03v3", 10_000, 1_000, 10)
    s3_25 = draw_moscap_array(ly, c, safe_x(802_000, 1_600), y_dev, "cap_nmos_03v3", 25_000, 1_000, 25)
    s6_10 = draw_moscap_array(ly, c, safe_x(851_000, 1_600), y_dev, "cap_nmos_06v0", 10_000, 1_000, 10)
    s6_25 = draw_moscap_array(ly, c, safe_x(877_000, 1_600), y_dev, "cap_nmos_06v0", 25_000, 1_000, 25)

    r_pp = draw_unsalicided_resistor(ly, c, safe_x(928_000, -330), y_dev, "ppolyf_u", 20_000, 56_000)
    r_1k = draw_unsalicided_resistor(ly, c, safe_x(994_000, -430), y_dev - 3_000, "ppolyf_u_1k", 35_000, 35_000)
    r_np = draw_unsalicided_resistor(ly, c, safe_x(1_040_000, -330), y_dev, "npolyf_u", 20_000, 60_000)
    r_nd = draw_unsalicided_resistor(ly, c, safe_x(1_110_000, -320), y_dev + 4_000, "nplus_u", 6_000, 95_000)
    r_pd = draw_unsalicided_resistor(ly, c, safe_x(1_218_000, -320), y_dev + 4_000, "pplus_u", 6_000, 32_000)

    loc_vss_y, loc_vdd_y, loc_vbias_y = 124_400, 125_800, 127_200
    p.route(L_M3, [(772_400, loc_vss_y), (bay_w - 6_000, loc_vss_y)], 720)
    p.via_stack(772_400, loc_vss_y, 42, 46, pad=600)
    p.route(L_M4, [(772_400, vss_y), (772_400, loc_vss_y)], 480)

    p.route(L_M3, [(773_500, loc_vdd_y), (bay_w - 6_000, loc_vdd_y)], 720)
    p.via_stack(773_500, loc_vdd_y, 42, 46, pad=600)
    p.route(L_M4, [(773_500, vdd_y), (773_500, loc_vdd_y)], 480)

    p.route(L_M3, [(745_300, loc_vbias_y), (926_000, loc_vbias_y)], 720)
    tie_m4((745_300, loc_vbias_y), vbias_y)

    route_pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for tag, mc in (("s3_10", s3_10), ("s3_25", s3_25), ("s6_10", s6_10), ("s6_25", s6_25)):
        route_pairs.append((cb_drains[tag], mc["A"]))
        tie_m4(mc["B"], loc_vbias_y)
        tie_m4(mc["VSS"], loc_vss_y)

    for tag, res in (("r_pp", r_pp), ("r_1k", r_1k), ("r_np", r_np), ("r_nd", r_nd), ("r_pd", r_pd)):
        route_pairs.append((cb_drains[tag], res["A"]))

    _pack_m3_intervals(p, route_pairs, int(cb_grid["bbox"][3]) + 600, pitch=980)

    tie_m4(r_nd["VSS"], loc_vss_y)
    tie_m4(r_pd["VSS"], loc_vss_y)
    tie_m4(r_pd["WELL"], loc_vdd_y, x_jog=r_pd["WELL"][0] + 2_200)

    rpp_ay, rpp_by, r1k_ay, r1k_by = 119_200, 120_500, 121_800, 123_100
    for rpt, ty in ((r_pp["A"], rpp_ay), (r_pp["B"], rpp_by), (r_1k["A"], r1k_ay), (r_1k["B"], r1k_by)):
        tie_m4(rpt, ty, x_jog=rpt[0] + 1_600)
        p.route(L_M3, [(rpt[0] + 1_600, ty), (bay_w - 6_000, ty)], 420)

    # 4. Upper-right (`x = 776_000, y = 128_000`): `rf_osc_mux32` (`503 x 175 um` -> `776k..1279k, 128k..303k`)
    mux_ox, mux_oy = 776_000, 128_000
    c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(mux_ox, mux_oy)))
    tie_m4((mux_ox + mux_pins["vss"][0], mux_oy + mux_pins["vss"][1]), loc_vss_y, x_jog=772_400)
    tie_m4((mux_ox + mux_pins["vdd"][0], mux_oy + mux_pins["vdd"][1]), loc_vdd_y, x_jog=773_500)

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
    sel_x_slots: dict[int, int] = {}
    for k, v in mux_pins.items():
        if k in ("size_nm", "vdd", "vss"):
            continue
        gx, gy = mux_ox + v[0], mux_oy + v[1]
        if k == "osc_out":
            p.route(L_M3, [(gx, gy), (bay_w - 6_000, gy)], 600)
            pins["rf_osc_out"] = (bay_w - 6_000, gy)
            mux_port_args.append("rf_osc_out")
        elif k.startswith("in_") and int(k.split("_")[1]) < 17:
            p.route(L_M3, [(gx, gy), (bay_w - 6_000, gy)], 420)
            pins[k] = (bay_w - 6_000, gy)
            mux_port_args.append(k)
        else:
            x_slot = 748_600 + west_idx * 1_000
            y_west = 266_500 + west_idx * 1_450
            west_idx += 1
            tie_m4((gx, gy), y_west, x_jog=x_slot)
            p.route(L_M3, [(6_000, y_west), (x_slot, y_west)], 440)
            pins[k] = (6_000, y_west)
            mux_port_args.append(k)
            if k.startswith("sel_"):
                s_idx = int(k.split("_")[1])
                sel_x_slots[s_idx] = x_slot
                # Also drop down on `x_slot` to Bank-0 CBCM predecoder `s{s_idx}`!
                tie_m4(cb_wp[f"s{s_idx}"], gy, x_jog=x_slot)

    # Also route `sel_6` and `sel_7` from West edge `(6_000, y_west)` down to Bank-0 CBCM predecoder `s6, s7`!
    for s_idx in (6, 7):
        x_slot = 748_600 + west_idx * 1_000
        y_west = 266_500 + west_idx * 1_450
        west_idx += 1
        tie_m4(cb_wp[f"s{s_idx}"], y_west, x_jog=x_slot)
        p.route(L_M3, [(6_000, y_west), (x_slot, y_west)], 440)
        pins[f"sel_{s_idx}"] = (6_000, y_west)

    mux_port_args.extend(["vdd", "vss"])
    pins["vdd"] = (6_000, vdd_y)
    pins["vss"] = (6_000, vss_y)
    pins["size_nm"] = (bay_w, bay_h)

    cb_inst_fixed = [
        ln.replace(" nd_r_pp ", " r_ppoly_a ")
        .replace(" nd_r_1k ", " r_1k_a ")
        .replace(" phi1 ", " phi1 ")
        for ln in cb_grid["inst_spice"]
    ]
    for s_idx in range(8):
        cb_inst_fixed = [
            f" {ln} ".replace(f" s{s_idx} ", f" sel_{s_idx} ").strip()
            for ln in cb_inst_fixed
        ]

    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *decap_sp,
        "",
        *mux_sp,
        "",
        *cb_grid["subckt_defs"],
        "",
        f".subckt {cname} {' '.join(port_order)}",
        "Xdec250 v_bias_s vss rf_s_decap_250pf",
        f"Xmux32 {' '.join(mux_port_args)} rf_osc_mux32",
        *cb_inst_fixed,
        *moscap_spice_cards("cs3_10", "nd_s3_10", "v_bias_s", "cap_nmos_03v3", 10_000, 1_000, 10),
        *moscap_spice_cards("cs3_25", "nd_s3_25", "v_bias_s", "cap_nmos_03v3", 25_000, 1_000, 25),
        *moscap_spice_cards("cs6_10", "nd_s6_10", "v_bias_s", "cap_nmos_06v0", 10_000, 1_000, 10),
        *moscap_spice_cards("cs6_25", "nd_s6_25", "v_bias_s", "cap_nmos_06v0", 25_000, 1_000, 25),
        "Rr_ppoly r_ppoly_a r_ppoly_b vss ppolyf_u l=56u w=20u",
        "Rr_1k r_1k_a r_1k_b vss ppolyf_u_1k l=35u w=35u",
        "Xr_npoly nd_r_np nd_r_np_b vss npolyf_u r_length=60u r_width=20u",
        "Xr_nplus nd_r_nd nd_r_nd_b vss nplus_u r_length=95u r_width=6u",
        "Xr_pplus nd_r_pd nd_r_pd_b vdd pplus_u r_length=32u r_width=6u",
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# 4. `RF-T` Bay (`60` default / `84` `--include-ldmos` DUTs + `15` K=1 Rings + 1:1 Selectable CBCM)
# ---------------------------------------------------------------------------


def build_rf_t_bay(
    ly: db.Layout, *, include_ldmos: bool = False
) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `rf_t_bay` (`1,300 x 291 um` default; `1,300 x 409 um` when `include_ldmos=True`)
    containing `60` default (`84` when `include_ldmos=True`) `RF-T` MOSFET geometries across
    `3.3 V`, `6.0 V`, `6.0 V NVT` (plus opt-in `10 V` asymmetric LDMOS), instrumented with
    per-DUT `dut_sel[7:0]`-selectable CBCM branches (`1:1` local no-DUT reference cancellation),
    `15` `K = 1` gate-loaded & matched `DUT-omitted` 21-stage delay rings, and Kelvin DC `gm,sat` taps.
    """
    cname = "rf_t_bay"
    ro3_cell, ro3_pins, ro3_sp = build_k1_ro21_cell(ly, "3v3")
    ro6_cell, ro6_pins, ro6_sp = build_k1_ro21_cell(ly, "6v0")

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w = 1_300_000

    bank_ids_all = [1, 2, 3, 4, 5, 6, 7] if include_ldmos else [1, 2, 3, 4, 5]
    spine_names = [
        "vss",
        "vdd",
        "phi1",
        "phi2",
        "vdut",
        "vref",
        *(f"s{i}" for i in range(8)),
        *(f"s{i}_n" for i in range(4)),
        *(f"{ph}_b{bid}" for bid in bank_ids_all for ph in ("phi1", "phi2")),
    ]
    spine_xs: dict[str, int] = {k: 5_000 + idx * 1_050 for idx, k in enumerate(spine_names)}
    spine_spans: dict[str, list[int]] = {}
    grid_ox = snap5(max(spine_xs.values()) + 2_400)  # ~39_000 (default) or ~43_200 (`include_ldmos`)

    def tap_spine(key: str, pt: tuple[int, int]) -> None:
        sx = spine_xs[key]
        if pt[0] != sx:
            p.route(L_M3, [(min(sx, pt[0]), pt[1]), (max(sx, pt[0]), pt[1])], 420)
        p.via_stack(sx, pt[1], 42, 46, pad=580)
        spine_spans.setdefault(key, []).append(pt[1])

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 440)
        p.via_stack(tx, py, 42, 46, pad=600)
        p.route(L_M4, [(tx, py), (tx, ty)], 440)
        p.via_stack(tx, ty, 42, 46, pad=600)

    # Full-width base `vss`, `vdd`, `vref` rails (`y = 2_600, 4_200, 5_800`)
    base_ys: dict[str, int] = {
        "vss": 2_600,
        "vdd": 4_200,
        "vref": 5_800,
    }
    for k in ("vss", "vdd", "vref"):
        p.route(L_M3, [(4_000, base_ys[k]), (bay_w - 6_000, base_ys[k])], 760)
        tap_spine(k, (spine_xs[k], base_ys[k]))

    ring_load_lookup = {(m, wf, l_nm, nf): (tag, rvolt) for tag, m, wf, l_nm, nf, rvolt in RF_T_RING_LOAD_SPECS}

    # Partition non-ring DUTs by flavor so every CBCM DUT gets a deterministic `(bank_id, item_code)`!
    rem_n3 = [g for g in RF_T_3V_GEOMS if g[0] == "nfet_03v3" and g not in ring_load_lookup]     # 9 (1 Kelvin + 8 CBCM)
    rem_p3 = [g for g in RF_T_3V_GEOMS if g[0] == "pfet_03v3" and g not in ring_load_lookup]     # 10 CBCM
    rem_n6 = [g for g in RF_T_6V_GEOMS if g[0] == "nfet_06v0" and g not in ring_load_lookup]     # 9 (1 Kelvin + 8 CBCM)
    rem_p6 = [g for g in RF_T_6V_GEOMS if g[0] == "pfet_06v0" and g not in ring_load_lookup]     # 10 CBCM
    rem_nvt = [g for g in RF_T_NVT_GEOMS if g not in ring_load_lookup]                           # 10 CBCM (6 nf=4 + 4 nf=16)
    rem_nvt_f4 = [g for g in rem_nvt if g[3] == 4]                                               # 6 CBCM (in Band 1)
    rem_nvt_f16 = [g for g in rem_nvt if g[3] == 16]                                             # 4 CBCM (in Band 2)

    sp_body: list[str] = []
    gm_pins: dict[str, tuple[int, int]] = {}
    subckt_defs_collected: list[str] = []

    def wire_grid_to_spine(g: dict[str, object], *, is_predec: bool) -> None:
        wp = g["west_pins"]
        for k in ("vss", "vdd", "vdut", "vref"):
            tap_spine(k, wp[k])
        if is_predec:
            for k in ("phi1", "phi2", *(f"s{i}" for i in range(8)), *(f"s{i}_n" for i in range(4))):
                tap_spine(k, wp[k])
            for bid in bank_ids_all:
                tap_spine(f"phi1_b{bid}", wp[f"phi1_b{bid}"])
                tap_spine(f"phi2_b{bid}", wp[f"phi2_b{bid}"])
        else:
            for k in (*(f"s{i}" for i in range(4)), *(f"s{i}_n" for i in range(4))):
                tap_spine(k, wp[k])
            for k in wp:
                if k.startswith("phi1_b") or k.startswith("phi2_b"):
                    tap_spine(k, wp[k])

    def place_and_wire_duts(
        dut_items: list[tuple[str | None, tuple[str, int, int, int]]],
        drains: dict[str, tuple[int, int]],
        x_start: int,
        y_pack_start: int,
        y_dut: int,
        y_sup_vss: int,
        y_sup_vdd: int,
    ) -> int:
        p.route(L_M3, [(spine_xs["vss"], y_sup_vss), (bay_w - 6_000, y_sup_vss)], 800)
        tap_spine("vss", (spine_xs["vss"], y_sup_vss))
        p.route(L_M3, [(spine_xs["vdd"], y_sup_vdd), (bay_w - 6_000, y_sup_vdd)], 800)
        tap_spine("vdd", (spine_xs["vdd"], y_sup_vdd))

        drain_xs = {pt[0] for pt in drains.values()}
        x_cur = x_start
        pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
        gm_ty = y_sup_vdd + 1_900

        for idx, (cb_tag, gtuple) in enumerate(dut_items):
            m, wf, l_nm, nf = gtuple
            margin_l = 4_200 if m == "nfet_06v0_nvt" else (2_800 if "06v0" in m else 2_000)
            ox = snap5(x_cur + margin_l)
            if cb_tag is not None:
                while any(abs((ox + 100) - dx) < 1_100 for dx in drain_xs):
                    ox += 550
            t = draw_mos_array(ly, c, ox, y_dut, m, wf, l_nm, nf)
            x_cur = snap5(t["bbox"][2] + 3_000)

            is_p = m.startswith("pfet")
            sup_ry = y_sup_vdd if is_p else y_sup_vss
            sup_net = "vdd" if is_p else "vss"

            if cb_tag is None:
                d_name, g_name = RF_T_GM_KELVIN_MAP[gtuple]
                tie_m4(t["S"], y_sup_vss)
                tie_m4(t["B"], y_sup_vss)
                d_ty, g_ty = gm_ty, gm_ty + 1_600
                gm_ty += 3_200
                tie_m4(t["D"], d_ty)
                p.route(L_M3, [(t["D"][0], d_ty), (bay_w - 6_000, d_ty)], 460)
                tie_m4(t["G"], g_ty)
                p.route(L_M3, [(t["G"][0], g_ty), (bay_w - 6_000, g_ty)], 460)
                gm_pins[d_name] = (bay_w - 6_000, d_ty)
                gm_pins[g_name] = (bay_w - 6_000, g_ty)
                sp_body.extend(mos_spice_cards(f"m_gm_{d_name}", d_name, g_name, "vss", "vss", m, wf, l_nm, nf))
                continue

            pairs.append((drains[cb_tag], t["G"]))
            d_jog = t["D"][0] + 1_500 if "10v0_asym" in m else None
            tie_m4(t["S"], sup_ry)
            tie_m4(t["D"], sup_ry, x_jog=d_jog)
            tie_m4(t["B"], sup_ry)
            if t["PSUB"] is not None:
                tie_m4(t["PSUB"], y_sup_vss, x_jog=t["PSUB"][0] - 1_500)
            sp_body.extend(mos_spice_cards(f"m_{cb_tag}_{idx}", sup_net, f"nd_{cb_tag}", sup_net, sup_net, m, wf, l_nm, nf))

        _pack_m3_intervals(p, pairs, y_pack_start, pitch=980)
        return max(y_sup_vdd, gm_ty - 1_600)

    # ---- Band 1 (`y = 7_400 .. 108_500`): `27` 1-row CBCM branches (`8` n3 + `1` ref + `10` p3 + `2` ref + `6` nvt_f4)
    #      + Predecoder (`7` or `9` cells on Left `x = grid_ox .. 455k`) + `25` DUTs on Right (`x = 468k .. 1255k`) ----
    b1_branches: list[tuple[str, int, tuple[str, str, str, str], bool]] = []
    b1_duts: list[tuple[str | None, tuple[str, int, int, int]]] = []

    n3_idx = 0
    for gtuple in rem_n3:
        if gtuple in RF_T_GM_KELVIN_MAP:
            b1_duts.append((None, gtuple))
        else:
            tag = f"b1_n3_{n3_idx}"
            b1_branches.append((tag, 1, cbcm_code_literals(n3_idx), False))
            b1_duts.append((tag, gtuple))
            n3_idx += 1
    b1_branches.append(("b1_n3_ref", 1, ("s3_n", "vdd", "vdd", "vdd"), True))

    for p3_idx, gtuple in enumerate(rem_p3):
        tag = f"b2_p3_{p3_idx}"
        b1_branches.append((tag, 2, cbcm_code_literals(p3_idx), False))
        b1_duts.append((tag, gtuple))
    b1_branches.append(("b2_p3_refa", 2, ("s3_n", "vdd", "vdd", "vdd"), True))
    b1_branches.append(("b2_p3_refb", 2, ("s3", "s2_n", "s1_n", "vdd"), True))

    for nvt_i, gtuple in enumerate(rem_nvt_f4):
        tag = f"b5_nvt_{nvt_i}"
        b1_branches.append((tag, 5, cbcm_code_literals(nvt_i), False))
        b1_duts.append((tag, gtuple))

    g_b1 = place_cbcm_logic_grid(
        ly,
        c,
        grid_ox,
        7_400,
        n_cols=27,
        include_predec=False,
        bank_ids=[1, 2, 5],
        branches=b1_branches,
    )
    subckt_defs_collected = list(g_b1["subckt_defs"])
    sp_body.extend(g_b1["inst_spice"])
    wire_grid_to_spine(g_b1, is_predec=False)

    # Place Band-1 DUTs on Right (`x >= 462_000`) and pack Band-1 gate intervals FIRST so `g_pre` sits strictly above `b1_pack_top`!
    b1_drain_xs = {pt[0] for pt in g_b1["drains"].values()}
    b1_x_cur = 462_000
    b1_placed: list[tuple[str | None, tuple[str, int, int, int], dict[str, object]]] = []
    b1_pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    y_b1_dut = 80_500
    for cb_tag, gtuple in b1_duts:
        m, wf, l_nm, nf = gtuple
        margin_l = 4_200 if m == "nfet_06v0_nvt" else (2_800 if "06v0" in m else 2_000)
        ox = snap5(b1_x_cur + margin_l)
        if cb_tag is not None:
            while any(abs((ox + 100) - dx) < 1_100 for dx in b1_drain_xs):
                ox += 550
        t = draw_mos_array(ly, c, ox, y_b1_dut, m, wf, l_nm, nf)
        b1_x_cur = snap5(t["bbox"][2] + 3_000)
        b1_placed.append((cb_tag, gtuple, t))
        if cb_tag is not None:
            b1_pairs.append((g_b1["drains"][cb_tag], t["G"]))

    b1_pack_top = _pack_m3_intervals(p, b1_pairs, int(g_b1["bbox"][3]) + 600, pitch=980)

    # Predecoder grid on Left (`y = b1_pack_top + 1_400`, `7` cells default / `9` cells `include_ldmos` -> `x <= 454_000`)
    g_pre = place_cbcm_logic_grid(
        ly,
        c,
        grid_ox,
        snap5(b1_pack_top + 1_400),
        n_cols=9,
        include_predec=True,
        export_predec_west=True,
        bank_ids=bank_ids_all,
        branches=[],
        emit_branch_drains_north=False,
    )
    sp_body.extend(g_pre["inst_spice"])
    wire_grid_to_spine(g_pre, is_predec=True)
    for ext_k in ("phi1", "phi2", "vdut", *(f"s{i}" for i in range(8))):
        ey = g_pre["west_pins"][ext_k][1]
        base_ys[ext_k] = ey
        p.route(L_M3, [(4_000, ey), (grid_ox, ey)], 380)

    b1_sup_vss = max(int(g_pre["bbox"][3]) + 1_400, y_b1_dut + 26_500)
    b1_sup_vdd = b1_sup_vss + 1_600
    p.route(L_M3, [(spine_xs["vss"], b1_sup_vss), (bay_w - 6_000, b1_sup_vss)], 800)
    tap_spine("vss", (spine_xs["vss"], b1_sup_vss))
    p.route(L_M3, [(spine_xs["vdd"], b1_sup_vdd), (bay_w - 6_000, b1_sup_vdd)], 800)
    tap_spine("vdd", (spine_xs["vdd"], b1_sup_vdd))

    b1_gm_ty = b1_sup_vdd + 1_700
    for idx, (cb_tag, gtuple, t) in enumerate(b1_placed):
        m, wf, l_nm, nf = gtuple
        is_p = m.startswith("pfet")
        sup_ry = b1_sup_vdd if is_p else b1_sup_vss
        sup_net = "vdd" if is_p else "vss"
        if cb_tag is None:
            d_name, g_name = RF_T_GM_KELVIN_MAP[gtuple]
            tie_m4(t["S"], b1_sup_vss)
            tie_m4(t["B"], b1_sup_vss)
            d_ty, g_ty = b1_gm_ty, b1_gm_ty + 1_500
            b1_gm_ty += 3_000
            tie_m4(t["D"], d_ty)
            p.route(L_M3, [(t["D"][0], d_ty), (bay_w - 6_000, d_ty)], 460)
            tie_m4(t["G"], g_ty)
            p.route(L_M3, [(t["G"][0], g_ty), (bay_w - 6_000, g_ty)], 460)
            gm_pins[d_name] = (bay_w - 6_000, d_ty)
            gm_pins[g_name] = (bay_w - 6_000, g_ty)
            sp_body.extend(mos_spice_cards(f"m_gm_{d_name}", d_name, g_name, "vss", "vss", m, wf, l_nm, nf))
        else:
            tie_m4(t["S"], sup_ry)
            tie_m4(t["D"], sup_ry)
            tie_m4(t["B"], sup_ry)
            sp_body.extend(mos_spice_cards(f"m_{cb_tag}_{idx}", sup_net, f"nd_{cb_tag}", sup_net, sup_net, m, wf, l_nm, nf))

    b1_top = max(int(g_pre["bbox"][3]), b1_gm_ty - 1_500)

    # ---- Band 2 (`y = b1_top + 2_600`): `27` 1-row CBCM branches (`8` n6 + `1` ref + `10` p6 + `2` ref + `4` nvt_f16 + `2` nvt ref)
    #      + `23` DUTs (`19` 6V + `4` NVT nf=16) ----
    b2_branches: list[tuple[str, int, tuple[str, str, str, str], bool]] = []
    b2_duts: list[tuple[str | None, tuple[str, int, int, int]]] = []

    n6_idx = 0
    for gtuple in rem_n6:
        if gtuple in RF_T_GM_KELVIN_MAP:
            b2_duts.append((None, gtuple))
        else:
            tag = f"b3_n6_{n6_idx}"
            b2_branches.append((tag, 3, cbcm_code_literals(n6_idx), False))
            b2_duts.append((tag, gtuple))
            n6_idx += 1
    b2_branches.append(("b3_n6_ref", 3, ("s3_n", "vdd", "vdd", "vdd"), True))

    for p6_idx, gtuple in enumerate(rem_p6):
        tag = f"b4_p6_{p6_idx}"
        b2_branches.append((tag, 4, cbcm_code_literals(p6_idx), False))
        b2_duts.append((tag, gtuple))
    b2_branches.append(("b4_p6_refa", 4, ("s3_n", "vdd", "vdd", "vdd"), True))
    b2_branches.append(("b4_p6_refb", 4, ("s3", "s2_n", "s1_n", "vdd"), True))

    for idx_hi, gtuple in enumerate(rem_nvt_f16):
        code = 6 + idx_hi
        tag = f"b5_nvt_{code}"
        b2_branches.append((tag, 5, cbcm_code_literals(code), False))
        b2_duts.append((tag, gtuple))
    b2_branches.append(("b5_nvt_refa", 5, ("s3_n", "vdd", "vdd", "vdd"), True))
    b2_branches.append(("b5_nvt_refb", 5, ("s3", "s2_n", "s1_n", "vdd"), True))

    y_b2 = snap5(b1_top + 2_000)
    g_b2 = place_cbcm_logic_grid(
        ly,
        c,
        grid_ox,
        y_b2,
        n_cols=27,
        include_predec=False,
        bank_ids=[3, 4, 5],
        branches=b2_branches,
    )
    sp_body.extend(g_b2["inst_spice"])
    wire_grid_to_spine(g_b2, is_predec=False)

    y_b2_pack = int(g_b2["bbox"][3]) + 600
    y_b2_dut = y_b2_pack + 10_000
    b2_top = place_and_wire_duts(
        b2_duts,
        g_b2["drains"],
        x_start=48_000,
        y_pack_start=y_b2_pack,
        y_dut=y_b2_dut,
        y_sup_vss=y_b2_dut + 26_500,
        y_sup_vdd=y_b2_dut + 28_300,
    )

    ring_y_base = snap5(b2_top + 2_000)

    # ---- Optional Band 3 (`--include-ldmos` only: `12` nfet_10v0_asym + `12` pfet_10v0_asym + `4` refs) ----
    if include_ldmos:
        for bid, ld_geoms, prefix in (
            (6, RF_T_10V_NFET_GEOMS, "b6_n10"),
            (7, RF_T_10V_PFET_GEOMS, "b7_p10"),
        ):
            ld_branches: list[tuple[str, int, tuple[str, str, str, str], bool]] = []
            ld_duts: list[tuple[str | None, tuple[str, int, int, int]]] = []
            for ld_i, gtuple in enumerate(ld_geoms):
                tag = f"{prefix}_{ld_i}"
                ld_branches.append((tag, bid, cbcm_code_literals(ld_i), False))
                ld_duts.append((tag, gtuple))
            ld_branches.append((f"{prefix}_refa", bid, ("s3_n", "vdd", "vdd", "vdd"), True))
            ld_branches.append((f"{prefix}_refb", bid, ("s3", "s2_n", "vdd", "vdd"), True))

            g_ld = place_cbcm_logic_grid(
                ly,
                c,
                grid_ox,
                ring_y_base,
                n_cols=14,
                include_predec=False,
                bank_ids=[bid],
                branches=ld_branches,
            )
            sp_body.extend(g_ld["inst_spice"])
            wire_grid_to_spine(g_ld, is_predec=False)
            y_ld_pack = int(g_ld["bbox"][3]) + 600
            y_ld_dut = y_ld_pack + 10_000
            ld_top = place_and_wire_duts(
                ld_duts,
                g_ld["drains"],
                x_start=48_000,
                y_pack_start=y_ld_pack,
                y_dut=y_ld_dut,
                y_sup_vss=y_ld_dut + 38_000,
                y_sup_vdd=y_ld_dut + 40_000,
            )
            ring_y_base = snap5(ld_top + 2_800)

    # ---- Ring Band (`y = ring_y_base .. ring_y_base + 95_000`): `15` `k1_ro21` rings + `12` `K = 1` loaded DUTs ----
    en_ry = ring_y_base
    vss_r4 = ring_y_base + 1_800
    vdd_r4 = ring_y_base + 3_600
    p.route(L_M3, [(4_000, en_ry), (764_000, en_ry)], 700)
    p.route(L_M3, [(spine_xs["vss"], vss_r4), (bay_w - 6_000, vss_r4)], 800)
    tap_spine("vss", (spine_xs["vss"], vss_r4))
    p.route(L_M3, [(spine_xs["vdd"], vdd_r4), (bay_w - 6_000, vdd_r4)], 800)
    tap_spine("vdd", (spine_xs["vdd"], vdd_r4))

    ring_entries: list[tuple[str, str, tuple[str, str, int, int, int, str] | None]] = [
        ("t_ro_0", "3v3", None),
        *((f"t_ro_{1 + i}", "3v3", RF_T_RING_LOAD_SPECS[i]) for i in range(5)),
        ("t_ro_6", "6v0", None),
        *((f"t_ro_{7 + i}", "6v0", RF_T_RING_LOAD_SPECS[5 + i]) for i in range(5)),
        ("t_ro_12", "3v3", None),
        *((f"t_ro_{13 + i}", "3v3", RF_T_RING_LOAD_SPECS[10 + i]) for i in range(2)),
    ]

    vss_r4_top = ring_y_base + 80_500
    vdd_r4_top = ring_y_base + 82_300
    p.route(L_M3, [(spine_xs["vss"], vss_r4_top), (bay_w - 6_000, vss_r4_top)], 800)
    tap_spine("vss", (spine_xs["vss"], vss_r4_top))
    p.route(L_M3, [(spine_xs["vdd"], vdd_r4_top), (bay_w - 6_000, vdd_r4_top)], 800)
    tap_spine("vdd", (spine_xs["vdd"], vdd_r4_top))

    dut_gate_pts: dict[str, tuple[int, int]] = {}
    row0_gate_xs: set[int] = set()
    for s_row, subset in ((0, RF_T_RING_LOAD_SPECS[:6]), (1, RF_T_RING_LOAD_SPECS[6:])):
        x_d = 776_000 + s_row * 2_300
        y_d = ring_y_base + (9_000 if s_row == 0 else 45_000)
        sup_vss = vss_r4 if s_row == 0 else vss_r4_top
        sup_vdd = vdd_r4 if s_row == 0 else vdd_r4_top
        for ltag, m, wf, l_nm, nf, _rv in subset:
            margin_l = 4_200 if m == "nfet_06v0_nvt" else (2_800 if "06v0" in m else 2_000)
            ox = snap5(x_d + margin_l)
            if s_row == 1:
                pitch_m = 560 + l_nm
                comp_wm = nf * pitch_m + 560
                while True:
                    cand_xs = (
                        ox - 1_200,
                        ox + 100,
                        ox + (nf - 1) * pitch_m + 280,
                        max(ox + comp_wm, ox + (nf - 1) * pitch_m + 280 + 1_500),
                    )
                    if any(abs(cx - ux) < 1_200 for cx in cand_xs for ux in row0_gate_xs):
                        ox += 550
                    else:
                        break
            t = draw_mos_array(ly, c, ox, y_d, m, wf, l_nm, nf)
            if s_row == 0:
                row0_gate_xs.add(t["G"][0])
            dut_gate_pts[ltag] = t["G"]
            is_p = m.startswith("pfet")
            sup_ry = sup_vdd if is_p else sup_vss
            sup_net = "vdd" if is_p else "vss"
            tie_m4(t["S"], sup_ry)
            tie_m4(t["D"], sup_ry)
            tie_m4(t["B"], sup_ry)
            x_d = snap5(t["bbox"][2] + 3_000)
            sp_body.extend(mos_spice_cards(f"m_rl_{ltag}", sup_net, f"rtap_{ltag}", sup_net, sup_net, m, wf, l_nm, nf))

    ro_out_pins: dict[str, tuple[int, int]] = {}
    load_idx = 0
    for idx, (out_name, rvolt, lspec) in enumerate(ring_entries):
        col = idx % 5
        row = idx // 5
        rcell, rpins = (ro6_cell, ro6_pins) if rvolt == "6v0" else (ro3_cell, ro3_pins)
        cname_ro = f"k1_ro21_{rvolt}"
        rx = grid_ox + 2_000 + col * 144_000 + row * 6_500
        ry = ring_y_base + 5_500 + row * 20_000
        c.insert(db.CellInstArray(rcell.cell_index(), db.Trans(rx, ry)))

        tie_m4((rx + rpins["vss"][0], ry + rpins["vss"][1]), vss_r4)
        tie_m4((rx + rpins["vdd"][0], ry + rpins["vdd"][1]), vdd_r4)
        tie_m4((rx + rpins["en"][0], ry + rpins["en"][1]), en_ry, x_jog=rx + rpins["en"][0] - 1_600)

        out_ty = ring_y_base + 64_500 + idx * 1_020
        ox_pt = (rx + rpins["out"][0], ry + rpins["out"][1])
        tie_m4(ox_pt, out_ty)
        p.route(L_M3, [(4_000, out_ty), (ox_pt[0], out_ty)], 420)
        ro_out_pins[out_name] = (4_000, out_ty)

        lt_pt = (rx + rpins["load_tap"][0], ry + rpins["load_tap"][1])
        if lspec is None:
            p.via_stack(lt_pt[0], lt_pt[1], 42, 46, pad=600)
            p.route(L_M4, [lt_pt, (lt_pt[0], lt_pt[1] + 2_000)], 440)
            sp_body.append(f"X{out_name} osc_en ref_stub_{idx} {out_name} vdd vss {cname_ro}")
        else:
            ltag = lspec[0]
            gpt = dut_gate_pts[ltag]
            l_ty = ring_y_base + 84_200 + load_idx * 1_050
            load_idx += 1
            tie_m4(lt_pt, l_ty)
            p.route(L_M3, [(lt_pt[0], l_ty), (gpt[0], l_ty)], 440)
            tie_m4(gpt, l_ty)
            sp_body.append(f"X{out_name} osc_en rtap_{ltag} {out_name} vdd vss {cname_ro}")

    for key, ys in spine_spans.items():
        if len(ys) >= 2:
            sx = spine_xs[key]
            rw = 560 if key in ("vss", "vdd", "vdut", "vref") else 400
            p.route(L_M4, [(sx, min(ys)), (sx, max(ys))], rw)

    bay_h_final = ring_y_base + 96_800

    pins: dict[str, object] = {
        "osc_en": (4_000, en_ry),
        "phi1": (4_000, base_ys["phi1"]),
        "phi2": (4_000, base_ys["phi2"]),
        "v_cbcm_dut": (4_000, base_ys["vdut"]),
        "v_cbcm_ref": (4_000, base_ys["vref"]),
        **{f"s{i}": (4_000, base_ys[f"s{i}"]) for i in range(8)},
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
        *subckt_defs_collected,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_body,
        ".ends",
    ]
    return c, pins, spice
