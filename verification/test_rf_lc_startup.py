# SPDX-License-Identifier: Apache-2.0
"""`sim/benches/rf_lc/` `startup` grading against the requested grid (issue #64).

The verdict ranges over every requested process / supply / temperature point
and `I_bias` unit: it reports the highest observed onset with its corner,
names the points where the oscillator or the prescaler never starts within
the sweep, makes missing coverage explicit, and a partial or empty report
never passes. The committed campaign is replayed from its bundled raw report
and the corrected record is pinned to what `run.py` renders from it. Every
fixture here is synthetic; nothing launches a simulator."""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "sim" / "benches" / "rf_lc"
RECORDS = BENCH / "records"
CAMPAIGN = "20261208-045845-33eb236-startup"
BIASES_A = [0.001, 0.002, 0.003, 0.004, 0.006, 0.008, 0.01, 0.012]
ONSET_A = 2e-3
# What the committed campaign shows: no onset at one point through 12 mA, the
# prescaler never sensing two others, and 12 mA the highest observed onset.
NEVER_STARTS = ("ss", 2.97, 125)
NEVER_SENSED = [("ss", 3.3, 125), ("ss", 3.63, 125)]
HIGHEST_AT = [("sf", 2.97, 125), *NEVER_SENSED]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


run = _load("rf_lc_run_startup", BENCH / "run.py")
GRID = run.startup_grid()

# Windowed amplitudes and crossing rates of one unit: not oscillating,
# oscillating and sensed by the prescaler (`f_ck = f_osc / 4`), oscillating but not sensed.
QUIET = {"amp_early": 0.001, "amp_late": 0.001, "f_osc": 1.44e9, "ck_pp": 0.01, "f_ck": None}
RUNNING = {"amp_early": 0.8, "amp_late": 1.5, "f_osc": 1.44e9, "ck_pp": 3.4, "f_ck": 3.6e8}
UNSENSED = {**RUNNING, "f_ck": None}


def _unit(pvt: tuple, ibias: float, **ms) -> dict:
    """One `startup` unit in the shape `klt sim` reports it (`_ident` reads the params off `corner_id`)."""
    proc, vdd, temp = pvt
    return {
        "corner_id": f"{proc}/{vdd:.3f}V/{temp}C/params:ct_w=2e-05,ibias={ibias:g},l_sp=3.95e-09,r_sp=11.2",
        "process": proc,
        "supply_v": {"vdd": vdd},
        "temperature_c": temp,
        "params": {"ibias": ibias},
        "status": "error" if any(v is None for v in ms.values()) else "pass",
        "measurements": [{"name": k, "value": v, "status": "error" if v is None else "pass"} for k, v in ms.items()],
        "diagnostics": [
            {
                "severity": "error", "code": "measurement",
                "message": f"[crossings_insufficient_edges] measurement '{k}': "
                "crossings.period needs at least 2 crossings (got 0)",
            }
            for k, v in ms.items() if k in ("f_osc", "f_ck") and v is None
        ],
    }


def _sweep(started=lambda pvt, ib: ib >= ONSET_A, sensed=lambda pvt, ib: True, returned=lambda pvt, ib: True) -> dict:
    """The requested sweep as a `klt sim` report: a unit oscillates once `started` holds for its point and
    `I_bias`, the prescaler senses it once `sensed` does too, and a unit `returned` rejects is absent."""
    corners = []
    for pvt in GRID["points"]:
        for ib in GRID["ibias_a"]:
            if not returned(pvt, ib):
                continue
            if not started(pvt, ib):
                corners.append(_unit(pvt, ib, **QUIET))
            else:
                corners.append(_unit(pvt, ib, **(RUNNING if sensed(pvt, ib) else UNSENSED)))
    return {"corners": corners}


def _grade(rep: dict) -> tuple[str, list[str]]:
    return run._verdict("startup", run.analyse_startup(rep))


def _pvt(p: dict) -> tuple:
    return (p["process"], p["vdd"], p["temp_c"])


def _is(pvt: tuple, ib: float, c: dict) -> bool:
    return (c["process"], c["supply_v"]["vdd"], c["temperature_c"], c["params"]["ibias"]) == (*pvt, ib)


