#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the `DEF-*` bench netlist fragments and manifests.

Every `sim/benches/def_arrays/<experiment>/testbench/` holds a `tb.json` and
its netlist fragment, both **generated** here from
`layout/def_arrays/build/def_arrays.spice` -- the generator's schematic
netlist, which `klt lvs` has matched against the GDS -- followed by the
bench's own stimulus. The cell text has one source of truth (the generator);
a fragment is never edited by hand.

Two mechanical rewrites stand between the layout netlist and a deck:

* a marked resistor's `klt lvs` card (`R<n> <a> <b> rmN l= w=`) becomes the PDK
  subcircuit call (`X<n> <a> <b> rmN r_length= r_width=`), as in
  `sim/benches/rf_infra/render.py`;
* the bench's **injected defects** (see `DEFECTS`) are appended to named
  sections of the bench copy of a cell. A defect is a resistor between two
  nodes of a section (a short / leak) or the replacement of a serpentine body
  by a very large resistance (an open). The layout netlist itself carries no
  defect; the manifest `provenance` says so.

Readout (every experiment): a `Vcode` source is DC-swept over the member
codes `0 .. 17`; code `k <= 16` closes the bank switch and member switch `k`
only (the two-level discipline of the layout), code `17` is the open-bus code
(every enable inactive). One sweep point is one array reading, so a bench
reads `healthy section`, `defect section`, `reference member` and `open-bus`
from the *same* deck.

    python3 sim/benches/def_arrays/render.py           # rewrite every fragment
    python3 sim/benches/def_arrays/render.py --check    # exit 1 if one is stale
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAYOUT_SPICE = ROOT / "layout" / "def_arrays" / "build" / "def_arrays.spice"
LAYOUT_MANIFEST = ROOT / "layout" / "def_arrays" / "build" / "manifest.json"

SECTIONS = 16
REFERENCE = 16
CODE_OFF = 17  # open-bus code

#: Defect strength tags: `(section, description, resistance ohm)`. Leakage
#: banks (`DEF-MC`, `DEF-GO`, `DEF-MIM`) get a resistor from the section node to
#: the far plate; serpentines get their body replaced by `R_OPEN`.
LEAK_DEFECTS = {1: ("weak", 100e9), 2: ("hard", 1e6)}
R_OPEN = 1e12
OPEN_SECTION = 1

#: `(experiment, structure id, cells, kind)`.
EXPERIMENTS: dict[str, dict] = {
    "def_mc": {
        "structure_id": "DEF-MC",
        "cells": [f"def_mc_m{i}" for i in range(1, 6)],
        "kind": "comb",
        "question": "Is a short between the two combs of one 3,750 um^2 section of a DEF-MC array distinguishable, at the guarded force/sense bus, from the open-bus code and from the matched DUT-omitted reference member -- and how weak a short is still above that floor?",
        "reference": "member 16 of every comb bank: the same bank and member switches and attach path with no comb attached (an open stub); its reading is the selector leakage floor every section reading of the bank is judged against. The open-bus code (every enable inactive) is the global floor.",
    },
    "def_ms": {
        "structure_id": "DEF-MS",
        "cells": [f"def_ms_m{i}" for i in range(1, 6)],
        "kind": "serpentine",
        "question": "Is an open in one 3,750 um^2 serpentine section of a DEF-MS array distinguishable, through the 4-terminal force/sense bus, from a healthy section and from the Kelvin-short reference member (the residual every section reading carries)?",
        "reference": "member 16 of every serpentine bank: the same four attach stubs joined by a plain strap (the Kelvin short); its 4-terminal reading is the residual resistance every section reading carries. The open-bus code is the global floor.",
    },
    "def_go": {
        "structure_id": "DEF-GO",
        "cells": ["def_go_03v3", "def_go_06v0"],
        "kind": "moscap",
        "question": "Is a gate-oxide leak in one 3,750 um^2 MOSCAP section of a DEF-GO array distinguishable at the screening bias from the open-bus code and from the matched DUT-omitted reference member?",
        "reference": "member 16 of each bank: the same bank and member switches and attach path with no MOSCAP attached (an open stub); its reading is the selector leakage floor. The open-bus code is the global floor.",
    },
    "def_mim": {
        "structure_id": "DEF-MIM",
        "cells": ["def_mim"],
        "kind": "mim",
        "question": "Is a dielectric leak in one 3,750 um^2 MIM section (isolated Metal4 bottom plates) of the DEF-MIM array distinguishable at the screening bias from the open-bus code and from the matched DUT-omitted reference member?",
        "reference": "member 16 of the bank: the same bank and member switches and attach path with no MIM attached (an open stub); its reading is the selector leakage floor. The open-bus code is the global floor.",
    },
    "def_go_bias": {
        "structure_id": "DEF-GO",
        "cells": ["def_go_03v3", "def_go_06v0"],
        "kind": "bias-moscap",
        "question": "What does a defect-free 3,750 um^2 MOSCAP section of each DEF-GO array leak, through the selector, from 0 to V_DD of the point -- and how does that compare with the matched reference member -- so the screening bias can be set from the cell's own leakage curve?",
        "reference": "member 16 of each bank (open stub) swept over the same bias: the selector leakage curve the section's curve is judged against.",
    },
    "def_mim_bias": {
        "structure_id": "DEF-MIM",
        "cells": ["def_mim"],
        "kind": "bias-mim",
        "question": "What does a defect-free 3,750 um^2 MIM section of DEF-MIM leak, through the selector, from 0 to V_DD of the point -- and how does that compare with the matched reference member -- so the screening bias can be set from the cell's own leakage curve?",
        "reference": "member 16 of the bank (open stub) swept over the same bias: the selector leakage curve the section's curve is judged against.",
    },
}

