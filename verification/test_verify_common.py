# SPDX-License-Identifier: Apache-2.0
"""The shared policies in `layout/verify_common.py` behind `drc_cell` (the
`klt drc` command on the standalone GDS, its two rejection conditions, and
the four fields it returns), behind `check_determinism`, which hands the
`def_arrays` and `rf_infra` verifiers the manifest their report is written
from, behind `require_mismatch` and `require_match`, which decide whether an
LVS fault control was caught and whether a cell's clean LVS run matched, behind
`verify_family`, the driver both verifiers run (where it builds and reports, and
what it records), and behind `lvs_request`, which is every family's `klt lvs` request: the
flat, pin-anchored GF180 fields are shared, and each family's device policy is
spelled at its call site.

`klt` is not run here: `run_klt` is replaced for the DRC, clean-LVS and
fault-control checks, the capability check and version report are fixed, a
stand-in generator stands in for a family's `build`, and a request is compared
as the `json.dumps` bytes `run_klt` writes to `klt` stdin, so key order is part
of every family's request. The family wrappers need `klayout.db`, hence the
`klt` interpreter.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import layout.verify_common as verify_common  # noqa: I001
from layout.toolchain_pin import klt_python  # noqa: I001

DECK_HASH = "sha256:" + "ab" * 32
HOST_PDK = Path("/PDK install/gf180mcuD")
HOST_RUN = Path("/scratch/DRC run")
DRC_DECK = Path("libs.tech/klayout/tech/drc/gf180mcu.drc")
HOST = (["/KLayout app/klayout"], HOST_PDK / DRC_DECK, HOST_RUN)
DOCKER = (
    ["docker", "run", "--rm", "-v", f"{HOST_PDK}:/pdk:ro", "-v", f"{HOST_RUN}:/work", "klayout-drc:0.30.12", "klayout"],
    Path("/pdk") / DRC_DECK,
    Path("/work"),
)
MACRO = "rf_char_block"
PCELL = "pcell_pfet_10v0_asym_w5_l0p6"


@pytest.mark.parametrize(
    ("runner", "gds_stem", "report_stem", "top", "decks", "workers"),
    [
        (HOST, MACRO, "native_drc", MACRO, "all,-cup", "max"),
        (HOST, "precheck_mapped", "precheck_mapped_drc", MACRO, "all,-cup", "max"),
        (DOCKER, MACRO, "native_drc", MACRO, "all,-cup", "max"),
        (HOST, "rf_t_10v", "rf_t_10v", "rf_t_10v", "all,-density,-cup", 2),
        (HOST, PCELL, PCELL, PCELL, "all,-density,-cup", 2),
    ],
    ids=["macro-host", "macro-mapped", "macro-docker", "rf-t-bank", "rf-t-pcell"],
)
def test_native_drc_command(
    runner: tuple[list[str], Path, Path], gds_stem: str, report_stem: str, top: str, decks: str, workers: int | str
) -> None:
    prefix, deck, work = runner
    gds = work / f"{gds_stem}.gds"
    report = work / f"{report_stem}.lyrdb"
    cmd = verify_common.native_drc_command(prefix, deck, gds, report, top=top, decks=decks, workers=workers)
    assert cmd == [
        *prefix,
        "-b",
        "-r",
        str(deck),
        "-rd",
        f"input={gds}",
        "-rd",
        f"report={report}",
        "-rd",
        f"topcell={top}",
        "-rd",
        "variant=gf180mcuD",
        "-rd",
        f"decks={decks}",
        "-rd",
        "run_mode=deep",
        "-rd",
        f"workers={workers}",
        "-rd",
        "threads=2",
    ]


def _drc_report(*, status: str = "clean", violations: int = 0) -> dict:
    """A `klt drc --format json` report with only the keys `drc_cell` reads."""
    return {
        "status": status,
        "violation_count": violations,
        "rule_counts": {"met2.space.1": violations} if violations else {},
        "coverage": {"rules_checked": ["met2.space.1", "met2.width.1", "via2.enclosing.met2.1"]},
        "provenance": {"deck": {"content_hash": DECK_HASH}},
    }


def _stub_lvs(monkeypatch: pytest.MonkeyPatch, report: dict) -> list[tuple]:
    calls: list[tuple] = []

    def fake_run_klt(
        args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)
    ) -> dict:
        calls.append((list(args), request, codes))
        return report

    monkeypatch.setattr(verify_common, "run_klt", fake_run_klt)
    return calls


def test_require_mismatch_returns_the_report_of_a_caught_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = {"status": "mismatch", "error_count": 2}
    calls = _stub_lvs(monkeypatch, report)
    request = {"layout": {}}
    assert verify_common.require_mismatch("dropped_x", request) is report
    assert calls == [(["lvs", "-"], request, (0, 3))]


@pytest.mark.parametrize(
    "report",
    [{"status": "match", "error_count": 0}, {"status": "mismatch", "error_count": 0}],
    ids=["match", "no-errors"],
)
def test_require_mismatch_names_an_escaped_control(
    monkeypatch: pytest.MonkeyPatch, report: dict
) -> None:
    _stub_lvs(monkeypatch, report)
    with pytest.raises(AssertionError, match="dropped_x fault control escaped LVS"):
        verify_common.require_mismatch("dropped_x", {})


COUNTS = {"nets": {"layout": 4, "reference": 4, "matched": 4}}


def test_require_match_returns_the_three_recorded_fields_of_a_clean_cell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = {"status": "match", "error_count": 0, "counts": COUNTS, "not_recorded": "x"}
    calls = _stub_lvs(monkeypatch, report)
    request = {"layout": {}}
    assert verify_common.require_match("def_mc_m1", request) == {
        "status": "match",
        "error_count": 0,
        "counts": COUNTS,
    }
    assert calls == [(["lvs", "-"], request, (0,))]


@pytest.mark.parametrize(
    "report",
    [{"status": "mismatch", "error_count": 2, "counts": COUNTS}, {"status": "match", "error_count": 1}],
    ids=["mismatch", "errors"],
)
def test_require_match_names_a_cell_that_is_not_a_clean_match(
    monkeypatch: pytest.MonkeyPatch, report: dict
) -> None:
    _stub_lvs(monkeypatch, report)
    with pytest.raises(AssertionError) as excinfo:
        verify_common.require_match("def_mc_m1", {})
    assert str(excinfo.value) == (
        f"def_mc_m1 LVS: status={report['status']}, errors={report['error_count']}, "
        f"counts={report.get('counts')}"
    )


def test_drc_cell_checks_the_standalone_gds_under_the_given_cells_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run_klt(
        args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)
    ) -> dict:
        calls.append(list(args))
        return _drc_report()

    monkeypatch.setattr(verify_common, "run_klt", fake_run_klt)
    entry = verify_common.drc_cell(tmp_path, "spiral_l1")
    assert calls == [["drc", str(tmp_path / "spiral_l1.gds"), "--deck", "gf180mcu", "--top", "spiral_l1"]]
    assert entry == {"status": "clean", "violations": 0, "rules_checked": 3, "deck_hash": DECK_HASH}


@pytest.mark.parametrize(
    "report", [_drc_report(status="violations"), _drc_report(violations=2)], ids=["not-clean", "violations"]
)
def test_drc_cell_rejects_anything_but_clean_with_zero_violations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report: dict
) -> None:
    monkeypatch.setattr(verify_common, "run_klt", lambda args, **kwargs: report)
    with pytest.raises(AssertionError) as excinfo:
        verify_common.drc_cell(tmp_path, "def_mim")
    assert str(excinfo.value) == f"def_mim failed DRC: {report['rule_counts']}"


# ------------------------------------------------------------ Determinism check
class _Generator:
    """A stand-in family generator: `build` records its output directory,
    writes and returns a manifest, and lets `edit` change every build after
    the first."""

    def __init__(self, edit: Callable[[dict], object] | None = None) -> None:
        self.dirs: list[Path] = []
        self.edit = edit

    def build(self, out_dir: Path) -> dict:
        self.dirs.append(out_dir)
        manifest = {
            "gds_sha256": "1" * 64,
            "spice_sha256": "2" * 64,
            "cells": {
                "def_mc_m1": {"standalone_gds_sha256": "3" * 64},
                "def_go_03v3": {"standalone_gds_sha256": "4" * 64},
            },
        }
        if len(self.dirs) > 1 and self.edit is not None:
            self.edit(manifest)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "manifest.json").write_text(json.dumps(manifest))
        return manifest


def test_check_determinism_keeps_the_first_build_and_returns_its_manifest(tmp_path: Path) -> None:
    out_dir = tmp_path / "chosen"
    generate = _Generator()
    manifest = verify_common.check_determinism(generate, out_dir)
    assert generate.dirs[0] == out_dir
    assert json.loads((out_dir / "manifest.json").read_text()) == manifest
    assert generate.dirs[1] != out_dir and not generate.dirs[1].exists()
    assert list(manifest["cells"]) == ["def_mc_m1", "def_go_03v3"]


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        pytest.param(lambda m: m.__setitem__("gds_sha256", "f" * 64), "output: gds_sha256", id="gds"),
        pytest.param(lambda m: m.__setitem__("spice_sha256", "f" * 64), "output: spice_sha256", id="spice"),
        pytest.param(
            lambda m: m["cells"]["def_go_03v3"].__setitem__("standalone_gds_sha256", "f" * 64),
            "standalone GDS for def_go_03v3",
            id="standalone-cell",
        ),
    ],
)
def test_check_determinism_rejects_a_second_build_that_differs(
    tmp_path: Path, edit: Callable[[dict], object], message: str
) -> None:
    with pytest.raises(AssertionError) as excinfo:
        verify_common.check_determinism(_Generator(edit), tmp_path / "chosen")
    assert message in str(excinfo.value)


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("manifest_removed", None),
        ("gds_hash", "Non-deterministic GDS for rf_sub"),
        ("spice_bytes", "Non-deterministic netlist for rf_sub.spice"),
    ],
)
def test_rf_passives_report_uses_the_checked_first_build_manifest(
    tmp_path: Path, fault: str, message: str | None
) -> None:
    """`main` runs on a stand-in `generate.build` with the physical checks stubbed.
    The second build removes the first one's `manifest.json`, or differs from it."""
    script = """
import json, sys
from pathlib import Path
import layout.rf_passives.verify as verify

here, fault = Path(sys.argv[1]), sys.argv[2]
names = list(verify.generate.BUILDERS)
builds = []

def build(out):
    builds.append(out)
    second = len(builds) == 2
    out.mkdir(parents=True, exist_ok=True)
    cells = {n: {"gds_sha256": f"hash of {n}"} for n in names}
    for n in names:
        (out / f"{n}.spice").write_text(f".subckt {n} a b\\n.ends {n}\\n")
    if second and fault == "gds_hash":
        cells["rf_sub"]["gds_sha256"] = "changed"
    if second and fault == "spice_bytes":
        (out / "rf_sub.spice").write_text("changed")
    manifest = {"cells": cells, "standalone": names}
    (out / "manifest.json").write_text(json.dumps(manifest))
    if second and fault == "manifest_removed":
        (builds[0] / "manifest.json").unlink()
    return manifest

verify.HERE = here
verify.generate.build = build
verify.check_klt_capabilities = lambda: {}
verify.check_drc = lambda build_dir, names: names
verify.check_klt_lvs = lambda gds, spice, top, pins: top
verify.check_native_lvs = lambda build_dir, names, manifest: names
for name in ("check_cob_passivation_free", "check_sub", "check_sub_contact_lvs", "check_lead_match",
             "check_lines", "check_klt_parameter_control"):
    setattr(verify, name, lambda *args: None)
verify.main()
"""
    proc = subprocess.run(
        [klt_python(), "-c", script, str(tmp_path), fault], cwd=ROOT, capture_output=True, text=True, check=False
    )
    report_path = tmp_path / "build" / "verify.json"
    if message is not None:
        assert proc.returncode != 0 and message in proc.stderr, proc.stderr[-3000:]
        assert not report_path.exists()
        return
    assert proc.returncode == 0, proc.stderr[-3000:]
    assert not (tmp_path / "build" / "manifest.json").exists()
    report = json.loads(report_path.read_text())
    cells = ["rf_cap", "rf_r", "rf_r_lvs", "rf_tl", "rf_sub", "rf_sub_ac", "rf_sub_quiet"]
    assert sorted(report["gds_sha256"]) == sorted(cells)
    assert report["gds_sha256"] == {cell: f"hash of {cell}" for cell in cells}
    for check in ("drc", "klt_lvs", "native_lvs"):
        assert sorted(report[check]) == sorted(cells), check


