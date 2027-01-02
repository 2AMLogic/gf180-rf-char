# SPDX-License-Identifier: Apache-2.0
"""RF-TL residuals must retain both unmarked landings and their local blank."""

import json
import os
import shutil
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
    with pytest.raises(ValueError, match="pairs differ"):
        attach.flat_capacitances(report, spice.splitlines()[0])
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
    fine_bench = attach.HERE / "attach_fine"
    assert standard == (fine_bench / "testbench/attach.spice").read_text()
    stamp = json.loads(standard.splitlines()[0][2:])
    assert stamp["checked_capacitance_pairs"] == 4766
    for category, expected in (("devices", 1680), ("pins", 72), ("nets", 924)):
        assert set(stamp["lvs"][category].values()) == {expected}
    cell = json.loads((attach.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    model = standard.split("\n.ends\n", 1)[0].splitlines() + [".ends"]
    assert stamp["source_gds_sha256"] == cell["gds_sha256"]
    ports = attach.subckt_header_pins(standard, attach.CELL)
    for fine, root in ((False, bench), (True, fine_bench)):
        replay = attach.experiment(cell, ports, model, fine=fine)
        for filename, content in replay.items():
            assert content == (root / "testbench" / filename).read_text()
    for tag in cell["lines"]:
        assert f"Xline_{tag} " in standard
        assert f"Vbridge_{tag} sense_a_{tag} sense_b_{tag} 0" in standard
        assert f"Rbleed_{tag} sense_b_{tag} 0 1e12" in standard


def test_selected_group_keeps_parked_heads_and_traces_real_device_probes(tmp_path):
    from sim.benches.rf_tl import attach_group

    frozen = attach.HERE / "attach/testbench"
    case = "open"
    group = "m5_u"
    attach_group.prepare(group, case, frozen, tmp_path)
    circuit = (tmp_path / "attach.spice").read_text()
    base = (frozen / "attach.spice").read_text()
    assert circuit.partition(".ends\n")[0] == base.partition(".ends\n")[0]
    bank, = [line.split() for line in circuit.splitlines() if line.startswith("Xbank ")]
    nets = dict(zip(attach.subckt_header_pins(circuit, attach.CELL), bank[1:-1], strict=True))
    for port in nets:
        if port.startswith("analog_"):
            active = port.removeprefix("analog_") in {"m5_u_1mm", "m5_u_3mm", "ref_m5_u"}
            assert nets[port] == ("mode" if active else "vdd")
            assert nets[port.replace("analog_", "sel_")] == ("vdd" if active else "0")
    manifest = json.loads((tmp_path / "tb.json").read_text())
    assert "xbank.xhead" not in " ".join(manifest["analyses"])
    assert len([key for key in manifest["checks"] if key.startswith("divide_ratio_")]) == 3
    assert "delta_ps_m5_u_1mm" in manifest["measure"]
    assert "delta_ps_m5_u_1mm" not in manifest["checks"]


def test_floor_uses_absolute_omission_conservative_signal_and_upper_sigma():
    from sim.benches.rf_tl import attach_tables as tables

    def row(case, delta):
        return {"line": "m4_s_1mm", "reference": "ref_m4_s", "configuration": "bank",
                "case": case, "delta_ps": delta}

    rows = [row("bridge", 1), row("open", -7), row("loaded", 150), row("loaded", 135)]
    result = tables.floor_row(rows, 2)
    assert result["attach_abs_ps"] == 7
    assert result["floor_ps"] == 13
    assert result["sigma_limit_ps"] == pytest.approx((13.5 - 7) / 3)
    assert result["nominal_screen"] == "unresolved"
    rows[-1]["delta_ps"] = 10 * result["floor_upper95_ps"]
    assert tables.floor_row(rows, 2)["nominal_screen"] == "meets"


def test_half_period_crosscheck_rejects_wrong_reference():
    from sim.benches.rf_tl import attach_tables as tables

    with pytest.raises(ValueError, match="half-period"):
        tables.timing_row("m5_u_1mm", "ref_m5_u", "loaded", "bank", 500e6, 400e6, 40)


def test_nominal_tables_reproduce_from_bound_logs_and_frozen_probe_decks(tmp_path):
    from zipfile import ZipFile

    from sim.benches.rf_tl import attach_group, attach_tables

    source = attach.HERE / "attach/nominal"
    attach_tables.write(source, tmp_path)
    for name in ("timing.csv", "floor.csv"):
        assert (tmp_path / name).read_bytes() == (source / name).read_bytes()
    with ZipFile(source / "single-point-probes.zip") as archive:
        for group in attach_tables.GROUPS:
            for case in attach_group.CASES:
                prefix = f"{group}/{case}"
                prepared = tmp_path / prefix
                attach_group.prepare(group, case, attach.HERE / "attach/testbench", prepared)
                assert archive.read(f"{prefix}/frozen/tb.json") == (prepared / "tb.json").read_bytes()
                point = attach_tables.POINT
                deck = archive.read(f"{prefix}/{point}/{point}.spice")
                assert (prepared / "attach.spice").read_bytes().rstrip() in deck
    with ZipFile(source / "receiver-probes.zip") as archive:
        for group in attach_tables.GROUPS:
            for case in attach_group.CASES:
                prepared = tmp_path / "rx" / group / case
                attach_group.prepare_receiver(group, case, attach.HERE / "attach/testbench", prepared)
                assert archive.read(f"{group}/{case}/frozen/tb.json") == (prepared / "tb.json").read_bytes()
                deck = archive.read(f"decks/{group}_{case}.spice")
                assert (prepared / "attach.spice").read_bytes().rstrip() in deck


def test_receiver_delay_starts_at_the_gates_behind_the_routed_landing():
    from zipfile import ZipFile

    from sim.benches.rf_tl import attach_group, attach_tables

    circuit = (attach.HERE / "attach/testbench/attach.spice").read_text()
    devices = [line.split() for line in circuit.partition("\n.ends\n")[0].splitlines()
               if line.startswith("X")]
    nodes = attach_group.probe_nodes(devices, "m5_u_3mm")
    for gate in (nodes["rx.ng"], nodes["rx.pg"]):
        assert gate.startswith("sense_a_m5_u_3mm.at_")
    assert nodes["rx.ng"] != nodes["rx.pg"]

    with ZipFile(attach.HERE / "attach/nominal/receiver-probes.zip") as archive:
        v = attach_tables.receiver_point(archive, "m5_u", "loaded")
    tag = "m5_u_3mm"
    # The route from the landing to the gates is part of the line's loading of the receiver.
    assert v[f"rx_delta_ps_{tag}"] - v[f"land_delta_ps_{tag}"] > 4
    assert v[f"rx_delta_ps_{tag}"] == pytest.approx(
        (v[f"rx_ng_delta_ps_{tag}"] + v[f"rx_pg_delta_ps_{tag}"]) / 2, abs=1e-6)


def test_fine_bench_is_discoverable_and_rejects_the_standard_log():
    from sim.benches.rf_tl import attach_tables
    from sim.harness.testbench import discover

    found = {path.name for path in discover(ROOT / "sim")}
    assert {"attach", "attach_fine"} <= found
    bench, fine = attach.HERE / "attach", attach.HERE / "attach_fine"
    names = [json.loads((b / "testbench/tb.json").read_text())["name"] for b in (bench, fine)]
    assert names == ["rf_tl_attach", "rf_tl_attach_fine"]

    record = attach_tables.UNNAMED_FINE_RECORD
    point = attach_tables.POINT
    standard = (bench / "corners" / record / f"{point}.log").read_text()
    retained = json.loads((bench / "fine/corners" / record / "frozen/tb.json").read_text())
    with pytest.raises(ValueError, match="solver step"):
        attach_tables.grade_bank(standard, retained)
    # A run under the distinct name is also refused by its circuit header.
    current = json.loads((fine / "testbench/tb.json").read_text())
    with pytest.raises(ValueError, match="not of rf_tl_attach_fine"):
        attach_tables.grade_bank(standard, current)


def test_landing_on_another_meander_is_refused():
    layout = db.Layout()
    top, info, *_ = build_rf_tl_cell(layout)
    top.flatten(-1, True)
    info["pins_nm"]["sense_b_m4_u_1mm"] = info["pins_nm"]["sense_b_m4_u_3mm"]
    with pytest.raises(ValueError, match="does not abut"):
        attach.omit_bodies(layout, top, info)


def test_native_extraction_reproduces_the_distributed_spice_fragment():
    from collections import defaultdict
    from io import BytesIO
    from zipfile import ZipFile

    from sim.benches.rf_tl.attach_tables import pvt_tables

    bench = attach.HERE / "attach"
    circuit = (bench / "testbench/attach.spice").read_text().split("\n", 1)[1]
    cell = json.loads((attach.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
    pins = [pin for pin in cell["pins_nm"] if not pin.startswith("force_")]
    _, hashes = pvt_tables.load_inputs(bench / "nominal")
    data = pvt_tables.read_pinned_log(bench / "nominal/magic-extraction.zip", attach.HERE, hashes)
    with ZipFile(BytesIO(data)) as archive:
        caps = attach.flat_capacitances(
            archive.read("rf_tl_attach.ext").decode(), archive.read("caps.spice").decode()
        )
        _, model, _ = attach.extracted_bank(
            archive.read("bank.spice").decode(), caps, archive.read("rf_tl_attach.res.ext").decode(), pins
        )
    assert circuit.startswith("\n".join(model) + "\n")
    # Fold the physical RC subnodes back onto their taps and compare every
    # terminal-pair budget, including cross-net coupling and the vss return.
    collapsed = defaultdict(float)
    for line in model:
        if line.startswith("C"):
            _, a, b, value = line.split()
            pair = tuple(sorted((a.partition(".at_")[0], b.partition(".at_")[0])))
            collapsed[pair] += float(value.removesuffix("f"))
    assert collapsed.keys() == caps.keys()
    for pair, value in caps.items():
        assert collapsed[pair] == pytest.approx(value, abs=1e-9, rel=0)


def test_cbcm_integrates_two_selected_cycles_on_each_extracted_branch():
    import re

    from sim.benches.rf_tl import cbcm_attach

    bench = attach.HERE / "cbcm_attach/testbench"
    files = cbcm_attach.experiment()
    for name, content in files.items():
        assert content == (bench / name).read_text()
    circuit = files["cbcm_attach.spice"]
    manifest = json.loads(files["tb.json"])
    base = (attach.HERE / "attach/testbench/attach.spice").read_text()
    assert circuit.split("\n.ends\n", 1)[0] == base.split("\n.ends\n", 1)[0]
    [bank] = [line.split() for line in circuit.splitlines() if line.startswith("Xbank ")]
    nets = dict(zip(attach.subckt_header_pins(circuit, attach.CELL), bank[1:-1], strict=True))
    # Each scan should have exactly one live select in a charge/discharge
    # window. Overlapping selects would change coupling through the parked bank.
    windows = []
    for source in circuit.splitlines():
        if not source.startswith("Vsel_"):
            continue
        pin = source.split()[1]
        tag = pin.removeprefix("sel_")
        assert nets[pin] == pin
        assert nets[f"analog_{tag}"] == "vdd"
        assert nets[f"isup_{tag}"] == f"isup_{tag}"
        assert f"Vread_{tag} vdd isup_{tag} 0\n" in circuit
        edges = [float(t) for t in re.findall(r"(\d+\.?\d*)n ", source)]
        start, on, off, end = edges
        windows.append((start, end))
        # The physical clock charges from 105 to 145.2 ns and discharges
        # from 185 to 225.2 ns modulo 160 ns. Hand off in the preceding gap.
        assert all(65.2 < time % 160 < 105 for time in edges)
        pattern = rf"meas tran q[12] integ i\(vread_{tag}\) from=(\d+)n to=(\d+)n"
        spans = [tuple(map(int, m.groups())) for cmd in manifest["analyses"]
                 if (m := re.fullmatch(pattern, cmd))]
        assert len(spans) == 4 and spans[:2] == spans[2:]
        (first, mid), (again, last) = spans[:2]
        assert on < first and mid == again and last < off
        assert mid - first == last - mid == 160
    assert len(windows) == 12
    windows.sort()
    assert all(end < following for (_, end), (following, _) in zip(windows, windows[1:]))


def test_cbcm_reference_load_changes_only_its_two_absolute_reads():
    from hashlib import sha256
    from zipfile import ZipFile

    from sim.benches.rf_tl import cbcm_attach
    from sim.harness.corners import CORNERS, PvtPoint
    from sim.harness.report import evaluate_checks
    from sim.harness.runner import PointResult, first_fatal_diagnostic, parse_measurements

    bench = attach.HERE / "cbcm_attach"
    record = "20261231-160153-c7ad910"
    point = "tt_27c_3.30v"
    normal = parse_measurements((bench / "corners" / record / f"{point}.log").read_text())
    with ZipFile(bench / "controls" / record / "probes.zip") as archive:
        for control in ("fine", "blank-load"):
            files = cbcm_attach.experiment(control)
            assert archive.read(f"{control}/frozen/tb.json") == files["tb.json"].encode()
            report = json.loads(archive.read(f"{control}/report.json"))
            [unit] = report["units"]
            assert unit["id"] == point and unit["status"] == "pass"
            deck = archive.read(f"{control}/{point}/{unit['deck']}")
            assert sha256(deck).hexdigest() == unit["deck_sha256"]
            assert files["cbcm_attach.spice"].rstrip().encode() in deck
            log = b"\n".join(archive.read(f"{control}/{unit[s]}") for s in ("stdout", "stderr")).decode()
            assert not first_fatal_diagnostic(log)
            values = parse_measurements(log)
            manifest = json.loads(files["tb.json"])
            assert manifest["measure"].keys() <= values.keys()
            result = PointResult(PvtPoint(CORNERS["tt"], 27, 3.3), "ok", values)
            failures = {f["measurement"] for f in evaluate_checks(manifest["checks"], [result], {})}
            assert failures == ({"ratio_m5_u_1mm", "ratio_m5_u_3mm"} if control == "blank-load" else set())
            if control == "blank-load":
                cell = json.loads((attach.BUILD / "manifest.json").read_text())["cells"]["rf_tl"]
                for tag, line in cell["lines"].items():
                    expected = -20 if line["reference"] == "ref_m5_u" else 0
                    for case in ("loaded", "bridge"):
                        key = f"c_ff_{case}_{tag}"
                        # The CBCM bench allows 5% readback error: 1 fF on the injected load.
                        assert values[key] - normal[key] == pytest.approx(expected, abs=1)


def test_joined_faces_exclude_their_mutual_capacitance():
    from module_loader import load_module

    landing = load_module("landing_caps", attach.HERE / "cbcm_attach/landing_caps.py")
    near, far, blank = "sense_a_dut", "sense_b_dut", "sense_a_ref_test"
    caps = {(near, far): 10, (near, "vss"): 4, (far, blank): 3, ("vss", blank): 2}
    assert landing.joined_landing_ff(caps, "dut") == 7
    assert landing.joined_landing_ff(caps, "ref_test") == 5
    with pytest.raises(ValueError, match="missing landing"):
        landing.joined_landing_ff({(near, "vss"): 4}, "dut")


def test_pvt_screen_uses_the_larger_residual_and_the_same_point_mismatch():
    from sim.benches.rf_tl import attach_pvt

    row = attach_pvt.screen_row("m5_u_1mm", "ss_125c_2.97v", -7, 2, 200, 2)
    assert row["floor_ps"] == 13
    assert row["floor_upper95_ps"] == pytest.approx(7 + 3 * 2 * 1.1335)
    assert row["screen"] == "meets"
    # A positive bridged residual counts too, and the screen can fail.
    assert attach_pvt.screen_row("m5_u_1mm", "x", -2, 20, 200, 2)["screen"] == "unresolved"


def test_pvt_screen_reproduces_from_bound_logs(tmp_path):
    from sim.benches.rf_tl import attach_pvt

    source = attach.HERE / "attach/pvt/20261231-be6bf14"
    attach_pvt.write(source, tmp_path)
    assert (tmp_path / "floor.csv").read_bytes() == (source / "floor.csv").read_bytes()


@pytest.mark.parametrize("damage", ["missing", "altered"])
def test_pvt_screen_needs_the_mismatch_samples(tmp_path, monkeypatch, damage):
    from sim.benches.rf_tl import attach_pvt

    root = tmp_path / "rf_tl"
    for name in ("attach", "ring-mc", "ring_mc_m4_s"):
        shutil.copytree(attach.HERE / name, root / name, copy_function=os.symlink)
    records = json.loads(next(root.glob("ring-mc/*/inputs.json")).read_text())
    archive = root / "ring_mc_m4_s/corners" / records["m4_s"]["ff_-40c_3.63v"] / "stdout.zip"
    archive.unlink()
    if damage == "altered":
        archive.write_bytes(b"not the recorded samples")
    monkeypatch.setattr(attach_pvt, "HERE", root)
    output = tmp_path / "out"
    output.mkdir()
    error = FileNotFoundError if damage == "missing" else ValueError
    with pytest.raises(error, match="stdout.zip|SHA-256 differs"):
        attach_pvt.write(root / "attach/pvt/20261231-be6bf14", output)
    assert not list(output.iterdir())


def test_pvt_screen_refuses_an_empty_selection_and_keeps_the_table(tmp_path):
    from sim.benches.rf_tl import attach_pvt

    copy = tmp_path / "campaign"
    shutil.copytree(attach.HERE / "attach/pvt/20261231-be6bf14", copy)
    before = (copy / "floor.csv").read_bytes()
    inputs = json.loads((copy / "inputs.json").read_text())
    (copy / "inputs.json").write_text(json.dumps({**inputs, "bank": {}}))
    with pytest.raises(ValueError, match="selects no bank run"):
        attach_pvt.write(copy)
    assert (copy / "floor.csv").read_bytes() == before


def test_wide_grid_takes_the_largest_sampled_deviation(monkeypatch):
    from sim.benches.rf_tl import attach_pvt

    spread = {"fast": 1, "slow": 3}

    def samples(group, point, record, digests, root):
        s = spread[point]
        return [{f"delta_ps_{group}_{n}mm": v for n in (1, 3)} for v in (100 - s, 100, 100 + s)], {}

    monkeypatch.setattr(attach_pvt, "campaign_values", samples)
    records = {group: dict.fromkeys(spread, "record") for group in attach_pvt.GROUPS}
    bound = attach_pvt.largest_deviations("slow", records, {})
    assert len(bound) == 8 and set(bound.values()) == {3}
    with pytest.raises(ValueError, match="slow has a larger sampled deviation than fast"):
        attach_pvt.largest_deviations("fast", records, {})


def test_summary_counts_an_unresolved_point_and_names_the_worst():
    from sim.benches.rf_tl import attach_pvt

    rows = [
        {**attach_pvt.screen_row("m5_u_1mm", point, open_ps, 1, 200, 2), "sigma_limit_ps": limit}
        for point, open_ps, limit in (("a", -2, 6.0), ("b", -15, 1.7), ("c", -3, 5.7))
    ]
    row, = attach_pvt.worst_rows(rows)
    assert (row["points"], row["meets"], row["worst_point"]) == (3, 2, "b")
    assert (row["open_min_ps"], row["open_max_ps"], row["min_sigma_limit_ps"]) == (-15, -2, 1.7)


def test_grid_screen_reproduces_and_matches_the_readme(tmp_path):
    import csv

    from sim.benches.rf_tl import attach_pvt

    source = attach.HERE / "attach/pvt/20270102-79c93a9"
    attach_pvt.write(source, tmp_path)
    for name in ("floor.csv", "summary.csv"):
        assert (tmp_path / name).read_bytes() == (source / name).read_bytes()
    floor = list(csv.DictReader((source / "floor.csv").open()))
    summary = list(csv.DictReader((source / "summary.csv").open()))
    points = json.loads((source / "inputs.json").read_text())["bank"]
    assert len(floor) == 8 * len(points) and {r["point"] for r in floor} == set(points)
    assert all(r["points"] == r["meets"] == str(len(points)) for r in summary)
    text = (attach.HERE / "README.md").read_text()
    assert f"The extraction covers {len(points)} of the 45 points" in text
    assert f"the other {45 - len(points)} points have no extraction" in text
    section = text.split("### Extracted ring attachment over PVT\n")[1].split("\n## ")[0]
    assert f"at all {len(points)} points run" in section
    upper = {r["line"]: 1.1335 * float(r["sigma_ps"]) for r in floor}
    for r in summary:
        v = {k: float(x) for k, x in r.items() if k not in ("line", "worst_point")}
        assert r["worst_point"] == "ff_-40c_3.63v"
        assert (
            f"| `{r['line']}` | {v['open_min_ps']:.2f} to {v['open_max_ps']:.2f} "
            f"| +{v['bridge_min_ps']:.2f} to +{v['bridge_max_ps']:.2f} "
            f"| {v['loaded_min_ps']:.1f} to {v['loaded_max_ps']:.1f} "
            f"| {v['worst_loaded_to_upper_floor']:.1f} "
            f"| {v['min_sigma_limit_ps']:.2f} / {upper[r['line']]:.2f} |"
        ) in section


def test_repeated_extremes_match_their_earlier_records():
    from sim.harness.runner import parse_measurements

    old = json.loads((attach.HERE / "attach/pvt/20261231-be6bf14/inputs.json").read_text())["bank"]
    new = json.loads((attach.HERE / "attach/pvt/20270102-79c93a9/inputs.json").read_text())["bank"]
    for point, record in old.items():
        assert new[point] != record
        first, second = (
            parse_measurements((attach.HERE / "attach/corners" / r / f"{point}.log").read_text())
            for r in (record, new[point])
        )
        assert len(first) == 96 and first == second
