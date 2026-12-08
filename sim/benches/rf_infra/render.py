#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Render the `RF-INFRA` bench netlist fragments from the layout generator's netlist.

Every `sim/benches/rf_infra/<experiment>/testbench/<experiment>.spice` is the
schematic netlist of the cell it measures -- from
`layout/rf_infra/build/rf_infra.spice`, which `klt lvs` has matched against
the GDS -- followed by the bench's own stimulus. The cell text has one source
of truth (the generator); a fragment is never edited by hand.

One mechanical rewrite stands between the two: the generator writes a marked
resistor in its `klt lvs` form, ``R<name> <a> <b> rm2 l=<L> w=<W>`` (the LVS
deck maps it to an ``rm2`` device with ``L`` / ``W``), but in GF180MCU-D
``rm2`` is a *subcircuit* (``.subckt rm2 1 2 r_length=... r_width=...``), so
ngspice rejects that card (``unknown parameter (rm2)``). A fragment carries it
as the PDK subcircuit call, ``X<name> <a> <b> rm2 r_length=<L> r_width=<W>``
-- the gf180-cryo-char spelling (:func:`simulation_form`).

    python3 sim/benches/rf_infra/render.py           # rewrite every fragment
    python3 sim/benches/rf_infra/render.py --check    # exit 1 if one is stale

`verification/test_rf_infra_benches.py` runs the check, so a layout change
that reaches the bench netlists cannot land without re-rendering them.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LAYOUT_SPICE = ROOT / "layout" / "rf_infra" / "build" / "rf_infra.spice"

FLOOR_STIMULUS = """\
* ---- CBCM blank-vs-blank mismatch floor bench (RF-INFRA) ------------------
* Two identical no-DUT branches of the generator's `cbcm_blank_pair`, clocked
* by the shared active-high phi1/phi2 at the pinned cbcm_drive ceiling
* (DIV = 2, DEAD = 1 from the 25 MHz CLK: f_CBCM = 6.25 MHz, period 160 ns),
* each supplied through its own Kelvin force tap. The mismatch between the
* two branch currents is the CBCM offset floor; this deck is one seed of a
* Monte Carlo over local mismatch (sim/harness/fleet.py sets the seed).
*
* On-die reference: the other blank branch (blank-vs-blank).
.param t_clk=40n
.param eff_div=2
.param eff_dead=1
.param t_high='(eff_div-eff_dead)*t_clk'
.param t_dead='eff_dead*t_clk'
.param t_per='2*eff_div*t_clk'
.param n_set=6
.param n_win=8
.param tr=0.5n
Vvdd vdd 0 vdd_val
Vvss vss 0 0
Vfa_a fa_a 0 vdd_val
Vfa_b fa_b 0 vdd_val
Vphi1 phi1 0 PULSE(0 vdd_val t_dead tr tr t_high t_per)
Vphi2 phi2 0 PULSE(0 vdd_val '2*t_dead+t_high' tr tr t_high t_per)
Xpair fa_a sa_a fa_b sb phi1 phi2 vdd vss cbcm_blank_pair
* Parameter carriers: ngspice .param values are invisible to control-block
* expressions, so the timing is read back as node voltages of ideal sources.
Vcar_tper tper 0 {t_per}
Vcar_nwin nwin 0 {n_win}
Vcar_tstart tstart 0 {n_set*t_per}
Vcar_tstop tstop 0 {(n_set+n_win)*t_per}
Vcar_vdd vddc 0 vdd_val
* Statistical switches: assigned after design.ngspice, so this wins over the
* PDK default (0). The campaign's control units turn mismatch off here.
.param sw_stat_global=0
.param sw_stat_mismatch=1
"""

LEAKAGE_STIMULUS = """\
* ---- Open-bus leakage floor bench (RF-INFRA) ------------------------------
* The generator's `bus_isolate_bank` with every switch off (the open-bus
* reference code): all eight pad-side lines at one potential, swept to both
* rails, and every local-bus line terminated by a 0 V ideal instrument. The
* current each instrument reads is the open-bus floor an array leakage
* reading must exceed (the gf180-cryo-char single-switch control, on this
* bank).
*
* On-die reference: the open-bus reference code (all switches off).
Vvdd vdd 0 vdd_val
Vvss vss 0 0
Vpad pad 0 0
Ven_n en_n 0 0
Ven_p en_p 0 vdd_val
Vguard guard 0 0
Vsense_f1 int_f1 0 0
Vsense_s1 int_s1 0 0
Vsense_f2 int_f2 0 0
Vsense_s2 int_s2 0 0
Vsense_f3 int_f3 0 0
Vsense_s3 int_s3 0 0
Vsense_f4 int_f4 0 0
Vsense_s4 int_s4 0 0
Vcar_vdd vddc 0 vdd_val
Xbank en_n en_p guard vdd vss pad pad pad pad pad pad pad pad int_f1 int_s1 int_f2 int_s2 int_f3 int_s3 int_f4 int_s4 bus_isolate_bank
"""