# ------------------------------------------------------------------ requested grid
def test_the_requested_sweep_is_every_pvt_point_at_every_bias():
    assert (len(GRID["points"]), GRID["ibias_a"], GRID["units"]) == (45, BIASES_A, 360)
    assert set(GRID["points"]) == {
        (proc, vdd, temp)
        for proc in ("tt", "ff", "ss", "fs", "sf")
        for vdd in (2.97, 3.3, 3.63)
        for temp in (-40, 27, 125)
    }


# ------------------------------------------------------------------ fixtures
def test_a_complete_passing_sweep_passes_and_reports_its_highest_onset():
    an = run.analyse_startup(_sweep())
    verdict, lines = run._verdict("startup", an)
    assert verdict == "pass"
    assert len(an["points"]) == 45 and an["missing_points"] == [] and an["units_returned"] == 360
    assert all(p["ibias_missing_a"] == [] for p in an["points"])
    assert an["i_onset_highest_a"] == an["i_onset_lowest_a"] == ONSET_A
    assert [_pvt(p) for p in an["points"]] == sorted(GRID["points"])  # every requested point, in table order
    text = "\n".join(lines)
    assert (
        "- Requested grid: 45 PVT points (5 process x 3 supplies x 3 temperatures) x 8 `I_bias` units (0.001-0.012 A)"
        " = 360 units; returned with a result: 360 units on 45 PVT points; PVT points with no returned unit: 0;"
        " PVT points with an incomplete `I_bias` sweep: 0"
    ) in text
    # every point ties: the corners follow in table order
    assert "- Highest observed onset `I_start` = 0.002 A at ff/2.97 V/-40C, ff/2.97 V/27C, ff/2.97 V/125C" in text
    assert (
        "tt/3.63 V/27C, tt/3.63 V/125C; lowest 0.002 A; 45 of 45 requested PVT points"
        " with an observed onset"
    ) in text
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 0: none" in text
    assert "- Oscillates but the prescaler never senses it within the sweep: 0: none" in text
    assert "- PVT points with no returned unit (not graded): 0: none" in text
    assert "- PVT points with an incomplete `I_bias` sweep (not graded): 0: none" in text


def test_only_a_complete_sweep_passes():
    full = _sweep()
    one_group_gone = _sweep(returned=lambda pvt, ib: pvt != NEVER_STARTS)
    all_gone = {"corners": []}
    an = run.analyse_startup(one_group_gone)
    assert [_pvt(p) for p in an["missing_points"]] == [NEVER_STARTS]
    assert len(an["points"]) == 44 and an["units_returned"] == 352
    assert an["i_onset_highest_a"] == ONSET_A  # the absent point is missing coverage, not a finding about the design
    text = "\n".join(run._verdict("startup", an)[1])
    assert (
        "- Requested grid: 45 PVT points (5 process x 3 supplies x 3 temperatures) x 8 `I_bias` units (0.001-0.012 A)"
        " = 360 units; returned with a result: 352 units on 44 PVT points; PVT points with no returned unit: 1;"
        " PVT points with an incomplete `I_bias` sweep: 0"
    ) in text
    assert "- PVT points with no returned unit (not graded): 1: ss/2.97 V/125C" in text
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 0: none" in text
    empty = run.analyse_startup(all_gone)
    assert empty["points"] == [] and len(empty["missing_points"]) == 45 and empty["units_returned"] == 0
    assert empty["i_onset_highest_a"] is None and empty["i_onset_highest_at"] == []
    assert empty["i_onset_lowest_a"] is None
    text = "\n".join(run._verdict("startup", empty)[1])
    assert "returned with a result: 0 units on 0 PVT points; PVT points with no returned unit: 45" in text
    assert "- PVT points with no returned unit (not graded): 45: ff/2.97 V/-40C, ff/2.97 V/27C" in text
    assert (
        "- Highest observed onset `I_start` = n/a A at n/a; lowest n/a A;"
        " 0 of 45 requested PVT points with an observed onset"
    ) in text
    assert [_grade(r)[0] for r in (full, one_group_gone, all_gone)] == ["pass", "fail", "fail"]


