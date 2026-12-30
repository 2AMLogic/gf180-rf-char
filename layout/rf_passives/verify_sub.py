# SPDX-License-Identifier: Apache-2.0
"""Geometry and metal-connectivity checks on the drawn `rf_sub` cell, read back
from its GDS. They cover what `klt drc` and `klt lvs` cannot: pair spacing, the
contact geometry, an unobstructed strip between each pair's contacts, and which
of the two returns each terminal is wired to (LVS sees one substrate net).
"""

from __future__ import annotations

from pathlib import Path

from klayout import db

from layout.rf_passives.generate import CONTACT_HALF, sight_corridor

SPACINGS_UM = (50, 100, 200, 500)
#: Layers that open or dope the substrate, drawn or dummy.
SUBSTRATE_LAYERS = {
    "comp": (22, 0),
    "comp_dummy": (22, 4),
    "poly2": (30, 0),
    "poly2_dummy": (30, 4),
    "nwell": (21, 0),
    "dnwell": (12, 0),
    "lvpwell": (204, 0),
}
M3 = (42, 0)
#: Pins that must be distinct conductors in metal.
SEPARATE_PINS = ("vss", "vss_q", "vdd", "v_pw_iso")


def _require(ok: bool, what: object) -> None:
    """Unlike `assert`, survives `python -O`."""
    if not ok:
        raise AssertionError(str(what))


def _region(layout: db.Layout, cell: db.Cell, layer: tuple[int, int]) -> db.Region:
    return db.Region(cell.begin_shapes_rec(layout.layer(*layer))).merged()


def metal_nets(layout: db.Layout, cell: db.Cell):
    """Metal1..Metal4 connectivity only (no diffusion, so no substrate)."""
    l2n = db.LayoutToNetlist(db.RecursiveShapeIterator(layout, cell, []))
    layers = {
        n: l2n.make_layer(layout.layer(n, 0), f"l{n}")
        for n in (34, 35, 36, 38, 42, 40, 46)
    }
    for region in layers.values():
        l2n.connect(region)
    for low, via, high in ((34, 35, 36), (36, 38, 42), (42, 40, 46)):
        l2n.connect(layers[low], layers[via])
        l2n.connect(layers[via], layers[high])
    l2n.extract_netlist()

    def net_of(xy) -> int:
        net = l2n.probe_net(layers[M3[0]], db.Point(*xy))
        _require(net is not None, f"no Metal3 at {tuple(xy)}")
        return net.cluster_id

    # the probe holds references into l2n
    net_of.l2n = l2n
    return net_of


def check_sight(layout: db.Layout, cell: db.Cell, pairs: list[dict]) -> None:
    for pair in pairs:
        corridor = db.Region(sight_corridor(pair))
        for name, layer in SUBSTRATE_LAYERS.items():
            hit = _region(layout, cell, layer) & corridor
            _require(
                hit.is_empty(),
                f"{pair['tag']}: {name} between the contacts at {hit.bbox()}",
            )


def check_contacts(layout: db.Layout, cell: db.Cell, pairs: list[dict]) -> None:
    comp = _region(layout, cell, SUBSTRATE_LAYERS["comp"])
    nplus = _region(layout, cell, (32, 0))
    dnwell = _region(layout, cell, SUBSTRATE_LAYERS["dnwell"])
    lvpwell = _region(layout, cell, SUBSTRATE_LAYERS["lvpwell"])
    h = CONTACT_HALF
    for pair in pairs:
        for x in (pair["xa_nm"], pair["xv_nm"]):
            y = pair["y_nm"]
            want = db.Region(db.Box(x - h, y - h, x + h, y + h))
            found = comp.interacting(want)
            _require((found ^ want).is_empty(), f"{pair['tag']}: contact at x={x}")
            _require((want - nplus).is_empty(), f"{pair['tag']}: contact not n+ at x={x}")
            isolated = pair["isolated"] and x == pair["xv_nm"]
            for name, well in (("dnwell", dnwell), ("lvpwell", lvpwell)):
                inside = (want - well).is_empty()
                _require(inside == isolated, f"{pair['tag']}: {name} at x={x}")


def check_sub(build_dir: Path, manifest: dict) -> dict:
    info = manifest["cells"]["rf_sub"]
    layout = db.Layout()
    layout.read(str(build_dir / "cells" / "rf_sub.gds"))
    cell = layout.cell("rf_sub")
    pairs = info["pairs"]

    spacings = {}
    for isolated in (False, True):
        got = sorted(
            (p["xv_nm"] - p["xa_nm"]) // 1000
            for p in pairs
            if p["isolated"] is isolated
        )
        _require(got == list(SPACINGS_UM), ("spacings", isolated, got))
    for p in pairs:
        spacings[p["tag"]] = (p["xv_nm"] - p["xa_nm"]) // 1000
    check_contacts(layout, cell, pairs)
    check_sight(layout, cell, pairs)

    net_of = metal_nets(layout, cell)
    pin_net = {name: net_of(info["pins_nm"][name]) for name in SEPARATE_PINS}
    _require(
        len(set(pin_net.values())) == len(SEPARATE_PINS),
        f"pins share a conductor: {pin_net}",
    )
    checked = {}
    for name, points in info["returns_nm"].items():
        for point in points:
            _require(net_of(point) == pin_net[name], f"{point} is not on {name}")
        checked[name] = len(points)

    size = info["size_nm"]
    outline = info["outline_nm"]
    return {
        "spacing_um": spacings,
        "unobstructed_pairs": len(pairs),
        "return_terminals_on_own_metal": checked,
        "separate_pin_conductors": list(SEPARATE_PINS),
        "core_um": [size[0] / 1000, size[1] / 1000],
        "outline_mm2": round(
            (outline[2] - outline[0]) * (outline[3] - outline[1]) / 1e12, 4
        ),
    }
