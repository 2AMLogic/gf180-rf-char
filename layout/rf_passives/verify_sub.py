# SPDX-License-Identifier: Apache-2.0
"""Read back RF-SUB contacts, isolation geometry and metal connectivity.

Device LVS sees one substrate net. Check the two metal returns separately
and expose the contact plates for a second, pin-anchored comparison.
"""

from __future__ import annotations

from pathlib import Path

from klayout import db

from layout.rf_char_mvp.primitives import (
    L_FUSETOP,
    L_M1,
    L_M3,
    L_M4,
    L_M5,
    L_VIA1,
    L_VIA4,
)
from layout.rf_passives.generate import ISO_REACH

SPACINGS_UM = (50, 100, 200, 500)
CONTACT_HALF_NM = 5_000  # 10 × 10 µm in the RF-SUB row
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


def _require(ok: bool, what: object) -> None:
    """Unlike `assert`, survives `python -O`."""
    if not ok:
        raise AssertionError(str(what))


def _region(layout: db.Layout, cell: db.Cell, layer: tuple[int, int]) -> db.Region:
    return db.Region(cell.begin_shapes_rec(layout.layer(*layer))).merged()


def label_contacts(
    layout: db.Layout, positions: dict, path: Path, *, cut: str | None = None
) -> None:
    """Write a comparison copy with Metal1 labels, optionally opening one pad."""
    copy = layout.dup()
    top = copy.top_cell()
    labels = top.shapes(copy.layer(L_M1[0], 10))
    for net, (x, y) in positions.items():
        labels.insert(db.Text(net, x, y))
    if cut is not None:
        # Remove Via1 over the pad, leaving its label, contact array
        # and readout circuitry intact.
        x, y = positions[cut]
        vias = top.shapes(copy.layer(*L_VIA1))
        before = db.Region(vias)
        after = before - db.Region(db.Box(x - 500, y - 500, x + 500, y + 500))
        _require(after.area() < before.area(), f"{cut}: no Via1 to cut")
        vias.clear()
        vias.insert(after)
    copy.write(str(path))


def metal_nets(layout: db.Layout, cell: db.Cell):
    """Metal1..Metal5 connectivity only (no diffusion, so no substrate)."""
    l2n = db.LayoutToNetlist(db.RecursiveShapeIterator(layout, cell, []))
    layers = {
        n: l2n.make_layer(layout.layer(n, 0), f"l{n}") for n in (34, 35, 36, 38, 42, 40, 46, 41, 81)
    }
    # In the 5LM stack Via4 inside FUSETOP lands on the MIM top
    # electrode. Only the other Via4 cuts connect Metal5 to Metal4.
    layers[41] = layers[41] - l2n.make_layer(layout.layer(*L_FUSETOP), "fusetop")
    l2n.register(layers[41], "via4_n_cap")
    for region in layers.values():
        l2n.connect(region)
    for low, via, high in ((34, 35, 36), (36, 38, 42), (42, 40, 46), (46, 41, 81)):
        l2n.connect(layers[low], layers[via])
        l2n.connect(layers[via], layers[high])
    l2n.extract_netlist()

    def net_of(xy, layer=L_M3) -> int:
        net = l2n.probe_net(layers[layer[0]], db.Point(*xy))
        _require(net is not None, f"no metal on {layer} at {tuple(xy)}")
        return net.cluster_id

    # the probe holds references into l2n
    net_of.l2n = l2n
    return net_of


def check_decouplers(layout, cell, net_of, pin_net, supply) -> int:
    """Probe both plates of each 15 µm square victim decoupler."""
    plates = _region(layout, cell, L_FUSETOP)
    vias = _region(layout, cell, L_VIA4)
    count = 0
    for plate in plates.each():
        box = plate.bbox()
        if (box.width(), box.height()) != (15_000, 15_000):
            continue
        _require(plate.is_box(), f"damaged decoupler at {box}")
        cuts = vias.inside(db.Region(plate))
        _require(not cuts.is_empty(), f"decoupler missing Via4 at {box}")
        point = next(cuts.each()).bbox().center()
        for layer, pin in ((L_M4, "vss_q"), (L_M5, supply)):
            _require(
                net_of((point.x, point.y), layer) == pin_net[pin],
                f"decoupler disconnected from {pin} at {box}",
            )
        count += 1
    _require(count == len(SPACINGS_UM), f"found {count} victim decouplers")
    return count


