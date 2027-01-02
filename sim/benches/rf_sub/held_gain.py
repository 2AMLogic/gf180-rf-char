# SPDX-License-Identifier: Apache-2.0
"""Qualify detector gain with the external tester holding its selected code."""

import json
from pathlib import Path

if __package__:
    from . import bias, render
else:
    import bias
    import render

HERE = Path(__file__).resolve().parent
ARMS = ("stiff", "r50")
# Every slot ends with two whole 100 MHz periods (4 at 200, 10 at 500).
# The first two 100 MHz periods allow the switched readout to settle.
SLOT_NS = 40
SETTLE_NS = 20
# The calibrator uses the bank's fixed-frequency buffer/decoder path. In
# transfer slots the clock is parked and a sine couples through the 20 fF
# fixture to the selected contact, as in the detector grid.
STATES = ("tone1", "tone2", "tone3", "tone4", "caloff", "calon")
AC_VICTIMS = {"held_gain_ac_b50": "b50", "held_gain_ac_i50": "i50"}
QUIET_VICTIMS = {"held_gain_quiet_b50": "b50", "held_gain_quiet_i50": "i50"}
#: Directory -> (victim, pocket tie). Retain the names of the direct-coupled
#: B50 and the eight return-tie fixtures alongside the two AC-coupled pairs.
BENCHES = {
    "held_gain": ("b50", "vdd"),
    "held_gain_return": ("b50", "return"),
    "held_gain_b100": ("b100", "return"),
    "held_gain_b200": ("b200", "return"),
    "held_gain_b500": ("b500", "return"),
    "held_gain_i50": ("i50", "return"),
    "held_gain_i100": ("i100", "return"),
    "held_gain_i200": ("i200", "return"),
    "held_gain_i500": ("i500", "return"),
    **{name: (victim, "vdd") for name, victim in (AC_VICTIMS | QUIET_VICTIMS).items()},
}


def fixture(victim="b50", pocket="vdd", *, cell="rf_sub"):
    pairs = bias.layout_pairs(cell)
    index = [pair["tag"] for pair in pairs].index(victim)
    cards = bias.bank_circuit(pairs, fixed_clock=True, victim=victim, cell=cell)
    cards.extend(["Vdd vdd 0 {vdd_val}", "Vcode code 0 0"])
    save = ["v(vdd)"]
    # The victim return of this fixture is the ideal node 0.
    tie = {"vdd": {}, "return": {"v_pw_iso": "0"}}[pocket]
    for arm in ARMS:
        # Drive the physical victim contact. On the AC bank the detector
        # gate is reached only through the drawn input MIM.
        pad = f"pad_{arm}" if cell in bias.AC_BIAS else f"gate_{arm}"
        inputs = {f"vc_{victim}": pad}
        if cell == bias.QUIET_BANK:
            inputs["vdd_q"] = f"vdq_{arm}"
            cards.extend(bias.quiet_lead(f"_{arm}"))
        if cell in bias.AC_BIAS:
            inputs[f"gate_{victim}"] = f"gate_{arm}"
            save.append(f"v({pad})")
        cards.append(
            bias.bank_instance(
                cards,
                "X" + arm,
                cell=cell,
                cal_en="cal",
                **{f"s{bit}": "vdd" if index >> bit & 1 else "0" for bit in range(3)},
                v_sub_bias=f"pin_{arm}",
                sub_det_out=f"bus_{arm}",
                sub_div_out=f"count_{arm}",
                aggr_raw="raw",
                **inputs,
                **tie,
            )
        )
        cards.extend(
            [
                f"Vbus_{arm} src_{arm} 0 1.2",
                f"Rbus_{arm} src_{arm} bus_{arm} 100",
                f"Cinj_{arm} injection {pad} 20f",
            ]
        )
        save.extend(
            [
                f"v(pin_{arm})",
                f"v(gate_{arm})",
                f"i(vbus_{arm})",
                f"v(x{arm}.adrv_{index})",
                f"v(x{arm}.ag_{victim})",
            ]
        )
    cards.extend(
        [
            f"Ecode cmd_r50 hold_r50 code 0 {{vdd_val/{bias.MAX_CODE}}}",
            "Vhold_r50 hold_r50 0 0",
            "Rout cmd_r50 pin_r50 50",
            "Vhold_stiff pin_stiff 0 0",
        ]
    )
    return cards, save, index


