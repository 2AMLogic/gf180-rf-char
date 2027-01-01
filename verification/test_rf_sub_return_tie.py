# SPDX-License-Identifier: Apache-2.0
"""The return-tie campaign rebuilds from its pinned logs, and the README states what it shows."""

import csv
import gzip
import json
import sys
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
GAIN = ("held_gain_i50",)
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
            assert log.stem not in found
            found[log.stem] = parse_measurements(log.read_text())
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
    assert f"The {span(sourced, 1, ' nA')} the tester sources" in SECTION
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


def test_i50_gain_fails_where_b50_fails(campaign):
    records, _, tables = campaign
    rows = tables["held_gain_i50"]
    with (BENCH_DIR / "pvt/20261230-fcb6db6/held_gain.csv").open(newline="") as handle:
        b50 = {(row["point"], row["arm"]): row for row in csv.DictReader(handle)}
    failed = [row for row in rows if row["failed_checks"]]
    points = {row["point"] for row in failed}
    assert points == {key[0] for key, row in b50.items() if row["failed_checks"]}
    assert len(points) == 11 and all("_-40c_" in point for point in points)
    assert "at 11 of the\n15 points at −40 °C" in SECTION
    assert {row["failed_checks"] for row in failed} == {
        "ratio_r50_500_4",
        "ratio_stiff_500_4",
    }
    by_arm = {arm: sum(row["arm"] == arm for row in failed) for arm in pvt.ARMS}
    assert by_arm == {"r50": 11, "stiff": 9}
    assert "The 50 Ω arm fails at all 11 points and the stiff arm at nine" in SECTION
    for record in records["held_gain_i50"]:
        text = (BENCH_DIR / "held_gain_i50/records" / f"{record}.md").read_text()
        assert "**Status**: fail" in text and "(dirty)" not in text
    worst = max(rows, key=lambda row: float(row["max_ratio"]))
    assert (worst["point"], worst["arm"]) == ("fs_-40c_2.97v", "r50")
    reference = b50[worst["point"], worst["arm"]]["max_ratio"]
    assert f"50 Ω source: {worst['max_ratio']}," in SECTION
    assert f"a margin of {float(worst['margin']):.4f}".replace("-", "−") in SECTION
    assert f"reads {reference} there" in SECTION
    apart = max(
        abs(float(row["max_ratio"]) - float(b50[row["point"], row["arm"]]["max_ratio"]))
        for row in rows
    )
    assert f"by at\n  most {apart:.4f}" in SECTION
    warm = [row for row in rows if "_-40c_" not in row["point"]]
    tight = min(warm, key=lambda row: float(row["margin"]))
    assert tight["point"] == "fs_27c_2.97v"
    assert f"27 or 125 °C is {float(tight['margin']):.3f} (`fs`, 27 °C, 2.97 V)" in SECTION

    values = logs("held_gain_i50", records)
    for freq in FREQS:
        cold, warm = [], []
        for point, v in values.items():
            ratios = [
                v[f"ratio_{arm}_{freq}_{k}"] for arm in pvt.ARMS for k in pvt.CHECKED
            ]
            (cold if "_-40c_" in point else warm).extend(ratios)
        top = f"**{max(cold):.3f}**" if max(cold) > 1.1 else f"{max(cold):.3f}"
        assert f"| {freq} MHz | {min(cold):.3f}–{top} | {span(warm, 3)} |" in SECTION
    arms = max(
        abs(v[f"ratio_r50_{f}_{k}"] - v[f"ratio_stiff_{f}_{k}"])
        for v in values.values()
        for f in FREQS
        for k in pvt.CHECKED
    )
    assert f"differ by at most {arms:.4f} in any checked ratio" in SECTION
    match = max(v["dc_match_a"] for v in values.values())
    assert f"agree within {1e9 * match:.2f} nA" in SECTION
    error = max(
        abs(v[f"bias_error_a_{arm}"]) for v in values.values() for arm in pvt.ARMS
    )
    assert f"stay within {1e6 * error:.2f} µA of 30 µA" in SECTION
    for tone, label in ((1, "Smallest"), (2, "Second")):
        cells, counts = [], []
        for freq in FREQS:
            gate = [1e3 * v[f"gate_pk_v_r50_{freq}_tone{tone}"] for v in values.values()]
            cells.append(span(gate, 2))
            counts.append(
                sum(
                    abs(v[f"di_a_r50_{freq}_tone{tone}"]) <= pvt.I_RES_A
                    for v in values.values()
                )
            )
        row = f"| {label} | {' | '.join(cells)} | {' / '.join(map(str, counts))} |"
        assert row in SECTION
    cal = [
        1e3 * v[f"gate_pk_v_r50_{freq}_calon"] for v in values.values() for freq in FREQS
    ]
    assert f"The calibrator reaches {min(cal):.0f}–{max(cal):.0f} mV at the gate" in SECTION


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
