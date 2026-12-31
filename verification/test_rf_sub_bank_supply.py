# SPDX-License-Identifier: Apache-2.0
"""Run the switching-bank control script against ideal sources in ngspice.

The fake bank has no PDK devices: it only checks how the script sizes its
windows, references the parked current and judges the divided output.
"""

import gzip
import json
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))
from benches.rf_sub import bank_supply, bias  # noqa: E402
from harness import runner  # noqa: E402

DRIFT_A_PER_S = -20e-3  # -20 nA/us of parked drift
SHIFT = {"dummy": 400e-9, "pair": 150e-9}


def fake_bank(period_ns: float, count: str) -> str:
    """Ideal clock, divider and bus sink with drift and known mode offsets."""
    run = "(v(enable) > 1.6 ? 1 : 0)"
    phase = f"(time/{period_ns}n)"
    square = lambda div: f"(sin(6.283185307*{phase}/{div}) > 0 ? 3.3 : 0)"  # noqa: E731
    mode = "(v(control) > 1.6 ? 1 : 0)"
    # A code of 189.5 would draw exactly the target current.
    park = f"{bias.TARGET_A}*v(bias)/(189.5*3.3/{bias.MAX_CODE})"
    sink = (
        f"{park} + ({DRIFT_A_PER_S})*time*(time > 60n ? 1 : 0)"
        f" + {run}*({mode}*{SHIFT['dummy']} + (1-{mode})*{SHIFT['pair']})"
    )
    nodes = {
        "vd": "v(vdd)",
        "vs": "0",
        "vq": "0",
        "xbank.aggr_raw": f"{run}*{square(1)}",
        "xbank.adrv_ctl": f"{run}*{mode}*{square(1)}",
        "xbank.adrv_0": f"{run}*(1-{mode})*{square(1)}",
        "xbank.ag_b50": "1.65 + v(xbank.adrv_0)/4",
        "xbank.ag_ctl": "v(xbank.adrv_ctl)",
        "xbank.ro_en": "v(enable)",
        "xbank.psel_0": "v(vdd)",
        **{f"xbank.xaggr_div.d{i}": f"{run}*{square(2**i)}" for i in range(1, 5)},
    }
    cards = [
        ".param vdd_val=3.3",
        "Vdd vd 0 PWL(0 0 10n 3.3)",
        "Vdd2 vdd 0 PWL(0 0 10n 3.3)",
        "Vbus bus 0 1.2",
        "Vcode code 0 0",
        f"Bcmd bias 0 V=v(code)*3.3/{bias.MAX_CODE}",
        "Vrun run 0 PWL(0 0 80n 0 80.2n 1)",
        "Vgate gate 0 1",
        "Vhand hand 0 420n",
        "Bdummy dummy 0 V=max(0,min(1,(v(hand)+0.2n-time)/0.2n))",
        "Benable enable 0 V=v(run)*v(gate)*3.3",
        "Bcontrol control 0 V=v(dummy)*3.3",
        f"Bsink bus 0 I={sink}",
        f"Bcount count 0 V={count.format(run=run)}",
    ]
    cards += [f"B{i} {node} 0 V={expr}" for i, (node, expr) in enumerate(nodes.items()) if node != "vd"]
    return "\n".join(cards)


def run(tmp_path: Path, period_ns: float, count: str, control_name=None):
    manifest = json.loads(bank_supply.experiment(control_name)["tb.json"])
    # 40 points per raw period is ample for ideal edges.
    step = f"{period_ns / 40:g}n"
    lines = [line.replace("tran 5p ", f"tran {step} ").replace(" 0 5p uic", f" 0 {step} uic") for line in manifest["analyses"]]
    lines += [f"let m_{k} = {v}\nprint m_{k}" for k, v in manifest["measure"].items()]
    deck = "\n".join(
        ["* fake bank", fake_bank(period_ns, count), ".control", "set numdgt=10", *lines, ".endc", ".end", ""]
    )
    (tmp_path / "deck.spice").write_text(deck)
    done = subprocess.run(
        ["ngspice", "-b", "deck.spice"], cwd=tmp_path, capture_output=True, text=True, timeout=300
    )
    log = done.stdout + done.stderr
    assert done.returncode == 0, log[-3000:]
    assert not runner.first_fatal_diagnostic(log), log[-3000:]
    return runner.parse_measurements(log), manifest


