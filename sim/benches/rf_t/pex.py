#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Post-layout extraction (PEX) of the RF-T CBCM and ring cells: the systematic attach terms.

  python3 sim/benches/rf_t/pex.py run [--workers 2] [--only SUBSTRING]   # klt pex, one cell at a time
  python3 sim/benches/rf_t/pex.py reduce                                # envelopes -> evidence/pex/summary.json

For every CBCM cell (`rft_cbcm_<dev>_w<W>_l<L>_nf<N>`) and ring cell
(`rft_ring_...`) of `layout/rf_t/`, `klt pex` extracts the committed family bank
(`layout/rf_t/build/rf_t_<family>.gds.gz`, SHA-256 checked against
`verification.json`) and re-runs the cell's schematic bench on three legs:

  schematic    the bench topology of `bench.py`, wrapped as the cell's `.subckt`
  device-only  the layout's own devices (drawn fingers, AS/AD/PS/PD), no parasitics
  extracted    the layout's devices plus the lumped-RC parasitic network

The floor terms the map names are the parasitic legs' contribution to the
DUT-vs-reference difference, which is what the interconnect adds to the readout:

  CBCM  dC_route,sys = c_bar(extracted) - c_bar(device-only)      (F)
  ring  dt_attach,sys = dt_d(extracted) - dt_d(device-only)       (s)

The device-representation term (device-only minus schematic) is recorded beside
them, so a reader can tell what the drawn devices change from what the wires
change. Every leg is one `typical` / 27 C corner: `klt sim` keeps a single-unit
run local, so nothing here goes to the batch fleet. This bounds a measurability
floor of simulated cells; it is not evidence that silicon or the PDK models match.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
import bench

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
RUN_DIR = HERE / "runs" / "pex"
SUMMARY = HERE / "evidence" / "pex" / "summary.json"
BUILD = ROOT / "layout" / "rf_t" / "build"
WORKERS = 2  # shared host: each klt pex runs its three legs concurrently
PINS = {
    "cbcm": "fa,sa,fb,sb,phi1,phi2,vdd,vss",
    "ring": "en,out_l,out_r,vdd,vss",
}
SUBSTRATE_TIE_OHMS = "0"
RING_WINDOW_SCALE = 1.8


def _u(value: float) -> str:
    return f"{value:g}u"


