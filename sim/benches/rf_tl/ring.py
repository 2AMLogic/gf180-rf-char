# SPDX-License-Identifier: Apache-2.0
"""Timing probes for the RF-TL ring driver, its first receiver and the divider."""


def ring(blocks, lines, ref, caps, stimulus):
    # With ideal shared rails and clocks the three heads are electrically
    # independent of the rest of the bank. Retain their literal LVS cards.
    tags = (*lines, ref)
    top = blocks["rf_tl"]
    suffixes = tuple("_" + tag for tag in tags)
    branches = [card for card in top[1:-1] if card.split()[0].endswith(suffixes)]
    connected = {node for card in branches for node in card.split()[1:]}
    pins = [p for p in top[0].split()[2:] if p in connected]
    cards = [card for name, block in blocks.items() if name != "rf_tl" for card in block]
    cards.extend([".subckt rf_tl_group " + " ".join(pins), *branches, ".ends"])
    cards.extend(stimulus)
    cards.extend([
        "Xstimulus vdd phi1 phi2 0 tl_cbcm_stimulus",
        "Vmode analog 0 PWL(0 0 80n {vdd_val} 100n {vdd_val} 100.2n 0)",
        *caps,
    ])
    nets = {"vss": "0"}
    save = ["v(vdd)"]
    analyses = []
    measure, checks = {}, {}
    for tag in tags:
        nets.update({f"sel_{tag}": "vdd", f"isup_{tag}": "vdd", f"analog_{tag}": "analog"})
        tap, count = f"v(sense_a_{tag})", f"v(count_{tag})"
        cards.append(f"Cout_{tag} count_{tag} 0 10f")
        head = f"xbank.xhead_{tag}"
        drive, rx = f"v({head}.xro.n0)", f"v({head}.xro.n2)"
        pg, ng = f"v({head}.xcb.pg)", f"v({head}.xcb.ng)"
        save.extend((tap, count, drive, rx, pg, ng))
        # The divider's first count cycle after its supply switches on is
        # partial. At slow corners it lasts past 130 ns, so read the ratio later
        # and run long enough for two count edges at about 200 MHz.
        analyses.extend([
            f"meas tran span_{tag} trig {tap} val=$&mid rise=1 td=130n targ {tap} val=$&mid rise=33 td=130n",
            f"meas tran div_{tag} trig {count} val=$&mid rise=1 td=200n targ {count} val=$&mid rise=2 td=200n",
            f"meas tran pg_{tag} min {pg} from=130n to=390n",
            f"meas tran ng_{tag} max {ng} from=130n to=390n",
        ])
        measure[f"freq_{tag}"] = f"32/span_{tag}"
        measure[f"divide_ratio_{tag}"] = f"div_{tag}*m_freq_{tag}"
        measure[f"pg_min_frac_{tag}"] = f"pg_{tag}/supply"
        measure[f"ng_max_frac_{tag}"] = f"ng_{tag}/supply"
        checks[f"divide_ratio_{tag}"] = {"min": 31.9, "max": 32.1}
        checks[f"pg_min_frac_{tag}"] = {"min": 0.95}
        checks[f"ng_max_frac_{tag}"] = {"max": 0.05}

        # Start both searches at the driver input edge. A slow tap can
        # cross mid-supply AFTER its receiver output has already crossed.
        for edge, opposite in (("rise", "fall"), ("fall", "rise")):
            start = f"start_{edge}_{tag}"
            analyses.extend([
                f"meas tran {start} when {drive}=$&mid {opposite}=4 td=155n",
                f"meas tran tap_{edge}_{tag} when {tap}=$&mid {edge}=1 td=$&{start}",
                f"meas tran rx_{edge}_{tag} when {rx}=$&mid {opposite}=1 td=$&{start}",
            ])
        measure[f"rx_ps_{tag}"] = (
            f"((rx_rise_{tag}-tap_rise_{tag})+(rx_fall_{tag}-tap_fall_{tag}))*0.5e12"
        )
        measure[f"driver_ps_{tag}"] = (
            f"((tap_rise_{tag}-start_rise_{tag})+(tap_fall_{tag}-start_fall_{tag}))*0.5e12"
        )

    for tag in lines:
        measure[f"delta_ps_{tag}"] = f"(1/m_freq_{tag}-1/m_freq_{ref})*0.5e12"
        measure[f"slew_ps_{tag}"] = f"m_rx_ps_{tag}-m_rx_ps_{ref}"
        measure[f"driver_delta_ps_{tag}"] = f"m_driver_ps_{tag}-m_driver_ps_{ref}"
        # A disconnected or unloaded line should not pass the functional check.
        # This 1 ps limit is the common-head bench's check, not the R2 floor.
        checks[f"delta_ps_{tag}"] = {"min": 1}
    group = ref.removeprefix("ref_")
    measure[f"length_delta_ps_{group}"] = f"m_delta_ps_{group}_3mm-m_delta_ps_{group}_1mm"
    checks[f"length_delta_ps_{group}"] = {"min": 1}

    cards.append("Xbank " + " ".join(nets.get(pin, pin) for pin in pins) + " rf_tl_group")
    manifest = {
        "name": f"rf_tl_ring_{group}",
        "netlist": "ring.spice",
        "netlist_provenance": "schematic (LVS-matched rf_tl bank with 3D field-solved line-body loads)",
        "claim": "On ideal rails each field-loaded line changes the ring period against its local blank, inhibits CBCM and delivers a divide-by-32 count.",
        "options": ["klu", "method=gear", "reltol=1e-4"],
        "analyses": [
            "save " + " ".join(save), "tran 15p 560n 0 15p",
            "let supply = v(vdd)[length(time)-1]", "let mid = supply/2", *analyses,
        ],
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-TL",
            "claim_scope": "measurability",
            "question": "How much do the driver and its first receiver contribute to the K=1 half-period shift of each line?",
            "on_die_reference": "The adjacent line-omitted ring in the drawn bank for each metal and shield pair.",
            "notes": [
                "The two lines and their blank have ideal head rails, open Kelvin force ports, 10 fF count loads and active 6.25 MHz CBCM clocks. Their rings are enabled during clock dead time.",
                "Each line has its PDK metal resistance and half its field capacitance at each end. Both driver and first receiver attach to the near sense end.",
                "Frequency averages 32 ring periods. Receiver delay averages rising and falling input-to-output 50% delays. slew_ps is the receiver delay difference against the local blank.",
                "The half-period difference describes CMOS stage-driving-line switching delay. Absolute qualification needs the extracted attach residual and random mismatch floor.",
            ],
        },
    }
    return cards, manifest