# --------------------------------------------------------------- Family verifier
TWO_BUILDS = "two builds hash identically (GDS, SPICE, standalone cells)"
CAPABILITIES = {
    "klt_binary": "klt",
    "required_commands": ["drc", "extract", "lvs", "socket-check"],
    "pinned_commit": "7ccd868794371c038f08a74a40a7c06de809e774",
}
VERSION = "klt 0.10.1.dev1+g00000000000"
DRC_ENTRY = {"status": "clean", "violations": 0, "rules_checked": 3, "deck_hash": DECK_HASH}


class _Family:
    """A stand-in family generator with the surface `verify_family` uses:
    `DEFAULT_OUT`, and a `build` that writes the netlist, the standalone cells
    and a manifest into its output directory."""

    NETLIST = "family.spice"
    NETLIST_TEXT = ".subckt def_mc_m1\n.ends\n"
    CELLS = ("def_mc_m1", "def_go_03v3")
    DEFAULT_OUT = Path("/committed-not-written/build")

    def __init__(self) -> None:
        self.dirs: list[Path] = []

    def build(self, out_dir: Path) -> dict:
        self.dirs.append(out_dir)
        (out_dir / "cells").mkdir(parents=True, exist_ok=True)
        (out_dir / self.NETLIST).write_text(self.NETLIST_TEXT)
        for cell in self.CELLS:
            (out_dir / "cells" / f"{cell}.gds").write_bytes(cell.encode())
        manifest = {
            "gds_sha256": "1" * 64,
            "spice_sha256": "2" * 64,
            "cells": {cell: {"standalone_gds_sha256": "3" * 64} for cell in self.CELLS},
        }
        (out_dir / "manifest.json").write_text(json.dumps(manifest))
        return manifest


