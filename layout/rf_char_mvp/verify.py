#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""End-to-end physical, Liberty/STA/PDN, and netlist verification suite for `rf_char_block` v2.

Verifies:
  1. Byte-for-byte deterministic GDSII, SPICE, LEF, Liberty (.lib), socket JSON, `.v`, and `.pnl.v` generation.
  2. Zero `37/*` (`Pad` / passivation opening) shapes and zero `226/*`/`210/*` (`10v0_asym` LDMOS) shapes
     across `rf_char_block.gds` and all 17 standalone cells (`--cob` and `56-magic-streamout` safe),
     presence of `PR_bndry` (`0/0`) full-macro boundary on `rf_char_block`, plus zero `Metal5` (`81/0`, `81/4`)
     shapes in West/East PDN corridors (`x < 42 um`, `x > 1,358 um`).
  3. `klt drc --deck gf180mcu` == 0 violations across all 17 standalone structure cells AND `rf_char_block`,
     plus unwaived native `open_pdks` KLayout DRC + Antenna + Density (`decks=all,-cup`, `deep`) == 0 raw
     violations (zero waivers) when KLayout + local GF180MCU-D PDK are available.
  4. GF180D foundry density window checks (`DCF.1b/1d`, `PL.8`, `M1.4..M5.4`) on `rf_char_block`.
  5. `klt socket-check` == pass (`0` pin/outline errors) and LEF / Liberty (`.lib`) / `.v` / `.pnl.v` 1:1 pin parity.
  6. Yosys (`read_liberty` + `read_verilog` on `.v` and `.pnl.v`) and OpenROAD 10-corner `gf180mcu_fd_sc_mcu7t5v0`
     STA + `pdngen` macro power-strap connection (`Metal4`/`Metal5` `75 um` pitch in a `3,880 x 5,070 um` Run-3
     floorplan with `rf_char_block` at `(500, 520) um`) when `yosys`/`openroad` are available.
  7. `klt lvs` (`--deck gf180mcu`, `metal_top=11K`, `compare_mos_flavour=True`, `anchor_top_level_pins=True`):
     - full 5-resistor `rf_char_block.spice` per-class accounting confirming every declared class matches 1:1
       and only `2AMLogic/klayout-tools#9403` (`NPOLYF_U`, `NPLUS_U`, `PPLUS_U`) remain undeclared in `klt`;
     - strict `#9403`-projected graph isomorphism (`match`, `2,445/2,445` nets, `6,779/6,779` devices, `83/83` pins,
       `0` errors) + comb-short, serpentine-open, and `RF-TL` `1000u -> 500u` meander-length fault controls;
     - foundry `gf180mcu.lvs` on standalone 5-resistor `rf_r_bank` (`Netlists match.` + layout short & length
       fault controls) when KLayout + GF180MCU-D PDK LVS deck are available.
  8. RTL compile check (`iverilog -g2012`) on `rtl/rf_sel_reg.sv` + `build/rf_char_block.v` and `.pnl.v`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import klayout.db as db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import generate  # noqa: E402, I001
from layout.toolchain_pin import (  # noqa: E402, I001
    KLT,
    check_klt_capabilities,
    klt_version,
    run_klt,
)
from primitives import L_COMP_DUMMY, L_IND_MK, L_M3_LBL, insert_region_sorted  # noqa: E402, I001
import primitives as prim_mod  # noqa: E402, I001
import rf_lc  # noqa: E402, I001
import rf_t_passives  # noqa: E402, I001

MACOS_KLAYOUT_APP = Path("/Applications/KLayout/klayout.app/Contents/MacOS/klayout")
DEFAULT_PDK_GF180D = (
    Path(os.environ["GF180MCUD_PDK"])
    if "GF180MCUD_PDK" in os.environ
    else (Path.home() / ".ciel" / "gf180mcuD")
).resolve()

EXPECTED_LVS_DEVICES = 6779
EXPECTED_LVS_NETS = 2445
SLOT_B_EXPECTED_LVS_DEVICES = 9748
SLOT_B_EXPECTED_LVS_NETS = 3655
EXPECTED_LVS_PINS = 83
EXPECTED_STANDALONE_CELLS = 17
SLOT_B_EXPECTED_STANDALONE_CELLS = 23
KLT_UNDECLARED_CLASSES = {"NPOLYF_U", "NPLUS_U", "PPLUS_U"}


