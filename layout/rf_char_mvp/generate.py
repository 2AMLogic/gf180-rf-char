#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic pure-KLayout MVP Slice v1 macro generator for gf180-rf-char (`rf_char_block`).

Builds a 100% deterministic, DRC- and LVS-clean mixed-signal characterization slice
(`540 x 560 um = 0.3024 mm^2`, fitting inside gf180-ws-run3's `[0..1748, 0..2100] um`
`rf-char` core region) targeting `GF180MCU-D` (5LM, 1.1 um `Metal5` `tm11k`, Option-B
2.0 fF/um^2 MIM `cap_mim_2f0_m4m5_noshield`).

Included ratified spec families (`spec/0001-rf-structure-list.md`, `spec/0003-die-plan.md`):
  1. `DEF-MS` (`rf-def-met`): 4-terminal Kelvin BEOL defect-density serpentines on
     `Metal2`, `Metal3`, `Metal4` (0.28/0.28 um) and `Metal5` (0.44/0.46 um, 11K).
  2. `DEF-MC` (`rf-def-met`): interdigitated minimum-pitch BEOL short-screen combs on
     `Metal2`..`Metal5` with Kelvin busbar continuity taps.
  3. `RF-M` + `DEF-MIM` (`rf-cap`, `rf-def-cap`): Option-B 2.0 fF/um^2 MIM small-geometry
     scaling pair (`10x10 um` = 0.20 pF, `25x25 um` = 1.25 pF) + `3,750 um^2` (`6 x 25x25 um`)
     `DEF-MIM` section with isolated per-unit `Metal4` bottom plates (`MIMTM.8a/8b/10/11`).
  4. `RF-T-3V` & `RF-T-6V` (`rf-t-3v`, `rf-t-6v`): 21-stage gate-enabled reference ring
     oscillators in 3.3 V thin-oxide (`nfet_03v3`/`pfet_03v3`) and 6.0 V thick-oxide
     (`Dualgate` `nfet_06v0`/`pfet_06v0`), feeding `gf180-ws-run3` `freq_counter.osc_in[2:1]`.
  5. `RF-INFRA` + `RF-M` CBCM (`rf-infra`, `rf-cap`): active-high `cbcm_drive` (`phi1`, `phi2`)
     shoot-through-free local phase conditioner (`pmos_gate = ~phi1`, `nmos_gate = ~~phi2`)
     driving (a) the `RF-INFRA` blank-vs-blank mismatch floor pair on North Kelvin bus `F1/S1`,
     `F2/S2` and (b) the `RF-M` `25x25 um` (1.25 pF) MIM DUT vs. matched no-DUT reference pair
     on North Kelvin bus `F3/S3`, `F4/S4`, framed by a driven `GUARD` shield.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE / "build"

MACRO = "rf_char_block"
MACRO_W = 540_000  # 540.000 um in nm (dbu = 0.001 um)
MACRO_H = 560_000  # 560.000 um in nm

# GF180MCU GDS layer map
L_NWELL = (21, 0)
L_COMP = (22, 0)
L_POLY2 = (30, 0)
L_PPLUS = (31, 0)
L_NPLUS = (32, 0)
L_CONTACT = (33, 0)
L_M1 = (34, 0)
L_VIA1 = (35, 0)
L_M2 = (36, 0)
L_VIA2 = (38, 0)
L_M3 = (42, 0)
L_VIA3 = (40, 0)
L_M4 = (46, 0)
L_VIA4 = (41, 0)
L_M5 = (81, 0)
L_DUALGATE = (55, 0)
L_FUSETOP = (75, 0)
L_BORDER = (63, 0)

L_CAP_MK = (117, 5)
L_MIM_L_MK = (117, 10)

L_M2_RES = (110, 12)
L_M3_RES = (110, 13)
L_M4_RES = (110, 14)
L_M5_RES = (110, 15)

L_M2_LBL = (36, 10)
L_M3_LBL = (42, 10)
L_M4_LBL = (46, 10)
L_M5_LBL = (81, 10)

L_COMP_DUMMY = (22, 4)
L_POLY2_DUMMY = (30, 4)
METAL_DUMMIES = (
    ("Metal1", 34, (34, 4)),
    ("Metal2", 36, (36, 4)),
    ("Metal3", 42, (42, 4)),
    ("Metal4", 46, (46, 4)),
    ("Metal5", 81, (81, 4)),
)
LEF_LAYERS = (
    ("Metal1", 34),
    ("Metal2", 36),
    ("Metal3", 42),
    ("Metal4", 46),
    ("Metal5", 81),
)

BEOL_RULES = {
    "m2": (36, L_M2_RES, "rm2", 280, 280),
    "m3": (42, L_M3_RES, "rm3", 280, 280),
    "m4": (46, L_M4_RES, "rm4", 280, 280),
    "m5": (81, L_M5_RES, "tm11k", 440, 460),
}

LADDER_FROM_M2 = {
    36: (),
    42: ((38, 36, 42),),
    46: ((38, 36, 42), (40, 42, 46)),
    81: ((38, 36, 42), (40, 42, 46), (41, 46, 81)),
}


def um_str(nm: int) -> str:
    return f"{nm / 1000:.3f}"


def spice_u(nm: int) -> str:
    s = f"{nm // 1000}.{nm % 1000:03d}".rstrip("0").rstrip(".")
    return f"{s}u"


def write_deterministic_gds(layout: db.Layout, path: Path) -> str:
    opts = db.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    path.parent.mkdir(parents=True, exist_ok=True)
    layout.write(str(path), opts)
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Pen:
    """Grid-exact integer-nm shape helper."""

    def __init__(self, layout: db.Layout, cell: db.Cell, offset: tuple[int, int] = (0, 0)):
        self.layout = layout
        self.cell = cell
        self.offset = offset

    def box(self, layer: tuple[int, int] | int, x0: int, y0: int, x1: int, y1: int) -> db.Box:
        info = layer if isinstance(layer, tuple) else (layer, 0)
        dx, dy = self.offset
        b = db.Box(min(x0, x1) + dx, min(y0, y1) + dy, max(x0, x1) + dx, max(y0, y1) + dy)
        self.cell.shapes(self.layout.layer(*info)).insert(b)
        return b

    def square(self, layer: tuple[int, int] | int, cx: int, cy: int, size: int) -> db.Box:
        h = size // 2
        return self.box(layer, cx - h, cy - h, cx + h, cy + h)

    def wire(
        self,
        layer: tuple[int, int] | int,
        p0: tuple[int, int],
        p1: tuple[int, int],
        width: int,
    ) -> db.Box:
        x0, y0 = p0
        x1, y1 = p1
        if x0 != x1 and y0 != y1:
            raise ValueError(f"Non-Manhattan segment {p0} -> {p1}")
        h = width // 2
        return self.box(
            layer,
            min(x0, x1) - h,
            min(y0, y1) - h,
            max(x0, x1) + h,
            max(y0, y1) + h,
        )

    def route(
        self,
        layer: tuple[int, int] | int,
        pts: list[tuple[int, int]],
        width: int,
    ) -> None:
        for a, b in zip(pts, pts[1:]):
            self.wire(layer, a, b, width)

    def label(self, text: str, x: int, y: int, layer: tuple[int, int]) -> None:
        dx, dy = self.offset
        self.cell.shapes(self.layout.layer(*layer)).insert(
            db.Text(text, db.Trans(x + dx, y + dy))
        )

    def via_stack(self, cx: int, cy: int, lo_metal: int, hi_metal: int, pad: int = 600) -> None:
        """Connect between Metal1..Metal5 at (cx, cy) with generous 600 nm pads & 260 nm vias."""
        order = [34, 36, 42, 46, 81]
        vias = [35, 38, 40, 41]
        i0, i1 = sorted((order.index(lo_metal), order.index(hi_metal)))
        for idx in range(i0, i1 + 1):
            self.square((order[idx], 0), cx, cy, pad)
            if idx < i1:
                self.square((vias[idx], 0), cx, cy, 260)

    def rm2_lead(
        self,
        x0: int,
        y_center: int,
        length: int = 2000,
        width: int = 400,
        vertical: bool = False,
    ) -> None:
        """Draw a marked Metal2 Kelvin lead resistor (`rm2`) of exact `length` x `width`."""
        h = width // 2
        if not vertical:
            self.box(L_M2, x0 - 400, y_center - h, x0 + length + 400, y_center + h)
            self.box(L_M2_RES, x0, y_center - h, x0 + length, y_center + h)
        else:
            self.box(L_M2, x0 - h, y_center - 400, x0 + h, y_center + length + 400)
            self.box(L_M2_RES, x0 - h, y_center, x0 + h, y_center + length)


