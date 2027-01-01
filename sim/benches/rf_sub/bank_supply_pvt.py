# SPDX-License-Identifier: Apache-2.0
"""Tabulate the recorded PVT points of the RF-SUB switching-bank supply bench.

``<dir>/inputs.json`` lists the records under ``records`` (each covers one or
more points of one fleet job), and
``<dir>/log-sha256.json`` pins their logs by path relative to this bench family.
The records must share one submitted circuit and manifest, and each must show
that the fleet completed its submitted unit (job, unit and deck). The harness
grades the manifest's limits, so a failing point is tabulated as failing. The
table covers only the points of the listed records.

A finer-step campaign also names ``"bench": "bank_supply_fine"`` and a
``"reference"`` campaign directory. It writes ``bank_supply_fine.csv`` and
``solver.csv``, which pairs each finer point with the reference point of the
same circuit and manifest, solver settings aside.

    python3 sim/benches/rf_sub/bank_supply_pvt.py sim/benches/rf_sub/pvt/<id>
"""

import gzip
import json
import math
import re
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from benches import pvt_tables
from harness import testbench
from harness.report import evaluate_checks
from harness.runner import PointResult, first_fatal_diagnostic, parse_measurements

BENCH = "bank_supply"
FINE_BENCH = "bank_supply_fine"
#: The assumed detector difference resolution (nA).
RESOLUTION_NA = 10.0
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


#: Limit kinds that one point can be graded against; spreads need a grid.
POINT_LIMITS = {"min", "max", "max_exclusive", "description"}


def check_unit(bundle: Path, point: str, submitted: dict) -> None:
    """Refuse a bundle whose fleet report does not show that the submitted job
    completed ``point`` from the submitted and retained deck.

    This is about execution only: a completed unit that misses an electrical
    limit passes here.
    """
    if point not in submitted["units"]:
        raise ValueError(f"{bundle.name}: submission is not of the unit {point}")
    report = json.loads(gzip.decompress((bundle / "klt-sim.report.json.gz").read_bytes()))
    remote = (report.get("environment") or {}).get("remote") or {}
    if report.get("backend") != "batch" or remote.get("job_id") != submitted["job_id"]:
        raise ValueError(f"{bundle.name}: report is not of the submitted job")
    units = report.get("units") or []
    if sorted(str(unit.get("id")) for unit in units) != sorted(submitted["units"]):
        raise ValueError(f"{bundle.name}: report is not of the unit {point}")
    unit = next(unit for unit in units if unit["id"] == point)
    deck = sha256((bundle / f"{point}.spice").read_bytes()).hexdigest()
    if not deck == unit.get("deck_sha256") == submitted["units"][point]["deck"]:
        raise ValueError(f"{bundle.name}: deck SHA-256 differs from the submission")
    if (
        unit.get("status") != "pass"
        or unit.get("exit_code") != 0
        or unit.get("timed_out") is not False
    ):
        raise ValueError(f"{bundle.name}: fleet unit did not complete")


def failed_checks(checks: dict, point: str, values: dict) -> list[str]:
    """Names of the measurements that miss a limit, as the harness grades them."""
    for name, limit in checks.items():
        if set(limit) - POINT_LIMITS:
            raise ValueError(f"{name}: a single point cannot be graded on this limit")
    result = PointResult(SimpleNamespace(corner_id=point), "ok", values)
    failures = evaluate_checks(checks, [result], {})
    return list(dict.fromkeys(failure["measurement"] for failure in failures))


