# SPDX-License-Identifier: Apache-2.0
"""Pytest suite for the gf180-rf-char additions to ``sim/harness/`` (issue #8):
the GF180MCU-D corner bundles, the ``RfCharExtensions`` evidence schema, the
family-nested experiment discovery, and the pure parts of the ``klt sim``
transport (``sim/harness/fleet.py``). Nothing here launches a simulator or
the batch fleet; the deck-level cases need an installed GF180MCU-D and skip
without one.
"""

from __future__ import annotations

import argparse
import dataclasses
import errno
import hashlib
import json
import multiprocessing
import platform
import shlex
import shutil
import subprocess
import sys
import types
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM_DIR = ROOT / "sim"
sys.path.insert(0, str(SIM_DIR))

from harness import cli as cli_mod  # noqa: E402
from harness import corners as corners_mod  # noqa: E402
from harness import evidence as evidence_mod  # noqa: E402
from harness import fleet as fleet_mod  # noqa: E402
from harness import pdk as pdk_mod  # noqa: E402
from harness import report as report_mod  # noqa: E402
from harness import runner  # noqa: E402
from harness import testbench as tb_mod  # noqa: E402
from harness import toolchain as toolchain_mod  # noqa: E402

RF_INFRA = SIM_DIR / "benches" / "rf_infra"
NGSPICE_EXPERIMENTS = ("bus_leakage", "bus_on_state", "cbcm_floor")


def _pdk():
    """The pinned GF180MCU-D install, or skip the calling test."""
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    try:
        return pdk_mod.find_pdk(SIM_DIR)
    except (pdk_mod.PdkNotFound, pdk_mod.PdkConfigError) as exc:
        pytest.skip(f"GF180MCU-D not installed: {exc}")


def _load(slug: str) -> tb_mod.Testbench:
    return tb_mod.load(RF_INFRA / slug)


def _grid(tb: tb_mod.Testbench) -> list[corners_mod.PvtPoint]:
    selected = corners_mod.resolve_corners(list(tb.corners))
    return corners_mod.build_grid(
        selected, list(tb.temperatures_c), corners_mod.supply_points(
            tb.nominal_supply_v, tb.supply_tolerance
        )
    )


# ---------------------------------------------------------------------------
# Corner bundles
# ---------------------------------------------------------------------------
def test_gf180mcu_corner_bundles_name_sections_the_pdk_has() -> None:
    pdk = _pdk()
    library = pdk.model_lib.read_text()
    for name, corner in corners_mod.CORNERS.items():
        assert len(corner.sections) == 4, name
        assert corner.sections[0] == ("typical" if name == "tt" else name), (
            "the MOS section is first; gf180mcu calls its nominal one typical"
        )
        for section in corner.sections:
            assert f".lib {section}" in library, f"{name}: sm141064.ngspice has no {section}"
    assert "tt" not in {c.sections[0] for c in corners_mod.CORNERS.values()}
    assert ".lib typical" in library
    typical = corners_mod.CORNERS["tt"].sections
    for skewed in ("ff", "ss"):
        assert corners_mod.CORNERS[skewed].sections[1:] != typical[1:]
    for name in ("fs", "sf"):
        assert corners_mod.CORNERS[name].sections[1:] == typical[1:]


def test_nominal_supply_is_the_chip_rail() -> None:
    assert corners_mod.DEFAULT_NOMINAL_SUPPLY_V == 3.3
    assert corners_mod.supply_points(3.3, 0.1) == [2.97, 3.3, 3.63]


# ---------------------------------------------------------------------------
# Evidence schema
# ---------------------------------------------------------------------------
def test_evidence_refuses_a_model_accuracy_claim() -> None:
    block = {
        "record_kind": "characterization",
        "data_provenance": "simulated",
        "structure_id": "RF-INFRA",
        "question": "q",
        "on_die_reference": "r",
        "claim_scope": "model-accuracy",
    }
    with pytest.raises(evidence_mod.EvidenceFormatError, match="claim_scope"):
        evidence_mod.from_manifest(block).validate()


def test_evidence_requires_structure_question_and_reference() -> None:
    base = {
        "record_kind": "characterization",
        "data_provenance": "simulated",
        "structure_id": "RF-INFRA",
        "question": "q",
        "on_die_reference": "r",
    }
    evidence_mod.from_manifest(base).validate()
    for key in ("structure_id", "question", "on_die_reference"):
        block = {**base, key: "  "}
        with pytest.raises(evidence_mod.EvidenceFormatError, match=key):
            evidence_mod.from_manifest(block).validate()
    with pytest.raises(evidence_mod.EvidenceFormatError, match="structure-map"):
        evidence_mod.from_manifest({**base, "structure_id": "rf infra"}).validate()


def test_evidence_refuses_fleet_identity_stated_by_an_author() -> None:
    block = {
        "record_kind": "characterization",
        "data_provenance": "simulated",
        "structure_id": "RF-INFRA",
        "question": "q",
        "on_die_reference": "r",
        "fleet": {"job_ids": ["klt-sim-made-up"]},
    }
    with pytest.raises(evidence_mod.EvidenceFormatError, match="fleet"):
        evidence_mod.from_manifest(block)


@pytest.mark.parametrize(
    ("block", "match"),
    [
        ({"n": 0, "seed": 1, "vary": "mismatch", "convention": "c"}, "'monte_carlo.n'"),
        ({"n": 8, "seed": 0, "vary": "mismatch", "convention": "c"}, "'monte_carlo.seed'"),
        ({"n": 8, "seed": 1, "vary": "global", "convention": "c"}, "vary"),
        ({"n": 8, "seed": 1, "vary": "mismatch", "convention": " "}, "convention"),
        ({"n": 8, "seed": 1, "vary": "mismatch", "sigma": 3}, "unknown key"),
        ({"n": True, "seed": 1, "vary": "mismatch", "convention": "c"}, "'monte_carlo.n'"),
    ],
)
def test_monte_carlo_block_is_validated(block: dict, match: str) -> None:
    evidence = evidence_mod.RfCharExtensions(
        record_kind="characterization",
        data_provenance="simulated",
        structure_id="RF-INFRA",
        question="q",
        on_die_reference="r",
        monte_carlo=block,
    )
    with pytest.raises(evidence_mod.EvidenceFormatError, match=match):
        evidence.validate()


def test_record_id_is_sorted_by_time_and_names_the_head() -> None:
    import datetime as dt

    when = dt.datetime(2026, 12, 8, 3, 5, 39, tzinfo=dt.UTC)
    assert report_mod.format_record_id("c86eadd", when) == "20261208-030539-c86eadd"


# ---------------------------------------------------------------------------
# Family-nested discovery
# ---------------------------------------------------------------------------
def test_discover_finds_the_nested_family_benches() -> None:
    found = {tb_mod.experiment_key(path) for path in tb_mod.discover(SIM_DIR)}
    for slug in NGSPICE_EXPERIMENTS:
        assert f"benches/rf_infra/{slug}" in found
    for slug in NGSPICE_EXPERIMENTS:
        tb = _load(slug)
        assert tb.experiment == f"benches/rf_infra/{slug}"
        assert tb.experiment_dir == RF_INFRA / slug
        assert isinstance(tb.evidence, evidence_mod.RfCharExtensions)
        tb.evidence.validate()
        assert tb.evidence.structure_id == "RF-INFRA"
        assert tb.evidence.claim_scope == "measurability"


def test_every_bench_declares_its_on_die_reference() -> None:
    for slug in NGSPICE_EXPERIMENTS:
        tb = _load(slug)
        assert tb.evidence.on_die_reference.strip(), slug
        assert tb.evidence.question.strip(), slug
        assert tb.measure, f"{slug}: a bench with no measurement settles nothing"
        for key in tb.measure:
            assert tb.evidence.data_provenance.startswith("simulated")


# ---------------------------------------------------------------------------
# klt sim transport: decks
# ---------------------------------------------------------------------------
def test_sample_point_keeps_pvt_identity_and_marks_a_control() -> None:
    base = corners_mod.PvtPoint(corners_mod.CORNERS["tt"], 27.0, 3.3)
    sample = fleet_mod.sample_point(base, 3, 1004)
    assert sample.corner_id == "tt_mc1004_27c_3.30v"
    assert sample.corner.sections == base.corner.sections
    assert (sample.temp_c, sample.vdd) == (27.0, 3.3)
    assert "local mismatch on" in sample.corner.description
    control = fleet_mod.sample_point(base, 4, 1005, control=True)
    assert "mismatch off (control)" in control.corner.description
    assert fleet_mod.base_corner_name("tt_mc1004") == "tt"
    assert fleet_mod.base_corner_name("tt") == "tt"
    with pytest.raises(fleet_mod.FleetError, match="already a seeded sample"):
        fleet_mod.sample_point(sample, 0, 1006)
    with pytest.raises(fleet_mod.FleetError):
        fleet_mod.sample_point(base, 0, 0)


def test_seeded_wrapper_sets_the_seed_before_sourcing_the_circuit() -> None:
    deck = (
        "Title\n.lib \"$PDK_ROOT/gf180mcuD/x\" typical\n.temp 27\n.control\nset noaskquit\n"
        "  op\n  let m_x = v(x)\n  print m_x\n.endc\n.end\n"
    )
    point = fleet_mod.sample_point(
        corners_mod.PvtPoint(corners_mod.CORNERS["ff"], 27.0, 3.3), 0, 1001
    )
    unit = fleet_mod.seeded(point, deck, 1001)
    wrapper = unit.deck
    assert wrapper.index("setseed 1001") < wrapper.index("source ff_mc1001_27c_3.30v.dut.cir")
    assert wrapper.index("source ff_mc1001_27c_3.30v.dut.cir") < wrapper.index("  op\n")
    assert "let m_x = v(x)" in wrapper and "print m_x" in wrapper
    assert wrapper.rstrip().endswith(".endc\n.end")
    (circuit,) = unit.inputs.values()
    text = circuit.decode()
    assert text.startswith("Title\n") and text.rstrip().endswith(".end")
    assert ".control" not in text and "let m_x" not in text
    with pytest.raises(fleet_mod.FleetError, match="_mc1001"):
        fleet_mod.seeded(point, deck, 1002)
    with pytest.raises(fleet_mod.FleetError, match="no control block"):
        fleet_mod.seeded(point, "Title\n.end\n", 1001)


