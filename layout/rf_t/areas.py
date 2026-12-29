#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Emit `build/areas.json`: the drawn bounding box of every RF-T cell, read from the
committed family banks after checking their SHA-256 against `build/verification.json`.

  python3 layout/rf_t/areas.py        # needs klayout (`klayout.db`)

The areas are sums of standalone cell bounding boxes (before floorplanning), not a
placed macro outline.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
from pathlib import Path

from klayout import db

BUILD = Path(__file__).resolve().parent / "build"


def family_areas(bank: Path, want_sha256: str) -> dict:
    data = gzip.decompress((BUILD / f"{bank.stem}.gds.gz").read_bytes())
    got = hashlib.sha256(data).hexdigest()
    if got != want_sha256:
        raise SystemExit(f"{bank.stem}: GDS SHA-256 {got} != verification.json {want_sha256}")
    layout = db.Layout()
    with tempfile.NamedTemporaryFile(suffix=".gds") as fh:
        fh.write(data)
        fh.flush()
        layout.read(fh.name)
    cells, totals = [], {}
    for entry in json.loads(bank.read_text())["cells"]:
        box = layout.cell(entry["cell"]).bbox()
        bbox_nm = [round(v * layout.dbu * 1000) for v in (box.left, box.bottom, box.right, box.top)]
        area_um2 = (bbox_nm[2] - bbox_nm[0]) * (bbox_nm[3] - bbox_nm[1]) / 1e6
        cells.append({"cell": entry["cell"], "kind": entry["kind"], "bbox_nm": bbox_nm, "area_um2": area_um2})
        totals[entry["kind"]] = totals.get(entry["kind"], 0.0) + area_um2
    return {
        "gds_sha256": got,
        "area_um2_by_kind": totals,
        "area_um2_total": sum(totals.values()),
        "cells": cells,
    }


def main() -> None:
    want = json.loads((BUILD / "verification.json").read_text())["deterministic_gds_sha256"]
    families = {}
    for bank in sorted(BUILD / f"{name}.json" for name in want):
        families[bank.stem] = family_areas(bank, want[bank.stem])
    out = {
        "families": families,
        "area_um2_total": sum(f["area_um2_total"] for f in families.values()),
    }
    (BUILD / "areas.json").write_text(json.dumps(out, indent=1) + "\n")
    for name, f in families.items():
        kinds = ", ".join(f"{k} {v / 1e6:.3f}" for k, v in f["area_um2_by_kind"].items())
        print(f"{name}: {kinds}, total {f['area_um2_total'] / 1e6:.3f} mm2")
    print(f"total {out['area_um2_total'] / 1e6:.3f} mm2")


if __name__ == "__main__":
    main()
