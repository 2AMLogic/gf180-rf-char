#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Physical verification of the `RF-INFRA` analog cells (`layout/rf_infra/`).

Verifies, and records in `verification.json` under `--out` (default: `build/`):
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

import sys
import tempfile
from pathlib import Path

import klayout.db as db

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
        classes = {
            name: ["L", "W"]
            for name, marker in (
                ("nfet", " nfet_"),
                ("pfet", " pfet_"),
                ("rm2", " rm2 "),
            )
            if any(marker in line for line in lines)
        }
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
    """One injected defect per cell; each must turn `match` into `mismatch`."""
    if cell == "bus_isolate":
        swapped = td / "bus_isolate_swapped.spice"
        lines = []
        for line in blocks[cell]:
            if line.startswith("Xmn "):
                line = line.replace(" en_n dut vss ", " en_p dut vss ")
            lines.append(line)
        swapped.write_text("\n".join(lines) + "\n")
        request = lvs_request(gds, swapped, cell, pins, classes)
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
        request = lvs_request(bridged, reference, cell, pins, classes)
        name = "stuck_on_bridge_pad_f1_int_f1"
    else:
        dropped = td / "cbcm_blank_pair_dropped.spice"
        dropped.write_text(
            "\n".join(
                line for line in blocks[cell] if not line.startswith("Rkelvin_b ")
            )
            + "\n"
        )
        request = lvs_request(gds, dropped, cell, pins, classes)
        name = "dropped_kelvin_lead_b"
    rep = require_mismatch(name, request)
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
        family="rf-infra",
        structure_id="RF-INFRA",
        netlist="rf_infra.spice",
    )


if __name__ == "__main__":
    raise SystemExit(main())