def test_patch_param_replaces_exactly_one_assignment_or_refuses() -> None:
    deck = "a\n.param sw_stat_mismatch=1\nb\n"
    assert fleet_mod.patch_param(deck, fleet_mod.MISMATCH_ON, fleet_mod.MISMATCH_OFF) == (
        "a\n.param sw_stat_mismatch=0\nb\n"
    )
    with pytest.raises(fleet_mod.FleetError, match="exactly one"):
        fleet_mod.patch_param("a\n", fleet_mod.MISMATCH_ON, fleet_mod.MISMATCH_OFF)
    with pytest.raises(fleet_mod.FleetError, match="found 2"):
        fleet_mod.patch_param(deck + deck, fleet_mod.MISMATCH_ON, fleet_mod.MISMATCH_OFF)


def test_statistical_switches_read_the_last_top_level_assignment() -> None:
    tb = _load("cbcm_floor")
    assert fleet_mod.statistical_switches(tb) == {
        "sw_stat_global": "0",
        "sw_stat_mismatch": "1",
    }
    assert fleet_mod.check_monte_carlo_params(tb) is None
    wrong = dataclasses.replace(
        tb,
        evidence=dataclasses.replace(tb.evidence, monte_carlo={**tb.evidence.monte_carlo,
                                                               "vary": "process"}),
    )
    problem = fleet_mod.check_monte_carlo_params(wrong)
    assert problem and "vary is 'process'" in problem
    for slug in ("bus_leakage", "bus_on_state"):
        assert fleet_mod.statistical_switches(_load(slug)) == {
            "sw_stat_global": "0",
            "sw_stat_mismatch": "0",
        }
        assert fleet_mod.check_monte_carlo_params(_load(slug)) is None


def test_portable_deck_carries_no_host_path() -> None:
    pdk = _pdk()
    tb = _load("bus_on_state")
    point = _grid(tb)[0]
    deck = fleet_mod.portable_deck(tb, pdk, point)
    assert str(pdk.path) not in deck
    assert f'"$PDK_ROOT/{pdk.variant}/' in deck
    assert f'.lib "$PDK_ROOT/{pdk.variant}/{pdk.model_lib_rel}" typical' in deck
    assert '" res_typical' in deck and '" mimcap_typical' in deck
    assert f'.include "{runner.absolute_path(tb.include_path)}"' not in deck
    includes = [line for line in deck.splitlines() if line.startswith(".include")]
    assert includes == [f'.include "$PDK_ROOT/{pdk.variant}/{pdk.design_include_rel}"']
    fragment = tb.captured_netlist().decode()
    assert "Xbank en_n en_p guard" in deck
    assert fragment.rstrip("\n") in deck
    assert deck.index(".temp") < deck.index("Xbank") < deck.index(".control")
    assert f".temp {point.temp_c:g}" in deck and f".param vdd_val={point.vdd:g}" in deck


def test_fleet_units_expand_a_seeded_campaign_into_samples_and_controls() -> None:
    pdk = _pdk()
    tb = _load("cbcm_floor")
    units = cli_mod._fleet_units(tb, pdk, _grid(tb))
    mc = tb.evidence.monte_carlo
    assert len(units) == 5 * (mc["n"] + mc["controls"])
    ids = [u.id for u in units]
    assert len(set(ids)) == len(ids)
    assert ids[0] == "tt_mc1001_27c_3.30v" and ids[mc["n"]] == "tt_mc1129_27c_3.30v"
    for unit in units[: mc["n"]]:
        circuit = unit.inputs[f"{unit.id}.dut.cir"].decode()
        assert fleet_mod.MISMATCH_ON in circuit
        assert f"setseed {unit.id.split('_mc')[1].split('_')[0]}\n" in unit.deck
    for unit in units[mc["n"] : mc["n"] + mc["controls"]]:
        circuit = unit.inputs[f"{unit.id}.dut.cir"].decode()
        assert fleet_mod.MISMATCH_OFF in circuit and fleet_mod.MISMATCH_ON not in circuit
    probe = cli_mod._fleet_units(tb, pdk, _grid(tb)[:1], samples=1, controls=1)
    assert [u.id for u in probe] == ["tt_mc1001_27c_3.30v", "tt_mc1002_27c_3.30v"]
    assert "control" in probe[1].point.corner.description


def test_fleet_units_of_a_plain_grid_is_one_deck_per_point() -> None:
    pdk = _pdk()
    tb = _load("bus_leakage")
    points = _grid(tb)
    units = cli_mod._fleet_units(tb, pdk, points)
    assert [u.id for u in units] == [p.corner_id for p in points]
    assert len(units) == 45 and all(u.inputs == {} for u in units)
    assert all(str(pdk.path) not in u.deck for u in units)


# ---------------------------------------------------------------------------
# klt sim transport: result grading
# ---------------------------------------------------------------------------
def _complete_measurements(tb: tb_mod.Testbench) -> str:
    """``print`` output carrying every measure the testbench declares."""
    return "".join(f"m_{name} = 1.0000000000e-12\n" for name in tb.measure)


def _grade(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    output: str,
    returncode: int = 0,
    entry: dict | None = None,
) -> tuple[runner.PointResult, runner.PointResult]:
    """``(local, fleet)``: both backends' verdicts on the same engine output.

    The local verdict is ``runner.run_point`` with ``ngspice -b`` standing in
    for a process that exited ``returncode`` after printing ``output``; the
    fleet verdict is ``fleet.results`` on a one-unit collected run whose
    engine printed the same text and whose unit report carries ``entry``.
    """
    tb = _load("bus_leakage")
    pdk = _pdk()
    point = corners_mod.PvtPoint(corners_mod.CORNERS["tt"], 27.0, 3.3)

    def ngspice(cmd: list[str], **_kwargs) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(cmd, returncode, stdout=output, stderr="")

    monkeypatch.setattr(subprocess, "run", ngspice)
    local = runner.run_point(tb, pdk, point, tmp_path / "local")
    run = fleet_mod.Run(
        request=tmp_path / "request.json",
        outdir=tmp_path / "fleet",
        report_path=tmp_path / "report.json",
        units=[fleet_mod.Unit(point, f"* {point.corner_id}\n.end\n")],
    )
    run.outdir.mkdir(parents=True, exist_ok=True)
    (run.outdir / "ngspice.out").write_text(output)
    run.report = {
        "mode": "decks",
        "units": [
            {
                "id": point.corner_id,
                "stdout": "ngspice.out",
                "status": "pass",
                "exit_code": returncode,
                **(entry or {}),
            }
        ],
    }
    (fleet,) = fleet_mod.results(run, tb)
    return local, fleet


def test_first_fatal_diagnostic_is_the_first_matching_line_or_nothing() -> None:
    warning = "Warning from checkvalid: vector a is not available or has zero length."
    assert runner.first_fatal_diagnostic(f"{warning}\nm_leak = 1.0\n") == ""
    assert runner.first_fatal_diagnostic("") == ""
    unknown = "bogus: no such command available in ngspice"
    assert runner.first_fatal_diagnostic(f"{unknown}\n") == unknown
    assert runner.first_fatal_diagnostic("Error: there aren't any circuits.\n") == (
        "Error: there aren't any circuits."
    )
    assert runner.first_fatal_diagnostic("doAnalyses: no such vector\n") == (
        "doAnalyses: no such vector"
    )
    both = "    Fatal: first\nError: second\n"
    assert runner.first_fatal_diagnostic(both) == "Fatal: first"


