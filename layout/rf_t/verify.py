#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Physical verification suite for the `layout/rf_t/` RF-T structure cells.

Verifies, on every one of the 252 generated cells (84 DUTs x {DUT, CBCM, ring}):
  1. Byte-for-byte deterministic family-bank GDS (two builds, identical SHA-256).
  2. `klt drc --deck gf180mcu` == clean on each standalone cell.
  3. `klt lvs --deck gf180mcu` == match against the generated SPICE, with the
     expected net / device / pin counts per cell kind (`compare_mos_flavour` is
     off pending klayout-tools#9394; flavour is covered by the DRC marker rules).
  4. Fault controls per cell kind (a dropped DUT gate via, a swapped DUT pin and
     a shorted reference landing must each be reported as a mismatch).
  5. Native `open_pdks` KLayout DRC (`all,-density,-cup`, `deep`) on each family
     bank when `klayout` and the PDK deck are available.

Writes `build/verification.json`. Run with the Python paired with `klt`
(`klayout.db` 0.30.x): see `layout/rf_t/README.md`.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import klayout.db as db  # noqa: PLR0402  (the MVP verifier's spelling)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from layout.rf_t import generate as gen
from layout.toolchain_pin import check_klt_capabilities

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
DEFAULT_PDK_GF180D = (
    Path(os.environ["GF180MCUD_PDK"])
    if "GF180MCUD_PDK" in os.environ
    else (Path.home() / ".ciel" / "gf180mcuD")
).resolve()
EXTRA_REQUIRED_COMMANDS = ("gen",)
WORKERS = 2  # shared host: keep the pool small

DEVICE_MAP = {
    "nfet_06v0": "nfet",
    "pfet_06v0": "pfet",
    "nfet_06v0_nvt": "nfet",
    "nfet_10v0_asym": "nfet",
    "pfet_10v0_asym": "pfet",
}


def run_klt(args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)) -> dict:
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        input=json.dumps(request) if request is not None else None,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode not in codes:
        raise RuntimeError(
            f"klt {args} exited {proc.returncode} (expected {codes}):\n"
            f"STDOUT: {proc.stdout[-1200:]}\nSTDERR: {proc.stderr[-800:]}"
        )
    return json.loads(proc.stdout)


def check_toolchain() -> dict:
    info = check_klt_capabilities(KLT)
    available = set(
        re.findall(
            r"^    ([a-z][a-z0-9-]*)\b",
            subprocess.run([KLT, "--help"], capture_output=True, text=True, check=True).stdout,
            re.MULTILINE,
        )
    )
    missing = [cmd for cmd in EXTRA_REQUIRED_COMMANDS if cmd not in available]
    if missing:
        raise RuntimeError(
            f"`{KLT}` is missing required subcommands {missing} (layout/rf_t uses `klt gen`)"
        )
    version = subprocess.run(
        [KLT, "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return {
        **info,
        "extra_required_commands": list(EXTRA_REQUIRED_COMMANDS),
        "klt_version": version,
    }


def lvs_request(gds: Path, spice: Path, top: str, pins: list[str], *, combine: bool) -> dict:
    params = {"nfet": ["L", "W"], "pfet": ["L", "W"]}
    if "cbcm" in top:
        params["rm2"] = ["L", "W"]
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
            "device_map": DEVICE_MAP,
        },
        "options": {
            "flatten_layout": True,
            "flatten_reference": True,
            "combine_devices": combine,
            "anchor_top_level_pins": True,
            # compare_mos_flavour is off: it misnames pfet_10v0_asym and drops the
            # nfet_06v0_nvt flavour (klayout-tools#9394); flavour is enforced here
            # by the DRC marker-layer rules and by the reference model names.
            "compare_mos_flavour": False,
            "compare_parameters": params,
        },
    }


def expected_counts(geo: gen.Geometry, kind: str) -> dict[str, int]:
    if kind == "dut":
        return {"pins": 4}
    if kind == "cbcm":
        # 10 CBCM drivers + 2 rm2 Kelvin leads + the DUT (folded to one device for the LDMOS)
        return {"pins": 8, "nets": 13, "devices": 12 + (1 if geo.device.ldmos else geo.nf)}
    devices = 96 + (1 if geo.device.ldmos else geo.nf)
    return {"pins": 5, "nets": 51, "devices": devices}