pytestmark = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice is not on this runner")


def count_failures(values, manifest):
    keys = [k for k in manifest["checks"] if k.startswith(("divide_", "gap_"))]
    return [
        k for k in keys
        if not manifest["checks"][k].get("min", -1e30) <= values[k] <= manifest["checks"][k].get("max", 1e30)
    ]


def assert_currents(values):
    for state, shift in SHIFT.items():
        # Time-matched referencing removes the drift from each shift.
        assert values[f"shift_{state}_a"] == pytest.approx(shift, abs=3e-9)
        assert values[f"window_slack_{state}_s"] >= 0
    assert values["parked_drift_pair_a"] < -3e-9
    assert values["ref_enable_frac"] < 0.05


@pytest.mark.parametrize("period_ns", (10.0, 2.0))
def test_correct_divider_passes_down_to_the_slowest_clock(tmp_path, period_ns):
    divided = f"(sin(6.283185307*time/{32 * period_ns}n) > 0 ? 3.3 : 0)"
    values, manifest = run(tmp_path, period_ns, "{run}*" + divided)
    assert values.keys() >= manifest["measure"].keys()
    assert count_failures(values, manifest) == []
    assert_currents(values)


@pytest.mark.parametrize(
    "count",
    (
        "0",
        # Three edges per mode, 2 ns then 126 ns apart: first-to-third spans 128 ns.
        "(" + " + ".join(
            f"(time > {t}n && time < {t + 1}n ? 3.3 : 0)" for t in (140, 142, 268, 420, 422, 548)
        ) + ")",
    ),
    ids=("stuck", "intermittent"),
)
def test_bad_divider_fails_the_count_and_keeps_both_currents(tmp_path, count):
    values, manifest = run(tmp_path, 2.0, count)
    assert values.keys() >= manifest["measure"].keys()
    failed = count_failures(values, manifest)
    for state in SHIFT:
        assert f"divide_{state}_min" in failed
    assert_currents(values)


def test_stage_probes_report_each_cumulative_ratio(tmp_path):
    divided = "(sin(6.283185307*time/64n) > 0 ? 3.3 : 0)"
    values, manifest = run(tmp_path, 2.0, "{run}*" + divided, "stages")
    assert values.keys() >= manifest["measure"].keys()
    assert count_failures(values, manifest) == []
    for i in range(1, 5):
        for state in SHIFT:
            assert values[f"divide_d{i}_{state}_min"] == pytest.approx(2**i, rel=0.01)
            assert values[f"divide_d{i}_{state}_max"] == pytest.approx(2**i, rel=0.01)


def test_time_matched_shifts_rebuild_from_the_archived_logs():
    record_id = "20261231-053822-2963a70"
    root = ROOT / "sim/benches/rf_sub/bank_supply"
    controls = root / "controls" / record_id

    def values(path):
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt") as stream:
            return runner.parse_measurements(stream.read())

    log = "tt_27c_3.30v.log"
    note = (controls / "time-matched-reference.md").read_text()
    for active_path, name, dummy_na, pair_na in (
        (root / "corners" / record_id / log, "reference", 437.39, 167.35),
        (controls / "fine" / f"{log}.gz", "reference-fine", 441.18, 166.55),
    ):
        active, ref = values(active_path), values(controls / name / f"{log}.gz")
        report = json.loads(
            gzip.decompress((controls / name / "klt-sim.report.json.gz").read_bytes())
        )
        deck = (controls / name / "tt_27c_3.30v.spice").read_bytes()
        assert report["units"][0]["deck_sha256"] == sha256(deck).hexdigest()
        assert bank_supply.archived_reference(name)["bank_supply.spice"].encode() in deck
        assert ref["enable_frac"] < 0.05 and ref["held_code"] == active["held_code"]
        for state, expected in (("dummy", dummy_na), ("pair", pair_na)):
            shift = (active[f"bus_{state}_a"] - ref[f"ref_{state}_a"]) * 1e9
            assert shift == pytest.approx(expected, abs=0.005)
            assert f"{expected:+.2f}" in note
