# SPDX-License-Identifier: Apache-2.0
"""Pytest verification suite for gf180-rf-char spec derivations, `rf_sel_reg` SPI RTL,
and `rf_char_block` MVP Slice v1 GDS/DRC/LVS/LEF/socket deliverables.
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
        assert rep["deterministic_gds_sha256"] == committed["deterministic_gds_sha256"]
        assert rep["density_fill_order_independence"]["status"] == "pass"
        for key in ("klt_version", "klayout_version"):
            assert committed["toolchain"][key] and rep["toolchain"][key]
        assert rep["cob_passivation_check"]["layer_37_0_shapes"] == 0
        assert rep["drc"]["top"]["status"] == "clean"
        assert rep["drc"]["top"]["violations"] == 0
        assert len(rep["drc"]["cells"]) == 13
        assert rep["lvs"]["status"] == "match"
        assert rep["lvs"]["counts"]["devices"]["matched"] == 150
        assert rep["lvs"]["counts"]["nets"]["matched"] == 110
        assert rep["lvs"]["counts"]["pins"]["matched"] == 54
        assert rep["socket_lef_and_liberty"]["status"] == "pass"
        assert rep["socket_lef_and_liberty"]["liberty_signal_pins"] == 52
