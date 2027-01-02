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

A control campaign names ``"bench": "bank_supply_clamped"``,
``"bank_supply_buffered"``, ``"bank_supply_return"`` or ``"bank_supply_i50"``
and its ``"reference"`` the same way. It writes
``<bench>.csv`` and ``paired.csv``, which sets each control point beside the
reference point. The control must be the reference circuit with only its
declared change: the rail clamps, the rewired decoders of the what-if, or the
pocket pin moved to the victim return (and, for ``bank_supply_i50``, the I50
pair addressed and probed in place of B50, whose columns are then named
``i50``).
Everything that runs or judges is compared (netlist, options, analysis
commands, measurements and limits), so only the descriptive text may differ.
The clamped bench is graded on its claim, that neither detector shift reaches
the assumed resolution, including in records made before its manifest had those
two limits. Points whose simulation stopped with a fatal diagnostic are named under
``"aborted"``, per record. They are listed in ``aborted.csv`` and have no row
elsewhere; an incomplete log that is not named there is refused. Their job,
unit and deck are checked like those of a completed point.

For the AC-coupled bank use ``"bench": "bank_supply_ac_b50"`` or
``"bench": "bank_supply_ac_i50"``. The bank with a separate victim supply
uses ``quiet`` in place of ``ac``. Each is a standalone campaign.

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
CONTROL_BENCHES = {
    "bank_supply_clamped": "clamped",
    "bank_supply_buffered": "buffered",
    "bank_supply_return": "return",
    "bank_supply_i50": "return",
}
#: Return-tie bench -> the pair it addresses.
RETURN_TIE = {
    bank_supply.RECORDED[control]: pair
    for control, pair in bank_supply.RETURN_TIE.items()
}
AC_PAIRS = {
    bank_supply.RECORDED[control]: pair
    for control, pair in (bank_supply.AC_PAIRS | bank_supply.QUIET_PAIRS).items()
}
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
    "return": {},
}
#: Further paired columns of one control only, read in both campaigns. The
#: pocket tie changes what the bias pin carries, so the held code, the parked
#: supply current and the driven contact's lowest level are set side by side.
PAIRED_ONLY = {
    "return": {
        "code": ("held_code", 1, 0),
        "parked_supply_ma": ("parked_supply_a", 1e3, 3),
        "contact_min_v": ("contact_min_pair_v", 1, 3),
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
for state in ("dummy", "pair"):
    OPTIONAL_COLUMNS[f"victim_rail_{state}_min_v"] = (
        f"victim_rail_{state}_min_v", 1, 4, "contact_min_v"
    )
    for signal in ("victim_rail", "switching_to_quiet"):
        OPTIONAL_COLUMNS[f"{signal}_{state}_pp_mv"] = (
            f"{signal}_{state}_pp_v", 1e3, 3, "contact_min_v"
        )
    for signal in ("junction_min", "junction_max", "gate_pp"):
        node, op = signal.split("_")
        OPTIONAL_COLUMNS[f"victim_{state}_{signal}_mv"] = (
            f"victim_{node}_{state}_{op}_v", 1e3, 3, "contact_min_v"
        )


#: Limit kinds that one point can be graded against; spreads need a grid.
POINT_LIMITS = {"min", "max", "max_exclusive", "description"}


def check_provenance(bundle: Path, point: str, submitted: dict) -> dict:
    """Return the fleet's report of ``point``, refusing a bundle whose report is
    not of the submitted job, its units and the submitted and retained deck.

    This holds for an aborted unit too: it says what ran, not how it ended.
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
    retained = bundle / f"{point}.spice"
    if not retained.is_file():
        raise ValueError(f"{bundle.name}: no retained deck of {point}")
    deck = sha256(retained.read_bytes()).hexdigest()
    if not deck == unit.get("deck_sha256") == submitted["units"][point]["deck"]:
        raise ValueError(f"{bundle.name}: deck SHA-256 differs from the submission")
    return unit


def check_completed(bundle: Path, unit: dict) -> None:
    """Refuse a unit that the fleet did not run to completion.

    This is about execution only: a completed unit that misses an electrical
    limit passes here.
    """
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
    fatal diagnostic. Such a point yields nothing. It needs the same job, unit
    and deck provenance, whatever exit status the fleet reported, and its
    pinned log must show the diagnostic, which is appended to ``stopped``."""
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
        if tb.name != f"rf_sub_{bench}":
            raise ValueError(f"{bench}/{record}: frozen testbench is {tb.name}")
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
            unit = check_provenance(bundle, point, submitted)
            if point in aborted.get(record, ()):
                diagnostic = first_fatal_diagnostic(text)
                if not diagnostic:
                    raise ValueError(
                        f"{record}: log of {point} does not show an aborted simulation"
                    )
                if stopped is not None:
                    stopped.append(
                        {"point": point, "record": record, "diagnostic": diagnostic}
                    )
                continue
            check_completed(bundle, unit)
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


def graded_limits(bench: str, checks: dict) -> dict:
    """The manifest's limits, with those of the clamped bench's claim.

    Its first records were submitted before the manifest had the claim limits.
    The flags they judge are in every log.
    """
    if bench == "bank_supply_clamped":
        return {**checks, **bank_supply.CLAMPED_CLAIM_LIMITS}
    return checks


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
        row["failed_checks"] = " ".join(
            failed_checks(graded_limits(bench, tb.checks), point, values)
        )
        table[point] = row
    return [table[point] for point in sorted(table)]


def csv_formats() -> dict[str, int]:
    """Decimals of every measurement column, in the order of the CSV."""
    formats = {}
    for column, (_, _, decimals) in COLUMNS.items():
        formats[column] = decimals
        for extra, (_, _, extra_decimals, after) in OPTIONAL_COLUMNS.items():
            if after == column:
                formats[extra] = extra_decimals
    return formats


def csv_rows(table: list[dict]) -> list[dict]:
    """Format campaign measurements for display in the existing CSV columns."""
    formats = csv_formats()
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


#: Manifest entries that describe a run without changing or judging it.
DESCRIPTIVE = ("claim", "netlist_provenance", "evidence")


def insert_after(cards: list[str], anchor: str, new: list[str]) -> list[str]:
    if cards.count(anchor) != 1:
        raise ValueError(f"reference must have exactly one card {anchor!r}")
    at = cards.index(anchor) + 1
    return cards[:at] + new + cards[at:]


def declared_control(netlist: str, reference: dict, bench: str) -> tuple[list[str], dict]:
    """Apply the declared change of a control bench to the reference's inputs."""
    cards = netlist.splitlines()
    analyses = reference["analyses"]
    measure = dict(reference["measure"])
    checks = dict(reference["checks"])
    if bench == "bank_supply_clamped":
        cards = cards + bank_supply.rail_clamps()
        # The rails are sampled and the clamps armed once the trim is done.
        analyses = insert_after(analyses, bank_supply.HOLD_CODE, bank_supply.arm_clamps())
        checks |= bank_supply.CLAMP_LIMITS
    elif bench == "bank_supply_buffered":
        cards = bank_supply.buffered_select(cards)
        # The enable is saved and read beside the select gate, and not judged.
        saved = [card for card in analyses if card.startswith("save ")]
        if len(saved) != 1:
            raise ValueError("reference must have exactly one save card")
        analyses = [
            f"{card} v(xbank.pdec_0)" if card == saved[0] else card for card in analyses
        ]
        analyses = insert_after(
            analyses,
            "let end_pair = $stop_s",
            [
                "let decoded = (v(xbank.pdec_0)-v(vs))/rail",
                "meas tran decode_min min decoded from=60n to=$stop_s",
            ],
        )
        measure["decoded_min_frac"] = "decode_min"
        for state in ("dummy", "pair"):
            window = f"from=$&start_{state} to=$&stop_{state}"
            analyses = insert_after(
                analyses,
                f"meas tran select_{state} min selected {window}",
                [f"meas tran decode_{state} min decoded {window}"],
            )
            measure[f"decoded_{state}_frac"] = f"decode_{state}"
    elif bench in RETURN_TIE:
        # The pocket pin, and the pair that is addressed and probed.
        cards = bank_supply.return_tie(cards, RETURN_TIE[bench])
        analyses = bank_supply.probe_pair(analyses, RETURN_TIE[bench])
    else:
        raise ValueError(f"{bench} is not a control bench")
    manifest = dict(
        reference, name=f"rf_sub_{bench}", analyses=analyses, measure=measure, checks=checks
    )
    return cards, manifest


def check_control_pair(root: Path, reference_record: str, control_record: str, bench: str) -> None:
    """Require the control to be the reference with exactly its declared change."""
    cards, expected = declared_control(*circuit_of(root, BENCH, reference_record), bench)
    control_netlist, control = circuit_of(root, bench, control_record)
    differs = [] if control_netlist.splitlines() == cards else ["netlist"]
    for key in sorted((expected.keys() | control.keys()) - set(DESCRIPTIVE)):
        allowed = [expected.get(key)]
        if key == "checks":
            # With or without the limits of the claim, which are graded anyway.
            allowed.append(graded_limits(bench, expected[key]))
        if control.get(key) not in allowed:
            differs.append(key)
    if differs:
        raise ValueError(
            f"{bench} must be the reference with only its declared change; "
            f"it also differs in: {', '.join(differs)}"
        )


def pair_column(bench: str, column: str) -> str:
    """Name a B50 column after the pair that the control ``bench`` addresses."""
    return column.replace("b50", AC_PAIRS.get(bench, RETURN_TIE.get(bench, "b50")))


def paired_columns(suffix: str) -> dict[str, tuple[str, float, int]]:
    """Paired column -> (measurement, scale, decimals) of one control."""
    return {**PAIRED, **PAIRED_ONLY.get(suffix, {})}


def control_columns(bench: str) -> dict[str, list[str]]:
    """Headers of a control campaign's tables, which may have no rows."""
    suffix = CONTROL_BENCHES[bench]
    only = CONTROL_ONLY[suffix]
    return {
        bench: [
            "point",
            "record",
            *(
                pair_column(bench, c)
                for c in csv_formats()
                if c not in OPTIONAL_COLUMNS or c in only
            ),
            "failed_checks",
        ],
        "paired": [
            "point",
            *(
                name
                for column in paired_columns(suffix)
                for name in (column, f"{pair_column(bench, column)}_{suffix}")
            ),
            *only,
            "failed_checks",
            f"failed_checks_{suffix}",
        ],
        "aborted": ["point", "record", "diagnostic"],
    }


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
        for column, (name, scale, decimals) in paired_columns(suffix).items():
            entry[column] = f"{base[name] * scale:.{decimals}f}"
            entry[f"{pair_column(bench, column)}_{suffix}"] = (
                f"{values[name] * scale:.{decimals}f}"
            )
        for column, (name, scale, decimals) in CONTROL_ONLY[suffix].items():
            entry[column] = f"{values[name] * scale:.{decimals}f}"
        entry["failed_checks"] = " ".join(base_failed)
        entry[f"failed_checks_{suffix}"] = " ".join(
            failed_checks(graded_limits(bench, tb.checks), point, values)
        )
        paired[point] = entry
    table = [
        {pair_column(bench, column): value for column, value in row.items()}
        for row in csv_rows(rows(inputs["records"], digests, root, bench, aborted))
    ]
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


def write(directory: Path, root: Path = HERE) -> None:
    inputs, digests = pvt_tables.load_inputs(directory)
    bench = inputs.get("bench", BENCH)
    columns = None
    if bench == FINE_BENCH:
        tables = finer_tables(directory, root)
    elif bench in CONTROL_BENCHES:
        tables = control_tables(directory, root)
        columns = control_columns(bench)
    elif bench in AC_PAIRS:
        data = csv_rows(rows(inputs["records"], digests, root, bench))
        tables = {bench: [{pair_column(bench, k): v for k, v in row.items()} for row in data]}
    elif bench == BENCH:
        tables = {BENCH: csv_rows(rows(inputs["records"], digests, root))}
    else:
        raise ValueError(f"unknown switching bench {bench!r}")
    pvt_tables.write_tables(directory, tables, columns)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
