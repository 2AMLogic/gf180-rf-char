#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Physical verification of the `RF-INFRA` analog cells (`layout/rf_infra/`).

Verifies, and records in `build/verification.json`:
  1. Byte-for-byte deterministic GDS and SPICE generation (two builds agree).
  2. `klt drc --deck gf180mcu` == 0 violations on every standalone cell
     (`cbcm_blank_pair`, `bus_isolate`, `bus_isolate_bank`), each with its
     own density fill and border.
  3. `klt lvs --deck gf180mcu` == `match` on every cell (all three have
     devices) against the generator's own schematic netlist, with `L` / `W`
     compared, plus one fault-injection control per cell that must report
     `mismatch`: a swapped enable on the switch leaf, a stuck-on bridge in
     the bank, a dropped Kelvin lead in the CBCM pair.

Run with the Python paired with `klt` (it carries `klayout.db`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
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
from layout.toolchain_pin import check_klt_capabilities  # noqa: E402

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
#: Two workers: this host is shared (keep builds and tests modest).
WORKERS = 2


def run_klt(
    args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)
) -> dict:
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        input=json.dumps(request) if request is not None else None,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode not in codes:
        raise RuntimeError(
            f"klt {args} exited {proc.returncode} (expected {codes}):\n"
            f"STDOUT: {proc.stdout[-1200:]}\nSTDERR: {proc.stderr[-800:]}"
        )
    return json.loads(proc.stdout)


def klt_version() -> str:
    return subprocess.run(
        [KLT, "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()


def lvs_request(
    gds: Path, spice: Path, top: str, pins: list[str], classes: tuple[str, ...]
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
            "compare_parameters": {name: ["L", "W"] for name in classes},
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
        classes = tuple(
            name
            for name, marker in (
                ("nfet", " nfet_"),
                ("pfet", " pfet_"),
                ("rm2", " rm2 "),
            )
            if any(marker in line for line in lines)
        )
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
    classes: tuple[str, ...],
    blocks,
) -> dict:
    """One injected defect per cell; each must turn `match` into `mismatch`."""
    if cell == "bus_isolate":
        swapped = td / "bus_isolate_swapped.spice"
        lines = []
        for line in blocks[cell]:
            if line.startswith("Xmn "):
                line = line.replace(" en_n dut vss ", " en_p dut vss ")
            lines.append(line)
        swapped.write_text("\n".join(lines) + "\n")
        rep = run_klt(
            ["lvs", "-"],
            request=lvs_request(gds, swapped, cell, pins, classes),
            codes=(3,),
        )
        name = "swapped_enable_en_n_en_p"
    elif cell == "bus_isolate_bank":
        ly = db.Layout()
        ly.read(str(gds))
        top = ly.cell(cell)
        # Bridge the pad-side and bus-side landings of line f1 (a switch
        # stuck on): Metal2 across both straps, clear of the gate landings.
        # Cells are drawn through a Pen offset of (6 um, 6 um).
        x0 = generate.BANK["x_first"] + 6_000
        y = 5_100 + 6_000
        bridge = db.Box(
            x0 + generate.LEAF["s_dx"] - 250,
            y - 250,
            x0 + generate.LEAF["d_dx"] + 250,
            y + 250,
        )
        top.shapes(ly.layer(36, 0)).insert(bridge)
        bridged = td / "bus_isolate_bank_bridged.gds"
        ly.write(str(bridged))
        rep = run_klt(
            ["lvs", "-"],
            request=lvs_request(bridged, reference, cell, pins, classes),
            codes=(3,),
        )
        name = "stuck_on_bridge_pad_f1_int_f1"
    else:
        dropped = td / "cbcm_blank_pair_dropped.spice"
        dropped.write_text(
            "\n".join(
                line for line in blocks[cell] if not line.startswith("Rkelvin_b ")
            )
            + "\n"
        )
        rep = run_klt(
            ["lvs", "-"],
            request=lvs_request(gds, dropped, cell, pins, classes),
            codes=(3,),
        )
        name = "dropped_kelvin_lead_b"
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
    spice_text = (generate.DEFAULT_OUT / "rf_infra.spice").read_text()
    cells = list(manifest_cells())
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        drc = dict(zip(cells, pool.map(drc_cell, cells), strict=True))
        lvs = dict(
            zip(cells, pool.map(lambda c: lvs_cell(c, spice_text), cells), strict=True)
        )
    report = {
        "family": "rf-infra",
        "structure_id": "RF-INFRA",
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
    print(f"{out}: {len(cells)} cells, DRC clean, LVS match, 3 fault controls mismatch")
    return 0


def manifest_cells() -> list[str]:
    manifest = json.loads((generate.DEFAULT_OUT / "manifest.json").read_text())
    return list(manifest["cells"])


if __name__ == "__main__":
    raise SystemExit(main())
