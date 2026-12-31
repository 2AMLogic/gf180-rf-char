# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the rf_cap_res benches and their `klt sim` transport.

Covers what can be checked without a simulation grid: every experiment is a
valid harness testbench whose control block names only devices and nodes the
fragment defines, the fleet transport produces self-contained decks and
grades exactly like the harness's local runner, the seeded campaign is the
documented size, and the charge-form MOSCAP used by the RF-S bench has the
same C(V) as the PDK compact model it replaces (one local ngspice run).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM = ROOT / "sim"
BENCH_DIR = SIM / "benches" / "rf_cap_res"
for path in (SIM, BENCH_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from benches import klt_decks as kd  # noqa: E402
from benches.rf_cap_res import bench  # noqa: E402
from harness import corners, fleet, report, runner  # noqa: E402


def _identifiers(text: str) -> list[tuple[str, str]]:
    return re.findall(r"\b([vi])\(\s*([A-Za-z_][\w]*)\s*\)", text)


def _fragment_words(fragment: str) -> set[str]:
    return set(re.findall(r"[A-Za-z_][\w]*", fragment))


@pytest.mark.parametrize("experiment", bench.EXPERIMENTS)
def test_experiment_is_a_valid_harness_testbench(experiment: str) -> None:
    tb = bench.load(experiment)
    assert tb.nominal_supply_v == 3.3 and tb.supply_tolerance == 0.10
    expected_temps = {
        bench.FLOOR: (bench.FLOOR_TEMPERATURE_C,),
        bench.HEADS: bench.HEADS_TEMPERATURES_C,
    }.get(experiment, bench.TEMPERATURES_C)
    assert tuple(tb.temperatures_c) == expected_temps
    assert tb.evidence.record_kind == "corner-matrix"
    assert tb.evidence.structure_id.strip() and tb.evidence.question.strip()
    assert tb.evidence.on_die_reference.strip(), (
        "every structure ships its on-die reference"
    )
    assert (tb.evidence.monte_carlo is not None) == (
        experiment in (bench.FLOOR, bench.HEADS)
    )
    assert tb.checks, "a corner-matrix record needs at least one executable limit"
    assert experiment == bench.HEADS or "win_cycles" in tb.checks, (
        "the window-alignment self-check guards a silently skipped tran"
    )


@pytest.mark.parametrize("experiment", bench.EXPERIMENTS)
def test_control_block_names_only_fragment_devices_and_nodes(experiment: str) -> None:
    tb = bench.load(experiment)
    fragment = tb.captured_netlist().decode("utf-8")
    words = _fragment_words(fragment)
    devices = {
        line.split()[0].lower()
        for line in fragment.splitlines()
        if line and line[0] not in "*+."
    }
    for text in [*tb.analyses, *tb.measure.values()]:
        for kind, name in _identifiers(text):
            if kind == "i":
                assert name.lower() in devices, (
                    f"{experiment}: unknown source {name} in {text!r}"
                )
            else:
                assert name in words, f"{experiment}: unknown node {name} in {text!r}"
    assert experiment == bench.HEADS or any(
        line.startswith("tran") for line in tb.analyses
    )


def test_portable_deck_is_self_contained() -> None:
    pdk = kd.resolve_pdk()
    tb = bench.load("rf_m")
    point = corners.PvtPoint(bench.corners(["tt"])[0], 27.0, 3.3)
    deck = fleet.portable_deck(tb, pdk, point)
    assert str(pdk.path) not in deck and "/home/" not in deck and "/Users/" not in deck
    assert (
        f'"$PDK_ROOT/{pdk.variant}/libs.tech/ngspice/sm141064.ngspice" typical' in deck
    )
    assert ".include" in deck and tb.netlist.name not in deck, (
        "only the PDK design include remains"
    )
    assert tb.captured_netlist().decode("utf-8").splitlines()[0] in deck, (
        "the fragment is inlined"
    )
    assert ".param vdd_val=3.3" in deck and ".param temp_c=27.0" in deck
    assert "Xmim10 vss dut_mim10 cap_mim_2f0_m4m5_noshield" in deck
    for section in bench.SECTIONS["tt"]:
        assert f'sm141064.ngspice" {section}' in deck
    assert deck.rstrip().endswith(".end")


@pytest.mark.parametrize(
    ("experiment", "point", "seed", "param"),
    [
        (bench.FLOOR, ("ss", bench.SEED_BASE + 3), bench.SEED_BASE + 3,
         "sw_stat_mismatch=1"),
        (bench.FLOOR, ("ss", 2), 2, "sw_stat_mismatch=0"),
        (bench.HEADS, ("mc", 27.0, 3.3), bench.SEED_BASE, "sw_stat_global=1"),
    ],
)
def test_seeded_planner_sets_seed_before_sourcing_the_circuit(
    experiment: str, point: tuple, seed: int, param: str
) -> None:
    _, (unit,) = bench.plan(experiment, ["ss"], point)
    name = f"{unit.id}.dut.cir"
    lines = unit.deck.splitlines()
    # submitted bytes: accepted jobs are verified against this exact header
    assert lines[0] == f"* seeded wrapper (sim/benches/klt_decks.py), seed {seed}"
    assert lines[lines.index(".control") + 1] == f"setseed {seed}"
    assert lines[lines.index(".control") + 2] == f"source {name}"
    assert unit.deck.count(".control") == 1 and unit.deck.rstrip().endswith(".end")
    assert list(unit.inputs) == [name]
    dut = unit.inputs[name].decode("utf-8")
    assert dut.rstrip().endswith(".end") and ".control" not in dut
    assert f".param {param}" in dut
    if experiment == bench.FLOOR:
        assert "m_dc_err" in unit.deck
        assert "tran 0.1n $tstop $tstart 0.5n" in unit.deck


def test_harness_seeded_unit_keeps_its_wrapper_header() -> None:
    base = corners.PvtPoint(bench.corners(["ss"])[0], 27.0, 3.3)
    point = fleet.sample_point(base, 0, 4242)
    unit = fleet.seeded(point, "* c\n.control\nop\n.endc\n.end\n", 4242)
    assert unit.deck.splitlines()[0] == (
        "* seeded wrapper (sim/harness/fleet.py), seed 4242"
    )
    assert list(unit.inputs) == [f"{point.corner_id}.dut.cir"]


def _fake_run(
    tmp_path: Path, stdout: str, status: str = "pass", exit_code: int | None = 0
) -> kd.Run:
    point = corners.PvtPoint(bench.corners(["tt"])[0], 27.0, 3.3)
    unit = kd.Unit(point, "* deck\n.end\n")
    outdir = tmp_path / "klt-sim" / point.corner_id
    outdir.mkdir(parents=True)
    (outdir / "stdout.bin").write_text(stdout)
    (outdir / "stderr.bin").write_text("")
    (tmp_path / "request.json").write_text("{}")
    (tmp_path / "report.json").write_text(
        json.dumps(
            {
                "mode": "decks",
                "status": status,
                "units": [
                    {
                        "id": point.corner_id,
                        "status": status,
                        "exit_code": exit_code,
                        "deck_sha256": hashlib.sha256(unit.deck.encode()).hexdigest(),
                        "duration_s": 0.5,
                        "stdout": f"{point.corner_id}/stdout.bin",
                        "stderr": f"{point.corner_id}/stderr.bin",
                    }
                ],
                "environment": {"engine_version": "ngspice-47"},
            }
        )
    )
    return fleet.read_report(
        kd.Run(
            tmp_path / "request.json",
            tmp_path / "klt-sim",
            tmp_path / "report.json",
            [unit],
        )
    )


def test_to_results_grades_like_the_local_runner(tmp_path: Path) -> None:
    tb = bench.load(bench.FLOOR)
    good = (
        "m_vdd = 3.3\nm_win_cycles = 8\nm_i_a = 1e-7\nm_i_b = 1e-7\nm_dc_err = 1e-18\n"
    )
    results = kd.to_results(
        _fake_run(tmp_path / "ok", good), tb, log_dir=tmp_path / "bundle"
    )
    assert results[0].status == "ok" and results[0].measurements["dc_err"] == 1e-18
    assert (
        tmp_path / "bundle" / f"{results[0].point.corner_id}.log"
    ).read_text().rstrip() == good.rstrip()
    assert (
        tmp_path / "bundle" / f"{results[0].point.corner_id}.spice"
    ).read_text() == "* deck\n.end\n"
    assert results[0].deck == f"{results[0].point.corner_id}.spice"

    partial = kd.to_results(
        _fake_run(tmp_path / "partial", good.replace("m_dc_err = 1e-18\n", "")), tb
    )[0]
    assert partial.status == "failed" and partial.missing == ["dc_err"]

    rejected = (
        good
        + 'Reference value :  1.0e-06tran: too many args.\nError: RHS "x" invalid\n'
    )
    assert (
        kd.to_results(
            _fake_run(tmp_path / "rejected", rejected, status="error", exit_code=1), tb
        )[0].status
        == "failed"
    )
    nonfinite = kd.to_results(
        _fake_run(tmp_path / "nonfinite", good.replace("1e-18", "1e999")), tb
    )[0]
    assert nonfinite.status == "failed" and "nonfinite" in nonfinite.message


def test_changed_deck_is_refused(tmp_path: Path) -> None:
    run = _fake_run(tmp_path, "m_vdd = 3.3\n")
    run.units[0].deck = "* edited deck\n.end\n"
    with pytest.raises(kd.FleetError, match="not the submitted"):
        kd.to_results(run, bench.load(bench.FLOOR), log_dir=tmp_path / "bundle")
    assert not (tmp_path / "bundle").exists()


@pytest.mark.parametrize("experiment", ("rf_r", bench.HEADS))
def test_head_share_strict_upper_bound(experiment: str) -> None:
    tb = bench.load(experiment)
    heads = {
        name: limit
        for name, limit in tb.checks.items()
        if name.startswith("head_frac_")
    }
    assert len(heads) == 5
    point = corners.PvtPoint(bench.corners(["tt"])[0], 27.0, 3.3)
    result = runner.PointResult(point, "ok", dict.fromkeys(heads, 0.02))
    assert {
        f["measurement"] for f in report.evaluate_checks(heads, [result], {})
    } == set(heads)
    result.measurements = dict.fromkeys(heads, math.nextafter(0.02, 0))
    assert report.evaluate_checks(heads, [result], {}) == []


def test_record_uses_only_the_accepted_seeded_submission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    experiment = tmp_path / bench.HEADS
    shutil.copytree(BENCH_DIR / bench.HEADS / "testbench", experiment / "testbench")
    monkeypatch.setattr(bench, "HERE", tmp_path)
    monkeypatch.setattr(bench, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(bench, "HEADS_SEEDS", 1)
    attempts = iter(("job-1", None, "job-2"))
    report_job = "job-1"
    outputs = {}
    measures = bench.load(bench.HEADS).measure

    def fake_klt(args, **_):
        request = Path(args[0])
        decks = json.loads(request.read_text())["decks"]
        if "--submit-only" in args:
            job = next(attempts)
            if job is None:
                raise fleet.FleetError("no capacity")
            outputs[job] = {
                d["id"]: hashlib.sha256(
                    (request.parent / d["deck"]).read_bytes()
                ).hexdigest()
                for d in decks
            }
            return {"job_id": job}
        if "--job-status" in args:
            assert args[args.index("--job-status") + 1] == "job-1"
            return {"state": "done"}
        collected_job = args[args.index("--attach") + 1]
        out = Path(args[args.index("-o") + 1])
        entries = []
        for unit, digest in outputs[collected_job].items():
            log = out / unit / "stdout.bin"
            log.parent.mkdir(parents=True)
            fraction = 0.015 if collected_job == "job-1" else 0.012
            log.write_text("".join(f"m_{key} = {fraction}\n" for key in measures))
            entries.append(
                {
                    "id": unit,
                    "deck_sha256": digest,
                    "status": "pass",
                    "stdout": str(log.relative_to(out)),
                }
            )
        Path(args[args.index("--report-out") + 1]).write_text(
            json.dumps(
                {
                    "mode": "decks",
                    "backend": "batch",
                    "units": entries,
                    "environment": {"remote": {"job_id": report_job}},
                    "status": "pass",
                    "passed": len(entries),
                    "errored": 0,
                }
            )
        )
        return {}

    monkeypatch.setattr(fleet, "_klt", fake_klt)

    def run(action, *args):
        return bench.main([action, bench.HEADS, *args])

    assert run("submit") == run("status") == run("attach") == 0
    root = bench.run_dir(bench.HEADS)
    first = root / "jobs" / "job-1"
    saved = {
        p.relative_to(first): p.read_bytes() for p in first.rglob("*") if p.is_file()
    }
    circuit = experiment / "testbench" / "rf_r_heads.spice"
    original = circuit.read_text()
    assert "r_length=43u" in original
    circuit.write_text(original.replace("r_length=43u", "r_length=86u"))
    assert run("compose") == 0
    assert run("submit") == 1
    assert "no capacity" in capsys.readouterr().err
    assert run("record") == 1
    assert "submitted inputs" in capsys.readouterr().err
    assert not (experiment / "corners").exists()
    assert (root / "latest").resolve() == first
    assert saved == {
        p.relative_to(first): p.read_bytes() for p in first.rglob("*") if p.is_file()
    }

    # The replacement has the same wrappers but different staged circuits.
    assert run("submit") == 0
    assert outputs["job-1"] == outputs["job-2"]
    second = root / "jobs" / "job-2"
    assert run("attach") == 1  # collector returned job-1's report
    assert "job-2" in capsys.readouterr().err
    assert not (second / "collected").exists()
    assert run("record") == 1
    report_job = "job-2"
    assert run("attach") == 0
    # A foreign report on disk must also fail at the publication boundary.
    saved_report = second / "collected" / "report.json"
    good = saved_report.read_bytes()
    saved_report.write_bytes((first / "collected" / "report.json").read_bytes())
    assert run("record") == 1
    assert "job-2" in capsys.readouterr().err
    assert not (experiment / "records").exists()
    saved_report.write_bytes(good)
    staged = next((second / "decks").glob("*.dut.cir"))
    shipped = staged.read_bytes()
    staged.write_bytes(shipped + b"* edited after submission\n")
    assert run("record") == 1
    assert "submitted inputs" in capsys.readouterr().err
    staged.write_bytes(shipped)
    assert run("record") == 0
    (bundle,) = (experiment / "corners").iterdir()
    binding = json.loads((bundle / kd.SUBMITTED).read_text())
    assert binding["job_id"] == report_job
    for unit in outputs[report_job]:
        wrapper = (bundle / f"{unit}.spice").read_text()
        source = re.search(r"^source (.+)$", wrapper, re.M)[1]
        assert (bundle / source).read_bytes() == (
            second / "decks" / source
        ).read_bytes()
        assert (
            hashlib.sha256((bundle / source).read_bytes()).hexdigest()
            == binding["units"][unit]["inputs"][source]
        )
        assert "r_length=86u" in (bundle / source).read_text()
        assert "m_head_frac_pplusu = 0.012" in (bundle / f"{unit}.log").read_text()
    circuit.write_text(original)
    assert run("record", "--job-id", "job-1") == 0


def test_seeded_replay_supplement_resolves_every_source() -> None:
    base = BENCH_DIR / bench.HEADS
    record = "20261229-032020-067d1b4"
    original = base / "corners" / record
    fragment = (original / "frozen" / "rf_r_heads.spice").read_bytes().rstrip()
    with gzip.open(original / "klt-sim.report.json.gz", "rt") as f:
        entries = json.load(f)["units"]
    assert len(entries) == 514
    with tarfile.open(base / "supplements" / record / "replay.tar.gz") as archive:
        assert len(archive.getmembers()) == 2 * len(entries)
        for entry in entries:
            wrapper = archive.extractfile(entry["deck"]).read()
            assert hashlib.sha256(wrapper).hexdigest() == entry["deck_sha256"]
            (source,) = re.findall(rb"^source (.+)$", wrapper, re.M)
            assert source.decode() == entry["id"] + ".dut.cir"
            circuit = archive.extractfile(source.decode()).read()
            expected = fragment
            if entry["id"].startswith("mc_ctrl"):
                expected = fragment.replace(b"sw_stat_global=1", b"sw_stat_global=0")
            assert expected in circuit


def test_divergent_mismatch_off_control_fails() -> None:
    good = {"control_n": bench.FLOOR_CONTROL_SEEDS, "control_spread_f": 0.0}
    assert bench.control_failures({"tt": good}) == []
    bad = {**good, "control_spread_f": 1e-15}
    (failure,) = bench.control_failures({"tt": bad})
    assert failure["kind"] == "control_spread" and "1000.0000 aF" in failure["note"]
    short = {**good, "control_n": 2}
    assert bench.control_failures({"tt": short})


def test_grids_are_the_mandated_matrix_and_the_documented_campaign() -> None:
    _, units = bench.plan("rf_m", list(bench.SECTIONS))
    ids = [u.point.corner_id for u in units]
    assert len(units) == 45 and len(set(ids)) == 45
    assert {u.point.corner.name for u in units} == set(bench.SECTIONS)
    assert {u.point.temp_c for u in units} == set(bench.TEMPERATURES_C)
    assert {u.point.vdd for u in units} == set(bench.SUPPLIES_V)
    _, units = bench.plan(bench.FLOOR, list(bench.SECTIONS))
    seeds = [u for u in units if "_s" in u.point.corner.name]
    controls = [u for u in units if "_ctrl" in u.point.corner.name]
    assert len(seeds) == bench.FLOOR_SEEDS * len(bench.SECTIONS)
    assert len(controls) == bench.FLOOR_CONTROL_SEEDS * len(bench.SECTIONS)
    assert all(
        ".param sw_stat_mismatch=1" in u.inputs[f"{u.id}.dut.cir"].decode()
        for u in seeds
    )
    assert all(
        ".param sw_stat_mismatch=0" in u.inputs[f"{u.id}.dut.cir"].decode()
        for u in controls
    )
    # every unit stages its circuit under its own name: one shared `dut.cir`
    # shipped the last unit's bytes to the whole campaign on the first fleet run
    names = [name for u in units for name in u.inputs]
    assert len(names) == len(set(names))
    assert all(f"source {u.id}.dut.cir" in u.deck for u in units)
    for i, unit in enumerate(seeds):
        lines = unit.deck.splitlines()
        assert (
            lines[lines.index(".control") + 1]
            == f"setseed {bench.SEED_BASE + i % bench.FLOOR_SEEDS}"
        )
        assert lines[lines.index(".control") + 2] == f"source {unit.id}.dut.cir"


def _small_signal_capacitances(
    decks: dict[str, str], biases: list[float]
) -> dict[str, list[float]]:
    env = {**os.environ, "PDK_ROOT": str(kd.resolve_pdk().path.parent)}
    out: dict[str, list[float]] = {}
    with tempfile.TemporaryDirectory() as td:
        for name, deck in decks.items():
            path = Path(td) / f"{name}.cir"
            path.write_text(deck)
            proc = subprocess.run(
                [shutil.which("ngspice"), "-b", str(path)],
                capture_output=True,
                text=True,
                env=env,
                timeout=120,
            )
            values = [
                float(v)
                for v in re.findall(r"(?m)^m_c\d+\s*=\s*([-+0-9.eE]+)", proc.stdout)
            ]
            assert len(values) == len(biases), (
                f"{name}: {proc.stdout[-800:]} {proc.stderr[-400:]}"
            )
            out[name] = values
    return out


@pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice not on PATH")
def test_moscap_charge_form_matches_the_pdk_compact_model() -> None:
    """The RF-S bench replaces cap_nmos_03v3 / cap_nmos_06v0 (PDK c='...tanh(...)', which
    ngspice expands into a stiff current-measure network) by their exact charge
    integral. Small-signal C(V) must agree with the PDK model at every bias."""
    fragment = (BENCH_DIR / "rf_s" / "testbench" / "rf_s.spice").read_text()
    wrappers = fragment[
        fragment.index(".subckt rf_char_moscap03_q") : fragment.index("\nVvdd vdd 0")
    ]
    biases = [0.0, 0.55, 1.1, 1.65, 2.2, 2.75, 3.3]
    decks = {}
    for name, models in (
        ("pdk", ("cap_nmos_03v3", "cap_nmos_06v0")),
        ("charge", ("rf_char_moscap03_q", "rf_char_moscap06_q")),
    ):
        lines = [
            f'.include "$PDK_ROOT/{kd.resolve_pdk().variant}/libs.tech/ngspice/design.ngspice"',
            f'.lib "$PDK_ROOT/{kd.resolve_pdk().variant}/libs.tech/ngspice/sm141064.ngspice" moscap_typical',
        ]
        if name == "charge":
            lines.append(wrappers)
        n = 0
        measures = []
        for model in models:
            for v in biases:
                lines.append(f"Vg{n} g{n} 0 DC {v} AC 1")
                if name == "pdk":
                    lines.append(f"Xd{n} g{n} 0 {model} c_length=10u c_width=10u")
                else:
                    lines.append(f"Xd{n} g{n} 0 {model} l=10u w=10u")
                measures.append(f"let m_c{n} = -imag(i(vg{n}))/(2*pi*1000)")
                measures.append(f"print m_c{n}")
                n += 1
        lines += [".control", "ac lin 1 1000 1000", *measures, "quit", ".endc", ".end"]
        decks[name] = "\n".join(lines) + "\n"
    caps = _small_signal_capacitances(decks, biases * 2)
    for pdk, charge in zip(caps["pdk"], caps["charge"], strict=True):
        assert math.isclose(pdk, charge, rel_tol=1e-3), (pdk, charge)
    plateau = caps["charge"][len(biases) - 1]
    assert 3.8e-13 < plateau < 4.1e-13, (
        f"3.3 V 10x10 plateau near 3.98 fF/um^2, got {plateau:.3e} F"
    )


# Append-only records whose frozen inputs predate the manifest migrations.
_CITED_RECORDS = {
    "rf_m": "20261207-235416-cf74021",
    "rf_s": "20261207-235821-9952f70",
    "rf_r": "20261208-011257-076322f",
    "cbcm_floor": "20261208-012003-bff1a21",
    "rf_r_heads": "20261229-032020-067d1b4",
}


@pytest.mark.parametrize("experiment", sorted(_CITED_RECORDS))
def test_record_manifests_are_the_frozen_copies(experiment: str) -> None:
    """Check the archived input hash and the two documented schema changes."""
    rid = _CITED_RECORDS[experiment]
    base = BENCH_DIR / experiment
    record = (base / "records" / f"{rid}.md").read_text(encoding="utf-8")
    match = re.search(r"\*\*Manifest SHA-256\*\*: `([0-9a-f]{64})`", record)
    assert match, f"{experiment}: record states no manifest SHA"
    frozen_path = base / "corners" / rid / "frozen" / "tb.json"
    assert hashlib.sha256(frozen_path.read_bytes()).hexdigest() == match.group(1)
    frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
    committed = json.loads((base / "testbench" / "tb.json").read_text(encoding="utf-8"))
    frozen.pop("evidence", None)
    committed.pop("evidence", None)
    if experiment in ("rf_r", bench.HEADS):
        # Only equality with 2% grades differently. Keep the original limits
        # bound to their records and pin the exact migration of the live ones.
        for name, limits in frozen["checks"].items():
            if name.startswith("head_frac_"):
                assert limits == {"max": 0.02}
                limits["max_exclusive"] = limits.pop("max")
    assert frozen == committed, f"{experiment}: unexpected manifest change since {rid}"