def stimulus():
    cards = []
    cal_pwl = ["0 0"]
    clocks, injections = [], []
    windows = []
    start = SLOT_NS
    for freq in render.FREQS_MHZ:
        period = 1000 / freq
        for state in STATES:
            stop = start + SLOT_NS
            windows.append((freq, state, start + SETTLE_NS, stop))
            if state.startswith("tone"):
                amp = render.INJECT_V[int(state[-1])]
                node = f"tone_{freq}_{state}"
                cards.append(f"V{node} {node} 0 SIN(0 {amp} {freq}meg {start}n)")
                injections.append(f"(time<{stop}n)*v({node})")
            if state == "caloff":
                node = f"clk_{freq}"
                cycles = round(2 * SLOT_NS / period)
                cards.append(
                    f"V{node} {node} 0 PULSE(0 {{vdd_val}} {start}n 0.2n 0.2n {period / 2 - 0.2:g}n {period:g}n {cycles})"
                )
                clocks.append(f"v({node})")
            if state == "calon":
                cal_pwl += [
                    f"{start}n 0",
                    f"{start + 0.2:g}n {{vdd_val}}",
                    f"{stop}n {{vdd_val}}",
                    f"{stop + 0.2:g}n 0",
                ]
            start = stop
    cards.extend(
        [
            "Braw raw 0 V=v(vdd)-" + "-".join(clocks),
            "Binj injection 0 V=" + "+".join(injections),
            "Vcal cal 0 PWL(" + " ".join(cal_pwl) + ")",
        ]
    )
    return cards, windows


