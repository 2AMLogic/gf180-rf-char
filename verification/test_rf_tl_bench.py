# SPDX-License-Identifier: Apache-2.0
"""Check the RF-TL bench fragments against the layout netlist and exercise their electrical limits."""

import hashlib
import json
import math
import re
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile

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


def test_finite_volume_charge_of_parallel_plates():
    from benches.rf_tl.field import electrostatics as field

    # Perfect plates span the complete cross-section. Insulating side and
    # top boundaries give a uniform gap field and zero field above the plate.
    eps_r = 3.9
    geometry = {"line": [[0, 0, 1.75, 8, 3, 2.25]], "shield": []}
    axes = [field.mesh_axis(cuts, 0.4, 1.5) for cuts in ((0, 8), (0, 3), (0, 1.75, 2.25, 5))]
    solution = field.solve(geometry, axes, "insulating", eps_r)
    expected_ff = field.EPSILON_0_F_PER_M * eps_r * (8 * 3 / 1.75) * 1e9
    assert solution["capacitance_fF"] == pytest.approx(expected_ff, rel=1e-8)
    assert solution["twice_energy_at_1V_fJ"] == pytest.approx(expected_ff, rel=1e-8)


def test_field_records_match_the_drawn_conductors_and_mesh():
    from klayout import db

    from benches.rf_tl.field import electrostatics, extract
    from layout.rf_passives.rf_tl import build_rf_tl_cell

    layout = db.Layout()
    layout.dbu = 0.001
    _, cell, _, _ = build_rf_tl_cell(layout)
    source = json.loads((render.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    stack = {"Metal2": [2.38, 0.55], "Metal4": [4.68, 0.55], "Metal5": [5.83, 1.0025]}
    expected = extract.geometry_inputs(layout, cell, stack)
    root = render.FIELD_RECORD.parent.parent
    for directory in (root / "20261230-rf-tl-3d", render.FIELD_RECORD.parent, root / "20261230-rf-tl-3d-insulating"):
        record = json.loads((directory / "results.json").read_text())
        frozen = (directory / "inputs.json").read_bytes()
        assert hashlib.sha256(frozen).hexdigest() == record["inputs_sha256"]
        assert json.loads(frozen) == expected
        assert record["gds_sha256"] == source["gds_sha256"]
        assert record["pdk"] == json.loads((SIM / "toolchain.json").read_text())["pdk_version"]
        assert record["metal_bottom_thickness_um"] == stack
        assert record["relative_permittivity"] == extract.EPS_R
        assert record["lines"].keys() == cell["lines"].keys()
        mesh = record["mesh"]
        for tag, line in cell["lines"].items():
            result = record["lines"][tag]
            assert result["reference"] == line["reference"]
            for case in ("folded", "isolated"):
                axes = electrostatics.mesh(expected[tag][case], mesh["face_spacing_um"], mesh["growth"], mesh["padding_um"])
                solution = result[case]
                assert list(map(len, axes)) == solution["grid_shape"]
                assert solution["relative_residual"] <= 1.01 * electrostatics.RESIDUAL_LIMIT
                assert solution["twice_energy_at_1V_fJ"] == pytest.approx(solution["capacitance_fF"], rel=1e-6)
            isolated = result["isolated"]["capacitance_fF"]
            assert result["finite_pitch_factor"] == result["folded"]["capacitance_fF"] / isolated
            if not line["shielded"]:
                # Inscribed and circumscribed cylinders bound a long wire.
                # Allow 1% for finite ends and meshing in the infinite-line formula.
                bottom, thickness = stack[line["metal"]]
                height = bottom + thickness / 2
                width = line["width_nm"] / 1000
                inner = min(thickness, width) / 2
                outer = math.hypot(thickness, width) / 2
                scale = 2 * math.pi * electrostatics.EPSILON_0_F_PER_M * extract.EPS_R * line["length_nm"] * 1e6
                assert 0.99 * scale / math.acosh(height / inner) < isolated
                assert isolated < 1.01 * scale / math.acosh(height / outer)


def test_replay_saved_straight_wire_charge():
    from benches.rf_tl.field import electrostatics

    directory = render.FIELD_RECORD.parent.parent / "20261230-rf-tl-3d"
    field = json.loads((directory / "results.json").read_text())
    solids = json.loads((directory / "inputs.json").read_text())["m4_u_1mm"]["isolated"]
    mesh = field["mesh"]
    axes = electrostatics.mesh(solids, mesh["face_spacing_um"], mesh["growth"], mesh["padding_um"])
    actual = electrostatics.solve(solids, axes, field["outer_boundary"], field["relative_permittivity"])
    expected = field["lines"]["m4_u_1mm"]["isolated"]["capacitance_fF"]
    assert actual["capacitance_fF"] == pytest.approx(expected, rel=1e-7)


def test_independent_boundary_element_charges():
    root = render.FIELD_RECORD.parent.parent / "20261230-fastercap"
    bem = json.loads((root / "results.json").read_text())
    field = json.loads(render.FIELD_RECORD.read_text())
    assert bem["gds_sha256"] == field["gds_sha256"]
    with ZipFile(root / "inputs.zip") as decks:
        for tag, line in bem["lines"].items():
            for case in ("folded", "isolated"):
                name = f"{tag}_{case}"
                assert hashlib.sha256(decks.read(name + ".lst")).hexdigest() == line[case]["deck_sha256"]
                log = (root / (name + ".out")).read_text()
                steps = log.split("Iteration number #")[1:]
                assert len(steps) >= 2 and all("Error:" not in s for s in steps[-2:])
                matrix = steps[-1].split("Capacitance matrix is:")[1]
                rows = dict(re.findall(r"^g1_(\w+)\s+([^\n]+)$", matrix, re.M))
                charges = dict(zip(rows, map(float, rows["line"].split()), strict=True))
                cap_ff = (charges["line"] - charges["image"]) * 1e9
                assert cap_ff == line[case]["capacitance_fF"]
                assert line[case]["last_matrix_change"] <= line["relative_tolerance"]
                assert field["lines"][tag][case]["capacitance_fF"] == pytest.approx(cap_ff, rel=0.05)


@pytest.mark.parametrize(
    "experiment,fault",
    [
        ("kelvin", None), ("kelvin", "stuck_footer"), ("modes", None),
        ("cbcm", None), ("cbcm", "open_far_cap"),
        pytest.param("bank", None, marks=pytest.mark.slow),
        pytest.param("ring_m4_s", "omitted_line_load", marks=pytest.mark.slow),
    ],
)
def test_nominal_readout(tmp_path, experiment, fault):
    if not shutil.which("ngspice"):
        pytest.skip("ngspice is required for the nominal RF-TL readout")
    try:
        pdk = find_pdk(SIM)
    except PdkNotFound as exc:
        pytest.skip(str(exc))
    bench = testbench.load(render.HERE / experiment)
    if fault:
        shutil.copytree(bench.directory, tmp_path / "testbench")
        fragment = tmp_path / "testbench" / bench.netlist.name
        cards = fragment.read_text()
        if fault == "stuck_footer":
            # A stuck-on ring footer sinks instrument current at the Kelvin terminal.
            assert cards.count("Xfooter foot en vss vss") == 1
            cards = cards.replace("Xfooter foot en vss vss", "Xfooter foot vdd vss vss")
        elif fault == "open_far_cap":
            # Disconnect the far half of just one π section while retaining
            # its original field target, reference and length-difference checks.
            prefix = "Cline_b_m5_u_1mm "
            assert cards.count(prefix) == 1
            cards = cards.replace(prefix, "* " + prefix)
        else:
            # An otherwise functional 3 mm head that sees no line capacitance
            # should count normally but lose its half-period shift.
            for side in ("a", "b"):
                prefix = f"Cline_{side}_m4_s_3mm "
                assert cards.count(prefix) == 1
                cards = cards.replace(prefix, "* " + prefix)
        fragment.write_text(cards)
        bench = testbench.load(tmp_path)
    point = PvtPoint(CORNERS["tt"], 27, 3.3)
    # The bank deck holds all twelve heads and needs a longer engine limit.
    limits = {"num_threads": 2, "timeout_s": 900} if experiment == "bank" else {"num_threads": 1}
    result = runner.run_point(bench, pdk, point, tmp_path / "run", **limits)
    assert result.status == "ok", result
    assert cli.check_run_results(bench, [point], [result]) == int(bool(fault))
    if fault == "stuck_footer":
        assert result.measurements["returned_m5_u_1mm"] < 0.99
    if fault == "open_far_cap":
        assert result.measurements["read_ratio_m5_u_1mm"] == pytest.approx(0.5, abs=0.05)
        assert result.measurements["delta_ratio_m5_u"] > 1.05
        assert 0.95 <= result.measurements["read_ratio_m5_u_3mm"] <= 1.05
    if fault == "omitted_line_load":
        assert abs(result.measurements["delta_ps_m4_s_3mm"]) < 1
        assert abs(result.measurements["slew_ps_m4_s_3mm"]) < 1
        assert result.measurements["slew_ps_m4_s_1mm"] > 1
        assert result.measurements["length_delta_ps_m4_s"] < 0
        assert 31.9 <= result.measurements["divide_ratio_m4_s_3mm"] <= 32.1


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
