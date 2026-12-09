#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`RF-L` (6 Metal5 spiral LC oscillators L1..L6) and `RF-V` (varactor LC VCO + 4 accumulation
varactor CBCM C-V cells + 80 pF segmented Option-B MIM `V_ctrl` decap + `RF-L` `dC_ref` & `gm` replicas).

Controlled spiral geometry at constant `d_in = 80 um` (`DR-0001`, fitting `320 x 410 um` West-bay tiles
with `>= 50 um` keepout around every `Metal5` coil):
  - `L1` (`rf_lc_l1_base`): 4.5 turns, w=15 um, s=4 um, d_in=80 um (baseline)
  - `L2` (`rf_lc_l2_t3p5`): 3.5 turns, w=15 um, s=4 um, d_in=80 um (1-var turns delta vs `L1`)
  - `L3` (`rf_lc_l3_t6p5`): 6.5 turns, w=10 um, s=2 um, d_in=80 um (high-turn corner within 266 um OD cap)
  - `L4` (`rf_lc_l4_w10`):  4.5 turns, w=10 um, s=4 um, d_in=80 um (1-var width delta vs `L1`)
  - `L5` (`rf_lc_l5_w20`):  3.5 turns, w=20 um, s=4 um, d_in=80 um (1-var width delta vs `L2`)
  - `L6` (`rf_lc_l6_s2`):   4.5 turns, w=15 um, s=2 um, d_in=80 um (1-var spacing delta vs `L1`)
  - `VCO` (`rf_v_lc_vco`):  base `L1` spiral + differential 40-finger (`2x20` `1x5 um`)
                            `cap_nmos_03v3_b` accumulation varactors tuned by `v_ctrl`.

Every LC oscillator tile (`320 x 400 um`) keeps a `>= 50 um` active/dummy-fill keepout around the
entire `Metal5` coil and contains:
  - Center-tapped `Metal5` Manhattan spiral with `Metal4` underpass + `3x3` `Via4` arrays (`700 nm` pitch)
    + two symmetric 1-square `tm11k` LVS markers (`tank_p <-> vdd`, `tank_n <-> vdd`).
  - Cross-coupled `nfet_03v3` negative-`gm` core (`2 x 80 um / 0.28 um`) + `osc_en` tail current FET.
  - Fixed Option-B MIM differential tank (`2 x 25x20 um = 2 x 1.0 pF`) + `cal_en`-switched
    `dC_ref` Option-B MIM step (`2 x 10x10 um = 2 x 200 fF`).
  - Local CMOS prescaler buffer + 5-stage TSPC `/32` ripple divider (`rf_div32_cell`).
