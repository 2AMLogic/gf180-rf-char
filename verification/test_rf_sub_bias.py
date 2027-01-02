# SPDX-License-Identifier: Apache-2.0
"""The tester exercises the same eight branches and well pins that LVS checked."""

import gzip
import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))
from benches.rf_sub import bank_supply, bench, bias, held_gain  # noqa: E402
from harness import report, runner  # noqa: E402

from layout.netlist import subckt_blocks  # noqa: E402

TAGS = ("b50", "b100", "b200", "b500", "i50", "i100", "i200", "i500")
BIAS_ID = "20261230-182246-f18d0a6"
GAIN_ID = "20261230-182241-f18d0a6"
POINT = "tt_27c_3.30v"
#: The isolated-detector gain benches and the pair index each one addresses.
ISOLATED_GAIN = {f"held_gain_{tag}": TAGS.index(tag) for tag in TAGS[4:]}
#: The gain benches of the baseline detectors after B50, likewise. B50's own
#: return-tie bench is `held_gain_return`, at pair 0.
BASELINE_GAIN = {f"held_gain_{tag}": TAGS.index(tag) for tag in TAGS[1:4]}
#: Every gain bench that addresses a pair other than B50.
ADDRESSED_GAIN = {**BASELINE_GAIN, **ISOLATED_GAIN}


@pytest.mark.parametrize(
    ("name", "render"),
    [
        ("bias", bias.render),
        ("bias_return", lambda: bias.render("return")),
        ("held_gain", held_gain.experiment),
        ("held_gain_return", lambda: held_gain.experiment("held_gain_return")),
        *((name, name) for name in ADDRESSED_GAIN),
        ("bank_supply", bank_supply.experiment),
    ],
)
def test_bank_benches_follow_the_verified_cell(name, render):
    files = held_gain.experiment(name) if render == name else render()
    for file, generated in files.items():
        assert (bench.HERE / name / "testbench" / file).read_text() == generated
    deck = files[f"{name}.spice"]
    blocks = subckt_blocks(deck)
    layout = subckt_blocks((bias.BUILD / "rf_sub.spice").read_text())
    expected = layout["rf_sub"][1:-1]
    if name.startswith("held_gain"):
        # Only the two branches on the forced raw-clock node can be omitted.
        expected = [
            line
            for line in expected
            if not line.startswith(("Xaggr_ro ", "Xaggr_div "))
        ]
    cell = blocks["rf_sub"]
    assert cell[1 : 1 + len(expected)] == expected
    for subckt in layout.keys() - {"rf_sub"}:
        assert blocks[subckt] == layout[subckt]
    for tag in TAGS:
        assert f"Dag_{tag} vss ag_{tag} diode_nd2ps_03v3 area=100p pj=40u" in cell
        assert (
            f"Xvb_{tag} vc_{tag} v_sub_bias vss_q ppolyf_u_1k r_length=8u r_width=2u"
            in cell
        )
        if tag.startswith("i"):
            assert f"Xvc_{tag} vc_{tag} v_pw_iso vdd vss_q sub_isolated_contact" in cell
        else:
            assert f"Dvc_{tag} vss_q vc_{tag} diode_nd2ps_03v3 area=100p pj=40u" in cell

    header = cell[0].split()[2:]
    copies = [
        s.split()
        for s in deck.splitlines()
        if s.endswith(" rf_sub") and s.startswith("X")
    ]
    assert len(copies) == (2 if name.startswith("held_gain") else 1)
    for copy in copies:
        pins = dict(zip(header, copy[1:-1], strict=True))
        if name == "bias_return":
            # The return tie goes through the bench's 0 V pocket meter.
            assert pins["v_pw_iso"] == "pocket" and pins["vss_q"] == "0"
            assert deck.count("\nVpocket pocket 0 0\n") == 1
        elif name in ("held_gain_return", *ADDRESSED_GAIN):
            assert pins["v_pw_iso"] == pins["vss_q"] == "0"
            # B50 is pair 0, and the isolated pairs follow the four baselines.
            index = ADDRESSED_GAIN.get(name, 0)
            address = tuple("vdd" if index >> bit & 1 else "0" for bit in (2, 1, 0))
            assert (pins["s2"], pins["s1"], pins["s0"]) == address
        else:
            assert pins["v_pw_iso"] == pins["vdd"]
        if name == "bank_supply":
            assert pins["vss"] == pins["cal_en"] == "vs"
            assert pins["vss_q"] == "vq" and pins["vdd"] == "vd"
            assert pins["meas_en"] == "enable" and pins["ctl_en"] == "control"
        else:
            assert pins["vdd"] == "vdd"
            assert pins["vss"] == pins["vss_q"] == pins["meas_en"] == "0"


def changed(reference: str, variant: str) -> tuple[list[str], list[str]]:
    """The lines only the reference has, and the lines only the variant has."""
    before, after = reference.splitlines(), variant.splitlines()
    return (
        [line for line in before if line not in after],
        [line for line in after if line not in before],
    )


