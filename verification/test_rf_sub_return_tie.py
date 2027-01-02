# SPDX-License-Identifier: Apache-2.0
"""The return-tie campaign rebuilds from its pinned logs, and the README states what it shows."""

import csv
import gzip
import json
import sys
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))
from benches import pvt_tables  # noqa: E402
from benches.rf_sub import pvt  # noqa: E402
from harness.runner import parse_measurements  # noqa: E402

BENCH_DIR = ROOT / "sim/benches/rf_sub"
CAMPAIGN = BENCH_DIR / "pvt/20270101-782cb5e-return"
README = (BENCH_DIR / "README.md").read_text()
SECTION = README.split("## Isolated pockets on the victim return", 1)[1].split(
    "\n## Solver settings", 1
)[0]
VDD_NOMINAL = "20270101-141108-69db6a0"
CONTROLS = BENCH_DIR / "bias_return/controls/20270101-134518-782cb5e"
GAIN = ("held_gain_return", "held_gain_i50")
FREQS = (100, 200, 500)


def span(values, digits, unit=""):
    return f"{min(values):.{digits}f}–{max(values):.{digits}f}{unit}"


@pytest.fixture(scope="module")
def campaign():
    records, digests = pvt_tables.load_inputs(CAMPAIGN)
    return records, digests, pvt.tabulate(records, digests)


def logs(bench, records):
    """Measurements of every recorded point of one bench, by point."""
    found = {}
    for record in records[bench]:
        for log in sorted((BENCH_DIR / bench / "corners" / record).glob("*.log")):
            values = parse_measurements(log.read_text())
            if "code_r50" in values or "samples" in values:
                assert log.stem not in found
                found[log.stem] = values
    assert sorted(found) == sorted(pvt.POINTS)
    return found


