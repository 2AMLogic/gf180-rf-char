# SPDX-License-Identifier: Apache-2.0
"""T1 signoff baseline for `rf_sel_reg` (issue #50): `signoff/block-manifest.json`
grades the CS_N_RF selection register alone against the design-evidence tiers
with the pinned `klt signoff`. This suite pins what makes that record
trustworthy -- the manifest's top and interface are the RTL's and the
synthesized netlist's, T1 item 1 binds the exact design inputs (RTL, synthesis
request, synthesis report and the derived gate-level netlist) by content hash,
the committed tier report still reproduces from a clean checkout, every other
item reads `unmet` with no tier awarded, and `--check` turns `drifted` the
moment a bound source is removed or the derived artifact is changed.

Nothing here mints or re-pins evidence: an attestation envelope is an owner's
sign-off record, so these tests only run the `--check` gates against it.
"""

from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from layout.toolchain_pin import KLT, PIN_FILE, sha256_hex  # noqa: I001

SIGNOFF_DIR = ROOT / "signoff"
MANIFEST = SIGNOFF_DIR / "block-manifest.json"
TIER_REPORT = SIGNOFF_DIR / "rf_sel_reg.tier-report.json"
INVENTORY = SIGNOFF_DIR / "item1-design-sources.inventory.json"
ATTESTATION = SIGNOFF_DIR / "item1-design-sources.attest.json"
SYNTH_REQUEST = ROOT / "flow" / "request-synth.json"
SYNTH_REPORT = ROOT / "flow" / "synth" / "rf_sel_reg.synth.json"
RTL = ROOT / "rtl" / "rf_sel_reg.sv"
T1_IDS = tuple(range(1, 12))
UNMET_IDS = tuple(range(2, 12))

_RTL_PORT = re.compile(
    r"^\s*(?P<direction>input|output|inout)\s+(?:wire|logic|reg)\s+"
    r"(?:\[\s*(?P<msb>\d+)\s*:\s*(?P<lsb>\d+)\s*\]\s*)?(?P<name>\w+)\s*,?\s*$"
)
_GATE_PORT = re.compile(
    r"^\s*(?P<direction>input|output|inout)\s+"
    r"(?:\[\s*(?P<msb>\d+)\s*:\s*(?P<lsb>\d+)\s*\]\s*)?(?P<name>\w+)\s*;\s*$"
)
_MODULE = re.compile(r"\bmodule\s+(?P<name>\w+)\s*\((?P<ports>.*?)\)\s*;", re.S)
_README_ROW = re.compile(r"^\| #(?P<id>\d+) [^|]*\| `(?P<status>\w+)` / `(?P<reason>\w+)` \|", re.M)


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@functools.cache
def _klt_subcommands() -> frozenset[str]:
    """The subcommands of the `klt` on PATH, probed once per run."""
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    help_text = subprocess.run([KLT, "--help"], capture_output=True, text=True, check=True).stdout
    return frozenset(re.findall(r"^    ([a-z][a-z0-9-]*)\b", help_text, re.M))


def _klt(*commands: str) -> str:
    """The `klt` on PATH once it has every subcommand this suite needs."""
    missing = [command for command in commands if command not in _klt_subcommands()]
    if missing:
        pin = _json(PIN_FILE)
        raise RuntimeError(
            f"`{KLT}` is missing subcommands {missing}; install the pinned revision "
            f'via: uv tool install "{pin["klt_install"]}"'
        )
    return KLT


