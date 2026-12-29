# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the rf_sub benches, without a simulation grid: the
committed testbenches are what `render.py` produces, each loads as a harness
testbench, carries its on-die reference, and names only devices and nodes its
netlist defines; every PVT deck composes self-contained."""

from __future__ import annotations

import re
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "sim"
BENCH_DIR = SIM / "benches" / "rf_sub"
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

from benches.rf_sub import bench, render  # noqa: E402
from harness import runner, testbench, toolchain  # noqa: E402
from harness.corners import PvtPoint, resolve_corners  # noqa: E402
from harness.pdk import PdkConfigError, PdkNotFound, find_pdk  # noqa: E402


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
    assert on == off and len(on) == 4 * len(render.FREQS_MHZ)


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


@pytest.mark.parametrize("experiment", render.EXPERIMENTS)
def test_shared_harness_corner_selection_loads_every_model(
    experiment: str, tmp_path: Path
) -> None:
    """`harness.cli run` takes its corners from the manifest; an `op` of the
    whole netlist fails unless those sections define every device (diodes too)."""
    if shutil.which("ngspice") is None:
        pytest.skip("ngspice is not on this runner")
    try:
        pdk = find_pdk(SIM)
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(str(exc))
    tb = testbench.load(BENCH_DIR / experiment)
    tb = replace(tb, analyses=("op",), measure={"rail": "v(vdd)"}, checks={})
    point = PvtPoint(resolve_corners(tb.corners)[0], 27.0, 3.3)
    result = runner.run_point(tb, pdk, point, tmp_path, timeout_s=600)
    assert result.status == "ok", result.message


def _fleet_run(pdk_stamp: str) -> SimpleNamespace:
    """What `bench.record` reads of a collected run."""
    job = {"job_id": "job-1", "worker_environment": {"pdk": {"stamp_text": pdk_stamp}}}
    report = {
        "backend": "batch",
        "environment": {"engine_version": "47", "remote": job},
    }
    return SimpleNamespace(report=report)


@pytest.mark.parametrize(
    "stamp_matches, status, expected",
    [(False, "pass", None), (True, "fail", 1), (True, "pass", 0)],
)
def test_record_checks_the_worker_and_reports_a_failed_grid(
    monkeypatch: pytest.MonkeyPatch,
    stamp_matches: bool,
    status: str,
    expected: int | None,
) -> None:
    pinned = toolchain.load_pins(SIM)["pdk_version"]
    tb = testbench.load(BENCH_DIR / "detector")
    pdk = SimpleNamespace(version=pinned)
    run = _fleet_run(pinned if stamp_matches else "open_pdks 0000000")
    written = []

    def fake_record(run, tb, pdk, points, *, repo_root):
        written.append(tb.evidence.fleet)
        return {"record_id": "r", "status": status}

    monkeypatch.setattr(bench.fleet, "read_report", lambda r: r)
    monkeypatch.setattr(bench.fleet, "request_sha256", lambda r: "0" * 64)
    monkeypatch.setattr(bench.kd, "record", fake_record)
    if expected is None:
        with pytest.raises(bench.fleet.FleetError, match="worker PDK stamp"):
            bench.record(run, tb, pdk, [])
        assert not written
    else:
        assert bench.record(run, tb, pdk, []) == expected
        assert written[0]["worker_pdk_stamp"] == pinned