#: The reading points of `bias-*` experiments: bias = (k / 10) * V_DD.
BIAS_STEPS = 10

_LVS_RESISTOR_RE = re.compile(
    r"^(?P<kind>[Rr])(?P<name>\w+)\s+(?P<a>\S+)\s+(?P<b>\S+)\s+(?P<model>\w+)"
    r"\s+l=(?P<l>\S+)\s+w=(?P<w>\S+)\s*$"
)


def subckt_blocks(spice_text: str) -> dict[str, list[str]]:
    blocks: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in spice_text.splitlines():
        if line.startswith(".subckt "):
            current = [line]
        elif current is not None:
            current.append(line)
            if line.startswith(".ends"):
                blocks[current[0].split()[1]] = current
                current = None
    return blocks


def simulation_form(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        m = _LVS_RESISTOR_RE.match(line)
        out.append(
            f"X{m['name']} {m['a']} {m['b']} {m['model']} r_length={m['l']} r_width={m['w']}"
            if m
            else line
        )
    return out


def inject(kind: str, cell: str, lines: list[str]) -> list[str]:
    """The bench copy of a cell with its defects injected (netlist cards only)."""
    out = list(lines)
    if kind == "serpentine":
        body = f"Xbody_{OPEN_SECTION} "
        idx = next(i for i, ln in enumerate(out) if ln.startswith(body) or ln.startswith(f"Rbody_{OPEN_SECTION} "))
        card = out[idx].split()
        out[idx] = f"Ropen_{OPEN_SECTION} {card[1]} {card[2]} {R_OPEN:g}"
        return out
    if kind == "comb":
        far = "vbias"
        node = lambda k: f"dut_{k}_a"
    elif kind == "moscap":
        far = "vss"
        node = lambda k: f"g_{k}"
    else:
        far = "vbias"
        node = lambda k: f"b_{k}"
    insert = [
        f"Rdefect_{tag}_{k} {node(k)} {far} {r:g}" for k, (tag, r) in LEAK_DEFECTS.items()
    ]
    end = next(i for i, ln in enumerate(out) if ln.startswith(".ends"))
    return out[:end] + insert + out[end:]


def code_sources() -> list[str]:
    lines = [
        "* Member code: Vcode is DC-swept 0..17. Code k <= 16 closes the bank switch and",
        "* member switch k only; code 17 is the open-bus code (every enable inactive).",
        "Vcode code 0 0",
        "Vcar_vdd vddc 0 vdd_val",
        "Bben_n ben_n 0 V=vdd_val*u(16.5-v(code))",
        "Bben_p ben_p 0 V=vdd_val-v(ben_n)",
    ]
    for k in range(SECTIONS + 1):
        lines.append(f"Bmen_n_{k} men_n_{k} 0 V=vdd_val*u(v(code)-{k - 0.5})*u({k + 0.5}-v(code))")
        lines.append(f"Bmen_p_{k} men_p_{k} 0 V=vdd_val-v(men_n_{k})")
    return lines


def fixed_code_sources(member: int, prefix: str) -> list[str]:
    """DC enables selecting `member` (for the bias sweeps)."""
    lines = [f"Vben_n_{prefix} ben_n_{prefix} 0 vdd_val", f"Vben_p_{prefix} ben_p_{prefix} 0 0"]
    for k in range(SECTIONS + 1):
        on = k == member
        lines.append(f"Vmen_n_{k}_{prefix} men_n_{k}_{prefix} 0 {'vdd_val' if on else '0'}")
        lines.append(f"Vmen_p_{k}_{prefix} men_p_{k}_{prefix} 0 {'0' if on else 'vdd_val'}")
    return lines


def pin_order(blocks: dict[str, list[str]], cell: str) -> list[str]:
    return blocks[cell][0].split()[2:]


def instance(cell: str, pins: list[str], conn: dict[str, str]) -> str:
    return f"X{cell} " + " ".join(conn.get(p, p) for p in pins) + f" {cell}"


def stimulus(exp: str, spec: dict, blocks: dict[str, list[str]]):
    """`(stimulus lines, analyses, measure dict)` of one experiment."""
    kind = spec["kind"]
    lines = [
        f"* ---- {spec['structure_id']} bench ({exp}) " + "-" * 40,
        f"* Question: {spec['question']}",
        f"* On-die reference: {spec['reference']}",
        "Vvdd vdd 0 vdd_val",
        "Vvss vss 0 0",
    ]
    measure: dict[str, str] = {}
    if kind.startswith("bias-"):
        lines += [
            "* bias = scan * V_DD; scan is DC-swept 0..1 in tenths.",
            "Vscan scan 0 0",
            "Bbias bias 0 V=v(scan)*vdd_val",
            "Vcar_vdd vddc 0 vdd_val",
        ]
        lines += fixed_code_sources(0, "sec")
        lines += fixed_code_sources(REFERENCE, "ref")
        for cell in spec["cells"]:
            pins = pin_order(blocks, cell)
            far = "vbias" in pins
            for role, member in (("sec", 0), ("ref", REFERENCE)):
                conn = {
                    "vss": "vss",
                    "vdd": "vdd",
                    "ben_n": f"ben_n_{role}",
                    "ben_p": f"ben_p_{role}",
                    **{f"men_n_{k}": f"men_n_{k}_{role}" for k in range(SECTIONS + 1)},
                    **{f"men_p_{k}": f"men_p_{k}_{role}" for k in range(SECTIONS + 1)},
                }
                bus = pins[0]
                conn[bus] = f"bus_{cell}_{role}"
                if far:
                    conn["vbias"] = f"vbias_{cell}_{role}"
                    lines.append(f"Vvbias_{cell}_{role} vbias_{cell}_{role} 0 0")
                lines.append(f"Vi_{cell}_{role} bias bus_{cell}_{role} 0")
                lines.append(f"X{cell}_{role} " + " ".join(conn.get(p, p) for p in pins) + f" {cell}")
                for s in range(BIAS_STEPS + 1):
                    tag = f"{cell}_{role}_b{s:02d}"
                    measure[tag] = f"i(vi_{cell}_{role})[{s}]"
        analyses = ["op", f"dc Vscan 0 1 {1 / BIAS_STEPS:g}"]
        return lines, analyses, measure

    lines += code_sources()
    for cell in spec["cells"]:
        pins = pin_order(blocks, cell)
        conn = {}
        if kind == "serpentine":
            lines += [
                f"Vsrc_{cell} src_{cell} 0 vdd_val",
                f"Vi_{cell} src_{cell} srcr_{cell} 0",
                f"Rsrc_{cell} srcr_{cell} bus_{cell}_fp 100k",
                f"Vfn_{cell} bus_{cell}_fn 0 0",
                f"Rvmp_{cell} bus_{cell}_sp 0 1g",
                f"Rvmn_{cell} bus_{cell}_sn 0 1g",
            ]
            conn = {f"bus_{x}": f"bus_{cell}_{x}" for x in ("fp", "sp", "sn", "fn")}
        else:
            bus = pins[0]
            lines += [f"Vb_{cell} b_{cell} 0 vdd_val", f"Vi_{cell} b_{cell} bus_{cell} 0"]
            conn = {bus: f"bus_{cell}"}
            if "vbias" in pins:
                lines.append(f"Vvbias_{cell} vbias_{cell} 0 0")
                conn["vbias"] = f"vbias_{cell}"
        lines.append(f"X{cell} " + " ".join(conn.get(p, p) for p in pins) + f" {cell}")
        readings = {"off": CODE_OFF, "ref": REFERENCE, "healthy": 0}
        if kind == "serpentine":
            readings["open"] = OPEN_SECTION
        else:
            readings.update({tag: k for k, (tag, _r) in LEAK_DEFECTS.items()})
        for name, idx in readings.items():
            if kind == "serpentine":
                measure[f"{cell}_{name}_i"] = f"-i(vi_{cell})[{idx}]"
                measure[f"{cell}_{name}_vsense"] = f"v(bus_{cell}_sp)[{idx}] - v(bus_{cell}_sn)[{idx}]"
            else:
                measure[f"{cell}_{name}_i"] = f"i(vi_{cell})[{idx}]"
    analyses = ["op", f"dc Vcode 0 {CODE_OFF} 1"]
    return lines, analyses, measure


#: The four-terminal serpentine decks fall into ngspice's gmin-stepping
#: fallback below `gmin = 1e-12` at the hot fast corners (timing out at the
#: fleet's 60 s unit budget at `1e-14`; 1 s at `1e-12`); their readings are microamps, so the larger shunt
#: does not touch them, but their open-bus current is solver-limited (~`gmin`
#: x V_DD). The leakage banks converge at `1e-16`; the `rf_infra` decks use
#: `1e-18`, so a leakage reading below ~0.1 pA is solver-limited here.
SOLVER_OPTIONS = {
    "serpentine": ["abstol=1e-14", "gmin=1e-12", "reltol=1e-6"],
    "leakage": ["abstol=1e-15", "gmin=1e-16", "reltol=1e-6"],
}

NOTES = {
    "comb": [
        "Readings are the current the 0 V-referenced bus instrument sources into bus_a with comb B tied to vbias = 0 V and the bus at V_DD of the PVT point (the screening bias for a short): off = open-bus code, ref = member 16 (DUT-omitted open stub), healthy = section 0, weak = section 1 with a 100 GOhm injected short, hard = section 2 with a 1 MOhm injected short.",
        "The layout netlist carries no comb-to-comb element (a comb is metal, not a device), so a healthy section reads the selector floor by construction; what the bench settles is whether an injected short of a given strength rises above that floor. The injected resistances are the bench's, not a spec bound or a claim about real defect resistance.",
        "Signed as ngspice reports i(Vi_*): positive is current flowing from the bias source into the bus pin.",
    ],
    "serpentine": [
        "4-terminal reading: V_DD in series with 100 kOhm drives bus_fp, bus_fn returns to 0 V, the sense lines bus_sp / bus_sn sit behind 1 GOhm voltmeters. <cell>_<code>_i is the force current (A, positive into the array) and _vsense the sense voltage v(bus_sp) - v(bus_sn); the section resistance is _vsense / _i (post-processing: a record has the two columns).",
        "Codes: healthy = section 0, open = section 1 with its serpentine body replaced by 1 TOhm, ref = member 16 (Kelvin short: the four stubs joined), off = open-bus code (no path: force current is the selector floor).",
        "Solver floor: gmin = 1e-12 S, so off_i (the open-bus force current) is gmin x V_DD-limited and is reported as such, not as a leakage measurement.",
        "The marked Metal2 lead resistors (rm2 at 2 um x 0.4 um) sit in the force legs, outside the sense taps, so they appear in neither the healthy nor the Kelvin-short sense reading.",
    ],
    "moscap": [
        "Readings are the current the bias source delivers to the bus pin with the gate bus at V_DD of the PVT point (the screening bias); source/drain/well bars tie to vss. off = open-bus code, ref = member 16 (DUT-omitted open stub), healthy = section 0, weak = section 1 with a 100 GOhm injected gate-to-vss leak, hard = section 2 with a 1 MOhm leak.",
        "The injected resistances are the bench's, not a spec bound or a claim about real gate-oxide defects. The thick-oxide array is read at the same V_DD: the 3.3 V selector cannot pass more, so DEF-GO 06v0 is bias-limited (below its 6.0 V rating).",
    ],
    "mim": [
        "Readings are the current the bias source delivers to the bottom-plate bus with the common top plate (vbias) at 0 V and the bus at V_DD of the PVT point: off = open-bus code, ref = member 16 (DUT-omitted open stub), healthy = section 0, weak = section 1 with a 100 GOhm injected plate-to-plate leak, hard = section 2 with a 1 MOhm leak.",
        "The injected resistances are the bench's, not a spec bound or a claim about real dielectric defects.",
    ],
    "bias-moscap": [
        "<cell>_<role>_bNN is the current into the bus pin at bias = NN/10 * V_DD of the point; sec = section 0 (defect-free), ref = member 16 (open stub). The bias axis stops at V_DD: above it the selector's PMOS well forward-biases, so the 3.3 V selector, not the cell, bounds the screening bias.",
        "Screening-bias rule applied by the bench: the screening bias of an array is the largest bias the selector passes, V_DD of the point, because the leakage a defect adds grows with bias while the selector floor does not rise above the ref curve. DEF-GO 06v0 is therefore bias-limited (V_DD, not its 6.0 V rating).",
    ],
    "bias-mim": [
        "<cell>_<role>_bNN is the current into the bus pin at bias = NN/10 * V_DD of the point; sec = section 0 (defect-free), ref = member 16 (open stub), common top plate at 0 V.",
        "Screening-bias rule applied by the bench: the largest bias the selector passes, V_DD of the point (the 3.3 V selector, not the MIM, bounds it).",
    ],
}


def manifest(exp: str, spec: dict, analyses: list[str], measure: dict[str, str]) -> dict:
    kind = spec["kind"]
    return {
        "name": f"def_arrays_{exp}",
        "netlist": f"{exp}.spice",
        "description": f"{spec['structure_id']} array readout: " + spec["question"],
        "claim": f"Across the mandated PVT matrix the {spec['structure_id']} readout described in the question is characterized. This is a simulation of measurability (above the selector floor, distinguishable from the on-die reference); it is not a claim about silicon or about PDK model accuracy.",
        "netlist_provenance": "schematic",
        "nominal_supply_v": 3.3,
        "supply_tolerance": 0.1,
        "temperatures_c": [-40, 27, 125],
        "corners": ["mos"],
        "analyses": analyses,
        "measure": measure,
        "options": SOLVER_OPTIONS["serpentine" if kind == "serpentine" else "leakage"],
        "checks": {},
        "evidence": {
            "record_kind": "characterization",
            "data_provenance": "simulated: ngspice dc sweep of the layout generator's schematic netlist (layout/def_arrays/build/def_arrays.spice, klt lvs-matched to GDS; defects injected by sim/benches/def_arrays/render.py) through klt sim on the batch fleet, GF180MCU-D open_pdks f6eeac7",
            "structure_id": spec["structure_id"],
            "question": spec["question"],
            "on_die_reference": spec["reference"],
            "claim_scope": "measurability",
            "notes": NOTES[kind],
        },
    }


def render(spice_text: str) -> dict[str, tuple[str, str]]:
    blocks = subckt_blocks(spice_text)
    out = {}
    for exp, spec in EXPERIMENTS.items():
        kind = spec["kind"]
        body: list[str] = []
        for cell in spec["cells"]:
            lines = simulation_form(blocks[cell])
            if kind in ("comb", "serpentine", "moscap", "mim"):
                lines = inject(kind, cell, lines)
            body += lines
        body += simulation_form(blocks["bus_isolate"])
        stim, analyses, measure = stimulus(exp, spec, blocks)
        header = [
            f"* {exp}: {spec['structure_id']} bench netlist fragment -- GENERATED by",
            "* sim/benches/def_arrays/render.py from layout/def_arrays/build/def_arrays.spice",
            "* (klt lvs-matched to def_arrays.gds), with the bench's injected defects.",
        ]
        fragment = "\n".join(header + body + [""] + stim) + "\n"
        tb = json.dumps(manifest(exp, spec, analyses, measure), indent=2) + "\n"
        out[exp] = (fragment, tb)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 if a committed file is stale")
    args = parser.parse_args()
    rendered = render(LAYOUT_SPICE.read_text())
    stale = 0
    for exp, (fragment, tb) in rendered.items():
        for name, text in ((f"{exp}.spice", fragment), ("tb.json", tb)):
            path = HERE / exp / "testbench" / name
            if args.check:
                if not path.is_file() or path.read_text() != text:
                    print(f"stale: {path.relative_to(ROOT)} (run sim/benches/def_arrays/render.py)")
                    stale += 1
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                print(f"wrote {path.relative_to(ROOT)}")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
