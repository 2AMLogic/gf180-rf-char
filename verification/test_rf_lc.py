# SPDX-License-Identifier: Apache-2.0
"""`layout/rf_lc/` and `sim/benches/rf_lc/`: geometry invariants, request shape,
and (when `klt` is on PATH) the klt drc / lvs / components verification."""

from __future__ import annotations

import gzip
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from module_loader import load_module as _load

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from layout.toolchain_pin import klt_python  # noqa: I001
LC = ROOT / "layout" / "rf_lc"
BENCH = ROOT / "sim" / "benches" / "rf_lc"


spirals = _load("rf_lc_spirals", LC / "spirals.py")


# ------------------------------------------------------------------ geometry
def test_spiral_table_matches_the_map():
    spirals.validate()
    base, *sweep = spirals.SPIRALS
    assert (base.turns, base.width, base.space, base.d_in) == (4.5, 15.0, 4.0, 100.0)
    assert {s.turns for s in sweep} == {3.5, 5.0, 6.5}
    assert {s.width for s in sweep} == {10.0, 15.0, 20.0}
    assert all(s.space == 2.0 for s in sweep)


def test_l1_wheeler_and_dc_estimates():
    l1 = spirals.SPIRALS[0]
    assert abs(l1.l_wheeler_nh() - 4.0) < 0.25  # the map's "~4.0 nH"
    assert abs(l1.d_out_edge - l1.d_out - l1.width) < 1e-9 and abs(l1.d_out_edge - 301.0) < 1e-6
    assert 8.0 < l1.r_dc() < 14.0  # winding + underpass at the pinned sheet resistances
    # Adjacent turns are parallel sides exactly one pitch apart.
    pts = l1.vertices()
    for k in range(8):
        sep = math.dist(pts[k], pts[k + 8])
        assert abs(sep - l1.pitch / math.cos(math.pi / 8)) < 1e-6


def test_spiral_width_and_space_respect_tm11k_minimums():
    for s in spirals.SPIRALS:
        assert s.width >= spirals.M5_MIN_WIDTH_UM
        assert s.space >= spirals.M5_MIN_SPACE_UM


def test_tank_arithmetic_round_trips():
    c = spirals.tank_c_pf_for(4.0, 1.0)
    assert abs(spirals.tank_f_ghz(4.0, c) - 1.0) < 1e-9


# ------------------------------------------------------------------ bench driver
def test_bench_requests_are_well_formed():
    run = _load("rf_lc_run", BENCH / "run.py")
    for name, build in run.BUILDERS.items():
        req = build()
        assert req["netlist"].startswith("../")
        assert (BENCH / "requests" / req["netlist"]).exists(), name  # resolved against the request file
        assert req["backend"] == "batch" and req["batch"]["capacity_wait_s"] == 600
        assert req["models"]["pdk"] == "gf180mcuD" and "pdk_root" not in req["models"]
        assert len(req["corners"]["process"]) == 5 and set(req["corners"]["temperature_c"]) <= {-40, 27, 125}
        assert req["corners"]["temperature_c"]
        for m in req["measurements"]:
            assert sum(k in m for k in ("spice", "expr", "windowed", "crossings")) == 1, (name, m)
        rows = {k: len(v) for k, v in req["corners"].get("params", {}).items()}
        assert len(set(rows.values())) <= 1, (name, rows)


def test_committed_requests_match_the_builders():
    run = _load("rf_lc_run", BENCH / "run.py")
    for path in sorted((BENCH / "requests").glob("*.request.json")):
        name = path.name[: -len(".request.json")]
        assert json.loads(path.read_text()) == run.BUILDERS[name](), name


def test_bench_netlists_are_klt_sim_circuit_bodies():
    for sp in sorted(BENCH.glob("*.spice")):
        lines = sp.read_text().splitlines()
        assert lines[0].startswith("*"), sp.name  # no title line under .include
        body = "\n".join(row for row in lines if not row.lstrip().startswith("*"))
        assert ".control" not in body and not body.rstrip().endswith(".end"), sp.name
        assert "ngspice -b" not in body


def test_varactor_charge_form_is_the_integral_of_the_pdk_cv():
    run = _load("rf_lc_run", BENCH / "run.py")
    # ln cosh derivative is tanh: dQ/dV must return the model's C(V).
    v, dv = 1.1, 1e-6
    area = run.CV_AREA_UM2
    def q(x):
        return area * 1e-12 * (run.CV_A * x + (run.CV_B / run.CV_C) * math.log(math.cosh(run.CV_C * x + run.CV_D)))
    c = (q(v + dv) - q(v - dv)) / (2 * dv)  # F
    assert abs(c * 1e15 / area - run.c_var_fF_um2(v)) < 1e-6
    assert run.c_var_fF_um2(3.3) > 3.98 and run.c_var_fF_um2(-3.3) < 0.93  # model end-points 3.991 / 0.925