def test_points_that_never_start_or_are_never_sensed_are_named():
    rep = _sweep(
        started=lambda pvt, ib: ib >= ONSET_A and pvt != NEVER_STARTS,
        sensed=lambda pvt, ib: pvt not in NEVER_SENSED,
    )
    an = run.analyse_startup(rep)
    verdict, lines = run._verdict("startup", an)
    assert verdict == "fail"
    assert len(an["points"]) == 45 and an["missing_points"] == []
    assert [_pvt(p) for p in an["points"] if p["i_onset_a"] is None] == [NEVER_STARTS]
    assert [_pvt(p) for p in an["points"] if p["i_onset_a"] and not p["i_onset_prescaler_sensed_a"]] == NEVER_SENSED
    text = "\n".join(lines)
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 1: ss/2.97 V/125C" in text
    assert "- Oscillates but the prescaler never senses it within the sweep: 2: ss/3.3 V/125C, ss/3.63 V/125C" in text
    assert "- Highest observed onset `I_start` = 0.002 A at ff/2.97 V/-40C" in text


def test_only_requested_units_contribute_to_coverage_and_onset():
    rep = _sweep(started=lambda pvt, ib: pvt != NEVER_STARTS and ib >= ONSET_A)
    expected = run.analyse_startup(rep)
    rep["corners"].append(_unit(NEVER_STARTS, 0.014, **RUNNING))
    verdict, lines = _grade(rep)
    assert verdict == "fail"
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 1: ss/2.97 V/125C" in lines
    rep["corners"].extend([
        _unit(("ss", 3.0, 125), ONSET_A, **RUNNING),
        _unit(NEVER_STARTS, 0.012, **QUIET),  # a repeated result covers the same unit
    ])
    an = run.analyse_startup(rep)
    assert an["units_returned"] == 360
    assert an == expected


@pytest.mark.parametrize(("early", "status"), [(None, "error"), (0.0, "error"), (float("nan"), "pass")])
def test_missing_early_amplitude_cannot_turn_decay_into_startup(early, status):
    rep = _sweep(
        started=lambda pvt, ib: pvt != NEVER_STARTS and ib >= ONSET_A,
        returned=lambda pvt, ib: (pvt, ib) != (NEVER_STARTS, 0.012),
    )
    top = _unit(NEVER_STARTS, 0.012, **{**RUNNING, "amp_early": 2.0, "amp_late": 1.0})
    rep["corners"].append(top)
    assert _grade(rep)[0] == "fail"

    top["status"] = "error"
    next(m for m in top["measurements"] if m["name"] == "amp_early").update(value=early, status=status)
    an = run.analyse_startup(rep)
    assert run._verdict("startup", an)[0] == "fail"
    assert an["units_returned"] == 359
    point = next(p for p in an["points"] if _pvt(p) == NEVER_STARTS)
    assert point["ibias_missing_a"] == [0.012]
    assert point["i_onset_a"] is None and point["i_onset_prescaler_sensed_a"] == 0.012


