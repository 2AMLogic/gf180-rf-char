# SPDX-License-Identifier: Apache-2.0
"""Pytest suite for the `DEF-*` defect arrays of issue #12: the
`layout/def_arrays/` generator (deterministic, `klt drc` clean and `klt lvs`
matched on all 13 arrays, with each array's matched on-die reference member),
the bench fragments rendered from it, and the evidence records of the six
`sim/benches/def_arrays/` experiments.

The simulator is not launched here: the records under
`sim/benches/def_arrays/*/records/` are the append-only evidence of runs made
through `klt sim` on the batch fleet; these tests pin that the committed
inputs are what the records say they ran and that no claim outgrew the
evidence schema (measurability only). The nightly re-runs `verify.py` with
`--out`, so the DRC and LVS acceptance criterion is checked again without
rewriting the committed record.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from layout.toolchain_pin import klt_python, sha256_hex  # noqa: I001
LAYOUT_DIR = ROOT / "layout" / "def_arrays"
BUILD_DIR = LAYOUT_DIR / "build"
BENCH_DIR = ROOT / "sim" / "benches" / "def_arrays"
EXPERIMENTS = ("def_mc", "def_ms", "def_go", "def_mim", "def_go_bias", "def_mim_bias")
CELLS = (
    *(f"def_mc_m{i}" for i in range(1, 6)),
    *(f"def_ms_m{i}" for i in range(1, 6)),
    "def_go_03v3",
    "def_go_06v0",
    "def_mim",
)
STRUCTURE = {"def_mc": "DEF-MC", "def_ms": "DEF-MS", "def_go": "DEF-GO", "def_mim": "DEF-MIM"}
sys.path.insert(0, str(ROOT / "sim"))


def _subckt(spice: str, name: str) -> list[str]:
    match = re.search(rf"^\.subckt {name}\b.*?^\.ends", spice, re.S | re.M)
    assert match, name
    return match.group(0).splitlines()


# ---------------------------------------------------------------------------
# Layout generator
# ---------------------------------------------------------------------------
def test_generator_is_deterministic_and_matches_the_committed_build() -> None:
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    script = (
        "import json, sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(LAYOUT_DIR)!r})\n"
        "import generate\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    m = generate.build(Path(td), fill=False)\n"
        "    print(json.dumps(m))\n"
    )
    proc = subprocess.run([klt_python(), "-c", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"generate.build failed:\n{proc.stdout}\n{proc.stderr}"
    fresh = json.loads(proc.stdout.strip().splitlines()[-1])
    committed = json.loads((BUILD_DIR / "manifest.json").read_text())
    assert fresh["gds_sha256"] == committed["gds_sha256"]
    assert fresh["spice_sha256"] == committed["spice_sha256"]
    assert tuple(fresh["cells"]) == CELLS
    assert sha256_hex((BUILD_DIR / "def_arrays.gds").read_bytes()) == committed["gds_sha256"]
    assert sha256_hex((BUILD_DIR / "def_arrays.spice").read_bytes()) == committed["spice_sha256"]


def _assert_verification(build_dir: Path) -> None:
    rep = json.loads((build_dir / "verification.json").read_text())
    manifest = json.loads((build_dir / "manifest.json").read_text())
    assert rep["family"] == "def-arrays" and tuple(rep["cells"]) == CELLS
    assert rep["structure_id"] == ["DEF-MC", "DEF-MS", "DEF-GO", "DEF-MIM"]
    assert rep["gds_sha256"] == manifest["gds_sha256"]
    assert rep["spice_sha256"] == manifest["spice_sha256"]
    assert rep["klt"]["pinned_commit"] == json.loads(
        (ROOT / "layout" / "toolchain.json").read_text()
    )["klt_last_verified_commit"]
    assert rep["deterministic"].startswith("two builds hash identically")
    for cell in CELLS:
        assert rep["drc"][cell]["status"] == "clean" and rep["drc"][cell]["violations"] == 0, cell
        lvs = rep["lvs"][cell]
        assert lvs["status"] == "match" and lvs["error_count"] == 0, cell
        for kind in ("nets", "devices", "pins"):
            counts = lvs["counts"][kind]
            assert counts["layout"] == counts["reference"] == counts["matched"] > 0, (cell, kind)
        assert lvs["fault_control"]["status"] == "mismatch", cell
        assert lvs["fault_control"]["error_count"] > 0, cell
        assert manifest["cells"][cell]["standalone_gds_sha256"], cell


def test_committed_verification_records_drc_clean_and_lvs_match_per_array() -> None:
    _assert_verification(BUILD_DIR)


@pytest.mark.slow
def test_def_arrays_cells_pass_drc_and_lvs_now(tmp_path: Path) -> None:
    """The acceptance criterion, re-run through the shared verifier driver with
    `--out`: every cell `klt drc` clean on its own and `klt lvs` matched
    against the generator's netlist, each with a fault control that must
    mismatch, while the committed record stays as it is."""
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    committed = BUILD_DIR / "verification.json"
    before = committed.stat().st_mtime_ns, committed.read_bytes()
    proc = subprocess.run(
        [klt_python(), str(LAYOUT_DIR / "verify.py"), "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (committed.stat().st_mtime_ns, committed.read_bytes()) == before
    assert proc.returncode == 0, f"verify.py failed:\n{proc.stdout}\n{proc.stderr}"
    _assert_verification(tmp_path)


def test_each_array_has_sixteen_sections_and_a_matched_reference_member() -> None:
    manifest = json.loads((BUILD_DIR / "manifest.json").read_text())
    spice = (BUILD_DIR / "def_arrays.spice").read_text()
    assert manifest["totals"]["arrays"] == 13 and manifest["totals"]["sections"] == 208
    for cell in CELLS:
        info = manifest["cells"][cell]
        assert info["sections"] == 16 and info["reference_member"] == 16
        assert 3750.0 <= info["section_window_um2"] < 3751.0
        block = _subckt(spice, cell)
        members = {line.split()[0].split("_")[1] for line in block if line.startswith("Xsw_")}
        assert members == {str(k) for k in range(17)}, cell
        if not cell.startswith("def_ms"):
            # Leakage banks: the reference member (16) is an open attach stub, so
            # nothing but its own switch group touches its nets.
            others = [line for line in block[1:-1] if not line.startswith("Xsw_")]
            assert not [line for line in others if re.search(r"_16\b", line)], cell
        if cell.startswith("def_ms"):
            # Kelvin short: its leads see the same node on both sides.
            lead = [line for line in block if line.startswith(("Rlead_fp_16 ", "Rlead_fn_16 "))]
            assert len(lead) == 2 and lead[0].split()[2] == lead[1].split()[2], cell
            assert not any(line.startswith("Rbody_16 ") for line in block), cell


# ---------------------------------------------------------------------------
# Bench fragments, summary and records
# ---------------------------------------------------------------------------
def test_bench_fragments_and_summary_are_current() -> None:
    for script in ("render.py", "summarize.py"):
        proc = subprocess.run(
            [sys.executable, str(BENCH_DIR / script), "--check"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{script} --check:\n{proc.stdout}{proc.stderr}"


def _records(exp: str) -> list[Path]:
    return sorted((BENCH_DIR / exp / "records").glob("*.md"))


@pytest.mark.parametrize("exp", EXPERIMENTS)
def test_record_is_characterized_complete_and_names_its_reference(exp: str) -> None:
    records = _records(exp)
    assert records, exp
    text = records[-1].read_text()
    assert "**Status**: characterized" in text
    assert "45 of 45 requested points completed" in text
    assert "Full PVT matrix" in text
    assert "(simulated; not a model-accuracy claim)" in text
    base = exp.removesuffix("_bias")
    assert f"- **Structure**: `{STRUCTURE[base]}`" in text
    assert "- **On-die reference**: member 16" in text
    assert "model-accuracy claim" in text and "claim_scope: model" not in text
    rid = records[-1].stem
    bundle = BENCH_DIR / exp / "corners" / rid
    assert not (bundle / "INCOMPLETE").exists()
    manifest_sha = re.search(r"Manifest SHA-256\*\*: `([0-9a-f]{64})`", text)
    netlist_sha = re.search(r"Netlist fragment SHA-256\*\*: `([0-9a-f]{64})`", text)
    assert manifest_sha and netlist_sha
    # The record's inputs are the committed inputs (a fragment edit makes the
    # record stale: run the bench again with --supersedes, never edit it).
    assert sha256_hex((BENCH_DIR / exp / "testbench" / "tb.json").read_bytes()) == manifest_sha[1]
    assert sha256_hex((BENCH_DIR / exp / "testbench" / f"{exp}.spice").read_bytes()) == netlist_sha[1]


def test_records_are_never_deleted_only_superseded() -> None:
    for exp in EXPERIMENTS:
        for record in _records(exp):
            assert record.stem in {p.name for p in (BENCH_DIR / exp / "corners").iterdir()}
