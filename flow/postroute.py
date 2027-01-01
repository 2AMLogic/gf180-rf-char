# SPDX-License-Identifier: Apache-2.0
"""Reproduce or audit rf_sel_reg's OpenRCX, OpenSTA and timed gate evidence."""

import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

OUT = Path("flow/postroute")
BUILD = Path("flow/build")
ROUTE = Path("flow/par/rf_sel_reg/rf_sel_reg")
BENCH = Path("verification/tb_rf_sel_reg.sv")
LIB = "gf180mcu_fd_sc_mcu9t5v0"
PDK = Path(os.environ.get("PDK_ROOT", Path.home() / ".ciel")).resolve() / "gf180mcuD"
SC = PDK / "libs.ref" / LIB
TT = "tt_025C_1v80"
CORNERS = (TT, "ss_125C_1v62", "ss_n40C_1v62", "ff_125C_1v98", "ff_n40C_1v98")
OPENROAD = "26Q4-5157-gb9ea992711"
FAIL = "FAIL: miso_oe: miso_oe must release combinationally when CS_N_RF rises"
PASS = "PASS: tb_rf_sel_reg verified"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def openroad(corner):
    run = subprocess.run(
        ["openroad", "-no_init", "-threads", "1", "-exit", "flow/postroute.tcl"],
        env={**os.environ, "RF_CORNER": corner},
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    require(run.returncode == 0, run.stdout)
    log = run.stdout.expandtabs().replace(str(PDK.parent), "$PDK_ROOT")
    (OUT / f"{corner}.rpt").write_text(
        "\n".join(line.rstrip() for line in log.splitlines()).rstrip() + "\n"
    )


def extract():
    openroad("extract")
    spef = (BUILD / "rf_sel_reg.spef").read_bytes()
    spef = re.sub(rb"(?m)^\*DATE .*", b'*DATE ""', spef)
    (OUT / "nom.spef.gz").write_bytes(gzip.compress(spef, mtime=0))
    for corner in CORNERS:
        openroad(corner)


def simulation_sources():
    # Icarus cannot annotate INTERCONNECT through these nine continuous
    # assignments. Collapse just the exact 1:1 aliases, including feedback.
    netlist = ROUTE.with_suffix(".v").read_text()
    aliases = "".join(f" assign dut_sel_o[{i}] = dut_sel_q[{i}];\n" for i in range(8))
    aliases += " assign miso_o = miso_q;\n"
    for part in (aliases, " wire miso_q;\n", " wire [7:0] dut_sel_q;\n"):
        require(netlist.count(part) == 1, f"unexpected output aliases: {part}")
        netlist = netlist.replace(part, "")
    netlist = re.sub(r"\bdut_sel_q\b", "dut_sel_o", netlist)
    netlist = re.sub(r"\bmiso_q\b", "miso_o", netlist)

    # Icarus discards edge-sensitive ifnone paths. These two have no
    # conditional alternatives for S, so the fallback always applies.
    cells = (SC / "verilog" / f"{LIB}.v").read_text()
    start = cells.index(f"module {LIB}__mux2_1(")
    end = cells.index("endmodule", start)
    mux = cells[start:end]
    for edge in ("posedge", "negedge"):
        path = f"// comb arc {edge} S --> (Z:S)"
        require(mux.count("ifnone\n\t" + path) == 1, f"unexpected mux model: {path}")
        mux = mux.replace("ifnone\n\t" + path, path)
    return netlist, cells[:start] + mux + cells[end:]


def request(sdf):
    # Compile the bench first so the GF180 models inherit its 1ns/1ps.
    return {
        "engine": "icarus",
        "hdl_toplevel": "rf_sel_reg",
        "sources": [
            str(BENCH),
            "flow/build/rf_sel_reg.v",
            "flow/build/primitives.v",
            "flow/build/cells.v",
        ],
        "testbench": {
            "verilog_top": "tb_rf_sel_reg",
            "dut_instance": "tb_rf_sel_reg.dut",
            "pass_marker": PASS,
            "fail_marker": "FAIL:",
        },
        "options": {
            "defines": {"RF_SEL_SDF_PROBE": "1"},
            "sdf": {"file": str(sdf), "corner": "max"},
        },
    }


def release_arc(sdf):
    # Output-fall triple on the direct spi_cs_n -> miso_oe NOR input.
    (arc,) = re.finditer(
        r"\(INSTANCE _165_\)\s+\(DELAY\s+\(ABSOLUTE\s+\(IOPATH A1 [^\n]+"
        r"\s+\(IOPATH A2 ZN \([^)]+\) \(([^)]+)\)",
        sdf,
    )
    return arc


def plant_fault():
    text = (OUT / f"{TT}.sdf").read_text()
    arc = release_arc(text)
    return text[: arc.start(1)] + "2:2:2" + text[arc.end(1) :]


def simulate(check_only):
    netlist, cells = simulation_sources()
    (BUILD / "rf_sel_reg.v").write_text(netlist)
    (BUILD / "cells.v").write_text(cells)
    # Keep the source path ordering in klt's combined digest independent of PDK_ROOT.
    shutil.copyfile(SC / "verilog/primitives.v", BUILD / "primitives.v")
    (BUILD / "fault.sdf").write_text(plant_fault())
    excerpts = []
    for name in (*CORNERS, "fault"):
        fault = name == "fault"
        sdf = (BUILD if fault else OUT) / f"{name}.sdf"
        report = OUT / f"{name}.fv.json"
        work = BUILD / name
        args = ["--check", report] if check_only else ["-o", work]
        run = subprocess.run(
            ["klt", "functional-verification", "-", "--format", "json", *args],
            input=json.dumps(request(sdf)),
            text=True,
            stdout=subprocess.PIPE,
            check=False,
        )
        if check_only:
            require(run.returncode == 0 and json.loads(run.stdout)["status"] == "match", run.stdout)
            continue
        require(run.returncode == (3 if fault else 0), run.stdout)
        report.write_text(run.stdout)
        log = (work / "test_icarus.log").read_text()
        markers = ("Clock wire", "MISO release", "PASS:", "FAIL:")
        lines = [s for s in log.splitlines() if s.startswith(markers)]
        excerpts.extend([name, *lines])
    if not check_only:
        (OUT / "simulation.rpt").write_text("\n".join(excerpts) + "\n")


def timing(corner):
    text = (OUT / f"{corner}.rpt").read_text()
    require(text.startswith("OpenROAD " + OPENROAD), corner)
    require("Registers on clk: 50\ncheck_setup: 1\n" in text, f"{corner}: constraints")
    loads = [f"clkload{i}/ZN" for i in range(3)]
    require(
        "Found 3 unannotated drivers.\n "
        + "\n ".join(loads)
        + "\nFound 0 partially unannotated drivers."
        in text,
        f"{corner}: SPEF coverage",
    )
    unconstrained, violations = text.split("Unconstrained paths\n")[1].split("Violations\n")
    require(
        sorted(re.findall(r"(?m)^clk \(input\)\s+(\S+)", unconstrained)) == loads
        and len(unconstrained.strip().splitlines()) == 5,
        f"{corner}: unconstrained paths",
    )
    require(
        "min capacitance" in violations
        and sorted(line.split()[0] for line in violations.splitlines() if "(VIOLATED)" in line)
        == loads,
        f"{corner}: unexpected violations",
    )
    slacks = dict(
        re.findall(r"Path Group: clk\nPath Type: (\w+).*?([\d.-]+) +slack \(MET\)", text, re.DOTALL)
    )
    reg = text.split("Register to register setup\n")[1].splitlines()[2]
    period = round(40 - float(reg.split()[-1]), 6)
    power = next(line for line in text.splitlines() if line.startswith("Total "))
    return {
        "clk_setup_ns": float(slacks["max"]),
        "clk_hold_ns": float(slacks["min"]),
        "register_period_ns": period,
        "fmax_mhz": round(1000 / period, 6),
        "cell_area_um2": float(text.split("LEF area (um^2): ")[1].splitlines()[0]),
        "power_w": float(power.split()[4]),
    }


def verify_simulation(name, lines, sources):
    fault = name == "fault"
    sdf = plant_fault() if fault else (OUT / f"{name}.sdf").read_text()
    report = json.loads((OUT / f"{name}.fv.json").read_text())
    env = report["environment"]
    pin = json.loads(Path("layout/toolchain.json").read_text())["klt_last_verified_commit"]
    require(
        report["provenance"]["klt_git_commit"] == pin and env["engine_version"] == "13.0",
        f"{name}: klt or Icarus version",
    )
    annotation = env["sdf"]
    sha = digest(sdf.encode())
    require(
        annotation
        and annotation["annotated"] is True
        and annotation["entries"] == "all"
        and annotation["corner"] == "max"
        and annotation["time_unit"] == "1ns"
        and annotation["file"]["sha256"] == "sha256:" + sha
        and report["provenance"]["sdf_sha256"] == sha,
        f"{name}: SDF binding",
    )
    require([s["sha256"] for s in env["sources"]] == sources, f"{name}: simulation inputs")
    # Only unsupported compound conditions (each has a plain IOPATH)
    # and timing checks may be omitted. Never accept lost net delays.
    drops = {key: value["count"] for key, value in annotation["dropped"].items()}
    require(
        drops == {"iopath_cond_expression": 519, "timingcheck": 50}
        and sdf.count("(INTERCONNECT ") == 545
        and sdf.count("\n    (IOPATH ") == 493,
        f"{name}: annotation coverage",
    )
    for cell in sdf.split("\n (CELL\n")[1:]:
        plain = set(re.findall(r"\n    \(IOPATH (\w+ \w+)", cell))
        conditional = set(re.findall(r"\n     \(IOPATH (\w+ \w+)", cell))
        require(conditional <= plain, f"{name}: no unconditional arc for {conditional - plain}")
    (wire,) = re.findall(r"INTERCONNECT clkbuf_0_clk/Z clkbuf_2_0__f_clk/I \(([^)]+)\)", sdf)
    wire_ps = int(float(wire.split(":")[2]) * 1000 + 0.5)
    require(
        wire_ps > 0 and lines and lines[0] == f"Clock wire (ps): {wire_ps}",
        f"{name}: missing clock net delay",
    )
    if fault:
        require(
            report["status"] == "fail"
            and report["failed_count"] == 1
            and lines[1:] == [FAIL]
            and report["tests"][0]["error_type"] == "VerilogBenchFailure",
            "fault escaped",
        )
        return
    require(
        report["status"] == "pass"
        and report["passed_count"] == 1
        and len(lines) == 3
        and lines[2].startswith(PASS),
        f"{name}: functional rerun",
    )
    # Both wires on this path round to zero at the bench's 1 ps resolution.
    expected_ps = int(float(release_arc(sdf)[1].split(":")[2]) * 1000 + 0.5)
    require(
        expected_ps > 0 and lines[1] == f"MISO release (ps): {expected_ps}",
        f"{name}: measured release does not match SDF",
    )
    return expected_ps


def collect():
    version = (PDK / "SOURCES").read_text().splitlines()[0]
    require(version == json.loads(Path("sim/toolchain.json").read_text())["pdk_version"], version)
    pdk_files = [
        PDK / "libs.tech/librelane/rules.openrcx.gf180mcuD.nom",
        SC / "techlef" / f"{LIB}__nom.tlef",
        SC / "lef" / f"{LIB}.lef",
        SC / "verilog/primitives.v",
        SC / "verilog" / f"{LIB}.v",
        *(SC / "lib" / f"{LIB}__{c}.lib" for c in CORNERS),
    ]
    files = [
        Path("flow/postroute.py"),
        Path("flow/postroute.tcl"),
        BENCH,
        ROUTE.with_suffix(".def"),
        ROUTE.with_suffix(".v"),
        OUT / "extract.rpt",
        OUT / "nom.spef.gz",
        OUT / "simulation.rpt",
        OUT / "fault.fv.json",
    ]
    spef = gzip.decompress((OUT / "nom.spef.gz").read_bytes())
    require(
        spef.count(b"\n*D_NET ") == 222 and "Extract 222 nets" in (OUT / "extract.rpt").read_text(),
        "incomplete extraction",
    )
    netlist, cells = simulation_sources()
    sources = [
        digest(BENCH.read_bytes()),
        digest(netlist.encode()),
        digest((SC / "verilog/primitives.v").read_bytes()),
        digest(cells.encode()),
    ]
    lines = (OUT / "simulation.rpt").read_text().splitlines()
    corners = {}
    for corner in CORNERS:
        files.extend(OUT / f"{corner}.{ext}" for ext in ("sdf", "rpt", "fv.json"))
        row = timing(corner)
        require(lines.pop(0) == corner, corner)
        row["release_ps"] = verify_simulation(corner, lines[:3], sources)
        del lines[:3]
        corners[corner] = row
    require(lines.pop(0) == "fault", "missing negative control")
    verify_simulation("fault", lines, sources)
    return {
        "openroad": OPENROAD,
        "pdk": version,
        "corners": corners,
        "sha256": {str(p): digest(p.read_bytes()) for p in files},
        "gf180mcuD_sha256": {str(p.relative_to(PDK)): digest(p.read_bytes()) for p in pdk_files},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="regenerate in a disposable checkout")
    mode.add_argument("--check", action="store_true", help="recompute the table and check hashes")
    mode.add_argument("--check-fv", action="store_true", help="also run the pinned klt FV checks")
    args = parser.parse_args()
    os.environ["PDK_ROOT"] = str(PDK.parent)
    record = OUT / "results.json"
    if args.run or args.check_fv:
        BUILD.mkdir(exist_ok=True)
        OUT.mkdir(exist_ok=True)
        if args.run:
            extract()
        simulate(args.check_fv)
    result = collect()
    if args.run:
        record.write_text(json.dumps(result, indent=2) + "\n")
    else:
        require(result == json.loads(record.read_text()), "post-route evidence or inputs drifted")
    print("Verified five extracted corners and the MISO release fault")


if __name__ == "__main__":
    main()
