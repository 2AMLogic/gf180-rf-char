# SPDX-License-Identifier: Apache-2.0
"""Extract the line-body-omitted RF-TL bank and render its paired timing bench."""

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from collections import defaultdict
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
    landings, bodies = {}, {}
    for metal, mask in ((46, (110, 14)), (81, (110, 15)), (36, (36, 3))):
        shapes = top.shapes(layout.layer(metal, 0))
        marker = top.shapes(layout.layer(*mask))
        region = db.Region(shapes)
        cuts = db.Region(marker).merged()
        if metal != 36:
            family = "Metal4" if metal == 46 else "Metal5"
            lines = {t: v for t, v in cell["lines"].items() if v["metal"] == family}
            if cuts.count() != len(lines) or not (cuts - region).is_empty():
                raise ValueError(f"{family}: missing marked body metal")
            for tag, line in lines.items():
                x, y = line["first_leg_nm"]
                body = cuts.interacting(db.Region(db.Box(x, y + 5, x + 5, y + 10)))
                bodies[tag] = body
                if body.area() != line["length_nm"] * line["width_nm"]:
                    raise ValueError(f"{family}: wrong marked body area at {x},{y}")
        kept = region - cuts
        if metal != 36:
            landings[metal] = kept.merged()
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
                sense = db.Region(db.Box(x - 5, sense_y - 5, x + 5, sense_y + 5))
                landing = landings[metal].interacting(sense)
                edge = landing.bbox().top
                face = db.Region(db.Box(x - 5, edge - 10, x + 5, edge))
                if landing.count() != 1 or not (face - landing).is_empty():
                    raise ValueError(f"{name}: missing line-end landing")
                if tag in bodies and not (face.moved(0, 10) - bodies[tag]).is_empty():
                    raise ValueError(f"{name}: landing does not abut the omitted body")
                top.shapes(layout.layer(metal, 10)).insert(db.Text(name, x, edge - 5))


def extracted_bank(spice, capacitance, resistance, pins):
    """Canonicalize Magic card order and obtain the pin-anchored LVS projection."""
    spice = spice.replace("\n+ ", " ")
    ports = subckt_header_pins(spice, CELL)
    if ports is None or len(ports) != len(pins) or set(ports) != set(pins):
        raise ValueError("Magic ports differ from the RF-TL bank")
    # Magic assigns its .tN and .nN suffixes in traversal order. Coordinates
    # in the resistance extraction identify the same terminal on replay.
    names, weights = {}, {}
    for row in resistance.splitlines():
        if row.startswith("rnode "):
            _, quoted, _, weight, x, y, _ = row.split()
            name = quoted.strip('"')
            pin = name.split('.')[0]
            if name not in pins:
                names[name] = f"{pin}.at_{x}_{y}"
            # Magic accumulates the rnode weights in single precision and in
            # traversal order. Keep 0.1 aF resolution for their relative shares.
            weights.setdefault(pin, {})[names.get(name, name)] = round(float(weight), 1)
    if len(names) != len(set(names.values())):
        raise ValueError("ambiguous extracted node coordinates")
    # A resistance partition must actually connect each device terminal back
    # to its tap. Grouping nodes by Magic's name suffix could hide an open.
    neighbors = {}
    devices, resistors = [], []
    for line in render.subckt_blocks(spice)[CELL][1:-1]:
        row = [names.get(token, token) for token in line.partition(";")[0].split()]
        if row[0].startswith("X"):
            devices.append(row[1:])
        elif row[0][0] == "R":
            a, b, value = row[1:]
            resistors.append(" ".join([*sorted((a, b)), value]))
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

    # Use the flat C-only export as the charge budget. The resistance export
    # adds rnode capacitances to the original lumped node. Allocate its
    # substrate load only once, in proportion to Magic's rnode weights.
    capacitors = distribute_caps(capacitance, weights)
    header = [".subckt " + CELL + " " + " ".join(ports)]
    model, projection = header.copy(), header.copy()
    for i, device in enumerate(sorted(devices)):
        model.append(" ".join([f"X{i}", *device]))
        projection.append(" ".join([f"X{i}", *(node_pin.get(n, n) for n in device[:4]), *device[4:]]))
    for prefix, cards in (("R", resistors), ("C", capacitors)):
        model.extend(f"{prefix}{i} {card}" for i, card in enumerate(sorted(cards)))
    return ports, [*model, ".ends"], [*projection, ".ends"]


