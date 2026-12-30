# SPDX-License-Identifier: Apache-2.0
"""Check that each geometry drives one stage and the blank omits only the line."""

import json
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM))

from benches.rf_tl import refine_ring, render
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


@pytest.mark.parametrize(("record", "stop"), [
    ("20261230-123134-d6867ed", "390n"),
    ("20261230-151927-dd699e7", "560n"),
])
def test_fine_check_preserves_the_frozen_run_window(tmp_path, record, stop):
    frozen = render.HERE / "ring_m4_s" / "corners" / record / "frozen"
    destination = tmp_path / "testbench"
    refine_ring.prepare(frozen, destination, "fine")

    expected = json.loads((frozen / "tb.json").read_text())
    analyses, options = expected["analyses"], expected["options"]
    analyses[analyses.index(f"tran 15p {stop} 0 15p")] = f"tran 7.5p {stop} 0 7.5p"
    options[options.index("reltol=1e-4")] = "reltol=2e-5"
    assert json.loads((destination / "tb.json").read_text()) == expected
    assert (destination / "ring.spice").read_bytes() == (frozen / "ring.spice").read_bytes()


def test_ladder_check_preserves_the_line_and_both_landings(tmp_path):
    src = render.HERE / "ring_m4_s/testbench"
    destination = tmp_path / "testbench"
    refine_ring.prepare(src, destination, "ladder")
    cards = (destination / "ring.spice").read_text().splitlines()
    body = render.subckt_blocks("\n".join(cards))["rf_tl_group"]
    field = json.loads(render.FIELD_RECORD.read_text())["lines"]
    for length in (1, 3):
        tag = f"m4_s_{length}mm"
        segments = [line.split() for line in body if line.startswith(f"Xline_{tag}_")]
        caps = [line.split() for line in body if line.startswith(f"Cladder_{tag}_")]
        assert len(segments) == 8 and len(caps) == 9
        assert segments[0][1] == f"sense_a_{tag}" and segments[-1][2] == f"sense_b_{tag}"
        assert [s[2] for s in segments[:-1]] == [s[1] for s in segments[1:]]
        assert [c[1] for c in caps] == [s[1] for s in segments] + [segments[-1][2]]
        assert all(s[3:] == ["rm4", f"r_length={125 * length}u", "r_width=2u"] for s in segments)
        assert all(c[2] == "0" for c in caps)
        assert sum(float(c[3][:-1]) for c in caps) == pytest.approx(field[tag]["folded"]["capacitance_fF"])
    assert not any(line.startswith("Cline_") for line in cards)


def test_line_and_blank_share_the_drawn_near_landing():
    from klayout import db

    from layout.rf_char_mvp.primitives import L_M3, L_M3_RES, L_M4, L_M5, L_VIA3, L_VIA4
    from layout.rf_passives.rf_tl import build_rf_tl_cell

    layout = db.Layout()
    layout.dbu = 0.001
    bank, cell, _, _ = build_rf_tl_cell(layout)
    pins = cell["pins_nm"]
    layers = (L_M3, L_M3_RES, L_VIA3, L_M4, L_VIA4, L_M5)
    polygons = {layer: db.Region(bank.begin_shapes_rec(layout.layer(*layer))) for layer in layers}

    def landing(tag, region):
        x, y = pins[f"sense_a_{tag}"]
        # Include the complete near force lead and the two via stacks. End at
        # the line-body boundary and the edge where the blank's far pad touches.
        window = db.Box(x - 6500, y - 3000, x + 1000, y + 1000)
        return (region & db.Region(window)).moved(-x, -y)

    for tag, line in cell["lines"].items():
        stack = layers if line["metal"] == "Metal5" else layers[:4]
        for layer in stack:
            dut = landing(tag, polygons[layer])
            blank = landing(line["reference"], polygons[layer])
            assert not dut.is_empty(), (tag, layer)
            assert (dut ^ blank).is_empty(), (tag, layer)


def test_far_bank_selection_and_field_load():
    cell = json.loads((render.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    bench = testbench.load(render.HERE / "bank_field")
    cards = bench.netlist.read_text().splitlines()
    far = max(cell["lines"], key=lambda tag: cell["pins_nm"][f"sel_{tag}"][0])
    ref = cell["lines"][far]["reference"]
    bank = render.subckt_blocks("\n".join(cards))["rf_tl"]
    ports = bank[0].split()[2:]
    nodes = next(c.split()[1:-1] for c in cards if c.startswith("Xbank "))
    nets = dict(zip(ports, nodes, strict=True))
    for tag in (*cell["lines"], *cell["references"]):
        selected = tag in (far, ref)
        assert nets[f"sel_{tag}"] == ("vdd" if selected else "0")
        assert nets[f"analog_{tag}"] == ("mode" if selected else "vdd")
    assert nets[f"sense_a_{far}"] == "tap_d" and nets[f"sense_a_{ref}"] == "tap_r"
    loads = render.field_loads(cell, json.loads(render.FIELD_RECORD.read_text()))
    for tag, c_ff in loads.items():
        for side in ("a", "b"):
            pin = f"sense_{side}_{tag}"
            assert f"Cline_{side}_{tag} {nets[pin]} 0 {c_ff / 2:.9g}f" in cards
    assert bench.checks["line_ff"] == {"min": loads[far] * 0.95, "max": loads[far] * 1.05}


@pytest.mark.parametrize("group", ["m4_s", "m4_u", "m5_s", "m5_u"])
def test_divide_window_starts_after_startup_and_holds_two_slow_cycles(group):
    bench = testbench.load(render.HERE / f"ring_{group}")
    tran, = (line.split() for line in bench.analyses if line.startswith("tran "))
    stop_ns = float(tran[2].removesuffix("n"))
    windows = [line for line in bench.analyses if line.startswith("meas tran div_")]
    assert len(windows) == 3
    # The partial first count cycle ended at 182 ns at ss/125 C/2.97 V, where
    # the slowest ring (199.8 MHz) has a 160.2 ns count period.
    for line in windows:
        starts = {word.removeprefix("td=") for word in line.split() if word.startswith("td=")}
        start_ns = float(starts.pop().removesuffix("n"))
        assert not starts and start_ns >= 190
        assert start_ns + 2 * 160.2 <= stop_ns