def test_missing_coverage_is_named_and_is_never_read_as_a_finding():
    # the 12 mA unit of three points: absent, returned without its amplitudes, lost to a shard that never ran
    absent = (("tt", 3.3, 27), 0.012)
    no_amplitudes = (("ff", 2.97, -40), 0.012)
    lost_shard = ("sf", 3.63, 27)
    rep = _sweep(returned=lambda pvt, ib: (pvt, ib) not in (absent, (lost_shard, 0.012)))
    unit = next(c for c in rep["corners"] if _is(*no_amplitudes, c))
    unit["status"] = "error"
    for m in unit["measurements"]:
        m["value"], m["status"] = None, "error"
    shard = _unit(lost_shard, 0.012, **RUNNING)
    shard.update(status="not_checked", diagnostics=[{"code": "lost_shard", "severity": "error"}])
    rep["corners"].append(shard)
    an = run.analyse_startup(rep)
    by = {_pvt(p): p for p in an["points"]}
    for pvt in (absent[0], no_amplitudes[0], lost_shard):
        assert by[pvt]["ibias_missing_a"] == [0.012] and by[pvt]["i_onset_a"] == ONSET_A
    assert sum(p["ibias_missing_a"] == [] for p in an["points"]) == 42 and an["units_returned"] == 357
    assert an["missing_points"] == []
    verdict, lines = run._verdict("startup", an)
    text = "\n".join(lines)
    assert verdict == "fail"  # a partial result never earns a full-grid pass
    assert (
        "returned with a result: 357 units on 45 PVT points; PVT points with no returned unit: 0;"
        " PVT points with an incomplete `I_bias` sweep: 3"
    ) in text
    assert (
        "- PVT points with an incomplete `I_bias` sweep (not graded): 3: ff/2.97 V/-40C (missing 0.012 A),"
        " sf/3.63 V/27C (missing 0.012 A), tt/3.3 V/27C (missing 0.012 A)"
    ) in text
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 0: none" in text
    table = [line for line in lines if line.startswith("| tt | 3.3 | 27 ")]
    assert table == ["| tt | 3.3 | 27 | 0.002 | 0.002 | 0.012 | 0.01 | 1.4400e+09 | 1.5 |"]
    for pvt in (absent[0], no_amplitudes[0], lost_shard):
        assert by[pvt]["ibias_at_top_a"] == 0.01


@pytest.mark.parametrize("name", ["f_osc", "f_ck"])
@pytest.mark.parametrize("missing", ["omitted", "error", "nonfinite", "negative"])
def test_missing_frequency_is_incomplete_even_with_sensing_at_a_later_bias(name, missing):
    pvt = ("tt", 3.3, 27)
    rep = _sweep()
    unit = next(c for c in rep["corners"] if _is(pvt, ONSET_A, c))
    measurement = next(m for m in unit["measurements"] if m["name"] == name)
    if missing == "omitted":
        unit["measurements"].remove(measurement)
    elif missing == "error":
        measurement.update(value=None, status="error")
        unit["status"] = "error"
    elif missing == "nonfinite":
        measurement["value"] = float("nan")
    else:
        measurement["value"] = -1.0

    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert an["units_returned"] == 359
    assert point["ibias_missing_a"] == [ONSET_A]
    assert point["i_onset_a"] == ONSET_A  # the tank was measured growing, whatever the prescaler readings
    assert an["i_onset_highest_a"] == ONSET_A and len(an["i_onset_highest_at"]) == 45
    assert point["i_onset_prescaler_sensed_a"] == 0.003
    verdict, lines = run._verdict("startup", an)
    assert verdict == "fail"
    assert "- PVT points with an incomplete `I_bias` sweep (not graded): 1: tt/3.3 V/27C (missing 0.002 A)" in lines
    assert "- Oscillates but the prescaler never senses it within the sweep: 0: none" in lines


@pytest.mark.parametrize("name", ["ck_pp", "f_osc", "f_ck"])
def test_oscillator_onset_survives_a_point_with_no_prescaler_readings(name):
    pvt = ("tt", 3.3, 27)
    rep = _sweep()
    for unit in rep["corners"]:
        if any(_is(pvt, ib, unit) for ib in BIASES_A):
            unit["measurements"] = [m for m in unit["measurements"] if m["name"] != name]
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert point["i_onset_a"] == ONSET_A and point["i_onset_prescaler_sensed_a"] is None
    assert point["ibias_missing_a"] and ONSET_A in point["ibias_missing_a"]
    assert an["missing_points"] == []  # its units came back, short of a reading
    verdict, lines = run._verdict("startup", an)
    assert verdict == "fail"
    assert "- Oscillates but the prescaler never senses it within the sweep: 0: none" in lines


def test_prescaler_onset_survives_a_point_with_no_early_amplitudes():
    pvt = ("tt", 3.3, 27)
    rep = _sweep()
    for unit in rep["corners"]:
        if any(_is(pvt, ib, unit) for ib in BIASES_A):
            unit["measurements"] = [m for m in unit["measurements"] if m["name"] != "amp_early"]
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert point["i_onset_a"] is None and point["i_onset_prescaler_sensed_a"] == ONSET_A
    assert point["ibias_missing_a"] == BIASES_A
    assert an["units_returned"] == 352 and an["missing_points"] == []
    assert run._verdict("startup", an)[0] == "fail"


