# SPDX-License-Identifier: Apache-2.0
"""Sweep the phase of the dummy-to-B50 handoff and read the B50 select level.

`bank_supply` hands the running buffer from the loaded dummy to the B50
contact once, 100 measured raw periods after its dummy window opens, and its
whole-run select minimum can fall in that transient. This bench keeps the same
bank, rails, tester trim and solver settings, and changes only when the
handoff happens:

* ``recorded`` repeats the `bank_supply` handoff time, command for command;
* ``p00`` .. ``p11`` hand off at twelve phases of one raw period, counted from
  the first raw rising edge after the dummy window opens (135 ns);
* ``early`` repeats the phase of ``recorded`` at that early edge, so the two
  can be compared at one phase.

Each transient stops 15 ns after its handoff.

    python3 sim/benches/rf_sub/bank_handoff.py          # writes both testbenches
"""

import json
from pathlib import Path

if __package__:
    from . import bank_supply, bias, render
else:
    import bank_supply
    import bias
    import render

#: Handoff phases per raw period.
PHASES = 12
#: Simulated time after each handoff. The recorded minima below 95% fall within
#: 1.3 ns.
TAIL_NS = 15
#: The switched drivers are judged from this long after the handoff.
DRIVEN_AFTER_NS = 5
#: Allowed error of a handoff phase, in raw periods.
PHASE_TOLERANCE = 0.005
#: Allowed difference between the early and the recorded handoff at one phase.
REPLAY_TOLERANCE = 0.002
SELECT_MIN_FRAC = 0.95
DUMMY_OPENS_NS = bank_supply.RUN_NS + bank_supply.SETTLE_NS["dummy"]
#: Bench name -> (step, reltol), the two settings of the switching-bank records.
SETTINGS = {
    "bank_handoff": ("5p", "1e-5"),
    "bank_handoff_fine": ("2.5p", "2e-6"),
}
SWEEP = [f"p{k:02d}" for k in range(PHASES)]
HANDOFFS = ["recorded", *SWEEP, "early"]


def handoff(tag: str, step: str, *, keep: bool = False) -> list[str]:
    """Run to 15 ns past a handoff at ``$hand`` and keep its readings as variables.

    The phase is the handoff time after the preceding raw rising edge, in
    periods. The search for that edge starts half a phase step late so that an
    edge at the handoff itself is found rather than the one before it.
    """
    cards = [
        "alter vhand = $hand",
        f"let stop = ($hand) + {TAIL_NS}n",
        "set stop = $&stop",
        f"tran {step} $stop 0 {step} uic",
        "let mid = vecmax(v(vdd))/2",
        "let raw = v(xbank.aggr_raw)-v(vs)",
        "let selected = (v(xbank.psel_0)-v(vs))/(v(vd)-v(vs))",
        "let dummy = v(xbank.adrv_ctl)-v(vs)",
        "let pair = v(xbank.adrv_0)-v(vs)",
        f"let seek = ($hand) - ($period)*{1 - 0.5 / PHASES:.6f}",
        "meas tran edge when raw=$&mid rise=1 td=$&seek",
        "let phase = (($hand) - edge)/($period)",
        f"set phase_{tag} = $&phase",
        f"meas tran dip_{tag} min selected from=$hand to=$stop",
        f"set dip_{tag} = $&dip_{tag}",
        # The sample holding that minimum, as a time after the handoff.
        "let inside = (time ge ($hand))*(time le ($stop))",
        "let masked = selected*inside + 2*(1-inside)",
        "let order = sortorder(masked)",
        "let lowest = order[0]",
        "let after = time[lowest] - ($hand)",
        f"set after_{tag} = $&after",
        # The handoff must be real: dummy driven before, B50 driven after.
        "let before = ($hand) - 2*($period)",
        f"let driven = ($hand) + {DRIVEN_AFTER_NS}n",
        "meas tran swing_before pp dummy from=$&before to=$hand",
        "meas tran swing_after pp pair from=$&driven to=$stop",
        "meas tran idle_after max dummy from=$&driven to=$stop",
        "let value = swing_before/(2*mid)",
        "if value lt $dummy_swing",
        "set dummy_swing = $&value",
        "end",
        "let value = swing_after/(2*mid)",
        "if value lt $pair_swing",
        "set pair_swing = $&value",
        "end",
        "let value = idle_after/(2*mid)",
        "if value gt $dummy_idle",
        "set dummy_idle = $&value",
        "end",
    ]
    if tag == "recorded":
        cards += [
            "let enabled = (v(xbank.ro_en)-v(vs))/(v(vd)-v(vs))",
            "meas tran parked avg i(vbus) from=60n to=80n",
            "meas tran off max enabled from=60n to=80n",
            "meas tran level min selected from=$&before to=$hand",
            "set parked = $&parked",
            "set off = $&off",
            "set level = $&level",
        ]
    return cards if keep else [*cards, "destroy $curplot"]