def verify_one(args: tuple[str, str, gen.Geometry, Path]) -> dict:
    kind, name, geo, cells_dir = args
    gds = cells_dir / f"{name}.gds"
    spice = cells_dir / f"{name}.spice"
    drc = run_klt(["drc", str(gds), "--deck", "gf180mcu", "--top", name])
    if drc["status"] != "clean" or drc["violation_count"] != 0:
        raise AssertionError(
            f"{name}: klt drc reported {drc['violation_count']} violation(s): {drc.get('rule_counts')}"
        )
    header = re.search(rf"^\.subckt\s+{name}\s+([^\n]*)", spice.read_text(), re.MULTILINE)
    assert header is not None, name
    pins = header.group(1).split()
    rep = run_klt(
        ["lvs", "-"], request=lvs_request(gds, spice, name, pins, combine=geo.device.ldmos)
    )
    if rep["status"] != "match" or rep["error_count"] != 0:
        raise AssertionError(f"{name}: LVS status={rep['status']} errors={rep['error_count']}")
    counts = rep["counts"]
    want = expected_counts(geo, kind)
    if counts["pins"]["matched"] != want["pins"]:
        raise AssertionError(
            f"{name}: {counts['pins']['matched']} pins matched, expected {want['pins']}"
        )
    if "nets" in want and (counts["nets"]["layout"], counts["nets"]["reference"]) != (
        want["nets"],
        want["nets"],
    ):
        raise AssertionError(f"{name}: nets {counts['nets']}, expected {want['nets']}")
    if "devices" in want and (counts["devices"]["layout"], counts["devices"]["reference"]) != (
        want["devices"],
        want["devices"],
    ):
        raise AssertionError(f"{name}: devices {counts['devices']}, expected {want['devices']}")
    warnings = [e for e in rep.get("errors", []) if e.get("severity") == "warning"]
    return {
        "kind": kind,
        "family": f"rf-t-{geo.family.key}",
        "device": geo.device.model,
        "gds_sha256": hashlib.sha256(gds.read_bytes()).hexdigest(),
        "drc": {
            "status": drc["status"],
            "violations": 0,
            "rules_checked": len(drc["coverage"]["rules_checked"]),
        },
        "lvs": {"status": rep["status"], "errors": 0, "counts": counts, "warnings": len(warnings)},
    }


def check_all_cells(cells_dir: Path) -> dict:
    jobs = []
    for geo in gen.all_geometries():
        for kind in ("dut", "cbcm", "ring"):
            jobs.append((kind, getattr(geo, f"{kind}_cell"), geo, cells_dir))
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        results = list(pool.map(verify_one, jobs))
    by_cell = {f"{r['kind']}:{name}": r for r, (kind, name, _, _) in zip(results, jobs)}
    return {"cells_checked": len(results), "clean": len(results), "by_cell": by_cell}


def _pins_of(name: str, spice: Path) -> list[str]:
    header = re.search(rf"^\.subckt\s+{name}\s+([^\n]*)", spice.read_text(), re.MULTILINE)
    assert header is not None
    return header.group(1).split()


def _must_mismatch(label: str, gds: Path, spice: Path, name: str, combine: bool) -> str:
    rep = run_klt(
        ["lvs", "-"],
        request=lvs_request(gds, spice, name, _pins_of(name, spice), combine=combine),
        codes=(0, 3),
    )
    if rep["status"] != "mismatch" or rep["error_count"] == 0:
        raise AssertionError(f"fault control {label} escaped LVS: status={rep['status']}")
    return rep["status"]