def check_contacts(layout: db.Layout, cell: db.Cell, pairs: list[dict], net_of, pin_net) -> dict:
    """Check diffusion through Metal1, including the ties omitted by device LVS."""
    layers = {name: _region(layout, cell, layer) for name, layer in SUBSTRATE_LAYERS.items()}
    comp = layers["comp"]
    wells = layers["dnwell"] + layers["lvpwell"] + layers["nwell"]
    guards = comp.with_holes(1, False)
    pplus = _region(layout, cell, (31, 0))
    nplus = _region(layout, cell, (32, 0))
    cuts = _region(layout, cell, (33, 0))
    metal = _region(layout, cell, L_M1)
    taps = dict.fromkeys(pin_net, 0)
    # In the quiet bank the two implants land on the same conductor.
    # Check their polarities independently of the pin name.
    pocket_pin, deep_pin = ("vdd_q", "vdd_q") if "vdd_q" in pin_net else ("v_pw_iso", "vdd")

    def contacted(tag, island, implant):
        _require(island.count() == 1, f"{tag}: expected one {implant} diffusion")
        doping, opposite = (pplus, nplus) if implant == "p+" else (nplus, pplus)
        _require(
            (island - doping).is_empty() and (island & opposite).is_empty(),
            f"{tag}: {implant} implant",
        )
        _require((island & layers["poly2"]).is_empty(), f"{tag}: gate over contact")
        # Each island has a continuous Metal1 plate. A label on the plate
        # alone would still match even if every contact cut were missing.
        _require((island - metal).is_empty(), f"{tag}: incomplete Metal1 plate")
        contacts = cuts.inside(island)
        _require(not contacts.is_empty(), f"{tag}: missing contact cuts")
        return next(contacts.each()).bbox().center()

    def check_tap(tag, island, pin, implant="p+"):
        point = contacted(tag, island, implant)
        _require(
            net_of((point.x, point.y), L_M1) == pin_net[pin], f"{tag}: tap disconnected from {pin}"
        )
        taps[pin] += 1

    h = CONTACT_HALF_NM
    for pair in pairs:
        tag, y = pair["tag"], pair["y_nm"]
        xa, xv = pair["xa_nm"], pair["xv_nm"]
        corridor = db.Region(db.Box(xa + h, y - h, xv - h, y + h))
        for x in (xa, xv):
            pad = db.Region(db.Box(x - h, y - h, x + h, y + h))
            _require((comp.interacting(pad) ^ pad).is_empty(), f"{tag}: contact at x={x}")
            contacted(tag, pad, "n+")
            if x == xa or not pair["isolated"]:
                # The local substrate tap lies 9.5 µm north of the pad.
                ty = y + 9_500
                tap = comp.interacting(db.Region(db.Box(x - 1, ty - 1, x + 1, ty + 1)))
                _require(((pad + tap) & wells).is_empty(), f"{tag}: unexpected well at x={x}")
                check_tap(tag, tap, "vss" if x == xa else "vss_q")
                continue

            pocket = layers["lvpwell"].interacting(pad)
            deep = layers["dnwell"].interacting(pad)
            ring = layers["nwell"].interacting(deep)
            guard = guards.inside(guards.hulls().interacting(deep))
            _require(pocket.count() == 1 and (pad - pocket).is_empty(), f"{tag}: LVPWELL")
            _require(deep.count() == 1 and (pocket - deep).is_empty(), f"{tag}: DNWELL")
            _require(
                ring.count() == 1
                and (ring - deep).is_empty()
                and (pocket - ring.holes()).is_empty(),
                f"{tag}: n-well ring",
            )
            _require(
                guard.count() == 1
                and (deep - guard.holes()).is_empty()
                and (guard & wells).is_empty(),
                f"{tag}: p+ guard ring",
            )
            check_tap(tag, comp.inside(pocket) - pad, pocket_pin)
            check_tap(tag, comp.inside(ring), deep_pin, "n+")
            check_tap(tag, guard, "vss_q")
            _require(guard.bbox().left >= xv - ISO_REACH, f"{tag}: guard extends into corridor")
            corridor -= guard.hulls()

        # Check up to the drawn guard, including the margin inside the
        # generator's conservative fill keepout. Edge contact has zero area.
        for name, region in layers.items():
            hit = region & corridor
            _require(hit.is_empty(), f"{tag}: {name} between the contacts at {hit.bbox()}")
    return taps


def check_sub(build_dir: Path, manifest: dict, name: str = "rf_sub") -> dict:
    info = manifest["cells"][name]
    layout = db.Layout()
    layout.read(str(build_dir / "cells" / f"{name}.gds"))
    _require(layout.dbu == 0.001, "rf_sub checks require a 1 nm database unit")
    cell = layout.cell(name)
    pairs = info["pairs"]

    # The index in this list is the address on s2:s0 in the bank benches.
    spacings = {f"{kind}{um}": um for kind in "bi" for um in SPACINGS_UM}
    _require([p["tag"] for p in pairs] == list(spacings), "rf_sub pair order")
    for p in pairs:
        tag = p["tag"]
        _require(p["isolated"] is tag.startswith("i"), f"{tag}: isolation variant")
        _require(p["xv_nm"] - p["xa_nm"] == 1000 * spacings[tag], f"{tag}: spacing")

    net_of = metal_nets(layout, cell)
    quiet = name == "rf_sub_quiet"
    supply = "vdd_q" if quiet else "vdd"
    pins = ("vss", "vss_q", "vdd", "vdd_q" if quiet else "v_pw_iso")
    pin_net = {pin: net_of(info["pins_nm"][pin]) for pin in pins}
    _require(
        len(set(pin_net.values())) == len(pins),
        f"pins share a conductor: {pin_net}",
    )
    taps = check_contacts(layout, cell, pairs, net_of, pin_net)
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
        "contacted_taps": taps,
        f"victim_decouplers_on_{supply}_and_vss_q": check_decouplers(
            layout, cell, net_of, pin_net, supply
        ),
        "return_terminals_on_own_metal": checked,
        "separate_pin_conductors": list(pins),
        "core_um": [size[0] / 1000, size[1] / 1000],
        "outline_mm2": round((outline[2] - outline[0]) * (outline[3] - outline[1]) / 1e12, 4),
    }