def test_negative_frequencies_cannot_supply_a_prescaler_onset():
    pvt = ("tt", 3.3, 27)
    rep = _sweep(returned=lambda point, ib: (point, ib) != (pvt, ONSET_A))
    rep["corners"].append(_unit(pvt, ONSET_A, **{**RUNNING, "f_osc": -1.44e9, "f_ck": -3.6e8}))
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert an["units_returned"] == 359 and point["ibias_missing_a"] == [ONSET_A]
    assert point["i_onset_a"] == ONSET_A and point["i_onset_prescaler_sensed_a"] == 0.003
    assert run._verdict("startup", an)[0] == "fail"


@pytest.mark.parametrize("name", ["f_osc", "f_ck"])
@pytest.mark.parametrize("frequency", [None, 0.0])
def test_a_measured_lack_of_crossings_is_a_result(name, frequency):
    pvt = ("tt", 3.3, 27)
    rep = _sweep(returned=lambda point, ib: (point, ib) != (pvt, ONSET_A))
    rep["corners"].append(_unit(pvt, ONSET_A, **{**RUNNING, name: frequency}))
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert an["units_returned"] == 360
    assert point["ibias_missing_a"] == []
    assert point["i_onset_a"] == ONSET_A
    assert point["i_onset_prescaler_sensed_a"] == 0.003
    assert run._verdict("startup", an)[0] == "pass"


@pytest.mark.parametrize("amplitudes", [{"amp_late": 0.001}, {"ck_pp": 2.5}])
def test_frequencies_are_not_required_when_amplitudes_rule_out_sensing(amplitudes):
    pvt = ("tt", 3.3, 27)
    rep = _sweep(returned=lambda point, ib: (point, ib) != (pvt, ONSET_A))
    values = {**RUNNING, **amplitudes}
    for name in ("f_osc", "f_ck"):
        del values[name]
    rep["corners"].append(_unit(pvt, ONSET_A, **values))
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert an["units_returned"] == 360
    assert point["ibias_missing_a"] == []
    assert point["i_onset_prescaler_sensed_a"] == 0.003
    assert run._verdict("startup", an)[0] == "pass"


def test_a_point_that_never_starts_on_an_incomplete_sweep_is_not_called_unresolved():
    # 10 and 12 mA never came back and nothing below them oscillates: the sweep cannot say the point never starts
    rep = _sweep(
        started=lambda pvt, ib: ib >= ONSET_A and pvt != NEVER_STARTS,
        returned=lambda pvt, ib: not (pvt == NEVER_STARTS and ib >= 0.01),
    )
    an = run.analyse_startup(rep)
    (point,) = [p for p in an["points"] if _pvt(p) == NEVER_STARTS]
    assert point["i_onset_a"] is None and point["ibias_missing_a"] == [0.01, 0.012]
    verdict, lines = run._verdict("startup", an)
    text = "\n".join(lines)
    assert verdict == "fail"
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 0: none" in text
    assert (
        "- PVT points with an incomplete `I_bias` sweep (not graded): 1: ss/2.97 V/125C"
        " (missing 0.01, 0.012 A; no onset observed)"
    ) in text


# ------------------------------------------------------------------ committed campaign
def _campaign() -> dict:
    return json.loads(gzip.decompress((RECORDS / f"{CAMPAIGN}.report.json.gz").read_bytes()))


@pytest.mark.parametrize("name", ["f_osc", "f_ck"])
def test_missing_campaign_frequencies_do_not_create_a_false_prescaler_finding(name):
    pvt = ("tt", 3.3, 27)
    rep = _campaign()
    for unit in rep["corners"]:
        if any(_is(pvt, ib, unit) for ib in BIASES_A):
            unit["measurements"] = [m for m in unit["measurements"] if m["name"] != name]
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    full = next(p for p in run.analyse_startup(_campaign())["points"] if _pvt(p) == pvt)
    assert point["i_onset_a"] == full["i_onset_a"] is not None
    assert an["units_returned"] == 356
    assert point["ibias_missing_a"] == [0.006, 0.008, 0.01, 0.012]
    verdict, lines = run._verdict("startup", an)
    assert verdict == "fail"
    assert "- Oscillates but the prescaler never senses it within the sweep: 2: ss/3.3 V/125C, ss/3.63 V/125C" in lines
    assert (
        "- PVT points with an incomplete `I_bias` sweep (not graded): 1: tt/3.3 V/27C"
        " (missing 0.006, 0.008, 0.01, 0.012 A)"
    ) in lines


