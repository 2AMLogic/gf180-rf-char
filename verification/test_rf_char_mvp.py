# SPDX-License-Identifier: Apache-2.0
"""Pytest verification suite for gf180-rf-char spec derivations, `rf_sel_reg` SPI RTL,
and `rf_char_block` v2 (`1,400 x 2,200 um = 3.0800 mm^2`, `98` default / `122` `--include-ldmos` RF DUTs)
GDS/DRC/LVS/LEF/LIB deliverables.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from layout import artifacts
from layout.toolchain_pin import klt_python

MVP_DIR = ROOT / "layout" / "rf_char_mvp"
BUILD_DIR = artifacts.current("slot_a")
BUILD_SLOT_B_DIR = artifacts.current("slot_b")


def git_builds(target: str) -> list[Path]:
    """The Git baseline keeps its checks after a later record is selected."""
    return list(dict.fromkeys((artifacts.ROOT / artifacts.BUILDS[target], artifacts.current(target))))


SLOT_A_LC_CELLS = (
    "rf_lc_l1_base",
    "rf_lc_l2_t3p5",
    "rf_lc_l3_t6p5",
    "rf_lc_l4_w10",
    "rf_lc_l5_w20",
    "rf_lc_l6_s2",
    "rf_v_lc_vco",
)
SLOT_B_EXTRA_LC_CELLS = (
    "rf_lc_l7_din140",
    "rf_lc_l8_sym_din180",
    "rf_lc_l9_pgs_ref",
    "rf_lc_l10_pgs",
)


def _parse_subckts(spice_path: Path) -> dict[str, list[str]]:
    subckts: dict[str, list[str]] = {}
    cur: str | None = None
    lines: list[str] = []
    for raw in spice_path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s or s.startswith("*"):
            continue
        if s.lower().startswith(".subckt "):
            cur = s.split()[1]
            lines = []
        elif s.lower().startswith(".ends"):
            if cur is not None:
                subckts[cur] = lines
                cur = None
        elif cur is not None:
            lines.append(s)
    return subckts


def check_circuit_invariants() -> None:
    """Guard against regressions of:
      1. `rf_div2_stage` TSPC divide-by-2 feedback (`Xmp1`/`Xmn1` gated by `qn`, never `q_out`)
         and Branch-3 dynamic latch pulldown (`Xmn5` gated by `s2`, never `s1`).
      2. `rf_lc_*` / `rf_v_lc_vco` AC-coupled (`Xcac_p` + symmetric `Xcac_n` dummy MIM) and
         self-biased (`Rfb` `ppolyf_u_1k` `osc_buf <-> buf_in`) CMOS prescaler across all 7
         Slot A LC oscillators and all 11 Slot B LC oscillators.
    """
    checks = (
        ("slot_a", SLOT_A_LC_CELLS),
        ("slot_b", SLOT_A_LC_CELLS + SLOT_B_EXTRA_LC_CELLS),
    )
    for spice_path, expected_lc_cells in (
        (build / "rf_char_block.spice", cells) for target, cells in checks for build in git_builds(target)
    ):
        subckts = _parse_subckts(spice_path)
        assert "rf_div2_stage" in subckts, f"Missing rf_div2_stage in {spice_path}"
        div_cards = {ln.split()[0]: ln.split() for ln in subckts["rf_div2_stage"]}

        # Branch 1 must invert `qn` (`D = ~Q`), never `q_out`
        assert div_cards["Xmp1"][1:5] == ["p12", "qn", "vdd", "vdd"]
        assert div_cards["Xmp2"][1:5] == ["s1", "clk", "p12", "vdd"]
        assert div_cards["Xmn1"][1:5] == ["s1", "qn", "vss", "vss"]
        # Branch 3 bottom NMOS must be gated by `s2` (never `s1`, which crowbars `qn` on rising `clk`)
        assert div_cards["Xmn4"][1:5] == ["qn", "clk", "n45", "vss"]
        assert div_cards["Xmn5"][1:5] == ["n45", "s2", "vss", "vss"]
        # Output inverter buffers `qn -> q_out`
        assert div_cards["Xmp5"][1:5] == ["q_out", "qn", "vdd", "vdd"]
        assert div_cards["Xmn6"][1:5] == ["q_out", "qn", "vss", "vss"]

        for lc_name in expected_lc_cells:
            assert lc_name in subckts, f"Missing {lc_name} in {spice_path}"
            body = subckts[lc_name]
            by_inst = {ln.split()[0]: ln for ln in body}
            assert "Xcac_p" in by_inst and "Xcac_n" in by_inst and "Rfb" in by_inst, (
                f"{lc_name} in {spice_path} missing AC-coupling / self-bias elements"
            )
            m_p = re.match(
                r"^Xcac_p\s+tank_p\s+buf_in\s+cap_mim_2f0_m4m5_noshield\s+c_width=(\d+)u\s+c_length=(\d+)u$",
                by_inst["Xcac_p"],
            )
            m_n = re.match(
                r"^Xcac_n\s+tank_n\s+vdd\s+cap_mim_2f0_m4m5_noshield\s+c_width=(\d+)u\s+c_length=(\d+)u$",
                by_inst["Xcac_n"],
            )
            assert m_p is not None, f"Unexpected Xcac_p card in {lc_name}: {by_inst['Xcac_p']}"
            assert m_n is not None, f"Unexpected Xcac_n card in {lc_name}: {by_inst['Xcac_n']}"
            assert m_p.groups() == m_n.groups(), f"Asymmetric Xcac_p vs Xcac_n in {lc_name}"
            cap_ff = 2.0 * float(m_p.group(1)) * float(m_p.group(2))
            assert 150.0 <= cap_ff <= 300.0, f"{lc_name} C_ac={cap_ff} fF outside [150, 300] fF window"
            assert by_inst["Rfb"] == "Rfb buf_in osc_buf vss ppolyf_u_1k l=44u w=2u"

            mbuf_lines = [ln for ln in body if ln.startswith(("Xmbuf_n_", "Xmbuf_p_"))]
            assert len(mbuf_lines) >= 4, f"Missing Xmbuf fingers in {lc_name}"
            for mln in mbuf_lines:
                toks = mln.split()
                assert toks[1] == "osc_buf" and toks[2] == "buf_in", (
                    f"{lc_name} prescaler buffer must be gated by buf_in (never DC-coupled to tank_p): {mln}"
                )
            assert by_inst["Xdiv32"] == "Xdiv32 osc_buf div_out vdd vss rf_div32_cell"


def test_div2_stage_and_lc_prescaler_circuit_invariants() -> None:
    check_circuit_invariants()


@pytest.mark.parametrize("target", ["slot_a", "slot_b"])
@pytest.mark.parametrize("fault", ["baseline", "record"])
def test_circuit_invariants_cover_baseline_and_selected_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str, fault: str
) -> None:
    revision = "a" * 40
    monkeypatch.setattr(artifacts, "ROOT", tmp_path)
    monkeypatch.setattr(artifacts, "RECORDS", tmp_path / "records")
    for slot in ("slot_a", "slot_b"):
        baseline = tmp_path / artifacts.BUILDS[slot]
        baseline.mkdir(parents=True)
        shutil.copyfile(ROOT / artifacts.BUILDS[slot] / "rf_char_block.spice", baseline / "rf_char_block.spice")
    record = artifacts.record_dir(target, revision)
    record.mkdir(parents=True)
    (record.parent / "current").write_text(revision + "\n")
    baseline = tmp_path / artifacts.BUILDS[target]
    shutil.copyfile(baseline / "rf_char_block.spice", record / "rf_char_block.spice")
    assert git_builds(target) == [baseline, record]
    check_circuit_invariants()

    path = (baseline if fault == "baseline" else record) / "rf_char_block.spice"
    text = path.read_text()
    assert text.count("Xmp1 p12 qn vdd vdd") == 1
    path.write_text(text.replace("Xmp1 p12 qn vdd vdd", "Xmp1 p12 q_out vdd vdd"))
    with pytest.raises(AssertionError):
        check_circuit_invariants()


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


@pytest.mark.parametrize("build", git_builds("slot_a"), ids=lambda build: build.name)
def test_rf_sel_reg_spi_simulation(build: Path) -> None:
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
                str(build / "rf_char_block.v"),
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

    py = klt_python()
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


@pytest.mark.parametrize("pmap", ["/usr/bin/pmap", None])
def test_foundry_lvs_deck_staging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pmap: str | None) -> None:
    from layout.rf_char_mvp import verify

    deck = tmp_path / "pdk" / "gf180mcu.lvs"
    deck.parent.mkdir()
    staged = tmp_path / "staged.lvs"
    probe = "`pmap #{Process.pid} | tail -1`[10, 40].strip"
    original = f"# %include rule_decks/layers.lvs\n{probe}\n"
    deck.write_text(original)
    monkeypatch.setattr(shutil, "which", lambda name: pmap if name == "pmap" else None)
    verify._stage_foundry_lvs_deck(deck, staged)
    expected = probe if pmap else '"#{RBA::Timer.memory_size / 1024}K"'
    assert staged.read_text() == f"# %include {deck.parent}/rule_decks/layers.lvs\n{expected}\n"
    assert deck.read_text() == original


def _check_foundry_lvs(rep: dict, committed: dict) -> None:
    for key in ("foundry_rf_r_lvs", "foundry_moscap_lvs"):
        if rep[key]["status"] != "skipped":
            assert rep[key]["status"] == "match"
            assert rep[key] == committed[key]


@pytest.mark.slow
def test_rf_char_block_drc_lvs_socket_and_determinism() -> None:
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")

    py = klt_python()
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
        for build in git_builds("slot_a"):
            assert (build / "rf_char_block.lib").exists()
            assert (build / "rf_char_block.pnl.v").exists()
        assert rep["version"] == "v2"
        if rep["toolchain"].get("klayout_python_version") == committed["toolchain"].get("klayout_python_version"):
            assert rep["deterministic_gds_sha256"] == committed["deterministic_gds_sha256"]
        assert rep["density_fill_order_independence"]["status"] == "pass"
        assert rep["toolchain"]["klt_version"] and committed["toolchain"]["klt_version"]
        assert rep["cob_passivation_check"]["layer_37_0_shapes"] == 0
        assert rep["cob_passivation_check"]["ldmos_210_226_shapes"] == 0
        assert rep["cob_passivation_check"]["pr_bndry_0_0_shapes"] >= 1
        assert rep["cob_passivation_check"]["m5_pdn_corridor_shapes"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["status"] == "clean"
        assert rep["precheck_dummy_merge_and_dcf1a"]["dcf1a_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["dcf12_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["dpf14_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["dpf1_violations"] == 0
        assert rep["precheck_dummy_merge_and_dcf1a"]["ind_mk_polygons"] >= 1
        assert rep["drc"]["top"]["status"] == "clean"
        assert rep["drc"]["top"]["violations"] == 0
        assert len(rep["drc"]["cells"]) == 17
        if rep["native_open_pdks_klayout_drc"]["status"] != "skipped":
            assert rep["native_open_pdks_klayout_drc"]["violations"] == 0
            assert rep["native_open_pdks_klayout_drc"]["waivers"] == 0
        _check_foundry_lvs(rep, committed)
        assert rep["lvs"]["status"] == "match"
        assert rep["lvs"]["counts"]["devices"]["matched"] == 6803
        assert rep["lvs"]["counts"]["nets"]["matched"] == 2455
        assert rep["lvs"]["counts"]["pins"]["matched"] == 83
        assert rep["lvs"]["full_5res_accounting"]["undeclared_classes"] == []
        assert rep["lvs"]["full_5res_accounting"]["projection"] is None
        assert rep["socket_lef_and_liberty"]["status"] == "pass"
        assert rep["socket_lef_and_liberty"]["size_um"] == [1400.0, 2200.0]
        assert rep["socket_lef_and_liberty"]["pin_count"] == 83
        assert rep["socket_lef_and_liberty"]["pg_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["signal_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["liberty_signal_pins"] == 81


@pytest.mark.slow
def test_rf_char_block_slot_b_expansion() -> None:
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")

    py = klt_python()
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
        for build in git_builds("slot_b"):
            assert (build / "rf_char_block.lib").exists()
            assert (build / "rf_char_block.pnl.v").exists()
            assert json.loads((build / "manifest.json").read_text())["rf_dut_count"] == 146
        assert rep["version"] == "v3-slot-b"
        assert rep["variant"] == "slot_b"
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
        _check_foundry_lvs(rep, committed)
        assert rep["lvs"]["status"] == "match"
        assert rep["lvs"]["counts"]["devices"]["matched"] == 9784
        assert rep["lvs"]["counts"]["nets"]["matched"] == 3669
        assert rep["lvs"]["counts"]["pins"]["matched"] == 83
        assert rep["socket_lef_and_liberty"]["status"] == "pass"
        assert rep["socket_lef_and_liberty"]["size_um"] == [1500.0, 2800.0]
        assert rep["socket_lef_and_liberty"]["pin_count"] == 83
        assert rep["socket_lef_and_liberty"]["pg_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["signal_pin_obs_overlap_um2"] == 0.0
        assert rep["socket_lef_and_liberty"]["liberty_signal_pins"] == 81
