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
#: Where the `v_pw_iso` pin goes. The ratified RF-SUB row ties the isolated
#: pockets to decoupled VDD; DR-0004 (proposed) ties them to the victim return.
POCKETS = ("vdd", "return")
#: Bench directory and netlist stem of each pocket tie.
BENCH = {"vdd": "bias", "return": "bias_return"}
#: Numerical shunt of the return-tie sweep, as in the RF-TL Kelvin grid.
RSHUNT_OHM = 1e9
AC_BANK = "rf_sub_ac"
QUIET_BANK = "rf_sub_quiet"
AC_BIAS = {AC_BANK: "bias_ac", QUIET_BANK: "bias_quiet"}
AC_DESCRIPTION = (
    "In {cell} every victim pad has a 16 by 2 µm ppolyf_u_1k feed from VDD "
    "and an 8 by 8 µm series MIM to the detector gate. The calibrator and bias "
    "resistor remain on the gate side. Both isolated wells follow local VDD."
)
AC_INPUT = AC_DESCRIPTION.format(cell=AC_BANK)
QUIET_INPUT = (
    f"{AC_DESCRIPTION.format(cell=QUIET_BANK)} The pad feeds, both isolated wells "
    "and four victim decouplers share vdd_q. Each bank has its own assumed "
    "1 ohm and 2 nH lead to vdd_q from the external VDD. On-die metal is ideal."
)


def quiet_lead(suffix=""):
    """An independent victim supply lead from the common off-die VDD."""
    return [
        f"Lddq{suffix} vdd ldq{suffix} 2n",
        f"Rddq{suffix} ldq{suffix} vdq{suffix} 1",
    ]


def layout_pairs(cell="rf_sub"):
    return json.loads((BUILD / "manifest.json").read_text())["cells"][cell]["pairs"]


def bank_circuit(pairs, *, fixed_clock=False, victim="b50", cell="rf_sub"):
    blocks = subckt_blocks((BUILD / f"{cell}.spice").read_text())
    top = blocks[cell]
    # The LVS reference omits the unmarked diffusion junctions. Add the
    # diodes from the detector/supply benches at the actual layout nodes.
    junctions = []
    pocket, deep = ("vdd_q", "vdd_q") if cell == QUIET_BANK else ("v_pw_iso", "vdd")
    for pair in pairs:
        tag = pair["tag"]
        junctions.append(f"Dag_{tag} vss ag_{tag} diode_nd2ps_03v3 area=100p pj=40u")
        if pair["isolated"]:
            junctions.append(
                f"Xvc_{tag} vc_{tag} {pocket} {deep} vss_q sub_isolated_contact"
            )
        else:
            junctions.append(
                f"Dvc_{tag} vss_q vc_{tag} diode_nd2ps_03v3 area=100p pj=40u"
            )
    top[-1:-1] = junctions
    if fixed_clock:
        # The ideal clock replaces the ring at the aggressor pre-driver gates.
        # The ideal rails isolate the detector from divider switching current.
        top.remove("Xaggr_ro ro_en aggr_raw div_clk vdd vss k1_ro21_3v3_fb")
        top.remove("Xaggr_div div_clk sub_div_out vdd vss rf_div32_cell")
        top[0] += f" aggr_raw vc_{victim}"
        if cell in (AC_BANK, QUIET_BANK):
            top[0] += f" gate_{victim}"
    contact = HERE / "junctions/sub_isolated_contact.spice"
    return contact.read_text().splitlines() + [
        line for block in blocks.values() for line in block
    ]


def bank_instance(circuit, instance, *, cell="rf_sub", **ports):
    header = next(line for line in circuit if line.startswith(f".subckt {cell} "))
    pins = header.split()[2:]
    # The DC trim and held-gain fixtures park the RO on ideal rails. A
    # switching fixture supplies its local rails and external enable signals.
    ports = {
        "ctl_en": "0",
        "vss_q": "0",
        "meas_en": "0",
        "s6": "vdd",
        "s7": "vdd",
        "vdd": "vdd",
        "vss": "0",
        **ports,
    }
    if cell != QUIET_BANK:
        ports.setdefault("v_pw_iso", "vdd")
    if set(pins) != ports.keys():
        raise ValueError("Fixture and standalone rf_sub ports differ")
    return " ".join([instance, *(ports[pin] for pin in pins), cell])


