# SPDX-License-Identifier: Apache-2.0
"""AC-coupled victims must isolate the bias without losing the RF path."""

import gzip
import json
import math
import shutil
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))
from benches import pvt_tables
from benches.rf_sub import (
    bank_supply,
    bank_supply_pvt,
    bench,
    bias,
    held_gain,
    pvt,
    supply_response,
)
from harness import runner, testbench
from harness.corners import PvtPoint, resolve_corners, with_families
from harness.pdk import PdkConfigError, PdkNotFound, find_pdk

from layout.netlist import subckt_blocks

TAGS = ("b50", "b100", "b200", "b500", "i50", "i100", "i200", "i500")
POINT = "tt_27c_3.30v"
CELL = "rf_sub_ac"
QUIET = "rf_sub_quiet"
SECTION = (
    (bench.HERE / "README.md")
    .read_text()
    .split("## AC-coupled victim inputs\n")[1]
    .split("\n## ")[0]
)
QUIET_SECTION = (
    (bench.HERE / "README.md")
    .read_text()
    .split("## Separate victim supply\n")[1]
    .split("\n## ")[0]
)
RECORDS = {
    "bias_quiet": "20270102-125539-fe808ad",
    "held_gain_quiet_b50": "20270102-125539-fe808ad",
    "held_gain_quiet_i50": "20270102-125539-fe808ad",
    "bank_supply_quiet_b50": "20270102-125314-fe808ad",
    "bank_supply_quiet_i50": "20270102-125314-fe808ad",
    "bias_ac": "20270102-095008-9b545ee",
    "held_gain_ac_i50": "20270102-095008-9b545ee",
    "held_gain_ac_b50": "20270102-102910-9b545ee",
    "bank_supply_ac_i50": "20270102-100752-9b545ee",
    "bank_supply_ac_b50": "20270102-102526-9b545ee",
}


@pytest.mark.parametrize("name", sorted(bench.AC_BENCHES | bench.QUIET_BENCHES))
def test_ac_fixture_uses_the_drawn_bank(name):
    gain = name.startswith("held_gain")
    switched = name.startswith("bank_supply")
    quiet = name in bench.QUIET_BENCHES
    cell = QUIET if quiet else CELL
    tag = name.split("_")[-1]
    if gain:
        files = held_gain.experiment(name)
    elif switched:
        files = bank_supply.experiment(f"quiet-{tag}" if quiet else f"ac-{tag}")
    else:
        files = bias.render(cell=cell)
    for file, generated in files.items():
        assert (bench.HERE / name / "testbench" / file).read_text() == generated
    deck = files[json.loads(files["tb.json"])["netlist"]]
    blocks = subckt_blocks(deck)
    drawn = subckt_blocks((bias.BUILD / f"{cell}.spice").read_text())
    for block in drawn.keys() - {cell}:
        assert blocks[block] == drawn[block]
    top = drawn[cell].copy()
    if gain:
        top.remove("Xaggr_ro ro_en aggr_raw div_clk vdd vss k1_ro21_3v3_fb")
        top.remove("Xaggr_div div_clk sub_div_out vdd vss rf_div32_cell")
        top[0] += f" aggr_raw vc_{tag} gate_{tag}"
    for pair in TAGS:
        top.insert(-1, f"Dag_{pair} vss ag_{pair} diode_nd2ps_03v3 area=100p pj=40u")
        if pair.startswith("i"):
            ties = "vdd_q vdd_q" if quiet else "v_pw_iso vdd"
            top.insert(-1, f"Xvc_{pair} vc_{pair} {ties} vss_q sub_isolated_contact")
        else:
            top.insert(-1, f"Dvc_{pair} vss_q vc_{pair} diode_nd2ps_03v3 area=100p pj=40u")
    assert blocks[cell] == top
    pins = top[0].split()[2:]
    copies = [
        line.split()
        for line in deck.splitlines()
        if line.startswith("X") and line.endswith(f" {cell}")
    ]
    assert len(copies) == (2 if gain else 1)
    for instance, *nets, _ in copies:
        port = dict(zip(pins, nets, strict=True))
        hi, lo = ("vd", "vs") if switched else ("vdd", "0")
        assert port["vdd"] == hi
        if quiet:
            suffix = f"_{instance[1:]}" if gain else ""
            assert port["vdd_q"] == f"vdq{suffix}"
            assert f"Lddq{suffix} vdd ldq{suffix} 2n" in deck.splitlines()
            assert f"Rddq{suffix} ldq{suffix} vdq{suffix} 1" in deck.splitlines()
        else:
            assert port["v_pw_iso"] == hi
        assert port["vss_q"] == ("vq" if switched else "0")
        if gain or switched:
            for bit in range(3):
                assert port[f"s{bit}"] == (hi if TAGS.index(tag) >> bit & 1 else lo)
        if gain:
            arm = instance[1:]
            assert port[f"vc_{tag}"] == f"pad_{arm}"
            assert port[f"gate_{tag}"] == f"gate_{arm}"
            assert f"Cinj_{arm} injection pad_{arm} 20f" in deck.splitlines()


