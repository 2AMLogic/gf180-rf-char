#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Slot B (`--variant slot_b`, `1,500.0 x 2,800.0 um = 4.2000 mm^2`) Extended RF & OpenRCX expansion builders.

Implements all 4 Slot B RF & OpenRCX characterization expansions while preserving the 83-pin `rf_char_block`
socket and 100% `CS_N_RF` SPI frame compatibility:
  1. Expanded `RF-L` Spiral Inductor Matrix (`+4` new `Metal5` LC oscillators -> `10` `RF-L` + `1` `RF-V`
     = `11` `Metal5` LC oscillators total, each with `>= 75 um` unbroken FEOL/BEOL eddy-current keepout):
       - `rf_lc_l7_din140`: `3.5t, w=10 um, s=3 um, d_in=140 um` (140 um inner-diameter LNA / choke spiral)
       - `rf_lc_l8_sym_din180`: `3.0t` mirror-symmetric center-tapped differential spiral,
         `w=10 um, s=3 um, d_in=180 um` (180 um symmetric center-tapped differential tank)
       - `rf_lc_l9_pgs_ref`: `4.5t, w=15 um, s=4 um, d_in=120 um` unshielded baseline spiral
       - `rf_lc_l10_pgs`: `4.5t, w=15 um, s=4 um, d_in=120 um` matched spiral over slotted orthogonal
         `Poly2` + `Metal1` Patterned Ground Shield (`PGS`) tied to an open-C `p+` `VSS` halo
  2. Single-Sided vs. Double-Sided Gate-Contact RF MOSFET Split (`rf_rg_tl_rcx_bay`, §1 row 1):
       - `16` `1:1` per-DUT selectable CBCM branches (`dut_sel = 0x60..0x6F`) across `nfet_03v3`,
         `pfet_03v3`, `nfet_06v0`, `pfet_06v0` (`W_f = 5 um x 8`, `W_f = 10 um x 16`, 1-sided vs 2-sided gate)
       - `8` dedicated `K = 1` gate-loaded 21-stage delay rings (`W_f = 10 um, nf = 16`, 1-sided vs 2-sided)
         + `2` co-located `DUT-omitted` reference rings (`3.3 V` and `6.0 V`) on `0xCD..0xD6` / `0xED..0xF6`
  3. Stacked `Metal4 + Via4-Array + Metal5` Low-Loss Shielded LO/Clock Transmission Lines (§1 row 5 stretch):
       - `1.0 mm` (`10 x 100 um`) and `3.0 mm` (`30 x 100 um`) parallel-strapped `Metal4 + Via4 + Metal5`
         meanders over `MSLOT2.1`-clean slotted `Metal2` ground plane + coplanar `M4+M5` `VSS` shields,
         loaded onto `K = 1` 21-stage delay rings + `1` `line-omitted` reference ring (`0xD7..0xD9` / `0xF7..0xF9`)
  4. OpenRCX R+C Correlation Benchmarks & Pad/ESD Diode `C(V)` Replica Coupons:
       - `12` interdigitated coupled-wire combs on `Metal2..Metal5` at `1x`, `2x`, `4x` min spacing (`0x70..0x7B`)
       - `3` parallel-plate ILD overlap capacitors (`M2/M3`, `M3/M4`, `M4/M5`, `28 x 28 um`, `0x7C..0x7E`)
       - `3` internal `60 x 60 um` bondpad & ESD clamp `C(V)` coupons (`0x7F` `pad_bare_60x60` with `0` `37/0`
         passivation cuts, `0x18` `pad_esd_60x60` with `diode_nd2ps_06v0` + `diode_pd2nw_06v0`, and
         `0x19` `esd_only_witness`)