# ---------------------------------------------------------------------------
# Cell names: the generator's spelling (layout/rf_t/generate.py, `Geometry.tag`),
# which imports klayout.db and cannot be imported from the sim's Python. The
# committed bank manifest is the cross-check (`check_cell_names`).
# ---------------------------------------------------------------------------
def _fmt_um(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", "p")


def cell_name(kind: str, model: str, w: float, l: float, nf: int) -> str:
    return f"rft_{kind}_{model}_w{_fmt_um(w)}_l{_fmt_um(l)}_nf{nf}"


def family_bank(family: str) -> str:
    return f"rf_t_{family}"


def check_cell_names() -> None:
    """Every PEX cell must be a cell of its family's committed bank manifest."""
    by_family: dict[str, set[str]] = defaultdict(set)
    for kind, name in all_cells():
        by_family[bench.FAMILY_OF[geometry_of(name)[0]]].add(name)
    for family, names in by_family.items():
        manifest = json.loads((BUILD / f"{family_bank(family)}.json").read_text())
        drawn = {entry["cell"] for entry in manifest["cells"]}
        missing = sorted(names - drawn)
        if missing:
            raise RuntimeError(f"{family_bank(family)}: cells not in the bank manifest: {missing[:3]}")


# ---------------------------------------------------------------------------
# Schematic reference DUT of one cell (the exact topology of bench.py, fixed geometry)
# ---------------------------------------------------------------------------
def _fixed_dut(model: str, d: str, g: str, s: str, b: str, w: float, l: float, nf: int) -> str:
    f = bench.fingers(model)
    return f"Xdut {d} {g} {s} {b} {model} w={_u(w * f)} l={_u(l)} nf={f} m={nf // f}"


def schematic_cbcm(model: str, w: float, l: float, nf: int) -> str:
    dev = next(d for d in bench.DEVICES if d.model == model)
    name = cell_name("cbcm", model, w, l, nf)
    lines = [
        f"* schematic reference DUT for klt pex: {name} (topology of sim/benches/rf_t/bench.py)",
        f".subckt {name} fa sa fb sb phi1 phi2 vdd vss",
    ]
    for line in bench._cbcm_pair_lines(dev, blank=False):
        if line.startswith("Xdut "):
            line = _fixed_dut(model, dev.bias, "dut_node", dev.bias, dev.bias, w, l, nf)
        lines.append(line)
    lines.append(f".ends {name}")
    return "\n".join(lines) + "\n"


def schematic_ring(model: str, w: float, l: float, nf: int) -> str:
    """The `bench.py` ring pair flattened to PDK primitives (the extraction is flat)."""
    dev = next(d for d in bench.DEVICES if d.model == model)
    cls = bench.RING_CLASS_OF[bench.FAMILY_OF[model]]
    nf_m, pf_m = ("nfet_06v0", "pfet_06v0") if cls == "6v0" else ("nfet_03v3", "pfet_03v3")
    length = "0.7u" if cls == "6v0" else "0.54u"
    name = cell_name("ring", model, w, l, nf)
    lines = [
        f"* schematic reference DUT for klt pex: {name} (topology of sim/benches/rf_t/bench.py, flattened)",
        f".subckt {name} en out_l out_r vdd vss",
    ]

    def inv(p: str, a: str, y: str) -> None:
        lines.append(f"Xmn_{p}_{a} {y} {a} vss vss {nf_m} w=2u l={length}")
        lines.append(f"Xmp_{p}_{a} {y} {a} vdd vdd {pf_m} w=4u l={length}")

    def ring(p: str, out: str, n10: str) -> None:
        lines.append(f"Xmn1_{p} nmid_{p} n20_{p} vss vss {nf_m} w=2u l={length}")
        lines.append(f"Xmn2_{p} n0_{p} en nmid_{p} vss {nf_m} w=2u l={length}")
        lines.append(f"Xmp1_{p} n0_{p} n20_{p} vdd vdd {pf_m} w=4u l={length}")
        lines.append(f"Xmp2_{p} n0_{p} en vdd vdd {pf_m} w=4u l={length}")
        for i in range(1, 21):  # stage 10 drives n10 (the port); stage 11 is loaded by it
            inv(p, f"n{i - 1}_{p}", n10 if i == 10 else f"n{i}_{p}")
        inv(p, f"n20_{p}", f"b0_{p}")
        inv(p, f"b0_{p}", out)

    ring("l", "out_l", "n10_l")
    lines.append(_fixed_dut(model, dev.bias, "n10_l", dev.bias, dev.bias, w, l, nf))
    ring("r", "out_r", "n10_r")
    lines.append(f".ends {name}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# klt sim testbenches (one corner; only top-level pins are measured)
# ---------------------------------------------------------------------------
def testbench(kind: str, name: str) -> tuple[str, dict]:
    body = [f"* RF-T {kind} PEX testbench for {name}", f'.include "{name}.schematic.spice"']
    req: dict = {
        "netlist": f"{name}.tb.spice",
        "engine": "ngspice",
        "models": {
            "pdk": "gf180mcuD",
            "lib": bench.MOS_LIB,
            "param_file": "libs.tech/ngspice/design.ngspice",
        },
        "corners": {
            "process": bench.process_axis(
                geometry_of(name)[0], ("typical",), resistors=kind == "cbcm"
            ),
            "temperature_c": [27],
        },
        "options": {
            "timeout_s": 900,
            "keep_artifacts": True,
            "stage_model_inputs": True,
            "pdk_revision": "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7",
            "ngspice_options": {"reltol": 1e-4, "abstol": 1e-14, "vntol": 1e-7},
        },
        "backend": "local",
    }
    if kind == "cbcm":
        t = bench.CBCM_PERIOD
        body += [
            "Vfa fa 0 3.3",
            "Vfb fb 0 3.3",
            "Vdd vdd 0 3.3",
            "Vss vss 0 0",
            f"Vphi1 phi1 0 PULSE(0 3.3 0 1n 1n {t * 0.44:g} {t:g})",
            f"Vphi2 phi2 0 PULSE(0 3.3 {t * 0.5:g} 1n 1n {t * 0.44:g} {t:g})",
            f"Xdut fa sa fb sb phi1 phi2 vdd vss {name}",
        ]
        req["corners"]["supply_v"] = {"vfa": [bench.VDD], "vfb": [bench.VDD], "vdd": [bench.VDD]}
        req["analysis"] = {"kind": "tran", "args": f"0.25n {bench.CBCM_TSTOP:g}"}
        # dut_hi / dut_lo read an internal node the flat extraction names differently
        req["measurements"] = [
            m for m in bench.cbcm_measurements() if m["name"] not in ("dut_hi", "dut_lo")
        ]
    else:
        model, w, l, nf = geometry_of(name)
        e = bench.RING_EDGES
        body += [
            "Ven en 0 PULSE(0 3.3 5n 1n 1n 1 1)",
            f"Vdd vdd 0 {bench.VDD}",
            "Vss vss 0 0",
            f"Xdut en out_l out_r vdd vss {name}",
        ]
        req["corners"]["supply_v"] = {"vdd": [bench.VDD]}
        step, tstop = bench.ring_args(model, w, l, nf).split()
        # the extracted ring oscillates ~35 % slower than its schematic; the bench
        # window is sized for the schematic, so widen it for the post-layout legs
        req["analysis"] = {"kind": "tran", "args": f"{step} {float(tstop) * RING_WINDOW_SCALE:g}"}
        meas = []
        for prefix, node in (("l", "out_l"), ("r", "out_r")):
            for k in e:
                meas.append(
                    {
                        "name": f"{prefix}{k}",
                        "spice": f".meas tran {prefix}{k} WHEN v({node})={bench.RING_THRESHOLD:g} RISE={k}",
                        "unit": "s",
                    }
                )
        meas += [
            {
                "name": "f_loaded",
                "spice": f".meas tran f_loaded PARAM='{e[1] - e[0]} / (l{e[1]} - l{e[0]})'",
                "unit": "Hz",
            },
            {
                "name": "f_ref",
                "spice": f".meas tran f_ref PARAM='{e[1] - e[0]} / (r{e[1]} - r{e[0]})'",
                "unit": "Hz",
            },
            {
                "name": "dt_d",
                "spice": ".meas tran dt_d PARAM='1 / (2 * f_loaded) - 1 / (2 * f_ref)'",
                "unit": "s",
            },
        ]
        req["measurements"] = meas
    return "\n".join(body) + "\n", req


# ---------------------------------------------------------------------------
# Cells
# ---------------------------------------------------------------------------
def geometry_of(name: str):
    """(model, W_f um, L um, nf) of a cell name."""
    m = re.match(r"rft_(cbcm|ring)_(.+)_(w[\dp]+)_(l[\dp]+)_nf(\d+)$", name)
    if not m:
        raise ValueError(name)
    model = m.group(2)
    w = float(m.group(3)[1:].replace("p", "."))
    l = float(m.group(4)[1:].replace("p", "."))
    return model, w, l, int(m.group(5))


def all_cells() -> list[tuple[str, str]]:
    out = []
    for dev in bench.DEVICES:
        for w, l, nf in bench.GEOMETRIES[dev.model]:
            for kind in ("cbcm", "ring"):
                out.append((kind, cell_name(kind, dev.model, w, l, nf)))
    return out


def prepare_bank(family: str, banks_dir: Path) -> Path:
    """The committed family bank, decompressed and checked against verification.json."""
    archive = BUILD / f"{family_bank(family)}.gds.gz"
    gds = banks_dir / archive.name[: -len(".gz")]
    data = gzip.decompress(archive.read_bytes())
    want = json.loads((BUILD / "verification.json").read_text())["deterministic_gds_sha256"][
        family_bank(family)
    ]
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise RuntimeError(f"{archive}: decompressed SHA-256 {got} != verification.json {want}")
    if not gds.is_file() or gds.read_bytes() != data:
        gds.write_bytes(data)
    return gds


def run_one(kind: str, name: str, banks_dir: Path) -> dict:
    model = geometry_of(name)[0]
    family = bench.FAMILY_OF[model]
    cell_dir = RUN_DIR / kind / name
    cell_dir.mkdir(parents=True, exist_ok=True)
    envelope = cell_dir / "pex.json"
    if envelope.is_file():
        try:
            done = json.loads(envelope.read_text())
        except json.JSONDecodeError:
            done = {}
        if done.get("status") == "pass" and not done.get("errored"):
            return {"cell": name, "kind": kind, "status": "pass", "cached": True}
    if kind == "cbcm":
        (cell_dir / f"{name}.schematic.spice").write_text(schematic_cbcm(*geometry_of(name)))
    else:
        (cell_dir / f"{name}.schematic.spice").write_text(schematic_ring(*geometry_of(name)))
    body, req = testbench(kind, name)
    (cell_dir / f"{name}.tb.spice").write_text(body)
    (cell_dir / f"{name}.tb.request.json").write_text(json.dumps(req, indent=2) + "\n")
    cmd = [
        KLT,
        "pex",
        str(prepare_bank(family, banks_dir)),
        f"{name}.tb.request.json",
        "--deck",
        "gf180mcu",
        "--pdk",
        "gf180mcuD",
        "--top",
        name,
        "--pins",
        PINS[kind],
        "--backend",
        "local",
        "--device-only-leg",
        "--substrate-tie-ohms",
        SUBSTRATE_TIE_OHMS,
        "-o",
        f"{name}.extracted.spice",
        "--outdir",
        "out",
        "--envelope-out",
        "pex.json",
        "--format",
        "json",
    ]
    proc = subprocess.run(cmd, cwd=cell_dir, capture_output=True, text=True, check=False)
    (cell_dir / "pex.stdout").write_text(proc.stdout)
    (cell_dir / "pex.stderr").write_text(proc.stderr)
    try:
        rep = json.loads(proc.stdout)
    except json.JSONDecodeError:
        rep = {}
    status = rep.get("status") or f"exit_{proc.returncode}"
    return {
        "cell": name,
        "kind": kind,
        "status": status,
        "passed": rep.get("passed"),
        "errored": rep.get("errored"),
        "error": (rep.get("error") or {}).get("message", "")[:300] if rep.get("error") else "",
    }


def cmd_run(args: argparse.Namespace) -> int:
    check_cell_names()
    banks_dir = RUN_DIR / "banks"
    banks_dir.mkdir(parents=True, exist_ok=True)
    jobs = [(k, n) for k, n in all_cells() if not args.only or args.only in n]
    for family in sorted({bench.FAMILY_OF[geometry_of(n)[0]] for _k, n in jobs}):
        gds = prepare_bank(family, banks_dir)
        print(f"bank {gds.name}: SHA-256 matches layout/rf_t/build/verification.json", flush=True)
    bad = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for res in pool.map(lambda job: run_one(*job, banks_dir), jobs):
            flag = "" if res["status"] == "pass" else "  <-- NOT PASS"
            bad += res["status"] != "pass"
            print(
                f"{res['cell']}: {res['status']}"
                + (" (cached)" if res.get("cached") else "")
                + (f" {res.get('error')}" if res.get("error") else "")
                + flag,
                flush=True,
            )
    print(f"{len(jobs) - bad}/{len(jobs)} cells pass")
    return 1 if bad else 0


# ---------------------------------------------------------------------------
# Reduction
# ---------------------------------------------------------------------------
def _legs(envelope: dict) -> dict[str, dict]:
    """{measurement: {schematic, device_only, extracted}} of a finished envelope; a
    leg whose own status is not `pass` carries None."""
    out: dict[str, dict] = {}
    for row in envelope.get("delta", []):
        if row.get("status") != "pass":
            continue
        out[row["spec_row"]] = {
            leg: row.get(f"{leg}_value") if row.get(f"{leg}_status", "pass") == "pass" else None
            for leg in ("schematic", "device_only", "extracted")
        }
    return out


_C_GROUND = re.compile(r"^C_(\S+) \\(\S+) vsubs ([0-9.eE+-]+)\s*$", re.MULTILINE)
_C_COUPLE = re.compile(r"^Ccc_\S+ \\(\S+) \\(\S+) ([0-9.eE+-]+)\s*$", re.MULTILINE)
_X_DEVICE = re.compile(r"^X\S+ \\?(\S+) \\?(\S+) \\?(\S+) \\?(\S+) (\S+)", re.MULTILINE)


def test_node_caps(netlist: str) -> dict[str, float | None]:
    """Ground-capacitance accounting of the CBCM test nodes, straight from the
    extracted netlist: the drains of the two branch drivers whose sources sit on
    `sa` (DUT branch) and `sb` (reference branch)."""
    dut_net = ref_net = None
    for _d, _g, s, _b, model in _X_DEVICE.findall(netlist):
        if not model.startswith("pfet_03v3"):
            continue
        if s.startswith("sa__") or s == "sa":
            dut_net = _d
        elif s.startswith("sb__") or s == "sb":
            ref_net = _d
    if dut_net is None or ref_net is None:
        return {"dut_node": None, "ref_node": None}
    stem = re.sub(r"__t\d+$", "", dut_net)
    other = re.sub(r"__t\d+$", "", ref_net)
    ground = {net: float(c) for _cap, net, c in _C_GROUND.findall(netlist)}

    def total(net: str) -> float | None:
        if net not in ground:
            return None
        cap = ground[net]
        cap += sum(float(c) for a, b, c in _C_COUPLE.findall(netlist) if net in (a, b))
        return cap

    return {"dut_node": total(stem), "ref_node": total(other)}


def reduce() -> dict:
    rows = []
    provenance: set[str] = set()
    for kind, name in all_cells():
        path = RUN_DIR / kind / name / "pex.json"
        if not path.is_file():
            continue
        env = json.loads(path.read_text())
        prov = env.get("provenance") or {}
        for key in ("klt", "tool", "klt_version", "version"):
            if prov.get(key):
                provenance.add(json.dumps(prov[key], sort_keys=True))
        model, w, l, nf = geometry_of(name)
        row = {
            "cell": name,
            "bench": kind,
            "model": model,
            "family": bench.FAMILY_OF[model],
            "wf_m": w * 1e-6,
            "l_m": l * 1e-6,
            "m": nf,
            "status": env.get("status"),
        }
        legs = _legs(env)
        # a model_set mismatch means the extracted legs simulate another DUT model
        # than the schematic (the deck binds the drawn flavour to its default): the
        # interconnect term stays (both extracted legs share that model), the
        # representation term would compare two different devices and is not published
        mm = env.get("model_mismatch") or {}
        if mm.get("kind") == "model_set":
            row["dut_model_mismatch"] = sorted(
                (mm.get("reference_only") or []) + (mm.get("extracted_only") or [])
            )
        extracted = path.parent / f"{name}.extracted.spice"
        if kind == "cbcm" and "c_bar" in legs and extracted.is_file():
            caps = test_node_caps(extracted.read_text())
            row.update(c_par_dut_node_f=caps["dut_node"], c_par_ref_node_f=caps["ref_node"])
            if caps["dut_node"] is not None and caps["ref_node"] is not None:
                row["d_c_ground_f"] = caps["dut_node"] - caps["ref_node"]
            sch, dev, ext = (legs["c_bar"][k] for k in ("schematic", "device_only", "extracted"))
            if sch is not None and ext is not None:
                row.update(c_bar_schematic_f=sch, c_bar_extracted_f=ext)
                row["i_ref_schematic_a"] = legs["i_ref"]["schematic"]
                row["i_ref_extracted_a"] = legs["i_ref"]["extracted"]
                if dev is not None:
                    row.update(
                        c_bar_device_only_f=dev,
                        d_c_route_sys_f=ext - dev,
                        d_c_repr_f=dev - sch,
                        d_c_pex_f=ext - sch,
                        d_c_route_source="extracted minus device-only leg",
                    )
                elif "d_c_ground_f" in row:
                    # the device-only leg did not converge; the interconnect term is
                    # read off the extracted netlist's own capacitance cards instead
                    row.update(
                        d_c_route_sys_f=row["d_c_ground_f"],
                        d_c_route_source=(
                            "ground and coupling capacitors of the extracted netlist"
                            " (device-only leg did not converge)"
                        ),
                    )
        elif kind == "ring" and "dt_d" in legs:
            sch, dev, ext = (legs["dt_d"][k] for k in ("schematic", "device_only", "extracted"))
            if None in (sch, dev, ext):
                pass
            else:
                row.update(
                    dt_d_schematic_s=sch,
                    dt_d_device_only_s=dev,
                    dt_d_extracted_s=ext,
                    d_t_attach_sys_s=ext - dev,
                    d_t_repr_s=dev - sch,
                    d_t_pex_s=ext - sch,
                    f_loaded_schematic_hz=legs["f_loaded"]["schematic"],
                    f_loaded_extracted_hz=legs["f_loaded"]["extracted"],
                    f_ref_schematic_hz=legs["f_ref"]["schematic"],
                    f_ref_extracted_hz=legs["f_ref"]["extracted"],
                )
        if row.get("dut_model_mismatch"):
            row["d_c_repr_f"] = None
            row["d_t_repr_s"] = None
            row["d_c_pex_f"] = None
            row["d_t_pex_s"] = None
        rows.append(row)
    by_family: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_family[r["family"]].append(r)
    return {
        "schema": "sim/benches/rf_t/pex/summary/1",
        "deck": "gf180mcu",
        "pdk": "gf180mcuD",
        "corner": "typical / 27 C",
        "substrate_tie_ohms": SUBSTRATE_TIE_OHMS,
        "legs": ["schematic", "device-only", "extracted"],
        "definitions": {
            "d_c_route_sys_f": "c_bar(extracted) - c_bar(device-only)",
            "d_c_repr_f": "c_bar(device-only) - c_bar(schematic)",
            "d_c_pex_f": "c_bar(extracted) - c_bar(schematic)",
            "d_c_ground_f": "sum of ground and coupling capacitors on the DUT-branch test node minus the reference-branch test node, from the extracted netlist",
            "d_t_attach_sys_s": "dt_d(extracted) - dt_d(device-only)",
            "d_t_repr_s": "dt_d(device-only) - dt_d(schematic)",
            "d_t_pex_s": "dt_d(extracted) - dt_d(schematic)",
            "d_c_route_source": "how d_c_route_sys_f was obtained; the two legs, or the extracted netlist's capacitance cards when the device-only leg did not converge",
            "dut_model_mismatch": "model_mismatch kind model_set: the extracted legs carry another DUT model than the schematic, so the representation and total terms are null and the interconnect term is read with that caveat",
        },
        "cells": len(rows),
        "passing": sum(r["status"] == "pass" for r in rows),
        "provenance": sorted(provenance),
        "rows": rows,
    }


def cmd_reduce(args: argparse.Namespace) -> int:
    summary = reduce()
    out = Path(args.out).resolve() if args.out else SUMMARY
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=1) + "\n")
    ok = [r for r in summary["rows"] if r["status"] == "pass"]
    print(
        f"{summary['passing']}/{summary['cells']} cells pass -> {out} "
        f"(cbcm {sum(r['bench'] == 'cbcm' for r in ok)}, ring {sum(r['bench'] == 'ring' for r in ok)})"
    )
    return 0 if summary["cells"] and summary["passing"] == summary["cells"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="klt pex on every CBCM and ring cell")
    run.add_argument("--workers", type=int, default=WORKERS)
    run.add_argument("--only", help="substring of the cell names to run")
    reduce_p = sub.add_parser("reduce", help="envelopes -> evidence/pex/summary.json")
    reduce_p.add_argument("--out", help="write the summary elsewhere (debug)")
    args = parser.parse_args()
    return {"run": cmd_run, "reduce": cmd_reduce}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