def lvs_request(
    gds: Path,
    spice: Path,
    pins: list[str],
    *,
    include_9403_map: bool = False,
    is_slot_b: bool = False,
) -> dict:
    reference: dict[str, object] = {
        "netlist": str(spice),
        "top": generate.MACRO,
        "form": "subckt-call",
        "deck": "gf180mcu",
    }
    if include_9403_map:
        reference["device_map"] = {
            name: {"kind": "resistor", "class": name}
            for name in ("npolyf_u", "nplus_u", "pplus_u")
        }
    cmp_params = {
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
    if is_slot_b:
        cmp_params["diode_nd2ps_06v0"] = ["A", "P"]
        cmp_params["diode_pd2nw_06v0"] = ["A", "P"]
    return {
        "layout": {
            "file": str(gds),
            "top": generate.MACRO,
            "deck": "gf180mcu",
            "deck_options": {"metal_top": "11K"},
            "declared_pins": pins,
        },
        "reference": reference,
        "options": {
            "flatten_layout": True,
            "flatten_reference": True,
            "combine_devices": False,
            "anchor_top_level_pins": True,
            "compare_mos_flavour": True,
            "compare_parameters": cmp_params,
        },
    }


def check_determinism(build_dir: Path, *, variant: str = "slot_a") -> str:
    manifest_a = generate.build_macro(build_dir, variant=variant)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        manifest_b = generate.build_macro(td_path, variant=variant)
        for fname in (
            f"{generate.MACRO}.gds",
            f"{generate.MACRO}.spice",
            f"{generate.MACRO}.lef",
            f"{generate.MACRO}.lib",
            f"{generate.MACRO}.socket.json",
            f"{generate.MACRO}.v",
            f"{generate.MACRO}.pnl.v",
        ):
            ha = hashlib.sha256((build_dir / fname).read_bytes()).hexdigest()
            hb = hashlib.sha256((td_path / fname).read_bytes()).hexdigest()
            if ha != hb:
                raise AssertionError(f"Non-deterministic output for {fname}: {ha} != {hb}")
        if manifest_a["gds_sha256"] != manifest_b["gds_sha256"]:
            raise AssertionError("Manifest GDS SHA-256 mismatch across builds")
    return manifest_a["gds_sha256"]


def check_fill_order_independence() -> dict:
    """Prove `primitives.insert_region_sorted` makes the GDS stream independent of `db.Region` order (#17).

    `Shapes.insert(Region)` keeps the Region's internal iteration order, a KLayout-build detail; the
    probe feeds the same shapes (boxes and non-box polygons) in forward and reverse order.
    """
    probe: list[db.Box | db.Polygon] = [
        db.Box(x * 7_000, y * 7_000, x * 7_000 + 4_400, y * 7_000 + 4_400) for x in range(60) for y in range(80)
    ]
    # Non-box branch: L-shaped polygons on a disjoint lattice, so they survive as separate polygons.
    for i in range(40):
        ox = 500_000 + i * 9_000
        probe.append(
            db.Polygon(
                [db.Point(ox, 0), db.Point(ox + 4_000, 0), db.Point(ox + 4_000, 2_000),
                 db.Point(ox + 2_000, 2_000), db.Point(ox + 2_000, 4_000), db.Point(ox, 4_000)]
            )
        )
    hashes = []
    for order in (probe, list(reversed(probe))):
        ly = db.Layout()
        ly.dbu = 0.001
        cell = ly.create_cell("fill_order_probe")
        region = db.Region()
        for shp in order:
            region.insert(shp)
        insert_region_sorted(cell.shapes(ly.layer(*L_COMP_DUMMY)), region)
        with tempfile.TemporaryDirectory() as td:
            hashes.append(generate.write_deterministic_gds(ly, Path(td) / "fill_order_probe.gds"))
    if hashes[0] != hashes[1]:
        raise AssertionError("GDS stream depends on db.Region iteration order through insert_region_sorted")
    return {"status": "pass", "probe_shapes": len(probe), "probe_gds_sha256": hashes[0]}


def check_cob_and_pdn_corridors(build_dir: Path, cell_names: list[str]) -> dict:
    """Assert zero `37/*` passivation shapes, zero `226/*` & `210/*` LDMOS shapes in default build,
    explicit `0/0` (`PR_bndry`) macro boundary on `rf_char_block`, and zero `Metal5` in PDN corridors.
    """
    top_gds = build_dir / f"{generate.MACRO}.gds"
    checked = [top_gds, *(build_dir / "cells" / f"{c}.gds" for c in cell_names)]
    for gds_path in checked:
        ly = db.Layout()
        ly.read(str(gds_path))
        for li in ly.layer_indices():
            info = ly.get_info(li)
            if info.layer in (37, 210, 226):
                total = sum(cell.shapes(li).size() for cell in ly.each_cell())
                if total != 0:
                    raise AssertionError(
                        f"{gds_path.name} contains {total} forbidden shapes on {info.layer}/{info.datatype}"
                    )

    ly_top = db.Layout()
    ly_top.read(str(top_gds))
    top_cell = ly_top.cell(generate.MACRO)
    bb = top_cell.bbox()

    li_pr = ly_top.find_layer(0, 0)
    if li_pr is None or top_cell.shapes(li_pr).size() == 0:
        raise AssertionError("Top cell missing PR_bndry (0/0) boundary shape for Magic get_bbox")
    pr_reg = db.Region(top_cell.shapes(li_pr))
    if pr_reg.bbox() != bb:
        raise AssertionError(f"PR_bndry (0/0) bbox {pr_reg.bbox()} != macro bbox {bb}")

    pdn_keepout = db.Region(db.Box(0, 0, 42_000, bb.top)) + db.Region(db.Box(bb.right - 42_000, 0, bb.right, bb.top))
    m5_corridor_shapes = 0
    for dt in (0, 4):
        li = ly_top.find_layer(81, dt)
        if li is not None:
            reg = db.Region(top_cell.begin_shapes_rec(li)) & pdn_keepout
            m5_corridor_shapes += reg.count()
    if m5_corridor_shapes != 0:
        raise AssertionError(f"Found {m5_corridor_shapes} Metal5 shapes inside West/East 42 um PDN trunk corridors")

    return {
        "layer_37_0_shapes": 0,
        "ldmos_210_226_shapes": 0,
        "pr_bndry_0_0_shapes": top_cell.shapes(li_pr).size(),
        "m5_pdn_corridor_shapes": 0,
        "files_checked": len(checked),
    }


def check_drc(build_dir: Path, cell_names: list[str], *, variant: str = "slot_a") -> dict:
    exp_cells = SLOT_B_EXPECTED_STANDALONE_CELLS if variant == "slot_b" else EXPECTED_STANDALONE_CELLS
    if len(cell_names) != exp_cells:
        raise AssertionError(f"Expected {exp_cells} standalone cells, got {len(cell_names)}")
    cell_results = {}
    for cname in cell_names:
        gds = build_dir / "cells" / f"{cname}.gds"
        rep = run_klt(["drc", str(gds), "--deck", "gf180mcu", "--top", cname])
        if rep["status"] != "clean" or rep["violation_count"] != 0:
            raise AssertionError(f"Subcell {cname} failed DRC: {rep['rule_counts']}")
        cell_results[cname] = {
            "status": rep["status"],
            "violations": rep["violation_count"],
            "rules_checked": len(rep["coverage"]["rules_checked"]),
        }

    top_gds = build_dir / f"{generate.MACRO}.gds"
    top_rep = run_klt(["drc", str(top_gds), "--deck", "gf180mcu", "--top", generate.MACRO])
    if top_rep["status"] != "clean" or top_rep["violation_count"] != 0:
        raise AssertionError(f"Top macro {generate.MACRO} failed DRC: {top_rep['rule_counts']}")

    return {
        "top": {
            "status": top_rep["status"],
            "violations": top_rep["violation_count"],
            "rules_checked": len(top_rep["coverage"]["rules_checked"]),
            "deck_hash": top_rep["provenance"]["deck"]["content_hash"],
        },
        "cells": cell_results,
    }


def check_precheck_dummy_merge_and_dcf1a(build_dir: Path, *, variant: str = "slot_a") -> dict:
    """Verify `wafer-space/gf180mcu-precheck` `read_layout.py` dummy-to-active merge (`30..81/4 -> 30..81/0`)
    has zero Euclidean min-width or min-space violations across `Poly2` and `Metal1..Metal5`, and on `slot_b`
    verify zero `< 1.2 um` dummy-metal slivers plus `open_pdks 90e033ba` `DCF.1a == 0`, `DCF.12 == 0`,
    `DPF.14 == 0`, and `DPF.1 == 0`.
    """
    top_gds = build_dir / f"{generate.MACRO}.gds"
    ly = db.Layout()
    ly.read(str(top_gds))
    top = ly.cell(generate.MACRO)

    merged_checks: dict[str, dict[str, int]] = {}
    for lname, lnum, min_w, min_s in (
        ("Poly2", 30, 180, 240),
        ("Metal1", 34, 230, 230),
        ("Metal2", 36, 280, 280),
        ("Metal3", 42, 280, 280),
        ("Metal4", 46, 280, 280),
        ("Metal5", 81, 440, 460),
    ):
        r_drawn = db.Region(top.begin_shapes_rec(ly.layer(lnum, 0)))
        r_dummy = db.Region(top.begin_shapes_rec(ly.layer(lnum, 4))).merged()
        if variant == "slot_b" and lnum != 30:
            dummy_slivers = r_dummy.width_check(1_200, False, db.Metrics.Euclidian).size()
            if dummy_slivers != 0:
                raise AssertionError(f"{lname} dummy fill contains {dummy_slivers} slivers < 1.20 um wide")
        r_all = (r_drawn + r_dummy).merged()
        wc = r_all.width_check(min_w, False, db.Metrics.Euclidian).size()
        sc = r_all.space_check(min_s, False, db.Metrics.Euclidian).size()
        if wc != 0 or sc != 0:
            raise AssertionError(
                f"Precheck dummy-merged {lname} ({lnum}/0+{lnum}/4) failed width<{min_w}nm ({wc}) or space<{min_s}nm ({sc})"
            )
        merged_checks[lname] = {"merged_width_violations": 0, "merged_space_violations": 0}

    res: dict[str, object] = {"status": "clean", "layers": merged_checks}
    if variant == "slot_b":
        ext = db.Region(top.bbox())
        comp = db.Region(top.begin_shapes_rec(ly.layer(22, 0))).merged()
        comp_d = db.Region(top.begin_shapes_rec(ly.layer(22, 4))).merged()
        poly_d = db.Region(top.begin_shapes_rec(ly.layer(30, 4))).merged()
        ndmy = db.Region(top.begin_shapes_rec(ly.layer(111, 5))).merged()
        res_mk = db.Region(top.begin_shapes_rec(ly.layer(110, 5))).merged()
        pad = db.Region(top.begin_shapes_rec(ly.layer(37, 0))).merged()
        ind_mk = db.Region(top.begin_shapes_rec(ly.layer(*L_IND_MK))).merged()
        nw = db.Region(top.begin_shapes_rec(ly.layer(21, 0))).merged()
        dnw = db.Region(top.begin_shapes_rec(ly.layer(12, 0))).merged()
        lvpw = db.Region(top.begin_shapes_rec(ly.layer(204, 0))).merged()
        dg = db.Region(top.begin_shapes_rec(ly.layer(55, 0))).merged()

        dcf1a_l1 = (
            ndmy
            + res_mk
            + pad
            + ind_mk
            + (nw.sized(1_000) - nw.sized(-1_000))
            + (dnw.sized(2_000) - dnw.sized(-2_000))
            + (lvpw.sized(1_000) - lvpw.sized(-1_000))
            + (dg.sized(1_000) - dg.sized(-1_000))
        )
        dcf1a_l2 = (ext - (comp + comp_d) - dcf1a_l1).sized(-10_000).sized(10_000)
        if not dcf1a_l2.is_empty():
            raise AssertionError(f"Slot B DCF.1a active-free gap check failed with {dcf1a_l2.count()} polygons")
        dcf12 = comp_d.separation_check(ind_mk, 3_000, False, db.Metrics.Euclidian).size()
        dpf14 = poly_d.separation_check(ind_mk, 3_000, False, db.Metrics.Euclidian).size()
        dpf1 = poly_d.not_covering(comp_d).count()
        if dcf12 != 0 or dpf14 != 0 or dpf1 != 0:
            raise AssertionError(f"Slot B IND_MK/dummy rules failed: DCF.12={dcf12}, DPF.14={dpf14}, DPF.1={dpf1}")
        if ind_mk.is_empty():
            raise AssertionError("Slot B expected non-empty IND_MK (151/5) over LC spiral keepouts")
        res["dcf1a_violations"] = 0
        res["dcf12_violations"] = 0
        res["dpf14_violations"] = 0
        res["dpf1_violations"] = 0
        res["ind_mk_polygons"] = ind_mk.count()
    return res


def check_native_open_pdks_klayout_drc(build_dir: Path, *, variant: str = "slot_a") -> dict:
    """Run unwaived native `open_pdks` KLayout DRC + Antenna + Density (`decks=all,-cup`, `deep`)."""
    drc_deck = DEFAULT_PDK_GF180D / "libs.tech" / "klayout" / "tech" / "drc" / "gf180mcu.drc"
    klayout_bin = shutil.which("klayout") or (str(MACOS_KLAYOUT_APP) if MACOS_KLAYOUT_APP.exists() else None)
    docker_bin = shutil.which("docker")

    if not drc_deck.exists():
        return {"status": "skipped", "reason": "GF180MCU-D PDK KLayout DRC deck not found"}

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        gds_src = build_dir / f"{generate.MACRO}.gds"
        shutil.copy2(gds_src, td_path / gds_src.name)
        lyrdb = td_path / "native_drc.lyrdb"

        if klayout_bin is not None:
            cmd = [
                klayout_bin,
                "-b",
                "-r",
                str(drc_deck),
                "-rd",
                f"input={td_path / gds_src.name}",
                "-rd",
                f"report={lyrdb}",
                "-rd",
                f"topcell={generate.MACRO}",
                "-rd",
                "variant=gf180mcuD",
                "-rd",
                "decks=all,-cup",
                "-rd",
                "run_mode=deep",
                "-rd",
                "workers=4",
                "-rd",
                "threads=2",
            ]
        elif docker_bin is not None:
            img_chk = subprocess.run(
                [docker_bin, "image", "inspect", "klayout-drc:0.30.12"],
                capture_output=True,
                text=True,
            )
            if img_chk.returncode != 0:
                return {"status": "skipped", "reason": "neither klayout binary nor klayout-drc:0.30.12 image present"}
            cmd = [
                docker_bin,
                "run",
                "--rm",
                "-v",
                f"{DEFAULT_PDK_GF180D}:/pdk:ro",
                "-v",
                f"{td_path}:/work",
                "klayout-drc:0.30.12",
                "klayout",
                "-b",
                "-r",
                "/pdk/libs.tech/klayout/tech/drc/gf180mcu.drc",
                "-rd",
                f"input=/work/{gds_src.name}",
                "-rd",
                "report=/work/native_drc.lyrdb",
                "-rd",
                f"topcell={generate.MACRO}",
                "-rd",
                "variant=gf180mcuD",
                "-rd",
                "decks=all,-cup",
                "-rd",
                "run_mode=deep",
                "-rd",
                "workers=4",
                "-rd",
                "threads=2",
            ]
        else:
            return {"status": "skipped", "reason": "klayout and docker unavailable"}

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Native open_pdks KLayout DRC exited {proc.returncode}:\n"
                f"{proc.stdout[-1500:]}\n{proc.stderr[-1000:]}"
            )
        sources_txt = (
            (DEFAULT_PDK_GF180D / "SOURCES").read_text().strip()
            if (DEFAULT_PDK_GF180D / "SOURCES").exists()
            else "unknown"
        )
        root = ET.parse(lyrdb).getroot()
        items = root.findall(".//items/item")
        if items:
            found = [
                f"{(it.findtext('category') or '?').strip()}@{(it.findtext('cell') or '?').strip()}"
                for it in items
            ]
            raise AssertionError(
                f"Unwaived native open_pdks KLayout DRC+Antenna+Density reported {len(found)} violations: "
                f"{sorted(set(found))}"
            )

        if variant == "slot_b" and klayout_bin is not None:
            opts = db.LoadLayoutOptions()
            lm = db.LayerMap()
            for idx, lnum in enumerate((30, 34, 36, 42, 46, 81)):
                lm.map(db.LayerInfo(lnum, 4), idx, db.LayerInfo(lnum, 0))
            opts.set_layer_map(lm, True)
            ly_map = db.Layout()
            ly_map.read(str(gds_src), opts)
            mapped_gds = td_path / "precheck_mapped.gds"
            ly_map.write(str(mapped_gds))
            mapped_lyrdb = td_path / "precheck_mapped_drc.lyrdb"
            proc_m = subprocess.run(
                [
                    klayout_bin,
                    "-b",
                    "-r",
                    str(drc_deck),
                    "-rd",
                    f"input={mapped_gds}",
                    "-rd",
                    f"report={mapped_lyrdb}",
                    "-rd",
                    f"topcell={generate.MACRO}",
                    "-rd",
                    "variant=gf180mcuD",
                    "-rd",
                    "decks=all,-cup",
                    "-rd",
                    "run_mode=deep",
                    "-rd",
                    "workers=4",
                    "-rd",
                    "threads=2",
                ],
                capture_output=True,
                text=True,
            )
            if proc_m.returncode != 0:
                raise RuntimeError(f"Precheck-mapped native KLayout DRC exited {proc_m.returncode}")
            items_m = ET.parse(mapped_lyrdb).getroot().findall(".//items/item")
            if items_m:
                found_m = [
                    f"{(it.findtext('category') or '?').strip()}@{(it.findtext('cell') or '?').strip()}"
                    for it in items_m
                ]
                raise AssertionError(
                    f"Precheck-mapped native open_pdks KLayout DRC reported {len(found_m)} violations: "
                    f"{sorted(set(found_m))}"
                )
        return {
            "status": "clean",
            "violations": 0,
            "waivers": 0,
            "decks": "all,-cup",
            "variant": "gf180mcuD",
            "run_mode": "deep",
            "pdk_sources": sources_txt,
        }


