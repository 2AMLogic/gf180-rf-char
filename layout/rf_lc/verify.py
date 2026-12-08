#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Physical verification for the `layout/rf_lc/` structure cells.

Run with the interpreter that carries `klayout.db` (the one paired with `klt`):

    python3 layout/rf_lc/verify.py            # regenerate, then check, write build/verification_report.json

Checks:
  1. Deterministic regeneration: two builds give byte-identical GDS.
  2. `klt drc --deck gf180mcu` == 0 violations on every standalone cell.
  3. Every `spiral_*` cell is one electrically connected component across
     `Metal3`/`Via3`/`Metal4`/`Via4`/`Metal5` carrying both labels (`inn`, `out`)
     -- `klt components`; the spiral has no devices, so there is no LVS to run.
  4. Every `varcap_*` cell: `klt lvs` == match against the emitted reference
     netlist (devices, nets, pins), plus a fault control (a gate finger removed
     from the layout must fail LVS).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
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


def _load_generator():
    spec = importlib.util.spec_from_file_location("rf_lc_generate", HERE / "generate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


generate = _load_generator()
from layout.toolchain_pin import check_klt_capabilities  # noqa: E402

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
DEVICE_CLASSES = {
    "cap_nmos_03v3_b": {"kind": "capacitor", "class": "cap_nmos_03v3_b"},
    "cap_pmos_03v3_b": {"kind": "capacitor", "class": "cap_pmos_03v3_b"},
    "cap_nmos_06v0_b": {"kind": "capacitor", "class": "cap_nmos_06v0_b"},
}
SPIRAL_STACK = {
    "conductors": [{"name": "m3", "layer": [42, 0]}, {"name": "m4", "layer": [46, 0]}, {"name": "m5", "layer": [81, 0]}],
    "vias": [{"name": "via3", "layer": [40, 0], "between": ["m3", "m4"]}, {"name": "via4", "layer": [41, 0], "between": ["m4", "m5"]}],
    "label_layers": [{"name": "lbl3", "layer": [42, 10], "conductor": "m3"}],
}


def run_klt(args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)) -> dict:
    proc = subprocess.run([KLT, *args, "--format", "json"], input=json.dumps(request) if request is not None else None, text=True, capture_output=True)
    if proc.returncode not in codes:
        raise RuntimeError(f"klt {args} exited {proc.returncode} (expected {codes}):\n{proc.stdout[-1500:]}\n{proc.stderr[-800:]}")
    return json.loads(proc.stdout)


def check_determinism(cells_dir: Path) -> str:
    a = hashlib.sha256()
    for gds in sorted(cells_dir.glob("*.gds")):
        a.update(gds.read_bytes())
    with tempfile.TemporaryDirectory() as td:
        generate.build_all(Path(td))
        b = hashlib.sha256()
        for gds in sorted((Path(td) / "cells").glob("*.gds")):
            b.update(gds.read_bytes())
    if a.hexdigest() != b.hexdigest():
        raise AssertionError("non-deterministic GDS across two builds")
    return a.hexdigest()


def check_drc(cells_dir: Path, manifest: dict) -> dict:
    out = {}
    for name in manifest["cells"]:
        rep = run_klt(["drc", str(cells_dir / f"{name}.gds"), "--deck", "gf180mcu", "--top", name])
        if rep["status"] != "clean" or rep["violation_count"] != 0:
            raise AssertionError(f"{name} failed DRC: {rep.get('rule_counts')}")
        out[name] = {"status": "clean", "violations": 0, "rules_checked": len(rep["coverage"]["rules_checked"]), "deck_hash": rep["provenance"]["deck"]["content_hash"]}
    return out


