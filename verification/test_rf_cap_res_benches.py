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

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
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
from harness import corners, runner  # noqa: E402


def _identifiers(text: str) -> list[tuple[str, str]]:
    return re.findall(r"\b([vi])\(\s*([A-Za-z_][\w]*)\s*\)", text)


def _fragment_words(fragment: str) -> set[str]:
    return set(re.findall(r"[A-Za-z_][\w]*", fragment))


def test_error_regex_matches_harness() -> None:
    assert kd._ERROR_RE.pattern == runner._ERROR_RE.pattern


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
    assert tb.evidence.on_die_reference.strip(), "every structure ships its on-die reference"
    assert (tb.evidence.monte_carlo is not None) == (experiment in (bench.FLOOR, bench.HEADS))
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
    deck = kd.portable_deck(tb, pdk, point)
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


def test_seeded_deck_sets_seed_before_sourcing_the_circuit() -> None:
    pdk = kd.resolve_pdk()
    tb = bench.load(bench.FLOOR)
    point = corners.PvtPoint(bench.corners(["ss"])[0], 27.0, 3.3)
    deck = kd.portable_deck(tb, pdk, point)
    wrapper, inputs = kd.seeded_deck(deck, 4242, "tt_27c_3.30v.dut.cir")
    lines = wrapper.splitlines()
    assert lines[lines.index(".control") + 1] == "setseed 4242"
    assert lines[lines.index(".control") + 2] == "source tt_27c_3.30v.dut.cir"
    assert wrapper.count(".control") == 1 and wrapper.rstrip().endswith(".end")
    dut = inputs["tt_27c_3.30v.dut.cir"].decode("utf-8")
    assert dut.rstrip().endswith(".end") and ".control" not in dut
    assert ".param sw_stat_mismatch=1" in dut
    assert "m_dc_err" in wrapper and "tran 0.1n $tstop $tstart 0.5n" in wrapper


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
    run = kd.read_run(tmp_path, [unit])
    return run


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
    with pytest.raises(kd.FleetError, match="deck_sha256"):
        kd.to_results(run, bench.load(bench.FLOOR), log_dir=tmp_path / "bundle")
    assert not (tmp_path / "bundle").exists()


def test_changed_staged_input_is_refused(tmp_path: Path) -> None:
    tb = bench.load(bench.FLOOR)
    run = _fake_run(tmp_path, "m_vdd = 3.3\n")
    run.units[0].inputs = {"a.cir": b"submitted"}
    kd.freeze_inputs(run, tb)
    kd.verify_inputs(run, tb)
    run.units[0].inputs = {"a.cir": b"edited"}
    with pytest.raises(kd.FleetError, match="submitted inputs"):
        kd.verify_inputs(run, tb)


def test_submit_status_attach_from_an_empty_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_klt(args, **_):
        if "--submit-only" in args:
            return {"job_id": "job-1"}
        if "--job-status" in args:
            return {"state": "done"}
        Path(args[args.index("--report-out") + 1]).write_text(
            json.dumps(
                {"mode": "decks", "status": "pass", "passed": 45, "errored": 0}
            )
        )
        return {}

    monkeypatch.setattr(kd, "_klt", fake_klt)
    monkeypatch.setattr(bench, "run_dir", lambda *_: tmp_path / "fleet")
    for action in ("submit", "status", "attach"):
        assert bench.main([action, "rf_m"]) == 0, action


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


# The newest record of each bench: the one spec/0004 cites.
_CITED_RECORDS = {
    "rf_m": "20261207-235416-cf74021",
    "rf_s": "20261207-235821-9952f70",
    "rf_r": "20261208-011257-076322f",
    "cbcm_floor": "20261208-012003-bff1a21",
}


@pytest.mark.parametrize("experiment", sorted(_CITED_RECORDS))
def test_record_manifests_are_the_frozen_copies(experiment: str) -> None:
    """A record's inputs are its frozen manifest; the committed one may differ
    only inside ``evidence`` (the schema remap made after the runs, disclosed
    in spec/0004). Any other edit makes the record stale: run the bench again
    with ``--supersedes``, never edit the record."""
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
    assert frozen == committed, (
        f"{experiment}: tb.json changed outside `evidence` since {rid}; run the bench again"
    )