def check_density_bounds(manifest: dict, *, variant: str = "slot_a") -> dict:
    pct = manifest["density_fill"]["density_pct"]
    m_bounds = (38.0, 55.0) if variant == "slot_b" else (30.0, 70.0)
    bounds = {
        "COMP": (25.0, 70.0),
        "Poly2": (14.0, 70.0),
        "Metal1": m_bounds,
        "Metal2": m_bounds,
        "Metal3": m_bounds,
        "Metal4": m_bounds,
        "Metal5": m_bounds,
    }
    for layer, (lo, hi) in bounds.items():
        val = pct[layer]
        if not (lo <= val <= hi):
            raise AssertionError(f"Density out of [{lo}, {hi}]% window on {layer}: {val}%")
    return pct


def _check_lef_pin_obs_zero_overlap(lef_text: str) -> dict[str, float]:
    """Parse LEF PIN PORT geometries and OBS geometries per layer and assert 0.000 um^2 overlap."""
    pg_regs: dict[str, db.Region] = {}
    sig_regs: dict[str, db.Region] = {}
    obs_regs: dict[str, db.Region] = {}

    def to_nm(s: str) -> int:
        return round(float(s) * 1000.0)

    mode: str | None = None
    cur_use = "SIGNAL"
    cur_layer: str | None = None
    for raw_ln in lef_text.splitlines():
        ln = raw_ln.strip()
        if ln.startswith("PIN "):
            mode = "PIN"
            cur_use = "SIGNAL"
            cur_layer = None
        elif ln.startswith("END ") and mode == "PIN" and ln != "END":
            mode = None
            cur_layer = None
        elif ln == "OBS":
            mode = "OBS"
            cur_layer = None
        elif ln == "END" and mode == "OBS":
            mode = None
            cur_layer = None
        elif mode == "PIN" and ln.startswith("USE "):
            cur_use = ln.split()[1].rstrip(";").upper()
        elif mode in ("PIN", "OBS") and ln.startswith("LAYER "):
            cur_layer = ln.split()[1].rstrip(";")
        elif mode in ("PIN", "OBS") and cur_layer is not None and ln.startswith("RECT "):
            toks = ln.rstrip(";").split()
            b = db.Box(to_nm(toks[1]), to_nm(toks[2]), to_nm(toks[3]), to_nm(toks[4]))
            target = obs_regs if mode == "OBS" else (pg_regs if cur_use in ("POWER", "GROUND") else sig_regs)
            target.setdefault(cur_layer, db.Region()).insert(b)
        elif mode == "OBS" and cur_layer is not None and ln.startswith("POLYGON "):
            toks = ln.rstrip(";").split()[1:]
            pts = [db.Point(to_nm(toks[i]), to_nm(toks[i + 1])) for i in range(0, len(toks), 2)]
            obs_regs.setdefault(cur_layer, db.Region()).insert(db.Polygon(pts))

    pg_ov_nm2 = sum(((pg_regs.get(lyr, db.Region()) & obs_regs.get(lyr, db.Region())).area()) for lyr in set(pg_regs) | set(obs_regs))
    sig_ov_nm2 = sum(((sig_regs.get(lyr, db.Region()) & obs_regs.get(lyr, db.Region())).area()) for lyr in set(sig_regs) | set(obs_regs))
    if pg_ov_nm2 != 0:
        raise AssertionError(f"Non-zero LEF PG PIN vs OBS overlap: {pg_ov_nm2 * 1e-6:.6f} um^2")
    if sig_ov_nm2 != 0:
        raise AssertionError(f"Non-zero LEF SIGNAL PIN vs OBS overlap: {sig_ov_nm2 * 1e-6:.6f} um^2")
    return {"pg_pin_obs_overlap_um2": 0.0, "signal_pin_obs_overlap_um2": 0.0}