# ------------------------------------------------------------------ RF-V CBCM comparison
SUPERSEDED_FVCTRL = "20261208-045847-33eb236-rfv_fvctrl"
CORRECTED_FVCTRL = "20261221-195419-20298f2-rfv_fvctrl"
CBCM_COL = "c_cbcm_charge_avg_analytical_fF_um2"


def _fvctrl_report(vctrls=(0.0, 1.65, 3.3)) -> dict:
    """One oscillating tt/27C/3.3 V `rfv_fvctrl` unit per `V_ctrl`."""
    return {
        "corners": [
            {
                "corner_id": f"tt/vdd=3.300_vsw=3.300V/27C/@cref_on/params:ibias=0.008,l_sp=4e-9,vctrl={v:g}",
                "process": "tt",
                "supply_v": {"vdd": 3.3, "vsw": 3.3},
                "temperature_c": 27,
                "status": "pass",
                "measurements": [{"name": "amp_late", "value": 1.5}, {"name": "f_osc", "value": 1.65e9}],
            }
            for v in vctrls
        ]
    }


def _table(text: str) -> dict[str, list[str]]:
    """Columns of the first Markdown table in `text`, keyed by its header."""
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return {h: [r[i] for r in rows[2:]] for i, h in enumerate(rows[0])}


def test_varactor_charge_density_is_the_integral_of_the_pdk_cv():
    run = _load("rf_lc_run", BENCH / "run.py")
    dv = 1e-6
    for v in (-3.3, -1.65, 0.0, 1.65, 3.3):
        c = (run.q_var_fV_um2(v + dv) - run.q_var_fV_um2(v - dv)) / (2 * dv)
        assert abs(c - run.c_var_fF_um2(v)) < 1e-6, v


def test_cbcm_charge_average_matches_numerical_integration_over_the_plate_excursion():
    run = _load("rf_lc_run", BENCH / "run.py")
    vdd = 3.3
    for vctrl in (0.0, 0.9, 1.65, 2.4, 3.3):
        lo, hi = -vctrl, vdd - vctrl  # gate 0 -> V_DD over a bottom plate at V_ctrl
        n = 4001  # odd: composite Simpson
        h = (hi - lo) / (n - 1)
        c = [run.c_var_fF_um2(lo + k * h) for k in range(n)]
        integral = (c[0] + c[-1] + 4 * sum(c[1:-1:2]) + 2 * sum(c[2:-1:2])) * h / 3
        assert abs(run.c_cbcm_charge_avg_fF_um2(vctrl, vdd) - integral / (hi - lo)) < 1e-6, vctrl
    # Raising the bottom plate lowers both gate-to-bottom end-points, so the average falls.
    sweep = [run.c_cbcm_charge_avg_fF_um2(round(0.3 * i, 3), vdd) for i in range(12)]
    assert all(a > b for a, b in zip(sweep, sweep[1:], strict=False))
    biases = [run.c_cbcm_charge_avg_fF_um2(v, vdd) for v in (0.0, 1.65, 3.3)]
    assert [f"{v:.4g}" for v in biases] == ["3.905", "2.796", "1.355"]


def test_fvctrl_table_compares_the_cbcm_average_over_the_gate_excursion():
    run = _load("rf_lc_run", BENCH / "run.py")
    verdict, lines = run._verdict("rfv_fvctrl", run.analyse_rfv_fvctrl(_fvctrl_report()))
    cols = _table("\n".join(lines))
    assert verdict == "pass"
    assert cols[CBCM_COL] == ["3.905", "2.796", "1.355"]
    assert cols["c_amp_weighted_fF_um2"] != cols[CBCM_COL]  # the tank-amplitude average is a different observable


