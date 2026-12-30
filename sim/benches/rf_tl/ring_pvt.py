# SPDX-License-Identifier: Apache-2.0
"""Tabulate the RF-TL ring timing matrix from its recorded process slices.

``<dir>/inputs.json`` names one record per ring group and process corner.
``<dir>/log-sha256.json`` pins the retained logs by path relative to this bench
family. Each slice must pass, match the live testbench and cover every point.
Each log must match its recorded digest and point, carry no fatal diagnostic,
report finite measurements and meet the manifest limits. The script writes
``delays.csv`` (every line at every point) and ``summary.csv`` (per-line extremes).

    python3 sim/benches/rf_tl/ring_pvt.py sim/benches/rf_tl/ring-pvt/<id>
"""

import csv
import json
import math
import sys
from decimal import ROUND_FLOOR, Decimal
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from harness.report import evaluate_checks
from harness.runner import first_fatal_diagnostic, parse_measurements
from harness.strict_json import no_duplicate_keys

GROUPS = ("m4_s", "m4_u", "m5_s", "m5_u")
PROCESS = ("tt", "ff", "ss", "fs", "sf")
TEMPS = ("-40", "27", "125")
SUPPLIES = ("2.97", "3.30", "3.63")
#: R2 qualifies a delay only where it is at least this multiple of the floor.
FLOOR_RATIO = 10.0


def grade_log(text: str, manifest: dict, point: str) -> dict[str, float]:
    """Measurements of one point's log, refused unless the log itself passes."""
    header = f"Circuit: * {manifest['name']} @ {point} --"
    circuits = [line for line in text.splitlines() if line.startswith("Circuit:")]
    if not circuits or any(not line.lower().startswith(header.lower()) for line in circuits):
        raise ValueError(f"log is not of {manifest['name']} at {point}")
    diagnostic = first_fatal_diagnostic(text)
    if diagnostic:
        raise ValueError(f"fatal diagnostic: {diagnostic}")
    values = parse_measurements(text)
    missing = [n for n in manifest["measure"] if not math.isfinite(values.get(n, math.nan))]
    if missing:
        raise ValueError(f"missing or nonfinite measurements: {', '.join(missing)}")
    result = SimpleNamespace(
        status="ok", measurements=values, point=SimpleNamespace(corner_id=point)
    )
    failures = evaluate_checks(manifest["checks"], [result], {})
    if failures:
        broken = ", ".join(f"{f['measurement']}={f['value']} ({f['kind']} {f['limit']})" for f in failures)
        raise ValueError(f"outside the manifest limits: {broken}")
    return values


def slice_points(
    bench: Path, record: str, corner: str, log_digests: dict[str, str]
) -> dict[str, dict[str, float]]:
    """Measurements of one nine-point slice, keyed by corner id."""
    text = (bench / "records" / f"{record}.md").read_text()
    if "\n**Status**: pass\n" not in text:
        raise ValueError(f"{bench.name}/{record}: not a passing record")
    bundle = bench / "corners" / record
    for name in ("ring.spice", "tb.json"):
        if (bundle / "frozen" / name).read_bytes() != (bench / "testbench" / name).read_bytes():
            raise ValueError(f"{bench.name}/{record}: frozen {name} differs from the testbench")
    manifest = json.loads((bundle / "frozen" / "tb.json").read_text())
    points = {}
    for temp in TEMPS:
        for supply in SUPPLIES:
            point = f"{corner}_{temp}c_{supply}v"
            log = bundle / f"{point}.log"
            if not log.is_file():
                raise ValueError(f"{bench.name}/{record}: missing point {point}")
            path = log.relative_to(bench.parent).as_posix()
            expected = log_digests.get(path)
            if expected is None:
                raise ValueError(f"{bench.name}/{record}/{point}: no recorded log SHA-256")
            data = log.read_bytes()
            if sha256(data).hexdigest() != expected:
                raise ValueError(f"{bench.name}/{record}/{point}: log SHA-256 differs from the record")
            try:
                points[point] = grade_log(data.decode("utf-8"), manifest, point)
            except ValueError as error:
                raise ValueError(f"{bench.name}/{record}/{point}: {error}") from error
    return points


def tabulate(
    records: dict, log_digests: dict[str, str], root: Path = HERE
) -> tuple[list[dict], list[dict]]:
    delays, summary = [], []
    for group in GROUPS:
        bench = root / f"ring_{group}"
        points = {}
        for corner in PROCESS:
            record = records[group][corner]
            for point, values in slice_points(bench, record, corner, log_digests).items():
                points[point] = (record, values)
        for length in (1, 3):
            tag, ref = f"{group}_{length}mm", f"ref_{group}"
            rows = [
                {
                    "line": tag,
                    "reference": ref,
                    "point": point,
                    "record": record,
                    "loaded_mhz": f"{v[f'freq_{tag}'] / 1e6:.3f}",
                    "reference_mhz": f"{v[f'freq_{ref}'] / 1e6:.3f}",
                    "delta_ps": f"{v[f'delta_ps_{tag}']:.3f}",
                    "slew_ps": f"{v[f'slew_ps_{tag}']:.3f}",
                }
                for point, (record, v) in points.items()
            ]
            delays.extend(rows)
            low = min(rows, key=lambda r: float(r["delta_ps"]))
            high = max(rows, key=lambda r: float(r["delta_ps"]))
            # An upper bound on the floor, so rounded down from the unrounded minimum.
            smallest = min(v[f"delta_ps_{tag}"] for _, v in points.values())
            bound = Decimal(repr(smallest)) / Decimal(repr(FLOOR_RATIO))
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
                    "floor_needed_ps": str(bound.quantize(Decimal("0.1"), rounding=ROUND_FLOOR)),
                }
            )
    return delays, summary


def write(directory: Path) -> None:
    records = json.loads((directory / "inputs.json").read_text())
    log_digests = json.loads(
        (directory / "log-sha256.json").read_text(), object_pairs_hook=no_duplicate_keys
    )
    for name, rows in zip(("delays", "summary"), tabulate(records, log_digests)):
        with (directory / f"{name}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