"""

from __future__ import annotations

import klayout.db as db

from primitives import (
    L_M3,
    L_M4,
    L_M5,
    L_M5_RES,
    L_VIA4,
    Pen,
    build_div32_cell,
    build_mim_decap_bank_cell,
    cbcm_code_literals,
    draw_mos_array,
    draw_moscap_array,
    draw_option_b_mim,
    draw_unsalicided_resistor,
    mos_spice_cards,
    moscap_spice_cards,
    place_cbcm_logic_grid,
    snap5,
    spice_u,
)

LC_SPIRAL_SPECS: tuple[tuple[str, int, int, int, int, bool], ...] = (
    # (cell_name, turns_half, w_nm, s_nm, d_in_nm, has_varactor)
    ("rf_lc_l1_base", 9, 15_000, 4_000, 80_000, False),
    ("rf_lc_l2_t3p5", 7, 15_000, 4_000, 80_000, False),
    ("rf_lc_l3_t6p5", 13, 10_000, 2_000, 80_000, False),
    ("rf_lc_l4_w10", 9, 10_000, 4_000, 80_000, False),
    ("rf_lc_l5_w20", 7, 20_000, 4_000, 80_000, False),
    ("rf_lc_l6_s2", 9, 15_000, 2_000, 80_000, False),
    ("rf_v_lc_vco", 9, 15_000, 4_000, 80_000, True),
)


def _draw_center_tapped_spiral(
    p: Pen,
    cx: int,
    cy: int,
    turns_half: int,
    w_nm: int,
    s_nm: int,
    d_in_nm: int,
) -> dict[str, object]:
    """Draw Manhattan Metal5 spiral centered at `(cx, cy)` with Metal4 south underpass & north center-tap."""
    pitch = w_nm + s_nm
    n_quarters = turns_half * 2
    r_in = snap5(d_in_nm // 2 + w_nm // 2)

    pts: list[tuple[int, int]] = []
    # Start at inner top-left (cx - r_in, cy + r_in) and spiral RIGHT, DOWN, LEFT, UP so
    # odd `turns_half` (3.5, 4.5, 6.5 turns -> 14, 18, 26 segments) ALWAYS ends at the
    # outermost bottom-right corner (`out_y == y_min + hw`) with zero outer-ring crossing!
    x, y = cx - r_in, cy + r_in
    pts.append((x, y))
    for q in range(n_quarters):
        ring = q // 4
        side = q % 4
        r = r_in + ring * pitch
        if side == 0:
            x = cx + r
        elif side == 1:
            y = cy - r
        elif side == 2:
            x = cx - (r + pitch)
        else:
            y = cy + (r + pitch)
        pts.append((x, y))

    hw = w_nm // 2
    for a, b in zip(pts, pts[1:]):
        p.box(L_M5, min(a[0], b[0]) - hw, min(a[1], b[1]) - hw, max(a[0], b[0]) + hw, max(a[1], b[1]) + hw)

    x_min = min(px for px, _ in pts) - hw
    x_max = max(px for px, _ in pts) + hw
    y_min = min(py for _, py in pts) - hw
    y_max = max(py for _, py in pts) + hw

    # Inner end pts[0] -> 3x3 Via4 array (700 nm pitch >= 360 nm V4.2a) -> Metal4 underpass exiting south
    in_x, in_y = pts[0]
    for dx in (-700, 0, 700):
        for dy in (-700, 0, 700):
            p.box(L_VIA4, in_x + dx - 130, in_y + dy - 130, in_x + dx + 130, in_y + dy + 130)
    south_y = y_min - 8_000
    p.box(L_M4, in_x - 2_500, south_y - 1_500, in_x + 2_500, in_y + 2_500)
    p.via_stack(in_x, south_y, 42, 46, pad=1_600)

    # Outer end pts[-1] -> Metal5 lead south to south_y -> promote down to Metal3
    out_x, out_y = pts[-1]
    p.box(L_M5, out_x - hw, south_y - 1_500, out_x + hw, out_y + hw)
    p.via_stack(out_x, south_y, 42, 81, pad=1_600)

    # Midpoint center-tap -> 3x3 Via4 array -> Metal4 underpass exiting NORTH (clear of south M4 underpass!)
    mid_a, mid_b = pts[n_quarters // 2], pts[n_quarters // 2 + 1]
    ct_x, ct_y = snap5((mid_a[0] + mid_b[0]) // 2), snap5((mid_a[1] + mid_b[1]) // 2)
    for dx in (-700, 0, 700):
        for dy in (-700, 0, 700):
            p.box(L_VIA4, ct_x + dx - 130, ct_y + dy - 130, ct_x + dx + 130, ct_y + dy + 130)
    ct_north_y = y_max + 5_000
    p.box(L_M4, ct_x - 2_000, ct_y - 2_000, ct_x + 2_000, ct_north_y + 1_500)
    p.via_stack(ct_x, ct_north_y, 42, 46, pad=1_600)

    # Two exact 1-square (`w_nm x w_nm`) `L_M5_RES` (`tm11k`) markers:
    # Half B (inner first horizontal segment pts[0]->pts[1]):
    m1_x = snap5((pts[0][0] + pts[1][0]) // 2)
    p.box(L_M5_RES, m1_x - hw, pts[0][1] - hw, m1_x + hw, pts[0][1] + hw)
    # Half A (outer last vertical segment pts[-2]->pts[-1]):
    m2_y = snap5((pts[-2][1] + pts[-1][1]) // 2)
    p.box(L_M5_RES, pts[-1][0] - hw, m2_y - hw, pts[-1][0] + hw, m2_y + hw)

    return {
        "tank_p": (out_x, south_y),
        "tank_n": (in_x, south_y),
        "ct": (ct_x, ct_north_y),
        "coil_bbox": (x_min, y_min, x_max, y_max),
    }


def build_lc_osc_tile(
    ly: db.Layout,
    cname: str,
    turns_half: int,
    w_nm: int,
    s_nm: int,
    d_in_nm: int,
    has_varactor: bool = False,
) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build a complete `320 x 410 um` spiral LC oscillator / VCO tile with `>= 50 um` coil keepout."""
    div_cell, div_pins, div_spice = build_div32_cell(ly)
    c = ly.create_cell(cname)
    p = Pen(ly, c)

    tile_w = 320_000
    tile_h = 410_000

    # Spiral center at (160_000, 268_000): max radius <= 133_000 -> coil y in [135_000 .. 401_000]
    # Active strip sits in y = [4_000 .. 76_000] -> >= 59_000 nm (> 50 um!) clear keepout below coil!
    sp = _draw_center_tapped_spiral(p, 160_000, 268_000, turns_half, w_nm, s_nm, d_in_nm)
    tp_x, tp_y = sp["tank_p"]
    tn_x, tn_y = sp["tank_n"]
    ct_x, ct_y = sp["ct"]

    # Active bay rails on Metal3:
    # VSS rail at y = 4_000; VDD rail at y = 76_000; Tail node at y = 10_000;
    # cal_en at y = 30_000; tank_n at y = 70_000; tank_p at y = 73_000
    vss_y = 4_000
    vdd_y = 76_000
    p.route(L_M3, [(4_000, vss_y), (tile_w - 4_000, vss_y)], 1_600)
    p.route(L_M3, [(4_000, vdd_y), (tile_w - 4_000, vdd_y)], 1_600)

    # Bring spiral center-tap `ct` down along East perimeter x = tile_w - 6_000 on Metal4 to VDD rail!
    east_vdd_x = tile_w - 6_000
    p.via_stack(ct_x, ct_y, 42, 46, pad=1_400)
    p.route(L_M4, [(ct_x, ct_y), (east_vdd_x, ct_y), (east_vdd_x, vdd_y)], 2_000)
    p.via_stack(east_vdd_x, vdd_y, 42, 46, pad=1_400)

    # Bring spiral tank_p and tank_n south on Metal4 down to active tank tracks (y=82_000 and y=79_000, above vdd_y=76_000!)
    tp_tr_y = 82_000
    tn_tr_y = 79_000
    p.via_stack(tp_x, tp_y, 42, 46, pad=1_400)
    p.route(L_M4, [(tp_x, tp_y), (tp_x, tp_tr_y)], 2_000)
    p.via_stack(tp_x, tp_tr_y, 42, 46, pad=1_200)

    p.via_stack(tn_x, tn_y, 42, 46, pad=1_400)
    p.route(L_M4, [(tn_x, tn_y), (tn_x, tn_tr_y)], 2_000)
    p.via_stack(tn_x, tn_tr_y, 42, 46, pad=1_200)

    p.route(L_M3, [(16_000, tp_tr_y), (302_000, tp_tr_y)], 1_000)
    p.route(L_M3, [(16_000, tn_tr_y), (302_000, tn_tr_y)], 1_000)

    def drop_m4_to_track(pt: tuple[int, int], track_y: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 500)
        p.via_stack(tx, py, 42, 46, pad=700)
        p.route(L_M4, [(tx, py), (tx, track_y)], 500)
        p.via_stack(tx, track_y, 42, 46, pad=700)

    # 1. Cross-coupled core NMOS pair + tail switch at y = 46_000 (16 um X spacing so S,G,D,B M4 drops never collide!):
    mtail = draw_mos_array(ly, c, 16_000, 46_000, "nfet_03v3", 10_000, 500, 8)
    mna = draw_mos_array(ly, c, 32_000, 46_000, "nfet_03v3", 10_000, 280, 8)
    mnb = draw_mos_array(ly, c, 46_000, 46_000, "nfet_03v3", 10_000, 280, 8)

    tail_y = 41_000
    p.route(L_M3, [(mtail["D"][0], tail_y), (mnb["S"][0] + 1_000, tail_y)], 800)
    drop_m4_to_track(mtail["D"], tail_y)
    drop_m4_to_track(mna["S"], tail_y)
    drop_m4_to_track(mnb["S"], tail_y)

    drop_m4_to_track(mtail["S"], vss_y)
    drop_m4_to_track(mtail["B"], vss_y)
    drop_m4_to_track(mna["B"], vss_y)
    drop_m4_to_track(mnb["B"], vss_y)

    # Cross-couple mna (D->tank_p, G->tank_n) and mnb (D->tank_n, G->tank_p)
    drop_m4_to_track(mna["D"], tp_tr_y)
    drop_m4_to_track(mna["G"], tn_tr_y)
    drop_m4_to_track(mnb["D"], tn_tr_y)
    drop_m4_to_track(mnb["G"], tp_tr_y)

    # osc_en input pin at West (4_000, mtail["G"][1])
    osc_en_pin = (4_000, mtail["G"][1])
    p.route(L_M3, [osc_en_pin, mtail["G"]], 500)

    # 2. Fixed Option-B MIM tank (`2 x 25x20 um = 2 x 1.0 pF`) at x=60_000 and x=92_000, y=43_000
    c0p = draw_option_b_mim(p, 58_000, 43_000, 25_000, 20_000)
    c0n = draw_option_b_mim(p, 88_000, 43_000, 25_000, 20_000)
    drop_m4_to_track(c0p["top_m3"], tp_tr_y)
    drop_m4_to_track(c0p["bot_m3"], vdd_y)

    drop_m4_to_track(c0n["top_m3"], tn_tr_y)
    drop_m4_to_track(c0n["bot_m3"], vdd_y)

    # 3. Switched `dC_ref` MIM step (`2 x 10x10 um = 200 fF` + `cal_en` NMOS switches) at x=126_000..168_000
    cdp = draw_option_b_mim(p, 126_000, 52_000, 10_000, 10_000)
    cdn = draw_option_b_mim(p, 148_000, 52_000, 10_000, 10_000)
    mswp = draw_mos_array(ly, c, 126_000, 32_000, "nfet_03v3", 10_000, 280, 4)
    mswn = draw_mos_array(ly, c, 148_000, 32_000, "nfet_03v3", 10_000, 280, 4)

    drop_m4_to_track(cdp["top_m3"], tp_tr_y)
    p.via_stack(cdp["bot_m3"][0], cdp["bot_m3"][1], 42, 46, pad=700)
    p.route(L_M3, [mswp["D"], (cdp["bot_m3"][0], mswp["D"][1])], 500)
    p.via_stack(cdp["bot_m3"][0], mswp["D"][1], 42, 46, pad=700)
    p.route(L_M4, [(cdp["bot_m3"][0], cdp["bot_m3"][1]), (cdp["bot_m3"][0], mswp["D"][1])], 500)

    drop_m4_to_track(cdn["top_m3"], tn_tr_y)
    p.via_stack(cdn["bot_m3"][0], cdn["bot_m3"][1], 42, 46, pad=700)
    p.route(L_M3, [mswn["D"], (cdn["bot_m3"][0], mswn["D"][1])], 500)
    p.via_stack(cdn["bot_m3"][0], mswn["D"][1], 42, 46, pad=700)
    p.route(L_M4, [(cdn["bot_m3"][0], cdn["bot_m3"][1]), (cdn["bot_m3"][0], mswn["D"][1])], 500)

    drop_m4_to_track(mswp["S"], vss_y)
    drop_m4_to_track(mswp["B"], vss_y)
    drop_m4_to_track(mswn["S"], vss_y)
    drop_m4_to_track(mswn["B"], vss_y)

    cal_y = 26_000
    cal_pin = (4_000, cal_y)
    p.route(L_M3, [cal_pin, (mswn["G"][0] + 1_000, cal_y)], 500)
    drop_m4_to_track(mswp["G"], cal_y)
    drop_m4_to_track(mswn["G"], cal_y)

    # 4. Optional Differential 40-finger (`2 x 20` `1x5 um`) `cap_nmos_03v3_b` Varactor Pair (`VCO` only!)
    var_spice: list[str] = []
    vctrl_pin = None
    if has_varactor:
        vp = draw_moscap_array(ly, c, 168_000, 48_000, "cap_nmos_03v3_b", 5_000, 1_000, 20)
        vn = draw_moscap_array(ly, c, 210_000, 48_000, "cap_nmos_03v3_b", 5_000, 1_000, 20)
        drop_m4_to_track(vp["A"], tp_tr_y)
        drop_m4_to_track(vn["A"], tn_tr_y)
        drop_m4_to_track(vp["VSS"], vss_y)
        drop_m4_to_track(vn["VSS"], vss_y)
        vctrl_y = 41_500
        vctrl_pin = (tile_w - 4_000, vctrl_y)
        p.route(L_M3, [(vp["B"][0], vctrl_y), vctrl_pin], 600)
        drop_m4_to_track(vp["B"], vctrl_y)
        drop_m4_to_track(vn["B"], vctrl_y)
        var_spice.extend(moscap_spice_cards("var_p", "tank_p", "v_ctrl", "cap_nmos_03v3_b", 5_000, 1_000, 20))
        var_spice.extend(moscap_spice_cards("var_n", "tank_n", "v_ctrl", "cap_nmos_03v3_b", 5_000, 1_000, 20))

    # 5. AC-Coupled Self-Biased CMOS Prescaler (`tank_p -> C_ac -> buf_in -> Xmbuf -> osc_buf`,
    #    with `ppolyf_u_1k` feedback `R_fb` + symmetric dummy `C_ac_n` on `tank_n`) + `/32` Divider (`rf_div32_cell`)
    cac_n = draw_option_b_mim(p, 246_500, 56_000, 12_000, 10_000)
    cac_p = draw_option_b_mim(p, 263_500, 56_000, 12_000, 10_000)
    rfb = draw_unsalicided_resistor(ly, c, 250_000, 8_500, "ppolyf_u_1k", 2_000, 44_000)
    mbuf_n = draw_mos_array(ly, c, 281_500, 32_500, "nfet_03v3", 4_000, 280, 2)
    mbuf_p = draw_mos_array(ly, c, 294_500, 50_000, "pfet_03v3", 8_000, 280, 2)

    drop_m4_to_track(cac_n["top_m3"], tn_tr_y)
    drop_m4_to_track(cac_n["bot_m3"], vdd_y, x_jog=244_000)
    drop_m4_to_track(cac_p["top_m3"], tp_tr_y)

    drop_m4_to_track(mbuf_n["S"], vss_y)
    drop_m4_to_track(mbuf_n["B"], vss_y)
    drop_m4_to_track(mbuf_p["S"], vdd_y)
    drop_m4_to_track(mbuf_p["B"], vdd_y)

    buf_in_y = 22_500
    p.route(L_M3, [(rfb["A"][0], buf_in_y), (mbuf_p["G"][0], buf_in_y)], 500)
    drop_m4_to_track(rfb["A"], buf_in_y)
    drop_m4_to_track(cac_p["bot_m3"], buf_in_y)
    drop_m4_to_track(mbuf_n["G"], buf_in_y)
    drop_m4_to_track(mbuf_p["G"], buf_in_y)

    div_ox, div_oy = 8_000, 5_000
    c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(div_ox, div_oy)))
    drop_m4_to_track((div_ox + div_pins["vss"][0], div_oy + div_pins["vss"][1]), vss_y)
    drop_m4_to_track((div_ox + div_pins["vdd"][0], div_oy + div_pins["vdd"][1]), vdd_y, div_ox + div_pins["vdd"][0] + 2_200)

    # Route `osc_buf` on Metal3 at y=28_500 (above rf_div32_cell!) so it never crosses rf_div32_cell's internal M3!
    buf_y = 28_500
    div_clk_x = div_ox + div_pins["clk_in"][0]
    div_clk_y = div_oy + div_pins["clk_in"][1]
    rfb_b_jog = 305_000
    p.route(L_M3, [(div_clk_x, buf_y), (rfb_b_jog, buf_y)], 500)
    drop_m4_to_track((div_clk_x, div_clk_y), buf_y)
    drop_m4_to_track(mbuf_n["D"], buf_y)
    drop_m4_to_track(mbuf_p["D"], buf_y)
    drop_m4_to_track(rfb["B"], buf_y, x_jog=rfb_b_jog)

    div_out_pt = (div_ox + div_pins["div_out"][0], div_oy + div_pins["div_out"][1])
    out_pin = (tile_w - 4_000, div_out_pt[1])
    p.route(L_M3, [div_out_pt, out_pin], 600)

    w_sp = spice_u(w_nm)
    port_list = ["osc_en", "cal_en", "div_out"] + (["v_ctrl"] if has_varactor else []) + ["vdd", "vss"]
    spice = [
        f".subckt {cname} {' '.join(port_list)}",
        f"Rl_a tank_p vdd tm11k l={w_sp} w={w_sp}",
        f"Rl_b tank_n vdd tm11k l={w_sp} w={w_sp}",
        *mos_spice_cards("mtail", "tail", "osc_en", "vss", "vss", "nfet_03v3", 10_000, 500, 8),
        *mos_spice_cards("mna", "tank_p", "tank_n", "tail", "vss", "nfet_03v3", 10_000, 280, 8),
        *mos_spice_cards("mnb", "tank_n", "tank_p", "tail", "vss", "nfet_03v3", 10_000, 280, 8),
        "Xc0_p tank_p vdd cap_mim_2f0_m4m5_noshield c_width=25u c_length=20u",
        "Xc0_n tank_n vdd cap_mim_2f0_m4m5_noshield c_width=25u c_length=20u",
        "Xcd_p tank_p sw_p cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        "Xcd_n tank_n sw_n cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        *mos_spice_cards("mswp", "sw_p", "cal_en", "vss", "vss", "nfet_03v3", 10_000, 280, 4),
        *mos_spice_cards("mswn", "sw_n", "cal_en", "vss", "vss", "nfet_03v3", 10_000, 280, 4),
        *var_spice,
        "Xcac_p tank_p buf_in cap_mim_2f0_m4m5_noshield c_width=12u c_length=10u",
        "Xcac_n tank_n vdd cap_mim_2f0_m4m5_noshield c_width=12u c_length=10u",
        "Rfb buf_in osc_buf vss ppolyf_u_1k l=44u w=2u",
        *mos_spice_cards("mbuf_n", "osc_buf", "buf_in", "vss", "vss", "nfet_03v3", 4_000, 280, 2),
        *mos_spice_cards("mbuf_p", "osc_buf", "buf_in", "vdd", "vdd", "pfet_03v3", 8_000, 280, 2),
        "Xdiv32 osc_buf div_out vdd vss rf_div32_cell",
        ".ends",
    ]
    pins: dict[str, object] = {
        "osc_en": osc_en_pin,
        "cal_en": cal_pin,
        "div_out": out_pin,
        "vdd": (4_000, vdd_y),
        "vss": (4_000, vss_y),
        "size_nm": (tile_w, tile_h),
        "keepout_local_nm": (0, 85_000, tile_w, tile_h),
    }
    if vctrl_pin is not None:
        pins["v_ctrl"] = vctrl_pin
    return c, pins, spice