def test_corrected_fvctrl_record_replays_the_superseded_raw_report():
    run = _load("rf_lc_run", BENCH / "run.py")
    text = {p.stem: p.read_text() for p in (BENCH / "records").glob("*-rfv_fvctrl.md")}
    corrected = next(t for s, t in text.items() if f"Supersedes `{SUPERSEDED_FVCTRL}`" in t)
    raw = gzip.decompress((BENCH / "records" / f"{SUPERSEDED_FVCTRL}.report.json.gz").read_bytes())
    _, lines = run._verdict("rfv_fvctrl", run.analyse_rfv_fvctrl(json.loads(raw)))
    old, replay, new = _table(text[SUPERSEDED_FVCTRL]), _table("\n".join(lines)), _table(corrected)
    # Every column of the corrected record is what run.py derives from the raw report.
    assert all(cells == replay[col] for col, cells in new.items())
    controls = ["vctrl_v", "f_osc_ghz", "amp_se_v", "c_dc_fF_um2", "c_amp_weighted_fF_um2"]
    assert all(old[c] == replay[c] for c in controls)  # oscillator and tank-amplitude columns are unchanged
    assert "c_cbcm_charge_avg_fF_um2" in old and CBCM_COL not in old
    withdrawn = [float(x) for x in old["c_cbcm_charge_avg_fF_um2"]]
    assert withdrawn[0] < withdrawn[-1] and float(new[CBCM_COL][0]) > float(new[CBCM_COL][-1])
    assert f"raw report `{SUPERSEDED_FVCTRL}.report.json.gz`" in corrected


def test_record_supersedes_cites_the_prior_bundle_and_writes_no_copy(tmp_path, monkeypatch):
    run = _load("rf_lc_run", BENCH / "run.py")
    records = tmp_path / "records"
    records.mkdir()
    digest = run.harness_report.bundle_report(
        records, SUPERSEDED_FVCTRL, json.dumps(_fvctrl_report()).encode(), tmp_path
    )
    prior = records / f"{SUPERSEDED_FVCTRL}.md"
    prior.write_text("earlier record\n")
    monkeypatch.setattr(run, "RECORDS", records)
    assert run.cmd_record("rfv_fvctrl", None, supersedes=SUPERSEDED_FVCTRL, note="the earlier column is withdrawn") == 0
    (written,) = [p for p in records.glob("*-rfv_fvctrl.md") if p != prior]
    text = written.read_text()
    assert text.startswith(f"# rfv_fvctrl -- {written.stem}")
    assert f"Supersedes `{SUPERSEDED_FVCTRL}`" in text and "the earlier column is withdrawn" in text
    assert f"raw report `{SUPERSEDED_FVCTRL}.report.json.gz`" in text and digest[:16] in text
    assert prior.read_text() == "earlier record\n"
    assert [p.name for p in records.glob("*.report.json.gz")] == [f"{SUPERSEDED_FVCTRL}.report.json.gz"]
    before = sorted(p.name for p in records.iterdir())
    # An unknown id, another bench's record and a correction without a stated reason write nothing.
    for bad in ("20990101-000000-abcdef0-rfv_fvctrl", "20261208-051424-f52f077-rfv_cbcm"):
        assert run.cmd_record("rfv_fvctrl", None, supersedes=bad, note="why") != 0
    assert run.cmd_record("rfv_fvctrl", None, supersedes=SUPERSEDED_FVCTRL) != 0
    assert sorted(p.name for p in records.iterdir()) == before


def _corrected_tree(tmp_path, monkeypatch, capsys, bundled: str):
    """`records/` holding one bundled `rfv_fvctrl` record and a correction that cites its bundle."""
    run = _load("rf_lc_run", BENCH / "run.py")
    records = tmp_path / "records"
    records.mkdir()
    run.harness_report.bundle_report(records, SUPERSEDED_FVCTRL, json.dumps(_fvctrl_report()).encode(), tmp_path)
    (records / f"{SUPERSEDED_FVCTRL}.md").write_text(bundled)
    monkeypatch.setattr(run, "RECORDS", records)
    monkeypatch.setattr(run, "mint_id", lambda name: CORRECTED_FVCTRL)
    assert run.cmd_record("rfv_fvctrl", None, supersedes=SUPERSEDED_FVCTRL, note="the earlier column is withdrawn") == 0
    capsys.readouterr()
    return run


@pytest.mark.parametrize("cites_own_bundle", [False, True])
def test_summary_grades_a_correction_from_its_cited_bundle_and_marks_the_record_it_withdraws(
    capsys, tmp_path, monkeypatch, cites_own_bundle
):
    bundled = "earlier record\n"
    if cites_own_bundle:
        bundled += f"- backend: raw report `{SUPERSEDED_FVCTRL}.report.json.gz`\n"
    run = _corrected_tree(tmp_path, monkeypatch, capsys, bundled)
    assert run.cmd_summary() == 0
    assert capsys.readouterr().out.splitlines() == [
        f"{SUPERSEDED_FVCTRL}: superseded by {CORRECTED_FVCTRL} (pass)",
        f"{CORRECTED_FVCTRL}: pass",
    ]


