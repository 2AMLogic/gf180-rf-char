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
  5. `RF-T` (`60` default / `84` `--include-ldmos` MOSFET geometries across `3.3 V`, `6.0 V`,
     `6.0 V NVT`, and opt-in `10 V` asymmetric LDMOS + `15` `K = 1` gate-loaded & matched `DUT-omitted`
     21-stage delay rings in `3.3 V` and `6.0 V` stage classes + per-DUT `dut_sel`-selectable 1:1 CBCM
     branches & no-DUT references + Kelvin DC `gm,sat` taps).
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
    L_DIODE_MK,
    L_DNWELL,
    L_DUALGATE,
    L_FUSETOP,
    L_IND_MK,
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
    build_bank_clk_cell,
    build_div2_stage_cell,
    build_div32_cell,
    build_inv4_cell,
    build_mux2_cell,
    draw_ant_diode_m3,
    insert_region_sorted,
    spice_u,
    um_str,
    write_deterministic_gds,
)
from rf_lc import LC_SPIRAL_SPECS, build_lc_osc_tile, build_rf_v_and_lc_cal_bank  # noqa: E402
from rf_t_passives import (  # noqa: E402
    build_def_go_bank,
    build_rf_passives_mux_bay,
    build_rf_r_bank,
    build_rf_t_bay,
)
from rf_tl_sub import build_rf_sub_bay, build_rf_tl_bay  # noqa: E402
from rf_slot_b import (  # noqa: E402
    SLOT_B_LC_SPECS,
    build_osc_mux_slot_b_cell,
    build_slot_b_lc_tile,
    build_rf_rg_tl_rcx_bay,
)

DEFAULT_OUT = HERE / "build"
DEFAULT_OUT_SLOT_B = HERE / "build_slot_b"

MACRO = "rf_char_block"
MACRO_W = 1_400_000  # 1,400.000 um in nm (dbu = 0.001 um)
MACRO_H = 2_200_000  # 2,200.000 um in nm (3.0800 mm^2; 2,390.000 um when --include-ldmos)
SLOT_B_W = 1_500_000  # 1,500.000 um in nm (4.2000 mm^2 Slot B expansion)
SLOT_B_H = 2_800_000  # 2,800.000 um in nm


def normalize_variant(variant: str | None = None, profile: str | None = None) -> str:
    raw = (profile or variant or "slot_a").strip().lower().replace("-", "_")
    if raw not in ("slot_a", "slot_b"):
        raise ValueError(f"Unsupported variant/profile {raw!r}; expected 'slot_a' or 'slot_b'")
    return raw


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