def check_socket_lef_and_liberty(build_dir: Path, *, variant: str = "slot_a") -> dict:
    gds = build_dir / f"{generate.MACRO}.gds"
    sock = build_dir / f"{generate.MACRO}.socket.json"
    lef_path = build_dir / f"{generate.MACRO}.lef"
    lib_path = build_dir / f"{generate.MACRO}.lib"
    v_path = build_dir / f"{generate.MACRO}.v"
    pnl_path = build_dir / f"{generate.MACRO}.pnl.v"

    lef = lef_path.read_text()
    lib = lib_path.read_text()
    ver = v_path.read_text()
    pnl = pnl_path.read_text()

    rep = run_klt(["socket-check", str(gds), "--socket", str(sock), "--top", generate.MACRO])
    if rep["status"] != "pass":
        raise AssertionError(f"socket-check failed: {rep['checks']}")

    size_m = re.search(r"SIZE\s+([\d.]+)\s+BY\s+([\d.]+)\s*;", lef)
    if not size_m:
        raise AssertionError("Missing SIZE statement in LEF")
    w_um, h_um = float(size_m.group(1)), float(size_m.group(2))
    if variant == "slot_b":
        if (w_um, h_um) != (1500.0, 2800.0):
            raise AssertionError(f"Slot B macro {w_um}x{h_um} um != expected 1500.0x2800.0 um")
    elif not (0 < w_um <= 1450.0 and 0 < h_um <= 2250.0):
        raise AssertionError(f"Macro {w_um}x{h_um} um exceeds Run 3 West core bay [1450x2250] um envelope")

    obs_overlap = _check_lef_pin_obs_zero_overlap(lef)
    if variant == "slot_b":
        ant_diodes = len(re.findall(r"ANTENNADIFFAREA\s+4\.000000\s+LAYER\s+Metal3\s*;", lef))
        if ant_diodes != 17:
            raise AssertionError(f"Expected 17 Metal3 diode-clamped digital pins in Slot B LEF, found {ant_diodes}")
        if "ANTENNAPARTIALMETALSIDEAREA" not in lef:
            raise AssertionError("Slot B LEF missing ANTENNAPARTIALMETALSIDEAREA LAYER Metal3 attributes")

    lef_pins = re.findall(r"^\s*PIN\s+(\S+)", lef, re.M)
    sock_pins = [p["name"] for p in json.loads(sock.read_text())["pins"]]
    if lef_pins != sock_pins:
        raise AssertionError("LEF PIN list differs from klt.socket/1 pin list")

    for required_attr in (
        'time_unit : "1ns";',
        'voltage_unit : "1V";',
        'current_unit : "1mA";',
        'pulling_resistance_unit : "1ohm";',
        'leakage_power_unit : "1uW";',
        "capacitive_load_unit (1, pf);",
        "slew_derate_from_library : 0.5;",
        "slew_lower_threshold_pct_fall : 30;",
        "slew_upper_threshold_pct_rise : 70;",
        "bus (dut_sel)",
    ):
        if required_attr not in lib:
            raise AssertionError(f"Liberty missing required gf180mcu_fd_sc_mcu7t5v0 attribute: {required_attr}")

    lib_pg_pins = re.findall(r"^\s*pg_pin\s*\(\s*(\S+)\s*\)", lib, re.M)
    lib_sig_pins = re.findall(r"^\s*pin\s*\(\s*(\S+)\s*\)", lib, re.M)
    if set(lib_pg_pins) != {"VDD", "VSS"}:
        raise AssertionError(f"Unexpected Liberty pg_pin set: {lib_pg_pins}")
    expected_sig_set = {p for p in lef_pins if p not in {"VDD", "VSS"}}
    if set(lib_sig_pins) != expected_sig_set or len(lib_sig_pins) != len(expected_sig_set):
        raise AssertionError("Liberty signal/bus pin set differs from LEF pin set")

    if "(* blackbox *)" not in ver or "`ifdef USE_POWER_PINS" not in ver or "input [7:0] dut_sel;" not in ver:
        raise AssertionError("Verilog stub missing (* blackbox *), `ifdef USE_POWER_PINS, or input [7:0] dut_sel;")
    if (
        "(* blackbox *)" not in pnl
        or "`ifdef USE_POWER_PINS" in pnl
        or "inout VDD;" not in pnl
        or "inout VSS;" not in pnl
    ):
        raise AssertionError("Powered Verilog (.pnl.v) missing unconditional VDD/VSS ports")

    yosys_status = "skipped (yosys not on PATH)"
    yosys_bin = shutil.which("yosys")
    if yosys_bin is not None:
        for v_file in (v_path, pnl_path):
            y_proc = subprocess.run(
                [
                    yosys_bin,
                    "-q",
                    "-p",
                    f"read_liberty -lib {lib_path}; read_verilog {v_file}; hierarchy -top {generate.MACRO}",
                ],
                capture_output=True,
                text=True,
            )
            if y_proc.returncode != 0:
                raise AssertionError(
                    f"Yosys read_liberty/read_verilog failed on {v_file.name}:\n{y_proc.stdout}\n{y_proc.stderr}"
                )
        yosys_status = "pass (read_liberty + read_verilog on .v and .pnl.v)"

    openroad_status = "skipped"
    openroad_bin = shutil.which("openroad")
    sc_dir = DEFAULT_PDK_GF180D / "libs.ref" / "gf180mcu_fd_sc_mcu7t5v0"
    if openroad_bin is not None and (sc_dir / "lib").exists():
        corner_libs = sorted(
            p
            for p in (sc_dir / "lib").glob("gf180mcu_fd_sc_mcu7t5v0__*.lib")
            if any(v in p.name for v in ("3v00", "3v30", "3v60", "4v50", "5v00", "5v50"))
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td).resolve()
            lef_abs = lef_path.resolve()
            lib_abs = lib_path.resolve()
            top_v = td_path / "sta_pdn_top.v"
            scalar_ports = [p for p in lef_pins if p not in {"VDD", "VSS"} and not p.startswith("dut_sel[")]
            port_conns = ", ".join([".dut_sel(dut_sel)", *(f".{p}({p})" for p in scalar_ports)])
            if variant == "slot_b":
                buf_outs = ("ro3v3_out", "ro6v0_out", "rf_osc_out")
                ext_scalar = [p for p in scalar_ports if p not in buf_outs]
                v_header_ports = ["dut_sel", *ext_scalar, "y_ro3", "y_ro6", "y_rf"]
                port_decls = "\n".join(
                    ["  input [7:0] dut_sel;", *(f"  inout {p};" for p in ext_scalar), "  output y_ro3, y_ro6, y_rf;"]
                )
                wire_decls = "\n".join(
                    ["  wire [7:0] dut_sel;", *(f"  wire {p};" for p in scalar_ports), "  wire y_ro3, y_ro6, y_rf;"]
                )
                buf_insts = (
                    "  gf180mcu_fd_sc_mcu7t5v0__clkbuf_8 u_b1 (.I(ro3v3_out), .Z(y_ro3));\n"
                    "  gf180mcu_fd_sc_mcu7t5v0__clkbuf_8 u_b2 (.I(ro6v0_out), .Z(y_ro6));\n"
                    "  gf180mcu_fd_sc_mcu7t5v0__clkbuf_8 u_b3 (.I(rf_osc_out), .Z(y_rf));\n"
                )
            else:
                v_header_ports = ["dut_sel", *scalar_ports]
                port_decls = "\n".join(["  input [7:0] dut_sel;", *(f"  inout {p};" for p in scalar_ports)])
                wire_decls = "\n".join(["  wire [7:0] dut_sel;", *(f"  wire {p};" for p in scalar_ports)])
                buf_insts = ""
            top_v.write_text(
                f"module sta_pdn_top ({', '.join(v_header_ports)});\n"
                f"{port_decls}\n"
                f"{wire_decls}\n"
                f"  {generate.MACRO} u_rf ({port_conns});\n"
                f"{buf_insts}"
                f"endmodule\n"
            )
            read_libs = "\n".join(f"read_liberty {cl}" for cl in corner_libs)
            define_scenes = "\n".join(
                f"define_scene c{i} -liberty {{{cl} {lib_abs}}}" for i, cl in enumerate(corner_libs)
            )
            orig_x, orig_y = (464800, 482160) if variant == "slot_b" else (500000, 520000)
            place_bufs_tcl = (
                "make_tracks\n"
                "foreach {nm x y} {u_b1 1980000 564000 u_b2 1980000 572000 u_b3 1980000 770000} {\n"
                "  set bi [$block findInst $nm]\n"
                "  $bi setOrigin $x $y\n"
                "  $bi setPlacementStatus PLACED\n"
                "}\n"
                if variant == "slot_b"
                else ""
            )
            dpl_tcl = "detailed_placement\n" if variant == "slot_b" else ""
            ant_cmd = (
                "set_routing_layers -signal Metal2-Metal5\n"
                "place_pins -hor_layers Metal3 -ver_layers Metal2\n"
                "global_route\n"
                "check_antennas\n"
                if variant == "slot_b"
                else ""
            )
            tcl = td_path / "check_sta_pdn.tcl"
            tcl.write_text(
                f"read_lef {sc_dir / 'techlef' / 'gf180mcu_fd_sc_mcu7t5v0__nom.tlef'}\n"
                f"read_lef {sc_dir / 'lef' / 'gf180mcu_fd_sc_mcu7t5v0.lef'}\n"
                f"read_lef {lef_abs}\n"
                f"{read_libs}\n"
                f"read_liberty {lib_abs}\n"
                f'if {{ [info commands define_scene] ne "" }} {{\n'
                f"{define_scenes}\n"
                f"}}\n"
                f"read_verilog {top_v}\n"
                f"link_design sta_pdn_top\n"
                "initialize_floorplan -die_area {0 0 3880 5070} "
                "-core_area {442 442 3438 4628} -site GF018hv5v_mcu_sc7\n"
                f"set block [ord::get_db_block]\n"
                f"set inst [$block findInst u_rf]\n"
                f"$inst setOrigin {orig_x} {orig_y}\n"
                f"$inst setPlacementStatus FIRM\n"
                f"{place_bufs_tcl}"
                f"cut_rows -halo_width_x 6.0 -halo_width_y 6.0\n"
                f"{dpl_tcl}"
                f"add_global_connection -net VDD -pin_pattern {{^VDD$}} -power\n"
                f"add_global_connection -net VSS -pin_pattern {{^VSS$}} -ground\n"
                f"add_global_connection -net VDD -pin_pattern {{^VNW$}} -power\n"
                f"add_global_connection -net VSS -pin_pattern {{^VPW$}} -ground\n"
                f"global_connect\n"
                f"set_voltage_domain -name CORE -power VDD -ground VSS\n"
                f"define_pdn_grid -name stdcell_grid -starts_with POWER -voltage_domain CORE\n"
                "add_pdn_stripe -grid stdcell_grid -layer Metal4 -width 5.0 "
                "-pitch 75.0 -offset 15.0 -spacing 1.0 -starts_with POWER\n"
                "add_pdn_stripe -grid stdcell_grid -layer Metal5 -width 5.0 "
                "-pitch 75.0 -offset 15.0 -spacing 1.0 -starts_with POWER\n"
                f"add_pdn_connect -grid stdcell_grid -layers {{Metal4 Metal5}}\n"
                f"define_pdn_grid -macro -default -name macro -starts_with POWER -halo {{5.0 5.0}}\n"
                f"add_pdn_connect -grid macro -layers {{Metal4 Metal5}}\n"
                f"pdngen\n"
                f"{ant_cmd}"
                f"report_checks\n"
            )
            or_proc = subprocess.run(
                [openroad_bin, "-exit", str(tcl)],
                cwd=str(build_dir.resolve()),
                env={**os.environ, "PDK_ROOT": str(DEFAULT_PDK_GF180D.parent)},
                capture_output=True,
                text=True,
            )
            combined = or_proc.stdout + "\n" + or_proc.stderr
            if or_proc.returncode != 0 or "[ERROR" in combined:
                raise AssertionError(f"OpenROAD multi-corner STA + PDN check failed:\n{combined[-2500:]}")
            if "unit" in combined.lower() and "mismatch" in combined.lower():
                raise AssertionError(f"OpenROAD reported Liberty unit mismatch:\n{combined[-2000:]}")
            if variant == "slot_b" and (
                "Found 0 net violations." not in combined or "Found 0 pin violations." not in combined
            ):
                raise AssertionError(f"OpenROAD check_antennas reported violations on Slot B:\n{combined[-2000:]}")
            ant_note = " + 0 net/pin antenna violations" if variant == "slot_b" else ""
            openroad_status = (
                f"pass ({len(corner_libs)}-corner STA + Metal4/Metal5 pdngen{ant_note} in 3880x5070 um Run-3 die)"
            )

    return {
        "status": rep["status"],
        "size_um": [w_um, h_um],
        "pin_count": len(lef_pins),
        **obs_overlap,
        "liberty_pg_pins": lib_pg_pins,
        "liberty_signal_pins": len(lib_sig_pins),
        "yosys_check": yosys_status,
        "openroad_sta_pdn_check": openroad_status,
    }