def rows(
    records: list[str],
    log_digests: dict[str, str],
    root: Path = HERE,
    bench: str = BENCH,
) -> list[dict]:
    if not records:
        raise ValueError("no records in the campaign")
    campaign = None
    table = {}
    for record in records:
        bundle = root / bench / "corners" / record
        tb = testbench.load(bundle / "frozen")
        inputs = (tb.manifest_sha256, tb.netlist_sha256)
        submitted = json.loads((bundle / "submitted-inputs.json").read_text())
        if inputs != (submitted["manifest_sha256"], submitted["netlist_sha256"]):
            raise ValueError(f"{record}: frozen inputs differ from their submitted SHA-256")
        if campaign is not None and inputs != campaign:
            raise ValueError(f"{record}: campaign mixes different testbenches")
        campaign = inputs
        logs = sorted(bundle.glob("*.log"))
        if not logs:
            raise ValueError(f"{record}: no logs")
        for log in logs:
            point = log.stem
            if point in table:
                raise ValueError(f"{point}: listed twice")
            check_unit(bundle, point, submitted)
            text = pvt_tables.read_pinned_log(log, root, log_digests).decode("utf-8")
            if not pvt_tables.circuit_headers_match(text, tb.name, point):
                raise ValueError(f"{record}: log is not of {point}")
            values = parse_measurements(text)
            if first_fatal_diagnostic(text) or not all(
                math.isfinite(values.get(name, math.nan)) for name in tb.measure
            ):
                raise ValueError(f"{record}: log of {point} is incomplete")
            row = {"point": point, "record": record}
            for column, (name, scale, decimals) in COLUMNS.items():
                row[column] = f"{values[name] * scale:.{decimals}f}"
            row["failed_checks"] = " ".join(failed_checks(tb.checks, point, values))
            table[point] = row
        if [log.stem for log in logs] != sorted(submitted["units"]):
            raise ValueError(f"{record}: a submitted unit has no log")
    return [table[point] for point in sorted(table)]


def circuit_of(root: Path, bench: str, record: str) -> tuple[str, dict]:
    """The frozen netlist and the manifest without its solver settings."""
    frozen = root / bench / "corners" / record / "frozen"
    manifest = json.loads((frozen / "tb.json").read_text())
    netlist = (frozen / manifest.pop("netlist")).read_text()
    del manifest["name"]
    manifest["options"] = [
        option for option in manifest["options"] if not option.startswith("reltol=")
    ]
    # The switching transients' step; the parked trim keeps its own.
    manifest["analyses"] = [
        re.sub(r"(?<![\d.])(?:5p|2\.5p)\b", "<step>", card)
        for card in manifest["analyses"]
    ]
    return netlist, manifest


def compare(reference: list[dict], fine: list[dict]) -> list[dict]:
    """Pair each finer-step point with its reference row and name verdict changes."""
    coarse = {row["point"]: row for row in reference}
    out = []
    for row in fine:
        base = coarse.get(row["point"])
        if base is None:
            raise ValueError(f"{row['point']}: no reference row")
        entry = {"point": row["point"]}
        changed = []
        for column in ("shift_dummy_na", "shift_b50_na"):
            old, new = float(base[column]), float(row[column])
            entry[column] = base[column]
            entry[f"{column}_fine"] = row[column]
            entry[f"{column}_change"] = f"{new - old:.2f}"
            if (abs(old) <= RESOLUTION_NA) != (abs(new) <= RESOLUTION_NA):
                changed.append(f"{column}:resolution")
            elif abs(old) > RESOLUTION_NA and old * new < 0:
                changed.append(f"{column}:sign")
        for column in ("select_min_pct", "raw_b50_mhz"):
            entry[column] = base[column]
            entry[f"{column}_fine"] = row[column]
        if base["failed_checks"] != row["failed_checks"]:
            changed.append("limits")
        entry["failed_checks_fine"] = row["failed_checks"]
        entry["changed"] = " ".join(changed)
        out.append(entry)
    return out


def finer_tables(directory: Path, root: Path = HERE) -> dict[str, list[dict]]:
    inputs, digests = pvt_tables.load_inputs(directory)
    base_inputs, base_digests = pvt_tables.load_inputs(directory / inputs["reference"])
    reference = rows(base_inputs["records"], base_digests, root)
    fine = rows(inputs["records"], digests, root, FINE_BENCH)
    # ``rows`` has already required one circuit within each campaign.
    if circuit_of(root, BENCH, base_inputs["records"][0]) != circuit_of(
        root, FINE_BENCH, inputs["records"][0]
    ):
        raise ValueError("finer campaign differs from its reference beyond the solver")
    return {FINE_BENCH: fine, "solver": compare(reference, fine)}


def write(directory: Path) -> None:
    inputs, digests = pvt_tables.load_inputs(directory)
    if inputs.get("bench", BENCH) == FINE_BENCH:
        tables = finer_tables(directory)
    else:
        tables = {BENCH: rows(inputs["records"], digests)}
    pvt_tables.write_tables(directory, tables)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
