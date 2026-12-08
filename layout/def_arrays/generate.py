#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic KLayout generator for the `DEF-*` defect arrays (`GF180MCU-D`).

The "Defect arrays" rows of `spec/structure-map.md` -- `DEF-MC` (x5),
`DEF-MS` (x5), `DEF-GO` (x2) and `DEF-MIM` (x1) -- as 13 standalone cells,
each one bank of 16 sections plus the bank's matched reference member:

  def_mc_m1..m5    interdigitated comb at minimum width / space
  def_ms_m1..m5    4-terminal Kelvin serpentine at minimum width / space
  def_go_03v3      `cap_nmos_03v3` gate-oxide sections (thin oxide)
  def_go_06v0      `cap_nmos_06v0` gate-oxide sections (thick oxide)
  def_mim          `cap_mim_2f0_m4m5_noshield`, isolated per-section `Metal4`
                   bottom plates

Every section carries `SECTION_AREA_UM2` of drawn area. Drawn area is the
section *window*: the bounding box of the comb fingers or of the serpentine
runs, the gate area of a MOSCAP section, the plate area of a MIM section --
the footprint convention the map's `RF-TL` wire rows use. The metal area, the
smaller quantity a short or an open is actually sensitive to, is reported
alongside it in the manifest.

Selection reuses the `gf180-cryo-char` transmission-gate switch drawn by
`layout/rf_infra/generate.py` (`w = l = 1 um`, its `bus_isolate`
subcircuit) and its two-level discipline: one bank switch per bus line
conducts only together with one member switch group, so a path closes only
at the intersection of the bank enable and one member enable. The on-die
references (`CLAUDE.md`: a structure without one is cut):

  member 16 of a leakage bank (comb, gate oxide, MIM) is an open attach
      stub -- the matched DUT-omitted path. Its reading is the selector
      leakage floor every section reading of that bank is judged against.
  member 16 of a serpentine bank is the Kelvin short: the same attach stubs
      joined by a plain strap. Its reading is the residual resistance every
      section reading of that bank carries.
  the open-bus code (every enable inactive) is the global floor.

The MOSCAP sections share the p-substrate, so only their gates are
switched; the source/drain/well bars of every section tie to `vss`. The
MIM top plates are one common `vbias` net; only the bottom plates are
per-section. Comb B of every section ties to `vbias`.

Simulation checks measurability only; nothing here claims silicon or
PDK-model accuracy.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "layout" / "rf_char_mvp"))
from layout.rf_char_mvp import generate as mvp  # noqa: E402
from layout.rf_char_mvp import primitives as prim  # noqa: E402
from layout.rf_infra import generate as infra  # noqa: E402

L_M1 = prim.L_M1
L_M2 = prim.L_M2
L_M2_LBL = prim.L_M2_LBL
L_M2_RES = prim.L_M2_RES
L_M3 = prim.L_M3
L_M3_LBL = prim.L_M3_LBL
L_M4 = prim.L_M4
L_M5 = prim.L_M5
L_BORDER = prim.L_BORDER

DEFAULT_OUT = HERE / "build"
TOP = "def_arrays"

#: `(layer, resistor marker, model, min width, min space)` in nm: `Metal1` at
#: `M1.1` / `M1.2a` (`metal1_res` is `110/11` in the `klt` `gf180mcu` deck),
#: `Metal2..Metal5` from the mvp's `BEOL_RULES`.
METALS: dict[str, tuple[int, tuple[int, int], str, int, int]] = {
    "m1": (34, (110, 11), "rm1", 230, 230),
    **{key: tuple(rule) for key, rule in prim.BEOL_RULES.items()},
}
METAL_KEYS = ("m1", "m2", "m3", "m4", "m5")

#: Drawn area of one section (`spec/structure-map.md`, "Defect arrays").
SECTION_AREA_NM2 = 3_750_000_000
SECTIONS = 16
REFERENCE = 16  # member index of the matched reference path
#: Sheet resistance of the metal resistor models at the typical corner
#: (`sm141064.ngspice`: `rsh_rm* = 0.09`, `rsh_tm11k = 40e-3`), ohm / square.
RSH_TYPICAL = {"rm1": 0.09, "rm2": 0.09, "rm3": 0.09, "rm4": 0.09, "tm11k": 0.040}

#: Comb section: finger-length target, tip gap, spine width.
COMB_FINGER_LEN_TARGET = 40_000
COMB_TIP_GAP = 1_000
COMB_SPINE_W = 800
#: Width of the metal-m stub the DUT straps of a serpentine section land on.
STUB_W = 2_000

