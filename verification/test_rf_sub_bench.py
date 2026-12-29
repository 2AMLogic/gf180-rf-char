# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the rf_sub benches, without a simulation grid: the
committed testbenches are what `render.py` produces, each loads as a harness
testbench, carries its on-die reference, and names only devices and nodes its
netlist defines; every PVT deck composes self-contained."""

from __future__ import annotations

import json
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
from harness import cli, runner, testbench, toolchain  # noqa: E402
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
    assert "Execution" not in tb.evidence.extra
    assert tb.evidence.fleet is None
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
    tb = testbench.load(BENCH_DIR / "supply")
    for copy in on:
        freq, route_victim = copy[1:].split("_", 1)
        assert f"drive_swing_frac_{route_victim}_{freq}" in tb.checks


def test_isolated_supply_evidence_identifies_the_as_built_ties() -> None:
    tb = testbench.load(BENCH_DIR / "supply")
    fragment = tb.captured_netlist().decode()
    assert "Rpw pw gnd {r_pw}" in fragment
    assert "Rdnw vwell dnw {r_dnw}" in fragment
    bias = tb.evidence.extra["Isolated victim bias"]
    assert (
        "LVPWELL to victim return" in bias and "deep n-well to decoupled V_DD" in bias
    )
    assert "DR-0004" in bias and "as-built" in tb.claim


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


@pytest.fixture
def local_pdk():
    if shutil.which("ngspice") is None:
        pytest.skip("ngspice is not on this runner")
    try:
        return find_pdk(SIM)
    except (PdkNotFound, PdkConfigError) as exc:
        pytest.skip(str(exc))


@pytest.mark.parametrize("experiment", render.EXPERIMENTS)
def test_shared_harness_corner_selection_loads_every_model(
    experiment: str, tmp_path: Path, local_pdk
) -> None:
    """`harness.cli run` takes its corners from the manifest; an `op` of the
    whole netlist fails unless those sections define every device (diodes too)."""
    tb = testbench.load(BENCH_DIR / experiment)
    tb = replace(tb, analyses=("op",), measure={"rail": "v(vdd)"}, checks={})
    point = PvtPoint(resolve_corners(tb.corners)[0], 27.0, 3.3)
    result = runner.run_point(tb, local_pdk, point, tmp_path, timeout_s=600)
    assert result.status == "ok", result.message


@pytest.fixture
def local_bench_dir(tmp_path: Path, local_pdk, monkeypatch) -> Path:
    if shutil.which("klt") is None:
        pytest.skip("klt is not on this runner")
    monkeypatch.setattr(bench, "HERE", tmp_path)
    return tmp_path


def test_disabled_supply_copy_fails_its_own_swing_check(
    local_bench_dir: Path, monkeypatch, capsys
) -> None:
    # Keep all four loaded on/off pairs, at one frequency. Stop just one
    # buffer while the clock and the shared baseline's rail still switch.
    monkeypatch.setattr(render, "FREQS_MHZ", (200,))
    files = render.render("supply")
    driven = "adrv_s200_sep_iso_on clk200 "
    assert driven in files["rf_sub.spice"]
    files["rf_sub.spice"] = files["rf_sub.spice"].replace(
        driven, "adrv_s200_sep_iso_on low "
    )
    dest = local_bench_dir / "supply" / "testbench"
    dest.mkdir(parents=True)
    for name, contents in files.items():
        (dest / name).write_text(contents)
    assert bench.main(["run-local", "supply", "--point", "tt:27:3.3"]) == 1
    failures = [
        s for s in capsys.readouterr().err.splitlines() if s.startswith("FAIL:")
    ]
    assert len(failures) == 1
    assert "drive_swing_frac_sep_iso_200 min=" in failures[0]


@pytest.mark.parametrize("ratio, status", [(0.5, 1), (1.0, 0)])
def test_local_calibration_verdict_agrees_with_record(
    local_bench_dir: Path, capsys, ratio: float, status: int
) -> None:
    # Inject a known ratio into the real detector check, independent of any
    # future calibrator redesign. Both local transports grade the same input.
    experiment = local_bench_dir / "detector"
    dest = experiment / "testbench"
    shutil.copytree(BENCH_DIR / "detector" / "testbench", dest)
    manifest = json.loads((dest / "tb.json").read_text())
    key = "cal_ratio_100_3"
    manifest.update(
        analyses=["op"],
        measure={key: str(ratio)},
        checks={key: manifest["checks"][key]},
        temperatures_c=[27],
        supply_tolerance=0,
        corners=["tt"],
    )
    (dest / "tb.json").write_text(json.dumps(manifest))
    assert bench.main(["run-local", "detector", "--point", "tt:27:3.3"]) == status
    local = capsys.readouterr()
    assert "backend=local" in local.out
    args = ["run", str(experiment), "--backend", "local", "--num-threads", "1"]
    assert cli.main([*args, "--subset-reason", "regression fixture"]) == status
    diagnostic = "FAIL: cal_ratio_100_3 min=0.9 (got 0.5)"
    assert (diagnostic in local.err) == (status == 1)
    assert (diagnostic in capsys.readouterr().err) == (status == 1)
    [record] = (experiment / "records").glob("*.md")
    markdown = record.read_text()
    assert f"**Status**: {'fail' if status else 'pass'}" in markdown
    assert "**Execution**: local ngspice" in markdown
    assert "batch fleet" not in markdown and "**Fleet**" not in markdown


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
        assert written[0]["job_ids"] == ["job-1"]
