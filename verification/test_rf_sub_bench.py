# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the rf_sub benches, without a simulation grid: the
committed testbenches are what `render.py` produces, each loads as a harness
testbench, carries its on-die reference, and names only devices and nodes its
netlist defines; every PVT deck composes self-contained."""

from __future__ import annotations

import csv
import json
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
from itertools import product
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "sim"
BENCH_DIR = SIM / "benches" / "rf_sub"
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

from benches.rf_sub import bench, pvt, render  # noqa: E402
from harness import cli, runner, testbench, toolchain  # noqa: E402
from harness import report as report_mod  # noqa: E402
from harness.corners import (  # noqa: E402
    CORNERS,
    PvtPoint,
    build_grid,
    resolve_corners,
    sabotage,
    supply_points,
    with_families,
)
from harness.pdk import Pdk, PdkConfigError, PdkNotFound, find_pdk  # noqa: E402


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
        contact = f"contact_min_v_{route_victim}_{freq}"
        assert tb.measure[contact] == f"vecmin(v(ag_{copy}_on)-v(vss_{copy}_on))"
        assert tb.checks[contact]["min"] > 0
        for state in ("on", "off"):
            key = f"victim_i_{state}_{route_victim}_{freq}"
            assert f"q_{copy}_{state}" in tb.measure[key]
            assert tb.checks[key] == {"min": render.MIN_VICTIM_CURRENT_A}
        assert f"sup_di_{route_victim}_{freq}" not in tb.checks
        below = f"below_res_{route_victim}_{freq}"
        shift = tb.measure[f"sup_di_{route_victim}_{freq}"]
        assert tb.measure[below] == f"abs({shift}) le {render.I_RES_A:g}"
        assert below not in tb.checks


@pytest.mark.parametrize("experiment", render.EXPERIMENTS)
def test_new_records_identify_the_standalone_calibrator_divider(experiment: str) -> None:
    notes = " ".join(testbench.load(BENCH_DIR / experiment).evidence.notes)
    assert "standalone rf_sub layout includes the 38:2 calibrator divider" in notes
    assert "MVP macro omits the divider" in notes
    netlist = testbench.load(BENCH_DIR / experiment).captured_netlist().decode()
    assert "Xrtop adrv cdiv victim_return ppolyf_u_1k r_length=38u" in netlist
    assert "Xrbot cdiv victim_return victim_return ppolyf_u_1k r_length=2u" in netlist


def test_supply_victims_are_driven_by_their_own_aggressor() -> None:
    """As on die: the divider's current must be inside the measured shift."""
    netlist = testbench.load(BENCH_DIR / "supply").captured_netlist().decode()
    victims = re.findall(r"^Xs(\S+) vc_\S+ bus_\S+ (\S+) (\S+) ", netlist, re.M)
    assert len(victims) == 24
    for tag, drive, cal in victims:
        assert drive == f"adrv_s{tag}"
        assert cal == "caloff"


def test_detector_solver_comparison_matches_the_archived_corner() -> None:
    detector = BENCH_DIR / "detector"
    corner = "fs_-40c_2.97v"
    archive = detector / "corners" / "20261230-085846-5eb129d"
    deck = (archive / f"{corner}.spice").read_text()
    name = "cal_ratio_500_4"
    grid = runner.parse_measurements((archive / f"{corner}.log").read_text())[name]
    frozen = json.loads((archive / "frozen" / "tb.json").read_text())
    margin = frozen["checks"][name]["max"] - grid
    notes = " ".join(testbench.load(detector).evidence.notes)
    readme = (BENCH_DIR / "README.md").read_text()
    with (detector / "solver-check" / f"{corner}.csv").open() as measurements:
        rows = list(csv.DictReader(measurements))
    assert [(row["step_ps"], row["reltol"]) for row in rows] == [
        ("20", "1e-5"),
        ("5", "1e-6"),
        ("2", "1e-6"),
    ]
    assert float(rows[0][name]) == grid
    for row in rows:
        step = row["step_ps"] + "p"
        replay = deck.replace(
            "tran 20p 120n $tstart 20p", f"tran {step} 120n $tstart {step}"
        ).replace(".options reltol=1e-5", ".options reltol=" + row["reltol"])
        assert sha256(replay.encode()).hexdigest() == row["deck_sha256"]
        ratio = float(row[name])
        gain_ratio = float(row["cal_gain_500"]) / float(row["gain_500_4"])
        assert ratio == pytest.approx(gain_ratio, rel=1e-10)  # Printed precision.
        assert f"{ratio:.8f}" in notes and f"{ratio:.8f}" in readme
    movement = max(abs(float(row[name]) - grid) for row in rows)
    assert movement < margin
    for value in (movement, margin):
        assert f"{value:.8f}" in notes and f"{value:.8f}" in readme