#: MOSCAP section: `6 x 25` fingers of `25 x 1 um` = 3,750 um^2 of gate
#: (`DF.1c` minimum finger length), the `def_go_bank` unit of `rf_char_mvp`.
MOSCAP_KINDS = {"03v3": "cap_nmos_03v3", "06v0": "cap_nmos_06v0"}
MOSCAP_FINGER_W = 25_000
MOSCAP_FINGER_L = 1_000
MOSCAP_FINGERS_PER_ROW = 25
MOSCAP_ROWS = 6
MOSCAP_ROW_PITCH = 36_000

#: MIM section: `6` isolated `25 x 25 um` option-B units in a column
#: (`MIMTM.8a` 25 um^2 unit plates, each far under the `MIMTM.8b` /
#: `MIMTM.11` 10,000 um^2 limit; `Metal5` under the `MSLOT5.1` 30 um).
MIM_MODEL = "cap_mim_2f0_m4m5_noshield"
MIM_UNIT = 25_000
MIM_UNITS = 6
MIM_UNIT_PITCH_Y = 30_000

# Switch-row frame (nm). Leaves sit on the mvp CMOS rails (VSS at y = 0,
# VDD / N-well at y = 12400). Bus-side straps leave north to the `Metal4`
# bank lines, DUT-side straps leave south to the sections, enables leave
# north on `Metal3` (over the `Metal2` straps, no via).
LEAF_PITCH = 5_400
BANK_LINES_Y0 = 24_000
BANK_LINE_PITCH = 1_000
BANK_LINE_W = 600
Y_DUT = -12_000
DUT_END = Y_DUT - 1_000
Y_EN_PIN = 30_000
EN_XN = 5_350  # n-enable riser: east of the p-enable riser, so it crosses no p-enable track
EN_XP = 4_250  # p-enable riser (starts at y = 6000, above the n-enable track)
EN_N_W = 400
EN_P_W = 600
STRAP_W = 500
PIN_SQ = 1_000
EN_PIN_SQ = 800
LEAD_L = 2_000
LEAD_W = 400

#: The `bus_isolate` subcircuit of `layout/rf_infra` (same switch geometry),
#: defined once at the end of the netlist for every cell to instantiate.
BUS_ISOLATE_SPICE = [
    ".subckt bus_isolate pad dut en_n en_p vdd vss",
    f"Xmn pad en_n dut vss nfet_03v3 w=1u l={mvp.spice_u(infra.LEAF['l_nm'])}",
    f"Xmp pad en_p dut vdd pfet_03v3 w=1u l={mvp.spice_u(infra.LEAF['l_nm'])}",
    ".ends",
]


