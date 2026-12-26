#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic KLayout generator for the `RF-INFRA` analog cells (`GF180MCU-D`).

The `RF-INFRA` row of `spec/structure-map.md` is mostly digital (SPI slave,
select decoder, CBCM clock generator, gated counter) and is synthesized; what
is drawn here is its custom analog content, each cell with the on-die
reference its readout needs:

  cbcm_blank_pair      two identical no-DUT CBCM branches on the same phases,
                       each on its own Kelvin force/sense tap. The pair *is*
                       the on-die reference: the mismatch between the two
                       branches is the CBCM offset floor every CBCM reading on
                       the die is qualified against. Reused unchanged from
                       `layout/rf_char_mvp/` (reuse before drawing).
  bus_isolate          one complementary transmission gate between a shared
                       guarded-bus line and the local bus, the `gf180-cryo-char`
                       switch geometry (`w = 1 um, l = 1 um`, its
                       `spec/switch-reference.spice`). Its on-die reference is
                       the open-bus code: every switch off is the leakage
                       floor an array reading must exceed.
  bus_isolate_bank     the eight force/sense switches (`F1..F4`, `S1..S4`)
                       behind one break-before-make enable, framed and
                       interleaved by the driven `GUARD` shield: off and
                       guarded when this block is not selected.