def _lvs_entry(cell: str) -> dict:
    return {
        "status": "match",
        "error_count": 0,
        "counts": COUNTS,
        "fault_control": {"injected": f"dropped_{cell}", "status": "mismatch", "error_count": 1},
    }


def _stub_family_tools(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple]:
    """No `klt` runs: the capability check and version report are fixed, and
    `drc_cell` records each `(cells_dir, cell)` it is asked about."""
    drc_calls: list[tuple] = []

    def fake_drc_cell(cells_dir: Path, cell: str) -> dict:
        drc_calls.append((cells_dir, cell))
        return DRC_ENTRY

    monkeypatch.setattr(verify_common, "check_klt_capabilities", lambda: CAPABILITIES)
    monkeypatch.setattr(verify_common, "klt_version", lambda: VERSION)
    monkeypatch.setattr(verify_common, "drc_cell", fake_drc_cell)
    monkeypatch.setattr(_Family, "DEFAULT_OUT", tmp_path / "default")
    return drc_calls


@pytest.mark.parametrize(
    ("elsewhere", "skip", "chosen", "builds", "deterministic"),
    [
        pytest.param(True, False, "elsewhere", 2, TWO_BUILDS, id="out"),
        pytest.param(False, False, "default", 2, TWO_BUILDS, id="default-is-the-committed-build"),
        pytest.param(False, True, "default", 1, "skipped (--skip-determinism)", id="skip-determinism"),
    ],
)
def test_verify_family_builds_checks_and_reports_under_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    elsewhere: bool,
    skip: bool,
    chosen: str,
    builds: int,
    deterministic: str,
) -> None:
    drc_calls = _stub_family_tools(monkeypatch, tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "verify.py",
            *(["--out", str(tmp_path / "elsewhere")] if elsewhere else []),
            *(["--skip-determinism"] if skip else []),
        ],
    )
    family = _Family()
    lvs_calls: list[tuple] = []

    def lvs_cell(cells_dir: Path, cell: str, spice_text: str) -> dict:
        lvs_calls.append((cells_dir, cell, spice_text))
        return _lvs_entry(cell)

    out_dir = (tmp_path / chosen).resolve()
    assert (
        verify_common.verify_family(
            family,
            lvs_cell,
            description="A stand-in family.",
            family="def-arrays",
            structure_id=["DEF-MC"],
            netlist=_Family.NETLIST,
        )
        == 0
    )
    assert family.dirs[0] == out_dir and len(family.dirs) == builds
    assert sorted(drc_calls) == sorted((out_dir / "cells", cell) for cell in _Family.CELLS)
    assert sorted(lvs_calls) == sorted(
        (out_dir / "cells", cell, _Family.NETLIST_TEXT) for cell in _Family.CELLS
    )
    report = {
        "family": "def-arrays",
        "structure_id": ["DEF-MC"],
        "klt": {
            "binary": CAPABILITIES["klt_binary"],
            "version": VERSION,
            "pinned_commit": CAPABILITIES["pinned_commit"],
            "required_commands": CAPABILITIES["required_commands"],
        },
        "gds_sha256": "1" * 64,
        "spice_sha256": hashlib.sha256(_Family.NETLIST_TEXT.encode()).hexdigest(),
        "deterministic": deterministic,
        "drc": {cell: DRC_ENTRY for cell in _Family.CELLS},
        "lvs": {cell: _lvs_entry(cell) for cell in _Family.CELLS},
        "cells": list(_Family.CELLS),
    }
    written = out_dir / "verification.json"
    assert written.read_text() == json.dumps(report, indent=2) + "\n"
    assert capsys.readouterr().out == (
        f"{written}: 2 cells, DRC clean, LVS match, fault controls mismatch\n"
    )
    # The committed record is written only when it is the chosen directory.
    assert (tmp_path / "default" / "verification.json").exists() == (chosen == "default")


