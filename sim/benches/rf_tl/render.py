# SPDX-License-Identifier: Apache-2.0
"""Render the RF-TL functional benches from the same cells used for LVS."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from layout.netlist import subckt_blocks
from sim.benches.rf_tl.ring import ring

BUILD = ROOT / "layout/rf_passives/build"
FIELD_RECORD = HERE / "field/records/20261230-rf-tl-3d-fine/results.json"


def kelvin(blocks, cell):
    """Apply 100 µA between the two force ports of each line and its short."""
    netlist = [line for block in blocks.values() for line in block]
    # Give idle nodes a DC path to avoid transient-op fallback. The shunts
    # also load the force and sense nodes, contributing to the measured
    # deficit. The passing grid returns at least 99.9897% (99% limit).
    netlist.append(".option rshunt=1e9")
    netlist.append("Vdd vdd 0 {vdd_val}")
    nets = {"vss": "0", "vdd": "vdd", "phi1": "vdd", "phi2": "0"}
    measure, checks = {}, {}
    for tag in (*cell["lines"], *cell["references"]):
        nets.update({f"sel_{tag}": "0", f"analog_{tag}": "vdd", f"isup_{tag}": "vdd"})
        netlist.extend(
            [
                f"Iforce_{tag} 0 force_a_{tag} 100u",
                f"Vreturn_{tag} force_b_{tag} 0 {{vdd_val/2}}",
            ]
        )
        measure[f"returned_{tag}"] = f"i(vreturn_{tag})/100u"
        checks[f"returned_{tag}"] = {"min": 0.99, "max": 1.01}
        if tag in cell["lines"]:
            length_mm = cell["lines"][tag]["length_nm"] / 1e6
            measure[f"r_{tag}"] = f"(v(sense_a_{tag}) - v(sense_b_{tag}))/100u"
            measure[f"ohm_per_mm_{tag}"] = f"m_r_{tag}/{length_mm:g}"
        else:
            measure[f"force_short_ohm_{tag}"] = f"(v(force_a_{tag}) - v(force_b_{tag}))/100u"
    for ref in cell["references"]:
        group = ref.removeprefix("ref_")
        measure[f"delta_ohm_per_mm_{group}"] = f"(m_r_{group}_3mm - m_r_{group}_1mm)/2"
        measure[f"length_ratio_{group}"] = f"m_r_{group}_3mm/(3*m_r_{group}_1mm)"
        checks[f"length_ratio_{group}"] = {"min": 0.99, "max": 1.01}
        # A factor of two in sheet resistance or a swapped metal must fail.
        # Nominal sheet R, process and temperature coefficients are from
        # the PDK rm4 / tm11k sections. See the bounds in the README.
        lo, hi = (25, 70) if group.startswith("m4") else (11, 35)
        checks[f"delta_ohm_per_mm_{group}"] = {"min": lo, "max": hi}
    pins = blocks["rf_tl"][0].split()[2:]
    netlist.append("Xbank " + " ".join(nets.get(pin, pin) for pin in pins) + " rf_tl")
    manifest = {
        "name": "rf_tl_kelvin",
        "description": "Four-wire read of the eight lines with the ring stopped and the unselected CBCM branch presented with an active charge phase.",
        "claim": "The four-terminal schematic returns the applied current within 1% and resolves the 3 mm minus 1 mm resistance increment in each metal and shield group.",
        "netlist": "kelvin.spice",
        "netlist_provenance": "schematic (rf_tl.spice, matched by LVS)",
        "analyses": ["op"],
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-TL",
            "claim_scope": "measurability",
            "question": "Does the Kelvin port read the resistance of the selected line with its ring driver disabled?",
            "on_die_reference": "The shorted line-omitted head for the same metal and shield and the 3 mm minus 1 mm differential.",
            "notes": [
                "The denominator is the applied 100 µA. returned_* checks the fraction collected at the opposite force pad, including the effect of the 1 GΩ numerical shunts on the force and sense nodes.",
                "force_short_ohm_* includes both force leads. The 1% return-current and length-scaling limits are bench checks. Values use PDK sheet resistance and its temperature coefficient.",
            ],
        },
    }
    return netlist, manifest


def field_loads(cell, field):
    """Bind the line-body capacitances to the layout and its local references."""
    solutions = field["lines"]
    if field["gds_sha256"] != cell["gds_sha256"] or solutions.keys() != cell["lines"].keys():
        raise ValueError("RF-TL field record does not cover the current bank")
    loads = {}
    for tag, line in cell["lines"].items():
        if line["reference"] != solutions[tag]["reference"] or line["reference"] not in cell["references"]:
            raise ValueError(f"{tag}: field reference differs from layout")
        loads[tag] = solutions[tag]["folded"]["capacitance_fF"]
    return loads


def pi_caps(tag, c_ff, nets=None):
    cards = []
    for side in ("a", "b"):
        pin = f"sense_{side}_{tag}"
        node = nets.get(pin, pin) if nets else pin
        cards.append(f"Cline_{side}_{tag} {node} 0 {c_ff / 2:.9g}f")
    return cards


def cbcm(blocks, cell, loads):
    """Read each marked conductor through its own bank ports against its local blank."""
    cards = [card for block in blocks.values() for card in block]
    stimulus = HERE / "cbcm/stimulus/tl_cbcm_stimulus.spice"
    cards.extend(stimulus.read_text().splitlines())
    cards.append("Xstimulus vdd phi1 phi2 0 tl_cbcm_stimulus")
    nets = {"vss": "0"}
    analyses = ["tran 0.1n 590n 0 0.1n", "let supply = v(vdd)[length(time)-1]"]
    measure, checks = {}, {}
    for tag in (*cell["lines"], *cell["references"]):
        # Independent zero-volt sense sources observe branch supply current.
        cards.append(f"Vread_{tag} isup_{tag} vdd 0")
        nets.update({f"sel_{tag}": "vdd", f"analog_{tag}": "vdd"})
        analyses.append(f"meas tran q_{tag} integ i(vread_{tag}) from=250n to=570n")
        sense = f"sense_b_{tag}" if tag in cell["lines"] else f"sense_a_{tag}"
        for state, time in (("high", 460), ("low", 540)):
            analyses.append(f"meas tran {state}_{tag} find v({sense}) at={time}n")
            measure[f"{state}_{tag}"] = f"{state}_{tag}/supply"
        analyses.append(f"meas tran en_{tag} max v(xbank.xhead_{tag}.ring_en) from=250n to=570n")
        measure[f"ring_en_{tag}"] = f"en_{tag}/supply"
        checks[f"ring_en_{tag}"] = {"max": 0.05}
        checks[f"high_{tag}"] = {"min": 0.95}
        checks[f"low_{tag}"] = {"max": 0.05}

    for tag, line in cell["lines"].items():
        ref = line["reference"]
        c_ff = loads[tag]
        cards.extend(pi_caps(tag, c_ff))
        measure[f"c_ff_{tag}"] = f"(q_{ref}-q_{tag})/(2*supply)*1e15"
        length_mm = line["length_nm"] / 1e6
        measure[f"ff_per_mm_{tag}"] = f"m_c_ff_{tag}/{length_mm:g}"
        measure[f"read_ratio_{tag}"] = f"m_c_ff_{tag}/{c_ff:.9g}"
        checks[f"read_ratio_{tag}"] = {"min": 0.95, "max": 1.05}

    for ref in cell["references"]:
        group = ref.removeprefix("ref_")
        short, long = f"{group}_1mm", f"{group}_3mm"
        delta = loads[long] - loads[short]
        measure[f"delta_c_ff_{group}"] = f"m_c_ff_{long}-m_c_ff_{short}"
        measure[f"delta_ff_per_mm_{group}"] = f"m_delta_c_ff_{group}/2"
        measure[f"delta_ratio_{group}"] = f"m_delta_c_ff_{group}/{delta:.9g}"
        checks[f"delta_ratio_{group}"] = {"min": 0.95, "max": 1.05}
    pins = blocks["rf_tl"][0].split()[2:]
    cards.append("Xbank " + " ".join(nets.get(pin, pin) for pin in pins) + " rf_tl")
    manifest = {
        "name": "rf_tl_cbcm",
        "netlist": "cbcm.spice",
        "netlist_provenance": "schematic (LVS-matched rf_tl bank with 3D field-solved line-body loads)",
        "claim": "Each line charges and discharges through the released head and reads within 5% of its field-solved load against the local blank on ideal rails.",
        "options": ["method=gear", "reltol=1e-4"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-TL", "claim_scope": "measurability",
            "question": "How much capacitance per millimeter does the standalone CBCM read for each finite-pitch meander?",
            "on_die_reference": "The adjacent line-omitted head for each metal/shield pair and the 3 mm minus 1 mm differential.",
            "notes": [
                f"Field input: {FIELD_RECORD.relative_to(ROOT)}. A pi section splits the 3D capacitance equally between the ends of the drawn PDK resistor.",
                "All heads stay in analog mode. Each is independently metered on ideal supplies with open Kelvin ports. Charge is integrated from 250 to 570 ns, spanning two 6.25 MHz cycles between settled dead-time points.",
                "The 5% functional readback and 95%/5% terminal swing checks use the same tolerances as the common-head fixture. Route mismatch, local random mismatch and external bus loading remain outside this bench.",
            ],
        },
    }
    return cards, manifest


def modes(blocks):
    """Exercise the common readout with a known load and its blank twin."""
    netlist = [line for name, block in blocks.items() if name != "rf_tl" for line in block]
    netlist.extend(
        """Vdd vdd 0 {vdd_val}
