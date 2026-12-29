# SPDX-License-Identifier: Apache-2.0
"""Deterministic KLayout generator for the gf180-rf-char passive families (`GF180MCU-D`).

Builds the RF-R resistor family (`rf_r`) of the ratified `spec/structure-map.md`:
each DUT on its matched CBCM pseudo-inverter branch, the no-DUT reference
branch it is read against, and the Kelvin bus short reference. Drawing helpers
are the `layout/rf_char_mvp/generate.py` ones (Pen, CBCM branch, phase
conditioner, density fill); this module adds the MOSCAP, poly-resistor and
diffusion-resistor primitives and assembles the cells.

    python3 layout/rf_passives/generate.py [--out layout/rf_passives/build]

Writes one standalone, density-filled GDS per cell under `build/cells/`, the
cell netlists under `build/`, and `build/manifest.json`. `verify.py` runs
`klt drc` and `klt lvs` on them.

Geometry (nm): a MOSCAP of gate area `n x n um` is n fingers of width n um and
length 1.0 um (`DF.1c`) between two source/drain straps, tied on Metal1 at
the right, with the gates joined by a field-poly strap at the left. A resistor
is its body under RES_MK (and SAB for poly) plus the model's 1 um `rt1`/`rt2`
heads at both ends.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from layout.rf_char_mvp.generate import (  # noqa: E402
    L_BORDER,
    L_CONTACT,
    L_DUALGATE,
    L_M1,
    L_M2,
    L_M3,
    L_NPLUS,
    L_NWELL,
    L_POLY2,
    L_PPLUS,
    Pen,
    _draw_cbcm_branch,
    _draw_inv_stage,
    add_density_fill,
    spice_u,
    write_deterministic_gds,
)
from layout.rf_char_mvp.primitives import draw_cmos_rails_and_taps  # noqa: E402

DEFAULT_OUT = HERE / "build"

L_COMP = (22, 0)
L_MOS_CAP_MK = (166, 5)
L_RES_MK = (110, 5)
L_SAB = (49, 0)
L_RESISTOR = (62, 0)
L_RM2 = (110, 12)
L_M2_LBL = (36, 10)
L_M3_LBL = (42, 10)

#: CBCM row geometry copied from the MVP `cbcm_pair` cell (nm, before offsets).
BRANCH_X0 = 17_000
BRANCH_PITCH = 8_000
TAP_Y = 20_000
LABEL_LAYER = L_M3_LBL

#: RF-R DUTs in branch order: tag -> (model, W nm, L nm, body, well rail)
RF_R_DUTS = {
    "npolyf": ("npolyf_u", 20_000, 60_000, "poly_n", None),
    "ppolyf": ("ppolyf_u", 20_000, 56_000, "poly_p", None),
    "ppolyf1k": ("ppolyf_u_1k", 35_000, 35_000, "poly_1k", None),
    "nplusu": ("nplus_u", 6_000, 95_000, "diff_n", None),
    "pplusu": ("pplus_u", 8_000, 43_000, "diff_p", "vdd"),
}


def u(nm: int) -> str:
    return spice_u(nm)


def contact_grid(
    p: Pen, x0: int, x1: int, y0: int, y1: int, *, edge: int = 300, pitch: int = 520
) -> int:
    """Fill a rectangle with a 0.22 um contact grid (0.30 um space); returns the count."""
    n = 0
    for x in range(x0 + edge, x1 - edge + 1, pitch):
        for y in range(y0 + edge, y1 - edge + 1, pitch):
            p.square(L_CONTACT, x, y, 220)
            n += 1
    return n


# ---------------------------------------------------------------------------
# 1. MOSCAP primitive (cap_nmos_03v3 / cap_nmos_06v0)
# ---------------------------------------------------------------------------
def moscap_height(fingers: int) -> int:
    return 2 * 900 + fingers * 1_000 + (fingers - 1) * 500


def draw_moscap(
    p: Pen, x0: int, y_top: int, width: int, fingers: int, *, dualgate: bool = False
) -> dict:
    """One multi-finger MOSCAP with its top edge at `y_top`: `fingers` poly gates of
    width `width` and length 1.0 um over one active strip, a source/drain strap at
    each end tied on Metal1 at the right, the gates joined by a field-poly strap at
    the left that carries the gate contact below the active.

    Returns Metal1 landings `gate`, `plate`, a p-substrate tap landing `sub` on the
    right of the plate column, and the extent `bbox`.
    """
    l_nm, gap, sd_h, ext, strap_w = 1_000, 500, 900, 400, 600
    x1 = x0 + width
    y0 = y_top - moscap_height(fingers)
    xs = x0 - ext - strap_w
    p.box(L_COMP, x0, y0, x1, y_top)
    p.box(L_NPLUS, x0 - 160, y0 - 160, x1 + 160, y_top + 160)
    p.box(L_POLY2, xs, y0 + sd_h, xs + strap_w, y_top - sd_h)
    for i in range(fingers):
        y = y0 + sd_h + i * (l_nm + gap)
        p.box(L_POLY2, xs, y, x1, y + l_nm)
    for ya, yb in ((y0, y0 + sd_h), (y_top - sd_h, y_top)):
        contact_grid(p, x0, x1, ya, yb)
        p.box(L_M1, x0 + 200, ya + 150, x1 + 1_100, yb - 150)
    p.box(L_M1, x1 + 500, y0 + 150, x1 + 1_100, y_top - 150)
    # gate contact on the field-poly strap, below the active
    p.box(L_POLY2, xs, y0 - 300, xs + strap_w, y0 + sd_h)
    p.square(L_CONTACT, xs + strap_w // 2, y0 - 100, 220)
    p.square(L_M1, xs + strap_w // 2, y0 - 100, 700)
    p.box(L_MOS_CAP_MK, x0, y0, x1, y_top)
    # p+ substrate tap right of the plate column
    tx = x1 + 2_300
    p.box(L_COMP, tx, y0, tx + 1_200, y_top)
    p.box(L_PPLUS, tx - 160, y0 - 160, tx + 1_360, y_top + 160)
    contact_grid(p, tx, tx + 1_200, y0, y_top)
    p.box(L_M1, tx + 150, y0 + 150, tx + 1_050, y_top - 150)
    if dualgate:
        p.box(L_DUALGATE, xs - 1_000, y0 - 1_300, tx + 2_100, y_top + 1_000)
    return {
        "gate": (xs + strap_w // 2, y0 - 100),
        "plate": (x1 + 800, (y0 + y_top) // 2),
        "sub": (tx + 600, y0 + 1_200),
        "bbox": (xs - 1_000, y0 - 1_300, tx + 2_100, y_top + 1_000),
    }


# ---------------------------------------------------------------------------
# 2. Resistor primitives
# ---------------------------------------------------------------------------
HEAD = 1_000


def _resistor_body(p: Pen, x0: int, y0: int, w: int, l: int) -> tuple[int, int]:
    """SAB and RES_MK of a resistor body `l x w` at (x0 + head, y0): the salicide block
    extends 0.3 um beyond the body on its long sides (SB.6/SB.9) and the conductor
    runs on through its 1 um heads beyond the block (SB.7/SB.10); RES_MK covers the
    body exactly (klt and the PDK deck take the marked body as the device)."""
    xa = x0 + HEAD
    p.box(L_SAB, xa, y0 - 300, xa + l, y0 + w + 300)
    p.box(L_RES_MK, xa, y0, xa + l, y0 + w)
    return xa, xa + l


def _resistor_terminals(p: Pen, xa: int, xb: int, y0: int, w: int) -> None:
    """Contacts and Metal1 pads in the two 1 um heads [xa, xa + head] and [xb - head, xb]."""
    for xc in (xa, xb - HEAD):
        contact_grid(p, xc, xc + HEAD, y0, y0 + w)
        p.box(L_M1, xc + 150, y0 + 150, xc + HEAD - 150, y0 + w - 150)


def draw_poly_resistor(p: Pen, x0: int, y0: int, w: int, l: int, kind: str) -> dict:
    """Unsalicided poly resistor, body `l x w`, with the model's 1 um `rt1`/`rt2` heads.
    `kind`: `poly_n` (npolyf_u), `poly_p` (ppolyf_u), `poly_1k` (ppolyf_u_1k)."""
    xa, xb = x0, x0 + l + 2 * HEAD
    p.box(L_POLY2, xa, y0, xb, y0 + w)
    body_a, body_b = _resistor_body(p, x0, y0, w, l)
    if kind == "poly_1k":
        # high-sheet body: the Resistor layer over the body, Pplus only in the heads
        p.box(L_RESISTOR, body_a, y0, body_b, y0 + w)
        for xc in (xa, body_b):
            p.box(L_PPLUS, xc - 160, y0 - 160, xc + HEAD + 160, y0 + w + 160)
    else:
        p.box(
            L_NPLUS if kind == "poly_n" else L_PPLUS,
            xa - 160,
            y0 - 160,
            xb + 160,
            y0 + w + 160,
        )
    _resistor_terminals(p, xa, xb, y0, w)
    return {
        "a": (xa + HEAD // 2, y0 + w // 2),
        "b": (xb - HEAD // 2, y0 + w // 2),
        "bbox": (xa - 160, y0 - 300, xb + 160, y0 + w + 300),
    }


def draw_diff_resistor(p: Pen, x0: int, y0: int, w: int, l: int, kind: str) -> dict:
    """Unsalicided diffusion resistor, body `l x w`, with the model's 1 um heads.
    `kind`: `diff_n` (nplus_u in p-substrate) or `diff_p` (pplus_u in an n-well with
    its tap strip below the body, tied to VDD)."""
    xa, xb = x0, x0 + l + 2 * HEAD
    p.box(L_COMP, xa, y0, xb, y0 + w)
    p.box(
        L_NPLUS if kind == "diff_n" else L_PPLUS,
        xa - 160,
        y0 - 160,
        xb + 160,
        y0 + w + 160,
    )
    _resistor_body(p, x0, y0, w, l)
    _resistor_terminals(p, xa, xb, y0, w)
    out = {
        "a": (xa + HEAD // 2, y0 + w // 2),
        "b": (xb - HEAD // 2, y0 + w // 2),
        "bbox": (xa - 160, y0 - 300, xb + 160, y0 + w + 300),
    }
    if kind == "diff_p":
        wy0 = y0 - 3_400
        p.box(L_NWELL, xa - 1_000, wy0 - 1_000, xb + 1_000, y0 + w + 1_000)
        p.box(L_COMP, xa, wy0, xb, wy0 + 900)
        p.box(L_NPLUS, xa - 160, wy0 - 160, xb + 160, wy0 + 900 + 160)
        contact_grid(p, xa, xb, wy0, wy0 + 900)
        p.box(L_M1, xa + 150, wy0 + 150, xb - 150, wy0 + 900 - 150)
        out["well"] = ((xa + xb) // 2, wy0 + 450)
        out["bbox"] = (xa - 1_000, wy0 - 1_000, xb + 1_000, y0 + w + 1_000)
    return out


# ---------------------------------------------------------------------------
# 3. CBCM row: phase conditioner + N pseudo-inverter branches with Kelvin taps
# ---------------------------------------------------------------------------
class CbcmRow:
    """The MVP `cbcm_pair` instrumentation, generalized to any number of branches."""

    def __init__(self, layout: db.Layout, name: str, n_branches: int) -> None:
        self.name = name
        self.cell = layout.create_cell(name)
        self.p = Pen(layout, self.cell, (8_000, 8_000))
        p = self.p
        row_w = BRANCH_X0 + n_branches * BRANCH_PITCH
        draw_cmos_rails_and_taps(p, 0, row_w, dualgate=False)
        p1_in, p1_out = _draw_inv_stage(p, 600, 540)
        p2a_in, p2a_out = _draw_inv_stage(p, 5_400, 540)
        p2b_in, p2b_out = _draw_inv_stage(p, 10_200, 540)
        p.route(L_M2, [p2a_out, p2b_in], 400)
        self.branches = [
            _draw_cbcm_branch(p, BRANCH_X0 + k * BRANCH_PITCH, 540)
            for k in range(n_branches)
        ]
        # PMOS gates on phi1_n (Metal3, y = 6 um), NMOS gates on phi2_b (Metal3, y = 4 um)
        p.via_stack(*p1_out, 36, 42, pad=600)
        p.via_stack(*p2b_out, 36, 42, pad=600)
        for br in self.branches:
            p.via_stack(*br["pgate"], 36, 42, pad=600)
            p.via_stack(*br["ngate"], 36, 42, pad=600)
        p.route(L_M3, [p1_out, (p1_out[0], 6_000), self.branches[-1]["pgate"]], 600)
        p.route(L_M3, [p2b_out, (p2b_out[0], 4_000), self.branches[-1]["ngate"]], 600)
        self.phi1 = (p1_in[0], TAP_Y)
        self.phi2 = (p2a_in[0], TAP_Y)
        p.route(L_M2, [p1_in, self.phi1], 500)
        p.route(L_M2, [p2a_in, self.phi2], 500)
        p.via_stack(*self.phi1, 36, 42, pad=640)
        p.via_stack(*self.phi2, 36, 42, pad=640)
        # Kelvin force/sense taps of every branch: sense from the PMOS source, force
        # through a 2 um x 0.4 um rm2 lead
        self.taps = []
        for br in self.branches:
            sx = br["psrc"][0]
            fx = sx - 3_200
            p.route(L_M2, [br["psrc"], (sx, TAP_Y)], 440)
            p.route(L_M2, [(sx, 15_600), (fx, 15_600)], 400)
            p.box(L_M2, fx - 200, 15_400, fx + 200, TAP_Y + 400)
            p.box(L_RM2, fx - 200, 16_600, fx + 200, 18_600)
            self.taps.append({"f": (fx, TAP_Y), "s": (sx, TAP_Y)})
        self.vss = (-2_000, 0)
        p.box(L_M1, -2_300, -450, 0, 450)
        self.vdd = (-5_000, 12_400)
        p.box(L_M1, -5_300, 11_950, 0, 12_850)
        # elements as (name, model, nets, params): rendered as subckt calls for klt
        # and as M/R cards for the foundry LVS deck, from one description
        self.elements = [
            (
                "mp_p1",
                "pfet_03v3",
                ("phi1_n", "phi1", "vdd", "vdd"),
                {"w": "4u", "l": "0.54u"},
            ),
            (
                "mn_p1",
                "nfet_03v3",
                ("phi1_n", "phi1", "vss", "vss"),
                {"w": "2u", "l": "0.54u"},
            ),
            (
                "mp_p2a",
                "pfet_03v3",
                ("phi2_n", "phi2", "vdd", "vdd"),
                {"w": "4u", "l": "0.54u"},
            ),
            (
                "mn_p2a",
                "nfet_03v3",
                ("phi2_n", "phi2", "vss", "vss"),
                {"w": "2u", "l": "0.54u"},
            ),
            (
                "mp_p2b",
                "pfet_03v3",
                ("phi2_b", "phi2_n", "vdd", "vdd"),
                {"w": "4u", "l": "0.54u"},
            ),
            (
                "mn_p2b",
                "nfet_03v3",
                ("phi2_b", "phi2_n", "vss", "vss"),
                {"w": "2u", "l": "0.54u"},
            ),
        ]

    def pin(
        self, name: str, xy: tuple[int, int], *, layer: int = 42, size: int = 1_000
    ) -> tuple[int, int]:
        self.p.square((layer, 0), xy[0], xy[1], size)
        self.p.label(name, xy[0], xy[1], LABEL_LAYER)
        return xy

    def branch(self, k: int, dut: tuple | None) -> None:
        """Add CBCM branch k: its Kelvin rm2 lead, the pseudo-inverter and the DUT
        (`dut` = (name, model, nets, params) or None for the no-DUT reference)."""
        self.elements.append(
            (
                f"rkelvin_{k}",
                "rm2",
                (f"f_{k}", f"s_{k}"),
                {"r_length": "2u", "r_width": "0.4u"},
            )
        )
        self.elements.append(
            (
                f"mp_{k}",
                "pfet_03v3",
                (f"dut_{k}", "phi1_n", f"s_{k}", "vdd"),
                {"w": "4u", "l": "0.54u"},
            )
        )
        self.elements.append(
            (
                f"mn_{k}",
                "nfet_03v3",
                (f"dut_{k}", "phi2_b", "vss", "vss"),
                {"w": "2u", "l": "0.54u"},
            )
        )
        if dut is not None:
            self.elements.append(dut)


# ---------------------------------------------------------------------------
# 4. Netlists: the same elements as subckt calls (klt) and as M/R cards (foundry deck)
# ---------------------------------------------------------------------------
MOS_MODELS = ("nfet_03v3", "pfet_03v3")


def subckt_netlist(
    top: str, pins: list[str], elements: list[tuple], notes: list[str]
) -> list[str]:
    """Subcircuit-call form: one `X` card per element, the form `klt lvs` converts."""
    lines = [f".subckt {top} {' '.join(pins)}", *notes]
    for name, model, nets, params in elements:
        lines.append(
            f"X{name} {' '.join(nets)} {model} {' '.join(f'{k}={v}' for k, v in params.items())}"
        )
    return [*lines, ".ends"]


def flat_lvs_netlist(top: str, pins: list[str], elements: list[tuple]) -> list[str]:
    """Reference for the foundry `gf180mcu.lvs` runset: a flat circuit of `M` and `R`
    cards (its reader takes resistors as `R` elements carrying the PDK model name)."""
    lines = [
        f"* {top}: flat LVS reference, same elements as {top}.spice",
        f".subckt {top} {' '.join(pins)}",
    ]
    for name, model, nets, params in elements:
        if model in MOS_MODELS:
            card, params = "M", params
        else:  # every resistor model takes l/w here (rm2 included)
            card, params = "R", {"l": params["r_length"], "w": params["r_width"]}
        lines.append(
            f"{card}{name} {' '.join(nets)} {model} {' '.join(f'{k}={v}' for k, v in params.items())}"
        )
    return [*lines, ".ends"]


# ---------------------------------------------------------------------------
# 5. RF-R cell
# ---------------------------------------------------------------------------
#: `rf_r_lvs`: the same cell with only the `ppolyf_u` resistors (the classes `klt`'s
#: gf180mcu deck declared before 2AMLogic/klayout-tools#9403 was fixed); kept as a
#: reduced second LVS case.
RF_R_KLT_DUTS = {k: v for k, v in RF_R_DUTS.items() if k in ("ppolyf", "ppolyf1k")}


def rf_r_pins(duts: dict) -> list[str]:
    n = len(duts) + 1
    return (
        ["phi1", "phi2", "vdd", "vss"]
        + [f"{name}_{k}" for k in range(n) for name in ("f", "s")]
        + [f"r_{t}_b" for t in duts]
        + ["short_a", "short_b"]
    )


def build_rf_r_cell(
    layout: db.Layout, duts: dict | None = None
) -> tuple[db.Cell, dict, list[str], list[str]]:
    """RF-R: the unsalicided resistors of `duts` (all five for `rf_r`). Terminal a of
    resistor k is the drain of CBCM branch k; terminal b is its own pin (shorted to a
    by the bus select switch during CBCM, routed apart for the 4-terminal Kelvin read).
    The last branch is the matched no-DUT reference; `short_a`/`short_b` is the Kelvin
    bus short reference.

    Returns the cell, its info, the subckt-call netlist and the flat M/R netlist."""
    duts = RF_R_DUTS if duts is None else duts
    name = "rf_r" if duts is RF_R_DUTS else "rf_r_lvs"
    pins_list = rf_r_pins(duts)
    row = CbcmRow(layout, name, len(duts) + 1)
    p = row.p
    pins: dict[str, tuple[int, int]] = {}
    dut_pins: dict[str, dict[str, tuple[int, int]]] = {}
    # resistors hang below the row, the top of each strip 6 um under the one above
    y_top = -4_000
    for k, (tag, (model, w, l, body, rail)) in enumerate(duts.items()):
        x0 = 60_000 if rail == "vdd" else 12_000
        y0 = y_top - w
        draw = draw_poly_resistor if body.startswith("poly") else draw_diff_resistor
        r = draw(p, x0, y0, w, l, body)
        bx0, by0, bx1, by1 = r["bbox"]
        dx = row.branches[k]["drain"][0]
        y_run = y_top + 600
        # drain -> terminal a: down on Metal2 at the branch, sideways above the strip, down to the pad
        p.route(L_M2, [(dx, 5_100), (dx, y_run), (r["a"][0], y_run), r["a"]], 440)
        p.via_stack(*r["a"], 34, 36, pad=600)
        # terminal b pin below the strip
        pb = (r["b"][0], by0 - 2_000)
        p.via_stack(*r["b"], 34, 36, pad=600)
        p.route(L_M2, [r["b"], pb], 440)
        p.via_stack(*pb, 36, 42, pad=640)
        pins[f"r_{tag}_b"] = row.pin(f"r_{tag}_b", pb)
        dut_pins[tag] = {
            n: (xy[0] + 8_000, xy[1] + 8_000)
            for n, xy in (("a", r["a"]), ("b", r["b"]))
        }
        third = "vdd" if rail == "vdd" else "vss"
        row.branch(
            k,
            (
                f"r_{tag}",
                model,
                (f"dut_{k}", f"r_{tag}_b", third),
                {"r_length": u(l), "r_width": u(w)},
            ),
        )
        if body == "diff_n":
            # p+ substrate tap strip under the resistor, tied to VSS on Metal3 up the left side
            ty = by0 - 3_000
            p.box(L_COMP, x0, ty, x0 + 38_000, ty + 1_000)
            p.box(L_PPLUS, x0 - 160, ty - 160, x0 + 38_160, ty + 1_160)
            contact_grid(p, x0, x0 + 38_000, ty, ty + 1_000)
            p.box(L_M1, x0 + 150, ty + 150, x0 + 37_850, ty + 850)
            sub = (x0 + 500, ty + 500)
            p.via_stack(*sub, 34, 42, pad=600)
            p.route(L_M3, [sub, (6_000, sub[1]), (6_000, 0)], 500)
            p.via_stack(6_000, 0, 34, 42, pad=700)
        if body == "diff_p":
            wp = (r["well"][0], r["well"][1])
            p.via_stack(*wp, 34, 42, pad=600)
            p.route(L_M3, [wp, (wp[0], 12_400), row.vdd], 500)
        y_top = by0 - 6_000
    # matched no-DUT reference branch
    row.branch(len(duts), None)
    for k, tap in enumerate(row.taps):
        p.via_stack(*tap["f"], 36, 42, pad=640)
        p.via_stack(*tap["s"], 36, 42, pad=640)
        pins[f"f_{k}"] = row.pin(f"f_{k}", tap["f"])
        pins[f"s_{k}"] = row.pin(f"s_{k}", tap["s"])
    p.via_stack(*row.vss, 34, 42, pad=700)
    p.via_stack(*row.vdd, 34, 42, pad=700)
    pins["vss"] = row.pin("vss", row.vss)
    pins["vdd"] = row.pin("vdd", row.vdd)
    pins["phi1"] = row.pin("phi1", row.phi1)
    pins["phi2"] = row.pin("phi2", row.phi2)
    # Kelvin bus short reference: a 2 um x 0.4 um rm2 bar between two pins
    sx, sy = -2_000, y_top - 4_000
    p.box(L_M2, sx - 200, sy, sx + 200, sy + 2_000)
    p.box(L_M2, sx - 500, sy - 1_500, sx + 500, sy)
    p.box(L_M2, sx - 500, sy + 2_000, sx + 500, sy + 3_500)
    p.box(L_RM2, sx - 200, sy, sx + 200, sy + 2_000)
    p.via_stack(sx, sy - 1_000, 36, 42, pad=640)
    p.via_stack(sx, sy + 3_000, 36, 42, pad=640)
    pins["short_a"] = row.pin("short_a", (sx, sy - 1_000))
    pins["short_b"] = row.pin("short_b", (sx, sy + 3_000))
    row.elements.append(
        ("rshort", "rm2", ("short_a", "short_b"), {"r_length": "2u", "r_width": "0.4u"})
    )
    assert sorted(pins) == sorted(pins_list), (sorted(pins), sorted(pins_list))
    notes = [
        f"* {name}: VDD-powered phase conditioner (pmos_gate = ~phi1, nmos_gate = phi2)",
        f"* branch {len(duts)} is the matched no-DUT reference; short_a/short_b is the Kelvin bus short",
    ]
    info = {
        "cell": name,
        "duts": {
            t: {"model": m, "w_nm": w, "l_nm": l, "pins_nm": dut_pins[t]}
            for t, (m, w, l, _b, _r) in duts.items()
        },
        "reference": f"branch {len(duts)} (no DUT), short_a/short_b",
        "pins_nm": {k: (v[0] + 8_000, v[1] + 8_000) for k, v in pins.items()},
        "elements": len(row.elements),
    }
    return (
        row.cell,
        info,
        subckt_netlist(name, pins_list, row.elements, notes),
        flat_lvs_netlist(name, pins_list, row.elements),
    )


# ---------------------------------------------------------------------------
# 6. Standalone export
# ---------------------------------------------------------------------------
BUILDERS = {
    "rf_r": build_rf_r_cell,
    "rf_r_lvs": lambda layout: build_rf_r_cell(layout, RF_R_KLT_DUTS),
}


def export_standalone_cells(out_dir: Path) -> list[str]:
    """One standalone, bordered, density-filled GDS per cell (`CLAUDE.md` rule)."""
    cells_dir = out_dir / "cells"
    cells_dir.mkdir(parents=True, exist_ok=True)
    names = []
    infos = {}
    for name, builder in BUILDERS.items():
        ly = db.Layout()
        ly.dbu = 0.001
        cell, info, netlist, flat = builder(ly)
        infos[name] = info
        (out_dir / f"{name}.spice").write_text("\n".join(netlist) + "\n")
        (out_dir / f"{name}.lvs.spice").write_text("\n".join(flat) + "\n")
        bb = cell.bbox()
        margin = 24_000
        ext = db.Box(
            bb.left - margin, bb.bottom - margin, bb.right + margin, bb.top + margin
        )
        Pen(ly, cell).box(L_BORDER, ext.left, ext.bottom, ext.right, ext.top)
        pin_boxes = [
            db.Box(px - 600, py - 600, px + 600, py + 600)
            for px, py in info["pins_nm"].values()
        ]
        info["density"] = add_density_fill(ly, cell, ext, pin_boxes)
        info["gds_sha256"] = write_deterministic_gds(ly, cells_dir / f"{name}.gds")
        info["outline_nm"] = [ext.left, ext.bottom, ext.right, ext.top]
        names.append(name)
    return names, infos


def build(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    names, cells = export_standalone_cells(out_dir)
    manifest = {"generator": "layout/rf_passives", "cells": cells, "standalone": names}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    manifest = build(args.out)
    for name, info in manifest["cells"].items():
        print(f"{name}: {info['gds_sha256'][:16]}... ({len(info['pins_nm'])} pins)")


if __name__ == "__main__":
    main()