def test_quiet_bank_moves_only_victim_power_and_keeps_the_matched_layout():
    cells = json.loads((bias.BUILD / "manifest.json").read_text())["cells"]
    shared, quiet = cells[CELL], cells[QUIET]
    for key in ("pairs", "outline_nm", "returns_nm", "feol_fill_keepouts_nm"):
        assert quiet[key] == shared[key]
    pins = shared["pins_nm"].copy()
    pins["vdd_q"] = pins.pop("v_pw_iso")
    assert quiet["pins_nm"] == pins

    # The contact junctions are checked in the fixtures. In the LVS
    # reference only eight feeds and four decoupler plates move to vdd_q.
    original = (bias.BUILD / f"{CELL}.spice").read_text().splitlines()
    expected = []
    moved = {f"Xpad_{tag}" for tag in TAGS} | {f"Xc_vdec_{tag}" for tag in TAGS[4:]}
    for card in original:
        if card.startswith(f".subckt {CELL} "):
            card = card.replace(CELL, QUIET).replace("v_pw_iso", "vdd_q")
        device, _, nets = card.partition(" ")
        if device in moved:
            assert nets.startswith("vdd ")
            card = f"{device} vdd_q {nets[4:]}"
            moved.remove(device)
        expected.append(card)
    assert not moved
    assert (bias.BUILD / f"{QUIET}.spice").read_text().splitlines() == expected


@pytest.mark.parametrize("name", sorted(bench.QUIET_BENCHES))
def test_rejoining_the_supply_reproduces_the_shared_fixture(name):
    def inputs(bench_name):
        path = bench.HERE / bench_name / "testbench"
        manifest = json.loads((path / "tb.json").read_text())
        return manifest, (path / manifest["netlist"]).read_text().splitlines()

    shared, reference = inputs(name.replace("_quiet", "_ac"))
    quiet, cards = inputs(name)
    assert quiet["checks"] == shared["checks"]
    assert quiet["options"] == shared["options"]
    assert shared["measure"].items() <= quiet["measure"].items()

    # Reconnect the victim supply at the bank, downstream of the switching
    # lead. Remove only the dedicated leads. Keep every drive and load.
    header = next(c for c in cards if c.startswith(f".subckt {QUIET} "))
    pins = header.split()[2:]
    joined = []
    for card in cards:
        if card.startswith(("Lddq", "Rddq")):
            continue
        if card.startswith(f".subckt {QUIET} "):
            card = card.replace(" vdd_q ", " v_pw_iso ")
        elif card.startswith("Xvc_"):
            card = card.replace(" vdd_q vdd_q ", " v_pw_iso vdd ")
        elif card.endswith(f" {QUIET}"):
            instance = card.split()
            instance[1 + pins.index("vdd_q")] = instance[1 + pins.index("vdd")]
            card = " ".join(instance)
        else:
            card = card.replace(" vdd_q ", " vdd ")
        joined.append(card.replace(QUIET, CELL))
    assert joined == reference


def test_all_eight_pairs_put_the_calibrator_and_detector_on_the_gate_side():
    assert tuple(p["tag"] for p in bias.layout_pairs(CELL)) == TAGS
    top = subckt_blocks((bias.BUILD / f"{CELL}.spice").read_text())[CELL]
    for tag in TAGS:
        assert f"Xpad_{tag} vdd vc_{tag} vss_q ppolyf_u_1k r_length=16u r_width=2u" in top
        assert f"Xvb_{tag} gate_{tag} v_sub_bias vss_q ppolyf_u_1k r_length=8u r_width=2u" in top
        mim = "cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u"
        assert f"Xcin_{tag} gate_{tag} vc_{tag} {mim}" in top
        assert f"Xccal_{tag} gate_{tag} cmid_{tag} {mim}" in top
        for finger in range(2):
            assert any(
                line.startswith(f"Xmdet_{tag}_f{finger} det_mid_{tag} gate_{tag} ") for line in top
            )


