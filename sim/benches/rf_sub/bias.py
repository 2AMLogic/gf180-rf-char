# SPDX-License-Identifier: Apache-2.0
"""Render the DC bias sweep of the standalone RF-SUB bank from its LVS reference."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from layout.netlist import subckt_blocks  # noqa: E402

BUILD = ROOT / "layout/rf_passives/build"
MAX_CODE = 1023  # Assumed external 10-bit source spanning [0, VDD].
TARGET_A = 30e-6


def layout_pairs():
    return json.loads((BUILD / "manifest.json").read_text())["cells"]["rf_sub"]["pairs"]


def bank_circuit(pairs, *, fixed_clock=False):
    blocks = subckt_blocks((BUILD / "rf_sub.spice").read_text())
    top = blocks["rf_sub"]
    # The LVS reference omits the unmarked diffusion junctions. Add the
    # diodes from the detector/supply benches at the actual layout nodes.
    junctions = []
    for pair in pairs:
        tag = pair["tag"]
        junctions.append(f"Dag_{tag} vss ag_{tag} diode_nd2ps_03v3 area=100p pj=40u")
        if pair["isolated"]:
            junctions.append(
                f"Xvc_{tag} vc_{tag} v_pw_iso vdd vss_q sub_isolated_contact"
            )
        else:
            junctions.append(
                f"Dvc_{tag} vss_q vc_{tag} diode_nd2ps_03v3 area=100p pj=40u"
            )
    top[-1:-1] = junctions
    if fixed_clock:
        # With ideal raw-clock and rail sources, neither the oscillator nor
        # the parallel divider load can affect the detector. A parked dynamic
        # divider otherwise introduces floating state into the DC trim sweep.
        top.remove("Xaggr_ro ro_en aggr_ro_stub aggr_raw vdd vss k1_ro21_3v3")
        top.remove("Xaggr_div aggr_raw sub_div_out vdd vss rf_div32_cell")
        top[0] += " aggr_raw vc_b50"
    contact = HERE / "junctions/sub_isolated_contact.spice"
    return contact.read_text().splitlines() + [
        line for block in blocks.values() for line in block
    ]


def bank_instance(circuit, instance, **ports):
    header = next(line for line in circuit if line.startswith(".subckt rf_sub "))
    pins = header.split()[2:]
    # The DC trim and held-gain fixtures park the RO on ideal rails. A
    # switching fixture supplies its local rails and external enable signals.
    ports = {
        "ctl_en": "0",
        "vss_q": "0",
        "v_pw_iso": "vdd",
        "meas_en": "0",
        "s6": "vdd",
        "s7": "vdd",
        "vdd": "vdd",
        "vss": "0",
        **ports,
    }
    if set(pins) != ports.keys():
        raise ValueError("Fixture and standalone rf_sub ports differ")
    return " ".join([instance, *(ports[pin] for pin in pins), "rf_sub"])


def fixture(pairs):
    circuit = bank_circuit(pairs)
    # Select the bank with s6/s7. meas_en stops the ring independently of
    # the address decoder, so the tester sees the selected aggressor-off bus.
    circuit.extend(
        [
            bank_instance(
                circuit,
                "Xbank",
                cal_en="0",
                s0="s0",
                s1="s1",
                s2="s2",
                v_sub_bias="bias",
                sub_det_out="bus",
                sub_div_out="count",
            ),
            "Vdd vdd 0 {vdd_val}",
            "Vbus vread 0 1.2",
            "Rbus vread bus 100",
            "Vcode code 0 0",
            f"Ecmd cmd 0 code 0 {{vdd_val/{MAX_CODE}}}",
            "Rout cmd bias 50",
            "Vaddress address 0 0",
        ]
    )
    for bit in range(3):
        # Convert the outer DC sweep index to the three real select pins.
        lo, hi = 2**bit, 2 ** (bit + 1)
        circuit.append(
            f"Bs{bit} s{bit} 0 V={{vdd_val*(floor(v(address)/{lo})-2*floor(v(address)/{hi}))}}"
        )
    return "\n".join(circuit) + "\n"


def render():
    pairs = layout_pairs()
    tags = [pair["tag"] for pair in pairs]
    nodes = [
        "v(code)",
        "v(cmd)",
        "v(bias)",
        "i(vbus)",
        "v(vdd)",
        "v(address)",
        "v(xbank.ro_en)",
    ]
    nodes += [f"v(xbank.psel_{i})" for i in range(len(tags))]
    nodes += [f"v(xbank.vc_{tag})" for tag in tags]
    analyses = [
        "save " + " ".join(nodes),
        f"dc Vcode 0 {MAX_CODE} 1 Vaddress 0 {len(tags) - 1} 1",
        "let ibus = -i(vbus)",
        f"let error = abs(ibus-{TARGET_A:g})",
    ]
    measure = {
        "samples": "length(ibus)",
        "ro_en_max_frac": "vecmax(v(xbank.ro_en)/v(vdd))",
    }
    samples = (MAX_CODE + 1) * len(tags)
    checks = {
        "samples": {"min": samples, "max": samples},
        "ro_en_max_frac": {"max": 0.05},
    }
    for i, tag in enumerate(tags):
        start = i * (MAX_CODE + 1)
        stop = start + MAX_CODE
        # Select among actual tester codes, including both rails. An
        # unreachable target still yields a closest code and a signed error.
        segment = f"[{start},{stop}]"
        idx = f"best_{tag}"
        analyses.extend(
            [
                f"let ranking = sortorder(error{segment})",
                f"let {idx} = {start}+ranking[0]",
            ]
        )
        values = {
            "min_a": f"vecmin(ibus{segment})",
            "max_a": f"vecmax(ibus{segment})",
            "code": f"v(code)[{idx}]",
            "cmd_v": f"v(cmd)[{idx}]",
            "pin_v": f"v(bias)[{idx}]",
            "gate_v": f"v(xbank.vc_{tag})[{idx}]",
            "bus_a": f"ibus[{idx}]",
            "error_a": f"ibus[{idx}]-{TARGET_A:g}",
            "sink_a": f"(v(bias)[{idx}]-v(cmd)[{idx}])/50",
            "reachable": f"(m_min_a_{tag} le {TARGET_A:g}) and (m_max_a_{tag} ge {TARGET_A:g})",
        }
        # The selected output must be high throughout the corresponding
        # sweep and low throughout every other sweep (one-hot decoding).
        select = f"v(xbank.psel_{i})"
        expected = f"(v(address) eq {i})"
        values["select_error"] = f"vecmax(abs({select}/v(vdd)-{expected}))"
        measure.update({f"{name}_{tag}": expr for name, expr in values.items()})
        checks[f"select_error_{tag}"] = {"max": 0.05}
        checks[f"reachable_{tag}"] = {"min": 1}
    manifest = {
        "name": "rf_sub_bias",
        "netlist": "bias.spice",
        "claim": "The external bias source can bracket a 30 µA aggressor-off bus current on each selected detector with both isolated wells on VDD.",
        "netlist_provenance": "schematic (standalone rf_sub LVS reference with contact and well junction models)",
        "model_families": ["diode"],
        "options": ["klu", "reltol=1e-5"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": "What shared bias setting and current does each selected detector need, and is its DC target reachable?",
            "on_die_reference": "Selected detector on sub_det_out with its aggressor and calibrator off.",
            "notes": [
                "All eight victim bias resistors load the same pin. Each code is an external source voltage behind 50 ohm. The return and supply are ideal at DC. The bus is driven from 1.2 V through 100 ohm.",
                "The tester sweeps 1024 codes from zero to the applied supply and holds the one giving the smallest bus-current error from 30 µA. Positive sink_a is current the tester must absorb. Source accuracy and current compliance are assumed ideal.",
                "A failed reachable flag means the target lies outside the simulated current range. The closest code then reports the residual error. This is a DC operating-point test. RF gain, bias impedance at the tone, and substrate attenuation require separate evidence.",
            ],
        },
    }
    return {
        "bias.spice": fixture(pairs),
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    out = HERE / "bias/testbench"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in render().items():
        (out / name).write_text(content)