def _require_pdk() -> None:
    """The pinned GF180MCU-D install, or skip: the synthesis freshness check
    re-hashes the standard-cell liberty it was mapped against."""
    klt = _klt("pdk")
    proc = subprocess.run(
        [klt, "pdk", "find", "--pdk", "gf180mcuD", "--format", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        pytest.skip(f"GF180MCU-D not installed: {proc.stderr.strip()[-300:]}")


def _run_klt(args: list[str], *, cwd: Path, codes: tuple[int, ...]) -> tuple[int, dict]:
    """`klt <args> --format json` in `cwd`; the exit code must be one of `codes`."""
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode in codes, (
        f"klt {args[:3]} exited {proc.returncode} (expected {codes}):\n"
        f"STDOUT: {proc.stdout[-1200:]}\nSTDERR: {proc.stderr[-800:]}"
    )
    assert proc.stdout.strip(), (
        f"klt {args[:3]} exited {proc.returncode} with empty stdout "
        f"(klt reports errors on stderr):\nSTDERR: {proc.stderr[-800:]}"
    )
    return proc.returncode, json.loads(proc.stdout)


def _synthesize_check(cwd: Path) -> tuple[int, dict]:
    return _run_klt(
        [
            "synthesize",
            "flow/request-synth.json",
            "--pdk",
            "gf180mcuD",
            "--check",
            "flow/synth/rf_sel_reg.synth.json",
        ],
        cwd=cwd,
        codes=(0, 1, 3),
    )


def _tier_check(cwd: Path) -> tuple[int, dict]:
    return _run_klt(
        [
            "signoff",
            "--manifest",
            "signoff/block-manifest.json",
            "--check",
            "signoff/rf_sel_reg.tier-report.json",
        ],
        cwd=cwd,
        codes=(0, 1, 3),
    )


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//", 1)[0] for line in text.splitlines())


def _rtl_ports(text: str) -> dict[str, tuple[str, int]]:
    """`name -> (direction, width)` in declaration order, from an ANSI port list."""
    ports: dict[str, tuple[str, int]] = {}
    for line in _MODULE.search(_strip_comments(text)).group("ports").splitlines():
        match = _RTL_PORT.match(line.strip())
        if match:
            msb, lsb = match["msb"], match["lsb"]
            width = int(msb) - int(lsb) + 1 if msb else 1
            ports[match["name"]] = (match["direction"], width)
    return ports


def _gate_ports(text: str) -> dict[str, tuple[str, int]]:
    """`name -> (direction, width)` in port order, from a `write_verilog` header."""
    stripped = _strip_comments(text)
    header = _MODULE.search(stripped)
    assert header, "the gate-level netlist declares no module"
    declared = {}
    for line in stripped[header.end() :].splitlines():
        match = _GATE_PORT.match(line)
        if match:
            msb, lsb = match["msb"], match["lsb"]
            width = int(msb) - int(lsb) + 1 if msb else 1
            declared[match["name"]] = (match["direction"], width)
    return {name: declared[name] for name in re.split(r"[,\s]+", header["ports"].strip()) if name}


def _item(report: dict, item_id: int) -> dict:
    return next(row for row in report["items"] if row["id"] == item_id)


def _bound_files() -> list[Path]:
    """Every repo file the manifest and its item-1 envelope name, and nothing else."""
    manifest = _json(MANIFEST)
    paths = [MANIFEST, TIER_REPORT]
    paths += [ROOT / entry["file"] for entry in manifest["evidence"].values()]
    paths += [ROOT / path for path in manifest.get("disclosed_evidence", {}).values()]
    for member in _json(ATTESTATION)["provenance"]["input"]["paths"]:
        paths.append(ROOT / member["path"]["path"])
    return sorted(set(paths))


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=signoff",
            "-c",
            "user.email=signoff@localhost",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        capture_output=True,
        text=True,
        check=True,
    )


def _scratch_checkout(path: Path) -> Path:
    """A committed checkout of exactly the bound files: `klt signoff` grades
    against the git index, so an uncommitted copy would read `unverifiable`."""
    for source in _bound_files():
        target = path / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    _git(path, "init", "-q")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "scratch")
    return path


def _drift_after(tmp_path: Path, mutate: Callable[[Path], None]) -> dict:
    """`--check` on an unmutated scratch checkout reads `match`; after `mutate`
    it reads `drifted` with item 1 the row that moved."""
    scratch = _scratch_checkout(tmp_path / "checkout")
    code, control = _tier_check(scratch)
    assert (code, control["status"]) == (0, "match"), control.get("drift")
    mutate(scratch)
    code, drifted = _tier_check(scratch)
    assert (code, drifted["status"]) == (3, "drifted"), drifted.get("drift")
    assert {"field": "t1_met_count", "committed": 1, "fresh": 0} in drifted["drift"]
    assert _item(drifted["fresh"], 1)["status"] == "unmet"
    return drifted


# ---------------------------------------------------------------------------
# The record itself: scope, boundary and what item 1 binds
# ---------------------------------------------------------------------------
def test_manifest_is_scoped_to_the_selector_alone() -> None:
    manifest = _json(MANIFEST)
    assert manifest["block"] == manifest["top"] == "rf_sel_reg"
    assert manifest["kind"] == "digital"
    assert "partition_boundary" not in manifest
    assert set(manifest["evidence"]) == {"1"}, "only T1 item 1 is bound"
    bound = {path.relative_to(ROOT).as_posix() for path in _bound_files()}
    assert bound == {
        "flow/request-synth.json",
        "flow/synth/rf_sel_reg.synth.json",
        "flow/synth/rf_sel_reg/rf_sel_reg_synth.v",
        "rtl/rf_sel_reg.sv",
        "signoff/block-manifest.json",
        "signoff/item1-design-sources.attest.json",
        "signoff/item1-design-sources.inventory.json",
        "signoff/rf_sel_reg.tier-report.json",
        "verification/tb_rf_sel_reg.sv",
    }


