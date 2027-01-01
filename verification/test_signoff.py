# SPDX-License-Identifier: Apache-2.0
"""Check rf_sel_reg's T1 evidence from the RTL through routed characterization.

CI reads the committed route and exercises LVS on a scratch copy. It needs
neither OpenROAD nor permission to mint or replace attestations.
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
from klayout import db

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from flow import postroute
from layout.toolchain_pin import KLT, PIN_FILE, sha256_hex

SIGNOFF_DIR = ROOT / "signoff"
MANIFEST = SIGNOFF_DIR / "block-manifest.json"
TIER_REPORT = SIGNOFF_DIR / "rf_sel_reg.tier-report.json"
INVENTORY = SIGNOFF_DIR / "item1-design-sources.inventory.json"
ATTESTATION = SIGNOFF_DIR / "item1-design-sources.attest.json"
HYGIENE_INVENTORY = SIGNOFF_DIR / "item10-hygiene.inventory.json"
HYGIENE_ATTESTATION = SIGNOFF_DIR / "item10-hygiene.attest.json"
ATTEST_HYGIENE = [
    "signoff",
    "--attest",
    "10",
    "--inventory",
    HYGIENE_INVENTORY.relative_to(ROOT).as_posix(),
]
SYNTH_REQUEST = ROOT / "flow" / "request-synth.json"
SYNTH_REPORT = ROOT / "flow" / "synth" / "rf_sel_reg.synth.json"
PAR = ROOT / "flow/par"
POST = ROOT / "flow/postroute"
CHARACTERIZATION = SIGNOFF_DIR / "item8-characterization.attest.json"
CORNERS = ("tt_025C_1v80", "ss_125C_1v62", "ss_n40C_1v62", "ff_125C_1v98", "ff_n40C_1v98")
GDS = PAR / "rf_sel_reg/rf_sel_reg.gds"
LAYOUT_ATTESTATION = SIGNOFF_DIR / "item2-layout.attest.json"
RTL = ROOT / "rtl" / "rf_sel_reg.sv"
T1_IDS = tuple(range(1, 12))
MET_IDS = (1, 2, 3, 4, 7, 8, 10, 11)
UNMET_IDS = (5, 6, 9)

_RTL_PORT = re.compile(
    r"^\s*(?P<direction>input|output|inout)\s+(?:wire|logic|reg)\s+"
    r"(?:\[\s*(?P<msb>\d+)\s*:\s*(?P<lsb>\d+)\s*\]\s*)?(?P<name>\w+)\s*,?\s*$"
)
_GATE_PORT = re.compile(
    r"^\s*(?P<direction>input|output|inout)\s+"
    r"(?:\[\s*(?P<msb>\d+)\s*:\s*(?P<lsb>\d+)\s*\]\s*)?(?P<name>\w+)\s*;\s*$"
)
_MODULE = re.compile(r"\bmodule\s+(?P<name>\w+)\s*\((?P<ports>.*?)\)\s*;", re.DOTALL)
_README_ROW = re.compile(
    r"^\| #(?P<id>\d+) [^|]*\| `(?P<status>\w+)` / `(?P<reason>\w+)` \|", re.MULTILINE
)


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@functools.cache
def _klt_subcommands() -> frozenset[str]:
    """The subcommands of the `klt` on PATH, probed once per run."""
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    help_text = subprocess.run([KLT, "--help"], capture_output=True, text=True, check=True).stdout
    return frozenset(re.findall(r"^    ([a-z][a-z0-9-]*)\b", help_text, re.MULTILINE))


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
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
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
    """The manifest's citations, their inputs and the routed deliverables."""
    manifest = _json(MANIFEST)
    paths = [MANIFEST, TIER_REPORT]
    for entry in manifest["evidence"].values():
        parts = entry if isinstance(entry, list) else [entry]
        paths.extend(ROOT / part["file"] for part in parts)
    paths += [ROOT / path for path in manifest.get("disclosed_evidence", {}).values()]
    for member in _json(ATTESTATION)["provenance"]["input"]["paths"]:
        paths.append(ROOT / member["path"]["path"])
    paths.append(HYGIENE_INVENTORY)
    paths.extend(ROOT / path for path in _json(HYGIENE_INVENTORY)["hygiene"])
    inventory = ROOT / _json(CHARACTERIZATION)["source"]
    paths.extend(
        [inventory, ROOT / _json(inventory)["report"], PIN_FILE, ROOT / "sim/toolchain.json"]
    )
    paths.append(POST / "results.json")
    paths.extend(ROOT / path for path in _json(POST / "results.json")["sha256"])
    route = _json(PAR / "rf_sel_reg.par.json")
    paths.extend(ROOT / route[key]["path"] for key in ("gds_path", "def_path", "verilog_path"))
    paths.append(ROOT / _json(PAR / "rf_sel_reg.erc.json")["spec"])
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


