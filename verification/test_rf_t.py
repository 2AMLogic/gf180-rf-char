# SPDX-License-Identifier: Apache-2.0
"""Pytest checks for the `layout/rf_t/` RF-T structure generators.

The full 252-cell physical verification (`layout/rf_t/verify.py`, ~8 min) is
recorded in `layout/rf_t/build/verification.json`; these tests re-derive the
geometry matrix from the spec table, check every cell's GDS against that record
and re-verify one cell per family and kind with `klt drc` / `klt lvs`.

The LDMOS cells embed what `klt gen --pdk-pcell` renders, so the record
reproduces only under the RF-T build `layout/toolchain.json` pins
(`klt_evidence_pins.rf_t`). The `klt` checks refuse any other build, and the
CI install is held to the same commit.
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
from layout.toolchain_pin import KLT, check_klt_capabilities, klt_python, sha256_hex

RECORD = artifacts.current("rf_t") / "verification.json"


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


LEGACY_CACHE_PROBE = r"""
import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from unittest.mock import patch
from layout.rf_t import generate as g
from layout.rf_t import verify as v

work = Path(sys.argv[2])
record = json.loads(Path(sys.argv[3]).read_text())
geo = next(geo for geo in g.all_geometries() if geo.tag == "pfet_10v0_asym_w25_l0p6_nf16")
run = subprocess.run

# Simulate an older klt that draws different geometry for the same PCell key.
def old_klt(args, **kwargs):
    args = list(args)
    args[args.index("--params") + 1] = json.dumps({"w": 5.0, "l": geo.l_um})
    return run(args, **kwargs)

with patch.object(subprocess, "run", old_klt):
    g._ldmos_pcell(geo, work / "pcells")

# Switch to the real pinned build, verifying the three affected cells.
g.FAMILIES = (geo.family,)
g.all_geometries = lambda: [geo]
v.check_fault_controls = lambda *_: {}
sys.argv = ["verify.py", "--build", str(work), "--skip-native-drc"]
v.main()
result = json.loads((work / "verification.json").read_text())
assert result["cells"]["clean"] == 3
for key, cell in result["cells"]["by_cell"].items():
    assert cell["gds_sha256"] == record["cells"]["by_cell"][key]["gds_sha256"], key
"""


DETERMINISM_PROBE = r"""
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import klayout.db as db
from layout.rf_t import generate as g
from layout.rf_t import verify as v

build, cache = Path(sys.argv[2]) / "build", Path(sys.argv[2]) / "pcells"
# One DUT in each of two families keeps the real exports small.
geos = [
    next(geo for geo in g.all_geometries() if geo.tag == tag)
    for tag in ("nfet_03v3_w5_l0p28_nf8", "nfet_06v0_nvt_w5_l1p8_nf4")
]
g.FAMILIES = tuple(geo.family for geo in geos)
g.all_geometries = lambda: geos
families = []
for family in g.FAMILIES:
    info = g.export_family(family, build, cache)
    families.append({"family": info["cell"], "gds_sha256": info["gds_sha256"]})
before = {path.name: path.read_bytes() for path in build.iterdir()}

real_build, built = g.build_family, []
changed = None


def build_family(layout, family, cache_dir):
    top, info, spice = real_build(layout, family, cache_dir)
    built.append(top.name)
    if top.name == changed:
        top.shapes(layout.layer(42, 0)).insert(db.Box(0, 0, 1000, 1000))
    return top, info, spice


g.build_family = build_family
hashes = v.check_determinism(families, cache)
assert list(hashes.items()) == [
    (bank, v.hashlib.sha256(before[f"{bank}.gds"]).hexdigest()) for bank in ("rf_t_3v", "rf_t_nvt")
], hashes
assert built == ["rf_t_3v", "rf_t_nvt"], built  # one rebuild each

for changed in ("rf_t_3v", "rf_t_nvt"):
    try:
        v.check_determinism(families, cache)
    except AssertionError as exc:
        assert str(exc) == f"{changed}: non-deterministic GDS across two builds", exc
    else:
        raise SystemExit(f"{changed}: a changed rebuild passed")
assert {path.name: path.read_bytes() for path in build.iterdir()} == before
"""


TOOLCHAIN_PROBE = r"""
import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from layout import toolchain_pin
from layout.rf_t import verify