def check_foundry_rf_r_lvs(build_dir: Path) -> dict:
    """Verify all 5 `RF-R` unsalicided resistor types (`ppolyf_u`, `ppolyf_u_1k`, `npolyf_u`,
    `nplus_u`, `pplus_u`) against foundry `gf180mcu.lvs` on standalone `build/cells/rf_r_bank.gds`.
    """
    lvs_deck = DEFAULT_PDK_GF180D / "libs.tech" / "klayout" / "tech" / "lvs" / "gf180mcu.lvs"
    klayout_bin = shutil.which("klayout") or (str(MACOS_KLAYOUT_APP) if MACOS_KLAYOUT_APP.exists() else None)
    if not lvs_deck.is_file() or klayout_bin is None:
        return {"status": "skipped", "reason": "GF180MCU-D foundry gf180mcu.lvs deck or klayout binary unavailable"}

    gds = build_dir / "cells" / "rf_r_bank.gds"
    schematic = build_dir / "cells" / "rf_r_bank.spice"

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        deck_txt = lvs_deck.read_text()
        if shutil.which("pmap") is None:
            deck_txt = deck_txt.replace(
                "`pmap #{Process.pid} | tail -1`[10, 40].strip",
                '"#{RBA::Timer.memory_size / 1024}K"',
            )
        deck_txt = deck_txt.replace("%include rule_decks/", f"%include {lvs_deck.parent}/rule_decks/")
        staged_deck = tdp / "gf180mcu_staged.lvs"
        staged_deck.write_text(deck_txt)

        def run_native_lvs(gds_in: Path, sp_in: Path) -> bool:
            rep_db = tdp / "rf_r_bank.lvsdb"
            proc = subprocess.run(
                [
                    klayout_bin,
                    "-b",
                    "-r",
                    str(staged_deck),
                    "-rd",
                    f"input={gds_in}",
                    "-rd",
                    "topcell=rf_r_bank",
                    "-rd",
                    f"schematic={sp_in}",
                    "-rd",
                    f"report={rep_db}",
                    "-rd",
                    "variant=D",
                    "-rd",
                    "metal_top=11K",
                    "-rd",
                    "mim_option=B",
                    "-rd",
                    "poly_res=1k",
                    "-rd",
                    "run_mode=deep",
                ],
                capture_output=True,
                text=True,
            )
            log = proc.stdout + proc.stderr
            if "Netlists match." in log:
                return True
            if "Netlists don't match" in log:
                return False
            raise RuntimeError(f"Foundry gf180mcu.lvs produced no verdict (rc={proc.returncode}):\n{log[-1500:]}")

        if not run_native_lvs(gds, schematic):
            raise AssertionError("Foundry gf180mcu.lvs mismatch on 5-resistor rf_r_bank")

        # Fault control 1 (layout GDS short): bridge `r_np_a` and `r_np_b` on Metal3
        ly_short = db.Layout()
        ly_short.read(str(gds))
        rb_cell = ly_short.cell("rf_r_bank")
        lbls: dict[str, tuple[int, int]] = {}
        for sh in rb_cell.shapes(ly_short.layer(42, 10)).each():
            if sh.is_text():
                lbls[sh.text.string] = (sh.text.x, sh.text.y)
        ax, ay = lbls["r_np_a"]
        bx, by = lbls["r_np_b"]
        rb_cell.shapes(ly_short.layer(42, 0)).insert(
            db.Box(min(ax, bx) - 300, min(ay, by) - 300, max(ax, bx) + 300, max(ay, by) + 300)
        )
        short_gds = tdp / "rf_r_bank_short.gds"
        ly_short.write(str(short_gds))
        if run_native_lvs(short_gds, schematic):
            raise AssertionError("Foundry gf180mcu.lvs failed to detect shorted npolyf_u terminals!")

        # Fault control 2 (parameter mismatch): halve `pplus_u` length `32u -> 16u`
        bad_sp = tdp / "rf_r_bank_bad_len.spice"
        bad_sp.write_text(schematic.read_text().replace("pplus_u l=32u w=6u", "pplus_u l=16u w=6u"))
        if run_native_lvs(gds, bad_sp):
            raise AssertionError("Foundry gf180mcu.lvs failed to detect pplus_u length mismatch!")

    return {
        "status": "match",
        "cell": "rf_r_bank",
        "resistor_types_verified": ["ppolyf_u", "ppolyf_u_1k", "npolyf_u", "nplus_u", "pplus_u"],
        "fault_controls": {
            "npolyf_terminal_short": "mismatch",
            "pplus_length_halved": "mismatch",
        },
    }


