# SPDX-License-Identifier: Apache-2.0
"""Pytest verification suite for gf180-rf-char spec derivations, `rf_sel_reg` SPI RTL,
and `rf_char_block` v2 (`1,400 x 2,200 um = 3.0800 mm^2`, `98` default / `122` `--include-ldmos` RF DUTs)
GDS/DRC/LVS/LEF/LIB deliverables.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MVP_DIR = ROOT / "layout" / "rf_char_mvp"
BUILD_DIR = MVP_DIR / "build"
BUILD_SLOT_B_DIR = MVP_DIR / "build_slot_b"


def _klt_python() -> str:
    """Resolve the Python interpreter paired with `klt` (carrying `klayout.db`)."""
    klt_bin = shutil.which("klt")
    if klt_bin is not None:
        candidate = Path(klt_bin).resolve().with_name("python")
        if candidate.exists():
            return str(candidate)
    return sys.executable


def test_spec_tables_derivation() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "spec" / "scripts" / "derive_spec_tables.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"derive_spec_tables.py --check failed:\n{proc.stdout}\n{proc.stderr}"


def test_toolchain_pin() -> None:
    klt_bin = shutil.which("klt")
    if klt_bin is None:
        pytest.skip("klt binary not on PATH")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "layout" / "toolchain_pin.py")],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"toolchain_pin.py failed:\n{proc.stdout}\n{proc.stderr}"


def test_rf_sel_reg_spi_simulation() -> None:
    iverilog = shutil.which("iverilog")
    vvp = shutil.which("vvp")
    if iverilog is None or vvp is None:
        pytest.skip("iverilog/vvp not installed on PATH")

    with tempfile.TemporaryDirectory() as td:
        sim_bin = Path(td) / "tb_rf_sel_reg.vvp"
        comp = subprocess.run(
            [
                iverilog,
                "-g2012",
                "-Wall",
                "-D",
                "USE_POWER_PINS",
                "-o",
                str(sim_bin),
                str(ROOT / "rtl" / "rf_sel_reg.sv"),
                str(BUILD_DIR / "rf_char_block.v"),
                str(ROOT / "verification" / "tb_rf_sel_reg.sv"),
            ],
            capture_output=True,
            text=True,
        )
        assert comp.returncode == 0, f"iverilog compile failed:\n{comp.stdout}\n{comp.stderr}"

        run = subprocess.run([vvp, str(sim_bin)], capture_output=True, text=True)
        assert run.returncode == 0, f"vvp simulation failed:\n{run.stdout}\n{run.stderr}"
        assert "PASS: tb_rf_sel_reg verified" in run.stdout


def test_rf_char_block_include_ldmos_option() -> None:
    klt_bin = shutil.which("klt")
    if klt_bin is None:
        pytest.skip("klt binary not on PATH")

    py = _klt_python()
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "build_ldmos"
        proc = subprocess.run(
            [py, str(MVP_DIR / "generate.py"), "--out", str(out_dir), "--include-ldmos"],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"generate.py --include-ldmos failed:\n{proc.stdout}\n{proc.stderr}"
        manifest = json.loads((out_dir / "manifest.json").read_text())
        assert manifest["include_ldmos"] is True
        assert manifest["size_um"] == [1400.0, 2390.0]
        assert manifest["rf_dut_count"] == 122
        assert manifest["pin_count"] == 83

        drc_proc = subprocess.run(
            [
                klt_bin,
                "drc",
                str(out_dir / "rf_char_block.gds"),
                "--deck",
                "gf180mcu",
                "--top",
                "rf_char_block",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
        )
        assert drc_proc.returncode == 0, f"klt drc on --include-ldmos failed:\n{drc_proc.stdout}\n{drc_proc.stderr}"
        drc_rep = json.loads(drc_proc.stdout)
        assert drc_rep["status"] == "clean"
        assert drc_rep["violation_count"] == 0


def test_rf_char_block_drc_lvs_socket_and_determinism() -> None:
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")

    py = _klt_python()
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "build"
        proc = subprocess.run(
            [py, str(MVP_DIR / "verify.py"), "--build", str(out_dir)],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"verify.py failed:\n{proc.stdout}\n{proc.stderr}"

        rep = json.loads((out_dir / "verification_report.json").read_text())
        committed = json.loads((BUILD_DIR / "verification_report.json").read_text())
        assert (BUILD_DIR / "rf_char_block.lib").exists()
        assert (BUILD_DIR / "rf_char_block.pnl.v").exists()
        assert rep["version"] == "v2"
        if rep["toolchain"].get("klayout_python_version") == committed["toolchain"].get("klayout_python_version"):
            assert rep["deterministic_gds_sha256"] == committed["deterministic_gds_sha256"]
        assert rep["density_fill_order_independence"]["status"] == "pass"
        assert rep["toolchain"]["klt_version"] and committed["toolchain"]["klt_version"]
        assert rep["cob_passivation_check"]["layer_37_0_shapes"] == 0
        assert rep["cob_passivation_check"]["ldmos_210_226_shapes"] == 0
        assert rep["cob_passivation_check"]["pr_bndry_0_0_shapes"] >= 1
        assert rep["cob_passivation_check"]["m5_pdn_corridor_shapes"] == 0
        assert rep["drc"]["top"]["status"] == "clean"
        assert rep["drc"]["top"]["violations"] == 0
        assert len(rep["drc"]["cells"]) == 17
        if rep["native_open_pdks_klayout_drc"]["status"] != "skipped":
            assert rep["native_open_pdks_klayout_drc"]["violations"] == 0
            assert rep["native_open_pdks_klayout_drc"]["waivers"] == 0
        if rep["foundry_rf_r_lvs"]["status"] != "skipped":
            assert rep["foundry_rf_r_lvs"]["status"] == "match"
        if rep["foundry_moscap_lvs"]["status"] != "skipped":
            assert rep["foundry_moscap_lvs"]["status"] == "match"
        assert rep["lvs"]["status"] == "match"
        assert rep["lvs"]["counts"]["devices"]["matched"] == 6779
        assert rep["lvs"]["counts"]["nets"]["matched"] == 2445
        assert rep["lvs"]["counts"]["pins"]["matched"] == 83
        assert rep["lvs"]["full_5res_accounting"]["undeclared_classes"] == ["NPLUS_U", "NPOLYF_U", "PPLUS_U"]
        assert rep["socket_lef_and_liberty"]["status"] == "pass"
        assert rep["socket_lef_and_liberty"]["size_um"] == [1400.0, 2200.0]
        assert rep["socket_lef_and_liberty"]["pin_count"] == 83
        assert rep["socket_lef_and_liberty"]["pg_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["signal_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["liberty_signal_pins"] == 81


def test_rf_char_block_slot_b_expansion() -> None:
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")

    py = _klt_python()
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "build_slot_b"
        proc = subprocess.run(
            [py, str(MVP_DIR / "verify.py"), "--variant", "slot_b", "--build", str(out_dir)],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"verify.py --variant slot_b failed:\n{proc.stdout}\n{proc.stderr}"

        rep = json.loads((out_dir / "verification_report.json").read_text())
        committed = json.loads((BUILD_SLOT_B_DIR / "verification_report.json").read_text())
        manifest = json.loads((BUILD_SLOT_B_DIR / "manifest.json").read_text())
        assert (BUILD_SLOT_B_DIR / "rf_char_block.lib").exists()
        assert (BUILD_SLOT_B_DIR / "rf_char_block.pnl.v").exists()
        assert rep["version"] == "v3-slot-b"
        assert rep["variant"] == "slot_b"
        assert manifest["rf_dut_count"] == 146
        if rep["toolchain"].get("klayout_python_version") == committed["toolchain"].get("klayout_python_version"):
            assert rep["deterministic_gds_sha256"] == committed["deterministic_gds_sha256"]
        assert rep["cob_passivation_check"]["layer_37_0_shapes"] == 0
        assert rep["cob_passivation_check"]["ldmos_210_226_shapes"] == 0
        assert rep["cob_passivation_check"]["m5_pdn_corridor_shapes"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["status"] == "clean"
        assert rep["precheck_dummy_merge_and_dcf1a"]["dcf1a_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["dcf12_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["dpf14_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["dpf1_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["ind_mk_polygons"] >= 3
        assert rep["drc"]["top"]["status"] == "clean"
        assert rep["drc"]["top"]["violations"] == 0
        assert len(rep["drc"]["cells"]) == 23
        if rep["native_open_pdks_klayout_drc"]["status"] != "skipped":
            assert rep["native_open_pdks_klayout_drc"]["violations"] == 0
            assert rep["native_open_pdks_klayout_drc"]["waivers"] == 0
        for mlayer in ("Metal1", "Metal2", "Metal3", "Metal4", "Metal5"):
            assert 38.0 <= rep["density_pct"][mlayer] <= 55.0
        if rep["foundry_moscap_lvs"]["status"] != "skipped":
            assert rep["foundry_moscap_lvs"]["status"] == "match"
        assert rep["lvs"]["status"] == "match"
        assert rep["lvs"]["counts"]["devices"]["matched"] == 9748
        assert rep["lvs"]["counts"]["nets"]["matched"] == 3655
        assert rep["lvs"]["counts"]["pins"]["matched"] == 83
        assert rep["socket_lef_and_liberty"]["status"] == "pass"
        assert rep["socket_lef_and_liberty"]["size_um"] == [1500.0, 2800.0]
        assert rep["socket_lef_and_liberty"]["pin_count"] == 83
        assert rep["socket_lef_and_liberty"]["pg_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["signal_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["liberty_signal_pins"] == 81