def test_verify_family_leaves_no_report_when_a_cell_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_family_tools(monkeypatch, tmp_path)
    monkeypatch.setattr(sys, "argv", ["verify.py", "--out", str(tmp_path / "elsewhere")])

    def lvs_cell(cells_dir: Path, cell: str, spice_text: str) -> dict:
        if cell == "def_go_03v3":
            raise AssertionError("def_go_03v3 LVS: status=mismatch, errors=2, counts=None")
        return _lvs_entry(cell)

    with pytest.raises(AssertionError, match="def_go_03v3 LVS: status=mismatch"):
        verify_common.verify_family(
            _Family(),
            lvs_cell,
            description="A stand-in family.",
            family="def-arrays",
            structure_id=["DEF-MC"],
            netlist=_Family.NETLIST,
        )
    assert not (tmp_path / "elsewhere" / "verification.json").exists()


# ------------------------------------------------------------------ LVS request
GDS = Path("/chosen/out/cells/dut.gds")
SPICE = Path("/chosen/out/cells/reference.spice")
PINS = ["d", "g", "s", "b"]
LAYOUT = {
    "file": str(GDS),
    "top": "cell",
    "deck": "gf180mcu",
    "deck_options": {"metal_top": "11K"},
    "declared_pins": PINS,
}
REFERENCE = {"netlist": str(SPICE), "top": "cell", "form": "subckt-call", "deck": "gf180mcu"}
UNCOMBINED = {"flatten_layout": True, "flatten_reference": True, "combine_devices": False, "anchor_top_level_pins": True}
NFET_PFET = {"nfet": ["L", "W"], "pfet": ["L", "W"]}
RF_T_DEVICE_MAP = {
    "nfet_06v0": "nfet",
    "pfet_06v0": "pfet",
    "nfet_06v0_nvt": "nfet",
    "nfet_10v0_asym": "nfet",
    "pfet_10v0_asym": "pfet",
}
RF_LC_DEVICE_CLASSES = {
    "cap_nmos_03v3_b": {"kind": "capacitor", "class": "cap_nmos_03v3_b"},
    "cap_pmos_03v3_b": {"kind": "capacitor", "class": "cap_pmos_03v3_b"},
    "cap_nmos_06v0_b": {"kind": "capacitor", "class": "cap_nmos_06v0_b"},
}
VARACTOR = {"cap_nmos_03v3_b": RF_LC_DEVICE_CLASSES["cap_nmos_03v3_b"]}
MVP_CLASSES = {
    "nfet": ["L", "W"],
    "nfet__06v0": ["L", "W"],
    "nfet__06v0_nvt": ["L", "W"],
    "pfet": ["L", "W"],
    "pfet__06v0": ["L", "W"],
    "ppolyf_u": ["L", "W"],
    "ppolyf_u_1k": ["L", "W"],
    "rm2": ["L", "W"],
    "rm3": ["L", "W"],
    "rm4": ["L", "W"],
    "tm11k": ["L", "W"],
    "cap_mim_2f0_m4m5_noshield": ["A", "P"],
    "cap_nmos_03v3": ["A", "P"],
    "cap_nmos_06v0": ["A", "P"],
    "cap_nmos_03v3_b": ["A", "P"],
    "cap_nmos_06v0_b": ["A", "P"],
    "cap_pmos_03v3": ["A", "P"],
}
SLOT_B_DIODES = {"diode_nd2ps_06v0": ["A", "P"], "diode_pd2nw_06v0": ["A", "P"]}


