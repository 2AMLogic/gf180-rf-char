# SPDX-License-Identifier: Apache-2.0
"""Render the RF-TL functional benches from the same cells used for LVS."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from layout.netlist import subckt_blocks

BUILD = ROOT / "layout/rf_passives/build"


def kelvin(blocks, cell):
    """Apply 100 µA between the two force ports of each line and its short."""
    netlist = [line for block in blocks.values() for line in block]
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
                "The denominator is the applied 100 µA. returned_* checks the fraction collected at the opposite force pad. The Kelvin sense ports draw zero instrument current.",
                "force_short_ohm_* includes both force leads. The 1% return-current and length-scaling limits are bench checks. Values use PDK sheet resistance and its temperature coefficient.",
            ],
        },
    }
    return netlist, manifest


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


def render():
    blocks = subckt_blocks((BUILD / "rf_tl.spice").read_text())
    cell = json.loads((BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    decks = {}
    for name, (cards, tb) in (("kelvin", kelvin(blocks, cell)), ("modes", modes(blocks))):
        folder = HERE / name / "testbench"
        decks[folder / tb["netlist"]] = (
            "* Generated from the RF-TL layout netlist by render.py\n" + "\n".join(cards) + "\n"
        )
        if name == "kelvin":
            decks[folder / "tb.json"] = json.dumps(tb, indent=2) + "\n"
    return decks


if __name__ == "__main__":
    for path, content in render().items():
        path.write_text(content)
