# SPDX-License-Identifier: Apache-2.0
"""`layout/rf_lc/` and `sim/benches/rf_lc/`: geometry invariants, request shape,
and (when `klt` is on PATH) the klt drc / lvs / components verification."""

from __future__ import annotations

import importlib.util
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from layout.toolchain_pin import klt_python  # noqa: I001
LC = ROOT / "layout" / "rf_lc"
BENCH = ROOT / "sim" / "benches" / "rf_lc"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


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
