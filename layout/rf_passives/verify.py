# SPDX-License-Identifier: Apache-2.0
"""Physical verification for the `layout/rf_passives` cells: deterministic GDS, zero
`klt drc` violations on every standalone cell, `klt lvs` against the generator's
own subckt-call netlist, and the foundry `gf180mcu.lvs` runset against the flat
M/R netlist with open/short fault-injection controls.

`klt lvs` is a known mismatch today: its gf180mcu extraction deck does not
declare `npolyf_u`, `nplus_u` or `pplus_u` (2AMLogic/klayout-tools#9403), so the
check asserts that every declared class matches to the last device and that the
unmatched classes are exactly those three. The foundry runset, which declares
all five, must match outright and must flag a shorted DUT and a cut lead.

    python3 layout/rf_passives/verify.py            # regenerate, then check
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import generate  # noqa: E402

from layout.toolchain_pin import check_klt_capabilities  # noqa: E402

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))


def run_klt(
    args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)
) -> dict:
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        input=json.dumps(request) if request is not None else None,
        text=True,
        capture_output=True,
    )
    if proc.returncode not in codes:
        raise RuntimeError(
            f"klt {args} exited {proc.returncode} (expected {codes}):\n"
            f"STDOUT: {proc.stdout[-1500:]}\nSTDERR: {proc.stderr[-800:]}"
        )
    return json.loads(proc.stdout)


def lvs_request(gds: Path, spice: Path, top: str, pins: list[str]) -> dict:
    return {
        "layout": {
            "file": str(gds),
            "top": top,
            "deck": "gf180mcu",
            "deck_options": {"metal_top": "11K"},
            "declared_pins": pins,
        },
        "reference": {
            "netlist": str(spice),
            "top": top,
            "form": "subckt-call",
            "deck": "gf180mcu",
            # MOS-shaped models map by name; the resistor subcircuits need the
            # object form (a 3-terminal subckt is not a MOS-shaped override)
            "device_map": {
                "nfet_03v3": "nfet",
                "pfet_03v3": "pfet",
                **{
                    name: {"kind": "resistor", "class": name}
                    for name in (
                        "rm2",
                        "npolyf_u",
                        "ppolyf_u",
                        "ppolyf_u_1k",
                        "nplus_u",
                        "pplus_u",
                    )
                },
            },
        },
        "options": {
            "flatten_layout": True,
            "flatten_reference": True,
            "combine_devices": False,
            "anchor_top_level_pins": True,
        },
    }


def pins_of(spice: Path, top: str) -> list[str]:
    header = re.search(rf"^\.subckt\s+{top}\s+([^\n]*)", spice.read_text(), re.M)
    assert header is not None, f"{spice}: no .subckt {top}"
    return header.group(1).split()


def check_determinism() -> str:
    out = HERE / "build"
    manifest_a = generate.build(out)
    with tempfile.TemporaryDirectory() as td:
        manifest_b = generate.build(Path(td))
        for name in generate.BUILDERS:
            ha = manifest_a["cells"][name]["gds_sha256"]
            hb = manifest_b["cells"][name]["gds_sha256"]
            if ha != hb:
                raise AssertionError(f"Non-deterministic GDS for {name}: {ha} != {hb}")
            for fname in (f"{name}.spice",):
                if (out / fname).read_bytes() != (Path(td) / fname).read_bytes():
                    raise AssertionError(f"Non-deterministic netlist for {fname}")
    return manifest_a["cells"][next(iter(generate.BUILDERS))]["gds_sha256"]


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
        rep = run_klt(
            [
                "drc",
                str(build_dir / "cells" / f"{cname}.gds"),
                "--deck",
                "gf180mcu",
                "--top",
                cname,
            ]
        )
        if rep["status"] != "clean" or rep["violation_count"] != 0:
            raise AssertionError(f"Cell {cname} failed DRC: {rep.get('rule_counts')}")
        results[cname] = {
            "status": rep["status"],
            "violations": rep["violation_count"],
            "rules_checked": len(rep["coverage"]["rules_checked"]),
        }
    return results


#: Resistor classes the `klt` gf180mcu extraction deck does not declare yet
#: (2AMLogic/klayout-tools#9403); the foundry deck below covers them.
KLT_UNDECLARED_CLASSES = {"NPOLYF_U", "NPLUS_U", "PPLUS_U"}

#: Foundry LVS runset shipped with the PDK (open_pdks gf180mcuD).
NATIVE_LVS_DECK = Path(
    os.environ.get("GF180MCUD_PDK", Path.home() / ".ciel" / "gf180mcuD")
) / ("libs.tech/klayout/tech/lvs/gf180mcu.lvs")


def check_klt_lvs(gds: Path, spice: Path, top: str, pins: list[str]) -> dict:
    """`klt lvs` against the subckt-call netlist.

    Today the result is a mismatch whose only cause is the deck gap above, so the
    check asserts exactly that: every class the deck declares matches to the last
    device, and the unmatched reference classes are the undeclared ones. When the
    deck declares them the status becomes `match` and this fails loudly, prompting
    the strict form.
    """
    rep = run_klt(
        ["lvs", "-"], request=lvs_request(gds, spice, top, pins), codes=(0, 3)
    )
    per_class = {
        row["class"].upper(): (row["layout_devices"], row["reference_devices"])
        for row in rep["device_parameter_coverage"]
    }
    if not (
        set(KLT_UNDECLARED_CLASSES) & {c for c, (_l, r) in per_class.items() if r > 0}
    ):
        # nothing undeclared on the reference side (the reduced `*_lvs` cells): a
        # plain match is the only acceptable outcome
        if rep["status"] != "match" or rep["error_count"] != 0:
            raise AssertionError(
                f"klt lvs: {top} status {rep['status']}, errors {rep['error_count']}"
            )
        return {"status": "match", "counts": rep["counts"], "per_class": per_class}
    # the full cell: the mismatch must be explained by the undeclared classes alone
    problems = [
        f"{cls}: layout {lay}, reference {ref}"
        for cls, (lay, ref) in per_class.items()
        if cls not in KLT_UNDECLARED_CLASSES and not (lay == ref and lay > 0)
    ]
    undeclared = sorted(
        cls
        for cls, (lay, ref) in per_class.items()
        if cls in KLT_UNDECLARED_CLASSES and ref > 0
    )
    if problems:
        raise AssertionError(f"klt lvs: declared classes do not match: {problems}")
    if undeclared != sorted(KLT_UNDECLARED_CLASSES):
        raise AssertionError(
            f"klt lvs: undeclared classes on the reference side: {undeclared}"
        )
    return {
        "status": rep["status"],
        "error_count": rep["error_count"],
        "counts": rep["counts"],
        "per_class": {
            c: {"layout": l, "reference": r} for c, (l, r) in sorted(per_class.items())
        },
        "blocked_by": "2AMLogic/klayout-tools#9403",
        "undeclared_classes": undeclared,
    }


def _native_lvs(gds: Path, schematic: Path, top: str) -> bool:
    """True when the foundry runset reports matching netlists for `gds`."""
    proc = subprocess.run(
        [
            shutil.which("klayout") or "klayout",
            "-b",
            "-r",
            str(NATIVE_LVS_DECK),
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
    """`gf180mcu.lvs`, the foundry runset in the PDK, against the flat M/R netlist: match
    on the clean cell, mismatch with a DUT terminal shorted and with a CBCM drain lead cut."""
    if not NATIVE_LVS_DECK.is_file() or shutil.which("klayout") is None:
        return {
            "status": "skipped",
            "reason": f"{NATIVE_LVS_DECK} or the klayout binary not available",
        }
    results = {}
    for cname in names:
        gds = build_dir / "cells" / f"{cname}.gds"
        schematic = build_dir / f"{cname}.lvs.spice"
        if not _native_lvs(gds, schematic, cname):
            raise AssertionError(f"native LVS: {cname} does not match its reference")
        info = manifest["cells"][cname]
        first = next(iter(info["duts"]))
        (ax, ay), (bx, _by) = (
            info["duts"][first]["pins_nm"]["a"],
            info["duts"][first]["pins_nm"]["b"],
        )
        controls = {}
        with tempfile.TemporaryDirectory() as td:
            ly = db.Layout()
            ly.read(str(gds))
            ly.cell(cname).shapes(ly.layer(34, 0)).insert(
                db.Box(min(ax, bx), ay - 300, max(ax, bx), ay + 300)
            )
            short = Path(td) / "short.gds"
            ly.write(str(short))
            controls["dut_terminal_short"] = (
                "mismatch" if not _native_lvs(short, schematic, cname) else "MATCH"
            )
            ly = db.Layout()
            ly.read(str(gds))
            dx, dy = info["duts"][first]["pins_nm"]["a"]
            shapes = ly.cell(cname).shapes(ly.layer(36, 0))
            cut = db.Region(shapes) - db.Region(
                db.Box(dx - 800, dy + 1_500, dx + 800, dy + 2_100)
            )
            shapes.clear()
            shapes.insert(cut)
            open_gds = Path(td) / "open.gds"
            ly.write(str(open_gds))
            controls["dut_lead_open"] = (
                "mismatch" if not _native_lvs(open_gds, schematic, cname) else "MATCH"
            )
        if set(controls.values()) != {"mismatch"}:
            raise AssertionError(
                f"native LVS fault controls escaped for {cname}: {controls}"
            )
        results[cname] = {
            "status": "match",
            "deck": str(NATIVE_LVS_DECK.name),
            "fault_controls": controls,
        }
    return results


def main() -> int:
    info = check_klt_capabilities()
    print(f"Verified klt capabilities: {info}")
    check_determinism()
    build_dir = HERE / "build"
    manifest = json.loads((build_dir / "manifest.json").read_text())
    names = manifest["standalone"]
    report = {
        "gds_sha256": {n: manifest["cells"][n]["gds_sha256"] for n in names},
        "deterministic": True,
        "cob": check_cob_passivation_free(build_dir),
        "drc": check_drc(build_dir, names),
        "klt_lvs": {
            c: check_klt_lvs(
                build_dir / "cells" / f"{c}.gds",
                build_dir / f"{c}.spice",
                c,
                pins_of(build_dir / f"{c}.spice", c),
            )
            for c in names
        },
        "native_lvs": check_native_lvs(build_dir, names, manifest),
    }
    (build_dir / "verify.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