"""

from __future__ import annotations

import klayout.db as db

from primitives import (
    BEOL_RULES,
    L_COMP,
    L_CONTACT,
    L_DIODE_MK,
    L_DUALGATE,
    L_M1,
    L_M2,
    L_M3,
    L_M4,
    L_M4_RES,
    L_M5,
    L_M5_RES,
    L_NPLUS,
    L_NWELL,
    L_POLY2,
    L_PPLUS,
    L_VIA3,
    L_VIA4,
    Pen,
    build_div2_stage_cell,
    build_div32_cell,
    build_mux2_cell,
    cbcm_code_literals,
    draw_ant_diode_m3,
    draw_mos_array,
    draw_option_b_mim,
    draw_unsalicided_resistor,
    mos_spice_cards,
    place_cbcm_logic_grid,
    snap5,
    spice_u,
)
from rf_lc import _draw_center_tapped_spiral
from rf_t_passives import _pack_m3_intervals
from rf_tl_sub import build_k1_ro21_cell

# 4 Slot B `RF-L` spiral specs:
#   (cname, kind, turns_param, w_nm, s_nm, d_in_nm, tile_w_nm, tile_h_nm, cx_nm)
#   kind in {"asym", "sym_ct", "pgs_ref", "pgs"}
SLOT_B_LC_SPECS: tuple[tuple[str, str, int, int, int, int, int, int, int], ...] = (
    ("rf_lc_l9_pgs_ref", "pgs_ref", 9, 15_000, 4_000, 120_000, 340_000, 433_000, 170_000),
    ("rf_lc_l10_pgs", "pgs", 9, 15_000, 4_000, 120_000, 340_000, 433_000, 170_000),
    ("rf_lc_l7_din140", "asym", 7, 10_000, 3_000, 140_000, 310_000, 433_000, 155_000),
    ("rf_lc_l8_sym_din180", "sym_ct", 3, 10_000, 3_000, 180_000, 300_000, 433_000, 155_000),
)

# 16 `1:1` CBCM `R_g` gate-contact split DUTs (`Bank 6`, `0x60..0x6F`):
#   (code, tag, model, wf_nm, l_nm, nf, double_sided_gate)
SLOT_B_RG_CBCM_SPECS: tuple[tuple[int, str, str, int, int, int, bool], ...] = (
    (0, "n3_w5_f8_1s", "nfet_03v3", 5_000, 280, 8, False),
    (1, "n3_w5_f8_2s", "nfet_03v3", 5_000, 280, 8, True),
    (2, "n3_w10_f16_1s", "nfet_03v3", 10_000, 280, 16, False),
    (3, "n3_w10_f16_2s", "nfet_03v3", 10_000, 280, 16, True),
    (4, "p3_w5_f8_1s", "pfet_03v3", 5_000, 280, 8, False),
    (5, "p3_w5_f8_2s", "pfet_03v3", 5_000, 280, 8, True),
    (6, "p3_w10_f16_1s", "pfet_03v3", 10_000, 280, 16, False),
    (7, "p3_w10_f16_2s", "pfet_03v3", 10_000, 280, 16, True),
    (8, "n6_w5_f8_1s", "nfet_06v0", 5_000, 700, 8, False),
    (9, "n6_w5_f8_2s", "nfet_06v0", 5_000, 700, 8, True),
    (10, "n6_w10_f16_1s", "nfet_06v0", 10_000, 700, 16, False),
    (11, "n6_w10_f16_2s", "nfet_06v0", 10_000, 700, 16, True),
    (12, "p6_w5_f8_1s", "pfet_06v0", 5_000, 550, 8, False),
    (13, "p6_w5_f8_2s", "pfet_06v0", 5_000, 550, 8, True),
    (14, "p6_w10_f16_1s", "pfet_06v0", 10_000, 550, 16, False),
    (15, "p6_w10_f16_2s", "pfet_06v0", 10_000, 550, 16, True),
)

# 8 `K = 1` ring-loaded `R_g` gate-contact split DUTs (`W_f = 10 um, nf = 16`, 1-sided vs 2-sided):
SLOT_B_RG_RING_SPECS: tuple[tuple[str, str, int, int, int, bool, str], ...] = (
    ("rg_ro_n3_1s", "nfet_03v3", 10_000, 280, 16, False, "3v3"),
    ("rg_ro_n3_2s", "nfet_03v3", 10_000, 280, 16, True, "3v3"),
    ("rg_ro_p3_1s", "pfet_03v3", 10_000, 280, 16, False, "3v3"),
    ("rg_ro_p3_2s", "pfet_03v3", 10_000, 280, 16, True, "3v3"),
    ("rg_ro_n6_1s", "nfet_06v0", 10_000, 700, 16, False, "6v0"),
    ("rg_ro_n6_2s", "nfet_06v0", 10_000, 700, 16, True, "6v0"),
    ("rg_ro_p6_1s", "pfet_06v0", 10_000, 550, 16, False, "6v0"),
    ("rg_ro_p6_2s", "pfet_06v0", 10_000, 550, 16, True, "6v0"),
)

# 15 OpenRCX R+C correlation CBCM benchmarks (`Bank 7`, `0x70..0x7E`):
SLOT_B_RCX_COMB_SPECS: tuple[tuple[int, str, str, int], ...] = (
    (0, "rcx_m2_s1x", "m2", 1),
    (1, "rcx_m2_s2x", "m2", 2),
    (2, "rcx_m2_s4x", "m2", 4),
    (3, "rcx_m3_s1x", "m3", 1),
    (4, "rcx_m3_s2x", "m3", 2),
    (5, "rcx_m3_s4x", "m3", 4),
    (6, "rcx_m4_s1x", "m4", 1),
    (7, "rcx_m4_s2x", "m4", 2),
    (8, "rcx_m4_s4x", "m4", 4),
    (9, "rcx_m5_s1x", "m5", 1),
    (10, "rcx_m5_s2x", "m5", 2),
    (11, "rcx_m5_s4x", "m5", 4),
)

SLOT_B_RCX_PLATE_SPECS: tuple[tuple[int, str, int, int], ...] = (
    (12, "rcx_plate_m2m3", 36, 42),
    (13, "rcx_plate_m3m4", 42, 46),
    (14, "rcx_plate_m4m5", 46, 81),
)


# ---------------------------------------------------------------------------
# 1. Mirror-Symmetric Center-Tapped Differential Spiral & Patterned Ground Shield
# ---------------------------------------------------------------------------


def _via4_array_3x3(p: Pen, cx: int, cy: int, pitch: int = 700) -> None:
    for dx in (-pitch, 0, pitch):
        for dy in (-pitch, 0, pitch):
            p.box(L_VIA4, cx + dx - 130, cy + dy - 130, cx + dx + 130, cy + dy + 130)


def _draw_symmetric_ct_spiral(
    p: Pen,
    cx: int,
    cy: int,
    n_rings: int,
    w_nm: int,
    s_nm: int,
    d_in_nm: int,
) -> dict[str, object]:
    """Draw a 100% left-right mirror-symmetric (`x -> 2*cx - x`) center-tapped differential
    `Metal5` spiral (`n_rings = 3`) with balanced `Metal5` / `Metal4` crossovers (1 `M5` bridge +
    1 `M4` underpass per differential half-winding) and geometric `VDD` center tap at `(cx, cy + r_inner)`.
    """
    if n_rings != 3:
        raise ValueError(f"_draw_symmetric_ct_spiral supports n_rings=3, got {n_rings}")
    hw = w_nm // 2
    pitch = w_nm + s_nm
    r_inner = snap5(d_in_nm // 2 + hw)
    radii = [r_inner + (n_rings - 1 - k) * pitch for k in range(n_rings)]  # [r0_outer, r1_mid, r2_inner]
    r0, r1, r2 = radii
    x_gap = 18_000

    for r in radii:
        # Left C-arm
        p.box(L_M5, cx - r - hw, cy - r - hw, cx - r + hw, cy + r + hw)
        p.box(L_M5, cx - r - hw, cy + r - hw, cx - x_gap, cy + r + hw)
        p.box(L_M5, cx - r - hw, cy - r - hw, cx - x_gap, cy - r + hw)
        # Right C-arm (exact mirror)
        p.box(L_M5, cx + r - hw, cy - r - hw, cx + r + hw, cy + r + hw)
        p.box(L_M5, cx + x_gap, cy + r - hw, cx + r + hw, cy + r + hw)
        p.box(L_M5, cx + x_gap, cy - r - hw, cx + r + hw, cy - r + hw)

    # 1. South Ring 0 symmetric differential tank ports (`tank_p` left, `tank_n` right)
    south_y = cy - r0 - hw - 8_000
    tp_x = cx - x_gap - hw
    tn_x = cx + x_gap + hw
    p.box(L_M5, tp_x - hw, south_y - 1_500, tp_x + hw, cy - r0 + hw)
    p.box(L_M5, tn_x - hw, south_y - 1_500, tn_x + hw, cy - r0 + hw)
    p.via_stack(tp_x, south_y, 42, 81, pad=1_600)
    p.via_stack(tn_x, south_y, 42, 81, pad=1_600)

    # 2. North Crossover 0 <-> 1 (`y0_n = cy + r0`, `y1_n = cy + r1`):
    #    Left(0) -> Right(1) on M5; Right(0) -> Left(1) on M4 underpass
    y0_n, y1_n = cy + r0, cy + r1
    p.box(L_M5, cx - x_gap, y0_n - hw, cx + 6_500 + hw, y0_n + hw)
    p.box(L_M5, cx + 6_500 - hw, y1_n - hw, cx + 6_500 + hw, y0_n + hw)
    p.box(L_M5, cx + 6_500 - hw, y1_n - hw, cx + x_gap, y1_n + hw)

    v_n0_r = cx + x_gap + hw
    v_n1_l = cx - x_gap - hw
    _via4_array_3x3(p, v_n0_r, y0_n)
    _via4_array_3x3(p, v_n1_l, y1_n)
    p.box(L_M4, cx - 6_500 - hw, y0_n - hw, v_n0_r + hw, y0_n + hw)
    p.box(L_M4, cx - 6_500 - hw, y1_n - hw, cx - 6_500 + hw, y0_n + hw)
    p.box(L_M4, v_n1_l - hw, y1_n - hw, cx - 6_500 + hw, y1_n + hw)

    # 3. South Crossover 1 <-> 2 (`y2_s = cy - r2` upper, `y1_s = cy - r1` lower):
    #    Left(1) -> Right(2) on M5 (Arm N); Right(1) -> Left(2) on M4 underpass (Arm P)
    #    Each differential arm now has 1 M5 bridge + 1 M4 underpass!
    y2_s, y1_s = cy - r2, cy - r1
    p.box(L_M5, cx - x_gap, y1_s - hw, cx + 6_500 + hw, y1_s + hw)
    p.box(L_M5, cx + 6_500 - hw, y1_s - hw, cx + 6_500 + hw, y2_s + hw)
    p.box(L_M5, cx + 6_500 - hw, y2_s - hw, cx + x_gap, y2_s + hw)

    v_s1_r = cx + x_gap + hw
    v_s2_l = cx - x_gap - hw
    _via4_array_3x3(p, v_s1_r, y1_s)
    _via4_array_3x3(p, v_s2_l, y2_s)
    p.box(L_M4, cx - 6_500 - hw, y1_s - hw, v_s1_r + hw, y1_s + hw)
    p.box(L_M4, cx - 6_500 - hw, y1_s - hw, cx - 6_500 + hw, y2_s + hw)
    p.box(L_M4, v_s2_l - hw, y2_s - hw, cx - 6_500 + hw, y2_s + hw)

    # 4. North Ring 2 (`y2_n = cy + r2`) geometric VDD center tap
    y2_n = cy + r2
    p.box(L_M5, cx - x_gap, y2_n - hw, cx + x_gap, y2_n + hw)
    _via4_array_3x3(p, cx, y2_n)

    # Route center tap straight South along exact symmetry axis `x = cx` on M4,
    # stepping cleanly to M3 under South Crossover `1 <-> 2` (`y1_s - 9_000 .. y2_s + 9_000`)
    ct_m3_top = y2_s + 11_000
    ct_m3_bot = y1_s - 11_000
    p.box(L_M4, cx - 2_000, ct_m3_top - 1_200, cx + 2_000, y2_n + 2_500)
    p.via_stack(cx, ct_m3_top, 42, 46, pad=1_600)
    p.box(L_M3, cx - 2_000, ct_m3_bot - 1_200, cx + 2_000, ct_m3_top + 1_200)

    # Two symmetric 1-square `tm11k` LVS markers on inner ring West (Arm P) and East (Arm N)
    p.box(L_M5_RES, cx - r2 - hw, cy - hw, cx - r2 + hw, cy + hw)
    p.box(L_M5_RES, cx + r2 - hw, cy - hw, cx + r2 + hw, cy + hw)

    x_min, x_max = cx - r0 - hw, cx + r0 + hw
    y_min, y_max = cy - r0 - hw, cy + r0 + hw
    return {
        "tank_p": (tp_x, south_y),
        "tank_n": (tn_x, south_y),
        "ct_south_m3": (cx, ct_m3_bot),
        "coil_bbox": (x_min, y_min, x_max, y_max),
    }


def _draw_pgs_shield(p: Pen, cx: int, cy: int, half_span: int = 155_000) -> tuple[tuple[int, int], tuple[int, int]]:
    """Draw a slotted orthogonal `Poly2` + `Metal1` Patterned Ground Shield (`PGS`) rooted on an
    open-C `p+` `COMP` + `Metal1` `VSS` substrate halo (open at South center `[cx-36k .. cx+36k]`
    and split across `45-deg` diagonals & center cross so ZERO closed eddy-current loops exist).
    Returns `(vss_left_m3, vss_right_m3)` anchor points on the South halo ends.
    """
    ring_w = 2_400
    x_l0, x_l1 = cx - half_span - ring_w, cx - half_span
    x_r0, x_r1 = cx + half_span, cx + half_span + ring_w
    y_b0, y_b1 = cy - half_span - ring_w, cy - half_span
    y_t0, y_t1 = cy + half_span, cy + half_span + ring_w
    s_open = 38_000

    halo_boxes = [
        (x_l0, y_b0, x_l1, y_t1),  # West bar
        (x_r0, y_b0, x_r1, y_t1),  # East bar
        (x_l0, y_t0, x_r1, y_t1),  # North bar
        (x_l0, y_b0, cx - s_open, y_b1),  # South-West bar
        (cx + s_open, y_b0, x_r1, y_b1),  # South-East bar
    ]
    for bx0, by0, bx1, by1 in halo_boxes:
        p.box(L_COMP, bx0 + 200, by0 + 200, bx1 - 200, by1 - 200)
        p.box(L_PPLUS, bx0 - 160, by0 - 160, bx1 + 160, by1 + 160)
        p.box(L_M1, bx0, by0, bx1, by1)

    p.contacts_col(snap5((x_l0 + x_l1) // 2), y_b1 + 1_200, y_t0 - 1_200, pitch=2_000)
    p.contacts_col(snap5((x_r0 + x_r1) // 2), y_b1 + 1_200, y_t0 - 1_200, pitch=2_000)
    p.contacts_row(x_l0 + 800, x_r1 - 800, snap5((y_t0 + y_t1) // 2), pitch=2_000)
    p.contacts_row(x_l0 + 800, cx - s_open - 600, snap5((y_b0 + y_b1) // 2), pitch=2_000)
    p.contacts_row(cx + s_open + 600, x_r1 - 800, snap5((y_b0 + y_b1) // 2), pitch=2_000)

    # Horizontal Metal1 fingers in West & East quadrants (perpendicular to vertical M5 turns)
    fw = 1_200
    fpitch = 4_000
    fy = cy - half_span + 4_000
    while fy <= cy + half_span - 4_000:
        dy = abs(fy - cy)
        tip_dx = max(5_000, dy + 3_000)
        if half_span - tip_dx >= 6_000:
            p.box(L_M1, x_l1, fy - fw // 2, cx - tip_dx, fy + fw // 2)
            p.box(L_M1, cx + tip_dx, fy - fw // 2, x_r0, fy + fw // 2)
        fy += fpitch

    # Vertical Poly2 + Metal1-anchored fingers in North & South quadrants (perpendicular to horizontal M5 turns)
    fx = cx - half_span + 4_000
    cy_top = snap5((y_t0 + y_t1) // 2)
    cy_bot = snap5((y_b0 + y_b1) // 2)
    while fx <= cx + half_span - 4_000:
        dx = abs(fx - cx)
        tip_dy = max(5_000, dx + 3_000)
        if half_span - tip_dy >= 6_000:
            # North quadrant finger anchored to North halo
            p.box(L_POLY2, fx - fw // 2, cy + tip_dy, fx + fw // 2, y_t0 - 600)
            p.box(L_M1, fx - fw // 2, cy + tip_dy + 400, fx + fw // 2, y_t0 + 400)
            p.square(L_CONTACT, fx, cy + tip_dy + 1_000, 220)
            p.square(L_CONTACT, fx, y_t0 - 1_200, 220)
            # South quadrant finger (outside open-C gap `|fx - cx| >= s_open + 2_000`)
            if dx >= s_open + 2_000:
                p.box(L_POLY2, fx - fw // 2, y_b1 + 600, fx + fw // 2, cy - tip_dy)
                p.box(L_M1, fx - fw // 2, y_b1 - 400, fx + fw // 2, cy - tip_dy - 400)
                p.square(L_CONTACT, fx, y_b1 + 1_200, 220)
                p.square(L_CONTACT, fx, cy - tip_dy - 1_000, 220)
        fx += fpitch

    vss_l = (snap5((x_l0 + x_l1) // 2), cy_bot)
    vss_r = (snap5((x_r0 + x_r1) // 2), cy_bot)
    p.via_stack(vss_l[0], vss_l[1], 34, 42, pad=900)
    p.via_stack(vss_r[0], vss_r[1], 34, 42, pad=900)
    _ = cy_top
    return vss_l, vss_r


def build_slot_b_lc_tile(
    ly: db.Layout,
    cname: str,
    kind: str,
    turns_param: int,
    w_nm: int,
    s_nm: int,
    d_in_nm: int,
    tile_w: int,
    tile_h: int,
    cx_nm: int | None = None,
) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build a compact 2-tier-active (`y <= 47.5 um`) Extended `RF-L` spiral LC oscillator tile with
    `>= 75 um` unbroken FEOL/BEOL keepout on all 4 sides of the `Metal5` coil.
    """
    div_cell, div_pins, div_spice = build_div32_cell(ly)
    c = ly.create_cell(cname)
    p = Pen(ly, c)

    cx = snap5(tile_w // 2 if cx_nm is None else cx_nm)
    if kind == "sym_ct":
        od_nm = d_in_nm + 2 * (turns_param * w_nm + (turns_param - 1) * s_nm)
    else:
        n_rings_side = (turns_param + 1) // 2
        od_nm = d_in_nm + 2 * (n_rings_side * w_nm + (n_rings_side - 1) * s_nm)
    cy = snap5(122_000 + od_nm // 2)

    if kind == "sym_ct":
        sp = _draw_symmetric_ct_spiral(p, cx, cy, turns_param, w_nm, s_nm, d_in_nm)
    else:
        sp = _draw_center_tapped_spiral(p, cx, cy, turns_param, w_nm, s_nm, d_in_nm)

    vss_y = 2_500
    vdd_y = 43_400
    tn_tr_y = 45_200
    tp_tr_y = 47_000
    p.route(L_M3, [(4_000, vss_y), (tile_w - 4_000, vss_y)], 1_100)
    p.route(L_M3, [(4_000, vdd_y), (tile_w - 4_000, vdd_y)], 1_100)
    p.route(L_M3, [(12_000, tp_tr_y), (tile_w - 12_000, tp_tr_y)], 800)
    p.route(L_M3, [(12_000, tn_tr_y), (tile_w - 12_000, tn_tr_y)], 800)

    if kind == "pgs":
        vss_l, vss_r = _draw_pgs_shield(p, cx, cy, half_span=snap5(od_nm // 2 + 4_000))
        for vx, vy, x_drop in ((vss_l[0], vss_l[1], 6_500), (vss_r[0], vss_r[1], tile_w - 6_500)):
            p.via_stack(vx, vy, 42, 46, pad=900)
            p.route(L_M4, [(vx, vy), (x_drop, vy), (x_drop, vss_y)], 900)
            p.via_stack(x_drop, vss_y, 42, 46, pad=900)

    tp_x, tp_y = sp["tank_p"]
    tn_x, tn_y = sp["tank_n"]
    p.via_stack(tp_x, tp_y, 42, 46, pad=1_200)
    p.route(L_M4, [(tp_x, tp_y), (tp_x, tp_tr_y)], 1_400)
    p.via_stack(tp_x, tp_tr_y, 42, 46, pad=960)

    p.via_stack(tn_x, tn_y, 42, 46, pad=1_200)
    p.route(L_M4, [(tn_x, tn_y), (tn_x, tn_tr_y)], 1_400)
    p.via_stack(tn_x, tn_tr_y, 42, 46, pad=960)

    if "ct_south_m3" in sp:
        ctx, cty = sp["ct_south_m3"]
        ct_drop_x = 78_500
        p.via_stack(ctx, cty, 42, 46, pad=1_200)
        p.route(L_M4, [(ctx, cty), (ct_drop_x, cty), (ct_drop_x, vdd_y)], 1_400)
        p.via_stack(ct_drop_x, vdd_y, 42, 46, pad=1_000)
    else:
        ctx, cty = sp["ct"]
        p.via_stack(ctx, cty, 42, 46, pad=1_200)
        ct_drop_x = ctx if min(abs(ctx - tp_x), abs(ctx - tn_x)) >= 6_000 else ctx + 8_000
        if ct_drop_x != ctx:
            p.route(L_M4, [(ctx, cty), (ct_drop_x, cty)], 1_400)
        p.route(L_M4, [(ct_drop_x, cty), (ct_drop_x, vdd_y)], 1_400)
        p.via_stack(ct_drop_x, vdd_y, 42, 46, pad=1_000)

    def drop_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(min(px, tx), py), (max(px, tx), py)], 440)
        p.via_stack(tx, py, 42, 46, pad=620)
        p.route(L_M4, [(tx, min(py, ty)), (tx, max(py, ty))], 440)
        p.via_stack(tx, ty, 42, 46, pad=620)

    # Tier 1 (`y = [3_500 .. 22_900]`): `rf_div32_cell` (`230 x 20 um`) at `(12_000, 3_500)`
    div_ox, div_oy = 12_000, 3_500
    c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(div_ox, div_oy)))
    drop_m4((div_ox + div_pins["vss"][0], div_oy + div_pins["vss"][1]), vss_y)
    drop_m4((div_ox + div_pins["vdd"][0], div_oy + div_pins["vdd"][1]), vdd_y, x_jog=9_200)

    buf_y = 24_200
    cal_y = 25_500
    tail_y = 27_000

    div_clk_pt = (div_ox + div_pins["clk_in"][0], div_oy + div_pins["clk_in"][1])
    drop_m4(div_clk_pt, buf_y, x_jog=10_500)
    div_out_pt = (div_ox + div_pins["div_out"][0], div_oy + div_pins["div_out"][1])
    out_pin = (tile_w - 4_000, div_out_pt[1])
    div_out_low_y = 9_200
    x_out_jog_w = 243_400
    x_out_jog_e = tile_w - 4_600
    drop_m4(div_out_pt, div_out_low_y, x_jog=x_out_jog_w)
    p.route(L_M3, [(x_out_jog_w, div_out_low_y), (x_out_jog_e, div_out_low_y)], 460)
    drop_m4(out_pin, div_out_low_y, x_jog=x_out_jog_e)

    # Tier 2 (`y = [27_400 .. 42_600]`): untouched `mtail..mswn` + `cac_n, cac_p`,
    # with `rfb, mbuf_n, mbuf_p` placed cleanly in Tier 1 East (`x = 246_000 .. 292_500, y = 5_400 .. 22_400`)
    mtail = draw_mos_array(ly, c, 15_500, 31_200, "nfet_03v3", 5_000, 500, 16)
    mna = draw_mos_array(ly, c, 39_500, 31_200, "nfet_03v3", 5_000, 280, 16)
    mnb = draw_mos_array(ly, c, 60_000, 31_200, "nfet_03v3", 5_000, 280, 16)

    p.route(L_M3, [(mtail["D"][0], tail_y), (mnb["S"][0] + 600, tail_y)], 600)
    drop_m4(mtail["D"], tail_y)
    drop_m4(mna["S"], tail_y)
    drop_m4(mnb["S"], tail_y)

    drop_m4(mtail["S"], vss_y)
    drop_m4(mtail["B"], vss_y)
    drop_m4(mna["B"], vss_y)
    drop_m4(mnb["B"], vss_y)

    drop_m4(mna["D"], tp_tr_y)
    drop_m4(mna["G"], tn_tr_y)
    drop_m4(mnb["D"], tn_tr_y)
    drop_m4(mnb["G"], tp_tr_y)

    osc_en_pin = (4_000, mtail["G"][1])
    p.route(L_M3, [osc_en_pin, mtail["G"]], 460)

    # Fixed tank MIM (`4 x 25x10 um = 2 x 1.0 pF`; `x_jog = x0 - 2_700` clears M4 bottom plate by >= 1.28 um!)
    c0p_a = draw_option_b_mim(p, 83_000, 28_600, 25_000, 10_000)
    c0p_b = draw_option_b_mim(p, 113_500, 28_600, 25_000, 10_000)
    c0n_a = draw_option_b_mim(p, 144_000, 28_600, 25_000, 10_000)
    c0n_b = draw_option_b_mim(p, 174_500, 28_600, 25_000, 10_000)
    for cm, tr_y, x0_m in (
        (c0p_a, tp_tr_y, 83_000),
        (c0p_b, tp_tr_y, 113_500),
        (c0n_a, tn_tr_y, 144_000),
        (c0n_b, tn_tr_y, 174_500),
    ):
        drop_m4(cm["top_m3"], tr_y)
        drop_m4(cm["bot_m3"], vdd_y, x_jog=x0_m - 2_700)

    cdp = draw_option_b_mim(p, 205_000, 28_600, 10_000, 10_000)
    mswp = draw_mos_array(ly, c, 221_000, 31_200, "nfet_03v3", 5_000, 280, 8)
    cdn = draw_option_b_mim(p, 238_000, 28_600, 10_000, 10_000)
    mswn = draw_mos_array(ly, c, 254_000, 31_200, "nfet_03v3", 5_000, 280, 8)

    drop_m4(cdp["top_m3"], tp_tr_y)
    drop_m4(mswp["D"], cdp["bot_m3"][1], x_jog=218_000)
    p.route(L_M3, [cdp["bot_m3"], (218_000, cdp["bot_m3"][1])], 460)

    drop_m4(cdn["top_m3"], tn_tr_y)
    drop_m4(mswn["D"], cdn["bot_m3"][1], x_jog=251_000)
    p.route(L_M3, [cdn["bot_m3"], (251_000, cdn["bot_m3"][1])], 460)

    drop_m4(mswp["S"], vss_y)
    drop_m4(mswp["B"], vss_y)
    drop_m4(mswn["S"], vss_y)
    drop_m4(mswn["B"], vss_y)

    cal_pin = (4_000, cal_y)
    p.route(L_M3, [cal_pin, (mswn["G"][0] + 600, cal_y)], 440)
    drop_m4(mswp["G"], cal_y)
    drop_m4(mswn["G"], cal_y)

    cac_n = draw_option_b_mim(p, 266_500, 28_600, 10_000, 10_000)
    cac_p = draw_option_b_mim(p, 282_500, 28_600, 10_000, 10_000)
    drop_m4(cac_n["top_m3"], tn_tr_y)
    drop_m4(cac_n["bot_m3"], vdd_y, x_jog=263_800)
    drop_m4(cac_p["top_m3"], tp_tr_y)

    rfb = draw_unsalicided_resistor(ly, c, 246_000, 5_400, "ppolyf_u_1k", 2_000, 44_000)
    mbuf_n = draw_mos_array(ly, c, 264_500, 14_200, "nfet_03v3", 4_000, 280, 2)
    mbuf_p = draw_mos_array(ly, c, 273_500, 14_200, "pfet_03v3", 4_000, 280, 4)
    drop_m4(mbuf_n["S"], vss_y)
    drop_m4(mbuf_n["B"], vss_y)

    vdd_sub_y = 10_600
    vdd_gap_x = 279_500
    p.route(L_M3, [(mbuf_p["S"][0], vdd_sub_y), (vdd_gap_x, vdd_sub_y)], 440)
    drop_m4(mbuf_p["S"], vdd_sub_y)
    drop_m4(mbuf_p["B"], vdd_sub_y)
    drop_m4((vdd_gap_x, vdd_sub_y), vdd_y)

    buf_in_y = 22_400
    p.route(L_M3, [(rfb["A"][0], buf_in_y), (cac_p["bot_m3"][0], buf_in_y)], 440)
    drop_m4(rfb["A"], buf_in_y)
    drop_m4(cac_p["bot_m3"], buf_in_y)
    drop_m4(mbuf_n["G"], buf_in_y)
    drop_m4(mbuf_p["G"], buf_in_y)

    rfb_b_jog = 292_500
    p.route(L_M3, [(10_500, buf_y), (rfb_b_jog, buf_y)], 440)
    drop_m4(mbuf_n["D"], buf_y)
    drop_m4(mbuf_p["D"], buf_y)
    drop_m4(rfb["B"], buf_y, x_jog=rfb_b_jog)

    w_sp = spice_u(w_nm)
    spice = [
        *div_spice,
        "",
        f".subckt {cname} osc_en cal_en div_out vdd vss",
        f"Rl_a tank_p vdd tm11k l={w_sp} w={w_sp}",
        f"Rl_b tank_n vdd tm11k l={w_sp} w={w_sp}",
        *mos_spice_cards("mtail", "tail", "osc_en", "vss", "vss", "nfet_03v3", 5_000, 500, 16),
        *mos_spice_cards("mna", "tank_p", "tank_n", "tail", "vss", "nfet_03v3", 5_000, 280, 16),
        *mos_spice_cards("mnb", "tank_n", "tank_p", "tail", "vss", "nfet_03v3", 5_000, 280, 16),
        "Xc0_pa tank_p vdd cap_mim_2f0_m4m5_noshield c_width=25u c_length=10u",
        "Xc0_pb tank_p vdd cap_mim_2f0_m4m5_noshield c_width=25u c_length=10u",
        "Xc0_na tank_n vdd cap_mim_2f0_m4m5_noshield c_width=25u c_length=10u",
        "Xc0_nb tank_n vdd cap_mim_2f0_m4m5_noshield c_width=25u c_length=10u",
        "Xcd_p tank_p sw_p cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        "Xcd_n tank_n sw_n cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        *mos_spice_cards("mswp", "sw_p", "cal_en", "vss", "vss", "nfet_03v3", 5_000, 280, 8),
        *mos_spice_cards("mswn", "sw_n", "cal_en", "vss", "vss", "nfet_03v3", 5_000, 280, 8),
        "Xcac_p tank_p buf_in cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        "Xcac_n tank_n vdd cap_mim_2f0_m4m5_noshield c_width=10u c_length=10u",
        "Rfb buf_in osc_buf vss ppolyf_u_1k l=44u w=2u",
        *mos_spice_cards("mbuf_n", "osc_buf", "buf_in", "vss", "vss", "nfet_03v3", 4_000, 280, 2),
        *mos_spice_cards("mbuf_p", "osc_buf", "buf_in", "vdd", "vdd", "pfet_03v3", 4_000, 280, 4),
        "Xdiv32 osc_buf div_out vdd vss rf_div32_cell",
        ".ends",
    ]
    cx0, cy0, cx1, cy1 = sp["coil_bbox"]
    pins: dict[str, object] = {
        "osc_en": osc_en_pin,
        "cal_en": cal_pin,
        "div_out": out_pin,
        "vdd": (4_000, vdd_y),
        "vss": (4_000, vss_y),
        "size_nm": (tile_w, tile_h),
        "coil_bbox_local_nm": (cx0, cy0, cx1, cy1),
        "keepout_local_nm": (cx0 - 75_000, max(48_000, cy0 - 75_000), cx1 + 75_000, min(tile_h, cy1 + 75_000)),
    }
    return c, pins, spice