def _to_foundry_lvs_spice(spice_txt: str) -> str:
    """Translate X-prefixed MOScap/MIMcap/MOSFET/resistor cards into Foundry gf180mcu.lvs C/M/R syntax."""
    out: list[str] = []
    for raw in spice_txt.splitlines():
        ln = raw.strip()
        m_mim = re.match(r"^X(\S+)\s+(\S+)\s+(\S+)\s+cap_mim_2f0_m4m5_noshield\s+(.*)$", ln)
        if m_mim:
            inst, net_top, net_bot, rest = m_mim.groups()
            out.append(
                f"C{inst} {net_bot} {net_top} cap_mim_2f0fF "
                + rest.replace("c_width=", "W=").replace("c_length=", "L=")
            )
        elif ln.startswith("X") and re.search(r"\bcap_(?:nmos|pmos)\w*\b", ln):
            out.append("C" + ln[1:].replace("c_width=", "W=").replace("c_length=", "L="))
        elif ln.startswith("X") and re.search(r"\b(?:nfet|pfet)_\w+\b", ln):
            out.append("M" + ln[1:])
        elif ln.startswith("X") and re.search(r"\b(?:npolyf_u|nplus_u|pplus_u)\b", ln):
            out.append("R" + ln[1:].replace("r_width=", "W=").replace("r_length=", "L="))
        else:
            out.append(raw)
    return "\n".join(out) + "\n"