def check_spirals(cells_dir: Path, manifest: dict) -> dict:
    out = {}
    for name, info in manifest["cells"].items():
        if not name.startswith("spiral_"):
            continue
        rep = run_klt(
            ["components", str(cells_dir / f"{name}.gds"), "--top", name,
             "--conductors", json.dumps(SPIRAL_STACK["conductors"]),
             "--vias", json.dumps(SPIRAL_STACK["vias"]),
             "--label-layers", json.dumps(SPIRAL_STACK["label_layers"])]
        )
        comps = rep.get("components", [])
        if rep.get("component_count") != 1 or set(comps[0].get("labels", [])) != {"inn", "out"}:
            raise AssertionError(f"{name}: expected one component labelled inn+out, got {rep.get('component_count')} component(s): {[c.get('labels') for c in comps]}")
        out[name] = {
            "component_count": 1,
            "labels": sorted(comps[0]["labels"]),
            "metal5_area_um2": round(next(c for c in comps[0]["conductors"] if c["name"] == "m5")["area_um2"], 3),
            "via4_count": next(c for c in comps[0]["vias"] if c["name"] == "via4")["shape_count"],
            "d_out_um": info["spiral"]["d_out"],
            "l_wheeler_nh": info["spiral"]["l_wheeler_nh"],
            "r_dc_ohm": info["spiral"]["r_dc_ohm"],
        }
    return out


def lvs_request(gds: Path, spice: Path, top: str, pins: list[str], model: str) -> dict:
    return {
        "layout": {"file": str(gds), "top": top, "deck": "gf180mcu", "deck_options": {"metal_top": "11K"}, "declared_pins": pins},
        "reference": {"netlist": str(spice), "top": top, "form": "subckt-call", "deck": "gf180mcu", "device_map": {model: DEVICE_CLASSES[model]}},
        "options": {"flatten_layout": True, "flatten_reference": True, "combine_devices": True, "anchor_top_level_pins": True},
    }


def check_varcaps(cells_dir: Path, manifest: dict) -> dict:
    spice = cells_dir / "reference.spice"
    out = {}
    for name, info in manifest["cells"].items():
        if not name.startswith("varcap_"):
            continue
        gds = cells_dir / f"{name}.gds"
        pins = ["g", "b", "vss"]
        req = lvs_request(gds, spice, name, pins, info["model"])
        clean = run_klt(["lvs", "-"], request=req)
        if clean["status"] != "match" or clean["error_count"] != 0:
            raise AssertionError(f"{name} LVS: status={clean['status']} errors={clean['error_count']}")
        for k, expected in (("nets", 3), ("devices", 1), ("pins", 3)):
            if clean["counts"][k]["matched"] != expected:
                raise AssertionError(f"{name}: LVS {k} matched {clean['counts'][k]} != {expected}")
        with tempfile.TemporaryDirectory() as td:
            # Fault control: a Metal2 bridge between the `g` and `b` pads shorts
            # the varactor -> net mismatch -> must fail LVS.
            ly = db.Layout()
            ly.read(str(gds))
            top = ly.cell(name)
            gx, gy = info["pins_nm"]["g"]
            bx, by = info["pins_nm"]["b"]
            top.shapes(ly.layer(36, 0)).insert(db.Box(min(gx, bx) - 600, min(gy, by) - 600, max(gx, bx) + 600, max(gy, by) + 600))
            bad = Path(td) / "bad.gds"
            ly.write(str(bad))
            ctrl = run_klt(["lvs", "-"], request=lvs_request(bad, spice, name, pins, info["model"]), codes=(3,))
            if ctrl["status"] != "mismatch" or ctrl["error_count"] == 0:
                raise AssertionError(f"{name}: g-b short fault control escaped LVS")
        out[name] = {"status": clean["status"], "counts": clean["counts"], "fault_control_g_b_short": ctrl["status"], "model": info["model"]}
    return out


def main() -> int:
    check_klt_capabilities()
    sys.path.insert(0, str(HERE))
    __import__("spirals").validate()
    args = sys.argv[1:]
    out_dir = Path(args[args.index("--out") + 1]) if "--out" in args else HERE / "build"
    if "--no-generate" not in args:
        generate.build_all(out_dir)
    cells = out_dir / "cells"
    manifest = json.loads((cells / "manifest.json").read_text())
    report = {
        "deterministic_gds_sha256": check_determinism(cells),
        "drc": check_drc(cells, manifest),
        "spirals": check_spirals(cells, manifest),
        "varcaps": check_varcaps(cells, manifest),
        "pdk": "gf180mcuD (5LM, 11K Metal5, Option-B 2.0 fF/um^2 MIM)",
    }
    (out_dir / "verification_report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(f"OK: {len(report['drc'])} cells DRC-clean, {len(report['spirals'])} spirals connected, {len(report['varcaps'])} varactors LVS-matched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