def test_local_and_fleet_grade_a_point_on_the_same_diagnostics(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    complete = _complete_measurements(_load("bus_leakage"))
    unknown = "bogus: no such command available in ngspice"
    warning = "Warning from checkvalid: vector a is not available or has zero length."

    def graded(
        diagnostics: str, returncode: int = 0
    ) -> tuple[runner.PointResult, runner.PointResult]:
        return _grade(
            monkeypatch, tmp_path, diagnostics + complete, returncode=returncode
        )

    def verdict(result: runner.PointResult) -> tuple[str, str]:
        return (result.status, result.message)

    local, fleet = graded(f"{warning}\n")
    assert verdict(local) == verdict(fleet) == ("ok", "")

    local, fleet = graded(f"{unknown}\n")
    assert verdict(local) == verdict(fleet) == ("failed", unknown)

    local, fleet = graded("    Fatal: first\nError: second\n")
    assert verdict(local) == verdict(fleet) == ("failed", "Fatal: first")

    local, fleet = graded(f"{unknown}\n", returncode=1)
    assert verdict(local) == verdict(fleet) == ("failed", f"ngspice exit 1: {unknown}")


def test_a_unit_klt_failed_is_not_ok_where_the_same_output_passes_locally(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    complete = _complete_measurements(_load("bus_leakage"))
    local, fleet = _grade(monkeypatch, tmp_path, complete, entry={"status": "fail"})
    assert (local.status, local.message) == ("ok", "")
    assert (fleet.status, fleet.message) == (
        "failed",
        "ngspice exit 0 (klt status fail)",
    )


# ---------------------------------------------------------------------------
# klt sim transport: request, provenance, statistics
# ---------------------------------------------------------------------------
def test_write_run_shapes_one_batch_deck_list_request(tmp_path: Path) -> None:
    pdk = _pdk()
    tb = _load("bus_leakage")
    points = _grid(tb)[:2]
    units = [fleet_mod.Unit(p, f"* {p.corner_id}\n.end\n") for p in points]
    run = fleet_mod.write_run(units, tmp_path / "fleet", pdk=pdk)
    request = json.loads(run.request.read_text())
    assert request["backend"] == "batch" and request["engine"] == "ngspice"
    assert request["batch"] == {"capacity_wait_s": 600}
    assert request["models"] == {"pdk": pdk.variant}
    assert [entry["id"] for entry in request["decks"]] == [u.id for u in units]
    assert all((run.directory / e["deck"]).is_file() for e in request["decks"])
    assert run.request.parent == run.directory
    with pytest.raises(fleet_mod.FleetError, match="share the id"):
        fleet_mod.write_run([units[0], units[0]], tmp_path / "dup", pdk=pdk)
    bad = fleet_mod.Unit(points[0], "x\n")
    bad = dataclasses.replace(bad, point=dataclasses.replace(
        points[0], corner=dataclasses.replace(points[0].corner, name="a/b")
    ))
    with pytest.raises(fleet_mod.FleetError, match="single path segment"):
        fleet_mod.write_run([bad], tmp_path / "slash", pdk=pdk)


def test_provenance_refuses_a_worker_pdk_that_is_not_the_pin(tmp_path: Path) -> None:
    pdk = _pdk()
    run = fleet_mod.Run(
        request=tmp_path / "request.json", outdir=tmp_path, report_path=tmp_path / "r.json",
        units=[],
    )
    (tmp_path / "request.json").write_text("{}")
    worker = {"pdk": {"stamp_text": pdk.version}}

    def report(backend: str, remote, engine: str = "47") -> dict:
        return {"mode": "decks", "backend": backend,
                "environment": {"engine_version": engine, "remote": remote}}

    run.report = report("local", {"job_id": "j", "worker_environment": worker})
    with pytest.raises(fleet_mod.FleetError, match="not 'batch'"):
        fleet_mod.provenance(run, pdk)
    run.report = report("batch", {"job_id": "klt-sim-1", "worker_environment": worker,
                                  "runner_klt_version": "0.10.0"})
    assert fleet_mod.provenance(run, pdk) == {
        "job_ids": ["klt-sim-1"],
        "request_sha256": fleet_mod.request_sha256(run),
        "worker_pdk_stamp": pdk.version,
        "engine_version": "47",
        "runner_klt_version": "0.10.0",
    }
    with pytest.raises(fleet_mod.FleetError, match="below the pinned floor"):
        fleet_mod.provenance(run, pdk, ngspice_min_major=48)
    other = {"job_id": "klt-sim-2", "worker_environment": {"pdk": {"stamp_text": "other"}}}
    run.report = report("batch", other)
    with pytest.raises(fleet_mod.FleetError, match="not the pinned"):
        fleet_mod.provenance(run, pdk)
    run.report = report("batch", [{"job_id": "a", "worker_environment": worker},
                                  {"job_id": "b", "worker_environment": worker}])
    assert fleet_mod.provenance(run, pdk)["job_ids"] == ["a", "b"]
    run.report = report("batch", {})
    with pytest.raises(fleet_mod.FleetError, match="no batch job id"):
        fleet_mod.provenance(run, pdk)


def test_seeded_record_rows_cite_samples_csv_relative_to_the_experiment() -> None:
    tb = _load("cbcm_floor")
    tt = corners_mod.CORNERS["tt"]
    points = [
        fleet_mod.sample_point(corners_mod.PvtPoint(tt, 27.0, 3.3), 0, 1001),
        fleet_mod.sample_point(corners_mod.PvtPoint(tt, 27.0, 3.3), 1, 1002),
        fleet_mod.sample_point(corners_mod.PvtPoint(tt, 27.0, 3.3), 2, 1003, control=True),
        fleet_mod.sample_point(corners_mod.PvtPoint(tt, 27.0, 3.3), 3, 1004),
    ]
    rows = [
        {"corner_id": p.corner_id, "corner": p.corner.name, "status": "ok",
         "deck": "corners/r/tt_mc1001_27c_3.30v.spice" if i == 0 else "",
         "log": "corners/r/tt_mc1001_27c_3.30v.log" if i == 0 else "", "message": ""}
        for i, p in enumerate(points)
    ]
    rows[3]["status"] = "failed"
    record = {"record_id": "r", "points": rows, "grid": {}, "matrix": {}}
    fleet_mod._summarise_seeded(record, tb, points)
    ok_rows = [row for row in record["points"] if row["status"] == "ok"]
    assert len(ok_rows) == 1 and ok_rows[0]["corner_id"] == "tt (3 seeded samples and controls completed)"
    assert ok_rows[0]["log"] == "corners/r/samples.csv"
    assert ok_rows[0]["deck"] == "corners/r/tt_mc1001_27c_3.30v.spice"
    assert record["points"][-1]["status"] == "failed"
    assert [c["name"] for c in record["grid"]["corners"]] == ["tt"]
    assert record["grid"]["seeded_samples"] == {"units": 4, "base_points": 1, "per_base_point": 4}
    plain = {"record_id": "r", "points": list(rows), "grid": {}, "matrix": {}}
    fleet_mod._summarise_seeded(plain, tb, points[:1])
    assert plain["points"] == rows, "a one-sample grid keeps its own row"


def test_sample_statistics_reduces_samples_and_controls_separately() -> None:
    def result(name: str, value: float, description: str = "") -> runner.PointResult:
        corner = corners_mod.Corner(name, ("typical",), description or name)
        return runner.PointResult(
            point=corners_mod.PvtPoint(corner, 27.0, 3.3),
            status="ok",
            measurements={"dc_err": value},
        )

    results = [
        result("tt_mc1", 1e-17),
        result("tt_mc2", 3e-17),
        result("tt_mc3", 2e-17),
        result("tt_mc4", 9e-17, "tt, seed 4, mismatch off (control)"),
        result("tt_mc5", 9e-17, "tt, seed 5, mismatch off (control)"),
        result("ff_mc1", 5e-17),
        result("ff_mc2", 5e-17),
        dataclasses.replace(result("ss_mc1", 1.0), status="failed", measurements={}),
    ]
    stats = fleet_mod.sample_statistics(results, "dc_err")
    assert list(stats) == ["tt", "ff"]
    tt = stats["tt"]
    assert tt["n"] == 3 and tt["mean"] == 2e-17
    assert tt["sigma"] == pytest.approx(1e-17) and tt["three_sigma"] == pytest.approx(3e-17)
    assert (tt["min"], tt["max"]) == (1e-17, 3e-17)
    assert tt["control_n"] == 2 and tt["control_spread"] == 0.0
    assert stats["ff"]["sigma"] == 0.0 and stats["ff"]["control_spread"] is None


def test_resolve_backend_follows_the_host_default(monkeypatch: pytest.MonkeyPatch) -> None:
    args = types.SimpleNamespace(backend="auto")
    monkeypatch.setenv("KLT_SIM_BACKEND", "batch")
    assert cli_mod._resolve_backend(args, 45) == "klt"
    monkeypatch.setenv("KLT_SIM_BACKEND", "local")
    assert cli_mod._resolve_backend(args, 45) == "local"
    monkeypatch.setenv("KLT_SIM_BACKEND", "batch")
    assert cli_mod._resolve_backend(types.SimpleNamespace(backend="local"), 1) == "local"
    assert cli_mod._resolve_backend(types.SimpleNamespace(backend="local"), 2) is None
    assert cli_mod._resolve_backend(types.SimpleNamespace(backend="klt"), 2) == "klt"


def test_record_of_the_seeded_campaign_keeps_base_corner_statistics() -> None:
    record = (
        RF_INFRA / "cbcm_floor" / "records" / "20261208-034302-f245f7f.md"
    ).read_text()
    for line in (
        "**Status**: characterized",
        "- **Claim scope**: measurability",
        "- **Fleet**: batch job(s) klt-sim-",
        "worker PDK stamp `open_pdks f6eeac7",
    ):
        assert line in record, line
    assert "model-accuracy" not in record.replace("not a model-accuracy claim", "")
    assert "3 sigma" in record and "control spread 0.000000e+00" in record


def test_a_local_multi_point_grid_is_refused_on_a_batch_host(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("KLT_SIM_BACKEND", "batch")
    monkeypatch.setattr(cli_mod, "load", lambda *_a, **_k: _load("bus_leakage"))
    monkeypatch.setattr(cli_mod, "_resolve_pdk", _pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_a, **_k: ("ngspice-47", {}))
    args = cli_mod.build_parser().parse_args(
        ["run", "benches/rf_infra/bus_leakage", "--backend", "local", "--no-write"]
    )
    assert cli_mod.cmd_run(args) == 2
    assert "may not be launched here" in capsys.readouterr().err


@pytest.mark.parametrize("flags, limit", [([], runner.DEFAULT_TIMEOUT_S), (["--unit-timeout", "750.5"], 750.5)])
def test_local_engine_gets_the_requested_timeout(tmp_path, monkeypatch, flags, limit):
    monkeypatch.setattr(cli_mod, "_resolve_pdk", _pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_: ("ngspice-47", {}))
    observed = []

    def run_grid(tb, pdk, points, workdir, **options):
        observed.append(options["timeout_s"])
        return [runner.PointResult(point=points[0], status="error", message="engine timeout")]

    monkeypatch.setattr(cli_mod, "run_grid", run_grid)
    args = cli_mod.build_parser().parse_args([
        "run", str(RF_INFRA / "bus_leakage"), "--backend", "local", "--point", "tt,27,3.3",
        "--no-write", "--workdir", str(tmp_path), *flags,
    ])
    assert cli_mod.cmd_run(args) == 1
    assert observed == [limit]


def test_bundle_without_a_record_keeps_its_incomplete_marker(tmp_path: Path) -> None:
    """A fleet run that exits without writing a record (refused submit, job
    ceiling, a FleetError while recording) must leave the bundle marked."""
    tb = types.SimpleNamespace(experiment_dir=tmp_path)
    bundle = tmp_path / "corners" / "rid"
    bundle.mkdir(parents=True)
    (bundle / "INCOMPLETE").write_text("reserved\n")
    cli_mod._finalize_if_recorded(tb, bundle, "rid")
    assert (bundle / "INCOMPLETE").is_file()
    assert "without writing a record" in (bundle / "INCOMPLETE").read_text()
    records = tmp_path / report_mod.RECORDS_DIR
    records.mkdir()
    (records / "rid.md").write_text("record\n")
    cli_mod._finalize_if_recorded(tb, bundle, "rid")
    assert not (bundle / "INCOMPLETE").exists()


def test_pending_fleet_marker_is_found_only_when_present(tmp_path: Path) -> None:
    tb = _load("bus_leakage")
    fake = dataclasses.replace(tb, directory=tmp_path / "testbench")
    assert cli_mod._pending_bundle(fake, None) is None
    bundle = tmp_path / "corners" / "20261208-000000-abcdef0"
    bundle.mkdir(parents=True)
    marker = {"record_id": "20261208-000000-abcdef0", "job_id": "klt-sim-x",
              "run_dir": str(tmp_path / "run"), "request_sha256": "00"}
    (bundle / cli_mod.FLEET_PENDING).write_text(json.dumps(marker))
    assert cli_mod._pending_bundle(fake, None) == bundle
    pending = cli_mod._read_pending(bundle)
    assert pending == marker
    assert cli_mod._pending_bundle(fake, "20261208-000000-abcdef0") == bundle
    assert cli_mod._pending_bundle(fake, "20261208-000000-other00") is None


# ---------------------------------------------------------------------------
# klt sim transport: reattaching a pending job (issue #62)
# ---------------------------------------------------------------------------
#: A captured batch run: the fake fleet answers with this report's shape and
#: worker identity, not a hand-drawn one.
_REAL_RUN = RF_INFRA / "bus_leakage" / "corners" / "20261208-025429-b9faf19"
_RECORD = "20261221-000000-abcdef0"
_BUCKET = "example-batch-jobs-000000000000"
_STAGED = "tt_mc1001_27c_3.30v.dut.cir"
_PDK_STANDIN = types.SimpleNamespace(variant="gf180mcuD")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _FakeFleet:
    """``klt sim`` with the fleet behind it, for ``fleet._klt``. A submitted
    job keeps the decks and staged inputs it was shipped, and its report names
    each deck's SHA-256 the way the worker does (``sim_decks.run_deck_unit``:
    the deck in the unit directory). ``state`` is what ``--job-status``
    answers, ``logs`` a unit's engine output, ``ran`` lets a test make the
    worker have run another deck (unit id, shipped bytes -> bytes run), and
    ``dead`` reports a job that failed before any deck ran, every unit in
    ``sim_decks._failed_deck_unit``'s shape (errored, no digest)."""

    def __init__(
        self,
        *,
        state: str = "done",
        logs: dict[str, str] | None = None,
        ran: Callable[[str, bytes], bytes] | None = None,
        dead: bool = False,
    ) -> None:
        self.state = state
        self.logs = logs or {}
        self.ran = ran
        self.dead = dead
        self.shipped: dict[str, bytes] = {}
        self.staged: dict[str, bytes] = {}
        self.job_id = ""
        self.attached = 0
        self._jobs = 0

    def __call__(self, args: list[str], **_kwargs) -> dict:
        request_path = Path(args[0])
        flags = args[1:]
        request = json.loads(request_path.read_text())
        if "--submit-only" in flags:
            self._jobs += 1
            self.job_id = f"klt-sim-fake{self._jobs}"
            for entry in request["decks"]:
                self.shipped[entry["id"]] = (request_path.parent / entry["deck"]).read_bytes()
                for rel in entry.get("inputs", []):
                    self.staged[Path(rel).name] = (request_path.parent / rel).read_bytes()
            return {
                "schema_version": 1,
                "status": "submitted",
                "job_id": self.job_id,
                "bucket": _BUCKET,
                "region": "us-east-1",
                "job_uri": f"s3://{_BUCKET}/jobs/{self.job_id}",
                "request_sha256": _sha(request_path.read_bytes()),
            }
        if "--job-status" in flags:
            return {"status": "valid", "job": {"state": self.state}}
        local = flags[flags.index("--backend") + 1] == "local"
        if not local:
            assert "--attach" in flags, args
            self.attached += 1
        outdir = Path(flags[flags.index("-o") + 1])
        report_path = Path(flags[flags.index("--report-out") + 1])
        template = json.loads((_REAL_RUN / "klt-sim-report.json").read_text())
        units = []
        for entry in request["decks"]:
            shipped = (
                (request_path.parent / entry["deck"]).read_bytes()
                if local else self.shipped[entry["id"]]
            )
            ran = shipped if self.ran is None else self.ran(entry["id"], shipped)
            (outdir / entry["id"]).mkdir(parents=True, exist_ok=True)
            (outdir / entry["id"] / "stdout.bin").write_bytes(
                self.logs.get(entry["id"], "m_i_leak = 1.000000e-09\n").encode()
            )
            (outdir / entry["id"] / "stderr.bin").write_bytes(b"")
            units.append(
                {
                    **template["units"][0],
                    "id": entry["id"],
                    "deck": Path(entry["deck"]).name,
                    "deck_sha256": _sha(ran),
                    "stdout": f"{entry['id']}/stdout.bin",
                    "stderr": f"{entry['id']}/stderr.bin",
                }
            )
        job_id = "" if local else flags[flags.index("--attach") + 1]
        remote = {**template["environment"]["remote"], "job_id": job_id}
        report = {
            **template,
            "unit_count": len(units),
            "passed": len(units),
            "units": units,
            "environment": {**template["environment"], "remote": remote},
        }
        if local:
            report["backend"] = "local"
            del report["environment"]["remote"]
        if self.dead:
            report.update(status="error", passed=0, errored=len(units))
            for unit in units:
                unit.update(
                    status="error",
                    exit_code=None,
                    timed_out=False,
                    duration_s=None,
                    engine_version=None,
                    deck_sha256=None,
                    diagnostics=[
                        {"severity": "error", "code": "batch_job_interrupted", "message": "lost"}
                    ],
                )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report))
        return report


@pytest.fixture
def one_point_slice(tmp_path, monkeypatch):
    shutil.copytree(RF_INFRA / "bus_leakage" / "testbench", tmp_path / "testbench")
    monkeypatch.setattr(cli_mod, "_resolve_pdk", _pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_: ("ngspice-47", {}))
    return [
        "run", str(tmp_path), "--backend", "klt", "--corners", "tt", "--temps=27", "--supplies=3.3",
    ]


def test_recorded_one_point_slice_writes_batch_evidence(one_point_slice, tmp_path, monkeypatch):
    unit_id = "tt_27c_3.30v"
    fleet = _FakeFleet(logs={unit_id: (_REAL_RUN / f"{unit_id}.log").read_text()})
    monkeypatch.setattr(fleet_mod, "_klt", fleet)

    args = [*one_point_slice, "--subset-reason", "retry", "--unit-timeout", "3480"]
    assert cli_mod.main(args) == 0
    [record] = (tmp_path / report_mod.RECORDS_DIR).glob("*.md")
    markdown = record.read_text()
    assert "1 of 1 requested points completed" in markdown
    assert "Justification: retry" in markdown
    assert f"batch job(s) {fleet.job_id}, worker PDK stamp" in markdown
    bundle = tmp_path / report_mod.EVIDENCE_DIR / record.stem
    assert (bundle / f"{unit_id}.spice").read_bytes() == fleet.shipped[unit_id]
    assert not (bundle / report_mod.INCOMPLETE_MARKER).exists()
    assert not (bundle / cli_mod.FLEET_PENDING).exists()


def test_no_write_cannot_collect_a_pending_slice(one_point_slice, tmp_path, monkeypatch, capsys):
    unit = "tt_27c_3.30v"
    fleet = _FakeFleet(state="pending", logs={unit: (_REAL_RUN / f"{unit}.log").read_text()})
    monkeypatch.setattr(fleet_mod, "_klt", fleet)
    monkeypatch.setattr(fleet_mod, "wait_for_job", lambda *a, **kw: fleet.state)
    args = [*one_point_slice, "--subset-reason", "retry"]
    assert cli_mod.main(args) == 2
    [marker] = tmp_path.glob(f"corners/*/{cli_mod.FLEET_PENDING}")
    original = marker.read_bytes()
    incomplete = marker.with_name(report_mod.INCOMPLETE_MARKER)
    reservation = incomplete.read_bytes()

    fleet.state = "done"
    assert cli_mod.main([*one_point_slice, "--attach", "--no-write"]) == 2
    assert "--no-write" in capsys.readouterr().err
    assert fleet.attached == 0
    assert marker.read_bytes() == original and incomplete.read_bytes() == reservation
    assert not (tmp_path / report_mod.RECORDS_DIR).exists()

    assert cli_mod.main([*args, "--attach"]) == 0
    record = tmp_path / report_mod.RECORDS_DIR / f"{marker.parent.name}.md"
    assert "Justification: retry" in record.read_text()
    assert not marker.exists() and not incomplete.exists()


_BANK_RETRY = SIM_DIR / "benches/rf_tl/bank_field/corners/20261230-223853-bc53c1f"


@pytest.fixture
def pending_bank_fleet(monkeypatch):
    logs = {p.stem: p.read_text() for p in _BANK_RETRY.glob("*.log")}
    fleet = _FakeFleet(state="pending", logs=logs)
    monkeypatch.setattr(cli_mod, "_resolve_pdk", _pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_: ("ngspice-47", {}))
    monkeypatch.setattr(fleet_mod, "_klt", fleet)
    monkeypatch.setattr(fleet_mod, "wait_for_job", lambda *a, **kw: fleet.state)
    return fleet


@pytest.fixture
def bank_slice(tmp_path, pending_bank_fleet):
    shutil.copytree(_BANK_RETRY / "frozen", tmp_path / "testbench")
    return [
        "run", str(tmp_path), "--backend", "klt", "--corners", "fs", "--temps=-40",
        "--supplies=3.3", "--unit-timeout", "1730", "--subset-reason", "retry",
    ]


def _resume_slice(experiment):
    [marker] = experiment.glob(f"corners/*/{cli_mod.FLEET_PENDING}")
    return marker, shlex.split(json.loads(marker.read_bytes())["resume_command"])[3:]


@pytest.mark.parametrize("owner", ["submitter", "attach"])
def test_overlapping_collectors_leave_one_complete_record(
    tmp_path, bank_slice, pending_bank_fleet, monkeypatch, owner
):
    # Hold the submitter in its initial poll, or the first attach at the worker.
    # A second CLI invocation can see the same pending reservation in both cases.
    processes = multiprocessing.get_context("fork")
    entered, release = processes.Event(), processes.Event()
    if owner == "submitter":
        def wait(*args, **kwargs):
            entered.set()
            assert release.wait(15)
            return "done"

        monkeypatch.setattr(fleet_mod, "wait_for_job", wait)
        command = bank_slice
    else:
        assert cli_mod.main(bank_slice) == 2
        _, command = _resume_slice(tmp_path)
        reattach = fleet_mod.reattach

        def hold_first(*args, **kwargs):
            if not entered.is_set():
                entered.set()
                assert release.wait(15)
            return reattach(*args, **kwargs)

        monkeypatch.setattr(fleet_mod, "reattach", hold_first)

    pending_bank_fleet.state = "done"

    def collect():
        assert cli_mod.main(command) == 0
        assert pending_bank_fleet.attached == 1

    # Separate processes must contend even though they have independent Python state.
    collector = processes.Process(target=collect)
    collector.start()
    try:
        assert entered.wait(15)
        marker, resume = _resume_slice(tmp_path)
        reservation = marker.read_bytes()
        assert cli_mod.main(resume) == 2
        assert marker.read_bytes() == reservation
        assert pending_bank_fleet.attached == 0
    finally:
        release.set()
        collector.join(15)
        if collector.is_alive():
            collector.terminate()
            collector.join()
    assert collector.exitcode == 0

    [record] = (tmp_path / report_mod.RECORDS_DIR).glob("*.md")
    assert record.stem == marker.parent.name and "**Status**: pass" in record.read_text()
    assert not marker.exists() and not marker.with_name(report_mod.INCOMPLETE_MARKER).exists()


def test_retry_after_markdown_write_failure_reuses_original_snapshot(
    tmp_path, bank_slice, pending_bank_fleet, monkeypatch
):
    assert cli_mod.main(bank_slice) == 2
    marker, resume = _resume_slice(tmp_path)
    pending_bank_fleet.state = "done"

    write_bytes = Path.write_bytes

    def out_of_space(path, data):
        if path.name == f"{marker.parent.name}.md":
            write_bytes(path, data[:20])
            raise OSError(errno.ENOSPC, "no space for the record")
        return write_bytes(path, data)

    with monkeypatch.context() as fault:
        fault.setattr(Path, "write_bytes", out_of_space)
        assert cli_mod.main(resume) == 1

    [snapshot] = (tmp_path / report_mod.SNAPSHOT_DIR).glob("*.spice")
    original = snapshot.read_bytes()
    stat = snapshot.stat()
    assert snapshot.stem == marker.parent.name
    assert original.endswith((_BANK_RETRY / "frozen/bank_field.spice").read_bytes())
    assert marker.is_file() and marker.with_name(report_mod.INCOMPLETE_MARKER).is_file()
    assert not list((tmp_path / report_mod.RECORDS_DIR).glob("*.md"))

    assert cli_mod.main(resume) == 0
    [record] = (tmp_path / report_mod.RECORDS_DIR).glob("*.md")
    assert record.stem == snapshot.stem
    assert "**Status**: pass" in record.read_text()
    assert pending_bank_fleet.job_id in record.read_text()
    assert snapshot.read_bytes() == original
    assert (snapshot.stat().st_ino, snapshot.stat().st_mtime_ns) == (stat.st_ino, stat.st_mtime_ns)
    assert not marker.exists() and not marker.with_name(report_mod.INCOMPLETE_MARKER).exists()


def test_attach_rechecks_a_reservation_completed_after_lookup(
    tmp_path, bank_slice, pending_bank_fleet, monkeypatch
):
    assert cli_mod.main(bank_slice) == 2
    marker, command = _resume_slice(tmp_path)
    pending_bank_fleet.state = "done"
    lookup = cli_mod._pending_bundle

    def complete_after_lookup(tb, record_id):
        selected = lookup(tb, record_id)
        monkeypatch.setattr(cli_mod, "_pending_bundle", lookup)
        assert cli_mod.main(command) == 0
        return selected

    monkeypatch.setattr(cli_mod, "_pending_bundle", complete_after_lookup)
    assert cli_mod.main(command) == 2
    [record] = (tmp_path / report_mod.RECORDS_DIR).glob("*.md")
    assert "**Status**: pass" in record.read_text() and pending_bank_fleet.attached == 1
    assert not marker.exists() and not marker.with_name(report_mod.INCOMPLETE_MARKER).exists()


@pytest.mark.parametrize("foreign_file", ["snapshot", "record"])
def test_pending_publication_preserves_a_conflicting_file(
    tmp_path, bank_slice, pending_bank_fleet, foreign_file
):
    assert cli_mod.main(bank_slice) == 2
    marker, command = _resume_slice(tmp_path)
    record_id = marker.parent.name
    record = tmp_path / report_mod.RECORDS_DIR / f"{record_id}.md"
    snapshot = tmp_path / report_mod.SNAPSHOT_DIR / f"{record_id}.spice"
    collision = snapshot if foreign_file == "snapshot" else record
    collision.parent.mkdir()
    collision.write_bytes(b"another writer's artifact")
    pending_bank_fleet.state = "done"
    assert cli_mod.main(command) != 0
    assert collision.read_bytes() == b"another writer's artifact"
    assert marker.is_file() and marker.with_name(report_mod.INCOMPLETE_MARKER).is_file()
    assert not (record if foreign_file == "snapshot" else snapshot).exists()


@pytest.mark.parametrize("interrupted_marker", [report_mod.INCOMPLETE_MARKER, cli_mod.FLEET_PENDING])
def test_resume_after_publication_only_finishes_marker_cleanup(
    tmp_path, bank_slice, pending_bank_fleet, monkeypatch, interrupted_marker
):
    # A failing measurement keeps its electrical verdict when only cleanup is retried.
    manifest = tmp_path / "testbench/tb.json"
    spec = json.loads(manifest.read_bytes())
    spec["checks"]["blank_pg_min_frac"]["min"] = 0.99
    manifest.write_text(json.dumps(spec))
    assert cli_mod.main(bank_slice) == 2
    marker, command = _resume_slice(tmp_path)
    pending_bank_fleet.state = "done"
    unlink = Path.unlink

    def fail_cleanup(path, *args, **kwargs):
        if path == marker.with_name(interrupted_marker):
            raise OSError(errno.EIO, "interrupted marker cleanup")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(Path, "unlink", fail_cleanup)
        assert cli_mod.main(command) == 1

    [record] = (tmp_path / report_mod.RECORDS_DIR).glob("*.md")
    published = record.read_bytes()
    assert b"**Status**: fail" in published and marker.is_file()
    assert cli_mod.main([*command, "--supplies=3.63"]) == 2
    assert marker.exists()
    assert cli_mod.main(command) == 1
    assert record.read_bytes() == published
    assert pending_bank_fleet.attached == 1
    assert not marker.exists() and not marker.with_name(report_mod.INCOMPLETE_MARKER).exists()


def test_attach_checks_the_reserved_grading_limit(tmp_path, bank_slice, pending_bank_fleet, capsys):
    manifest = tmp_path / "testbench/tb.json"
    limits = json.loads(manifest.read_bytes())
    limits["checks"]["blank_pg_min_frac"]["min"] = 0.99
    manifest.write_text(json.dumps(limits))
    assert cli_mod.main(bank_slice) == 2
    [marker] = tmp_path.glob(f"corners/*/{cli_mod.FLEET_PENDING}")
    original = marker.read_bytes()
    command = shlex.split(json.loads(original)["resume_command"])[3:]
    frozen = marker.parent / "frozen" / "tb.json"
    assert json.loads(frozen.read_bytes())["checks"]["blank_pg_min_frac"]["min"] == 0.99

    limits["checks"]["blank_pg_min_frac"]["min"] = 0.95
    manifest.write_text(json.dumps(limits))
    pending_bank_fleet.state = "done"
    assert cli_mod.main(command) == 2
    assert str(frozen) in capsys.readouterr().err
    assert pending_bank_fleet.attached == 0
    assert marker.read_bytes() == original
    assert not (tmp_path / report_mod.RECORDS_DIR).exists()

    manifest.write_bytes(frozen.read_bytes())
    assert cli_mod.main(command) == 1  # 0.970946 fails the submitted 0.99 limit
    [record] = (tmp_path / report_mod.RECORDS_DIR).glob("*.md")
    assert record.stem == marker.parent.name
    markdown = record.read_text()
    assert "**Status**: fail" in markdown
    assert "blank_pg_min_frac min=0.99 (got 0.970946)" in markdown
    assert f"**Manifest SHA-256**: `{_sha(frozen.read_bytes())}`" in markdown
    assert f"**Retained manifest**: `{frozen.relative_to(tmp_path)}`" in markdown
    assert not marker.exists() and not marker.with_name(report_mod.INCOMPLETE_MARKER).exists()


@pytest.mark.parametrize("input_dir", ["testbench", "frozen"])
def test_printed_commands_resume_each_pending_slice(tmp_path, pending_bank_fleet, capsys, input_dir):
    source = shutil.copytree(_BANK_RETRY / "frozen", tmp_path / input_dir)
    experiment_arg = str(tmp_path if input_dir == "testbench" else source)
    fleet = pending_bank_fleet
    submissions = []
    for supply in ("3.30", "3.63"):
        reason = f"Retry the worker's {supply} V point"
        assert cli_mod.main([
            "run", experiment_arg, "--backend", "klt", "--corners", "fs", "--temps=-40",
            f"--supplies={supply}", "--unit-timeout", "1730", "--subset-reason", reason,
        ]) == 2
        command = shlex.split(capsys.readouterr().err.split("Finish it with: ", 1)[1])
        assert command[:3] == ["python3", "-m", "harness.cli"]
        submissions.append((supply, fleet.job_id, command[3:]))

    older, newer = sorted(tmp_path.glob(f"corners/*/{cli_mod.FLEET_PENDING}"))
    newer_marker = newer.read_bytes()
    assert cli_mod.main(["run", experiment_arg, "--attach"]) == 2
    assert "multiple pending bundles" in capsys.readouterr().err
    assert fleet.attached == 0

    # An explicit resume path must still select the submitted manifest if a
    # nested testbench appears while the jobs are pending.
    shutil.copytree(_BANK_RETRY / "frozen", source / "testbench")
    fleet.state = "done"
    for (supply, job_id, command), marker in zip(submissions, (older, newer), strict=True):
        pending = json.loads(marker.read_bytes())
        assert pending["job_id"] == job_id
        assert shlex.split(pending["resume_command"])[3:] == command
        assert cli_mod.main(command) == 0
        record = tmp_path / report_mod.RECORDS_DIR / f"{marker.parent.name}.md"
        markdown = record.read_text()
        assert f"Justification: Retry the worker's {supply} V point" in markdown
        assert f"batch job(s) {job_id}, worker PDK stamp" in markdown
        assert "1 of 1 requested points completed" in markdown
        deck = f"fs_-40c_{supply}v.spice"
        assert marker.with_name(deck).read_bytes() == (_BANK_RETRY / deck).read_bytes()
        assert not marker.exists() and not marker.with_name(report_mod.INCOMPLETE_MARKER).exists()
        if marker == older:
            assert cli_mod.main(command) == 2  # a completed ID cannot fall through to the other job
            assert newer.read_bytes() == newer_marker
    assert fleet.attached == 2


def test_disposable_one_point_slice_runs_locally(one_point_slice, tmp_path, monkeypatch):
    unit_id = "tt_27c_3.30v"
    fleet = _FakeFleet(logs={unit_id: (_REAL_RUN / f"{unit_id}.log").read_text()})

    def local_klt(args, *, timeout, **kwargs):
        unit_budget = json.loads(Path(args[0]).read_text())["options"]["timeout_s"]
        assert unit_budget == 3600 and timeout > unit_budget
        return fleet(args, timeout=timeout, **kwargs)

    monkeypatch.setattr(fleet_mod, "_klt", local_klt)

    assert cli_mod.main([*one_point_slice, "--no-write", "--unit-timeout", "3600"]) == 0
    [report] = (tmp_path / "_build").glob("fleet-*/report.json")
    assert json.loads(report.read_text())["backend"] == "local"
    assert not fleet.shipped
    assert not (tmp_path / report_mod.EVIDENCE_DIR).exists()
    assert not (tmp_path / report_mod.RECORDS_DIR).exists()


def test_recorded_one_point_slice_enforces_job_ceiling(one_point_slice, monkeypatch, capsys):
    monkeypatch.setattr(fleet_mod, "_klt", lambda *a, **kw: pytest.fail("job launched"))
    args = [*one_point_slice, "--subset-reason", "retry", "--unit-timeout", "3481"]
    assert cli_mod.main(args) == 2
    assert "whole-job ceiling" in capsys.readouterr().err


def _args(*extra: str) -> argparse.Namespace:
    return cli_mod.build_parser().parse_args(
        ["run", "x", "--backend", "klt", "--unit-timeout", "30", "--fleet-wait-s", "1", *extra]
    )


def _units() -> list[fleet_mod.Unit]:
    """Two plain units and a seeded one (a wrapper plus its staged circuit)."""
    tt, ff = (corners_mod.CORNERS[name] for name in ("tt", "ff"))
    plain = [corners_mod.PvtPoint(corner, 27.0, 3.3) for corner in (tt, ff)]
    units = [
        fleet_mod.Unit(p, f"* plain deck {p.corner_id}\n.control\nmeas\n.endc\n.end\n")
        for p in plain
    ]
    seeded = fleet_mod.sample_point(plain[0], 0, 1001)
    units.append(fleet_mod.seeded(seeded, "* circuit\n.control\nmeas\n.endc\n.end\n", 1001))
    return units


def _submitted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fleet: _FakeFleet, units: list
) -> tuple[dict, Path, tb_mod.Testbench]:
    """Submit ``units`` by the real submit path against ``fleet`` and leave the
    job pending: its marker, the reserved bundle and a tb owning the
    experiment (the scratch run directory lives under the experiment too)."""
    monkeypatch.setattr(fleet_mod, "_klt", fleet)
    monkeypatch.setattr(fleet_mod, "wait_for_job", lambda run, job_id, max_wait_s: fleet.state)
    tb = dataclasses.replace(
        _load("bus_leakage"), directory=tmp_path / "experiment" / "testbench", measure={"i_leak": "A"}
    )
    bundle = tb.experiment_dir / report_mod.EVIDENCE_DIR / _RECORD
    bundle.mkdir(parents=True)
    (bundle / report_mod.INCOMPLETE_MARKER).write_text("reserved\n")
    assert cli_mod._fleet_run(_args(), tb, _PDK_STANDIN, units, _RECORD, bundle, "run") == 2
    return cli_mod._read_pending(bundle), bundle, tb


