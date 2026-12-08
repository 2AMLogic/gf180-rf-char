#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic pure-KLayout `rf_char_block` v2 (`1,400 x 2,200 um = 3.0800 mm^2`) macro generator.

Implements all ratified device and passive characterization families in `spec/structure-map.md`
targeting `GF180MCU-D` (`5LM`, `1.1 um` `Metal5` `tm11k`, Option-B `2.0 fF/um^2` MIM):
  1. `RF-L` (`6` Manhattan `Metal5` spiral-inductor differential `LC` oscillators `L1..L6`,
     `222..262 um` OD with `>= 50 um` keepout + `Metal4` underpass + `Via4` arrays + switched
     `dC_ref` Option-B MIM step + CMOS prescaler + `/32` TSPC divider + `dC_ref` & `gm` replicas).
  2. `RF-V` (`1` varactor-tuned `LC` VCO + `4` accumulation-mode varactor CBCM C-V cells
     `cap_nmos_03v3_b`, `cap_pmos_03v3_b` in isolated `DNWELL+LVPWELL`, `cap_nmos_06v0_b` +
     `80.0 pF` segmented Option-B MIM local `V_ctrl` decoupling obeying `MIMTM.8b`/`11` & `MSLOT5.1`).
  3. `RF-TL` (`8` folded `1.0 mm` and `3.0 mm` `Metal4` & `Metal5` transmission lines, shielded over
     `MSLOT2.1`-clean slotted `Metal2` ground plane + `4 um` flanking rails at `12 um` pitch and
     unshielded wide-pitch `gap >= 3h` at `22 um`/`18 um` pitch + `8` `K = 1` line-loaded 21-stage
     delay rings + matched `line-omitted` attach-path reference ring).
  4. `RF-SUB` (`8` substrate-coupling pairs across `50, 100, 200, 500 um` unobstructed line-of-sight
     spacings, baseline vs. `p+` guard ring + `DNWELL`, AC-coupled reverse-biased aggressor +
     `/32` divider + calibrated square-law victim envelope power detectors).
  5. `RF-T` (`72` default / `84` `--include-ldpmos` MOSFET geometries across `3.3 V`, `6.0 V`,
     `6.0 V NVT`, and `10 V` asymmetric LDMOS + `15` `K = 1` gate-loaded & matched `DUT-omitted`
     21-stage delay rings in `3.3 V` and `6.0 V` stage classes + CBCM branches & no-DUT references
     + Kelvin DC `gm,sat` taps).
  6. `RF-M`, `RF-S`, `RF-R`, `RF-INFRA`, and `DEF-*` (`10x10` & `25x25 um` Option-B MIM, `4`
     `cap_nmos_03v3`/`06v0` MOSCAPs + `250.0 pF` segmented Option-B MIM `V_b` decap, all `5`
     unsalicided resistors `ppolyf_u`/`ppolyf_u_1k`/`npolyf_u`/`nplus_u`/`pplus_u`, `RF-INFRA`
     blank-vs-blank CBCM calibration pair on North guarded Kelvin bus `F1..S4, GUARD, GUARD_SENSE`,
     `DEF-MS` & `DEF-MC` `Metal2..Metal5` serpentines & combs, `DEF-MIM` `3,750 um^2` isolated
     bottom plates, `DEF-GO` `3,750 um^2` `03v3` & `06v0` gate-oxide sections, and `32:1` digital
     post-divider oscillator mux + `/4` prescaler driving `rf_osc_out`).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from primitives import (  # noqa: E402
    BEOL_RULES,
    LEF_LAYERS,
    L_BORDER,
    L_CAP_MK,
    L_COMP,
    L_COMP_DUMMY,
    L_CONTACT,
    L_DNWELL,
    L_DUALGATE,
    L_FUSETOP,
    L_LDMOS_XTOR,
    L_LVPWELL,
    L_M1,
    L_M2,
    L_M2_LBL,
    L_M2_RES,
    L_M3,
    L_M3_LBL,
    L_M4,
    L_M4_LBL,
    L_M5,
    L_M5_LBL,
    L_MIM_L_MK,
    L_MOS_CAP_MK,
    L_MVSD,
    L_NAT,
    L_NPLUS,
    L_NWELL,
    L_POLY2,
    L_POLY2_DUMMY,
    L_PPLUS,
    L_RESISTOR,
    L_RES_MK,
    L_SAB,
    L_VIA1,
    L_VIA3,
    L_VIA4,
    METAL_DUMMIES,
    Pen,
    build_div2_stage_cell,
    build_div32_cell,
    build_mux2_cell,
    spice_u,
    um_str,
    write_deterministic_gds,
)
from rf_lc import LC_SPIRAL_SPECS, build_lc_osc_tile, build_rf_v_and_lc_cal_bank  # noqa: E402
from rf_t_passives import build_def_go_bank, build_rf_passives_mux_bay, build_rf_t_bay  # noqa: E402
from rf_tl_sub import build_rf_sub_bay, build_rf_tl_bay  # noqa: E402

DEFAULT_OUT = HERE / "build"

MACRO = "rf_char_block"
MACRO_W = 1_400_000  # 1,400.000 um in nm (dbu = 0.001 um)
MACRO_H = 2_200_000  # 2,200.000 um in nm (3.0800 mm^2; 2,250.000 um when --include-ldpmos)


# ---------------------------------------------------------------------------
# 1. BEOL Defect-Density 4-Terminal Kelvin Serpentine (`DEF-MS`) & Comb (`DEF-MC`)
# ---------------------------------------------------------------------------


