# SPDX-License-Identifier: Apache-2.0
"""Check the RF-TL bench fragments against the layout netlist and exercise their electrical limits."""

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


@pytest.mark.parametrize("experiment,stuck_driver", [("kelvin", False), ("kelvin", True), ("modes", False)])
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
    result = runner.run_point(bench, pdk, point, tmp_path / "run", num_threads=1)
    assert result.status == "ok", result
    assert cli.check_run_results(bench, [point], [result]) == int(stuck_driver)
    if stuck_driver:
        assert result.measurements["returned_m5_u_1mm"] < 0.99