def test_missing_campaign_early_amplitude_keeps_the_prescaler_onset():
    pvt = ("tt", 3.3, 27)
    rep = _campaign()
    unit = next(c for c in rep["corners"] if _is(pvt, 0.006, c))
    unit["measurements"] = [m for m in unit["measurements"] if m["name"] != "amp_early"]
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert an["units_returned"] == 359
    assert point["ibias_missing_a"] == [0.006]
    assert point["i_onset_a"] == 0.008
    assert point["i_onset_prescaler_sensed_a"] == 0.006
    assert run._verdict("startup", an)[0] == "fail"


@pytest.mark.parametrize("missing", ["amp_early", "ck_pp", "f_ck", "f_osc", "amp_late"])
def test_incomplete_top_bias_retains_available_tank_readings(missing):
    pvt = ("tt", 3.3, 27)
    rep = _sweep()
    unit = next(c for c in rep["corners"] if _is(pvt, 0.012, c))
    unit["measurements"] = [m for m in unit["measurements"] if m["name"] != missing]
    an = run.analyse_startup(rep)
    point = next(p for p in an["points"] if _pvt(p) == pvt)
    assert an["units_returned"] == 359 and point["ibias_missing_a"] == [0.012]
    assert point["ibias_at_top_a"] == 0.012
    assert point["amp_at_top_v"] == (None if missing == "amp_late" else RUNNING["amp_late"])
    assert point["f_osc_at_top_hz"] == (None if missing == "f_osc" else RUNNING["f_osc"])
    assert run._verdict("startup", an)[0] == "fail"


def test_missing_campaign_frequency_keeps_the_highest_observed_onset():
    rep = _campaign()
    unit = next(c for c in rep["corners"] if _is(("sf", 2.97, 125), 0.012, c))
    unit["measurements"] = [m for m in unit["measurements"] if m["name"] != "f_ck"]
    an = run.analyse_startup(rep)
    assert an["units_returned"] == 359
    assert an["i_onset_highest_a"] == 0.012 and an["i_onset_highest_at"] == HIGHEST_AT
    point = next(p for p in an["points"] if _pvt(p) == ("sf", 2.97, 125))
    assert point["ibias_missing_a"] == [0.012]
    assert point["ibias_at_top_a"] == 0.012
    assert point["amp_at_top_v"] == pytest.approx(0.577585, rel=1e-6)
    assert point["f_osc_at_top_hz"] == pytest.approx(1.394785e9, rel=1e-6)
    assert run._verdict("startup", an)[0] == "fail"


def test_committed_campaign_replays_to_fail_with_the_highest_onset_and_the_unresolved_point():
    an = run.analyse_startup(_campaign())
    verdict, lines = run._verdict("startup", an)
    assert verdict == "fail"
    assert an["units_returned"] == GRID["units"] == 360 and an["missing_points"] == []
    assert len(an["points"]) == 45 and all(p["ibias_missing_a"] == [] for p in an["points"])
    assert sum(p["i_onset_a"] is not None for p in an["points"]) == 44
    assert an["i_onset_highest_a"] == 0.012 and an["i_onset_highest_at"] == HIGHEST_AT
    assert an["i_onset_lowest_a"] == 0.003
    assert [_pvt(p) for p in an["points"] if p["i_onset_a"] is None] == [NEVER_STARTS]
    assert [_pvt(p) for p in an["points"] if p["i_onset_a"] and not p["i_onset_prescaler_sensed_a"]] == NEVER_SENSED
    text = "\n".join(lines)
    assert (
        "- Highest observed onset `I_start` = 0.012 A at sf/2.97 V/125C, ss/3.3 V/125C, ss/3.63 V/125C;"
        " lowest 0.003 A; 44 of 45 requested PVT points with an observed onset"
    ) in text
    assert "- No onset within the sweep (never oscillates through `I_bias` = 0.012 A): 1: ss/2.97 V/125C" in text
    assert "- Oscillates but the prescaler never senses it within the sweep: 2: ss/3.3 V/125C, ss/3.63 V/125C" in text
    assert "worst-case onset" not in text


