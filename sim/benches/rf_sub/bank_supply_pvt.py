# SPDX-License-Identifier: Apache-2.0
"""Tabulate the recorded PVT points of the RF-SUB switching-bank supply bench.

``<dir>/inputs.json`` lists one record per point under ``records``, and
``<dir>/log-sha256.json`` pins their logs by path relative to this bench family.
The records must share one submitted circuit and manifest. Limits are the
manifest's, so a failing point is tabulated as failing. The table covers only
the listed points; it is not the 45-point matrix.

    python3 sim/benches/rf_sub/bank_supply_pvt.py sim/benches/rf_sub/pvt/<id>
"""

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from benches import pvt_tables
from harness import testbench
from harness.runner import first_fatal_diagnostic, parse_measurements

BENCH = "bank_supply"
#: Column -> (measurement, scale, decimals).
COLUMNS = {
    "raw_dummy_mhz": ("raw_dummy_hz", 1e-6, 2),
    "raw_b50_mhz": ("raw_pair_hz", 1e-6, 2),
    "divide_dummy": ("divide_dummy_max", 1, 3),
    "divide_b50": ("divide_pair_max", 1, 3),
    "select_min_pct": ("selected_min_frac", 100, 3),
    "contact_min_v": ("contact_min_pair_v", 1, 3),
    "shift_dummy_na": ("shift_dummy_a", 1e9, 2),
    "shift_b50_na": ("shift_pair_a", 1e9, 2),
    "b50_minus_dummy_na": ("pair_minus_dummy_a", 1e9, 2),
    "trim_error_na": ("trim_error_a", 1e9, 2),
    "code": ("held_code", 1, 0),
}


def rows(records: list[str], log_digests: dict[str, str], root: Path = HERE) -> list[dict]:
    if not records:
        raise ValueError("no records in the campaign")
    campaign = None
    table = {}
    for record in records:
        bundle = root / BENCH / "corners" / record
        tb = testbench.load(bundle / "frozen")
        inputs = (tb.manifest_sha256, tb.netlist_sha256)
        submitted = json.loads((bundle / "submitted-inputs.json").read_text())
        if inputs != (submitted["manifest_sha256"], submitted["netlist_sha256"]):
            raise ValueError(f"{record}: frozen inputs differ from their submitted SHA-256")
        if campaign is not None and inputs != campaign:
            raise ValueError(f"{record}: campaign mixes different testbenches")
        campaign = inputs
        logs = sorted(bundle.glob("*.log"))
        if len(logs) != 1:
            raise ValueError(f"{record}: expected one point, found {len(logs)} logs")
        point = logs[0].stem
        if point in table:
            raise ValueError(f"{point}: listed twice")
        text = pvt_tables.read_pinned_log(logs[0], root, log_digests).decode("utf-8")
        if not pvt_tables.circuit_headers_match(text, tb.name, point):
            raise ValueError(f"{record}: log is not of {point}")
        values = parse_measurements(text)
        if first_fatal_diagnostic(text) or not all(
            math.isfinite(values.get(name, math.nan)) for name in tb.measure
        ):
            raise ValueError(f"{record}: log is incomplete")
        checks = json.loads(tb.captured_manifest())["checks"]
        failed = [
            name
            for name, limit in checks.items()
            if values[name] < limit.get("min", -math.inf)
            or values[name] > limit.get("max", math.inf)
        ]
        row = {"point": point, "record": record}
        for column, (name, scale, decimals) in COLUMNS.items():
            row[column] = f"{values[name] * scale:.{decimals}f}"
        row["failed_checks"] = " ".join(failed)
        table[point] = row
    return [table[point] for point in sorted(table)]


def write(directory: Path) -> None:
    inputs, digests = pvt_tables.load_inputs(directory)
    pvt_tables.write_tables(directory, {BENCH: rows(inputs["records"], digests)})


if __name__ == "__main__":
    write(Path(sys.argv[1]))