Vdut isup_d 0 {vdd_val}
Vref isup_r 0 {vdd_val}
Vphi1 phi1 0 PULSE(0 {vdd_val} 5n 0.2n 0.2n 39.8n 160n)
Vphi2 phi2 0 PULSE(0 {vdd_val} 85n 0.2n 0.2n 39.8n 160n)
Vmode analog 0 PWL(0 {vdd_val} 690n {vdd_val} 691n 0)
Xloaded vdd 0 phi1 phi2 vdd analog isup_d tap_d count_d rf_tl_readout
Xblank  vdd 0 phi1 phi2 vdd analog isup_r tap_r count_r rf_tl_readout
Ccontrol tap_d 0 200f
Cout_d count_d 0 10f
Cout_r count_r 0 10f""".splitlines()
    )
    manifest = json.loads((HERE / "modes/testbench/tb.json").read_text())
    return netlist, manifest


def bank(blocks, cell, loads=None):
    """Read the far head and its blank through the bank's own pins and supply rails.

    The far head and its adjacent blank are both selected, which draws more
    rail current than the one-head-at-a-time operation. Both rails carry the drawn Metal3
    resistance from the landing at the first head to every later head, taken
    over the whole placement pitch.
    """
    pins = cell["pins_nm"]
    tags = sorted((*cell["lines"], *cell["references"]), key=lambda tag: pins[f"sel_{tag}"][0])
    width_um = cell["supply_rail_width_nm"] / 1000
    header, *body = blocks["rf_tl"]
    for previous, tag in zip([None, *tags], tags):
        card = f"Xhead_{tag} vdd vss "
        at = next(i for i, line in enumerate(body) if line.startswith(card))
        if previous is None:
            continue
        body[at] = body[at].replace(card, f"Xhead_{tag} vdd_{tag} vss_{tag} ")
        length_um = (pins[f"sel_{tag}"][0] - pins[f"sel_{previous}"][0]) / 1000
        for rail in ("vdd", "vss"):
            start = rail if previous == tags[0] else f"{rail}_{previous}"
            body.insert(at, f"Xrail_{rail}_{tag} {start} {rail}_{tag} rm3 r_length={length_um:g}u r_width={width_um:g}u")

    netlist = [line for name, block in blocks.items() if name != "rf_tl" for line in block]
    netlist.extend([header, *body])
    netlist.extend(
        """Vdd vdd 0 PWL(0 0 100n {vdd_val})
