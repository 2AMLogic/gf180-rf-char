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

A control campaign names ``"bench": "bank_supply_clamped"`` or
``"bank_supply_buffered"`` and its ``"reference"`` the same way. It writes
``<bench>.csv`` and ``paired.csv``, which sets each control point beside the
reference point. The control must be the reference circuit with only its
declared change: the rail clamps, or the rewired decoders of the what-if.
Points whose simulation stopped with a fatal diagnostic are named under
``"aborted"``, per record. They are listed in ``aborted.csv`` and have no row
elsewhere; an incomplete log that is not named there is refused.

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
from benches.rf_sub import bank_supply
from harness import testbench
from harness.report import evaluate_checks
from harness.runner import PointResult, first_fatal_diagnostic, parse_measurements

BENCH = "bank_supply"
FINE_BENCH = "bank_supply_fine"
#: Control bench -> the suffix of its columns in ``paired.csv``.
CONTROL_BENCHES = {"bank_supply_clamped": "clamped", "bank_supply_buffered": "buffered"}
#: Paired column -> (measurement, scale, decimals), read in both campaigns.
PAIRED = {
    "select_b50_pct": ("selected_pair_frac", 100, 3),
    "select_min_pct": ("selected_min_frac", 100, 3),
    "drive_b50_pct": ("drive_pair_frac", 100, 2),
    "contact_b50_pp_v": ("contact_pair_pp_v", 1, 3),
    "supply_b50_ma": ("supply_pair_a", 1e3, 3),
    "rail_b50_pp_mv": ("rail_pair_pp_v", 1e3, 2),
    "raw_b50_mhz": ("raw_pair_hz", 1e-6, 2),
    "shift_dummy_na": ("shift_dummy_a", 1e9, 2),
    "shift_b50_na": ("shift_pair_a", 1e9, 2),
}
#: Columns of one control only -> (measurement, scale, decimals).
CONTROL_ONLY = {
    "clamped": {
        f"{rail}_excursion_uv": (f"{rail}_excursion_v", 1e6, 3)
        for rail in ("vd", "vs", "vq")
    },
    "buffered": {
        "decode_b50_pct": ("decoded_pair_frac", 100, 3),
        "decode_min_pct": ("decoded_min_frac", 100, 3),
    },
}
RESOLUTION_FLAGS = {
    "shift_dummy_na": "below_res_dummy",
    "shift_b50_na": "below_res_pair",
}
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
#: Columns only of the campaigns whose manifest has the measurement, placed after
#: the named column. The bank with a buffered select gate reports the decoded
#: enable inside the cell apart from the gate.
OPTIONAL_COLUMNS = {"decode_min_pct": ("decoded_min_frac", 100, 3, "select_min_pct")}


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


def units(
    records: list[str],
    log_digests: dict[str, str],
    root: Path = HERE,
    bench: str = BENCH,
    aborted: dict[str, list[str]] | None = None,
    stopped: list[dict] | None = None,
):
    """Yield ``(record, point, testbench, values, log text)`` for each unit of a
    campaign: one submitted circuit and manifest, every unit completed by its
    fleet job from the retained deck, and every log pinned and complete.

    ``aborted`` names, per record, the points whose simulation stopped with a
    fatal diagnostic. Such a point yields nothing. Its pinned log must show
    that diagnostic, which is appended to ``stopped``."""
    if not records:
        raise ValueError("no records in the campaign")
    aborted = aborted or {}
    if aborted.keys() - set(records):
        raise ValueError("an aborted point names a record outside the campaign")
    campaign = None
    seen = set()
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
            if point in seen:
                raise ValueError(f"{point}: listed twice")
            seen.add(point)
            text = pvt_tables.read_pinned_log(log, root, log_digests).decode("utf-8")
            if not pvt_tables.circuit_headers_match(text, tb.name, point):
                raise ValueError(f"{record}: log is not of {point}")
            if point in aborted.get(record, ()):
                diagnostic = first_fatal_diagnostic(text)
                if point not in submitted["units"] or not diagnostic:
                    raise ValueError(
                        f"{record}: log of {point} does not show an aborted simulation"
                    )
                if stopped is not None:
                    stopped.append(
                        {"point": point, "record": record, "diagnostic": diagnostic}
                    )
                continue
            check_unit(bundle, point, submitted)
            values = parse_measurements(text)
            if first_fatal_diagnostic(text) or not all(
                math.isfinite(values.get(name, math.nan)) for name in tb.measure
            ):
                raise ValueError(f"{record}: log of {point} is incomplete")
            yield record, point, tb, values, text
        if [log.stem for log in logs] != sorted(submitted["units"]):
            raise ValueError(f"{record}: a submitted unit has no log")
        if set(aborted.get(record, ())) - set(submitted["units"]):
            raise ValueError(f"{record}: an aborted point is not a submitted unit")


