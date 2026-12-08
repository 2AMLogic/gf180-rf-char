#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic pure-KLayout generators for the `RF-L` / `RF-V` structure cells.

Targets `GF180MCU-D` (5LM, 1.1 um `Metal5` `tm11k`). Builds, under
`layout/rf_lc/build/cells/`, one standalone GDS per cell plus a schematic-
equivalent SPICE reference and a manifest:

  - `spiral_l1` .. `spiral_l6`: `Metal5` octagonal spirals (geometry table in
    `spirals.py`) with a multi-via `Via4` inner-end landing, a `Metal4`
    underpass out under every turn, and `Metal3` pins `inn` / `out`. No
    devices, so `klt drc` only; connectivity is asserted from the merged
    `Metal5`/`Via4`/`Metal4` regions.
  - `varcap_nmos033_10f`, `varcap_nmos033_40f`, `varcap_pmos033_40f`,
    `varcap_nmos060_40f`: multi-finger accumulation-mode varactors
    (`cap_nmos_03v3_b` n+ in n-well, `cap_pmos_03v3_b` p+ in p-substrate,
    `cap_nmos_06v0_b` with `Dualgate`), `1 um x 5 um` fingers under the
    `MOS_CAP_MK` marker, with the substrate tap that ties the back gate.
    `klt drc` + `klt lvs` against the emitted SPICE.
  Not yet in this generator (tracked on issue #10): the `rf_l_core`
  transistor/MIM core (cross-coupled pair, bias, feed, switched `delta-C_ref`,
  `gm` replica) and the `rf_l_base` / `rf_v` top-level assemblies; their
  topology and sizing are exercised at schematic level in `sim/benches/rf_lc/`.

Every number the manifest carries for a spiral is a drawn-geometry estimate
(`spirals.py`); none is a measured or field-solved value.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import sys
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def _load_sibling():
    """The MVP generator as `mvp`: its `Pen` and layer map are reused (not
    redrawn). Loaded by path because both modules are called `generate.py`."""
    spec = importlib.util.spec_from_file_location("rf_char_mvp_generate", ROOT / "layout" / "rf_char_mvp" / "generate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mvp = _load_sibling()
sys.path.insert(0, str(HERE))
import spirals as S  # noqa: E402

DEFAULT_OUT = HERE / "build"
GRID = 5  # nm manufacturing grid (Metal5 / Via4 on-grid rules)

L_NWELL, L_COMP, L_POLY2, L_PPLUS, L_NPLUS = mvp.L_NWELL, mvp.L_COMP, mvp.L_POLY2, mvp.L_PPLUS, mvp.L_NPLUS
L_CONTACT, L_M1, L_VIA1, L_M2, L_VIA2, L_M3 = mvp.L_CONTACT, mvp.L_M1, mvp.L_VIA1, mvp.L_M2, mvp.L_VIA2, mvp.L_M3
L_VIA3, L_M4, L_VIA4, L_M5, L_DUALGATE = mvp.L_VIA3, mvp.L_M4, mvp.L_VIA4, mvp.L_M5, mvp.L_DUALGATE
L_M2_LBL, L_M3_LBL, L_M4_LBL = mvp.L_M2_LBL, mvp.L_M3_LBL, mvp.L_M4_LBL
L_MOS_CAP_MK = (166, 5)

UM = S.UM
VIA4_PITCH_NM = 800  # the MVP MIM unit's proven Via4 pitch (0.54 um gap)


def g(n: float) -> int:
    """Snap a length in nm to the manufacturing grid."""
    return int(round(n / GRID)) * GRID


def snap_pt(p: tuple[float, float]) -> db.DPoint:
    return db.DPoint(g(p[0]), g(p[1]))


def path_region(a: db.DPoint, b: db.DPoint, width: int) -> db.Region:
    """A rectangle along `a -> b` whose ends are cut at the points themselves
    (KLayout's default path extends each end by width/2, which leaves acute
    slivers where two sides meet)."""
    return db.Region(db.DPath([a, b], width, 0, 0).polygon())


def chamfered_rect(a: db.DPoint, b: db.DPoint, width: int, c: int) -> db.Region:
    """Rectangle along `a -> b` whose four corners carry a 45-degree chamfer of
    size `c`, so every corner is a 135-degree one. KLayout's width check is
    exact only on manhattan/45-degree edges; a plain 90-degree corner on the
    22.5-degree-turning spiral otherwise reports a spurious corner marker."""
    d = b - a
    d = d / d.length()
    n = db.DVector(-d.y, d.x)
    h = width // 2
    hull = [
        a + n * h + d * c,
        b + n * h - d * c,
        b + n * (h - c),
        b - n * (h - c),
        b - n * h - d * c,
        a - n * h + d * c,
        a - n * (h - c),
        a + n * (h - c),
    ]
    return db.Region(db.DPolygon([db.DPoint(g(q.x), g(q.y)) for q in hull]))


def snap_region(region: db.Region, dx: int = 0, dy: int = 0) -> db.Region:
    """Merge, put every hull vertex on the manufacturing grid and move by the pen offset.

    """
    out = db.Region()
    for poly in region.merged().each():
        hull = [db.Point(g(pt.x) + dx, g(pt.y) + dy) for pt in poly.each_point_hull()]
        holes = [[db.Point(g(pt.x) + dx, g(pt.y) + dy) for pt in poly.each_point_hole(i)] for i in range(poly.holes())]
        out.insert(db.Polygon(hull, holes))
    return out.merged()


def insert_snapped(layout: db.Layout, cell: db.Cell, layer, region: db.Region, dx: int = 0, dy: int = 0) -> None:
    for poly in snap_region(region, dx, dy).each():
        cell.shapes(layout.layer(*layer)).insert(poly)


def via(pen: mvp.Pen, layer, cx: float, cy: float, size: int) -> None:
    """A fixed-square via centred on the (snapped) point, in the pen's frame."""
    pen.square(layer, g(cx), g(cy), size)


# ---------------------------------------------------------------------------
# 1. Metal5 octagonal spiral
# ---------------------------------------------------------------------------
def build_spiral_cell(layout: db.Layout, sp: S.Spiral) -> tuple[db.Cell, dict, list[str]]:
    name = f"spiral_{sp.name}"
    cell = layout.create_cell(name)
    p = mvp.Pen(layout, cell, (10_000, 10_000))
    w = g(sp.width * UM)
    w_up = g(S.UNDERPASS_WIDTH_UM * UM)
    pts = [snap_pt((x * UM, y * UM)) for x, y in sp.vertices()]

    # One mitered path over the whole winding (plus the outer lead): KLayout's
    # path outline is the true offset of the centreline, so every 45-degree
    # corner and the lead junction are clean, with no end-cut wedges.
    vm = pts[-1]
    rm = math.hypot(vm.x, vm.y)
    dir_mv = db.DVector(vm.x, vm.y) / rm
    dir_m = dir_mv
    # The lead is longer than the miter its ~66-degree junction with the last
    # side produces ((w/2)/sin(33 deg) <= 14 um), so the miter stays on the
    # junction and the lead ends in a clean flat cut.
    lead_end = dir_m * g((sp.d_out / 2 + 32.0) * UM / math.cos(math.pi / 8))
    lead_end = db.DPoint(g(lead_end.x), g(lead_end.y))
    ox, oy = p.offset
    cap = w // 4
    v0, v1 = pts[0], pts[1]
    d01v = v1 - v0
    d01 = d01v / d01v.length()
    insert_snapped(
        layout, cell, L_M5,
        db.Region(db.DPath([v0 + d01 * cap, *pts[1:], lead_end - dir_m * cap], w, 0, 0).polygon())
        + chamfered_rect(v0, v0 + d01 * 3 * cap, w, cap)
        + chamfered_rect(lead_end - dir_m * 3 * cap, lead_end, w, cap),
        ox, oy,
    )

    # Inner end: a Via4 array under the first side, then the Metal4 underpass
    # (a chord under the first side to the mid-side angle, then radially out
    # under every turn), landing on Via3 -> Metal3 pin `inn`.
    arr_len = min(w, 6_000)
    n_col = int(arr_len // g(VIA4_PITCH_NM))
    perp = db.DVector(-d01.y, d01.x)
    row_off = g(0.9 * UM)
    r0 = math.hypot(v0.x, v0.y)
    ang_mid = math.pi / 4
    p1 = db.DPoint(g(r0 * math.cos(ang_mid)), g(r0 * math.sin(ang_mid)))
    r_out = g((sp.d_out / 2 + 3.0) * UM)
    e = db.DPoint(g(r_out * math.cos(ang_mid)), g(r_out * math.sin(ang_mid)))
    stub = v0 + d01 * (arr_len + 600)
    up_cap = w_up // 4
    d45 = (e - p1) / (e - p1).length()
    insert_snapped(
        layout, cell, L_M4,
        db.Region(db.DPath([stub - d01 * up_cap, v0, p1, e - d45 * up_cap], w_up, 0, 0).polygon())
        + chamfered_rect(stub - d01 * 3 * up_cap, stub, w_up, up_cap)
        + chamfered_rect(e - d45 * 3 * up_cap, e, w_up, up_cap),
        ox, oy,
    )
    via4 = g(S.VIA4_SIZE_UM * UM)
    n_via = 0
    for c in range(n_col):
        base = v0 + d01 * (1_000 + g(VIA4_PITCH_NM) * c)
        for sgn in (-1, 1):
            q = base + perp * (sgn * row_off)
            via(p, L_VIA4, q.x, q.y, via4)
            n_via += 1
    e_in = e - (e - p1) / (e - p1).length() * 1_500
    via(p, L_VIA3, e_in.x, e_in.y, 260)
    p.square(L_M3, g(e_in.x), g(e_in.y), 1000)
    p.label("inn", g(e_in.x), g(e_in.y), L_M3_LBL)

    # Outer end: the lead lands on a Via4 array -> Metal4 pad -> Via3 -> Metal3 `out`.
    pad_c = lead_end - dir_m * 3_000
    pad_c = db.DPoint(g(pad_c.x), g(pad_c.y))
    perp_m = db.DVector(-dir_m.y, dir_m.x)
    insert_snapped(layout, cell, L_M4, chamfered_rect(pad_c - dir_m * 3_000, pad_c + dir_m * 3_000, g(5.0 * UM), g(1.0 * UM)), ox, oy)
    for c in range(6):
        base = pad_c + dir_m * (g(VIA4_PITCH_NM) * (c - 2.5))
        for sgn in (-1, 1):
            q = base + perp_m * (sgn * g(0.9 * UM))
            via(p, L_VIA4, q.x, q.y, via4)
            n_via += 1
    via(p, L_VIA3, pad_c.x, pad_c.y, 260)
    p.square(L_M3, pad_c.x, pad_c.y, 1000)
    p.label("out", pad_c.x, pad_c.y, L_M3_LBL)

    info = {
        "cell": name,
        "spiral": sp.as_dict(),
        "underpass_width_um": S.UNDERPASS_WIDTH_UM,
        "via4_count": n_via,
        "keepout_um": S.KEEPOUT_UM,
        "pins": {"inn": "inner end (Metal4 underpass, Via3 to Metal3)", "out": "outer end (Metal5 lead, Via4 stack to Metal3)"},
        "pins_nm": {"inn": (g(e_in.x) + 10_000, g(e_in.y) + 10_000), "out": (pad_c.x + 10_000, pad_c.y + 10_000)},
        "on_die_reference": "the spiral is the DUT; its references are the switched delta-C_ref step and the DC gm replica of the oscillator core (sim/benches/rf_lc/lc_osc_core.spice)",
    }
    spice = [
        f"* {name}: series R_dc + L (drawn-geometry estimate, layout/rf_lc/spirals.py); not an LVS device",
        f".subckt {name} inn out",
        f"Rsp inn nsp {sp.r_dc():.4f}",
        f"Lsp nsp out {sp.l_wheeler_nh() * 1e-9:.5e}",
        ".ends",
    ]
    return cell, info, spice


# ---------------------------------------------------------------------------
# 2. Accumulation-mode varactor (MOSCAP marker) cells
# ---------------------------------------------------------------------------
def build_varcap_cell(layout: db.Layout, model: str, nf: int) -> tuple[db.Cell, dict, list[str]]:
    kind = {"cap_nmos_03v3_b": "nmos033", "cap_pmos_03v3_b": "pmos033", "cap_nmos_06v0_b": "nmos060"}[model]
    name = f"varcap_{kind}_{nf:02d}f"
    cell = layout.create_cell(name)
    p = mvp.Pen(layout, cell, (10_000, 10_000))
    f_len, f_w = 1_000, 5_000  # gate length (x) x finger width (y)
    sd = 2_000
    pitch = f_len + sd
    x0 = 0
    x_comp = x0 - sd
    x_hi = x0 + nf * pitch
    y0 = 0

    pmos = kind == "pmos033"
    dual = kind == "nmos060"
    imp = L_PPLUS if pmos else L_NPLUS

    # Diffusion stripe with the gate fingers crossing it; implant encloses.
    p.box(L_COMP, x_comp, y0, x_hi, y0 + f_w)
    p.box(imp, x_comp - 300, y0 - 300, x_hi + 300, y0 + f_w + 300)
    if not pmos:
        # n+ in n-well: the well is the varactor's bottom-plate body (tied by the n+ itself).
        p.box(L_NWELL, x_comp - 2_500, y0 - 2_500, x_hi + 2_500, y0 + f_w + 7_000)
    if dual:
        p.box(L_DUALGATE, x_comp - 1_900, y0 - 1_900, x_hi + 1_900, y0 + f_w + 6_400)

    # Gate fingers (vertical poly) and the shared poly rail above.
    rail_y = y0 + f_w + 1_200
    for i in range(nf):
        gx = x0 + i * pitch
        p.box(L_POLY2, gx, y0 - 600, gx + f_len, rail_y + 500)
    rail_x0 = x_comp - 2_000
    p.box(L_POLY2, rail_x0, rail_y - 500, x_hi - sd + f_len, rail_y + 500)
    # Gate contact at the rail's left end -> Metal1 -> Via1 -> Metal2 pin `g`.
    g_cx = rail_x0 + 500
    p.square(L_CONTACT, g_cx, rail_y, 220)
    p.square(L_M1, g_cx, rail_y, 600)
    p.square(L_VIA1, g_cx, rail_y, 260)
    p.square(L_M2, g_cx, rail_y, 600)
    p.route(L_M2, [(g_cx, rail_y), (g_cx, rail_y + 2_000)], 600)
    p.square(L_M2, g_cx, rail_y + 2_000, 1200)
    p.label("g", g_cx, rail_y + 2_000, L_M2_LBL)

    # Source/drain (bottom-plate) contacts in every gap, joined by a Metal1 rail above.
    rail2_y = rail_y + 4_200
    x_last = None
    for k in range(nf + 1):
        cx = x_comp + k * pitch + sd // 2
        x_last = cx
        cy = y0 + 1_250
        while cy + 260 <= y0 + f_w:
            p.square(L_CONTACT, cx, cy, 220)
            cy += 500
        p.box(L_M1, cx - 800, y0 + 1_000, cx + 800, rail2_y + 600)
    p.box(L_M1, x_comp + sd // 2 - 800, rail2_y - 600, x_last + 800, rail2_y + 600)
    p.square(L_VIA1, x_last, rail2_y, 260)
    p.square(L_M2, x_last, rail2_y, 600)
    p.square(L_M2, x_last + 2_500, rail2_y, 1200)
    p.route(L_M2, [(x_last, rail2_y), (x_last + 2_500, rail2_y)], 600)
    p.label("b", x_last + 2_500, rail2_y, L_M2_LBL)

    # Marker gates the device: only the gated Comp area is a MOSCAP.
    p.box(L_MOS_CAP_MK, x0 - 100, y0 + 100, x_hi - sd + f_len + 100, y0 + f_w - 100)

    # Back-gate tap: p+ substrate strip below the device (pin `vss`).
    ty = y0 - 4_500
    p.box(L_COMP, x_comp - 2_000, ty - 300, x_hi + 2_000, ty + 300)
    p.box(L_PPLUS, x_comp - 2_300, ty - 600, x_hi + 2_300, ty + 600)
    cx = x_comp - 1_500
    while cx <= x_hi + 1_500:
        p.square(L_CONTACT, cx, ty, 220)
        cx += 600
    p.box(L_M1, x_comp - 2_000, ty - 600, x_hi + 2_000, ty + 600)
    tx = x_comp - 1_000
    p.square(L_VIA1, tx, ty, 260)
    p.square(L_M2, tx, ty, 600)
    p.square(L_M2, tx - 2_500, ty, 1200)
    p.route(L_M2, [(tx, ty), (tx - 2_500, ty)], 600)
    p.label("vss", tx - 2_500, ty, L_M2_LBL)

    pins = {"g": (g_cx + 10_000, rail_y + 2_000 + 10_000), "b": (x_last + 2_500 + 10_000, rail2_y + 10_000), "vss": (tx - 2_500 + 10_000, ty + 10_000)}
    info = {
        "cell": name,
        "model": model,
        "fingers": nf,
        "finger_um": [1.0, 5.0],
        "area_um2": nf * 5.0,
        "pins_nm": pins,
        "on_die_reference": "CBCM: matched no-DUT branch (sim/benches/rf_lc/rfv_cbcm.spice); LC: fixed-MIM rf-l-base tank",
    }
    spice = [f".subckt {name} g b vss", f"Xc g b {model} c_length=1u c_width=5u m={nf}", ".ends"]
    return cell, info, spice


def write_cells(out_dir: Path, cells: list[tuple[db.Cell, dict, list[str]]]) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"cells": {}, "spice": {}}
    for cell, info, spice in cells:
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell(cell.name)
        # Copy shapes (flat) into a fresh single-cell layout for the standalone check.
        src_layers = {}
        for li in cell.layout().layer_indexes():
            src_layers[li] = cell.layout().get_info(li)
        for li, info_l in src_layers.items():
            dst = ly.layer(info_l)
            for sh in cell.shapes(li).each():
                top.shapes(dst).insert(sh)
        path = out_dir / f"{cell.name}.gds"
        opts = db.SaveLayoutOptions()
        opts.gds2_write_timestamps = False
        ly.write(str(path), opts)
        manifest["cells"][cell.name] = {**info, "gds": path.name, "gds_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        manifest["spice"][cell.name] = spice
    (out_dir / "reference.spice").write_text("\n".join("\n".join(v) for v in manifest["spice"].values()) + "\n")
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1, default=str) + "\n")
    return manifest


def build_all(out_dir: Path = DEFAULT_OUT) -> dict:
    layout = db.Layout()
    layout.dbu = 0.001
    cells = [build_spiral_cell(layout, sp) for sp in S.SPIRALS]
    cells.append(build_varcap_cell(layout, "cap_nmos_03v3_b", 10))
    cells.append(build_varcap_cell(layout, "cap_nmos_03v3_b", 40))
    cells.append(build_varcap_cell(layout, "cap_pmos_03v3_b", 40))
    cells.append(build_varcap_cell(layout, "cap_nmos_06v0_b", 40))
    return write_cells(out_dir / "cells", cells)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args()
    S.validate()
    m = build_all(a.out)
    for k, v in m["cells"].items():
        print(f"{k}: {v['gds']} {v['gds_sha256'][:12]}")


if __name__ == "__main__":
    main()
