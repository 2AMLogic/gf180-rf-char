# SPDX-License-Identifier: Apache-2.0
"""The RF-SUB switching-bank PVT table rebuilds from its pinned logs."""

import csv
import gzip
import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM_DIR))

from benches import pvt_tables  # noqa: E402
from benches.rf_sub import bank_supply, bank_supply_pvt  # noqa: E402

DIRECTORIES = sorted(
    path.parent
    for path in (SIM_DIR / "benches/rf_sub/pvt").glob("*/bank_supply.csv")
)


def test_a_campaign_is_recorded() -> None:
    assert DIRECTORIES


@pytest.mark.parametrize("directory", DIRECTORIES, ids=lambda p: p.name)
def test_table_rebuilds_from_the_recorded_logs(directory: Path) -> None:
    inputs, digests = pvt_tables.load_inputs(directory)
    rows = bank_supply_pvt.rows(inputs["records"], digests)
    with (directory / "bank_supply.csv").open(newline="") as handle:
        assert list(csv.DictReader(handle)) == bank_supply_pvt.csv_rows(rows)


def test_an_unpinned_log_is_refused() -> None:
    records = json.loads((DIRECTORIES[0] / "inputs.json").read_text())["records"]
    with pytest.raises(ValueError, match="SHA-256"):
        bank_supply_pvt.rows(records, {})


def test_a_point_listed_twice_is_refused() -> None:
    inputs, digests = pvt_tables.load_inputs(DIRECTORIES[0])
    with pytest.raises(ValueError, match="listed twice"):
        bank_supply_pvt.rows(inputs["records"][:1] * 2, digests)


def _copy(tmp_path: Path, point: str) -> tuple[str, Path, dict[str, str]]:
    """Copy the recorded bundle of ``point`` under ``tmp_path``."""
    inputs, digests = pvt_tables.load_inputs(DIRECTORIES[0])
    family = SIM_DIR / "benches/rf_sub"
    for record in inputs["records"]:
        source = family / "bank_supply/corners" / record
        if (source / f"{point}.log").exists():
            bundle = tmp_path / "bank_supply/corners" / record
            shutil.copytree(source, bundle)
            return record, bundle, digests
    raise AssertionError(f"no record of {point}")


def _edit_json(path: Path, edit) -> None:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as handle:
        document = json.load(handle)
    edit(document)
    with opener(path, "wt") as handle:
        json.dump(document, handle)


def test_another_units_submission_is_refused(tmp_path: Path) -> None:
    record, bundle, digests = _copy(tmp_path, "ff_125c_3.63v")
    _, other, _ = _copy(tmp_path, "ff_-40c_3.63v")
    shutil.copy(other / "submitted-inputs.json", bundle)
    with pytest.raises(ValueError, match="submission is not of the unit"):
        bank_supply_pvt.rows([record], digests, tmp_path)


@pytest.mark.parametrize(
    "edit, message",
    [
        (lambda r: r["environment"]["remote"].update(job_id="other"), "submitted job"),
        (lambda r: r["units"][0].update(id="ff_-40c_3.63v"), "not of the unit"),
        (lambda r: r["units"][0].update(deck_sha256="0" * 64), "deck SHA-256"),
        (lambda r: r["units"][0].update(status="error", exit_code=2), "did not complete"),
        (lambda r: r["units"][0].update(timed_out=True), "did not complete"),
    ],
)
def test_a_report_that_does_not_complete_the_unit_is_refused(
    tmp_path: Path, edit, message: str
) -> None:
    record, bundle, digests = _copy(tmp_path, "ff_125c_3.63v")
    _edit_json(bundle / "klt-sim.report.json.gz", edit)
    with pytest.raises(ValueError, match=message):
        bank_supply_pvt.rows([record], digests, tmp_path)