def test_supply_record_states_its_solver_sensitivity() -> None:
    # Notes reach the evidence record; the README does not.
    notes = " ".join(testbench.load(BENCH_DIR / "supply").evidence.notes)
    for stated in (
        "19.99 nA",
        "7.25 nA",
        "5 ps trapezoidal",
        "2 ps Gear",
        "-0.82 nA to -12.15 nA",
        "numerically unresolved at 10 nA",
        "only to the solver settings used for that run",
    ):
        assert stated in notes


def test_readme_swing_range_matches_the_reported_supply_grid() -> None:
    readme = (BENCH_DIR / "README.md").read_text()
    record = re.search(
        r"^\| `supply` \| .*?\(supply/records/([\w-]+)\.md\)", readme, re.M
    )
    assert record, "missing supply record in the PVT results table"
    archive = BENCH_DIR / "supply" / "corners" / record[1]
    swings = [
        value
        for log in archive.glob("*.log")
        for name, value in runner.parse_measurements(log.read_text()).items()
        if name.startswith("drive_swing_frac_")
    ]
    assert len(swings) == 45 * 12
    assert f"{min(swings):.4f}–{max(swings):.4f}" in readme


@pytest.mark.parametrize(
    "shift_a, flag", [(5e-9, 1), (-5e-9, 1), (2.87e-7, 0), (-1.5e-8, 0)]
)
def test_below_resolution_flag_uses_the_shift_magnitude(
    shift_a: float, flag: int, tmp_path: Path, local_pdk
) -> None:
    tb = testbench.load(BENCH_DIR / "supply")
    name = "below_res_shr_500"
    tb = replace(
        tb,
        analyses=(
            "op",
            "let twin = 1",
            f"let q_s500_shr_on = {-shift_a}",
            "let q_s500_shr_off = 0",
        ),
        measure={name: tb.measure[name]},
        checks={},
    )
    corners = with_families(resolve_corners(tb.corners), tb.model_families)
    point = PvtPoint(corners[0], 27.0, 3.3)
    result = runner.run_point(tb, local_pdk, point, tmp_path, timeout_s=600)
    assert result.status == "ok", result.message
    assert result.measurements[name] == flag


def test_isolated_supply_evidence_identifies_the_as_built_ties() -> None:
    tb = testbench.load(BENCH_DIR / "supply")
    fragment = tb.captured_netlist().decode()
    assert "Rpw pw victim_return {r_pw}" in fragment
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


def test_batch_plan_uses_the_manifest_axes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(bench, "HERE", tmp_path)
    monkeypatch.setattr(bench.kd, "resolve_pdk", lambda: None)
    monkeypatch.setattr(bench.fleet, "portable_deck", lambda *_: "* fixture")
    dest = tmp_path / "supply" / "testbench"
    shutil.copytree(BENCH_DIR / "supply" / "testbench", dest)
    manifest_path = dest / "tb.json"
    manifest = json.loads(manifest_path.read_text())
    manifest.update(
        corners=["tt"], temperatures_c=[42], nominal_supply_v=3.1, supply_tolerance=0
    )
    manifest_path.write_text(json.dumps(manifest))

    _, _, units = bench.plan("supply")
    assert [unit.point.corner_id for unit in units] == ["tt_42c_3.10v"]


