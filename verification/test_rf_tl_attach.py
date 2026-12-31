# SPDX-License-Identifier: Apache-2.0
"""RF-TL residuals must retain both unmarked landings and their local blank."""

import json
import sys
from pathlib import Path

from klayout import db
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from layout.rf_passives.rf_tl import build_rf_tl_cell
from sim.benches.rf_tl import attach


def test_omit_only_marked_line_metal():
    layout = db.Layout()
    layout.dbu = 0.001
    top, info, *_ = build_rf_tl_cell(layout)
    top.flatten(-1, True)
    regions = {
        layer: db.Region(top.shapes(layout.layer(*layer))).merged()
        for layer in ((46, 0), (81, 0), (110, 14), (110, 15), (36, 0), (36, 3), (42, 0))
    }
    attach.omit_bodies(layout, top, info)
    for metal, marker in ((46, 14), (81, 15), (36, 3)):
        mask = (36, 3) if metal == 36 else (110, marker)
        remaining = db.Region(top.shapes(layout.layer(metal, 0)))
        assert (regions[metal, 0] - regions[mask] ^ remaining).is_empty()
        assert top.shapes(layout.layer(*mask)).is_empty()
    assert (regions[42, 0] ^ db.Region(top.shapes(layout.layer(42, 0)))).is_empty()
    assert top.shapes(layout.layer(110, 13)).is_empty()


def test_missing_line_metal_is_refused():
    layout = db.Layout()
    top, info, *_ = build_rf_tl_cell(layout)
    top.flatten(-1, True)
    top.shapes(layout.layer(81, 0)).clear()
    with pytest.raises(ValueError, match="marked body"):
        attach.omit_bodies(layout, top, info)


def test_flat_export_keeps_small_gate_loads():
    report = 'scale 1000 1 0.5\nsubstrate "vss"\nnode "gate" 0 939.151\ncap "gate" "tap" 0.392147'
    spice = "C0 gate vss 0.93915f\nC1 gate tap 0"
    caps = attach.flat_capacitances(report, spice)
    assert caps[("gate", "vss")] == pytest.approx(0.939151)
    assert caps[("gate", "tap")] == pytest.approx(0.000392147)
    with pytest.raises(ValueError, match="gate"):
        attach.flat_capacitances(report, spice.replace("0.93915f", "0.66421p"))


def test_resistance_partition_conserves_substrate_load_and_coupling():
    caps = {("sense_a", "vss"): 20, ("other", "sense_a"): 2}
    weights = {"sense_a": {"sense_a": 1, "sense_a.at_8_9": 3}}
    assert sorted(attach.distribute_caps(caps, weights)) == [
        "other sense_a 2f", "sense_a vss 5f", "sense_a.at_8_9 vss 15f",
    ]
    weights["sense_a"]["sense_a"] = -1
    with pytest.raises(ValueError, match="invalid substrate"):
        attach.distribute_caps(caps, weights)


def test_lvs_projection_requires_connected_resistance():
    spice = ".subckt rf_tl_attach sense_a_d vss\nR0 sense_a_d tap 1\nR1 n1 n2 0.2\n.ends\n"
    with pytest.raises(ValueError, match="unconnected attach resistance"):
        attach.extracted_bank(spice, {}, "", ["sense_a_d", "vss"])


def test_frozen_experiment_uses_same_complete_bank_at_both_settings():
    bench = attach.HERE / "attach"
    standard = (bench / "testbench/attach.spice").read_text()
    assert standard == (bench / "fine/testbench/attach.spice").read_text()
    stamp = json.loads(standard.splitlines()[0][2:])
    assert stamp["checked_capacitance_pairs"] == 4766
    for category, expected in (("devices", 1680), ("pins", 72), ("nets", 924)):
        assert set(stamp["lvs"][category].values()) == {expected}
    cell = json.loads((attach.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    model = standard.split("\n.ends\n", 1)[0].splitlines() + [".ends"]
    assert stamp["source_gds_sha256"] == cell["gds_sha256"]
    ports = attach.subckt_header_pins(standard, attach.CELL)
    for fine, root in ((False, bench), (True, bench / "fine")):
        replay = attach.experiment(cell, ports, model, fine=fine)
        for filename, content in replay.items():
            assert content == (root / "testbench" / filename).read_text()
    for tag in cell["lines"]:
        assert f"Xline_{tag} " in standard
        assert f"Vbridge_{tag} sense_a_{tag} sense_b_{tag} 0" in standard
        assert f"Rbleed_{tag} sense_b_{tag} 0 1e12" in standard
