# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the `layout/rf_passives` cells: regenerate and run the
physical checks (`klt drc`, `klt lvs`, the foundry `gf180mcu.lvs` runset) under the
Python that carries `klayout.db`, then assert the recorded verdicts.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GEN_DIR = ROOT / "layout" / "rf_passives"
BUILD_DIR = GEN_DIR / "build"


def _klt_python() -> str | None:
    """The interpreter paired with `klt` (it carries `klayout.db`), if installed."""
    klt_bin = shutil.which("klt")
    if klt_bin is None:
        return None
    candidate = Path(klt_bin).resolve().with_name("python")
    return str(candidate) if candidate.exists() else None


@pytest.fixture(scope="module")
def verify_report() -> dict:
    python = _klt_python()
    if python is None:
        pytest.skip("klt binary not on PATH")
    for script in ("generate.py", "verify.py"):
        proc = subprocess.run(
            [python, str(GEN_DIR / script)],
            capture_output=True,
            text=True,
            timeout=1500,
        )
        assert proc.returncode == 0, (
            f"{script} failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
        )
    return json.loads((BUILD_DIR / "verify.json").read_text())


def test_standalone_cells_are_drc_clean(verify_report: dict) -> None:
    assert set(verify_report["drc"]) == {"rf_r", "rf_r_lvs"}
    for cell, result in verify_report["drc"].items():
        assert result["status"] == "clean" and result["violations"] == 0, cell
        assert result["rules_checked"] >= 50, cell


def test_klt_lvs(verify_report: dict) -> None:
    """The reduced cell matches outright; the full cell is blocked only by the three
    resistor classes `klt`'s deck does not declare (2AMLogic/klayout-tools#9403)."""
    reduced = verify_report["klt_lvs"]["rf_r_lvs"]
    assert reduced["status"] == "match"
    assert reduced["counts"]["devices"] == {
        "layout": 18,
        "reference": 18,
        "matched": 18,
    }
    full = verify_report["klt_lvs"]["rf_r"]
    assert (
        full["status"] == "mismatch"
        and full["blocked_by"] == "2AMLogic/klayout-tools#9403"
    )
    assert full["undeclared_classes"] == ["NPLUS_U", "NPOLYF_U", "PPLUS_U"]
    for cls, counts in full["per_class"].items():
        if cls not in full["undeclared_classes"]:
            assert counts["layout"] == counts["reference"] > 0, cls
    assert full["per_class"]["NPOLYF_U"] == {"layout": 0, "reference": 1}


def test_foundry_lvs_matches_with_fault_controls(verify_report: dict) -> None:
    native = verify_report["native_lvs"]
    assert native.get("status") != "skipped", native.get("reason")
    for cell in ("rf_r", "rf_r_lvs"):
        assert native[cell]["status"] == "match", cell
        assert native[cell]["fault_controls"] == {
            "dut_terminal_short": "mismatch",
            "dut_lead_open": "mismatch",
        }


def test_netlists_carry_the_matched_reference(verify_report: dict) -> None:
    spice = (BUILD_DIR / "rf_r.spice").read_text()
    assert spice.count("pfet_03v3 w=4u l=0.54u") == 3 + 6  # conditioner + 6 branches
    assert spice.count("nfet_03v3 w=2u l=0.54u") == 3 + 6
    for model, geometry in (
        ("npolyf_u", "r_length=60u r_width=20u"),
        ("ppolyf_u", "r_length=56u r_width=20u"),
        ("ppolyf_u_1k", "r_length=35u r_width=35u"),
        ("nplus_u", "r_length=95u r_width=6u"),
        ("pplus_u", "r_length=43u r_width=8u"),
    ):
        assert f" {model} {geometry}" in spice, model
    assert "Xr_pplusu dut_4 r_pplusu_b vdd pplus_u" in spice, (
        "pplus_u well is tied to VDD"
    )
    assert "Xrshort short_a short_b rm2 r_length=2u r_width=0.4u" in spice
    header = spice.splitlines()[0].split()[2:]
    assert len(header) == 23 and "short_a" in header
    manifest = json.loads((BUILD_DIR / "manifest.json").read_text())
    assert set(manifest["cells"]["rf_r"]["pins_nm"]) == set(header)
