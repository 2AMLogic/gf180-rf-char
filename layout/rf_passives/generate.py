# SPDX-License-Identifier: Apache-2.0
"""Deterministic KLayout generator for the gf180-rf-char passive families (`GF180MCU-D`).

Builds the RF-R resistor, RF-M/RF-S capacitor and RF-TL transmission-line
families of the ratified `spec/structure-map.md`, with their on-die references.
Drawing helpers are the `layout/rf_char_mvp` ones (Pen, CBCM branch, phase
conditioner, density fill, MOSCAP array, option-B MIM and segmented MIM bank);
this module adds the poly-resistor and diffusion-resistor primitives and
assembles the cells.

    python3 layout/rf_passives/generate.py [--out layout/rf_passives/build]

Writes one standalone, density-filled GDS per cell under `build/cells/`, the
cell netlists under `build/`, and `build/manifest.json`. `verify.py` runs
`klt drc` and `klt lvs` on them.

Geometry (nm): a MOSCAP of gate area `n x n um` is n fingers of width n um and
length 1.0 um (`DF.1c`). A resistor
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
from layout.rf_char_mvp.primitives import (  # noqa: E402
    build_mim_decap_bank_cell,
    draw_cmos_rails_and_taps,
    draw_moscap_array,
    draw_option_b_mim,
    moscap_spice_cards,
)
from layout.rf_char_mvp.rf_tl_sub import build_rf_sub_bay  # noqa: E402
from layout.netlist import simulation_form  # noqa: E402
from layout.rf_passives.rf_tl import build_rf_tl_cell  # noqa: E402

DEFAULT_OUT = HERE / "build"

L_COMP = (22, 0)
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
# 1. Resistor primitives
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
# 2. CBCM row: phase conditioner + N pseudo-inverter branches with Kelvin taps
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
# 3. Netlists: the same elements as subckt calls (klt) and as M/R cards (foundry deck)
# ---------------------------------------------------------------------------
MOS_MODELS = ("nfet_03v3", "pfet_03v3")
MOSCAP_MODELS = ("cap_nmos_03v3", "cap_nmos_06v0")
MIM_MODEL = "cap_mim_2f0_m4m5_noshield"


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
    """Reference for the foundry `gf180mcu.lvs` runset: a flat circuit of `M`, `R` and
    `C` cards (its reader takes passives as `R`/`C` elements carrying the PDK model name)."""
    lines = [
        f"* {top}: flat LVS reference, same elements as {top}.spice",
        f".subckt {top} {' '.join(pins)}",
    ]
    for name, model, nets, params in elements:
        if model in MOS_MODELS:
            card, params = "M", params
        elif model in MOSCAP_MODELS:
            card, params = "C", {"W": params["c_width"], "L": params["c_length"]}
        elif model == MIM_MODEL:
            # the runset's name for the model, plates listed bottom then top
            card, model, nets = "C", "cap_mim_2f0fF", nets[::-1]
            params = {"W": params["c_width"], "L": params["c_length"]}
        else:  # every resistor model takes l/w here (rm2 included)
            card, params = "R", {"l": params["r_length"], "w": params["r_width"]}
        lines.append(
            f"{card}{name} {' '.join(nets)} {model} {' '.join(f'{k}={v}' for k, v in params.items())}"
        )
    return [*lines, ".ends"]


# ---------------------------------------------------------------------------
# 4. RF-R cell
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
    first = info["duts"][next(iter(info["duts"]))]["pins_nm"]
    (ax, ay), (bx, _by) = first["a"], first["b"]
    info["fault_controls"] = {
        "dut_terminal_short": ("add", 34, min(ax, bx), ay - 300, max(ax, bx), ay + 300),
        "dut_lead_open": ("cut", 36, ax - 800, ay + 1_500, ax + 800, ay + 2_100),
    }
    return (
        row.cell,
        info,
        subckt_netlist(name, pins_list, row.elements, notes),
        flat_lvs_netlist(name, pins_list, row.elements),
    )


# ---------------------------------------------------------------------------
# 5. RF-CAP cell (RF-M + RF-S + the V_b MIM bank)
# ---------------------------------------------------------------------------
#: CBCM branches in order: tag -> (family, model, side um or None for a no-DUT
#: reference). One reference for the MIM pair and one per MOSCAP oxide.
RF_CAP_BRANCHES = {
    "mim10": ("mim", MIM_MODEL, 10),
    "mim25": ("mim", MIM_MODEL, 25),
    "ref_mim": ("mim", MIM_MODEL, None),
    "mos03_10": ("mos", "cap_nmos_03v3", 10),
    "mos03_25": ("mos", "cap_nmos_03v3", 25),
    "ref_mos03": ("mos", "cap_nmos_03v3", None),
    "mos06_10": ("mos", "cap_nmos_06v0", 10),
    "mos06_25": ("mos", "cap_nmos_06v0", 25),
    "ref_mos06": ("mos", "cap_nmos_06v0", None),
}

#: x origin of each DUT (MIM: FuseTop left edge; MOSCAP: active left edge) or, for a
#: reference, x of its open landing. Every landing x clears every branch drain x.
RF_CAP_X = {
    "mim10": 18_000,
    "mim25": 38_000,
    "ref_mim": 72_000,
    "mos03_10": 84_000,
    "mos03_25": 112_000,
    "ref_mos03": 162_000,
    "mos06_10": 172_000,
    "mos06_25": 200_000,
    "ref_mos06": 250_000,
}

LEAD_W = 400
LEAD_Y_TOP = 1_000  # first lead channel (Metal3), below the CBCM row
LEAD_Y_PITCH = 2_500
LAND_Y = -26_000  # every DUT terminal and reference landing sits on this line
SPUR_MIN = 500
VB_Y = -62_000
VSS_Y = -66_000
MIM_DECAP_COLS, MIM_DECAP_ROWS, MIM_DECAP_UNIT = 20, 10, 25_000


def build_rf_cap_cell(layout: db.Layout) -> tuple[db.Cell, dict, list[str], list[str]]:
    """RF-M + RF-S: two option-B MIM and four inversion-mode MOSCAP DUTs, each from
    the drain node of its CBCM branch; MIM to VSS, MOSCAP to the swept-bias node `vb`,
    which carries the 20 x 10 (250 pF) segmented MIM bank to VSS. Three no-DUT
    reference branches (MIM, 3.3 V, 6.0 V).

    Branch-to-DUT leads are length-matched: all nine land on one y, so the Metal2 run
    is the same for each, and every Metal3 channel carries a dead-end spur that brings
    it to the same length. A reference draws the DUT's landing with the DUT omitted.

    Returns the cell, its info, the subckt-call netlist and the flat M/R/C netlist."""
    name = "rf_cap"
    n = len(RF_CAP_BRANCHES)
    pins_list = ["phi1", "phi2", "vdd", "vss", "vb"] + [
        f"{t}_{k}" for k in range(n) for t in ("f", "s")
    ]
    row = CbcmRow(layout, name, n)
    cell = row.cell
    q = Pen(layout, cell)  # cell coordinates; the row's own pen is offset
    ox, oy = row.p.offset
    drains = [(br["drain"][0] + ox, br["drain"][1] + oy) for br in row.branches]

    # 1. DUTs (and the reference landings), all terminals on LAND_Y
    lands: list[int] = []
    vss_taps: list[tuple[int, int]] = []
    vb_taps: list[tuple[int, int]] = []
    dut_cards: dict[str, list[tuple]] = {}
    duts: dict[str, dict] = {}
    for k, (tag, (family, model, side)) in enumerate(RF_CAP_BRANCHES.items()):
        x = RF_CAP_X[tag]
        node = f"dut_{k}"
        dut_cards[tag] = []
        if family == "mim":
            w = None if side is None else side * 1_000
            if w is None:
                lx = x
                # the DUT's top-plate tab and via stack, with the plate omitted
                q.box((81, 0), lx - 600, LAND_Y - 3_600, lx + 600, LAND_Y + 600)
                q.via_stack(lx, LAND_Y, 42, 81, pad=900)
            else:
                m = draw_option_b_mim(q, x, LAND_Y - 3_200 - w, w, w)
                lx = m["top_m3"][0]
                assert m["top_m3"][1] == LAND_Y
                vss_taps.append(m["bot_m3"])
                dut_cards[tag].append(
                    (
                        f"c_{tag}",
                        model,
                        (node, "vss"),
                        {"c_width": u(w), "c_length": u(w)},
                    )
                )
        else:
            if side is None:
                lx = x
                q.via_stack(lx, LAND_Y, 34, 42)  # the DUT's gate landing
            else:
                w = side * 1_000
                # gate contact bar centre sits 0.8 um above the active
                m = draw_moscap_array(
                    layout, cell, x, LAND_Y - 800 - w, model, w, 1_000, side
                )
                lx = m["A"][0]
                assert m["A"][1] == LAND_Y, m["A"]
                vb_taps.append(m["B"])
                vss_taps.append(m["VSS"])
                for card in moscap_spice_cards(tag, node, "vb", model, w, 1_000, side):
                    f = card.split()
                    dut_cards[tag].append(
                        (
                            f[0][1:],
                            model,
                            (f[1], f[2]),
                            dict(p.split("=") for p in f[4:]),
                        )
                    )
        lands.append(lx)

    # 2. matched leads: drain -> Metal2 down -> Metal3 channel -> Metal2 down -> landing
    span = max(abs(lx - d[0]) for lx, d in zip(lands, drains)) + SPUR_MIN
    lead_nm = []
    channels = []
    for k, ((dx, dy), lx) in enumerate(zip(drains, lands)):
        yc = LEAD_Y_TOP - k * LEAD_Y_PITCH
        spur = span - abs(lx - dx)
        east = max(dx, lx)  # the spur runs on east of the lead, under the DUTs
        q.route(L_M2, [(dx, dy), (dx, yc)], LEAD_W)
        q.via_stack(dx, yc, 36, 42, pad=600)
        q.route(L_M3, [(min(dx, lx), yc), (east, yc), (east + spur, yc)], LEAD_W)
        q.via_stack(lx, yc, 36, 42, pad=600)
        q.route(L_M2, [(lx, yc), (lx, LAND_Y)], LEAD_W)
        # 620 nm: covers the MOSCAP primitive's own gate pad, so all nine are equal
        q.via_stack(lx, LAND_Y, 36, 42, pad=620)
        channels.append(yc)
        lead_nm.append({"m2": dy - LAND_Y, "m3": abs(lx - dx) + spur})

    for k, tag in enumerate(RF_CAP_BRANCHES):
        row.branch(k, None)
        row.elements.extend(dut_cards[tag])
        family, model, side = RF_CAP_BRANCHES[tag]
        duts[tag] = {
            "branch": k,
            "model": model,
            "side_um": side,
            "reference": next(
                t
                for t, (_f, m, s) in RF_CAP_BRANCHES.items()
                if m == model and s is None
            ),
            "drain_nm": drains[k],
            "channel_y_nm": channels[k],
            "landing_nm": (lands[k], LAND_Y),
            "lead_nm": lead_nm[k],
        }

    def drop(pt: tuple[int, int], y: int) -> None:
        q.via_stack(*pt, 36, 42, pad=600)
        q.route(L_M2, [pt, (pt[0], y)], LEAD_W)
        q.via_stack(pt[0], y, 36, 42, pad=600)

    # 3. the V_b decoupling bank
    bank, bank_pins, _sp = build_mim_decap_bank_cell(
        layout, "rf_cap_decap_250pf", MIM_DECAP_COLS, MIM_DECAP_ROWS, MIM_DECAP_UNIT
    )
    bank_x = 10_000
    bank_y = VSS_Y - 10_000 - bank.bbox().top
    cell.insert(db.CellInstArray(bank.cell_index(), db.Trans(bank_x, bank_y)))
    bias = (bank_x + bank_pins["bias_node"][0], bank_y + bank_pins["bias_node"][1])
    spine_x = bank_x + bank_pins["vss"][0]
    spine_top = (
        bank_y + bank_pins["vss"][1] + (MIM_DECAP_ROWS - 1) * (MIM_DECAP_UNIT + 5_000)
    )

    # 4. V_b and VSS trunks (Metal3, between the DUTs and the bank), reached on Metal2
    for pt in vb_taps:
        drop(pt, VB_Y)
    for pt in vss_taps:
        drop(pt, VSS_Y)
    vb_pin = (bias[0] - 3_000, VB_Y)
    q.route(L_M3, [vb_pin, (max(p[0] for p in vb_taps), VB_Y)], 800)
    drop((bias[0], VB_Y), bias[1])
    row_vss = (row.vss[0] + ox, row.vss[1] + oy)
    vss_x = min(row_vss[0], *lands) - 4_000
    q.route(L_M3, [(vss_x, VSS_Y), (spine_x, VSS_Y), (spine_x, spine_top)], 800)
    # row VSS to the trunk on Metal4, west of every lead
    q.route(L_M3, [row_vss, (vss_x, row_vss[1])], 800)
    q.via_stack(vss_x, row_vss[1], 42, 46, pad=700)
    q.route((46, 0), [(vss_x, row_vss[1]), (vss_x, VSS_Y)], 600)
    q.via_stack(vss_x, VSS_Y, 42, 46, pad=700)

    # 5. pins
    pins: dict[str, tuple[int, int]] = {}
    for k, tap in enumerate(row.taps):
        for t in ("f", "s"):
            row.p.via_stack(*tap[t], 36, 42, pad=640)
            pins[f"{t}_{k}"] = row.pin(f"{t}_{k}", tap[t])
    row.p.via_stack(*row.vss, 34, 42, pad=700)
    row.p.via_stack(*row.vdd, 34, 42, pad=700)
    for pname, xy in (
        ("vss", row.vss),
        ("vdd", row.vdd),
        ("phi1", row.phi1),
        ("phi2", row.phi2),
        ("vb", (vb_pin[0] - ox, vb_pin[1] - oy)),
    ):
        pins[pname] = row.pin(pname, xy)
    row.elements.extend(
        (
            f"c_dec{i}",
            MIM_MODEL,
            ("vb", "vss"),
            {"c_width": u(MIM_DECAP_UNIT), "c_length": u(MIM_DECAP_UNIT)},
        )
        for i in range(MIM_DECAP_COLS * MIM_DECAP_ROWS)
    )
    assert sorted(pins) == sorted(pins_list), (sorted(pins), sorted(pins_list))

    notes = [
        f"* {name}: VDD-powered phase conditioner (pmos_gate = ~phi1, nmos_gate = phi2)",
        "* branches 2, 5, 8 are the no-DUT references (MIM, 3.3 V MOSCAP, 6.0 V MOSCAP)",
        "* c_dec*: the 250 pF V_b decoupling bank",
    ]
    mid = (channels[0] + channels[1]) // 2
    info = {
        "cell": name,
        "duts": duts,
        "decap": {
            "units": MIM_DECAP_COLS * MIM_DECAP_ROWS,
            "unit_um": MIM_DECAP_UNIT // 1_000,
            "footprint_um": [bank.bbox().width() / 1000, bank.bbox().height() / 1000],
        },
        "pins_nm": {k: (v[0] + ox, v[1] + oy) for k, v in pins.items()},
        "elements": len(row.elements),
        # fault controls for the foundry LVS run: (add|cut, layer, x0, y0, x1, y1)
        "fault_controls": {
            "dut_lead_short": (
                "add",
                42,
                drains[1][0] - 200,  # both channels run under this x
                channels[1],
                drains[1][0] + 200,
                channels[0],
            ),
            "dut_lead_open": (
                "cut",
                36,
                drains[0][0] - 500,
                mid + 3_500,
                drains[0][0] + 500,
                mid + 4_100,
            ),
            "vb_to_vss_short": (
                "add",
                42,
                vb_pin[0],
                VSS_Y,
                vb_pin[0] + 600,
                VB_Y,
            ),
        },
    }
    return (
        cell,
        info,
        subckt_netlist(name, pins_list, row.elements, notes),
        flat_lvs_netlist(name, pins_list, row.elements),
    )


# ---------------------------------------------------------------------------
# `rf_sub`: the eight RF-SUB aggressor-victim pairs
# ---------------------------------------------------------------------------
#: Edge-to-contact-centre reach of the isolated victim's own guard structure.
ISO_REACH = 14_000
CONTACT_HALF = 5_000


def sight_corridor(pair: dict) -> db.Box:
    """The strip between a pair's two contacts, contact-wide, ending at the victim's
    own isolation structure when it has one."""
    reach = ISO_REACH if pair["isolated"] else CONTACT_HALF
    return db.Box(
        pair["xa_nm"] + CONTACT_HALF + 1,
        pair["y_nm"] - CONTACT_HALF,
        pair["xv_nm"] - reach - 1,
        pair["y_nm"] + CONTACT_HALF,
    )


def foundry_form(lines: list[str]) -> list[str]:
    """The PDK primitive call syntax the foundry `gf180mcu.lvs` reader takes: `M`
    for transistors, `C` (bottom plate first) for MIM capacitors. Marked resistors
    are already `R` cards and the hierarchy is unchanged.

    The runset has one substrate, which the taps of both returns reach, and takes
    no tie hint, so this reference states the tie: `vss_q` is written as `vss`,
    and the `v_pw_iso` port, which has no device, is left out. The quiet
    bank's `vdd_q` powers devices and stays in the reference. `verify_sub.py`
    checks the separate conductors in metal."""
    out = []
    top = False
    for line in lines:
        f = line.split()
        if f[:1] == [".subckt"]:
            top = f[1] in SUB_BUILDERS
            if top:
                line = " ".join(p for p in f if p not in ("vss_q", "v_pw_iso"))
        elif top:
            f = ["vss" if p == "vss_q" else p for p in f]
            line = " ".join(f)
        if f and f[0].startswith("X") and MIM_MODEL in f:
            plate, bottom, _model, w, length = f[1:]
            out.append(
                f"C{f[0][1:]} {bottom} {plate} cap_mim_2f0fF "
                f"W={w.removeprefix('c_width=')} L={length.removeprefix('c_length=')}"
            )
        elif f and f[0].startswith("X") and " w=" in line:
            out.append("M" + line[1:])
        else:
            out.append(line)
    return out


def build_rf_sub_cell(
    layout: db.Layout, *, ac_victims: bool = False, quiet_vdd: bool = False
) -> tuple[db.Cell, dict, list[str], list[str]]:
    cell, pins, netlist = build_rf_sub_bay(
        layout, standalone=True, ac_victims=ac_victims, quiet_vdd=quiet_vdd
    )
    qualification = pins.pop("qualification")
    size = pins.pop("size_nm")
    pen = Pen(layout, cell)
    for name, (x, y) in pins.items():
        pen.label(name, x, y, LABEL_LAYER)
    info = {
        "cell": cell.name,
        "size_nm": size,
        "pins_nm": pins,
        **qualification,
        # foundry LVS controls: (add|cut, layer, x0, y0, x1, y1)
        "fault_controls": {
            # joins the detector-bus and supply rails; cuts the aggressor-gate track
            "det_to_vdd_short": ("add", 42, 1_270_000, 7_500, 1_270_600, 18_000),
            "vbias_rail_open": ("cut", 42, 39_000, 13_900, 40_000, 15_100),
            "divider_clock_open": ("cut", 42, 65_000, 111_000, 66_000, 112_000),
        },
        # no dummy diffusion or poly between a pair's contacts
        "feol_fill_keepouts_nm": [
            [b.left, b.bottom, b.right, b.top]
            for b in map(sight_corridor, qualification["pairs"])
        ],
    }
    if ac_victims:
        # Bridge the I50 MIM's two Metal4 drops, restoring a DC path
        # between the isolated victim diffusion and the detector gate.
        info["fault_controls"]["input_cap_short"] = (
            "add", 46, 494_500, 119_000, 502_500, 119_600
        )
    if quiet_vdd:
        # Cut the only connection from the baseline pad feeds to vdd_q.
        info["fault_controls"]["quiet_spine_open"] = (
            "cut", 46, 384_500, 70_000, 385_500, 71_000
        )
    return cell, info, simulation_form(netlist), foundry_form(netlist)


# ---------------------------------------------------------------------------
# 6. Standalone export
# ---------------------------------------------------------------------------
SUB_BUILDERS = {
    "rf_sub": build_rf_sub_cell,
    "rf_sub_ac": lambda layout: build_rf_sub_cell(layout, ac_victims=True),
    "rf_sub_quiet": lambda layout: build_rf_sub_cell(layout, ac_victims=True, quiet_vdd=True),
}
BUILDERS = {
    "rf_cap": build_rf_cap_cell,
    "rf_r": build_rf_r_cell,
    "rf_r_lvs": lambda layout: build_rf_r_cell(layout, RF_R_KLT_DUTS),
    "rf_tl": build_rf_tl_cell,
    **SUB_BUILDERS,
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
        fill_keepouts = [
            db.Box(px - 600, py - 600, px + 600, py + 600)
            for px, py in info["pins_nm"].values()
        ]
        fill_keepouts.extend(db.Box(*box) for box in info.get("metal_fill_keepouts_nm", []))
        info["density"] = add_density_fill(
            ly,
            cell,
            ext,
            fill_keepouts,
            feol_extra_keepouts=[
                db.Box(*box) for box in info.get("feol_fill_keepouts_nm", [])
            ],
        )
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
