#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Physical verification of the `DEF-*` defect arrays (`layout/def_arrays/`).

Verifies, and records in `build/verification.json`:
  1. Byte-for-byte deterministic GDS and SPICE generation (two builds agree).
  2. `klt drc --deck gf180mcu` == 0 violations on every standalone cell
     (13 arrays), each with its own density fill and border.
  3. `klt lvs --deck gf180mcu` == `match` on every cell against the
     generator's own schematic netlist, plus one fault-injection control per
     cell that must report `mismatch`: one section's device removed from the
     reference netlist.

Run with the Python paired with `klt` (it carries `klayout.db`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import generate  # noqa: E402
from layout.toolchain_pin import (  # noqa: E402
    check_klt_capabilities,
    klt_version,
    run_klt,
)

#: Two workers: this host is shared (keep builds and tests modest).
WORKERS = 2


def lvs_request(
    gds: Path, spice: Path, top: str, pins: list[str], classes: dict[str, list[str]]
) -> dict:
    """`klt lvs` request in the `layout/rf_char_mvp/verify.py` form; `classes`
    are the device classes whose L / W are compared (`klt lvs` refuses a class
    present on neither side, so a cell names only what it draws)."""
    return {
        "layout": {
            "file": str(gds),
            "top": top,
            "deck": "gf180mcu",
            "deck_options": {"metal_top": "11K"},
            "declared_pins": pins,
        },
        "reference": {
            "netlist": str(spice),
            "top": top,
            "form": "subckt-call",
            "deck": "gf180mcu",
        },
        "options": {
            "flatten_layout": True,
            "flatten_reference": True,
            "combine_devices": False,
            "anchor_top_level_pins": True,
            "compare_parameters": classes,
        },
    }


def subckt_blocks(spice_text: str) -> dict[str, list[str]]:
    """`.subckt <name>` ... `.ends` blocks of the generator's netlist, by name."""
    blocks: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in spice_text.splitlines():
        if line.startswith(".subckt "):
            current = [line]
        elif current is not None:
            current.append(line)
            if line.startswith(".ends"):
                name = current[0].split()[1]
                blocks[name] = current
                current = None
    return blocks


def pins_of(block: list[str]) -> list[str]:
    return block[0].split()[2:]


def closure(blocks: dict[str, list[str]], top: str) -> list[str]:
    """`top` and every subcircuit it instantiates, transitively, `top` first."""
    needed = [top]
    for name in needed:
        for line in blocks[name]:
            token = re.findall(r"\b([A-Za-z_][\w]*)\s*$", line)
            if token and token[0] in blocks and token[0] not in needed:
                needed.append(token[0])
    return needed


def write_reference(directory: Path, blocks: dict[str, list[str]], top: str) -> Path:
    path = directory / f"{top}.spice"
    text = (
        "\n".join("\n".join(blocks[name]) for name in reversed(closure(blocks, top)))
        + "\n"
    )
    path.write_text(text)
    return path


def drc_cell(cell: str) -> dict:
    gds = generate.DEFAULT_OUT / "cells" / f"{cell}.gds"
    rep = run_klt(["drc", str(gds), "--deck", "gf180mcu", "--top", cell])
    if rep["status"] != "clean" or rep["violation_count"] != 0:
        raise AssertionError(f"{cell} failed DRC: {rep.get('rule_counts')}")
    return {
        "status": rep["status"],
        "violations": rep["violation_count"],
        "rules_checked": len(rep["coverage"]["rules_checked"]),
        "deck_hash": rep["provenance"]["deck"]["content_hash"],
    }


def lvs_cell(cell: str, spice_text: str) -> dict:
    gds = generate.DEFAULT_OUT / "cells" / f"{cell}.gds"
    blocks = subckt_blocks(spice_text)
    pins = pins_of(blocks[cell])
    with tempfile.TemporaryDirectory() as td:
        reference = write_reference(Path(td), blocks, cell)
        # Device classes whose L / W are compared: those the cell instantiates
        # (`X.. nfet_03v3 w=.. l=..`, `X.. rm2 r_length=..`).
        lines = [line for name in closure(blocks, cell) for line in blocks[name]]
        classes: dict[str, list[str]] = {}
        for name, marker, params in (
            ("nfet", " nfet_", ["L", "W"]),
            ("pfet", " pfet_", ["L", "W"]),
            ("rm2", " rm2 ", ["L", "W"]),
            (generate.METALS[cell[-2:]][2] if cell.startswith("def_ms") else "", " body ", ["L", "W"]),
            ("cap_nmos_03v3", " cap_nmos_03v3 ", ["A", "P"]),
            ("cap_nmos_06v0", " cap_nmos_06v0 ", ["A", "P"]),
            ("cap_mim_2f0_m4m5_noshield", " cap_mim_2f0_m4m5_noshield ", ["A", "P"]),
        ):
            if name and (marker == " body " or any(marker in line for line in lines)):
                classes[name] = params
        clean = run_klt(
            ["lvs", "-"], request=lvs_request(gds, reference, cell, pins, classes)
        )
        if clean["status"] != "match" or clean["error_count"] != 0:
            raise AssertionError(
                f"{cell} LVS: status={clean['status']}, errors={clean['error_count']}, "
                f"counts={clean.get('counts')}"
            )
        fault = fault_control(Path(td), gds, reference, cell, pins, classes, blocks)
    return {
        "status": clean["status"],
        "error_count": clean["error_count"],
        "counts": clean["counts"],
        "fault_control": fault,
    }


def fault_control(
    td: Path,
    gds: Path,
    reference: Path,
    cell: str,
    pins: list[str],
    classes: dict[str, list[str]],
    blocks,
) -> dict:
    """One injected defect per cell: member 0's first switch card is dropped
    from the reference, which must turn `match` into `mismatch`."""
    dropped_lines = []
    removed = None
    for line in blocks[cell]:
        if removed is None and line.startswith(("Xsw_0_",)):
            removed = line.split()[0]
            continue
        dropped_lines.append(line)
    if removed is None:
        raise AssertionError(f"{cell}: no device card to drop for the fault control")
    dropped = td / f"{cell}_dropped.spice"
    needed = [n for n in closure(blocks, cell) if n != cell]
    body = "\n".join("\n".join(blocks[n]) for n in reversed(needed))
    dropped.write_text(body + "\n" + "\n".join(dropped_lines) + "\n")
    rep = run_klt(
        ["lvs", "-"],
        request=lvs_request(gds, dropped, cell, pins, classes),
        codes=(3,),
    )
    name = f"dropped_{removed}"
    if rep["status"] != "mismatch" or rep["error_count"] == 0:
        raise AssertionError(
            f"{name} fault control escaped LVS (status {rep['status']})"
        )
    return {
        "injected": name,
        "status": rep["status"],
        "error_count": rep["error_count"],
    }


def check_determinism() -> str:
    first = generate.build(generate.DEFAULT_OUT)
    with tempfile.TemporaryDirectory() as td:
        second = generate.build(Path(td))
    for key in ("gds_sha256", "spice_sha256"):
        if first[key] != second[key]:
            raise AssertionError(
                f"Non-deterministic output: {key} {first[key]} != {second[key]}"
            )
    for cell, info in first["cells"].items():
        if (
            info["standalone_gds_sha256"]
            != second["cells"][cell]["standalone_gds_sha256"]
        ):
            raise AssertionError(f"Non-deterministic standalone GDS for {cell}")
    return first["gds_sha256"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-determinism",
        action="store_true",
        help="build once instead of twice (quick re-checks)",
    )
    args = parser.parse_args()
    capabilities = check_klt_capabilities()
    if args.skip_determinism:
        manifest = generate.build(generate.DEFAULT_OUT)
        gds_sha = manifest["gds_sha256"]
        deterministic = "skipped (--skip-determinism)"
    else:
        gds_sha = check_determinism()
        deterministic = "two builds hash identically (GDS, SPICE, standalone cells)"
    spice_text = (generate.DEFAULT_OUT / "def_arrays.spice").read_text()
    cells = list(manifest_cells())
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        drc = dict(zip(cells, pool.map(drc_cell, cells), strict=True))
        lvs = dict(
            zip(cells, pool.map(lambda c: lvs_cell(c, spice_text), cells), strict=True)
        )
    report = {
        "family": "def-arrays",
        "structure_id": ["DEF-MC", "DEF-MS", "DEF-GO", "DEF-MIM"],
        "klt": {
            "binary": capabilities["klt_binary"],
            "version": klt_version(),
            "pinned_commit": capabilities["pinned_commit"],
            "required_commands": capabilities["required_commands"],
        },
        "gds_sha256": gds_sha,
        "spice_sha256": hashlib.sha256(spice_text.encode()).hexdigest(),
        "deterministic": deterministic,
        "drc": drc,
        "lvs": lvs,
        "cells": cells,
    }
    out = generate.DEFAULT_OUT / "verification.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{out}: {len(cells)} cells, DRC clean, LVS match, fault controls mismatch")
    return 0


def manifest_cells() -> list[str]:
    manifest = json.loads((generate.DEFAULT_OUT / "manifest.json").read_text())
    return list(manifest["cells"])


if __name__ == "__main__":
    raise SystemExit(main())