def test_return_tie_bias_bench_changes_only_the_pocket_pin_and_the_shunt():
    reference, variant = bias.render(), bias.render("return")
    assert changed(reference["bias.spice"], variant["bias_return.spice"]) == (
        ["Xbank 0 0 vdd 0 0 s0 s1 s2 vdd vdd bias bus count vdd 0 rf_sub"],
        [
            "Xbank 0 0 pocket 0 0 s0 s1 s2 vdd vdd bias bus count vdd 0 rf_sub",
            "Vpocket pocket 0 0",
        ],
    )
    old, new = (json.loads(files["tb.json"]) for files in (reference, variant))
    assert new["name"] == "rf_sub_bias_return" and new["netlist"] == "bias_return.spice"
    assert new["options"] == [*old["options"], "rshunt=1e+09"]
    assert new["checks"] == old["checks"]
    assert [a.replace(" i(vpocket)", "") for a in new["analyses"]] == old["analyses"]
    extra = new["measure"].keys() - old["measure"].keys()
    assert extra == {f"pocket_a_{tag}" for tag in TAGS}
    assert {k: v for k, v in new["measure"].items() if k not in extra} == old["measure"]
    # The claim names the tie it judges, and the checks judge every detector.
    assert "pockets on the victim return" in new["claim"]
    assert "both isolated wells on VDD" in old["claim"]
    assert all(new["checks"][f"reachable_{tag}"] == {"min": 1} for tag in TAGS)


def test_b50_return_tie_gain_bench_changes_only_the_pocket_pin_and_the_shunt():
    reference = held_gain.experiment()
    variant = held_gain.experiment("held_gain_return")
    arms = "cal 0 0 0 vdd vdd pin_{0} bus_{0} count_{0} vdd 0 raw gate_{0} rf_sub"
    assert changed(reference["held_gain.spice"], variant["held_gain_return.spice"]) == (
        ["Xstiff 0 0 vdd 0 " + arms.format("stiff"), "Xr50 0 0 vdd 0 " + arms.format("r50")],
        ["Xstiff 0 0 0 0 " + arms.format("stiff"), "Xr50 0 0 0 0 " + arms.format("r50")],
    )
    old, new = (json.loads(files["tb.json"]) for files in (reference, variant))
    assert new["name"] == "rf_sub_held_gain_return"
    assert new["options"] == [*old["options"], "rshunt=1e+09"]
    for key in ("analyses", "measure", "checks"):
        assert new[key] == old[key]
    assert "pockets on the victim return" in new["claim"] and "B50" in new["claim"]
    assert "baseline victim" in new["evidence"]["question"]


@pytest.mark.parametrize(("name", "index"), ISOLATED_GAIN.items())
def test_isolated_gain_bench_changes_only_the_victim_the_pocket_pin_and_the_shunt(
    name, index
):
    tag = TAGS[index]
    reference = held_gain.experiment()
    variant = held_gain.experiment(name)
    header = ".subckt rf_sub ctl_en vss_q v_pw_iso meas_en cal_en s0 s1 s2 s6 s7 v_sub_bias sub_det_out sub_div_out vdd vss aggr_raw "
    arms = "pin_{0} bus_{0} count_{0} vdd 0 raw gate_{0} rf_sub"
    s0, s1, s2 = ("vdd" if index >> bit & 1 else "0" for bit in range(3))
    assert changed(reference["held_gain.spice"], variant[f"{name}.spice"]) == (
        [
            header + "vc_b50",
            "Xstiff 0 0 vdd 0 cal 0 0 0 vdd vdd " + arms.format("stiff"),
            "Xr50 0 0 vdd 0 cal 0 0 0 vdd vdd " + arms.format("r50"),
        ],
        [
            header + f"vc_{tag}",
            f"Xstiff 0 0 0 0 cal {s0} {s1} {s2} vdd vdd " + arms.format("stiff"),
            f"Xr50 0 0 0 0 cal {s0} {s1} {s2} vdd vdd " + arms.format("r50"),
        ],
    )
    old, new = (json.loads(files["tb.json"]) for files in (reference, variant))
    assert new["name"] == f"rf_sub_{name}" and new["netlist"] == f"{name}.spice"
    assert new["options"] == [*old["options"], "rshunt=1e+09"]
    assert new["checks"] == old["checks"] and new["measure"] == old["measure"]
    # Its own driver and contact carry the calibrator checks.
    probes = [
        a.replace(f".adrv_{index})", ".adrv_0)").replace(f".ag_{tag})", ".ag_b50)")
        for a in new["analyses"]
    ]
    assert probes == old["analyses"] != new["analyses"]
    cell = subckt_blocks(variant[f"{name}.spice"])["rf_sub"]
    select = " ".join(
        f"s{bit}" if index >> bit & 1 else f"s{bit}_n" for bit in (2, 1, 0)
    )
    assert (
        f"Xsub_pdec_{index} sub_en {select} aggr_pair aggr_pair psel_{index} "
        f"adrv_{index} adrv_{index} vdd vss rf_bank_clk_cell"
    ) in cell
    assert (
        f"Xcac_{tag} ag_{tag} adrv_{index} cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u"
        in cell
    )
    assert f"Xvc_{tag} vc_{tag} v_pw_iso vdd vss_q sub_isolated_contact" in cell
    assert "pockets on the victim return" in new["claim"]
    assert f"the {tag.upper()} calibrator" in new["claim"]
    assert "isolated victim" in new["evidence"]["question"]
    assert f"The same {tag.upper()} detector parked" in new["evidence"]["on_die_reference"]