def check_foundry_moscap_lvs() -> dict:
    """Verify all 7 Stage-2 MOScap/varactor banks across `def_go_bank`, `rf_lc_v_cal_bank`, and
    `rf_passives_mux_bay` directly against Foundry `gf180mcu.lvs` (plus `LVPWELL`-omission fault control).
    """
    lvs_deck = DEFAULT_PDK_GF180D / "libs.tech" / "klayout" / "tech" / "lvs" / "gf180mcu.lvs"
    klayout_bin = shutil.which("klayout") or (str(MACOS_KLAYOUT_APP) if MACOS_KLAYOUT_APP.exists() else None)
    if not lvs_deck.is_file() or klayout_bin is None:
        return {"status": "skipped", "reason": "GF180MCU-D foundry gf180mcu.lvs deck or klayout binary unavailable"}

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        deck_txt = lvs_deck.read_text()
        if shutil.which("pmap") is None:
            deck_txt = deck_txt.replace(
                "`pmap #{Process.pid} | tail -1`[10, 40].strip",
                '"#{RBA::Timer.memory_size / 1024}K"',
            )
        deck_txt = deck_txt.replace("%include rule_decks/", f"%include {lvs_deck.parent}/rule_decks/")
        staged_deck = tdp / "gf180mcu_moscap_staged.lvs"
        staged_deck.write_text(deck_txt)

        def run_flat_lvs(gds_in: Path, top_name: str, sp_in: Path) -> bool:
            rep_db = tdp / f"{top_name}.lvsdb"
            proc = subprocess.run(
                [
                    klayout_bin,
                    "-b",
                    "-r",
                    str(staged_deck),
                    "-rd",
                    f"input={gds_in}",
                    "-rd",
                    f"topcell={top_name}",
                    "-rd",
                    f"schematic={sp_in}",
                    "-rd",
                    f"report={rep_db}",
                    "-rd",
                    "metal_level=5LM",
                    "-rd",
                    "metal_top=11K",
                    "-rd",
                    "mim_option=B",
                    "-rd",
                    "poly_res=1k",
                    "-rd",
                    "run_mode=flat",
                ],
                capture_output=True,
                text=True,
            )
            log = proc.stdout + proc.stderr
            if "Netlists match." in log:
                return True
            if "Netlists don't match" in log:
                return False
            raise RuntimeError(f"Foundry gf180mcu.lvs on {top_name} gave no verdict:\n{log[-1500:]}")

        ly = db.Layout()
        ly.dbu = 0.001
        shared_sp = [
            prim_mod.build_div2_stage_cell(ly)[2],
            prim_mod.build_div32_cell(ly)[2],
            prim_mod.build_mux2_cell(ly)[2],
            prim_mod.build_inv4_cell(ly)[2],
            prim_mod.build_bank_clk_cell(ly)[2],
        ]
        go_c, go_p, go_s = rf_t_passives.build_def_go_bank(ly)
        vc_c, vc_p, vc_s = rf_lc.build_rf_v_and_lc_cal_bank(ly)
        pm_c, pm_p, pm_s = rf_t_passives.build_rf_passives_mux_bay(ly)

        targets = (
            (go_c, go_p, [go_s]),
            (vc_c, vc_p, [*shared_sp, vc_s]),
            (pm_c, pm_p, [*shared_sp, pm_s]),
        )
        li_lbl = ly.layer(*L_M3_LBL)
        verified_cells: list[str] = []
        go_gds_path: Path | None = None
        go_sp_path: Path | None = None
        for cell_obj, pins_d, sp_blks in targets:
            for k, v in pins_d.items():
                if k != "size_nm" and isinstance(v, tuple) and len(v) == 2:
                    cell_obj.shapes(li_lbl).insert(db.Text(k, db.Trans(v[0], v[1])))
            gds_p = tdp / f"{cell_obj.name}.gds"
            opt = db.SaveLayoutOptions()
            opt.add_cell(cell_obj.cell_index())
            opt.write_context_info = False
            ly.write(str(gds_p), opt)
            sp_p = tdp / f"{cell_obj.name}.spice"
            sp_p.write_text(_to_foundry_lvs_spice("\n".join(generate._dedupe_subckts(sp_blks)) + "\n"))
            if not run_flat_lvs(gds_p, cell_obj.name, sp_p):
                raise AssertionError(f"Foundry gf180mcu.lvs mismatch on MOScap/varactor cell {cell_obj.name}")
            verified_cells.append(cell_obj.name)
            if cell_obj.name == "def_go_bank":
                go_gds_path, go_sp_path = gds_p, sp_p

        assert go_gds_path is not None and go_sp_path is not None
        # Fault control: strip LVPWELL (204/0) from `def_go_bank` -> Foundry gf180mcu.lvs must fail!
        ly_no_lvp = db.Layout()
        ly_no_lvp.read(str(go_gds_path))
        li_lvp = ly_no_lvp.find_layer(204, 0)
        if li_lvp is not None:
            for c_it in ly_no_lvp.each_cell():
                c_it.shapes(li_lvp).clear()
        no_lvp_gds = tdp / "def_go_bank_no_lvpwell.gds"
        ly_no_lvp.write(str(no_lvp_gds))
        if run_flat_lvs(no_lvp_gds, "def_go_bank", go_sp_path):
            raise AssertionError("Foundry gf180mcu.lvs failed to detect missing LVPWELL (204/0) on cap_nmos!")

    return {
        "status": "match",
        "cells_verified": verified_cells,
        "moscap_classes_verified": [
            "cap_nmos_03v3",
            "cap_nmos_06v0",
            "cap_nmos_03v3_b",
            "cap_nmos_06v0_b",
            "cap_pmos_03v3",
        ],
        "fault_controls": {"def_go_missing_lvpwell": "mismatch"},
    }


def check_lvs_and_fault_controls(build_dir: Path, *, variant: str = "slot_a") -> dict:
    is_slot_b = variant == "slot_b"
    gds = build_dir / f"{generate.MACRO}.gds"
    spice = build_dir / f"{generate.MACRO}.spice"
    spice_txt = spice.read_text()
    header = re.search(rf"^\.subckt\s+{generate.MACRO}\s+([^\n]*)", spice_txt, re.M)
    assert header is not None
    pins = header.group(1).split()

    # 1. Direct 5-resistor `rf_char_block.spice` accounting (`2AMLogic/klayout-tools#9403` pattern):
    full_rep = run_klt(
        ["lvs", "-"],
        request=lvs_request(gds, spice, pins, include_9403_map=True, is_slot_b=is_slot_b),
        codes=(0, 3),
    )
    per_class = {
        row["class"].upper(): (row["layout_devices"], row["reference_devices"])
        for row in full_rep["device_parameter_coverage"]
    }
    declared_problems = [
        f"{cls}: layout={lay}, ref={ref}"
        for cls, (lay, ref) in per_class.items()
        if cls not in KLT_UNDECLARED_CLASSES and not (lay == ref and lay > 0)
    ]
    if declared_problems:
        raise AssertionError(f"klt lvs declared device classes mismatch: {declared_problems}")
    undeclared_present = sorted(cls for cls in KLT_UNDECLARED_CLASSES if per_class.get(cls) == (0, 1))
    if undeclared_present != sorted(KLT_UNDECLARED_CLASSES):
        raise AssertionError(f"Unexpected #9403 undeclared class counts: {per_class}")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        # 2. Strict graph-isomorphism `klt lvs` (`status == "match"`, `error_count == 0`) on `#9403`-projected netlist:
        proj_spice = td_path / "rf_char_block_klt9403_proj.spice"
        proj_txt = re.sub(r"^(Xr_(?:npoly|nplus|pplus)\b.*)$", r"* #9403: \1", spice_txt, flags=re.M)
        proj_spice.write_text(proj_txt)

        clean = run_klt(["lvs", "-"], request=lvs_request(gds, proj_spice, pins, is_slot_b=is_slot_b), codes=(0,))
        if clean["status"] != "match" or clean["error_count"] != 0:
            raise AssertionError(f"LVS failed: status={clean['status']}, errors={clean['error_count']}")
        exp_nets = SLOT_B_EXPECTED_LVS_NETS if is_slot_b else EXPECTED_LVS_NETS
        exp_devs = SLOT_B_EXPECTED_LVS_DEVICES if is_slot_b else EXPECTED_LVS_DEVICES
        for k, expected in (
            ("nets", exp_nets),
            ("devices", exp_devs),
            ("pins", EXPECTED_LVS_PINS),
        ):
            if set(clean["counts"][k].values()) != {expected}:
                raise AssertionError(f"Unexpected LVS {k} count: {clean['counts'][k]} != {expected}")

        # Fault control 1: bridge Comb A and Comb B teeth inside `def_mc_m3` -> must fail LVS!
        ly_short = db.Layout()
        ly_short.read(str(gds))
        mc3 = ly_short.cell("def_mc_m3")
        mc3.shapes(ly_short.layer(42, 0)).insert(db.Box(12_000, 12_000, 13_000, 14_000))
        short_gds = td_path / "short.gds"
        ly_short.write(str(short_gds))
        short_rep = run_klt(
            ["lvs", "-"], request=lvs_request(short_gds, proj_spice, pins, is_slot_b=is_slot_b), codes=(3,)
        )
        if short_rep["status"] != "mismatch" or short_rep["error_count"] == 0:
            raise AssertionError("Comb-short fault control escaped LVS!")

        # Fault control 2: cut a 1 um gap in `def_ms_m5` Metal5 serpentine -> must fail LVS!
        ly_open = db.Layout()
        ly_open.read(str(gds))
        ms5 = ly_open.cell("def_ms_m5")
        cut_box = db.Box(25_000, 8_000, 26_000, 8_440)
        for lyr in ((81, 0), (110, 15)):
            sh = ms5.shapes(ly_open.layer(*lyr))
            rem = db.Region(sh) - db.Region(cut_box)
            sh.clear()
            sh.insert(rem)
        open_gds = td_path / "open.gds"
        ly_open.write(str(open_gds))
        open_rep = run_klt(
            ["lvs", "-"], request=lvs_request(open_gds, proj_spice, pins, is_slot_b=is_slot_b), codes=(3,)
        )
        if open_rep["status"] != "mismatch" or open_rep["error_count"] == 0:
            raise AssertionError("Serpentine-open fault control escaped LVS!")

        # Fault control 3: halve `RF-TL` 1,000 um meander length (`1000u -> 500u`) -> must fail parameter LVS!
        bad_tl_spice = td_path / "bad_tl_len.spice"
        bad_tl_spice.write_text(proj_txt.replace("tm11k l=1000u w=2u", "tm11k l=500u w=2u", 1))
        tl_len_rep = run_klt(
            ["lvs", "-"], request=lvs_request(gds, bad_tl_spice, pins, is_slot_b=is_slot_b), codes=(3,)
        )
        if tl_len_rep["status"] != "mismatch" or tl_len_rep["error_count"] == 0:
            raise AssertionError("RF-TL 1000u meander length fault control escaped LVS!")

    return {
        "status": clean["status"],
        "counts": clean["counts"],
        "full_5res_accounting": {
            "blocked_by": "2AMLogic/klayout-tools#9403",
            "undeclared_classes": undeclared_present,
            "declared_classes_matched": len(per_class) - len(undeclared_present),
        },
        "fault_controls": {
            "comb_m3_short": short_rep["status"],
            "serpentine_m5_open": open_rep["status"],
            "tl_meander_length_halved": tl_len_rep["status"],
        },
    }


