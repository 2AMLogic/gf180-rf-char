# SPDX-License-Identifier: Apache-2.0
"""Run the handoff-phase script against ideal sources in ngspice.

The fake bank has no PDK devices. Its select level dips for 0.3 ns after each
handoff by an amount set by the handoff's phase, so the test knows what every
swept phase must read.
"""

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sim"))
from benches.rf_sub import bank_handoff, bank_supply, bias  # noqa: E402
from harness import runner  # noqa: E402

PERIOD_NS = 3.2
#: The dip of the fake select level at phase 0 and half a period later.
DEEP, SHALLOW = 0.06, 0.0


def depth(phase: float) -> float:
    return (DEEP + SHALLOW) / 2 + (DEEP - SHALLOW) / 2 * math.cos(2 * math.pi * phase)


def fake_bank(period_ns: float, *, stuck_dummy: bool = False) -> str:
    """Ideal clock and drivers, and a select dip that depends on the handoff phase."""
    run = "(v(enable) > 1.6 ? 1 : 0)"
    turn = f"6.283185307*time/{period_ns}n"
    # Rising mid crossings fall on whole periods.
    clock = f"(1.65 + 1.65*sin({turn}))"
    mode = "(v(control) > 1.6 ? 1 : 0)"
    park = f"{bias.TARGET_A}*v(bias)/(189.5*3.3/{bias.MAX_CODE})"
    since = "(time - v(hand))"
    dip = (
        f"({since} > 0.3n && {since} < 0.6n ? 1 : 0)"
        f"*({(DEEP + SHALLOW) / 2} + {(DEEP - SHALLOW) / 2}"
        f"*cos(6.283185307*v(hand)/{period_ns}n))"
    )
    nodes = {
        "vs": "0",
        "xbank.aggr_raw": f"{run}*{clock}",
        "xbank.adrv_ctl": f"{run}*{'1' if stuck_dummy else mode}*{clock}",
        "xbank.adrv_0": f"{run}*(1-{mode})*{clock}",
        "xbank.ro_en": "v(enable)",
        "xbank.psel_0": f"v(vdd)*(1 - {dip})",
    }
    cards = [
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
        f"Bsink bus 0 I={park}",
    ]
    cards += [f"B{i} {node} 0 V={expr}" for i, (node, expr) in enumerate(nodes.items())]
    return "\n".join(cards)


def run(tmp_path: Path, **fake):
    manifest = json.loads(bank_handoff.experiment()["tb.json"])
    # 80 points per raw period resolve the 0.3 ns dip and the sine crossings.
    step = f"{PERIOD_NS / 80:g}n"
    lines = [
        line.replace("tran 5p ", f"tran {step} ").replace(" 0 5p uic", f" 0 {step} uic")
        for line in manifest["analyses"]
    ]
    lines += [f"let m_{k} = {v}\nprint m_{k}" for k, v in manifest["measure"].items()]
    deck = "\n".join(
        [
            "* fake bank",
            fake_bank(PERIOD_NS, **fake),
            ".control",
            "set numdgt=10",
            *lines,
            ".endc",
            ".end",
            "",
        ]
    )
    (tmp_path / "deck.spice").write_text(deck)
    done = subprocess.run(
        ["ngspice", "-b", "deck.spice"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=300,
    )
    log = done.stdout + done.stderr
    assert done.returncode == 0, log[-3000:]
    assert not runner.first_fatal_diagnostic(log), log[-3000:]
    return runner.parse_measurements(log), manifest


def failures(values, manifest):
    return [
        name
        for name, limit in manifest["checks"].items()
        if not limit.get("min", -1e30) <= values[name] <= limit.get("max", 1e30)
    ]


needs_ngspice = pytest.mark.skipif(
    shutil.which("ngspice") is None, reason="ngspice is not on this runner"
)


@needs_ngspice
def test_each_swept_phase_reads_its_own_dip(tmp_path):
    values, manifest = run(tmp_path)
    assert values.keys() >= manifest["measure"].keys()
    assert values["raw_hz"] == pytest.approx(1e9 / PERIOD_NS, rel=1e-4)
    for k, tag in enumerate(bank_handoff.SWEEP):
        phase = k / bank_handoff.PHASES
        assert values[f"phase_{tag}"] == pytest.approx(phase, abs=2e-3)
        assert values[f"select_{tag}_frac"] == pytest.approx(1 - depth(phase), abs=2e-3)
        if depth(phase) > 0.01:
            assert 0.3e-9 <= values[f"dip_{tag}_after_s"] <= 0.6e-9
    # Only the phases whose dip passes 5% miss the limit, and nothing else does.
    deep = [
        f"select_{tag}_frac"
        for k, tag in enumerate(bank_handoff.SWEEP)
        if depth(k / bank_handoff.PHASES) > 0.05
    ]
    assert deep and failures(values, manifest) == deep


@needs_ngspice
def test_the_recorded_handoff_is_replayed_at_its_own_phase(tmp_path):
    values, _ = run(tmp_path)
    # bank_supply hands off 100 lead-in periods after its dummy window opens.
    recorded_ns = bank_handoff.DUMMY_OPENS_NS + bank_supply.OBSERVE_PERIODS * PERIOD_NS
    assert values["handoff_recorded_s"] == pytest.approx(recorded_ns * 1e-9, rel=1e-5)
    phase = (recorded_ns / PERIOD_NS) % 1
    assert values["phase_recorded"] == pytest.approx(phase, abs=2e-3)
    assert values["select_recorded_frac"] == pytest.approx(1 - depth(phase), abs=2e-3)
    assert values["phase_early_error"] == pytest.approx(0, abs=2e-3)
    assert values["early_minus_recorded_frac"] == pytest.approx(0, abs=2e-3)
    assert values["select_before_frac"] == pytest.approx(1, abs=1e-6)


@needs_ngspice
def test_a_dummy_driver_that_keeps_running_fails_the_handoff(tmp_path):
    values, manifest = run(tmp_path, stuck_dummy=True)
    assert "inactive_dummy_max_frac" in failures(values, manifest)


def test_both_benches_share_the_switching_bank_circuit_and_trim():
    supply = bank_supply.experiment()
    trim = bank_supply.trim(False)
    for bench, (step, reltol) in bank_handoff.SETTINGS.items():
        files = bank_handoff.experiment(bench)
        manifest = json.loads(files["tb.json"])
        assert files["bank_supply.spice"] == supply["bank_supply.spice"]
        assert manifest["name"] == f"rf_sub_{bench}"
        assert manifest["options"] == ["klu", "method=gear", f"reltol={reltol}"]
        start = manifest["analyses"].index(trim[0])
        assert manifest["analyses"][start : start + len(trim)] == trim
        transients = [a for a in manifest["analyses"] if a.startswith(f"tran {step} ")]
        # The lead-in, the recorded handoff, twelve phases and the early replay.
        assert len(transients) == 1 + len(bank_handoff.HANDOFFS)
        assert manifest["checks"]["select_recorded_frac"] == {"min": 0.95}


@pytest.mark.parametrize("bench", bank_handoff.SETTINGS)
def test_the_committed_testbench_is_the_generated_one(bench):
    directory = ROOT / "sim/benches/rf_sub" / bench / "testbench"
    for name, content in bank_handoff.experiment(bench).items():
        assert (directory / name).read_text() == content