def test_summary_keys_its_exit_status_on_active_records_only(capsys, tmp_path, monkeypatch):
    run = _corrected_tree(tmp_path, monkeypatch, capsys, "earlier record\n")
    verdicts = {}
    monkeypatch.setattr(run, "_record_verdict", lambda rid, rep: verdicts[rid])
    for withdrawn, active, rc in (("fail", "pass", 0), ("pass", "fail", 1), ("fail", "fail", 1), ("pass", "pass", 0)):
        verdicts[SUPERSEDED_FVCTRL], verdicts[CORRECTED_FVCTRL] = withdrawn, active
        assert run.cmd_summary() == rc, (withdrawn, active)
        assert capsys.readouterr().out.splitlines() == [
            f"{SUPERSEDED_FVCTRL}: superseded by {CORRECTED_FVCTRL} ({withdrawn})",
            f"{CORRECTED_FVCTRL}: {active}",
        ], (withdrawn, active)


def test_summary_replays_a_failed_correction_when_its_note_quotes_a_passing_report(
    capsys, tmp_path, monkeypatch
):
    run = _load("rf_lc_run", BENCH / "run.py")
    records = tmp_path / "records"
    records.mkdir()
    monkeypatch.setattr(run, "RECORDS", records)

    passing_id = "20261208-045846-33eb236-rfv_fvctrl"
    report_path = tmp_path / "report.json"
    report = _fvctrl_report()
    report_path.write_text(json.dumps(report))
    assert run.cmd_record("rfv_fvctrl", str(report_path), rid=passing_id) == 0
    passing_metadata = "\n".join(
        line for line in (records / f"{passing_id}.md").read_text().splitlines()
        if line.startswith(("- units: ", "- backend: "))
    )

    report["corners"][0]["measurements"][0]["value"] = 0
    report_path.write_text(json.dumps(report))
    assert run.cmd_record("rfv_fvctrl", str(report_path), rid=SUPERSEDED_FVCTRL) == 1
    monkeypatch.setattr(run, "mint_id", lambda name: CORRECTED_FVCTRL)
    note = f"Compare with the earlier passing run:\n\n```markdown\n{passing_metadata}\n```"
    assert run.cmd_record("rfv_fvctrl", supersedes=SUPERSEDED_FVCTRL, note=note) == 1
    capsys.readouterr()

    rc = run.cmd_summary()
    assert capsys.readouterr().out.splitlines() == [
        f"{passing_id}: pass",
        f"{SUPERSEDED_FVCTRL}: superseded by {CORRECTED_FVCTRL} (fail)",
        f"{CORRECTED_FVCTRL}: fail",
    ]
    assert rc == 1


def test_summary_keeps_a_failure_active_when_a_rerender_note_quotes_a_withdrawal(
    capsys, tmp_path, monkeypatch
):
    run = _load("rf_lc_run", BENCH / "run.py")
    monkeypatch.setattr(run, "RECORDS", tmp_path)
    report_path = tmp_path / "report.json"
    report = _fvctrl_report()
    report["corners"][0]["measurements"][0]["value"] = 0
    report_path.write_text(json.dumps(report))
    assert run.cmd_record("rfv_fvctrl", str(report_path), rid=SUPERSEDED_FVCTRL) == 1

    report_path.write_text(json.dumps(_fvctrl_report()))
    note = f"Discuss the proposed withdrawal:\n\n```markdown\n- Supersedes `{SUPERSEDED_FVCTRL}`\n```"
    assert run.cmd_record("rfv_fvctrl", str(report_path), rid=CORRECTED_FVCTRL, note=note) == 0
    capsys.readouterr()

    rc = run.cmd_summary()
    assert capsys.readouterr().out.splitlines() == [
        f"{SUPERSEDED_FVCTRL}: fail",
        f"{CORRECTED_FVCTRL}: pass",
    ]
    assert rc == 1


def test_summary_lists_the_committed_correction_as_the_live_fvctrl_verdict(capsys):
    run = _load("rf_lc_run", BENCH / "run.py")
    run.cmd_summary()
    out = capsys.readouterr().out.splitlines()
    assert f"{CORRECTED_FVCTRL}: pass" in out
    assert f"{SUPERSEDED_FVCTRL}: superseded by {CORRECTED_FVCTRL} (pass)" in out


def test_record_never_rewrites_an_existing_record_id(tmp_path, monkeypatch):
    run = _load("rf_lc_run", BENCH / "run.py")
    records = tmp_path / "records"
    records.mkdir()
    taken = records / f"{SUPERSEDED_FVCTRL}.md"
    taken.write_text("earlier record\n")
    report = tmp_path / "report.json"
    report.write_text(json.dumps(_fvctrl_report()))
    monkeypatch.setattr(run, "RECORDS", records)
    monkeypatch.setattr(run, "mint_id", lambda name: SUPERSEDED_FVCTRL)
    assert run.cmd_record("rfv_fvctrl", str(report)) == 2
    assert taken.read_text() == "earlier record\n"
    assert [p.name for p in records.iterdir()] == [taken.name]


