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
            "Vdd vdd 0 {vdd_val}",
            # Same assumed branch and bond impedances as the replica supply bench.
            "Ldd vdd ld 2n",
            "Rdd ld vd 1",
            "Lss vs ls 2n",
            "Rss ls common 1",
            "Lquiet vq lq 2n",
            "Rquiet lq common 1",
            "Lbond common lb 0.1n",
            "Rbond lb 0 0.1",
            "Vbus vread 0 1.2",
            "Rbus vread bus 100",
            "Vcode code 0 0",
            f"Ecmd cmd hold code 0 {{vdd_val/{bias.MAX_CODE}}}",
            "Vhold hold 0 0",
            "Rout cmd bias 50",
            "Vrun run 0 PWL(0 0 40n 0 40.2n 1)",
            "Vdummy dummy 0 PWL(0 1 420n 1 420.2n 0)",
            "Benable enable vs V=v(run)*v(vd,vs)",
            "Bcontrol control vs V=v(dummy)*v(vd,vs)",
        ]
    )
    if clamped:
        # Open at DC, so the tester trims the same bank at the same rail
        # voltages. In this short transient 1 mF holds each rail near its
        # parked voltage. Measure the excursion to check this assumption.
        cards.extend(f"Cclamp_{rail} {rail} 0 1m" for rail in ("vd", "vs", "vq"))
    return cards