@pytest.mark.parametrize(("name", "index"), BASELINE_GAIN.items())
def test_baseline_gain_bench_changes_only_the_addressed_victim(name, index):
    """Against B50 with the same tie: the exposed gate, the address and the probes."""
    tag = TAGS[index]
    reference = held_gain.experiment("held_gain_return")
    variant = held_gain.experiment(name)
    header = ".subckt rf_sub ctl_en vss_q v_pw_iso meas_en cal_en s0 s1 s2 s6 s7 v_sub_bias sub_det_out sub_div_out vdd vss aggr_raw "
    arms = "pin_{0} bus_{0} count_{0} vdd 0 raw gate_{0} rf_sub"
    s0, s1, s2 = ("vdd" if index >> bit & 1 else "0" for bit in range(3))
    assert s2 == "0" and (s0, s1) != ("0", "0")
    assert changed(reference["held_gain_return.spice"], variant[f"{name}.spice"]) == (
        [
            header + "vc_b50",
            "Xstiff 0 0 0 0 cal 0 0 0 vdd vdd " + arms.format("stiff"),
            "Xr50 0 0 0 0 cal 0 0 0 vdd vdd " + arms.format("r50"),
        ],
        [
            header + f"vc_{tag}",
            f"Xstiff 0 0 0 0 cal {s0} {s1} {s2} vdd vdd " + arms.format("stiff"),
            f"Xr50 0 0 0 0 cal {s0} {s1} {s2} vdd vdd " + arms.format("r50"),
        ],
    )
    old, new = (json.loads(files["tb.json"]) for files in (reference, variant))
    assert new["name"] == f"rf_sub_{name}" and new["netlist"] == f"{name}.spice"
    # The same tie and shunt, limits and measurements as the B50 bench.
    assert new["options"] == old["options"] and "rshunt=1e+09" in new["options"]
    assert new["checks"] == old["checks"] and new["measure"] == old["measure"]
    # Its own driver and contact carry the calibrator checks.
    probes = [
        a.replace(f".adrv_{index})", ".adrv_0)").replace(f".ag_{tag})", ".ag_b50)")
        for a in new["analyses"]
    ]
    assert probes == old["analyses"] != new["analyses"]
    # Nothing else in the manifest differs but the names.
    renamed = json.loads(
        json.dumps(new)
        .replace(name, "held_gain_return")
        .replace(f".adrv_{index})", ".adrv_0)")
        .replace(f".ag_{tag})", ".ag_b50)")
        .replace(tag.upper(), "B50")
    )
    assert renamed == old
    cell = subckt_blocks(variant[f"{name}.spice"])["rf_sub"]
    select = " ".join(
        f"s{bit}" if index >> bit & 1 else f"s{bit}_n" for bit in (2, 1, 0)
    )
    assert (
        f"Xsub_pdec_{index} sub_en {select} aggr_pair aggr_pair psel_{index} "
        f"adrv_{index} adrv_{index} vdd vss rf_bank_clk_cell"
    ) in cell
    assert (
        f"Xcac_{tag} ag_{tag} adrv_{index} cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u"
        in cell
    )
    # A baseline victim: its contact junction is to the return, with no pocket.
    assert f"Dvc_{tag} vss_q vc_{tag} diode_nd2ps_03v3 area=100p pj=40u" in cell
    assert not [line for line in cell if line.startswith(f"Xvc_{tag} ")]
    assert "pockets on the victim return" in new["claim"]
    assert f"the {tag.upper()} calibrator" in new["claim"]
    assert "baseline victim" in new["evidence"]["question"]
    assert f"The same {tag.upper()} detector parked" in new["evidence"]["on_die_reference"]


def test_the_baseline_pairs_are_one_circuit_at_four_addresses():
    """In the verified cell a baseline pair is the B50 one renamed, decoded at its own address."""
    import re

    cell = subckt_blocks((bias.BUILD / "rf_sub.spice").read_text())["rf_sub"][1:-1]

    def branch(tag, index):
        # Pair 1 must not claim the `_1k` of the resistor model name.
        own = re.compile(rf"_(?:{tag}|{index})(?![0-9a-z])")
        lines = [line for line in cell if own.search(line)]
        renamed = [
            re.sub(
                rf"_{index}(?![0-9a-z])",
                "_N",
                re.sub(rf"_{tag}(?![0-9])", "_PAIR", line),
            )
            for line in lines
        ]
        (decoder,) = (line for line in renamed if line.startswith("Xsub_pdec_N "))
        fields = decoder.split()
        select = " ".join(f"s{b}" if index >> b & 1 else f"s{b}_n" for b in (2, 1, 0))
        assert " ".join(fields[2:5]) == select
        return sorted(
            " ".join([*fields[:2], "ADDRESS", *fields[5:]]) if line is decoder else line
            for line in renamed
        )

    reference = branch("b50", 0)
    # Decoder, calibrator divider, both couplings, bias and detector: an
    # isolated pair without its local decoupling capacitor.
    assert len(reference) == 13
    assert not [line for line in reference if line.startswith("Xc_vdec_")]
    for name, index in BASELINE_GAIN.items():
        assert branch(TAGS[index], index) == reference, name