@pytest.mark.parametrize("name", ["bias_ac", "bias_quiet"])
def test_i50_trim_without_shunts_and_with_a_shorted_input(name, tmp_path):
    """Two adjacent codes bracket the target even without numerical shunts.
    Shorting just the I50 capacitor restores the DC path from its pocket.
    """
    if not shutil.which("ngspice"):
        pytest.skip("ngspice unavailable")
    try:
        pdk = find_pdk(ROOT / "sim")
    except (PdkConfigError, PdkNotFound) as exc:
        pytest.skip(str(exc))
    path = tmp_path / "testbench"
    shutil.copytree(bench.HERE / name / "testbench", path)
    netlist = path / f"{name}.spice"
    for short in (False, True):
        if short:
            line = "Xcin_i50 gate_i50 vc_i50 "
            assert netlist.read_text().count(line) == 1
            netlist.write_text(
                netlist.read_text().replace(line, "Rfault gate_i50 vc_i50 1m\n" + line)
            )
        tb = testbench.load(tmp_path)
        tb = replace(
            tb,
            options=tuple(o for o in tb.options if not o.startswith("rshunt=")),
            analyses=("dc Vcode 215 216 1 Vaddress 4 4 1",),
            measure={
                "low": "-i(vbus)[0]",
                "high": "-i(vbus)[1]",
                "delta": "v(xbank.vc_i50)[1]-v(xbank.gate_i50)[1]",
            },
            checks={},
        )
        (corner,) = with_families(resolve_corners(["tt"]), tb.model_families)
        work = tmp_path / ("short" if short else "intact")
        work.mkdir()
        result = runner.run_point(tb, pdk, PvtPoint(corner, 27, 3.3), work, timeout_s=120)
        assert result.status == "ok", result.message
        v = result.measurements
        if short:
            assert min(v["low"], v["high"]) > 1e-3
            assert abs(v["delta"]) < 1e-5
        else:
            assert v["low"] < bias.TARGET_A < v["high"]
            assert v["delta"] > 2.5
            assert v["high"] == pytest.approx(30.354e-6, abs=2e-9)


def read_point(bundle, manifest, *, fine=False):
    deck = (bundle / f"{POINT}.spice").read_bytes()
    report = gzip.decompress((bundle / "klt-sim.report.json.gz").read_bytes())
    execution = json.loads(report)
    (unit,) = execution["units"]
    assert execution["backend"] == "local"
    assert (unit["id"], unit["status"], unit["engine_version"]) == (POINT, "pass", "47")
    assert unit["deck_sha256"] == sha256(deck).hexdigest()
    log = bundle / f"{POINT}.log"
    text = (
        gzip.decompress(log.with_suffix(".log.gz").read_bytes()).decode()
        if fine
        else log.read_text()
    )
    assert pvt_tables.circuit_headers_match(text, manifest["name"], POINT)
    assert not runner.first_fatal_diagnostic(text)
    values = runner.parse_measurements(text)
    assert values.keys() >= manifest["measure"].keys()
    assert all(map(math.isfinite, values.values()))
    return deck.decode(), sha256(report).hexdigest(), values


def nominal(name):
    root = bench.HERE / name
    record = RECORDS[name]
    bundle = root / "corners" / record
    markdown = (root / "records" / f"{record}.md").read_text()
    manifest = json.loads((bundle / "frozen/tb.json").read_text())
    assert manifest["name"] == f"rf_sub_{name}"
    for file in ("tb.json", manifest["netlist"]):
        data = (bundle / "frozen" / file).read_bytes()
        assert data == (root / "testbench" / file).read_bytes()
        assert sha256(data).hexdigest() in markdown
    deck, digest, values = read_point(bundle, manifest)
    assert digest in markdown and "Single-point bring-up" in markdown
    section = QUIET_SECTION if name in bench.QUIET_BENCHES else SECTION
    assert f"({name}/records/{record}.md)" in section
    netlist = (bundle / "frozen" / manifest["netlist"]).read_text()
    assert netlist in deck
    assert (root / "netlist-snapshots" / f"{record}.spice").read_text().endswith(netlist)
    assert not bank_supply_pvt.failed_checks(manifest["checks"], POINT, values)
    assert "**Status**: pass" in markdown
    return manifest, deck, values