def flat_capacitances(extraction, spice):
    """Read the PDK capacitances in fF and check every pair against the flat SPICE export."""
    expected = defaultdict(float)
    observed = defaultdict(float)
    records = [line.split() for line in extraction.splitlines() if line.strip()]
    _, _, cap_scale, _ = next(r for r in records if r[0] == "scale")
    substrate, = [r[1].strip('"') for r in records if r[0] == "substrate"]
    if substrate != "vss":
        raise ValueError("expected the RF-TL substrate on vss")
    for row in records:
        if row[0] == "node":
            a, b = row[1].strip('"'), substrate
        elif row[0] == "cap":
            a, b = row[1].strip('"'), row[2].strip('"')
        else:
            continue
        expected[tuple(sorted((a, b)))] += float(row[3]) * float(cap_scale) / 1000
    for line in spice.splitlines():
        if line.startswith("C"):
            _, a, b, value = line.partition(";")[0].split()
            unit = value[-1] if value[-1].isalpha() else ""
            ff = float(value.removesuffix(unit)) * {"": 1e15, "p": 1e3, "f": 1, "a": 1e-3}[unit]
            observed[tuple(sorted((a, b)))] += ff
    if expected.keys() != observed.keys():
        raise ValueError("flat SPICE capacitance pairs differ from extraction")
    for pair in expected:
        # ext2spice rounds at the fifth decimal in its chosen engineering unit.
        # esSIvalue prints nonzero loads below 1 aF as literal zero.
        if observed[pair] == 0 and abs(expected[pair]) < 1e-3:
            continue
        if not math.isclose(expected[pair], observed[pair], abs_tol=1e-5, rel_tol=6e-5):
            raise ValueError(f"{pair}: extracted {expected[pair]} fF, SPICE {observed[pair]} fF")
    return expected


def distribute_caps(capacitance, weights):
    cards = []
    distributed = set()
    for (a, b), cap in capacitance.items():
        pin = a if b == "vss" else b if a == "vss" else None
        parts = weights.get(pin, {})
        if len(parts) <= 1:
            cards.append(f"{a} {b} {cap:.12g}f")
            continue
        total = math.fsum(parts.values())
        if total <= 0 or min(parts.values()) < 0 or pin in distributed:
            raise ValueError(f"{pin}: invalid substrate capacitance partition")
        distributed.add(pin)
        for node, weight in parts.items():
            cards.append(f"{node} vss {cap * weight / total:.12g}f")
    if distributed != {pin for pin, nodes in weights.items() if len(nodes) > 1}:
        raise ValueError("missing substrate capacitance on a distributed attachment")
    return cards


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
        "extract do resistance", "extract all", "ext2spice lvs", "ext2spice hierarchy off",
        "ext2spice subcircuit top on", "ext2spice merge none",
        "ext2spice extresist off", "ext2spice cthresh 0", f"ext2spice -o caps.spice {CELL}",
        "ext2spice extresist on", "ext2spice cthresh infinite",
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
    capacitance = flat_capacitances(
        (directory / f"{CELL}.ext").read_text(), (directory / "caps.spice").read_text()
    )
    ports, model, devices = extracted_bank(
        (directory / "bank.spice").read_text(), capacitance,
        (directory / f"{CELL}.res.ext").read_text(), pins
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
        "klt": klt_version(), "lvs": report["counts"], "checked_capacitance_pairs": len(capacitance),
    }
    return ports, ["* " + json.dumps(stamp, sort_keys=True), *model]


def line_body_cases(cell, loads):
    """Restore the field-loaded lines, bridge their cut faces, or leave them open."""
    lines = cell["lines"]
    bank = render.subckt_blocks((BUILD / "rf_tl.spice").read_text())["rf_tl"]
    bodies = [card for card in bank if card.startswith("Xline_")]
    if {card.split()[0][6:] for card in bodies} != set(lines):
        raise ValueError("layout reference lacks a line body")

    return [
        ".if (line_case == 2)", *bodies,
        *(card for tag in lines for card in render.pi_caps(tag, loads[tag])),
        ".elseif (line_case == 1)",
        *(f"Vbridge_{tag} sense_a_{tag} sense_b_{tag} 0" for tag in lines),
        ".else",
        *(f"Rbleed_{tag} sense_b_{tag} 0 1e12" for tag in lines),
        ".endif",
    ]


def experiment(cell, ports, model, *, fine=False):
    lines = cell["lines"]
    tags = [*lines, *cell["references"]]
    field = json.loads(render.FIELD_RECORD.read_text())
    loads = render.field_loads(cell, field)
    # Three circuits share the same extracted bank. In the bridge control the
    # remote landing loads the tap but there is no meander resistance or C.
    cards = [
        *model, (HERE / "cbcm/stimulus/tl_cbcm_stimulus.spice").read_text().rstrip(),
        "Xstim vdd phi1 phi2 0 tl_cbcm_stimulus",
        "Vmode mode 0 PWL(0 0 80n {vdd_val} 100n {vdd_val} 100.2n 0)",
        ".param line_case=0", *line_body_cases(cell, loads),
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
                f"meas tran raw_{tag} trig v(sense_a_{tag}) val=$&mid rise=1 td=240n "
                f"targ v(sense_a_{tag}) val=$&mid rise=33 td=240n",
                f"meas tran divided_{tag} trig v(count_{tag}) val=$&mid rise=1 td=240n "
                f"targ v(count_{tag}) val=$&mid rise=2 td=240n",
                f"let freq_{tag} = 32/raw_{tag}", f"let ratio_{tag} = divided_{tag}*freq_{tag}",
                f"set hz_{case}_{tag} = $&freq_{tag}", f"set ratio_{case}_{tag} = $&ratio_{tag}",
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
        "name": "rf_tl_attach_fine" if fine else "rf_tl_attach", "netlist": "attach.spice",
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
    out = args.out or HERE / ("attach_fine" if args.fine else "attach") / "testbench"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (out / name).write_text(content)


if __name__ == "__main__":
    main()