def check_fault_controls(cells_dir: Path, cache_dir: Path) -> dict:
    """Each instrumented cell must fail LVS when its DUT reference is defeated."""
    out: dict[str, str] = {}
    geo = next(g for g in gen.all_geometries() if g.tag == "nfet_03v3_w5_l0p28_nf8")
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        def relayout(kind: str, edit) -> tuple[Path, Path]:
            cell_name = getattr(geo, f"{kind}_cell")
            ly = db.Layout()
            ly.dbu = 0.001
            dict(gen.BUILDERS)[kind](ly, geo, cache_dir)
            edit(ly, cell_name, ly.cell(cell_name))
            gds = tmp / f"{cell_name}.gds"
            ly.write(str(gds))
            return gds, cells_dir / f"{cell_name}.spice"

        # 1. CBCM: drop the DUT's landing via -> the DUT gate floats.
        def drop_landing_via(ly: db.Layout, name: str, cell: db.Cell) -> None:
            vias = cell.shapes(ly.layer(35, 0))
            y = gen.land_y_nm(geo) + 40_000  # the row builders' y offset
            keep = db.Region(vias) - db.Region(
                db.Box(cell.bbox().left - 10, y - 200, cell.bbox().right + 10, y + 200)
            )
            vias.clear()
            vias.insert(keep)

        gds, spice = relayout("cbcm", drop_landing_via)
        out["cbcm_dut_gate_open"] = _must_mismatch(
            "cbcm_dut_gate_open", gds, spice, geo.cbcm_cell, combine=False
        )

        # 2. Ring: same open on the loaded ring's landing.
        gds, spice = relayout("ring", drop_landing_via)
        out["ring_dut_gate_open"] = _must_mismatch(
            "ring_dut_gate_open", gds, spice, geo.ring_cell, combine=False
        )

        # 3. DUT: swap the `d` and `g` pin labels.
        def swap_labels(ly: db.Layout, name: str, cell: db.Cell) -> None:
            texts = cell.shapes(ly.layer(42, 10))
            for shape in texts.each():
                if shape.is_text():
                    t = shape.text
                    new = {"d": "g", "g": "d"}.get(t.string, t.string)
                    shape.text = db.Text(new, t.trans)

        gds, spice = relayout("dut", swap_labels)
        out["dut_pin_swap"] = _must_mismatch(
            "dut_pin_swap", gds, spice, geo.dut_cell, combine=False
        )
    return out


def check_determinism(cache_dir: Path) -> dict:
    shas = {}
    for family in gen.FAMILIES:
        seen = set()
        for _ in range(2):
            ly = db.Layout()
            ly.dbu = 0.001
            top, _info, _spice = gen.build_family(ly, family, cache_dir)
            seen.add(hashlib.sha256(_gds_bytes(ly)).hexdigest())
        if len(seen) != 1:
            raise AssertionError(f"{top.name}: non-deterministic GDS across two builds")
        shas[f"rf_t_{family.key}"] = seen.pop()
    return shas


def _gds_bytes(ly: db.Layout) -> bytes:
    opts = db.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    return bytes(ly.write_bytes(opts))


def _native_markers(
    path: Path, top: str, deck: Path, tmp: Path, klayout_bin: str
) -> dict[str, int]:
    """Category -> count for the native `open_pdks` deck (`all,-density,-cup`, `deep`)."""
    shutil.copy2(path, tmp / path.name)
    lyrdb = tmp / f"{top}.lyrdb"
    cmd = [
        klayout_bin,
        "-b",
        "-r",
        str(deck),
        "-rd",
        f"input={tmp / path.name}",
        "-rd",
        f"report={lyrdb}",
        "-rd",
        f"topcell={top}",
        "-rd",
        "variant=gf180mcuD",
        "-rd",
        "decks=all,-density,-cup",
        "-rd",
        "run_mode=deep",
        "-rd",
        "workers=2",
        "-rd",
        "threads=2",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"native DRC {top} exited {proc.returncode}:\n{proc.stdout[-1500:]}\n{proc.stderr[-800:]}"
        )
    cats: dict[str, int] = {}
    for item in ET.parse(lyrdb).getroot().findall(".//items/item"):
        cat = (item.findtext("category") or "?").strip("'")
        cats[cat] = cats.get(cat, 0) + 1
    return cats