@pytest.mark.parametrize("action", ("submit", "status", "attach", "record"))
def test_batch_actions_reject_point_before_planning(action, monkeypatch, capsys) -> None:
    def unexpected_plan(*_):
        pytest.fail("a batch action with --point must stop before planning")

    monkeypatch.setattr(bench, "plan", unexpected_plan)
    with pytest.raises(SystemExit) as exc:
        bench.main([action, "supply", "--point", "tt:27:3.3"])
    assert exc.value.code == 2
    assert "--point is only supported by run-local" in capsys.readouterr().err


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
    analyses = ("listing e", "op") if experiment == "supply" else ("op",)
    tb = replace(tb, analyses=analyses, measure={"rail": "v(vdd)"}, checks={})
    corners = with_families(resolve_corners(tb.corners), tb.model_families)
    point = PvtPoint(corners[0], 27.0, 3.3)
    result = runner.run_point(tb, local_pdk, point, tmp_path, timeout_s=600)
    assert result.status == "ok", result.message
    if experiment == "supply":
        assert result.log_path is not None
        _check_expanded_victim_returns(result.log_path.read_text())


def _check_expanded_victim_returns(log: str) -> None:
    """ngspice aliases a formal pin named gnd to node 0 even inside a subcircuit."""
    devices = {}
    for line in log.splitlines():
        if match := re.match(r"\s*\d+\s*:\s+([mdrc]\.xs\S+)\s+(.+)", line):
            devices[match[1]] = match[2].split()

    for freq, route, victim, state in product(
        render.FREQS_MHZ, ("shr", "sep"), ("", "_iso"), ("on", "off")
    ):
        tag = f"s{freq}_{route}{victim}_{state}"
        inst = f"x{tag}"
        ret = f"vss_{tag}" if route == "shr" else f"gnd_{tag}"
        for finger in (0, 1):
            detector = devices[f"m.{inst}.xmdet{finger}.m0"]
            assert detector[2:4] == [ret, ret], tag
            assert devices[f"m.{inst}.xmcal{finger}.m0"][3] == ret, tag
            assert devices[f"m.{inst}.xmsel{finger}.m0"][3] == ret, tag
        assert devices[f"c.{inst}.xrvb.c1"][1] == ret, tag
        if victim:
            bias = f"vdd_{tag}" if route == "shr" else f"vw_{tag}"
            assert devices[f"r.{inst}.rpw"][:2] == [f"{inst}.pw", ret]
            assert devices[f"r.{inst}.rdnw"][:2] == [bias, f"{inst}.dnw"]
            assert devices[f"d.{inst}.ddnw"][:2] == [ret, f"{inst}.dnw"]
        else:
            assert devices[f"d.{inst}.dn"][0] == ret, tag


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