case = sys.argv[2]
pin = json.loads(toolchain_pin.PIN_FILE.read_text())
rf_t_commit = pin["klt_evidence_pins"]["rf_t"]["klt_install"].rsplit("@", 1)[-1]
pinned = pin["klt_required_commands"]
listed = {
    "ok": [*pinned, "gen", "gen-compose"],
    "gen_missing": [*pinned, "gen-compose"],
    "pinned_missing": [c for c in pinned if c != pinned[-1]] + ["gen"],
    "help_fails": [*pinned, "gen"],
    "pinned_only": pinned,
}.get(case, [*pinned, "gen"])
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
    if cmd[1:] == ["version", "--format", "json"]:
        if case == "build_unknown":
            return subprocess.CompletedProcess(cmd, 2, stdout="")
        commit = "f" * 40 if case == "build_mismatch" else rf_t_commit
        identity = {"version": "0.0.probe", "git_commit": commit}
        if case != "build_cleanliness_unknown":
            identity["dirty"] = case == "build_dirty"
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(identity))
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
        ("shared_rf_t", lambda: toolchain_pin.check_klt_capabilities("klt", evidence="rf_t")),
    ]
outcome = {}
for name, check in checks:
    calls.clear()
    try:
        outcome[name] = {"report": check()}
    except RuntimeError as exc:
        outcome[name] = {"error": str(exc)}
    outcome[name]["help_calls"] = sum(cmd[1:] == ["--help"] for cmd in calls)
    outcome[name]["version_calls"] = sum(cmd[1:] == ["version", "--format", "json"] for cmd in calls)
print(json.dumps(outcome))
"""

PIN = json.loads((ROOT / "layout" / "toolchain.json").read_text())
RF_T_INSTALL = PIN["klt_evidence_pins"]["rf_t"]["klt_install"]
RF_T_COMMIT = RF_T_INSTALL.rsplit("@", 1)[-1]
LAYOUT_CAPABILITIES = {
    "klt_binary": "klt",
    "required_commands": PIN["klt_required_commands"],
    "pinned_commit": PIN["klt_last_verified_commit"],
}
RF_T_CAPABILITIES = {**LAYOUT_CAPABILITIES, "pinned_commit": RF_T_COMMIT}


def toolchain_outcomes(case: str) -> dict:
    proc = subprocess.run(
        [klt_python(), "-c", TOOLCHAIN_PROBE, str(ROOT), case],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{case}:\n{proc.stdout}\n{proc.stderr}"
    return json.loads(proc.stdout)


def single_probe_error(outcomes: dict, name: str = "toolchain", *, version_calls: int = 0) -> str:
    """The error the `name` check raised after exactly one `klt --help` probe and
    `version_calls` `klt version` probes."""
    outcome = outcomes[name]
    assert outcome["help_calls"] == 1, outcome
    assert outcome["version_calls"] == version_calls, outcome
    assert "error" in outcome, f"{name} passed: {outcome}"
    return outcome["error"]


def require_rf_t_build() -> None:
    check_klt_capabilities(KLT, extra_required=("gen",), evidence="rf_t")


def test_rf_t_toolchain_check_probes_help_once_and_keeps_the_report() -> None:
    report = {
        **RF_T_CAPABILITIES,
        "extra_required_commands": ["gen"],
        "klt_version": "klt 0.0.probe",
    }
    outcome = toolchain_outcomes("ok")
    assert outcome == {"toolchain": {"report": report, "help_calls": 1, "version_calls": 1}}
    assert list(outcome["toolchain"]["report"]) == list(report)


def test_rf_t_toolchain_check_names_a_missing_gen_beside_gen_compose() -> None:
    error = single_probe_error(toolchain_outcomes("gen_missing"))
    assert "`klt` is missing required subcommands ['gen']" in error
    assert f'uv tool install "{RF_T_INSTALL}"' in error


def test_rf_t_toolchain_check_names_a_missing_pinned_command() -> None:
    missing = PIN["klt_required_commands"][-1]
    error = single_probe_error(toolchain_outcomes("pinned_missing"))
    assert f"`klt` is missing required subcommands ['{missing}']" in error


def test_rf_t_toolchain_check_fails_when_help_fails() -> None:
    error = single_probe_error(toolchain_outcomes("help_fails"))
    assert error.startswith("Unable to run `klt --help` (exit 2)")
    assert f'uv tool install "{RF_T_INSTALL}"' in error


def test_rf_t_toolchain_check_refuses_a_build_other_than_the_rf_t_pin() -> None:
    error = single_probe_error(toolchain_outcomes("build_mismatch"), version_calls=1)
    assert f"`klt` reports klt 0.0.probe (commit {'f' * 40}, dirty=False)" in error
    assert f"(klt_evidence_pins.rf_t) requires a clean build at {RF_T_COMMIT}" in error
    assert f'uv tool install "{RF_T_INSTALL}"' in error
    unknown = single_probe_error(toolchain_outcomes("build_unknown"), version_calls=1)
    assert "`klt` reports klt unknown (commit unknown, dirty=None)" in unknown


@pytest.mark.parametrize(("case", "dirty"), [("build_dirty", True), ("build_cleanliness_unknown", None)])
def test_rf_t_toolchain_check_requires_a_clean_build_at_the_pin(case: str, dirty: bool | None) -> None:
    error = single_probe_error(toolchain_outcomes(case), version_calls=1)
    assert f"(commit {RF_T_COMMIT}, dirty={dirty!r})" in error
    assert f"requires a clean build at {RF_T_COMMIT}" in error


def test_shared_capability_check_needs_only_the_pinned_commands() -> None:
    outcomes = toolchain_outcomes("pinned_only")
    assert outcomes["shared"] == {
        "report": LAYOUT_CAPABILITIES,
        "help_calls": 1,
        "version_calls": 0,
    }
    error = single_probe_error(outcomes, "shared_extra")
    assert "`klt` is missing required subcommands ['gen']" in error
    assert f'uv tool install "{PIN["klt_install"]}"' in error
    assert outcomes["shared_rf_t"] == {
        "report": RF_T_CAPABILITIES,
        "help_calls": 1,
        "version_calls": 1,
    }


def _ci_klt_commit() -> str:
    """The klt commit CI installs: the toolchain action's `klt-commit` default."""
    action = (ROOT / ".github" / "actions" / "pytest-toolchain" / "action.yml").read_text()
    block = re.search(r"^  klt-commit:\n((?:    [^\n]*\n)+)", action, re.MULTILINE)
    default = re.search(r"^    default: ([0-9a-f]{40})$", block.group(1) if block else "", re.MULTILINE)
    assert default, "action.yml must default klt-commit to a full klayout-tools commit"
    return default.group(1)


