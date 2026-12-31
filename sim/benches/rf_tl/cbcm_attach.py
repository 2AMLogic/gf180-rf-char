# SPDX-License-Identifier: Apache-2.0
"""Measure the apparent CBCM capacitance of the routed RF-TL heads, one at a time."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from sim.benches.rf_tl import attach, render
from sim.benches.rf_tl.attach_group import probe_nodes

# Three 160 ns cycles per head. Discard the first after each dead-time handoff.
PERIOD_NS = 160
SLOT_NS = 3 * PERIOD_NS


def ring_off_gates(devices, tag):
    """Trace the output PMOS and the series NMOS footer in the flat bank."""
    driver = probe_nodes(devices, tag)["xro.n0"]
    # The loaded stage's NMOS shares the PMOS gate and has the tap on one
    # diffusion. Its other diffusion reaches VSS only through the footer.
    tap = f"sense_a_{tag}"
    [foot] = [
        pin
        for _, drain, gate, source, _, kind, *_ in devices
        if gate == driver and kind == "nfet_03v3"
        for pin, other in ((drain, source), (source, drain))
        if other == tap or other.startswith(tap + ".at_")
    ]
    [enable] = [
        gate
        for _, drain, gate, source, _, kind, *_ in devices
        if kind == "nfet_03v3" and {drain, source} == {foot, "vss"}
    ]
    return driver, enable


def fixture(cell, loads):
    """Wire one meter and select pulse per head and trace its sampling nodes."""
    extracted = (attach.HERE / "attach/testbench/attach.spice").read_text()
    stamp = extracted.splitlines()[0]
    if json.loads(stamp.removeprefix("* "))["source_gds_sha256"] != cell["gds_sha256"]:
        raise ValueError("extracted bank differs from the RF-TL layout")
    model = render.subckt_blocks(extracted)[attach.CELL]
    devices = [line.split() for line in model if line.startswith("X")]
    ports = model[0].split()[2:]
    tags = [p.removeprefix("sel_") for p in ports if p.startswith("sel_")]
    if set(tags) != set(cell["lines"]) | set(cell["references"]):
        raise ValueError("bank selection pins differ from the layout")

    stimulus = (attach.HERE / "cbcm/stimulus/tl_cbcm_stimulus.spice").read_text()
    cards = [
        stamp,
        *model,
        stimulus.rstrip(),
        "Xstim vdd phi1 phi2 0 tl_cbcm_stimulus",
        ".param line_case=2",
        *attach.line_body_cases(cell, loads),
    ]
    nets = {"vss": "0"}
    save = ["v(vdd)"]
    scans = []
    for index, tag in enumerate(tags):
        start = SLOT_NS * index
        cards.extend(
            [
                (
                    f"Vsel_{tag} sel_{tag} 0 PWL(0 0 {start + 94}n 0 {start + 94.2:g}n {{vdd_val}} "
                    f"{start + SLOT_NS + 92}n {{vdd_val}} {start + SLOT_NS + 92.2:g}n 0)"
                ),
                f"Vread_{tag} vdd isup_{tag} 0",
                f"Cout_{tag} count_{tag} 0 10f",
            ]
        )
        nets[f"analog_{tag}"] = "vdd"
        tap = ("sense_b_" if tag in loads else "sense_a_") + tag
        pg, en = ring_off_gates(devices, tag)
        probes = [f"i(vread_{tag})", f"v({tap})", f"v(xbank.{pg})", f"v(xbank.{en})"]
        save.extend(probes)
        scans.append((tag, start, *probes))
    cards.append("Xbank " + " ".join(nets.get(p, p) for p in ports) + " " + attach.CELL)

    return cards, scans, save


def experiment(control=None):
    suffix = {None: "", "fine": "_fine", "blank-load": "_blank_control"}[control]
    fine = control == "fine"
    cell = json.loads((attach.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    loads = render.field_loads(cell, json.loads(render.FIELD_RECORD.read_text()))
    cards, scans, save = fixture(cell, loads)
    if control == "blank-load":
        # A known excess on the shared blank must shift both absolute reads
        # in that group and cancel from the 3 mm minus 1 mm read.
        cards.append("Cfault sense_a_ref_m5_u 0 20f")
    analyses, measure, checks = [], {}, {}
    step = "0.05n" if fine else "0.1n"
    for case in ("loaded", "bridge"):
        if case == "bridge":
            analyses += ["destroy $curplot", "alterparam line_case=1", "reset"]
        analyses += [
            "save " + " ".join(save),
            f"tran {step} {SLOT_NS * len(scans) + 91}n 0 {step} uic",
            "let supply = v(vdd)[length(time)-1]",
        ]
        for tag, start, current, sense, driver_gate, footer_gate in scans:
            # The window starts in dead time, after one complete charge/discharge.
            t = start + 250
            window = f"from={t}n to={t + 2 * PERIOD_NS}n"
            analyses += [
                f"meas tran q1 integ {current} from={t}n to={t + PERIOD_NS}n",
                f"meas tran q2 integ {current} from={t + PERIOD_NS}n to={t + 2 * PERIOD_NS}n",
                f"meas tran high find {sense} at={start + 460}n",
                f"meas tran low find {sense} at={start + 540}n",
                f"meas tran pg min {driver_gate} {window}",
                f"meas tran en max {footer_gate} {window}",
            ]
            for name, expr in {
                "branch_ff": "(q1+q2)*0.5e15/supply",
                "cycle_diff_ff": "(q2-q1)*1e15/supply",
                "high": "high/supply",
                "low": "low/supply",
                "driver_min": "pg/supply",
                "footer_max": "en/supply",
            }.items():
                key = f"{name}_{case}_{tag}"
                analyses.extend([f"let value = {expr}", f"set {key} = $&value"])
                measure[key] = "$" + key
            for name in ("high", "driver_min"):
                checks[f"{name}_{case}_{tag}"] = {"min": 0.95}
            for name in ("low", "footer_max"):
                checks[f"{name}_{case}_{tag}"] = {"max": 0.05}
        for tag, line in cell["lines"].items():
            ref = line["reference"]
            measure[f"c_ff_{case}_{tag}"] = (
                f"m_branch_ff_{case}_{tag}-m_branch_ff_{case}_{ref}"
            )

    for tag, line in cell["lines"].items():
        measure[f"ff_per_mm_{tag}"] = f"m_c_ff_loaded_{tag}/{line['length_nm'] / 1e6:g}"
        measure[f"ratio_{tag}"] = f"m_c_ff_loaded_{tag}/{loads[tag]:.9g}"
        checks[f"ratio_{tag}"] = {"min": 0.95, "max": 1.05}
    for ref in cell["references"]:
        group = ref.removeprefix("ref_")
        long, short = f"{group}_3mm", f"{group}_1mm"
        measure[f"delta_ff_per_mm_{group}"] = (
            f"(m_c_ff_loaded_{long}-m_c_ff_loaded_{short})/2"
        )
        measure[f"delta_ratio_{group}"] = (
            f"2*m_delta_ff_per_mm_{group}/{loads[long] - loads[short]:.9g}"
        )
        checks[f"delta_ratio_{group}"] = {"min": 0.95, "max": 1.05}

    manifest = {
        "name": "rf_tl_cbcm_attach" + suffix,
        "netlist": "cbcm_attach.spice",
        "netlist_provenance": "extracted (Magic GF180MCU-D full bank with distributed attachment resistance and field-solved line-body loads)",
        "claim": "Each individually selected CBCM head releases its ring driver, reaches the required swing and reads its field load within 5% against its local blank.",
        "options": ["klu", "method=gear", "reltol=2e-5" if fine else "reltol=1e-4"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-TL",
            "claim_scope": "measurability",
            "question": "What differential charge remains with the meanders omitted, and how close is each restored line read to its field load?",
            "on_die_reference": "Separately selected line-omitted head of the same metal and shield type.",
            "notes": [
                "Each head has three cycles at 6.25 MHz. Only its select pin is high. Both phase clocks are low at each handoff. Integrate the selected isup over the last two cycles and divide by twice the applied VDD.",
                "The second scan bridges the cut faces of all eight lines with zero volts. It retains both routed landings, their coupling to neighboring heads, and the four physical blanks. Its signed residual is an apparent capacitance in this fixture.",
                "Supplies and clock drives are ideal. Kelvin ports are open. The line-body pi capacitors return to AC ground. Local mismatch, shared bus and rail drops, fill coupling and direct meander-to-head coupling are outside this experiment.",
            ],
        },
    }
    return {
        "cbcm_attach.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", choices=("fine", "blank-load"))
    parser.add_argument("--out", type=Path, help="destination testbench directory")
    args = parser.parse_args()
    bench = attach.HERE / "cbcm_attach"
    if args.control:
        bench = bench / "_build/controls" / args.control
    out = args.out or bench / "testbench"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in experiment(args.control).items():
        (out / name).write_text(content)