@pytest.mark.parametrize(
    ("classes", "policy", "expected"),
    [
        pytest.param(
            NFET_PFET,
            {},
            {"layout": LAYOUT, "reference": REFERENCE, "options": {**UNCOMBINED, "compare_parameters": NFET_PFET}},
            id="def-arrays-rf-infra",
        ),
        pytest.param(
            {},
            {},
            {"layout": LAYOUT, "reference": REFERENCE, "options": {**UNCOMBINED, "compare_parameters": {}}},
            id="empty-class-map-is-written",
        ),
        pytest.param(
            None,
            {"combine_devices": True, "device_map": VARACTOR},
            {
                "layout": LAYOUT,
                "reference": {**REFERENCE, "device_map": VARACTOR},
                "options": {**UNCOMBINED, "combine_devices": True},
            },
            id="rf-lc",
        ),
        pytest.param(
            NFET_PFET,
            {"compare_mos_flavour": True},
            {
                "layout": LAYOUT,
                "reference": REFERENCE,
                "options": {**UNCOMBINED, "compare_mos_flavour": True, "compare_parameters": NFET_PFET},
            },
            id="rf-char-mvp",
        ),
        pytest.param(
            NFET_PFET,
            {"compare_mos_flavour": False, "device_map": RF_T_DEVICE_MAP},
            {
                "layout": LAYOUT,
                "reference": {**REFERENCE, "device_map": RF_T_DEVICE_MAP},
                "options": {**UNCOMBINED, "compare_mos_flavour": False, "compare_parameters": NFET_PFET},
            },
            id="rf-t",
        ),
        pytest.param(
            {**NFET_PFET, "rm2": ["L", "W"]},
            {"combine_devices": True, "compare_mos_flavour": False, "device_map": RF_T_DEVICE_MAP},
            {
                "layout": LAYOUT,
                "reference": {**REFERENCE, "device_map": RF_T_DEVICE_MAP},
                "options": {
                    **UNCOMBINED,
                    "combine_devices": True,
                    "compare_mos_flavour": False,
                    "compare_parameters": {**NFET_PFET, "rm2": ["L", "W"]},
                },
            },
            id="rf-t-ldmos-cbcm",
        ),
    ],
)
def test_lvs_request_serializes_each_family_policy_and_leaves_the_rest_absent(
    classes: dict[str, list[str]] | None, policy: dict, expected: dict
) -> None:
    request = verify_common.lvs_request(GDS, SPICE, "cell", PINS, classes, **policy)
    assert json.dumps(request) == json.dumps(expected)


