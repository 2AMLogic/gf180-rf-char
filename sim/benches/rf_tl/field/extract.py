#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Solve the 3D capacitance of the marked RF-TL conductors and straight controls."""

import argparse
import hashlib
import json
import math
import re
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

from klayout import db

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "sim"))
from benches.rf_tl.field import electrostatics
from harness.pdk import find_pdk

BUILD = ROOT / "layout/rf_passives/build"
EPS_R = 3.9  # Homogeneous oxide approximation.


def metal_stack(tech):
    """Metal bottom and thickness in µm from the pinned Magic stack."""
    rows = re.findall(r"^\s*height allm([245])\s+([.\d]+)\s+([.\d]+)", tech, re.M)
    stack = {f"Metal{i}": (float(z), float(t)) for i, z, t in rows}
    if len(stack) != 3:
        raise ValueError("missing Metal2/4/5 height or thickness")
    return stack


def line_geometry(layout, line):
    """Read the marked line, same-layer flanks and slotted Metal2 plane from the GDS."""

    def layer_region(layer, datatype=0):
        return db.Region(layout.top_cell().begin_shapes_rec(layout.layer(layer, datatype))).merged()

    x, y = line["first_leg_nm"]
    layer, marker = (46, 14) if line["metal"] == "Metal4" else (81, 15)
    metal = layer_region(layer)
    marked = metal & layer_region(110, marker)
    signal = marked.interacting(db.Region(db.Box(x, y + 100, x + 1, y + 101)))
    if signal.count() != 1 or signal.area() != line["width_nm"] * line["length_nm"]:
        raise ValueError("incomplete marked RF-TL conductor")
    flanks = db.Region()
    plane = db.Region()
    if line["shielded"]:
        # Exclude supply and stitch landings beyond the 4 µm-wide flanks.
        mid = signal.bbox().center().y
        plane = layer_region(36).interacting(db.Region(db.Box(x, mid, x + 1, mid + 1)))
        plane -= layer_region(36, 3)  # Treat the slot markers as cuts in M2.
        if plane.count() != 1 or not (signal - plane).is_empty():
            raise ValueError("incomplete Metal2 plane under the marked line")
        pitch = line["pitch_nm"]
        for i in range(line["legs"] + 1):
            cx = x + i * pitch - pitch // 2
            window = db.Box(cx - 2000, y - 5000, cx + 2000, signal.bbox().top + 5000)
            flank = metal.interacting(db.Region(db.Box(cx, mid, cx + 1, mid + 1))) & db.Region(window)
            if flank.count() != 1 or flank.bbox().width() != 4000:
                raise ValueError("missing or disconnected RF-TL flank")
            flanks += flank
    return [r.moved(-x, -y) for r in (signal, flanks, plane)]


def straight_geometry(line):
    """Isolated unfolded wire of equal width and marked length, with the same shield."""
    hw = line["width_nm"] // 2
    length = line["length_nm"]
    signal = db.Region(db.Box(-hw, 0, hw, length))
    flanks = db.Region()
    plane = db.Region()
    if line["shielded"]:
        extent = line["pitch_nm"] // 2 + 4000
        plane.insert(db.Box(-extent, -8000, extent, length + 8000))
        for x in (-line["pitch_nm"] // 2, line["pitch_nm"] // 2):
            flanks.insert(db.Box(x - 2000, -5000, x + 2000, length + 5000))
    return signal, flanks, plane


def solids(geometry, metal, stack):
    """Freeze the GDS regions as a union of conductive prisms in µm."""
    bodies = {"line": [], "shield": []}
    for name, region, layer in zip(("line", "shield", "shield"), geometry, (metal, metal, "Metal2")):
        height, thickness = stack[layer]
        for shape in region.decompose_trapezoids().each():
            if not shape.is_box() and not shape.polygon.is_box():
                raise ValueError("RF-TL solids must be rectilinear")
            b = shape.bbox()
            bodies[name].append(
                [b.left / 1000, b.bottom / 1000, height, b.right / 1000, b.top / 1000, height + thickness]
            )
    return {name: sorted(boxes) for name, boxes in bodies.items()}


def geometry_inputs(layout, cell, stack):
    return {
        tag: {
            "reference": line["reference"],
            "folded": solids(line_geometry(layout, line), line["metal"], stack),
            "isolated": solids(straight_geometry(line), line["metal"], stack),
        }
        for tag, line in cell["lines"].items()
    }


def extract(destination, spacing, growth, padding, boundary):
    if not (
        all(math.isfinite(v) for v in (spacing, growth, padding))
        and spacing > 0
        and growth > 1
        and padding > 0
    ):
        raise ValueError("expected positive lengths and mesh growth greater than one")
    layout = db.Layout()
    gds = BUILD / "cells/rf_tl.gds"
    cell = json.loads((BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    digest = hashlib.sha256(gds.read_bytes()).hexdigest()
    if digest != cell["gds_sha256"]:
        raise ValueError("rf_tl.gds differs from the layout manifest")
    layout.read(str(gds))
    if layout.dbu != 0.001:
        raise ValueError("expected nanometer database units")
    pdk = find_pdk()
    if pdk.version != json.loads((ROOT / "sim/toolchain.json").read_text())["pdk_version"]:
        raise ValueError("RF-TL field extraction requires the pinned PDK")
    stack = metal_stack((pdk.path / "libs.tech/magic/gf180mcuD.tech").read_text())
    inputs = geometry_inputs(layout, cell, stack)
    frozen = json.dumps(inputs, indent=2) + "\n"
    results = {
        "gds_sha256": digest,
        "inputs_sha256": hashlib.sha256(frozen.encode()).hexdigest(),
        "pdk": pdk.version,
        "metal_bottom_thickness_um": stack,
        "relative_permittivity": EPS_R,
        "mesh": {"face_spacing_um": spacing, "growth": growth, "padding_um": padding},
        "outer_boundary": boundary,
        "relative_residual_limit": electrostatics.RESIDUAL_LIMIT,
        "packages": {pkg: version(pkg) for pkg in ("klayout", "numpy", "scipy", "pyamg")},
        "lines": {},
    }
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix=f".{destination.name}-", dir=destination.parent))
    try:
        (work / "inputs.json").write_text(frozen)
        for tag, line in inputs.items():
            pair = {"reference": line["reference"]}
            for case in ("folded", "isolated"):
                axes = electrostatics.mesh(line[case], spacing, growth, padding)
                pair[case] = electrostatics.solve(line[case], axes, boundary, EPS_R)
            pair["finite_pitch_factor"] = (
                pair["folded"]["capacitance_fF"] / pair["isolated"]["capacitance_fF"]
            )
            results["lines"][tag] = pair
            (work / "results.json").write_text(json.dumps(results, indent=2) + "\n")
            print(tag, pair, flush=True)
        work.rename(destination)
    except Exception as exc:
        raise RuntimeError(f"incomplete field record in {work}") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory for frozen geometry and results")
    parser.add_argument("--spacing-um", type=float, default=0.18, help="maximum initial step at a metal face")
    parser.add_argument("--growth", type=float, default=1.45, help="adjacent step ratio away from faces")
    parser.add_argument(
        "--padding-um", type=float, default=96, help="clearance to the side and top boundaries"
    )
    parser.add_argument("--boundary", choices=("grounded", "insulating"), default="grounded")
    args = parser.parse_args()
    extract(args.destination, args.spacing_um, args.growth, args.padding_um, args.boundary)