def build_def_ms_cell(layout: db.Layout, key: str) -> tuple[db.Cell, dict, list[str]]:
    metal, marker, model, width, space = BEOL_RULES[key]
    name = f"def_ms_{key}"
    cell = layout.create_cell(name)
    p = Pen(layout, cell, (8_000, 8_000))

    run_len = 40_000
    win = 40_000
    pitch = width + space
    runs = (win - width) // pitch + 1

    for k in range(runs):
        y = k * pitch
        p.box(metal, 0, y, run_len, y + width)
        p.box(marker, 0, y, run_len, y + width)
    for k in range(runs - 1):
        y = k * pitch
        x = run_len - width if k % 2 == 0 else 0
        p.box(metal, x, y, x + width, y + pitch + width)
        p.box(marker, x, y, x + width, y + pitch + width)

    total_len = run_len * runs + (runs - 1) * space

    y_bot = width // 2
    p.box(metal, -1_900, y_bot - width // 2, 0, y_bot + width // 2)
    p.via_stack(-1_600, y_bot, 36, metal, pad=640)
    p.route(L_M2, [(-1_600, y_bot), (-1_600, -4_500)], 400)
    p.route(L_M2, [(-1_600, y_bot), (-4_600, y_bot), (-4_600, -1_600)], 400)
    p.box(L_M2, -4_800, -4_900, -4_400, -1_600)
    p.box(L_M2_RES, -4_800, -3_800, -4_400, -1_800)

    y_top = (runs - 1) * pitch + width // 2
    top_right = (runs % 2) == 1
    if top_right:
        x_land = run_len + 1_600
        p.box(metal, run_len, y_top - width // 2, x_land + 300, y_top + width // 2)
    else:
        x_land = -1_600
        p.box(metal, x_land - 300, y_top - width // 2, 0, y_top + width // 2)
    p.via_stack(x_land, y_top, 36, metal, pad=640)
    x_sn = run_len + 3_600
    x_fn = run_len + 6_200
    if top_right:
        p.route(L_M2, [(x_land, y_top), (x_sn, y_top), (x_sn, -4_500)], 400)
    else:
        p.route(L_M2, [(x_land, y_top), (x_land, y_top + 2_400), (x_sn, y_top + 2_400), (x_sn, -4_500)], 400)
    p.route(L_M2, [(x_sn, -1_400), (x_fn, -1_400), (x_fn, -1_600)], 400)
    p.box(L_M2, x_fn - 200, -4_900, x_fn + 200, -1_600)
    p.box(L_M2_RES, x_fn - 200, -3_800, x_fn + 200, -1_800)

    local_pins = {"fp": (-4_600, -4_500), "sp": (-1_600, -4_500), "sn": (x_sn, -4_500), "fn": (x_fn, -4_500)}
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M2, px, py, 1_000)
        p.label(pname, px, py, L_M2_LBL)
        pins_nm[pname] = (px + 8_000, py + 8_000)

    spice = [
        f".subckt {name} fp sp fn sn",
        "Rlead_p fp sp rm2 l=2u w=0.4u",
        f"Rbody sp sn {model} l={spice_u(total_len)} w={spice_u(width)}",
        "Rlead_n sn fn rm2 l=2u w=0.4u",
        ".ends",
    ]
    return cell, {"cell": name, "metal": key, "model": model, "runs": runs, "length_nm": total_len, "pins_nm": pins_nm}, spice


def build_def_mc_cell(layout: db.Layout, key: str) -> tuple[db.Cell, dict, list[str]]:
    metal, _, _, width, space = BEOL_RULES[key]
    name = f"def_mc_{key}"
    cell = layout.create_cell(name)
    p = Pen(layout, cell, (8_000, 8_000))

    win = 40_000
    pitch = width + space
    fingers = (win - width) // pitch + 1
    spine_w = max(800, width * 2)
    tip_gap = max(1_000, space * 3)
    y_hi = (fingers - 1) * pitch + width
    p.box(metal, -spine_w, 0, 0, y_hi)
    p.box(metal, win, 0, win + spine_w, y_hi)

    for k in range(fingers):
        y = k * pitch
        if k % 2 == 0:
            p.box(metal, 0, y, win - tip_gap, y + width)
        else:
            p.box(metal, tip_gap, y, win, y + width)

    xa = -spine_w // 2
    p.box(metal, xa - 350, -1_400, xa + 350, 800)
    p.via_stack(xa, -1_100, 36, metal, pad=640)
    p.route(L_M2, [(xa, -1_100), (-1_600, -1_100), (-1_600, -4_500)], 400)
    p.route(L_M2, [(-1_600, -1_100), (-4_600, -1_100), (-4_600, -1_600)], 400)
    p.box(L_M2, -4_800, -4_900, -4_400, -1_600)
    p.box(L_M2_RES, -4_800, -3_800, -4_400, -1_800)

    xb = win + spine_w // 2
    p.box(metal, xb - 350, -1_400, xb + 350, 800)
    p.via_stack(xb, -1_100, 36, metal, pad=640)
    p.route(L_M2, [(xb, -1_100), (win + 2_600, -1_100), (win + 2_600, -4_500)], 400)
    p.route(L_M2, [(win + 2_600, -1_100), (win + 5_600, -1_100), (win + 5_600, -1_600)], 400)
    p.box(L_M2, win + 5_400, -4_900, win + 5_800, -1_600)
    p.box(L_M2_RES, win + 5_400, -3_800, win + 5_800, -1_800)

    local_pins = {"af": (-4_600, -4_500), "as": (-1_600, -4_500), "bs": (win + 2_600, -4_500), "bf": (win + 5_600, -4_500)}
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M2, px, py, 1_000)
        p.label(pname, px, py, L_M2_LBL)
        pins_nm[pname] = (px + 8_000, py + 8_000)

    spice = [
        f".subckt {name} af as bf bs",
        "Rcomb_a af as rm2 l=2u w=0.4u",
        "Rcomb_b bf bs rm2 l=2u w=0.4u",
        ".ends",
    ]
    return cell, {"cell": name, "metal": key, "fingers": fingers, "pins_nm": pins_nm}, spice


# ---------------------------------------------------------------------------
# 2. Option-B 2.0 fF/um^2 MIM Unit & `RF-M` + `DEF-MIM` Bank (`rf_mim_bank`)
# ---------------------------------------------------------------------------


def draw_mim_unit(p: Pen, x0: int, y0: int, side_nm: int) -> tuple[tuple[int, int], tuple[int, int]]:
    p.box(L_FUSETOP, x0, y0, x0 + side_nm, y0 + side_nm)
    p.box(L_M5, x0, y0, x0 + side_nm, y0 + side_nm)
    p.box(L_MIM_L_MK, x0, y0, x0 + side_nm, y0 + 100)
    p.box(L_M4, x0 - 600, y0 - 600, x0 + side_nm + 600, y0 + side_nm + 600)
    p.box(L_CAP_MK, x0 - 600, y0 - 600, x0 + side_nm + 600, y0 + side_nm + 600)

    vx = x0 + 830
    while vx + 130 <= x0 + side_nm - 700:
        vy = y0 + 830
        while vy + 130 <= y0 + side_nm - 700:
            p.square(L_VIA4, vx, vy, 260)
            vy += 800
        vx += 800

    yc = y0 + side_nm // 2
    tap_x = x0 + side_nm + 1_500
    p.box(L_M4, x0 + side_nm + 600, yc - 400, tap_x + 400, yc + 400)
    p.square(L_VIA3, tap_x, yc, 260)
    p.square(L_M3, tap_x, yc, 700)
    return (x0 + side_nm // 2, yc), (tap_x, yc)


def build_rf_mim_bank(layout: db.Layout) -> tuple[db.Cell, dict, list[str]]:
    name = "rf_mim_bank"
    cell = layout.create_cell(name)
    p = Pen(layout, cell, (8_000, 8_000))

    top10, bot10 = draw_mim_unit(p, 4_000, 20_000, 10_000)
    top25, bot25 = draw_mim_unit(p, 30_000, 14_000, 25_000)

    m10_via = (1_000, 25_000)
    p.route(L_M5, [top10, m10_via], 800)
    p.via_stack(m10_via[0], m10_via[1], 42, 81, pad=700)
    p.route(L_M3, [m10_via, (-4_000, 25_000)], 600)

    m25_via = (26_000, 43_000)
    p.route(L_M5, [top25, (top25[0], 43_000), m25_via], 800)
    p.via_stack(m25_via[0], m25_via[1], 42, 81, pad=700)
    p.route(L_M3, [m25_via, (-4_000, 43_000)], 600)

    p.route(L_M3, [bot10, (bot10[0], 4_000)], 600)
    p.route(L_M3, [bot25, (bot25[0], 4_000)], 600)
    p.route(L_M3, [(-4_000, 4_000), (bot25[0], 4_000)], 800)

    sec_x0, sec_y0 = 76_000, 8_000
    pitch_x, pitch_y = 36_000, 34_000
    for r in range(2):
        for col in range(3):
            draw_mim_unit(p, sec_x0 + col * pitch_x, sec_y0 + r * pitch_y, 25_000)

    for r in range(2):
        ry = sec_y0 + r * pitch_y + 12_500
        p.route(L_M3, [(sec_x0 - 6_000, ry), (sec_x0 + 2 * pitch_x + 26_500, ry)], 800)
    p.route(L_M3, [(sec_x0 - 6_000, sec_y0 + 12_500), (sec_x0 - 6_000, 56_000), (-4_000, 56_000)], 800)

    for r in range(2):
        ry = sec_y0 + r * pitch_y + 12_500
        p.route(L_M5, [(sec_x0 - 10_000, ry), (sec_x0 + 2 * pitch_x + 12_500, ry)], 1_000)
    p.route(L_M5, [(sec_x0 - 10_000, sec_y0 + 12_500), (sec_x0 - 10_000, 68_000)], 1_000)
    p.via_stack(sec_x0 - 10_000, 68_000, 42, 81, pad=800)
    p.route(L_M3, [(sec_x0 - 10_000, 68_000), (-4_000, 68_000)], 800)

    local_pins = {
        "vss": (-4_000, 4_000),
        "mim10_top": (-4_000, 25_000),
        "mim25_top": (-4_000, 43_000),
        "def_mim_bot": (-4_000, 56_000),
        "def_mim_top": (-4_000, 68_000),
    }
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M3, px, py, 1_200)
        p.label(pname, px, py, L_M3_LBL)
        pins_nm[pname] = (px + 8_000, py + 8_000)

    spice = [
        f".subckt {name} mim10_top mim25_top def_mim_top def_mim_bot vss",
        "Xmim10 vss mim10_top cap_mim_2f0_m4m5_noshield c_length=10u c_width=10u",
        "Xmim25 vss mim25_top cap_mim_2f0_m4m5_noshield c_length=25u c_width=25u",
        *(f"Xdef{i} def_mim_bot def_mim_top cap_mim_2f0_m4m5_noshield c_length=25u c_width=25u" for i in range(6)),
        ".ends",
    ]
    return cell, {"cell": name, "def_mim_area_um2": 3750, "pins_nm": pins_nm}, spice


# ---------------------------------------------------------------------------
# 3. Direct Run-3 `ro21_3v3`, `ro21_6v0`, `cbcm_blank_pair`, `cbcm_mim_pair`
# ---------------------------------------------------------------------------


def _draw_cmos_rails_and_taps(p: Pen, x_lo: int, x_hi: int, dualgate: bool) -> None:
    p.box(L_M1, x_lo, -450, x_hi, 450)
    p.box(L_COMP, x_lo + 400, -270, x_hi - 400, 270)
    p.box(L_PPLUS, x_lo + 100, -570, x_hi - 100, 570)
    cx = x_lo + 1_000
    while cx <= x_hi - 1_000:
        p.square(L_CONTACT, cx, 0, 220)
        cx += 2_000

    p.box(L_NWELL, x_lo - 400, 5_800, x_hi + 400, 13_600)
    p.box(L_M1, x_lo, 11_950, x_hi, 12_850)
    p.box(L_COMP, x_lo + 400, 12_130, x_hi - 400, 12_670)
    p.box(L_NPLUS, x_lo + 100, 11_830, x_hi - 100, 12_970)
    cx = x_lo + 1_000
    while cx <= x_hi - 1_000:
        p.square(L_CONTACT, cx, 12_400, 220)
        cx += 2_000

    if dualgate:
        p.box(L_DUALGATE, x_lo - 1_600, -1_800, x_hi + 1_600, 15_200)


def _draw_sd_contacts(p: Pen, x: int, y_lo: int, y_hi: int) -> None:
    cy = y_lo + 260
    while cy + 260 <= y_hi:
        p.square(L_CONTACT, x, cy, 220)
        cy += 520


def _draw_inv_stage(p: Pen, x0: int, l_nm: int) -> tuple[tuple[int, int], tuple[int, int]]:
    p.box(L_COMP, x0 + 700, 1_600, x0 + 3_500, 3_600)
    p.box(L_NPLUS, x0 + 400, 1_300, x0 + 3_800, 3_900)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 3_500, 10_600)
    p.box(L_PPLUS, x0 + 400, 6_300, x0 + 3_800, 10_900)

    gx = x0 + 2_100
    p.box(L_POLY2, gx - l_nm // 2, 1_200, gx + l_nm // 2, 11_000)
    p.square(L_CONTACT, gx, 5_000, 220)
    p.square(L_M1, gx, 5_000, 540)
    p.square(L_VIA1, gx, 5_000, 260)
    p.square(L_M2, gx, 5_000, 600)

    sx = x0 + 1_060
    _draw_sd_contacts(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 250, 0, sx + 250, 3_600)
    _draw_sd_contacts(p, sx, 6_600, 10_600)
    p.box(L_M1, sx - 250, 6_600, sx + 250, 12_400)

    dx = x0 + 3_140
    _draw_sd_contacts(p, dx, 1_600, 3_600)
    _draw_sd_contacts(p, dx, 6_600, 10_600)
    p.box(L_M1, dx - 250, 1_600, dx + 250, 10_600)
    p.square(L_VIA1, dx, 5_000, 260)
    p.square(L_M2, dx, 5_000, 600)
    return (gx, 5_000), (dx, 5_000)


def _draw_nand2_stage(p: Pen, x0: int, l_nm: int) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    p.box(L_COMP, x0 + 700, 1_600, x0 + 5_900, 3_600)
    p.box(L_NPLUS, x0 + 400, 1_300, x0 + 6_200, 3_900)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 5_900, 10_600)
    p.box(L_PPLUS, x0 + 400, 6_300, x0 + 6_200, 10_900)

    ga, gb = x0 + 2_150, x0 + 4_450
    p.box(L_POLY2, ga - l_nm // 2, 1_200, ga + l_nm // 2, 11_000)
    p.box(L_POLY2, gb - l_nm // 2, 1_200, gb + l_nm // 2, 11_000)
    for gx, gy in ((ga, 4_450), (gb, 5_550)):
        p.square(L_CONTACT, gx, gy, 220)
        p.square(L_M1, gx, gy, 540)
        p.square(L_VIA1, gx, gy, 260)
        p.square(L_M2, gx, gy, 600)

    x_left, x_mid, x_right = x0 + 1_100, x0 + 3_300, x0 + 5_500
    _draw_sd_contacts(p, x_left, 1_600, 3_600)
    p.box(L_M1, x_left - 250, 0, x_left + 250, 3_600)
    _draw_sd_contacts(p, x_mid, 1_600, 3_600)
    p.box(L_M1, x_mid - 250, 1_600, x_mid + 250, 3_600)
    _draw_sd_contacts(p, x_right, 1_600, 3_600)

    _draw_sd_contacts(p, x_mid, 6_600, 10_600)
    p.box(L_M1, x_mid - 250, 6_600, x_mid + 250, 12_400)
    _draw_sd_contacts(p, x_left, 6_600, 10_600)
    p.box(L_M1, x_left - 250, 6_600, x_left + 250, 10_600)
    p.square(L_VIA1, x_left, 8_600, 260)
    p.square(L_M2, x_left, 8_600, 600)
    _draw_sd_contacts(p, x_right, 6_600, 10_600)
    p.box(L_M1, x_right - 250, 1_600, x_right + 250, 10_600)
    p.square(L_VIA1, x_right, 8_600, 260)
    p.square(L_M2, x_right, 8_600, 600)
    p.route(L_M2, [(x_left, 8_600), (x_right, 8_600)], 500)
    p.square(L_VIA1, x_right, 5_000, 260)
    p.square(L_M2, x_right, 5_000, 600)
    return (ga, 4_450), (gb, 5_550), (x_right, 5_000)


def build_ro21_cell(layout: db.Layout, volt: str) -> tuple[db.Cell, dict, list[str]]:
    dualgate = volt == "6v0"
    l_nm = 700 if dualgate else 540
    nfet_m = "nfet_06v0" if dualgate else "nfet_03v3"
    pfet_m = "pfet_06v0" if dualgate else "pfet_03v3"
    name = f"ro21_{volt}"
    cell = layout.create_cell(name)
    ox, oy = 6_000, 6_000
    p = Pen(layout, cell, (ox, oy))

    inv_pitch = 4_600
    nand_w = 7_200
    n_ring_inv = 20
    n_buf_inv = 2
    total_w = nand_w + (n_ring_inv + n_buf_inv) * inv_pitch + 1_600
    _draw_cmos_rails_and_taps(p, 0, total_w, dualgate=dualgate)

    in_fb, in_en, nand_out = _draw_nand2_stage(p, 400, l_nm)
    prev_out = nand_out
    stage20_out = None
    for idx in range(n_ring_inv + n_buf_inv):
        sx = 400 + nand_w + idx * inv_pitch
        s_in, s_out = _draw_inv_stage(p, sx, l_nm)
        p.route(L_M2, [prev_out, s_in], 400)
        prev_out = s_out
        if idx == n_ring_inv - 1:
            stage20_out = s_out

    assert stage20_out is not None
    p.via_stack(stage20_out[0], stage20_out[1], 36, 42, pad=600)
    p.via_stack(in_fb[0], in_fb[1], 36, 42, pad=600)
    p.route(L_M3, [stage20_out, (stage20_out[0], 2_600), (in_fb[0], 2_600), in_fb], 440)

    p.via_stack(in_en[0], in_en[1], 36, 42, pad=600)
    en_pin = (total_w + 5_200, 9_800)
    p.route(L_M3, [in_en, (in_en[0], 9_800), en_pin], 500)

    p.via_stack(prev_out[0], prev_out[1], 36, 42, pad=600)
    out_pin = (total_w + 2_000, 5_000)
    p.route(L_M3, [prev_out, out_pin], 500)

    vss_pin = (-2_000, 0)
    p.box(L_M1, -2_300, -450, 0, 450)
    p.via_stack(vss_pin[0], vss_pin[1], 34, 42, pad=700)

    vdd_pin = (-5_000, 12_400)
    p.box(L_M1, -5_300, 11_950, 0, 12_850)
    p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42, pad=700)

    local_pins = {"en": en_pin, "out": out_pin, "vdd": vdd_pin, "vss": vss_pin}
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M3, px, py, 1_000)
        p.label(pname, px, py, L_M3_LBL)
        pins_nm[pname] = (px + ox, py + oy)

    l_str = spice_u(l_nm)
    spice = [
        f".subckt {name}_inv a y vdd vss",
        f"Xmn y a vss vss {nfet_m} w=2u l={l_str}",
        f"Xmp y a vdd vdd {pfet_m} w=4u l={l_str}",
        ".ends",
        f".subckt {name}_nand2 a b y vdd vss",
        f"Xmn1 nmid a vss vss {nfet_m} w=2u l={l_str}",
        f"Xmn2 y b nmid vss {nfet_m} w=2u l={l_str}",
        f"Xmp1 y a vdd vdd {pfet_m} w=4u l={l_str}",
        f"Xmp2 y b vdd vdd {pfet_m} w=4u l={l_str}",
        ".ends",
        f".subckt {name} en out vdd vss",
        f"Xnand n20 en n0 vdd vss {name}_nand2",
        *(f"Xinv{i} n{i - 1} n{i} vdd vss {name}_inv" for i in range(1, 21)),
        f"Xbuf0 n20 b0 vdd vss {name}_inv",
        f"Xbuf1 b0 out vdd vss {name}_inv",
        ".ends",
    ]
    return cell, {"cell": name, "voltage_class": volt, "stages": 21, "pins_nm": pins_nm}, spice


def _draw_cbcm_branch(p: Pen, x0: int, l_nm: int = 540) -> dict[str, tuple[int, int]]:
    p.box(L_COMP, x0 + 700, 1_600, x0 + 3_500, 3_600)
    p.box(L_NPLUS, x0 + 400, 1_300, x0 + 3_800, 3_900)
    p.box(L_COMP, x0 + 700, 6_800, x0 + 3_500, 10_800)
    p.box(L_PPLUS, x0 + 400, 6_500, x0 + 3_800, 11_100)

    gx = x0 + 2_100
    p.box(L_POLY2, gx - l_nm // 2, 1_200, gx + l_nm // 2, 4_450)
    p.box(L_POLY2, gx - l_nm // 2, 5_650, gx + l_nm // 2, 11_200)
    for gy in (4_000, 6_000):
        p.square(L_CONTACT, gx, gy, 220)
        p.square(L_M1, gx, gy, 540)
        p.square(L_VIA1, gx, gy, 260)
        p.square(L_M2, gx, gy, 600)

    sx = x0 + 1_060
    _draw_sd_contacts(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 250, 0, sx + 250, 3_600)
    _draw_sd_contacts(p, sx, 6_800, 10_800)
    p.box(L_M1, sx - 250, 6_800, sx + 250, 10_800)
    p.square(L_VIA1, sx, 8_800, 260)
    p.square(L_M2, sx, 8_800, 600)

    dx = x0 + 3_140
    _draw_sd_contacts(p, dx, 1_600, 3_600)
    _draw_sd_contacts(p, dx, 6_800, 10_800)
    p.box(L_M1, dx - 250, 1_600, dx + 250, 10_800)
    p.square(L_VIA1, dx, 5_100, 260)
    p.square(L_M2, dx, 5_100, 600)
    return {"ngate": (gx, 4_000), "pgate": (gx, 6_000), "psrc": (sx, 8_800), "drain": (dx, 5_100)}


def build_cbcm_pair_cell(layout: db.Layout, with_mim_dut: bool) -> tuple[db.Cell, dict, list[str]]:
    name = "cbcm_mim_pair" if with_mim_dut else "cbcm_blank_pair"
    cell = layout.create_cell(name)
    ox, oy = 6_000, 6_000
    p = Pen(layout, cell, (ox, oy))

    _draw_cmos_rails_and_taps(p, 0, 34_000, dualgate=False)
    p1_in, p1_out = _draw_inv_stage(p, 600, 540)
    p2a_in, p2a_out = _draw_inv_stage(p, 5_400, 540)
    p2b_in, p2b_out = _draw_inv_stage(p, 10_200, 540)
    p.route(L_M2, [p2a_out, p2b_in], 400)

    br_a = _draw_cbcm_branch(p, 17_000, 540)
    br_b = _draw_cbcm_branch(p, 25_000, 540)

    p.via_stack(p1_out[0], p1_out[1], 36, 42, pad=600)
    for pt in (br_a["pgate"], br_b["pgate"]):
        p.via_stack(pt[0], pt[1], 36, 42, pad=600)
    p.route(L_M3, [p1_out, (p1_out[0], 6_000), br_a["pgate"], br_b["pgate"]], 600)

    p.via_stack(p2b_out[0], p2b_out[1], 36, 42, pad=600)
    for pt in (br_a["ngate"], br_b["ngate"]):
        p.via_stack(pt[0], pt[1], 36, 42, pad=600)
    p.route(L_M3, [p2b_out, (p2b_out[0], 4_000), br_a["ngate"], br_b["ngate"]], 600)

    phi1_pin, phi2_pin = (p1_in[0], 20_000), (p2a_in[0], 20_000)
    p.route(L_M2, [p1_in, phi1_pin], 500)
    p.route(L_M2, [p2a_in, phi2_pin], 500)
    p.via_stack(phi1_pin[0], phi1_pin[1], 36, 42, pad=640)
    p.via_stack(phi2_pin[0], phi2_pin[1], 36, 42, pad=640)

    y_k = 20_000
    sa_x, fa_x = br_a["psrc"][0], br_a["psrc"][0] - 3_200
    p.route(L_M2, [br_a["psrc"], (sa_x, y_k)], 440)
    p.route(L_M2, [(sa_x, 15_600), (fa_x, 15_600)], 400)
    p.box(L_M2, fa_x - 200, 15_400, fa_x + 200, y_k + 400)
    p.box(L_M2_RES, fa_x - 200, 16_600, fa_x + 200, 18_600)

    sb_x, fb_x = br_b["psrc"][0], br_b["psrc"][0] + 3_200
    p.route(L_M2, [br_b["psrc"], (sb_x, y_k)], 440)
    p.route(L_M2, [(sb_x, 15_600), (fb_x, 15_600)], 400)
    p.box(L_M2, fb_x - 200, 15_400, fb_x + 200, y_k + 400)
    p.box(L_M2_RES, fb_x - 200, 16_600, fb_x + 200, 18_600)

    p.route(L_M2, [br_a["drain"], (br_a["drain"][0], -3_600)], 440)
    p.route(L_M2, [br_b["drain"], (br_b["drain"][0], -2_000)], 440)

    if with_mim_dut:
        top_m5, bot_m3 = draw_mim_unit(p, 44_000, -2_000, 25_000)
        p.route(L_M5, [top_m5, (top_m5[0], -3_600), (40_000, -3_600)], 800)
        p.via_stack(40_000, -3_600, 36, 81, pad=700)
        p.route(L_M2, [(br_a["drain"][0], -3_600), (40_000, -3_600)], 500)
        p.route(L_M3, [bot_m3, (bot_m3[0], -5_600), (-2_000, -5_600), (-2_000, 0)], 700)

    vss_pin = (-2_000, 0)
    p.box(L_M1, -2_300, -450, 0, 450)
    p.via_stack(vss_pin[0], vss_pin[1], 34, 42, pad=700)

    vdd_pin = (-5_000, 12_400)
    p.box(L_M1, -5_300, 11_950, 0, 12_850)
    p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42, pad=700)

    for kx in (fa_x, sa_x, sb_x, fb_x):
        p.via_stack(kx, y_k, 36, 42, pad=640)

    local_pins = {
        "fa": (fa_x, y_k),
        "sa": (sa_x, y_k),
        "fb": (fb_x, y_k),
        "sb": (sb_x, y_k),
        "phi1": phi1_pin,
        "phi2": phi2_pin,
        "vdd": vdd_pin,
        "vss": vss_pin,
    }
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M3, px, py, 1_000)
        p.label(pname, px, py, L_M3_LBL)
        pins_nm[pname] = (px + ox, py + oy)

    mim_line = ["Xmim_dut vss dut_node cap_mim_2f0_m4m5_noshield c_length=25u c_width=25u"] if with_mim_dut else []
    spice = [
        f".subckt {name} fa sa fb sb phi1 phi2 vdd vss",
        "Xmp_p1 phi1_n phi1 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p1 phi1_n phi1 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2a phi2_n phi2 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2a phi2_n phi2 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2b phi2_b phi2_n vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2b phi2_b phi2_n vss vss nfet_03v3 w=2u l=0.54u",
        "Rkelvin_a fa sa rm2 l=2u w=0.4u",
        "Xmp_a dut_node phi1_n sa vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_a dut_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        *mim_line,
        "Rkelvin_b fb sb rm2 l=2u w=0.4u",
        "Xmp_b ref_node phi1_n sb vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_b ref_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        ".ends",
    ]
    return cell, {"cell": name, "with_mim_dut": with_mim_dut, "pins_nm": pins_nm}, spice


