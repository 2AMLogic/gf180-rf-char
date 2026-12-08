#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""End-to-end physical, Liberty/STA/PDN, and netlist verification suite for `rf_char_block` v2.

Verifies:
  1. Byte-for-byte deterministic GDSII, SPICE, LEF, Liberty (.lib), socket JSON, `.v`, and `.pnl.v` generation.
  2. Zero `37/*` (`Pad` / passivation opening) shapes across `rf_char_block.gds` and all 16 standalone cells
     (`--cob` safe), plus zero `Metal5` (`81/0`, `81/4`) shapes in West/East PDN corridors (`x < 42 um`, `x > 1,358 um`).
  3. `klt drc --deck gf180mcu` == 0 violations across all 16 standalone structure cells AND `rf_char_block`,
     plus native `open_pdks` KLayout DRC + Antenna + Density (`decks=all,-cup`, `deep`) == 0 violations
     when KLayout + local GF180MCU-D PDK are available.
  4. GF180D foundry density window checks (`DCF.1b/1d`, `PL.8`, `M1.4..M5.4`, `MT.3`) on `rf_char_block`.
  5. `klt socket-check` == pass (`0` pin/outline errors) and LEF / Liberty (`.lib`) / `.v` / `.pnl.v` 1:1 pin parity.
  6. Yosys (`read_liberty` + `read_verilog` on `.v` and `.pnl.v`) and OpenROAD 10-corner `gf180mcu_fd_sc_mcu7t5v0`
     STA + `pdngen` macro power-strap connection (`Metal4`/`Metal5` `75 um` pitch in a `3,880 x 5,070 um` Run-3
     floorplan with `rf_char_block` at `(500, 520) um`) when `yosys`/`openroad` are available.
  7. `klt lvs` (`--deck gf180mcu`, `metal_top=11K`, `compare_mos_flavour=True`, `anchor_top_level_pins=True`)
     == `match` (`1,410/1,410` nets, `4,831/4,831` devices, `83/83` pins, `0` errors) + open/short fault controls.
  8. RTL compile check (`iverilog -g2012`) on `rtl/rf_sel_reg.sv` + `build/rf_char_block.v` and `.pnl.v`.