def test_ci_installs_the_documented_rf_t_build() -> None:
    """CI checks RF-T under its one `klt` install, so that commit and the RF-T pin
    may not drift apart: that drift is how the default pin stopped reproducing
    the record without any check noticing."""
    assert RF_T_INSTALL == f"git+https://github.com/2AMLogic/klayout-tools@{_ci_klt_commit()}"
    for workflow in (ROOT / ".github" / "workflows").glob("*.yml"):
        assert "klt-commit" not in workflow.read_text(), f"{workflow.name} overrides klt-commit"


def test_rf_t_geometry_matrix_matches_spec() -> None:
    proc = subprocess.run(
        [klt_python(), "-c", MATRIX_PROBE, str(ROOT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"


def test_rf_t_determinism_compares_each_exported_bank_with_one_rebuild(tmp_path: Path) -> None:
    proc = subprocess.run(
        [klt_python(), "-c", DETERMINISM_PROBE, str(ROOT), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_t_all_cells_match_the_committed_record(tmp_path: Path) -> None:
    """Compare the complete set of generated standalone GDS files with the record."""
    if not RECORD.is_file():
        pytest.skip("layout/rf_t/build/verification.json not present")
    record = json.loads(RECORD.read_text())
    expected = {key: cell["gds_sha256"] for key, cell in record["cells"]["by_cell"].items()}
    assert len(expected) == 252
    require_rf_t_build()
    proc = subprocess.run(
        [klt_python(), str(ROOT / "layout" / "rf_t" / "generate.py"), "--out", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
    generated = {
        f"{gds.stem.split('_', 2)[1]}:{gds.stem}": sha256_hex(gds.read_bytes())
        for gds in (tmp_path / "cells").glob("*.gds")
    }
    assert generated == expected
    assert {
        bank.stem: sha256_hex(bank.read_bytes()) for bank in tmp_path.glob("*.gds")
    } == record["deterministic_gds_sha256"]
    if RECORD.is_relative_to(artifacts.RECORDS):
        artifacts.validate(RECORD.parent, "rf_t", RECORD.parent.name, tmp_path)


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_t_verifier_rebuilds_pcells_after_switching_klt(tmp_path: Path) -> None:
    if not RECORD.is_file():
        pytest.skip("layout/rf_t/build/verification.json not present")
    proc = subprocess.run(
        [klt_python(), "-c", LEGACY_CACHE_PROBE, str(ROOT), str(tmp_path), str(RECORD)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_t_probe_cells_drc_lvs_match_committed_record() -> None:
    if not RECORD.is_file():
        pytest.skip("layout/rf_t/build/verification.json not present")
    # The Git baseline keeps its checks after a later record is selected.
    for path in {ROOT / artifacts.BUILDS["rf_t"] / "verification.json", RECORD}:
        record = json.loads(path.read_text())
        assert record["cells"]["cells_checked"] == 252
        assert record["cells"]["clean"] == 252
        assert set(record["fault_controls"].values()) == {"mismatch"}
        assert record["native_open_pdks_klayout_drc"]["status"] in ("clean", "pcell_baseline")
    require_rf_t_build()
    with tempfile.TemporaryDirectory() as td:
        proc = subprocess.run(
            [klt_python(), "-c", CELL_PROBE, str(ROOT), td, str(RECORD)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