def _drift_after(tmp_path: Path, mutate: Callable[[Path], None], *, lost_item: int = 1) -> dict:
    """Establish a matching control and require exactly the expected loss."""
    scratch = _scratch_checkout(tmp_path / "checkout")
    code, control = _tier_check(scratch)
    assert (code, control["status"]) == (0, "match"), control.get("drift")
    mutate(scratch)
    code, drifted = _tier_check(scratch)
    assert (code, drifted["status"]) == (3, "drifted"), drifted.get("drift")
    assert {
        "field": "t1_met_count",
        "committed": len(MET_IDS),
        "fresh": len(MET_IDS) - 1,
    } in drifted["drift"]
    assert _item(drifted["fresh"], lost_item)["status"] == "unmet"
    assert {i for i in T1_IDS if _item(drifted["fresh"], i)["status"] == "met"} == (
        set(MET_IDS) - {lost_item}
    )
    return drifted


# ---------------------------------------------------------------------------
# The record itself: scope, boundary and what item 1 binds
# ---------------------------------------------------------------------------
def test_manifest_is_scoped_to_the_selector_alone() -> None:
    manifest = _json(MANIFEST)
    assert manifest["block"] == manifest["top"] == "rf_sel_reg"
    assert manifest["kind"] == "digital"
    assert "partition_boundary" not in manifest
    assert set(manifest["evidence"]) == {str(i) for i in MET_IDS}
    bound = {path.relative_to(ROOT).as_posix() for path in _bound_files()}
    assert bound == {
        ".github/workflows/pytest-nightly.yml",
        ".github/workflows/pytest-pr.yml",
        "LICENSE",
        "README.md",
        "flow/par/rf_sel_reg.drc.json",
        "flow/par/rf_sel_reg.erc.json",
        "flow/par/rf_sel_reg.lvs.json",
        "flow/par/rf_sel_reg.par.json",
        "flow/par/rf_sel_reg/rf_sel_reg.def",
        "flow/par/rf_sel_reg/rf_sel_reg.gds",
        "flow/par/rf_sel_reg/rf_sel_reg.v",
        "flow/postroute.py",
        "flow/postroute.tcl",
        "flow/postroute_mux.tcl",
        "flow/postroute/extract.rpt",
        "flow/postroute/nom.spef.gz",
        "flow/postroute/fault.fv.json",
        "flow/postroute/fault_select_first.fv.json",
        "flow/postroute/fault_select_second.fv.json",
        "flow/postroute/mux_select.rpt",
        "flow/postroute/results.json",
        "flow/postroute/simulation.rpt",
        *(f"flow/postroute/{c}.{ext}" for c in CORNERS for ext in ("sdf", "rpt", "fv.json")),
        "flow/request-erc.json",
        "flow/request-synth.json",
        "flow/synth/rf_sel_reg.synth.json",
        "flow/synth/rf_sel_reg/rf_sel_reg_synth.v",
        "layout/toolchain.json",
        "rtl/rf_sel_reg.sv",
        "sim/toolchain.json",
        "signoff/block-manifest.json",
        "signoff/check_hygiene.py",
        "signoff/item1-design-sources.attest.json",
        "signoff/item1-design-sources.inventory.json",
        "signoff/item2-layout.attest.json",
        "signoff/item10-hygiene.attest.json",
        "signoff/item10-hygiene.inventory.json",
        "signoff/item8-characterization.attest.json",
        "signoff/item8-characterization.inventory.json",
        "signoff/rf_sel_reg.characterization.md",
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


def test_item10_binds_the_inventory_and_audited_files() -> None:
    envelope = _json(HYGIENE_ATTESTATION)
    assert (envelope["kind"], envelope["t1_item"], envelope["status"]) == ("generic", 10, "pass")
    provenance = envelope["provenance"]
    assert provenance["klt_git_commit"] == _json(PIN_FILE)["klt_last_verified_commit"]
    assert provenance["input"] == {
        "path": {"scope": "repo", "path": HYGIENE_INVENTORY.relative_to(ROOT).as_posix()},
        "content_hash": f"sha256:{sha256_hex(HYGIENE_INVENTORY.read_bytes())}",
    }
    assert _json(MANIFEST)["evidence"]["10"] == {
        "file": HYGIENE_ATTESTATION.relative_to(ROOT).as_posix(),
        "content_hash": provenance["input"]["content_hash"],
    }
    checks = envelope["attestation"]["checks"]
    assert all(check["passed"] for check in checks)
    hashes = {c["path"]: c["content_hash"] for c in checks if c["role"] == "hygiene"}
    assert hashes == {
        path: f"sha256:{sha256_hex((ROOT / path).read_bytes())}"
        for path in _json(HYGIENE_INVENTORY)["hygiene"]
    }


def test_physical_checks_bind_the_same_route() -> None:
    route = _json(PAR / "rf_sel_reg.par.json")
    drc = _json(PAR / "rf_sel_reg.drc.json")
    lvs = _json(PAR / "rf_sel_reg.lvs.json")
    erc = _json(PAR / "rf_sel_reg.erc.json")
    layout = _json(LAYOUT_ATTESTATION)
    evidence = _json(MANIFEST)["evidence"]
    gds_hash = f"sha256:{sha256_hex(GDS.read_bytes())}"
    gds_path = {"scope": "repo", "path": GDS.relative_to(ROOT).as_posix()}
    assert route["gds_path"] == drc["file"] == lvs["layout"] == erc["file"] == gds_path
    assert layout["provenance"]["input"]["path"] == gds_path
    for report in (route, layout, drc, lvs, erc):
        assert report["provenance"]["klt_git_commit"] == _json(PIN_FILE)["klt_last_verified_commit"]
    for report in (layout, drc, lvs, erc):
        assert report["provenance"]["input"]["content_hash"] == gds_hash
    for i in ("2", "3", "4"):
        assert evidence[i]["content_hash"] == gds_hash
    # The P&R envelope hashes its input netlist, not its output stream.
    netlist_hash = "sha256:" + _json(SYNTH_REPORT)["netlist_sha256"]
    assert route["provenance"]["input"] == {"role": "netlist", "content_hash": netlist_hash}
    assert {entry["file"]: entry["content_hash"] for entry in evidence["11"]} == {
        "flow/par/rf_sel_reg.erc.json": gds_hash,
        "flow/par/rf_sel_reg.lvs.json": gds_hash,
        "flow/par/rf_sel_reg.par.json": netlist_hash,
    }
    assert (route["status"], route["stage_reached"]) == ("ok", "route")
    assert (drc["status"], drc["violation_count"]) == ("clean", 0)
    assert lvs["reference_conversion"]["form"] == "gate-level-verilog"
    assert lvs["reference"] == route["verilog_path"]
    assert lvs["environment"]["reference_sha256"] == sha256_hex(GDS.with_suffix(".v").read_bytes())
    assert (lvs["status"], lvs["power_connectivity"]["status"]) == ("match", "match")
    assert lvs["top_level_pin_anchoring"]["anchored_pin_count"] == 19


def test_power_grid_and_both_supply_ties_are_checked() -> None:
    power = _json(PAR / "rf_sel_reg.par.json")["power"]
    assert power["pdn"] is True
    assert power["tapcell_master"] == "gf180mcu_fd_sc_mcu9t5v0__filltie"
    assert power["placed"]["status"] == "complete"
    assert power["placed"]["tapcells"] > 0
    erc = _json(PAR / "rf_sel_reg.erc.json")
    spec_path = ROOT / erc["spec"]
    assert (
        erc["provenance"]["spec"]["content_hash"] == f"sha256:{sha256_hex(spec_path.read_bytes())}"
    )
    spec = _json(spec_path)
    assert {s["layer"] for s in power["straps"]} <= {s["name"] for s in spec["stackup"]}
    assert {net["name"] for net in spec["nets"] if net["kind"] == "supply"} == {"VDD", "VSS"}
    assert {net["name"]: net["matched_islands"] for net in erc["nets"]} == {"VDD": 1, "VSS": 1}
    assert (erc["erc_status"], erc["erc_findings"]) == ("clean", [])
    assert {'erc.missing_tie:["nwell"]', 'erc.missing_tie:["psub"]'} <= set(
        erc["erc_coverage"]["checked"]
    )
    assert not erc["erc_coverage"]["skipped"]


def test_postroute_metrics_and_reruns_bind_the_same_five_corners() -> None:
    results = _json(POST / "results.json")
    evidence = _json(MANIFEST)["evidence"]
    table = (SIGNOFF_DIR / "rf_sel_reg.characterization.md").read_text()
    assert tuple(results["corners"]) == CORNERS
    for path, digest in results["sha256"].items():
        assert sha256_hex((ROOT / path).read_bytes()) == digest, path
    envelope = _json(CHARACTERIZATION)
    assert (envelope["kind"], envelope["t1_item"], envelope["status"]) == ("generic", 8, "pass")
    assert evidence["8"]["content_hash"] == envelope["provenance"]["input"]["content_hash"]
    checks = envelope["attestation"]["checks"]
    metrics = {(c["corner"], c["metric"]): c["value"] for c in checks if c["check"] == "metric"}
    assert len(metrics) == 15
    for name, entry in zip(CORNERS, evidence["7"], strict=True):
        assert entry["file"] == f"flow/postroute/{name}.fv.json"
        report = _json(ROOT / entry["file"])
        assert entry["content_hash"] == report["provenance"]["input"]["content_hash"]
        sdf = report["environment"]["sdf"]
        assert sdf["annotated"] is True and sdf["entries"] == "all"
        assert sdf["file"]["path"] == f"flow/build/{name}.sdf"
        simulated = postroute.simulation_sdf((POST / f"{name}.sdf").read_text())
        assert report["provenance"]["sdf_sha256"] == sha256_hex(simulated.encode())
        row = results["corners"][name]
        assert metrics[name, "area"] == row["cell_area_um2"] == 7818.048
        assert metrics[name, "power"] == row["power_w"] > 0
        assert (
            metrics[name, "fmax"] == row["fmax_mhz"] == round(1000 / row["register_period_ns"], 6)
        )
        assert min(row["clk_setup_ns"], row["clk_hold_ns"]) > 0
        assert 0 < row["release_ps"] < 1000
        assert (
            f"| [{name}](../flow/postroute/{name}.rpt) | {row['clk_setup_ns']:.6f} | "
            f"{row['clk_hold_ns']:.6f} | {row['fmax_mhz']:.6f} | {row['cell_area_um2']:.3f} | "
            f"{row['power_w'] * 1e6:.5f} | {row['release_ps']} |"
        ) in table


def test_both_mux_select_entries_reach_the_simulated_sdf() -> None:
    """Icarus kept only the second of two unqualified S-to-Z entries per mux."""
    opensta = [s.split() for s in (POST / "mux_select.rpt").read_text().splitlines()[2:]]
    assert len(opensta) == 60
    for name in CORNERS:
        sta = (POST / f"{name}.sdf").read_text()
        simulated = postroute.simulation_sdf(sta)
        # The edge labels agree with OpenSTA's own report for every mux.
        expected = {mux: tuple(arcs) for corner, mux, *arcs in opensta if corner == name}
        assert postroute.select_delays(simulated) == expected
        # An edit to either entry changes its own two arcs and no others.
        for fault, arcs in {"fault_select_first": (0, 3), "fault_select_second": (1, 2)}.items():
            broken = postroute.select_delays(
                postroute.simulation_sdf(postroute.plant_fault(fault, sta))
            )
            slow = tuple("100" if i in arcs else v for i, v in enumerate(expected["_176_"]))
            assert broken == {**expected, "_176_": slow}
    for fault in ("fault_select_first", "fault_select_second"):
        report = _json(POST / f"{fault}.fv.json")
        assert (report["status"], report["failed_count"]) == ("fail", 1)
        broken = postroute.plant_fault(fault, (POST / f"{CORNERS[0]}.sdf").read_text())
        simulated = postroute.simulation_sdf(broken).encode()
        assert report["provenance"]["sdf_sha256"] == sha256_hex(simulated)


def test_a_repeated_sdf_arc_is_refused() -> None:
    sta = (POST / f"{CORNERS[0]}.sdf").read_text()
    entry = next(line for line in sta.splitlines() if line.startswith("    (IOPATH I0 Z "))
    with pytest.raises(ValueError, match="repeated arc"):
        postroute.simulation_sdf(sta.replace(entry, f"{entry}\n{entry}", 1))


def test_tier_report_binds_only_the_supported_items() -> None:
    report = _json(TIER_REPORT)
    assert (report["block"], report["kind"]) == ("rf_sel_reg", "digital")
    assert tuple(i for i in T1_IDS if _item(report, i)["status"] == "met") == MET_IDS
    citation = _item(report, 1)["citation"]
    assert citation["input_verified"] is True
    assert {member["status"] for member in citation["artifact_binding"]["members"]} == {"verified"}
    assert citation["artifact_binding"]["attestation"]["passed_count"] == 5
    for i in (2, 3, 4, 8, 10, 11):
        assert _item(report, i)["citation"]["input_verified"] is True
    reruns = _item(report, 7)["citations"]
    assert [r["file"] for r in reruns] == [f"flow/postroute/{c}.fv.json" for c in CORNERS]
    assert all(
        r["kind"] == "functional-verification" and r["check_status"] == "pass" for r in reruns
    )
    attested = _item(report, 8)["citation"]["attestation"]
    assert attested["tool_produced"] is True
    assert attested["check_count"] == attested["passed_count"] == 20
    parts = _item(report, 11)["citation"]["parts"]
    assert {part["kind"] for part in parts} == {"erc", "lvs", "place-and-route"}
    for item_id in UNMET_IDS:
        assert (_item(report, item_id)["status"], _item(report, item_id)["reason"]) == (
            "unmet",
            "evidence_not_klt_native" if item_id == 9 else "no_evidence",
        ), item_id
    assert _item(report, 9)["detail"]["disclosed_evidence"] == "verification/tb_rf_sel_reg.sv"
    assert (report["tier"], report["t1_met_count"], report["t1_item_count"]) == (None, 8, 11)
    for row in report["items"]:
        if row["tier"] != "T1":
            assert (row["status"], row["reason"]) == ("unmet", "tier_not_supported")
    assert report["build"]["git_commit"] == _json(PIN_FILE)["klt_last_verified_commit"], (
        "the verdict of record is graded by the build layout/toolchain.json pins"
    )


def test_readme_lists_every_unmet_item_with_its_recorded_reason() -> None:
    report = _json(TIER_REPORT)
    readme = (SIGNOFF_DIR / "README.md").read_text(encoding="utf-8")
    assert f"T1: {report['t1_met_count']}/{report['t1_item_count']} items met" in readme
    rows = {int(m["id"]): (m["status"], m["reason"]) for m in _README_ROW.finditer(readme)}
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


def test_item10_attestation_is_fresh() -> None:
    _klt("signoff")
    code, result = _run_klt(
        [*ATTEST_HYGIENE, "--check", HYGIENE_ATTESTATION.relative_to(ROOT).as_posix()],
        cwd=ROOT,
        codes=(0, 3),
    )
    assert (code, result["status"]) == (0, "match"), result.get("drift")
    assert not result["skipped_checks"]


def test_characterization_freshness_rejects_substituted_sdf(tmp_path: Path) -> None:
    _require_pdk()
    _klt("signoff")
    scratch = _scratch_checkout(tmp_path / "checkout")
    args = [
        "signoff",
        "--attest",
        "8",
        "--inventory",
        "signoff/item8-characterization.inventory.json",
        "--check",
        "signoff/item8-characterization.attest.json",
    ]
    _, control = _run_klt(args, cwd=scratch, codes=(0,))
    assert control["status"] == "match"
    post = scratch / "flow/postroute"
    shutil.copyfile(post / f"{CORNERS[0]}.sdf", post / f"{CORNERS[1]}.sdf")
    _, changed = _run_klt(args, cwd=scratch, codes=(3,))
    assert changed["status"] == "drifted"


def test_route_inputs_are_fresh_without_openroad() -> None:
    _require_pdk()
    _klt("place-and-route")
    _, result = _run_klt(
        [
            "place-and-route",
            "flow/request-par.json",
            "--pdk",
            "gf180mcuD",
            "--check",
            "flow/par/rf_sel_reg.par.json",
        ],
        cwd=ROOT,
        codes=(0,),
    )
    assert result["status"] == "match"


# ---------------------------------------------------------------------------
# Drift controls for hygiene, sources and derived artifacts
# ---------------------------------------------------------------------------
def test_removing_the_license_loses_only_item10(tmp_path: Path) -> None:
    _klt("signoff")
    drifted = _drift_after(tmp_path, lambda scratch: (scratch / "LICENSE").unlink(), lost_item=10)
    assert _item(drifted["fresh"], 10)["reason"] == "unverifiable_provenance"


# Mutate a known-good control so runner, schedule and action pin updates in
# the real workflows don't break the fixtures. Keep the YAML text for duplicate keys.
_PR_TRIGGER = "on: pull_request"
_NIGHTLY_TRIGGER = "on:\n  schedule:\n    - cron: '23 5 * * *'"
_RUNNER = "    runs-on: ubuntu-latest\n"
_FAIL_ON_SKIP = "PYTEST_FAIL_ON_SKIP: '1'"
_TEST_STEP = "- name: Run tests\n"
_CHECKOUT_INPUT = "          persist-credentials: false\n"
_TOOLCHAIN = "      - uses: ./.github/actions/pytest-toolchain\n"
_CHECKOUT = "uses: actions/checkout@v4"


def _workflow_control(workflow: str) -> str:
    trigger, options = {
        "pr": (_PR_TRIGGER, ' -m "not slow"'),
        "nightly": (_NIGHTLY_TRIGGER, ""),
    }[workflow]
    return f"""\
{trigger}
defaults:
  run:
    shell: bash
jobs:
  pytest:
    runs-on: ubuntu-latest
    env:
      PYTEST_FAIL_ON_SKIP: '1'
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: ./.github/actions/pytest-toolchain
      - name: Run tests
        run: python -m pytest -q{options}
"""


@pytest.mark.parametrize(
    "workflow,before,after",
    [
        pytest.param("pr", "run: python -m pytest", "run: echo python -m pytest", id="echo"),
        pytest.param("nightly", _RUNNER, "", id="missing-runner"),
        pytest.param("pr", _RUNNER, "    runs-on:\n", id="empty-runner"),
        pytest.param("nightly", _RUNNER, "    runs-on: '   '\n", id="blank-runner"),
        pytest.param("pr", _RUNNER, "    runs-on: null\n", id="null-runner"),
        pytest.param("nightly", _RUNNER, "    runs-on: []\n", id="empty-runner-list"),
        pytest.param(
            "pr",
            _RUNNER,
            "    runs-on: {group: '', labels: linux}\n",
            id="empty-runner-group",
        ),
        pytest.param(
            "nightly", _TEST_STEP, f"{_TEST_STEP}        run: echo disabled\n", id="duplicate-run"
        ),
        pytest.param("pr", _PR_TRIGGER, f"'on': push\n{_PR_TRIGGER}", id="duplicate-on"),
        pytest.param("nightly", _FAIL_ON_SKIP, "PYTEST_FAIL_ON_SKIP: '0'", id="allow-skips"),
        pytest.param(
            "nightly",
            _FAIL_ON_SKIP,
            f"{_FAIL_ON_SKIP}\n      PYTEST_ADDOPTS: --collect-only",
            id="job-addopts",
        ),
        pytest.param(
            "nightly",
            "jobs:\n",
            "env:\n  PYTEST_ADDOPTS: --collect-only\n\njobs:\n",
            id="workflow-addopts",
        ),
        pytest.param(
            "nightly",
            _TEST_STEP,
            f"{_TEST_STEP}        env:\n          PYTEST_ADDOPTS: --collect-only\n",
            id="step-addopts",
        ),
        pytest.param(
            "nightly",
            _TEST_STEP,
            "- run: echo PYTEST_ADDOPTS=--collect-only >> $GITHUB_ENV\n\n      " + _TEST_STEP,
            id="exported-addopts",
        ),
        pytest.param(
            "nightly", _TEST_STEP, f"{_TEST_STEP}        shell: echo {{0}}\n", id="step-shell"
        ),
        pytest.param("nightly", "shell: bash", "shell: echo {0}", id="default-shell"),
        pytest.param("pr", _PR_TRIGGER, "on: pull_request_target", id="scalar-event"),
        pytest.param("pr", _PR_TRIGGER, "on: [pull_request_target]", id="list-event"),
        pytest.param(
            "pr", _PR_TRIGGER, "on:\n  pull_request:\n    types: [closed]", id="event-filter"
        ),
        pytest.param(
            "pr", _CHECKOUT_INPUT, f"{_CHECKOUT_INPUT}          ref: main\n", id="checkout-ref"
        ),
        pytest.param("pr", _TOOLCHAIN, f"{_TOOLCHAIN}        if: false\n", id="setup-if"),
        pytest.param(
            "nightly",
            _TOOLCHAIN,
            f"{_TOOLCHAIN}        continue-on-error: true\n",
            id="setup-continue-on-error",
        ),
        pytest.param(
            "nightly",
            _TOOLCHAIN,
            _TOOLCHAIN.replace("\n", "@old/other\n"),
            id="local-action-version",
        ),
        pytest.param("pr", _CHECKOUT, "uses: actions/checkout", id="checkout-unversioned"),
        pytest.param("pr", _CHECKOUT, "uses: actions/checkout@", id="checkout-empty-version"),
        pytest.param("nightly", _NIGHTLY_TRIGGER, "on:\n  schedule: []", id="empty-schedule"),
        pytest.param("nightly", _NIGHTLY_TRIGGER, "on: schedule", id="no-cron"),
        pytest.param(
            "nightly",
            _NIGHTLY_TRIGGER,
            "on:\n  schedule:\n    - cron: '17 4 1 1 *'",
            id="yearly-cron",
        ),
    ],
)
def test_broken_workflow_fails_a_fresh_audit(
    tmp_path: Path, workflow: str, before: str, after: str
) -> None:
    """A fresh audit must fail even without a committed digest to drift from."""
    _klt("signoff")
    scratch = _scratch_checkout(tmp_path / "checkout")
    for record in (HYGIENE_ATTESTATION, TIER_REPORT):
        (scratch / record.relative_to(ROOT)).unlink()
    path = scratch / f".github/workflows/pytest-{workflow}.yml"
    text = _workflow_control(workflow)
    path.write_text(text, encoding="utf-8")
    _, control = _run_klt(ATTEST_HYGIENE, cwd=scratch, codes=(0,))
    assert control["status"] == "pass"
    assert text.count(before) == 1
    path.write_text(text.replace(before, after), encoding="utf-8")
    _, result = _run_klt(ATTEST_HYGIENE, cwd=scratch, codes=(3,))
    assert result["status"] == "fail"
    assert [c["role"] for c in result["attestation"]["checks"] if not c["passed"]] == ["audit"]


def test_one_unannotated_corner_loses_post_layout_credit(tmp_path: Path) -> None:
    _klt("signoff")

    def clear_annotation(scratch: Path) -> None:
        path = scratch / f"flow/postroute/{CORNERS[-1]}.fv.json"
        report = _json(path)
        report["environment"]["sdf"] = None
        path.write_text(json.dumps(report))

    fresh = _drift_after(tmp_path, clear_annotation, lost_item=7)["fresh"]
    assert _item(fresh, 7)["reason"] == "not_post_layout"


def test_characterization_inventory_is_pinned(tmp_path: Path) -> None:
    _klt("signoff")
    scratch = _scratch_checkout(tmp_path / "checkout")
    assert _tier_check(scratch)[1]["status"] == "match"
    path = scratch / "signoff/item8-characterization.inventory.json"
    path.write_bytes(path.read_bytes() + b"\n")
    code, drifted = _tier_check(scratch)
    assert (code, drifted["status"]) == (3, "drifted")
    # The generic item-8 citation discloses input drift separately from its verdict.
    item = _item(drifted["fresh"], 8)
    assert item["status"] == "met" and item["citation"]["input_verified"] is False


def test_one_byte_gds_edit_invalidates_layout_evidence(tmp_path: Path) -> None:
    _klt("signoff")

    def edit_gds(scratch: Path) -> None:
        path = scratch / GDS.relative_to(ROOT)
        data = bytearray(path.read_bytes())
        data[21] ^= 1  # BGNLIB timestamp, leaving the routed geometry intact
        path.write_bytes(data)

    fresh = _drift_after(tmp_path, edit_gds, lost_item=2)["fresh"]
    assert _item(fresh, 2)["reason"] == "stale_evidence"
    # Native citations disclose the changed input separately from their verdict.
    for i in (3, 4, 11):
        assert _item(fresh, i)["citation"]["input_verified"] is False


def test_open_spi_mosi_fails_gate_level_lvs(tmp_path: Path) -> None:
    _require_pdk()
    _klt("lvs")
    scratch = _scratch_checkout(tmp_path / "checkout")
    request = "flow/request-lvs.json"
    shutil.copyfile(ROOT / request, scratch / request)
    _, control = _run_klt(["lvs", request], cwd=scratch, codes=(0,))
    assert (control["status"], control["power_connectivity"]["status"]) == ("match", "match")

    # DEF property 1 identifies the single Metal4 wire from the pin to Via3.
    # Leave the pin, its label, all other nets and the reference untouched.
    path = scratch / GDS.relative_to(ROOT)
    layout = db.Layout()
    layout.read(str(path))
    metal4 = layout.top_cell().shapes(layout.layer(46, 0))
    (wire,) = [s for s in metal4.each() if s.is_path() and s.property(1) == "spi_mosi"]
    wire.delete()
    layout.write(str(path))
    _, opened = _run_klt(["lvs", request], cwd=scratch, codes=(3,))
    assert opened["status"] == "mismatch"
    assert opened["category_error_counts"]["net.split"] > 0
    assert opened["power_connectivity"]["status"] == "match"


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
