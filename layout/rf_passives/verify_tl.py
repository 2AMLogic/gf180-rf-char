# SPDX-License-Identifier: Apache-2.0
"""Read back the RF-TL meanders and probe each shield rail against VSS."""

import json

from klayout import db

from layout.rf_char_mvp.primitives import METAL_DUMMIES
from layout.toolchain_pin import run_klt


def require(condition, message):
    """A verification gate that survives ``python -O``, unlike ``assert``."""
    if not condition:
        raise ValueError(message)


def check_lines(build_dir, cell):
    gds = build_dir / "cells/rf_tl.gds"
    ly = db.Layout()
    ly.read(str(gds))
    top = ly.cell("rf_tl")

    def region(layer, datatype=0):
        return db.Region(top.begin_shapes_rec(ly.layer(layer, datatype))).merged()

    metals = {name: region(layer) for name, layer in (("Metal4", 46), ("Metal5", 81))}
    bodies = {name: metals[name] & region(110, marker) for name, marker in (("Metal4", 14), ("Metal5", 15))}
    keepouts = db.Region()
    for box in cell["metal_fill_keepouts_nm"]:
        keepouts.insert(db.Box(*box))
    for name, _, dummy in METAL_DUMMIES:
        require((region(*dummy) & keepouts).is_empty(), f"{name} dummy fill in a line keepout")
    plane = region(36) - region(36, 3)
    probes = []
    results = {}
    for tag, d in cell["lines"].items():
        x, y = d["first_leg_nm"]
        n, pitch = d["legs"], d["pitch_nm"]
        metal = d["metal"]
        body = bodies[metal].interacting(db.Region(db.Box(x - 1, y + 100, x + 1, y + 105)))
        require(body.count() == 1 and body.area() == 2_000 * d["length_nm"], f"{tag}: marked body")
        # A 10 nm slice across the middle of the *drawn metal* includes
        # every leg and, only on the shielded lines, the grounded flanks.
        mid = body.bbox().center().y
        box = db.Box(x - pitch, mid, x + n * pitch, mid + 10)
        expected = db.Region()
        for k in range(n):
            cx = x + k * pitch
            expected.insert(db.Box(cx - 1_000, mid, cx + 1_000, mid + 10))
        if d["shielded"]:
            require((body - plane).is_empty(), f"{tag}: M2 plane missing beneath the line")
            for k in range(n + 1):
                rx = x + k * pitch - pitch // 2
                expected.insert(db.Box(rx - 2_000, mid, rx + 2_000, mid + 10))
                probes.append(f"name={tag}_rail{k},layer={metal},x={rx / 1000},y={mid / 1000}")
            probes.append(f"name={tag}_plane,layer=Metal2,x={x / 1000},y={mid / 1000}")
        else:
            require((body & plane).is_empty(), f"{tag}: unexpected M2 under the line")
        require(((metals[metal] & db.Region(box)) ^ expected).is_empty(), f"{tag}: cross-section")
        results[tag] = {
            "length_um": body.area() / 2_000_000,
            "legs": n,
            "pitch_um": pitch / 1000,
            "grounded_rails": n + 1 if d["shielded"] else 0,
        }

    for tag, ref in cell["references"].items():
        if not ref["shielded"]:
            continue
        for k, (x, y) in enumerate(ref["flanks_nm"]):
            probes.append(f"name={tag}_rail{k},layer={ref['metal']},x={x / 1000},y={y / 1000}")
        x, y = ref["plane_nm"]
        probes.append(f"name={tag}_plane,layer=Metal2,x={x / 1000},y={y / 1000}")

    stack = [("Metal2", 36), ("Metal3", 42), ("Metal4", 46), ("Metal5", 81)]
    vias = [
        {"name": f"via{i + 2}", "layer": [layer, 0], "between": [stack[i][0], stack[i + 1][0]]}
        for i, layer in enumerate((38, 40, 41))
    ]
    vx, vy = cell["pins_nm"]["vss"]
    probes.append(f"name=vss,layer=Metal3,x={vx / 1000},y={vy / 1000}")
    args = [
        "components",
        str(gds),
        "--top",
        "rf_tl",
        "--conductors",
        json.dumps([{"name": name, "layer": [layer, 0]} for name, layer in stack]),
        "--vias",
        json.dumps(vias),
    ]
    for probe in probes:
        args.extend(("--probe", probe))
    hits = run_klt(args)["probes"]
    require(len(hits) == len(probes) and all(hit["found"] for hit in hits), "missing shield or VSS")
    require(len({hit["component_id"] for hit in hits}) == 1, "shield disconnected from VSS")
    return results
