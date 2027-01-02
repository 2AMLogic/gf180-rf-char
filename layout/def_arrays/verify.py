#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Physical verification of the `DEF-*` defect arrays (`layout/def_arrays/`).

Verifies, and records in `verification.json` under `--out` (default: `build/`):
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

import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import generate  # noqa: E402

from layout.netlist import subckt_blocks  # noqa: E402
from layout.verify_common import (  # noqa: E402
    closure,
    lvs_request,
    pins_of,
    require_match,
    require_mismatch,
    verify_family,
    write_reference,
)


def lvs_cell(cells_dir: Path, cell: str, spice_text: str) -> dict:
    gds = cells_dir / f"{cell}.gds"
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
        clean = require_match(cell, lvs_request(gds, reference, cell, pins, classes))
        fault = fault_control(Path(td), gds, reference, cell, pins, classes, blocks)
    return {**clean, "fault_control": fault}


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
    name = f"dropped_{removed}"
    rep = require_mismatch(name, lvs_request(gds, dropped, cell, pins, classes))
    return {
        "injected": name,
        "status": rep["status"],
        "error_count": rep["error_count"],
    }


def main() -> int:
    return verify_family(
        generate,
        lvs_cell,
        description=__doc__,
        family="def-arrays",
        structure_id=["DEF-MC", "DEF-MS", "DEF-GO", "DEF-MIM"],
        netlist="def_arrays.spice",
    )


if __name__ == "__main__":
    raise SystemExit(main())
