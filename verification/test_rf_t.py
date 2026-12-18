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
sys.path.insert(0, str(ROOT))
from layout.toolchain_pin import klt_python  # noqa: I001
RECORD = ROOT / "layout" / "rf_t" / "build" / "verification.json"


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


TOOLCHAIN_PROBE = r"""
import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from layout import toolchain_pin
from layout.rf_t import verify

case = sys.argv[2]
pinned = json.loads(toolchain_pin.PIN_FILE.read_text())["klt_required_commands"]
listed = {
    "ok": [*pinned, "gen", "gen-compose"],
    "gen_missing": [*pinned, "gen-compose"],
    "pinned_missing": [c for c in pinned if c != pinned[-1]] + ["gen"],
    "help_fails": [*pinned, "gen"],
    "pinned_only": pinned,
}[case]
calls = []


def fake_run(cmd, **_kwargs):
    calls.append(cmd)
    if cmd[1:] == ["--help"]:
        if case == "help_fails":
            return subprocess.CompletedProcess(cmd, 2, stdout="")
        rows = "".join(f"    {c:<20} run {c}\n" for c in listed)
        return subprocess.CompletedProcess(
            cmd, 0, stdout="positional arguments:\n  <command>\n" + rows
        )
    return subprocess.CompletedProcess(cmd, 0, stdout="klt 0.0.probe\n")


subprocess.run = fake_run
verify.KLT = "klt"  # the stub never runs it; keeps the diagnostics free of host paths
checks = [("toolchain", verify.check_toolchain)]
if case == "pinned_only":
    checks += [
        ("shared", lambda: toolchain_pin.check_klt_capabilities("klt")),
        (
            "shared_extra",
            lambda: toolchain_pin.check_klt_capabilities(
                "klt", extra_required=verify.EXTRA_REQUIRED_COMMANDS
            ),
        ),
    ]
outcome = {}
for name, check in checks:
    calls.clear()
    try:
        outcome[name] = {"report": check()}
    except RuntimeError as exc:
        outcome[name] = {"error": str(exc)}
    outcome[name]["help_calls"] = sum(cmd[1:] == ["--help"] for cmd in calls)
print(json.dumps(outcome))
"""

PIN = json.loads((ROOT / "layout" / "toolchain.json").read_text())
CAPABILITIES = {
    "klt_binary": "klt",
    "required_commands": PIN["klt_required_commands"],
    "pinned_commit": PIN["klt_last_verified_commit"],
}


def toolchain_outcomes(case: str) -> dict:
    proc = subprocess.run(
        [klt_python(), "-c", TOOLCHAIN_PROBE, str(ROOT), case],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{case}:\n{proc.stdout}\n{proc.stderr}"
    return json.loads(proc.stdout)


def single_probe_error(outcomes: dict, name: str = "toolchain") -> str:
    """The error the `name` check raised after exactly one `klt --help` probe."""
    outcome = outcomes[name]
    assert outcome["help_calls"] == 1, outcome
    assert "error" in outcome, f"{name} passed: {outcome}"
    return outcome["error"]


def test_rf_t_toolchain_check_probes_help_once_and_keeps_the_report() -> None:
    report = {
        **CAPABILITIES,
        "extra_required_commands": ["gen"],
        "klt_version": "klt 0.0.probe",
    }
    outcome = toolchain_outcomes("ok")
    assert outcome == {"toolchain": {"report": report, "help_calls": 1}}
    assert list(outcome["toolchain"]["report"]) == list(report)


def test_rf_t_toolchain_check_names_a_missing_gen_beside_gen_compose() -> None:
    error = single_probe_error(toolchain_outcomes("gen_missing"))
    assert "`klt` is missing required subcommands ['gen']" in error


def test_rf_t_toolchain_check_names_a_missing_pinned_command() -> None:
    missing = PIN["klt_required_commands"][-1]
    error = single_probe_error(toolchain_outcomes("pinned_missing"))
    assert f"`klt` is missing required subcommands ['{missing}']" in error


def test_rf_t_toolchain_check_fails_when_help_fails() -> None:
    error = single_probe_error(toolchain_outcomes("help_fails"))
    assert error.startswith("Unable to run `klt --help` (exit 2)")


def test_shared_capability_check_needs_only_the_pinned_commands() -> None:
    outcomes = toolchain_outcomes("pinned_only")
    assert outcomes["shared"] == {"report": CAPABILITIES, "help_calls": 1}
    error = single_probe_error(outcomes, "shared_extra")
    assert "`klt` is missing required subcommands ['gen']" in error


def test_rf_t_geometry_matrix_matches_spec() -> None:
    proc = subprocess.run(
        [klt_python(), "-c", MATRIX_PROBE, str(ROOT)],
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
            [klt_python(), "-c", CELL_PROBE, str(ROOT), td, str(RECORD)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