def fixture(pairs, pocket="vdd", *, cell="rf_sub"):
    circuit = bank_circuit(pairs, cell=cell)
    # The return tie goes through a 0 V meter: this fixture's victim return
    # is the ideal node 0, and the meter reads what the pocket pin carries.
    tie = {"vdd": {}, "return": {"v_pw_iso": "pocket"}}[pocket]
    if cell == QUIET_BANK:
        tie = {"vdd_q": "vdq"}
        circuit.extend(quiet_lead())
    # Select the bank with s6/s7. meas_en stops the ring independently of
    # the address decoder, so the tester sees the selected aggressor-off bus.
    circuit.extend(
        [
            bank_instance(
                circuit,
                "Xbank",
                cell=cell,
                cal_en="0",
                s0="s0",
                s1="s1",
                s2="s2",
                v_sub_bias="bias",
                sub_det_out="bus",
                sub_div_out="count",
                **tie,
            ),
            *(["Vpocket pocket 0 0"] if pocket == "return" else []),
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


def render(pocket="vdd", *, cell="rf_sub"):
    ac = cell in AC_BIAS
    if ac and pocket != "vdd":
        raise ValueError("AC input trim uses both wells on VDD")
    bench = AC_BIAS.get(cell, BENCH[pocket])
    pairs = layout_pairs(cell)
    tags = [pair["tag"] for pair in pairs]
    returned = pocket == "return"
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
    if ac:
        nodes += [f"v(xbank.gate_{tag})" for tag in tags]
    if returned:
        nodes.append("i(vpocket)")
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
        if ac:
            values["gate_v"] = f"v(xbank.gate_{tag})[{idx}]"
            values["pad_v"] = f"v(xbank.vc_{tag})[{idx}]"
            values["pad_error"] = f"vecmax(abs(v(xbank.vc_{tag})/v(vdd)-1))"
            checks[f"pad_error_{tag}"] = {"max": 0.01}
            checks[f"error_a_{tag}"] = {"min": -1e-6, "max": 1e-6}
        if returned:
            # Current leaving the pocket pin into the return at the held code.
            values["pocket_a"] = f"i(vpocket)[{idx}]"
        # The selected output must be high throughout the corresponding
        # sweep and low throughout every other sweep (one-hot decoding).
        select = f"v(xbank.psel_{i})"
        expected = f"(v(address) eq {i})"
        values["select_error"] = f"vecmax(abs({select}/v(vdd)-{expected}))"
        measure.update({f"{name}_{tag}": expr for name, expr in values.items()})
        checks[f"select_error_{tag}"] = {"max": 0.05}
        checks[f"reachable_{tag}"] = {"min": 1}
    wells = "both isolated wells on VDD"
    notes = []
    options = ["klu", "reltol=1e-5"]
    if returned:
        # With every gate near 0 V the parked bank has nodes with no DC path
        # and the sweep does not leave its first codes. The shunt is the one
        # the RF-TL Kelvin grid uses.
        options.append(f"rshunt={RSHUNT_OHM:g}")
        wells = "the isolated pockets on the victim return and their deep n-wells on VDD"
        notes = [
            "The only change from rf_sub_bias is the v_pw_iso pin: it goes to the victim return through a 0 V meter instead of to VDD. This is the tie DR-0004 proposes. The ratified RF-SUB row ties both wells to VDD, so this record does not qualify the ratified row.",
            "pocket_a is the current leaving the pocket pin into the return at the held code, summed over the four isolated pockets. It is reported and not judged.",
            f"Every node has a {RSHUNT_OHM:g} ohm numerical shunt to ground (rshunt). Without it the sweep does not converge at its first codes, where every detector gate is near 0 V. At tt, 27 C, 3.30 V and code 216 the shunts add 1.07 nA to the bus current, against the 30 µA target, and make the tester source 17.4 nA.",
        ]
    if ac:
        options.append(f"rshunt={RSHUNT_OHM:g}")
        notes = [
            QUIET_INPUT if cell == QUIET_BANK else AC_INPUT,
            "Each pad must track VDD within 1% over the entire DC sweep. The held bus current must be within 1 µA of target. These are bench checks. The 1 Gohm numerical shunts load both the detector and pad.",
        ]
    supply = "switching supply" if cell == QUIET_BANK else "supply"
    manifest = {
        "name": f"rf_sub_{bench}",
        "netlist": f"{bench}.spice",
        "claim": f"The external bias source can bracket a 30 µA aggressor-off bus current on each selected detector with {wells}.",
        "netlist_provenance": f"schematic (standalone {cell} LVS reference with contact and well junction models)",
        "model_families": ["diode"],
        "options": options,
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": "What shared bias setting and current does each selected detector need, and is its DC target reachable?",
            "on_die_reference": "Selected detector on sub_det_out with its aggressor and calibrator off.",
            "notes": [
                f"All eight victim bias resistors load the same pin. Each code is an external source voltage behind 50 ohm. The return and {supply} are ideal at DC. The bus is driven from 1.2 V through 100 ohm.",
                "The tester sweeps 1024 codes from zero to the applied supply and holds the one giving the smallest bus-current error from 30 µA. Positive sink_a is current the tester must absorb. Source accuracy and current compliance are assumed ideal.",
                "A failed reachable flag means the target lies outside the simulated current range. The closest code then reports the residual error. This is a DC operating-point test. RF gain, bias impedance at the tone, and substrate attenuation require separate evidence.",
                *notes,
            ],
        },
    }
    return {
        f"{bench}.spice": fixture(pairs, pocket, cell=cell),
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


#: Codes of the shunt control: the nominal held code of the return-tie sweep
#: and its two neighbours.
CONTROL_CODES = (215, 216, 217)
#: Its detectors, one baseline and one isolated, as (tag, address).
CONTROL_DETECTORS = (("b50", 0), ("i50", 4))
CONTROLS = ("shunt", "no-shunt")


def shunt_control(control):
    """The return-tie bank at three codes of B50 and I50, with or without its shunt.

    The two decks differ only in the `rshunt` option, so the difference of
    their currents is what the shunt adds to the return-tie sweep. The pocket
    pin goes straight to the return: without the shunt the bank with the 0 V
    meter, or swept over all eight addresses, does not converge at its first
    point either.
    """
    if control not in CONTROLS:
        raise ValueError(f"Unknown bias control {control!r}")
    files = render("return")
    name = f"{BENCH['return']}.spice"
    deck = files[name]
    for metered, direct in (
        ("\nXbank 0 0 pocket 0 ", "\nXbank 0 0 0 0 "),
        ("\nVpocket pocket 0 0\n", "\n"),
    ):
        if deck.count(metered) != 1:
            raise ValueError("The return-tie fixture no longer meters its pocket pin")
        deck = deck.replace(metered, direct)
    manifest = json.loads(files["tb.json"])
    lo, held, hi = CONTROL_CODES
    span = hi - lo + 1
    (first, low), (second, high) = CONTROL_DETECTORS
    save, sweep, *_ = manifest["analyses"]
    manifest["name"] += "_" + control.replace("-", "_")
    manifest["claim"] = (
        f"At codes {lo} to {hi} of B50 and I50 the return-tie bank converges "
        "with and without its numerical shunt, and every code is sampled."
    )
    if control == "no-shunt":
        manifest["options"] = [o for o in manifest["options"] if "rshunt" not in o]
    manifest["analyses"] = [
        save.replace(" i(vpocket)", ""),
        f"dc Vcode {lo} {hi} 1 Vaddress {low} {high} {high - low}",
        "let ibus = -i(vbus)",
    ]
    samples = span * len(CONTROL_DETECTORS)
    manifest["measure"] = {"samples": "length(ibus)"}
    manifest["checks"] = {"samples": {"min": samples, "max": samples}}
    for i, (tag, address) in enumerate(CONTROL_DETECTORS):
        idx = i * span + held - lo
        manifest["measure"].update(
            {
                f"code_{tag}": f"v(code)[{idx}]",
                f"address_{tag}": f"v(address)[{idx}]",
                f"bus_a_{tag}": f"ibus[{idx}]",
                f"sink_a_{tag}": f"(v(bias)[{idx}]-v(cmd)[{idx}])/50",
            }
        )
        manifest["checks"][f"code_{tag}"] = {"min": held, "max": held}
        manifest["checks"][f"address_{tag}"] = {"min": address, "max": address}
    manifest["evidence"]["question"] = (
        "What does the numerical shunt of the return-tie sweep add to the "
        "bus and tester currents at the nominal held code?"
    )
    manifest["evidence"]["notes"] = [
        "The bank, supplies, bus and 50 ohm bias source are those of rf_sub_bias_return, with the pocket pin tied straight to the return. The sweep is three codes of B50 and of I50.",
    ]
    return {name: deck, "tb.json": json.dumps(manifest, indent=2) + "\n"}


def write(pocket="vdd", *, cell="rf_sub"):
    out = HERE / AC_BIAS.get(cell, BENCH[pocket]) / "testbench"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in render(pocket, cell=cell).items():
        (out / name).write_text(content)
    return out


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", choices=CONTROLS)
    chosen = parser.parse_args().control
    if chosen:
        dest = HERE / BENCH["return"] / "_build" / "controls" / chosen / "testbench"
        dest.mkdir(parents=True, exist_ok=True)
        for name, content in shunt_control(chosen).items():
            (dest / name).write_text(content)
    else:
        # Both ties: the ratified one and the one DR-0004 proposes.
        for tie in POCKETS:
            write(tie)
        for bank in AC_BIAS:
            write(cell=bank)
