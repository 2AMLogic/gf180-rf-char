# SPDX-License-Identifier: Apache-2.0
"""Measure B50 supply/return feedthrough with the standalone bank switching."""

import argparse
import json
from pathlib import Path

if __package__:
    from . import bias, render
else:
    import bias
    import render


def fixture(*, clamped: bool) -> list[str]:
    cards = bias.bank_circuit(bias.layout_pairs())
    cards.append(
        bias.bank_instance(
            cards,
            "Xbank",
            vdd="vd",
            vss="vs",
            vss_q="vq",
            v_pw_iso="vd",
            s0="vs",
            s1="vs",
            s2="vs",
            s6="vd",
            s7="vd",
            meas_en="enable",
            cal_en="vs",
            ctl_en="control",
            v_sub_bias="bias",
            sub_det_out="bus",
            sub_div_out="count",
        )
    )
    cards.extend(
        [
            "Vdd vdd 0 PWL(0 0 10n {vdd_val})",
            # Same assumed branch and bond impedances as the replica supply bench.
            "Ldd vdd ld 2n",
            "Rdd ld vd 1",
            "Lss vs ls 2n",
            "Rss ls common 1",
            "Lquiet vq lq 2n",
            "Rquiet lq common 1",
            "Lbond common lb 0.1n",
            "Rbond lb 0 0.1",
            "Vbus vread 0 PWL(0 0 10n 1.2)",
            "Rbus vread bus 100",
            "Vcode code 0 0",
            f"Bcmd cmd 0 V=v(code)*v(vdd)/{bias.MAX_CODE}",
            "Rout cmd bias 50",
            "Vrun run 0 PWL(0 0 80n 0 80.2n 1)",
            "Vdummy dummy 0 PWL(0 1 420n 1 420.2n 0)",
            "Benable enable vs V=v(run)*v(vd,vs)",
            "Bcontrol control vs V=v(dummy)*v(vd,vs)",
        ]
    )
    if clamped:
        # Only the final transient arms these external clamps. At its start
        # each reference ramps with VDD to the rail voltage sampled at trim.
        cards.append("Varm arm 0 0")
        for rail in ("vd", "vs", "vq"):
            cards.extend(
                [
                    f"Vgoal_{rail} goal_{rail} 0 0",
                    f"Bclamp_{rail} {rail} 0 I=v(arm)*1e4*(v({rail})-v(goal_{rail})*v(vdd)/{{vdd_val}})",
                ]
            )
    return cards


def trim(clamped: bool) -> list[str]:
    # The parked dynamic divider has floating storage nodes at DC. Power up
    # the intact bank for each tester trial and sample the settled bus.
    read = [
        "tran 0.25n 60n 0 0.25n uic",
        "meas tran reading avg i(vbus) from=50n to=60n",
        "let amps = -reading",
    ]
    search = [
        "set low = 0",
        f"set high = {bias.MAX_CODE}",
        f"repeat {bias.MAX_CODE.bit_length()}",
        "let midcode = floor(($low + $high)/2)",
        "set trial = $&midcode",
        "alter vcode = $trial",
        *read,
        f"if amps le {bias.TARGET_A:g}",
        "set low = $trial",
        "else",
        "set high = $trial",
        "end",
        "destroy $curplot",
        "end",
    ]
    for side in ("low", "high"):
        search += [
            f"alter vcode = ${side}",
            *read,
            f"set i_{side} = $&amps",
            "destroy $curplot",
        ]
    search += [
        f"if abs($i_low - {bias.TARGET_A:g}) le abs($i_high - {bias.TARGET_A:g})",
        "set held_code = $low",
        "set held_a = $i_low",
        "else",
        "set held_code = $high",
        "set held_a = $i_high",
        "end",
        "alter vcode = $held_code",
    ]
    if clamped:
        search += read
        for rail in ("vd", "vs", "vq"):
            search += [
                f"meas tran goal_{rail} avg v({rail}) from=50n to=60n",
                f"alter vgoal_{rail} = $&goal_{rail}",
            ]
        search += ["destroy $curplot", "alter varm = 1"]
    return search