def test_the_isolated_pairs_are_one_circuit_at_four_addresses():
    """In the verified cell an isolated pair is the I50 one renamed, decoded at its own address."""
    import re

    cell = subckt_blocks((bias.BUILD / "rf_sub.spice").read_text())["rf_sub"][1:-1]

    def branch(tag, index):
        own = re.compile(rf"_(?:{tag}|{index})(?![0-9])")
        lines = [line for line in cell if own.search(line)]
        renamed = [
            re.sub(rf"_{index}(?![0-9])", "_N", re.sub(rf"_{tag}(?![0-9])", "_PAIR", line))
            for line in lines
        ]
        (decoder,) = (line for line in renamed if line.startswith("Xsub_pdec_N "))
        fields = decoder.split()
        select = " ".join(f"s{b}" if index >> b & 1 else f"s{b}_n" for b in (2, 1, 0))
        assert " ".join(fields[2:5]) == select
        return sorted(
            " ".join([*fields[:2], "ADDRESS", *fields[5:]]) if line is decoder else line
            for line in renamed
        )

    reference = branch("i50", 4)
    # Decoder, decoupling, calibrator divider, both couplings, bias and detector.
    assert len(reference) == 14
    for name, index in ISOLATED_GAIN.items():
        assert branch(TAGS[index], index) == reference, name


def test_isolated_gain_benches_differ_only_in_the_addressed_pair():
    """The schematic has no spacing: one isolated bench is another with the address moved."""
    first, *others = ISOLATED_GAIN
    base = held_gain.experiment(first)
    tag, index = TAGS[ISOLATED_GAIN[first]], ISOLATED_GAIN[first]
    for name in others:
        other_tag, other_index = TAGS[ISOLATED_GAIN[name]], ISOLATED_GAIN[name]
        files = held_gain.experiment(name)
        removed, added = changed(base[f"{first}.spice"], files[f"{name}.spice"])
        # The exposed gate in the cell header, and the address of each arm.
        assert len(removed) == len(added) == 3
        assert removed[0].endswith(f" vc_{tag}") and added[0].endswith(f" vc_{other_tag}")
        assert all(line.startswith(("Xstiff ", "Xr50 ")) for line in removed[1:] + added[1:])
        old, new = json.loads(base["tb.json"]), json.loads(files["tb.json"])
        renamed = json.loads(
            json.dumps(new)
            .replace(name, first)
            .replace(f".adrv_{other_index})", f".adrv_{index})")
            .replace(f".ag_{other_tag})", f".ag_{tag})")
            .replace(other_tag.upper(), tag.upper())
        )
        assert renamed == old


def test_isolation_fixture_models_both_wells_and_the_contact():
    schematic = (bench.HERE / "junctions/sub_isolated_contact.spice").read_text()
    cell = subckt_blocks(schematic)["sub_isolated_contact"]
    assert cell[0].split()[2:] == ["vc", "pocket_tie", "dnw_tie", "vss_q"]
    assert "Dvc pw vc diode_nd2ps_03v3 area=100p pj=40u" in cell
    assert "Dpw pw dnw diode_pw2dw area=206.72p pj=57.6u" in cell
    assert "Ddnw vss_q dnw diode_dw2ps area=448.8p pj=84.8u" in cell
    assert "Rpw pocket_tie pw 50 m=1" in cell
    assert "Rdnw dnw_tie dnw 10 m=1" in cell


def test_junction_model_areas_and_perimeters_follow_the_drawn_victims():
    from klayout import db

    from layout.rf_passives.generate import build_rf_sub_cell

    layout = db.Layout()
    layout.dbu = 0.001
    cell, info, _, _ = build_rf_sub_cell(layout)
    netlist = (bench.HERE / "junctions/sub_isolated_contact.spice").read_text()
    for diode, layer in [("Dvc", (22, 0)), ("Dpw", (204, 0)), ("Ddnw", (12, 0))]:
        (card,) = (
            line for line in netlist.splitlines() if line.startswith(diode + " ")
        )
        shapes = db.Region(cell.begin_shapes_rec(layout.layer(*layer)))
        for pair in info["pairs"]:
            if pair["isolated"]:
                x, y = pair["xv_nm"], pair["y_nm"]
                contact = db.Region(db.Box(x - 1, y - 1, x + 1, y + 1))
                well = shapes.interacting(contact)
                area = well.area() * layout.dbu**2
                perimeter = well.perimeter() * layout.dbu
                assert f"area={area:g}p pj={perimeter:g}u" in card


def test_held_bias_gates_each_source_and_each_frequency():
    manifest = json.loads(held_gain.experiment()["tb.json"])
    checks = manifest["checks"]
    for arm in ("stiff", "r50"):
        for freq in (100, 200, 500):
            for tone in (3, 4):
                name = f"ratio_{arm}_{freq}_{tone}"
                assert checks[name] == {"min": 0.9, "max": 1.1}
            assert checks[f"di_a_{arm}_{freq}_caloff"] == {"min": -1e-8, "max": 1e-8}
            assert checks[f"contact_min_v_{arm}_{freq}_calon"]["min"] > 0