def experiment(bench="held_gain"):
    victim, pocket = BENCHES[bench]
    quiet = bench in QUIET_VICTIMS
    ac = bench in AC_VICTIMS or quiet
    cell = bias.QUIET_BANK if quiet else bias.AC_BANK if ac else "rf_sub"
    cards, save, index = fixture(victim, pocket, cell=cell)
    drive, contact = f"adrv_{index}", f"ag_{victim}"
    stimuli, windows = stimulus()
    cards.extend(stimuli)
    # Match the controls at the loaded pin, including any DC pocket current
    # in the direct-coupled bank. Re-trimming the ideal arm independently
    # would conflate two different DAC quantization errors with RF impedance.
    analyses = [
        "save " + " ".join(save),
        f"dc Vcode 0 {bias.MAX_CODE} 1",
        f"let order = sortorder(abs(-i(vbus_r50)-{bias.TARGET_A:g}))",
        "let best = order[0]",
        f"let cmd = best*v(vdd)[0]/{bias.MAX_CODE}",
        "let loaded_pin = v(pin_r50)[best]",
        "set selected_code = $&best",
        "alter vhold_r50 = $&cmd",
        "alter vhold_stiff = $&loaded_pin",
        f"tran 10p {windows[-1][3]}n 0 10p",
        "let mid = v(vdd)[0]/2",
    ]
    measure = {"code_r50": "$selected_code", "dc_match_a": "abs(i0_stiff-i0_r50)"}
    checks = {"dc_match_a": {"max": 1e-9}}
    for arm in ARMS:
        bus, gate, pin = f"i(vbus_{arm})", f"v(gate_{arm})", f"v(pin_{arm})"
        analyses.extend(
            [
                f"meas tran i0_{arm} avg {bus} from={SETTLE_NS}n to={SLOT_NS}n",
                f"meas tran g0_{arm} avg {gate} from={SETTLE_NS}n to={SLOT_NS}n",
                f"let gate2_{arm} = ({gate}-g0_{arm})^2",
            ]
        )
        measure[f"bias_error_a_{arm}"] = f"-i0_{arm}-{bias.TARGET_A:g}"
        # Within 1 µA of the assumed target before attributing the response
        # to a nominal 30 µA operating point (fixture tolerance).
        checks[f"bias_error_a_{arm}"] = {"min": -1e-6, "max": 1e-6}
        for freq, state, lo, hi in windows:
            tag = f"{arm}_{freq}_{state}"
            window = f"from={lo}n to={hi}n"
            analyses.extend(
                [
                    f"meas tran i_{tag} avg {bus} {window}",
                    f"meas tran ms_{tag} avg gate2_{arm} {window}",
                    f"meas tran gate_pp_{tag} pp {gate} {window}",
                    f"meas tran pin_pp_{tag} pp {pin} {window}",
                ]
            )
            measure[f"di_a_{tag}"] = f"i0_{arm}-i_{tag}"
            measure[f"gate_pk_v_{tag}"] = f"gate_pp_{tag}/2"
            measure[f"pin_pp_v_{tag}"] = f"pin_pp_{tag}"
            if ac:
                analyses.append(f"meas tran pad_pp_{tag} pp v(pad_{arm}) {window}")
                measure[f"pad_pk_v_{tag}"] = f"pad_pp_{tag}/2"
            if state == "caloff":
                checks[f"di_a_{tag}"] = {"min": -render.I_RES_A, "max": render.I_RES_A}
            else:
                measure[f"gain_{tag}"] = f"m_di_a_{tag}/ms_{tag}"
                if state in ("calon", "tone4"):
                    checks[f"di_a_{tag}"] = {"min": 10 * render.I_RES_A}
            if state == "calon":
                analyses.extend(
                    [
                        f"meas tran contact_{tag} min v(x{arm}.{contact}) {window}",
                        f"meas tran swing_{tag} pp v(x{arm}.{drive}) {window}",
                        (
                            f"meas tran period_{tag} trig v(x{arm}.{drive}) val=$&mid rise=1 td={lo}n "
                            f"targ v(x{arm}.{drive}) val=$&mid rise=2 td={lo}n"
                        ),
                    ]
                )
                measure[f"drive_mhz_{tag}"] = f"1e-6/period_{tag}"
                checks[f"drive_mhz_{tag}"] = {"min": 0.99 * freq, "max": 1.01 * freq}
                measure[f"contact_min_v_{tag}"] = f"contact_{tag}"
                measure[f"drive_swing_frac_{tag}"] = f"swing_{tag}/v(vdd)[0]"
                checks[f"contact_min_v_{tag}"] = {"min": 1e-6}
                checks[f"drive_swing_frac_{tag}"] = {"min": render.MIN_DRIVE_SWING_FRAC}
                for k in render.CAL_CHECK_TONES:
                    ratio = f"ratio_{arm}_{freq}_{k}"
                    measure[ratio] = f"m_gain_{tag}/m_gain_{arm}_{freq}_tone{k}"
                    checks[ratio] = {
                        "min": 1 - render.CAL_GAIN_TOL,
                        "max": 1 + render.CAL_GAIN_TOL,
                    }

    name = victim.upper()
    wells = "Both isolated wells go to VDD."
    claim = f"At the nearest code to a 30 µA baseline, the {name} calibrator"
    kind = "isolated" if bias.layout_pairs(cell)[index]["isolated"] else "baseline"
    notes = []
    options = ["klu", "method=gear", "reltol=1e-5"]
    if ac:
        options.append(f"rshunt={bias.RSHUNT_OHM:g}")
        notes = [
            bias.QUIET_INPUT if quiet else bias.AC_INPUT,
            "The assumed 20 fF injects at the diffusion. Both pad and gate tones are half peak-to-peak. Only the actual gate waveform enters the gain denominator. The 1 Gohm shunts apply in trim and transient.",
        ]
    if pocket == "return":
        wells = "The isolated pockets go to the victim return and their deep n-wells to VDD."
        claim = f"With the isolated pockets on the victim return, at the nearest code to a 30 µA baseline, the {name} calibrator"
        # The trim sweep starts with every gate near 0 V: see rf_sub_bias_return.
        options.append(f"rshunt={bias.RSHUNT_OHM:g}")
        notes = [
            f"The pocket tie is the one DR-0004 proposes. The ratified RF-SUB row ties both wells to VDD, where no isolated detector reaches 30 µA, so this record does not qualify the ratified row. Every node has a {bias.RSHUNT_OHM:g} ohm numerical shunt to ground (rshunt), as in rf_sub_bias_return, in the trim sweep and in the transient.",
        ]
    supplies = (
        "The switching supply and returns are ideal."
        if quiet else "Ideal supplies and returns isolate the bias experiment."
    )
    manifest = {
        "name": f"rf_sub_{bench}",
        "netlist": f"{bench}.spice",
        "claim": f"{claim} recovers the gain of the two largest tones at 100, 200 and 500 MHz with a 50 ohm bias source and a DC-matched stiff control.",
        "netlist_provenance": f"schematic (standalone {cell} bank, ideal clock at aggressor pre-driver input)",
        "model_families": ["diode"],
        "options": options,
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": f"How much does finite bias-source impedance and code quantization change the recovered detector gain on the selected {kind} victim?",
            "on_die_reference": f"The same {name} detector parked, then driven through its implemented switched calibrator. A driven cal-off window checks feedthrough.",
            "notes": [
                f"The two arms contain all eight victim branches. {wells} The 10-bit, 50 ohm source holds the code closest to 30 µA on its parked bus. The zero-ohm control holds that same loaded DC pin voltage. Their parked bus currents must agree within 1 nA.",
                "Gain is the change in average bus current from the parked baseline divided by mean-square victim gate voltage about that baseline. The gate is referred to the quiet return. Ratios compare calibrated square-wave and injected sine gain. Four sine amplitudes from 30 mV to 1 V couple through an assumed 20 fF. The six ratio checks use the 0.3 V and 1 V tones.",
                f"An ideal fixed clock drives the delivered buffer and selection path. This fixture omits the RO and its count branch. The waveform at the calibrator divider/pass switch includes the aggressor drive path. {supplies} Detector sensitivity is stated at the gate. Substrate attenuation, package impedance and free-running aggressor supply coupling remain unqualified.",
                *notes,
            ],
        },
    }
    return {
        f"{bench}.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    for bench in BENCHES:
        out = HERE / bench / "testbench"
        out.mkdir(parents=True, exist_ok=True)
        for name, content in experiment(bench).items():
            (out / name).write_text(content)