def experiment(control: str | None = None) -> dict[str, str]:
    if control not in (None, "fine", "clamped", "stages"):
        raise ValueError(f"Unknown bank supply control {control!r}")
    step, reltol = ("5p", "1e-5") if control in (None, "stages") else ("2.5p", "2e-6")
    cards = fixture(clamped=control == "clamped")
    analyses = [
        (
            "save i(vbus) i(vdd) v(vdd) v(vd) v(vq) v(vs) v(count) v(xbank.aggr_raw) "
            "v(xbank.adrv_ctl) v(xbank.adrv_0) v(xbank.ag_b50) v(xbank.ag_ctl) "
            "v(xbank.ro_en) v(xbank.psel_0)"
        ),
        *trim(control == "clamped"),
        f"tran {step} 800n 0 {step} uic",
        "let mid = vecmax(v(vdd))/2",
        "let raw = v(xbank.aggr_raw)-v(vs)",
        "let divided = v(count)-v(vs)",
        "let dummy = v(xbank.adrv_ctl)-v(vs)",
        "let pair = v(xbank.adrv_0)-v(vs)",
        "let contact = v(xbank.ag_b50)-v(vs)",
        "let dummy_load = v(xbank.ag_ctl)-v(vs)",
        "let rail = v(vd)-v(vs)",
        "let selected = (v(xbank.psel_0)-v(vs))/rail",
        "let enabled = (v(xbank.ro_en)-v(vs))/rail",
        "meas tran parked avg i(vbus) from=60n to=80n",
        "meas tran supply_off avg i(vdd) from=60n to=80n",
        "meas tran off max enabled from=60n to=80n",
        "meas tran select_min min selected from=60n to=800n",
    ]
    measure = {
        "held_code": "$held_code",
        "low_code": "$low",
        "high_code": "$high",
        "code_spacing": "$high - $low",
        "low_a": "$i_low",
        "high_a": "$i_high",
        "hold_repeat_error_a": "-parked - $held_a",
        "parked_a": "-parked",
        "parked_supply_a": "-supply_off",
        "trim_error_a": f"-parked-{bias.TARGET_A:g}",
        "parked_enable_frac": "off",
        "selected_min_frac": "select_min",
    }
    checks = {
        "code_spacing": {"min": 1, "max": 1},
        "low_a": {"max": bias.TARGET_A},
        "high_a": {"min": bias.TARGET_A},
        "hold_repeat_error_a": {"min": -render.I_RES_A, "max": render.I_RES_A},
        "trim_error_a": {"min": -1e-6, "max": 1e-6},
        "parked_enable_frac": {"max": 0.05},
        "selected_min_frac": {"min": 0.95},
    }
    for rail in ("vd", "vs", "vq"):
        key = f"{rail}_excursion_v"
        analyses += [
            f"meas tran parked_{rail} avg v({rail}) from=60n to=80n",
            f"let offset_{rail} = abs(v({rail})-parked_{rail})",
            f"meas tran excursion_{rail} max offset_{rail} from=80n to=800n",
        ]
        measure[f"parked_{rail}_v"] = f"parked_{rail}"
        measure[key] = f"excursion_{rail}"
        if control == "clamped":
            checks[key] = {"max": 1e-5}
    if control == "stages":
        analyses[0] += "".join(f" v(xbank.xaggr_div.d{i})" for i in range(1, 5))
    # Average 64 raw periods even if the divided output misses or adds an
    # edge. Check the divider independently and keep both spans in one mode.
    for state, inactive, after, end in (
        ("dummy", "pair", 135, 420),
        ("pair", "dummy", 480, 800),
    ):
        start, stop = f"start_{state}", f"stop_{state}"
        window = f"from=$&{start} to=$&{stop}"
        analyses += [
            f"meas tran {start} when raw=$&mid rise=1 td={after}n",
            f"meas tran {stop} when raw=$&mid rise=65 td={after}n",
            f"let raw64_{state} = {stop}-{start}",
            f"meas tran q1_{state} when divided=$&mid rise=1 td={after}n",
            f"meas tran q3_{state} when divided=$&mid rise=3 td={after}n",
            (
                f"meas tran drive64_{state} trig {state} val=$&mid rise=1 td={after}n "
                f"targ {state} val=$&mid rise=65 td={after}n"
            ),
            f"meas tran current_{state} avg i(vbus) {window}",
            f"meas tran supply_{state} avg i(vdd) {window}",
            f"meas tran swing_{state} pp {state} {window}",
            f"meas tran inactive_{state} max {inactive} {window}",
            f"meas tran rail_{state} pp rail {window}",
            f"meas tran quiet_{state} pp v(vq) {window}",
            f"meas tran junction_{state} min contact {window}",
            f"meas tran contact_pp_{state} pp contact {window}",
            f"meas tran select_{state} min selected {window}",
            f"meas tran load_{state} pp dummy_load {window}",
        ]
        # Localize a count failure without loading any internal divider node.
        if control == "stages":
            for i in range(1, 5):
                node = f"d{i}_{state}"
                analyses += [
                    f"let {node} = v(xbank.xaggr_div.d{i})-v(vs)",
                    f"meas tran first_{node} when {node}=$&mid rise=1 td={after}n",
                    f"meas tran last_{node} when {node}=$&mid rise=3 td={after}n",
                ]
                measure[f"divide_{node}"] = (
                    f"32*(last_{node}-first_{node})/raw64_{state}"
                )
                measure[f"end_{node}_s"] = f"last_{node}"
                checks[f"end_{node}_s"] = {"max_exclusive": end / 1e9}
                checks[f"divide_{node}"] = {"min": 0.99 * 2**i, "max": 1.01 * 2**i}
        shift = f"shift_{state}_a"
        measure.update(
            {
                f"window_end_{state}_s": stop,
                f"count_end_{state}_s": f"q3_{state}",
                f"raw_{state}_hz": f"64/raw64_{state}",
                f"divide_{state}": f"32*(q3_{state}-q1_{state})/raw64_{state}",
                f"drive_to_raw_{state}": f"raw64_{state}/drive64_{state}",
                f"drive_{state}_frac": f"swing_{state}/(2*mid)",
                f"inactive_{state}_frac": f"inactive_{state}/(2*mid)",
                f"supply_{state}_a": f"-supply_{state}",
                f"rail_{state}_pp_v": f"rail_{state}",
                f"quiet_{state}_pp_v": f"quiet_{state}",
                f"contact_min_{state}_v": f"junction_{state}",
                f"contact_{state}_pp_v": f"contact_pp_{state}",
                f"selected_{state}_frac": f"select_{state}",
                f"dummy_load_{state}_pp_v": f"load_{state}",
                f"bus_{state}_a": f"-current_{state}",
                shift: f"m_bus_{state}_a-m_parked_a",
                f"below_res_{state}": f"abs(m_{shift}) le {render.I_RES_A:g}",
            }
        )
        checks.update(
            {
                f"window_end_{state}_s": {"max_exclusive": end / 1e9},
                f"count_end_{state}_s": {"max_exclusive": end / 1e9},
                f"selected_{state}_frac": {"min": 0.95},
                f"bus_{state}_a": {"min": render.MIN_VICTIM_CURRENT_A},
                f"drive_to_raw_{state}": {"min": 0.99, "max": 1.01},
                f"divide_{state}": {"min": 31.68, "max": 32.32},
                f"drive_{state}_frac": {"min": render.MIN_DRIVE_SWING_FRAC},
                f"inactive_{state}_frac": {"max": 0.05},
                f"contact_min_{state}_v": {"min": 1e-6},
            }
        )
    # At each load, distinguish real excitation from its idle rail ripple.
    measure["dummy_load_switched"] = "m_dummy_load_dummy_pp_v gt m_dummy_load_pair_pp_v"
    measure["contact_switched"] = "m_contact_pair_pp_v gt m_contact_dummy_pp_v"
    checks["dummy_load_switched"] = {"min": 1}
    checks["contact_switched"] = {"min": 1}
    measure["pair_minus_dummy_a"] = "m_shift_pair_a-m_shift_dummy_a"
    manifest = {
        "name": "rf_sub_bank_supply",
        "netlist": "bank_supply.spice",
        "claim": "The selected B50 detector stays biased while the standalone oscillator drives its loaded dummy or the B50 contact, with a countable /32 output and reverse-biased B50 contact.",
        "netlist_provenance": "schematic (standalone RF-SUB LVS reference with junction models and assumed external rail impedances)",
        "model_families": ["diode"],
        "options": ["klu", "method=gear", f"reltol={reltol}"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": "How much does the selected detector bus current change when the complete bank switches into the dummy or B50 contact?",
            "on_die_reference": "Aggressor-off B50 detector, then ctl_en selects the bank's loaded dummy with B50 still addressed. cal_en stays low throughout.",
            "notes": [
                "The free-running RO, divider, buffer, decoupling, select gates, eight pair drivers and dummy driver all use the drawn circuit. Both isolated well pins follow local VDD. The 10-bit tester bisects the parked bus response through 50 ohm, measures both adjacent codes bracketing 30 µA and holds the closer one. Each trial powers up from zero over 10 ns. Its 50–60 ns mean must repeat within 10 nA in the final parked window. The bus is sensed through 100 ohm from 1.2 V. The tester sources refer to the external return. Digital controls follow the bank rails, with cal_en tied to the aggressor return.",
                "The supply and the separate aggressor and victim returns each have an assumed 1 ohm and 2 nH in series. The returns share a further 0.1 ohm and 0.1 nH. Each driven result subtracts the same parked DC current and averages 64 raw RO periods. The divided-output ratio is checked separately at half the applied supply relative to the aggressor return. Positive shift means increased detector current.",
                "The dummy switches into the implemented 6 x 6 µm MIM load. Unlike B50 it has no calibrator divider on its drive. The two loads and their switching currents may differ. The contact diodes and well junctions load the bank, but there is no path for lateral substrate propagation. The residual includes electrical feedthrough through the implemented circuit. The 10 nA difference resolution is assumed.",
            ],
        },
    }
    if control == "stages":
        manifest["evidence"]["notes"].append(
            "The d1 through d4 probes measure the first four divider stages at the "
            "same threshold as the output pin. Each stage period is compared with the "
            "raw clock in both steady drive windows."
        )
    if control == "clamped":
        manifest["evidence"]["notes"].append(
            "External 100 µohm voltage clamps track each rail's own parked level in the "
            "final transient. The unclamped trim measures these levels at the held code. "
            "Each rail must move at most 10 µV from its parked voltage while switching."
        )
    return {
        "bank_supply.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", choices=("fine", "clamped", "stages"))
    control = parser.parse_args().control
    root = Path(__file__).resolve().parent / "bank_supply"
    dest = (root / "_build" / "controls" / control if control else root) / "testbench"
    dest.mkdir(parents=True, exist_ok=True)
    for name, content in experiment(control).items():
        (dest / name).write_text(content)
