# SPDX-License-Identifier: Apache-2.0
"""Pytest suite for the shared netlist helpers in `layout/netlist.py`: the
`.subckt` splitter the `layout/<family>/verify.py` verifiers read a generator
netlist through, and the `klt lvs` -> PDK-subcircuit rewrite the
`sim/benches/<family>/render.py` renderers apply to it. Every consumer imports
this one copy, so a bench deck cannot drift from the netlist `klt lvs`
matched; the per-family suites pin the rendered fragments themselves.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from layout import netlist  # noqa: E402

NETLIST = """\
* layout generator netlist
.subckt bus_isolate dut int en_n en_p vdd vss
Xmn en_n dut vss vss nfet_03v3 w=1u l=0.3u
Xmp en_p dut vdd vdd pfet_03v3 w=1u l=0.3u
.ends

.subckt cbcm_blank_pair fa_a sa_a fa_b sb phi1 phi2 vdd vss
Rkelvin_a fa_a sa_a rm2 l=2u w=0.4u
Xmp_a sa_a phi1 vdd vdd pfet_03v3 w=2u l=0.3u
.ends cbcm_blank_pair
* trailing comment
"""

BUS_ISOLATE = [
    ".subckt bus_isolate dut int en_n en_p vdd vss",
    "Xmn en_n dut vss vss nfet_03v3 w=1u l=0.3u",
    "Xmp en_p dut vdd vdd pfet_03v3 w=1u l=0.3u",
    ".ends",
]
CBCM_BLANK_PAIR = [
    ".subckt cbcm_blank_pair fa_a sa_a fa_b sb phi1 phi2 vdd vss",
    "Rkelvin_a fa_a sa_a rm2 l=2u w=0.4u",
    "Xmp_a sa_a phi1 vdd vdd pfet_03v3 w=2u l=0.3u",
    ".ends cbcm_blank_pair",
]


def test_subckt_blocks_splits_a_netlist_into_its_cells() -> None:
    assert netlist.subckt_blocks(NETLIST) == {
        "bus_isolate": BUS_ISOLATE,
        "cbcm_blank_pair": CBCM_BLANK_PAIR,
    }


def test_a_block_keeps_its_header_first_so_its_pin_order_is_readable() -> None:
    blocks = netlist.subckt_blocks(NETLIST)
    assert blocks["bus_isolate"][0].split()[2:] == [
        "dut",
        "int",
        "en_n",
        "en_p",
        "vdd",
        "vss",
    ]


@pytest.mark.parametrize(
    "card", ["Rkelvin_a fa sa rm2 l=2u w=0.4u", "rkelvin_a fa sa rm2 l=2u w=0.4u"]
)
def test_simulation_form_rewrites_the_marked_resistor_card(card: str) -> None:
    assert netlist.simulation_form([".subckt pair fa sa", card, ".ends"]) == [
        ".subckt pair fa sa",
        "Xkelvin_a fa sa rm2 r_length=2u r_width=0.4u",
        ".ends",
    ]


@pytest.mark.parametrize(
    "card",
    [
        "Xmp_a sa_a phi1 vdd vdd pfet_03v3 w=2u l=0.3u",
        "Rvm_s1 pads_s1 0 1g",
        "Ropen_1 bus_1_fp bus_1_fn 1e+12",
        "* Rkelvin_a fa sa rm2 l=2u w=0.4u",
    ],
)
def test_simulation_form_leaves_every_other_card_untouched(card: str) -> None:
    assert netlist.simulation_form([card]) == [card]


def test_every_cell_of_a_netlist_renders_line_for_line() -> None:
    blocks = netlist.subckt_blocks(NETLIST)
    deck = [
        line for block in blocks.values() for line in netlist.simulation_form(block)
    ]
    assert deck == BUS_ISOLATE + [
        ".subckt cbcm_blank_pair fa_a sa_a fa_b sb phi1 phi2 vdd vss",
        "Xkelvin_a fa_a sa_a rm2 r_length=2u r_width=0.4u",
        "Xmp_a sa_a phi1 vdd vdd pfet_03v3 w=2u l=0.3u",
        ".ends cbcm_blank_pair",
    ]


def test_simulation_form_preserves_the_poly_resistor_body() -> None:
    assert netlist.simulation_form(["Rvb vc bias vss_q ppolyf_u_1k l=8u w=2u"]) == [
        "Xvb vc bias vss_q ppolyf_u_1k r_length=8u r_width=2u"
    ]