def build_rf_v_and_lc_cal_bank(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build the 8th `320 x 410 um` upper-bay tile (`rf_lc_v_cal_bank`) housing:
      1. `80.0 pF` (`8x8 = 64 x 25x25 um`) segmented Option-B MIM `V_ctrl` decoupling bank (`MIMTM.8b`/`11`).
      2. `RF-V` 4 individually selectable accumulation-mode varactor CBCM C-V cells (`dut_sel = 0x04..0x07`:
         `cap_nmos_03v3_b` 10f & 40f, `cap_nmos_06v0_b` 40f, `cap_pmos_03v3_b` 40f in isolated `DNWELL+LVPWELL`)
         paired 1:1 against a co-located `no-DUT` reference branch (`v_ref`).
      3. `RF-L` individually selectable `dC_ref` (`dut_sel = 0x0E`: `10x10 um` Option-B MIM) paired 1:1
         against a co-located `no-DUT` reference branch (`dcr_ref`), plus DC `gm` replica (`80u/0.28u`).
    """
    cname = "rf_lc_v_cal_bank"
    decap_cell, decap_pins, decap_sp = build_mim_decap_bank_cell(ly, "rf_v_decap_80pf", 8, 8, 25_000)

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    tile_w, tile_h = 320_000, 410_000

    # Place per-DUT selectable CBCM logic grid (`n_cols=3`, `4` rows -> `x = 6k..280.1k, y = 4k..120.9k`)
    branches = [
        ("vn10", 0, cbcm_code_literals(4), False),
        ("vn40", 0, cbcm_code_literals(5), False),
        ("vn6", 0, cbcm_code_literals(6), False),
        ("vp3", 0, cbcm_code_literals(7), False),
        ("vref", 0, ("s3_n", "s2", "vdd", "vdd"), True),
        ("dcr", 0, cbcm_code_literals(14), False),
        ("dcr_ref", 0, cbcm_code_literals(14), True),
    ]
    grid = place_cbcm_logic_grid(
        ly,
        c,
        6_000,
        4_000,
        n_cols=3,
        include_predec=True,
        bank_ids=[0],
        branches=branches,
        emit_branch_drains_north=True,
    )
    wp = grid["west_pins"]
    dr = grid["drains"]
    vss_y = wp["vss"][1]
    vdd_y = wp["vdd"][1]

    # Extend VSS and VDD M3 rails across to East M4 spines (`evss_x = 311_000, evdd_x = 314_000`)
    evss_x, evdd_x = 311_000, 314_000
    p.route(L_M3, [(6_000, vss_y), (evss_x, vss_y)], 640)
    p.route(L_M3, [(6_000, vdd_y), (evdd_x, vdd_y)], 640)
    p.via_stack(evss_x, vss_y, 42, 46, pad=800)
    p.route(L_M4, [(evss_x, vss_y), (evss_x, 360_000)], 800)
    p.via_stack(evdd_x, vdd_y, 42, 46, pad=800)
    p.route(L_M4, [(evdd_x, vdd_y), (evdd_x, 290_000)], 800)

    vctrl_y = 156_500
    vss_mid_y = 154_000
    p.route(L_M3, [(6_000, vctrl_y), (tile_w - 6_000, vctrl_y)], 1_100)
    p.route(L_M3, [(14_000, vss_mid_y), (evss_x, vss_mid_y)], 1_000)
    p.via_stack(evss_x, vss_mid_y, 42, 46, pad=800)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 480)
        p.via_stack(tx, py, 42, 46, pad=660)
        p.route(L_M4, [(tx, py), (tx, ty)], 480)
        p.via_stack(tx, ty, 42, 46, pad=660)

    # 1. `80.0 pF` segmented MIM decap in upper portion `(14_000, 162_000)` (`162 + 244 = 406 < 410`)
    dec_ox, dec_oy = 14_000, 162_000
    c.insert(db.CellInstArray(decap_cell.cell_index(), db.Trans(dec_ox, dec_oy)))
    dec_bx, dec_by = dec_ox + decap_pins["bias_node"][0], dec_oy + decap_pins["bias_node"][1]
    p.route(L_M3, [(dec_bx, dec_by), (dec_bx, vctrl_y)], 1_000)
    tie_m4((dec_ox + decap_pins["vss"][0], dec_oy + decap_pins["vss"][1]), vss_mid_y)

    # 2. 4 `RF-V` varactors + 1 `RF-L` `dC_ref` MIM replica at `y = 132_000`
    v1 = draw_moscap_array(ly, c, 24_000, 132_000, "cap_nmos_03v3_b", 5_000, 1_000, 10)
    v2 = draw_moscap_array(ly, c, 64_000, 132_000, "cap_nmos_03v3_b", 5_000, 1_000, 40)
    v3 = draw_moscap_array(ly, c, 146_000, 132_000, "cap_nmos_06v0_b", 5_000, 1_000, 40)
    dcr_mim = draw_option_b_mim(p, 232_000, 132_000, 10_000, 10_000)

    v4a = draw_moscap_array(ly, c, 268_000, 184_000, "cap_pmos_03v3", 5_000, 1_000, 20)
    v4b = draw_moscap_array(ly, c, 274_000, 254_000, "cap_pmos_03v3", 5_000, 1_000, 20)

    # 5 horizontal M3 drain tracks at `y = 123_000 .. 128_200` (`1_300 nm` pitch)
    for idx_d, (dtag, mc) in enumerate((("vn10", v1), ("vn40", v2), ("vn6", v3))):
        ty = 123_000 + idx_d * 1_300
        d_pt = dr[dtag]
        tie_m4(d_pt, ty)
        p.route(L_M3, [(min(d_pt[0], mc["A"][0]), ty), (max(d_pt[0], mc["A"][0]), ty)], 460)
        tie_m4(mc["A"], ty)
        tie_m4(mc["B"], vctrl_y)
        tie_m4(mc["VSS"], vss_mid_y)

    # `dcr` track at `y = 126_900` -> `dcr_mim` (`x_jog = 228_000` clear of MIM M4 bottom plate)
    dcr_ty = 126_900
    tie_m4(dr["dcr"], dcr_ty)
    p.route(L_M3, [(min(dr["dcr"][0], 228_000), dcr_ty), (max(dr["dcr"][0], 228_000), dcr_ty)], 460)
    tie_m4(dcr_mim["top_m3"], dcr_ty, x_jog=228_000)
    tie_m4(dcr_mim["bot_m3"], vss_mid_y)

    # `vp3` track at `y = 128_200` -> East riser `vp3_col_x = 259_500` feeding `v4a` & `v4b`
    vp3_ty = 128_200
    vp3_col_x = 259_500
    vctrl_col_x = 256_500
    tie_m4(dr["vp3"], vp3_ty)
    p.route(L_M3, [(min(dr["vp3"][0], vp3_col_x), vp3_ty), (max(dr["vp3"][0], vp3_col_x), vp3_ty)], 460)
    p.via_stack(vp3_col_x, vp3_ty, 42, 46, pad=660)
    p.route(L_M4, [(vp3_col_x, vp3_ty), (vp3_col_x, v4b["A"][1])], 500)

    p.via_stack(vctrl_col_x, vctrl_y, 42, 46, pad=760)
    p.route(L_M4, [(vctrl_col_x, vctrl_y), (vctrl_col_x, v4b["B"][1])], 600)

    for mc in (v4a, v4b):
        p.route(L_M3, [(vp3_col_x, mc["A"][1]), mc["A"]], 500)
        p.via_stack(vp3_col_x, mc["A"][1], 42, 46, pad=660)
        p.route(L_M3, [(vctrl_col_x, mc["B"][1]), mc["B"]], 500)
        p.via_stack(vctrl_col_x, mc["B"][1], 42, 46, pad=660)
        p.route(L_M3, [mc["VDD"], (evdd_x, mc["VDD"][1])], 500)
        p.via_stack(evdd_x, mc["VDD"][1], 42, 46, pad=660)
        p.route(L_M3, [mc["VSS"], (evss_x, mc["VSS"][1])], 500)
        p.via_stack(evss_x, mc["VSS"][1], 42, 46, pad=660)

    # 3. `RF-L` DC `gm` cross-coupled transistor replica (`W=10u, L=0.28u, nf=8`) at `(272_000, 344_000)`
    mgm = draw_mos_array(ly, c, 272_000, 344_000, "nfet_03v3", 10_000, 280, 8)
    p.route(L_M3, [mgm["S"], (evss_x, mgm["S"][1])], 500)
    p.via_stack(evss_x, mgm["S"][1], 42, 46, pad=660)
    p.route(L_M3, [mgm["B"], (evss_x, mgm["B"][1])], 500)
    p.via_stack(evss_x, mgm["B"][1], 42, 46, pad=660)
    gm_d_pin = (tile_w - 6_000, mgm["D"][1])
    gm_g_pin = (tile_w - 6_000, mgm["G"][1])
    p.route(L_M3, [mgm["D"], gm_d_pin], 600)
    p.route(L_M3, [mgm["G"], gm_g_pin], 600)

    cbcm_spice: list[str] = [
        *grid["inst_spice"],
        *moscap_spice_cards("cv_n3_10", "nd_vn10", "v_ctrl", "cap_nmos_03v3_b", 5_000, 1_000, 10),
        *moscap_spice_cards("cv_n3_40", "nd_vn40", "v_ctrl", "cap_nmos_03v3_b", 5_000, 1_000, 40),
        *moscap_spice_cards("cv_n6_40", "nd_vn6", "v_ctrl", "cap_nmos_06v0_b", 5_000, 1_000, 40),
        *moscap_spice_cards("cv_p3_40a", "nd_vp3", "v_ctrl", "cap_pmos_03v3", 5_000, 1_000, 20),
        *moscap_spice_cards("cv_p3_40b", "nd_vp3", "v_ctrl", "cap_pmos_03v3", 5_000, 1_000, 20),
        "Xcd_rep nd_dcr vss cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        *mos_spice_cards("mgm_rep", "gm_rep_d", "gm_rep_g", "vss", "vss", "nfet_03v3", 10_000, 280, 8),
    ]

    pins: dict[str, object] = {
        "phi1": wp["phi1"],
        "phi2": wp["phi2"],
        "v_ctrl": (6_000, vctrl_y),
        "v_cbcm_dut": wp["vdut"],
        "v_cbcm_ref": wp["vref"],
        **{f"s{i}": wp[f"s{i}"] for i in range(8)},
        "gm_rep_d": gm_d_pin,
        "gm_rep_g": gm_g_pin,
        "vdd": wp["vdd"],
        "vss": wp["vss"],
        "size_nm": (tile_w, tile_h),
    }
    port_order = " ".join(k for k in pins if k != "size_nm")
    spice = [
        *decap_sp,
        "",
        *grid["subckt_defs"],
        "",
        f".subckt {cname} {port_order}",
        "Xdec80 v_ctrl vss rf_v_decap_80pf",
        *cbcm_spice,
        ".ends",
    ]
    return c, pins, spice