def _build_rect_grid(
    extent: db.Box, w: int, h: int, keep_x: int, keep_y: int, margin: int = 2_000
) -> db.Region:
    """Fast disjoint rectangle lattice generator (zero `.merged()` overhead on disjoint tiles)."""
    inner = extent.enlarged(-margin, -margin)
    if inner.width() < w or inner.height() < h:
        return db.Region()
    step_x, step_y = w + keep_x, h + keep_y
    nx = max(0, (inner.width() - w) // step_x + 1)
    ny = max(0, (inner.height() - h) // step_y + 1)
    if nx == 0 or ny == 0:
        return db.Region()
    tmp = db.Layout()
    tmp.dbu = 0.001
    top_c = tmp.create_cell("g")
    u_c = tmp.create_cell("u")
    li = tmp.layer(1, 0)
    u_c.shapes(li).insert(db.Box(0, 0, w, h))
    top_c.insert(
        db.CellInstArray(
            u_c.cell_index(),
            db.Trans(inner.left, inner.bottom),
            db.Vector(step_x, 0),
            db.Vector(0, step_y),
            nx,
            ny,
        )
    )
    out = db.Region()
    out.insert(top_c.begin_shapes_rec(li))
    return out


def add_density_fill(
    layout: db.Layout,
    top: db.Cell,
    extent: db.Box,
    pin_boxes: list[db.Box],
    *,
    spiral_keepouts: list[db.Box] | None = None,
    feol_extra_keepouts: list[db.Box] | None = None,
    m5_pdn_keepouts: list[db.Box] | None = None,
    balance_beol_38_55: bool = False,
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
    li_dmk = layout.find_layer(*L_DIODE_MK)
    if li_dmk is not None:
        dmk_reg = db.Region(top.begin_shapes_rec(li_dmk)).merged()
        if not dmk_reg.is_empty():
            feol_blocker += dmk_reg.sized(5_000)
    feol_blocker = feol_blocker.merged()

    poly_sq, comp_sq, poly_gap = 6_800, 6_000, 1_200
    inset = (poly_sq - comp_sq) // 2
    poly_grid = _build_full_grid(extent, poly_sq, poly_gap)
    poly_reg = poly_grid.not_interacting(feol_blocker)
    comp_reg = poly_reg.sized(-inset)

    if balance_beol_38_55:
        if not sp_blocker.is_empty():
            ind_mk_reg = (sp_blocker.merged() & db.Region(extent)).sized(-3_500)
            insert_region_sorted(fill.shapes(layout.layer(*L_IND_MK)), ind_mk_reg)

        comp_only_blocker = (
            sp_blocker
            + comp_reg.sized(2_000)
            + poly_reg.sized(1_600)
        )
        for lyr, halo in (
            (L_COMP, 3_600),
            (L_POLY2, 1_600),
            (L_NWELL, 1_400),
            (L_DNWELL, 4_100),
            (L_LVPWELL, 1_400),
            (L_DUALGATE, 1_400),
            (L_RES_MK, 3_600),
        ):
            reg = db.Region(top.begin_shapes_rec(layout.layer(*lyr))).merged()
            if not reg.is_empty():
                comp_only_blocker += reg.sized(halo)
        comp_only_blocker = comp_only_blocker.merged()
        comp_infill_grid = _build_full_grid(extent, 4_000, 2_000)
        comp_extra = comp_infill_grid.not_interacting(comp_only_blocker)
        comp_reg = (comp_reg + comp_extra).merged()

    insert_region_sorted(fill.shapes(layout.layer(*L_COMP_DUMMY)), comp_reg)
    insert_region_sorted(fill.shapes(layout.layer(*L_POLY2_DUMMY)), poly_reg)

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

    if not balance_beol_38_55:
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
            if drawn.area() + placed.area() < int(0.335 * extent.area()):
                if grid_2k is None:
                    grid_2k = _build_full_grid(extent, 2_000, 1_100)
                blocker3 = (blocker2 + cand2.sized(1_090)).merged()
                placed = placed + grid_2k.not_interacting(blocker3)
            insert_region_sorted(fill.shapes(layout.layer(*mdummy)), placed)
            densities[mname] = drawn.area() + placed.area()
    else:
        def _sq_size(reg: db.Region, d: int) -> db.Region:
            if reg.is_empty():
                return db.Region()
            return reg.sized(d, 0, 2).sized(0, d, 2)

        raw_pins = db.Region()
        for b in pin_boxes:
            raw_pins.insert(b)
        pin_sq = _sq_size(raw_pins.merged(), 3_000)
        ft_sq = _sq_size(fusetop_reg, 6_050) if not fusetop_reg.is_empty() else db.Region()
        grid_m5_b = _build_rect_grid(extent, 6_200, 6_200, 2_000, 2_000)
        grid_3k_b = _build_rect_grid(extent, 3_400, 3_400, 1_060, 1_060)
        waffles = {
            34: _build_rect_grid(extent, 16_000, 16_000, 1_600, 1_600),
            36: _build_rect_grid(extent, 16_000, 16_000, 1_600, 1_600),
            42: _build_rect_grid(extent, 26_000, 26_000, 1_020, 1_020),
            46: _build_rect_grid(extent, 14_000, 14_000, 1_800, 1_800),
        }
        for mname, mnum, mdummy in METAL_DUMMIES:
            drawn = db.Region(top.begin_shapes_rec(layout.layer(mnum, 0))).merged()
            extra = m5_extra if mnum == 81 else db.Region()
            if mnum == 81:
                blocker = (drawn.sized(2_080) + fusetop_keep + pin_blocker + sp_blocker + extra).merged()
                cand1 = grid_m5_b.not_interacting(blocker)
                placed = cand1
                if drawn.area() + placed.area() < int(0.410 * extent.area()):
                    b2 = (blocker + cand1.sized(1_060)).merged()
                    placed = placed + grid_3k_b.not_interacting(b2)
            else:
                blk = (_sq_size(drawn, 2_020) + ft_sq + pin_sq + sp_blocker + extra).merged()
                blk = _sq_size(_sq_size(blk, 520), -520)
                avail = (db.Region(extent) - blk) & waffles[mnum]
                placed = _sq_size(_sq_size(avail, -600), 600)
                bad_w = placed.width_check(1_200, False, db.Metrics.Euclidian).polygons()
                if not bad_w.is_empty():
                    placed = placed.not_interacting(bad_w)
                bad = placed.space_check(1_000, False, db.Metrics.Euclidian).polygons()
                if not bad.is_empty():
                    placed = placed.not_interacting(bad)
            insert_region_sorted(fill.shapes(layout.layer(*mdummy)), placed)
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


def export_standalone_cells(out_dir: Path, *, variant: str = "slot_a") -> list[str]:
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

    # Also export standalone GDS + SPICE for the v2 RF family tiles (`rf_lc_l1_base`, `rf_v_lc_vco`, `def_go_bank`, `rf_r_bank`)
    v2_tiles: list[tuple[str, object, bool]] = [
        ("rf_lc_l1_base", lambda ly: build_lc_osc_tile(ly, "rf_lc_l1_base", 9, 15_000, 4_000, 80_000, False), False),
        ("rf_v_lc_vco", lambda ly: build_lc_osc_tile(ly, "rf_v_lc_vco", 9, 15_000, 4_000, 80_000, True), False),
        ("def_go_bank", build_def_go_bank, True),
        ("rf_r_bank", build_rf_r_bank, True),
    ]
    if variant == "slot_b":
        for spec in SLOT_B_LC_SPECS:
            v2_tiles.append((spec[0], lambda ly, s=spec: build_slot_b_lc_tile(ly, *s), False))
        v2_tiles.append(("rf_osc_mux_slot_b", build_osc_mux_slot_b_cell, False))
        v2_tiles.append(("rf_rg_tl_rcx_bay", build_rf_rg_tl_rcx_bay, False))

    for cname, fn, do_fill in v2_tiles:
        ly = db.Layout()
        ly.dbu = 0.001
        cell, pins_d, sp_lines = fn(ly)
        w_nm, h_nm = pins_d["size_nm"]
        ext = db.Box(0, 0, w_nm, h_nm)
        Pen(ly, cell).box(L_BORDER, 0, 0, w_nm, h_nm)
        pboxes = [
            db.Box(v[0] - 600, v[1] - 600, v[0] + 600, v[1] + 600)
            for k, v in pins_d.items()
            if k not in ("size_nm", "keepout_local_nm", "coil_bbox_local_nm")
            and isinstance(v, tuple)
            and len(v) == 2
        ]
        sp_ko = [db.Box(*pins_d["keepout_local_nm"])] if "keepout_local_nm" in pins_d else []
        if do_fill and not sp_ko:
            add_density_fill(ly, cell, ext, pboxes)
        write_deterministic_gds(ly, cells_dir / f"{cname}.gds")
        if cname == "rf_r_bank":
            (cells_dir / f"{cname}.spice").write_text("\n".join(sp_lines) + "\n")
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


def render_lef(
    layout: db.Layout,
    top: db.Cell,
    pins: list[dict],
    macro_w: int,
    macro_h: int,
    *,
    emit_antenna_attrs: bool = False,
) -> str:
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
    m3_merged = (
        db.Region(top.begin_shapes_rec(layout.layer(42, 0))).merged()
        if emit_antenna_attrs
        else db.Region()
    )
    claimed_by_layer: dict[int, db.Region] = {}
    for pin in pins:
        all_boxes: list[db.Box] = [pin["box"], *pin.get("extra_boxes", [])]
        for b in all_boxes:
            claimed_by_layer.setdefault(pin["gds_layer"], db.Region()).insert(b)
        ant_lines: list[str] = []
        if emit_antenna_attrs and pin["use"] == "SIGNAL" and pin["lef_layer"] == "Metal3":
            m3_comp = m3_merged.interacting(db.Region(pin["box"]))
            m3_area_um2 = m3_comp.area() * 1e-6
            m3_side_um2 = (m3_comp.perimeter() * 1e-3) * 0.54
            ant_lines.append(f"    ANTENNAPARTIALMETALAREA {m3_area_um2:.6f} LAYER Metal3 ;")
            ant_lines.append(f"    ANTENNAPARTIALMETALSIDEAREA {m3_side_um2:.6f} LAYER Metal3 ;")
            if pin.get("has_ant_diode"):
                ant_lines.append("    ANTENNADIFFAREA 4.000000 LAYER Metal3 ;")
                if pin["direction"] == "INPUT":
                    ant_lines.append("    ANTENNADIFFAREA 4.000000 LAYER Metal4 ;")
                    ant_lines.append("    ANTENNAGATEAREA 2.240000 LAYER Metal4 ;")
        lines += [
            f"  PIN {pin['name']}",
            f"    DIRECTION {pin['direction']} ;",
            f"    USE {pin['use']} ;",
            *ant_lines,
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


def build_macro(
    out_dir: Path,
    *,
    include_ldmos: bool = False,
    variant: str = "slot_a",
    profile: str | None = None,
) -> dict:
    variant = normalize_variant(variant, profile)
    is_slot_b = variant == "slot_b"
    if is_slot_b and include_ldmos:
        raise ValueError("--include-ldmos is not supported with --variant slot_b")

    out_dir.mkdir(parents=True, exist_ok=True)
    standalone_cells = export_standalone_cells(out_dir, variant=variant)

    macro_w = SLOT_B_W if is_slot_b else MACRO_W
    dy_up = 190_000 if include_ldmos else 0
    macro_h = SLOT_B_H if is_slot_b else (MACRO_H + dy_up)

    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(MACRO)
    p = Pen(ly, top)
    p.box((0, 0), 0, 0, macro_w, macro_h)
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

    # Ensure shared digital primitives (`rf_div2_stage`, `rf_div32_cell`, `rf_mux2_cell`, `rf_inv4_cell`, `rf_bank_clk_cell`) are registered first
    _, _, div2_sp = build_div2_stage_cell(ly)
    _, _, div32_sp = build_div32_cell(ly)
    _, _, mux2_sp = build_mux2_cell(ly)
    dec_inv4_cell, dec_inv4_pins, inv4_sp = build_inv4_cell(ly)
    dec_bclk_cell, dec_bclk_pins, bclk_sp = build_bank_clk_cell(ly)
    spice_blocks.extend([div2_sp, div32_sp, mux2_sp, inv4_sp, bclk_sp])

    pmux_cell, pmux_pins, pmux_sp = build_rf_passives_mux_bay(ly)
    spice_blocks.append(pmux_sp)

    rft_cell, rft_pins, rft_sp = build_rf_t_bay(ly, include_ldmos=include_ldmos)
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

    ext_lc_tiles: dict[str, tuple[db.Cell, dict[str, object]]] = {}
    omux_b_cell: db.Cell | None = None
    omux_b_pins: dict[str, object] = {}
    ext_bay_cell: db.Cell | None = None
    ext_bay_pins: dict[str, object] = {}
    if is_slot_b:
        for sv_spec in SLOT_B_LC_SPECS:
            sv_c, sv_p, sv_s = build_slot_b_lc_tile(ly, *sv_spec)
            ext_lc_tiles[sv_spec[0]] = (sv_c, sv_p)
            sub_infos[sv_spec[0]] = {"cell": sv_spec[0], "kind": sv_spec[1], "d_in_nm": sv_spec[5]}
            spice_blocks.append(sv_s)
        omux_b_cell, omux_b_pins, omux_b_sp = build_osc_mux_slot_b_cell(ly)
        sub_infos[omux_b_cell.name] = {"cell": omux_b_cell.name, "ext_channels": 17}
        spice_blocks.append(omux_b_sp)
        ext_bay_cell, ext_bay_pins, ext_bay_sp = build_rf_rg_tl_rcx_bay(ly)
        sub_infos[ext_bay_cell.name] = {
            "cell": ext_bay_cell.name,
            "rg_cbcm_duts": 16,
            "rg_k1_rings": 10,
            "stacked_tls": 2,
            "rcx_duts": 15,
            "pad_esd_coupons": 3,
        }
        spice_blocks.append(ext_bay_sp)

    # Strip subcell pin Text labels so only top-level `rf_char_block` pin labels exist
    for c_iter in ly.each_cell():
        if c_iter.cell_index() == top.cell_index():
            continue
        for lbl_lyr in (L_M2_LBL, L_M3_LBL, L_M4_LBL, L_M5_LBL):
            c_iter.shapes(ly.layer(*lbl_lyr)).clear()

    # -----------------------------------------------------------------------
    # West & East Full-Height `Metal4` PDN Trunks (Zero `Metal5` in `x < 42u` or `x > macro_w - 42u`!)
    # -----------------------------------------------------------------------
    if is_slot_b:
        vss_w_x, vdd_w_x = 14_000, 19_500
        vdd_e_x, vss_e_x = 1_480_000, 1_485_500
        strap_y0, strap_y1 = 16_000, macro_h - 16_000
        strap_w_y1 = 2_398_000  # Stops >90 um South of L9 coil so [0..75u, 2417u..2800u] is 100% metal-free!
        for sx in (vss_w_x, vdd_w_x):
            p.box(L_M4, sx - 2_000, strap_y0, sx + 2_000, strap_w_y1)
        for sx in (vss_e_x, vdd_e_x):
            p.box(L_M4, sx - 2_000, strap_y0, sx + 2_000, strap_y1)
    else:
        vss_w_x, vdd_w_x = 15_000, 21_000
        vdd_e_x, vss_e_x = 1_376_000, 1_382_000
        strap_y0, strap_y1 = 16_000, macro_h - 16_000
        strap_w_y1 = strap_y1
        for sx in (vss_w_x, vss_e_x, vdd_w_x, vdd_e_x):
            p.box(L_M4, sx - 2_000, strap_y0, sx + 2_000, strap_y1)

    def tie_west_power(pt_vss: tuple[int, int], pt_vdd: tuple[int, int]) -> None:
        p.route(L_M3, [(vss_w_x, pt_vss[1]), pt_vss], 1_200)
        p.via_stack(vss_w_x, pt_vss[1], 42, 46, pad=1_200)
        p.route(L_M3, [(vdd_w_x, pt_vdd[1]), pt_vdd], 1_200)
        p.via_stack(vdd_w_x, pt_vdd[1], 42, 46, pad=1_200)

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
        has_ant_diode: bool = False,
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
                "has_ant_diode": has_ant_diode,
            }
        )

    strap_w_mid_y = (strap_y0 + strap_w_y1) // 2
    strap_w_h = strap_w_y1 - strap_y0
    add_pin(
        "VSS",
        vss_w_x,
        strap_w_mid_y,
        "INOUT",
        "GROUND",
        46,
        "Metal4",
        w=4_000,
        h=strap_w_h,
        extra_boxes=[db.Box(vss_e_x - 2_000, strap_y0, vss_e_x + 2_000, strap_y1)],
    )
    add_pin(
        "VDD",
        vdd_w_x,
        strap_w_mid_y,
        "INOUT",
        "POWER",
        46,
        "Metal4",
        w=4_000,
        h=strap_w_h,
        extra_boxes=[db.Box(vdd_e_x - 2_000, strap_y0, vdd_e_x + 2_000, strap_y1)],
    )

    top_inst_spice: list[str] = []

    def add_clamped_digital_pin(
        name: str,
        direc: str,
        side: str,
        py: int,
        inner_x: int,
        diode_ox: int,
        diode_oy: int,
        m2_x: int,
        *,
        route_inner: bool = True,
    ) -> int:
        """Create a digital `Metal3` boundary pin with both a local `Metal4` bridge (`<= 21 um` stub)
        AND a direct `Contact -> M1 -> Via1 -> M2 -> Via2 -> M3` `2x2 um` (`4.0 um^2`) `diode_nd2ps_06v0`
        tied to `VSS` on the `Metal3` pin stub itself (`ANT.16_ii_ANT.4` whole-die cure).
        Returns the inner `Metal3` continuation X coordinate.
        """
        tag_clean = name.replace("[", "_").replace("]", "")
        sig_pt, vss_pt, d_sp = draw_ant_diode_m3(p, diode_ox, diode_oy, f"pin_{tag_clean}", name, "VSS")
        top_inst_spice.append(d_sp)
        if side == "west":
            add_pin(name, 3_000, py, direc, "SIGNAL", has_ant_diode=True)
            p.box(L_M3, 2_500, py - 450, 10_100, py + 450)
            p.via_stack(9_800, py, 42, 46, pad=580)
            p.via_stack(11_200, py, 42, 46, pad=580)
            p.route(L_M4, [(9_800, py), (11_200, py)], 580)
            p.route(L_M2, [sig_pt, (m2_x, sig_pt[1]), (m2_x, py)], 400)
            p.via_stack(m2_x, py, 36, 42, pad=580)
            p.route(L_M3, [vss_pt, (vss_w_x, vss_pt[1])], 440)
            p.via_stack(vss_w_x, vss_pt[1], 42, 46, pad=620)
            if route_inner:
                p.route(L_M3, [(11_200, py), (inner_x, py)], 460)
            return 11_200
        add_pin(name, macro_w - 3_000, py, direc, "SIGNAL", has_ant_diode=True)
        p.box(L_M3, 1_476_200, py - 450, macro_w - 2_500, py + 450)
        p.via_stack(1_475_100, py, 42, 46, pad=580)
        p.via_stack(1_476_500, py, 42, 46, pad=580)
        p.route(L_M4, [(1_475_100, py), (1_476_500, py)], 580)
        p.route(L_M2, [sig_pt, (m2_x, sig_pt[1]), (m2_x, py)], 400)
        p.via_stack(m2_x, py, 36, 42, pad=580)
        p.route(L_M3, [(vss_e_x, vss_pt[1]), vss_pt], 440)
        p.via_stack(vss_e_x, vss_pt[1], 42, 46, pad=620)
        if route_inner:
            p.route(L_M3, [(inner_x, py), (1_475_100, py)], 500)
        return 1_475_100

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

    p.route(L_M3, [(vdd_w_x, b0_vdd_y), (vdd_e_x, b0_vdd_y)], 1_200)
    p.via_stack(vdd_w_x, b0_vdd_y, 42, 46, pad=1_100)
    p.via_stack(vdd_e_x, b0_vdd_y, 42, 46, pad=1_100)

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

    # Direct Run-3 reference ring oscillators `ro21_3v3` & `ro21_6v0` in Band 0 upper strip (`y = 56_000`)
    ro_d_idx = 0
    ro_m2_xs = (1_490_000, 1_490_900, 1_493_900, 1_492_500)
    for tag, rcell, rinfo, rx, ry, out_ty, en_ty in (
        ("ro3v3", ro3_cell, ro3_info, 54_000, 56_000, 81_200, 82_600),
        ("ro6v0", ro6_cell, ro6_info, 184_000, 56_000, 84_000, 85_400),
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
            if is_slot_b:
                add_clamped_digital_pin(
                    sig,
                    direc,
                    "east",
                    ty,
                    px,
                    1_491_500,
                    52_000 + ro_d_idx * 7_000,
                    ro_m2_xs[ro_d_idx],
                )
                ro_d_idx += 1
            else:
                p.route(L_M3, [(px, ty), (macro_w - 3_000, ty)], 480)
                add_pin(sig, macro_w - 3_000, ty, direc, "SIGNAL")
    top_inst_spice.append(f"Xro3v3 ro3v3_en ro3v3_out VDD VSS {ro3_cell.name}")
    top_inst_spice.append(f"Xro6v0 ro6v0_en ro6v0_out VDD VSS {ro6_cell.name}")

    # 4-cell Mutually Exclusive Oscillator Bank-Enable Decoder (`x = 318k..524k, y = 60_000`):
    #   - `Xdec_inv`: `dut_sel[6] -> s6_n`, `dut_sel[7] -> s7_n`
    #   - `Xdec_lc`:  `en_lc = meas_en & ~dut_sel[7] & ~dut_sel[6]` (`2'b00`: `RF-L` / `RF-V`)
    #   - `Xdec_tl`:  `en_tl = meas_en & ~dut_sel[7] &  dut_sel[6]` (`2'b01`: `RF-TL`)
    #   - `Xdec_t`:   `en_t  = meas_en &  dut_sel[7] & ~dut_sel[6]` (`2'b10`: `RF-T`)
    dec_xs = (318_000, 372_000, 426_000, 480_000)
    dec_y = 60_000
    for idx_d, dx in enumerate(dec_xs):
        dcell = dec_inv4_cell if idx_d == 0 else dec_bclk_cell
        dpins = dec_inv4_pins if idx_d == 0 else dec_bclk_pins
        top.insert(db.CellInstArray(dcell.cell_index(), db.Trans(dx, dec_y)))
        vx, vy = dx + dpins["vss"][0], dec_y + dpins["vss"][1]
        p.via_stack(vx - 1_200, vy, 42, 46, pad=600)
        p.route(L_M3, [(vx, vy), (vx - 1_200, vy)], 420)
        p.route(L_M4, [(vx - 1_200, vy), (vx - 1_200, b0_vss_y)], 440)
        p.via_stack(vx - 1_200, b0_vss_y, 42, 46, pad=600)

        ddx, ddy = dx + dpins["vdd"][0], dec_y + dpins["vdd"][1]
        p.via_stack(ddx - 2_400, ddy, 42, 46, pad=600)
        p.route(L_M3, [(ddx, ddy), (ddx - 2_400, ddy)], 420)
        p.route(L_M4, [(ddx - 2_400, ddy), (ddx - 2_400, b0_vdd_y)], 440)
        p.via_stack(ddx - 2_400, b0_vdd_y, 42, 46, pad=600)

    top_inst_spice.extend(
        [
            "Xdec_inv dut_sel[6] dut_sel[7] VSS VSS dec_s6_n dec_s7_n dec_u2 dec_u3 VDD VSS rf_inv4_cell",
            "Xdec_lc dec_s7_n dec_s6_n VDD VDD meas_en VSS dec_elc_raw en_lc dec_lc_u2 VDD VSS rf_bank_clk_cell",
            "Xdec_tl dec_s7_n dut_sel[6] VDD VDD meas_en VSS dec_etl_raw en_tl dec_tl_u2 VDD VSS rf_bank_clk_cell",
            "Xdec_t  dut_sel[7] dec_s6_n VDD VDD meas_en VSS dec_et_raw  en_t  dec_t_u2  VDD VSS rf_bank_clk_cell",
        ]
    )

    # -----------------------------------------------------------------------
    # West (`x = 24_200 .. 51_200`) & East (`x = 1_353_400 .. 1_372_300`) Perimeter M4 Channels
    # -----------------------------------------------------------------------
    def w_tr(slot: int) -> int:
        return 24_200 + slot * 900  # slots 0..30 -> 24_200 .. 51_200 (< 52_000)

    def e_tr(slot: int) -> int:
        return 1_353_400 + slot * 1_050  # slots 0..18 -> 1_353_400 .. 1_372_300 (< 1_374_000)

    w_spans: dict[int, list[int]] = {}
    e_spans: dict[int, list[int]] = {}

    def tap_west_m4(slot: int, pt_m3: tuple[int, int]) -> None:
        tx = w_tr(slot)
        p.route(L_M3, [(min(tx, pt_m3[0]), pt_m3[1]), (max(tx, pt_m3[0]), pt_m3[1])], 400)
        p.via_stack(tx, pt_m3[1], 42, 46, pad=560)
        w_spans.setdefault(slot, []).append(pt_m3[1])

    def tap_east_m4(slot: int, pt_m3: tuple[int, int]) -> None:
        tx = e_tr(slot)
        p.route(L_M3, [(min(tx, pt_m3[0]), pt_m3[1]), (max(tx, pt_m3[0]), pt_m3[1])], 440)
        p.via_stack(tx, pt_m3[1], 42, 46, pad=600)
        e_spans.setdefault(slot, []).append(pt_m3[1])

    SLOT_EN_SUB_B = -2  # slot_b only: `x = 22_400`
    SLOT_EN_EXT_B = -1  # slot_b only: `x = 23_300`
    SLOT_S0 = 15  # slots 15..22 = `dut_sel[0..7]`
    SLOT_S6 = 21
    SLOT_S7 = 22
    SLOT_MEAS_EN = 23
    SLOT_CAL_EN = 24
    SLOT_EN_LC = 25
    SLOT_EN_TL = 26
    SLOT_EN_T = 27
    SLOT_PHI1 = 28
    SLOT_PHI2 = 29
    SLOT_VDUT = 30
    ESLOT_VREF = 17
    ESLOT_VCTRL = 18

    # Slot B East sub-channels around `rf_osc_mux_slot_b` (`x = 1_385_000 .. 1_457_000, y = 735_000 .. 1_564_800`):
    #   - `e_ctrl_tr(0..13)`: `x = 1_373_400 + slot * 850` (`1_373_400 .. 1_384_450`):
    #       0=meas_en, 1=en_ext_b, 2=en_sub_b (slots 0..2 < 1_376_000 clear `cbcm_*` at `x = 1_377_000`!),
    #       3..10=dut_sel[0..7], 11=osc_p0_out, 12=vss, 13=vdd
    #   - `e_ext_tr(0..17)`:  `x = 1_458_500 + slot * 900` (`1_458_500 .. 1_473_800 < 1_475_100`):
    #       0..16=ext_0..16, 17=rf_osc_out
    def e_ctrl_tr(slot: int) -> int:
        return 1_373_400 + slot * 850

    def e_ext_tr(slot: int) -> int:
        return 1_458_500 + slot * 900

    e_ctrl_spans: dict[int, list[int]] = {}
    e_ext_spans: dict[int, list[int]] = {}

    def tap_e_ctrl(slot: int, pt_m3: tuple[int, int]) -> None:
        tx = e_ctrl_tr(slot)
        p.route(L_M3, [(min(tx, pt_m3[0]), pt_m3[1]), (max(tx, pt_m3[0]), pt_m3[1])], 400)
        p.via_stack(tx, pt_m3[1], 42, 46, pad=560)
        e_ctrl_spans.setdefault(slot, []).append(pt_m3[1])

    def tap_e_ext(slot: int, pt_m3: tuple[int, int]) -> None:
        tx = e_ext_tr(slot)
        p.route(L_M3, [(min(tx, pt_m3[0]), pt_m3[1]), (max(tx, pt_m3[0]), pt_m3[1])], 420)
        p.via_stack(tx, pt_m3[1], 42, 46, pad=580)
        e_ext_spans.setdefault(slot, []).append(pt_m3[1])

    c0_meas_y = 90_300
    c0_s6_y = 91_200
    c0_s7_y = 92_100
    c0_s6n_y = 93_000
    c0_s7n_y = 93_900
    c0_elc_y = 94_800
    c0_etl_y = 95_650
    c0_et_y = 96_500

    def drop_dec_m4(pt: tuple[int, int], x_slot: int, ty: int) -> None:
        if x_slot != pt[0]:
            p.route(L_M3, [pt, (x_slot, pt[1])], 380)
        p.via_stack(x_slot, pt[1], 42, 46, pad=560)
        p.route(L_M4, [(x_slot, pt[1]), (x_slot, ty)], 420)
        p.via_stack(x_slot, ty, 42, 46, pad=560)

    dx0, dx1, dx2, dx3 = dec_xs
    # Xdec_inv (`dx0`): a0->s6, a1->s7, a2->vss, a3->vss; y0->s6_n, y1->s7_n
    drop_dec_m4((dx0 + dec_inv4_pins["a0"][0], dec_y + dec_inv4_pins["a0"][1]), dx0 + 1_400, c0_s6_y)
    drop_dec_m4((dx0 + dec_inv4_pins["a1"][0], dec_y + dec_inv4_pins["a1"][1]), dx0 + 2_500, c0_s7_y)
    drop_dec_m4((dx0 + dec_inv4_pins["a2"][0], dec_y + dec_inv4_pins["a2"][1]), dx0 + 3_600, b0_vss_y)
    drop_dec_m4((dx0 + dec_inv4_pins["a3"][0], dec_y + dec_inv4_pins["a3"][1]), dx0 + 4_700, b0_vss_y)
    drop_dec_m4((dx0 + dec_inv4_pins["y0"][0], dec_y + dec_inv4_pins["y0"][1]), dx0 + 39_500, c0_s6n_y)
    drop_dec_m4((dx0 + dec_inv4_pins["y1"][0], dec_y + dec_inv4_pins["y1"][1]), dx0 + 40_600, c0_s7n_y)

    # Xdec_lc (`dx1`), Xdec_tl (`dx2`), Xdec_t (`dx3`)
    for dxi, b0_tr, b1_tr, out_tr in (
        (dx1, c0_s7n_y, c0_s6n_y, c0_elc_y),
        (dx2, c0_s7n_y, c0_s6_y, c0_etl_y),
        (dx3, c0_s7_y, c0_s6n_y, c0_et_y),
    ):
        drop_dec_m4((dxi + dec_bclk_pins["b0"][0], dec_y + dec_bclk_pins["b0"][1]), dxi + 1_400, b0_tr)
        drop_dec_m4((dxi + dec_bclk_pins["b1"][0], dec_y + dec_bclk_pins["b1"][1]), dxi + 2_500, b1_tr)
        drop_dec_m4((dxi + dec_bclk_pins["b2"][0], dec_y + dec_bclk_pins["b2"][1]), dxi + 3_600, b0_vdd_y)
        drop_dec_m4((dxi + dec_bclk_pins["b3"][0], dec_y + dec_bclk_pins["b3"][1]), dxi + 4_700, b0_vdd_y)
        drop_dec_m4((dxi + dec_bclk_pins["phi1"][0], dec_y + dec_bclk_pins["phi1"][1]), dxi + 5_800, c0_meas_y)
        drop_dec_m4((dxi + dec_bclk_pins["phi2"][0], dec_y + dec_bclk_pins["phi2"][1]), dxi + 6_900, b0_vss_y)
        drop_dec_m4((dxi + dec_bclk_pins["phi1_g"][0], dec_y + dec_bclk_pins["phi1_g"][1]), dxi + 40_600, out_tr)

    p.route(L_M3, [(dx0 + 39_500, c0_s6n_y), (dx3 + 2_500, c0_s6n_y)], 400)
    p.route(L_M3, [(dx0 + 40_600, c0_s7n_y), (dx2 + 1_400, c0_s7n_y)], 400)

    if is_slot_b:
        x_in_m = add_clamped_digital_pin(
            "meas_en", "INPUT", "west", 88_800, 11_200, 5_400, 66_000, 4_700, route_inner=False
        )
        p.route(L_M3, [(x_in_m, 88_800), (x_in_m, c0_meas_y), (dx3 + 5_800, c0_meas_y)], 440)
        tap_west_m4(SLOT_MEAS_EN, (w_tr(SLOT_MEAS_EN), c0_meas_y))

        add_clamped_digital_pin("dut_sel[6]", "INPUT", "west", c0_s6_y, dx2 + 2_500, 5_400, 73_000, 8_100)
        tap_west_m4(SLOT_S6, (w_tr(SLOT_S6), c0_s6_y))

        x_in_s7 = add_clamped_digital_pin(
            "dut_sel[7]", "INPUT", "west", 93_600, 11_200, 5_400, 80_000, 6_400, route_inner=False
        )
        p.route(L_M3, [(x_in_s7, 93_600), (x_in_s7, c0_s7_y), (dx3 + 1_400, c0_s7_y)], 440)
        tap_west_m4(SLOT_S7, (w_tr(SLOT_S7), c0_s7_y))
    else:
        p.route(L_M3, [(3_000, 88_800), (10_000, 88_800), (10_000, c0_meas_y), (dx3 + 5_800, c0_meas_y)], 440)
        add_pin("meas_en", 3_000, 88_800, "INPUT", "SIGNAL")
        tap_west_m4(SLOT_MEAS_EN, (w_tr(SLOT_MEAS_EN), c0_meas_y))

        p.route(L_M3, [(3_000, c0_s6_y), (dx2 + 2_500, c0_s6_y)], 440)
        add_pin("dut_sel[6]", 3_000, c0_s6_y, "INPUT", "SIGNAL")
        tap_west_m4(SLOT_S6, (w_tr(SLOT_S6), c0_s6_y))

        p.route(L_M3, [(3_000, 93_600), (10_000, 93_600), (10_000, c0_s7_y), (dx3 + 1_400, c0_s7_y)], 440)
        add_pin("dut_sel[7]", 3_000, 93_600, "INPUT", "SIGNAL")
        tap_west_m4(SLOT_S7, (w_tr(SLOT_S7), c0_s7_y))

    p.route(L_M3, [(w_tr(SLOT_EN_LC), c0_elc_y), (dx1 + 40_600, c0_elc_y)], 440)
    tap_west_m4(SLOT_EN_LC, (w_tr(SLOT_EN_LC), c0_elc_y))

    p.route(L_M3, [(w_tr(SLOT_EN_TL), c0_etl_y), (dx2 + 40_600, c0_etl_y)], 440)
    tap_west_m4(SLOT_EN_TL, (w_tr(SLOT_EN_TL), c0_etl_y))

    p.route(L_M3, [(w_tr(SLOT_EN_T), c0_et_y), (dx3 + 40_600, c0_et_y)], 440)
    tap_west_m4(SLOT_EN_T, (w_tr(SLOT_EN_T), c0_et_y))

    # -----------------------------------------------------------------------
    # Band 1A (`y = 97_500 .. 401_500`): `rf_passives_mux_bay` (`250 pF` decap + `RF-S` + `RF-R` + `32:1` mux)
    # -----------------------------------------------------------------------
    bx_bay = 52_000
    by_1a = 97_500
    top.insert(db.CellInstArray(pmux_cell.cell_index(), db.Trans(bx_bay, by_1a)))
    tie_west_power(
        (bx_bay + pmux_pins["vss"][0], by_1a + pmux_pins["vss"][1]),
        (bx_bay + pmux_pins["vdd"][0], by_1a + pmux_pins["vdd"][1]),
    )
    tap_west_m4(SLOT_PHI1, (bx_bay + pmux_pins["phi1"][0], by_1a + pmux_pins["phi1"][1]))
    tap_west_m4(SLOT_PHI2, (bx_bay + pmux_pins["phi2"][0], by_1a + pmux_pins["phi2"][1]))
    tap_west_m4(SLOT_VDUT, (bx_bay + pmux_pins["v_cbcm_dut"][0], by_1a + pmux_pins["v_cbcm_dut"][1]))

    tap_east_m4(ESLOT_VREF, (bx_bay + 1_300_000 - 6_000, by_1a + pmux_pins["v_cbcm_ref"][1]))
    for wpin in ("v_bias_s", "v_cbcm_dut", "v_cbcm_ref"):
        px, py = bx_bay + pmux_pins[wpin][0], by_1a + pmux_pins[wpin][1]
        p.route(L_M3, [(3_000, py), (px, py)], 500)
        add_pin(wpin, 3_000, py, "INOUT", "SIGNAL")

    sel05_m2_xs = (3_950, 4_850, 9_050, 8_150, 7_250, 6_400)
    for s in range(6):
        px, py = bx_bay + pmux_pins[f"sel_{s}"][0], by_1a + pmux_pins[f"sel_{s}"][1]
        if is_slot_b:
            add_clamped_digital_pin(
                f"dut_sel[{s}]", "INPUT", "west", py, px, 5_400, 342_000 + s * 7_000, sel05_m2_xs[s]
            )
        else:
            p.route(L_M3, [(3_000, py), (px, py)], 440)
            add_pin(f"dut_sel[{s}]", 3_000, py, "INPUT", "SIGNAL")
        tap_west_m4(SLOT_S0 + s, (w_tr(SLOT_S0 + s), py))
    for s in (6, 7):
        px, py = bx_bay + pmux_pins[f"sel_{s}"][0], by_1a + pmux_pins[f"sel_{s}"][1]
        tap_west_m4(SLOT_S0 + s, (px, py))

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
        if is_slot_b and epin == "rf_osc_out":
            # Page-0 mux output routes into `e_ctrl_tr(11)` (`osc_p0_out`), while `rf_osc_mux_slot_b`
            # drives `e_ext_tr(17)` down to the diode-clamped East `rf_osc_out` pin at `(1_497_000, py)`!
            tap_e_ctrl(11, (px, py))
            add_clamped_digital_pin("rf_osc_out", "OUTPUT", "east", py, e_ext_tr(17), 1_491_500, 286_000, 1_492_500)
            tap_e_ext(17, (e_ext_tr(17), py))
        else:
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
        "rf_osc_out": "osc_p0_out" if is_slot_b else "rf_osc_out",
        **{f"in_{i}": f"osc_ch_{i}" for i in range(32)},
        **{f"sel_{s}": f"dut_sel[{s}]" for s in range(8)},
        "vdd": "VDD",
        "vss": "VSS",
    }
    pmux_ports = [pmux_net_map[k] for k in pmux_pins if k != "size_nm"]
    top_inst_spice.append(f"Xpmux_bay {' '.join(pmux_ports)} {pmux_cell.name}")

    # -----------------------------------------------------------------------
    # Band 1B (`y = 402_200 .. 707_220 + dy_up`): `rf_t_bay` (`60/84` MOSFET DUTs + `15` K=1 Rings)
    # -----------------------------------------------------------------------
    by_1b = 402_200
    top.insert(db.CellInstArray(rft_cell.cell_index(), db.Trans(bx_bay, by_1b)))
    tie_west_power(
        (bx_bay + rft_pins["vss"][0], by_1b + rft_pins["vss"][1]),
        (bx_bay + rft_pins["vdd"][0], by_1b + rft_pins["vdd"][1]),
    )
    tap_west_m4(SLOT_EN_T, (bx_bay + rft_pins["osc_en"][0], by_1b + rft_pins["osc_en"][1]))
    tap_west_m4(SLOT_PHI1, (bx_bay + rft_pins["phi1"][0], by_1b + rft_pins["phi1"][1]))
    tap_west_m4(SLOT_PHI2, (bx_bay + rft_pins["phi2"][0], by_1b + rft_pins["phi2"][1]))
    tap_west_m4(SLOT_VDUT, (bx_bay + rft_pins["v_cbcm_dut"][0], by_1b + rft_pins["v_cbcm_dut"][1]))
    tap_east_m4(ESLOT_VREF, (bx_bay + 1_300_000 - 6_000, by_1b + rft_pins["v_cbcm_ref"][1]))
    for s in range(8):
        tap_west_m4(SLOT_S0 + s, (bx_bay + rft_pins[f"s{s}"][0], by_1b + rft_pins[f"s{s}"][1]))

    for i in range(15):
        tap_west_m4(i, (bx_bay + rft_pins[f"t_ro_{i}"][0], by_1b + rft_pins[f"t_ro_{i}"][1]))

    for gpin in ("t3v_gm_d", "t3v_gm_g", "t6v_gm_d", "t6v_gm_g"):
        px, py = bx_bay + rft_pins[gpin][0], by_1b + rft_pins[gpin][1]
        p.route(L_M3, [(px, py), (macro_w - 3_000, py)], 480)
        add_pin(gpin, macro_w - 3_000, py, "INOUT", "SIGNAL")

    rft_net_map = {
        "osc_en": "en_t",
        "phi1": "cbcm_phi1",
        "phi2": "cbcm_phi2",
        "v_cbcm_dut": "v_cbcm_dut",
        "v_cbcm_ref": "v_cbcm_ref",
        **{f"s{s}": f"dut_sel[{s}]" for s in range(8)},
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
    # Band 2 (`y = 707_000 + dy_up .. 935_000 + dy_up`): `rf_sub_bay` (`8` substrate pairs, per-pair `dut_sel`)
    # -----------------------------------------------------------------------
    by_2 = 707_000 + dy_up
    top.insert(db.CellInstArray(sub_cell.cell_index(), db.Trans(bx_bay, by_2)))
    tie_west_power(
        (bx_bay + sub_pins["vss"][0], by_2 + sub_pins["vss"][1]),
        (bx_bay + sub_pins["vdd"][0], by_2 + sub_pins["vdd"][1]),
    )
    tap_west_m4(
        SLOT_EN_SUB_B if is_slot_b else SLOT_MEAS_EN,
        (bx_bay + sub_pins["meas_en"][0], by_2 + sub_pins["meas_en"][1]),
    )
    tap_west_m4(SLOT_CAL_EN, (bx_bay + sub_pins["cal_en"][0], by_2 + sub_pins["cal_en"][1]))
    for s in (0, 1, 2, 6, 7):
        tap_west_m4(SLOT_S0 + s, (bx_bay + sub_pins[f"s{s}"][0], by_2 + sub_pins[f"s{s}"][1]))
    tap_east_m4(7, (bx_bay + sub_pins["sub_div_out"][0], by_2 + sub_pins["sub_div_out"][1]))

    for wpin, direc in (("cal_en", "INPUT"), ("v_sub_bias", "INOUT")):
        px, py = bx_bay + sub_pins[wpin][0], by_2 + sub_pins[wpin][1]
        if is_slot_b and wpin == "cal_en":
            add_clamped_digital_pin("cal_en", "INPUT", "west", py, px, 5_400, 702_000, 6_400)
        else:
            p.route(L_M3, [(3_000, py), (px, py)], 500)
            add_pin(wpin, 3_000, py, direc, "SIGNAL")

    det_px, det_py = bx_bay + sub_pins["sub_det_out"][0], by_2 + sub_pins["sub_det_out"][1]
    p.route(L_M3, [(det_px, det_py), (macro_w - 3_000, det_py)], 520)
    add_pin("sub_det_out", macro_w - 3_000, det_py, "INOUT", "SIGNAL")

    sub_net_map = {
        "meas_en": "en_sub_b" if is_slot_b else "meas_en",
        "cal_en": "cal_en",
        "s0": "dut_sel[0]",
        "s1": "dut_sel[1]",
        "s2": "dut_sel[2]",
        "s6": "dut_sel[6]",
        "s7": "dut_sel[7]",
        "v_sub_bias": "v_sub_bias",
        "sub_det_out": "sub_det_out",
        "sub_div_out": "osc_ch_7",
        "vdd": "VDD",
        "vss": "VSS",
    }
    sub_ports = [sub_net_map[k] for k in sub_pins if k != "size_nm"]
    top_inst_spice.append(f"Xsub_bay {' '.join(sub_ports)} {sub_cell.name}")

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
    # Band 4 (`y = 1_327_000 + dy_up .. 1_737_000 + dy_up`, MX-flipped so active faces Corridor 45)
    # & Band 5 (`y = 1_750_000 + dy_up .. 2_160_000 + dy_up`, normal orientation so active faces Corridor 45)
    # -----------------------------------------------------------------------
    tile_xs = (52_000, 376_000, 700_000, 1_024_000)
    by_4 = 1_327_000 + dy_up
    by_5 = 1_750_000 + dy_up
    tile_h = 410_000

    c45_all_ys = [1_734_800 + dy_up + k * 900 for k in range(19)]
    c45_vdd_y, c45_vss_y, c45_en_y, c45_cal_y, c45_vctrl_y = c45_all_ys[:5]
    c45_div_ys = c45_all_ys[5:11]
    c45_s_ys = c45_all_ys[11:]  # 8 tracks for `dut_sel[0..7]` feeding `rf_lc_v_cal_bank`

    p.route(L_M3, [(vdd_w_x, c45_vdd_y), (vdd_e_x, c45_vdd_y)], 500)
    p.via_stack(vdd_w_x, c45_vdd_y, 42, 46, pad=580)
    p.via_stack(vdd_e_x, c45_vdd_y, 42, 46, pad=580)

    p.route(L_M3, [(vss_w_x, c45_vss_y), (vss_e_x, c45_vss_y)], 500)
    p.via_stack(vss_w_x, c45_vss_y, 42, 46, pad=580)
    p.via_stack(vss_e_x, c45_vss_y, 42, 46, pad=580)

    p.route(L_M3, [(w_tr(SLOT_EN_LC), c45_en_y), (1_032_000, c45_en_y)], 420)
    tap_west_m4(SLOT_EN_LC, (w_tr(SLOT_EN_LC), c45_en_y))

    p.route(L_M3, [(w_tr(SLOT_CAL_EN), c45_cal_y), (1_032_000, c45_cal_y)], 420)
    tap_west_m4(SLOT_CAL_EN, (w_tr(SLOT_CAL_EN), c45_cal_y))

    spiral_keepouts: list[db.Box] = []

    def drop_tile_m4(pt: tuple[int, int], x_slot: int, ty: int) -> None:
        if x_slot != pt[0]:
            p.route(L_M3, [pt, (x_slot, pt[1])], 400)
        p.via_stack(x_slot, pt[1], 42, 46, pad=560)
        p.route(L_M4, [(x_slot, pt[1]), (x_slot, ty)], 420)
        p.via_stack(x_slot, ty, 42, 46, pad=560)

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
            drop_tile_m4(div_pt, tx + 317_400, d_ty)
            p.route(L_M3, [(tx + 317_400, d_ty), (e_tr(ch_idx), d_ty)], 480)
            tap_east_m4(ch_idx, (e_tr(ch_idx), d_ty))

        if "v_ctrl" in lc_p:
            vc_pt = map4(lc_p["v_ctrl"])
            drop_tile_m4(vc_pt, tx + 316_200, c45_vctrl_y)
            p.route(L_M3, [(3_000, c45_vctrl_y), (e_tr(ESLOT_VCTRL), c45_vctrl_y)], 440)
            add_pin("v_ctrl", 3_000, c45_vctrl_y, "INOUT", "SIGNAL")
            tap_east_m4(ESLOT_VCTRL, (e_tr(ESLOT_VCTRL), c45_vctrl_y))
            top_inst_spice.append(f"X{cname} en_lc cal_en osc_ch_{ch_idx} v_ctrl VDD VSS {cname}")
        else:
            top_inst_spice.append(f"X{cname} en_lc cal_en osc_ch_{ch_idx} VDD VSS {cname}")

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

        # Non-overlapping X offsets (`-3_900..-600` vs Band 4's `+400..+3_700`) across Corridor 45
        drop_tile_m4(map5(lc_p["vss"]), tx - 600 if col > 0 else tx + 4_800, c45_vss_y)
        drop_tile_m4(map5(lc_p["vdd"]), tx - 1_700 if col > 0 else tx + 5_900, c45_vdd_y)
        drop_tile_m4(map5(lc_p["osc_en"]), tx - 2_800 if col > 0 else tx + 7_000, c45_en_y)
        drop_tile_m4(map5(lc_p["cal_en"]), tx - 3_900 if col > 0 else tx + 8_100, c45_cal_y)

        d_ty = c45_div_ys[div_tr_idx]
        drop_tile_m4(map5(lc_p["div_out"]), tx + 317_400, d_ty)
        p.route(L_M3, [(tx + 317_400, d_ty), (e_tr(ch_idx), d_ty)], 420)
        tap_east_m4(ch_idx, (e_tr(ch_idx), d_ty))
        top_inst_spice.append(f"X{cname} en_lc cal_en osc_ch_{ch_idx} VDD VSS {cname}")

    # Band 5 Col 3 (`x = 1_024_000, y = by_5`): `rf_lc_v_cal_bank` (non-spiral `80 pF` decap + varactor C-V + replicas)
    vcal_tx = tile_xs[3]
    top.insert(db.CellInstArray(vcal_cell.cell_index(), db.Trans(vcal_tx, by_5)))
    drop_tile_m4((vcal_tx + vcal_pins["v_ctrl"][0], by_5 + vcal_pins["v_ctrl"][1]), vcal_tx - 5_400, c45_vctrl_y)
    drop_tile_m4((vcal_tx + vcal_pins["vss"][0], by_5 + vcal_pins["vss"][1]), vcal_tx - 4_500, c45_vss_y)
    drop_tile_m4((vcal_tx + vcal_pins["vdd"][0], by_5 + vcal_pins["vdd"][1]), vcal_tx - 3_600, c45_vdd_y)

    for s in range(8):
        s_ty = c45_s_ys[s]
        s_xs = vcal_tx - 900 + s * 900
        drop_tile_m4((vcal_tx + vcal_pins[f"s{s}"][0], by_5 + vcal_pins[f"s{s}"][1]), s_xs, s_ty)
        p.route(L_M3, [(w_tr(SLOT_S0 + s), s_ty), (s_xs, s_ty)], 380)
        tap_west_m4(SLOT_S0 + s, (w_tr(SLOT_S0 + s), s_ty))
        if is_slot_b:
            tap_e_ctrl(3 + s, (s_xs, s_ty))

    n_phi1_y = by_5 + 411_000
    n_phi2_y = by_5 + 412_500
    n_vdut_y = by_5 + 413_900
    n_vref_y = by_5 + 415_200

    # North risers at `vcal_tx - 4_500..-1_800` (`y >= by_5 + 6_040`, >4 um above `vss`/`vdd` drops `y <= by_5 + 5_020`):
    drop_tile_m4((vcal_tx + vcal_pins["phi1"][0], by_5 + vcal_pins["phi1"][1]), vcal_tx - 4_500, n_phi1_y)
    drop_tile_m4((vcal_tx + vcal_pins["phi2"][0], by_5 + vcal_pins["phi2"][1]), vcal_tx - 3_600, n_phi2_y)
    drop_tile_m4((vcal_tx + vcal_pins["v_cbcm_dut"][0], by_5 + vcal_pins["v_cbcm_dut"][1]), vcal_tx - 2_700, n_vdut_y)
    drop_tile_m4((vcal_tx + vcal_pins["v_cbcm_ref"][0], by_5 + vcal_pins["v_cbcm_ref"][1]), vcal_tx - 1_800, n_vref_y)

    p.route(L_M3, [(w_tr(SLOT_VDUT), n_vdut_y), (vcal_tx - 2_700, n_vdut_y)], 480)
    tap_west_m4(SLOT_VDUT, (w_tr(SLOT_VDUT), n_vdut_y))

    p.route(L_M3, [(vcal_tx - 1_800, n_vref_y), (e_tr(ESLOT_VREF), n_vref_y)], 480)
    tap_east_m4(ESLOT_VREF, (e_tr(ESLOT_VREF), n_vref_y))

    for gmp in ("gm_rep_d", "gm_rep_g"):
        px, py = vcal_tx + vcal_pins[gmp][0], by_5 + vcal_pins[gmp][1]
        p.route(L_M3, [(px, py), (macro_w - 3_000, py)], 520)
        add_pin(gmp, macro_w - 3_000, py, "INOUT", "SIGNAL")

    vcal_net_map = {
        "phi1": "cbcm_phi1",
        "phi2": "cbcm_phi2",
        "v_ctrl": "v_ctrl",
        "v_cbcm_dut": "v_cbcm_dut",
        "v_cbcm_ref": "v_cbcm_ref",
        **{f"s{s}": f"dut_sel[{s}]" for s in range(8)},
        "gm_rep_d": "gm_rep_d",
        "gm_rep_g": "gm_rep_g",
        "vdd": "VDD",
        "vss": "VSS",
    }
    vcal_ports = [vcal_net_map[k] for k in vcal_pins if k != "size_nm"]
    top_inst_spice.append(f"Xvcal_bank {' '.join(vcal_ports)} {vcal_cell.name}")

    if not is_slot_b:
        # -------------------------------------------------------------------
        # Slot A Band 6 (`y = by_5 + 416_200`, North-East above non-spiral `rf_lc_v_cal_bank`!)
        # -------------------------------------------------------------------
        cb_y = by_5 + 416_200  # 2_166_200 default (top of MIM = 2_195_800, Kelvin pins at 2_197_000!)
        cb1_x, cb2_x = 1_056_000, 1_196_000
        top.insert(db.CellInstArray(cb_blank_cell.cell_index(), db.Trans(cb1_x, cb_y)))
        top.insert(db.CellInstArray(cb_mim_cell.cell_index(), db.Trans(cb2_x, cb_y)))

        vss_cb_y = cb_y + cb_blank_info["pins_nm"]["vss"][1]
        vdd_cb_y = cb_y + cb_blank_info["pins_nm"]["vdd"][1]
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

        p.route(L_M3, [(w_tr(SLOT_PHI1), n_phi1_y), (macro_w - 3_000, n_phi1_y)], 520)
        tap_west_m4(SLOT_PHI1, (w_tr(SLOT_PHI1), n_phi1_y))
        add_pin("cbcm_phi1", macro_w - 3_000, n_phi1_y, "INPUT", "SIGNAL")

        p.route(L_M3, [(w_tr(SLOT_PHI2), n_phi2_y), (macro_w - 3_000, n_phi2_y)], 520)
        tap_west_m4(SLOT_PHI2, (w_tr(SLOT_PHI2), n_phi2_y))
        add_pin("cbcm_phi2", macro_w - 3_000, n_phi2_y, "INPUT", "SIGNAL")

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
    else:
        assert omux_b_cell is not None and ext_bay_cell is not None
        # -------------------------------------------------------------------
        # Slot B (`1,500 x 2,800 um = 4.2000 mm^2`):
        #   - East `rf_osc_mux_slot_b` (`1_385_000, 735_000`)
        #   - East `cbcm_blank_pair` (`1_377_000, 1_850_000`) & `cbcm_mim_pair` (`1_377_000, 1_920_000`)
        #   - Clamped `cbcm_phi1`, `cbcm_phi2` East pins + 10 North Kelvin pins (`>= 75.2 um` clear of L8!)
        #   - Band 5B (`rf_rg_tl_rcx_bay` at `52_000, 2_168_800`)
        #   - Band 5C (`4` Extended `RF-L` tiles at `y = 2_367_000`, `>= 75.0 um` keepouts!)
        # -------------------------------------------------------------------
        omx, omy = 1_385_000, 735_000
        top.insert(db.CellInstArray(omux_b_cell.cell_index(), db.Trans(omx, omy)))
        tap_e_ctrl(12, (omx + omux_b_pins["vss"][0], omy + omux_b_pins["vss"][1]))
        tap_e_ctrl(13, (omx + omux_b_pins["vdd"][0], omy + omux_b_pins["vdd"][1]))
        tap_e_ctrl(11, (omx + omux_b_pins["p0_in"][0], omy + omux_b_pins["p0_in"][1]))
        tap_e_ctrl(0, (omx + omux_b_pins["meas_en"][0], omy + omux_b_pins["meas_en"][1]))
        tap_e_ctrl(1, (omx + omux_b_pins["en_ext_b"][0], omy + omux_b_pins["en_ext_b"][1]))
        tap_e_ctrl(2, (omx + omux_b_pins["en_sub_b"][0], omy + omux_b_pins["en_sub_b"][1]))
        for s in range(8):
            tap_e_ctrl(3 + s, (omx + omux_b_pins[f"sel_{s}"][0], omy + omux_b_pins[f"sel_{s}"][1]))
        for i in range(17):
            tap_e_ext(i, (omx + omux_b_pins[f"ext_{i}"][0], omy + omux_b_pins[f"ext_{i}"][1]))
        tap_e_ext(17, (omx + omux_b_pins["osc_out"][0], omy + omux_b_pins["osc_out"][1]))

        # Tie `rf_osc_mux_slot_b` `vss`/`vdd` (`e_ctrl_tr(12/13)`) cleanly to `vss_e_x`/`vdd_e_x` above `1_565_000`
        p.route(L_M3, [(e_ctrl_tr(12), 1_570_000), (vss_e_x, 1_570_000)], 600)
        tap_e_ctrl(12, (e_ctrl_tr(12), 1_570_000))
        p.via_stack(vss_e_x, 1_570_000, 42, 46, pad=800)

        p.route(L_M3, [(e_ctrl_tr(13), 1_572_000), (vdd_e_x, 1_572_000)], 600)
        tap_e_ctrl(13, (e_ctrl_tr(13), 1_572_000))
        p.via_stack(vdd_e_x, 1_572_000, 42, 46, pad=800)

        omux_net_map = {
            "vss": "VSS",
            "vdd": "VDD",
            "p0_in": "osc_p0_out",
            "meas_en": "meas_en",
            **{f"sel_{s}": f"dut_sel[{s}]" for s in range(8)},
            "en_ext_b": "en_ext_b",
            "en_sub_b": "en_sub_b",
            **{f"ext_{i}": f"osc_ext_{i}" for i in range(17)},
            "osc_out": "rf_osc_out",
        }
        omux_ports = [omux_net_map[k] for k in omux_b_pins if k != "size_nm"]
        top_inst_spice.append(f"Xosc_mux_b {' '.join(omux_ports)} {omux_b_cell.name}")

        # Corridor 5A (`y = 2_166_060, 2_166_940, 2_167_820`): bridge `meas_en`, `en_ext_b`, `en_sub_b`
        for w_sl, ec_sl, c5a_y in (
            (SLOT_MEAS_EN, 0, 2_166_060),
            (SLOT_EN_EXT_B, 1, 2_166_940),
            (SLOT_EN_SUB_B, 2, 2_167_820),
        ):
            p.route(L_M3, [(w_tr(w_sl), c5a_y), (e_ctrl_tr(ec_sl), c5a_y)], 380)
            tap_west_m4(w_sl, (w_tr(w_sl), c5a_y))
            tap_e_ctrl(ec_sl, (e_ctrl_tr(ec_sl), c5a_y))

        # East `cbcm_blank_pair` (`1_378_000, 1_850_000`) & `cbcm_mim_pair` (`1_378_000, 1_920_000`)
        cb1_x, cb1_y = 1_378_000, 1_850_000
        cb2_x, cb2_y = 1_378_000, 1_920_000
        top.insert(db.CellInstArray(cb_blank_cell.cell_index(), db.Trans(cb1_x, cb1_y)))
        top.insert(db.CellInstArray(cb_mim_cell.cell_index(), db.Trans(cb2_x, cb2_y)))

        cb_phi1_rx, cb_phi2_rx = 1_376_200, 1_377_150
        for cbx, cby, cbinfo, vss_ry, vdd_ry, p1_ty, p2_ty in (
            (cb1_x, cb1_y, cb_blank_info, 1_847_000, 1_848_400, 1_877_400, 1_878_600),
            (cb2_x, cb2_y, cb_mim_info, 1_916_800, 1_918_200, 1_947_400, 1_948_600),
        ):
            p.route(L_M3, [(cbx, vss_ry), (vss_e_x, vss_ry)], 800)
            p.via_stack(vss_e_x, vss_ry, 42, 46, pad=900)
            p.route(L_M3, [(cbx, vdd_ry), (vdd_e_x, vdd_ry)], 800)
            p.via_stack(vdd_e_x, vdd_ry, 42, 46, pad=900)
            drop_tile_m4((cbx + cbinfo["pins_nm"]["vss"][0], cby + cbinfo["pins_nm"]["vss"][1]), cbx + cbinfo["pins_nm"]["vss"][0], vss_ry)
            drop_tile_m4((cbx + cbinfo["pins_nm"]["vdd"][0], cby + cbinfo["pins_nm"]["vdd"][1]), cbx + cbinfo["pins_nm"]["vdd"][0], vdd_ry)

            drop_tile_m4((cbx + cbinfo["pins_nm"]["phi1"][0], cby + cbinfo["pins_nm"]["phi1"][1]), cbx + cbinfo["pins_nm"]["phi1"][0], p1_ty)
            p.route(L_M3, [(cb_phi1_rx, p1_ty), (cbx + cbinfo["pins_nm"]["phi1"][0], p1_ty)], 420)
            p.via_stack(cb_phi1_rx, p1_ty, 42, 46, pad=580)

            drop_tile_m4((cbx + cbinfo["pins_nm"]["phi2"][0], cby + cbinfo["pins_nm"]["phi2"][1]), cbx + cbinfo["pins_nm"]["phi2"][0], p2_ty)
            p.route(L_M3, [(cb_phi2_rx, p2_ty), (cbx + cbinfo["pins_nm"]["phi2"][0], p2_ty)], 420)
            p.via_stack(cb_phi2_rx, p2_ty, 42, 46, pad=580)

        p.route(L_M4, [(cb_phi1_rx, 1_877_400), (cb_phi1_rx, n_phi1_y)], 440)
        p.via_stack(cb_phi1_rx, n_phi1_y, 42, 46, pad=580)
        p.route(L_M4, [(cb_phi2_rx, 1_878_600), (cb_phi2_rx, n_phi2_y)], 440)
        p.via_stack(cb_phi2_rx, n_phi2_y, 42, 46, pad=580)

        # Clamped East `cbcm_phi1` (`n_phi1_y = 2_161_000`) & `cbcm_phi2` (`n_phi2_y = 2_162_500`)
        add_clamped_digital_pin("cbcm_phi1", "INPUT", "east", n_phi1_y, w_tr(SLOT_PHI1), 1_491_500, 2_143_000, 1_490_400)
        tap_west_m4(SLOT_PHI1, (w_tr(SLOT_PHI1), n_phi1_y))

        add_clamped_digital_pin("cbcm_phi2", "INPUT", "east", n_phi2_y, w_tr(SLOT_PHI2), 1_491_500, 2_150_500, 1_492_500)
        tap_west_m4(SLOT_PHI2, (w_tr(SLOT_PHI2), n_phi2_y))

        # 10 North Guarded Kelvin Bus pins at `y = 2_797_000`, `x = 1_477_200 + idx * 2_200` (`>= 75.2 um` East of L8!)
        north_pin_y = macro_h - 3_000
        north_map_b = (
            ("F1", cb1_x, cb1_y, cb_blank_info, "fa", 1_880_200),
            ("S1", cb1_x, cb1_y, cb_blank_info, "sa", 1_881_200),
            ("S2", cb1_x, cb1_y, cb_blank_info, "sb", 1_882_200),
            ("F2", cb1_x, cb1_y, cb_blank_info, "fb", 1_883_200),
            ("F3", cb2_x, cb2_y, cb_mim_info, "fa", 1_950_200),
            ("S3", cb2_x, cb2_y, cb_mim_info, "sa", 1_951_200),
            ("S4", cb2_x, cb2_y, cb_mim_info, "sb", 1_952_200),
            ("F4", cb2_x, cb2_y, cb_mim_info, "fb", 1_953_200),
        )
        for k_idx, (top_name, cbx, cby, cbinfo, sub_pin, k_ty) in enumerate(north_map_b):
            kx = cbx + cbinfo["pins_nm"][sub_pin][0]
            ky = cby + cbinfo["pins_nm"][sub_pin][1]
            tr_kx = 1_489_000 + k_idx * 880
            top_ty = 2_785_200 + k_idx * 920
            pin_kx = 1_477_200 + k_idx * 2_200
            drop_tile_m4((kx, ky), kx, k_ty)
            p.route(L_M3, [(kx, k_ty), (tr_kx, k_ty)], 440)
            p.via_stack(tr_kx, k_ty, 42, 46, pad=580)
            p.route(L_M4, [(tr_kx, k_ty), (tr_kx, top_ty)], 440)
            p.via_stack(tr_kx, top_ty, 42, 46, pad=580)
            if pin_kx != tr_kx:
                p.route(L_M3, [(min(pin_kx, tr_kx), top_ty), (max(pin_kx, tr_kx), top_ty)], 420)
            p.via_stack(pin_kx, top_ty, 36, 42, pad=580)
            p.route(L_M2, [(pin_kx, top_ty), (pin_kx, north_pin_y)], 440)
            p.via_stack(pin_kx, north_pin_y, 36, 42, pad=740)
            add_pin(top_name, pin_kx, north_pin_y, "INOUT", "SIGNAL")

        gx_pin = 1_477_200 + 8 * 2_200  # 1_494_800
        gs_pin = 1_477_200 + 9 * 2_200  # 1_497_000
        gs_tap_y = north_pin_y - 4_200
        p.route(L_M3, [(1_476_600, 2_784_300), (gx_pin, 2_784_300)], 440)
        p.via_stack(gx_pin, 2_784_300, 36, 42, pad=600)
        p.route(L_M2, [(gx_pin, 2_784_300), (gx_pin, north_pin_y)], 440)
        p.via_stack(gx_pin, north_pin_y, 36, 42, pad=740)
        add_pin("GUARD", gx_pin, north_pin_y, "INOUT", "SIGNAL")

        p.route(L_M2, [(gx_pin, gs_tap_y), (gs_pin, gs_tap_y)], 400)
        p.box(L_M2, gs_pin - 200, gs_tap_y - 200, gs_pin + 200, north_pin_y + 400)
        p.box(L_M2_RES, gs_pin - 200, north_pin_y - 3_300, gs_pin + 200, north_pin_y - 1_300)
        p.via_stack(gs_pin, north_pin_y, 36, 42, pad=740)
        add_pin("GUARD_SENSE", gs_pin, north_pin_y, "INOUT", "SIGNAL")

        # Band 5B (`y = 2_168_200 .. 2_358_200`): `rf_rg_tl_rcx_bay` (`1,390 x 190 um`)
        by_5b = 2_168_200
        top.insert(db.CellInstArray(ext_bay_cell.cell_index(), db.Trans(bx_bay, by_5b)))
        sv_vss_pt = (bx_bay + ext_bay_pins["vss"][0], by_5b + ext_bay_pins["vss"][1])
        sv_vdd_pt = (bx_bay + ext_bay_pins["vdd"][0], by_5b + ext_bay_pins["vdd"][1])
        p.route(L_M3, [(vss_w_x, sv_vss_pt[1]), sv_vss_pt], 720)
        p.via_stack(vss_w_x, sv_vss_pt[1], 42, 46, pad=760)
        p.route(L_M3, [(vdd_w_x, sv_vdd_pt[1]), sv_vdd_pt], 720)
        p.via_stack(vdd_w_x, sv_vdd_pt[1], 42, 46, pad=760)
        tap_west_m4(SLOT_EN_EXT_B, (bx_bay + ext_bay_pins["osc_en"][0], by_5b + ext_bay_pins["osc_en"][1]))
        tap_west_m4(SLOT_PHI1, (bx_bay + ext_bay_pins["phi1"][0], by_5b + ext_bay_pins["phi1"][1]))
        tap_west_m4(SLOT_PHI2, (bx_bay + ext_bay_pins["phi2"][0], by_5b + ext_bay_pins["phi2"][1]))
        tap_west_m4(SLOT_VDUT, (bx_bay + ext_bay_pins["v_cbcm_dut"][0], by_5b + ext_bay_pins["v_cbcm_dut"][1]))
        for s in range(8):
            tap_west_m4(SLOT_S0 + s, (bx_bay + ext_bay_pins[f"s{s}"][0], by_5b + ext_bay_pins[f"s{s}"][1]))

        # Connect `rf_rg_tl_rcx_bay` `v_cbcm_ref` East port down at `x = 1_444_500` to `n_vref_y`
        sv_vref_pt = (bx_bay + ext_bay_pins["v_cbcm_ref"][0], by_5b + ext_bay_pins["v_cbcm_ref"][1])
        drop_tile_m4(sv_vref_pt, 1_444_500, n_vref_y)
        p.route(L_M3, [(e_tr(ESLOT_VREF), n_vref_y), (1_444_500, n_vref_y)], 480)

        for i in range(13):
            tap_e_ext(4 + i, (bx_bay + ext_bay_pins[f"ext_ro_{i}"][0], by_5b + ext_bay_pins[f"ext_ro_{i}"][1]))

        ext_bay_net_map = {
            "osc_en": "en_ext_b",
            "phi1": "cbcm_phi1",
            "phi2": "cbcm_phi2",
            "v_cbcm_dut": "v_cbcm_dut",
            "v_cbcm_ref": "v_cbcm_ref",
            **{f"s{s}": f"dut_sel[{s}]" for s in range(8)},
            **{f"ext_ro_{i}": f"osc_ext_{4 + i}" for i in range(13)},
            "vdd": "VDD",
            "vss": "VSS",
        }
        ext_bay_ports = [ext_bay_net_map[k] for k in ext_bay_pins if k != "size_nm"]
        top_inst_spice.append(f"Xext_bay {' '.join(ext_bay_ports)} {ext_bay_cell.name}")

        # Band 5C (`y = 2_367_000 .. 2_800_000`): `4` Extended `RF-L` spiral tiles (`>= 75.0 um` keepouts!)
        by_5c = 2_367_000
        c5c_vss_y, c5c_vdd_y = 2_358_100, 2_359_150
        c5c_en_y, c5c_cal_y = 2_360_150, 2_361_100
        c5c_div_ys = [2_362_050 + k * 950 for k in range(4)]

        p.route(L_M3, [(vss_w_x, c5c_vss_y), (vss_e_x, c5c_vss_y)], 560)
        p.via_stack(vss_w_x, c5c_vss_y, 42, 46, pad=640)
        p.via_stack(vss_e_x, c5c_vss_y, 42, 46, pad=640)

        p.route(L_M3, [(vdd_w_x, c5c_vdd_y), (vdd_e_x, c5c_vdd_y)], 560)
        p.via_stack(vdd_w_x, c5c_vdd_y, 42, 46, pad=640)
        p.via_stack(vdd_e_x, c5c_vdd_y, 42, 46, pad=640)

        p.route(L_M3, [(w_tr(SLOT_EN_EXT_B), c5c_en_y), (1_130_000, c5c_en_y)], 400)
        tap_west_m4(SLOT_EN_EXT_B, (w_tr(SLOT_EN_EXT_B), c5c_en_y))

        p.route(L_M3, [(w_tr(SLOT_CAL_EN), c5c_cal_y), (1_130_000, c5c_cal_y)], 400)
        tap_west_m4(SLOT_CAL_EN, (w_tr(SLOT_CAL_EN), c5c_cal_y))

        ext_tile_xs = (56_000, 437_000, 801_000, 1_121_000)
        for col, sv_spec in enumerate(SLOT_B_LC_SPECS):
            cname = sv_spec[0]
            tw = sv_spec[6]
            sv_c, sv_p = ext_lc_tiles[cname]
            tx = ext_tile_xs[col]
            top.insert(db.CellInstArray(sv_c.cell_index(), db.Trans(tx, by_5c)))
            kx0, ky0, kx1, ky1 = sv_p["keepout_local_nm"]
            ko_x0 = 0 if col == 0 else max(0, tx + kx0)
            ko_y1 = macro_h if col in (0, 1) else min(macro_h, by_5c + ky1)
            spiral_keepouts.append(db.Box(ko_x0, by_5c + ky0, min(macro_w, tx + kx1), ko_y1))

            drop_tile_m4((tx + sv_p["vss"][0], by_5c + sv_p["vss"][1]), tx - 1_100, c5c_vss_y)
            drop_tile_m4((tx + sv_p["vdd"][0], by_5c + sv_p["vdd"][1]), tx - 2_200, c5c_vdd_y)
            drop_tile_m4((tx + sv_p["osc_en"][0], by_5c + sv_p["osc_en"][1]), tx - 3_300, c5c_en_y)
            drop_tile_m4((tx + sv_p["cal_en"][0], by_5c + sv_p["cal_en"][1]), tx - 4_400 if col > 0 else tx + 1_200, c5c_cal_y)

            d_ty = c5c_div_ys[col]
            div_drop_x = tx + tw - 1_500
            drop_tile_m4((tx + sv_p["div_out"][0], by_5c + sv_p["div_out"][1]), div_drop_x, d_ty)
            p.route(L_M3, [(div_drop_x, d_ty), (e_ext_tr(col), d_ty)], 440)
            tap_e_ext(col, (e_ext_tr(col), d_ty))
            top_inst_spice.append(f"X{cname} en_ext_b cal_en osc_ext_{col} VDD VSS {cname}")

    top_inst_spice.extend(
        [
            f"Xcbcm_blank F1 S1 F2 S2 cbcm_phi1 cbcm_phi2 VDD VSS {cb_blank_cell.name}",
            f"Xcbcm_mim F3 S3 F4 S4 cbcm_phi1 cbcm_phi2 VDD VSS {cb_mim_cell.name}",
            "Rguard_chk GUARD GUARD_SENSE rm2 l=2u w=0.4u",
        ]
    )

    # Draw vertical M4 spans across West and East perimeter channels
    for slot, ys in w_spans.items():
        if len(ys) >= 2:
            p.route(L_M4, [(w_tr(slot), min(ys)), (w_tr(slot), max(ys))], 420)
    for slot, ys in e_spans.items():
        if len(ys) >= 2:
            p.route(L_M4, [(e_tr(slot), min(ys)), (e_tr(slot), max(ys))], 460)
    for slot, ys in e_ctrl_spans.items():
        if len(ys) >= 2:
            p.route(L_M4, [(e_ctrl_tr(slot), min(ys)), (e_ctrl_tr(slot), max(ys))], 420)
    for slot, ys in e_ext_spans.items():
        if len(ys) >= 2:
            p.route(L_M4, [(e_ext_tr(slot), min(ys)), (e_ext_tr(slot), max(ys))], 420)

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
        balance_beol_38_55=is_slot_b,
    )

    gds_path = out_dir / f"{MACRO}.gds"
    gds_sha = write_deterministic_gds(ly, gds_path)

    deduped_sub_spice = _dedupe_subckts(spice_blocks)
    pin_order = [pin["name"] for pin in pins]
    ver_label = "v3-slot-b" if is_slot_b else "v2"
    spice_title = (
        f"* {MACRO}: GF180MCU-D v3 Slot B Extended RF & OpenRCX Characterization Macro LVS reference netlist"
        if is_slot_b
        else f"* {MACRO}: GF180MCU-D v2 Full Ratified RF Characterization Macro LVS reference netlist"
    )
    spice_text = "\n".join(
        [
            spice_title,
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
    (out_dir / f"{MACRO}.lef").write_text(
        render_lef(ly, top, pins, macro_w, macro_h, emit_antenna_attrs=is_slot_b)
    )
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

    rf_t_duts = (60 + 24) if is_slot_b else (84 if include_ldmos else 60)
    slot_b_extra_duts = (4 + 2 + 15 + 3) if is_slot_b else 0  # +4 RF-L, +2 Stacked-TL, +15 OpenRCX, +3 Pad/ESD (+24 R_g in rf_t_duts = +48 total)
    total_rf_duts = 6 + 5 + 8 + 8 + rf_t_duts + 2 + 4 + 5 + slot_b_extra_duts
    families_dict: dict[str, object] = {
        "RF-L": {
            "spirals": 10 if is_slot_b else 6,
            "cells": [
                *(s[0] for s in LC_SPIRAL_SPECS if not s[5]),
                *((s[0] for s in SLOT_B_LC_SPECS) if is_slot_b else ()),
            ],
            "keepout_um": 75.0 if is_slot_b else 50.0,
        },
        "RF-V": {"duts": 5, "vco": "rf_v_lc_vco", "decap_pf": 80.0},
        "RF-TL": {
            "lines": 10 if is_slot_b else 8,
            "k1_rings": 10 if is_slot_b else 8,
            "ref_rings": 2 if is_slot_b else 1,
        },
        "RF-SUB": {"pairs": 8, "spacings_um": [50, 100, 200, 500]},
        "RF-T": {
            "duts": rf_t_duts,
            "k1_rings": 20 if is_slot_b else 12,
            "ref_rings": 5 if is_slot_b else 3,
            "ldmos_gated": not include_ldmos,
        },
        "RF-M": {"duts": 2, "sizes_um": ["10x10", "25x25"]},
        "RF-S": {"duts": 4, "decap_pf": 250.0},
        "RF-R": {"duts": 5, "types": ["ppolyf_u", "ppolyf_u_1k", "npolyf_u", "nplus_u", "pplus_u"]},
        "RF-INFRA": {"cbcm_blank_pair": 1, "osc_mux_channels": 48 if is_slot_b else 32},
        "DEF": {"def_ms": 4, "def_mc": 4, "def_mim_um2": 3750, "def_go_03v3_um2": 3750, "def_go_06v0_um2": 3750},
    }
    if is_slot_b:
        families_dict["RF-RCX"] = {"combs_m2_m5": 12, "parallel_plates": 3}
        families_dict["RF-PAD-ESD"] = {
            "pad_bare_60x60": 1,
            "pad_esd_60x60": 1,
            "esd_only_witness": 1,
        }
    manifest = {
        "macro": MACRO,
        "version": ver_label,
        **({"variant": "slot_b"} if is_slot_b else {}),
        "pdk_variant": "gf180mcuD",
        "metal_stack": "5LM_11K_MIM_OptionB_2fF",
        "include_ldmos": include_ldmos,
        "size_um": [macro_w / 1000.0, macro_h / 1000.0],
        "area_mm2": round((macro_w / 1e6) * (macro_h / 1e6), 4),
        "gds_sha256": gds_sha,
        "pin_count": len(pins),
        "rf_dut_count": total_rf_duts,
        "families": families_dict,
        "standalone_cells": standalone_cells,
        "subcells": sub_infos,
        "density_fill": fill_receipt,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None, help="Output build directory")
    parser.add_argument(
        "--variant",
        choices=("slot_a", "slot_b", "slot-a", "slot-b"),
        default="slot_a",
        help="Macro footprint/content variant: 'slot_a' (1400x2200 um, default) or 'slot_b' (1500x2800 um extended RF/RCX profile)",
    )
    parser.add_argument(
        "--profile",
        choices=("slot_a", "slot_b", "slot-a", "slot-b"),
        default=None,
        help="Alias for --variant ('slot-a' or 'slot-b')",
    )
    parser.add_argument(
        "--include-ldmos",
        action="store_true",
        default=False,
        help="Include 10v0_asym LDMOS (24 DUTs; off by default for stock open_pdks 90e033b shuttle precheck/Magic compatibility; see DR-0001)",
    )
    args = parser.parse_args()
    variant = normalize_variant(args.variant, args.profile)
    out_dir = args.out if args.out is not None else (DEFAULT_OUT_SLOT_B if variant == "slot_b" else DEFAULT_OUT)
    manifest = build_macro(out_dir, include_ldmos=args.include_ldmos, variant=variant)
    print(
        f"Generated {manifest['macro']} {manifest['version']} "
        f"({manifest['size_um'][0]:.1f} x {manifest['size_um'][1]:.1f} um = {manifest['area_mm2']} mm^2, "
        f"{manifest['rf_dut_count']} RF DUTs, {manifest['pin_count']} pins, sha256={manifest['gds_sha256'][:16]}...)"
    )


if __name__ == "__main__":
    main()
