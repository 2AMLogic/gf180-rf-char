# SPDX-License-Identifier: Apache-2.0
"""Check the RF-TL bench fragments against the layout netlist and exercise their electrical limits."""

import json
import shutil
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM))

from benches.rf_tl import render
from harness import cli, runner, testbench
from harness.corners import CORNERS, PvtPoint
from harness.pdk import PdkNotFound, find_pdk


def test_committed_fragments_use_the_lvs_matched_circuit():
    for path, expected in render.render().items():
        assert path.read_text() == expected, path


@pytest.mark.parametrize("experiment,stuck_driver", [("kelvin", False), ("kelvin", True), ("modes", False), pytest.param(
    "bank", False,
    marks=[pytest.mark.slow, pytest.mark.xfail(strict=True, reason="0.8 um supply rails drop too far at the far head")],
)])
def test_nominal_readout(tmp_path, experiment, stuck_driver):
    if not shutil.which("ngspice"):
        pytest.skip("ngspice is required for the nominal RF-TL readout")
    try:
        pdk = find_pdk(SIM)
    except PdkNotFound as exc:
        pytest.skip(str(exc))
    bench = testbench.load(render.HERE / experiment)
    if stuck_driver:
        # Tie the NMOS footer gate high. A stopped oscillator now sinks the
        # instrument current instead of releasing the Kelvin terminal.
        shutil.copytree(bench.directory, tmp_path / "testbench")
        fragment = tmp_path / "testbench" / bench.netlist.name
        cards = fragment.read_text()
        assert cards.count("Xfooter foot en vss vss") == 1
        fragment.write_text(cards.replace("Xfooter foot en vss vss", "Xfooter foot vdd vss vss"))
        bench = testbench.load(tmp_path)
    point = PvtPoint(CORNERS["tt"], 27, 3.3)
    # The bank deck holds all twelve heads and needs a longer engine limit.
    limits = {"num_threads": 2, "timeout_s": 900} if experiment == "bank" else {"num_threads": 1}
    result = runner.run_point(bench, pdk, point, tmp_path / "run", **limits)
    assert result.status == "ok", result
    assert cli.check_run_results(bench, [point], [result]) == int(stuck_driver)
    if stuck_driver:
        assert result.measurements["returned_m5_u_1mm"] < 0.99


def test_released_ring_draws_only_leakage_with_a_mid_supply_tap(tmp_path):
    """An idle head's Kelvin node floats; its receiver must not conduct."""
    if not shutil.which("ngspice"):
        pytest.skip("ngspice is required for the released-ring leakage check")
    try:
        pdk = find_pdk(SIM)
    except PdkNotFound as exc:
        pytest.skip(str(exc))
    blocks = render.subckt_blocks((render.BUILD / "rf_tl.spice").read_text())
    cards = [line for name, block in blocks.items() if name.startswith("k1_ro21") for line in block]
    cards += ["Vdd vdd 0 {vdd_val}", "Vtap tap 0 {vdd_val/2}", "Xro 0 tap out vdd 0 k1_ro21_3v3_hiz"]
    folder = tmp_path / "testbench"
    shutil.copytree(render.HERE / "kelvin/testbench", folder)
    (folder / "kelvin.spice").write_text("* released ring\n" + "\n".join(cards) + "\n")
    manifest = json.loads((folder / "tb.json").read_text())
    manifest.update(measure={"idle_a": "-i(vdd)"}, checks={"idle_a": {"min": -1e-6, "max": 1e-6}})
    (folder / "tb.json").write_text(json.dumps(manifest))
    bench = testbench.load(tmp_path)
    point = PvtPoint(CORNERS["tt"], 27, 3.3)
    result = runner.run_point(bench, pdk, point, tmp_path / "run", num_threads=1)
    assert result.status == "ok", result
    assert cli.check_run_results(bench, [point], [result]) == 0, result.measurements