def _reattach(tb, bundle: Path, units: list, capsys) -> tuple[object, str]:
    """``--attach`` with ``units`` recomposed from "the current checkout":
    what ``_fleet_run`` returned (the collected run and job id, or its exit
    code) and the run's stderr."""
    outcome = cli_mod._fleet_run(
        _args("--attach"), tb, _PDK_STANDIN, units, _RECORD, bundle, "run",
        pending=cli_mod._read_pending(bundle),
    )
    return outcome, capsys.readouterr().err


def _deck(run_dir: Path, unit: fleet_mod.Unit) -> bytes:
    return (run_dir / "decks" / f"{unit.id}.spice").read_bytes()


def _staged(run_dir: Path) -> bytes:
    return (run_dir / "decks" / _STAGED).read_bytes()


def _unbound(pending: dict, bundle: Path) -> None:
    """Rewrite the marker the way a bundle marked before the binding was
    written looks: record id, job, run directory and request digest only."""
    marker = {k: v for k, v in pending.items() if k not in ("inputs", "resume_command")}
    (bundle / cli_mod.FLEET_PENDING).write_text(json.dumps(marker))


def test_pending_marker_binds_the_decks_and_staged_inputs_the_job_shipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The binding is what ``klt sim`` staged, decks and staged circuits
    alike; the request digest alone cannot see a same-name edit."""
    units = _units()
    fleet = _FakeFleet(state="pending")
    pending, _bundle, _tb = _submitted(monkeypatch, tmp_path, fleet, units)
    run_dir = Path(pending["run_dir"])
    plain, other, seeded = units
    assert pending["inputs"] == {
        plain.id: {"deck": _sha(fleet.shipped[plain.id]), "inputs": {}},
        other.id: {"deck": _sha(fleet.shipped[other.id]), "inputs": {}},
        seeded.id: {
            "deck": _sha(fleet.shipped[seeded.id]),
            "inputs": {_STAGED: _sha(fleet.staged[_STAGED])},
        },
    }
    assert pending["inputs"][plain.id]["deck"] == _sha(_deck(run_dir, plain))
    assert pending["inputs"][seeded.id]["inputs"][_STAGED] == _sha(_staged(run_dir))
    edited = [dataclasses.replace(plain, deck="* edited\n" + plain.deck), *units[1:]]
    document = fleet_mod.request_document(edited, pdk=_PDK_STANDIN, timeout_s=30.0)
    assert fleet_mod.document_sha256(document) == pending["request_sha256"]


@pytest.mark.parametrize("run_dir_kept", [True, False])
def test_reattach_of_an_unchanged_run_archives_the_submitted_bytes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir_kept: bool
) -> None:
    """An unchanged checkout collects the job whether or not the scratch run
    directory survived, and the bundle holds the shipped bytes."""
    units = _units()
    fleet = _FakeFleet(state="pending")
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    if not run_dir_kept:
        shutil.rmtree(pending["run_dir"])
    fleet.state = "done"
    run, job_id = cli_mod._fleet_run(
        _args("--attach"), tb, _PDK_STANDIN, units, _RECORD, bundle, "run", pending=pending
    )
    assert job_id == pending["job_id"] == fleet.job_id and fleet.attached == 1
    results = fleet_mod.results(run, tb, log_dir=bundle)
    assert [r.status for r in results] == ["ok"] * 3
    for unit in units:
        archived = (bundle / f"{unit.id}.spice").read_bytes()
        assert archived == fleet.shipped[unit.id] == unit.deck.encode()
        assert run.unit_report(unit.id)["deck_sha256"] == _sha(archived)
    assert (bundle / _STAGED).read_bytes() == fleet.staged[_STAGED]


def test_reattach_refuses_an_edited_deck_with_the_same_unit_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reproduction: a comment added to a deck keeps the request digest,
    and used to be archived beside the job's log as the deck that ran."""
    units = _units()
    fleet = _FakeFleet(state="pending")
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    submitted = _deck(Path(pending["run_dir"]), units[0])
    fleet.state = "done"
    edited = [
        dataclasses.replace(units[0], deck="* edited after submission\n" + units[0].deck),
        *units[1:],
    ]
    outcome, err = _reattach(tb, bundle, edited, capsys)
    assert outcome == 2, err
    assert "tt_27c_3.30v" in err and "stays marked" in err and bundle.as_posix() in err
    assert fleet.attached == 0
    assert _deck(Path(pending["run_dir"]), units[0]) == submitted
    assert cli_mod._read_pending(bundle) == pending
    assert (bundle / report_mod.INCOMPLETE_MARKER).read_text() == "reserved\n"
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert not isinstance(outcome, int), err
    run, _job_id = outcome
    fleet_mod.results(run, tb, log_dir=bundle)
    assert (bundle / "tt_27c_3.30v.spice").read_bytes() == submitted