@pytest.mark.parametrize("name", ["bias_ac", "bias_quiet"])
def test_nominal_sweep_measures_the_contact_separately_from_the_gate(name, monkeypatch):
    manifest, _, values = nominal(name)
    assert values["samples"] == 8192
    monkeypatch.setattr(pvt, "POINTS", [POINT])
    table = pvt.ROWS[name](manifest, {POINT: (RECORDS[name], values)})
    for tag, row in zip(TAGS, table, strict=True):
        assert row["detector"] == tag and row["reachable"] == "1"
        assert row["code"] == "216" and row["bus_ua"] == "30.354"
        assert row["gate_v"] == "0.696768" and float(row["pad_v"]) > 3.2999
        assert row["sink_na"] == "-17.42" and row["error_na"] == "354.02"
        assert manifest["checks"][f"pad_error_{tag}"] == {"max": 0.01}
        assert manifest["checks"][f"error_a_{tag}"] == {"min": -1e-6, "max": 1e-6}


def transient(name):
    manifest, deck, values = nominal(name)
    bundle = bench.HERE / name / "solver-check" / RECORDS[name]
    refined, _, replay = read_point(bundle, manifest, fine=True)
    assert replay.keys() == values.keys()
    assert deck.count(".options reltol=1e-5\n") == 1
    expected = deck.replace(".options reltol=1e-5\n", ".options reltol=2e-6\n")
    gain = name.startswith("held_gain")
    old, new = ("10p", "5p") if gain else ("5p", "2.5p")
    assert expected.count(f"  tran {old} ") == (1 if gain else 3)
    assert refined == "".join(
        line.replace(old, new) if line.startswith(f"  tran {old} ") else line
        for line in expected.splitlines(keepends=True)
    )
    assert not bank_supply_pvt.failed_checks(manifest["checks"], POINT, replay)
    return manifest, values, replay


@pytest.mark.parametrize("variant", ["ac", "quiet"])
@pytest.mark.parametrize("tag", ["i50", "b50"])
def test_gain_checks_are_on_the_actual_gate_with_both_source_impedances(variant, tag, monkeypatch):
    name = f"held_gain_{variant}_{tag}"
    section = SECTION if variant == "ac" else QUIET_SECTION
    manifest, values, replay = transient(name)
    monkeypatch.setattr(pvt, "POINTS", [POINT])
    table = pvt.ROWS[name](manifest, {POINT: (RECORDS[name], values)})
    assert len(table) == 2 and all(float(row["margin"]) > 0 for row in table)
    for v in (values, replay):
        assert v["code_r50"] == 216 and v["dc_match_a"] <= 1e-9
        for arm in ("stiff", "r50"):
            for freq in (100, 200, 500):
                key = f"{arm}_{freq}"
                assert v[f"contact_min_v_{key}_calon"] > 0
                assert 0 < v[f"gate_pk_v_{key}_tone4"] < v[f"pad_pk_v_{key}_tone4"]
                for k in (3, 4):
                    ratio = f"ratio_{key}_{k}"
                    assert manifest["checks"][ratio] == {"min": 0.9, "max": 1.1}
                    assert v[ratio] == pytest.approx(
                        v[f"gain_{key}_calon"] / v[f"gain_{key}_tone{k}"]
                    )
                    assert v[f"di_a_{key}_tone{k}"] > pvt.I_RES_A
                for k in range(1, 5):
                    di = f"di_a_{key}_tone{k}"
                    assert (abs(values[di]) > pvt.I_RES_A) == (abs(replay[di]) > pvt.I_RES_A)

    for freq in (100, 200, 500):
        key = f"r50_{freq}"
        gate = " / ".join(f"{1e3 * values[f'gate_pk_v_{key}_tone{k}']:.2f}" for k in range(1, 5))
        currents = []
        for k in range(1, 5):
            di = values[f"di_a_{key}_tone{k}"]
            number = f"{1e9 * di:.2f}"
            currents.append(f"**{number}**" if abs(di) <= pvt.I_RES_A else number)
        cal = 1e3 * values[f"gate_pk_v_{key}_calon"]
        assert (
            f"| {tag.upper()} | {freq} | {gate} | {' / '.join(currents)} | {cal:.2f} |" in section
        )
    arms = {row["arm"]: row for row in table}
    ranges = [f"{arms[a]['min_ratio']}–{arms[a]['max_ratio']}" for a in ("r50", "stiff")]
    effect = max(
        abs(values[k] - values[k.replace("stiff", "r50")])
        for k in values
        if k.startswith("ratio_stiff_")
    )
    assert f"| {tag.upper()} | {' | '.join(ranges)} | {effect:.6f} |" in section
    assert f"| {arms['r50']['margin']} |" in section
    worst = max(
        (k for k in values if k.startswith("ratio_")),
        key=lambda k: abs(values[k] - replay[k]),
    )
    assert worst == "ratio_stiff_100_3"
    assert f"{values[worst] - replay[worst]:.5f} for {tag.upper()}" in section