def test_manifest_top_and_interface_are_the_rtl_and_the_netlist_ports() -> None:
    manifest = _json(MANIFEST)
    rtl_ports = _rtl_ports(RTL.read_text(encoding="utf-8"))
    assert len(rtl_ports) == 12, rtl_ports
    assert rtl_ports["dut_sel_o"] == ("output", 8)
    assert rtl_ports["spi_cs_n"] == ("input", 1)
    assert manifest["interface"] == {
        name: {"direction": direction, "width": width}
        for name, (direction, width) in rtl_ports.items()
    }
    assert list(manifest["interface"]) == list(rtl_ports), (
        "declaration order is part of the interface"
    )
    assert (
        _MODULE.search(_strip_comments(RTL.read_text(encoding="utf-8")))["name"] == manifest["top"]
    )
    assert _gate_ports((ROOT / "flow/synth/rf_sel_reg/rf_sel_reg_synth.v").read_text()) == rtl_ports
    request = _json(SYNTH_REQUEST)
    assert request["hdl_toplevel"] == manifest["top"]
    assert [(SYNTH_REQUEST.parent / source).resolve() for source in request["sources"]] == [RTL]
    for clock in request["constraints"]["clocks"]:
        assert rtl_ports[clock["port"]] == ("input", 1)


def test_item1_binds_the_exact_design_inputs() -> None:
    envelope = _json(ATTESTATION)
    synth = _json(SYNTH_REPORT)
    assert (envelope["kind"], envelope["t1_item"], envelope["status"]) == ("generic", 1, "pass")
    members = {
        member["path"]["path"]: member["content_hash"]
        for member in envelope["provenance"]["input"]["paths"]
    }
    assert set(members) == {
        "flow/request-synth.json",
        "flow/synth/rf_sel_reg.synth.json",
        "flow/synth/rf_sel_reg/rf_sel_reg_synth.v",
        "rtl/rf_sel_reg.sv",
        "signoff/item1-design-sources.inventory.json",
    }
    assert all(
        member["path"]["scope"] == "repo" for member in envelope["provenance"]["input"]["paths"]
    )
    netlist = ROOT / "flow/synth/rf_sel_reg/rf_sel_reg_synth.v"
    # The envelope's member hashes are live hashes of the bytes on disk ...
    for path, digest in members.items():
        assert digest == f"sha256:{sha256_hex((ROOT / path).read_bytes())}", path
    # ... and the RTL and netlist members are the very hashes the synthesis
    # report recorded as its input and its output.
    assert members["rtl/rf_sel_reg.sv"] == synth["provenance"]["input"]["content_hash"]
    assert (
        members["flow/synth/rf_sel_reg/rf_sel_reg_synth.v"] == f"sha256:{synth['netlist_sha256']}"
    )
    assert synth["netlist_path"] == {"path": netlist.relative_to(ROOT).as_posix(), "scope": "repo"}
    assert (synth["status"], synth["structural"]["has_critical"]) == ("ok", False)
    inventory = _json(INVENTORY)
    assert sorted(inventory["sources"]) == sorted(
        path
        for path in members
        if not path.startswith("signoff/") and path != "flow/synth/rf_sel_reg/rf_sel_reg_synth.v"
    )
    assert [entry["path"] for entry in inventory["derived"]] == [
        "flow/synth/rf_sel_reg/rf_sel_reg_synth.v"
    ]
    # The manifest pins the combined digest of the whole set.
    pin = _json(MANIFEST)["evidence"]["1"]
    assert pin["file"] == ATTESTATION.relative_to(ROOT).as_posix()
    assert pin["content_hash"] == envelope["provenance"]["input"]["content_hash"]


def test_tier_report_binds_item1_and_leaves_every_other_item_unmet() -> None:
    report = _json(TIER_REPORT)
    assert (report["block"], report["kind"]) == ("rf_sel_reg", "digital")
    assert [_id for _id in T1_IDS if _item(report, _id)["status"] == "met"] == [1]
    citation = _item(report, 1)["citation"]
    assert citation["input_verified"] is True
    assert {member["status"] for member in citation["artifact_binding"]["members"]} == {"verified"}
    assert citation["artifact_binding"]["attestation"]["passed_count"] == 5
    for item_id in UNMET_IDS:
        assert (_item(report, item_id)["status"], _item(report, item_id)["reason"]) == (
            "unmet",
            "evidence_not_klt_native" if item_id == 9 else "no_evidence",
        ), item_id
    assert _item(report, 9)["detail"]["disclosed_evidence"] == "verification/tb_rf_sel_reg.sv"
    assert (report["tier"], report["t1_met_count"], report["t1_item_count"]) == (None, 1, 11)
    for row in report["items"]:
        if row["tier"] != "T1":
            assert (row["status"], row["reason"]) == ("unmet", "tier_not_supported")
    assert report["build"]["git_commit"] == _json(PIN_FILE)["klt_last_verified_commit"], (
        "the verdict of record is graded by the build layout/toolchain.json pins"
    )