"""

from __future__ import annotations

import argparse
import hashlib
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
from layout.toolchain_pin import check_klt_capabilities  # noqa: E402, I001

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
MACOS_KLAYOUT_APP = Path("/Applications/KLayout/klayout.app/Contents/MacOS/klayout")
DEFAULT_PDK_GF180D = (
    Path(os.environ["GF180MCUD_PDK"])
    if "GF180MCUD_PDK" in os.environ
    else (Path.home() / ".ciel" / "gf180mcuD")
).resolve()

EXPECTED_LVS_DEVICES = 4831
EXPECTED_LVS_NETS = 1410
EXPECTED_LVS_PINS = 83
EXPECTED_STANDALONE_CELLS = 16


def run_klt(args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)) -> dict:
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        input=json.dumps(request) if request is not None else None,
        text=True,
        capture_output=True,
    )
    if proc.returncode not in codes:
        raise RuntimeError(
            f"klt {args} exited {proc.returncode} (expected {codes}):\n"
            f"STDOUT: {proc.stdout[-1200:]}\nSTDERR: {proc.stderr[-800:]}"
        )
    return json.loads(proc.stdout)


def lvs_request(gds: Path, spice: Path, pins: list[str]) -> dict:
    return {
        "layout": {
            "file": str(gds),
            "top": generate.MACRO,
            "deck": "gf180mcu",
            "deck_options": {"metal_top": "11K"},
            "declared_pins": pins,
        },
        "reference": {
            "netlist": str(spice),
            "top": generate.MACRO,
            "form": "subckt-call",
            "deck": "gf180mcu",
        },
        "options": {
            "flatten_layout": True,
            "flatten_reference": True,
            "combine_devices": False,
            "anchor_top_level_pins": True,
            "compare_mos_flavour": True,
            "compare_parameters": {
                "nfet": ["L", "W"],
                "nfet__06v0": ["L", "W"],
                "nfet__06v0_nvt": ["L", "W"],
                "nfet__10v0_asym_n": ["L", "W"],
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
                "cap_pmos_03v3_b": ["A", "P"],
            },
        },
    }


def check_determinism(build_dir: Path) -> str:
    manifest_a = generate.build_macro(build_dir)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        manifest_b = generate.build_macro(td_path)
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


def check_cob_and_pdn_corridors(build_dir: Path, cell_names: list[str]) -> dict:
    """Assert zero `37/*` passivation shapes across top + subcells and zero `Metal5` in West/East PDN corridors."""
    top_gds = build_dir / f"{generate.MACRO}.gds"
    checked = [top_gds, *(build_dir / "cells" / f"{c}.gds" for c in cell_names)]
    for gds_path in checked:
        ly = db.Layout()
        ly.read(str(gds_path))
        for li in ly.layer_indices():
            info = ly.get_info(li)
            if info.layer == 37:
                total = sum(cell.shapes(li).size() for cell in ly.each_cell())
                if total != 0:
                    raise AssertionError(
                        f"{gds_path.name} contains {total} passivation shapes on 37/{info.datatype} (breaks --cob)"
                    )

    ly_top = db.Layout()
    ly_top.read(str(top_gds))
    top_cell = ly_top.cell(generate.MACRO)
    bb = top_cell.bbox()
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
        "m5_pdn_corridor_shapes": 0,
        "files_checked": len(checked),
    }


def check_drc(build_dir: Path, cell_names: list[str]) -> dict:
    if len(cell_names) != EXPECTED_STANDALONE_CELLS:
        raise AssertionError(f"Expected {EXPECTED_STANDALONE_CELLS} standalone cells, got {len(cell_names)}")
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


def check_native_open_pdks_klayout_drc(build_dir: Path) -> dict:
    """Run native `open_pdks` KLayout DRC + Antenna + Density (`decks=all,-cup`, `deep`) when available."""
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

        # Stock `open_pdks 90e033b` (`wafer-space/gf180mcu-precheck`) fixes the 4 older `f6eeac7`
        # false positives on `nfet_10v0_asym` (`DF.6_MV`, `PL.4_MV`, `MDN.5c`, `MDN.10c`).
        f6eeac7_ldnmos_cats = {"'DF.6_MV'", "'PL.4_MV'", "'MDN.5c'", "'MDN.10c'", "DF.6_MV", "PL.4_MV", "MDN.5c", "MDN.10c"}
        unexpected: list[str] = []
        waived_f6eeac7 = 0
        for it in items:
            cat = (it.findtext("category") or "?").strip()
            cell = (it.findtext("cell") or "?").strip()
            if "f6eeac7" in sources_txt and cat in f6eeac7_ldnmos_cats and (
                cell.startswith("unit_ldnmos_") or cell == "rf_t_bay"
            ):
                waived_f6eeac7 += 1
            else:
                unexpected.append(f"{cat}@{cell}")

        if unexpected:
            raise AssertionError(
                f"Native open_pdks KLayout DRC+Antenna+Density reported {len(unexpected)} violations: "
                f"{sorted(set(unexpected))}"
            )
        return {
            "status": "clean",
            "violations": 0,
            "f6eeac7_legacy_ldnmos_false_positives_filtered": waived_f6eeac7,
            "decks": "all,-cup",
            "variant": "gf180mcuD",
            "run_mode": "deep",
            "pdk_sources": sources_txt,
        }


def check_density_bounds(manifest: dict) -> dict:
    pct = manifest["density_fill"]["density_pct"]
    bounds = {
        "COMP": (25.0, 70.0),
        "Poly2": (14.0, 70.0),
        "Metal1": (30.0, 70.0),
        "Metal2": (30.0, 70.0),
        "Metal3": (30.0, 70.0),
        "Metal4": (30.0, 70.0),
        "Metal5": (30.0, 70.0),
    }
    for layer, (lo, hi) in bounds.items():
        val = pct[layer]
        if not (lo <= val <= hi):
            raise AssertionError(f"Density out of foundry [{lo}, {hi}]% window on {layer}: {val}%")
    return pct


def check_socket_lef_and_liberty(build_dir: Path) -> dict:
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
    if not (0 < w_um <= 1450.0 and 0 < h_um <= 2250.0):
        raise AssertionError(f"Macro {w_um}x{h_um} um exceeds Run 3 West core bay [1450x2250] um envelope")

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
    if "(* blackbox *)" not in pnl or "`ifdef USE_POWER_PINS" in pnl or "inout VDD;" not in pnl or "inout VSS;" not in pnl:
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
            v_header_ports = ["dut_sel", *scalar_ports]
            port_conns = ", ".join([".dut_sel(dut_sel)", *(f".{p}({p})" for p in scalar_ports)])
            port_decls = "\n".join(["  input [7:0] dut_sel;", *(f"  inout {p};" for p in scalar_ports)])
            wire_decls = "\n".join(["  wire [7:0] dut_sel;", *(f"  wire {p};" for p in scalar_ports)])
            top_v.write_text(
                f"module sta_pdn_top ({', '.join(v_header_ports)});\n"
                f"{port_decls}\n"
                f"{wire_decls}\n"
                f"  {generate.MACRO} u_rf ({port_conns});\n"
                f"endmodule\n"
            )
            read_libs = "\n".join(f"read_liberty {cl}" for cl in corner_libs)
            define_scenes = "\n".join(
                f"define_scene c{i} -liberty {{{cl} {lib_abs}}}" for i, cl in enumerate(corner_libs)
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
                f"initialize_floorplan -die_area {{0 0 3880 5070}} -core_area {{442 442 3438 4628}} -site GF018hv5v_mcu_sc7\n"
                f"set block [ord::get_db_block]\n"
                f"set inst [$block findInst u_rf]\n"
                f"$inst setOrigin 500000 520000\n"
                f"$inst setPlacementStatus FIRM\n"
                f"cut_rows -halo_width_x 6.0 -halo_width_y 6.0\n"
                f"add_global_connection -net VDD -pin_pattern {{^VDD$}} -power\n"
                f"add_global_connection -net VSS -pin_pattern {{^VSS$}} -ground\n"
                f"global_connect\n"
                f"set_voltage_domain -name CORE -power VDD -ground VSS\n"
                f"define_pdn_grid -name stdcell_grid -starts_with POWER -voltage_domain CORE\n"
                f"add_pdn_stripe -grid stdcell_grid -layer Metal4 -width 5.0 -pitch 75.0 -offset 15.0 -spacing 1.0 -starts_with POWER\n"
                f"add_pdn_stripe -grid stdcell_grid -layer Metal5 -width 5.0 -pitch 75.0 -offset 15.0 -spacing 1.0 -starts_with POWER\n"
                f"add_pdn_connect -grid stdcell_grid -layers {{Metal4 Metal5}}\n"
                f"define_pdn_grid -macro -default -name macro -starts_with POWER -halo {{5.0 5.0}}\n"
                f"add_pdn_connect -grid macro -layers {{Metal4 Metal5}}\n"
                f"pdngen\n"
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
            openroad_status = f"pass ({len(corner_libs)}-corner STA + Metal4/Metal5 pdngen in 3880x5070 um Run-3 die)"

    return {
        "status": rep["status"],
        "size_um": [w_um, h_um],
        "pin_count": len(lef_pins),
        "liberty_pg_pins": lib_pg_pins,
        "liberty_signal_pins": len(lib_sig_pins),
        "yosys_check": yosys_status,
        "openroad_sta_pdn_check": openroad_status,
    }


def check_lvs_and_fault_controls(build_dir: Path) -> dict:
    gds = build_dir / f"{generate.MACRO}.gds"
    spice = build_dir / f"{generate.MACRO}.spice"
    header = re.search(rf"^\.subckt\s+{generate.MACRO}\s+([^\n]*)", spice.read_text(), re.M)
    assert header is not None
    pins = header.group(1).split()

    clean = run_klt(["lvs", "-"], request=lvs_request(gds, spice, pins), codes=(0,))
    if clean["status"] != "match" or clean["error_count"] != 0:
        raise AssertionError(f"LVS failed: status={clean['status']}, errors={clean['error_count']}")
    for k, expected in (
        ("nets", EXPECTED_LVS_NETS),
        ("devices", EXPECTED_LVS_DEVICES),
        ("pins", EXPECTED_LVS_PINS),
    ):
        if set(clean["counts"][k].values()) != {expected}:
            raise AssertionError(f"Unexpected LVS {k} count: {clean['counts'][k]} != {expected}")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        # Fault control 1: bridge Comb A and Comb B teeth inside `def_mc_m3` -> must fail LVS!
        ly_short = db.Layout()
        ly_short.read(str(gds))
        mc3 = ly_short.cell("def_mc_m3")
        mc3.shapes(ly_short.layer(42, 0)).insert(db.Box(12_000, 12_000, 13_000, 14_000))
        short_gds = td_path / "short.gds"
        ly_short.write(str(short_gds))
        short_rep = run_klt(["lvs", "-"], request=lvs_request(short_gds, spice, pins), codes=(3,))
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
        open_rep = run_klt(["lvs", "-"], request=lvs_request(open_gds, spice, pins), codes=(3,))
        if open_rep["status"] != "mismatch" or open_rep["error_count"] == 0:
            raise AssertionError("Serpentine-open fault control escaped LVS!")

    return {
        "status": clean["status"],
        "counts": clean["counts"],
        "fault_controls": {
            "comb_m3_short": short_rep["status"],
            "serpentine_m5_open": open_rep["status"],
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
    parser.add_argument("--build", type=Path, default=HERE / "build")
    args = parser.parse_args()

    toolchain_res = check_klt_capabilities(KLT)
    gds_sha = check_determinism(args.build)
    manifest = json.loads((args.build / "manifest.json").read_text())
    cob_res = check_cob_and_pdn_corridors(args.build, manifest["standalone_cells"])
    drc_res = check_drc(args.build, manifest["standalone_cells"])
    native_drc_res = check_native_open_pdks_klayout_drc(args.build)
    density_res = check_density_bounds(manifest)
    sock_res = check_socket_lef_and_liberty(args.build)
    lvs_res = check_lvs_and_fault_controls(args.build)
    rtl_res = check_rtl_compile(args.build)

    report = {
        "macro": generate.MACRO,
        "version": manifest["version"],
        "toolchain": toolchain_res,
        "deterministic_gds_sha256": gds_sha,
        "cob_passivation_check": cob_res,
        "drc": drc_res,
        "native_open_pdks_klayout_drc": native_drc_res,
        "density_pct": density_res,
        "socket_lef_and_liberty": sock_res,
        "lvs": lvs_res,
        "rtl_compile": rtl_res,
    }
    report_path = args.build / "verification_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print("ALL VERIFICATION CHECKS PASSED:")
    print(f"  - Deterministic GDS SHA-256: {gds_sha}")
    print(f"  - COB passivation & PDN corridor check: {cob_res}")
    print(
        f"  - DRC (`klt drc --deck gf180mcu`): top={drc_res['top']['status']} (0 violations), "
        f"standalone_cells={len(drc_res['cells'])}/{EXPECTED_STANDALONE_CELLS} clean (0 violations)"
    )
    print(f"  - Native open_pdks KLayout DRC+Antenna+Density: {native_drc_res}")
    print(f"  - Foundry density window: {density_res}")
    print(f"  - Socket, LEF, Liberty (.lib), .v & .pnl.v check: {sock_res}")
    print(
        f"  - LVS (`klt lvs --deck gf180mcu`, 11K, compare_mos_flavour=True): "
        f"{lvs_res['status']} ({lvs_res['counts']}, fault_controls={lvs_res['fault_controls']})"
    )
    print(f"  - RTL compile: {rtl_res}")


if __name__ == "__main__":
    main()