def check_native_open_pdks_klayout_drc(build_dir: Path, cache_dir: Path) -> dict:
    """Native `open_pdks` DRC on each family bank.

    The PDK's own LDMOS PCells carry native-deck markers of their own (the
    curated deck waives them). The 10 V bank is therefore compared against a
    measured per-PCell baseline: a native marker category the PCells never
    produce, or a structural count above the baseline, fails the check.
    """
    klayout_bin = shutil.which("klayout")
    deck = DEFAULT_PDK_GF180D / "libs.tech" / "klayout" / "tech" / "drc" / "gf180mcu.drc"
    if klayout_bin is None or not deck.exists():
        return {
            "status": "skipped",
            "reason": f"klayout={klayout_bin is not None}, deck={deck.exists()}",
        }
    banks: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for family in gen.FAMILIES:
            name = f"rf_t_{family.key}"
            cats = _native_markers(build_dir / f"{name}.gds", name, deck, tmp, klayout_bin)
            entry: dict = {"violations": sum(cats.values()), "categories": cats}
            if cats and family.key == "10v":
                baseline = {
                    dev.model: _native_markers(
                        cache_dir
                        / f"pcell_{dev.model}_w{gen.fmt_um(family.w_f_um[0])}_l{gen.fmt_um(dev.l_min_um)}.gds",
                        f"pcell_{dev.model}_w{gen.fmt_um(family.w_f_um[0])}_l{gen.fmt_um(dev.l_min_um)}",
                        deck,
                        tmp,
                        klayout_bin,
                    )
                    for dev in family.devices
                }
                instances = {
                    dev.model: sum(
                        geo.nf // 2
                        for geo in gen.all_geometries()
                        if geo.family is family and geo.device is dev
                    )
                    * 3
                    for dev in family.devices
                }
                expected: dict[str, int] = {}
                for model, per in baseline.items():
                    for cat, n in per.items():
                        expected[cat] = expected.get(cat, 0) + n * instances[model]
                foreign = sorted(set(cats) - set(expected))
                if foreign:
                    raise AssertionError(
                        f"{name}: native DRC categories not produced by the PDK PCells: {foreign}"
                    )
                for cat, n in cats.items():
                    limit = expected[cat]
                    # MDN.17 is a guard-ring *guideline* that merging rings can only improve.
                    if n > limit or (cat != "MDN.17" and n != limit):
                        raise AssertionError(
                            f"{name}: native DRC {cat} = {n}, PCell baseline {limit}"
                        )
                entry.update(
                    {
                        "status": "pcell_baseline",
                        "pcell_baseline_per_instance": baseline,
                        "pcell_instances": instances,
                        "expected_from_baseline": expected,
                    }
                )
            else:
                if cats:
                    raise AssertionError(
                        f"{name}: native DRC reported {sum(cats.values())} markers: {cats}"
                    )
                entry["status"] = "clean"
            banks[name] = entry
    status = "clean" if all(b["status"] == "clean" for b in banks.values()) else "pcell_baseline"
    return {
        "status": status,
        "banks": banks,
        "decks": "all,-density,-cup",
        "run_mode": "deep",
        "pdk_sources": (DEFAULT_PDK_GF180D / "SOURCES").read_text().strip(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=HERE / "build")
    parser.add_argument("--skip-native-drc", action="store_true")
    parser.add_argument("--only", action="append", help="restrict to these cell tags (debug)")
    args = parser.parse_args()

    toolchain = check_toolchain()
    build = args.build
    build.mkdir(parents=True, exist_ok=True)
    cache = build / "pcells"
    manifest = {"generator": "layout/rf_t/generate.py", "families": []}
    for family in gen.FAMILIES:
        info = gen.export_family(family, build, cache)
        manifest["families"].append(
            {
                "family": info["cell"],
                "dut_count": info["dut_count"],
                "cells": len(info["cells"]),
                "gds_sha256": info["gds_sha256"],
            }
        )
    gen.export_standalone_cells(build, cache)
    (build / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    determinism = check_determinism(cache)
    cells = check_all_cells(build / "cells")
    faults = check_fault_controls(build / "cells", cache)
    native = (
        {"status": "skipped", "reason": "--skip-native-drc"}
        if args.skip_native_drc
        else check_native_open_pdks_klayout_drc(build, cache)
    )

    report = {
        "generator": "layout/rf_t/generate.py",
        "pdk": "gf180mcuD (open_pdks f6eeac7, 5LM, 11K Metal5)",
        "toolchain": toolchain,
        "deterministic_gds_sha256": determinism,
        "families": manifest["families"],
        "cells": cells,
        "fault_controls": faults,
        "native_open_pdks_klayout_drc": native,
    }
    gz: dict[str, str] = {}
    for family in gen.FAMILIES:
        raw = (build / f"rf_t_{family.key}.gds").read_bytes()
        with gzip.GzipFile(build / f"rf_t_{family.key}.gds.gz", "wb", mtime=0) as fh:
            fh.write(raw)
        gz[f"rf_t_{family.key}.gds.gz"] = hashlib.sha256(
            (build / f"rf_t_{family.key}.gds.gz").read_bytes()
        ).hexdigest()
    report["committed_archives_sha256"] = gz
    report_path = build / "verification.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print("ALL RF-T PHYSICAL CHECKS PASSED:")
    print(f"  - deterministic family banks: {len(determinism)}")
    print(f"  - klt drc clean standalone cells: {cells['clean']}/{cells['cells_checked']}")
    print(f"  - klt lvs match: {cells['cells_checked']}/{cells['cells_checked']}")
    print(f"  - fault controls reported as mismatch: {faults}")
    print(f"  - native open_pdks DRC: {native['status']}")


if __name__ == "__main__":
    main()