ON_STATE_STIMULUS = """\
* ---- On-state IR drop bench (RF-INFRA) ------------------------------------
* The generator's `bus_isolate_bank` with every switch on (en_n at VDD,
* en_p at 0). The four force lines each deliver a different probe current
* (1 uA, 10 uA, 100 uA, 1 mA) to a load at the DUT end, where the force line
* is tied to its own sense line (a 4-terminal DUT). Each instrument sense
* input is its own 1 GOhm voltmeter, so each sense switch carries no current
* and its landing stays at its DUT terminal potential: the force switch's
* drop is the error a 2-wire reading would make and the Kelvin bus removes.
*
* On-die reference: the matched sense-line switch of the same bank.
.param i_f1=1u
.param i_f2=10u
.param i_f3=100u
.param i_f4=1m
Vvdd vdd 0 vdd_val
Vvss vss 0 0
Vforce padf 0 vdd_val
Ven_n en_n 0 vdd_val
Ven_p en_p 0 0
Vguard guard 0 0
Vcar_i_f1 i_f1c 0 {i_f1}
Vcar_i_f2 i_f2c 0 {i_f2}
Vcar_i_f3 i_f3c 0 {i_f3}
Vcar_i_f4 i_f4c 0 {i_f4}
Rvm_s1 pads_s1 0 1g
Rvm_s2 pads_s2 0 1g
Rvm_s3 pads_s3 0 1g
Rvm_s4 pads_s4 0 1g
Xbank en_n en_p guard vdd vss padf pads_s1 padf pads_s2 padf pads_s3 padf pads_s4 int_f1 int_s1 int_f2 int_s2 int_f3 int_s3 int_f4 int_s4 bus_isolate_bank
Iload_f1 int_f1 0 {i_f1}
Iload_f2 int_f2 0 {i_f2}
Iload_f3 int_f3 0 {i_f3}
Iload_f4 int_f4 0 {i_f4}
Vdut_f1 int_f1 int_s1 0
Vdut_f2 int_f2 int_s2 0
Vdut_f3 int_f3 int_s3 0
Vdut_f4 int_f4 int_s4 0
"""

EXPERIMENTS: dict[str, tuple[tuple[str, ...], str]] = {
    "cbcm_floor": (("cbcm_blank_pair",), FLOOR_STIMULUS),
    "bus_leakage": (("bus_isolate", "bus_isolate_bank"), LEAKAGE_STIMULUS),
    "bus_on_state": (("bus_isolate", "bus_isolate_bank"), ON_STATE_STIMULUS),
}


def subckt_blocks(spice_text: str) -> dict[str, str]:
    """`.subckt <name>` ... `.ends` blocks of the generator's netlist, by name."""
    blocks: dict[str, str] = {}
    current: list[str] | None = None
    for line in spice_text.splitlines():
        if line.startswith(".subckt "):
            current = [line]
        elif current is not None:
            current.append(line)
            if line.startswith(".ends"):
                blocks[current[0].split()[1]] = "\n".join(current) + "\n"
                current = None
    return blocks


#: An ``lvs``-form marked-resistor card: ``R<name> <a> <b> <model> l=<L> w=<W>``.
_LVS_RESISTOR_RE = re.compile(
    r"^(?P<kind>[Rr])(?P<name>\w+)\s+(?P<a>\S+)\s+(?P<b>\S+)\s+(?P<model>\w+)"
    r"\s+l=(?P<l>\S+)\s+w=(?P<w>\S+)\s*$"
)


def simulation_form(cell_text: str) -> str:
    """A generator subcircuit's text with every marked resistor rewritten from
    its `klt lvs` card to the PDK subcircuit call ngspice can elaborate."""
    out = []
    for line in cell_text.splitlines():
        match = _LVS_RESISTOR_RE.match(line)
        out.append(
            f"X{match['name']} {match['a']} {match['b']} {match['model']}"
            f" r_length={match['l']} r_width={match['w']}"
            if match
            else line
        )
    return "\n".join(out) + "\n"


def fragment(experiment: str, spice_text: str) -> str:
    cells, stimulus = EXPERIMENTS[experiment]
    blocks = subckt_blocks(spice_text)
    missing = [name for name in cells if name not in blocks]
    if missing:
        raise SystemExit(f"{LAYOUT_SPICE}: no subckt {', '.join(missing)}")
    header = (
        f"* {experiment}: RF-INFRA bench netlist fragment -- GENERATED by\n"
        "* sim/benches/rf_infra/render.py from layout/rf_infra/build/rf_infra.spice.\n"
        "* The cell subcircuits below are the layout generator's schematic\n"
        "* netlist (klt lvs-matched to layout/rf_infra/build/rf_infra.gds), with\n"
        "* marked resistors as PDK subcircuit calls (rm2 is a subckt in GF180MCU-D).\n"
    )
    body = "".join(simulation_form(blocks[name]) for name in cells)
    return header + body + "\n" + stimulus


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if any committed fragment differs from a fresh render",
    )
    args = parser.parse_args()
    spice_text = LAYOUT_SPICE.read_text()
    stale = 0
    for experiment in EXPERIMENTS:
        path = HERE / experiment / "testbench" / f"{experiment}.spice"
        text = fragment(experiment, spice_text)
        if args.check:
            if not path.is_file() or path.read_text() != text:
                print(
                    f"stale: {path.relative_to(ROOT)} (run sim/benches/rf_infra/render.py)"
                )
                stale += 1
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            print(f"wrote {path.relative_to(ROOT)}")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
