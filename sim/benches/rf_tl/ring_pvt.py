# SPDX-License-Identifier: Apache-2.0
"""Tabulate the RF-TL ring timing matrix from its recorded process slices.

``<dir>/inputs.json`` names one record per ring group and process corner. The
script refuses a slice that did not pass, ran other inputs than the live
testbench, or leaves a PVT point missing, then writes ``delays.csv`` (every
line at every point) and ``summary.csv`` (per-line extremes) beside it.

    python3 sim/benches/rf_tl/ring_pvt.py sim/benches/rf_tl/ring-pvt/<id>
"""

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from harness.runner import parse_measurements

GROUPS = ("m4_s", "m4_u", "m5_s", "m5_u")
PROCESS = ("tt", "ff", "ss", "fs", "sf")
TEMPS = ("-40", "27", "125")
SUPPLIES = ("2.97", "3.30", "3.63")
#: R2 qualifies a delay only where it is at least this multiple of the floor.
FLOOR_RATIO = 10.0


def slice_points(bench: Path, record: str, corner: str) -> dict[str, dict[str, float]]:
    """Measurements of one nine-point slice, keyed by corner id."""
    text = (bench / "records" / f"{record}.md").read_text()
    if "\n**Status**: pass\n" not in text:
        raise ValueError(f"{bench.name}/{record}: not a passing record")
    bundle = bench / "corners" / record
    for name in ("ring.spice", "tb.json"):
        if (bundle / "frozen" / name).read_bytes() != (bench / "testbench" / name).read_bytes():
            raise ValueError(f"{bench.name}/{record}: frozen {name} differs from the testbench")
    points = {}
    for temp in TEMPS:
        for supply in SUPPLIES:
            point = f"{corner}_{temp}c_{supply}v"
            log = bundle / f"{point}.log"
            if not log.is_file():
                raise ValueError(f"{bench.name}/{record}: missing point {point}")
            points[point] = parse_measurements(log.read_text())
    return points


def tabulate(records: dict, root: Path = HERE) -> tuple[list[dict], list[dict]]:
    delays, summary = [], []
    for group in GROUPS:
        points = {}
        for corner in PROCESS:
            record = records[group][corner]
            for point, values in slice_points(root / f"ring_{group}", record, corner).items():
                points[point] = (record, values)
        for length in (1, 3):
            tag, ref = f"{group}_{length}mm", f"ref_{group}"
            rows = [
                {
                    "line": tag,
                    "reference": ref,
                    "point": point,
                    "record": record,
                    "loaded_mhz": f"{v[f'm_freq_{tag}'] / 1e6:.3f}",
                    "reference_mhz": f"{v[f'm_freq_{ref}'] / 1e6:.3f}",
                    "delta_ps": f"{v[f'm_delta_ps_{tag}']:.3f}",
                    "slew_ps": f"{v[f'm_slew_ps_{tag}']:.3f}",
                }
                for point, (record, v) in points.items()
            ]
            delays.extend(rows)
            low = min(rows, key=lambda r: float(r["delta_ps"]))
            high = max(rows, key=lambda r: float(r["delta_ps"]))
            shares = [100 * float(r["slew_ps"]) / float(r["delta_ps"]) for r in rows]
            summary.append(
                {
                    "line": tag,
                    "points": len(rows),
                    "min_delta_ps": low["delta_ps"],
                    "min_point": low["point"],
                    "max_delta_ps": high["delta_ps"],
                    "max_point": high["point"],
                    "min_slew_percent": f"{min(shares):.1f}",
                    "max_slew_percent": f"{max(shares):.1f}",
                    "floor_needed_ps": f"{float(low['delta_ps']) / FLOOR_RATIO:.1f}",
                }
            )
    return delays, summary


def write(directory: Path) -> None:
    records = json.loads((directory / "inputs.json").read_text())
    for name, rows in zip(("delays", "summary"), tabulate(records)):
        with (directory / f"{name}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