def ceil5(v: int) -> int:
    return -((-v) // 5) * 5


def spice_u(nm: int) -> str:
    return mvp.spice_u(nm)


# ---------------------------------------------------------------------------
# Switch row
# ---------------------------------------------------------------------------


class Bank:
    """One array bank: `n_lines` bank switches at the west, then `SECTIONS + 1`
    member switch groups in a row. :meth:`draw` places the switches and their
    straps; :meth:`extend` (each family) attaches the sections at the DUT
    landings and appends their devices to :attr:`spice`."""

    def __init__(self, ly: db.Layout, cell: db.Cell, n_lines: int, lines: list[str]):
        self.ly = ly
        self.cell = cell
        self.p = mvp.Pen(ly, cell)
        self.n_lines = n_lines
        self.lines = lines
        self.spice: list[str] = []
        self.pins: dict[str, tuple[int, int]] = {}
        self.members: list[dict[str, tuple[int, int]]] = []

    # -- family hooks ------------------------------------------------------
    def member_pitch(self) -> int:
        raise NotImplementedError

    def dut_net(self, k: int, line: str) -> str:
        """Schematic node the member switch `k` / `line` lands on."""
        return f"dut_{k}_{line}"

    def dut_strap(self, k: int, line: str, x: int) -> None:
        """DUT-side strap of one leaf, from its landing at y = 5100 south."""
        self.p.route(L_M2, [(x, 5_100), (x, DUT_END)], STRAP_W)

    def extend(self) -> None:
        """Draw the sections; append their devices to `self.spice`."""

    # -- drawing -----------------------------------------------------------
    def pin(self, name: str, x: int, y: int, size: int = PIN_SQ) -> None:
        self.p.square(L_M3, x, y, size)
        self.p.label(name, x, y, L_M3_LBL)
        self.pins[name] = (x, y)

    def _enable_group(self, xs: list[int], pin_n: str, pin_p: str) -> None:
        """One shared enable pair for the leaves at `xs`: the n-enable on
        `Metal3` at y = 4000 through every gate landing, the p-enable on
        `Metal3` at y = 6000, one riser each from the last leaf."""
        p = self.p
        xl = xs[-1]
        for xj in xs:
            p.via_stack(xj + 2_150, 4_000, 36, 42, pad=600)
            p.via_stack(xj + 2_150, 6_000, 36, 42, pad=600)
        p.route(L_M3, [(xs[0] + 2_150, 4_000), (xl + EN_XN, 4_000)], EN_N_W)
        p.route(L_M3, [(xl + EN_XN, 4_000), (xl + EN_XN, Y_EN_PIN)], EN_N_W)
        p.route(L_M3, [(xs[0] + 2_150, 6_000), (xl + EN_XP, 6_000)], EN_P_W)
        p.route(L_M3, [(xl + EN_XP, 6_000), (xl + EN_XP, Y_EN_PIN)], EN_P_W)
        self.pin(pin_n, xl + EN_XN, Y_EN_PIN, EN_PIN_SQ)
        self.pin(pin_p, xl + EN_XP, Y_EN_PIN, EN_PIN_SQ)

    def draw(self) -> None:
        p = self.p
        n = self.n_lines
        bank_x = [i * LEAF_PITCH for i in range(n)]
        x_first = (n + 1) * LEAF_PITCH
        members_x = [x_first + k * self.member_pitch() for k in range(SECTIONS + 1)]
        per = self.leaves_per_member()
        x_last = members_x[-1] + (per - 1) * LEAF_PITCH
        mvp._draw_cmos_rails_and_taps(p, -2_000, x_last + 4_800 + 1_000, dualgate=False)

        # Rails: `vss` / `vdd` pins at the west, as in `bus_isolate`.
        p.box(L_M1, -2_500, -450, 0, 450)
        p.via_stack(-2_200, 0, 34, 42, pad=700)
        self.pin("vss", -2_200, 0)
        p.box(L_M1, -2_500, 11_950, 0, 12_850)
        p.via_stack(-2_200, 12_400, 34, 42, pad=700)
        self.pin("vdd", -2_200, 12_400)

        # Bank switches: pad side is the bus pin, DUT side rises to its bank line.
        last_strap_x = [members_x[-1] + LEAF_PITCH * j + 1_000 for j in range(n)]
        bank_dut_x = []
        for i, (xb, line) in enumerate(zip(bank_x, self.lines, strict=True)):
            pts = infra._draw_tgate(p, xb)
            y_line = BANK_LINES_Y0 + BANK_LINE_PITCH * i
            p.route(L_M2, [pts["dut"], (pts["dut"][0], y_line)], STRAP_W)
            p.via_stack(pts["dut"][0], y_line, 36, 46, pad=640)
            p.route(L_M2, [pts["pad"], (pts["pad"][0], DUT_END)], STRAP_W)
            p.via_stack(pts["pad"][0], DUT_END, 36, 42, pad=700)
            self.pin(f"bus_{line}", pts["pad"][0], DUT_END)
            bank_dut_x.append(pts["dut"][0])
            self.spice.append(f"Xswb_{line} bus_{line} bn_{line} ben_n ben_p vdd vss bus_isolate")
        self._enable_group(bank_x, "ben_n", "ben_p")

        # Bank lines (Metal4) from each bank switch's DUT strap to the last member.
        for i in range(n):
            y_line = BANK_LINES_Y0 + BANK_LINE_PITCH * i
            p.route(L_M4, [(bank_dut_x[i], y_line), (last_strap_x[i] + 400, y_line)], BANK_LINE_W)

        # Member switch groups.
        for k, x0 in enumerate(members_x):
            duts: dict[str, tuple[int, int]] = {}
            xs = [x0 + j * LEAF_PITCH for j in range(per)]
            for j, (xj, line) in enumerate(zip(xs, self.lines, strict=True)):
                pts = infra._draw_tgate(p, xj)
                y_line = BANK_LINES_Y0 + BANK_LINE_PITCH * j
                p.route(L_M2, [pts["pad"], (pts["pad"][0], y_line)], STRAP_W)
                p.via_stack(pts["pad"][0], y_line, 36, 46, pad=640)
                self.dut_strap(k, line, pts["dut"][0])
                duts[line] = (pts["dut"][0], DUT_END)
                self.spice.append(
                    f"Xsw_{k}_{line} bn_{line} {self.dut_net(k, line)} men_n_{k} men_p_{k} vdd vss bus_isolate"
                )
            self._enable_group(xs, f"men_n_{k}", f"men_p_{k}")
            self.members.append(duts)

    def leaves_per_member(self) -> int:
        return self.n_lines

    def header(self, name: str, extra: list[str]) -> str:
        order = [f"bus_{line}" for line in self.lines] + extra + ["vss", "vdd", "ben_n", "ben_p"]
        order += [f"men_n_{k}" for k in range(SECTIONS + 1)]
        order += [f"men_p_{k}" for k in range(SECTIONS + 1)]
        if set(order) != set(self.pins):
            raise AssertionError(f"{name}: pins {sorted(set(order) ^ set(self.pins))} mismatch")
        self.pin_order = order
        return f".subckt {name} {' '.join(order)}"


# ---------------------------------------------------------------------------
# Comb bank (`DEF-MC`): comb A of a section is switched to the bus, comb B of
# every section ties to `vbias`. A short is current between the combs.
# ---------------------------------------------------------------------------


class CombBank(Bank):
    def __init__(self, ly: db.Layout, cell: db.Cell, key: str):
        super().__init__(ly, cell, 1, ["a"])
        self.key = key
        self.layer, self.marker, self.model, self.w, self.s = METALS[key]
        pitch = self.w + self.s
        y_hi_target = SECTION_AREA_NM2 // COMB_FINGER_LEN_TARGET
        self.fingers = round((y_hi_target - self.w) / pitch) + 1
        self.y_hi = (self.fingers - 1) * pitch + self.w
        self.finger_len = ceil5(-(-SECTION_AREA_NM2 // self.y_hi))
        self.window_area = self.finger_len * self.y_hi
        self.tip_gap = max(COMB_TIP_GAP, self.s)
        self.metal_area = self.fingers * (self.finger_len - self.tip_gap) * self.w + 2 * COMB_SPINE_W * self.y_hi

    def member_pitch(self) -> int:
        return 3_300 + COMB_SPINE_W + self.finger_len + 4_000

    def extend(self) -> None:
        p, layer = self.p, self.layer
        w, s, fl, gap, hi = self.w, self.s, self.finger_len, self.tip_gap, self.y_hi
        y_bot = Y_DUT - 2_000 - hi
        y_vb = y_bot - 4_000
        xb_list = []
        for k, duts in enumerate(self.members):
            dx = duts["a"][0]
            if k == REFERENCE:
                continue
            xa = dx + COMB_SPINE_W // 2  # comb A spine: x in [xa - spine_w, xa]
            p.box(layer, xa - COMB_SPINE_W, y_bot, xa, Y_DUT + 400)
            p.box(layer, xa + fl, y_bot, xa + fl + COMB_SPINE_W, y_bot + hi)
            for i in range(self.fingers):
                yt = y_bot + hi - i * (w + s)
                if i % 2 == 0:
                    p.box(layer, xa, yt - w, xa + fl - gap, yt)
                else:
                    p.box(layer, xa + gap, yt - w, xa + fl, yt)
            xb = xa + fl + COMB_SPINE_W // 2
            p.box(layer, xb - COMB_SPINE_W // 2, y_vb, xb + COMB_SPINE_W // 2, y_bot)
            p.via_stack(xb, y_vb, layer, 46, pad=900)
            p.via_stack(dx, DUT_END, 36, layer, pad=700)
            xb_list.append(xb)
        p.route(L_M4, [(xb_list[0] - 2_000, y_vb), (xb_list[-1] + 2_000, y_vb)], 1_200)
        p.route(L_M3, [(xb_list[0] - 2_000, y_vb), (xb_list[0] - 6_000, y_vb)], 800)
        self.pin("vbias", xb_list[0] - 6_000, y_vb)
        self.footprint_nm = [2 * COMB_SPINE_W + fl, Y_DUT - y_vb]


# ---------------------------------------------------------------------------
# Serpentine bank (`DEF-MS`): 4-terminal Kelvin per section. An open is a
# section whose resistance is far above the Kelvin-short residual.
# ---------------------------------------------------------------------------


class SerpentineBank(Bank):
    LINES = ["fp", "sp", "sn", "fn"]

    def __init__(self, ly: db.Layout, cell: db.Cell, key: str):
        super().__init__(ly, cell, 4, list(self.LINES))
        self.key = key
        self.layer, self.marker, self.model, self.w, self.s = METALS[key]
        pitch = self.w + self.s
        n = 2 * round(3 * LEAF_PITCH / pitch / 2)  # even: both terminals at the top
        self.runs = n
        self.width = (n - 1) * pitch + self.w
        self.run_len = ceil5(-(-SECTION_AREA_NM2 // self.width))
        self.window_area = self.width * self.run_len
        self.body_len = n * self.run_len + (n - 1) * self.s  # extracted L = area / w
        self.metal_area = self.body_len * self.w
        self.r_nominal = RSH_TYPICAL[self.model] * self.body_len / self.w

    def member_pitch(self) -> int:
        return 4 * LEAF_PITCH

    def dut_net(self, k: int, line: str) -> str:
        if line in ("fp", "fn"):
            return f"dut_{k}_{line}"
        return f"p_{k}" if line == "sp" or k == REFERENCE else f"n_{k}"

    def dut_strap(self, k: int, line: str, x: int) -> None:
        """The sense straps are plain; each force strap carries its marked
        `2 x 0.4 um` Metal2 lead resistor north of the Kelvin junction."""
        p = self.p
        if line in ("sp", "sn"):
            p.route(L_M2, [(x, 5_100), (x, DUT_END)], STRAP_W)
            return
        y_r_hi, y_r_lo = Y_DUT + 3_000, Y_DUT + 1_000
        # The marked body is `LEAD_L` long; the `Metal2` runs 400 nm past each
        # end of it so both terminals sit outside the marker (`rm2_lead` form).
        p.route(L_M2, [(x, 5_100), (x, y_r_hi + 500)], STRAP_W)
        p.box(L_M2, x - LEAD_W // 2, y_r_lo - 400, x + LEAD_W // 2, y_r_hi + 400)
        p.box(L_M2_RES, x - LEAD_W // 2, y_r_lo, x + LEAD_W // 2, y_r_hi)
        p.route(L_M2, [(x, y_r_lo - 500), (x, DUT_END)], STRAP_W)

    def extend(self) -> None:
        p, layer, marker = self.p, self.layer, self.marker
        w, s, pitch, n, lr = self.w, self.s, self.w + self.s, self.runs, self.run_len
        y_bar_bot = Y_DUT - STUB_W
        y_top = y_bar_bot - s
        lead = f"rm2 l={spice_u(LEAD_L)} w={spice_u(LEAD_W)}"
        for k, duts in enumerate(self.members):
            xf, xsp, xsn, xfn = (duts[line][0] for line in self.LINES)
            if k == REFERENCE:
                # Kelvin short: one plain strap under all four landings.
                p.box(layer, xf - STUB_W // 2, y_bar_bot, xfn + STUB_W // 2, Y_DUT)
                self.spice += [f"Rlead_fp_{k} dut_{k}_fp p_{k} {lead}", f"Rlead_fn_{k} dut_{k}_fn p_{k} {lead}"]
            else:
                xa = xf - w // 2
                for j in range(n):
                    x = xa + j * pitch
                    p.box(layer, x, y_top - lr, x + w, y_top)
                    p.box(marker, x, y_top - lr, x + w, y_top)
                    if j < n - 1:
                        if j % 2 == 0:
                            p.box(layer, x, y_top - lr, x + pitch + w, y_top - lr + w)
                            p.box(marker, x, y_top - lr, x + pitch + w, y_top - lr + w)
                        else:
                            p.box(layer, x, y_top - w, x + pitch + w, y_top)
                            p.box(marker, x, y_top - w, x + pitch + w, y_top)
                # The terminal runs rise clear of the body; a wide stub carries
                # the force strap and its sense tap to the Kelvin junction.
                xb = xa + (n - 1) * pitch
                p.box(layer, xa, y_top - 200, xa + w, y_bar_bot + 200)
                p.box(layer, xb, y_top - 200, xb + w, y_bar_bot + 200)
                p.box(layer, xf - STUB_W // 2, y_bar_bot, xsp + STUB_W // 2, Y_DUT)
                p.box(layer, xsn - STUB_W // 2, y_bar_bot, xfn + STUB_W // 2, Y_DUT)
                self.spice += [
                    f"Rlead_fp_{k} dut_{k}_fp p_{k} {lead}",
                    f"Rbody_{k} p_{k} n_{k} {self.model} l={spice_u(self.body_len)} w={spice_u(w)}",
                    f"Rlead_fn_{k} dut_{k}_fn n_{k} {lead}",
                ]
            for dx in (xf, xsp, xsn, xfn):
                p.via_stack(dx, DUT_END, 36, layer, pad=900)
        self.footprint_nm = [4 * LEAF_PITCH, Y_DUT - (y_top - lr)]


# ---------------------------------------------------------------------------
# Gate-oxide bank (`DEF-GO`): gates switched, source/drain/well bars on `vss`.
# ---------------------------------------------------------------------------


class GateOxideBank(Bank):
    def __init__(self, ly: db.Layout, cell: db.Cell, key: str):
        super().__init__(ly, cell, 1, ["g"])
        self.key = key
        self.kind = MOSCAP_KINDS[key]
        self.window_area = MOSCAP_ROWS * MOSCAP_FINGERS_PER_ROW * MOSCAP_FINGER_W * MOSCAP_FINGER_L
        self.metal_area = self.window_area

    def member_pitch(self) -> int:
        return 44_000

    def dut_net(self, k: int, line: str) -> str:
        return f"g_{k}"

    def extend(self) -> None:
        p = self.p
        # One 25-finger row is drawn once as a child cell and instantiated
        # `SECTIONS x MOSCAP_ROWS` times (identical geometry, small GDS).
        unit = self.ly.create_cell(f"{self.cell.name}__moscap_row")
        taps = prim.draw_moscap_array(
            self.ly, unit, 0, 0, self.kind, MOSCAP_FINGER_W, MOSCAP_FINGER_L, MOSCAP_FINGERS_PER_ROW
        )
        a_dy = MOSCAP_FINGER_W + 800
        if taps["A"] != (1_600, a_dy) or taps["B"] != (3_400, -700):
            raise AssertionError(f"{self.cell.name}: moscap landing moved {taps}")
        row0 = Y_DUT - 4_300 - MOSCAP_FINGER_W - 1_100
        last_oy = row0 - (MOSCAP_ROWS - 1) * MOSCAP_ROW_PITCH
        y_bus = last_oy - 3_600
        x_last = 0
        for k, duts in enumerate(self.members):
            dx = duts["g"][0]
            if k == REFERENCE:
                continue
            cx0 = dx - 1_600
            x_last = cx0 + 3_700
            p.box(L_M3, dx - 300, last_oy + a_dy - 300, dx + 300, Y_DUT + 300)
            for r in range(MOSCAP_ROWS):
                oy = row0 - r * MOSCAP_ROW_PITCH
                self.cell.insert(db.CellInstArray(unit.cell_index(), db.Trans(cx0, oy)))
                self.spice += prim.moscap_spice_cards(
                    f"go_{k}_r{r}", f"g_{k}", "vss", self.kind, MOSCAP_FINGER_W, MOSCAP_FINGER_L, MOSCAP_FINGERS_PER_ROW
                )
            p.box(L_M3, cx0 + 3_100, y_bus - 300, cx0 + 3_700, row0 - 400)
            p.box(L_M3, cx0 - 100, y_bus - 300, cx0 + 500, row0 - 2_800)
            p.via_stack(dx, DUT_END, 36, 42, pad=700)
        # Section ground bus, tied to the switch row's VSS rail tap.
        p.route(L_M3, [(-2_200, y_bus), (x_last + 1_500, y_bus)], 1_000)
        p.route(L_M3, [(-2_200, y_bus), (-2_200, 0)], 700)
        self.footprint_nm = [self.member_pitch() - 4_000, Y_DUT - y_bus]


# ---------------------------------------------------------------------------
# MIM bank (`DEF-MIM`): common `vbias` top plate, switched isolated bottom plates.
# ---------------------------------------------------------------------------


class MimBank(Bank):
    def __init__(self, ly: db.Layout, cell: db.Cell, key: str):
        super().__init__(ly, cell, 1, ["b"])
        self.window_area = MIM_UNITS * MIM_UNIT * MIM_UNIT
        self.metal_area = self.window_area
        self.row0 = Y_DUT - 27_000

    def member_pitch(self) -> int:
        return 34_000

    def dut_net(self, k: int, line: str) -> str:
        return f"b_{k}"

    def extend(self) -> None:
        p = self.p
        unit_str = spice_u(MIM_UNIT)
        # One option-B unit is drawn once as a child cell and instantiated
        # `SECTIONS x MIM_UNITS` times (identical geometry, small GDS).
        unit = self.ly.create_cell(f"{self.cell.name}__mim_unit")
        taps = prim.draw_option_b_mim(mvp.Pen(self.ly, unit), 0, 0, MIM_UNIT, MIM_UNIT, add_top_m3_tab=False)
        if taps["bot_m3"] != (13_400, -1_900):
            raise AssertionError(f"{self.cell.name}: MIM landing moved {taps}")
        last_by = self.row0 - (MIM_UNITS - 1) * MIM_UNIT_PITCH_Y - 1_900
        x_units = [duts["b"][0] - 13_400 for duts in self.members]
        for k, duts in enumerate(self.members):
            dx, x0 = duts["b"][0], x_units[k]
            if k == REFERENCE:
                continue
            p.box(L_M3, dx - 500, last_by - 500, dx + 500, Y_DUT + 300)
            for r in range(MIM_UNITS):
                y0 = self.row0 - r * MIM_UNIT_PITCH_Y
                self.cell.insert(db.CellInstArray(unit.cell_index(), db.Trans(x0, y0)))
                # Per-section bottom strap (isolated from every other section).
                p.route(L_M3, [(x0 - 2_000, y0 - 1_900), (x0 + MIM_UNIT + 2_000, y0 - 1_900)], 1_600)
                self.spice.append(f"Xmim_{k}_{r} b_{k} vbias {MIM_MODEL} c_width={unit_str} c_length={unit_str}")
            p.via_stack(dx, DUT_END, 36, 42, pad=700)
        # Common top plate: a Metal5 strap per unit row across every section,
        # joined by a Metal5 spine at the west -> `vbias`.
        x_w = x_units[0] - 6_000
        x_e = x_units[SECTIONS - 1] + MIM_UNIT + 2_000
        ty0 = self.row0 + MIM_UNIT - 500
        for r in range(MIM_UNITS):
            ty = ty0 - r * MIM_UNIT_PITCH_Y
            p.route(L_M5, [(x_w, ty), (x_e, ty)], 1_600)
        p.route(L_M5, [(x_w, ty0), (x_w, ty0 - (MIM_UNITS - 1) * MIM_UNIT_PITCH_Y)], 1_600)
        p.via_stack(x_w, ty0, 42, 81, pad=1_400)
        p.route(L_M3, [(x_w, ty0), (x_w - 3_000, ty0)], 1_000)
        self.pin("vbias", x_w - 3_000, ty0)
        self.footprint_nm = [MIM_UNIT + 4_000, Y_DUT - (self.row0 - (MIM_UNITS - 1) * MIM_UNIT_PITCH_Y - 2_400)]


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

FAMILIES: dict[str, dict] = {
    "def_mc": {"bank": CombBank, "ids": METAL_KEYS, "structure_id": "DEF-MC", "extra": ["vbias"]},
    "def_ms": {"bank": SerpentineBank, "ids": METAL_KEYS, "structure_id": "DEF-MS", "extra": []},
    "def_go": {"bank": GateOxideBank, "ids": tuple(MOSCAP_KINDS), "structure_id": "DEF-GO", "extra": []},
    "def_mim": {"bank": MimBank, "ids": ("mim",), "structure_id": "DEF-MIM", "extra": ["vbias"]},
}
#: `(cell name, family, variant key)` for the 13 arrays.
CELLS: list[tuple[str, str, str]] = [
    (f"def_mim" if fam == "def_mim" else f"{fam}_{key}", fam, key)
    for fam, spec in FAMILIES.items()
    for key in spec["ids"]
]


def build_cell(ly: db.Layout, name: str, fam: str, key: str) -> tuple[db.Cell, dict, list[str]]:
    spec = FAMILIES[fam]
    cell = ly.create_cell(name)
    bank = spec["bank"](ly, cell, key)
    bank.draw()
    bank.extend()
    spice = [bank.header(name, spec["extra"]), *bank.spice, ".ends"]
    info: dict = {
        "cell": name,
        "structure_id": spec["structure_id"],
        "family": fam,
        "variant": key,
        "sections": SECTIONS,
        "reference_member": REFERENCE,
        "section_window_um2": bank.window_area / 1e6,
        "section_metal_area_um2": round(bank.metal_area / 1e6, 3),
        "drawn_area_um2": round(SECTIONS * bank.window_area / 1e6, 3),
        "selector_switches": (SECTIONS + 1) * bank.n_lines + bank.n_lines,
        "section_footprint_um2": bank.footprint_nm[0] * bank.footprint_nm[1] / 1e6,
        "pins_nm": bank.pins,
        "pin_order": bank.pin_order,
    }
    if isinstance(bank, (CombBank, SerpentineBank)):
        info.update({"metal": key, "model": bank.model, "width_nm": bank.w, "space_nm": bank.s})
    if isinstance(bank, CombBank):
        info.update({"window_nm": [bank.finger_len, bank.y_hi], "fingers": bank.fingers, "tip_gap_nm": bank.tip_gap})
    if isinstance(bank, SerpentineBank):
        info.update(
            {
                "window_nm": [bank.width, bank.run_len],
                "runs": bank.runs,
                "body_length_um": bank.body_len / 1000,
                "body_width_um": bank.w / 1000,
                "r_section_typical_ohm": round(bank.r_nominal, 3),
            }
        )
    if isinstance(bank, GateOxideBank):
        info.update(
            {
                "model": bank.kind,
                "fingers_per_section": MOSCAP_ROWS * MOSCAP_FINGERS_PER_ROW,
                "finger_w_um": MOSCAP_FINGER_W / 1000,
                "finger_l_um": MOSCAP_FINGER_L / 1000,
            }
        )
    if isinstance(bank, MimBank):
        info.update({"model": MIM_MODEL, "units_per_section": MIM_UNITS, "unit_um": [MIM_UNIT / 1000, MIM_UNIT / 1000]})
    return cell, info, spice


def build(out_dir: Path, *, fill: bool = True) -> dict:
    """Write `build/def_arrays.gds` (top `def_arrays`: the 13 cells in a row),
    the standalone filled cells under `build/cells/` (`fill=False` skips them),
    `build/def_arrays.spice` and `build/manifest.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cells_dir = out_dir / "cells"
    cells_dir.mkdir(parents=True, exist_ok=True)

    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(TOP)
    spice: list[str] = [
        "* gf180-rf-char DEF-* defect arrays -- GENERATED by layout/def_arrays/generate.py",
        "* Schematic reference netlists of the cells in def_arrays.gds (klt lvs reference).",
    ]
    cells: dict[str, dict] = {}
    x = 0
    for name, fam, key in CELLS:
        cell, info, sp = build_cell(ly, name, fam, key)
        bb = cell.bbox()
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans(x - bb.left, -bb.bottom)))
        x += bb.width() + 12_000
        cells[name] = {**info, "bbox_nm": [bb.left, bb.bottom, bb.right, bb.top]}
        core = bb.width() * bb.height()
        cells[name]["core_area_mm2"] = round(core / 1e12, 5)
        cells[name]["structure_area_mm2"] = round(SECTIONS * cells[name]["section_footprint_um2"] * 1e6 / 1e12, 5)
        cells[name]["selector_overhead_mm2"] = round(
            (core - SECTIONS * cells[name]["section_footprint_um2"] * 1e6) / 1e12, 5
        )
        spice += ["", *sp]
    spice += ["", *BUS_ISOLATE_SPICE]
    spice_text = "\n".join(spice) + "\n"
    (out_dir / "def_arrays.spice").write_text(spice_text)
    gds_sha = mvp.write_deterministic_gds(ly, out_dir / f"{TOP}.gds")

    margin = 24_000
    for name, fam, key in CELLS if fill else ():
        sly = db.Layout()
        sly.dbu = 0.001
        cell, info, _ = build_cell(sly, name, fam, key)
        bb = cell.bbox()
        ext = db.Box(bb.left - margin, bb.bottom - margin, bb.right + margin, bb.top + margin)
        mvp.Pen(sly, cell).box(L_BORDER, ext.left, ext.bottom, ext.right, ext.top)
        pin_boxes = [db.Box(px - 600, py - 600, px + 600, py + 600) for px, py in info["pins_nm"].values()]
        mvp.add_density_fill(sly, cell, ext, pin_boxes)
        sha = mvp.write_deterministic_gds(sly, cells_dir / f"{name}.gds")
        cells[name]["standalone_gds_sha256"] = sha
        cells[name]["standalone_bbox_nm"] = [ext.left, ext.bottom, ext.right, ext.top]

    manifest = {
        "top": TOP,
        "families": ["DEF-MC", "DEF-MS", "DEF-GO", "DEF-MIM"],
        "pdk": "gf180mcuD (5LM)",
        "drawn_area_definition": (
            "section window: bounding box of the comb fingers / serpentine runs, gate area of a "
            "MOSCAP section, plate area of a MIM section"
        ),
        "gds_sha256": gds_sha,
        "spice_sha256": hashlib.sha256(spice_text.encode()).hexdigest(),
        "cells": cells,
        "totals": {
            "arrays": len(CELLS),
            "sections": len(CELLS) * SECTIONS,
            "drawn_area_mm2": round(sum(c["drawn_area_um2"] for c in cells.values()) / 1e6, 4),
            "structure_area_mm2": round(sum(c["structure_area_mm2"] for c in cells.values()), 4),
            "core_area_mm2": round(sum(c["core_area_mm2"] for c in cells.values()), 4),
            "selector_overhead_mm2": round(sum(c["selector_overhead_mm2"] for c in cells.values()), 4),
            "selector_switches": sum(c["selector_switches"] for c in cells.values()),
        },
        "reused_from": [
            "layout/rf_infra/generate.py:_draw_tgate (gf180-cryo-char switch geometry)",
            "layout/rf_char_mvp/primitives.py:draw_moscap_array",
            "layout/rf_char_mvp/primitives.py:draw_option_b_mim",
        ],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--no-fill", action="store_true", help="skip the standalone filled cells (quick look)")
    args = parser.parse_args()
    manifest = build(args.out, fill=not args.no_fill)
    totals = manifest["totals"]
    print(
        f"Generated {manifest['top']}: {totals['arrays']} arrays, {totals['sections']} sections, "
        f"drawn {totals['drawn_area_mm2']} mm^2, core {totals['core_area_mm2']} mm^2 "
        f"(sha256={manifest['gds_sha256'][:16]}...)"
    )


if __name__ == "__main__":
    main()
