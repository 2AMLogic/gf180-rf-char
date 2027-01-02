# SPDX-License-Identifier: Apache-2.0
"""Small-signal response of the RF-SUB detector gates to their local VDD."""

import json

if __package__:
    from . import bias
else:
    import bias

from layout.netlist import subckt_blocks

BENCH = "supply_response"
#: The raw oscillator frequency with either load driven is 414 MHz at nominal.
FREQ = "414meg"
SPLIT = f"{bias.AC_BANK}_split"
SPLIT_PINS = ("pad_vdd", "dnw_vdd")
#: case: (bank, selected pair, nets of the pocket, deep n-well and pad feeds).
#: `vdd` carries the 1 V AC stimulus. `clean` has the same DC and no AC.
CASES = {
    "direct_b50": ("rf_sub", "b50", "vdd", "vdd", None),
    "direct_i50": ("rf_sub", "i50", "0", "vdd", None),
    "ac_b50": (SPLIT, "b50", "vdd", "vdd", "vdd"),
    "ac_b50_feed": (SPLIT, "b50", "vdd", "vdd", "clean"),
    "ac_i50": (SPLIT, "i50", "vdd", "vdd", "vdd"),
    "ac_i50_feed": (SPLIT, "i50", "vdd", "vdd", "clean"),
    "ac_i50_wells": (SPLIT, "i50", "clean", "clean", "vdd"),
    "ac_i50_both": (SPLIT, "i50", "clean", "clean", "clean"),
}
#: Codes the nominal trims hold. The direct bank with its pockets on VDD
#: pulls the shared bias pin up and so needs a lower one.
CODES = {case: 189 if case == "direct_b50" else 216 for case in CASES}


def split_bank(top: list[str]) -> list[str]:
    """Bring the pad feeds and isolated deep n-wells of rf_sub_ac out on pins."""
    header = top[0].split()
    if header[:2] != [".subckt", bias.AC_BANK]:
        raise ValueError("expected the rf_sub_ac bank")
    out = [" ".join([".subckt", SPLIT, *header[2:], *SPLIT_PINS])]
    feeds = wells = 0
    for card in top[1:]:
        fields = card.split()
        if fields[0].startswith("Xpad_"):
            if fields[1] != "vdd":
                raise ValueError(f"unexpected pad feed: {card}")
            fields[1] = "pad_vdd"
            feeds += 1
        elif fields[-1] == "sub_isolated_contact":
            if fields[2:4] != ["v_pw_iso", "vdd"]:
                raise ValueError(f"unexpected isolated contact: {card}")
            fields[3] = "dnw_vdd"
            wells += 1
        out.append(" ".join(fields))
    if (feeds, wells) != (8, 4):
        raise ValueError("expected eight pad feeds and four isolated contacts")
    return out


def fixture() -> str:
    direct = bias.bank_circuit(bias.layout_pairs())
    ac = subckt_blocks(
        "\n".join(bias.bank_circuit(bias.layout_pairs(bias.AC_BANK), cell=bias.AC_BANK))
    )
    shared = subckt_blocks("\n".join(direct))
    if any(ac[name] != shared.get(name) for name in ac.keys() - {bias.AC_BANK}):
        raise ValueError("The two banks no longer share their cells")
    cards = direct + split_bank(ac[bias.AC_BANK])
    cards += ["Vdd vdd 0 DC {vdd_val} AC 1", "Vclean clean 0 {vdd_val}"]
    tags = [pair["tag"] for pair in bias.layout_pairs()]
    for case, (cell, victim, pocket, dnw, feed) in CASES.items():
        index = tags.index(victim)
        ports = {f"s{bit}": "vdd" if index >> bit & 1 else "0" for bit in range(3)}
        if feed:
            ports |= {"pad_vdd": feed, "dnw_vdd": dnw}
        cards += [
            bias.bank_instance(
                cards,
                f"X{case}",
                cell=cell,
                v_pw_iso=pocket,
                cal_en="0",
                v_sub_bias=f"bias_{case}",
                sub_det_out=f"bus_{case}",
                sub_div_out=f"count_{case}",
                **ports,
            ),
            # The tester source and bus have no supply ripple of their own.
            f"Vcmd_{case} cmd_{case} 0 {{vdd_val*{CODES[case]}/{bias.MAX_CODE}}}",
            f"Rout_{case} cmd_{case} bias_{case} 50",
            f"Vbus_{case} vread_{case} 0 1.2",
            f"Rbus_{case} vread_{case} bus_{case} 100",
        ]
    return "\n".join(cards) + "\n"