def rows(
    records: list[str],
    log_digests: dict[str, str],
    root: Path = HERE,
    bench: str = BENCH,
    aborted: dict[str, list[str]] | None = None,
) -> list[dict]:
    """Read pinned measurements and resolution flags at their logged precision."""
    table = {}
    for record, point, tb, values, _ in units(
        records, log_digests, root, bench, aborted
    ):
        row = {"point": point, "record": record}
        for column, (name, scale, _) in COLUMNS.items():
            row[column] = values[name] * scale
        for column, (name, scale, _, _) in OPTIONAL_COLUMNS.items():
            if name in tb.measure:
                row[column] = values[name] * scale
        for flag in RESOLUTION_FLAGS.values():
            if values.get(flag) not in (0.0, 1.0):
                raise ValueError(f"{record}: log of {point} needs a binary {flag}")
            row[flag] = bool(values[flag])
        row["failed_checks"] = " ".join(failed_checks(tb.checks, point, values))
        table[point] = row
    return [table[point] for point in sorted(table)]


def csv_rows(table: list[dict]) -> list[dict]:
    """Format campaign measurements for display in the existing CSV columns."""
    formats = {}
    for column, (_, _, decimals) in COLUMNS.items():
        formats[column] = decimals
        for extra, (_, _, extra_decimals, after) in OPTIONAL_COLUMNS.items():
            if after == column:
                formats[extra] = extra_decimals
    return [
        {
            "point": row["point"],
            "record": row["record"],
            **{
                column: f"{row[column]:.{decimals}f}"
                for column, decimals in formats.items()
                if column in row
            },
            "failed_checks": row["failed_checks"],
        }
        for row in table
    ]


def circuit_of(root: Path, bench: str, record: str) -> tuple[str, dict]:
    """Read the frozen netlist and complete manifest."""
    frozen = root / bench / "corners" / record / "frozen"
    manifest = json.loads((frozen / "tb.json").read_text())
    return (frozen / manifest["netlist"]).read_text(), manifest


def check_solver_pair(
    root: Path,
    coarse_record: str,
    fine_record: str,
    benches: tuple[str, str] = (BENCH, FINE_BENCH),
    transients: int = 3,
) -> None:
    """Require the declared refinement of the reference's frozen inputs."""
    coarse_netlist, coarse = circuit_of(root, benches[0], coarse_record)
    fine_netlist, fine = circuit_of(root, benches[1], fine_record)

    reltol = re.compile(r"(?<!\S)(reltol\s*=\s*)(\S+)", re.IGNORECASE)
    tolerances = [
        match[2] for card in coarse["options"] for match in reltol.finditer(card)
    ]
    if tolerances != ["1e-5"]:
        raise ValueError("reference must set reltol=1e-5 exactly once")
    options = [reltol.sub(r"\g<1>2e-6", card) for card in coarse["options"]]

    # Change the output and maximum steps of the switching transients.
    # The parked trim uses a different step and keeps its original command.
    switching_tran = re.compile(r"^(\s*tran\s+)5p(\s+\S+\s+\S+\s+)5p(?=\s|$)")
    analyses = []
    switching_count = 0
    for card in coarse["analyses"]:
        refined, count = switching_tran.subn(r"\g<1>2.5p\g<2>2.5p", card)
        analyses.append(refined)
        switching_count += count
    if switching_count != transients:
        raise ValueError(
            f"reference must have {transients} switching transients with 5 ps steps"
        )

    expected = dict(
        coarse, name=f"rf_sub_{benches[1]}", options=options, analyses=analyses
    )
    if coarse_netlist != fine_netlist or fine != expected:
        raise ValueError(
            "finer campaign must match the reference circuit and apply only "
            "the declared solver refinement (2.5 ps steps and reltol=2e-6)"
        )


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
        for column, flag in RESOLUTION_FLAGS.items():
            old, new = base[column], row[column]
            if base[flag] != row[flag]:
                changed.append(f"{column}:resolution")
            elif not base[flag] and old * new < 0:
                changed.append(f"{column}:sign")
            decimals = COLUMNS[column][2]
            entry[column] = f"{old:.{decimals}f}"
            entry[f"{column}_fine"] = f"{new:.{decimals}f}"
            entry[f"{column}_change"] = f"{new - old:.{decimals}f}"
        for column in ("select_min_pct", "raw_b50_mhz"):
            decimals = COLUMNS[column][2]
            entry[column] = f"{base[column]:.{decimals}f}"
            entry[f"{column}_fine"] = f"{row[column]:.{decimals}f}"
        if base["failed_checks"] != row["failed_checks"]:
            changed.append("limits")
        entry["failed_checks_fine"] = row["failed_checks"]
        entry["changed"] = " ".join(changed)
        out.append(entry)
    return out