def check_rtl_compile(build_dir: Path) -> str:
    iverilog = shutil.which("iverilog")
    if not iverilog:
        return "skipped (iverilog not on PATH)"
    with tempfile.TemporaryDirectory() as td:
        for idx, stub in enumerate((f"{generate.MACRO}.v", f"{generate.MACRO}.pnl.v")):
            out_vvp = Path(td) / f"check_{idx}.vvp"
            subprocess.run(
                [
                    iverilog,
                    "-g2012",
                    "-Wall",
                    "-D",
                    "USE_POWER_PINS",
                    "-o",
                    str(out_vvp),
                    str(ROOT / "rtl" / "rf_sel_reg.sv"),
                    str(build_dir / stub),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
    return "pass (iverilog -g2012 -Wall -DUSE_POWER_PINS on .v and .pnl.v)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=None)
    parser.add_argument(
        "--variant",
        choices=("slot_a", "slot_b", "slot-a", "slot-b"),
        default="slot_a",
        help="Macro variant to verify: 'slot_a' (default) or 'slot_b'",
    )
    parser.add_argument(
        "--profile",
        choices=("slot_a", "slot_b", "slot-a", "slot-b"),
        default=None,
        help="Alias for --variant",
    )
    args = parser.parse_args()
    variant = generate.normalize_variant(args.variant, args.profile)
    build_dir = args.build if args.build is not None else (HERE / ("build_slot_b" if variant == "slot_b" else "build"))
    exp_cells = SLOT_B_EXPECTED_STANDALONE_CELLS if variant == "slot_b" else EXPECTED_STANDALONE_CELLS

    toolchain_res = {
        **check_klt_capabilities(KLT),
        "klayout_python_version": importlib.metadata.version("klayout"),
        "klt_version": re.sub(r"^klt\s+", "", klt_version()),
        # informative only: changes whenever the klt environment is rebuilt, never asserted on.
        "python_version": sys.version.split()[0],
    }
    gds_sha = check_determinism(build_dir, variant=variant)
    fill_order_res = check_fill_order_independence()
    manifest = json.loads((build_dir / "manifest.json").read_text())
    cob_res = check_cob_and_pdn_corridors(build_dir, manifest["standalone_cells"])
    precheck_res = check_precheck_dummy_merge_and_dcf1a(build_dir, variant=variant)
    drc_res = check_drc(build_dir, manifest["standalone_cells"], variant=variant)
    native_drc_res = check_native_open_pdks_klayout_drc(build_dir, variant=variant)
    density_res = check_density_bounds(manifest, variant=variant)
    sock_res = check_socket_lef_and_liberty(build_dir, variant=variant)
    foundry_r_lvs_res = check_foundry_rf_r_lvs(build_dir)
    foundry_moscap_lvs_res = check_foundry_moscap_lvs()
    lvs_res = check_lvs_and_fault_controls(build_dir, variant=variant)
    rtl_res = check_rtl_compile(build_dir)

    report = {
        "macro": generate.MACRO,
        "version": manifest["version"],
        **({"variant": "slot_b"} if variant == "slot_b" else {}),
        "toolchain": toolchain_res,
        "deterministic_gds_sha256": gds_sha,
        "density_fill_order_independence": fill_order_res,
        "cob_passivation_check": cob_res,
        **({"precheck_dummy_merge_and_dcf1a": precheck_res} if variant == "slot_b" else {}),
        "drc": drc_res,
        "native_open_pdks_klayout_drc": native_drc_res,
        "density_pct": density_res,
        "socket_lef_and_liberty": sock_res,
        "foundry_rf_r_lvs": foundry_r_lvs_res,
        "foundry_moscap_lvs": foundry_moscap_lvs_res,
        "lvs": lvs_res,
        "rtl_compile": rtl_res,
    }
    report_path = build_dir / "verification_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"ALL VERIFICATION CHECKS PASSED ({variant}):")
    print(f"  - Deterministic GDS SHA-256: {gds_sha}")
    print(f"  - Fill Region-order independence: {fill_order_res}")
    print(f"  - COB passivation, LDMOS absence, PR_bndry & PDN corridor check: {cob_res}")
    print(
        f"  - DRC (`klt drc --deck gf180mcu`): top={drc_res['top']['status']} (0 violations), "
        f"standalone_cells={len(drc_res['cells'])}/{exp_cells} clean (0 violations)"
    )
    print(f"  - Unwaived native open_pdks KLayout DRC+Antenna+Density: {native_drc_res}")
    print(f"  - Foundry density window: {density_res}")
    print(f"  - Socket, LEF, Liberty (.lib), .v & .pnl.v check: {sock_res}")
    print(f"  - Foundry gf180mcu.lvs 5-resistor rf_r_bank check: {foundry_r_lvs_res}")
    print(f"  - Foundry gf180mcu.lvs 7-bank MOScap/varactor check: {foundry_moscap_lvs_res}")
    print(
        f"  - LVS (`klt lvs --deck gf180mcu`, 11K, compare_mos_flavour=True): "
        f"{lvs_res['status']} ({lvs_res['counts']}, fault_controls={lvs_res['fault_controls']})"
    )
    print(f"  - RTL compile: {rtl_res}")


if __name__ == "__main__":
    main()
