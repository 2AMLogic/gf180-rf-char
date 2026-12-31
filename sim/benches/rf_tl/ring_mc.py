# SPDX-License-Identifier: Apache-2.0
"""Seeded local-mismatch campaigns for the paired RF-TL rings.

Each campaign is derived from the live nominal ring bench of one group: the same
circuit and timestep with GF180MCU local mismatch switched on, reduced to the
three ring periods and the two line-to-blank half-period shifts.

    python3 sim/benches/rf_tl/ring_mc.py          # rewrite ring_mc_*/testbench
"""

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUPS = ("m4_s", "m4_u", "m5_s", "m5_u")
SAMPLES = 100
CONTROLS = 1
SEED = 1101

#: The fragment is included after ``design.ngspice``, so these assignments win.
SWITCHES = (
    "* local mismatch on, global variation off",
    ".param sw_stat_global=0",
    ".param sw_stat_mismatch=1",
)

CONVENTION = (
    f"{SAMPLES} seeded samples (seeds {SEED} to {SEED + SAMPLES - 1}) of GF180MCU local "
    "mismatch (sw_stat_mismatch=1, sw_stat_global=0) on every device of the three "
    f"heads, plus {CONTROLS} mismatch-off control. sigma_ring is the sample standard "
    "deviation of delta_ps, the loaded minus blank half-period of one drawn pair."
)


def campaign(group: str) -> tuple[str, dict]:
    """``(netlist fragment, manifest)`` of one group's mismatch campaign."""
    source = HERE / f"ring_{group}" / "testbench"
    nominal = json.loads((source / "tb.json").read_text())
    netlist = (source / "ring.spice").read_text().rstrip("\n")
    netlist = "\n".join((netlist, *SWITCHES)) + "\n"

    lines = (f"{group}_1mm", f"{group}_3mm")
    ref = f"ref_{group}"
    tags = (*lines, ref)
    analyses = [
        "save v(vdd) " + " ".join(f"v(sense_a_{tag})" for tag in tags),
        # The nominal step, so a mismatch-off control repeats the nominal delays.
        # The stop covers 33 edges of a 200 MHz ring from 130 ns with margin.
        "tran 15p 340n 0 15p",
        "let supply = v(vdd)[length(time)-1]",
        "let mid = supply/2",
    ]
    measure = {}
    for tag in tags:
        tap = f"v(sense_a_{tag})"
        analyses.append(
            f"meas tran span_{tag} trig {tap} val=$&mid rise=1 td=130n "
            f"targ {tap} val=$&mid rise=33 td=130n"
        )
        measure[f"freq_{tag}"] = f"32/span_{tag}"
    checks = {}
    for tag in lines:
        measure[f"delta_ps_{tag}"] = f"(1/m_freq_{tag}-1/m_freq_{ref})*0.5e12"
        checks[f"delta_ps_{tag}"] = {"min": 1}

    manifest = {
        "name": f"rf_tl_ring_mc_{group}",
        "netlist": "ring.spice",
        "netlist_provenance": nominal["netlist_provenance"] + ", local mismatch switched on",
        "claim": (
            "Under local device mismatch each field-loaded line still lengthens its ring "
            "period against its local blank."
        ),
        "options": nominal["options"],
        "analyses": analyses,
        "measure": measure,
        "checks": checks,
        "evidence": {
            "structure_id": "RF-TL",
            "claim_scope": "measurability",
            "question": "How large is the random part of the ring delay floor of each line?",
            "on_die_reference": nominal["evidence"]["on_die_reference"],
            "monte_carlo": {
                "n": SAMPLES,
                "controls": CONTROLS,
                "seed": SEED,
                "vary": "mismatch",
                "convention": CONVENTION,
            },
            "notes": [
                "Ideal head rails and clocks, fixed field-solved line capacitance. Only device "
                "mismatch varies; line metal and capacitance do not.",
                "The extracted attach residual is not part of this bench.",
            ],
        },
    }
    return netlist, manifest


def render(group: str) -> dict[str, str]:
    netlist, manifest = campaign(group)
    return {"ring.spice": netlist, "tb.json": json.dumps(manifest, indent=2) + "\n"}


if __name__ == "__main__":
    for name in GROUPS:
        directory = HERE / f"ring_mc_{name}" / "testbench"
        directory.mkdir(parents=True, exist_ok=True)
        for filename, text in render(name).items():
            (directory / filename).write_text(text)