def _family_requests(verify: str, calls: list[tuple[tuple, dict]], *, spice: Path = SPICE) -> list[str]:
    """`json.dumps` of each request a wrapping verifier's `lvs_request` returns
    for `(gds, spice, *args, **kwargs)` in `calls`."""
    config = {
        "root": str(ROOT),
        "verify": verify,
        "gds": str(GDS),
        "spice": str(spice),
        "calls": [[list(args), kwargs] for args, kwargs in calls],
    }
    script = """
import importlib.util, json, sys
from pathlib import Path
cfg = json.loads(sys.argv[1])
sys.path.insert(0, cfg["root"])
spec = importlib.util.spec_from_file_location("family_verify", Path(cfg["root"]) / cfg["verify"])
verify = importlib.util.module_from_spec(spec)
sys.modules["family_verify"] = verify
spec.loader.exec_module(verify)
gds, spice = Path(cfg["gds"]), Path(cfg["spice"])
print(json.dumps([json.dumps(verify.lvs_request(gds, spice, *args, **kwargs)) for args, kwargs in cfg["calls"]]))
"""
    proc = subprocess.run([klt_python(), "-c", script, json.dumps(config)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"loading {verify} failed:\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_char_mvp_lvs_request_is_the_shared_request_with_strict_flavour_and_its_classes() -> None:
    seen = _family_requests("layout/rf_char_mvp/verify.py", [((PINS,), {"is_slot_b": slot_b}) for slot_b in (False, True)])
    assert seen == [
        json.dumps(verify_common.lvs_request(GDS, SPICE, "rf_char_block", PINS, classes, compare_mos_flavour=True))
        for classes in (MVP_CLASSES, {**MVP_CLASSES, **SLOT_B_DIODES})
    ]


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_t_lvs_request_is_the_shared_request_with_its_device_map_and_flavour_off() -> None:
    seen = _family_requests(
        "layout/rf_t/verify.py",
        [(("rft_dut_x", PINS), {"combine": False}), (("rft_cbcm_x", PINS), {"combine": True})],
    )
    assert seen == [
        json.dumps(
            verify_common.lvs_request(
                GDS, SPICE, top, PINS, classes, combine_devices=combine, compare_mos_flavour=False, device_map=RF_T_DEVICE_MAP
            )
        )
        for top, classes, combine in (("rft_dut_x", NFET_PFET, False), ("rft_cbcm_x", {**NFET_PFET, "rm2": ["L", "W"]}, True))
    ]


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
def test_rf_lc_lvs_request_is_the_shared_request_combined_for_the_chosen_varactor() -> None:
    seen = _family_requests(
        "layout/rf_lc/verify.py", [(("varcap_x", ["g", "b", "vss"]), {"model": model}) for model in RF_LC_DEVICE_CLASSES]
    )
    assert seen == [
        json.dumps(verify_common.lvs_request(GDS, SPICE, "varcap_x", ["g", "b", "vss"], combine_devices=True, device_map={model: RF_LC_DEVICE_CLASSES[model]}))
        for model in RF_LC_DEVICE_CLASSES
    ]


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
@pytest.mark.parametrize(
    ("top", "classes"),
    [
        ("rf_cap", {
            "cap_mim_2f0_m4m5_noshield": ["A", "P"],
            "cap_nmos_03v3": ["A", "P"],
            "cap_nmos_06v0": ["A", "P"],
        }),
        ("rf_r", None),
        ("rf_r_lvs", None),
        ("rf_sub", {"cap_mim_2f0_m4m5_noshield": ["A", "P"]}),
        ("rf_tl", {**NFET_PFET, "rm3": ["L", "W"], "rm4": ["L", "W"], "tm11k": ["L", "W"]}),
    ],
)
def test_rf_passives_lvs_request_preserves_the_cell_device_policy(
    top: str, classes: dict[str, list[str]] | None
) -> None:
    spice = ROOT / "layout" / "rf_passives" / "build" / f"{top}.spice"
    seen = _family_requests("layout/rf_passives/verify.py", [((top, PINS), {})], spice=spice)
    device_map = {
        "nfet_03v3": "nfet",
        "pfet_03v3": "pfet",
        **{
            name: {"kind": "resistor", "class": name}
            for name in ("rm2", "npolyf_u", "ppolyf_u", "ppolyf_u_1k", "nplus_u", "pplus_u")
        },
    }
    if top == "rf_tl":
        for metal in ("rm3", "rm4", "tm11k"):
            device_map[metal] = {
                "kind": "resistor", "class": metal, "length_param": "r_length", "width_param": "r_width"
            }
    expected = verify_common.lvs_request(GDS, spice, top, PINS, classes, device_map=device_map)
    if top == "rf_sub":
        expected["hints"] = {"short_nets": {"nets": [["vss", "vss_q"]]}}
    assert seen == [json.dumps(expected)]


# ------------------------------------------------------------- subckt header pins
MULTI_DECK = """* .subckt top commented out
.subckt leaf a vss
.ends leaf
.subckt top_extra x y
.ends top_extra
.subckt top z b a vdd vss
Xl a vss leaf
.ends top
.subckt top later
.ends top
"""


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("leaf", ["a", "vss"], id="first-subckt"),
        pytest.param("top", ["z", "b", "a", "vdd", "vss"], id="first-match-in-header-order"),
        pytest.param("TOP", None, id="case-sensitive"),
        pytest.param("missing", None, id="missing-top"),
    ],
)
def test_subckt_header_pins(name: str, expected: list[str] | None) -> None:
    assert verify_common.subckt_header_pins(MULTI_DECK, name) == expected