@pytest.mark.parametrize(
    ("name", "selection", "supplies", "budget"),
    [
        ("held_gain", "fs:-40", (2.97, 3.30, 3.63), 1100),
        ("held_gain_return", "fs:-40", (2.97, 3.30, 3.63), 1100),
        *((name, "fs:-40", (2.97, 3.30, 3.63), 1100) for name in ADDRESSED_GAIN),
        ("bias", "fs:-40:2.97", (2.97,), 3400),
        *((name, "fs:-40:2.97", (2.97,), 3400) for name in bench.AC_BENCHES),
        *((name, "fs:-40:2.97", (2.97,), 3400) for name in bench.QUIET_BENCHES),
        ("bias_return", "fs:-40:2.97", (2.97,), 3400),
        ("bank_supply", "fs:-40:3.30", (3.30,), 3400),
        ("bank_supply_fine", "fs:-40:3.30", (3.30,), 3400),
        ("bank_handoff", "fs:-40:3.30", (3.30,), 3400),
        ("bank_handoff_fine", "fs:-40:3.30", (3.30,), 3400),
    ],
)
def test_fleet_slice_submits_the_requested_supplies(
    name, selection, supplies, budget, tmp_path, monkeypatch
):
    seen = {}

    def submit(root, units, tb, pdk, timeout):
        seen["points"] = [
            (u.point.corner.name, u.point.temp_c, u.point.vdd) for u in units
        ]
        assert timeout == budget
        assert (
            timeout * len(units) + bench.cli.FLEET_JOB_OVERHEAD_S
            <= bench.cli.FLEET_MAX_JOB_SECONDS
        )
        (root / "jobs" / "sample").mkdir(parents=True)
        return "sample"

    # Use a temporary experiment copy to keep the synthetic receipt isolated.
    shutil.copytree(bench.HERE / name / "testbench", tmp_path / name / "testbench")
    monkeypatch.setattr(bench, "HERE", tmp_path)
    monkeypatch.setattr(bench.kd, "resolve_pdk", lambda: None)
    monkeypatch.setattr(bench.fleet, "portable_deck", lambda *_: "* fixture")
    monkeypatch.setattr(bench.kd, "submit", submit)
    assert bench.main(["submit", name, "--slice", selection]) == 0
    assert seen["points"] == [("fs", -40, v) for v in supplies]
    bad_slice = "fs:31:3.30" if name in bench.SINGLE_SUPPLY_ONLY else "fs:31"
    assert bench.main(["submit", name, "--slice", bad_slice]) == 2