def test_readme_lists_every_unmet_item_with_its_recorded_reason() -> None:
    report = _json(TIER_REPORT)
    rows = {
        int(m["id"]): (m["status"], m["reason"])
        for m in _README_ROW.finditer((SIGNOFF_DIR / "README.md").read_text(encoding="utf-8"))
    }
    expected = {
        _id: (_item(report, _id)["status"], _item(report, _id)["reason"]) for _id in UNMET_IDS
    }
    assert rows == expected, "signoff/README.md 'Unresolved checks' must track the tier report"


# ---------------------------------------------------------------------------
# The record still reproduces from this checkout
# ---------------------------------------------------------------------------
def test_committed_tier_report_reproduces() -> None:
    _klt("signoff")
    code, result = _tier_check(ROOT)
    assert (code, result["status"]) == (0, "match"), result.get("drift")


def test_synthesis_report_is_fresh() -> None:
    _require_pdk()
    _klt("synthesize")
    code, result = _synthesize_check(ROOT)
    assert (code, result["status"]) == (0, "match")
    assert {check["field"] for check in result["checks"]} == {
        "provenance.input.content_hash",
        "provenance.deck.content_hash",
        "parameters",
        "defines",
        "synthesis",
        "netlist_sha256",
    }


def test_item1_attestation_is_fresh() -> None:
    """Re-runs the inventory's freshness command and re-hashes every member."""
    _require_pdk()
    _klt("signoff")
    code, result = _run_klt(
        [
            "signoff",
            "--attest",
            "1",
            "--inventory",
            "signoff/item1-design-sources.inventory.json",
            "--check",
            "signoff/item1-design-sources.attest.json",
        ],
        cwd=ROOT,
        codes=(0, 3),
    )
    assert (code, result["status"]) == (0, "match"), result.get("drift")


# ---------------------------------------------------------------------------
# Drift controls: a removed source or a changed derived artifact is detected
# ---------------------------------------------------------------------------
def test_removing_a_bound_source_is_detected(tmp_path: Path) -> None:
    _klt("signoff")
    drifted = _drift_after(tmp_path, lambda scratch: (scratch / "rtl/rf_sel_reg.sv").unlink())
    assert _item(drifted["fresh"], 1)["reason"] == "unverifiable_provenance"
    assert {
        member["path"]["path"]
        for member in _item(drifted["fresh"], 1)["detail"]["artifact_binding"]["members"]
        if member["status"] != "verified"
    } == {"rtl/rf_sel_reg.sv"}


def test_changing_the_derived_artifact_is_detected(tmp_path: Path) -> None:
    _require_pdk()
    _klt("signoff", "synthesize")

    def edit_netlist(scratch: Path) -> None:
        netlist = scratch / "flow/synth/rf_sel_reg/rf_sel_reg_synth.v"
        netlist.write_bytes(netlist.read_bytes() + b"// hand edit after synthesis\n")

    drifted = _drift_after(tmp_path, edit_netlist)
    assert _item(drifted["fresh"], 1)["reason"] == "stale_evidence"
    code, result = _synthesize_check(tmp_path / "checkout")
    assert (code, result["status"]) == (3, "drifted")
    assert {check["field"] for check in result["checks"] if not check["match"]} == {
        "netlist_sha256"
    }


def test_changing_the_rtl_is_detected(tmp_path: Path) -> None:
    _require_pdk()
    _klt("signoff", "synthesize")

    def edit_rtl(scratch: Path) -> None:
        rtl = scratch / "rtl/rf_sel_reg.sv"
        rtl.write_text(
            rtl.read_text(encoding="utf-8").replace("8'h52", "8'h53", 1), encoding="utf-8"
        )

    drifted = _drift_after(tmp_path, edit_rtl)
    assert _item(drifted["fresh"], 1)["reason"] == "stale_evidence"
    code, result = _synthesize_check(tmp_path / "checkout")
    assert (code, result["status"]) == (3, "drifted")
    assert {check["field"] for check in result["checks"] if not check["match"]} == {
        "provenance.input.content_hash"
    }