def test_forward_biased_contact_fails_despite_full_buffer_swing(
    local_bench_dir: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(render, "FREQS_MHZ", (500,))
    files = render.render("supply")
    for state in ("on", "off"):
        tag = f"s500_shr_{state}"
        resistor = f"Xrag_{tag} ag_{tag} vdd_{tag} "
        assert resistor in files["rf_sub.spice"]
        files["rf_sub.spice"] = files["rf_sub.spice"].replace(
            resistor, f"Xrag_{tag} ag_{tag} vss_{tag} "
        )
    dest = local_bench_dir / "supply" / "testbench"
    dest.mkdir(parents=True)
    for name, contents in files.items():
        (dest / name).write_text(contents)

    assert bench.main(["run-local", "supply", "--point", "tt:27:3.3"]) == 1
    failures = [
        line
        for line in capsys.readouterr().err.splitlines()
        if line.startswith("FAIL:")
    ]
    assert len(failures) == 1
    assert "contact_min_v_shr_500 min=" in failures[0]


@pytest.mark.parametrize("state", ("on", "off"))
def test_disabled_supply_victim_fails_its_own_bus_current_check(
    local_bench_dir: Path, monkeypatch, capsys, state: str
) -> None:
    monkeypatch.setattr(render, "FREQS_MHZ", (500,))
    files = render.render("supply")
    tag = f"s500_shr_iso_{state}"
    victim = f"X{tag} vc_{tag} bus_{tag} adrv_{tag} caloff psel "
    assert victim in files["rf_sub.spice"]
    files["rf_sub.spice"] = files["rf_sub.spice"].replace(
        victim, victim.replace("psel ", "low ")
    )
    dest = local_bench_dir / "supply" / "testbench"
    dest.mkdir(parents=True)
    for name, contents in files.items():
        (dest / name).write_text(contents)

    assert bench.main(["run-local", "supply", "--point", "tt:27:3.3"]) == 1
    failures = [
        line for line in capsys.readouterr().err.splitlines() if line.startswith("FAIL:")
    ]
    assert len(failures) == 1
    assert f"victim_i_{state}_shr_iso_500 min=" in failures[0]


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
    assert "**Wall time**:" in markdown
    assert "**Summed unit durations**" not in markdown
    assert "**Execution**: local ngspice" in markdown
    assert "batch fleet" not in markdown and "**Fleet**" not in markdown


def _fleet_run(pdk_stamp: str) -> SimpleNamespace:
    """What `bench.record` reads of a collected run."""
    job = {"job_id": "job-1", "worker_environment": {"pdk": {"stamp_text": pdk_stamp}}}
    report = {
        "backend": "batch",
        "environment": {"engine_version": "47", "remote": job},
    }
    return SimpleNamespace(report=report, directory=Path("/nonexistent"))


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
    points = build_grid(
        resolve_corners(tb.corners),
        tb.temperatures_c,
        supply_points(tb.nominal_supply_v, tb.supply_tolerance),
    )
    written = []

    def fake_record(run, tb, pdk, points, *, repo_root, subset_reason):
        written.append(tb.evidence.fleet)
        return {"record_id": "r", "status": status}

    monkeypatch.setattr(bench.fleet, "read_report", lambda r: r)
    monkeypatch.setattr(bench.fleet, "request_sha256", lambda r: "0" * 64)
    monkeypatch.setattr(bench.kd, "record", fake_record)
    if expected is None:
        with pytest.raises(bench.fleet.FleetError, match="worker PDK stamp"):
            bench.record(run, tb, pdk, points)
        assert not written
    else:
        assert bench.record(run, tb, pdk, points) == expected
        assert written[0]["worker_pdk_stamp"] == pinned
        assert written[0]["job_ids"] == ["job-1"]


def _stub_fleet(
    tmp_path: Path,
    monkeypatch,
    ratio: float,
    *,
    evidence: dict | None = None,
    elapsed_seconds: int | str | None = None,
    **manifest_overrides,
) -> tuple[Path, str, list]:
    """A one-measurement detector bench whose fleet is a stub answering `ratio`.
    Returns the experiment directory, the check's name and the klt calls."""
    monkeypatch.setattr(bench, "HERE", tmp_path)
    monkeypatch.setattr(bench, "REPO_ROOT", tmp_path)
    experiment = tmp_path / "detector"
    dest = experiment / "testbench"
    shutil.copytree(BENCH_DIR / "detector" / "testbench", dest)
    manifest = json.loads((dest / "tb.json").read_text())
    key = "cal_ratio_100_3"
    manifest.update(
        analyses=["op"], measure={key: str(ratio)}, checks={key: manifest["checks"][key]}
    )
    manifest.update(manifest_overrides)
    if evidence:
        manifest["evidence"].update(evidence)
    (dest / "tb.json").write_text(json.dumps(manifest))

    pinned = toolchain.load_pins(SIM)["pdk_version"]
    (tmp_path / "SOURCES").write_text(pinned + "\n")
    pdk = Pdk("gf180", tmp_path, "gf180mcuD", "fixture", "model.spice")
    monkeypatch.setattr(bench.kd, "resolve_pdk", lambda: pdk)
    monkeypatch.setattr(bench.fleet, "portable_deck", lambda *_: "* fixture\n.end\n")
    job_ids = iter(("judge-fixture", "second-job"))

    calls = []

    def fake_klt(args, **_):
        calls.append(args)
        if "--submit-only" in args:
            return {"job_id": next(job_ids), "launched_at": "2026-12-29T00:00:00Z"}
        job_id = args[args.index("--attach") + 1]
        out = Path(args[args.index("-o") + 1])
        out.mkdir(exist_ok=True)
        log = out / "stdout"
        log.write_text(f"m_{key} = {ratio}\n")
        request = Path(args[0])
        entries = [
            {
                "id": unit["id"],
                "deck_sha256": sha256(
                    (request.parent / unit["deck"]).read_bytes()
                ).hexdigest(),
                "status": "pass",
                "stdout": log.name,
                "duration_s": 12.25,
            }
            for unit in json.loads(request.read_text())["decks"]
        ]
        report = _fleet_run(pinned).report
        remote = report["environment"]["remote"]
        remote["job_id"] = job_id
        if elapsed_seconds is not None:
            remote["elapsed_seconds"] = elapsed_seconds
        report.update(
            mode="decks", units=entries, status="pass", passed=len(entries), errored=0
        )
        Path(args[args.index("--report-out") + 1]).write_text(json.dumps(report))
        return report

    monkeypatch.setattr(bench.fleet, "_klt", fake_klt)
    return experiment, key, calls


@pytest.mark.parametrize(
    "elapsed_seconds, displayed",
    [(16, "16.0s"), ("16", "16.0s"), (None, "unavailable")],
)
def test_record_distinguishes_unit_durations_from_remote_elapsed_time(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    elapsed_seconds: int | str | None,
    displayed: str,
) -> None:
    experiment, _, _ = _stub_fleet(
        tmp_path, monkeypatch, 1.0,
        elapsed_seconds=elapsed_seconds,
        temperatures_c=[27],
        supply_tolerance=0,
        corners=["tt", "ff"],
    )
    assert bench.main(["submit", "detector", "--subset-reason", "two timing fixtures"]) == 0
    for action in ("attach", "record"):
        assert bench.main([action, "detector"]) == 0
    [record] = (experiment / "records").glob("*.md")
    markdown = record.read_text()
    assert "**Summed unit durations**: 24.5s" in markdown
    assert f"**Remote elapsed time**: {displayed}" in markdown
    assert "**Wall time**" not in markdown


@pytest.mark.parametrize("ratio, status", [(0.5, 1), (1.0, 0)])
def test_record_reuses_the_completed_job_across_concurrent_calls_and_retries(
    tmp_path: Path, monkeypatch, capsys, ratio: float, status: int
) -> None:
    # The claim quotes the default evidence base; only the header may move.
    claim = "compare against `sim/detector/`"
    experiment, _, _ = _stub_fleet(
        tmp_path, monkeypatch, ratio, evidence={"notes": claim}
    )
    assert bench.main(["submit", "detector"]) == bench.main(["attach", "detector"]) == 0
    capsys.readouterr()
    record_args = ["record", "detector", "--job-id", "judge-fixture"]
    ready = Barrier(2, timeout=10)

    def submit_record():
        ready.wait()
        return bench.main(record_args)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda _: submit_record(), range(2))) == [status, status]
    [record] = (experiment / "records").glob("*.md")
    [bundle] = (experiment / "corners").iterdir()
    assert bundle.name == record.stem
    markdown = record.read_text()
    assert (
        "Per-point raw simulator logs and composed decks, relative to "
        f"`detector/`: `corners/{record.stem}/`"
    ) in markdown
    assert claim in markdown
    verdict = "fail" if status else "pass"
    assert f"**Status**: {verdict}" in record.read_text()
    assert capsys.readouterr().out.splitlines() == [f"record {record.stem}: {verdict}"] * 2
    assert not (bundle / "INCOMPLETE").exists()

    # Simulate interruption between the Markdown publish and finalization.
    (bundle / "INCOMPLETE").touch()
    assert bench.main(record_args) == status
    assert not (bundle / "INCOMPLETE").exists()
    assert list((experiment / "records").glob("*.md")) == [record]
    assert list((experiment / "corners").iterdir()) == [bundle]

    # A distinct job with the same request may produce its own evidence.
    assert bench.main(["submit", "detector"]) == bench.main(["attach", "detector"]) == 0
    assert bench.main(["record", "detector"]) == status
    assert len(list((experiment / "records").glob("*.md"))) == 2


