# SPDX-License-Identifier: Apache-2.0
"""The RF-SUB handoff-phase tables rebuild from their pinned logs."""

import csv
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SIM_DIR = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM_DIR))

from benches import pvt_tables  # noqa: E402
from benches.rf_sub import bank_handoff, bank_handoff_pvt  # noqa: E402

PVT = SIM_DIR / "benches/rf_sub/pvt"
CAMPAIGNS = sorted(path.parent for path in PVT.glob("*/handoff.csv"))
FINER_MATRIX = PVT / "20270101-d7b1471"

LIMITS = {
    f"selected_{name}_frac": {"min": 0.95} for name in ("min", "dummy", "pair")
}


def bank_tb(**changes):
    return SimpleNamespace(
        analyses=list(bank_handoff_pvt.HANDOFF_CARDS), checks={**LIMITS, **changes}
    )


def bank_log(at_ns: float = 386.0) -> str:
    """The logged times the location is read from: a 2.5 ns raw period, so the
    handoff falls at 385 ns, a fifth of a period after a raw edge."""
    return "\n".join(
        [
            "lead                =  2.00000e-08 targ=  1.21000e-07 trig=  1.01000e-07",
            f"select_min          =  9.40000e-01 at=  {at_ns * 1e-9:.5e}",
            "start_dummy         =  1.37000e-07",
            "stop_dummy          =  2.97000e-07",
            "select_dummy        =  9.85000e-01 at=  2.00000e-07",
            "start_pair          =  4.46000e-07",
            "select_pair         =  9.55000e-01 at=  5.00000e-07",
            "",
        ]
    )


def levels(lowest=0.94, dummy=0.985, pair=0.955) -> dict:
    return {
        "selected_min_frac": lowest,
        "selected_dummy_frac": dummy,
        "selected_pair_frac": pair,
    }


@pytest.mark.parametrize(
    ("at_ns", "segment"),
    [(120.0, "startup"), (200.0, "dummy"), (386.0, "handoff"), (401.0, "b50")],
)
def test_the_minimum_is_placed_by_its_time_after_the_handoff(at_ns, segment):
    found = bank_handoff_pvt.location(bank_log(at_ns), levels(), bank_tb())
    assert found["segment"] == segment
    assert found["handoff_ns"] == pytest.approx(385.0)
    assert found["min_after_handoff_ns"] == pytest.approx(at_ns - 385.0)
    # 385 ns is 99.2 periods after the first edge of the dummy window.
    assert found["handoff_phase"] == pytest.approx(0.2)


@pytest.mark.parametrize(
    ("measured", "fails", "below"),
    [
        # Passing windows and a deeper one-off minimum: only the handoff fails.
        ({"lowest": 0.94, "pair": 0.955}, "handoff", 1.5),
        # The B50 window itself misses the limit, whatever the handoff does.
        ({"lowest": 0.94, "pair": 0.945}, "b50", 0.5),
        ({"lowest": 0.94, "dummy": 0.94}, "dummy", 0.0),
        ({"lowest": 0.955}, "", 0.0),
    ],
)
def test_a_failure_is_attributed_to_a_window_before_the_handoff(measured, fails, below):
    found = bank_handoff_pvt.location(bank_log(), levels(**measured), bank_tb())
    assert found["select_fails"] == fails
    assert found["below_windows_pp"] == pytest.approx(below)


def test_a_log_without_its_window_times_is_refused():
    text = bank_log().replace("stop_dummy", "stop_other")
    with pytest.raises(ValueError, match="log lacks"):
        bank_handoff_pvt.location(text, levels(), bank_tb())


def test_a_manifest_that_sizes_its_handoff_differently_is_refused():
    tb = bank_tb()
    tb.analyses[0] = "let span = 64*lead/8"
    with pytest.raises(ValueError, match="does not size its handoff"):
        bank_handoff_pvt.location(bank_log(), levels(), tb)


def test_unequal_select_limits_are_refused():
    with pytest.raises(ValueError, match="limits differ"):
        bank_handoff_pvt.location(
            bank_log(), levels(), bank_tb(selected_pair_frac={"min": 0.9})
        )


def test_a_handoff_record_of_another_circuit_or_code_is_refused():
    run = {"netlist_sha256": "a", "values": {"held_code": 189.0}}
    bank_handoff_pvt.check_against_reference(
        "p", run, {"netlist_sha256": "a", "code": 189.0}
    )
    with pytest.raises(ValueError, match="circuit differs"):
        bank_handoff_pvt.check_against_reference(
            "p", run, {"netlist_sha256": "b", "code": 189.0}
        )
    with pytest.raises(ValueError, match="held code differs"):
        bank_handoff_pvt.check_against_reference(
            "p", run, {"netlist_sha256": "a", "code": 190.0}
        )


def test_every_matrix_point_is_located_at_both_settings():
    rows = bank_handoff_pvt.location_rows(bank_handoff_pvt.reference_runs(FINER_MATRIX))
    assert [row["point"] for row in rows] == sorted(
        f"{process}_{temp}c_{supply}v"
        for process in pvt_tables.PROCESS
        for temp in pvt_tables.TEMPS
        for supply in pvt_tables.SUPPLIES
    )
    # Every point that misses the select limit is attributed, and no other is.
    with (FINER_MATRIX / "bank_supply_fine.csv").open(newline="") as handle:
        failing = {
            row["point"]
            for row in csv.DictReader(handle)
            if "selected_min_frac" in row["failed_checks"].split()
        }
    assert {row["point"] for row in rows if row["select_fails_fine"]} == failing
    # The table's minimum is the one the campaign table already reports.
    with (FINER_MATRIX / "solver.csv").open(newline="") as handle:
        for row, known in zip(rows, csv.DictReader(handle), strict=True):
            assert row["point"] == known["point"]
            assert row["select_min_pct"] == known["select_min_pct"]
            assert row["select_min_pct_fine"] == known["select_min_pct_fine"]


@pytest.mark.parametrize("directory", CAMPAIGNS, ids=lambda p: p.name)
def test_tables_rebuild_from_the_recorded_logs(directory: Path) -> None:
    for name, expected in bank_handoff_pvt.tables(directory).items():
        with (directory / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == expected