Simulation checks measurability only; nothing here claims silicon or
PDK-model accuracy.
"""

from __future__ import annotations

import argparse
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

DEFAULT_OUT = HERE / "build"
TOP = "rf_infra"

L_COMP = mvp.L_COMP
L_POLY2 = mvp.L_POLY2
L_NPLUS = mvp.L_NPLUS
L_PPLUS = mvp.L_PPLUS
L_CONTACT = mvp.L_CONTACT
L_M1 = mvp.L_M1
L_VIA1 = mvp.L_VIA1
L_M2 = mvp.L_M2
L_M3 = mvp.L_M3
L_M3_LBL = mvp.L_M3_LBL
L_BORDER = mvp.L_BORDER

#: Transmission-gate leaf, in nm. Device rows sit inside the MVP's CMOS rails
#: helper (VSS rail at y = 0, N-well / VDD rail at y = 12400).
LEAF = {
    "pitch": 4_800,
    "s_dx": 1_000,  # pad-side source/drain column
    "g_dx": 2_150,  # gate (poly width 1000: l = 1.0 um)
    "d_dx": 3_300,  # bus-side source/drain column
    "w_nmos": (1_600, 2_600),  # W = 1.0 um
    "w_pmos": (6_800, 7_800),  # W = 1.0 um
    "l_nm": 1_000,
}
PIN_SQ = 1_000
#: Bank frame: `pad_*` straps leave north, `int_*` straps south; the enable
#: buses are Metal3 rows across the leaves; the GUARD shield is a closed
#: Metal2 frame with a trace in every corridor between signal straps.
BANK = {
    "lines": ("f1", "s1", "f2", "s2", "f3", "s3", "f4", "s4"),
    "x_first": 2_000,
    "y_north": 24_000,
    "y_south": -12_000,
    "guard_w": 600,
    "guard_bus_w": 800,
    "guard_north": 26_000,
    "guard_south": -14_000,
    "guard_left": -4_500,
    "guard_right_gap": 4_500,
    "en_left": -2_500,
    "rail_left": -2_200,
}
STRAP_W = 500


def _draw_tgate(p: mvp.Pen, x0: int) -> dict[str, tuple[int, int]]:
    """One complementary transmission gate at `x0`; returns its landing points.

    NMOS (`W = 1 um`) and PMOS (`W = 1 um`) share both source/drain columns
    (`pad` left, `dut` right); the gates are separate poly stripes -- `en_n`
    over the NMOS, `en_p` over the PMOS -- so the decoder drives them
    break-before-make.
    """
    s_x, g_x, d_x = x0 + LEAF["s_dx"], x0 + LEAF["g_dx"], x0 + LEAF["d_dx"]
    n_lo, n_hi = LEAF["w_nmos"]
    p_lo, p_hi = LEAF["w_pmos"]
    half_l = LEAF["l_nm"] // 2

    p.box(L_COMP, x0 + 600, n_lo, x0 + 3_700, n_hi)
    p.box(L_NPLUS, x0 + 300, n_lo - 300, x0 + 4_000, n_hi + 300)
    p.box(L_COMP, x0 + 600, p_lo, x0 + 3_700, p_hi)
    p.box(L_PPLUS, x0 + 300, p_lo - 300, x0 + 4_000, p_hi + 300)

    p.box(L_POLY2, g_x - half_l, 1_200, g_x + half_l, 4_450)  # en_n
    p.box(L_POLY2, g_x - half_l, 5_650, g_x + half_l, 11_200)  # en_p
    for gy in (4_000, 6_000):
        p.square(L_CONTACT, g_x, gy, 220)
        p.square(L_M1, g_x, gy, 540)
        p.square(L_VIA1, g_x, gy, 260)
        p.square(L_M2, g_x, gy, 600)

    for x in (s_x, d_x):
        prim.draw_sd_contact_col(p, x, n_lo, n_hi)
        prim.draw_sd_contact_col(p, x, p_lo, p_hi)
        p.box(L_M1, x - 250, n_lo, x + 250, p_hi)
        p.square(L_VIA1, x, 5_100, 260)
        p.square(L_M2, x, 5_100, 600)

    return {
        "pad": (s_x, 5_100),
        "dut": (d_x, 5_100),
        "en_n": (g_x, 4_000),
        "en_p": (g_x, 6_000),
    }


def _pin(
    p: mvp.Pen, name: str, x: int, y: int, pins: dict, offset: tuple[int, int]
) -> None:
    p.square(L_M3, x, y, PIN_SQ)
    p.label(name, x, y, L_M3_LBL)
    pins[name] = (x + offset[0], y + offset[1])


def build_bus_isolate_cell(layout: db.Layout) -> tuple[db.Cell, dict, list[str]]:
    """`bus_isolate`: one guarded-bus transmission gate with its rails."""
    name = "bus_isolate"
    cell = layout.create_cell(name)
    ox, oy = 6_000, 6_000
    p = mvp.Pen(layout, cell, (ox, oy))
    x0 = 2_000
    pts = _draw_tgate(p, x0)
    prim.draw_cmos_rails_and_taps(p, -800, x0 + 4_800, dualgate=False)

    # Pad side leaves north, bus side south; enables leave west.
    p.route(L_M2, [pts["pad"], (pts["pad"][0], 16_000)], STRAP_W)
    p.via_stack(pts["pad"][0], 16_000, 36, 42, pad=640)
    p.route(L_M2, [pts["dut"], (pts["dut"][0], -6_000)], STRAP_W)
    p.via_stack(pts["dut"][0], -6_000, 36, 42, pad=640)
    en_x = x0 + 4_500
    for key in ("en_n", "en_p"):
        p.via_stack(pts[key][0], pts[key][1], 36, 42, pad=600)
        p.route(L_M3, [pts[key], (en_x, pts[key][1])], 600)

    vss_pin = (-2_200, 0)
    p.box(L_M1, -2_500, -450, 0, 450)
    p.via_stack(vss_pin[0], vss_pin[1], 34, 42, pad=700)
    vdd_pin = (-2_200, 12_400)
    p.box(L_M1, -2_500, 11_950, 0, 12_850)
    p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42, pad=700)

    pins: dict[str, tuple[int, int]] = {}
    _pin(p, "pad", pts["pad"][0], 16_000, pins, (ox, oy))
    _pin(p, "dut", pts["dut"][0], -6_000, pins, (ox, oy))
    _pin(p, "en_n", en_x, pts["en_n"][1], pins, (ox, oy))
    _pin(p, "en_p", en_x, pts["en_p"][1], pins, (ox, oy))
    _pin(p, "vss", vss_pin[0], vss_pin[1], pins, (ox, oy))
    _pin(p, "vdd", vdd_pin[0], vdd_pin[1], pins, (ox, oy))

    spice = [
        f".subckt {name} pad dut en_n en_p vdd vss",
        f"Xmn pad en_n dut vss nfet_03v3 w=1u l={mvp.spice_u(LEAF['l_nm'])}",
        f"Xmp pad en_p dut vdd pfet_03v3 w=1u l={mvp.spice_u(LEAF['l_nm'])}",
        ".ends",
    ]
    info = {"cell": name, "pins_nm": pins, "switch_w_um": 1.0, "switch_l_um": 1.0}
    return cell, info, spice


def build_bus_isolate_bank_cell(layout: db.Layout) -> tuple[db.Cell, dict, list[str]]:
    """`bus_isolate_bank`: the eight F/S switches, one enable, the GUARD shield."""
    name = "bus_isolate_bank"
    cell = layout.create_cell(name)
    ox, oy = 6_000, 6_000
    p = mvp.Pen(layout, cell, (ox, oy))
    lines = BANK["lines"]
    xs = [BANK["x_first"] + i * LEAF["pitch"] for i in range(len(lines))]
    prim.draw_cmos_rails_and_taps(p, -800, xs[-1] + 4_800, dualgate=False)

    pads, duts, en_n, en_p = [], [], [], []
    for x0 in xs:
        pts = _draw_tgate(p, x0)
        pads.append(pts["pad"])
        duts.append(pts["dut"])
        en_n.append(pts["en_n"])
        en_p.append(pts["en_p"])

    # Signal straps: pad side north, local-bus side south.
    for pad in pads:
        p.route(L_M2, [pad, (pad[0], BANK["y_north"])], STRAP_W)
        p.via_stack(pad[0], BANK["y_north"], 36, 42, pad=640)
    for dut in duts:
        p.route(L_M2, [dut, (dut[0], BANK["y_south"])], STRAP_W)
        p.via_stack(dut[0], BANK["y_south"], 36, 42, pad=640)

    # Enable buses on Metal3 across the leaves (over the Metal2 straps: no via).
    for pts, y in ((en_n, en_n[0][1]), (en_p, en_p[0][1])):
        for pt in pts:
            p.via_stack(pt[0], pt[1], 36, 42, pad=600)
        p.route(L_M3, [(BANK["en_left"], y), (pts[-1][0], y)], 600)

    # GUARD shield: a trace in every corridor between signal straps, closed
    # into a frame around the bank.
    right = xs[-1] + BANK["guard_right_gap"]
    corridors = [BANK["guard_left"]]
    corridors += [
        x0 + (LEAF["d_dx"] + LEAF["pitch"] + LEAF["s_dx"]) // 2 for x0 in xs[:-1]
    ]
    corridors.append(right)
    gw = BANK["guard_w"]
    for gx in corridors:
        p.box(
            L_M2, gx - gw // 2, BANK["guard_south"], gx + gw // 2, BANK["guard_north"]
        )
    for y in (BANK["guard_south"], BANK["guard_north"]):
        bw = BANK["guard_bus_w"]
        p.box(
            L_M2,
            corridors[0] - bw // 2,
            y - bw // 2,
            corridors[-1] + bw // 2,
            y + bw // 2,
        )
    guard_pin = (corridors[0], BANK["guard_north"])
    p.via_stack(guard_pin[0], guard_pin[1], 36, 42, pad=700)

    rail_x = BANK["rail_left"]
    vss_pin = (rail_x, 0)
    p.box(L_M1, rail_x - 300, -450, 0, 450)
    p.via_stack(vss_pin[0], vss_pin[1], 34, 42, pad=700)
    vdd_pin = (rail_x, 12_400)
    p.box(L_M1, rail_x - 300, 11_950, 0, 12_850)
    p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42, pad=700)

    pins: dict[str, tuple[int, int]] = {}
    order = ["en_n", "en_p", "guard", "vdd", "vss"]
    _pin(p, "en_n", BANK["en_left"], en_n[0][1], pins, (ox, oy))
    _pin(p, "en_p", BANK["en_left"], en_p[0][1], pins, (ox, oy))
    _pin(p, "guard", guard_pin[0], guard_pin[1], pins, (ox, oy))
    _pin(p, "vdd", vdd_pin[0], vdd_pin[1], pins, (ox, oy))
    _pin(p, "vss", vss_pin[0], vss_pin[1], pins, (ox, oy))
    for line, pad in zip(lines, pads, strict=True):
        _pin(p, f"pad_{line}", pad[0], BANK["y_north"], pins, (ox, oy))
        order.append(f"pad_{line}")
    for line, dut in zip(lines, duts, strict=True):
        _pin(p, f"int_{line}", dut[0], BANK["y_south"], pins, (ox, oy))
        order.append(f"int_{line}")

    spice = [
        f".subckt {name} {' '.join(order)}",
        *(
            f"Xsw_{line} pad_{line} int_{line} en_n en_p vdd vss bus_isolate"
            for line in lines
        ),
        ".ends",
    ]
    info = {"cell": name, "pins_nm": pins, "pin_order": order, "lines": list(lines)}
    return cell, info, spice


# The reused `rf_char_mvp` cell builder no longer emits its three section
# comments. `sim/benches/rf_infra/render.py` copies this netlist verbatim into
# the committed `cbcm_floor` bench fragment, which a recorded campaign pins by
# hash, so the comments are restored here (comments only; devices unchanged).
_CBCM_PAIR_COMMENTS = {
    "Xmp_p1 ": "* Local VDD-powered phase conditioner for active-high cbcm_drive phi1/phi2",
    "Rkelvin_a ": "* Branch A (DUT or REF1) with Kelvin force/sense supply tap",
    "Rkelvin_b ": "* Branch B (matched no-DUT reference) with Kelvin force/sense supply tap",
}


def build_cbcm_blank_pair_cell(layout: db.Layout) -> tuple[db.Cell, dict, list[str]]:
    cell, info, spice = mvp.build_cbcm_pair_cell(layout, False)
    out: list[str] = []
    for line in spice:
        for prefix, comment in _CBCM_PAIR_COMMENTS.items():
            if line.startswith(prefix):
                out.append(comment)
        out.append(line)
    return cell, info, out


BUILDERS = (
    build_cbcm_blank_pair_cell,
    build_bus_isolate_cell,
    build_bus_isolate_bank_cell,
)


def build(out_dir: Path) -> dict:
    """Write `build/rf_infra.gds` (top `rf_infra`: the three cells in a row),
    the standalone filled cells under `build/cells/`, `build/rf_infra.spice`
    and `build/manifest.json`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cells_dir = out_dir / "cells"
    cells_dir.mkdir(parents=True, exist_ok=True)

    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell(TOP)
    spice: list[str] = [
        "* gf180-rf-char RF-INFRA analog cells -- GENERATED by layout/rf_infra/generate.py",
        "* Schematic reference netlists of the cells in rf_infra.gds (klt lvs reference).",
    ]
    cells: dict[str, dict] = {}
    x = 0
    for fn in BUILDERS:
        cell, info, sp = fn(ly)
        bb = cell.bbox()
        top.insert(db.CellInstArray(cell.cell_index(), db.Trans(x - bb.left, 0)))
        x += bb.width() + 12_000
        cells[cell.name] = {**info, "bbox_nm": [bb.left, bb.bottom, bb.right, bb.top]}
        spice += ["", *sp]
    spice_path = out_dir / "rf_infra.spice"
    spice_text = "\n".join(spice) + "\n"
    spice_path.write_text(spice_text)
    gds_sha = mvp.write_deterministic_gds(ly, out_dir / f"{TOP}.gds")

    for fn in BUILDERS:
        sly = db.Layout()
        sly.dbu = 0.001
        cell, info, _ = fn(sly)
        bb = cell.bbox()
        margin = 24_000
        ext = db.Box(
            bb.left - margin, bb.bottom - margin, bb.right + margin, bb.top + margin
        )
        mvp.Pen(sly, cell).box(L_BORDER, ext.left, ext.bottom, ext.right, ext.top)
        pin_boxes = [
            db.Box(px - 600, py - 600, px + 600, py + 600)
            for px, py in info["pins_nm"].values()
        ]
        mvp.add_density_fill(sly, cell, ext, pin_boxes)
        sha = mvp.write_deterministic_gds(sly, cells_dir / f"{cell.name}.gds")
        cells[cell.name]["standalone_gds_sha256"] = sha
        cells[cell.name]["standalone_bbox_nm"] = [
            ext.left,
            ext.bottom,
            ext.right,
            ext.top,
        ]

    manifest = {
        "top": TOP,
        "family": "rf-infra",
        "structure_id": "RF-INFRA",
        "pdk": "gf180mcuD (5LM)",
        "gds_sha256": gds_sha,
        "spice_sha256": __import__("hashlib").sha256(spice_text.encode()).hexdigest(),
        "cells": cells,
        "reused_from": ["layout/rf_char_mvp/generate.py:build_cbcm_pair_cell"],
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    manifest = build(args.out)
    print(
        f"Generated {manifest['top']}: {', '.join(manifest['cells'])} "
        f"(sha256={manifest['gds_sha256'][:16]}...)"
    )


if __name__ == "__main__":
    main()