def test_tables_rebuild_from_the_pinned_logs(campaign):
    records, digests, tables = campaign
    assert set(tables) == {"bias_return", *GAIN}
    for name, rows in tables.items():
        with (CAMPAIGN / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == rows
        # Five process jobs, and every retained log of them is pinned.
        assert len(records[name]) == 5
        retained = {
            log.relative_to(BENCH_DIR).as_posix()
            for record in records[name]
            for log in (BENCH_DIR / name / "corners" / record).glob("*.log")
        }
        assert retained == {path for path in digests if path.startswith(name + "/")}
        assert len(retained) == len(pvt.POINTS)
    assert len(tables["bias_return"]) == len(pvt.POINTS) * len(pvt.TAGS)
    for name in GAIN:
        assert len(tables[name]) == len(pvt.POINTS) * len(pvt.ARMS)


def test_a_campaign_names_known_benches_and_tabulated_gaps(campaign):
    records, digests, _ = campaign
    with pytest.raises(ValueError, match="SHA-256"):
        pvt.tabulate(records, {})
    with pytest.raises(ValueError, match="unknown \\['bank_supply'\\]"):
        pvt.tabulate({**records, "bank_supply": []}, digests)
    with pytest.raises(ValueError, match="campaign must name benches"):
        pvt.tabulate({}, digests)
    # A gain table has no row for a point that no record completed.
    gap = {"unfinished": {"held_gain_i50": ["tt_27c_3.30v"]}}
    with pytest.raises(ValueError, match="not tabulated for \\['held_gain_i50'\\]"):
        pvt.tabulate({**records, **gap}, digests)
    # A bias point that did complete cannot be declared unfinished.
    gap = {"unfinished": {"bias_return": ["tt_27c_3.30v"]}}
    with pytest.raises(ValueError, match="declared unfinished"):
        pvt.tabulate({**records, **gap}, digests)


@pytest.mark.parametrize("misplaced", [False, True], ids=["absolute-path", "misplaced-bundle"])
@pytest.mark.parametrize(
    ("listed", "actual"),
    [("held_gain_i50", "held_gain_return"), ("held_gain_return", "held_gain_i50")],
)
def test_a_table_refuses_the_bundles_of_another_bench(
    campaign, tmp_path, listed, actual, misplaced
):
    """The two gain benches share every measurement name, so nothing else would notice."""
    records, digests, _ = campaign
    sources = [BENCH_DIR / actual / "corners" / record for record in records[actual]]
    if misplaced:
        # The other bench's bundles under this bench's name, with valid digests.
        corners = tmp_path / listed / "corners"
        corners.mkdir(parents=True)
        for source in sources:
            (corners / source.name).symlink_to(source)
        digests = {
            path.replace(f"{actual}/", f"{listed}/", 1): digest
            for path, digest in digests.items()
            if path.startswith(f"{actual}/")
        }
        swapped, root = {listed: records[actual]}, tmp_path
    else:
        swapped, root = {listed: [str(source) for source in sources]}, BENCH_DIR
    with pytest.raises(ValueError, match=f"{listed}/.*frozen testbench is rf_sub_{actual}$"):
        pvt.tabulate(swapped, digests, root)


@pytest.mark.parametrize(
    ("name", "value", "detectors"),
    [
        # A running aggressor or a short sweep spoils all eight baselines.
        ("ro_en_max_frac", "5.000000000e-01", pvt.TAGS),
        ("samples", "8.191000000e+03", pvt.TAGS),
        ("reachable_i50", "0.000000000e+00", ("i50",)),
        ("select_error_b500", "5.000000000e-01", ("b500",)),
    ],
)
def test_a_sweep_wide_failure_reaches_every_detector_row(
    campaign, tmp_path, name, value, detectors
):
    records, digests, tables = campaign
    point, record = "tt_27c_3.30v", "20270101-134518-782cb5e"
    corners = tmp_path / "bias_return/corners"
    corners.mkdir(parents=True)
    for other in records["bias_return"]:
        source = BENCH_DIR / "bias_return/corners" / other
        if other != record:
            (corners / other).symlink_to(source)
            continue
        (corners / other).mkdir()
        for path in source.iterdir():
            if path.name != f"{point}.log":
                (corners / other / path.name).symlink_to(path)
    log = BENCH_DIR / f"bias_return/corners/{record}/{point}.log"
    lines = log.read_text().splitlines(keepends=True)
    (at,) = [i for i, line in enumerate(lines) if line.startswith(f"m_{name} = ")]
    lines[at] = f"m_{name} = {value}\n"
    altered = "".join(lines).encode()
    (corners / record / log.name).write_bytes(altered)
    pins = {**digests, log.relative_to(BENCH_DIR).as_posix(): sha256(altered).hexdigest()}
    rows = pvt.tabulate({"bias_return": records["bias_return"]}, pins, tmp_path)["bias_return"]
    for row, recorded in zip(rows, tables["bias_return"], strict=True):
        hit = row["point"] == point and row["detector"] in detectors
        assert row["failed_checks"] == (name if hit else "")
        assert hit or row == recorded


def test_every_detector_reaches_the_target_with_the_return_tie(campaign):
    records, _, tables = campaign
    rows = tables["bias_return"]
    assert all(row["reachable"] == "1" and not row["failed_checks"] for row in rows)
    for record in records["bias_return"]:
        text = (BENCH_DIR / "bias_return/records" / f"{record}.md").read_text()
        assert "**Status**: pass" in text
        assert ("(dirty)" in text) == (record == "20270101-134518-782cb5e")
    assert "All five records **pass**" in SECTION
    # The eight detectors agree at every point.
    by_point = {}
    for row in rows:
        by_point.setdefault(row["point"], set()).add((row["code"], row["bus_ua"]))
    assert all(len(held) == 1 for held in by_point.values())
    codes = [int(row["code"]) for row in rows]
    low = min(rows, key=lambda row: int(row["code"]))
    high = max(rows, key=lambda row: int(row["code"]))
    assert (low["point"], high["point"]) == ("ff_125c_3.63v", "ss_-40c_2.97v")
    assert f"| Held code of 1023 | 97–282 | {min(codes)}–{max(codes)} |" in SECTION
    assert f"The held code spans {min(codes)}–{max(codes)}, from `ff`" in SECTION
    bus = [float(row["bus_ua"]) for row in rows]
    assert f"| {span(bus, 2, ' µA')} |" in SECTION
    points = logs("bias_return", records)
    sourced = [-1e9 * v[f"sink_a_{tag}"] for v in points.values() for tag in pvt.TAGS]
    assert min(sourced) > 0
    assert f"sources {span(sourced, 1, ' nA')} |" in SECTION
    assert f"The {span(sourced, 1, ' nA')} the tester sources\n" in SECTION
    pocket = [float(row["pocket_na"]) for row in rows]
    assert f"| {span(pocket, 3, ' nA')} |" in SECTION
    worst = max(rows, key=lambda row: float(row["pocket_na"]))
    assert worst["point"] == "ff_125c_3.63v"
    # Bus current with every detector off, from the logs.
    off = [1e9 * v[f"min_a_{tag}"] for v in points.values() for tag in pvt.TAGS]
    assert f"| Isolated bus current at code 0 | 1.07–2.34 mA | {span(off, 1, ' nA')} |" in SECTION
    step = points["tt_27c_3.30v"]
    assert step["code_i50"] == 216
    assert f"216, {1e6 * step['bus_a_i50']:.3f} µA" in SECTION
    assert f"| {step['gate_v_i50']:.3f} V |" in SECTION


def test_vdd_tie_still_fails_on_the_delivered_cell():
    bias = BENCH_DIR / "bias"
    record = (bias / "records" / f"{VDD_NOMINAL}.md").read_text()
    assert "**Status**: fail" in record and "klt-sim-02f3bd3ed97a" in record
    new = parse_measurements(
        (bias / "corners" / VDD_NOMINAL / "tt_27c_3.30v.log").read_text()
    )
    old = parse_measurements(
        (bias / "corners/20261230-182246-f18d0a6/tt_27c_3.30v.log").read_text()
    )
    # The bank of this record has the buffered divider, and the earlier one not.
    frozen = (bias / "corners" / VDD_NOMINAL / "frozen/bias.spice").read_text()
    assert frozen == (bias / "testbench/bias.spice").read_text()
    assert frozen != (bias / "corners/20261230-182246-f18d0a6/frozen/bias.spice").read_text()
    for tag in pvt.TAGS:
        isolated = tag.startswith("i")
        assert new[f"reachable_{tag}"] == (0 if isolated else 1)
        for name in ("code", "bus_a", "sink_a", "gate_v"):
            key = f"{name}_{tag}"
            assert new[key] == pytest.approx(old[key], rel=1e-6)
    assert f"| 189, {1e6 * new['bus_a_b50']:.3f} µA |" in SECTION
    assert f"| 0, {1e6 * new['bus_a_i50']:,.3f} µA |" in SECTION
    assert f"| {new['gate_v_i50']:.3f} V |" in SECTION
    assert f"| sinks {1e3 * new['sink_a_b50']:.3f} mA |" in SECTION


def checked_ratios(values, point):
    return {
        (arm, freq, k): values[point][f"ratio_{arm}_{freq}_{k}"]
        for arm in pvt.ARMS
        for freq in FREQS
        for k in pvt.CHECKED
    }


def test_gain_fails_at_the_same_cold_points_at_the_recorded_settings(campaign):
    records, _, tables = campaign
    with (BENCH_DIR / "pvt/20261230-fcb6db6/held_gain.csv").open(newline="") as handle:
        matrices = {"held_gain": list(csv.DictReader(handle))}
    matrices.update({name: tables[name] for name in GAIN})
    labels = {
        "held_gain": "| B50, `held_gain` | VDD |",
        "held_gain_return": "| B50, `held_gain_return` | victim return |",
        "held_gain_i50": "| I50, `held_gain_i50` | victim return |",
    }
    cold = None
    for name, rows in matrices.items():
        failed = [row for row in rows if row["failed_checks"]]
        points = {row["point"] for row in failed}
        cold = cold or points
        assert points == cold and len(points) == 11
        assert all("_-40c_" in point for point in points)
        assert {row["failed_checks"] for row in failed} == {
            "ratio_r50_500_4",
            "ratio_stiff_500_4",
        }
        arms = [sum(row["arm"] == arm for row in failed) for arm in ("r50", "stiff")]
        worst = max(rows, key=lambda row: float(row["max_ratio"]))
        assert (worst["point"], worst["arm"]) == ("fs_-40c_2.97v", "r50")
        warm = [row for row in rows if "_-40c_" not in row["point"]]
        tight = min(warm, key=lambda row: float(row["margin"]))
        assert tight["point"] == "fs_27c_2.97v"
        assert (
            f"{labels[name]} 11 | {arms[0]} / {arms[1]} | {worst['max_ratio']} "
            f"| {float(tight['margin']):.3f} |"
        ) in SECTION
    assert "at 11 of the\n15 points at −40 °C" in SECTION
    assert "Those counts\nare at the recorded solver settings." in SECTION
    spared = sorted(
        float(row["margin"])
        for row in matrices["held_gain_i50"]
        if row["point"] in cold and not row["failed_checks"]
    )
    assert f"inside the limit, by {spared[0]:.4f}\n  and {spared[1]:.4f}." in SECTION
    assert len(spared) == 2
    for name in GAIN:
        for record in records[name]:
            text = (BENCH_DIR / name / "records" / f"{record}.md").read_text()
            assert "**Status**: fail" in text and "(dirty)" not in text
    assert "All ten records **fail**" in SECTION

    values = {name: logs(name, records) for name in GAIN}
    earlier = json.loads((BENCH_DIR / "pvt/20261230-fcb6db6/inputs.json").read_text())
    values["held_gain"] = logs("held_gain", earlier)
    # What the tie moves on B50, and what the isolated detector adds to it.
    def apart(one, other):
        return max(
            abs(ratio - checked_ratios(values[other], point)[key])
            for point in pvt.POINTS
            for key, ratio in checked_ratios(values[one], point).items()
        )

    tie = apart("held_gain_return", "held_gain")
    assert f"B50 ratio moves by at most {tie:.4f}" in SECTION
    isolated = apart("held_gain_i50", "held_gain_return")
    assert f"any checked I50 ratio is within {isolated:.4f} of the B50 one" in SECTION
    for point in pvt.POINTS:
        assert (
            values["held_gain_i50"][point]["code_r50"]
            == values["held_gain_return"][point]["code_r50"]
        )
    for freq in FREQS:
        cells = []
        for name in GAIN:
            cold, warm = [], []
            for point in pvt.POINTS:
                ratios = [
                    ratio
                    for key, ratio in checked_ratios(values[name], point).items()
                    if key[1] == freq
                ]
                (cold if "_-40c_" in point else warm).extend(ratios)
            top = f"**{max(cold):.3f}**" if max(cold) > 1.1 else f"{max(cold):.3f}"
            cells += [f"{min(cold):.3f}–{top}", span(warm, 3)]
        assert f"| {freq} MHz | {' | '.join(cells)} |" in SECTION
    arms = max(
        abs(v[f"ratio_r50_{f}_{k}"] - v[f"ratio_stiff_{f}_{k}"])
        for name in GAIN
        for v in values[name].values()
        for f in FREQS
        for k in pvt.CHECKED
    )
    assert f"differ by at most {arms:.4f} in any checked\n  ratio" in SECTION
    match = max(v["dc_match_a"] for name in GAIN for v in values[name].values())
    assert f"agree within {1e9 * match:.2f} nA" in SECTION
    error = max(
        abs(v[f"bias_error_a_{arm}"])
        for name in GAIN
        for v in values[name].values()
        for arm in pvt.ARMS
    )
    assert f"stay within {1e6 * error:.2f} µA\n  of 30 µA" in SECTION
    i50 = values["held_gain_i50"].values()
    for tone, label in ((1, "Smallest"), (2, "Second")):
        cells, counts = [], []
        for freq in FREQS:
            gate = [1e3 * v[f"gate_pk_v_r50_{freq}_tone{tone}"] for v in i50]
            cells.append(span(gate, 2))
            counts.append(
                sum(abs(v[f"di_a_r50_{freq}_tone{tone}"]) <= pvt.I_RES_A for v in i50)
            )
        row = f"| {label} | {' | '.join(cells)} | {' / '.join(map(str, counts))} |"
        assert row in SECTION
    cal = [1e3 * v[f"gate_pk_v_r50_{freq}_calon"] for v in i50 for freq in FREQS]
    assert f"calibrator reaches {min(cal):.0f}–{max(cal):.0f} mV at the gate" in SECTION


def test_finer_replay_moves_the_limiting_i50_ratio_across_the_limit(campaign):
    records, _, tables = campaign
    record, point = "20270101-140155-5eeded9", "tt_-40c_3.63v"
    assert record in records["held_gain_i50"]
    bundle = BENCH_DIR / "held_gain_i50/corners" / record
    archive = BENCH_DIR / "held_gain_i50/solver-check" / record
    # The replay is the recorded deck with the step and the tolerance refined.
    deck = (bundle / f"{point}.spice").read_text()
    for coarse, fine in (
        (".options reltol=1e-5\n", ".options reltol=2e-6\n"),
        ("  tran 10p 760n 0 10p\n", "  tran 5p 760n 0 5p\n"),
    ):
        assert deck.count(coarse) == 1
        deck = deck.replace(coarse, fine)
    replay_deck = (archive / f"{point}.spice").read_bytes()
    assert replay_deck.decode() == deck
    report = json.loads(gzip.decompress((archive / "klt-sim.report.json.gz").read_bytes()))
    (unit,) = report["units"]
    assert (unit["id"], unit["status"], unit["engine_version"]) == (point, "pass", "47")
    assert report["backend"] == "batch"
    assert unit["deck_sha256"] == sha256(replay_deck).hexdigest()

    manifest = json.loads((bundle / "frozen/tb.json").read_text())
    coarse = parse_measurements((bundle / f"{point}.log").read_text())
    log = gzip.decompress((archive / f"{point}.log.gz").read_bytes()).decode()
    assert pvt_tables.circuit_headers_match(log, manifest["name"], point)
    fine = parse_measurements(log)
    assert fine.keys() == coarse.keys() >= manifest["measure"].keys()
    # The only failing check of the recorded run is on the other side here.
    limiting = "ratio_r50_500_4"
    assert pvt.failed_checks(manifest, coarse) == [limiting]
    assert pvt.failed_checks(manifest, fine) == []
    assert fine[limiting] < manifest["checks"][limiting]["max"] == 1.1 < coarse[limiting]
    shift = fine[limiting] - coarse[limiting]
    assert abs(shift) > max(coarse[limiting] - 1.1, 1.1 - fine[limiting])
    assert coarse["code_r50"] == fine["code_r50"] == 212
    assert f"by {coarse[limiting] - 1.1:.7f}. Its deck" in SECTION
    assert f"The ratio moved by −{-shift:.7f}, to the other side" in SECTION
    for label, name, verdict in (
        ("50 Ω source", limiting, "**fail**"),
        ("Stiff source", "ratio_stiff_500_4", "pass"),
    ):
        assert (
            f"| {label} (`{name}`) | {coarse[name]:.9f}, {verdict} | {fine[name]:.9f}, pass |"
        ) in SECTION
    moved = {
        name: abs(fine[name] - coarse[name])
        for name in manifest["checks"]
        if name.startswith("ratio_")
    }
    top = max(moved[limiting], moved["ratio_stiff_500_4"])
    assert f"the two ratios above moved by at most {top:.5f}." in SECTION
    most = max(moved, key=moved.get)
    assert most == "ratio_stiff_100_3"
    assert f"any checked ratio was {moved[most]:.4f}, in the 0.3 V tone at 100 MHz" in SECTION
    assert all(
        abs(run[f"ratio_{arm}_100_3"] - 1) < 0.02 for run in (coarse, fine) for arm in pvt.ARMS
    )
    # The record stays a fail, and its table shows which side it is on.
    text = (BENCH_DIR / "held_gain_i50/records" / f"{record}.md").read_text()
    assert "**Status**: fail" in text
    (row,) = [
        row
        for row in tables["held_gain_i50"]
        if (row["point"], row["arm"]) == (point, "r50")
    ]
    assert (row["max_ratio"], row["margin"]) == ("1.100002378", "-0.000002378")
    assert row["failed_checks"] == limiting
    # No other point of either gain matrix is as close to the limit.
    margins = {
        name: sorted(
            -float(row["margin"])
            for row in tables[name]
            if row["arm"] == "r50" and row["failed_checks"]
        )
        for name in GAIN
    }
    others = (margins["held_gain_i50"][1], margins["held_gain_return"][0])
    assert {f"{margin:.5f}" for margin in others} == {"0.00066"}
    assert "points fail by at least 0.00066 in the 50 Ω arm" in SECTION


def test_unshunted_attempts_stopped_at_their_first_codes():
    def text(name):
        return gzip.decompress(
            (CONTROLS / name / "tt_27c_3.30v.log.gz").read_bytes()
        ).decode()

    metered = (CONTROLS / "no-shunt-metered/tt_27c_3.30v.spice").read_text()
    swept = (CONTROLS / "unshunted-sweep/tt_27c_3.30v.spice").read_text()
    for deck in (metered, swept):
        assert "rshunt" not in deck and "\nVpocket pocket 0 0\n" in deck
    assert "dc Vcode 215 217 1 Vaddress 0 7 1" in metered
    assert "dc Vcode 0 1023 1 Vaddress 0 7 1" in swept
    report = json.loads(
        gzip.decompress((CONTROLS / "no-shunt-metered/klt-sim.report.json.gz").read_bytes())
    )
    (unit,) = report["units"]
    assert unit["status"] == "timeout" and unit["timed_out"]
    assert 250 <= unit["duration_s"] < 260 and "hit its 250 s limit" in SECTION
    log = text("no-shunt-metered")
    assert "source stepping failed" in log and "Reference value" not in log
    assert "No. of Data Rows" not in log
    log = text("unshunted-sweep")
    # Codes 0 and 1 were reached, each through a transient operating point.
    assert log.count("Reference value") == 2 and "No. of Data Rows" not in log
    assert log.count("Transient op finished successfully") == 2
    assert log.count("source stepping failed") == 3
    assert "with two of its 8,192 codes solved" in SECTION
    # The shunted tt job: nine sweeps, the figure the section quotes.
    record = (BENCH_DIR / "bias_return/records/20270101-134518-782cb5e.md").read_text()
    assert "**Summed unit durations**: 76.3s" in record
    assert "took\n76 s of simulation together" in SECTION


ISOLATED_CAMPAIGN = BENCH_DIR / "pvt/20270101-b53cf53-return-isolated"
#: The isolated detectors after I50, by bench. The whole matrix of each is recorded.
OTHERS = {"held_gain_i100": "I100", "held_gain_i200": "I200", "held_gain_i500": "I500"}
OTHERS_SECTION = SECTION.split("#### The other isolated detectors", 1)[1].split(
    "\n#### The other baseline detectors", 1
)[0]
#: The same text on one line: prose is checked wherever it wraps.
OTHERS_PROSE = " ".join(OTHERS_SECTION.split())


def slice_records(name):
    """``{process: record}`` of the committed records of one bench."""
    found = {}
    for record in sorted((BENCH_DIR / name / "records").glob("*.md")):
        text = record.read_text()
        assert "**Status**: fail" in text and "(dirty)" not in text
        assert f"**Experiment**: benches/rf_sub/{name}" in text
        (process,) = (
            line.split(": ", 1)[1]
            for line in text.splitlines()
            if line.startswith("  - Process: ")
        )
        assert process not in found
        found[process] = record.stem
    return found


def test_every_other_isolated_bench_is_tabulated():
    benches = [f"held_gain_{tag}" for tag in pvt.TAGS[5:]]
    assert sorted(OTHERS) == sorted(benches)
    for name in OTHERS:
        assert sorted(slice_records(name)) == sorted(pvt_tables.PROCESS)
    # With every matrix recorded, the README calls none of them partly run.
    assert "pending" not in OTHERS_PROSE.lower()
    assert "not submitted" not in OTHERS_PROSE
    whole = " ".join(SECTION.split())
    for label in ("I50", *OTHERS.values()):
        assert f"{label} is pending" not in whole
    assert "all four isolated detectors show the same limit" in whole
    # The baseline pairs after B50 have their own section and tests below.
    assert "#### The other baseline detectors" in SECTION
    fleet_jobs = []
    for name in benches:
        for record in slice_records(name).values():
            text = (BENCH_DIR / name / "records" / f"{record}.md").read_text()
            (line,) = (
                line
                for line in text.splitlines()
                if line.startswith("- **Fleet**: batch job(s) ")
            )
            fleet_jobs.append(line.split("batch job(s) ", 1)[1].split(",", 1)[0])
    # Each recorded slice is its own fleet job.
    assert len(fleet_jobs) == 5 * len(OTHERS) and len(set(fleet_jobs)) == len(fleet_jobs)
    assert all(job.startswith("klt-sim-") for job in fleet_jobs)


@pytest.fixture(scope="module")
def isolated():
    records, digests = pvt_tables.load_inputs(ISOLATED_CAMPAIGN)
    return records, digests, pvt.tabulate(records, digests)


def test_the_other_isolated_tables_rebuild_from_the_pinned_logs(isolated):
    records, digests, tables = isolated
    assert list(records) == list(tables) == list(OTHERS)
    for name, rows in tables.items():
        with (ISOLATED_CAMPAIGN / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == rows
        assert len(rows) == len(pvt.POINTS) * len(pvt.ARMS)
        # Five process jobs, and every retained log of them is pinned.
        by_process = slice_records(name)
        assert sorted(records[name]) == sorted(by_process.values())
        # Each point is tabulated from the record of its own process.
        assert all(row["record"] == by_process[row["point"].split("_")[0]] for row in rows)
        retained = {
            log.relative_to(BENCH_DIR).as_posix()
            for record in records[name]
            for log in (BENCH_DIR / name / "corners" / record).glob("*.log")
        }
        assert retained == {path for path in digests if path.startswith(name + "/")}
        assert len(retained) == len(pvt.POINTS)
        link = f"[{OTHERS[name]} per point](pvt/{ISOLATED_CAMPAIGN.name}/{name}.csv)"
        assert link in OTHERS_SECTION
    # No log of another bench is pinned.
    assert {path.split("/")[0] for path in digests} == set(OTHERS)
    assert f"All {5 * len(OTHERS)} records **fail**" in OTHERS_PROSE
    # I500 was recorded in two sessions. Its five records are of one frozen testbench.
    corners = BENCH_DIR / "held_gain_i500/corners"
    for part in ("tb.json", "held_gain_i500.spice"):
        frozen = {
            (corners / record / "frozen" / part).read_bytes()
            for record in records["held_gain_i500"]
        }
        assert len(frozen) == 1
    assert "slices were recorded later, from the same frozen testbench." in OTHERS_PROSE


def test_the_other_isolated_detectors_repeat_the_i50_gain(campaign, isolated):
    i50_records, _, i50_tables = campaign
    records, _, tables = isolated
    reference = logs("held_gain_i50", i50_records)
    i50_failed = [row for row in i50_tables["held_gain_i50"] if row["failed_checks"]]
    assert len({row["point"] for row in i50_failed}) == 11
    limit = "tt_-40c_3.63v"
    over = []
    for name, label in OTHERS.items():
        rows, values = tables[name], logs(name, records)
        failed = [row for row in rows if row["failed_checks"]]
        # The same points as I50, in the same arms, on the same two checks.
        assert [(row["point"], row["arm"], row["failed_checks"]) for row in failed] == [
            (row["point"], row["arm"], row["failed_checks"]) for row in i50_failed
        ]
        assert {row["failed_checks"] for row in failed} == {
            "ratio_r50_500_4",
            "ratio_stiff_500_4",
        }
        arms = [sum(row["arm"] == arm for row in failed) for arm in ("r50", "stiff")]
        worst = max(rows, key=lambda row: float(row["max_ratio"]))
        assert (worst["point"], worst["arm"]) == ("fs_-40c_2.97v", "r50")
        warm = [row for row in rows if "_-40c_" not in row["point"]]
        tight = min(warm, key=lambda row: float(row["margin"]))
        assert tight["point"] == "fs_27c_2.97v"
        apart = max(
            abs(ratio - checked_ratios(reference, point)[key])
            for point in pvt.POINTS
            for key, ratio in checked_ratios(values, point).items()
        )
        assert (
            f"| {label}, `{name}` | 11 | {arms[0]} / {arms[1]} | {worst['max_ratio']} "
            f"| {float(tight['margin']):.3f} | {apart:.4f} |"
        ) in OTHERS_SECTION
        for point in pvt.POINTS:
            assert values[point]["code_r50"] == reference[point]["code_r50"]
        over.append(values[limit]["ratio_r50_500_4"] - 1.1)
        assert values[limit]["ratio_stiff_500_4"] < 1.1
    *head, last = OTHERS.values()
    assert (
        f"**{', '.join(head)} and {last} fail at the same 11 cold points as I50 at the "
        "recorded settings and pass all six ratios at 27 and 125 °C.**"
    ) in OTHERS_PROSE
    assert "holds the same code as I50 at every point" in OTHERS_PROSE
    # The point the I50 replay moved across the limit is as close here.
    assert 0 < min(over) and max(over) < 0.00001
    low, high = (f"{value:.7f}" for value in (min(over), max(over)))
    stated = low if low == high else f"{low}–{high}"
    assert f"the 50 Ω ratio is over the limit by {stated}" in OTHERS_PROSE
    assert "None was replayed" in OTHERS_PROSE
    # The address also changes how the select lines are driven, so the last
    # column is an observed difference and not attributed to the solver.
    assert "observed difference across addresses" in OTHERS_PROSE
    assert "do not separate that from numerical sensitivity" in OTHERS_PROSE
    for name, index, select in (
        ("held_gain_i50", 4, "s2 s1_n s0_n"),
        ("held_gain_i100", 5, "s2 s1_n s0"),
        ("held_gain_i200", 6, "s2 s1 s0_n"),
        ("held_gain_i500", 7, "s2 s1 s0"),
    ):
        deck = (BENCH_DIR / name / "testbench" / f"{name}.spice").read_text()
        assert f"\nXsub_pdec_{index} sub_en {select} aggr_pair " in deck
        assert "\nXsub_inv s0 s1 s2 ctl_en s0_n s1_n s2_n ctl_en_n " in deck
    assert (
        "I100's takes `s0` directly, I200's takes `s1` directly and I500's takes both directly."
    ) in OTHERS_PROSE


@pytest.mark.parametrize("repinned", [False, True], ids=["recorded-digests", "updated-digests"])
@pytest.mark.parametrize("process", pvt_tables.PROCESS)
@pytest.mark.parametrize("name", OTHERS)
def test_an_isolated_table_refuses_the_logs_of_i50(
    campaign, isolated, tmp_path, name, process, repinned
):
    """I50 fails the same checks at the same points, so only the log says whose it is."""
    i50_records, i50_digests, _ = campaign
    records, digests, _ = isolated
    i50_logs = {
        log.name: log
        for record in i50_records["held_gain_i50"]
        for log in (BENCH_DIR / "held_gain_i50/corners" / record).glob(f"{process}_*.log")
    }
    assert len(i50_logs) == 9
    corners = tmp_path / name / "corners"
    corners.mkdir(parents=True)
    pins = dict(digests)
    for other, record in slice_records(name).items():
        source = BENCH_DIR / name / "corners" / record
        if other != process:
            (corners / record).symlink_to(source)
            continue
        # The bundle keeps its manifest, deck and file names. Only the logs change.
        (corners / record).mkdir()
        for path in source.iterdir():
            swapped = i50_logs[path.name] if path.suffix == ".log" else path
            (corners / record / path.name).symlink_to(swapped)
            if path.suffix == ".log" and repinned:
                pins[path.relative_to(BENCH_DIR).as_posix()] = i50_digests[
                    swapped.relative_to(BENCH_DIR).as_posix()
                ]
    refusal = "log is not of" if repinned else "log SHA-256 is not the recorded one"
    with pytest.raises(ValueError, match=f"{name}/.*{refusal}"):
        pvt.tabulate({name: records[name]}, pins, tmp_path)


@pytest.mark.parametrize("name", OTHERS)
def test_a_linked_copy_of_an_isolated_bench_tabulates_as_recorded(isolated, tmp_path, name):
    """The control of the refusal above: the copy is refused for its logs, not its place."""
    records, digests, tables = isolated
    corners = tmp_path / name / "corners"
    corners.mkdir(parents=True)
    for record in records[name]:
        (corners / record).symlink_to(BENCH_DIR / name / "corners" / record)
    assert pvt.tabulate({name: records[name]}, digests, tmp_path) == {name: tables[name]}


BASELINE_CAMPAIGN = BENCH_DIR / "pvt/20270102-a8e6b73-return-baseline"
#: The baseline detectors after B50 whose whole matrix is recorded, by bench.
BASELINES = {"held_gain_b100": "B100", "held_gain_b200": "B200"}
#: The one with a bench and no record: the fleet had no capacity for it.
UNRECORDED_BASELINE = "held_gain_b500"
BASELINES_SECTION = SECTION.split("#### The other baseline detectors", 1)[1].split(
    "\n### Numerical shunt", 1
)[0]
BASELINES_PROSE = " ".join(BASELINES_SECTION.split())


@pytest.fixture(scope="module")
def baselines():
    records, digests = pvt_tables.load_inputs(BASELINE_CAMPAIGN)
    return records, digests, pvt.tabulate(records, digests)


def test_seven_detectors_have_a_return_tie_gain_matrix_and_b500_has_none(
    campaign, isolated, baselines
):
    benches = [f"held_gain_{tag}" for tag in pvt.TAGS[1:4]]
    assert sorted([*BASELINES, UNRECORDED_BASELINE]) == sorted(benches)
    tabulated = {
        name.removeprefix("held_gain_")
        for tables in (campaign[2], isolated[2], baselines[2])
        for name in tables
        if name not in ("bias_return", "held_gain_return")
    }
    # B50 keeps the bench it was first recorded under. B500 is the one without a table.
    assert sorted([*tabulated, "b50", "b500"]) == sorted(pvt.TAGS)
    # B500: the committed bench, and nothing recorded or retained under it.
    unrecorded = BENCH_DIR / UNRECORDED_BASELINE
    assert (unrecorded / "testbench/tb.json").is_file()
    assert not [path for name in ("records", "corners") for path in unrecorded.glob(name)]
    assert UNRECORDED_BASELINE in pvt.ROWS
    whole = " ".join(SECTION.split())
    assert "so seven of the eight detectors have a gain matrix with this tie" in whole
    assert "B500 has a bench and no record" in whole
    assert "pending" not in BASELINES_PROSE.lower()
    assert (
        "**B500 has a bench and no record.** `held_gain_b500` is committed, and no "
        "run of it is recorded."
    ) in BASELINES_PROSE
    assert (
        "**Gain of the remaining detectors.** B500 has a return-tie bench, "
        "`held_gain_b500`, and no record. With the pockets on VDD, the ratified tie, "
        "B50 is the only detector with a gain matrix: B100, B200 and B500 have not "
        "been run there, and no isolated detector trims there."
    ) in whole
    fleet_jobs = []
    for name in BASELINES:
        by_process = slice_records(name)
        assert sorted(by_process) == sorted(pvt_tables.PROCESS)
        for record in by_process.values():
            text = (BENCH_DIR / name / "records" / f"{record}.md").read_text()
            (line,) = (
                line
                for line in text.splitlines()
                if line.startswith("- **Fleet**: batch job(s) ")
            )
            fleet_jobs.append(line.split("batch job(s) ", 1)[1].split(",", 1)[0])
    # Each recorded slice is its own fleet job.
    assert len(fleet_jobs) == 5 * len(BASELINES) and len(set(fleet_jobs)) == len(fleet_jobs)
    assert all(job.startswith("klt-sim-") for job in fleet_jobs)


def test_the_other_baseline_tables_rebuild_from_the_pinned_logs(baselines):
    records, digests, tables = baselines
    assert list(records) == list(tables) == list(BASELINES)
    for name, rows in tables.items():
        with (BASELINE_CAMPAIGN / f"{name}.csv").open(newline="") as handle:
            assert list(csv.DictReader(handle)) == rows
        assert len(rows) == len(pvt.POINTS) * len(pvt.ARMS)
        # Five process jobs, and every retained log of them is pinned.
        by_process = slice_records(name)
        assert sorted(records[name]) == sorted(by_process.values())
        # Each point is tabulated from the record of its own process.
        assert all(row["record"] == by_process[row["point"].split("_")[0]] for row in rows)
        retained = {
            log.relative_to(BENCH_DIR).as_posix()
            for record in records[name]
            for log in (BENCH_DIR / name / "corners" / record).glob("*.log")
        }
        assert retained == {path for path in digests if path.startswith(name + "/")}
        assert len(retained) == len(pvt.POINTS)
        link = f"[{BASELINES[name]} per point](pvt/{BASELINE_CAMPAIGN.name}/{name}.csv)"
        assert link in BASELINES_SECTION
        # The five records of a bench are of one frozen testbench: the committed one.
        for part in ("tb.json", f"{name}.spice"):
            frozen = {
                (BENCH_DIR / name / "corners" / record / "frozen" / part).read_bytes()
                for record in records[name]
            }
            assert frozen == {(BENCH_DIR / name / "testbench" / part).read_bytes()}
    # No log of another bench is pinned.
    assert {path.split("/")[0] for path in digests} == set(BASELINES)
    assert f"All {5 * len(BASELINES)} records **fail**" in BASELINES_PROSE


def test_the_other_baseline_detectors_repeat_the_b50_gain(campaign, baselines):
    b50_records, _, b50_tables = campaign
    records, _, tables = baselines
    reference = logs("held_gain_return", b50_records)
    b50_failed = [row for row in b50_tables["held_gain_return"] if row["failed_checks"]]
    assert len({row["point"] for row in b50_failed}) == 11
    closest = set()
    for name, label in BASELINES.items():
        rows, values = tables[name], logs(name, records)
        failed = [row for row in rows if row["failed_checks"]]
        # The same points as B50, in both arms, on the same two checks.
        assert [(row["point"], row["arm"], row["failed_checks"]) for row in failed] == [
            (row["point"], row["arm"], row["failed_checks"]) for row in b50_failed
        ]
        assert {row["failed_checks"] for row in failed} == {
            "ratio_r50_500_4",
            "ratio_stiff_500_4",
        }
        arms = [sum(row["arm"] == arm for row in failed) for arm in ("r50", "stiff")]
        assert arms == [11, 11]
        worst = max(rows, key=lambda row: float(row["max_ratio"]))
        assert (worst["point"], worst["arm"]) == ("fs_-40c_2.97v", "r50")
        warm = [row for row in rows if "_-40c_" not in row["point"]]
        tight = min(warm, key=lambda row: float(row["margin"]))
        assert tight["point"] == "fs_27c_2.97v"
        apart = max(
            abs(ratio - checked_ratios(reference, point)[key])
            for point in pvt.POINTS
            for key, ratio in checked_ratios(values, point).items()
        )
        assert (
            f"| {label}, `{name}` | 11 | {arms[0]} / {arms[1]} | {worst['max_ratio']} "
            f"| {float(tight['margin']):.3f} | {apart:.4f} |"
        ) in BASELINES_SECTION
        for point in pvt.POINTS:
            assert values[point]["code_r50"] == reference[point]["code_r50"]
        near = min(failed, key=lambda row: -float(row["margin"]))
        (other,) = (
            row for row in failed if row["point"] == near["point"] and row is not near
        )
        closest.add((near["point"], near["arm"], near["margin"], other["margin"]))
    assert (
        f"**{' and '.join(BASELINES.values())} fail at the same 11 cold points as B50 "
        "at the recorded settings, with both bias sources, and pass all six ratios at "
        "27 and 125 °C.**"
    ) in BASELINES_PROSE
    assert "holds the same code as B50 at every point" in BASELINES_PROSE
    # Each is closest to the limit at the same point and arm, by the same margin as B50.
    ((point, arm, margin, other),) = closest
    assert (point, arm) == ("tt_-40c_3.63v", "stiff")
    (b50_near,) = (
        row for row in b50_failed if (row["point"], row["arm"]) == (point, arm)
    )
    assert b50_near["margin"] == margin
    assert b50_near is min(b50_failed, key=lambda row: -float(row["margin"]))
    assert (
        "The failing ratio closest to the limit is the stiff-source one at `tt`, −40 °C, "
        f"3.63 V, over by {-float(margin):.5f} in each. The 50 Ω ratio at that point is "
        f"over by {-float(other):.5f}. B50 with this tie is as close there."
    ) in BASELINES_PROSE
    assert "None of these was replayed at the finer step" in BASELINES_PROSE
    # The address also changes how the select lines are driven, so the last
    # column is an observed difference and not attributed to the solver.
    assert "observed difference across addresses" in BASELINES_PROSE
    assert "do not separate that from numerical sensitivity" in BASELINES_PROSE
    for name, index, select in (
        ("held_gain_return", 0, "s2_n s1_n s0_n"),
        ("held_gain_b100", 1, "s2_n s1_n s0"),
        ("held_gain_b200", 2, "s2_n s1 s0_n"),
    ):
        deck = (BENCH_DIR / name / "testbench" / f"{name}.spice").read_text()
        assert f"\nXsub_pdec_{index} sub_en {select} aggr_pair " in deck
        assert "\nXsub_inv s0 s1 s2 ctl_en s0_n s1_n s2_n ctl_en_n " in deck
    assert "B100's takes `s0` directly and B200's takes `s1` directly." in BASELINES_PROSE


@pytest.mark.parametrize("repinned", [False, True], ids=["recorded-digests", "updated-digests"])
@pytest.mark.parametrize("process", pvt_tables.PROCESS)
@pytest.mark.parametrize("name", BASELINES)
def test_a_baseline_table_refuses_the_logs_of_b50(
    campaign, baselines, tmp_path, name, process, repinned
):
    """B50 fails the same checks at the same points, so only the log says whose it is."""
    b50_records, b50_digests, _ = campaign
    records, digests, _ = baselines
    b50_logs = {
        log.name: log
        for record in b50_records["held_gain_return"]
        for log in (BENCH_DIR / "held_gain_return/corners" / record).glob(f"{process}_*.log")
    }
    assert len(b50_logs) == 9
    corners = tmp_path / name / "corners"
    corners.mkdir(parents=True)
    pins = dict(digests)
    for other, record in slice_records(name).items():
        source = BENCH_DIR / name / "corners" / record
        if other != process:
            (corners / record).symlink_to(source)
            continue
        # The bundle keeps its manifest, deck and file names. Only the logs change.
        (corners / record).mkdir()
        for path in source.iterdir():
            swapped = b50_logs[path.name] if path.suffix == ".log" else path
            (corners / record / path.name).symlink_to(swapped)
            if path.suffix == ".log" and repinned:
                pins[path.relative_to(BENCH_DIR).as_posix()] = b50_digests[
                    swapped.relative_to(BENCH_DIR).as_posix()
                ]
    refusal = "log is not of" if repinned else "log SHA-256 is not the recorded one"
    with pytest.raises(ValueError, match=f"{name}/.*{refusal}"):
        pvt.tabulate({name: records[name]}, pins, tmp_path)


@pytest.mark.parametrize("name", BASELINES)
def test_a_linked_copy_of_a_baseline_bench_tabulates_as_recorded(baselines, tmp_path, name):
    """The control of the refusal above: the copy is refused for its logs, not its place."""
    records, digests, tables = baselines
    corners = tmp_path / name / "corners"
    corners.mkdir(parents=True)
    for record in records[name]:
        (corners / record).symlink_to(BENCH_DIR / name / "corners" / record)
    assert pvt.tabulate({name: records[name]}, digests, tmp_path) == {name: tables[name]}