Vdut isup_d 0 PWL(0 0 100n {vdd_val})
Vref isup_r 0 PWL(0 0 100n {vdd_val})
Vphi1 phi1 0 PULSE(0 {vdd_val} 105n 0.2n 0.2n 39.8n 160n)
Vphi2 phi2 0 PULSE(0 {vdd_val} 185n 0.2n 0.2n 39.8n 160n)""".splitlines()
    )
    # The 200 fF fixture switches during phi1. In the geometry run wait
    # until phi1 has fallen (625.2 ns) and before phi2 rises (665 ns).
    switch_ns = 610 if loads is None else 635
    netlist.append(f"Vmode mode 0 PWL(0 0 100n {{vdd_val}} {switch_ns}n {{vdd_val}} {switch_ns + 1}n 0)")
    nets = {"vdd": "vdd", "vss": "0", "phi1": "phi1", "phi2": "phi2"}
    for tag in tags:
        nets.update({f"sel_{tag}": "0", f"analog_{tag}": "vdd", f"isup_{tag}": "vdd"})
    far = tags[-1]
    ref = cell["lines"][far]["reference"]
    for selected, suffix in ((far, "d"), (ref, "r")):
        nets.update(
            {
                f"sel_{selected}": "vdd",
                f"analog_{selected}": "mode",
                f"isup_{selected}": f"isup_{suffix}",
                f"sense_a_{selected}": f"tap_{suffix}",
                f"count_{selected}": f"count_{suffix}",
            }
        )
    experiment = "bank" if loads is None else "bank_field"
    manifest = json.loads((HERE / experiment / "testbench/tb.json").read_text())
    if loads is None:
        netlist.append("Ccontrol tap_d 0 200f")
    else:
        for tag, cap in loads.items():
            netlist.extend(pi_caps(tag, cap, nets))
    netlist.extend(["Cout_d count_d 0 10f", "Cout_r count_r 0 10f"])
    netlist.append("Xbank " + " ".join(nets.get(pin, pin) for pin in header.split()[2:]) + " rf_tl")
    return netlist, manifest


def render():
    blocks = subckt_blocks((BUILD / "rf_tl.spice").read_text())
    cell = json.loads((BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    loads = field_loads(cell, json.loads(FIELD_RECORD.read_text()))
    stimulus = (HERE / "cbcm/stimulus/tl_cbcm_stimulus.spice").read_text().splitlines()
    decks = {}
    experiments = [
        ("kelvin", kelvin(blocks, cell)),
        ("modes", modes(blocks)),
        ("bank", bank(blocks, cell)),
        ("bank_field", bank(blocks, cell, loads)),
        ("cbcm", cbcm(blocks, cell, loads)),
    ]
    for ref in cell["references"]:
        lines = [tag for tag, line in cell["lines"].items() if line["reference"] == ref]
        caps = [card for tag in lines for card in pi_caps(tag, loads[tag])]
        experiments.append(("ring_" + ref.removeprefix("ref_"), ring(blocks, lines, ref, caps, stimulus)))
    for name, (cards, tb) in experiments:
        folder = HERE / name / "testbench"
        decks[folder / tb["netlist"]] = (
            "* Generated from the RF-TL layout netlist by render.py\n" + "\n".join(cards) + "\n"
        )
        if name in ("kelvin", "cbcm") or name.startswith("ring_"):
            decks[folder / "tb.json"] = json.dumps(tb, indent=2) + "\n"
    return decks


if __name__ == "__main__":
    for path, content in render().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