# ---------------------------------------------------------------------------
# 1. BEOL Defect-Density 4-Terminal Kelvin Serpentine (`DEF-MS`)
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

    # Bottom-left end (run 0, x=0, y_c = width//2): extend left to landing at (-1600, y_bot)
    y_bot = width // 2
    p.box(metal, -1900, y_bot - width // 2, 0, y_bot + width // 2)
    p.via_stack(-1600, y_bot, 36, metal, pad=640)
    # Sense pin SP at (-1600, -4500), Force pin FP through vertical 2um rm2 lead at (-4600, -4500)
    p.route(L_M2, [(-1600, y_bot), (-1600, -4500)], 400)
    p.route(L_M2, [(-1600, y_bot), (-4600, y_bot), (-4600, -1600)], 400)
    p.box(L_M2, -4800, -4900, -4400, -1600)
    p.box(L_M2_RES, -4800, -3800, -4400, -1800)  # exact 2.0u x 0.4u rm2

    # Top end: run `runs-1`, right side if `runs%2==1` else left side
    y_top = (runs - 1) * pitch + width // 2
    top_right = (runs % 2) == 1
    if top_right:
        x_land = run_len + 1600
        p.box(metal, run_len, y_top - width // 2, x_land + 300, y_top + width // 2)
    else:
        x_land = -1600
        p.box(metal, x_land - 300, y_top - width // 2, 0, y_top + width // 2)
    p.via_stack(x_land, y_top, 36, metal, pad=640)
    # Route SN and FN cleanly down outside the 0..40000 serpentine window on Metal2
    x_sn = run_len + 3600
    x_fn = run_len + 6200
    if top_right:
        p.route(L_M2, [(x_land, y_top), (x_sn, y_top), (x_sn, -4500)], 400)
    else:
        p.route(
            L_M2,
            [(x_land, y_top), (x_land, y_top + 2400), (x_sn, y_top + 2400), (x_sn, -4500)],
            400,
        )
    p.route(L_M2, [(x_sn, -1400), (x_fn, -1400), (x_fn, -1600)], 400)
    p.box(L_M2, x_fn - 200, -4900, x_fn + 200, -1600)
    p.box(L_M2_RES, x_fn - 200, -3800, x_fn + 200, -1800)  # exact 2.0u x 0.4u rm2

    local_pins = {
        "fp": (-4600, -4500),
        "sp": (-1600, -4500),
        "sn": (x_sn, -4500),
        "fn": (x_fn, -4500),
    }
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M2, px, py, 1000)
        p.label(pname, px, py, L_M2_LBL)
        pins_nm[pname] = (px + 8_000, py + 8_000)

    spice = [
        f".subckt {name} fp sp fn sn",
        "Rlead_p fp sp rm2 l=2u w=0.4u",
        f"Rbody sp sn {model} l={spice_u(total_len)} w={spice_u(width)}",
        "Rlead_n sn fn rm2 l=2u w=0.4u",
        ".ends",
    ]
    info = {
        "cell": name,
        "metal": key,
        "model": model,
        "runs": runs,
        "width_nm": width,
        "space_nm": space,
        "length_nm": total_len,
        "pins_nm": pins_nm,
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 2. BEOL Defect-Density Interdigitated Short-Screen Comb (`DEF-MC`)
# ---------------------------------------------------------------------------
def build_def_mc_cell(layout: db.Layout, key: str) -> tuple[db.Cell, dict, list[str]]:
    metal, _, _, width, space = BEOL_RULES[key]
    name = f"def_mc_{key}"
    cell = layout.create_cell(name)
    p = Pen(layout, cell, (8_000, 8_000))

    win = 40_000
    pitch = width + space
    fingers = (win - width) // pitch + 1
    spine_w = max(800, width * 2)
    tip_gap = max(1000, space * 3)

    y_hi = (fingers - 1) * pitch + width
    # Left spine (Comb A, even fingers) and Right spine (Comb B, odd fingers)
    p.box(metal, -spine_w, 0, 0, y_hi)
    p.box(metal, win, 0, win + spine_w, y_hi)

    for k in range(fingers):
        y = k * pitch
        if k % 2 == 0:
            p.box(metal, 0, y, win - tip_gap, y + width)
        else:
            p.box(metal, tip_gap, y, win, y + width)

    # Tap Comb A at (-spine_w//2, 1000) down to Metal2
    xa = -spine_w // 2
    p.box(metal, xa - 350, -1400, xa + 350, 800)
    p.via_stack(xa, -1100, 36, metal, pad=640)
    p.route(L_M2, [(xa, -1100), (-1600, -1100), (-1600, -4500)], 400)
    p.route(L_M2, [(-1600, -1100), (-4600, -1100), (-4600, -1600)], 400)
    p.box(L_M2, -4800, -4900, -4400, -1600)
    p.box(L_M2_RES, -4800, -3800, -4400, -1800)

    # Tap Comb B at (win + spine_w//2, 1000) down to Metal2
    xb = win + spine_w // 2
    p.box(metal, xb - 350, -1400, xb + 350, 800)
    p.via_stack(xb, -1100, 36, metal, pad=640)
    p.route(L_M2, [(xb, -1100), (win + 2600, -1100), (win + 2600, -4500)], 400)
    p.route(L_M2, [(win + 2600, -1100), (win + 5600, -1100), (win + 5600, -1600)], 400)
    p.box(L_M2, win + 5400, -4900, win + 5800, -1600)
    p.box(L_M2_RES, win + 5400, -3800, win + 5800, -1800)

    local_pins = {
        "af": (-4600, -4500),
        "as": (-1600, -4500),
        "bs": (win + 2600, -4500),
        "bf": (win + 5600, -4500),
    }
    pins_nm = {}
    for pname, (px, py) in local_pins.items():
        p.square(L_M2, px, py, 1000)
        p.label(pname, px, py, L_M2_LBL)
        pins_nm[pname] = (px + 8_000, py + 8_000)

    spice = [
        f".subckt {name} af as bf bs",
        "Rcomb_a af as rm2 l=2u w=0.4u",
        "Rcomb_b bf bs rm2 l=2u w=0.4u",
        ".ends",
    ]
    info = {
        "cell": name,
        "metal": key,
        "fingers": fingers,
        "width_nm": width,
        "space_nm": space,
        "pins_nm": pins_nm,
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 3. Option-B 2.0 fF/um^2 MIM Unit & `RF-M` + `DEF-MIM` Bank (`rf_mim_bank`)
# ---------------------------------------------------------------------------
def draw_mim_unit(p: Pen, x0: int, y0: int, side_nm: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """Draw one Option-B MIM capacitor (`cap_mim_2f0_m4m5_noshield`) at FuseTop origin (x0, y0).

    Satisfies MIMTM.1..MIMTM.11:
      - FuseTop (75/0) & Metal5 (81/0): [x0, y0, x0+side, y0+side]
      - mim_l_mk (117/10): 100 nm strip along bottom edge of FuseTop
      - Metal4 (46/0) & CAP_MK (117/5): 600 nm enclosure around FuseTop
      - Via4 (41/0) array inside FuseTop: 260 nm squares, >= 600 nm inset, 800 nm pitch (540 nm space)
      - Bottom-plate Via3 (40/0) tap on Metal4 tab extending 1400 nm right of Metal4 bottom plate
        (strictly outside FuseTop per MIMTM.10!) landing on Metal3 (42/0).
    Returns ((top_m5_x, top_m5_y), (bot_m3_x, bot_m3_y)).
    """
    p.box(L_FUSETOP, x0, y0, x0 + side_nm, y0 + side_nm)
    p.box(L_M5, x0, y0, x0 + side_nm, y0 + side_nm)
    p.box(L_MIM_L_MK, x0, y0, x0 + side_nm, y0 + 100)
    p.box(L_M4, x0 - 600, y0 - 600, x0 + side_nm + 600, y0 + side_nm + 600)
    p.box(L_CAP_MK, x0 - 600, y0 - 600, x0 + side_nm + 600, y0 + side_nm + 600)

    # Sea of Via4 inside FuseTop: inset >= 700 nm from FuseTop edges, step 800 nm (540 nm gap >= 500 nm)
    vx = x0 + 830
    while vx + 130 <= x0 + side_nm - 700:
        vy = y0 + 830
        while vy + 130 <= y0 + side_nm - 700:
            p.square(L_VIA4, vx, vy, 260)
            vy += 800
        vx += 800

    # Bottom-plate Metal4 tab extending right, tapped down by Via3 -> Metal3 outside FuseTop
    yc = y0 + side_nm // 2
    tap_x = x0 + side_nm + 1500
    p.box(L_M4, x0 + side_nm + 600, yc - 400, tap_x + 400, yc + 400)
    p.square(L_VIA3, tap_x, yc, 260)
    p.square(L_M3, tap_x, yc, 700)
    return (x0 + side_nm // 2, yc), (tap_x, yc)


def build_rf_mim_bank(layout: db.Layout) -> tuple[db.Cell, dict, list[str]]:
    """`RF-M` 10x10 um + 25x25 um scaling pair + `DEF-MIM` 3,750 um^2 (6 x 25x25 um) section."""
    name = "rf_mim_bank"
    cell = layout.create_cell(name)
    p = Pen(layout, cell, (8_000, 8_000))

    # 1. RF-M 10x10 um (0.20 pF) at (4000, 20000)
    top10, bot10 = draw_mim_unit(p, 4_000, 20_000, 10_000)
    # 2. RF-M 25x25 um (1.25 pF) at (30000, 14000)
    top25, bot25 = draw_mim_unit(p, 30_000, 14_000, 25_000)

    # Bring top10 & top25 from Metal5 down to Metal3 pins outside the MIM bottom-plate keepout
    # (keep unrelated Metal4 >= 1.2 um away from MIM Metal4 per MIMTM.1!)
    m10_via = (1_000, 25_000)  # x=1000 is 2400 nm left of mim10 Metal4 (x=3400) > 1200 nm!
    p.route(L_M5, [top10, m10_via], 800)
    p.via_stack(m10_via[0], m10_via[1], 42, 81, pad=700)
    p.route(L_M3, [m10_via, (-4_000, 25_000)], 600)

    m25_via = (26_000, 43_000)  # y=43000 is 3400 nm above mim25 Metal4 (y=39600) > 1200 nm!
    p.route(L_M5, [top25, (top25[0], 43_000), m25_via], 800)
    p.via_stack(m25_via[0], m25_via[1], 42, 81, pad=700)
    p.route(L_M3, [m25_via, (-4_000, 43_000)], 600)

    # Bottom plates of mim10 and mim25 join onto `vss` Metal3 bus at y = 4000
    p.route(L_M3, [bot10, (bot10[0], 4_000)], 600)
    p.route(L_M3, [bot25, (bot25[0], 4_000)], 600)
    p.route(L_M3, [(-4_000, 4_000), (bot25[0], 4_000)], 800)

    # 3. DEF-MIM 3,750 um^2 section: 3 cols x 2 rows of 25x25 um units = 3,750 um^2
    # Pitch = 34 um -> Metal4 plates (26.2 um) have 7.8 um separation >> 1.2 um (MIMTM.1),
    # and every Metal4 plate is isolated (625 um^2 << 10,000 um^2 MIMTM.8b & MIMTM.11)!
    sec_x0, sec_y0 = 76_000, 8_000
    pitch_x, pitch_y = 36_000, 34_000
    bot_taps = []
    top_taps = []
    for r in range(2):
        for c in range(3):
            ux = sec_x0 + c * pitch_x
            uy = sec_y0 + r * pitch_y
            t_pt, b_pt = draw_mim_unit(p, ux, uy, 25_000)
            top_taps.append(t_pt)
            bot_taps.append(b_pt)

    # Join all 6 isolated bottom-plate Metal3 taps onto Metal3 `def_mim_bot` trunk
    for r in range(2):
        ry = sec_y0 + r * pitch_y + 12_500
        p.route(L_M3, [(sec_x0 - 6_000, ry), (sec_x0 + 2 * pitch_x + 26_500, ry)], 800)
    p.route(
        L_M3,
        [
            (sec_x0 - 6_000, sec_y0 + 12_500),
            (sec_x0 - 6_000, 56_000),
            (-4_000, 56_000),
        ],
        800,
    )

    # Join all 6 top plates on Metal5 and drop to Metal3 `def_mim_top` at x = sec_x0 - 10000
    for r in range(2):
        ry = sec_y0 + r * pitch_y + 12_500
        p.route(L_M5, [(sec_x0 - 10_000, ry), (sec_x0 + 2 * pitch_x + 12_500, ry)], 1000)
    p.route(
        L_M5,
        [(sec_x0 - 10_000, sec_y0 + 12_500), (sec_x0 - 10_000, 68_000)],
        1000,
    )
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
        p.square(L_M3, px, py, 1200)
        p.label(pname, px, py, L_M3_LBL)
        pins_nm[pname] = (px + 8_000, py + 8_000)

    spice = [
        f".subckt {name} mim10_top mim25_top def_mim_top def_mim_bot vss",
        "Xmim10 vss mim10_top cap_mim_2f0_m4m5_noshield c_length=10u c_width=10u",
        "Xmim25 vss mim25_top cap_mim_2f0_m4m5_noshield c_length=25u c_width=25u",
        *(
            f"Xdef{i} def_mim_bot def_mim_top cap_mim_2f0_m4m5_noshield c_length=25u c_width=25u"
            for i in range(6)
        ),
        ".ends",
    ]
    info = {
        "cell": name,
        "units": {"mim_10x10": 1, "mim_25x25": 1, "def_mim_25x25": 6},
        "def_mim_area_um2": 3750,
        "pins_nm": pins_nm,
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 4. Custom 3.3 V & 6.0 V 21-Stage Gate-Enabled Ring Oscillators (`RF-T-3V`, `RF-T-6V`)
# ---------------------------------------------------------------------------
def _draw_cmos_rails_and_taps(p: Pen, x_lo: int, x_hi: int, dualgate: bool) -> None:
    """Draw continuous VSS (y=0) + P+ substrate tap, Nwell (y=5800..13600), and VDD (y=12400) + N+ tap."""
    # VSS rail & P+ tap at y = 0
    p.box(L_M1, x_lo, -450, x_hi, 450)
    p.box(L_COMP, x_lo + 400, -270, x_hi - 400, 270)
    p.box(L_PPLUS, x_lo + 100, -570, x_hi - 100, 570)
    cx = x_lo + 1000
    while cx <= x_hi - 1000:
        p.square(L_CONTACT, cx, 0, 220)
        cx += 2000

    # Nwell & VDD rail + N+ well tap at y = 12400
    p.box(L_NWELL, x_lo - 400, 5_800, x_hi + 400, 13_600)
    p.box(L_M1, x_lo, 11_950, x_hi, 12_850)
    p.box(L_COMP, x_lo + 400, 12_130, x_hi - 400, 12_670)
    p.box(L_NPLUS, x_lo + 100, 11_830, x_hi - 100, 12_970)
    cx = x_lo + 1000
    while cx <= x_hi - 1000:
        p.square(L_CONTACT, cx, 12_400, 220)
        cx += 2000

    if dualgate:
        p.box(L_DUALGATE, x_lo - 1_600, -1_800, x_hi + 1_600, 15_200)


def _draw_sd_contacts(p: Pen, x: int, y_lo: int, y_hi: int) -> None:
    cy = y_lo + 260
    while cy + 260 <= y_hi:
        p.square(L_CONTACT, x, cy, 220)
        cy += 520


def _draw_inv_stage(p: Pen, x0: int, l_nm: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """Draw one CMOS inverter (`W_n=2u, W_p=4u`) at `x0` (width 4400 nm). Returns (in_m2, out_m2)."""
    # Active COMP: NMOS y=1600..3600 (2.0u), PMOS y=6600..10600 (4.0u)
    p.box(L_COMP, x0 + 700, 1_600, x0 + 3_500, 3_600)
    p.box(L_NPLUS, x0 + 400, 1_300, x0 + 3_800, 3_900)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 3_500, 10_600)
    p.box(L_PPLUS, x0 + 400, 6_300, x0 + 3_800, 10_900)

    gx = x0 + 2_100
    p.box(L_POLY2, gx - l_nm // 2, 1_200, gx + l_nm // 2, 11_000)

    # Gate contact at (gx, 5000)
    p.square(L_CONTACT, gx, 5_000, 220)
    p.square(L_M1, gx, 5_000, 540)
    p.square(L_VIA1, gx, 5_000, 260)
    p.square(L_M2, gx, 5_000, 600)

    # Left S/D (Sources -> VSS / VDD) at x = x0 + 1060
    sx = x0 + 1_060
    _draw_sd_contacts(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 250, 0, sx + 250, 3_600)
    _draw_sd_contacts(p, sx, 6_600, 10_600)
    p.box(L_M1, sx - 250, 6_600, sx + 250, 12_400)

    # Right S/D (Drains -> Output Y) at x = x0 + 3140
    dx = x0 + 3_140
    _draw_sd_contacts(p, dx, 1_600, 3_600)
    _draw_sd_contacts(p, dx, 6_600, 10_600)
    p.box(L_M1, dx - 250, 1_600, dx + 250, 10_600)
    p.square(L_VIA1, dx, 5_000, 260)
    p.square(L_M2, dx, 5_000, 600)

    return (gx, 5_000), (dx, 5_000)


def _draw_nand2_stage(
    p: Pen, x0: int, l_nm: int
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Draw one 2-input CMOS NAND2 (`W_n=2u, W_p=4u`) at `x0` (width 7200 nm).
    Returns (in_a_m2, in_b_m2, out_y_m2).
    """
    p.box(L_COMP, x0 + 700, 1_600, x0 + 5_900, 3_600)
    p.box(L_NPLUS, x0 + 400, 1_300, x0 + 6_200, 3_900)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 5_900, 10_600)
    p.box(L_PPLUS, x0 + 400, 6_300, x0 + 6_200, 10_900)

    ga = x0 + 2_150
    gb = x0 + 4_450
    p.box(L_POLY2, ga - l_nm // 2, 1_200, ga + l_nm // 2, 11_000)
    p.box(L_POLY2, gb - l_nm // 2, 1_200, gb + l_nm // 2, 11_000)

    # Gate A contact at y=4450, Gate B contact at y=5550
    for gx, gy in ((ga, 4_450), (gb, 5_550)):
        p.square(L_CONTACT, gx, gy, 220)
        p.square(L_M1, gx, gy, 540)
        p.square(L_VIA1, gx, gy, 260)
        p.square(L_M2, gx, gy, 600)

    x_left = x0 + 1_100
    x_mid = x0 + 3_300
    x_right = x0 + 5_500

    # NMOS series stack: x_left=VSS, x_mid=internal n_mid, x_right=Y
    _draw_sd_contacts(p, x_left, 1_600, 3_600)
    p.box(L_M1, x_left - 250, 0, x_left + 250, 3_600)

    _draw_sd_contacts(p, x_mid, 1_600, 3_600)
    p.box(L_M1, x_mid - 250, 1_600, x_mid + 250, 3_600)

    _draw_sd_contacts(p, x_right, 1_600, 3_600)

    # PMOS parallel pair: x_mid=VDD, x_left=Y, x_right=Y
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

    # Output Y Metal2 landing at (x_right, 5000)
    p.square(L_VIA1, x_right, 5_000, 260)
    p.square(L_M2, x_right, 5_000, 600)

    return (ga, 4_450), (gb, 5_550), (x_right, 5_000)


def build_ro21_cell(layout: db.Layout, volt: str) -> tuple[db.Cell, dict, list[str]]:
    """Build 21-stage gate-enabled ring oscillator (`ro21_3v3` or `ro21_6v0`)."""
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
    n_ring_inv = 20  # 1 NAND2 + 20 INV = 21 inverting stages in ring
    n_buf_inv = 2    # 2-stage output isolation buffer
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
    # Route ring feedback from stage20_out back to NAND2 `in_fb` on Metal3 at y = 2600
    p.via_stack(stage20_out[0], stage20_out[1], 36, 42, pad=600)
    p.via_stack(in_fb[0], in_fb[1], 36, 42, pad=600)
    p.route(
        L_M3,
        [stage20_out, (stage20_out[0], 2_600), (in_fb[0], 2_600), in_fb],
        440,
    )

    # Bring `en` and `out` to distinct X coordinates so top-level M2 risers never collide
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
        p.square(L_M3, px, py, 1000)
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
    info = {
        "cell": name,
        "voltage_class": volt,
        "stages": 21,
        "gate_length_nm": l_nm,
        "nfet_model": nfet_m,
        "pfet_model": pfet_m,
        "pins_nm": pins_nm,
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 5. Matched 3.3 V CBCM Pseudo-Inverter Instrumentation Cell (`cbcm_blank_pair`, `cbcm_mim_pair`)
# ---------------------------------------------------------------------------
def _draw_cbcm_branch(
    p: Pen, x0: int, l_nm: int = 540
) -> dict[str, tuple[int, int]]:
    """Draw one 3.3 V CBCM pseudo-inverter branch at `x0` (width 5200 nm):
      - NMOS (`W=2u, L=0.54u`): source -> VSS (y=0), gate at (gx, 4300), drain -> test_node
      - PMOS (`W=4u, L=0.54u`): source -> separate branch Kelvin S_k (NOT VDD!), bulk -> Nwell (VDD),
        gate at (gx, 5900), drain -> test_node
    """
    p.box(L_COMP, x0 + 700, 1_600, x0 + 3_500, 3_600)
    p.box(L_NPLUS, x0 + 400, 1_300, x0 + 3_800, 3_900)
    p.box(L_COMP, x0 + 700, 6_800, x0 + 3_500, 10_800)
    p.box(L_PPLUS, x0 + 400, 6_500, x0 + 3_800, 11_100)

    gx = x0 + 2_100
    # Split Poly2 gates: NMOS gate y=1200..4450, PMOS gate y=5650..11200 (1200 nm gap >> 240 nm PL.3a!)
    p.box(L_POLY2, gx - l_nm // 2, 1_200, gx + l_nm // 2, 4_450)
    p.box(L_POLY2, gx - l_nm // 2, 5_650, gx + l_nm // 2, 11_200)

    for gy in (4_000, 6_000):
        p.square(L_CONTACT, gx, gy, 220)
        p.square(L_M1, gx, gy, 540)
        p.square(L_VIA1, gx, gy, 260)
        p.square(L_M2, gx, gy, 600)

    sx = x0 + 1_060
    # NMOS Source -> VSS (y=0)
    _draw_sd_contacts(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 250, 0, sx + 250, 3_600)

    # PMOS Source -> isolated branch sense node (DO NOT tie to VDD at y=12400!)
    _draw_sd_contacts(p, sx, 6_800, 10_800)
    p.box(L_M1, sx - 250, 6_800, sx + 250, 10_800)
    p.square(L_VIA1, sx, 8_800, 260)
    p.square(L_M2, sx, 8_800, 600)

    # Common Drain -> test_node
    dx = x0 + 3_140
    _draw_sd_contacts(p, dx, 1_600, 3_600)
    _draw_sd_contacts(p, dx, 6_800, 10_800)
    p.box(L_M1, dx - 250, 1_600, dx + 250, 10_800)
    p.square(L_VIA1, dx, 5_100, 260)
    p.square(L_M2, dx, 5_100, 600)

    return {
        "ngate": (gx, 4_000),
        "pgate": (gx, 6_000),
        "psrc": (sx, 8_800),
        "drain": (dx, 5_100),
    }


def build_cbcm_pair_cell(layout: db.Layout, with_mim_dut: bool) -> tuple[db.Cell, dict, list[str]]:
    """Build matched 3.3 V CBCM pair:
      - `cbcm_blank_pair` (`with_mim_dut=False`): RF-INFRA blank-vs-blank calibration pair
      - `cbcm_mim_pair`   (`with_mim_dut=True`):  RF-M 25x25 um (1.25 pF) MIM DUT vs matched no-DUT ref
    Includes local VDD-powered phase conditioner (`pmos_gate = ~phi1`, `nmos_gate = ~~phi2`)
    so `gf180-ws-run3` `cbcm_drive.sv`'s active-high `phi1`/`phi2` (both 0 in IDLE/DEAD)
    guarantee zero shoot-through and zero idle current!
    """
    name = "cbcm_mim_pair" if with_mim_dut else "cbcm_blank_pair"
    cell = layout.create_cell(name)
    ox, oy = 6_000, 6_000
    p = Pen(layout, cell, (ox, oy))

    row_w = 34_000
    # Adjust Nwell slightly up to y=5800..13600 (same helper, PMOS COMP 6800..10800 is 1000 nm inside Nwell!)
    _draw_cmos_rails_and_taps(p, 0, row_w, dualgate=False)

    # Local phase inverters (powered from VDD/VSS, never from sensed F/S rails!):
    #   inv_p1 at x=600:   phi1 -> phi1_n (drives PMOS gates)
    #   inv_p2a at x=5400: phi2 -> phi2_n
    #   inv_p2b at x=10200: phi2_n -> phi2_b (drives NMOS gates)
    p1_in, p1_out = _draw_inv_stage(p, 600, 540)
    p2a_in, p2a_out = _draw_inv_stage(p, 5_400, 540)
    p2b_in, p2b_out = _draw_inv_stage(p, 10_200, 540)
    p.route(L_M2, [p2a_out, p2b_in], 400)

    # Matched CBCM branches A (DUT / REF1) at x=17000 and B (REF / REF2) at x=25000
    br_a = _draw_cbcm_branch(p, 17_000, 540)
    br_b = _draw_cbcm_branch(p, 25_000, 540)

    # Distribute phi1_n (PMOS gates) on Metal3 at y=6000, and phi2_b (NMOS gates) on Metal3 at y=4000
    # Using width=600 matching the 600 nm via_stack pads eliminates any same-net corner notch!
    p.via_stack(p1_out[0], p1_out[1], 36, 42, pad=600)
    for pt in (br_a["pgate"], br_b["pgate"]):
        p.via_stack(pt[0], pt[1], 36, 42, pad=600)
    p.route(
        L_M3,
        [p1_out, (p1_out[0], 6_000), br_a["pgate"], br_b["pgate"]],
        600,
    )

    p.via_stack(p2b_out[0], p2b_out[1], 36, 42, pad=600)
    for pt in (br_a["ngate"], br_b["ngate"]):
        p.via_stack(pt[0], pt[1], 36, 42, pad=600)
    p.route(
        L_M3,
        [p2b_out, (p2b_out[0], 4_000), br_a["ngate"], br_b["ngate"]],
        600,
    )

    # Input pins `phi1` and `phi2` rise straight UP on Metal2 (orthogonal to the y=6000 Metal3
    # phi1_n bus!) to y=20_000 at x=2700 and x=7500, then promote to Metal3 at y=20_000.
    phi1_pin = (p1_in[0], 20_000)
    phi2_pin = (p2a_in[0], 20_000)
    p.route(L_M2, [p1_in, phi1_pin], 500)
    p.route(L_M2, [p2a_in, phi2_pin], 500)
    p.via_stack(phi1_pin[0], phi1_pin[1], 36, 42, pad=640)
    p.via_stack(phi2_pin[0], phi2_pin[1], 36, 42, pad=640)

    # Branch A & Branch B Kelvin supply sense/force taps going UP on Metal2 to y=22000
    # Sense pin `sa` connects directly to `br_a["psrc"]`; Force pin `fa` through 2um rm2 lead!
    y_k = 20_000
    sa_x = br_a["psrc"][0]
    fa_x = sa_x - 3_200
    p.route(L_M2, [br_a["psrc"], (sa_x, y_k)], 440)
    p.route(L_M2, [(sa_x, 15_600), (fa_x, 15_600)], 400)
    p.box(L_M2, fa_x - 200, 15_400, fa_x + 200, y_k + 400)
    p.box(L_M2_RES, fa_x - 200, 16_600, fa_x + 200, 18_600)  # 2.0u x 0.4u rm2

    sb_x = br_b["psrc"][0]
    fb_x = sb_x + 3_200
    p.route(L_M2, [br_b["psrc"], (sb_x, y_k)], 440)
    p.route(L_M2, [(sb_x, 15_600), (fb_x, 15_600)], 400)
    p.box(L_M2, fb_x - 200, 15_400, fb_x + 200, y_k + 400)
    p.box(L_M2_RES, fb_x - 200, 16_600, fb_x + 200, 18_600)  # 2.0u x 0.4u rm2

    # Matched drain routing stubs (Branch B stops at y=-2000 so Branch A's y=-3600 MIM tie clears by 1.6 um!)
    p.route(L_M2, [br_a["drain"], (br_a["drain"][0], -3_600)], 440)
    p.route(L_M2, [br_b["drain"], (br_b["drain"][0], -2_000)], 440)

    if with_mim_dut:
        # Place 25x25 um (1.25 pF) Option-B MIM DUT right beside the CBCM pair at x=44000, y=-2000
        top_m5, bot_m3 = draw_mim_unit(p, 44_000, -2_000, 25_000)
        # Drop top_m5 to Metal2 outside MIM Metal4 keepout at (40000, -3600) -> connect to br_a drain!
        p.route(L_M5, [top_m5, (top_m5[0], -3_600), (40_000, -3_600)], 800)
        p.via_stack(40_000, -3_600, 36, 81, pad=700)
        p.route(L_M2, [(br_a["drain"][0], -3_600), (40_000, -3_600)], 500)
        # Connect MIM bottom plate (Metal3) to VSS pin at (-2000, 0) via y=-5600 Metal3
        p.route(L_M3, [bot_m3, (bot_m3[0], -5_600), (-2_000, -5_600), (-2_000, 0)], 700)

    vss_pin = (-2_000, 0)
    p.box(L_M1, -2_300, -450, 0, 450)
    p.via_stack(vss_pin[0], vss_pin[1], 34, 42, pad=700)

    vdd_pin = (-5_000, 12_400)
    p.box(L_M1, -5_300, 11_950, 0, 12_850)
    p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42, pad=700)

    # Promote fa, sa, fb, sb to Metal3 at y=y_k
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
        p.square(L_M3, px, py, 1000)
        p.label(pname, px, py, L_M3_LBL)
        pins_nm[pname] = (px + ox, py + oy)

    mim_line = (
        ["Xmim_dut vss dut_node cap_mim_2f0_m4m5_noshield c_length=25u c_width=25u"]
        if with_mim_dut
        else []
    )
    spice = [
        f".subckt {name} fa sa fb sb phi1 phi2 vdd vss",
        "* Local VDD-powered phase conditioner for active-high cbcm_drive phi1/phi2",
        "Xmp_p1 phi1_n phi1 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p1 phi1_n phi1 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2a phi2_n phi2 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2a phi2_n phi2 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2b phi2_b phi2_n vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2b phi2_b phi2_n vss vss nfet_03v3 w=2u l=0.54u",
        "* Branch A (DUT or REF1) with Kelvin force/sense supply tap",
        "Rkelvin_a fa sa rm2 l=2u w=0.4u",
        "Xmp_a dut_node phi1_n sa vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_a dut_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        *mim_line,
        "* Branch B (matched no-DUT reference) with Kelvin force/sense supply tap",
        "Rkelvin_b fb sb rm2 l=2u w=0.4u",
        "Xmp_b ref_node phi1_n sb vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_b ref_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        ".ends",
    ]
    info = {
        "cell": name,
        "with_mim_dut": with_mim_dut,
        "pins_nm": pins_nm,
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 6. Foundry-DRC-Clean Deterministic FEOL + BEOL Density Fill
# ---------------------------------------------------------------------------
def insert_canonical(shapes: db.Shapes, region: db.Region) -> None:
    """Insert `region` into `shapes` in `(left, bottom, right, top)` geometry order.

    `db.Region` iteration order is a KLayout-build implementation detail, so an unsorted
    `Shapes.insert(Region)` makes the "deterministic" GDS hash depend on the KLayout build (#17).
    """
    polys = list(region.each())
    if not all(p.is_box() for p in polys):
        raise ValueError("density fill produced non-box shapes; canonical insert requires boxes")
    for box in sorted((p.bbox() for p in polys), key=lambda b: (b.left, b.bottom, b.right, b.top)):
        shapes.insert(box)


def _lattice(extent: db.Box, blocker: db.Region, size: int, keep: int) -> db.Region:
    free = db.Region(extent) - blocker
    bbox = free.bbox()
    out = db.Region()
    if bbox.empty():
        return out
    step = size + keep
    y = bbox.bottom
    while y + size <= bbox.top:
        x = bbox.left
        while x + size <= bbox.right:
            out.insert(db.Box(x, y, x + size, y + size))
            x += step
        y += step
    return out.inside(free)


def add_density_fill(layout: db.Layout, top: db.Cell, extent: db.Box, pin_boxes: list[db.Box]) -> dict:
    """Fill `extent` with dummy COMP+Poly2 and dummy Metal1..Metal5 respecting all GF180D rules:
      - DCF.2b/DPF.1/DPF.2b: 5.0 um Poly2 dummy centered over 4.4 um COMP dummy on 7.0 um pitch
      - DPF.4/5/6 & DCF.4/5/6: >= 5.6 um keepout from COMP, Poly2, Nwell, Dualgate, FuseTop
      - DM.2b/DM.3: >= 2.4 um keepout from drawn MetalN, >= 1.0 um dummy-to-dummy gap
      - DM.8: >= 6.4 um keepout from FuseTop (75/0)
      - Pin keepout: >= 3.0 um keepout around top-level LEF pins so pin landing windows stay open.
    """
    fill = layout.create_cell(f"{top.name}__density_fill")

    pin_blocker = db.Region()
    for b in pin_boxes:
        pin_blocker.insert(b)
    pin_blocker = pin_blocker.sized(3_000)

    feol_blocker = db.Region()
    for lyr in (L_COMP, L_POLY2, L_NWELL, L_DUALGATE, L_FUSETOP, L_CAP_MK):
        reg = db.Region(layout.begin_shapes(top, layout.layer(*lyr))).merged()
        if not reg.is_empty():
            feol_blocker += reg.sized(6_000)
    feol_blocker = feol_blocker.merged()

    poly_sq, comp_sq, poly_gap = 5_000, 4_400, 2_000
    inset = (poly_sq - comp_sq) // 2
    poly_reg = _lattice(extent, feol_blocker, poly_sq, poly_gap)
    comp_reg = db.Region()
    for shape in poly_reg.each():
        b = shape.bbox()
        comp_reg.insert(db.Box(b.left + inset, b.bottom + inset, b.right - inset, b.top - inset))

    insert_canonical(fill.shapes(layout.layer(*L_COMP_DUMMY)), comp_reg)
    insert_canonical(fill.shapes(layout.layer(*L_POLY2_DUMMY)), poly_reg)

    fusetop_reg = db.Region(layout.begin_shapes(top, layout.layer(*L_FUSETOP))).merged()
    fusetop_keep = fusetop_reg.sized(6_400) if not fusetop_reg.is_empty() else db.Region()

    drawn_comp = db.Region(layout.begin_shapes(top, layout.layer(*L_COMP))).merged()
    drawn_poly = db.Region(layout.begin_shapes(top, layout.layer(*L_POLY2))).merged()
    densities = {
        "COMP": drawn_comp.area() + comp_reg.area(),
        "Poly2": drawn_poly.area() + poly_reg.area(),
    }

    passes = ((8_000, 2_000), (3_000, 1_600))
    for mname, mnum, mdummy in METAL_DUMMIES:
        drawn = db.Region(layout.begin_shapes(top, layout.layer(mnum, 0))).merged()
        blocker = (drawn.sized(2_400) + fusetop_keep + pin_blocker).merged()
        placed = db.Region()
        for sq, gap in passes:
            cand = _lattice(extent, blocker, sq, gap)
            placed += cand
            blocker = (blocker + cand.sized(gap)).merged()
        insert_canonical(fill.shapes(layout.layer(*mdummy)), placed)
        densities[mname] = drawn.area() + placed.area()

    top.insert(db.CellInstArray(fill.cell_index(), db.Trans()))
    area = extent.area()
    return {
        "extent_nm": [extent.left, extent.bottom, extent.right, extent.top],
        "density_pct": {k: round(100.0 * v / area, 3) for k, v in densities.items()},
    }


# ---------------------------------------------------------------------------
# 7. Standalone Subcell Wrapper & Top-Level `rf_char_block` Assembly
# ---------------------------------------------------------------------------
def export_standalone_cells(out_dir: Path) -> list[str]:
    """Write standalone filled GDS streams for each subcell family (`CLAUDE.md` rule)."""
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


def render_lef(layout: db.Layout, top: db.Cell, pins: list[dict]) -> str:
    lines = [
        "VERSION 5.8 ;",
        "BUSBITCHARS \"[]\" ;",
        "DIVIDERCHAR \"/\" ;",
        "UNITS",
        "  DATABASE MICRONS 1000 ;",
        "END UNITS",
        "",
        f"MACRO {MACRO}",
        f"  FOREIGN {MACRO} 0.000 0.000 ;",
        "  ORIGIN 0.000 0.000 ;",
        "  CLASS BLOCK ;",
        f"  SIZE {um_str(MACRO_W)} BY {um_str(MACRO_H)} ;",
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
        drawn = db.Region(layout.begin_shapes(top, layout.layer(gds_num, 0))).merged()
        rem = drawn - claimed_by_layer.get(gds_num, db.Region())
        shapes = list(_lef_entries(rem))
        if shapes:
            lines.append(f"    LAYER {lname} ;")
            lines.extend(f"      {s}" for s in shapes)
    lines += ["  END", f"END {MACRO}", "END LIBRARY", ""]
    return "\n".join(lines)


def render_verilog_blackbox(pins: list[dict]) -> str:
    sig_pins = [p for p in pins if p["use"] == "SIGNAL"]
    lines = [
        "// SPDX-License-Identifier: Apache-2.0",
        "// Generated by layout/rf_char_mvp/generate.py — behavioral/synthesis blackbox for rf_char_block.",
        "(* blackbox *)",
        f"module {MACRO} (",
        "`ifdef USE_POWER_PINS",
        "    VDD,",
        "    VSS,",
        "`endif",
    ]
    for idx, p in enumerate(sig_pins):
        comma = "," if idx + 1 < len(sig_pins) else ""
        lines.append(f"    {p['name']}{comma}")
    lines.append(");")
    lines += [
        "`ifdef USE_POWER_PINS",
        "    inout VDD;",
        "    inout VSS;",
        "`endif",
    ]
    for p in sig_pins:
        kw = "input" if p["direction"] == "INPUT" else "output" if p["direction"] == "OUTPUT" else "inout"
        lines.append(f"    {kw} {p['name']};")
    lines += ["endmodule", ""]
    return "\n".join(lines)


def render_liberty(pins: list[dict]) -> str:
    """Render Liberty (.lib) blackbox matching gf180mcu_fd_sc_mcu7t5v0 units for LibreLane 9-corner STA."""
    area_um2 = (MACRO_W / 1000.0) * (MACRO_H / 1000.0)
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
    for sig in pins:
        if sig["use"] != "SIGNAL":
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


def build_macro(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    standalone_cells = export_standalone_cells(out_dir)

    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(MACRO)
    p = Pen(ly, top)
    p.box(L_BORDER, 0, 0, MACRO_W, MACRO_H)

    sub_spice: list[str] = []
    sub_infos: dict[str, dict] = {}

    # Instantiate master cells into `ly`
    ms_cells = {}
    for k in ("m2", "m3", "m4", "m5"):
        c, info, sp = build_def_ms_cell(ly, k)
        ms_cells[k] = (c, info)
        sub_infos[c.name] = info
        sub_spice.extend(["", *sp])

    mc_cells = {}
    for k in ("m2", "m3", "m4", "m5"):
        c, info, sp = build_def_mc_cell(ly, k)
        mc_cells[k] = (c, info)
        sub_infos[c.name] = info
        sub_spice.extend(["", *sp])

    mim_cell, mim_info, mim_sp = build_rf_mim_bank(ly)
    sub_infos[mim_cell.name] = mim_info
    sub_spice.extend(["", *mim_sp])

    ro3_cell, ro3_info, ro3_sp = build_ro21_cell(ly, "3v3")
    sub_infos[ro3_cell.name] = ro3_info
    sub_spice.extend(["", *ro3_sp])

    ro6_cell, ro6_info, ro6_sp = build_ro21_cell(ly, "6v0")
    sub_infos[ro6_cell.name] = ro6_info
    sub_spice.extend(["", *ro6_sp])

    cb_blank_cell, cb_blank_info, cb_blank_sp = build_cbcm_pair_cell(ly, False)
    sub_infos[cb_blank_cell.name] = cb_blank_info
    sub_spice.extend(["", *cb_blank_sp])

    cb_mim_cell, cb_mim_info, cb_mim_sp = build_cbcm_pair_cell(ly, True)
    sub_infos[cb_mim_cell.name] = cb_mim_info
    sub_spice.extend(["", *cb_mim_sp])

    # Remove subcell pin Text labels so only top-level `rf_char_block` pin names appear at top
    for sub in (
        *(v[0] for v in ms_cells.values()),
        *(v[0] for v in mc_cells.values()),
        mim_cell,
        ro3_cell,
        ro6_cell,
        cb_blank_cell,
        cb_mim_cell,
    ):
        for lbl_lyr in (L_M2_LBL, L_M3_LBL, L_M4_LBL, L_M5_LBL):
            shapes = sub.shapes(ly.layer(*lbl_lyr))
            shapes.clear()

    # -----------------------------------------------------------------------
    # Power distribution trunks on Metal4 (West: VSS x=18u, VDD x=26u; East: VDD x=514u, VSS x=522u)
    # -----------------------------------------------------------------------
    vss_w_x, vdd_w_x = 18_000, 26_000
    vdd_e_x, vss_e_x = 514_000, 522_000
    strap_y0, strap_y1 = 16_000, 544_000
    for sx in (vss_w_x, vss_e_x):
        p.box(L_M4, sx - 2_000, strap_y0, sx + 2_000, strap_y1)
    for sx in (vdd_w_x, vdd_e_x):
        p.box(L_M4, sx - 2_000, strap_y0, sx + 2_000, strap_y1)

    # Cross-tie VDD (y=540u) and VSS (y=534u) horizontally on Metal3 between West and East trunks
    # Wait: keep y=534..540u clear of North F1..S4 Metal2 verticals (Metal2 vs Metal4 doesn't touch,
    # or cross-tie at y=362_000 and y=368_000 right between Row 3 and Row 4 where zero verticals pass!)
    p.route(L_M3, [(vss_w_x, 360_000), (vss_e_x, 360_000)], 2_000)
    p.via_stack(vss_w_x, 360_000, 42, 46, pad=1_400)
    p.via_stack(vss_e_x, 360_000, 42, 46, pad=1_400)

    p.route(L_M3, [(vdd_w_x, 366_000), (vdd_e_x, 366_000)], 2_000)
    p.via_stack(vdd_w_x, 366_000, 42, 46, pad=1_400)
    p.via_stack(vdd_e_x, 366_000, 42, 46, pad=1_400)

    pins: list[dict] = []

    def add_pin(
        name: str,
        cx: int,
        cy: int,
        direction: str = "INOUT",
        use: str = "SIGNAL",
        gds_layer: int = 42,
        lef_layer: str = "Metal3",
        w: int = 1_200,
        h: int = 1_200,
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
    # Row 1 (y = 34 um): DEF-MS 4-wire Kelvin Serpentines -> South edge Metal3 pins
    # -----------------------------------------------------------------------
    ms_xs = {"m2": 50_000, "m3": 160_000, "m4": 270_000, "m5": 380_000}
    ms_y = 34_000
    for k in ("m2", "m3", "m4", "m5"):
        cell, info = ms_cells[k]
        bx = ms_xs[k]
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans(bx, ms_y)))
        for t in ("fp", "sp", "fn", "sn"):
            px, py = info["pins_nm"][t]
            gx, gy = bx + px, ms_y + py
            # Drop straight down on Metal2 to South edge pin (gx, 3000) -> promote to Metal3
            p.route(L_M2, [(gx, gy), (gx, 3_000)], 500)
            p.via_stack(gx, 3_000, 36, 42, pad=800)
            add_pin(f"ms_{k}_{t}", gx, 3_000, "INOUT", "SIGNAL")
        top_inst_spice.append(
            f"Xms_{k} ms_{k}_fp ms_{k}_sp ms_{k}_fn ms_{k}_sn {cell.name}"
        )

    # -----------------------------------------------------------------------
    # Row 2 (y = 148 um): DEF-MC Interdigitated Combs -> West edge Metal3 pins
    # -----------------------------------------------------------------------
    mc_xs = {"m2": 50_000, "m3": 160_000, "m4": 270_000, "m5": 380_000}
    mc_y = 148_000
    west_y_cursor = 88_000
    for k in ("m2", "m3", "m4", "m5"):
        cell, info = mc_cells[k]
        bx = mc_xs[k]
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans(bx, mc_y)))
        for t in ("af", "as", "bs", "bf"):
            px, py = info["pins_nm"][t]
            gx, gy = bx + px, mc_y + py
            wy = west_y_cursor
            west_y_cursor += 3_200
            p.route(L_M2, [(gx, gy), (gx, wy)], 440)
            p.via_stack(gx, wy, 36, 42, pad=700)
            p.route(L_M3, [(gx, wy), (3_000, wy)], 500)
            add_pin(f"mc_{k}_{t}", 3_000, wy, "INOUT", "SIGNAL")
        top_inst_spice.append(
            f"Xmc_{k} mc_{k}_af mc_{k}_as mc_{k}_bf mc_{k}_bs {cell.name}"
        )

    # -----------------------------------------------------------------------
    # Row 3 (y = 248 um): RF-M (10x10, 25x25) + DEF-MIM (3,750 um^2 isolated plates)
    # -----------------------------------------------------------------------
    mim_bx, mim_by = 56_000, 248_000
    top.insert(db.CellInstArray(mim_cell.cell_index(), db.Trans(mim_bx, mim_by)))
    # Connect mim vss to West VSS Metal4 trunk (vss_w_x = 18000)
    mvx, mvy = mim_info["pins_nm"]["vss"]
    p.route(L_M3, [(mim_bx + mvx, mim_by + mvy), (vss_w_x, mim_by + mvy)], 1_000)
    p.via_stack(vss_w_x, mim_by + mvy, 42, 46, pad=1_200)

    for pname in ("mim10_top", "mim25_top", "def_mim_bot", "def_mim_top"):
        px, py = mim_info["pins_nm"][pname]
        gx, gy = mim_bx + px, mim_by + py
        p.route(L_M3, [(gx, gy), (3_000, gy)], 600)
        add_pin(pname, 3_000, gy, "INOUT", "SIGNAL")
    top_inst_spice.append(
        f"Xmim_bank mim10_top mim25_top def_mim_top def_mim_bot VSS {mim_cell.name}"
    )

    # -----------------------------------------------------------------------
    # Row 4 (y = 384 um): 3.3 V & 6.0 V 21-Stage Gate-Enabled Ring Oscillators
    # -----------------------------------------------------------------------
    # Place ro21_3v3 at x=48 um, ro21_6v0 at x=290 um (120 um apart, clean Dualgate separation!)
    for tag, rcell, rinfo, rx, ry in (
        ("ro3v3", ro3_cell, ro3_info, 48_000, 384_000),
        ("ro6v0", ro6_cell, ro6_info, 290_000, 384_000),
    ):
        top.insert(db.CellInstArray(rcell.cell_index(), db.Trans(rx, ry)))
        # Connect vss and vdd via vertical Metal4 drop at rx+px down to y=360u/366u cross-ties!
        vx, vy = rinfo["pins_nm"]["vss"]
        p.via_stack(rx + vx, ry + vy, 42, 46, pad=1_000)
        p.route(L_M4, [(rx + vx, ry + vy), (rx + vx, 360_000)], 1_000)
        p.via_stack(rx + vx, 360_000, 42, 46, pad=1_000)

        dx, dy = rinfo["pins_nm"]["vdd"]
        p.via_stack(rx + dx, ry + dy, 42, 46, pad=1_000)
        p.route(L_M4, [(rx + dx, ry + dy), (rx + dx, 366_000)], 1_000)
        p.via_stack(rx + dx, 366_000, 42, 46, pad=1_000)

    # Route ro3v3_en/out and ro6v0_en/out cleanly to East edge (x = 537_000)
    # Note: ro3v3 sits left of ro6v0, so step ro3v3 signals up to y=418_000 & y=424_000 on Metal2->Metal3
    for sig, rinfo, rx, ry, target_y, direc in (
        ("ro6v0_out", ro6_info, 290_000, 384_000, 384_000 + ro6_info["pins_nm"]["out"][1], "OUTPUT"),
        ("ro6v0_en", ro6_info, 290_000, 384_000, 384_000 + ro6_info["pins_nm"]["en"][1], "INPUT"),
        ("ro3v3_out", ro3_info, 48_000, 384_000, 418_000, "OUTPUT"),
        ("ro3v3_en", ro3_info, 48_000, 384_000, 424_000, "INPUT"),
    ):
        pkey = "out" if sig.endswith("_out") else "en"
        px, py = rinfo["pins_nm"][pkey]
        gx, gy = rx + px, ry + py
        if gy != target_y:
            p.via_stack(gx, gy, 36, 42, pad=700)
            p.route(L_M2, [(gx, gy), (gx, target_y)], 500)
            p.via_stack(gx, target_y, 36, 42, pad=700)
        p.route(L_M3, [(gx, target_y), (537_000, target_y)], 500)
        add_pin(sig, 537_000, target_y, direc, "SIGNAL")

    top_inst_spice.append(f"Xro3v3 ro3v3_en ro3v3_out VDD VSS {ro3_cell.name}")
    top_inst_spice.append(f"Xro6v0 ro6v0_en ro6v0_out VDD VSS {ro6_cell.name}")

    # -----------------------------------------------------------------------
    # Row 5 (y = 458 um): Matched 3.3 V CBCM Pairs -> North Kelvin Bus (F1..S4, GUARD) & East phi1/phi2
    # -----------------------------------------------------------------------
    cb1_x, cb1_y = 66_000, 458_000
    cb2_x, cb2_y = 266_000, 458_000
    top.insert(db.CellInstArray(cb_blank_cell.cell_index(), db.Trans(cb1_x, cb1_y)))
    top.insert(db.CellInstArray(cb_mim_cell.cell_index(), db.Trans(cb2_x, cb2_y)))

    # Connect VDD (y=458u+18.4u = 476.4u) and VSS (y=458u+6u = 464u) across Row 5
    vss_cb_y = cb1_y + cb_blank_info["pins_nm"]["vss"][1]
    vdd_cb_y = cb1_y + cb_blank_info["pins_nm"]["vdd"][1]
    p.route(L_M3, [(vss_w_x, vss_cb_y), (cb1_x + cb_blank_info["pins_nm"]["vss"][0], vss_cb_y)], 1_000)
    p.via_stack(vss_w_x, vss_cb_y, 42, 46, pad=1_200)

    p.route(L_M3, [(vdd_w_x, vdd_cb_y), (cb1_x + cb_blank_info["pins_nm"]["vdd"][0], vdd_cb_y)], 1_000)
    p.via_stack(vdd_w_x, vdd_cb_y, 42, 46, pad=1_200)

    # cb2 VDD/VSS drop on Metal4 down to y=360u/366u cross-ties
    cb2_vx = cb2_x + cb_mim_info["pins_nm"]["vss"][0]
    p.via_stack(cb2_vx, vss_cb_y, 42, 46, pad=1_000)
    p.route(L_M4, [(cb2_vx, vss_cb_y), (cb2_vx, 360_000)], 1_000)
    p.via_stack(cb2_vx, 360_000, 42, 46, pad=1_000)

    cb2_dx = cb2_x + cb_mim_info["pins_nm"]["vdd"][0]
    p.via_stack(cb2_dx, vdd_cb_y, 42, 46, pad=1_000)
    p.route(L_M4, [(cb2_dx, vdd_cb_y), (cb2_dx, 366_000)], 1_000)
    p.via_stack(cb2_dx, 366_000, 42, 46, pad=1_000)

    # Distribute `cbcm_phi1` (y=498_000) and `cbcm_phi2` (y=504_000) from East edge (x=537_000)
    phi1_bus_y, phi2_bus_y = 498_000, 504_000
    for cbx, cby, cbinfo in ((cb1_x, cb1_y, cb_blank_info), (cb2_x, cb2_y, cb_mim_info)):
        p1x, p1y = cbx + cbinfo["pins_nm"]["phi1"][0], cby + cbinfo["pins_nm"]["phi1"][1]
        p.via_stack(p1x, p1y, 36, 42, pad=700)
        p.route(L_M2, [(p1x, p1y), (p1x, phi1_bus_y)], 500)
        p.via_stack(p1x, phi1_bus_y, 36, 42, pad=700)

        p2x, p2y = cbx + cbinfo["pins_nm"]["phi2"][0], cby + cbinfo["pins_nm"]["phi2"][1]
        p.via_stack(p2x, p2y, 36, 42, pad=700)
        p.route(L_M2, [(p2x, p2y), (p2x, phi2_bus_y)], 500)
        p.via_stack(p2x, phi2_bus_y, 36, 42, pad=700)

    p.route(L_M3, [(cb1_x + cb_blank_info["pins_nm"]["phi1"][0], phi1_bus_y), (537_000, phi1_bus_y)], 600)
    p.route(L_M3, [(cb1_x + cb_blank_info["pins_nm"]["phi2"][0], phi2_bus_y), (537_000, phi2_bus_y)], 600)
    add_pin("cbcm_phi1", 537_000, phi1_bus_y, "INPUT", "SIGNAL")
    add_pin("cbcm_phi2", 537_000, phi2_bus_y, "INPUT", "SIGNAL")

    # North Guarded Kelvin Bus taps (F1, S1, F2, S2, F3, S3, F4, S4) at y = 557_000
    north_map = (
        ("F1", cb1_x, cb1_y, cb_blank_info, "fa"),
        ("S1", cb1_x, cb1_y, cb_blank_info, "sa"),
        ("S2", cb1_x, cb1_y, cb_blank_info, "sb"),
        ("F2", cb1_x, cb1_y, cb_blank_info, "fb"),
        ("F3", cb2_x, cb2_y, cb_mim_info, "fa"),
        ("S3", cb2_x, cb2_y, cb_mim_info, "sa"),
        ("S4", cb2_x, cb2_y, cb_mim_info, "sb"),
        ("F4", cb2_x, cb2_y, cb_mim_info, "fb"),
    )
    kelvin_xs = []
    for top_name, cbx, cby, cbinfo, sub_pin in north_map:
        kx = cbx + cbinfo["pins_nm"][sub_pin][0]
        ky = cby + cbinfo["pins_nm"][sub_pin][1]
        kelvin_xs.append(kx)
        p.via_stack(kx, ky, 36, 42, pad=700)
        p.route(L_M2, [(kx, ky), (kx, 557_000)], 500)
        p.via_stack(kx, 557_000, 36, 42, pad=800)
        add_pin(top_name, kx, 557_000, "INOUT", "SIGNAL")

    # Driven `GUARD` shield framing the North Kelvin channel (M2 verticals + M3 cross-bar at y=512u
    # so it stays orthogonal to the F1..S4 M2 verticals!)
    guard_x_lo = min(kelvin_xs) - 8_000
    guard_x_hi = max(kelvin_xs) + 8_000
    p.route(L_M2, [(guard_x_lo, 557_000), (guard_x_lo, 512_000)], 600)
    p.route(L_M2, [(guard_x_hi, 512_000), (guard_x_hi, 557_000)], 600)
    p.via_stack(guard_x_lo, 512_000, 36, 42, pad=700)
    p.via_stack(guard_x_hi, 512_000, 36, 42, pad=700)
    p.route(L_M3, [(guard_x_lo, 512_000), (guard_x_hi, 512_000)], 600)
    p.via_stack(guard_x_hi, 557_000, 36, 42, pad=800)
    add_pin("GUARD", guard_x_hi, 557_000, "INOUT", "SIGNAL")

    # `GUARD_SENSE` continuity check tap through marked 2.0u x 0.4u rm2 resistor at guard_x_lo
    gs_x = guard_x_lo - 6_000
    p.route(L_M2, [(guard_x_lo, 535_000), (gs_x, 535_000)], 400)
    p.box(L_M2, gs_x - 200, 534_800, gs_x + 200, 557_400)
    p.box(L_M2_RES, gs_x - 200, 540_000, gs_x + 200, 542_000)
    p.via_stack(gs_x, 557_000, 36, 42, pad=800)
    add_pin("GUARD_SENSE", gs_x, 557_000, "INOUT", "SIGNAL")

    top_inst_spice.extend(
        [
            f"Xcbcm_blank F1 S1 F2 S2 cbcm_phi1 cbcm_phi2 VDD VSS {cb_blank_cell.name}",
            f"Xcbcm_mim F3 S3 F4 S4 cbcm_phi1 cbcm_phi2 VDD VSS {cb_mim_cell.name}",
            "Rguard_chk GUARD GUARD_SENSE rm2 l=2u w=0.4u",
        ]
    )

    # -----------------------------------------------------------------------
    # Add deterministic FEOL + BEOL density fill across `[0, 0, MACRO_W, MACRO_H]`
    # -----------------------------------------------------------------------
    fill_receipt = add_density_fill(
        ly,
        top,
        db.Box(0, 0, MACRO_W, MACRO_H),
        [b for pin in pins for b in (pin["box"], *pin.get("extra_boxes", []))],
    )

    gds_path = out_dir / f"{MACRO}.gds"
    gds_sha = write_deterministic_gds(ly, gds_path)

    # Reference SPICE netlist
    pin_order = [pin["name"] for pin in pins]
    spice_text = "\n".join(
        [
            f"* {MACRO}: GF180MCU-D MVP Slice v1 LVS reference netlist",
            "* Generated deterministically by layout/rf_char_mvp/generate.py",
            *sub_spice,
            "",
            f".subckt {MACRO} {' '.join(pin_order)}",
            *top_inst_spice,
            ".ends",
            "",
        ]
    )
    spice_path = out_dir / f"{MACRO}.spice"
    spice_path.write_text(spice_text)

    # LEF abstract
    lef_path = out_dir / f"{MACRO}.lef"
    lef_path.write_text(render_lef(ly, top, pins))

    # klt.socket/1 descriptor
    socket = {
        "schema": "klt.socket/1",
        "name": MACRO,
        "outline": {"x0": 0.0, "y0": 0.0, "x1": MACRO_W / 1000.0, "y1": MACRO_H / 1000.0},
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
    socket_path = out_dir / f"{MACRO}.socket.json"
    socket_path.write_text(json.dumps(socket, indent=2) + "\n")

    # Verilog blackbox
    verilog_path = out_dir / f"{MACRO}.v"
    verilog_path.write_text(render_verilog_blackbox(pins))

    # Liberty (.lib) blackbox for LibreLane 9-corner STA
    liberty_path = out_dir / f"{MACRO}.lib"
    liberty_path.write_text(render_liberty(pins))

    manifest = {
        "macro": MACRO,
        "pdk": "gf180mcuD (5LM, 11K Metal5, Option-B 2.0 fF/um^2 MIM)",
        "outline_um": [0.0, 0.0, MACRO_W / 1000.0, MACRO_H / 1000.0],
        "area_mm2": round((MACRO_W * MACRO_H) / 1e12, 6),
        "fits_run3_region_um": [0.0, 0.0, 1748.0, 2100.0],
        "gds_sha256": gds_sha,
        "pin_count": len(pins),
        "standalone_cells": standalone_cells,
        "density_fill": fill_receipt,
        "experiments_covered": [
            "rf-infra (CBCM blank-vs-blank calibration pair on F1..S2 + driven GUARD + phase driver)",
            "rf-cap (RF-M 10x10 um & 25x25 um Option-B MIM scaling pair + 1.25 pF CBCM DUT/ref pair on F3..S4)",
            "rf-def-cap (DEF-MIM 3,750 um^2 isolated-bottom-plate section)",
            "rf-def-met (DEF-MS 4-wire Kelvin serpentines & DEF-MC combs on Metal2..Metal5)",
            "rf-t-3v (21-stage gate-enabled 3.3 V thin-oxide reference ring oscillator -> freq_counter.osc_in[1])",
            "rf-t-6v (21-stage gate-enabled 6.0 V Dualgate reference ring oscillator -> freq_counter.osc_in[2])",
        ],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    manifest = build_macro(args.out)
    print(
        f"Generated {manifest['macro']} ({manifest['outline_um'][2]:.0f} x {manifest['outline_um'][3]:.0f} um, "
        f"{manifest['area_mm2']:.4f} mm^2, {manifest['pin_count']} pins, sha256={manifest['gds_sha256'][:16]}...)"
    )


if __name__ == "__main__":
    main()
