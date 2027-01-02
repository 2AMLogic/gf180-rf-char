# SPDX-License-Identifier: Apache-2.0
"""Pytest verification for the `layout/rf_passives` cells: regenerate and run the
physical checks (`klt drc`, `klt lvs`, the foundry `gf180mcu.lvs` runset) under the
Python that carries `klayout.db`, then assert the recorded verdicts.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GEN_DIR = ROOT / "layout" / "rf_passives"
BUILD_DIR = GEN_DIR / "build"
SUB_CELLS = ("rf_sub", "rf_sub_ac", "rf_sub_quiet")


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
            check=False,
            capture_output=True,
            text=True,
            timeout=1500,
        )
        assert proc.returncode == 0, (
            f"{script} failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
        )
    return json.loads((BUILD_DIR / "verify.json").read_text())


def test_standalone_cells_are_drc_clean(verify_report: dict) -> None:
    assert set(verify_report["drc"]) == {"rf_cap", "rf_r", "rf_r_lvs", "rf_tl", *SUB_CELLS}
    for cell, result in verify_report["drc"].items():
        assert set(result) == {"status", "violations", "rules_checked"}, cell
        assert result["status"] == "clean" and result["violations"] == 0, cell
        assert result["rules_checked"] >= 50, cell


def test_klt_lvs(verify_report: dict) -> None:
    """Both cells match outright under `klt lvs`, every device class to the last
    device (the deck declares all five resistor classes since
    2AMLogic/klayout-tools#9403 was fixed)."""
    reduced = verify_report["klt_lvs"]["rf_r_lvs"]
    assert reduced["status"] == "match"
    assert reduced["counts"]["devices"] == {
        "layout": 18,
        "reference": 18,
        "matched": 18,
    }
    full = verify_report["klt_lvs"]["rf_r"]
    assert full["status"] == "match" and full["error_count"] == 0
    assert "blocked_by" not in full and "undeclared_classes" not in full
    for cls in ("NPLUS_U", "NPOLYF_U", "PPLUS_U"):
        assert full["per_class"][cls] == {"layout": 1, "reference": 1}, cls
    for cls, counts in full["per_class"].items():
        assert counts["layout"] == counts["reference"] > 0, cls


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


def test_rf_cap_lvs_and_fault_controls(verify_report: dict) -> None:
    """`rf_cap` matches in both LVS engines, every capacitor to the last plate and
    finger: 2 MIM DUTs + 200 decap units, 10 + 25 MOSCAP fingers per oxide."""
    report = verify_report["klt_lvs"]["rf_cap"]
    assert report["status"] == "match" and report["error_count"] == 0
    assert {c: n["layout"] for c, n in report["per_class"].items()} == {
        "CAP_MIM_2F0_M4M5_NOSHIELD": 202,
        "CAP_NMOS_03V3": 35,
        "CAP_NMOS_06V0": 35,
        "NFET": 12,
        "PFET": 12,
        "RM2": 9,
    }
    assert verify_report["klt_lvs_parameter_control"] == "mismatch"
    native = verify_report["native_lvs"]["rf_cap"]
    assert native["status"] == "match"
    assert native["fault_controls"] == {
        "dut_lead_short": "mismatch",
        "dut_lead_open": "mismatch",
        "vb_to_vss_short": "mismatch",
    }


def test_rf_cap_duts_and_matched_references(verify_report: dict) -> None:
    manifest = json.loads((BUILD_DIR / "manifest.json").read_text())
    cell = manifest["cells"]["rf_cap"]
    duts = {t: d for t, d in cell["duts"].items() if d["side_um"] is not None}
    refs = set(cell["duts"]) - set(duts)
    assert len(duts) == 6 and refs == {"ref_mim", "ref_mos03", "ref_mos06"}
    for tag, dut in duts.items():
        ref = cell["duts"][dut["reference"]]
        assert ref["model"] == dut["model"] and ref["side_um"] is None, tag
    # 250 pF class V_b bank
    assert cell["decap"]["units"] * cell["decap"]["unit_um"] ** 2 * 2.0 == 250_000
    spice = (BUILD_DIR / "rf_cap.spice").read_text()
    for tag in refs:
        node = f"dut_{cell['duts'][tag]['branch']}"
        # a reference node carries the two pseudo-inverter drains and nothing else
        on_node = [ln for ln in spice.splitlines() if node in ln.split()[1:]]
        assert [ln.split()[0] for ln in on_node] == [
            f"Xmp_{cell['duts'][tag]['branch']}",
            f"Xmn_{cell['duts'][tag]['branch']}",
        ], tag
    assert verify_report["lead_match"]["branches"] == 9


def test_rf_tl_line_matrix_and_references() -> None:
    cells = json.loads((BUILD_DIR / "manifest.json").read_text())["cells"]
    bank = cells["rf_tl"]
    duts = bank["lines"]
    assert len(bank["references"]) == 4
    assert len(bank["pins_nm"]) == 96
    assert len(duts) == 8
    assert {
        (d["length_nm"], d["metal"], d["shielded"]) for d in duts.values()
    } == {
        (length, metal, shield)
        for length in (1_000_000, 3_000_000)
        for metal in ("Metal4", "Metal5")
        for shield in (False, True)
    }
    for tag, dut in duts.items():
        assert dut["width_nm"] == 2_000
        assert dut["pitch_nm"] == (12_000 if dut["shielded"] else
                                   {"Metal4": 18_000, "Metal5": 22_000}[dut["metal"]])
        ref = dut["reference"]
        assert bank["references"][ref]["metal"] == dut["metal"]
        assert bank["references"][ref]["shielded"] == dut["shielded"]
        group = tag.rsplit("_", 1)[0]
        order = [bank["pins_nm"][f"sense_a_{t}"][0] for t in (group + "_1mm", ref, group + "_3mm")]
        assert order[0] < order[1] < order[2]
        for terminal in ("force_a", "sense_a", "force_b", "sense_b"):
            assert f"{terminal}_{tag}" in bank["pins_nm"]

    spice = (BUILD_DIR / "rf_tl.spice").read_text().splitlines()
    heads = [line for line in spice if line.startswith("Xhead_")]
    assert len(heads) == 12
    for tag in (*duts, *bank["references"]):
        assert (
            f"Xhead_{tag} vdd vss phi1 phi2 sel_{tag} analog_{tag} isup_{tag} "
            f"sense_a_{tag} count_{tag} rf_tl_readout"
        ) in heads


def test_rf_tl_extracted_devices_and_faults(verify_report: dict) -> None:
    report = verify_report["klt_lvs"]["rf_tl"]
    assert report["status"] == "match" and report["error_count"] == 0
    assert report["per_class"]["RM4"] == report["per_class"]["TM11K"] == {"layout": 4, "reference": 4}
    assert set(verify_report["rf_tl_geometry"]) == {
        f"m{metal}_{shield}_{length}mm" for length in (1, 3) for metal in (4, 5) for shield in ("s", "u")
    }
    native = verify_report["native_lvs"]["rf_tl"]
    assert native["status"] == "match"
    assert native["fault_controls"] == {
        "force_lead_bypassed": "mismatch", "force_via4_open": "mismatch", "line_open": "mismatch"
    }


@pytest.mark.parametrize("flank,via_layer", [("m5_s_1mm", 38), ("ref_m5_s", 41)])
def test_rf_tl_cut_shield_is_rejected_under_optimized_python(
    verify_report: dict, tmp_path: Path, flank: str, via_layer: int
) -> None:
    """A shield flank cut from VSS must fail even when ``assert`` is stripped."""
    script = """
import json, sys
from pathlib import Path
from klayout import db
sys.path.insert(0, sys.argv[1])
from layout.rf_passives.verify_tl import check_lines

build, out = Path(sys.argv[2]), Path(sys.argv[3])
cell = json.loads((build / "manifest.json").read_text())["cells"]["rf_tl"]
tag, via_layer = sys.argv[4], int(sys.argv[5])
if tag in cell["lines"]:
    line = cell["lines"][tag]
    x = line["first_leg_nm"][0] + line["pitch_nm"] // 2
    y = line["first_leg_nm"][1] - 4_500
else:
    x, y = cell["references"][tag]["flanks_nm"][1]
    y -= 4_500
ly = db.Layout()
ly.read(str(build / "cells/rf_tl.gds"))
cut = db.Region(db.Box(x - 1_000, y - 1_000, x + 1_000, y + 1_000))
top, layer = ly.cell("rf_tl"), ly.layer(via_layer, 0)
before = db.Region(top.begin_shapes_rec(layer))
if (before & cut).is_empty():
    raise SystemExit("no via at the flank to cut")
top.flatten(True)
top.shapes(layer).clear()
top.shapes(layer).insert(before - cut)
(out / "cells").mkdir()
ly.write(str(out / "cells/rf_tl.gds"))
check_lines(out, cell)
"""
    proc = subprocess.run(
        [_klt_python(), "-O", "-c", script, str(ROOT), str(BUILD_DIR), str(tmp_path), flank, str(via_layer)],
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode != 0
    assert "shield disconnected from VSS" in proc.stderr, proc.stderr[-2000:]


@pytest.mark.parametrize("cell", SUB_CELLS)
def test_rf_sub_pairs_returns_and_lvs(verify_report: dict, cell: str) -> None:
    geometry = verify_report[f"{cell}_geometry"]
    assert geometry["unobstructed_pairs"] == 8
    assert geometry["spacing_um"] == {
        f"{kind}{um}": um for kind in "bi" for um in (50, 100, 200, 500)
    }
    # per pair: victim tap, calibrator body, two detector and one select terminal,
    # divider foot; plus one decoupling capacitor per isolated victim
    assert geometry["return_terminals_on_own_metal"] == {"vss": 9, "vss_q": 52}
    quiet = cell == "rf_sub_quiet"
    wells = {"vdd_q": 8, "vdd": 0} if quiet else {"v_pw_iso": 4, "vdd": 4}
    assert geometry["contacted_taps"] == {"vss": 8, "vss_q": 8, **wells}
    assert set(geometry["separate_pin_conductors"]) == {"vss", "vss_q", *wells}
    supply = "vdd_q" if quiet else "vdd"
    assert geometry[f"victim_decouplers_on_{supply}_and_vss_q"] == 4
    report = verify_report["klt_lvs"][cell]
    assert report["status"] == "match" and report["error_count"] == 0
    # 8 pairs x (coupling, calibration) + dummy coupling and load + 2 shared
    # + 4 victim decoupling; 8 pairs x (2 bias, 2 divider) + the dummy bias
    inputs = 0 if cell == "rf_sub" else 8
    assert report["per_class"]["CAP_MIM_2F0_M4M5_NOSHIELD"]["layout"] == 24 + inputs
    assert report["per_class"]["PPOLYF_U_1K"]["layout"] == 33 + inputs
    native = verify_report["native_lvs"][cell]
    assert native["status"] == "match"
    assert native["fault_controls"] == {
        "det_to_vdd_short": "mismatch",
        "vbias_rail_open": "mismatch",
        "divider_clock_open": "mismatch",
        **({"input_cap_short": "mismatch"} if inputs else {}),
        **({"quiet_spine_open": "mismatch"} if quiet else {}),
    }


@pytest.mark.parametrize("cell", SUB_CELLS)
def test_rf_sub_contact_lvs_anchors_each_pair(verify_report: dict, cell: str) -> None:
    ordinary = verify_report["klt_lvs"][cell]["counts"]
    probes = verify_report[f"{cell}_contact_lvs"]
    assert probes["status"] == "match"
    assert probes["contacts"] == [
        f"{role}_{kind}{um}" for kind in "bi" for um in (50, 100, 200, 500) for role in ("ag", "vc")
    ]
    # The comparison adds 16 anchors. The real cell keeps its original terminals.
    gds = (BUILD_DIR / f"cells/{cell}.gds").read_bytes()
    assert hashlib.sha256(gds).hexdigest() == verify_report["gds_sha256"][cell]
    reference = (BUILD_DIR / f"{cell}.spice").read_text().splitlines()
    [header] = [line for line in reference if line.startswith(f".subckt {cell} ")]
    assert len(header.split()[2:]) == 15
    assert set(probes["contacts"]).isdisjoint(header.split()[2:])
    assert ordinary["pins"] == dict.fromkeys(("layout", "reference", "matched"), 14)
    assert probes["counts"] == {**ordinary, "pins": dict.fromkeys(ordinary["pins"], 30)}
    assert probes["fault_controls"] == {
        **{f"{net}_open": "mismatch" for net in probes["contacts"]},
        "vc_i50_i100_swapped": "mismatch",
    }


@pytest.mark.parametrize(
    "fault,message",
    [
        ("diffusion_in_sight", "b200: comp between the contacts"),
        ("returns_bridged", "pins share a conductor"),
        ("returns_bridged_m5", "pins share a conductor"),
        ("quiet_supplies_bridged", "pins share a conductor"),
        ("quiet_pocket_open", "i50: tap disconnected from vdd_q"),
        ("quiet_dnwell_open", "i50: tap disconnected from vdd_q"),
        ("quiet_decap_vdd_open", "decoupler disconnected from vdd_q"),
        ("decap_open", "decoupler disconnected from vss_q"),
        ("decap_vdd_open", "decoupler disconnected from vdd"),
        ("terminal_on_wrong_return", "is not on vss_q"),
        ("pocket_open", "i50: tap disconnected from v_pw_iso"),
        ("dnwell_open", "i50: tap disconnected from vdd"),
        ("guard_open", "i50: tap disconnected from vss_q"),
        ("guard_gap", "i50: p+ guard ring"),
        ("nwell_gap", "i50: n-well ring"),
        ("guard_implant", "i50: p+ implant"),
        ("pad_contacts", "i50: missing contact cuts"),
        ("partial_well", "b50: unexpected well"),
        ("inside_keepout", "i50: comp between the contacts"),
        ("wrong_address", "pair order"),
        ("inexact_spacing", "b50: spacing"),
    ],
)
def test_rf_sub_geometry_check_rejects_faults(
    verify_report: dict, tmp_path: Path, fault: str, message: str
) -> None:
    """Faults that `klt lvs` cannot see: it has one substrate net for both returns."""
    script = """
import json, sys
from pathlib import Path
from klayout import db
sys.path.insert(0, sys.argv[1])
from layout.rf_passives.verify_sub import check_sub

build, out, fault = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
manifest = json.loads((build / "manifest.json").read_text())
cell = "rf_sub_quiet" if fault.startswith("quiet_") else "rf_sub"
fault = fault.removeprefix("quiet_")
info = manifest["cells"][cell]
ly = db.Layout()
ly.read(str(build / f"cells/{cell}.gds"))
top = ly.cell(cell)
if fault == "diffusion_in_sight":
    pair = next(p for p in info["pairs"] if p["tag"] == "b200")
    x, y = pair["xa_nm"] + 100_000, pair["y_nm"]
    top.shapes(ly.layer(22, 0)).insert(db.Box(x, y, x + 1_000, y + 1_000))
elif fault == "supplies_bridged":
    # Short the two supplies on Metal4 above the intervening return rails.
    top.shapes(ly.layer(46, 0)).insert(db.Box(4_200, 2_200, 4_800, 7_800))
    for y in (2_500, 7_500):
        top.shapes(ly.layer(40, 0)).insert(db.Box(4_370, y - 130, 4_630, y + 130))
elif fault == "returns_bridged":
    top.shapes(ly.layer(46, 0)).insert(db.Box(4_200, 1_000, 4_800, 4_000))
    for y in (1_000, 4_000):
        top.shapes(ly.layer(40, 0)).insert(db.Box(4_370, y - 130, 4_630, y + 130))
elif fault == "returns_bridged_m5":
    top.shapes(ly.layer(81, 0)).insert(db.Box(4_200, 700, 4_800, 4_300))
    for y in (1_000, 4_000):
        top.shapes(ly.layer(46, 0)).insert(db.Box(4_200, y - 300, 4_800, y + 300))
        for layer in (40, 41):
            top.shapes(ly.layer(layer, 0)).insert(db.Box(4_370, y - 130, 4_630, y + 130))
elif fault == "terminal_on_wrong_return":
    info["returns_nm"]["vss_q"].append(info["returns_nm"]["vss"][0])
elif fault == "wrong_address":
    pairs = info["pairs"]
    pairs[4], pairs[5] = pairs[5], pairs[4]
elif fault == "inexact_spacing":
    info["pairs"][0]["xv_nm"] += 5
elif fault == "partial_well":
    top.shapes(ly.layer(12, 0)).insert(db.Box(48_000, 80_000, 49_000, 81_000))
elif fault == "inside_keepout":
    # Between the conservative fill boundary and the actual I50 guard.
    top.shapes(ly.layer(22, 0)).insert(db.Box(442_050, 198_000, 442_250, 198_200))
else:
    # I50. Break the connection below the Metal3 probe, or damage the
    # diffusion, implant or cuts without touching any of the metal routes.
    layer, x, y, radius = {
        "pocket_open": (38, 462_500, 200_600, 500),
        "dnwell_open": (35, 466_300, 198_000, 500),
        "guard_open": (35, 470_900, 203_000, 500),
        "guard_gap": (22, 456_000, 211_300, 600),
        "nwell_gap": (21, 456_000, 206_400, 1_300),
        "guard_implant": (31, 456_000, 211_300, 600),
        "pad_contacts": (33, 456_000, 198_000, 5_000),
        "decap_open": (40, 456_900, 80_100, 500),
        "decap_vdd_open": (41, 455_100, 100_200, 500),
    }[fault]
    shapes = top.shapes(ly.layer(layer, 0))
    before = db.Region(shapes)
    after = before - db.Region(db.Box(x - radius, y - radius, x + radius, y + radius))
    if after.area() >= before.area():
        raise SystemExit("fault missed the intended shape")
    shapes.clear()
    shapes.insert(after)
(out / "cells").mkdir()
ly.write(str(out / f"cells/{cell}.gds"))
check_sub(out, manifest, cell)
"""
    proc = subprocess.run(
        [_klt_python(), "-O", "-c", script, str(ROOT), str(BUILD_DIR), str(tmp_path), fault],
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert proc.returncode != 0
    assert message in proc.stderr, proc.stderr[-2000:]