def test_probe_creates_runs_dir_on_a_fresh_tree(tmp_path, monkeypatch):
    run = _load("rf_lc_run", BENCH / "run.py")
    runs, requests = tmp_path / "runs", tmp_path / "requests"
    monkeypatch.setattr(run, "RUNS", runs)
    monkeypatch.setattr(run, "REQUESTS", requests)
    calls: list[list[str]] = []

    def fake_klt(args: list[str], timeout: int = 7200) -> dict:
        calls.append(args)
        return {"_exit_code": 0}

    monkeypatch.setattr(run, "run_klt", fake_klt)
    assert run.cmd_probe("startup") == 0
    probe = runs / "startup.probe.json"
    assert probe.exists() and json.loads(probe.read_text())["backend"] == "local"
    assert calls and calls[0][0] == str(probe)
    assert not requests.exists()


# ------------------------------------------------------------------ klt verification
@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_lc_imports_are_independent_of_other_generators():
    """Other layout scripts can already own the unqualified module names."""
    script = """
import sys
from types import ModuleType

for name in ("generate", "spirals", "primitives"):
    sys.modules[name] = ModuleType(name)

from layout.rf_lc import generate, spirals, verify

assert verify.generate is generate
assert verify.spirals is spirals
assert "layout.rf_char_mvp.generate" not in sys.modules
"""
    subprocess.run([klt_python(), "-c", script], cwd=ROOT, check=True)


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_lc_cells_drc_lvs_and_connectivity():
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [klt_python(), str(LC / "verify.py"), "--out", td],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"verify.py failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
        rep = json.loads((Path(td) / "verification_report.json").read_text())
    assert len(rep["drc"]) == 10 and all(v["violations"] == 0 for v in rep["drc"].values())
    assert len(rep["spirals"]) == 6 and all(v["labels"] == ["inn", "out"] for v in rep["spirals"].values())
    assert len(rep["varcaps"]) == 4 and all(v["status"] == "match" and v["fault_control_g_b_short"] == "mismatch" for v in rep["varcaps"].values())


def test_check_drc_runs_each_manifest_cell_through_the_shared_drc_policy():
    """`check_drc` keeps RF-LC's manifest iteration and caller-chosen cells
    directory; the `klt drc` command, the rejection conditions and the four
    report fields are `layout/verify_common.drc_cell`, reached through the
    shared module's `run_klt` and never RF-LC's own import. `verify.py` needs
    `klayout.db`, hence the `klt` interpreter; `klt drc` itself is not run."""
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    names = ["spiral_l1", "varcap_nmos033_10f"]
    deck_hash = "sha256:" + "cd" * 32
    config = {"root": str(ROOT), "verify": str(LC / "verify.py"), "cells_dir": "/chosen/out/cells", "cells": names, "deck_hash": deck_hash}
    script = """
import importlib.util, json, sys
from pathlib import Path
cfg = json.loads(sys.argv[1])
sys.path.insert(0, cfg["root"])
import layout.verify_common as verify_common
REPORT = {
    "status": "clean",
    "violation_count": 0,
    "rule_counts": {},
    "coverage": {"rules_checked": ["met3.space.1", "met3.width.1"]},
    "provenance": {"deck": {"content_hash": cfg["deck_hash"]}},
}
shared, own = [], []
verify_common.run_klt = lambda args, **kwargs: shared.append(list(args)) or REPORT
spec = importlib.util.spec_from_file_location("rf_lc_verify", cfg["verify"])
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)
verify.run_klt = lambda args, **kwargs: own.append(list(args)) or REPORT
drc = verify.check_drc(Path(cfg["cells_dir"]), {"cells": dict.fromkeys(cfg["cells"])})
print(json.dumps({"shared": shared, "own": own, "drc": drc}))
"""
    proc = subprocess.run([klt_python(), "-c", script, json.dumps(config)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"loading rf_lc/verify.py failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
    seen = json.loads(proc.stdout.strip().splitlines()[-1])
    assert seen["own"] == [], "RF-LC ran its own klt drc policy instead of the shared one"
    assert seen["shared"] == [["drc", f"{config['cells_dir']}/{name}.gds", "--deck", "gf180mcu", "--top", name] for name in names]
    assert seen["drc"] == {name: {"status": "clean", "violations": 0, "rules_checked": 2, "deck_hash": deck_hash} for name in names}
