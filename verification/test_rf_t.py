# SPDX-License-Identifier: Apache-2.0
"""Pytest checks for the `layout/rf_t/` RF-T structure generators.

The full 252-cell physical verification (`layout/rf_t/verify.py`, ~8 min) is
recorded in `layout/rf_t/build/verification.json`; these tests re-derive the
geometry matrix from the spec table and re-verify one cell per family and kind
against that committed record.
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
RECORD = ROOT / "layout" / "rf_t" / "build" / "verification.json"


def _klt_python() -> str:
    """The Python paired with `klt` (carries `klayout.db`)."""
    klt_bin = shutil.which("klt")
    if klt_bin is not None:
        candidate = Path(klt_bin).resolve().with_name("python")
        if candidate.exists():
            return str(candidate)
    return sys.executable


MATRIX_PROBE = r"""
import sys
sys.path.insert(0, sys.argv[1])
from layout.rf_t import generate as g

geos = g.all_geometries()
assert len(geos) == 84, len(geos)
want = {
    "rf-t-3v": {"nfet_03v3": 12, "pfet_03v3": 12},
    "rf-t-6v": {"nfet_06v0": 12, "pfet_06v0": 12},
    "rf-t-10v": {"nfet_10v0_asym": 12, "pfet_10v0_asym": 12},
    "rf-t-nvt": {"nfet_06v0_nvt": 12},
}
counts = {}
for geo in geos:
    counts.setdefault(f"rf-t-{geo.family.key}", {}).setdefault(geo.device.model, 0)
    counts[f"rf-t-{geo.family.key}"][geo.device.model] += 1
assert counts == want, counts
by_tag = {geo.tag: geo for geo in geos}
for tag, l in [
    ("nfet_03v3_w20_l1_nf32", 1.0), ("nfet_03v3_w5_l0p28_nf8", 0.28),
    ("nfet_06v0_w5_l0p7_nf8", 0.7), ("pfet_06v0_w5_l0p55_nf8", 0.55), ("pfet_06v0_w20_l2_nf32", 2.0),
    ("nfet_10v0_asym_w25_l0p6_nf4", 0.6), ("pfet_10v0_asym_w10_l2_nf16", 2.0),
    ("nfet_06v0_nvt_w5_l1p8_nf4", 1.8), ("nfet_06v0_nvt_w10_l4_nf16", 4.0),
]:
    assert by_tag[tag].l_um == l, tag
for fam in g.FAMILIES:
    assert set(fam.w_f_um) == ({5.0, 10.0, 25.0} if fam.key == "10v" else {5.0, 10.0, 20.0}), fam.key
    assert set(fam.nf) == ({4, 16} if fam.key in ("10v", "nvt") else {8, 32}), fam.key
    assert fam.ring_stage_class == ("6v0" if fam.key == "6v" else "3v3"), fam.key
print("matrix ok")
"""


CELL_PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import klayout.db as db
from layout.rf_t import generate as g
from layout.rf_t import verify as v

work = Path(sys.argv[2])
record = json.loads(Path(sys.argv[3]).read_text())
cells_dir = work / "cells"
cells_dir.mkdir(parents=True)
cache = work / "pcells"
probe_tags = {
    "rf-t-3v": "nfet_03v3_w5_l0p28_nf8",
    "rf-t-6v": "pfet_06v0_w20_l2_nf32",
    "rf-t-10v": "pfet_10v0_asym_w25_l0p6_nf16",
    "rf-t-nvt": "nfet_06v0_nvt_w10_l4_nf16",
}
geos = {geo.tag: geo for geo in g.all_geometries()}
for kind, builder in g.BUILDERS:
    for tag in probe_tags.values():
        geo = geos[tag]
        name = getattr(geo, f"{kind}_cell")
        ly = db.Layout()
        ly.dbu = 0.001
        _cell, _info, spice = builder(ly, geo, cache)
        g.mvp.write_deterministic_gds(ly, cells_dir / f"{name}.gds")
        (cells_dir / f"{name}.spice").write_text("\n".join(spice) + "\n")
        result = v.verify_one((kind, name, geo, cells_dir))
        committed = record["cells"]["by_cell"][f"{kind}:{name}"]
        assert result["gds_sha256"] == committed["gds_sha256"], f"{name}: committed record is stale"
print("probe ok")
"""


def test_rf_t_geometry_matrix_matches_spec() -> None:
    proc = subprocess.run(
        [_klt_python(), "-c", MATRIX_PROBE, str(ROOT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_t_probe_cells_drc_lvs_match_committed_record() -> None:
    if not RECORD.is_file():
        pytest.skip("layout/rf_t/build/verification.json not present")
    record = json.loads(RECORD.read_text())
    assert record["cells"]["cells_checked"] == 252
    assert record["cells"]["clean"] == 252
    assert set(record["fault_controls"].values()) == {"mismatch"}
    assert record["native_open_pdks_klayout_drc"]["status"] in ("clean", "pcell_baseline")
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [_klt_python(), "-c", CELL_PROBE, str(ROOT), td, str(RECORD)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