@pytest.mark.parametrize("variant", ["ac", "quiet"])
@pytest.mark.parametrize("tag", ["i50", "b50"])
def test_both_bank_runs_use_the_loaded_dummy_and_time_matched_parked_windows(
    variant, tag, tmp_path, monkeypatch
):
    name = f"bank_supply_{variant}_{tag}"
    section = SECTION if variant == "ac" else QUIET_SECTION
    manifest, values, replay = transient(name)
    analyses = manifest["analyses"]
    body = "v(xbank.xvc_i50.pw)" if tag == "i50" else "v(vq)"
    assert f"let victim_junction = v(xbank.vc_{tag})-{body}" in analyses
    assert f"let victim_gate = v(xbank.gate_{tag})-v(vq)" in analyses
    assert f"let contact = v(xbank.ag_{tag})-v(vs)" in analyses
    assert f"let pair = v(xbank.adrv_{TAGS.index(tag)})-v(vs)" in analyses
    assert "alter vgate = 0" in analyses
    assert manifest["checks"] == json.loads(bank_supply.experiment()["tb.json"])["checks"]
    for step, v in (("5", values), ("2.5", replay)):
        assert v["dummy_load_switched"] == v["contact_switched"] == 1
        for state in ("dummy", "pair"):
            assert (
                f"meas tran ref_{state} avg i(vbus) from=$start_{state} to=$stop_{state}"
                in analyses
            )
            assert v[f"contact_min_{state}_v"] > 0
            assert v[f"victim_gate_{state}_pp_v"] > 0
            assert 31.68 <= v[f"divide_{state}_min"] <= v[f"divide_{state}_max"] <= 32.32
            shift = v[f"bus_{state}_a"] - v[f"ref_{state}_a"]
            assert v[f"shift_{state}_a"] == pytest.approx(shift, abs=1e-13)
            assert bool(v[f"below_res_{state}"]) == (abs(shift) <= pvt.I_RES_A)
        assert v["pair_minus_dummy_a"] == pytest.approx(v["shift_pair_a"] - v["shift_dummy_a"])
        currents = [v["shift_dummy_a"], v["shift_pair_a"], v["pair_minus_dummy_a"]]
        assert all(abs(current) > pvt.I_RES_A for current in currents)
        readings = " | ".join(f"{current * 1e9:+.2f}".replace("-", "−") for current in currents)
        assert (
            f"| {tag.upper()} | {step} | {v['raw_dummy_hz'] * 1e-6:.2f} / "
            f"{v['raw_pair_hz'] * 1e-6:.2f} | {v['contact_min_pair_v']:.3f} | {readings} |"
        ) in section

    # Exercise only the table formatting with this local point. Real campaign
    # ingestion still requires the submitted inputs and batch job provenance.
    record = RECORDS[name]
    tb = testbench.load(bench.HERE / name)
    monkeypatch.setattr(bank_supply_pvt, "units", lambda *_: [(record, POINT, tb, values, "")])
    (tmp_path / "inputs.json").write_text(json.dumps({"bench": name, "records": [record]}))
    (tmp_path / "log-sha256.json").write_text("{}")
    bank_supply_pvt.write(tmp_path)
    output = (tmp_path / f"{name}.csv").read_text()
    assert f"shift_{tag}_na" in output
    assert "victim_pair_junction_min_mv" in output and "victim_pair_gate_pp_mv" in output
    if variant == "quiet":
        assert "victim_rail_pair_pp_mv" in output and "switching_to_quiet_pair_pp_mv" in output
        assert "victim_rail_pair_min_v" in output