def test_record_preserves_markdown_published_after_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    experiment, _, _ = _stub_fleet(tmp_path, monkeypatch, 1.0)
    assert bench.main(["submit", "detector"]) == bench.main(["attach", "detector"]) == 0
    snapshot = report_mod.write_netlist_snapshot

    def publish_after_snapshot(tb, experiment_dir, record_id):
        path = snapshot(tb, experiment_dir, record_id)
        report_mod.write_record(
            {"record_id": record_id}, experiment_dir, markdown="other record"
        )
        return path

    monkeypatch.setattr(report_mod, "write_netlist_snapshot", publish_after_snapshot)
    with pytest.raises(report_mod.RecordExists):
        bench.main(["record", "detector"])

    [record] = (experiment / "records").glob("*.md")
    assert record.read_text() == "other record"
    assert (experiment / "corners" / record.stem / "INCOMPLETE").is_file()


def test_family_runner_rejects_seeded_campaign_before_submit_or_record(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    campaign = {
        "n": 4,
        "controls": 2,
        "seed": 1,
        "vary": "mismatch",
        "convention": "four mismatch samples and two controls",
    }
    experiment, _, calls = _stub_fleet(
        tmp_path,
        monkeypatch,
        1.0,
        temperatures_c=[27],
        supply_tolerance=0,
        corners=["tt"],
        evidence={"monte_carlo": campaign},
    )
    for action in ("submit", "record"):
        assert bench.main([action, "detector", "--subset-reason", "bring-up"]) == 2
        assert "evidence.monte_carlo" in capsys.readouterr().err
    assert not calls
    assert not (experiment / "records").exists()


def test_successful_characterization_returns_zero(tmp_path: Path, monkeypatch) -> None:
    experiment, _, _ = _stub_fleet(
        tmp_path,
        monkeypatch,
        1.0,
        temperatures_c=[27],
        supply_tolerance=0,
        corners=["tt"],
        evidence={"record_kind": "characterization", "data_provenance": "simulated"},
    )
    assert bench.main(["submit", "detector", "--subset-reason", "bring-up"]) == 0
    assert bench.main(["attach", "detector"]) == 0
    assert bench.main(["record", "detector"]) == 0
    [record] = (experiment / "records").glob("*.md")
    assert "**Status**: characterized" in record.read_text()


def test_subset_matrix_needs_a_justification_that_the_record_keeps(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    experiment, _, calls = _stub_fleet(
        tmp_path, monkeypatch, 1.0, temperatures_c=[27], supply_tolerance=0, corners=["tt"]
    )
    assert bench.main(["submit", "detector"]) == 2
    assert "subset of the mandated PVT matrix" in capsys.readouterr().err
    assert not calls

    reason = "bring-up: one point"
    assert bench.main(["submit", "detector", "--subset-reason", reason]) == 0
    assert bench.main(["attach", "detector"]) == 0
    assert bench.main(["record", "detector"]) == 0
    [record] = (experiment / "records").glob("*.md")
    assert f"Justification: {reason}" in record.read_text()


def test_recorder_refuses_an_unjustified_subset(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    # A job whose kept justification is gone publishes nothing without one.
    experiment, _, _ = _stub_fleet(
        tmp_path, monkeypatch, 1.0, temperatures_c=[27], supply_tolerance=0, corners=["tt"]
    )
    assert bench.main(["submit", "detector", "--subset-reason", "bring-up"]) == 0
    assert bench.main(["attach", "detector"]) == 0
    [kept] = experiment.glob(f"_build/fleet/jobs/*/{bench.SUBSET_REASON}")
    kept.unlink()
    assert bench.main(["record", "detector"]) == 2
    assert not (experiment / "records").exists()
    assert not (experiment / "corners").exists()


def test_concurrent_local_probes_keep_their_own_request(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(bench, "HERE", tmp_path)
    shutil.copytree(
        BENCH_DIR / "detector" / "testbench", tmp_path / "detector" / "testbench"
    )
    pdk = Pdk("gf180", tmp_path, "gf180mcuD", "fixture", "model.spice")
    monkeypatch.setattr(bench.kd, "resolve_pdk", lambda: pdk)
    monkeypatch.setattr(bench.fleet, "portable_deck", lambda *_: "* fixture\n.end\n")
    seen: dict[str, bytes] = {}

    def fake_run_local(run, pdk, **_):
        before = run.request.read_bytes()
        if not seen:
            seen["first"] = before
            # A second probe of the same experiment starts and finishes here.
            assert bench.main(["run-local", "detector", "--point", "ff:27:3.3"]) == 2
            assert run.request.read_bytes() == before
        raise bench.fleet.FleetError("stop after the request")

    monkeypatch.setattr(bench.fleet, "run_local", fake_run_local)
    assert bench.main(["run-local", "detector", "--point", "tt:27:3.3"]) == 2
    assert seen
    assert len(list((tmp_path / "detector" / "_build").glob("local-*"))) == 2


def test_diode_models_are_opt_in() -> None:
    # Adding a section to the shared bundles changes every bench's deck bytes,
    # and a pending fleet job then refuses to attach.
    deck = (
        SIM
        / "benches/rf_infra/bus_leakage/corners/20261208-025429-b9faf19"
        / "ff_-40c_2.97v.spice"
    ).read_text()
    sections = tuple(
        line.split()[-1] for line in deck.splitlines() if line.startswith(".lib ")
    )
    assert CORNERS["ff"].sections == sections
    ff = resolve_corners(["ff"])
    assert with_families(ff, ("diode",))[0].sections == (*sections, "diode_ff")
    [pinned] = sabotage(with_families(ff, ("diode",)), ("diode",))
    assert pinned.sections == with_families([CORNERS["tt"]], ("diode",))[0].sections
    for experiment in render.EXPERIMENTS:
        assert testbench.load(BENCH_DIR / experiment).model_families == ("diode",)


@pytest.mark.parametrize("fixed_bias, status", [(False, 0), (True, 1)])
def test_current_set_bias_keeps_cold_slow_calibration_in_band(
    local_bench_dir: Path, monkeypatch, capsys, fixed_bias: bool, status: int
) -> None:
    """ss, -40 C is where a fixed 0.7 V gate bias starved the detector."""
    monkeypatch.setattr(render, "FREQS_MHZ", (500,))
    files = render.render("detector")
    if fixed_bias:
        buffered = "Ebias vbias 0 vrep 0 1\n"
        assert buffered in files["rf_sub.spice"]
        files["rf_sub.spice"] = files["rf_sub.spice"].replace(
            buffered, "Vbias vbias 0 0.7\n"
        )
    dest = local_bench_dir / "detector" / "testbench"
    dest.mkdir(parents=True)
    for name, contents in files.items():
        (dest / name).write_text(contents)

    assert bench.main(["run-local", "detector", "--point", "ss:-40:3.3"]) == status
    failed = [
        line.split()[1]
        for line in capsys.readouterr().err.splitlines()
        if line.startswith("FAIL:")
    ]
    assert failed == (["cal_ratio_500_4"] if fixed_bias else [])


@pytest.mark.parametrize("experiment", ("bias", "held_gain", "bank_supply"))
def test_slow_standalone_benches_are_submitted_in_slices(
    experiment: str, monkeypatch, capsys
) -> None:
    """A slice is one process and temperature, and fits the fleet job ceiling."""
    assert 3 * bench.SLICED_TIMEOUT_S[experiment] + 120 <= 3600

    def unexpected_plan(*_):
        pytest.fail("a sliced bench without --slice must stop before planning")

    monkeypatch.setattr(bench, "plan", unexpected_plan)
    with pytest.raises(SystemExit) as exc:
        bench.main(["submit", experiment])
    assert exc.value.code == 2
    assert "require --slice" in capsys.readouterr().err


def test_short_held_gain_slices_keep_the_three_supplies(
    monkeypatch, capsys
) -> None:
    units = [
        SimpleNamespace(
            point=SimpleNamespace(
                corner=SimpleNamespace(name="ss"), temp_c=-40.0, vdd=2.97
            )
        )
    ]
    monkeypatch.setattr(bench, "plan", lambda *_: (None, None, units))
    assert bench.main(["submit", "held_gain", "--slice", "ss:-40:2.97"]) == 2
    assert "invalid single-supply slice for held_gain" in capsys.readouterr().err


def test_standalone_pvt_tables_rebuild_from_the_recorded_logs() -> None:
    directory = BENCH_DIR / "pvt" / "20261230-fcb6db6"
    records = json.loads((directory / "inputs.json").read_text())
    digests = json.loads((directory / "log-sha256.json").read_text())
    tables = pvt.tabulate(records, digests)
    for name, rows in tables.items():
        with (directory / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == rows
    assert len(tables["held_gain"]) == 45 * len(pvt.ARMS)
    assert len(tables["bias"]) == 45 * len(pvt.TAGS)
    failed = [row for row in tables["held_gain"] if row["failed_checks"]]
    assert failed and all("_-40c_" in row["point"] for row in failed)


def test_standalone_pvt_tables_refuse_an_unpinned_log() -> None:
    directory = BENCH_DIR / "pvt" / "20261230-fcb6db6"
    records = json.loads((directory / "inputs.json").read_text())
    with pytest.raises(ValueError, match="SHA-256"):
        pvt.tabulate(records, {})


@pytest.mark.parametrize("rebind", [False, True], ids=["altered-fragment", "mixed-campaign"])
def test_standalone_pvt_tables_require_one_submitted_circuit(tmp_path, rebind):
    bench = "held_gain"
    campaign = BENCH_DIR / "pvt/20261230-fcb6db6/inputs.json"
    records = json.loads(campaign.read_text())[bench][:2]
    for record in records:
        source = BENCH_DIR / bench / "corners" / record
        bundle = tmp_path / bench / "corners" / record
        shutil.copytree(source / "frozen", bundle / "frozen")
        shutil.copy(source / "submitted-inputs.json", bundle)

    fragment = bundle / "frozen/held_gain.spice"
    fragment.write_bytes(fragment.read_bytes() + b"* different submission\n")
    if rebind:
        path = bundle / "submitted-inputs.json"
        submission = json.loads(path.read_text())
        submission["netlist_sha256"] = sha256(fragment.read_bytes()).hexdigest()
        path.write_text(json.dumps(submission))
    with pytest.raises(ValueError, match="mixes different testbenches" if rebind else "submitted SHA-256"):
        pvt.completed_points(bench, records, {}, tmp_path)