@pytest.mark.skipif(shutil.which("klt") is None, reason="klt binary not on PATH")
@pytest.mark.parametrize(
    ("family", "top", "caller", "diagnostic"),
    [
        ("rf_t", "dut", "verify_one", "dut"),
        ("rf_t", "dut", "fault_control", ""),
        ("rf_passives", "rf_r_lvs", "pins_of", "{spice}: no .subckt rf_r_lvs"),
        ("rf_char_mvp", MACRO, "macro", ""),
    ],
)
def test_missing_header_stops_before_lvs_under_optimized_python(
    tmp_path: Path, family: str, top: str, caller: str, diagnostic: str
) -> None:
    spice = tmp_path / f"{top}.spice"
    spice.write_text(f".SUBCKT {top} a b\n.ends {top}\n")
    script = """
import importlib, sys
from pathlib import Path

family, caller, filename = sys.argv[1:]
verify = importlib.import_module(f"layout.{family}.verify")
spice = Path(filename)

def run_klt(args, **kwargs):
    if args[0] != "drc":
        raise SystemExit(f"unexpected klt call: {args}")
    return {"status": "clean", "violation_count": 0}

verify.run_klt = run_klt
try:
    if caller == "verify_one":
        geo = verify.gen.all_geometries()[0]
        verify.verify_one(("dut", spice.stem, geo, spice.parent))
    elif caller == "fault_control":
        verify._must_mismatch("fault", spice.with_suffix(".gds"), spice, spice.stem, False)
    elif caller == "pins_of":
        verify.pins_of(spice, spice.stem)
    else:
        verify.check_lvs_and_fault_controls(spice.parent)
except AssertionError as exc:
    print(str(exc))
else:
    raise SystemExit("missing header accepted")
"""
    proc = subprocess.run(
        [klt_python(), "-O", "-c", script, family, caller, str(spice)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == diagnostic.format(spice=spice)