@pytest.mark.parametrize("name", bench.PROCESS_SLICE)
def test_a_whole_process_is_one_packed_job(name, tmp_path, monkeypatch, capsys):
    seen = {}

    def submit(root, units, tb, pdk, timeout, *, max_workers, job_timeout_s):
        seen["root"] = root
        seen["points"] = sorted(
            (u.point.corner.name, u.point.temp_c, u.point.vdd) for u in units
        )
        # Units run max_workers at a time: every wave fits the stated job bound.
        waves = -(-len(units) // max_workers)
        assert waves * timeout + bench.cli.FLEET_JOB_OVERHEAD_S <= job_timeout_s
        assert job_timeout_s <= bench.cli.FLEET_MAX_JOB_SECONDS
        assert timeout >= bench.SLICED_TIMEOUT_S[name]
        (root / "jobs" / "sample").mkdir(parents=True)
        return "sample"

    for bench_name in (name, "bank_supply"):
        shutil.copytree(
            bench.HERE / bench_name / "testbench", tmp_path / bench_name / "testbench"
        )
    monkeypatch.setattr(bench, "HERE", tmp_path)
    monkeypatch.setattr(bench.kd, "resolve_pdk", lambda: None)
    monkeypatch.setattr(bench.fleet, "portable_deck", lambda *_: "* fixture")
    monkeypatch.setattr(bench.kd, "submit", submit)
    assert bench.main(["submit", name, "--slice", "fs"]) == 0
    assert seen["points"] == sorted(
        ("fs", t, v) for t in (-40, 27, 125) for v in (2.97, 3.30, 3.63)
    )
    # Its own directory: a process job never becomes a narrower slice's latest.
    assert seen["root"] == tmp_path / name / "_build" / "fleet" / "fs"
    reason = (seen["root"] / "jobs" / "sample" / bench.SUBSET_REASON).read_text()
    assert "at fs over the three temperatures and supplies" in reason
    assert bench.main(["submit", name, "--slice", "zz"]) == 2
    capsys.readouterr()
    # The main bench keeps its recorded slicing.
    assert bench.main(["submit", "bank_supply", "--slice", "fs"]) == 2
    assert "a whole process is one job only for" in capsys.readouterr().err


def test_a_slice_record_keeps_the_reason_given_at_submit(tmp_path, monkeypatch):
    seen = {}

    def submit(root, units, tb, pdk, timeout):
        seen["job"] = root / "jobs" / "sample"
        seen["job"].mkdir(parents=True)
        return "sample"

    def refuse(tb, points, reason):
        seen["reason"] = reason
        return False

    shutil.copytree(
        bench.HERE / "held_gain" / "testbench", tmp_path / "held_gain" / "testbench"
    )
    monkeypatch.setattr(bench, "HERE", tmp_path)
    monkeypatch.setattr(bench.kd, "resolve_pdk", lambda: None)
    monkeypatch.setattr(bench.fleet, "portable_deck", lambda *_: "* fixture")
    monkeypatch.setattr(bench.kd, "submit", submit)
    monkeypatch.setattr(
        bench.kd,
        "submission",
        lambda root, units, job: (SimpleNamespace(directory=seen["job"]), "sample"),
    )
    args = ["held_gain", "--slice", "fs:-40"]
    assert bench.main(["submit", *args, "--subset-reason", "one cold slice"]) == 0
    # Stop each record at the justification it would publish.
    monkeypatch.setattr(bench.cli, "subset_reason_ok", refuse)
    assert bench.main(["record", *args]) == 2
    assert seen["reason"] == "one cold slice"
    assert bench.main(["record", *args, "--subset-reason", "stated again"]) == 2
    assert seen["reason"] == "stated again"
    # A job that kept none takes the slice's own.
    (seen["job"] / bench.SUBSET_REASON).unlink()
    assert bench.main(["record", *args]) == 2
    assert "at fs, -40 °C over the three supplies" in seen["reason"]


def test_packing_reaches_the_fleet_request(tmp_path, monkeypatch):
    seen = {}

    class Stop(Exception):
        pass

    def write_run(units, directory, **options):
        seen.update(options)
        raise Stop

    monkeypatch.setattr(bench.kd.fleet, "write_run", write_run)
    with pytest.raises(Stop):
        bench.kd.submit(tmp_path, [], None, None, 1500.0)
    assert seen == {"pdk": None, "timeout_s": 1500.0}
    with pytest.raises(Stop):
        bench.kd.submit(
            tmp_path, [], None, None, 1500.0, max_workers=8, job_timeout_s=3400.0
        )
    assert seen == {
        "pdk": None,
        "timeout_s": 1500.0,
        "max_workers": 8,
        "job_timeout_s": 3400.0,
    }


@pytest.mark.parametrize("name", bench.SINGLE_SUPPLY_ONLY)
@pytest.mark.parametrize("action", ["submit", "status", "attach", "record"])
def test_fine_fleet_actions_require_a_supply(action, name, monkeypatch, capsys):
    def unexpected_plan(*_):
        pytest.fail("a fine slice without a supply must stop before planning")

    monkeypatch.setattr(bench, "plan", unexpected_plan)
    with pytest.raises(SystemExit) as exc:
        bench.main([action, name, "--slice", "ss:-40"])
    assert exc.value.code == 2
    assert "require --slice PROCESS:TEMP:VDD" in capsys.readouterr().err


def archived_point(directory, *, compressed=False):
    deck = (directory / f"{POINT}.spice").read_bytes()
    report = json.loads(
        gzip.decompress((directory / "klt-sim.report.json.gz").read_bytes())
    )
    (entry,) = report["units"]
    assert report["backend"] == "local" and entry["status"] == "pass"
    assert entry["id"] == POINT and entry["engine_version"] == "47"
    assert entry["deck_sha256"] == sha256(deck).hexdigest()
    if compressed:
        log = gzip.decompress((directory / f"{POINT}.log.gz").read_bytes()).decode()
    else:
        log = (directory / f"{POINT}.log").read_text()
    return deck.decode(), runner.parse_measurements(log)


@pytest.mark.parametrize(
    ("name", "record_id"), [("bias", BIAS_ID), ("held_gain", GAIN_ID)]
)
def test_nominal_record_reproduces_its_electrical_verdict(name, record_id):
    root = bench.HERE / name
    archive = root / "corners" / record_id
    _, values = archived_point(archive)
    record = (root / "records" / f"{record_id}.md").read_text()
    for file in ("tb.json", f"{name}.spice"):
        assert sha256((archive / "frozen" / file).read_bytes()).hexdigest() in record
    manifest = json.loads((archive / "frozen/tb.json").read_text())
    assert values.keys() >= manifest["measure"].keys()
    failed = {
        key
        for key, limits in manifest["checks"].items()
        if not limits.get("min", -float("inf"))
        <= values[key]
        <= limits.get("max", float("inf"))
    }
    if name == "bias":
        assert failed == {f"reachable_{tag}" for tag in TAGS if tag.startswith("i")}
        assert "**Status**: fail" in record
    else:
        assert not failed and "**Status**: pass" in record


def test_isolated_bracket_control_changes_only_the_pocket_connection():
    controls = bench.HERE / "bias" / "controls" / BIAS_ID
    vdd, high = archived_point(controls / "pocket-vdd", compressed=True)
    gnd, low = archived_point(controls / "pocket-return", compressed=True)
    assert vdd.replace("Xbank 0 0 vdd 0 0 s0", "Xbank 0 0 0 0 0 s0") == gnd != vdd
    assert "dc Vcode 215 216 1 Vaddress 4 4 1" in vdd
    assert low["bus_a_215"] < bias.TARGET_A < low["bus_a_216"]
    for code in (215, 216):
        assert high[f"bus_a_{code}"] > 1.68e-3
        assert high[f"sink_a_{code}"] > 1.63e-3
        assert abs(low[f"sink_a_{code}"]) < 1e-9


def test_shunt_control_measures_what_the_numerical_shunt_adds():
    record_id = "20270101-134518-782cb5e"
    root = bench.HERE / "bias_return"
    controls = root / "controls" / record_id
    shunted, with_shunt = archived_point(controls / "shunt", compressed=True)
    plain, without = archived_point(controls / "no-shunt", compressed=True)
    assert changed(plain, shunted) == (
        ["* rf_sub_bias_return_no_shunt @ tt_27c_3.30v -- GENERATED by sim/harness, do not edit"],
        [
            "* rf_sub_bias_return_shunt @ tt_27c_3.30v -- GENERATED by sim/harness, do not edit",
            ".options rshunt=1e+09",
        ],
    )
    for control in bias.CONTROLS:
        files = bias.shunt_control(control)
        assert (controls / control / "tb.json").read_text() == files["tb.json"]
        assert files["bias_return.spice"] in (shunted if control == "shunt" else plain)
    # The control bank is the recorded one with the pocket pin tied directly.
    frozen = (root / "corners" / record_id / "frozen/bias_return.spice").read_text()
    assert changed(frozen, bias.shunt_control("shunt")["bias_return.spice"]) == (
        [
            "Xbank 0 0 pocket 0 0 s0 s1 s2 vdd vdd bias bus count vdd 0 rf_sub",
            "Vpocket pocket 0 0",
        ],
        ["Xbank 0 0 0 0 0 s0 s1 s2 vdd vdd bias bus count vdd 0 rf_sub"],
    )
    assert "dc Vcode 215 217 1 Vaddress 0 4 4" in shunted
    for values in (with_shunt, without):
        assert values["samples"] == 6
        for tag, address in bias.CONTROL_DETECTORS:
            assert values[f"code_{tag}"] == 216 and values[f"address_{tag}"] == address
        assert values["bus_a_b50"] == values["bus_a_i50"]
    added = with_shunt["bus_a_i50"] - without["bus_a_i50"]
    assert abs(without["sink_a_i50"]) < 1e-11
    # The figures the recorded manifest quotes for the shunt.
    notes = " ".join(json.loads((root / "testbench/tb.json").read_text())["evidence"]["notes"])
    assert f"the shunts add {1e9 * added:.2f} nA to the bus current" in notes
    assert f"make the tester source {-1e9 * with_shunt['sink_a_i50']:.1f} nA" in notes
    # The recorded sweep holds the same code at that current.
    point = runner.parse_measurements(
        (root / "corners" / record_id / f"{POINT}.log").read_text()
    )
    for tag in TAGS:
        assert point[f"code_{tag}"] == 216
        assert point[f"bus_a_{tag}"] == pytest.approx(with_shunt["bus_a_i50"], rel=1e-6)
        assert point[f"sink_a_{tag}"] == pytest.approx(with_shunt["sink_a_i50"], rel=1e-4)


def test_solver_replay_preserves_gain_and_current_resolution_verdicts():
    root = bench.HERE / "held_gain"
    main, nominal = archived_point(root / "corners" / GAIN_ID)
    fine, replay = archived_point(root / "solver-check" / GAIN_ID, compressed=True)
    # Supply, PDK, bank, bias trim circuitry and loads precede the first tone.
    expected = main.split("Vtone_100_tone1 ", 1)[0].replace(
        "reltol=1e-5", "reltol=2e-6"
    )
    assert fine.split("Vtone_100_tone1 ", 1)[0] == expected
    assert "tran 5p 1140n 0 5p" in fine and "from=100n to=120n" in fine
    assert replay.keys() == nominal.keys()
    for arm in held_gain.ARMS:
        for freq in (100, 200, 500):
            for tone in (3, 4):
                ratio = replay[f"ratio_{arm}_{freq}_{tone}"]
                cal = replay[f"gain_{arm}_{freq}_calon"]
                transfer = replay[f"gain_{arm}_{freq}_tone{tone}"]
                assert ratio == pytest.approx(cal / transfer, rel=1e-9)
                assert 0.9 <= ratio <= 1.1
    for key in nominal:
        if key.startswith("di_a_"):
            assert (abs(replay[key]) <= 1e-8) == (abs(nominal[key]) <= 1e-8)


def test_switching_bank_record_and_controls_reproduce_the_readout():
    root = bench.HERE / "bank_supply"
    record_id = "20261231-053822-2963a70"
    archive = root / "corners" / record_id
    record = (root / "records" / f"{record_id}.md").read_text()
    assert "**Status**: fail" in record
    assert "20261231-051332-45fe228" in record
    for file in ("tb.json", "bank_supply.spice"):
        assert sha256((archive / "frozen" / file).read_bytes()).hexdigest() in record
    measurements = {
        "nominal": runner.parse_measurements((archive / f"{POINT}.log").read_text())
    }
    manifests = {"nominal": json.loads((archive / "frozen/tb.json").read_text())}
    for variant in ("fine", "clamped", "stages"):
        directory = root / "controls" / record_id / variant
        _, measurements[variant] = archived_point(directory, compressed=True)
        manifests[variant] = json.loads((directory / "tb.json").read_text())

    count_errors = {"divide_dummy", "divide_pair"}
    stage_errors = {
        f"divide_d{i}_{state}" for i in range(1, 5) for state in ("dummy", "pair")
    }
    expected = {
        "nominal": count_errors,
        "fine": count_errors,
        "clamped": count_errors | {"selected_min_frac", "selected_pair_frac"},
        "stages": count_errors | stage_errors,
    }
    point = bench.PvtPoint(bench.resolve_corners(["tt"])[0], 27, 3.3)
    for variant, values in measurements.items():
        manifest = manifests[variant]
        assert values.keys() >= manifest["measure"].keys()
        result = runner.PointResult(point, "ok", values)
        failures = report.evaluate_checks(manifest["checks"], [result], {})
        failed = {check["measurement"] for check in failures}
        assert failed == expected[variant]
        assert values["low_a"] < bias.TARGET_A < values["high_a"]
        assert values["held_code"] == values["low_code"] == 189
        for state in ("dummy", "pair"):
            shift = values[f"bus_{state}_a"] - values["parked_a"]
            assert values[f"shift_{state}_a"] == pytest.approx(shift, abs=1e-12)
            assert values[f"below_res_{state}"] == (abs(shift) <= 1e-8)
            assert values[f"contact_min_{state}_v"] > 0
        assert values["pair_minus_dummy_a"] == pytest.approx(
            values["bus_pair_a"] - values["bus_dummy_a"], abs=1e-12
        )

    for state in ("dummy", "pair"):
        key = f"shift_{state}_a"
        assert abs(measurements["clamped"][key]) < 1e-8 < measurements["nominal"][key]
        assert abs(measurements["fine"][key] - measurements["nominal"][key]) < 1e-8
        ratios = [measurements["stages"][f"divide_d{i}_{state}"] for i in range(1, 5)]
        assert ratios == pytest.approx([1, 2, 4, 8], rel=0.01)
        assert measurements["stages"][f"divide_{state}"] == pytest.approx(16, rel=0.01)


@pytest.mark.parametrize(
    ("variant", "divisor", "expected_failures"),
    [
        ("nominal", 32, set()),
        ("fine", 32, set()),
        ("finer", 32, set()),
        ("clamped", 32, {"selected_min_frac", "selected_pair_frac"}),
        ("shared-clock", 16, {
            "selected_min_frac", "divide_dummy_min", "divide_dummy_max",
            "divide_pair_min", "divide_pair_max",
        }),
    ],
)
def test_buffered_divider_and_controls(variant, divisor, expected_failures):
    root = bench.HERE / "bank_supply"
    record_id = "20261231-190641-ee7d051"
    nominal = root / "corners" / record_id
    record = (root / "records" / f"{record_id}.md").read_text()
    assert "**Status**: pass" in record and "20261231-184845-ad19be4" in record
    fragment = (nominal / "frozen/bank_supply.spice").read_text()
    manifest_file = nominal / "frozen/tb.json"
    assert sha256(fragment.encode()).hexdigest() in record
    assert sha256(manifest_file.read_bytes()).hexdigest() in record
    manifest = json.loads(manifest_file.read_text())
    if variant == "nominal":
        values = runner.parse_measurements((nominal / f"{POINT}.log").read_text())
    else:
        directory = root / "controls" / record_id / variant
        deck, values = archived_point(directory, compressed=True)
        control = json.loads((directory / "tb.json").read_text())
        assert manifest["checks"].items() <= control["checks"].items()
        if variant == "shared-clock":
            assert "Xaggr_div div_clk " in fragment
            fragment = fragment.replace("Xaggr_div div_clk ", "Xaggr_div aggr_raw ")
            assert control["analyses"] == manifest["analyses"]
        if variant == "finer":
            fine, previous = archived_point(directory.parent / "fine", compressed=True)
            assert deck == fine.replace("2.5p", "1.25p").replace("reltol=2e-6", "reltol=1e-6")
            for state in ("dummy", "pair"):
                shift = f"shift_{state}_a"
                assert abs(values[shift] - previous[shift]) < 1e-8 < values[shift]
        assert fragment in deck
        manifest = control

    point = bench.PvtPoint(bench.resolve_corners(["tt"])[0], 27, 3.3)
    result = runner.PointResult(point, "ok", values)
    failures = report.evaluate_checks(manifest["checks"], [result], {})
    assert {failure["measurement"] for failure in failures} == expected_failures
    assert values.keys() >= manifest["measure"].keys()
    for state in ("dummy", "pair"):
        assert 100e6 <= values[f"raw_{state}_hz"] <= 500e6
        assert values[f"divide_{state}_min"] == pytest.approx(divisor, rel=0.01)
        assert values[f"divide_{state}_max"] == pytest.approx(divisor, rel=0.01)
        shift = values[f"bus_{state}_a"] - values[f"ref_{state}_a"]
        assert values[f"shift_{state}_a"] == pytest.approx(shift, abs=1e-12)
        assert values[f"below_res_{state}"] == (abs(shift) <= 1e-8)