def experiment(bench: str = "bank_handoff") -> dict[str, str]:
    step, reltol = SETTINGS[bench]
    cards = bank_supply.fixture(clamped=False)
    analyses = [
        (
            "save i(vbus) v(vdd) v(vd) v(vs) v(xbank.aggr_raw) v(xbank.adrv_ctl) "
            "v(xbank.adrv_0) v(xbank.ro_en) v(xbank.psel_0)"
        ),
        *bank_supply.trim(False),
        "set dummy_swing = 1e9",
        "set pair_swing = 1e9",
        "set dummy_idle = 0",
        # The lead-in of `bank_supply`, which sizes its handoff, plus the
        # settled period and the first raw edge once the dummy window opens.
        f"tran {step} 200n 0 {step} uic",
        "let mid = vecmax(v(vdd))/2",
        "let raw = v(xbank.aggr_raw)-v(vs)",
        f"let lead = {8 * bank_supply.SLOWEST_PERIOD_NS}n",
        "meas tran lead trig raw val=$&mid rise=1 td=100n targ raw val=$&mid rise=9 td=100n",
        f"let span = {bank_supply.OBSERVE_PERIODS}*lead/8",
        (
            f"meas tran four trig raw val=$&mid rise=1 td={DUMMY_OPENS_NS}n "
            f"targ raw val=$&mid rise=5 td={DUMMY_OPENS_NS}n"
        ),
        f"meas tran base when raw=$&mid rise=1 td={DUMMY_OPENS_NS}n",
        "let period = four/4",
        "set period = $&period",
        "set base = $&base",
        "set handoff = $&span",
        "destroy $curplot",
        f"let end_dummy_s = {DUMMY_OPENS_NS}n+$handoff",
        "set hand = $&end_dummy_s",
        "set hand_recorded = $hand",
        *handoff("recorded", step),
    ]
    for k, tag in enumerate(SWEEP):
        analyses += [
            f"let hand = ($base) + ($period)*{k}/{PHASES}",
            "set hand = $&hand",
            *handoff(tag, step),
        ]
    analyses += [
        # A handoff just before its raw edge reads as a small negative phase.
        "let hand = ($base) + ($period)*($phase_recorded)",
        "set hand = $&hand",
        *handoff("early", step, keep=True),
    ]
    measure = {
        "held_code": "$held_code",
        "low_code": "$low",
        "high_code": "$high",
        "code_spacing": "$high - $low",
        "low_a": "$i_low",
        "high_a": "$i_high",
        "parked_a": "-($parked)",
        "hold_repeat_error_a": "-($parked) - $held_a",
        "trim_error_a": f"-($parked) - {bias.TARGET_A:g}",
        "parked_enable_frac": "$off",
        "raw_hz": "1/($period)",
        "handoff_recorded_s": "$hand_recorded",
        "select_before_frac": "$level",
        "drive_dummy_min_frac": "$dummy_swing",
        "drive_pair_min_frac": "$pair_swing",
        "inactive_dummy_max_frac": "$dummy_idle",
    }
    checks = {
        "code_spacing": {"min": 1, "max": 1},
        "low_a": {"max": bias.TARGET_A},
        "high_a": {"min": bias.TARGET_A},
        "hold_repeat_error_a": {"min": -render.I_RES_A, "max": render.I_RES_A},
        "trim_error_a": {"min": -1e-6, "max": 1e-6},
        "parked_enable_frac": {"max": 0.05},
        "raw_hz": {"min": 100e6, "max": 500e6},
        "select_before_frac": {"min": SELECT_MIN_FRAC},
        "drive_dummy_min_frac": {"min": render.MIN_DRIVE_SWING_FRAC},
        "drive_pair_min_frac": {"min": render.MIN_DRIVE_SWING_FRAC},
        "inactive_dummy_max_frac": {"max": 0.05},
    }
    for tag in HANDOFFS:
        measure.update(
            {
                f"phase_{tag}": f"$phase_{tag}",
                f"select_{tag}_frac": f"$dip_{tag}",
                f"dip_{tag}_after_s": f"$after_{tag}",
            }
        )
        checks[f"select_{tag}_frac"] = {"min": SELECT_MIN_FRAC}
    for k, tag in enumerate(SWEEP):
        checks[f"phase_{tag}"] = {
            "min": k / PHASES - PHASE_TOLERANCE,
            "max": k / PHASES + PHASE_TOLERANCE,
        }
    measure["phase_early_error"] = "m_phase_early - m_phase_recorded"
    measure["early_minus_recorded_frac"] = (
        "m_select_early_frac - m_select_recorded_frac"
    )
    checks["phase_early_error"] = {"min": -PHASE_TOLERANCE, "max": PHASE_TOLERANCE}
    checks["early_minus_recorded_frac"] = {
        "min": -REPLAY_TOLERANCE,
        "max": REPLAY_TOLERANCE,
    }
    manifest = {
        "name": f"rf_sub_{bench}",
        "netlist": "bank_supply.spice",
        "claim": "The B50 select level stays at or above 95% of the local rail through a dummy-to-B50 handoff at any phase of the raw clock.",
        "netlist_provenance": "schematic (standalone RF-SUB LVS reference with junction models and assumed external rail impedances)",
        "model_families": ["diode"],
        "options": ["klu", "method=gear", f"reltol={reltol}"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": "Does the B50 select minimum at the dummy-to-B50 handoff depend on the phase of the handoff, and does the one handoff of the switching-bank record capture the worst case?",
            "on_die_reference": "The same bank driving its loaded dummy with B50 addressed, over the two raw periods before each handoff.",
            "notes": [
                "The circuit, rails, tester trim and solver settings are those of the switching-bank supply bench. Only the time at which ctl_en falls changes. Each transient starts from discharged nodes and stops 15 ns after its handoff, so it measures the handoff transient and the first B50 cycles. The settled B50 level is in the switching-bank record.",
                "The recorded handoff repeats the switching-bank handoff, 100 lead-in periods after 135 ns. The twelve swept handoffs start at the first raw rising edge after 135 ns and step by one twelfth of the raw period. The early handoff repeats the phase of the recorded one at that edge. Each phase is measured from the preceding raw rising edge in its own transient.",
                "The select level is the B50 decoder output above the aggressor return, as a fraction of the instantaneous local rail, from the start of the 0.2 ns ctl_en ramp to 15 ns later. The 95% limit is the assumed limit of the switching-bank bench. The dummy driver must swing before each handoff and stay low from 5 ns after it, and the B50 driver must swing from then.",
                "ctl_en is an ideal 0.2 ns ramp referred to the bank rails. On die it is a static tester pin, and the readout averages the detector current long after any handoff.",
            ],
        },
    }
    return {
        "bank_supply.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    for name in SETTINGS:
        dest = Path(__file__).resolve().parent / name / "testbench"
        dest.mkdir(parents=True, exist_ok=True)
        for filename, content in experiment(name).items():
            (dest / filename).write_text(content)
