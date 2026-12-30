# SPDX-License-Identifier: Apache-2.0
"""Check that each geometry drives one stage and the blank omits only the line."""

import json
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM))

from benches.rf_tl import render
from harness import testbench


@pytest.mark.parametrize("group", ["m4_s", "m4_u", "m5_s", "m5_u"])
def test_geometry_rings_use_the_drawn_tap_and_local_blank(group):
    bench = testbench.load(render.HERE / f"ring_{group}")
    blocks = render.subckt_blocks(bench.netlist.read_text())
    layout = render.subckt_blocks((render.BUILD / "rf_tl.spice").read_text())
    cell = json.loads((render.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    field = json.loads(render.FIELD_RECORD.read_text())["lines"]
    # The schematic bank, driver, receiver and divider must be from LVS.
    assert all(blocks[name] == block for name, block in layout.items() if name != "rf_tl")
    body = blocks["rf_tl_group"][1:-1]
    assert len(body) == 11 and set(body) <= set(layout["rf_tl"])
    heads = [line.split() for line in body if line.startswith("Xhead_")]
    tags = [f"{group}_1mm", f"{group}_3mm"]
    assert {head[0][6:] for head in heads} == {*tags, f"ref_{group}"}
    for head in heads:
        tag = head[0][6:]
        assert head[-3:] == [f"sense_a_{tag}", f"count_{tag}", "rf_tl_readout"]
    ring = blocks["k1_ro21_3v3_hiz"]
    assert [card.split()[0] for card in ring[1:] if "load_tap" in card.split()[1:]] == [
        "Xpullup", "Xpulldown", "Xrx"
    ]
    caps = [card.split() for card in bench.netlist.read_text().splitlines() if card.startswith("Cline_")]
    assert len(caps) == 4
    for tag in tags:
        ref = cell["lines"][tag]["reference"]
        for side in ("a", "b"):
            name = f"Cline_{side}_{tag}"
            cap, = [c for c in caps if c[0] == name]
            assert cap[1:3] == [f"sense_{side}_{tag}", "0"]
            assert cap[3].endswith("f")
            assert float(cap[3][:-1]) == pytest.approx(field[tag]["folded"]["capacitance_fF"] / 2)
        assert f"m_freq_{ref}" in bench.measure[f"delta_ps_{tag}"]