@pytest.mark.parametrize("tag", ["b50", "i50"])
def test_separate_supply_reduces_feedthrough_but_increases_switching_rail_swing(tag):
    _, *shared = transient(f"bank_supply_ac_{tag}")
    _, *separate = transient(f"bank_supply_quiet_{tag}")
    for step, old, new in zip(("5", "2.5"), shared, separate, strict=True):
        # All three measurements of the victim path use vss_q as reference.
        assert new["victim_rail_pair_min_v"] > 0
        assert 0 < new["victim_rail_pair_pp_v"] < new["switching_to_quiet_pair_pp_v"]
        assert new["rail_pair_pp_v"] > old["rail_pair_pp_v"]
        assert new["victim_gate_pair_pp_v"] < old["victim_gate_pair_pp_v"]
        for key in ("shift_dummy_a", "shift_pair_a", "pair_minus_dummy_a"):
            assert abs(new[key]) < abs(old[key])
        swings = (
            new["rail_pair_pp_v"],
            new["switching_to_quiet_pair_pp_v"],
            new["victim_rail_pair_pp_v"],
            new["victim_gate_pair_pp_v"],
            old["victim_gate_pair_pp_v"],
        )
        cells = " | ".join(f"{mv * 1e3:.2f}" for mv in swings)
        assert f"| {tag.upper()} | {step} | {cells} |" in QUIET_SECTION


def test_supply_feedthrough_is_compared_with_the_direct_connection():
    """The section must report the switching cost of the AC input, from the records."""
    direct = {
        "b50": ("bank_supply", "20261231-235124-c79df74"),
        "i50": ("bank_supply_i50", "20270101-164701-bbf6e09"),
    }
    for tag, (name, record) in direct.items():
        log = bench.HERE / name / "corners" / record / f"{POINT}.log"
        old = runner.parse_measurements(log.read_text())
        new = nominal(f"bank_supply_ac_{tag}")[2]
        assert f"({name}/records/{record}.md)" in SECTION
        for load, key in (
            ("dummy", "shift_dummy_a"),
            ("pair", "shift_pair_a"),
            ("pair − dummy", "pair_minus_dummy_a"),
        ):
            cells = [f"{1e9 * v[key]:+.2f}".replace("-", "−") for v in (old, new)]
            ratio = new[key] / old[key]
            assert (
                f"| {tag.upper()} | {load} | {cells[0]} | {cells[1]} | {ratio:.0f}× |" in SECTION
            )
        # The cause is the coupling into the gate: the rails are alike.
        assert new["rail_pair_pp_v"] == pytest.approx(old["rail_pair_pp_v"], rel=0.03)


def test_supply_response_moves_only_the_feeds_and_wells():
    files = supply_response.render()
    root = bench.HERE / "supply_response"
    for file, generated in files.items():
        assert (root / "testbench" / file).read_text() == generated
    blocks = subckt_blocks(files["supply_response.spice"])
    for name, block in subckt_blocks((bias.BUILD / f"{CELL}.spice").read_text()).items():
        if name != CELL:
            assert blocks[name] == block
    intact = subckt_blocks(
        "\n".join(bias.bank_circuit(bias.layout_pairs(CELL), cell=CELL))
    )[CELL]
    # Putting both new pins back on VDD gives the drawn bank exactly.
    joined = [
        " ".join("vdd" if f in supply_response.SPLIT_PINS else f for f in card.split())
        for card in blocks[supply_response.SPLIT][1:]
    ]
    assert joined == [" ".join(card.split()) for card in intact[1:]]
    with pytest.raises(ValueError, match="eight pad feeds"):
        supply_response.split_bank([c for c in intact if not c.startswith("Xpad_i50 ")])


def test_supply_response_record_names_the_path():
    root = bench.HERE / "supply_response"
    (markdown,) = (root / "records").glob("*.md")
    bundle = root / "corners" / markdown.stem
    assert f"(supply_response/records/{markdown.name})" in SECTION
    for file in ("tb.json", "supply_response.spice"):
        assert (bundle / "frozen" / file).read_bytes() == (root / "testbench" / file).read_bytes()
    manifest = json.loads((bundle / "frozen/tb.json").read_text())
    log = (bundle / f"{POINT}.log").read_text()
    assert not runner.first_fatal_diagnostic(log)
    values = runner.parse_measurements(log)
    assert values.keys() >= manifest["measure"].keys()
    assert not bank_supply_pvt.failed_checks(manifest["checks"], POINT, values)
    for case, label in {
        "direct_b50": "Direct B50, pockets on VDD",
        "direct_i50": "Direct I50, pockets on the victim return",
        "ac_b50": "AC-coupled B50",
        "ac_b50_feed": "AC-coupled B50, pad feeds on a clean supply",
        "ac_i50": "AC-coupled I50",
        "ac_i50_feed": "AC-coupled I50, pad feeds on a clean supply",
        "ac_i50_wells": "AC-coupled I50, wells on a clean supply",
        "ac_i50_both": "AC-coupled I50, pad feeds and wells on a clean supply",
    }.items():
        assert f"| {label} | {values[f'response_{case}']:.4f} |" in SECTION