def gate(case: str) -> str:
    cell, victim, *_ = CASES[case]
    return f"v(x{case}.{'vc' if cell == 'rf_sub' else 'gate'}_{victim})"


def render() -> dict[str, str]:
    saved = [node for case in CASES for node in (gate(case), f"i(vbus_{case})")]
    analyses = ["save v(vdd) v(clean) " + " ".join(saved), "op"]
    measure, checks = {}, {}
    for case in CASES:
        analyses += [f"let bus_{case} = -i(vbus_{case})", f"let dc_{case} = {gate(case)}"]
        measure[f"bus_a_{case}"] = f"op1.bus_{case}"
        measure[f"gate_v_{case}"] = f"op1.dc_{case}"
        checks[f"bus_a_{case}"] = {"min": 29e-6, "max": 31e-6}
    analyses.append(f"ac lin 1 {FREQ} {FREQ}")
    for case in CASES:
        measure[f"response_{case}"] = f"mag({gate(case)}[0])"
    measure["stimulus"] = "mag(v(vdd)[0])"
    measure["clean_ac"] = "mag(v(clean)[0])"
    checks["stimulus"] = {"min": 0.999999, "max": 1.000001}
    checks["clean_ac"] = {"max": 1e-9}
    # The attribution this bench claims: the VDD connections of the victim pad
    # and wells carry at least nine tenths of the response.
    for name, case, whole in (
        ("residue_b50", "ac_b50_feed", "ac_b50"),
        ("residue_i50", "ac_i50_both", "ac_i50"),
    ):
        measure[name] = f"mag({gate(case)}[0])/mag({gate(whole)}[0])"
        checks[name] = {"max": 0.1}
    manifest = {
        "name": f"rf_sub_{BENCH}",
        "netlist": f"{BENCH}.spice",
        "claim": "At 414 MHz most of the AC-coupled detector gates' response to local VDD enters through the victim pad feed and, on an isolated pair, its wells.",
        "netlist_provenance": "schematic (standalone rf_sub and rf_sub_ac LVS references with contact and well junction models; the split cases are what-ifs no layout has)",
        "model_families": ["diode"],
        "options": ["klu", "reltol=1e-5", f"rshunt={bias.RSHUNT_OHM:g}"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-SUB",
            "claim_scope": "measurability",
            "question": "How strongly does local VDD ripple reach each detector gate, and through which connection?",
            "on_die_reference": "The direct-coupled bank at the same detector current, and the same AC-coupled bank with its feeds or wells on a ripple-free supply.",
            "notes": [
                "Each response is the gate voltage magnitude for 1 V AC on the bank VDD at 414 MHz with the oscillator off. Returns, tester bias and bus are free of ripple. It is a linear coupling coefficient at the parked point, not a prediction of the switching current shift.",
                "direct_b50 has the pockets on VDD and holds code 189. direct_i50 has them on the victim return, the tie DR-0004 proposes, because that detector cannot be trimmed with them on VDD. It and every rf_sub_ac case hold code 216.",
                "The feed cases move the pad resistors of all eight pairs to a clean supply. The wells case moves the pockets and deep n-wells of all four isolated pairs. Everything else stays on the stimulated VDD. No layout has these separate supplies.",
                bias.AC_INPUT,
            ],
        },
    }
    return {
        f"{BENCH}.spice": fixture(),
        "tb.json": json.dumps(manifest, indent=2) + "\n",
    }


if __name__ == "__main__":
    out = bias.HERE / BENCH / "testbench"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in render().items():
        (out / name).write_text(content)