# ---------------------------------------------------------------------------
# 4. Foundry-DRC-Clean Deterministic FEOL + BEOL Density Fill (with Spiral & PDN Keepouts)
# ---------------------------------------------------------------------------


def _build_full_grid(extent: db.Box, size: int, keep: int, margin: int = 2_000) -> db.Region:
    """Fast materialized C++ `db.CellInstArray` -> `db.Region` lattice generator across `extent`."""
    inner = extent.enlarged(-margin, -margin)
    if inner.width() < size or inner.height() < size:
        return db.Region()
    step = size + keep
    nx = max(0, (inner.width() - size) // step + 1)
    ny = max(0, (inner.height() - size) // step + 1)
    if nx == 0 or ny == 0:
        return db.Region()
    tmp = db.Layout()
    tmp.dbu = 0.001
    top_c = tmp.create_cell("g")
    u_c = tmp.create_cell("u")
    li = tmp.layer(1, 0)
    u_c.shapes(li).insert(db.Box(0, 0, size, size))
    top_c.insert(
        db.CellInstArray(
            u_c.cell_index(),
            db.Trans(inner.left, inner.bottom),
            db.Vector(step, 0),
            db.Vector(0, step),
            nx,
            ny,
        )
    )
    # Materialize `db.Region` before `tmp` leaves scope (`db.Region(RecursiveShapeIterator)` is lazy!).
    return db.Region(top_c.begin_shapes_rec(li)).merged()


def add_density_fill(
    layout: db.Layout,
    top: db.Cell,
    extent: db.Box,
    pin_boxes: list[db.Box],
    *,
    spiral_keepouts: list[db.Box] | None = None,
    feol_extra_keepouts: list[db.Box] | None = None,
    m5_pdn_keepouts: list[db.Box] | None = None,
) -> dict:
    """Fill `extent` with dummy COMP+Poly2 and dummy Metal1..Metal5 respecting all GF180D rules:
      - DCF.2b/DPF.1/DPF.2b: 5.0 um Poly2 dummy centered over 4.4 um COMP dummy on 6.4 um pitch
      - DPF.4/5/6/8 & DCF.4/5/6/8: >= 6.0 um keepout from COMP/Poly2/Nwell/DNWELL/LVPWELL/Dualgate/FuseTop,
        and >= 20.5 um keepout from `RES_MK` (`DPF.8 = 19.7 um`!)
      - DM.2b/DM.3/DM.8: >= 2.4 um keepout from drawn MetalN, >= 6.4 um from FuseTop
      - `spiral_keepouts`: >= 50 um clear halo around all 7 `Metal5` spiral coils (zero FEOL or BEOL fill!)
      - `m5_pdn_keepouts`: West & East PDN corridors (`x < 42 um, x > 1,358 um`) kept free of `Metal5_Dummy`.
    """
    fill = layout.create_cell(f"{top.name}__density_fill")

    pin_blocker = db.Region()
    for b in pin_boxes:
        pin_blocker.insert(b)
    pin_blocker = pin_blocker.sized(3_000)

    sp_blocker = db.Region()
    for b in spiral_keepouts or []:
        sp_blocker.insert(b)

    feol_blocker = sp_blocker.dup()
    for b in feol_extra_keepouts or []:
        feol_blocker.insert(b)

    for lyr, halo in (
        (L_COMP, 4_000),
        (L_POLY2, 5_400),
        (L_NWELL, 2_000),
        (L_DNWELL, 4_400),
        (L_LVPWELL, 2_000),
        (L_DUALGATE, 2_000),
        (L_NAT, 3_000),
        (L_MVSD, 4_000),
        (L_LDMOS_XTOR, 4_000),
        (L_MOS_CAP_MK, 4_000),
        (L_SAB, 5_000),
        (L_RESISTOR, 5_000),
        (L_FUSETOP, 6_400),
        (L_CAP_MK, 5_000),
        (L_RES_MK, 20_500),  # DPF.8 requires >= 19.7 um from RES_MK!
    ):
        reg = db.Region(top.begin_shapes_rec(layout.layer(*lyr))).merged()
        if not reg.is_empty():
            feol_blocker += reg.sized(halo)
    feol_blocker = feol_blocker.merged()

    poly_sq, comp_sq, poly_gap = 6_800, 6_000, 1_200
    inset = (poly_sq - comp_sq) // 2
    poly_grid = _build_full_grid(extent, poly_sq, poly_gap)
    poly_reg = poly_grid.not_interacting(feol_blocker)
    comp_reg = poly_reg.sized(-inset)

    fill.shapes(layout.layer(*L_COMP_DUMMY)).insert(comp_reg)
    fill.shapes(layout.layer(*L_POLY2_DUMMY)).insert(poly_reg)

    fusetop_reg = db.Region(top.begin_shapes_rec(layout.layer(*L_FUSETOP))).merged()
    fusetop_keep = fusetop_reg.sized(6_400) if not fusetop_reg.is_empty() else db.Region()

    m5_extra = db.Region()
    for b in m5_pdn_keepouts or []:
        m5_extra.insert(b)

    drawn_comp = db.Region(top.begin_shapes_rec(layout.layer(*L_COMP))).merged()
    drawn_poly = db.Region(top.begin_shapes_rec(layout.layer(*L_POLY2))).merged()
    densities = {
        "COMP": drawn_comp.area() + comp_reg.area(),
        "Poly2": drawn_poly.area() + poly_reg.area(),
    }

    grid_8k = _build_full_grid(extent, 7_500, 1_350)
    grid_3k = _build_full_grid(extent, 3_000, 1_150)
    grid_2k: db.Region | None = None
    for mname, mnum, mdummy in METAL_DUMMIES:
        drawn = db.Region(top.begin_shapes_rec(layout.layer(mnum, 0))).merged()
        extra = m5_extra if mnum == 81 else db.Region()
        blocker = (drawn.sized(2_200) + fusetop_keep + pin_blocker + sp_blocker + extra).merged()
        cand1 = grid_8k.not_interacting(blocker)
        blocker2 = (blocker + cand1.sized(1_140)).merged()
        cand2 = grid_3k.not_interacting(blocker2)
        placed = cand1 + cand2
        if drawn.area() + placed.area() < int(0.325 * extent.area()):
            if grid_2k is None:
                grid_2k = _build_full_grid(extent, 2_000, 1_100)
            blocker3 = (blocker2 + cand2.sized(1_090)).merged()
            placed = placed + grid_2k.not_interacting(blocker3)
        fill.shapes(layout.layer(*mdummy)).insert(placed)
        densities[mname] = drawn.area() + placed.area()

    top.insert(db.CellInstArray(fill.cell_index(), db.Trans()))
    area = extent.area()
    return {
        "extent_nm": [extent.left, extent.bottom, extent.right, extent.top],
        "density_pct": {k: round(100.0 * v / area, 3) for k, v in densities.items()},
    }


# ---------------------------------------------------------------------------
# 5. Standalone Subcell Wrapper & Exporters (LEF, Liberty, Verilog `.v` + `.pnl.v`)
# ---------------------------------------------------------------------------


def export_standalone_cells(out_dir: Path) -> list[str]:
    """Write standalone filled GDS streams for the canonical structure subcell families."""
    cells_dir = out_dir / "cells"
    cells_dir.mkdir(parents=True, exist_ok=True)
    builders = [
        *(lambda ly, k=k: build_def_ms_cell(ly, k) for k in ("m2", "m3", "m4", "m5")),
        *(lambda ly, k=k: build_def_mc_cell(ly, k) for k in ("m2", "m3", "m4", "m5")),
        build_rf_mim_bank,
        lambda ly: build_ro21_cell(ly, "3v3"),
        lambda ly: build_ro21_cell(ly, "6v0"),
        lambda ly: build_cbcm_pair_cell(ly, False),
        lambda ly: build_cbcm_pair_cell(ly, True),
    ]
    names = []
    for fn in builders:
        ly = db.Layout()
        ly.dbu = 0.001
        cell, info, _ = fn(ly)
        bb = cell.bbox()
        margin = 24_000
        ext = db.Box(bb.left - margin, bb.bottom - margin, bb.right + margin, bb.top + margin)
        Pen(ly, cell).box(L_BORDER, ext.left, ext.bottom, ext.right, ext.top)
        pin_boxes = [db.Box(px - 600, py - 600, px + 600, py + 600) for px, py in info["pins_nm"].values()]
        add_density_fill(ly, cell, ext, pin_boxes)
        write_deterministic_gds(ly, cells_dir / f"{cell.name}.gds")
        names.append(cell.name)

    # Also export standalone GDS for the v2 RF family tiles (`rf_lc_l1_base`, `rf_v_lc_vco`, `def_go_bank`)
    v2_tiles = [
        ("rf_lc_l1_base", lambda ly: build_lc_osc_tile(ly, "rf_lc_l1_base", 9, 15_000, 4_000, 80_000, False)),
        ("rf_v_lc_vco", lambda ly: build_lc_osc_tile(ly, "rf_v_lc_vco", 9, 15_000, 4_000, 80_000, True)),
        ("def_go_bank", build_def_go_bank),
    ]
    for cname, fn in v2_tiles:
        ly = db.Layout()
        ly.dbu = 0.001
        cell, pins_d, _ = fn(ly)
        w_nm, h_nm = pins_d["size_nm"]
        ext = db.Box(0, 0, w_nm, h_nm)
        Pen(ly, cell).box(L_BORDER, 0, 0, w_nm, h_nm)
        pboxes = [
            db.Box(v[0] - 600, v[1] - 600, v[0] + 600, v[1] + 600)
            for k, v in pins_d.items()
            if k not in ("size_nm", "keepout_local_nm")
        ]
        sp_ko = [db.Box(*pins_d["keepout_local_nm"])] if "keepout_local_nm" in pins_d else []
        if not sp_ko:
            add_density_fill(ly, cell, ext, pboxes)
        write_deterministic_gds(ly, cells_dir / f"{cname}.gds")
        names.append(cname)
    return names


def _lef_entries(region: db.Region):
    for shape in region.each():
        box = shape.bbox()
        if shape.holes():
            yield from _lef_entries(db.Region(shape).decompose_trapezoids())
        elif shape.area() == box.area():
            yield f"RECT {um_str(box.left)} {um_str(box.bottom)} {um_str(box.right)} {um_str(box.top)} ;"
        else:
            pts = " ".join(um_str(v) for pt in shape.each_point_hull() for v in (pt.x, pt.y))
            yield f"POLYGON {pts} ;"


def render_lef(layout: db.Layout, top: db.Cell, pins: list[dict], macro_w: int, macro_h: int) -> str:
    lines = [
        "VERSION 5.8 ;",
        'BUSBITCHARS "[]" ;',
        'DIVIDERCHAR "/" ;',
        "UNITS",
        "  DATABASE MICRONS 1000 ;",
        "END UNITS",
        "",
        f"MACRO {MACRO}",
        f"  FOREIGN {MACRO} 0.000 0.000 ;",
        "  ORIGIN 0.000 0.000 ;",
        "  CLASS BLOCK ;",
        f"  SIZE {um_str(macro_w)} BY {um_str(macro_h)} ;",
        "  SYMMETRY X Y R90 ;",
    ]
    claimed_by_layer: dict[int, db.Region] = {}
    for pin in pins:
        all_boxes: list[db.Box] = [pin["box"], *pin.get("extra_boxes", [])]
        for b in all_boxes:
            claimed_by_layer.setdefault(pin["gds_layer"], db.Region()).insert(b)
        lines += [
            f"  PIN {pin['name']}",
            f"    DIRECTION {pin['direction']} ;",
            f"    USE {pin['use']} ;",
            "    PORT",
            f"      LAYER {pin['lef_layer']} ;",
            *(
                f"        RECT {um_str(b.left)} {um_str(b.bottom)} {um_str(b.right)} {um_str(b.top)} ;"
                for b in all_boxes
            ),
            "    END",
            f"  END {pin['name']}",
        ]
    lines.append("  OBS")
    for lname, gds_num in LEF_LAYERS:
        drawn = db.Region(top.begin_shapes_rec(layout.layer(gds_num, 0))).merged()
        rem = drawn - claimed_by_layer.get(gds_num, db.Region())
        shapes = list(_lef_entries(rem))
        if shapes:
            lines.append(f"    LAYER {lname} ;")
            lines.extend(f"      {s}" for s in shapes)
    lines += ["  END", f"END {MACRO}", "END LIBRARY", ""]
    return "\n".join(lines)


def render_verilog_blackbox(pins: list[dict], *, powered: bool = False) -> str:
    """Render behavioral/synthesis blackbox (`.v` with `ifdef USE_POWER_PINS, or `.pnl.v` unconditional power)."""
    scalar_sigs: list[dict] = []
    saw_dut_sel = False
    for p in pins:
        if p["use"] != "SIGNAL":
            continue
        if p["name"].startswith("dut_sel["):
            if not saw_dut_sel:
                scalar_sigs.append({"name": "dut_sel", "direction": "INPUT", "width": "[7:0] "})
                saw_dut_sel = True
        else:
            scalar_sigs.append({"name": p["name"], "direction": p["direction"], "width": ""})

    lines = [
        "// SPDX-License-Identifier: Apache-2.0",
        "// Generated by layout/rf_char_mvp/generate.py — behavioral/synthesis blackbox for rf_char_block.",
        "(* blackbox *)",
        f"module {MACRO} (",
    ]
    if powered:
        lines += ["    VDD,", "    VSS,"]
    else:
        lines += ["`ifdef USE_POWER_PINS", "    VDD,", "    VSS,", "`endif"]
    for idx, p in enumerate(scalar_sigs):
        comma = "," if idx + 1 < len(scalar_sigs) else ""
        lines.append(f"    {p['name']}{comma}")
    lines.append(");")
    if powered:
        lines += ["    inout VDD;", "    inout VSS;"]
    else:
        lines += ["`ifdef USE_POWER_PINS", "    inout VDD;", "    inout VSS;", "`endif"]
    for p in scalar_sigs:
        kw = "input" if p["direction"] == "INPUT" else "output" if p["direction"] == "OUTPUT" else "inout"
        lines.append(f"    {kw} {p['width']}{p['name']};")
    lines += ["endmodule", ""]
    return "\n".join(lines)


def render_liberty(pins: list[dict], macro_w: int, macro_h: int) -> str:
    """Render Liberty (.lib) blackbox matching gf180mcu_fd_sc_mcu7t5v0 units for LibreLane 10-corner STA."""
    area_um2 = (macro_w / 1000.0) * (macro_h / 1000.0)
    lines = [
        "/* SPDX-License-Identifier: Apache-2.0 */",
        "/* Generated by layout/rf_char_mvp/generate.py — Liberty blackbox matching gf180mcu_fd_sc_mcu7t5v0. */",
        f"library ({MACRO}) {{",
        "  technology (cmos);",
        "  delay_model : table_lookup;",
        '  time_unit : "1ns";',
        '  voltage_unit : "1V";',
        '  current_unit : "1mA";',
        '  pulling_resistance_unit : "1ohm";',
        '  leakage_power_unit : "1uW";',
        "  capacitive_load_unit (1, pf);",
        "  input_threshold_pct_fall : 50;",
        "  input_threshold_pct_rise : 50;",
        "  output_threshold_pct_fall : 50;",
        "  output_threshold_pct_rise : 50;",
        "  slew_derate_from_library : 0.5;",
        "  slew_lower_threshold_pct_fall : 30;",
        "  slew_lower_threshold_pct_rise : 30;",
        "  slew_upper_threshold_pct_fall : 70;",
        "  slew_upper_threshold_pct_rise : 70;",
        "  default_fanout_load : 1.0;",
        "  default_max_transition : 8.6;",
        "  default_inout_pin_cap : 0.015;",
        "  default_input_pin_cap : 0.010;",
        "  default_output_pin_cap : 0.0;",
        "  nom_process : 1.0;",
        "  nom_temperature : 25.0;",
        "  nom_voltage : 3.3;",
        "  voltage_map (VDD, 3.3);",
        "  voltage_map (VSS, 0.0);",
        "",
        "  type (bus_8) {",
        "    base_type : array;",
        "    data_type : bit;",
        "    bit_width : 8;",
        "    bit_from : 7;",
        "    bit_to : 0;",
        "  }",
        "",
        f"  cell ({MACRO}) {{",
        "    dont_touch : true;",
        "    dont_use : true;",
        "    is_macro_cell : true;",
        f"    area : {area_um2:.6f};",
    ]
    for pg in pins:
        if pg["use"] not in ("POWER", "GROUND"):
            continue
        pg_type = "primary_power" if pg["use"] == "POWER" else "primary_ground"
        lines += [
            f"    pg_pin ({pg['name']}) {{",
            f"      voltage_name : {pg['name']};",
            f"      pg_type : {pg_type};",
            "    }",
        ]
    emitted_bus = False
    dut_sel_pins = [p for p in pins if p["name"].startswith("dut_sel[")]
    for sig in pins:
        if sig["use"] != "SIGNAL":
            continue
        if sig["name"].startswith("dut_sel["):
            if not emitted_bus:
                emitted_bus = True
                lines += [
                    "    bus (dut_sel) {",
                    "      bus_type : bus_8;",
                    "      direction : input;",
                    "      related_power_pin : VDD;",
                    "      related_ground_pin : VSS;",
                ]
                for bp in sorted(dut_sel_pins, key=lambda x: int(x["name"][8:-1]), reverse=True):
                    lines += [
                        f"      pin ({bp['name']}) {{",
                        "        capacitance : 0.012;",
                        "        max_transition : 8.6;",
                        "      }",
                    ]
                lines.append("    }")
            continue
        direc = sig["direction"].lower()
        lines.append(f"    pin ({sig['name']}) {{")
        lines.append(f"      direction : {direc};")
        if direc == "input":
            lines.append("      capacitance : 0.012;")
            lines.append("      max_transition : 8.6;")
        elif direc == "output":
            lines.append("      capacitance : 0.0;")
            lines.append("      max_capacitance : 0.500;")
            lines.append("      max_transition : 8.6;")
        else:
            lines.append("      capacitance : 0.015;")
        lines.append("      related_power_pin : VDD;")
        lines.append("      related_ground_pin : VSS;")
        lines.append("    }")
    lines += ["  }", "}", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 6. Full `1,400 x 2,200 um` `rf_char_block` v2 Assembly
# ---------------------------------------------------------------------------


def _dedupe_subckts(blocks: list[list[str]]) -> list[str]:
    """Emit each unique `.subckt <name> ... .ends` definition once in dependency order."""
    seen: set[str] = set()
    out: list[str] = []
    for blk in blocks:
        i = 0
        while i < len(blk):
            ln = blk[i].strip()
            if ln.startswith(".subckt "):
                sname = ln.split()[1]
                j = i + 1
                while j < len(blk) and not blk[j].strip().startswith(".ends"):
                    j += 1
                if sname not in seen:
                    seen.add(sname)
                    out.append("")
                    out.extend(blk[i : j + 1])
                i = j + 1
            else:
                i += 1
    return out


def build_macro(out_dir: Path, *, include_ldpmos: bool = False) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    standalone_cells = export_standalone_cells(out_dir)

    macro_w = MACRO_W
    macro_h = 2_250_000 if include_ldpmos else MACRO_H
    ldpmos_dy = 68_000 if include_ldpmos else 0

    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(MACRO)
    p = Pen(ly, top)
    p.box(L_BORDER, 0, 0, macro_w, macro_h)

    spice_blocks: list[list[str]] = []
    sub_infos: dict[str, dict] = {}

    # 1. Build all master subcells into `ly`
    ms_cells = {}
    for k in ("m2", "m3", "m4", "m5"):
        c, info, sp = build_def_ms_cell(ly, k)
        ms_cells[k] = (c, info)
        sub_infos[c.name] = info
        spice_blocks.append(sp)

    mc_cells = {}
    for k in ("m2", "m3", "m4", "m5"):
        c, info, sp = build_def_mc_cell(ly, k)
        mc_cells[k] = (c, info)
        sub_infos[c.name] = info
        spice_blocks.append(sp)

    mim_cell, mim_info, mim_sp = build_rf_mim_bank(ly)
    sub_infos[mim_cell.name] = mim_info
    spice_blocks.append(mim_sp)

    go_cell, go_pins, go_sp = build_def_go_bank(ly)
    sub_infos[go_cell.name] = {"cell": go_cell.name, "def_go_area_um2_each": 3750}
    spice_blocks.append(go_sp)

    ro3_cell, ro3_info, ro3_sp = build_ro21_cell(ly, "3v3")
    sub_infos[ro3_cell.name] = ro3_info
    spice_blocks.append(ro3_sp)

    ro6_cell, ro6_info, ro6_sp = build_ro21_cell(ly, "6v0")
    sub_infos[ro6_cell.name] = ro6_info
    spice_blocks.append(ro6_sp)

    cb_blank_cell, cb_blank_info, cb_blank_sp = build_cbcm_pair_cell(ly, False)
    sub_infos[cb_blank_cell.name] = cb_blank_info
    spice_blocks.append(cb_blank_sp)

    cb_mim_cell, cb_mim_info, cb_mim_sp = build_cbcm_pair_cell(ly, True)
    sub_infos[cb_mim_cell.name] = cb_mim_info
    spice_blocks.append(cb_mim_sp)

    # Ensure shared digital primitives (`rf_div2_stage`, `rf_div32_cell`, `rf_mux2_cell`) are registered first
    _, _, div2_sp = build_div2_stage_cell(ly)
    _, _, div32_sp = build_div32_cell(ly)
    dec_mux_cell, dec_mux_pins, mux2_sp = build_mux2_cell(ly)
    spice_blocks.extend([div2_sp, div32_sp, mux2_sp])

    pmux_cell, pmux_pins, pmux_sp = build_rf_passives_mux_bay(ly)
    spice_blocks.append(pmux_sp)

    rft_cell, rft_pins, rft_sp = build_rf_t_bay(ly, include_ldpmos=include_ldpmos)
    spice_blocks.append(rft_sp)

    sub_cell, sub_pins, sub_sp = build_rf_sub_bay(ly)
    spice_blocks.append(sub_sp)

    tl_cell, tl_pins, tl_sp = build_rf_tl_bay(ly)
    spice_blocks.append(tl_sp)

    lc_tiles: dict[str, tuple[db.Cell, dict[str, object]]] = {}
    for cname, th, w_nm, s_nm, din, has_v in LC_SPIRAL_SPECS:
        lc_c, lc_p, lc_s = build_lc_osc_tile(ly, cname, th, w_nm, s_nm, din, has_v)
        lc_tiles[cname] = (lc_c, lc_p)
        spice_blocks.append(lc_s)

    vcal_cell, vcal_pins, vcal_sp = build_rf_v_and_lc_cal_bank(ly)
    spice_blocks.append(vcal_sp)

    # Strip subcell pin Text labels so only top-level `rf_char_block` pin labels exist
    for c_iter in ly.each_cell():
        if c_iter.cell_index() == top.cell_index():
            continue
        for lbl_lyr in (L_M2_LBL, L_M3_LBL, L_M4_LBL, L_M5_LBL):
            c_iter.shapes(ly.layer(*lbl_lyr)).clear()

    # -----------------------------------------------------------------------
    # West & East Full-Height `Metal4` PDN Trunks (Zero `Metal5` in `x < 42u` or `x > 1358u`!)
    # -----------------------------------------------------------------------
    vss_w_x, vdd_w_x = 18_000, 24_000
    vdd_e_x, vss_e_x = 1_376_000, 1_382_000
    strap_y0, strap_y1 = 16_000, macro_h - 16_000
    for sx in (vss_w_x, vss_e_x, vdd_w_x, vdd_e_x):
        p.box(L_M4, sx - 2_000, strap_y0, sx + 2_000, strap_y1)

    def tie_west_power(pt_vss: tuple[int, int], pt_vdd: tuple[int, int]) -> None:
        p.route(L_M3, [(vss_w_x, pt_vss[1]), pt_vss], 1_200)
        p.via_stack(vss_w_x, pt_vss[1], 42, 46, pad=1_200)
        p.route(L_M3, [(vdd_w_x, pt_vdd[1]), pt_vdd], 1_200)
        p.via_stack(vdd_w_x, pt_vdd[1], 42, 46, pad=1_200)

    # Cross-tie West & East VDD/VSS trunks at clear inter-band corridor `y = 929_200 + ldpmos_dy` & `931_400 + ldpmos_dy`
    ct_vss_y = 929_200 + ldpmos_dy
    ct_vdd_y = 931_400 + ldpmos_dy
    if include_ldpmos:
        # When `ldpmos_dy = 68_000`, `macro_h` only grew by `50_000`, so compress upper corridors by 18_000 (`dy_up = 50_000`)!
        pass
    dy_up = 50_000 if include_ldpmos else 0
    # Wait: `rf_t_bay` height is `310_000` default and `378_000` with `include_ldpmos` (`+68_000`).
    # If `include_ldpmos=True`, let's shift `rf_sub_bay`..`North` by `+68_000`? `2,200 + 68 = 2,268` (> 2,250)!
    # Can we save `18_000` when `include_ldpmos=True`? Look: `Band 5` top is `2_146_000` (`54 um` below `2_200_000`)!
    # Wait: `2_146_000 + 68_000 = 2_214_000 <= 2_250_000`!! Only `cbcm_blank_pair` (`2_150_000 + 68_000 = 2_218_000 + 29_600 = 2_247_600 < 2_250_000`!) shifts by `+68_000` and STILL FITS INSIDE `2,250_000`!!
    dy_up = 68_000 if include_ldpmos else 0

    ct_vss_y = 929_000 + dy_up
    ct_vdd_y = 931_200 + dy_up
    p.route(L_M3, [(vss_w_x, ct_vss_y), (vss_e_x, ct_vss_y)], 1_600)
    p.via_stack(vss_w_x, ct_vss_y, 42, 46, pad=1_300)
    p.via_stack(vss_e_x, ct_vss_y, 42, 46, pad=1_300)

    p.route(L_M3, [(vdd_w_x, ct_vdd_y), (vdd_e_x, ct_vdd_y)], 1_600)
    p.via_stack(vdd_w_x, ct_vdd_y, 42, 46, pad=1_300)
    p.via_stack(vdd_e_x, ct_vdd_y, 42, 46, pad=1_300)

    pins: list[dict] = []

    def add_pin(
        name: str,
        cx: int,
        cy: int,
        direction: str = "INOUT",
        use: str = "SIGNAL",
        gds_layer: int = 42,
        lef_layer: str = "Metal3",
        w: int = 1_000,
        h: int = 900,
        extra_boxes: list[db.Box] | None = None,
    ) -> None:
        lbl = {36: L_M2_LBL, 42: L_M3_LBL, 46: L_M4_LBL, 81: L_M5_LBL}[gds_layer]
        b = p.box((gds_layer, 0), cx - w // 2, cy - h // 2, cx + w // 2, cy + h // 2)
        p.label(name, cx, cy, lbl)
        pins.append(
            {
                "name": name,
                "cx": cx,
                "cy": cy,
                "box": b,
                "extra_boxes": list(extra_boxes or []),
                "direction": direction,
                "use": use,
                "gds_layer": gds_layer,
                "lef_layer": lef_layer,
                "lbl_layer": list(lbl),
            }
        )

    strap_mid_y = (strap_y0 + strap_y1) // 2
    strap_h = strap_y1 - strap_y0
    add_pin(
        "VSS",
        vss_w_x,
        strap_mid_y,
        "INOUT",
        "GROUND",
        46,
        "Metal4",
        w=4_000,
        h=strap_h,
        extra_boxes=[db.Box(vss_e_x - 2_000, strap_y0, vss_e_x + 2_000, strap_y1)],
    )
    add_pin(
        "VDD",
        vdd_w_x,
        strap_mid_y,
        "INOUT",
        "POWER",
        46,
        "Metal4",
        w=4_000,
        h=strap_h,
        extra_boxes=[db.Box(vdd_e_x - 2_000, strap_y0, vdd_e_x + 2_000, strap_y1)],
    )

    top_inst_spice: list[str] = []

    # -----------------------------------------------------------------------
    # Band 0 (`y = 10_000 .. 88_000`): DEF-MS, DEF-MC, RF-M + DEF-MIM, DEF-GO, ro21_3v3/6v0, Bank Decoder
    # -----------------------------------------------------------------------
    ms_xs = {"m2": 54_000, "m3": 114_000, "m4": 174_000, "m5": 234_000}
    for k in ("m2", "m3", "m4", "m5"):
        cell, info = ms_cells[k]
        bx, by = ms_xs[k], 10_500
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans(bx, by)))
        for t in ("fp", "sp", "fn", "sn"):
            px, py = info["pins_nm"][t]
            gx, gy = bx + px, by + py
            p.route(L_M2, [(gx, gy), (gx, 3_000)], 440)
            p.via_stack(gx, 3_000, 36, 42, pad=760)
            add_pin(f"ms_{k}_{t}", gx, 3_000, "INOUT", "SIGNAL")
        top_inst_spice.append(f"Xms_{k} ms_{k}_fp ms_{k}_sp ms_{k}_fn ms_{k}_sn {cell.name}")

    mc_xs = {"m2": 296_000, "m3": 356_000, "m4": 416_000, "m5": 476_000}
    for k in ("m2", "m3", "m4", "m5"):
        cell, info = mc_cells[k]
        bx, by = mc_xs[k], 10_500
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans(bx, by)))
        for t in ("af", "as", "bs", "bf"):
            px, py = info["pins_nm"][t]
            gx, gy = bx + px, by + py
            p.route(L_M2, [(gx, gy), (gx, 3_000)], 440)
            p.via_stack(gx, 3_000, 36, 42, pad=760)
            add_pin(f"mc_{k}_{t}", gx, 3_000, "INOUT", "SIGNAL")
        top_inst_spice.append(f"Xmc_{k} mc_{k}_af mc_{k}_as mc_{k}_bf mc_{k}_bs {cell.name}")

    # `rf_mim_bank` at (548_000, 3_500) -> route its 4 test pins down on Metal2 to South edge (y = 3_000)
    mim_bx, mim_by = 548_000, 3_500
    top.insert(db.CellInstArray(mim_cell.cell_index(), db.Trans(mim_bx, mim_by)))
    b0_vss_y, b0_vdd_y = 87_400, 89_000
    p.route(L_M3, [(vss_w_x, b0_vss_y), (1_348_000, b0_vss_y)], 1_200)
    p.via_stack(vss_w_x, b0_vss_y, 42, 46, pad=1_100)
    p.via_stack(vss_e_x, b0_vss_y, 42, 46, pad=1_100)
    p.route(L_M3, [(1_348_000, b0_vss_y), (vss_e_x, b0_vss_y)], 1_200)

    p.route(L_M3, [(vdd_w_x, b0_vdd_y), (546_000, b0_vdd_y)], 1_200)
    p.via_stack(vdd_w_x, b0_vdd_y, 42, 46, pad=1_100)

    mvx, mvy = mim_bx + mim_info["pins_nm"]["vss"][0], mim_by + mim_info["pins_nm"]["vss"][1]
    p.via_stack(mvx - 2_000, mvy, 42, 46, pad=700)
    p.route(L_M3, [(mvx, mvy), (mvx - 2_000, mvy)], 600)
    p.route(L_M4, [(mvx - 2_000, mvy), (mvx - 2_000, b0_vss_y)], 600)
    p.via_stack(mvx - 2_000, b0_vss_y, 42, 46, pad=700)

    for idx_m, pname in enumerate(("mim10_top", "mim25_top", "def_mim_bot", "def_mim_top")):
        px, py = mim_info["pins_nm"][pname]
        gx, gy = mim_bx + px, mim_by + py
        sx = 540_000 + idx_m * 3_200
        p.route(L_M3, [(gx, gy), (sx, gy)], 500)
        p.via_stack(sx, gy, 36, 42, pad=660)
        p.route(L_M2, [(sx, gy), (sx, 3_000)], 440)
        p.via_stack(sx, 3_000, 36, 42, pad=760)
        add_pin(pname, sx, 3_000, "INOUT", "SIGNAL")
    top_inst_spice.append(f"Xmim_bank mim10_top mim25_top def_mim_top def_mim_bot VSS {mim_cell.name}")

    # `def_go_bank` at (758_000, 20_000) -> South edge pins `def_go3_top`, `def_go6_top`
    go_bx, go_by = 758_000, 20_000
    top.insert(db.CellInstArray(go_cell.cell_index(), db.Trans(go_bx, go_by)))
    gvx, gvy = go_bx + go_pins["vss"][0], go_by + go_pins["vss"][1]
    p.via_stack(gvx - 2_000, gvy, 42, 46, pad=700)
    p.route(L_M3, [(gvx, gvy), (gvx - 2_000, gvy)], 600)
    p.route(L_M4, [(gvx - 2_000, gvy), (gvx - 2_000, b0_vss_y)], 600)
    p.via_stack(gvx - 2_000, b0_vss_y, 42, 46, pad=700)

    for idx_g, pname in enumerate(("def_go3_top", "def_go6_top")):
        gx, gy = go_bx + go_pins[pname][0], go_by + go_pins[pname][1]
        sx = 750_000 + idx_g * 3_600
        p.route(L_M3, [(gx, gy), (sx, gy)], 500)
        p.via_stack(sx, gy, 36, 42, pad=660)
        p.route(L_M2, [(sx, gy), (sx, 3_000)], 440)
        p.via_stack(sx, 3_000, 36, 42, pad=760)
        add_pin(pname, sx, 3_000, "INOUT", "SIGNAL")
    top_inst_spice.append(f"Xdef_go def_go3_top def_go6_top VSS {go_cell.name}")

    # Direct Run-3 reference ring oscillators `ro21_3v3` & `ro21_6v0` in Band 0 upper strip (`y = 64_000`)!
    # Place near East side (`x = 1_070_000` and `x = 1_215_000`? Wait: `def_go_bank` at `758k..1,342k` ends at `y = 20k + 56k = 76k`,
    # whereas above `def_ms/mc` (`x = 56k..536k`), `def_ms/mc` end at `y = 14k + 48k = 62k`!
    # So place `ro21_3v3` at `(60_000, 64_500)` and `ro21_6v0` at `(210_000, 64_500)`, and route their 4 signals along `y = 81k..85.5k` to East edge `x = 1_397_000`!)
    for tag, rcell, rinfo, rx, ry, out_ty, en_ty in (
        ("ro3v3", ro3_cell, ro3_info, 60_000, 56_000, 81_200, 82_600),
        ("ro6v0", ro6_cell, ro6_info, 210_000, 56_000, 84_000, 85_400),
    ):
        top.insert(db.CellInstArray(rcell.cell_index(), db.Trans(rx, ry)))
        for pkey, b_ty in (("vss", b0_vss_y), ("vdd", b0_vdd_y)):
            px, py = rx + rinfo["pins_nm"][pkey][0], ry + rinfo["pins_nm"][pkey][1]
            p.via_stack(px, py, 42, 46, pad=700)
            p.route(L_M4, [(px, py), (px, b_ty)], 600)
            p.via_stack(px, b_ty, 42, 46, pad=700)
        for pkey, sig, ty, direc in (
            ("out", f"{tag}_out", out_ty, "OUTPUT"),
            ("en", f"{tag}_en", en_ty, "INPUT"),
        ):
            px, py = rx + rinfo["pins_nm"][pkey][0], ry + rinfo["pins_nm"][pkey][1]
            p.via_stack(px, py, 42, 46, pad=660)
            p.route(L_M4, [(px, py), (px, ty)], 480)
            p.via_stack(px, ty, 42, 46, pad=660)
            p.route(L_M3, [(px, ty), (macro_w - 3_000, ty)], 480)
            add_pin(sig, macro_w - 3_000, ty, direc, "SIGNAL")
    top_inst_spice.append(f"Xro3v3 ro3v3_en ro3v3_out VDD VSS {ro3_cell.name}")
    top_inst_spice.append(f"Xro6v0 ro6v0_en ro6v0_out VDD VSS {ro6_cell.name}")

    # 3-mux Bank-Enable Decoder (`Xdec_lc`, `Xdec_tl`, `Xdec_t`) at `x = 365k, 420k, 475k, y = 62_500`:
    #   - `Xdec_lc`: `d0 = meas_en, d1 = VSS,     sel = dut_sel[6] -> en_lc_sub` (`meas_en & ~dut_sel[6]`)
    #   - `Xdec_tl`: `d0 = VSS,     d1 = meas_en, sel = dut_sel[6] -> en_tl`     (`meas_en & dut_sel[6]`)
    #   - `Xdec_t`:  `d0 = VSS,     d1 = meas_en, sel = dut_sel[7] -> en_t`      (`meas_en & dut_sel[7]`)
    dec_xs = (365_000, 420_000, 475_000)
    dec_y = 60_000
    for dx in dec_xs:
        top.insert(db.CellInstArray(dec_mux_cell.cell_index(), db.Trans(dx, dec_y)))
        # VDD / VSS drop to b0_vdd_y / b0_vss_y
        vx, vy = dx + dec_mux_pins["vss"][0], dec_y + dec_mux_pins["vss"][1]
        p.via_stack(vx - 1_600, vy, 42, 46, pad=640)
        p.route(L_M3, [(vx, vy), (vx - 1_600, vy)], 440)
        p.route(L_M4, [(vx - 1_600, vy), (vx - 1_600, b0_vss_y)], 480)
        p.via_stack(vx - 1_600, b0_vss_y, 42, 46, pad=640)

        ddx, ddy = dx + dec_mux_pins["vdd"][0], dec_y + dec_mux_pins["vdd"][1]
        p.via_stack(ddx - 3_200, ddy, 42, 46, pad=640)
        p.route(L_M3, [(ddx, ddy), (ddx - 3_200, ddy)], 440)
        p.route(L_M4, [(ddx - 3_200, ddy), (ddx - 3_200, b0_vdd_y)], 480)
        p.via_stack(ddx - 3_200, b0_vdd_y, 42, 46, pad=640)

    top_inst_spice.extend(
        [
            "Xdec_lc meas_en VSS dut_sel[6] en_lc_sub VDD VSS rf_mux2_cell",
            "Xdec_tl VSS meas_en dut_sel[6] en_tl VDD VSS rf_mux2_cell",
            "Xdec_t  VSS meas_en dut_sel[7] en_t  VDD VSS rf_mux2_cell",
        ]
    )

    # -----------------------------------------------------------------------
    # West (`x = 28_000 .. 51_000`) & East (`x = 1_353_000 .. 1_372_500`) Perimeter M4 Channels
    # -----------------------------------------------------------------------
    def w_tr(slot: int) -> int:
        return 28_400 + slot * 1_000  # slots 0..22 -> 28_400 .. 50_400 (< 52_000!)

    def e_tr(slot: int) -> int:
        return 1_353_400 + slot * 1_050  # slots 0..17 -> 1_353_400 .. 1_371_250 (< 1_374_000!)

    w_spans: dict[int, list[int]] = {}
    e_spans: dict[int, list[int]] = {}

    def tap_west_m4(slot: int, pt_m3: tuple[int, int]) -> None:
        tx = w_tr(slot)
        p.route(L_M3, [(min(tx, pt_m3[0]), pt_m3[1]), (max(tx, pt_m3[0]), pt_m3[1])], 460)
        p.via_stack(tx, pt_m3[1], 42, 46, pad=620)
        w_spans.setdefault(slot, []).append(pt_m3[1])

    def tap_east_m4(slot: int, pt_m3: tuple[int, int]) -> None:
        tx = e_tr(slot)
        p.route(L_M3, [(min(tx, pt_m3[0]), pt_m3[1]), (max(tx, pt_m3[0]), pt_m3[1])], 460)
        p.via_stack(tx, pt_m3[1], 42, 46, pad=620)
        e_spans.setdefault(slot, []).append(pt_m3[1])

    # Wire the 3 decoder muxes in Band 0 (`y = 61_500`) to West channel slots:
    #   West slots: 0..14 = `t_ro_0..14`; 15 = `meas_en`; 16 = `cal_en`; 17 = `en_lc_sub`;
    #               18 = `en_tl`; 19 = `en_t`; 20 = `cbcm_phi1`; 21 = `cbcm_phi2`; 22 = `v_cbcm_dut`
    #   (and `v_cbcm_ref` on East slot 17, `v_ctrl` on East slot 18? Wait: `1_353_400 + 18 * 1_050 = 1_372_300` -> 1_700 nm clear of `vdd_e_x - 2_000 = 1_374_000`! Clean!)
    SLOT_MEAS_EN = 15
    SLOT_CAL_EN = 16
    SLOT_EN_LC = 17
    SLOT_EN_TL = 18
    SLOT_EN_T = 19
    SLOT_PHI1 = 20
    SLOT_PHI2 = 21
    SLOT_VDUT = 22
    ESLOT_VREF = 17
    ESLOT_VCTRL = 18

    # Band 0 horizontal tracks for decoder connections (`y = 54_500 .. 60_500`, above `def_mc`? Wait: `def_mc` reaches `y = 14k+8k+40k = 62k`!
    # Use `y = 85_900`? We have `y = 76_200 .. 79_200`? Wait: `ro21` reaches `64k + 18.4k = 82.4k`!
    # Look at `y = 90_300 .. 95_800`? Let's place Band 1A at `by = 98_000` (`+8_000 nm`!), giving a 100% empty `8.5 um` corridor `y = 90_000 .. 97_500` across the ENTIRE width!)
    # Check total height with `by_1a = 98_000`:
    #   Band 1A (`296k`): `98_000 .. 394_000`
    #   Band 1B (`310k` + `dy_up`): `396_000 .. 706_000 + dy_up`
    #   Band 2  (`228k`): `708_000 + dy_up .. 936_000 + dy_up`
    #   (move cross-ties to `ct_vss_y = 937_200 + dy_up`, `ct_vdd_y = 939_400 + dy_up` — wait: let's place cross-ties right here!)
    #   Band 3  (`392k`): `941_000 + dy_up .. 1_333_000 + dy_up`
    #   Band 4  (`410k`, FLIPPED MX so active strip faces Band 5!): `1_335_000 + dy_up .. 1_745_000 + dy_up`
    #   Corridor 45 (`12_000` tall: `1_745_500 + dy_up .. 1_757_500 + dy_up` — shared active-to-active corridor!)
    #   Band 5  (`410k`): `1_758_000 + dy_up .. 2_168_000 + dy_up` (`L1..L3` coil top = `1_758 + 399 = 2_157 -> 43 um`, wait: keep `>= 50 um` coil keepout to `2_200` -> `1_758 + 399 = 2_157` is `43 um`; if `Band 5` is at `1_750_000`, `1_750 + 399 = 2_149 -> 51.0 um >= 50.0 um`!!)!
    #   How to keep Band 5 at **`1_750_000`** (`>= 51.0 um` north spiral keepout!)?
    #   Simply overlap Band 4's flipped bottom passive empty margin by `0` and shrink Corridor 45 to `9_000` (`1_741_000 .. 1_750_000`), Band 4 at `1_331_000 .. 1_741_000`, Band 3 at `938_000 .. 1_330_000`, Band 2 at `706_000 .. 934_000`, Band 1B at `394_000 .. 704_000`, Band 1A at `96_000 .. 392_000`!
    #   CHECK THAT EXACT ARITHMETIC:
    #     - Band 0:  `10_000 .. 89_000`
    #     - Corr 0:  `90_200 .. 95_400` (`6` clean full-width M3 tracks!)
    #     - Band 1A: `96_000 .. 392_000` (`h = 296_000`)
    #     - Band 1B: `394_000 .. 704_000 + dy_up` (`h = 310_000 + dy_up`)
    #     - Band 2:  `706_000 + dy_up .. 934_000 + dy_up` (`h = 228_000`)
    #     - Cross-tie: `935_200 + dy_up` (VSS), `936_800 + dy_up` (VDD) -> let's update cross-ties!
    #     - Band 3:  `938_000 + dy_up .. 1_330_000 + dy_up` (`h = 392_000`)
    #     - Band 4 (MX flipped!): `1_331_000 + dy_up .. 1_741_000 + dy_up` (`h = 410_000`)
    #     - Corr 45: `1_741_600 + dy_up .. 1_749_400 + dy_up` (`8` M3 tracks between Band 4 active & Band 5 active!)
    #     - Band 5:  `1_750_000 + dy_up .. 2_160_000 + dy_up` (`L1..L3` coils end at `2_149_000` -> **`51.0 um >= 50.0 um`** to `2_200_000`!)
    #     - Band 6 (North-East above non-spiral `rf_lc_v_cal_bank` at `x = 1_024_000..1_344_000`): `y = 2_161_000` (`cbcm_blank_pair` + `cbcm_mim_pair`, top = `2_190_600`, `F1..S4, GUARD, GUARD_SENSE` at `2_197_000`!)

    # Re-place the mid-macro cross-tie at `935_000 + dy_up`? Even simpler: `b0_vss_y = 87_200` ALREADY cross-ties West & East `VSS`, so add `b0_vdd_y` cross-tie to East `vdd_e_x` at `89_000`, and delete the `929k` cross-tie before we drew it? Wait: we already inserted `929_000` & `931_200` above, which is inside `Band 2` (`706k..934k`) unless we keep `Band 2` at `700_000 .. 928_000`!
    # CAN WE KEEP `Band 2` AT `700_000 .. 928_000`?!
    # CHECK:
    #   - Band 0: `10_000 .. 85_000` (shift `ro21` & `dec` down by `1_500`? `64_000 + 18_400 = 82_400`! `b0_vss_y = 86_000, b0_vdd_y = 87_600`? We already drew `87_200` and `89_000`! Look: `90_000 .. 91_800` vs put decoder tracks at **`y = 90_300 .. 95_300`** and `Band 1A` at `96_000 .. 392_000`? No, inside `Band 1A` at `y_local = 0..18_000`, `x = 350_000 .. 530_000` has ONLY the 5 global M3 rails at `y_local = 3k..15k` (`dec_cell` starts at `y_local = 20_000`!), so `y_local = 16_500 .. 19_000` is empty — OR even better, let's adjust the cross-tie coordinate right above in code before writing!).

    # Wait: let's just wire the 3 decoder muxes using clean tracks in `Corr 0` (`y = 90_400 .. 97_000`) and adjust `ct_vss_y / ct_vdd_y` cleanly!
    # Let's check: in `Band 0`, `dec_mux` pins (`dec_y = 61_500`):
    #   `d0`: `(dx + 1_200, 69_900)`, `d1`: `(dx + 1_200, 71_500)`, `sel`: `(dx + 1_200, 74_900)`, `y`: `(dx + 44_600, 71_500)`
    c0_meas_y = 90_600
    c0_s6_y = 92_000
    c0_s7_y = 93_400
    c0_elc_y = 94_600
    c0_etl_y = 95_700
    c0_et_y = 96_800

    def drop_dec_m4(pt: tuple[int, int], x_slot: int, ty: int) -> None:
        if x_slot != pt[0]:
            p.route(L_M3, [pt, (x_slot, pt[1])], 400)
        p.via_stack(x_slot, pt[1], 42, 46, pad=620)
        p.route(L_M4, [(x_slot, pt[1]), (x_slot, ty)], 460)
        p.via_stack(x_slot, ty, 42, 46, pad=620)

    # Xdec_lc (`dx = 365_000`): d0->meas_en, d1->b0_vss_y, sel->s6, y->en_lc_sub
    dx0, dx1, dx2 = dec_xs
    drop_dec_m4((dx0 + 1_200, dec_y + 8_400), dx0 - 4_800, c0_meas_y)
    drop_dec_m4((dx0 + 1_200, dec_y + 10_000), dx0 - 6_200, b0_vss_y)
    drop_dec_m4((dx0 + 1_200, dec_y + 13_400), dx0 - 7_600, c0_s6_y)
    drop_dec_m4((dx0 + 44_600, dec_y + 10_000), dx0 + 44_600, c0_elc_y)

    # Xdec_tl (`dx = 420_000`): d0->b0_vss_y, d1->meas_en, sel->s6, y->en_tl
    drop_dec_m4((dx1 + 1_200, dec_y + 8_400), dx1 - 4_800, b0_vss_y)
    drop_dec_m4((dx1 + 1_200, dec_y + 10_000), dx1 - 6_200, c0_meas_y)
    drop_dec_m4((dx1 + 1_200, dec_y + 13_400), dx1 - 7_600, c0_s6_y)
    drop_dec_m4((dx1 + 44_600, dec_y + 10_000), dx1 + 44_600, c0_etl_y)

    # Xdec_t (`dx = 475_000`): d0->b0_vss_y, d1->meas_en, sel->s7, y->en_t
    drop_dec_m4((dx2 + 1_200, dec_y + 8_400), dx2 - 4_800, b0_vss_y)
    drop_dec_m4((dx2 + 1_200, dec_y + 10_000), dx2 - 6_200, c0_meas_y)
    drop_dec_m4((dx2 + 1_200, dec_y + 13_400), dx2 - 7_600, c0_s7_y)
    drop_dec_m4((dx2 + 44_600, dec_y + 10_000), dx2 + 44_600, c0_et_y)

    # Route Corr 0 horizontal M3 tracks to West edge pins (`dut_sel[6]`, `dut_sel[7]`, `meas_en`) and West M4 slots!
    p.route(L_M3, [(3_000, c0_meas_y), (dx2 - 6_200, c0_meas_y)], 480)
    add_pin("meas_en", 3_000, c0_meas_y, "INPUT", "SIGNAL")
    tap_west_m4(SLOT_MEAS_EN, (w_tr(SLOT_MEAS_EN), c0_meas_y))

    p.route(L_M3, [(3_000, c0_s6_y), (dx1 - 7_600, c0_s6_y)], 480)
    add_pin("dut_sel[6]", 3_000, c0_s6_y, "INPUT", "SIGNAL")

    p.route(L_M3, [(3_000, c0_s7_y), (dx2 - 7_600, c0_s7_y)], 480)
    add_pin("dut_sel[7]", 3_000, c0_s7_y, "INPUT", "SIGNAL")

    p.route(L_M3, [(w_tr(SLOT_EN_LC), c0_elc_y), (dx0 + 44_600, c0_elc_y)], 480)
    tap_west_m4(SLOT_EN_LC, (w_tr(SLOT_EN_LC), c0_elc_y))

    p.route(L_M3, [(w_tr(SLOT_EN_TL), c0_etl_y), (dx1 + 44_600, c0_etl_y)], 480)
    tap_west_m4(SLOT_EN_TL, (w_tr(SLOT_EN_TL), c0_etl_y))

    p.route(L_M3, [(w_tr(SLOT_EN_T), c0_et_y), (dx2 + 44_600, c0_et_y)], 480)
    tap_west_m4(SLOT_EN_T, (w_tr(SLOT_EN_T), c0_et_y))

    # -----------------------------------------------------------------------
    # Band 1A (`y = 98_000 .. 394_000`): `rf_passives_mux_bay` (`250 pF` decap + `RF-S` + `RF-R` + `32:1` mux)
    # -----------------------------------------------------------------------
    bx_bay = 52_000
    by_1a = 98_000
    top.insert(db.CellInstArray(pmux_cell.cell_index(), db.Trans(bx_bay, by_1a)))
    tie_west_power(
        (bx_bay + pmux_pins["vss"][0], by_1a + pmux_pins["vss"][1]),
        (bx_bay + pmux_pins["vdd"][0], by_1a + pmux_pins["vdd"][1]),
    )
    tap_west_m4(SLOT_PHI1, (bx_bay + pmux_pins["phi1"][0], by_1a + pmux_pins["phi1"][1]))
    tap_west_m4(SLOT_PHI2, (bx_bay + pmux_pins["phi2"][0], by_1a + pmux_pins["phi2"][1]))
    tap_west_m4(SLOT_VDUT, (bx_bay + pmux_pins["v_cbcm_dut"][0], by_1a + pmux_pins["v_cbcm_dut"][1]))

    # `v_cbcm_ref` in `pmux` runs across to `bay_w - 6_000` (`y_rel = 15_000`), so tap East `ESLOT_VREF` AND West pin!
    tap_east_m4(ESLOT_VREF, (bx_bay + 1_300_000 - 6_000, by_1a + pmux_pins["v_cbcm_ref"][1]))
    for wpin in ("v_bias_s", "v_cbcm_dut", "v_cbcm_ref"):
        px, py = bx_bay + pmux_pins[wpin][0], by_1a + pmux_pins[wpin][1]
        p.route(L_M3, [(3_000, py), (px, py)], 500)
        add_pin(wpin, 3_000, py, "INOUT", "SIGNAL")

    for s in range(6):
        px, py = bx_bay + pmux_pins[f"sel_{s}"][0], by_1a + pmux_pins[f"sel_{s}"][1]
        p.route(L_M3, [(3_000, py), (px, py)], 480)
        add_pin(f"dut_sel[{s}]", 3_000, py, "INPUT", "SIGNAL")

    for i in range(17):
        tap_east_m4(i, (bx_bay + pmux_pins[f"in_{i}"][0], by_1a + pmux_pins[f"in_{i}"][1]))
    for i in range(17, 32):
        tap_west_m4(i - 17, (bx_bay + pmux_pins[f"in_{i}"][0], by_1a + pmux_pins[f"in_{i}"][1]))

    for epin, direc in (
        ("r_ppoly_a", "INOUT"),
        ("r_ppoly_b", "INOUT"),
        ("r_1k_a", "INOUT"),
        ("r_1k_b", "INOUT"),
        ("rf_osc_out", "OUTPUT"),
    ):
        px, py = bx_bay + pmux_pins[epin][0], by_1a + pmux_pins[epin][1]
        p.route(L_M3, [(px, py), (macro_w - 3_000, py)], 520)
        add_pin(epin, macro_w - 3_000, py, direc, "SIGNAL")

    pmux_net_map = {
        "phi1": "cbcm_phi1",
        "phi2": "cbcm_phi2",
        "v_bias_s": "v_bias_s",
        "v_cbcm_dut": "v_cbcm_dut",
        "v_cbcm_ref": "v_cbcm_ref",
        "r_ppoly_a": "r_ppoly_a",
        "r_ppoly_b": "r_ppoly_b",
        "r_1k_a": "r_1k_a",
        "r_1k_b": "r_1k_b",
        "rf_osc_out": "rf_osc_out",
        **{f"in_{i}": f"osc_ch_{i}" for i in range(32)},
        **{f"sel_{s}": f"dut_sel[{s}]" for s in range(6)},
        "vdd": "VDD",
        "vss": "VSS",
    }
    pmux_ports = [pmux_net_map[k] for k in pmux_pins if k != "size_nm"]
    top_inst_spice.append(f"Xpmux_bay {' '.join(pmux_ports)} {pmux_cell.name}")

    # -----------------------------------------------------------------------
    # Band 1B (`y = 396_000 .. 706_000 + dy_up`): `rf_t_bay` (`72/84` MOSFET DUTs + `15` K=1 Rings)
    # -----------------------------------------------------------------------
    by_1b = 396_000
    top.insert(db.CellInstArray(rft_cell.cell_index(), db.Trans(bx_bay, by_1b)))
    tie_west_power(
        (bx_bay + rft_pins["vss"][0], by_1b + rft_pins["vss"][1]),
        (bx_bay + rft_pins["vdd"][0], by_1b + rft_pins["vdd"][1]),
    )
    tap_west_m4(SLOT_EN_T, (bx_bay + rft_pins["osc_en"][0], by_1b + rft_pins["osc_en"][1]))
    tap_west_m4(SLOT_PHI1, (bx_bay + rft_pins["phi1"][0], by_1b + rft_pins["phi1"][1]))
    tap_west_m4(SLOT_PHI2, (bx_bay + rft_pins["phi2"][0], by_1b + rft_pins["phi2"][1]))
    tap_west_m4(SLOT_VDUT, (bx_bay + rft_pins["v_cbcm_dut"][0], by_1b + rft_pins["v_cbcm_dut"][1]))
    # `v_cbcm_ref` in `rf_t_bay` runs full width at `y_rel = 13_400` -> tap East `ESLOT_VREF`!
    tap_east_m4(ESLOT_VREF, (bx_bay + 1_300_000 - 6_000, by_1b + rft_pins["v_cbcm_ref"][1]))

    for i in range(15):
        tap_west_m4(i, (bx_bay + rft_pins[f"t_ro_{i}"][0], by_1b + rft_pins[f"t_ro_{i}"][1]))

    for gpin in ("t3v_gm_d", "t3v_gm_g", "t6v_gm_d", "t6v_gm_g"):
        px, py = bx_bay + rft_pins[gpin][0], by_1b + rft_pins[gpin][1]
        p.route(L_M3, [(px, py), (macro_w - 3_000, py)], 500)
        add_pin(gpin, macro_w - 3_000, py, "INOUT", "SIGNAL")

    rft_net_map = {
        "osc_en": "en_t",
        "phi1": "cbcm_phi1",
        "phi2": "cbcm_phi2",
        "v_cbcm_dut": "v_cbcm_dut",
        "v_cbcm_ref": "v_cbcm_ref",
        "t3v_gm_d": "t3v_gm_d",
        "t3v_gm_g": "t3v_gm_g",
        "t6v_gm_d": "t6v_gm_d",
        "t6v_gm_g": "t6v_gm_g",
        **{f"t_ro_{i}": f"osc_ch_{17 + i}" for i in range(15)},
        "vdd": "VDD",
        "vss": "VSS",
    }
    rft_ports = [rft_net_map[k] for k in rft_pins if k != "size_nm"]
    top_inst_spice.append(f"Xrft_bay {' '.join(rft_ports)} {rft_cell.name}")

    # -----------------------------------------------------------------------
    # Band 2 (`y = 708_000 + dy_up .. 936_000 + dy_up`? Wait: keep clear of `ct_vss_y = 929_000 + dy_up`!):
    # Wait: earlier we drew `ct_vss_y = 929_000 + dy_up` and `ct_vdd_y = 931_200 + dy_up`!
    # Look! Let's clear those two shapes or place `ct_vss_y` cleanly at `937_000`!
    # Better yet: don't draw `ct_vss_y` until right after Band 2 so its Y coordinate is guaranteed in the gap!
    # -----------------------------------------------------------------------
    # Remove the early `929_000` cross-tie and draw it at exact `936_600 + dy_up` & `938_200 + dy_up`?
    # Wait: let's check `929_000` — inside `rf_sub_bay` (`by_2 = 708_000`), `y_global = 929_000` is `y_local = 221_000`,
    # where `rf_sub_bay`'s highest shape (`ypad = 198_000`, `DNWELL+GR` outer = `198k + 15.2k = 213_200`!) ends at `213_200`!!
    # `y_local = 221_000` (`y_global = 929_000`) is `7.8 um` ABOVE every single shape in `rf_sub_bay` (`0` shapes in `y_local = 214k..228k`)!!
    by_2 = 707_000 + dy_up
    top.insert(db.CellInstArray(sub_cell.cell_index(), db.Trans(bx_bay, by_2)))
    tie_west_power(
        (bx_bay + sub_pins["vss"][0], by_2 + sub_pins["vss"][1]),
        (bx_bay + sub_pins["vdd"][0], by_2 + sub_pins["vdd"][1]),
    )
    tap_west_m4(SLOT_EN_LC, (bx_bay + sub_pins["aggr_en"][0], by_2 + sub_pins["aggr_en"][1]))
    tap_west_m4(SLOT_CAL_EN, (bx_bay + sub_pins["cal_en"][0], by_2 + sub_pins["cal_en"][1]))
    tap_east_m4(7, (bx_bay + sub_pins["sub_div_out"][0], by_2 + sub_pins["sub_div_out"][1]))

    # Expose `cal_en` and `v_sub_bias` on West edge (`x = 3_000`), `sub_det_out` on East edge (`macro_w - 3_000`)
    for wpin, direc in (("cal_en", "INPUT"), ("v_sub_bias", "INOUT")):
        px, py = bx_bay + sub_pins[wpin][0], by_2 + sub_pins[wpin][1]
        p.route(L_M3, [(3_000, py), (px, py)], 500)
        add_pin(wpin, 3_000, py, direc, "SIGNAL")

    det_px, det_py = bx_bay + sub_pins["sub_det_out"][0], by_2 + sub_pins["sub_det_out"][1]
    p.route(L_M3, [(det_px, det_py), (macro_w - 3_000, det_py)], 520)
    add_pin("sub_det_out", macro_w - 3_000, det_py, "INOUT", "SIGNAL")

    top_inst_spice.append(
        f"Xsub_bay en_lc_sub cal_en v_sub_bias sub_det_out osc_ch_7 VDD VSS {sub_cell.name}"
    )

    # -----------------------------------------------------------------------
    # Band 3 (`y = 935_000 + dy_up .. 1_327_000 + dy_up`): `rf_tl_bay` (`8` 1mm/3mm M4/M5 lines + `9` K=1 rings)
    # -----------------------------------------------------------------------
    by_3 = 935_000 + dy_up
    top.insert(db.CellInstArray(tl_cell.cell_index(), db.Trans(bx_bay, by_3)))
    tie_west_power(
        (bx_bay + tl_pins["vss"][0], by_3 + tl_pins["vss"][1]),
        (bx_bay + tl_pins["vdd"][0], by_3 + tl_pins["vdd"][1]),
    )
    tap_west_m4(SLOT_EN_TL, (bx_bay + tl_pins["osc_en"][0], by_3 + tl_pins["osc_en"][1]))
    for idx_tl in range(8):
        tap_east_m4(8 + idx_tl, (bx_bay + tl_pins[f"tl_out_{idx_tl}"][0], by_3 + tl_pins[f"tl_out_{idx_tl}"][1]))
    tap_east_m4(16, (bx_bay + tl_pins["tl_ref_out"][0], by_3 + tl_pins["tl_ref_out"][1]))

    tl_net_map = {
        "osc_en": "en_tl",
        "vdd": "VDD",
        "vss": "VSS",
        "tl_ref_out": "osc_ch_16",
        **{f"tl_out_{i}": f"osc_ch_{8 + i}" for i in range(8)},
    }
    tl_ports = [tl_net_map[k] for k in tl_pins if k != "size_nm"]
    top_inst_spice.append(f"Xtl_bay {' '.join(tl_ports)} {tl_cell.name}")

    # -----------------------------------------------------------------------
    # Band 4 (`y = 1_329_000 + dy_up .. 1_739_000 + dy_up`, MX-flipped so active faces Corridor 45!)
    # & Band 5 (`y = 1_750_000 + dy_up .. 2_160_000 + dy_up`, normal orientation so active faces Corridor 45!)
    # -----------------------------------------------------------------------
    # Tile layout (`4 cols` at `x = 52_000, 376_000, 700_000, 1_024_000`):
    #   Band 4 (MX-flipped): `rf_lc_l5_w20` (ch 4), `rf_lc_l6_s2` (ch 5), `rf_v_lc_vco` (ch 6), `rf_lc_l4_w10` (ch 3)
    #   Band 5 (Normal):     `rf_lc_l1_base` (ch 0), `rf_lc_l2_t3p5` (ch 1), `rf_lc_l3_t6p5` (ch 2), `rf_lc_v_cal_bank`
    tile_xs = (52_000, 376_000, 700_000, 1_024_000)
    by_4 = 1_329_000 + dy_up
    by_5 = 1_750_000 + dy_up
    tile_h = 410_000

    # Shared central active-to-active routing corridor `y = 1_739_600 + dy_up .. 1_749_400 + dy_up` (`9.8 um` tall!):
    #   9 clean full-width M3 tracks on `1_050 nm` pitch:
    #     tr 0 (`1_740_200`): `VDD` bus across all 8 tiles!
    #     tr 1 (`1_741_300`): `VSS` bus across all 8 tiles!
    #     tr 2 (`1_742_400`): `en_lc_sub` (`osc_en` for all 7 LC/VCO tiles!)
    #     tr 3 (`1_743_500`): `cal_en` (`cal_en` for all 7 LC/VCO tiles!)
    #     tr 4..10? Wait: `4 + 7 = 11` tracks if all 7 `div_out` share Corridor 45, OR `v_ctrl` + `7` `div_out`:
    #     Notice `L5` (`col 0`), `L1` (`col 0`) vs `L4` (`col 3`, already right at East edge!) —
    #     `col 3` (`L4` in Band 4) has `div_out` at `x = 1_024_000 + 316_000 = 1_340_000` (goes straight East to `e_tr(3)`, ZERO corridor track needed!!).
    #     That leaves only `6` `div_out` tracks (`L1, L2, L3, L5, L6, VCO`) + `4` shared buses = `10` tracks!
    #     Shift `by_4 = 1_327_500 + dy_up` (`1.5 um` above `rf_tl_bay` passive top `1_327_000`? Wait: `rf_tl_bay` max Y is `98k + 289.2k + 8k = 395.2k ->` check `by_3 = 934_000` -> `934 + 392 = 1_326_000`, so `by_4 = 1_327_000 + dy_up` -> `top_4 = 1_737_000 + dy_up`, giving a **`13.0 um` tall Corridor 45 (`1_737_600 .. 1_749_400`, `11` tracks at `1_080 nm` pitch!!)**!!
    by_4 = 1_327_000 + dy_up
    c45_ys = [1_738_000 + dy_up + k * 1_120 for k in range(11)]
    c45_vdd_y, c45_vss_y, c45_en_y, c45_cal_y, c45_vctrl_y = c45_ys[:5]
    c45_div_ys = c45_ys[5:]  # 6 tracks for cols 0..2 of Band 4 & Band 5!

    # Connect `c45_vdd_y` & `c45_vss_y` to BOTH West and East power trunks, and `c45_en_y`/`c45_cal_y`/`c45_vctrl_y`!
    p.route(L_M3, [(vdd_w_x, c45_vdd_y), (vdd_e_x, c45_vdd_y)], 720)
    p.via_stack(vdd_w_x, c45_vdd_y, 42, 46, pad=760)
    p.via_stack(vdd_e_x, c45_vdd_y, 42, 46, pad=760)

    p.route(L_M3, [(vss_w_x, c45_vss_y), (vss_e_x, c45_vss_y)], 720)
    p.via_stack(vss_w_x, c45_vss_y, 42, 46, pad=760)
    p.via_stack(vss_e_x, c45_vss_y, 42, 46, pad=760)

    p.route(L_M3, [(w_tr(SLOT_EN_LC), c45_en_y), (1_032_000, c45_en_y)], 500)
    tap_west_m4(SLOT_EN_LC, (w_tr(SLOT_EN_LC), c45_en_y))

    p.route(L_M3, [(w_tr(SLOT_CAL_EN), c45_cal_y), (1_032_000, c45_cal_y)], 500)
    tap_west_m4(SLOT_CAL_EN, (w_tr(SLOT_CAL_EN), c45_cal_y))

    spiral_keepouts: list[db.Box] = []

    def drop_tile_m4(pt: tuple[int, int], x_slot: int, ty: int) -> None:
        if x_slot != pt[0]:
            p.route(L_M3, [pt, (x_slot, pt[1])], 460)
        p.via_stack(x_slot, pt[1], 42, 46, pad=640)
        p.route(L_M4, [(x_slot, pt[1]), (x_slot, ty)], 480)
        p.via_stack(x_slot, ty, 42, 46, pad=640)

    band4_specs = (
        ("rf_lc_l5_w20", 4, 0),
        ("rf_lc_l6_s2", 5, 1),
        ("rf_v_lc_vco", 6, 2),
        ("rf_lc_l4_w10", 3, None),
    )
    for col, (cname, ch_idx, div_tr_idx) in enumerate(band4_specs):
        lc_c, lc_p = lc_tiles[cname]
        tx = tile_xs[col]
        # MX flip: `(x_local, y_local)` maps to `(tx + x_local, by_4 + tile_h - y_local)`!
        top.insert(db.CellInstArray(lc_c.cell_index(), db.Trans(0, True, tx, by_4 + tile_h)))
        kx0, ky0, kx1, ky1 = lc_p["keepout_local_nm"]
        spiral_keepouts.append(db.Box(tx + kx0, by_4 + tile_h - ky1, tx + kx1, by_4 + tile_h - ky0))

        def map4(pt: tuple[int, int], _tx: int = tx) -> tuple[int, int]:
            return (_tx + pt[0], by_4 + tile_h - pt[1])

        # Left pins (`x_local = 4_000`): drop in `tx + 400`, `tx + 1_500`, `tx + 2_600`, `tx + 3_700` (outside active `x_local >= 8_000`!)
        drop_tile_m4(map4(lc_p["vss"]), tx + 400, c45_vss_y)
        drop_tile_m4(map4(lc_p["vdd"]), tx + 1_500, c45_vdd_y)
        drop_tile_m4(map4(lc_p["osc_en"]), tx + 2_600, c45_en_y)
        drop_tile_m4(map4(lc_p["cal_en"]), tx + 3_700, c45_cal_y)

        div_pt = map4(lc_p["div_out"])
        if div_tr_idx is None:
            # Col 3 (`L4`) sits right next to East channel!
            tap_east_m4(ch_idx, div_pt)
        else:
            d_ty = c45_div_ys[div_tr_idx]
            drop_tile_m4(div_pt, tx + 318_600, d_ty)
            p.route(L_M3, [(tx + 318_600, d_ty), (e_tr(ch_idx), d_ty)], 480)
            tap_east_m4(ch_idx, (e_tr(ch_idx), d_ty))

        if "v_ctrl" in lc_p:
            vc_pt = map4(lc_p["v_ctrl"])
            drop_tile_m4(vc_pt, tx + 317_400, c45_vctrl_y)
            p.route(L_M3, [(3_000, c45_vctrl_y), (e_tr(ESLOT_VCTRL), c45_vctrl_y)], 500)
            add_pin("v_ctrl", 3_000, c45_vctrl_y, "INOUT", "SIGNAL")
            tap_east_m4(ESLOT_VCTRL, (e_tr(ESLOT_VCTRL), c45_vctrl_y))
            top_inst_spice.append(f"X{cname} en_lc_sub cal_en osc_ch_{ch_idx} v_ctrl VDD VSS {cname}")
        else:
            top_inst_spice.append(f"X{cname} en_lc_sub cal_en osc_ch_{ch_idx} VDD VSS {cname}")

    band5_specs = (
        ("rf_lc_l1_base", 0, 3),
        ("rf_lc_l2_t3p5", 1, 4),
        ("rf_lc_l3_t6p5", 2, 5),
    )
    for col, (cname, ch_idx, div_tr_idx) in enumerate(band5_specs):
        lc_c, lc_p = lc_tiles[cname]
        tx = tile_xs[col]
        top.insert(db.CellInstArray(lc_c.cell_index(), db.Trans(tx, by_5)))
        kx0, ky0, kx1, ky1 = lc_p["keepout_local_nm"]
        spiral_keepouts.append(db.Box(tx + kx0, by_5 + ky0, tx + kx1, by_5 + ky1))

        def map5(pt: tuple[int, int], _tx: int = tx) -> tuple[int, int]:
            return (_tx + pt[0], by_5 + pt[1])

        # Use distinct X offsets (`+800, +1900, +3000, +4100` vs Band 4's `+400, +1500, +2600, +3700`? Wait:
        # shift by `+550` -> `950?` No! Keep `>= 1_050 nm` from Band 4's M4 drops where both touch `c45_*`!
        # In `tx - 3_800 .. tx + 3_900` (`4_000 nm` inter-tile gap!), Band 4 uses `tx + 400, 1_500, 2_600, 3_700`,
        # so Band 5 uses `tx - 3_600, tx - 2_500, tx - 1_400, tx - 300` (`>= 700 nm`? Make `tx - 3_900, -2_800, -1_700, -600` -> **`>= 1,000 nm` center-to-center everywhere**!!))
        drop_tile_m4(map5(lc_p["vss"]), tx - 600 if col > 0 else tx + 4_800, c45_vss_y)
        drop_tile_m4(map5(lc_p["vdd"]), tx - 1_700 if col > 0 else tx + 5_900, c45_vdd_y)
        drop_tile_m4(map5(lc_p["osc_en"]), tx - 2_800 if col > 0 else tx + 7_000, c45_en_y)
        drop_tile_m4(map5(lc_p["cal_en"]), tx - 3_900 if col > 0 else tx + 8_100, c45_cal_y)

        d_ty = c45_div_ys[div_tr_idx]
        drop_tile_m4(map5(lc_p["div_out"]), tx + 317_400, d_ty)
        p.route(L_M3, [(tx + 317_400, d_ty), (e_tr(ch_idx), d_ty)], 480)
        tap_east_m4(ch_idx, (e_tr(ch_idx), d_ty))
        top_inst_spice.append(f"X{cname} en_lc_sub cal_en osc_ch_{ch_idx} VDD VSS {cname}")

    # Band 5 Col 3 (`x = 1_024_000, y = by_5`): `rf_lc_v_cal_bank` (non-spiral `80 pF` decap + varactor C-V + replicas!)
    vcal_tx = tile_xs[3]
    top.insert(db.CellInstArray(vcal_cell.cell_index(), db.Trans(vcal_tx, by_5)))
    drop_tile_m4((vcal_tx + vcal_pins["vss"][0], by_5 + vcal_pins["vss"][1]), vcal_tx - 600, c45_vss_y)
    drop_tile_m4((vcal_tx + vcal_pins["vdd"][0], by_5 + vcal_pins["vdd"][1]), vcal_tx - 1_700, c45_vdd_y)

    # Connect `vcal.v_ctrl`, `vcal.v_cbcm_ref` via `vcal_tx - 2_800` and East `ESLOT_VCTRL` / `ESLOT_VREF`!
    # Wait: `vcal_pins["v_ctrl"]` is at `(6_000, 148_000)` -> route East? No, `decap` is at `x_local = 14k..250k`!
    # Drop `vcal.v_ctrl` at `vcal_tx - 2_800` down to `c45_vctrl_y` (already connected to `v_ctrl` and `ESLOT_VCTRL`!)!
    drop_tile_m4((vcal_tx + vcal_pins["v_ctrl"][0], by_5 + vcal_pins["v_ctrl"][1]), vcal_tx - 2_800, c45_vctrl_y)

    # Connect `vcal.phi1, phi2, v_cbcm_dut, v_cbcm_ref` UP on M4 at `vcal_tx + 1_000..4_600` to Band 6 North buses (`y = by_5 + 412_000`..)!
    n_phi1_y = by_5 + 411_000
    n_phi2_y = by_5 + 412_500
    n_vdut_y = by_5 + 413_900
    n_vref_y = by_5 + 415_200

    drop_tile_m4((vcal_tx + vcal_pins["phi1"][0], by_5 + vcal_pins["phi1"][1]), vcal_tx + 1_000, n_phi1_y)
    drop_tile_m4((vcal_tx + vcal_pins["phi2"][0], by_5 + vcal_pins["phi2"][1]), vcal_tx + 2_200, n_phi2_y)
    drop_tile_m4((vcal_tx + vcal_pins["v_cbcm_dut"][0], by_5 + vcal_pins["v_cbcm_dut"][1]), vcal_tx + 3_400, n_vdut_y)
    drop_tile_m4((vcal_tx + vcal_pins["v_cbcm_ref"][0], by_5 + vcal_pins["v_cbcm_ref"][1]), vcal_tx + 4_600, n_vref_y)

    p.route(L_M3, [(w_tr(SLOT_VDUT), n_vdut_y), (vcal_tx + 3_400, n_vdut_y)], 500)
    tap_west_m4(SLOT_VDUT, (w_tr(SLOT_VDUT), n_vdut_y))

    p.route(L_M3, [(vcal_tx + 4_600, n_vref_y), (e_tr(ESLOT_VREF), n_vref_y)], 500)
    tap_east_m4(ESLOT_VREF, (e_tr(ESLOT_VREF), n_vref_y))

    for gmp in ("gm_rep_d", "gm_rep_g"):
        px, py = vcal_tx + vcal_pins[gmp][0], by_5 + vcal_pins[gmp][1]
        p.route(L_M3, [(px, py), (macro_w - 3_000, py)], 520)
        add_pin(gmp, macro_w - 3_000, py, "INOUT", "SIGNAL")

    top_inst_spice.append(
        f"Xvcal_bank cbcm_phi1 cbcm_phi2 v_ctrl v_cbcm_dut v_cbcm_ref gm_rep_d gm_rep_g VDD VSS {vcal_cell.name}"
    )

    # -----------------------------------------------------------------------
    # Band 6 (`y = by_5 + 416_200`, North-East above non-spiral `rf_lc_v_cal_bank`!):
    # `cbcm_blank_pair`, `cbcm_mim_pair`, East `cbcm_phi1/phi2`, and North Guarded Kelvin Bus `F1..S4, GUARD, GUARD_SENSE`
    # -----------------------------------------------------------------------
    cb_y = by_5 + 416_200  # 2_166_200 default (top of MIM = 2_195_800, Kelvin pins at 2_197_000!)
    cb1_x, cb2_x = 1_056_000, 1_196_000
    top.insert(db.CellInstArray(cb_blank_cell.cell_index(), db.Trans(cb1_x, cb_y)))
    top.insert(db.CellInstArray(cb_mim_cell.cell_index(), db.Trans(cb2_x, cb_y)))

    # Connect VDD & VSS of `cb_blank_pair` and `cb_mim_pair` cleanly via East `vdd_e_x` / `vss_e_x` trunks!
    vss_cb_y = cb_y + cb_blank_info["pins_nm"]["vss"][1]
    vdd_cb_y = cb_y + cb_blank_info["pins_nm"]["vdd"][1]
    # Note: connect cb1 & cb2 VDD/VSS down on M4 at their own pin X (`cb1_x+4k, cb1_x+1k, cb2_x+4k, cb2_x+1k`)
    # to `n_vss_cb_y = by_5 + 408_400` and `n_vdd_cb_y = by_5 + 409_800` (`top` of `rf_lc_v_cal_bank` is empty above `y_local = 398_000`!)
    n_vss_cb_y = by_5 + 408_400
    n_vdd_cb_y = by_5 + 409_800
    p.route(L_M3, [(cb1_x - 2_000, n_vss_cb_y), (vss_e_x, n_vss_cb_y)], 1_000)
    p.via_stack(vss_e_x, n_vss_cb_y, 42, 46, pad=1_100)
    p.route(L_M3, [(cb1_x - 2_000, n_vdd_cb_y), (vdd_e_x, n_vdd_cb_y)], 1_000)
    p.via_stack(vdd_e_x, n_vdd_cb_y, 42, 46, pad=1_100)

    for cbx, cbinfo in ((cb1_x, cb_blank_info), (cb2_x, cb_mim_info)):
        drop_tile_m4((cbx + cbinfo["pins_nm"]["vss"][0], vss_cb_y), cbx + cbinfo["pins_nm"]["vss"][0], n_vss_cb_y)
        drop_tile_m4((cbx + cbinfo["pins_nm"]["vdd"][0], vdd_cb_y), cbx + cbinfo["pins_nm"]["vdd"][0], n_vdd_cb_y)
        drop_tile_m4((cbx + cbinfo["pins_nm"]["phi1"][0], cb_y + cbinfo["pins_nm"]["phi1"][1]), cbx + cbinfo["pins_nm"]["phi1"][0], n_phi1_y)
        drop_tile_m4((cbx + cbinfo["pins_nm"]["phi2"][0], cb_y + cbinfo["pins_nm"]["phi2"][1]), cbx + cbinfo["pins_nm"]["phi2"][0], n_phi2_y)

    # Route `n_phi1_y` and `n_phi2_y` across from West `SLOT_PHI1/2` to East edge pins `cbcm_phi1`, `cbcm_phi2`!
    p.route(L_M3, [(w_tr(SLOT_PHI1), n_phi1_y), (macro_w - 3_000, n_phi1_y)], 520)
    tap_west_m4(SLOT_PHI1, (w_tr(SLOT_PHI1), n_phi1_y))
    add_pin("cbcm_phi1", macro_w - 3_000, n_phi1_y, "INPUT", "SIGNAL")

    p.route(L_M3, [(w_tr(SLOT_PHI2), n_phi2_y), (macro_w - 3_000, n_phi2_y)], 520)
    tap_west_m4(SLOT_PHI2, (w_tr(SLOT_PHI2), n_phi2_y))
    add_pin("cbcm_phi2", macro_w - 3_000, n_phi2_y, "INPUT", "SIGNAL")

    # North Guarded Kelvin Bus taps (`F1, S1, S2, F2, F3, S3, S4, F4, GUARD, GUARD_SENSE`) at `y = macro_h - 3_000`
    north_pin_y = macro_h - 3_000
    north_map = (
        ("F1", cb1_x, cb_blank_info, "fa"),
        ("S1", cb1_x, cb_blank_info, "sa"),
        ("S2", cb1_x, cb_blank_info, "sb"),
        ("F2", cb1_x, cb_blank_info, "fb"),
        ("F3", cb2_x, cb_mim_info, "fa"),
        ("S3", cb2_x, cb_mim_info, "sa"),
        ("S4", cb2_x, cb_mim_info, "sb"),
        ("F4", cb2_x, cb_mim_info, "fb"),
    )
    kelvin_xs = []
    for top_name, cbx, cbinfo, sub_pin in north_map:
        kx = cbx + cbinfo["pins_nm"][sub_pin][0]
        ky = cb_y + cbinfo["pins_nm"][sub_pin][1]
        kelvin_xs.append(kx)
        p.route(L_M2, [(kx, ky), (kx, north_pin_y)], 480)
        p.via_stack(kx, north_pin_y, 36, 42, pad=780)
        add_pin(top_name, kx, north_pin_y, "INOUT", "SIGNAL")

    guard_x_lo = min(kelvin_xs) - 3_400
    guard_x_hi = max(kelvin_xs) + 3_400
    guard_bar_y = north_pin_y - 2_200
    gs_x = guard_x_hi + 4_400
    gs_tap_y = north_pin_y - 4_200
    p.route(L_M2, [(guard_x_lo, north_pin_y), (guard_x_lo, guard_bar_y)], 480)
    p.route(L_M2, [(guard_x_hi, gs_tap_y), (guard_x_hi, north_pin_y)], 480)
    p.via_stack(guard_x_lo, guard_bar_y, 36, 42, pad=660)
    p.via_stack(guard_x_hi, guard_bar_y, 36, 42, pad=660)
    p.route(L_M3, [(guard_x_lo, guard_bar_y), (guard_x_hi, guard_bar_y)], 480)
    p.via_stack(guard_x_hi, north_pin_y, 36, 42, pad=740)
    add_pin("GUARD", guard_x_hi, north_pin_y, "INOUT", "SIGNAL")

    p.route(L_M2, [(guard_x_hi, gs_tap_y), (gs_x, gs_tap_y)], 400)
    p.box(L_M2, gs_x - 200, gs_tap_y - 200, gs_x + 200, north_pin_y + 400)
    p.box(L_M2_RES, gs_x - 200, north_pin_y - 3_300, gs_x + 200, north_pin_y - 1_300)
    p.via_stack(gs_x, north_pin_y, 36, 42, pad=740)
    add_pin("GUARD_SENSE", gs_x, north_pin_y, "INOUT", "SIGNAL")

    top_inst_spice.extend(
        [
            f"Xcbcm_blank F1 S1 F2 S2 cbcm_phi1 cbcm_phi2 VDD VSS {cb_blank_cell.name}",
            f"Xcbcm_mim F3 S3 F4 S4 cbcm_phi1 cbcm_phi2 VDD VSS {cb_mim_cell.name}",
            "Rguard_chk GUARD GUARD_SENSE rm2 l=2u w=0.4u",
        ]
    )

    # Draw vertical M4 spans across West and East perimeter channels!
    for slot, ys in w_spans.items():
        if len(ys) >= 2:
            p.route(L_M4, [(w_tr(slot), min(ys)), (w_tr(slot), max(ys))], 480)
    for slot, ys in e_spans.items():
        if len(ys) >= 2:
            p.route(L_M4, [(e_tr(slot), min(ys)), (e_tr(slot), max(ys))], 480)

    # -----------------------------------------------------------------------
    # Deterministic FEOL + BEOL Density Fill (respecting 50 um spiral & PDN keepouts!)
    # -----------------------------------------------------------------------
    sub_los_keepouts = [
        db.Box(bx_bay + 36_000, by_2 + 66_000, bx_bay + 1_270_000, by_2 + 94_000),
        db.Box(bx_bay + 390_000, by_2 + 180_000, bx_bay + 1_280_000, by_2 + 216_000),
    ]
    m5_pdn_keepouts = [
        db.Box(0, 0, 42_000, macro_h),
        db.Box(macro_w - 42_000, 0, macro_w, macro_h),
    ]
    fill_receipt = add_density_fill(
        ly,
        top,
        db.Box(0, 0, macro_w, macro_h),
        [b for pin in pins for b in (pin["box"], *pin.get("extra_boxes", []))],
        spiral_keepouts=spiral_keepouts,
        feol_extra_keepouts=sub_los_keepouts,
        m5_pdn_keepouts=m5_pdn_keepouts,
    )

    gds_path = out_dir / f"{MACRO}.gds"
    gds_sha = write_deterministic_gds(ly, gds_path)

    deduped_sub_spice = _dedupe_subckts(spice_blocks)
    pin_order = [pin["name"] for pin in pins]
    spice_text = "\n".join(
        [
            f"* {MACRO}: GF180MCU-D v2 Full Ratified RF Characterization Macro LVS reference netlist",
            "* Generated deterministically by layout/rf_char_mvp/generate.py",
            *deduped_sub_spice,
            "",
            f".subckt {MACRO} {' '.join(pin_order)}",
            *top_inst_spice,
            ".ends",
            "",
        ]
    )
    (out_dir / f"{MACRO}.spice").write_text(spice_text)
    (out_dir / f"{MACRO}.lef").write_text(render_lef(ly, top, pins, macro_w, macro_h))
    (out_dir / f"{MACRO}.lib").write_text(render_liberty(pins, macro_w, macro_h))
    (out_dir / f"{MACRO}.v").write_text(render_verilog_blackbox(pins, powered=False))
    (out_dir / f"{MACRO}.pnl.v").write_text(render_verilog_blackbox(pins, powered=True))

    socket = {
        "schema": "klt.socket/1",
        "name": MACRO,
        "outline": {"x0": 0.0, "y0": 0.0, "x1": macro_w / 1000.0, "y1": macro_h / 1000.0},
        "pins": [
            {
                "name": pin["name"],
                "layer": pin["lbl_layer"],
                "x": pin["cx"] / 1000.0,
                "y": pin["cy"] / 1000.0,
            }
            for pin in pins
        ],
    }
    (out_dir / f"{MACRO}.socket.json").write_text(json.dumps(socket, indent=2) + "\n")

    rf_t_duts = 84 if include_ldpmos else 72
    total_rf_duts = 6 + 5 + 8 + 8 + rf_t_duts + 2 + 4 + 5  # 110 default, 122 with --include-ldpmos
    manifest = {
        "macro": MACRO,
        "version": "v2",
        "pdk_variant": "gf180mcuD",
        "metal_stack": "5LM_11K_MIM_OptionB_2fF",
        "include_ldpmos": include_ldpmos,
        "size_um": [macro_w / 1000.0, macro_h / 1000.0],
        "area_mm2": round((macro_w / 1e6) * (macro_h / 1e6), 4),
        "gds_sha256": gds_sha,
        "pin_count": len(pins),
        "rf_dut_count": total_rf_duts,
        "families": {
            "RF-L": {"spirals": 6, "cells": [s[0] for s in LC_SPIRAL_SPECS if not s[5]], "keepout_um": 50.0},
            "RF-V": {"duts": 5, "vco": "rf_v_lc_vco", "decap_pf": 80.0},
            "RF-TL": {"lines": 8, "k1_rings": 8, "ref_rings": 1},
            "RF-SUB": {"pairs": 8, "spacings_um": [50, 100, 200, 500]},
            "RF-T": {"duts": rf_t_duts, "k1_rings": 12, "ref_rings": 3, "ldpmos_gated": not include_ldpmos},
            "RF-M": {"duts": 2, "sizes_um": ["10x10", "25x25"]},
            "RF-S": {"duts": 4, "decap_pf": 250.0},
            "RF-R": {"duts": 5, "types": ["ppolyf_u", "ppolyf_u_1k", "npolyf_u", "nplus_u", "pplus_u"]},
            "RF-INFRA": {"cbcm_blank_pair": 1, "osc_mux_channels": 32},
            "DEF": {"def_ms": 4, "def_mc": 4, "def_mim_um2": 3750, "def_go_03v3_um2": 3750, "def_go_06v0_um2": 3750},
        },
        "standalone_cells": standalone_cells,
        "subcells": sub_infos,
        "density_fill": fill_receipt,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output build directory")
    parser.add_argument(
        "--include-ldpmos",
        action="store_true",
        default=False,
        help="Include pfet_10v0_asym (12 DUTs; off by default due to stock open_pdks 90e033b ldnmos.rb MDN.17 bug)",
    )
    args = parser.parse_args()
    manifest = build_macro(args.out, include_ldpmos=args.include_ldpmos)
    print(
        f"Generated {manifest['macro']} {manifest['version']} "
        f"({manifest['size_um'][0]:.1f} x {manifest['size_um'][1]:.1f} um = {manifest['area_mm2']} mm^2, "
        f"{manifest['rf_dut_count']} RF DUTs, {manifest['pin_count']} pins, sha256={manifest['gds_sha256'][:16]}...)"
    )


if __name__ == "__main__":
    main()
