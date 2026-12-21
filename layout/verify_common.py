# SPDX-License-Identifier: Apache-2.0
"""Shared helpers for the `layout/<family>/verify.py` verifiers that follow the
`def_arrays` / `rf_infra` pattern (`lvs_request`, `pins_of`, `closure`,
`write_reference`, `drc_cell`, `check_determinism`, `manifest_cells`).

Each verifier carried a byte-identical copy of these; they live here because a
per-module copy can drift (see `layout/netlist.py`), and a fix to the DRC
invocation or the determinism check must reach every family's evidence.

`check_determinism` and `manifest_cells` take the family's `generate` module as
their first argument (each family has its own). `drc_cell` takes the directory
of standalone cell GDS files instead, so `rf_lc`, which builds into a
caller-chosen `--out` directory, runs the same DRC policy as `def_arrays` and
`rf_infra`. Verifiers whose other helpers differ (`rf_char_mvp`, `rf_lc`,
`rf_t`) keep their own.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from layout.toolchain_pin import run_klt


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


def drc_cell(cells_dir: Path, cell: str) -> dict:
    gds = cells_dir / f"{cell}.gds"
    rep = run_klt(["drc", str(gds), "--deck", "gf180mcu", "--top", cell])
    if rep["status"] != "clean" or rep["violation_count"] != 0:
        raise AssertionError(f"{cell} failed DRC: {rep.get('rule_counts')}")
    return {
        "status": rep["status"],
        "violations": rep["violation_count"],
        "rules_checked": len(rep["coverage"]["rules_checked"]),
        "deck_hash": rep["provenance"]["deck"]["content_hash"],
    }


def check_determinism(generate) -> str:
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


def manifest_cells(generate) -> list[str]:
    manifest = json.loads((generate.DEFAULT_OUT / "manifest.json").read_text())
    return list(manifest["cells"])
