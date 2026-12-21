# SPDX-License-Identifier: Apache-2.0
"""Pytest suite for the gf180-rf-char additions to ``sim/harness/`` (issue #8):
the GF180MCU-D corner bundles, the ``RfCharExtensions`` evidence schema, the
family-nested experiment discovery, and the pure parts of the ``klt sim``
transport (``sim/harness/fleet.py``). Nothing here launches a simulator or
the batch fleet; the deck-level cases need an installed GF180MCU-D and skip
without one.
"""

from __future__ import annotations

import dataclasses
import json
import platform
import shutil
import subprocess
import sys
import types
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
    assert cli_mod._pending_fleet_run(fake, None) is None
    bundle = tmp_path / "corners" / "20261208-000000-abcdef0"
    bundle.mkdir(parents=True)
    marker = {"record_id": "20261208-000000-abcdef0", "job_id": "klt-sim-x",
              "run_dir": str(tmp_path / "run"), "request_sha256": "00"}
    (bundle / cli_mod.FLEET_PENDING).write_text(json.dumps(marker))
    pending = cli_mod._pending_fleet_run(fake, None)
    assert pending["job_id"] == "klt-sim-x" and pending["bundle"] == bundle
    assert cli_mod._pending_fleet_run(fake, "20261208-000000-abcdef0") == pending
    assert cli_mod._pending_fleet_run(fake, "20261208-000000-other00") is None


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
