# SPDX-License-Identifier: Apache-2.0
"""Extract the line-body-omitted RF-TL bank and render its paired timing bench."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from klayout import db

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from layout.rf_char_mvp.primitives import write_deterministic_gds
from layout.toolchain_pin import check_klt_capabilities, klt_version, run_klt
from layout.verify_common import lvs_request, subckt_header_pins
from sim.benches.rf_tl import render
from sim.harness.pdk import find_pdk

CELL = "rf_tl_attach"
BUILD = ROOT / "layout/rf_passives/build"


def omit_bodies(layout, top, cell):
    """Keep both ends, shields and readouts in place. Modify only an extraction copy."""
    if layout.dbu != 0.001:
        raise ValueError("expected nm database units")
    # Slot markers are cuts in the field model. Materialize those holes for
    # Magic, whose import style otherwise ignores GDS 36/3.
    for metal, mask in ((46, (110, 14)), (81, (110, 15)), (36, (36, 3))):
        shapes = top.shapes(layout.layer(metal, 0))
        marker = top.shapes(layout.layer(*mask))
        region = db.Region(shapes)
        cuts = db.Region(marker).merged()
        if metal != 36:
            family = "Metal4" if metal == 46 else "Metal5"
            lines = [v for v in cell["lines"].values() if v["metal"] == family]
            if cuts.count() != len(lines) or not (cuts - region).is_empty():
                raise ValueError(f"{family}: missing marked body metal")
            for line in lines:
                x, y = line["first_leg_nm"]
                body = cuts.interacting(db.Region(db.Box(x, y + 5, x + 5, y + 10)))
                if body.area() != line["length_nm"] * line["width_nm"]:
                    raise ValueError(f"{family}: wrong marked body area at {x},{y}")
        kept = region - cuts
        shapes.clear()
        shapes.insert(kept)
        marker.clear()

    # These Kelvin leads are continuous metal. Extract their parasitics as
    # part of the landing, with the external force and sense ports left open.
    top.shapes(layout.layer(110, 13)).clear()
    labels = top.shapes(layout.layer(42, 10))
    for shape in list(labels.each()):
        if shape.is_text() and shape.text.string.startswith(("force_", "sense_")):
            shape.delete()

    # Put the simulation terminals on the line metal itself, one 5 nm grid
    # step inside its cut face. The blank has a single shorted landing net.
    for tag, desc in (cell["lines"] | cell["references"]).items():
        metal = 46 if desc["metal"] == "Metal4" else 81
        for side in ("a", "b"):
            name = f"sense_{side}_{tag}"
            if name in cell["pins_nm"]:
                x, sense_y = cell["pins_nm"][name]
                y = sense_y + 1000 - 5
                face = db.Region(db.Box(x - 5, y - 5, x + 5, y))
                if not (face - db.Region(top.shapes(layout.layer(metal, 0)))).is_empty():
                    raise ValueError(f"{name}: missing line-end landing")
                top.shapes(layout.layer(metal, 10)).insert(db.Text(name, x, y))


def extracted_bank(spice, resistance, pins):
    """Canonicalize Magic card order and obtain the pin-anchored LVS projection."""
    spice = spice.replace("\n+ ", " ")
    ports = subckt_header_pins(spice, CELL)
    if ports is None or len(ports) != len(pins) or set(ports) != set(pins):
        raise ValueError("Magic ports differ from the RF-TL bank")
    # Magic assigns its .tN and .nN suffixes in traversal order. Coordinates
    # in the resistance extraction identify the same terminal on replay.
    names = {}
    for row in resistance.splitlines():
        if row.startswith("rnode "):
            _, quoted, _, _, x, y, _ = row.split()
            name = quoted.strip('"')
            if name not in pins:
                names[name] = f"{name.split('.')[0]}.at_{x}_{y}"
    if len(names) != len(set(names.values())):
        raise ValueError("ambiguous extracted node coordinates")
    # A resistance partition must actually connect each device terminal back
    # to its tap. Grouping nodes by Magic's name suffix could hide an open.
    neighbors = {}
    devices, capacitors, resistors = [], [], []
    for line in render.subckt_blocks(spice)[CELL][1:-1]:
        row = [names.get(token, token) for token in line.split()]
        if row[0].startswith("X"):
            devices.append(row[1:])
        elif row[0][0] in "RC":
            a, b, value = row[1:]
            card = " ".join([*sorted((a, b)), value])
            if row[0][0] == "C":
                capacitors.append(card)
            else:
                resistors.append(card)
                neighbors.setdefault(a, set()).add(b)
                neighbors.setdefault(b, set()).add(a)
        else:
            raise ValueError(f"unexpected Magic card: {line}")

    node_pin = {}
    for pin in pins:
        if pin.startswith("sense_a_") and pin not in neighbors:
            raise ValueError(f"{pin}: missing distributed attach resistance")
        stack = [pin]
        while stack:
            net = stack.pop()
            if net in node_pin:
                if node_pin[net] != pin:
                    raise ValueError(f"extracted resistance joins {pin} to {node_pin[net]}")
                continue
            node_pin[net] = pin
            stack.extend(neighbors.get(net, ()))
    if neighbors.keys() - node_pin.keys():
        raise ValueError("unconnected attach resistance network")

    header = [".subckt " + CELL + " " + " ".join(ports)]
    model, projection = header.copy(), header.copy()
    for i, device in enumerate(sorted(devices)):
        model.append(" ".join([f"X{i}", *device]))
        projection.append(" ".join([f"X{i}", *(node_pin.get(n, n) for n in device[:4]), *device[4:]]))
    for prefix, cards in (("R", resistors), ("C", capacitors)):
        model.extend(f"{prefix}{i} {card}" for i, card in enumerate(sorted(cards)))
    return ports, [*model, ".ends"], [*projection, ".ends"]


def extract(source, cell, directory):
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != cell["gds_sha256"]:
        raise ValueError("RF-TL GDS differs from the verified layout manifest")
    pdk = find_pdk()
    if pdk.version != json.loads((ROOT / "sim/toolchain.json").read_text())["pdk_version"]:
        raise ValueError("RF-TL extraction requires the pinned GF180MCU-D PDK")
    check_klt_capabilities()
    layout = db.Layout()
    layout.read(str(source))
    top = layout.cell("rf_tl")
    top.flatten(-1, True)
    top.name = CELL
    omit_bodies(layout, top, cell)
    view = directory / f"{CELL}.gds"
    view_digest = write_deterministic_gds(layout, view)
    pins = [p for p in cell["pins_nm"] if not p.startswith("force_")]
    taps = [p for p in pins if p.startswith("sense_")]
    script = directory / "extract.tcl"
    script.write_text("\n".join([
        "drc off", f"gds read {view.name}", f"load {CELL}", "select top cell",
        "extract style ngspice()", "extract do capacitance", "extract do coupling",
        "extresist threshold 0", "extresist minres 0", "extresist mindelay 0",
        "extresist simplify off", *(f"extresist include {tap}" for tap in taps),
        "extract do resistance", "extract all", "ext2spice lvs", "ext2spice cthresh 0",
        "ext2spice merge none", "ext2spice extresist on",
        f"ext2spice -o bank.spice {CELL}", "quit -noprompt", "",
    ]))
    tech = pdk.path / "libs.tech/magic"
    proc = subprocess.run(
        ["magic", "-dnull", "-noconsole", "-rcfile", str(tech / "gf180mcuD.magicrc"), script.name],
        cwd=directory, env={**os.environ, "PDK_ROOT": str(pdk.path.parent)},
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=True,
    )
    if "Error" in proc.stdout or f"Nets output: {len(taps)} " not in proc.stdout:
        raise ValueError(f"incomplete Magic extraction:\n{proc.stdout}")
    ports, model, devices = extracted_bank(
        (directory / "bank.spice").read_text(), (directory / f"{CELL}.res.ext").read_text(), pins
    )
    equivalent = directory / "devices.spice"
    equivalent.write_text("\n".join(devices) + "\n")
    request = lvs_request(view, equivalent, CELL, ports,
                          classes={"nfet": ["L", "W"], "pfet": ["L", "W"]},
                          device_map={"nfet_03v3": "nfet", "pfet_03v3": "pfet"})
    report = run_klt(["lvs", "-"], request=request)
    if report["status"] != "match" or report["error_count"] != 0:
        raise ValueError(f"device projection fails LVS: {report['status']}")
    stamp = {
        "source_gds_sha256": digest, "omitted_view_sha256": view_digest,
        "pdk": pdk.version, "magic": next(s for s in proc.stdout.splitlines() if s.startswith("Magic ")),
        "tech_sha256": hashlib.sha256((tech / "gf180mcuD.tech").read_bytes()).hexdigest(),
        "klt": klt_version(), "lvs": report["counts"],
    }
    return ports, ["* " + json.dumps(stamp, sort_keys=True), *model]


def experiment(cell, ports, model, *, fine=False):
    lines = cell["lines"]
    tags = [*lines, *cell["references"]]
    field = json.loads(render.FIELD_RECORD.read_text())
    loads = render.field_loads(cell, field)
    bank = render.subckt_blocks((BUILD / "rf_tl.spice").read_text())["rf_tl"]
    bodies = [card for card in bank if card.startswith("Xline_")]
    if {card.split()[0][6:] for card in bodies} != set(lines):
        raise ValueError("layout reference lacks a line body")

    # Three circuits share the same extracted bank. In the bridge control the
    # remote landing loads the tap but there is no meander resistance or C.
    cards = [
        *model, (HERE / "cbcm/stimulus/tl_cbcm_stimulus.spice").read_text().rstrip(),
        "Xstim vdd phi1 phi2 0 tl_cbcm_stimulus",
        "Vmode mode 0 PWL(0 0 80n {vdd_val} 100n {vdd_val} 100.2n 0)",
        ".param line_case=0", ".if (line_case == 2)", *bodies,
        *(card for tag in lines for card in render.pi_caps(tag, loads[tag])),
        ".elseif (line_case == 1)",
        *(f"Vbridge_{tag} sense_a_{tag} sense_b_{tag} 0" for tag in lines),
        ".else",
        *(f"Rbleed_{tag} sense_b_{tag} 0 1e12" for tag in lines),
        ".endif",
    ]
    nets = {"vss": "0"}
    for tag in tags:
        nets.update({f"sel_{tag}": "vdd", f"analog_{tag}": "mode", f"isup_{tag}": "vdd"})
        cards.append(f"Cout_{tag} count_{tag} 0 10f")
    cards.append("Xbank " + " ".join(nets.get(pin, pin) for pin in ports) + " " + CELL)

    save = "save v(vdd) " + " ".join(f"v(sense_a_{tag}) v(count_{tag})" for tag in tags)
    step = "5p" if fine else "10p"
    analyses, measure, checks = [], {}, {}
    for i, case in enumerate(("open", "bridge", "loaded")):
        if i:
            analyses.extend(["destroy $curplot", f"alterparam line_case={i}", "reset"])
        analyses.extend([save, f"tran {step} 680n 0 {step} uic", "let mid = v(vdd)[length(time)-1]/2"])
        for tag in tags:
            # The ring and divided output share the same settled window.
            analyses.extend([
                f"meas tran raw trig v(sense_a_{tag}) val=$&mid rise=1 td=240n "
                f"targ v(sense_a_{tag}) val=$&mid rise=33 td=240n",
                f"meas tran divided trig v(count_{tag}) val=$&mid rise=1 td=240n "
                f"targ v(count_{tag}) val=$&mid rise=2 td=240n",
                "let freq = 32/raw", "let ratio = divided*freq",
                f"set hz_{case}_{tag} = $&freq", f"set ratio_{case}_{tag} = $&ratio",
            ])
            measure[f"hz_{case}_{tag}"] = f"$hz_{case}_{tag}"
            measure[f"divide_{case}_{tag}"] = f"$ratio_{case}_{tag}"
            checks[f"divide_{case}_{tag}"] = {"min": 31.9, "max": 32.1}
        for tag, line in lines.items():
            ref = line["reference"]
            measure[f"delta_ps_{case}_{tag}"] = (
                f"0.5e12*(1/m_hz_{case}_{tag}-1/m_hz_{case}_{ref})"
            )
            if case == "loaded":
                checks[f"delta_ps_{case}_{tag}"] = {"min": 1}
    manifest = {
        "name": "rf_tl_attach", "netlist": "attach.spice",
        "netlist_provenance": "extracted (Magic GF180MCU-D, full bank coupling and distributed attach resistance)",
        "claim": "Each extracted RF-TL head oscillates and divides by 32 with its line body absent or restored.",
        "options": ["klu", "method=gear", "reltol=2e-5" if fine else "reltol=1e-4"],
        "analyses": analyses, "measure": measure, "checks": checks,
        "evidence": {
            "structure_id": "RF-TL", "claim_scope": "measurability",
            "question": "How much half-period shift remains between each head and its adjacent reference when the marked meander is removed?",
            "on_die_reference": "The physical line-omitted head shared by the two lengths of the same metal and shield type.",
            "notes": [
                "The open case disconnects the far landing (1 Tohm numerical return). The zero-volt bridge control retains both landing loads. The loaded case restores the field-solved pi capacitance and the PDK line resistor at the two cut faces.",
                "All twelve heads have ideal supply rails, 6.25 MHz clocks and 10 fF count loads. Device geometry and coupling come from the flattened bank. Distributed routing resistance is extracted on the attachment nets. Magic treats dummy fill as non-electrical.",
                "Each frequency averages 32 raw periods after 240 ns. The 1 ps loaded-shift check detects an absent line. Absolute screening separately compares delay to ten times the attach and mismatch floor.",
            ],
        },
    }
    return {"attach.spice": "\n".join(cards) + "\n", "tb.json": json.dumps(manifest, indent=2) + "\n"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gds", type=Path, default=BUILD / "cells/rf_tl.gds")
    parser.add_argument("--out", type=Path, help="output testbench directory")
    parser.add_argument("--fine", action="store_true", help="halve the maximum step and tighten reltol")
    args = parser.parse_args()
    cell = json.loads((BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    with TemporaryDirectory() as temp:
        ports, model = extract(args.gds, cell, Path(temp))
    files = experiment(cell, ports, model, fine=args.fine)
    bench = HERE / "attach"
    out = args.out or ((bench / "fine" if args.fine else bench) / "testbench")
    out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (out / name).write_text(content)


if __name__ == "__main__":
    main()