def experiment(control: str | None = None) -> dict[str, str]:
    if control not in (None, "fine", "clamped"):
        raise ValueError(f"Unknown bank supply control {control!r}")
    step, reltol = ("5p", "1e-5") if control is None else ("2.5p", "2e-6")
    cards = fixture(clamped=control == "clamped")
    analyses = [
        (
            "save i(vbus) i(vdd) v(vdd) v(vd) v(vq) v(vs) v(count) v(xbank.aggr_raw) "
            "v(xbank.adrv_ctl) v(xbank.adrv_0) v(xbank.ag_b50) v(xbank.ag_ctl) "
            "v(xbank.ro_en) v(xbank.psel_0)"
        ),
        f"dc Vcode 0 {bias.MAX_CODE} 1",
        f"let ranking = sortorder(abs(-i(vbus)-{bias.TARGET_A:g}))",
        "let best = ranking[0]",
        f"let cmd = best*v(vdd)[0]/{bias.MAX_CODE}",
        "set held_code = $&best",
        "alter vhold = $&cmd",
        f"tran {step} 800n 0 {step}",
        "let mid = v(vdd)[0]/2",
        "let raw = v(xbank.aggr_raw)-v(vs)",
        "let divided = v(count)-v(vs)",
        "let dummy = v(xbank.adrv_ctl)-v(vs)",
        "let pair = v(xbank.adrv_0)-v(vs)",
        "let contact = v(xbank.ag_b50)-v(vs)",
        "let dummy_load = v(xbank.ag_ctl)-v(vs)",
        "let rail = v(vd)-v(vs)",
        "let selected = (v(xbank.psel_0)-v(vs))/rail",
        "let enabled = (v(xbank.ro_en)-v(vs))/rail",
        "meas tran parked avg i(vbus) from=20n to=40n",
        "meas tran supply_off avg i(vdd) from=20n to=40n",
        "meas tran off max enabled from=20n to=40n",
        "meas tran select_min min selected from=20n to=800n",
    ]
    measure = {
        "held_code": "$held_code",
        "parked_a": "-parked",
        "parked_supply_a": "-supply_off",
        "trim_error_a": f"-parked-{bias.TARGET_A:g}",
        "parked_enable_frac": "off",
        "selected_min_frac": "select_min",
    }
    checks = {
        "trim_error_a": {"min": -1e-6, "max": 1e-6},
        "parked_enable_frac": {"max": 0.05},
        "selected_min_frac": {"min": 0.95},
    }
    for rail in ("vd", "vs", "vq"):
        key = f"{rail}_excursion_v"
        measure[key] = f"vecmax(abs(v({rail})-v({rail})[0]))"
        if control == "clamped":
            checks[key] = {"max": 1e-5}
    # Synchronize the average to two entire /32 periods, including the
    # divider's longest switching cycle. Bound the end to its own slot.
    for state, inactive, after, end in (
        ("dummy", "pair", 100, 420),
        ("pair", "dummy", 480, 800),
    ):
        start, stop = f"start_{state}", f"stop_{state}"
        window = f"from=$&{start} to=$&{stop}"
        analyses += [
            f"meas tran {start} when divided=$&mid rise=1 td={after}n",
            f"meas tran {stop} when divided=$&mid rise=3 td={after}n",
            (
                f"meas tran raw64_{state} trig raw val=$&mid rise=1 td={after}n "
                f"targ raw val=$&mid rise=65 td={after}n"
            ),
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
            f"meas tran load_{state} pp dummy_load {window}",
        ]
        shift = f"shift_{state}_a"
        measure.update(
            {
                f"window_end_{state}_s": stop,
                f"raw_{state}_hz": f"64/raw64_{state}",
                f"divide_{state}": f"32*({stop}-{start})/raw64_{state}",
                f"drive_to_raw_{state}": f"raw64_{state}/drive64_{state}",
                f"drive_{state}_frac": f"swing_{state}/(2*mid)",
                f"inactive_{state}_frac": f"inactive_{state}/(2*mid)",
                f"supply_{state}_a": f"-supply_{state}",
                f"rail_{state}_pp_v": f"rail_{state}",
                f"quiet_{state}_pp_v": f"quiet_{state}",
                f"contact_min_{state}_v": f"junction_{state}",
                f"dummy_load_{state}_pp_v": f"load_{state}",
                f"bus_{state}_a": f"-current_{state}",
                shift: f"m_bus_{state}_a-m_parked_a",
                f"below_res_{state}": f"abs(m_{shift}) le {render.I_RES_A:g}",
            }
        )
        checks.update(
            {
                f"window_end_{state}_s": {"max_exclusive": end * 1e-9},
                f"bus_{state}_a": {"min": render.MIN_VICTIM_CURRENT_A},
                f"drive_to_raw_{state}": {"min": 0.99, "max": 1.01},
                f"divide_{state}": {"min": 31.68, "max": 32.32},
                f"drive_{state}_frac": {"min": render.MIN_DRIVE_SWING_FRAC},
                f"inactive_{state}_frac": {"max": 0.05},
                f"contact_min_{state}_v": {"min": 1e-6},
            }
        )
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
                "The free-running RO, divider, buffer, decoupling, select gates, eight pair drivers and dummy driver all use the drawn circuit. Both isolated well pins follow local VDD. The 10-bit source holds the closest parked code to 30 µA through 50 ohm. The bus is sensed through 100 ohm from 1.2 V. The tester sources refer to the external return. Digital controls follow the bank rails, with cal_en tied to the aggressor return.",
                "The supply and the separate aggressor and victim returns each have an assumed 1 ohm and 2 nH in series. The returns share a further 0.1 ohm and 0.1 nH. Each driven result subtracts the same parked DC current and averages two complete divided periods. Positive shift means increased detector current.",
                "The dummy switches into the implemented 6 x 6 µm MIM load. Unlike B50 it has no calibrator divider on its drive. The two loads and their switching currents may differ. The contact diodes and well junctions load the bank, but there is no path for lateral substrate propagation. The residual includes electrical feedthrough through the implemented circuit. The 10 nA difference resolution is assumed.",
            ],
        },
    }
    if control == "clamped":
        manifest["evidence"]["notes"].append(
            "Numerical control at the refined solver settings. A 1 mF capacitor holds each "
            "of vd, vs and vq near its parked DC voltage. Each rail must move at most 10 µV "
            "over the transient. The three clamps are external to the bank."
        )
    return {
        "bank_supply.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", choices=("fine", "clamped"))
    control = parser.parse_args().control
    root = Path(__file__).resolve().parent / "bank_supply"
    dest = (root / "_build" / "controls" / control if control else root) / "testbench"
    dest.mkdir(parents=True, exist_ok=True)
    for name, content in experiment(control).items():
        (dest / name).write_text(content)
