# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the rf_sub benches, without a simulation grid: the
committed testbenches are what `render.py` produces, each loads as a harness
testbench, carries its on-die reference, and names only devices and nodes its
netlist defines; every PVT deck composes self-contained."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "sim"
BENCH_DIR = SIM / "benches" / "rf_sub"
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

from benches.rf_sub import bench, render  # noqa: E402
from harness import testbench  # noqa: E402


@pytest.mark.parametrize("experiment", render.EXPERIMENTS)
def test_committed_testbench_is_current(experiment: str) -> None:
    for name, text in render.render(experiment).items():
        assert (BENCH_DIR / experiment / "testbench" / name).read_text() == text, name


@pytest.mark.parametrize("experiment", render.EXPERIMENTS)
def test_testbench_carries_reference_and_names_only_netlist_items(
    experiment: str,
) -> None:
    tb = testbench.load(BENCH_DIR / experiment)
    assert tb.evidence.structure_id == "RF-SUB"
    assert "aggressor-off baseline" in tb.evidence.on_die_reference
    fragment = tb.captured_netlist().decode()
    words = {w.lower() for w in re.findall(r"[A-Za-z_]\w*", fragment)}
    text = " ".join([*tb.analyses, *tb.measure.values()])
    for _kind, name in re.findall(r"\b([vi])\(\s*([A-Za-z_]\w*)\s*\)", text):
        assert name.lower() in words, name
    assert set(tb.checks) <= set(tb.measure)


def test_every_supply_copy_has_its_aggressor_off_twin() -> None:
    fragment = (BENCH_DIR / "supply" / "testbench" / "rf_sub.spice").read_text()
    on = set(re.findall(r"^Vbus_(s\d+_\w+)_on ", fragment, re.M))
    off = set(re.findall(r"^Vbus_(s\d+_\w+)_off ", fragment, re.M))
    assert on == off and len(on) == 2 * len(render.FREQS_MHZ)


@pytest.mark.parametrize("experiment", render.EXPERIMENTS)
def test_grid_composes_and_fits_the_fleet_job_ceiling(experiment: str) -> None:
    try:
        _tb, _pdk, units = bench.plan(experiment)
    except Exception as exc:  # the PDK is not on this runner
        if "not found" not in str(exc):
            raise
        pytest.skip(str(exc))
    assert len(units) == 5 * 3 * 3
    assert len(units) * bench.TIMEOUT_S + 120 <= 3600
    assert all('.include "/' not in u.deck for u in units)
