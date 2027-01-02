# SPDX-License-Identifier: Apache-2.0
"""Physical verification for the `layout/rf_passives` cells: deterministic GDS, zero
`klt drc` violations on every standalone cell, `klt lvs` against the generator's
own subckt-call netlist, and the foundry `gf180mcu.lvs` runset against the flat
M/R netlist with open/short fault-injection controls.

`klt lvs` must match outright on every cell (its gf180mcu deck declares all five
resistor classes since 2AMLogic/klayout-tools#9403 was fixed). The foundry runset
must also match and must flag a shorted DUT and a cut lead.

    python3 layout/rf_passives/verify.py            # regenerate, then check
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from klayout import db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import generate  # noqa: E402

from layout.netlist import subckt_blocks  # noqa: E402
from layout.rf_passives.verify_sub import check_sub, label_contacts  # noqa: E402
from layout.rf_passives.verify_tl import check_lines  # noqa: E402
from layout.toolchain_pin import PIN_FILE, check_klt_capabilities, run_klt  # noqa: E402
from layout.verify_common import (  # noqa: E402
    drc_cell,
    require_mismatch,
    subckt_header_pins,
    write_reference,
)
from layout.verify_common import lvs_request as shared_lvs_request  # noqa: E402

#: Capacitor classes whose area and perimeter `klt lvs` is asked to compare (it
#: does not by default, and refuses a class present on neither side).
CAP_CLASSES = ("cap_mim_2f0_m4m5_noshield", "cap_nmos_03v3", "cap_nmos_06v0")


def lvs_request(gds: Path, spice: Path, top: str, pins: list[str]) -> dict:
    text = spice.read_text()
    classes = {c: ["A", "P"] for c in CAP_CLASSES if f" {c} " in text}
    # MOS-shaped models map by name; the resistor subcircuits need the
    # object form (a 3-terminal subckt is not a MOS-shaped override)
    device_map = {
        "nfet_03v3": "nfet",
        "pfet_03v3": "pfet",
        **{
            name: {"kind": "resistor", "class": name}
            for name in ("rm2", "npolyf_u", "ppolyf_u", "ppolyf_u_1k", "nplus_u", "pplus_u")
        },
    }
    if top == "rf_tl":
        line_metals = ("rm3", "rm4", "tm11k")
        for cls in line_metals:
            device_map[cls] = {
                "kind": "resistor", "class": cls, "length_param": "r_length", "width_param": "r_width"
            }
        classes = {cls: ["L", "W"] for cls in ("nfet", "pfet", *line_metals)}
    request = shared_lvs_request(gds, spice, top, pins, classes=classes or None, device_map=device_map)
    if top in generate.SUB_BUILDERS:
        # The deck has one substrate net, so the p+ taps of the aggressor return
        # and the quiet victim return extract as one node. `verify_sub.py` checks
        # that the two are separate in metal and that each terminal is on its own.
        request["hints"] = {"short_nets": {"nets": [["vss", "vss_q"]]}}
    return request


def pins_of(spice: Path, top: str) -> list[str]:
    pins = subckt_header_pins(spice.read_text(), top)
    if pins is None:
        raise AssertionError(f"{spice}: no .subckt {top}")
    return pins


def check_determinism(build_dir: Path) -> dict:
    """Build into `build_dir`, then into a temporary directory, and return the
    first build's manifest once every cell's GDS hash and netlist bytes agree."""
    manifest_a = generate.build(build_dir)
    with tempfile.TemporaryDirectory() as td:
        manifest_b = generate.build(Path(td))
        for name in generate.BUILDERS:
            ha = manifest_a["cells"][name]["gds_sha256"]
            hb = manifest_b["cells"][name]["gds_sha256"]
            if ha != hb:
                raise AssertionError(f"Non-deterministic GDS for {name}: {ha} != {hb}")
            for fname in (f"{name}.spice",):
                if (build_dir / fname).read_bytes() != (Path(td) / fname).read_bytes():
                    raise AssertionError(f"Non-deterministic netlist for {fname}")
    return manifest_a


def check_cob_passivation_free(build_dir: Path) -> dict:
    """Zero `37/*` (Pad / passivation opening) shapes in every standalone cell."""
    checked = sorted((build_dir / "cells").glob("*.gds"))
    assert checked, "no standalone cells"
    for gds_path in checked:
        ly = db.Layout()
        ly.read(str(gds_path))
        for li in ly.layer_indices():
            if ly.get_info(li).layer == 37:
                total = sum(cell.shapes(li).size() for cell in ly.each_cell())
                if total != 0:
                    raise AssertionError(
                        f"{gds_path.name} contains {total} passivation shapes"
                    )
    return {"layer_37_0_shapes": 0, "files_checked": len(checked)}


def check_drc(build_dir: Path, names: list[str]) -> dict:
    results = {}
    for cname in names:
        entry = drc_cell(build_dir / "cells", cname)
        del entry["deck_hash"]  # The rf_passives report records three DRC fields.
        results[cname] = entry
    return results


def check_lead_match(build_dir: Path, manifest: dict) -> dict:
    """`rf_cap`: the drawn drain-to-landing lead of every CBCM branch, DUT or no-DUT
    reference, has the same Metal2 area and the same Metal3 area, measured from the
    GDS (the merged polygons at the branch drain, its channel and its landing), so
    the DUT-minus-reference charge carries no systematic route-length difference."""
    ly = db.Layout()
    ly.read(str(build_dir / "cells" / "rf_cap.gds"))
    top = ly.cell("rf_cap")
    metals = {
        m: db.Region(top.shapes(ly.layer(layer, 0))).merged()
        for m, layer in (("m2", 36), ("m3", 42))
    }

    def area_at(metal: str, xy: list[int]) -> int:
        probe = db.Region(db.Box(xy[0] - 1, xy[1] - 1, xy[0] + 1, xy[1] + 1))
        hit = metals[metal].interacting(probe)
        assert hit.count() == 1, f"no {metal} lead at {xy}"
        return hit.area()

    areas = {}
    for tag, d in manifest["cells"]["rf_cap"]["duts"].items():
        drain, landing = d["drain_nm"], d["landing_nm"]
        areas[tag] = {
            "m2_nm2": area_at("m2", drain) + area_at("m2", landing),
            "m3_nm2": area_at("m3", [drain[0], d["channel_y_nm"]]),
        }
    distinct = {tuple(a.values()) for a in areas.values()}
    if len(distinct) != 1:
        raise AssertionError(f"rf_cap leads are not matched: {areas}")
    return {"branches": len(areas), **next(iter(areas.values()))}


#: Foundry LVS runset shipped with the PDK (open_pdks gf180mcuD).
NATIVE_LVS_DECK = Path(
    os.environ.get("GF180MCUD_PDK", Path.home() / ".ciel" / "gf180mcuD")
) / ("libs.tech/klayout/tech/lvs/gf180mcu.lvs")


def check_klt_lvs(gds: Path, spice: Path, top: str, pins: list[str]) -> dict:
    """`klt lvs` against the subckt-call netlist: a plain match is the only acceptable
    outcome, with every device class matched to the last device.

    The gf180mcu extraction deck declares all five resistor classes since
    2AMLogic/klayout-tools#9403 was fixed; before that the full cell was a
    mismatch whose only cause was the missing `npolyf_u`, `nplus_u` and `pplus_u`
    classes (the superseded verdict is in this file's git history and the
    README).
    """
    rep = run_klt(
        ["lvs", "-"], request=lvs_request(gds, spice, top, pins), codes=(0, 3)
    )
    per_class = {
        row["class"].upper(): (row["layout_devices"], row["reference_devices"])
        for row in rep["device_parameter_coverage"]
    }
    unmatched = [
        f"{cls}: layout {lay}, reference {ref}"
        for cls, (lay, ref) in per_class.items()
        if lay != ref
    ]
    if rep["status"] != "match" or rep["error_count"] != 0 or unmatched:
        raise AssertionError(
            f"klt lvs: {top} status {rep['status']}, errors {rep['error_count']}, "
            f"unmatched classes {unmatched}"
        )
    return {
        "status": rep["status"],
        "error_count": rep["error_count"],
        "counts": rep["counts"],
        "per_class": {
            c: {"layout": lay, "reference": ref} for c, (lay, ref) in sorted(per_class.items())
        },
    }


def check_klt_parameter_control(build_dir: Path) -> str:
    """`rf_cap`: one DUT drawn 10 um wide declared 11 um must turn `klt lvs` into a
    mismatch, so the capacitor area comparison cannot drop out unnoticed."""
    text = (build_dir / "rf_cap.spice").read_text()
    card = "Xc_mim10 dut_0 vss cap_mim_2f0_m4m5_noshield c_width=10u"
    assert card in text, card
    with tempfile.TemporaryDirectory() as td:
        wrong = Path(td) / "wrong.spice"
        wrong.write_text(text.replace(card, card.replace("=10u", "=11u")))
        rep = require_mismatch(
            "rf_cap wrong MIM width",
            lvs_request(
                build_dir / "cells" / "rf_cap.gds",
                wrong,
                "rf_cap",
                pins_of(wrong, "rf_cap"),
            ),
        )
    return rep["status"]


def check_sub_contact_lvs(build_dir: Path, info: dict) -> dict:
    """Anchor the 16 unmarked diffusion pads to the nodes used by the bench.

    Neither LVS deck sees the contact junctions as devices. On temporary
    copies, expose the existing ag_* and vc_* nets as reference pins and
    label the Metal1 plate of each physical contact for pin-anchored LVS.
    """
    top = info["cell"]
    contacts = {
        f"{role}_{p['tag']}": (p[x], p["y_nm"])
        for p in info["pairs"]
        for role, x in (("ag", "xa_nm"), ("vc", "xv_nm"))
    }
    blocks = subckt_blocks((build_dir / f"{top}.spice").read_text())
    blocks[top][0] += " " + " ".join(contacts)
    layout = db.Layout()
    layout.read(str(build_dir / f"cells/{top}.gds"))
    with tempfile.TemporaryDirectory() as td:
        spice = write_reference(Path(td), blocks, top)
        pins = pins_of(spice, top)
        gds = Path(td) / "intact.gds"
        label_contacts(layout, contacts, gds)

        report = check_klt_lvs(gds, spice, top, pins)
        # The standard substrate tie collapses vss and vss_q into one pin.
        counts = report["counts"]
        expected = len(pins) - 1
        if counts["pins"] != dict.fromkeys(("layout", "reference", "matched"), expected):
            raise AssertionError(f"{top}: expected {expected} matched pins, got {counts['pins']}")

        def control(name, positions, cut=None):
            path = Path(td) / f"{name}.gds"
            label_contacts(layout, positions, path, cut=cut)
            return require_mismatch(name, lvs_request(path, spice, top, pins))["status"]

        controls = {}
        for net in contacts:
            name = f"{net}_open"
            controls[name] = control(name, contacts, cut=net)
        swapped = dict(contacts)
        swapped["vc_i50"], swapped["vc_i100"] = contacts["vc_i100"], contacts["vc_i50"]
        name = "vc_i50_i100_swapped"
        controls[name] = control(name, swapped)
    return {
        "status": report["status"],
        "contacts": list(contacts),
        "counts": counts,
        "fault_controls": controls,
    }


def _native_lvs(gds: Path, schematic: Path, top: str, deck: Path) -> bool:
    """True when the foundry runset reports matching netlists for `gds`."""
    proc = subprocess.run(
        [
            shutil.which("klayout") or "klayout",
            "-b",
            "-r",
            str(deck),
            "-rd",
            f"input={gds}",
            "-rd",
            f"topcell={top}",
            "-rd",
            f"schematic={schematic}",
            "-rd",
            "metal_top=11K",
            "-rd",
            "metal_level=5LM",
            "-rd",
            "run_mode=flat",
            "-rd",
            "top_lvl_pins=true",
            "-rd",
            "verbose=false",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=900,
    )
    log = proc.stdout + proc.stderr
    if "Netlists match." in log:
        return True
    if "Netlists don't match" in log:
        return False
    raise RuntimeError(
        f"native LVS runset gave no verdict (exit {proc.returncode}):\n{log[-1500:]}"
    )


def check_native_lvs(build_dir: Path, names: list[str], manifest: dict) -> dict:
    """Compare each intact cell and its injected physical faults with the foundry runset."""
    if not NATIVE_LVS_DECK.is_file() or shutil.which("klayout") is None:
        return {
            "status": "skipped",
            "reason": f"{NATIVE_LVS_DECK} or the klayout binary not available",
        }
    results = {}
    for cname in names:
        deck = NATIVE_LVS_DECK
        provenance = {"deck": deck.name}
        if cname == "rf_tl":
            # The runset bundled in open_pdks f6eeac7 disconnects tm11k
            # from Via4. Use the upstream fix in gf180mcu_fd_pv PR 63.
            pv = Path(os.environ.get("GF180_PV_ROOT", ROOT.parent / "gf180-foundry-pv"))
            if not pv.is_dir():
                raise RuntimeError("set GF180_PV_ROOT to the foundry checkout in rf_passives/README.md")
            commit = json.loads(PIN_FILE.read_text())["rf_tl_foundry_pv_commit"]
            actual = subprocess.check_output(["git", "-C", str(pv), "rev-parse", "HEAD"], text=True).strip()
            if actual != commit:
                raise RuntimeError(f"RF-TL needs foundry LVS {commit}, found {actual}")
            subprocess.run(["git", "-C", str(pv), "diff", "--quiet", "HEAD", "--", "klayout/lvs"], check=True)
            deck = pv / "klayout/lvs/gf180mcu.lvs"
            provenance["foundry_pv_commit"] = commit
        gds = build_dir / "cells" / f"{cname}.gds"
        schematic = build_dir / f"{cname}.lvs.spice"
        if not _native_lvs(gds, schematic, cname, deck):
            raise AssertionError(f"native LVS: {cname} does not match its reference")
        controls = {}
        with tempfile.TemporaryDirectory() as td:
            faults = manifest["cells"][cname]["fault_controls"]
            for fault, (op, layer, *box) in faults.items():
                ly = db.Layout()
                ly.read(str(gds))
                shapes = ly.cell(cname).shapes(ly.layer(layer, 0))
                if op == "add":
                    shapes.insert(db.Box(*box))
                else:
                    cut = db.Region(shapes) - db.Region(db.Box(*box))
                    shapes.clear()
                    shapes.insert(cut)
                faulted = Path(td) / f"{fault}.gds"
                ly.write(str(faulted))
                controls[fault] = (
                    "mismatch"
                    if not _native_lvs(faulted, schematic, cname, deck)
                    else "MATCH"
                )
        if set(controls.values()) != {"mismatch"}:
            raise AssertionError(
                f"native LVS fault controls escaped for {cname}: {controls}"
            )
        results[cname] = {
            "status": "match",
            **provenance,
            "fault_controls": controls,
        }
    return results


def check_sub_banks(build_dir: Path, manifest: dict) -> dict:
    """Run the same metal and pin-anchored checks on every standalone bank."""
    checks = {}
    for cell in generate.SUB_BUILDERS:
        checks[f"{cell}_geometry"] = check_sub(build_dir, manifest, cell)
        checks[f"{cell}_contact_lvs"] = check_sub_contact_lvs(build_dir, manifest["cells"][cell])
    return checks


def main() -> int:
    info = check_klt_capabilities()
    print(f"Verified klt capabilities: {info}")
    build_dir = HERE / "build"
    manifest = check_determinism(build_dir)
    names = manifest["standalone"]
    report = {
        "gds_sha256": {n: manifest["cells"][n]["gds_sha256"] for n in names},
        "deterministic": True,
        "cob": check_cob_passivation_free(build_dir),
        "drc": check_drc(build_dir, names),
        **check_sub_banks(build_dir, manifest),
        "lead_match": check_lead_match(build_dir, manifest),
        "rf_tl_geometry": check_lines(build_dir, manifest["cells"]["rf_tl"]),
        "klt_lvs": {
            c: check_klt_lvs(
                build_dir / "cells" / f"{c}.gds",
                build_dir / f"{c}.spice",
                c,
                pins_of(build_dir / f"{c}.spice", c),
            )
            for c in names
        },
        "klt_lvs_parameter_control": check_klt_parameter_control(build_dir),
        "native_lvs": check_native_lvs(build_dir, names, manifest),
    }
    (build_dir / "verify.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
