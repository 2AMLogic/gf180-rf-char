# SPDX-License-Identifier: Apache-2.0
"""Measure supply/return feedthrough with the standalone RF-SUB bank switching."""

import argparse
import json
from pathlib import Path

if __package__:
    from . import bias, render
else:
    import bias
    import render


RAILS = ("vd", "vs", "vq")


def rail_clamps() -> list[str]:
    """External clamps on the three bank rails, open until ``arm`` is 1.

    At the start of an armed transient each reference ramps with VDD to the
    rail voltage sampled at trim.
    """
    cards = ["Varm arm 0 0"]
    for rail in RAILS:
        cards += [
            f"Vgoal_{rail} goal_{rail} 0 0",
            f"Bclamp_{rail} {rail} 0 I=v(arm)*1e4*(v({rail})-v(goal_{rail})*v(vdd)/{{vdd_val}})",
        ]
    return cards


def fixture(*, clamped: bool, cell="rf_sub", victim="b50") -> list[str]:
    pairs = bias.layout_pairs(cell)
    index = [pair["tag"] for pair in pairs].index(victim)
    cards = bias.bank_circuit(pairs, cell=cell)
    cards.append(
        bias.bank_instance(
            cards,
            "Xbank",
            cell=cell,
            vdd="vd",
            vss="vs",
            vss_q="vq",
            **({"vdd_q": "vdq"} if cell == bias.QUIET_BANK else {"v_pw_iso": "vd"}),
            **{f"s{bit}": "vd" if index >> bit & 1 else "vs" for bit in range(3)},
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
            # The final transient moves the dummy-to-B50 handoff to suit the
            # measured clock, then repeats with the oscillator gated off.
            "Vgate gate 0 1",
            "Vhand hand 0 420n",
            "Bdummy dummy 0 V=max(0,min(1,(v(hand)+0.2n-time)/0.2n))",
            "Benable enable vs V=v(run)*v(gate)*v(vd,vs)",
            "Bcontrol control vs V=v(dummy)*v(vd,vs)",
        ]
    )
    if cell == bias.QUIET_BANK:
        # A second lead from the same off-die source, with its own R and L.
        # Vdd still measures the total current drawn by both branches.
        cards += bias.quiet_lead()
    if clamped:
        cards += rail_clamps()
    return cards


# The parked dynamic divider has floating storage nodes at DC. Power up the
# intact bank for each tester trial and sample the settled bus.
TRIM_READ = [
    "tran 0.25n 60n 0 0.25n uic",
    "meas tran reading avg i(vbus) from=50n to=60n",
    "let amps = -reading",
]
# The trim ends by applying the held code.
HOLD_CODE = "alter vcode = $held_code"


def arm_clamps() -> list[str]:
    """Sample the unclamped parked rails at the held code, then arm the clamps."""
    cards = list(TRIM_READ)
    for rail in RAILS:
        cards += [
            f"meas tran goal_{rail} avg v({rail}) from=50n to=60n",
            f"alter vgoal_{rail} = $&goal_{rail}",
        ]
    return [*cards, "destroy $curplot", "alter varm = 1"]


def trim(clamped: bool) -> list[str]:
    read = TRIM_READ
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
        HOLD_CODE,
    ]
    return search + arm_clamps() if clamped else search


# Absolute averaging windows (ns) of record 20261231-053822-2963a70, from its
# retained logs: that run subtracted an earlier parked mean from these.
ARCHIVED_WINDOWS_NS = {
    "reference": {"dummy": (135.921, 239.864), "pair": (480.204, 584.127)},
    "reference-fine": {"dummy": (135.877, 239.737), "pair": (481.510, 585.350)},
}


