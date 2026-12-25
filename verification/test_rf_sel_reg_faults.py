# SPDX-License-Identifier: Apache-2.0
"""Negative controls for `verification/tb_rf_sel_reg.sv` (issue #77).

The testbench used to pass five injected RTL faults that would be bench-visible on
fabricated silicon (a stuck `CAL` bit disables calibration, swapped `RO3V3_EN` /
`RO6V0_EN` powers the wrong ring-oscillator bank), so its `PASS` alone did not
establish that the register drives its outputs. Each fault below is applied to a
temporary copy of `rtl/rf_sel_reg.sv` -- the committed RTL is only ever read --
and the copy must compile, fail under `vvp`, and fail on the check that covers
that fault: the first `FAIL: <tag>: <detail>` line must carry the fault's tag and
detail. A compile error or an unrelated failure is not a catch.

Every edit of a fault must match the copy's source text exactly once, so an RTL
refactor that moves past a control fails the test instead of quietly leaving the
fault unapplied.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "rtl" / "rf_sel_reg.sv"
TESTBENCH = ROOT / "verification" / "tb_rf_sel_reg.sv"

_FAIL_LINE = re.compile(r"^FAIL:\s*(\w+):\s*(.*)$", re.MULTILINE)


class FaultEditError(ValueError):
    """A fault's source text does not match the RTL exactly once."""


@dataclass(frozen=True)
class Fault:
    """One injected fault: `(old, new)` source edits, the testbench tag that must
    catch them, and the pattern the `FAIL:` detail must match."""

    name: str
    edits: tuple[tuple[str, str], ...]
    caught_by: str
    caught_detail: str


FAULTS = (
    Fault(
        name="cal_stuck_at_0",
        edits=(("assign cal_en_o   = ctrl_q[3];", "assign cal_en_o   = 1'b0;"),),
        caught_by="ctrl_pins",
        caught_detail=r"RF_CTRL write 0x08",
    ),
    Fault(
        name="ro_enables_swapped",
        edits=(
            ("assign ro3v3_en_o = ctrl_q[1];", "assign ro3v3_en_o = ctrl_q[2];"),
            ("assign ro6v0_en_o = ctrl_q[2];", "assign ro6v0_en_o = ctrl_q[1];"),
        ),
        caught_by="ctrl_pins",
        caught_detail=r"RF_CTRL write 0x02",
    ),
    Fault(
        name="unmapped_reads_return_ff",
        edits=(("default:      read_mux = 8'h00;", "default:      read_mux = 8'hFF;"),),
        caught_by="unmapped_read",
        caught_detail=r"address 0x03",
    ),
    Fault(
        name="write_0x40_hits_rf_ctrl",
        edits=(
            (
                "ADDR_RF_CTRL: ctrl_q    <= shreg_in[3:0];",
                "ADDR_RF_CTRL, 7'h40: ctrl_q    <= shreg_in[3:0];",
            ),
        ),
        caught_by="unmapped_write",
        caught_detail=r"address 0x40",
    ),
    Fault(
        name="bits_past_16_keep_shifting",
        edits=(
            ("if (sclk_rise && bit_cnt < 5'd16) begin", "if (sclk_rise) begin"),
            (
                "bit_cnt  <= bit_cnt + 5'd1;",
                "if (bit_cnt < 5'd16) bit_cnt  <= bit_cnt + 5'd1;",
            ),
        ),
        caught_by="long_frame",
        caught_detail=r"17-clock frame",
    ),
)


def _faulted(text: str, fault: Fault) -> str:
    """`text` with every edit of `fault` applied; each edit's source text must be
    found exactly once before any of them is applied."""
    for old, _ in fault.edits:
        found = text.count(old)
        if found != 1:
            raise FaultEditError(
                f"{fault.name}: edit source found {found} times, expected exactly once: {old!r}"
            )
    for old, new in fault.edits:
        text = text.replace(old, new)
    return text


def _run_testbench(rtl: Path, work: Path) -> subprocess.CompletedProcess[str]:
    """Compile `rtl` with the committed testbench in `work` and run it under `vvp`."""
    iverilog = shutil.which("iverilog")
    vvp = shutil.which("vvp")
    if iverilog is None or vvp is None:
        pytest.skip("iverilog/vvp not installed on PATH")

    sim_bin = work / "tb_rf_sel_reg.vvp"
    comp = subprocess.run(
        [
            iverilog,
            "-g2012",
            "-Wall",
            "-D",
            "USE_POWER_PINS",
            "-o",
            str(sim_bin),
            str(rtl),
            str(TESTBENCH),
        ],
        capture_output=True,
        text=True,
    )
    assert comp.returncode == 0, f"iverilog compile failed:\n{comp.stdout}\n{comp.stderr}"
    return subprocess.run([vvp, str(sim_bin)], capture_output=True, text=True)


@pytest.mark.parametrize("fault", FAULTS, ids=[fault.name for fault in FAULTS])
def test_injected_fault_is_caught_by_its_own_check(fault: Fault, tmp_path: Path) -> None:
    committed = RTL.read_bytes()
    copy = tmp_path / "rf_sel_reg.sv"
    copy.write_text(_faulted(committed.decode("utf-8"), fault), encoding="utf-8")

    run = _run_testbench(copy, tmp_path)
    output = run.stdout + run.stderr

    assert run.returncode != 0, f"vvp accepted the faulted RTL:\n{run.stdout}"
    match = _FAIL_LINE.search(output)
    assert match is not None, f"vvp exited {run.returncode} without a `FAIL:` line:\n{output}"
    tag, detail = match.groups()
    assert tag == fault.caught_by, (
        f"the fault was caught by `{tag}` (`{detail}`), expected `{fault.caught_by}`"
    )
    assert re.search(fault.caught_detail, detail), (
        f"`{tag}` failed on `{detail}`, expected it to name /{fault.caught_detail}/"
    )
    assert RTL.read_bytes() == committed, "the test modified the committed RTL"


def test_unmodified_copy_passes_the_same_harness(tmp_path: Path) -> None:
    """The harness is sound: the same compile-and-run path passes an untouched copy."""
    copy = tmp_path / "rf_sel_reg.sv"
    copy.write_bytes(RTL.read_bytes())

    run = _run_testbench(copy, tmp_path)
    assert run.returncode == 0, f"vvp failed the unmodified copy:\n{run.stdout}"
    assert "PASS: tb_rf_sel_reg verified" in run.stdout


def test_fault_edits_must_match_the_rtl_exactly_once() -> None:
    """A control whose source text is missing or ambiguous is refused, never skipped."""
    text = RTL.read_text(encoding="utf-8")
    for fault in FAULTS:
        old = fault.edits[0][0]
        assert text.count(old) == 1, f"{fault.name}: {old!r} found {text.count(old)} times"
        with pytest.raises(FaultEditError, match="found 0 times"):
            _faulted(text.replace(old, "", 1), fault)
        with pytest.raises(FaultEditError, match="found 2 times"):
            _faulted(f"{text}{old}\n", fault)
        assert _faulted(text, fault) != text, fault.name