def check_control_pair(root: Path, reference_record: str, control_record: str, bench: str) -> None:
    """Require the control to be the reference circuit with its declared change."""
    netlist, reference = circuit_of(root, BENCH, reference_record)
    control_netlist, control = circuit_of(root, bench, control_record)
    if bench == "bank_supply_clamped":
        clamps = re.compile(r"^(Varm|Vgoal_v[dsq]|Bclamp_v[dsq]) ")
        kept = [card for card in control_netlist.splitlines() if not clamps.match(card)]
        same_circuit = kept == netlist.splitlines()
        # The reference limits stand, and each rail gains an excursion limit.
        same_limits = (
            reference["checks"].items() <= control["checks"].items()
            and control["checks"].keys() - reference["checks"].keys()
            == {f"{rail}_excursion_v" for rail in ("vd", "vs", "vq")}
        )
    elif bench == "bank_supply_buffered":
        same_circuit = control_netlist.splitlines() == bank_supply.buffered_select(
            netlist.splitlines()
        )
        same_limits = control["checks"] == reference["checks"]
    else:
        raise ValueError(f"{bench} is not a control bench")
    if not same_circuit or not same_limits or control["options"] != reference["options"]:
        raise ValueError(
            f"{bench} must be the reference circuit, limits and solver options "
            "with only its declared change"
        )


def control_tables(directory: Path, root: Path = HERE) -> dict[str, list[dict]]:
    """Tabulate a control campaign and set each point beside its reference point."""
    inputs, digests = pvt_tables.load_inputs(directory)
    bench = inputs["bench"]
    suffix = CONTROL_BENCHES[bench]
    base_inputs, base_digests = pvt_tables.load_inputs(directory / inputs["reference"])
    reference = {
        point: (values, failed_checks(tb.checks, point, values))
        for _, point, tb, values, _ in units(base_inputs["records"], base_digests, root)
    }
    check_control_pair(root, base_inputs["records"][0], inputs["records"][0], bench)
    aborted = inputs.get("aborted")
    stopped: list[dict] = []
    paired = {}
    for _, point, tb, values, _ in units(
        inputs["records"], digests, root, bench, aborted, stopped
    ):
        if point not in reference:
            raise ValueError(f"{point}: no reference row")
        base, base_failed = reference[point]
        entry = {"point": point}
        for column, (name, scale, decimals) in PAIRED.items():
            entry[column] = f"{base[name] * scale:.{decimals}f}"
            entry[f"{column}_{suffix}"] = f"{values[name] * scale:.{decimals}f}"
        for column, (name, scale, decimals) in CONTROL_ONLY[suffix].items():
            entry[column] = f"{values[name] * scale:.{decimals}f}"
        entry["failed_checks"] = " ".join(base_failed)
        entry[f"failed_checks_{suffix}"] = " ".join(
            failed_checks(tb.checks, point, values)
        )
        paired[point] = entry
    table = csv_rows(rows(inputs["records"], digests, root, bench, aborted))
    tables = {bench: table, "paired": [paired[point] for point in sorted(paired)]}
    if stopped:
        tables["aborted"] = sorted(stopped, key=lambda row: row["point"])
    return tables


def finer_tables(directory: Path, root: Path = HERE) -> dict[str, list[dict]]:
    inputs, digests = pvt_tables.load_inputs(directory)
    base_inputs, base_digests = pvt_tables.load_inputs(directory / inputs["reference"])
    reference = rows(base_inputs["records"], base_digests, root)
    fine = rows(inputs["records"], digests, root, FINE_BENCH)
    # ``rows`` has already required one circuit within each campaign.
    check_solver_pair(root, base_inputs["records"][0], inputs["records"][0])
    return {FINE_BENCH: csv_rows(fine), "solver": compare(reference, fine)}


def write(directory: Path) -> None:
    inputs, digests = pvt_tables.load_inputs(directory)
    if inputs.get("bench", BENCH) == FINE_BENCH:
        tables = finer_tables(directory)
    elif inputs.get("bench", BENCH) in CONTROL_BENCHES:
        tables = control_tables(directory)
    else:
        tables = {BENCH: csv_rows(rows(inputs["records"], digests))}
    pvt_tables.write_tables(directory, tables)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