def archived_reference(control: str) -> dict[str, str]:
    """Oscillator-off bus current over the frozen record's own time windows."""
    step, reltol = ("5p", "1e-5") if control == "reference" else ("2.5p", "2e-6")
    frozen = bias.HERE / "bank_supply/corners/20261231-053822-2963a70/frozen"
    cards = [
        "Vrun run 0 0" if card.startswith("Vrun ") else card
        for card in (frozen / "bank_supply.spice").read_text().splitlines()
    ]
    analyses = [
        "save i(vbus) v(vd) v(vs) v(xbank.ro_en)",
        *trim(False),
        f"tran {step} 590n 0 {step} uic",
        "let enabled = (v(xbank.ro_en)-v(vs))/(v(vd)-v(vs))",
        "meas tran parked avg i(vbus) from=60n to=80n",
        "meas tran off max enabled from=60n to=590n",
    ]
    measure = {"held_code": "$held_code", "parked_a": "-parked", "enable_frac": "off"}
    for state, (start, stop) in ARCHIVED_WINDOWS_NS[control].items():
        analyses.append(
            f"meas tran current_{state} avg i(vbus) from={start}n to={stop}n"
        )
        measure[f"ref_{state}_a"] = f"-current_{state}"
        measure[f"drift_{state}_a"] = f"-current_{state}+parked"
    manifest = {
        "name": "rf_sub_bank_supply_reference",
        "netlist": "bank_supply.spice",
        "claim": "Oscillator-off detector bus current over the windows of the frozen switching record.",
        "netlist_provenance": "schematic (standalone RF-SUB LVS reference with junction models and assumed external rail impedances)",
        "model_families": ["diode"],
        "options": ["klu", "method=gear", f"reltol={reltol}"],
        "analyses": analyses,
        "measure": measure,
        "checks": {"enable_frac": {"max": 0.05}},
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": "How much does the parked detector bus current move by the time of each switching window?",
            "on_die_reference": "The same bank and held code with meas_en held low throughout.",
        },
    }
    return {
        "bank_supply.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


# Window sizing in ns, or in raw clock periods where marked. Each mode settles,
# then is observed for long enough to hold two divided periods at any phase.
RUN_NS = 80
SETTLE_NS = {"dummy": 55, "pair": 60}
OBSERVE_PERIODS = 100
# Raw period assumed if the lead-in cannot measure one: the slowest intended.
SLOWEST_PERIOD_NS = 10
# Assumed lowest level of the victim select gate, as a fraction of the local rail.
SELECT_MIN_FRAC = 0.95
# Largest movement of a clamped rail from its parked level.
CLAMP_LIMITS = {f"{rail}_excursion_v": {"max": 1e-5} for rail in RAILS}
# The recorded clamped bench claims that neither shift reaches the resolution.
CLAMPED_CLAIM_LIMITS = {"below_res_dummy": {"min": 1}, "below_res_pair": {"min": 1}}
AC_PAIRS = {"ac-b50": "b50", "ac-i50": "i50"}
QUIET_PAIRS = {"quiet-b50": "b50", "quiet-i50": "i50"}
# Controls that are recorded benches of their own: control -> bench directory.
RECORDED = {
    "fine": "bank_supply_fine",
    "clamped-5p": "bank_supply_clamped",
    "buffered-select": "bank_supply_buffered",
    "return": "bank_supply_return",
    "i50": "bank_supply_i50",
    **{control: f"bank_supply_ac_{tag}" for control, tag in AC_PAIRS.items()},
    **{control: f"bank_supply_quiet_{tag}" for control, tag in QUIET_PAIRS.items()},
}
#: Controls that put the `v_pw_iso` pin on the victim return, the tie DR-0004
#: proposes, and the pair each one addresses: control -> pair tag.
RETURN_TIE = {"return": "b50", "i50": "i50"}
CONTROLS = (
    "fine",
    "finer",
    "clamped",
    "clamped-5p",
    "buffered-select",
    "stages",
    "shared-clock",
    *RETURN_TIE,
    *AC_PAIRS,
    *QUIET_PAIRS,
)


def return_tie(cards: list[str], victim: str = "b50") -> list[str]:
    """Move the bank's pocket pin to the victim return and address ``victim``.

    The ratified RF-SUB row ties the isolated pockets to local VDD, and the
    switching bank addresses B50. Here `v_pw_iso` goes to the bank's victim
    return, as DR-0004 proposes, and the three address pins select the pair
    whose detector is read and whose contact is driven.
    """
    index = [pair["tag"] for pair in bias.layout_pairs()].index(victim)
    pins = next(c for c in cards if c.startswith(".subckt rf_sub ")).split()[2:]
    banks = [i for i, card in enumerate(cards) if card.startswith("Xbank ")]
    if len(banks) != 1:
        raise ValueError("expected one bank instance")
    name, *nets, cell = cards[banks[0]].split()
    ports = dict(zip(pins, nets, strict=True))
    drawn = {"v_pw_iso": "vd", "vss_q": "vq", "s0": "vs", "s1": "vs", "s2": "vs"}
    if {pin: ports[pin] for pin in drawn} != drawn:
        raise ValueError(f"unexpected bank instance: {cards[banks[0]]}")
    ports["v_pw_iso"] = ports["vss_q"]
    for bit in range(3):
        ports[f"s{bit}"] = "vd" if index >> bit & 1 else "vs"
    out = list(cards)
    out[banks[0]] = " ".join([name, *ports.values(), cell])
    return out


def probe_pair(analyses: list[str], victim: str = "b50", *, cell="rf_sub") -> list[str]:
    """Read the driver, contact and select gate of ``victim`` in place of B50's."""
    index = [pair["tag"] for pair in bias.layout_pairs(cell)].index(victim)
    nodes = {
        "v(xbank.adrv_0)": f"v(xbank.adrv_{index})",
        "v(xbank.ag_b50)": f"v(xbank.ag_{victim})",
        "v(xbank.psel_0)": f"v(xbank.psel_{index})",
    }
    if not all(any(node in card for card in analyses) for node in nodes):
        raise ValueError("the analyses do not probe the B50 pair")
    out = []
    for card in analyses:
        for old, new in nodes.items():
            card = card.replace(old, new)
        out.append(card)
    return out


def buffered_select(cards: list[str]) -> list[str]:
    """What-if: take each victim select gate off its decoder's clock-gating enable.

    In the drawn bank the decoded enable of a pair gates the clock in both
    halves of its `rf_bank_clk_cell` and is also the victim select gate. Here
    only the first half gates the clock. The second, with its clock input on
    VDD, buffers the enable (`pdec_k`) onto the select gate (`psel_k`), so each
    aggressor driver is one inverter instead of two. The dummy driver is wired
    the same way. No layout has this wiring.
    """
    drawn = ["aggr_pair", "aggr_pair", "psel_{k}", "adrv_{k}", "adrv_{k}"]
    out, pairs, dummies = [], 0, 0
    for card in cards:
        fields = card.split()
        if fields and fields[0].startswith("Xsub_pdec_"):
            k = fields[0].rsplit("_", 1)[1]
            if fields[5:10] != [net.format(k=k) for net in drawn]:
                raise ValueError(f"unexpected pair decoder: {card}")
            fields[5:10] = ["aggr_pair", "vdd", f"pdec_{k}", f"adrv_{k}", f"psel_{k}"]
            pairs += 1
        elif fields and fields[0] == "Xsub_ctl_drv":
            if fields[5:10] != ["aggr_buf", "aggr_buf", "ctl_sel", "adrv_ctl", "adrv_ctl"]:
                raise ValueError(f"unexpected dummy driver: {card}")
            fields[5:10] = ["aggr_buf", "vdd", "ctl_sel", "adrv_ctl", "ctl_p2_unused"]
            dummies += 1
        out.append(" ".join(fields) if fields else card)
    if (pairs, dummies) != (8, 1):
        raise ValueError("expected eight pair decoders and one dummy driver")
    return out


def edges(node: str, name: str, state: str) -> list[str]:
    """Walk every rising edge of ``node`` in one mode's observation span.

    Yields the shortest and longest successive period and the longest stretch
    without an edge (including both ends of the span), all in raw periods. A
    stopped node gives zero periods and a gap of the whole span. The edges are
    counted first: a ``meas`` that finds nothing is a fatal diagnostic.
    """
    t0, t1, raw = f"begin_{state}", f"end_{state}", f"period_{state}"
    return [
        "let points = length(time)",
        f"let high = {node} gt mid",
        "let up = high[1,points-1]*(1-high[0,points-2])",
        f"let span_mask = (time[0,points-2] ge {t0})*(time[1,points-1] le {t1})",
        f"let n_{name} = floor(mean(up*span_mask)*length(up)+0.5)",
        f"let last_{name} = {t0}",
        f"let min_{name} = 1e9",
        f"let max_{name} = 0",
        f"let gap_{name} = 0",
        "let k = 1",
        f"while k le n_{name}",
        f"meas tran edge when {node}=$&mid rise=$&k td=$&{t0}",
        f"let cycles = (edge-last_{name})/{raw}",
        f"if cycles gt gap_{name}",
        f"let gap_{name} = cycles",
        "end",
        "if k gt 1",
        f"if cycles lt min_{name}",
        f"let min_{name} = cycles",
        "end",
        f"if cycles gt max_{name}",
        f"let max_{name} = cycles",
        "end",
        "end",
        f"let last_{name} = edge",
        "let k = k+1",
        "end",
        f"let cycles = ({t1}-last_{name})/{raw}",
        f"if cycles gt gap_{name}",
        f"let gap_{name} = cycles",
        "end",
        f"if n_{name} lt 2",
        f"let min_{name} = 0",
        "end",
    ]


def experiment(control: str | None = None) -> dict[str, str]:
    if control in ARCHIVED_WINDOWS_NS:
        return archived_reference(control)
    if control not in (None, *CONTROLS):
        raise ValueError(f"Unknown bank supply control {control!r}")
    clamped = control in ("clamped", "clamped-5p")
    buffered = control == "buffered-select"
    step, reltol = ("5p", "1e-5")
    if control in ("fine", "clamped"):
        step, reltol = ("2.5p", "2e-6")
    elif control == "finer":
        step, reltol = ("1.25p", "1e-6")
    quiet = control in QUIET_PAIRS
    ac = control in AC_PAIRS or quiet
    cell = bias.QUIET_BANK if quiet else bias.AC_BANK if ac else "rf_sub"
    # The return-tie control changes the address together with its pocket pin.
    victim = (AC_PAIRS | QUIET_PAIRS | RETURN_TIE).get(control, "b50")
    cards = fixture(clamped=clamped, cell=cell, victim=victim if ac else "b50")
    if buffered:
        cards = buffered_select(cards)
    shown = victim.upper()
    if control in RETURN_TIE:
        cards = return_tie(cards, victim)
    if control == "shared-clock":
        divider = cards.index("Xaggr_div div_clk sub_div_out vdd vss rf_div32_cell")
        cards[divider] = "Xaggr_div aggr_raw sub_div_out vdd vss rf_div32_cell"
    analyses = [
        (
            "save i(vbus) i(vdd) v(vdd) v(vd) v(vq) v(vs) v(count) v(xbank.aggr_raw) "
            "v(xbank.adrv_ctl) v(xbank.adrv_0) v(xbank.ag_b50) v(xbank.ag_ctl) "
            "v(xbank.ro_en) v(xbank.psel_0)" + (" v(xbank.pdec_0)" if buffered else "")
        ),
        *trim(clamped),
        # A short lead-in measures the raw period that sizes both modes.
        f"tran {step} 200n 0 {step} uic",
        "let mid = vecmax(v(vdd))/2",
        "let raw = v(xbank.aggr_raw)-v(vs)",
        f"let lead = {8 * SLOWEST_PERIOD_NS}n",
        "meas tran lead trig raw val=$&mid rise=1 td=100n targ raw val=$&mid rise=9 td=100n",
        f"let span = {OBSERVE_PERIODS}*lead/8",
        "set handoff = $&span",
        "destroy $curplot",
        f"let end_dummy_s = {RUN_NS + SETTLE_NS['dummy']}n+$handoff",
        "set handoff = $&end_dummy_s",
        "alter vhand = $handoff",
        f"let stop_s = $handoff+{SETTLE_NS['pair']}n+(end_dummy_s-{RUN_NS + SETTLE_NS['dummy']}n)",
        "set stop_s = $&stop_s",
        f"tran {step} $stop_s 0 {step} uic",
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
        "meas tran select_min min selected from=60n to=$stop_s",
        "let begin_dummy = %dn" % (RUN_NS + SETTLE_NS["dummy"]),
        "let end_dummy = $handoff",
        "let begin_pair = $handoff+%dn" % SETTLE_NS["pair"],
        "let end_pair = $stop_s",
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
        "selected_min_frac": {"min": SELECT_MIN_FRAC},
    }
    if buffered:
        # The enable inside the B50 decoder cell, which the gated clock still
        # kicks back. It is reported: the gates it drives carry the limits.
        analyses += [
            "let decoded = (v(xbank.pdec_0)-v(vs))/rail",
            "meas tran decode_min min decoded from=60n to=$stop_s",
        ]
        measure["decoded_min_frac"] = "decode_min"
    if quiet:
        analyses[0] += " v(vdq)"
        analyses += [
            "let victim_rail = v(vdq)-v(vq)",
            "let switching_to_quiet = v(vd)-v(vq)",
        ]
    monitored_rails = (*RAILS, "vdq") if quiet else RAILS
    for rail in monitored_rails:
        key = f"{rail}_excursion_v"
        analyses += [
            f"meas tran parked_{rail} avg v({rail}) from=60n to=80n",
            f"let offset_{rail} = abs(v({rail})-parked_{rail})",
            f"meas tran excursion_{rail} max offset_{rail} from=80n to=$stop_s",
        ]
        measure[f"parked_{rail}_v"] = f"parked_{rail}"
        measure[key] = f"excursion_{rail}"
        if clamped:
            checks[key] = CLAMP_LIMITS[key]
    if control == "stages":
        analyses[0] += "".join(f" v(xbank.xaggr_div.d{i})" for i in range(1, 5))
    if ac:
        # Monitor the victim junction separately from the driven aggressor.
        # The isolated local pocket is behind the model's tie resistance.
        body = f"v(xbank.xvc_{victim}.pw)" if victim.startswith("i") else "v(vq)"
        analyses[0] += f" v(xbank.vc_{victim}) v(xbank.gate_{victim})"
        if victim.startswith("i"):
            analyses[0] += f" {body}"
        analyses += [
            f"let victim_junction = v(xbank.vc_{victim})-{body}",
            f"let victim_gate = v(xbank.gate_{victim})-v(vq)",
        ]
    # Average 64 raw periods even if the divided output stops or glitches. The
    # edge walk judges the divider separately, over the whole settled span.
    for state, inactive in (("dummy", "pair"), ("pair", "dummy")):
        start, stop = f"start_{state}", f"stop_{state}"
        window = f"from=$&{start} to=$&{stop}"
        analyses += [
            f"meas tran {start} when raw=$&mid rise=1 td=$&begin_{state}",
            f"meas tran {stop} when raw=$&mid rise=65 td=$&begin_{state}",
            f"let raw64_{state} = {stop}-{start}",
            f"let period_{state} = raw64_{state}/64",
            (
                f"meas tran drive64_{state} trig {state} val=$&mid rise=1 td=$&begin_{state} "
                f"targ {state} val=$&mid rise=65 td=$&begin_{state}"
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
            *([f"meas tran decode_{state} min decoded {window}"] if buffered else []),
            f"meas tran load_{state} pp dummy_load {window}",
        ]
        if ac:
            for signal, op in (
                ("victim_junction", "min"),
                ("victim_junction", "max"),
                ("victim_gate", "pp"),
            ):
                key = f"{signal}_{state}_{op}"
                analyses.append(f"meas tran {key} {op} {signal} {window}")
                measure[f"{key}_v"] = key
        if quiet:
            for signal in ("victim_rail", "switching_to_quiet"):
                key = f"{signal}_{state}_pp"
                analyses.append(f"meas tran {key} pp {signal} {window}")
                measure[f"{key}_v"] = key
            analyses.append(f"meas tran victim_min_{state} min victim_rail {window}")
            measure[f"victim_rail_{state}_min_v"] = f"victim_min_{state}"
        outputs = [("divided", state, "", 32)]
        # Localize a count failure without loading any internal divider node.
        if control == "stages":
            for i in range(1, 5):
                node = f"d{i}_{state}"
                analyses.append(f"let {node} = v(xbank.xaggr_div.d{i})-v(vs)")
                outputs.append((node, node, f"_d{i}", 2**i))
        for node, name, tag, ratio in outputs:
            analyses += edges(node, name, state)
            key = f"{tag}_{state}"
            measure.update(
                {
                    f"edges{key}": f"n_{name}",
                    f"divide{key}_min": f"min_{name}",
                    f"divide{key}_max": f"max_{name}",
                    f"gap{key}_periods": f"gap_{name}",
                }
            )
            band = {"min": 0.99 * ratio, "max": 1.01 * ratio}
            checks.update(
                {
                    f"divide{key}_min": band,
                    f"divide{key}_max": band,
                    f"gap{key}_periods": {"max": 1.01 * ratio},
                }
            )
        shift = f"shift_{state}_a"
        measure.update(
            {
                f"window_slack_{state}_s": f"end_{state}-{stop}",
                f"raw_{state}_hz": f"64/raw64_{state}",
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
                f"ref_{state}_a": f"-ref_{state}",
                f"parked_drift_{state}_a": f"-ref_{state}-m_parked_a",
                shift: f"m_bus_{state}_a-m_ref_{state}_a",
                f"below_res_{state}": f"abs(m_{shift}) le {render.I_RES_A:g}",
            }
        )
        if buffered:
            measure[f"decoded_{state}_frac"] = f"decode_{state}"
        checks.update(
            {
                f"window_slack_{state}_s": {"min": 0},
                f"selected_{state}_frac": {"min": SELECT_MIN_FRAC},
                f"bus_{state}_a": {"min": render.MIN_VICTIM_CURRENT_A},
                f"raw_{state}_hz": {"min": 100e6, "max": 500e6},
                f"drive_to_raw_{state}": {"min": 0.99, "max": 1.01},
                f"drive_{state}_frac": {"min": render.MIN_DRIVE_SWING_FRAC},
                f"inactive_{state}_frac": {"max": 0.05},
                f"contact_min_{state}_v": {"min": 1e-6},
            }
        )
    # The parked bus keeps drifting, so each shift subtracts the same bank's
    # current over the same absolute window with the oscillator never enabled.
    analyses += [
        "set active = $curplot",
        "set start_dummy = $&start_dummy",
        "set stop_dummy = $&stop_dummy",
        "set start_pair = $&start_pair",
        "set stop_pair = $&stop_pair",
        "alter vgate = 0",
        f"tran {step} $stop_s 0 {step} uic",
        "let ref_enabled = (v(xbank.ro_en)-v(vs))/(v(vd)-v(vs))",
        "meas tran ref_off max ref_enabled from=60n to=$stop_s",
        "meas tran ref_dummy avg i(vbus) from=$start_dummy to=$stop_dummy",
        "meas tran ref_pair avg i(vbus) from=$start_pair to=$stop_pair",
        "let ref_dummy_driver = abs((v(xbank.adrv_ctl)-v(vs))/(v(vd)-v(vs)))",
        "let ref_pair_driver = abs((v(xbank.adrv_0)-v(vs))/(v(vd)-v(vs)))",
        "meas tran ref_dummy_max max ref_dummy_driver from=$start_dummy to=$stop_dummy",
        "meas tran ref_pair_max max ref_pair_driver from=$start_pair to=$stop_pair",
        "set ref_off = $&ref_off",
        "set ref_dummy = $&ref_dummy",
        "set ref_pair = $&ref_pair",
        "set ref_dummy_max = $&ref_dummy_max",
        "set ref_pair_max = $&ref_pair_max",
        "setplot $active",
        "let ref_off = $ref_off",
        "let ref_dummy = $ref_dummy",
        "let ref_pair = $ref_pair",
    ]
    for state in ("dummy", "pair"):
        key = f"ref_drive_{state}_frac"
        measure[key] = f"$ref_{state}_max"
        checks[key] = {"max": 0.05}
    measure["ref_enable_frac"] = "ref_off"
    checks["ref_enable_frac"] = {"max": 0.05}
    # At each load, distinguish real excitation from its idle rail ripple.
    measure["dummy_load_switched"] = "m_dummy_load_dummy_pp_v gt m_dummy_load_pair_pp_v"
    measure["contact_switched"] = "m_contact_pair_pp_v gt m_contact_dummy_pp_v"
    checks["dummy_load_switched"] = {"min": 1}
    checks["contact_switched"] = {"min": 1}
    measure["pair_minus_dummy_a"] = "m_shift_pair_a-m_shift_dummy_a"
    wells = "Both isolated well pins follow local VDD."
    if ac:
        analyses = probe_pair(analyses, victim, cell=cell)
        wells = bias.AC_DESCRIPTION.format(cell=cell)
    if control in RETURN_TIE:
        analyses = probe_pair(analyses, victim)
        wells = "The isolated pocket pin follows the victim return and the deep n-wells follow local VDD."
    manifest = {
        "name": f"rf_sub_{RECORDED.get(control, 'bank_supply')}",
        "netlist": "bank_supply.spice",
        "claim": f"The selected {shown} detector stays biased while the standalone oscillator drives its loaded dummy or the {shown} contact, with a countable /32 output and reverse-biased {shown} contact.",
        "netlist_provenance": "schematic (standalone RF-SUB LVS reference with junction models and assumed external rail impedances)",
        "model_families": ["diode"],
        "options": ["klu", "method=gear", f"reltol={reltol}"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": f"How much does the selected detector bus current change when the complete bank switches into the dummy or {shown} contact?",
            "on_die_reference": f"Aggressor-off {shown} detector, then ctl_en selects the bank's loaded dummy with {shown} still addressed. cal_en stays low throughout.",
            "notes": [
                "The pre-driver gates load the ring feedback node (aggr_raw). The two existing RO output inverters clock the divider on div_clk. The raw frequency must lie in the 100–500 MHz design range in each mode. With the oscillator off, the addressed driver must stay within 5% of its local return throughout each reference window.",
                f"The free-running RO, divider, buffer, decoupling, select gates, eight pair drivers and dummy driver all use the drawn circuit. {wells} The 10-bit tester bisects the parked bus response through 50 ohm, measures both adjacent codes bracketing 30 µA and holds the closer one. Each trial powers up from zero over 10 ns. Its 50–60 ns mean must repeat within 10 nA in the final parked window. The bus is sensed through 100 ohm from 1.2 V. The tester sources refer to the external return. Digital controls follow the bank rails, with cal_en tied to the aggressor return.",
                "The supply and the separate aggressor and victim returns each have an assumed 1 ohm and 2 nH in series. The returns share a further 0.1 ohm and 0.1 nH. Each driven result averages 64 raw RO periods and subtracts the oscillator-off current over the same absolute window. The handoff and end time follow the measured raw period. Every successive divided-output period in each settled span is checked separately at half the applied supply relative to the aggressor return. Positive shift means increased detector current.",
                f"The dummy switches into the implemented 6 x 6 µm MIM load. Unlike {shown} it has no calibrator divider on its drive. The two loads and their switching currents may differ. The contact diodes and well junctions load the bank, but there is no path for lateral substrate propagation. The residual includes electrical feedthrough through the implemented circuit. The 10 nA difference resolution is assumed.",
            ],
        },
    }
    if ac:
        manifest["netlist_provenance"] = (
            f"schematic (standalone {cell} LVS reference with junction models and assumed external rail impedances)"
        )
        manifest["evidence"]["notes"].append(
            "Victim junction voltage is the n+ pad relative to its local pocket or baseline return. "
            "The gate swing is relative to the victim return. The positive contact minimum check "
            "applies to the driven aggressor relative to its own return."
        )
    if quiet:
        manifest["evidence"]["notes"].append(
            "The pad feeds, both isolated wells and four victim decouplers share vdd_q. "
            "It has its own assumed 1 ohm and 2 nH lead from the same external VDD. "
            "Supply currents include both leads. victim_rail and switching_to_quiet "
            "measure vdd_q and switching VDD relative to vss_q. The on-die metal is ideal. "
            "The checks grade operation only. Compare the shifts and residual with the "
            "shared-supply bank at the same point and solver settings."
        )
    if control == "stages":
        manifest["evidence"]["notes"].append(
            "The d1 through d4 probes measure the first four divider stages at the "
            "same threshold as the output pin. Each stage period is compared with the "
            "raw clock in both steady drive windows."
        )
    if control == "shared-clock":
        manifest["evidence"]["notes"].append(
            "Fault control: move only the divider clock input from the buffered RO output "
            "onto the feedback node shared with the aggressor pre-driver."
        )
    if clamped:
        manifest["evidence"]["notes"].append(
            "External 100 µohm voltage clamps track each rail's own parked level in the "
            "final transient. The unclamped trim measures these levels at the held code. "
            "Each rail must move at most 10 µV from its parked voltage while switching."
        )
    if control == "clamped-5p":
        checks.update(CLAMPED_CLAIM_LIMITS)
        manifest["claim"] = (
            "With the three bank rails clamped at their parked levels, the B50 detector "
            "current does not move by the assumed 10 nA resolution when the bank switches."
        )
        manifest["evidence"]["question"] = (
            "How much of the B50 detector shift remains when the bank rails cannot move, "
            "with the gated clock still kicking the B50 select gate?"
        )
        manifest["evidence"]["notes"].append(
            "Control for the select level: the circuit, limits and solver settings are "
            "those of the switching-bank bench, so its select check fails where that "
            "bench's does. The two shifts then bound what the select dip and every other "
            "path inside the bank add to the detector current without rail motion. The "
            "claim is judged: each shift must stay within the assumed 10 nA resolution."
        )
    if control in RETURN_TIE:
        addressed = (
            "The bank addresses B50, as the switching-bank bench does."
            if victim == "b50"
            else f"The bank addresses the isolated {shown} pair in place of B50, so the "
            f"drive, contact, select and count checks are those of the {shown} driver, "
            "contact and select gate."
        )
        manifest["evidence"]["notes"].append(
            "The pocket tie is the one DR-0004 proposes: the v_pw_iso pin goes to the "
            "bank's victim return instead of local VDD. The ratified RF-SUB row ties both "
            "wells to VDD, where no isolated detector reaches 30 µA, so this record does "
            f"not qualify the ratified row. {addressed} The rail impedances, tester trim, "
            "solver settings and limits are those of the switching-bank bench. Compare "
            "each point with the switching-bank record of the same point."
        )
    if buffered:
        manifest["netlist_provenance"] = (
            "schematic (standalone RF-SUB LVS reference with junction models and assumed "
            "external rail impedances; pair decoders and dummy driver rewired as a what-if "
            "that no layout has)"
        )
        manifest["claim"] = (
            "With each victim select gate buffered inside its decoder cell, the B50 select "
            "gate stays within 5% of the local rail while the bank switches."
        )
        manifest["evidence"]["question"] = (
            "Is the B50 select dip the gated clock kicking the decoded enable, and what "
            "does taking the select gate off that enable cost in aggressor drive?"
        )
        manifest["evidence"]["notes"].append(
            "What-if, not the drawn bank: in each pair decoder only one half of the cell "
            "gates the clock. The other half, with its clock input on VDD, buffers the "
            "decoded enable (pdec_k) onto the victim select gate (psel_k). The dummy "
            "driver is wired the same way. Each aggressor driver is then one 4 µm / 2 µm "
            "inverter instead of two. selected_* is the select gate, under the unchanged "
            "95% limit. decoded_* is the enable inside the cell and is reported without a "
            "limit. Compare drive_*_frac and contact_*_pp_v with the switching-bank record "
            "of the same point."
        )
    return {
        "bank_supply.spice": "\n".join(cards) + "\n",
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", choices=(*CONTROLS, *ARCHIVED_WINDOWS_NS))
    control = parser.parse_args().control
    root = Path(__file__).resolve().parent / "bank_supply"
    if control in RECORDED:
        # These controls are recorded benches of their own.
        dest = root.parent / RECORDED[control] / "testbench"
    else:
        dest = (root / "_build" / "controls" / control if control else root) / "testbench"
    dest.mkdir(parents=True, exist_ok=True)
    for name, content in experiment(control).items():
        (dest / name).write_text(content)