# ---------------------------------------------------------------------------
# 2. 2-Page Slot B Post-Divider Oscillator Mux (`rf_osc_mux_slot_b`, 32 + 16 = 48 channels)
# ---------------------------------------------------------------------------


def build_osc_mux_slot_b_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build single-column vertical-spine Slot B page combiner & `17:1` extension mux
    (`rf_osc_mux_slot_b`, `62 x 742 um`, placed in the `+100 um` East strip `x = 1,355..1,417 um`):
      - Page 0 (`~page_ext`): passes `p0_in` (from untouched `rf_passives_mux_bay`) directly to `osc_out`
      - Page 1 (`page_ext = sel_7 & sel_6 & (sel_4 | sel_3)`, i.e. `dut_sel = 0xC8..0xDF` / `0xE8..0xFF`):
        selects `ext_0..16` across `dut_sel[4:0] = 8..24` (`0xC8..0xD8` direct, `0xE8..0xF8` `/4`),
        prescales via `/4` (`2 x rf_div2_stage`) controlled by `sel_5`, and drives `osc_out`!
      - Also decodes `en_ext_b = meas_en & page_ext` and `en_sub_b = meas_en & ~page_ext`.
    """
    cname = "rf_osc_mux_slot_b"
    mux_cell, mux_pins, mux_sp = build_mux2_cell(ly)
    div_cell, div_pins, div_sp = build_div2_stage_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)

    # Single column of 25 cells (`ox = 9_500`, `row_pitch = 26_200`), taking advantage of `M4 == empty`
    # inside `rf_mux2_cell` and `rf_div2_stage`: vertical M4 bus tracks run at `x = 12_000 + tr * 920`
    # (`<= 54_320`), while each row's 6 pins jog cleanly via short left (`x = 3_400..7_200`) and right
    # (`x = 56_000`) vertical M4 risers into the empty inter-row M3 corridor `oy + 19_400 + k * 1_020`!
    ox = 9_500
    row_pitch = 26_200
    base_oy = 53_000
    n_rows = 29
    cell_w = 72_000
    cell_h = base_oy + n_rows * row_pitch + 8_000

    net_tr: dict[str, int] = {}
    net_ys: dict[str, list[int]] = {}

    def tr_x(net: str) -> int:
        if net not in net_tr:
            net_tr[net] = len(net_tr)
        return 10_500 + net_tr[net] * 860

    # Pre-allocate external port nets first so top/bottom M3 port breakouts at `y = 10_000 .. 49_000` are contiguous
    port_specs: list[tuple[str, str]] = [
        ("vss", "west"),
        ("vdd", "west"),
        ("p0_in", "west"),
        ("meas_en", "west"),
        *((f"sel_{s}", "west") for s in range(8)),
        ("en_ext_b", "west"),
        ("en_sub_b", "west"),
        *((f"ext_{i}", "east") for i in range(17)),
        ("osc_out", "east"),
    ]
    pins: dict[str, object] = {}
    for idx_p, (pname, side) in enumerate(port_specs):
        tx = tr_x(pname)
        py = 10_000 + idx_p * 1_250
        px = 3_000 if side == "west" else (cell_w - 3_000)
        p.route(L_M3, [(min(px, tx), py), (max(px, tx), py)], 440)
        p.via_stack(tx, py, 42, 46, pad=580)
        net_ys.setdefault(pname, []).append(py)
        pins[pname] = (px, py)

    sp_insts: list[str] = []
    # Reverse-biased `2x2 um` `diode_nd2ps_06v0` clamps on fan-out control/clock inputs (`sel_0..7, meas_en, p0_in`)
    # wired via `Contact -> M1 -> Via1 -> M2 -> Via2 -> M3` (ZERO `Metal4` hop!).
    vss_tx = tr_x("vss")
    p.route(L_M3, [(vss_tx, 2_000), (62_000, 2_000)], 460)
    p.via_stack(vss_tx, 2_000, 42, 46, pad=580)
    net_ys.setdefault("vss", []).append(2_000)
    for d_idx, d_net in enumerate(("p0_in", "meas_en", *(f"sel_{s}" for s in range(8)))):
        d_ox = 13_000 + d_idx * 4_800
        sig_pt, vss_pt, d_sp = draw_ant_diode_m3(p, d_ox, 3_600, f"mux_{d_net}", d_net, "vss")
        sp_insts.append(d_sp)
        p.route(L_M3, [vss_pt, (vss_pt[0], 2_000)], 400)
        port_py = pins[d_net][1]
        d_tx = tr_x(d_net)
        p.route(L_M2, [sig_pt, (sig_pt[0], port_py)], 400)
        p.via_stack(sig_pt[0], port_py, 36, 42, pad=580)
        if sig_pt[0] > d_tx:
            p.route(L_M3, [(d_tx, port_py), (sig_pt[0], port_py)], 440)
    row_cur = 0

    def route_row_pin(oy: int, pt_local: tuple[int, int], slot_idx: int, is_right: bool, net: str) -> None:
        px, py = ox + pt_local[0], oy + pt_local[1]
        riser_x = 64_500 if is_right else (3_400 + slot_idx * 950)
        cor_y = oy + 19_400 + slot_idx * 1_020
        tx = tr_x(net)
        p.route(L_M3, [(min(px, riser_x), py), (max(px, riser_x), py)], 380)
        p.via_stack(riser_x, py, 42, 46, pad=560)
        p.route(L_M4, [(riser_x, py), (riser_x, cor_y)], 400)
        p.via_stack(riser_x, cor_y, 42, 46, pad=560)
        p.route(L_M3, [(min(riser_x, tx), cor_y), (max(riser_x, tx), cor_y)], 380)
        p.via_stack(tx, cor_y, 42, 46, pad=560)
        net_ys.setdefault(net, []).append(cor_y)

    def place_mux2(tag: str, d0_n: str, d1_n: str, sel_n: str, y_n: str) -> None:
        nonlocal row_cur
        oy = base_oy + row_cur * row_pitch
        row_cur += 1
        c.insert(db.CellInstArray(mux_cell.cell_index(), db.Trans(ox, oy)))
        route_row_pin(oy, mux_pins["vss"], 0, False, "vss")
        route_row_pin(oy, mux_pins["d0"], 1, False, d0_n)
        route_row_pin(oy, mux_pins["d1"], 2, False, d1_n)
        route_row_pin(oy, mux_pins["sel"], 3, False, sel_n)
        route_row_pin(oy, mux_pins["vdd"], 4, False, "vdd")
        route_row_pin(oy, mux_pins["y"], 5, True, y_n)
        sp_insts.append(f"X{tag} {d0_n} {d1_n} {sel_n} {y_n} vdd vss rf_mux2_cell")

    def place_div2(tag: str, clk_n: str, q_n: str) -> None:
        nonlocal row_cur
        oy = base_oy + row_cur * row_pitch
        row_cur += 1
        c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(ox, oy)))
        route_row_pin(oy, div_pins["vss"], 0, False, "vss")
        route_row_pin(oy, div_pins["clk"], 2, False, clk_n)
        route_row_pin(oy, div_pins["vdd"], 4, False, "vdd")
        route_row_pin(oy, div_pins["q_out"], 5, True, q_n)
        sp_insts.append(f"X{tag} {clk_n} {q_n} vdd vss rf_div2_stage")

    # 1. Sparse Page-1 `32:1` binary mux tree for `ch 8..24` = `ext_0..16` (`16` `rf_mux2_cell` gates!)
    p1_in = ["vss"] * 32
    for idx_e in range(17):
        p1_in[8 + idx_e] = f"ext_{idx_e}"
    lvl = p1_in
    for stg in range(5):
        nxt: list[str] = []
        for k in range(0, len(lvl), 2):
            a_n, b_n = lvl[k], lvl[k + 1]
            if a_n == "vss" and b_n == "vss":
                nxt.append("vss")
            else:
                out_n = "p1_raw" if len(lvl) == 2 else f"p1_s{stg}_{k // 2}"
                place_mux2(f"m1_s{stg}_{k // 2}", a_n, b_n, f"sel_{stg}", out_n)
                nxt.append(out_n)
        lvl = nxt

    # 2. Page-1 `/4` prescaler (`2 x rf_div2_stage`) + `sel_5` mux -> `p1_scaled` (`3` cells)
    place_div2("p1_div0", "p1_raw", "p1_div2")
    place_div2("p1_div1", "p1_div2", "p1_div4")
    place_mux2("p1_presc", "p1_raw", "p1_div4", "sel_5", "p1_scaled")

    # 3. `page_ext = sel_7 & sel_6 & (sel_4 | sel_3)` + `en_ext_b` + `en_sub_b` + final `osc_out` (`6` cells)
    place_mux2("pg_or34", "sel_4", "vdd", "sel_3", "pg_or34_n")
    place_mux2("pg_and6", "vss", "pg_or34_n", "sel_6", "pg_s634_n")
    place_mux2("pg_and7", "vss", "pg_s634_n", "sel_7", "page_ext")
    place_mux2("en_ext_b_g", "vss", "meas_en", "page_ext", "en_ext_b")
    place_mux2("en_sub_g", "meas_en", "vss", "page_ext", "en_sub_b")
    place_mux2("final_out", "p0_in", "p1_scaled", "page_ext", "osc_out")

    if row_cur != n_rows:
        raise AssertionError(f"Expected {n_rows} rows, placed {row_cur}")
    if 10_500 + (len(net_tr) - 1) * 860 > 62_000:
        raise AssertionError(f"Too many M4 spine tracks: {len(net_tr)}")

    for net, ys in net_ys.items():
        if len(ys) >= 2:
            tx = tr_x(net)
            p.route(L_M4, [(tx, min(ys)), (tx, max(ys))], 420)

    pins["size_nm"] = (cell_w, cell_h)
    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *mux_sp,
        "",
        *div_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_insts,
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# 3. `rf_rg_tl_rcx_bay` (`1,390 x 140 um`):
#    - 16 `1-sided/2-sided` `R_g` CBCM MOSFETs (`0x60..0x6F`)
#    - 10 `K=1` `1-sided/2-sided` `R_g` Delay Rings (`0xCD..0xD6` / `0xED..0xF6`)
#    - 1.0 mm & 3.0 mm Stacked `M4+Via4+M5` Shielded TLs + 3 `K=1` Rings (`0xD7..0xD9` / `0xF7..0xF9`)
#    - 15 OpenRCX R+C Combs & Parallel Plates (`0x70..0x7E`)
#    - 3 Pad & ESD Diode `C(V)` Replica Coupons (`0x7F`, `0x18`, `0x19`)
# ---------------------------------------------------------------------------


def _draw_rcx_comb(
    p: Pen,
    ox: int,
    oy: int,
    metal_key: str,
    space_mult: int,
    *,
    n_fingers: int = 12,
    overlap_nm: int = 24_000,
) -> dict[str, object]:
    """Draw an interdigitated coupled-wire capacitor on `metal_key` (`m2..m5`) at `space_mult * min_s`.
    Comb A (`dut`) exits on Metal3 at `A`; Comb B (`vss`) exits on Metal3 at `B`.
    """
    mnum, _rmk, _rmod, min_w, min_s = BEOL_RULES[metal_key]
    lyr = (mnum, 0)
    w = min_w
    s = min_s * space_mult
    pitch = w + s
    bus_h = max(800, w * 2)
    y_bot_a = oy
    y_f0 = oy + bus_h + s
    y_f1 = y_f0 + overlap_nm
    y_top_b = y_f1 + s

    total_w = (n_fingers - 1) * pitch + w
    p.box(lyr, ox, y_bot_a, ox + total_w, y_bot_a + bus_h)
    p.box(lyr, ox, y_top_b, ox + total_w, y_top_b + bus_h)

    for idx in range(n_fingers):
        fx = ox + idx * pitch
        if idx % 2 == 0:
            p.box(lyr, fx, y_bot_a + bus_h, fx + w, y_f1)
        else:
            p.box(lyr, fx, y_f0, fx + w, y_top_b)

    ax, ay = snap5(ox + 500), snap5(y_bot_a + bus_h // 2)
    bx, by = snap5(ox + total_w - 500), snap5(y_top_b + bus_h // 2)
    if mnum != 42:
        p.via_stack(ax, ay, min(mnum, 42), max(mnum, 42), pad=680)
        p.via_stack(bx, by, min(mnum, 42), max(mnum, 42), pad=680)
    else:
        p.square(L_M3, ax, ay, 680)
        p.square(L_M3, bx, by, 680)
    return {"A": (ax, ay), "B": (bx, by), "bbox": (ox, oy, ox + total_w, y_top_b + bus_h)}


def _draw_rcx_parallel_plate(
    p: Pen,
    ox: int,
    oy: int,
    bot_metal: int,
    top_metal: int,
    side_nm: int = 26_000,
) -> dict[str, object]:
    """Draw a `26 x 26 um` (`< 30 um` MSLOT threshold, exact `676 um^2`) standard-ILD parallel-plate
    overlap capacitor (`top_metal` = DUT `A`, `bot_metal` = `VSS` `B`, zero MIM layer).
    """
    p.box((bot_metal, 0), ox, oy, ox + side_nm + 1_600, oy + side_nm)
    p.box((top_metal, 0), ox, oy, ox + side_nm, oy + side_nm)

    ax, ay = ox - 1_000, oy + side_nm // 2
    p.route((top_metal, 0), [(ox + 1_000, ay), (ax, ay)], 700)
    if top_metal != 42:
        p.via_stack(ax, ay, min(top_metal, 42), max(top_metal, 42), pad=680)
    else:
        p.square(L_M3, ax, ay, 680)

    bx, by = ox + side_nm + 2_200, oy + side_nm // 2
    p.route((bot_metal, 0), [(ox + side_nm, by), (bx, by)], 700)
    if bot_metal != 42:
        p.via_stack(bx, by, min(bot_metal, 42), max(bot_metal, 42), pad=680)
    else:
        p.square(L_M3, bx, by, 680)
    return {"A": (ax, ay), "B": (bx, by), "bbox": (ox - 1_400, oy, bx + 400, oy + side_nm)}


def _draw_bondpad_60x60_stack(p: Pen, ox: int, oy: int) -> tuple[int, int]:
    """Draw an internal `60 x 60 um` slotted `Metal5 + Via4 + Metal4 + Via3 + Metal3` bondpad-stack
    capacitance coupon with ZERO `37/0` passivation opening (`--cob` and `MSLOT3..5` clean).
    Returns Metal3 tap `(ax, ay)`.
    """
    plate = db.Region(db.Box(ox, oy, ox + 60_000, oy + 60_000))
    for sx in (ox + 18_000, ox + 39_000):
        for sy in (oy + 8_000, oy + 36_000):
            plate -= db.Region(db.Box(sx, sy, sx + 3_000, sy + 16_000))
    for lyr in (L_M3, L_M4, L_M5):
        p.region(lyr, plate)
    for vx in range(ox + 2_000, ox + 58_500, 2_000):
        for vy in (oy + 2_000, oy + 58_000):
            p.square(L_VIA3, vx, vy, 260)
            p.square(L_VIA4, vx, vy, 260)
    for vy in range(oy + 4_000, oy + 56_500, 2_000):
        for vx in (ox + 2_000, ox + 58_000):
            p.square(L_VIA3, vx, vy, 260)
            p.square(L_VIA4, vx, vy, 260)
    tap = (ox + 3_000, oy - 1_400)
    p.route(L_M3, [(ox + 3_000, oy + 1_500), tap], 800)
    return tap


def _draw_esd_clamp_pair(
    p: Pen,
    ox: int,
    oy: int,
    tag: str,
) -> tuple[dict[str, tuple[int, int]], list[str]]:
    """Draw a matched `6.0 V` I/O ESD clamp diode pair (`10 x 10 um` `diode_nd2ps_06v0` `n+/p-sub` +
    `10 x 10 um` `diode_pd2nw_06v0` `p+/VDD-Nwell`, `A = 100 um^2, P = 40 um` each).
    Returns `({'PAD', 'VDD', 'VSS'}, spice_cards)`.
    """
    # 1. `nd2ps_06v0` (`10 x 10 um` at `ox + 2k .. ox + 12k, oy + 5k .. oy + 15k`) + South `p+` sub tie
    p.box(L_COMP, ox + 2_000, oy + 5_000, ox + 12_000, oy + 15_000)
    p.box(L_NPLUS, ox + 1_700, oy + 4_700, ox + 12_300, oy + 15_300)
    p.box(L_DIODE_MK, ox + 2_000, oy + 5_000, ox + 12_000, oy + 15_000)
    p.contacts_row(ox + 3_000, ox + 11_000, oy + 10_000, pitch=1_000)
    p.box(L_M1, ox + 2_500, oy + 9_500, ox + 11_500, oy + 10_500)
    p.via_stack(ox + 7_000, oy + 10_000, 34, 42, pad=700)

    p.box(L_COMP, ox + 2_000, oy + 1_600, ox + 12_000, oy + 2_400)
    p.box(L_PPLUS, ox + 1_700, oy + 1_360, ox + 12_300, oy + 2_640)
    p.contacts_row(ox + 3_000, ox + 11_000, oy + 2_000, pitch=1_000)
    p.box(L_M1, ox + 2_000, oy + 1_600, ox + 12_000, oy + 2_400)
    vss_pt = (ox + 7_000, oy + 2_000)
    p.via_stack(vss_pt[0], vss_pt[1], 34, 42, pad=660)

    # 2. `pd2nw_06v0` (`10 x 10 um` in `Nwell` at `ox + 18k .. ox + 28k, oy + 5k .. oy + 15k`) + South `n+` tie
    p.box(L_NWELL, ox + 16_000, oy + 400, ox + 30_000, oy + 17_000)
    p.box(L_COMP, ox + 18_000, oy + 5_000, ox + 28_000, oy + 15_000)
    p.box(L_PPLUS, ox + 17_700, oy + 4_700, ox + 28_300, oy + 15_300)
    p.box(L_DIODE_MK, ox + 18_000, oy + 5_000, ox + 28_000, oy + 15_000)
    p.contacts_row(ox + 19_000, ox + 27_000, oy + 10_000, pitch=1_000)
    p.box(L_M1, ox + 18_500, oy + 9_500, ox + 27_500, oy + 10_500)
    p.via_stack(ox + 23_000, oy + 10_000, 34, 42, pad=700)

    p.box(L_COMP, ox + 18_000, oy + 1_800, ox + 28_000, oy + 2_600)
    p.box(L_NPLUS, ox + 17_700, oy + 1_560, ox + 28_300, oy + 2_840)
    p.contacts_row(ox + 19_000, ox + 27_000, oy + 2_200, pitch=1_000)
    p.box(L_M1, ox + 18_000, oy + 1_800, ox + 28_000, oy + 2_600)
    vdd_pt = (ox + 23_000, oy + 2_200)
    p.via_stack(vdd_pt[0], vdd_pt[1], 34, 42, pad=660)

    p.box(L_DUALGATE, ox, oy, ox + 31_600, oy + 18_000)
    p.route(L_M3, [(ox + 7_000, oy + 10_000), (ox + 23_000, oy + 10_000)], 600)
    pad_pt = (ox + 15_000, oy + 10_000)
    sp = [
        f"Dnd_{tag} vss nd_{tag} diode_nd2ps_06v0 A=100p P=40u",
        f"Dpd_{tag} nd_{tag} vdd diode_pd2nw_06v0 A=100p P=40u",
    ]
    return {"PAD": pad_pt, "VDD": vdd_pt, "VSS": vss_pt}, sp


def _draw_stacked_m4m5_shielded_tl(
    p: Pen,
    ox: int,
    oy: int,
    tag: str,
    n_legs: int,
    leg_len_nm: int = 50_000,
    pitch_nm: int = 4_000,
) -> tuple[dict[str, tuple[int, int]], list[str]]:
    """Draw a parallel-strapped `Metal4 + Via4-array + Metal5` shielded transmission line
    (`n_legs * leg_len_nm` total length, `w = 2.0 um`, stitched by `2x2` `Via4` arrays at every
    U-bend over an `MSLOT2.1`-clean `6 um`-strip slotted `Metal2` ground plane + coplanar `2 um`
    `Metal4+Metal5` `VSS` flanking shields).
    """
    w = 2_000
    hw = w // 2
    y0 = oy + 5_000
    y1 = y0 + leg_len_nm
    total_x = ox + (n_legs - 1) * pitch_nm

    # 1. Slotted Metal2 ground shield (`6 um` vertical strips on `8 um` pitch, tied top & bottom to `VSS`)
    sh_x0, sh_x1 = ox - 5_500, total_x + 5_500
    sh_y0, sh_y1 = oy, y1 + 5_000
    p.box(L_M2, sh_x0, sh_y0, sh_x1, sh_y0 + 2_600)
    p.box(L_M2, sh_x0, sh_y1 - 2_600, sh_x1, sh_y1)
    gx = sh_x0
    while gx + 6_000 <= sh_x1:
        p.box(L_M2, gx, sh_y0, gx + 6_000, sh_y1)
        gx += 8_000
    vss_pt = (ox - 4_400, sh_y0 + 1_300)

    # Coplanar flanking M4+M5 ground shields (`>= 2.6 um` clear of outer signal legs -> `M5.2a` clean!)
    for sx in (ox - 4_400, total_x + 4_400):
        for lyr in (L_M4, L_M5):
            p.box(lyr, sx - 900, y0 - 2_000, sx + 900, y1 + 2_000)
        for sy in (sh_y0 + 1_300, sh_y1 - 1_300):
            p.via_stack(sx, sy, 36, 81, pad=760)
            p.box(L_M4, sx - 900, min(sy, y0 - 2_000), sx + 900, max(sy, y1 + 2_000))
            p.box(L_M5, sx - 900, min(sy, y0 - 2_000), sx + 900, max(sy, y1 + 2_000))

    # 2. Parallel-strapped `Metal4 + Metal5` `w = 2.0 um` signal legs + `Via4` stitch arrays at ends/bends
    def stitch_via4(cx: int, cy: int) -> None:
        for dx in (-450, 450):
            for dy in (-450, 450):
                p.box(L_VIA4, cx + dx - 130, cy + dy - 130, cx + dx + 130, cy + dy + 130)

    sp_cards: list[str] = []
    l_str = spice_u(leg_len_nm)
    for k in range(n_legs):
        lx = ox + k * pitch_nm
        n_bot = f"{tag}_n{k}" if k % 2 == 0 else f"{tag}_n{k + 1}"
        n_top = f"{tag}_n{k + 1}" if k % 2 == 0 else f"{tag}_n{k}"
        for lyr in (L_M4, L_M5):
            p.box(lyr, lx - hw, y0 - 1_600, lx + hw, y1 + 1_600)
        p.box(L_M4_RES, lx - hw, y0, lx + hw, y1)
        p.box(L_M5_RES, lx - hw, y0, lx + hw, y1)
        stitch_via4(lx, y0 - 900)
        stitch_via4(lx, y1 + 900)
        sp_cards.append(f"Rm4_{tag}_{k} {n_bot} {n_top} rm4 l={l_str} w=2u")
        sp_cards.append(f"Rm5_{tag}_{k} {n_bot} {n_top} tm11k l={l_str} w=2u")

        if k + 1 < n_legs:
            nx = ox + (k + 1) * pitch_nm
            by = y1 + 1_600 if k % 2 == 0 else y0 - 1_600
            for lyr in (L_M4, L_M5):
                p.box(lyr, lx - hw, by - hw, nx + hw, by + hw)

    # Promote start (`k=0`, `y0 - 900`) to Metal3 and bring tap West of `sh_x0` (`ox - 7_200`) where M4 is empty!
    p.via_stack(ox, y0 - 900, 42, 46, pad=800)
    in_pt = (ox - 7_200, y0 - 900)
    p.route(L_M3, [(ox, y0 - 900), in_pt], 600)
    return {"IN": in_pt, "VSS": vss_pt}, sp_cards


def build_rf_rg_tl_rcx_bay(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `rf_rg_tl_rcx_bay` (`1,390 x 187.5 um`) integrating gate-contact split, stacked-TL, OpenRCX & pad/ESD coupons."""
    cname = "rf_rg_tl_rcx_bay"
    ro3_cell, ro3_pins, ro3_sp = build_k1_ro21_cell(ly, "3v3")
    ro6_cell, ro6_pins, ro6_sp = build_k1_ro21_cell(ly, "6v0")

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_390_000, 190_000

    # West M4 signal & power spine (`x = 6_500 .. 18_850`)
    spine_keys = ("vss", "vdd", "vdut", "vref", "osc_en", "phi1", "phi2", *(f"s{i}" for i in range(8)))
    spine_xs = {k: 6_500 + idx * 950 for idx, k in enumerate(spine_keys)}
    spine_ys: dict[str, list[int]] = {}

    def tap_spine(key: str, pt: tuple[int, int]) -> None:
        sx = spine_xs[key]
        if pt[0] != sx:
            p.route(L_M3, [(min(sx, pt[0]), pt[1]), (max(sx, pt[0]), pt[1])], 400)
        p.via_stack(sx, pt[1], 42, 46, pad=580)
        spine_ys.setdefault(key, []).append(pt[1])

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 400)
        p.via_stack(tx, py, 42, 46, pad=580)
        p.route(L_M4, [(tx, min(py, ty)), (tx, max(py, ty))], 420)
        p.via_stack(tx, ty, 42, 46, pad=580)

    vss_base_y, vdd_base_y, vref_base_y = 1_400, 2_600, 3_800
    p.route(L_M3, [(4_000, vss_base_y), (bay_w - 6_000, vss_base_y)], 680)
    tap_spine("vss", (spine_xs["vss"], vss_base_y))
    p.route(L_M3, [(4_000, vdd_base_y), (bay_w - 6_000, vdd_base_y)], 680)
    tap_spine("vdd", (spine_xs["vdd"], vdd_base_y))

    # 1. Row 1 (`x = 24_000 .. 1_342_000, y = 6_200 .. 80_260`): `21 x 2` CBCM grid (`37` branches, `42` ops)
    branches: list[tuple[str, int, tuple[str, str, str, str], bool]] = []
    for code, tag, *_rest in SLOT_B_RG_CBCM_SPECS:
        branches.append((tag, 6, cbcm_code_literals(code), False))
    branches.append(("b6_rg_ref", 6, ("vdd", "vdd", "vdd", "vdd"), True))

    for code, tag, *_rest in SLOT_B_RCX_COMB_SPECS:
        branches.append((tag, 7, cbcm_code_literals(code), False))
    for code, tag, *_rest in SLOT_B_RCX_PLATE_SPECS:
        branches.append((tag, 7, cbcm_code_literals(code), False))
    branches.append(("pad_bare_60x60", 7, cbcm_code_literals(15), False))
    branches.append(("b7_rcx_ref", 7, ("vdd", "vdd", "vdd", "vdd"), True))

    branches.append(("pad_esd_60x60", 1, cbcm_code_literals(8), False))
    branches.append(("esd_only_witness", 1, cbcm_code_literals(9), False))
    branches.append(("b1_esd_ref", 1, ("s3", "s2_n", "s1_n", "vdd"), True))

    grid = place_cbcm_logic_grid(
        ly,
        c,
        24_000,
        6_200,
        n_cols=21,
        include_predec=True,
        bank_ids=[1, 6, 7],
        branches=branches,
        emit_branch_drains_north=True,
    )
    if grid["bbox"][2] > bay_w - 6_000 or grid["bbox"][3] > 80_800:
        raise AssertionError(f"CBCM grid bbox {grid['bbox']} exceeded Row 1 envelope")
    wp = grid["west_pins"]
    dr = grid["drains"]
    for k in ("vss", "vdd", "vdut", "vref", "phi1", "phi2", *(f"s{i}" for i in range(8))):
        tap_spine(k, wp[k])

    sp_body: list[str] = [*grid["inst_spice"]]
    used_x_cols: set[int] = {pt[0] for pt in dr.values()}

    def safe_x(x_nom: int, pin_dx: int) -> int:
        xv = snap5(x_nom)
        while any(abs((xv + pin_dx) - dx) < 1_050 for dx in used_x_cols):
            xv += 525
        return xv

    # Shift any CBCM drain with `x >= 943_000` West into `x < 943_000` inside `y = 81_200 .. 90_500`
    # so ZERO M4 risers ever enter `[x >= 945_000, y >= 91_000]`!
    dr_use: dict[str, tuple[int, int]] = dict(dr)
    east_dr_tags = sorted([t_k for t_k, pt_d in dr.items() if pt_d[0] >= 943_000], key=lambda k: dr[k][0])
    dr_shift_pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    x_shift_cursor = 820_000
    for t_k in east_dr_tags:
        sx_w = safe_x(x_shift_cursor, 0)
        used_x_cols.add(sx_w)
        x_shift_cursor = sx_w + 1_100
        w_anchor = (sx_w, 93_450)
        dr_shift_pairs.append((dr[t_k], w_anchor))
        dr_use[t_k] = w_anchor
    if dr_shift_pairs:
        shift_top = _pack_m3_intervals(p, dr_shift_pairs, 81_200, pitch=860)
        if shift_top > 92_600:
            raise AssertionError(f"East drain shift top {shift_top} exceeded 92_600")

    # 2. Row 2 (`y = 94_400 .. 178_500`, completely disjoint in X!):
    #    - `y = 94_400 .. 104_480`: `13` M3 `ro_out_pins` tracks (staggered East X for DRC-clean test pads)
    #    - `x = 24_000 .. 942_000, y = 105_400 .. 143_700`: `13` `k1_ro21` delay rings (`2 rows x 7 cols`)
    #    - `x = 951_500 .. 1_079_500, y = 108_500 .. 168_500`: `pad_bare_60x60` & `pad_esd_60x60`
    #    - `x = 1_092_000 .. 1_382_000, y = 108_500 .. 178_500`: `1.0 mm` & `3.0 mm` stacked TLs
    vss_mid_y, vdd_mid_y, en_mid_y = 105_450, 106_450, 107_450
    p.route(L_M3, [(spine_xs["vss"], vss_mid_y), (1_192_000, vss_mid_y)], 680)
    tap_spine("vss", (spine_xs["vss"], vss_mid_y))
    p.route(L_M3, [(spine_xs["vdd"], vdd_mid_y), (942_000, vdd_mid_y)], 680)
    tap_spine("vdd", (spine_xs["vdd"], vdd_mid_y))
    p.route(L_M3, [(spine_xs["osc_en"], en_mid_y), (942_000, en_mid_y)], 540)
    tap_spine("osc_en", (spine_xs["osc_en"], en_mid_y))

    ring_entries: list[tuple[str, str, str | None]] = [
        ("ext_ro_0", "3v3", None),
        *((f"ext_ro_{1 + i}", SLOT_B_RG_RING_SPECS[i][6], SLOT_B_RG_RING_SPECS[i][0]) for i in range(4)),
        ("ext_ro_5", "6v0", None),
        *((f"ext_ro_{6 + i}", SLOT_B_RG_RING_SPECS[4 + i][6], SLOT_B_RG_RING_SPECS[4 + i][0]) for i in range(4)),
        ("ext_ro_10", "3v3", "TL_1M"),
        ("ext_ro_11", "3v3", "TL_3M"),
        ("ext_ro_12", "3v3", None),
    ]

    ro_out_pins: dict[str, tuple[int, int]] = {}
    ro_load_taps: dict[str, tuple[int, int]] = {}
    for idx, (out_name, rvolt, lkey) in enumerate(ring_entries):
        col = idx % 7
        row = idx // 7
        rcell, rpins = (ro6_cell, ro6_pins) if rvolt == "6v0" else (ro3_cell, ro3_pins)
        cname_ro = f"k1_ro21_{rvolt}"
        rx = 24_000 + col * 130_500 + row * 3_400
        ry = 108_500 + row * 17_400
        c.insert(db.CellInstArray(rcell.cell_index(), db.Trans(rx, ry)))

        tie_m4((rx + rpins["vss"][0], ry + rpins["vss"][1]), vss_mid_y)
        tie_m4((rx + rpins["vdd"][0], ry + rpins["vdd"][1]), vdd_mid_y)
        tie_m4((rx + rpins["en"][0], ry + rpins["en"][1]), en_mid_y, x_jog=rx + rpins["en"][0] - 1_500)

        out_ty = 94_400 + idx * 840  # 94_400 .. 104_480 (100% clear corridor across full bay width!)
        out_px = (bay_w - 6_000) if (idx % 2 == 0) else (bay_w - 4_600)
        ox_pt = (rx + rpins["out"][0], ry + rpins["out"][1])
        ox_jog = safe_x(ox_pt[0], 0)
        used_x_cols.add(ox_jog)
        tie_m4(ox_pt, out_ty, x_jog=ox_jog)
        p.route(L_M3, [(ox_jog, out_ty), (out_px, out_ty)], 400)
        ro_out_pins[out_name] = (out_px, out_ty)

        lt_pt = (rx + rpins["load_tap"][0], ry + rpins["load_tap"][1])
        lt_jog = safe_x(lt_pt[0], 0)
        used_x_cols.add(lt_jog)
        if lt_jog != lt_pt[0]:
            p.route(L_M3, [lt_pt, (lt_jog, lt_pt[1])], 400)
        lt_use = (lt_jog, lt_pt[1])
        if lkey is None:
            p.via_stack(lt_use[0], lt_use[1], 42, 46, pad=580)
            p.route(L_M4, [lt_use, (lt_use[0], lt_use[1] + 1_800)], 420)
            sp_body.append(f"X{out_name} osc_en ref_stub_{idx} {out_name} vdd vss {cname_ro}")
        elif lkey == "TL_1M":
            ro_load_taps["TL_1M"] = lt_use
            sp_body.append(f"X{out_name} osc_en stl1m_n0 {out_name} vdd vss {cname_ro}")
        elif lkey == "TL_3M":
            ro_load_taps["TL_3M"] = lt_use
            sp_body.append(f"X{out_name} osc_en stl3m_n0 {out_name} vdd vss {cname_ro}")
        else:
            ro_load_taps[lkey] = lt_use
            sp_body.append(f"X{out_name} osc_en rtap_{lkey} {out_name} vdd vss {cname_ro}")

    pad_bare_tap_raw = _draw_bondpad_60x60_stack(p, 951_500, 108_500)
    pad_esd_tap_raw = _draw_bondpad_60x60_stack(p, 1_019_500, 108_500)
    pad_bare_tap = (949_800, pad_bare_tap_raw[1])
    pad_esd_tap = (1_015_500, pad_esd_tap_raw[1])
    p.route(L_M3, [pad_bare_tap_raw, pad_bare_tap], 520)
    p.route(L_M3, [pad_esd_tap_raw, pad_esd_tap], 520)

    tl1_pts, tl1_sp = _draw_stacked_m4m5_shielded_tl(
        p, 1_092_000, 108_500, "stl1m", n_legs=20, leg_len_nm=50_000, pitch_nm=3_800
    )
    tl3_pts, tl3_sp = _draw_stacked_m4m5_shielded_tl(
        p, 1_188_000, 108_500, "stl3m", n_legs=50, leg_len_nm=60_000, pitch_nm=3_800
    )
    sp_body.extend(tl1_sp)
    sp_body.extend(tl3_sp)
    tie_m4(tl1_pts["VSS"], vss_mid_y)
    tie_m4(tl3_pts["VSS"], vss_mid_y)

    # 3. Row 3 (`y = 167_000 .. 185_500, x = 24_000 .. 944_000`, strictly West of `pad_bare_60x60` `951_500`!):
    #    `16` `R_g` CBCM FETs + `8` `R_g` Ring-Loaded FETs + `15` OpenRCX combs/plates + `2` ESD diode clamp pairs
    sup_top_vss = 187_300
    sup_top_vdd = 188_600
    p.route(L_M3, [(spine_xs["vss"], sup_top_vss), (944_000, sup_top_vss)], 740)
    tap_spine("vss", (spine_xs["vss"], sup_top_vss))
    p.route(L_M3, [(spine_xs["vdd"], sup_top_vdd), (944_000, sup_top_vdd)], 740)
    tap_spine("vdd", (spine_xs["vdd"], sup_top_vdd))

    west_pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    far_east_pairs: list[tuple[tuple[int, int], tuple[int, int]]] = [
        (dr_use["pad_bare_60x60"], pad_bare_tap),
        (ro_load_taps["TL_1M"], tl1_pts["IN"]),
        (ro_load_taps["TL_3M"], tl3_pts["IN"]),
    ]

    x_cur = 24_000
    y_fet = 171_000
    for _code, tag, m, wf, l_nm, nf, dsg in SLOT_B_RG_CBCM_SPECS:
        g_dx = -650 if dsg else 100
        ox = safe_x(x_cur + (3_600 if "06v0" in m else 2_000), g_dx)
        t = draw_mos_array(ly, c, ox, y_fet, m, wf, l_nm, nf, double_sided_gate=dsg)
        x_cur = snap5(t["bbox"][2] + (2_400 if "06v0" in m else 1_500))
        used_x_cols.add(t["G"][0])
        west_pairs.append((dr_use[tag], t["G"]))
        is_p = m.startswith("pfet")
        sup_ry = sup_top_vdd if is_p else sup_top_vss
        sup_net = "vdd" if is_p else "vss"
        tie_m4(t["S"], sup_ry)
        tie_m4(t["D"], sup_ry)
        tie_m4(t["B"], sup_ry)
        sp_body.extend(mos_spice_cards(f"m_rg_{tag}", sup_net, f"nd_{tag}", sup_net, sup_net, m, wf, l_nm, nf))

    for ltag, m, wf, l_nm, nf, dsg, _rv in SLOT_B_RG_RING_SPECS:
        g_dx = -650 if dsg else 100
        ox = safe_x(x_cur + (3_600 if "06v0" in m else 2_000), g_dx)
        t = draw_mos_array(ly, c, ox, y_fet, m, wf, l_nm, nf, double_sided_gate=dsg)
        x_cur = snap5(t["bbox"][2] + (2_400 if "06v0" in m else 1_500))
        used_x_cols.add(t["G"][0])
        west_pairs.append((ro_load_taps[ltag], t["G"]))
        is_p = m.startswith("pfet")
        sup_ry = sup_top_vdd if is_p else sup_top_vss
        sup_net = "vdd" if is_p else "vss"
        tie_m4(t["S"], sup_ry)
        tie_m4(t["D"], sup_ry)
        tie_m4(t["B"], sup_ry)
        sp_body.extend(mos_spice_cards(f"m_rl_{ltag}", sup_net, f"rtap_{ltag}", sup_net, sup_net, m, wf, l_nm, nf))

    for _code, tag, mkey, mult in SLOT_B_RCX_COMB_SPECS:
        ox = safe_x(x_cur + 1_300, 500)
        cmb = _draw_rcx_comb(p, ox, 167_300, mkey, mult, n_fingers=10, overlap_nm=14_000)
        x_cur = snap5(cmb["bbox"][2] + 1_600)
        used_x_cols.add(cmb["A"][0])
        west_pairs.append((dr_use[tag], cmb["A"]))
        tie_m4(cmb["B"], sup_top_vss)

    for _code, tag, bm, tm in SLOT_B_RCX_PLATE_SPECS:
        ox = safe_x(x_cur + 1_600, -1_000)
        plt = _draw_rcx_parallel_plate(p, ox, 167_700, bm, tm, side_nm=18_000)
        x_cur = snap5(plt["bbox"][2] + 1_600)
        used_x_cols.add(plt["A"][0])
        west_pairs.append((dr_use[tag], plt["A"]))
        tie_m4(plt["B"], sup_top_vss)

    esd1_ox = safe_x(x_cur + 1_800, 15_000)
    esd1_pts, esd1_sp = _draw_esd_clamp_pair(p, esd1_ox, 167_700, "pad_esd_60x60")
    x_cur = esd1_ox + 33_600
    used_x_cols.add(esd1_pts["PAD"][0])

    esd2_ox = safe_x(x_cur + 1_800, 15_000)
    esd2_pts, esd2_sp = _draw_esd_clamp_pair(p, esd2_ox, 167_700, "esd_only_witness")
    x_cur = esd2_ox + 33_600
    used_x_cols.add(esd2_pts["PAD"][0])
    sp_body.extend(esd1_sp)
    sp_body.extend(esd2_sp)

    for e_pts in (esd1_pts, esd2_pts):
        tie_m4(e_pts["VSS"], sup_top_vss, x_jog=e_pts["VSS"][0] - 1_300)
        tie_m4(e_pts["VDD"], sup_top_vdd, x_jog=e_pts["VDD"][0] + 1_300)

    west_pairs.append((dr_use["pad_esd_60x60"], esd1_pts["PAD"]))
    west_pairs.append((dr_use["esd_only_witness"], esd2_pts["PAD"]))
    far_east_pairs.append((esd1_pts["PAD"], pad_esd_tap))

    if x_cur > 945_500:
        raise AssertionError(f"Row 3 x_cur={x_cur} encroached pad_bare_60x60 at 951_500")

    fe_bridge_pts: list[tuple[int, int]] = []
    for fe_idx, (src_pt, dst_pt) in enumerate(far_east_pairs):
        bx_fe = 946_000 + fe_idx * 950
        by_fe = 170_000 + fe_idx * 950
        fe_bridge = (bx_fe, 165_100)
        fe_bridge_pts.append(fe_bridge)
        west_pairs.append((src_pt, fe_bridge))
        p.via_stack(bx_fe, 165_100, 42, 46, pad=580)
        p.route(L_M4, [(bx_fe, 165_100), (bx_fe, by_fe)], 420)
        p.via_stack(bx_fe, by_fe, 42, 46, pad=580)
        p.route(L_M3, [(bx_fe, by_fe), (dst_pt[0], by_fe)], 420)
        tie_m4(dst_pt, by_fe)

    west_top = _pack_m3_intervals(p, west_pairs, 145_100, pitch=880)
    if west_top > 164_900:
        raise AssertionError(f"Interval pack top {west_top} encroached Row 3 164_900")

    # Expose West control/power pins at `y = 112_500 .. 126_800` (100% clear of `vss_mid/vdd_mid/en_mid`!)
    pins: dict[str, object] = {}
    for idx_p, k in enumerate(("osc_en", "phi1", "phi2", "vdut", *(f"s{i}" for i in range(8)))):
        py = 112_500 + idx_p * 1_300
        pname = "v_cbcm_dut" if k == "vdut" else k
        p.route(L_M3, [(4_000, py), (spine_xs[k], py)], 440)
        tap_spine(k, (spine_xs[k], py))
        pins[pname] = (4_000, py)

    pins["v_cbcm_ref"] = (bay_w - 6_000, vref_base_y)
    p.route(L_M3, [(spine_xs["vref"], vref_base_y), (bay_w - 6_000, vref_base_y)], 520)
    tap_spine("vref", (spine_xs["vref"], vref_base_y))

    for k, pt in ro_out_pins.items():
        pins[k] = pt
    pins["vdd"] = (4_000, vdd_base_y)
    pins["vss"] = (4_000, vss_base_y)
    pins["size_nm"] = (bay_w, bay_h)

    for k, ys in spine_ys.items():
        if len(ys) >= 2:
            sx = spine_xs[k]
            p.route(L_M4, [(sx, min(ys)), (sx, max(ys))], 460)

    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *ro3_sp,
        "",
        *ro6_sp,
        "",
        *grid["subckt_defs"],
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_body,
        ".ends",
    ]
    return c, pins, spice