# ------------------------------------------------------------------ corrected record
def _corrected() -> Path:
    hits = [p for p in RECORDS.glob("*-startup.md") if f"Supersedes `{CAMPAIGN}`" in p.read_text()]
    assert len(hits) == 1, f"expected one record superseding {CAMPAIGN}, found {[p.name for p in hits]}"
    return hits[0]


def _table(text: str) -> dict[str, list[str]]:
    """Columns of the Markdown table in `text`, keyed by its header."""
    rows = [[c.strip() for c in line.strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return {h: [r[i] for r in rows[2:]] for i, h in enumerate(rows[0])}


def test_corrected_record_supersedes_the_campaign_record_from_its_own_raw_report():
    corrected = _corrected()
    text = corrected.read_text()
    raw = gzip.decompress((RECORDS / f"{CAMPAIGN}.report.json.gz").read_bytes())
    earlier = (RECORDS / f"{CAMPAIGN}.md").read_text()
    digest = re.search(r"sha256 `([0-9a-f]{16})`", earlier).group(1)
    assert hashlib.sha256(raw).hexdigest().startswith(digest)
    assert "- Verdict: **FAIL**" in text and f"raw report `{CAMPAIGN}.report.json.gz`" in text
    assert f"sha256 `{digest}`" in text  # the same redacted bytes the earlier record cites
    assert not (RECORDS / f"{corrected.stem}.report.json.gz").exists()  # cited, never copied
    assert "- Verdict: **FAIL**" in earlier and "worst-case onset `I_start` = 0.003 A" in earlier  # left as written
    # every line the verdict renders from the raw report is in the corrected record, in order
    _, lines = run._verdict("startup", run.analyse_startup(json.loads(raw)))
    body = text.splitlines()
    start = body.index(lines[0])
    assert body[start : start + len(lines)] == lines
    # the per-point onset table is the earlier record's, column for column: only the summary was wrong
    old, new = _table(earlier), _table(text)
    assert all(new[c] == old[c] for c in ("process", "vdd", "temp_c", "i_onset_a", "i_onset_prescaler_sensed_a"))
    assert new["ibias_at_top_a"] == ["0.012"] * 45
    assert new["f_osc_at_top_hz"] == old["f_osc_at_imax_hz"] and new["amp_at_top_v"] == old["amp_at_imax_v"]
    assert all(c not in text for c in ("f_osc_at_imax_hz", "amp_at_imax_v"))


def test_record_supersedes_renders_the_committed_corrected_record(tmp_path, monkeypatch):
    corrected = _corrected()
    text = corrected.read_text()
    note = text.split(f"- Supersedes `{CAMPAIGN}`: ", 1)[1].splitlines()[0]
    records = tmp_path / "records"
    records.mkdir()
    shutil.copy(RECORDS / f"{CAMPAIGN}.report.json.gz", records)
    (records / f"{CAMPAIGN}.md").write_text("earlier record\n")
    monkeypatch.setattr(run, "RECORDS", records)
    # the verdict is `fail`, so the record command exits 1
    assert run.cmd_record("startup", None, rid=corrected.stem, note=note, supersedes=CAMPAIGN) == 1
    assert (records / corrected.name).read_text() == text
    assert (records / f"{CAMPAIGN}.md").read_text() == "earlier record\n"
    assert [p.name for p in records.glob("*.report.json.gz")] == [f"{CAMPAIGN}.report.json.gz"]


def test_summary_rederives_the_corrected_record(capsys):
    corrected = _corrected()
    rc = run.cmd_summary()
    out = capsys.readouterr().out.splitlines()
    assert f"{corrected.stem}: fail" in out
    assert f"{CAMPAIGN}: superseded by {corrected.stem} (fail)" in out
    assert rc == 1