def test_a_changed_retained_deck_is_refused(tmp_path: Path) -> None:
    record, bundle, digests = _copy(tmp_path, "ff_125c_3.63v")
    with (bundle / "ff_125c_3.63v.spice").open("a") as handle:
        handle.write("* changed\n")
    with pytest.raises(ValueError, match="deck SHA-256"):
        bank_supply_pvt.rows([record], digests, tmp_path)


def _relimit(bundle: Path, name: str, limit: dict) -> None:
    """Replace one manifest limit and the submitted manifest digest with it."""
    manifest = bundle / "frozen/tb.json"
    _edit_json(manifest, lambda m: m["checks"].update({name: limit}))
    digest = sha256(manifest.read_bytes()).hexdigest()
    _edit_json(
        bundle / "submitted-inputs.json",
        lambda s: s.update(manifest_sha256=digest),
    )


def test_an_exclusive_limit_fails_at_its_boundary(tmp_path: Path) -> None:
    record, bundle, digests = _copy(tmp_path, "ff_125c_3.63v")
    held = bank_supply_pvt.rows([record], digests, tmp_path)[0]["code"]
    _relimit(bundle, "held_code", {"max_exclusive": int(held)})
    row = bank_supply_pvt.rows([record], digests, tmp_path)[0]
    assert row["failed_checks"] == "held_code"


def test_a_limit_that_needs_a_grid_is_refused(tmp_path: Path) -> None:
    record, bundle, digests = _copy(tmp_path, "ff_125c_3.63v")
    _relimit(bundle, "held_code", {"max_spread_pct": 1})
    with pytest.raises(ValueError, match="cannot be graded"):
        bank_supply_pvt.rows([record], digests, tmp_path)


FULL_MATRIX = SIM_DIR / "benches/rf_sub/pvt/20270101-c79df74"


def test_the_full_matrix_table_covers_every_pvt_point() -> None:
    with (FULL_MATRIX / "bank_supply.csv").open(newline="") as handle:
        points = [row["point"] for row in csv.DictReader(handle)]
    assert sorted(points) == sorted(
        f"{process}_{temp}c_{supply}v"
        for process in pvt_tables.PROCESS
        for temp in pvt_tables.TEMPS
        for supply in pvt_tables.SUPPLIES
    )


def test_a_submitted_unit_without_its_log_is_refused(tmp_path: Path) -> None:
    inputs, digests = pvt_tables.load_inputs(FULL_MATRIX)
    family = SIM_DIR / "benches/rf_sub"
    for record in inputs["records"]:
        source = family / "bank_supply/corners" / record
        if len(list(source.glob("*.log"))) > 1:
            break
    bundle = tmp_path / "bank_supply/corners" / record
    shutil.copytree(source, bundle)
    sorted(bundle.glob("*.log"))[-1].unlink()
    with pytest.raises(ValueError, match="has no log"):
        bank_supply_pvt.rows([record], digests, tmp_path)


FINER = sorted(
    path.parent
    for path in (SIM_DIR / "benches/rf_sub/pvt").glob("*/bank_supply_fine.csv")
)


def test_a_finer_campaign_is_recorded() -> None:
    assert FINER