def test_reattach_refuses_an_edited_staged_circuit_behind_an_unchanged_wrapper(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The worker's digest covers a seeded unit's wrapper only, so an edited
    circuit behind it is caught by the binding alone."""
    units = _units()
    fleet = _FakeFleet(state="pending")
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    submitted = _staged(Path(pending["run_dir"]))
    fleet.state = "done"
    edited = [
        units[0],
        units[1],
        dataclasses.replace(units[2], inputs={_STAGED: b"* edited\n.end\n"}),
    ]
    document = fleet_mod.request_document(edited, pdk=_PDK_STANDIN, timeout_s=30.0)
    assert fleet_mod.document_sha256(document) == pending["request_sha256"]
    outcome, err = _reattach(tb, bundle, edited, capsys)
    assert outcome == 2, err
    assert "tt_mc1001_27c_3.30v" in err and _STAGED in err and "stays marked" in err
    assert fleet.attached == 0
    assert _staged(Path(pending["run_dir"])) == submitted
    assert cli_mod._read_pending(bundle) == pending


def test_reopening_a_seeded_run_refuses_an_edited_circuit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The wrapper is unchanged, so the report still matches: only the binding
    stops an edited circuit being archived as the one that ran."""
    units = _units()
    fleet = _FakeFleet(state="pending")
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    fleet.state = "done"
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert not isinstance(outcome, int), err
    run_dir, binding = Path(pending["run_dir"]), pending["inputs"]
    edited = [*units[:2], dataclasses.replace(units[2], inputs={_STAGED: b"* edited\n.end\n"})]
    with pytest.raises(fleet_mod.FleetError, match="staged input"):
        fleet_mod.read_run(run_dir, edited, binding=binding)
    for reopened in (edited, units):
        with pytest.raises(fleet_mod.FleetError, match="no input binding"):
            fleet_mod.read_run(run_dir, reopened)
    assert fleet_mod.read_run(run_dir, units, binding=binding).report is not None
    assert fleet_mod.read_run(run_dir, units[:2]).report is not None


def test_reattach_refuses_a_report_that_ran_another_deck(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The binding holds, but the worker's own digest names another deck: the
    measurements are not evidence about the submitted one, so neither the
    reattachment nor a later ``read_run`` of the collected run may record it."""
    fleet = _FakeFleet(
        state="pending", ran=lambda _id, shipped: b"* another deck\n" + shipped
    )
    units = _units()
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    fleet.state = "done"
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert outcome == 2, err
    assert fleet.attached == 1 and "the fleet ran" in err and "stays marked" in err
    assert cli_mod._read_pending(bundle) == pending
    with pytest.raises(fleet_mod.FleetError, match="the fleet ran"):
        fleet_mod.read_run(Path(pending["run_dir"]), units)


def test_a_job_that_never_ran_is_still_collected_as_failed_units(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A job that failed before any deck ran is reported with every unit
    errored and no digest: nothing is attributed to a deck, so it is graded
    failed as before. A pass without a digest cannot be tied to a deck."""
    units = _units()
    fleet = _FakeFleet(state="pending", dead=True)
    _pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    fleet.state = "done"
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert not isinstance(outcome, int), err
    run, _job_id = outcome
    results = fleet_mod.results(run, tb, log_dir=bundle)
    assert [r.status for r in results] == ["failed"] * 3
    run.report["units"][0]["status"] = "pass"
    with pytest.raises(fleet_mod.FleetError, match="without naming the deck"):
        fleet_mod.check_report(run)


def test_an_old_pending_bundle_is_tied_to_its_submission_by_the_fleet_digest_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bundle marked before the binding existed has no digests of its own:
    its decks are checked against the worker's, and its submission copy on
    disk is not recomposed over before that check."""
    units = _units()[:2]
    fleet = _FakeFleet(
        state="pending", ran=lambda _id, shipped: b"* another deck\n" + shipped
    )
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    _unbound(pending, bundle)
    pending = cli_mod._read_pending(bundle)
    assert "inputs" not in pending
    submitted = _deck(Path(pending["run_dir"]), units[0])
    fleet.state = "done"
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert outcome == 2 and "the fleet ran" in err, err
    assert fleet.attached == 1
    assert _deck(Path(pending["run_dir"]), units[0]) == submitted
    assert cli_mod._read_pending(bundle) == pending
    fleet.ran = None
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert not isinstance(outcome, int), err
    run, _job_id = outcome
    fleet_mod.results(run, tb, log_dir=bundle)
    assert (bundle / "tt_27c_3.30v.spice").read_bytes() == submitted


def test_an_old_pending_bundle_whose_run_directory_is_gone_is_rebuilt_for_the_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run directory is scratch: without it the recomposition is staged
    for ``--attach`` and still has to match the worker's digests."""
    units = _units()[:2]
    fleet = _FakeFleet(state="pending")
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    _unbound(pending, bundle)
    shutil.rmtree(pending["run_dir"])
    fleet.state = "done"
    fleet.ran = lambda _id, shipped: b"* another deck\n" + shipped
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert outcome == 2 and "the fleet ran" in err, err
    assert cli_mod._read_pending(bundle)["job_id"] == pending["job_id"]
    fleet.ran = None
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert not isinstance(outcome, int), err
    run, _job_id = outcome
    for unit in units:
        assert fleet_mod.unit_digests(unit)["deck"] == run.unit_report(unit.id)["deck_sha256"]


def test_an_old_pending_bundle_needs_a_worker_digest_for_every_deck(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without a binding, a unit the report gives no digest for is tied to
    nothing: a same-id edit must not replace the submitted copy."""
    units = _units()[:2]
    fleet = _FakeFleet(state="pending", dead=True)
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    _unbound(pending, bundle)
    pending = cli_mod._read_pending(bundle)
    submitted = _deck(Path(pending["run_dir"]), units[0])
    fleet.state = "done"
    edited = [dataclasses.replace(units[0], deck="* edited\n" + units[0].deck), units[1]]
    outcome, err = _reattach(tb, bundle, edited, capsys)
    assert outcome == 2 and "does not name the deck" in err, err
    assert _deck(Path(pending["run_dir"]), units[0]) == submitted
    assert cli_mod._read_pending(bundle) == pending
    assert not list(bundle.glob("*.spice"))


def test_an_old_seeded_pending_bundle_cannot_be_tied_to_its_circuits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No binding and a staged circuit: the worker's digest covers the wrapper
    only, so the job is refused up front and left pending."""
    units = _units()
    fleet = _FakeFleet(state="pending")
    pending, bundle, tb = _submitted(monkeypatch, tmp_path, fleet, units)
    _unbound(pending, bundle)
    pending = cli_mod._read_pending(bundle)
    circuit = _staged(Path(pending["run_dir"]))
    fleet.state = "done"
    outcome, err = _reattach(tb, bundle, units, capsys)
    assert outcome == 2, err
    assert "staged" in err and "stays marked" in err
    assert fleet.attached == 0
    assert _staged(Path(pending["run_dir"])) == circuit
    assert cli_mod._read_pending(bundle) == pending


def test_replay_of_a_committed_run_is_recorded_only_from_its_own_decks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The reproduction with captured fleet data, through the CLI: two
    committed bus-leakage units' decks, report and logs stand in for the
    fleet, and ``_fleet_units`` is what "the current checkout" composes. A
    reattachment from an edited deck records nothing and leaves the bundle
    pending; one from the submission's own inputs finishes it."""
    pdk = _pdk()
    tb = dataclasses.replace(
        _load("bus_leakage"), directory=tmp_path / "experiment" / "testbench"
    )
    experiment = tb.experiment_dir
    ids = ("tt_-40c_2.97v", "ff_-40c_2.97v")
    points = [
        corners_mod.PvtPoint(corners_mod.CORNERS[corner], -40.0, 2.97) for corner in ("tt", "ff")
    ]
    assert [p.corner_id for p in points] == list(ids)
    decks = {unit_id: (_REAL_RUN / f"{unit_id}.spice").read_text() for unit_id in ids}
    logs = {unit_id: (_REAL_RUN / f"{unit_id}.log").read_text() for unit_id in ids}
    submitted = [fleet_mod.Unit(point, decks[point.corner_id]) for point in points]
    recomposed = submitted
    fleet = _FakeFleet(state="pending", logs=logs)
    monkeypatch.setattr(cli_mod, "load", lambda *_a, **_k: tb)
    monkeypatch.setattr(cli_mod, "_resolve_pdk", lambda: pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_a, **_k: ("ngspice-47", {}))
    monkeypatch.setattr(cli_mod, "_fleet_units", lambda *_a, **_k: recomposed)
    monkeypatch.setattr(fleet_mod, "_klt", fleet)
    monkeypatch.setattr(fleet_mod, "wait_for_job", lambda run, job_id, max_wait_s: fleet.state)

    def run(*extra: str) -> int:
        return cli_mod.main(
            ["run", "x", "--backend", "klt", "--fleet-wait-s", "1", "--subset-reason",
             "two units of the grid, offline replay", *extra]
        )

    assert run() == 2, "the job is still pending when the wait ends"
    corners = experiment / report_mod.EVIDENCE_DIR
    bundle = next(corners.glob(f"*/{cli_mod.FLEET_PENDING}")).parent
    incomplete = (bundle / report_mod.INCOMPLETE_MARKER).read_text()
    fleet.state = "done"
    recomposed = [
        fleet_mod.Unit(points[0], "* edited after submission\n" + decks[ids[0]]), submitted[1]
    ]
    assert run("--attach") == 2
    assert fleet.attached == 0
    assert not (experiment / report_mod.RECORDS_DIR).exists()
    assert not (experiment / report_mod.SNAPSHOT_DIR).exists()
    assert (bundle / report_mod.INCOMPLETE_MARKER).read_text() == incomplete
    assert (bundle / cli_mod.FLEET_PENDING).is_file()
    assert not list(bundle.glob("*.spice"))
    recomposed = submitted
    assert run("--attach") in (0, 1)
    assert fleet.attached == 1
    report = json.loads((bundle / "klt-sim-report.json").read_text())
    for unit_id in ids:
        archived = (bundle / f"{unit_id}.spice").read_bytes()
        assert archived == fleet.shipped[unit_id] == decks[unit_id].encode()
        assert next(e for e in report["units"] if e["id"] == unit_id)["deck_sha256"] == _sha(
            archived
        )
    [record] = (experiment / report_mod.RECORDS_DIR).glob("*.md")
    markdown = record.read_text()
    assert "**Wall time**:" in markdown
    assert "**Summed unit durations**: 0.5s" in markdown
    assert "**Remote elapsed time**: 32.0s" in markdown
    assert not (bundle / cli_mod.FLEET_PENDING).exists()
    assert not (bundle / report_mod.INCOMPLETE_MARKER).exists()


def _klt_process(fleet: _FakeFleet, *, stamped: bool = True, transport_error: bool = False):
    """``fleet`` behind the subprocess boundary, exit code and all, so the
    real ``fleet._klt`` judges it: exit 4 with the deck report when a unit did
    not pass, exit 1 with an error envelope when the attach itself fails."""

    real = subprocess.run

    def run(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
        if argv[:2] != [fleet_mod.KLT, "sim"]:
            return real(argv, **kwargs)
        args = argv[2:-2]  # drop ``klt sim`` and ``--format json``
        if transport_error and "--attach" in args:
            envelope = {"error": {"code": "batch_transport", "message": "unreachable"}}
            return subprocess.CompletedProcess(argv, 1, "", json.dumps(envelope))
        envelope = fleet(args)
        code = 0
        if envelope.get("mode") == "decks":
            code = 4 if envelope["status"] != "pass" else 0
            if not stamped:
                envelope["environment"]["remote"].pop("worker_environment")
                Path(args[args.index("--report-out") + 1]).write_text(json.dumps(envelope))
        return subprocess.CompletedProcess(argv, code, json.dumps(envelope), "")

    return run


@pytest.mark.parametrize("has_receipt", [True, False])
@pytest.mark.parametrize("stamped", [True, False])
def test_a_terminal_error_report_on_exit_4_leaves_the_job_no_longer_pending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stamped: bool, has_receipt: bool
) -> None:
    """``klt sim`` exits 4 with the report of a job that died. With the
    worker's identity it is recorded as failed units; without it no record can
    be made and the marker is retired. A transport error stays retryable.
    Both dispositions publish the submit receipt, when the run has one, without
    its bucket name, and leave the scratch receipt alone."""
    pdk = _pdk()
    tb = dataclasses.replace(
        _load("bus_leakage"), directory=tmp_path / "experiment" / "testbench"
    )
    experiment = tb.experiment_dir
    units = [
        fleet_mod.Unit(
            corners_mod.PvtPoint(corners_mod.CORNERS[corner], -40.0, 2.97),
            (_REAL_RUN / f"{corner}_-40c_2.97v.spice").read_text(),
        )
        for corner in ("tt", "ff")
    ]
    fleet = _FakeFleet(state="pending", dead=True)
    monkeypatch.setattr(cli_mod, "load", lambda *_a, **_k: tb)
    monkeypatch.setattr(cli_mod, "_resolve_pdk", lambda: pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_a, **_k: ("ngspice-47", {}))
    monkeypatch.setattr(cli_mod, "_fleet_units", lambda *_a, **_k: units)
    monkeypatch.setattr(fleet_mod, "wait_for_job", lambda run, job_id, max_wait_s: fleet.state)

    def run(*extra: str, **process) -> int:
        monkeypatch.setattr(
            fleet_mod.subprocess, "run", _klt_process(fleet, stamped=stamped, **process)
        )
        return cli_mod.main(
            ["run", "x", "--backend", "klt", "--fleet-wait-s", "1", "--subset-reason",
             "two units of the grid, offline replay", *extra]
        )

    assert run() == 2
    pending_marker = next(experiment.glob(f"**/{cli_mod.FLEET_PENDING}"))
    bundle, marker = pending_marker.parent, pending_marker.read_text()
    fleet.state = "failed"
    assert run("--attach", transport_error=True) == 2
    assert pending_marker.read_text() == marker

    scratch = Path(json.loads(marker)["run_dir"]) / "submit-receipt.json"
    submitted = scratch.read_bytes()
    if not has_receipt:
        scratch.unlink()
    assert run("--attach") == 1
    published = bundle / "submit-receipt.json"
    if has_receipt:
        assert scratch.read_bytes() == submitted and _BUCKET.encode() in submitted
        assert _BUCKET not in published.read_text()
        assert json.loads(published.read_text()) == {
            **json.loads(submitted),
            "bucket": "<bucket>",
            "job_uri": f"s3://<bucket>/jobs/{fleet.job_id}",
        }
    else:
        assert not scratch.exists() and not published.exists()
    assert not pending_marker.exists()
    assert (bundle / "klt-sim-report.json").is_file()
    records = list((experiment / report_mod.RECORDS_DIR).glob("*.md"))
    if stamped:
        assert len(records) == 1 and not (bundle / report_mod.INCOMPLETE_MARKER).exists()
    else:
        assert not records and (bundle / report_mod.INCOMPLETE_MARKER).is_file()
        assert (bundle / cli_mod.FLEET_UNRECORDABLE).read_text() == marker
        assert run("--attach") == 2 and fleet.attached == 1


def test_a_seeded_campaign_cannot_run_on_the_local_runner(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("KLT_SIM_BACKEND", "")
    monkeypatch.setattr(cli_mod, "load", lambda *_a, **_k: _load("cbcm_floor"))
    monkeypatch.setattr(cli_mod, "_resolve_pdk", _pdk)
    monkeypatch.setattr(cli_mod, "_toolchain_preflight", lambda *_a, **_k: ("ngspice-47", {}))
    monkeypatch.setattr(cli_mod, "run_grid", lambda *_a, **_k: pytest.fail("grid launched"))
    args = cli_mod.build_parser().parse_args(
        ["run", "benches/rf_infra/cbcm_floor", "--backend", "local", "--no-write"]
    )
    assert cli_mod.cmd_run(args) == 2
    assert "needs --backend klt" in capsys.readouterr().err
    args = cli_mod.build_parser().parse_args(
        ["run", "benches/rf_infra/cbcm_floor", "--sabotage", "--backend", "local"]
    )
    assert cli_mod.cmd_run(args) == 2
    assert "--sabotage runs the local runner" in capsys.readouterr().err


def test_point_narrowing_needs_no_write_and_a_real_point() -> None:
    tb = _load("bus_leakage")
    points = _grid(tb)
    selected = corners_mod.resolve_corners(list(tb.corners))
    base = ["run", "x", "--point", "tt,27,3.3"]
    args = cli_mod.build_parser().parse_args(base)
    assert cli_mod._narrow_to_point(args, selected, points) is None
    args = cli_mod.build_parser().parse_args([*base, "--no-write"])
    narrow = cli_mod._narrow_to_point(args, selected, points)
    assert [p.corner_id for p in narrow] == ["tt_27c_3.30v"]
    for bad in ("tt,27", "zz,27,3.3", "tt,27,4.0"):
        args = cli_mod.build_parser().parse_args(["run", "x", "--point", bad, "--no-write"])
        assert cli_mod._narrow_to_point(args, selected, points) is None, bad


def test_temperature_slice_is_a_subset_of_the_manifest() -> None:
    tb = _load("bus_leakage")
    pick = lambda *extra: cli_mod._select_temperatures(
        cli_mod.build_parser().parse_args(["run", "x", *extra]), tb
    )
    assert pick() == [-40, 27, 125]
    assert pick("--temps=125,-40") == [-40, 125]
    for bad in ("--temps=85", "--temps=", "--temps=hot"):
        assert pick(bad) is None, bad


def test_supply_slice_is_a_subset_of_the_manifest() -> None:
    tb = _load("bus_leakage")
    pick = lambda *extra: cli_mod._select_supplies(
        cli_mod.build_parser().parse_args(["run", "x", *extra]), tb
    )
    assert pick() == [2.97, 3.3, 3.63]
    assert pick("--supplies=3.63,3.3") == [3.3, 3.63]
    for bad in ("--supplies=5", "--supplies=", "--supplies=hi"):
        assert pick(bad) is None, bad


def test_grid_of_the_bus_benches_is_the_mandated_matrix() -> None:
    for slug in ("bus_leakage", "bus_on_state"):
        points = _grid(_load(slug))
        assert len(points) == 45
        assert {p.corner.name for p in points} == {"tt", "ff", "ss", "fs", "sf"}
        assert {p.temp_c for p in points} == {-40.0, 27.0, 125.0}
        assert {p.vdd for p in points} == {2.97, 3.3, 3.63}
    floor = _grid(_load("cbcm_floor"))
    assert {(p.temp_c, p.vdd) for p in floor} == {(27.0, 3.3)} and len(floor) == 5


def test_evidence_in_every_committed_record_names_its_reference(tmp_path: Path) -> None:
    records = sorted((RF_INFRA).glob("*/records/*.md"))
    assert len(records) >= 4
    for record in records:
        text = record.read_text()
        for line in ("- **Structure**: `RF-INFRA`", "- **Question**: ", "- **On-die reference**: ",
                     "- **Claim scope**: "):
            assert line in text, f"{record.name}: {line}"
        bundle = record.parent.parent / "corners" / record.stem
        assert bundle.is_dir(), record.name
        assert not (bundle / "INCOMPLETE").exists(), record.name


def test_sim_toolchain_pins_are_satisfied_on_this_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``sim/toolchain.json`` pins the PDK revision, the ngspice floor and the
    Python floor; a run refuses to start on drift, so the pins must hold here."""
    pdk = _pdk()
    pins = toolchain_mod.load_pins(SIM_DIR)
    assert pins["pdk_version"] == "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"
    assert pins["ngspice_min_major"] >= 46 and pins["python_min"] == "3.12"
    if shutil.which("ngspice") is None:
        pytest.skip("ngspice not on PATH")
    drifts = toolchain_mod.check(pdk.version, runner.ngspice_version(), platform.python_version(), pins)
    assert drifts == [], toolchain_mod.format_drifts(drifts)
    with pytest.raises(toolchain_mod.PinsError):
        toolchain_mod.validate_pins({**pins, "ngspice_min_major": True})
    config = json.loads((SIM_DIR / "pdk.json").read_text())
    assert config["default_variant"] == pdk.variant == "gf180mcuD"


def test_stated_job_timeout_replaces_the_serial_bound(one_point_slice, tmp_path, monkeypatch):
    unit_id = "tt_27c_3.30v"
    fleet = _FakeFleet(logs={unit_id: (_REAL_RUN / f"{unit_id}.log").read_text()})
    monkeypatch.setattr(fleet_mod, "_klt", fleet)

    args = [*one_point_slice, "--subset-reason", "retry", "--unit-timeout", "4000",
            "--job-timeout", "3500"]
    assert cli_mod.main(args) == 0
    [request] = (tmp_path / "_build").glob("fleet-*/request.json")
    assert json.loads(request.read_text())["batch"]["job_timeout_s"] == 3500


def test_stated_job_timeout_stays_under_the_ceiling(one_point_slice, monkeypatch, capsys):
    monkeypatch.setattr(fleet_mod, "_klt", lambda *a, **kw: pytest.fail("job launched"))
    args = [*one_point_slice, "--subset-reason", "retry", "--job-timeout", "3601"]
    assert cli_mod.main(args) == 2
    assert "whole-job ceiling" in capsys.readouterr().err


def test_samples_csv_keeps_every_measurement_it_is_given(tmp_path) -> None:
    point = fleet_mod.sample_point(
        corners_mod.PvtPoint(corners_mod.Corner("tt", ("typical",), "typical"), 27.0, 3.3), 0, 7
    )
    result = runner.PointResult(point, "ok", measurements={"a": 1.5, "b": 2.0})
    fleet_mod._write_samples_csv(tmp_path, [result], ["a", "b"])
    header, row = (tmp_path / "samples.csv").read_text().splitlines()
    assert header == "base_corner,seed,control,corner_id,status,a,b"
    assert row == "tt,7,0,tt_mc7_27c_3.30v,ok,1.5,2.0"