@pytest.mark.parametrize("directory", FINER, ids=lambda p: p.name)
def test_finer_tables_rebuild_from_the_recorded_logs(directory: Path) -> None:
    for name, expected in bank_supply_pvt.finer_tables(directory).items():
        with (directory / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == expected


FINER_MATRIX = SIM_DIR / "benches/rf_sub/pvt/20270101-d7b1471"


def test_the_finer_matrix_campaign_covers_every_pvt_point() -> None:
    # Named, so a later partial finer campaign does not stand in for this one.
    inputs, _ = pvt_tables.load_inputs(FINER_MATRIX)
    with (FINER_MATRIX / "solver.csv").open(newline="") as handle:
        points = [row["point"] for row in csv.DictReader(handle)]
    with (FULL_MATRIX / "bank_supply.csv").open(newline="") as handle:
        matrix = [row["point"] for row in csv.DictReader(handle)]
    assert inputs["reference"] == f"../{FULL_MATRIX.name}"
    assert points == matrix


@pytest.mark.parametrize(
    "bench, control", [("bank_supply", None), ("bank_supply_fine", "fine")]
)
def test_the_committed_testbench_is_the_generated_one(bench: str, control) -> None:
    directory = SIM_DIR / "benches/rf_sub" / bench / "testbench"
    for name, content in bank_supply.experiment(control).items():
        assert (directory / name).read_text() == content


def _freeze(root: Path, bench: str, control: str | None) -> Path:
    frozen = root / bench / "corners/r/frozen"
    frozen.mkdir(parents=True)
    for name, content in bank_supply.experiment(control).items():
        (frozen / name).write_text(content)
    return frozen / "tb.json"


def test_only_the_solver_settings_separate_the_finer_bench(tmp_path: Path) -> None:
    _freeze(tmp_path, "bank_supply", None)
    _freeze(tmp_path, "bank_supply_fine", "fine")
    bank_supply_pvt.check_solver_pair(tmp_path, "r", "r")


@pytest.mark.parametrize("control", [None, "clamped"])
def test_the_fine_name_cannot_hide_an_unrefined_or_different_circuit(
    tmp_path: Path, control: str | None
) -> None:
    _freeze(tmp_path, "bank_supply", None)
    manifest = _freeze(tmp_path, "bank_supply_fine", control)
    _edit_json(manifest, lambda m: m.update(name="rf_sub_bank_supply_fine"))
    with pytest.raises(ValueError, match="declared solver refinement"):
        bank_supply_pvt.check_solver_pair(tmp_path, "r", "r")


def test_extra_options_on_the_reltol_card_are_refused(tmp_path: Path) -> None:
    _freeze(tmp_path, "bank_supply", None)
    manifest = _freeze(tmp_path, "bank_supply_fine", "fine")

    def add_gmin(m):
        index = m["options"].index("reltol=2e-6")
        m["options"][index] = "reltol=2e-6 gmin=1e-9"

    _edit_json(manifest, add_gmin)
    with pytest.raises(ValueError, match="declared solver refinement"):
        bank_supply_pvt.check_solver_pair(tmp_path, "r", "r")


def test_partially_refined_switching_transient_is_refused(tmp_path: Path) -> None:
    _freeze(tmp_path, "bank_supply", None)
    manifest = _freeze(tmp_path, "bank_supply_fine", "fine")

    def coarsen_max_step(m):
        index = m["analyses"].index("tran 2.5p 200n 0 2.5p uic")
        m["analyses"][index] = "tran 2.5p 200n 0 5p uic"

    _edit_json(manifest, coarsen_max_step)
    with pytest.raises(ValueError, match="declared solver refinement"):
        bank_supply_pvt.check_solver_pair(tmp_path, "r", "r")


def _row(
    point: str, dummy: float, b50: float, failed: str = "", *, dummy_unresolved=False
) -> dict:
    return {
        "point": point,
        "shift_dummy_na": dummy,
        "shift_b50_na": b50,
        "below_res_dummy": dummy_unresolved,
        "below_res_pair": False,
        "select_min_pct": 95.1,
        "raw_b50_mhz": 400.0,
        "failed_checks": failed,
    }


def test_a_comparison_names_each_verdict_that_changed() -> None:
    reference = [_row("a", 12.0, -20.0), _row("b", 40.0, 30.0)]
    fine = [
        _row("a", 8.0, 15.0, dummy_unresolved=True),
        _row("b", 39.0, 31.0, "selected_min_frac"),
    ]
    first, second = bank_supply_pvt.compare(reference, fine)
    assert first["changed"] == "shift_dummy_na:resolution shift_b50_na:sign"
    assert first["shift_dummy_na_change"] == "-4.00"
    assert second["changed"] == "limits"


@pytest.mark.parametrize(("old", "new"), [(9.999, 10.004), (10.0, 10.0)])
def test_resolution_crossing_survives_identical_displayed_shifts(
    old: float, new: float
) -> None:
    reference = [_row("a", old, 10.004, dummy_unresolved=True)]
    fine = [_row("a", new, 10.006)]
    [entry] = bank_supply_pvt.compare(reference, fine)
    assert entry["shift_dummy_na"] == entry["shift_dummy_na_fine"] == "10.00"
    assert entry["changed"] == "shift_dummy_na:resolution"
    assert entry["shift_b50_na"] == "10.00"
    assert entry["shift_b50_na_fine"] == "10.01"
    assert entry["shift_b50_na_change"] == "0.00"


def test_a_finer_point_without_a_reference_is_refused() -> None:
    with pytest.raises(ValueError, match="no reference row"):
        bank_supply_pvt.compare([], [_row("a", 1.0, 1.0)])


CONTROLS = sorted(
    path.parent for path in (SIM_DIR / "benches/rf_sub/pvt").glob("*/paired.csv")
)
CONTROL_PAIRS = [
    ("bank_supply_clamped", "clamped-5p"),
    ("bank_supply_buffered", "buffered-select"),
]


def _control(bench: str) -> Path:
    (directory,) = [
        d for d in CONTROLS if json.loads((d / "inputs.json").read_text())["bench"] == bench
    ]
    return directory


def _paired(bench: str) -> dict[str, dict]:
    with (_control(bench) / "paired.csv").open(newline="") as handle:
        return {row["point"]: row for row in csv.DictReader(handle)}


def test_each_control_bench_has_a_recorded_campaign() -> None:
    benches = [json.loads((d / "inputs.json").read_text())["bench"] for d in CONTROLS]
    assert sorted(benches) == sorted(bank_supply_pvt.CONTROL_BENCHES)


@pytest.mark.parametrize("directory", CONTROLS, ids=lambda p: p.name)
def test_control_tables_rebuild_from_the_recorded_logs(directory: Path) -> None:
    inputs, _ = pvt_tables.load_inputs(directory)
    # Paired with the 5 ps matrix of the drawn bank, point for point.
    assert inputs["reference"] == f"../{FULL_MATRIX.name}"
    tables = bank_supply_pvt.control_tables(directory)
    names = {inputs["bench"], "paired"} | ({"aborted"} if "aborted" in inputs else set())
    assert tables.keys() == names
    for name, expected in tables.items():
        with (directory / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == expected
    # An aborted point has a row in its own table and in no other.
    stopped = {row["point"] for row in tables.get("aborted", [])}
    assert stopped == {p for points in inputs.get("aborted", {}).values() for p in points}
    assert not stopped & {row["point"] for row in tables["paired"]}
    assert not stopped & {row["point"] for row in tables[inputs["bench"]]}


def _in_window_failures() -> set[str]:
    with (FULL_MATRIX / "bank_supply.csv").open(newline="") as handle:
        return {
            row["point"]
            for row in csv.DictReader(handle)
            if "selected_pair_frac" in row["failed_checks"].split()
        }


def test_held_rails_keep_the_select_drop_and_remove_the_shifts() -> None:
    rows = _paired("bank_supply_clamped")
    failures = _in_window_failures()
    assert len(rows) == 30 and len(failures) == 14 and failures <= rows.keys()
    held = {p: float(r["select_b50_pct_clamped"]) for p, r in rows.items()}
    real = {p: float(r["select_b50_pct"]) for p, r in rows.items()}
    assert {p for p in rows if real[p] < 95} == failures
    assert min(held.values()) == 94.351 == held["fs_-40c_2.97v"]
    assert max(held.values()) == 95.640
    # Rail movement moves the reading both ways, and changes which points fail.
    moved = [real[p] - held[p] for p in rows]
    assert min(moved) == pytest.approx(-0.954) and max(moved) == pytest.approx(1.189)
    below = {p for p in rows if held[p] < 95}
    assert len(below) == 17 and len(below & failures) == 10
    assert {p for p in failures - below} == {
        "ff_-40c_2.97v", "ff_-40c_3.30v", "ff_-40c_3.63v", "ff_27c_3.63v"
    }
    assert below - failures == {
        "fs_125c_2.97v", "fs_125c_3.30v", "fs_125c_3.63v", "ss_-40c_2.97v",
        "tt_-40c_2.97v", "tt_27c_2.97v", "tt_27c_3.30v",
    }
    fast = set()
    for point, row in rows.items():
        # Held: each rail within 1.17 µV, and no shift near the 10 nA resolution.
        for rail in ("vd", "vs", "vq"):
            assert 0 <= float(row[f"{rail}_excursion_uv"]) <= 1.17
        assert float(row["rail_b50_pp_mv_clamped"]) == 0
        assert abs(float(row["shift_dummy_na_clamped"])) <= 0.05
        assert abs(float(row["shift_b50_na_clamped"])) <= 0.55
        failed = set(row["failed_checks_clamped"].split())
        assert failed <= {
            "selected_min_frac", "selected_pair_frac", "raw_dummy_hz", "raw_pair_hz"
        }
        assert ("selected_pair_frac" in failed) == (point in below)
        if "raw_pair_hz" in failed and "raw_pair_hz" not in row["failed_checks"].split():
            fast.add(point)
    assert fast == {"fs_-40c_3.63v", "tt_-40c_3.63v"}
    nominal = rows["tt_27c_3.30v"]
    assert nominal["select_b50_pct_clamped"] == "94.975"
    assert (nominal["shift_dummy_na_clamped"], nominal["shift_b50_na_clamped"]) == (
        "0.01", "-0.17"
    )


def test_the_buffered_what_if_holds_the_gate_and_costs_contact_swing() -> None:
    directory = _control("bank_supply_buffered")
    rows = _paired("bank_supply_buffered")
    failures = _in_window_failures()
    with (directory / "aborted.csv").open(newline="") as handle:
        stopped = list(csv.DictReader(handle))
    # Three processes were run: −40 and 27 °C completed and 125 °C did not.
    assert len(rows) == 18 and len(stopped) == 9
    assert {p.split("_")[1] for p in rows} == {"-40c", "27c"}
    assert {row["point"].split("_")[1] for row in stopped} == {"125c"}
    assert all("Timestep too small" in row["diagnostic"] for row in stopped)
    assert {p.split("_")[0] for p in rows} == {"tt", "ff", "fs"}
    assert failures - rows.keys() == {"ss_-40c_3.30v", "ss_-40c_3.63v"}
    value = lambda row, name: float(row[name])  # noqa: E731
    for point, row in rows.items():
        assert value(row, "select_min_pct_buffered") >= 99.25
        assert 95.39 <= value(row, "decode_min_pct") <= 96.38
        lift = value(row, "decode_min_pct") - value(row, "select_min_pct")
        assert 0.99 <= round(lift, 3) <= 1.46
        drive = value(row, "drive_b50_pct_buffered") / value(row, "drive_b50_pct") - 1
        swing = (
            value(row, "contact_b50_pp_v_buffered") / value(row, "contact_b50_pp_v") - 1
        )
        assert -0.089 <= round(drive, 3) <= -0.059
        assert -0.165 <= round(swing, 3) <= -0.117
        failed = set(row["failed_checks_buffered"].split())
        fast = {"raw_dummy_hz", "raw_pair_hz"} & set(row["failed_checks"].split())
        assert failed == fast
    assert sum(value(r, "select_min_pct") < 95 for r in rows.values()) == 12
    assert sum(not r["failed_checks_buffered"] for r in rows.values()) == 14
    nominal = rows["tt_27c_3.30v"]
    assert nominal["select_b50_pct_buffered"] == "99.473"
    assert nominal["contact_b50_pp_v_buffered"] == "2.454"


def test_an_aborted_point_must_be_declared() -> None:
    directory = _control("bank_supply_buffered")
    inputs, digests = pvt_tables.load_inputs(directory)
    record, points = next(iter(inputs["aborted"].items()))
    rows = lambda aborted: bank_supply_pvt.rows(  # noqa: E731
        [record], digests, bench="bank_supply_buffered", aborted=aborted
    )
    assert {row["point"] for row in rows({record: points})}.isdisjoint(points)
    with pytest.raises(ValueError, match="did not complete|is incomplete"):
        rows(None)
    with pytest.raises(ValueError, match="did not complete|is incomplete"):
        rows({record: points[1:]})


def test_a_completed_point_cannot_be_declared_aborted() -> None:
    directory = _control("bank_supply_buffered")
    inputs, digests = pvt_tables.load_inputs(directory)
    record, points = next(iter(inputs["aborted"].items()))
    bundle = SIM_DIR / "benches/rf_sub/bank_supply_buffered/corners" / record
    completed = sorted({log.stem for log in bundle.glob("*.log")} - set(points))[0]
    with pytest.raises(ValueError, match="does not show an aborted simulation"):
        bank_supply_pvt.rows(
            [record],
            digests,
            bench="bank_supply_buffered",
            aborted={record: [*points, completed]},
        )
    with pytest.raises(ValueError, match="outside the campaign"):
        bank_supply_pvt.rows(
            [record], digests, bench="bank_supply_buffered", aborted={"other": points}
        )
    with pytest.raises(ValueError, match="not a submitted unit"):
        bank_supply_pvt.rows(
            [record],
            digests,
            bench="bank_supply_buffered",
            aborted={record: [*points, "zz_27c_3.30v"]},
        )


@pytest.mark.parametrize(("bench", "control"), CONTROL_PAIRS)
def test_a_control_is_the_reference_with_its_declared_change(
    tmp_path: Path, bench: str, control: str
) -> None:
    _freeze(tmp_path, "bank_supply", None)
    _freeze(tmp_path, bench, control)
    bank_supply_pvt.check_control_pair(tmp_path, "r", "r", bench)


@pytest.mark.parametrize(
    ("bench", "control"),
    [
        ("bank_supply_clamped", None),
        ("bank_supply_clamped", "clamped"),  # the 2.5 ps clamp: other options
        ("bank_supply_clamped", "buffered-select"),
        ("bank_supply_buffered", None),
        ("bank_supply_buffered", "clamped-5p"),
        ("bank_supply_buffered", "shared-clock"),
    ],
)
def test_a_control_name_cannot_hide_another_circuit(
    tmp_path: Path, bench: str, control: str | None
) -> None:
    _freeze(tmp_path, "bank_supply", None)
    _freeze(tmp_path, bench, control)
    with pytest.raises(ValueError, match="only its declared change"):
        bank_supply_pvt.check_control_pair(tmp_path, "r", "r", bench)


@pytest.mark.parametrize(("bench", "control"), CONTROL_PAIRS)
def test_a_control_with_a_relaxed_limit_is_refused(
    tmp_path: Path, bench: str, control: str
) -> None:
    _freeze(tmp_path, "bank_supply", None)
    manifest = _freeze(tmp_path, bench, control)
    _edit_json(manifest, lambda m: m["checks"].update(selected_pair_frac={"min": 0.9}))
    with pytest.raises(ValueError, match="only its declared change"):
        bank_supply_pvt.check_control_pair(tmp_path, "r", "r", bench)


def test_an_unknown_control_bench_is_refused(tmp_path: Path) -> None:
    _freeze(tmp_path, "bank_supply", None)
    _freeze(tmp_path, "bank_supply_fine", "fine")
    with pytest.raises(ValueError, match="not a control bench"):
        bank_supply_pvt.check_control_pair(tmp_path, "r", "r", "bank_supply_fine")
