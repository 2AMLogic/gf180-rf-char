#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the RF-INFRA clocking bench and append its evidence record.

    python3 sim/benches/rf_infra/clocking/run.py            # run, write a record
    python3 sim/benches/rf_infra/clocking/run.py --check    # replay, compare with the
                                                             # latest record, write nothing

The bench (`verification/tb_rf_infra_clocking.sv`, iverilog) checks the two
shared digital blocks `RF-INFRA` taps on the Run 3 die -- `cbcm_drive` and
`freq_counter` -- against the `RF-INFRA` row of `spec/structure-map.md`. The
RTL is `gf180-ws-run3`'s at the commit `spec/0002-reuse.md` pins
(`WS_RUN3_PIN`), never copied here: each file is read from a checkout of
that repository (`$GF180_WS_RUN3_ROOT`, else the sibling directory
`../gf180-ws-run3`) with `git show <pin>:<file>`, never from its working
tree, so the bench runs the same bytes wherever that checkout is parked. A
checkout without the commit exits 2. The record pins the exact bytes it ran
(SHA-256 of both RTL files and of the testbench).

Record format: the harness's. The evidence block is
`harness.evidence.RfCharExtensions` (structure, question, on-die reference,
claim scope `digital-function`), the id is `report.format_record_id` of the
run's git provenance, and the write is exclusive (append-only).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "sim"))
from harness import report as report_mod  # noqa: E402
from harness.evidence import RfCharExtensions  # noqa: E402

EXPERIMENT = "clocking"
TESTBENCH = ROOT / "verification" / "tb_rf_infra_clocking.sv"
RTL_FILES = ("src/cbcm_drive.sv", "src/freq_counter.sv")
WS_RUN3_PIN = "9da01f3356076d89fffafebddceb0f9e1d7e7cbe"
CLK_HZ = 25_000_000.0

#: The `RF-INFRA` row: f_CBCM = f_CLK / (2 * eff_div) from the 6.25 MHz
#: ceiling down to 190.7 Hz, with strict non-overlap; the counter's self-test
#: count equals its gate.
FLOOR_HZ = 190.7
CEILING_HZ = 6_250_000.0

_MEAS_RE = re.compile(r"^MEAS (\w+)=(-?\d+)$", re.M)


class PinMissing(LookupError):
    """The checkout does not hold `WS_RUN3_PIN`, so there are no bytes to run."""


def pinned_rtl(root: Path) -> dict[str, bytes]:
    """`RTL_FILES` as they are at `WS_RUN3_PIN` in the `root` checkout, each
    read with `git show` -- never from the working tree.

    Raises `PinMissing` when the checkout does not hold the commit."""
    sources: dict[str, bytes] = {}
    for name in RTL_FILES:
        proc = subprocess.run(
            ["git", "-C", str(root), "show", f"{WS_RUN3_PIN}:{name}"],
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            raise PinMissing(
                f"gf180-ws-run3 checkout {root} does not hold commit {WS_RUN3_PIN}"
            )
        sources[name] = proc.stdout
    return sources


def ws_run3_root() -> Path | None:
    """The `gf180-ws-run3` checkout the bench reads `WS_RUN3_PIN` from, or
    `None` when there is none: `$GF180_WS_RUN3_ROOT` when it names an
    existing directory, else `gf180-ws-run3` beside the main checkout (a Loom
    worktree lives under `.loom/worktrees/`, so the sibling directory is
    looked up next to the repository's common git directory). Only a checkout
    that yields the pinned files qualifies; having them on disk is not
    enough."""
    import os

    override = os.environ.get("GF180_WS_RUN3_ROOT")
    if override and Path(override).is_dir():
        candidates = [Path(override)]
    else:
        common = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        ).stdout.strip()
        candidates = (
            [Path(common).resolve().parent.parent / "gf180-ws-run3"] if common else []
        )
    for path in candidates:
        try:
            pinned_rtl(path)
        except PinMissing:
            continue
        return path
    return None


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage_rtl(root: Path, workdir: Path) -> tuple[list[Path], dict[str, str]]:
    """Write the pinned RTL under `workdir`; returns the paths to compile
    with the SHA-256 of each."""
    staged: list[Path] = []
    inputs: dict[str, str] = {}
    for name, data in pinned_rtl(root).items():
        path = workdir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        staged.append(path)
        inputs[name] = hashlib.sha256(data).hexdigest()
    return staged, inputs


def _tool_version(name: str, args: list[str]) -> str:
    out = subprocess.run(
        [name, *args], capture_output=True, text=True, check=True
    ).stdout
    return out.strip().splitlines()[0]


def run(root: Path, workdir: Path) -> tuple[dict[str, int], str, dict]:
    """Compile and run the bench; returns (measurements, transcript, inputs)."""
    sources, inputs = stage_rtl(root, workdir)
    binary = workdir / "tb_rf_infra_clocking.vvp"
    compile_cmd = [
        "iverilog",
        "-g2012",
        "-o",
        str(binary),
        *map(str, sources),
        str(TESTBENCH),
    ]
    subprocess.run(compile_cmd, capture_output=True, text=True, check=True)
    proc = subprocess.run(
        ["vvp", str(binary)], capture_output=True, text=True, check=False
    )
    transcript = proc.stdout + proc.stderr
    measurements = {name: int(value) for name, value in _MEAS_RE.findall(proc.stdout)}
    inputs["verification/tb_rf_infra_clocking.sv"] = sha256(TESTBENCH)
    return measurements, transcript, inputs


def evaluate(
    measurements: dict[str, int],
) -> tuple[list[str], dict[str, tuple[float, float, float]]]:
    """The bench's own checks as the record's limits.

    Returns (failures, frequencies). A setting's count is exact to within half
    a period over its gate, so its frequency is the band
    [count / (gate + period / 2), count / (gate - period / 2)] * f_CLK around
    the estimate count / gate * f_CLK; the map's endpoints must lie in the
    bands of `div2` (6.25 MHz) and `div65535` (190.7 Hz).
    """
    failures: list[str] = []
    bands: dict[str, tuple[float, float, float]] = {}
    if "selftest_count" not in measurements or measurements.get(
        "selftest_count"
    ) != measurements.get("selftest_gate"):
        failures.append(
            f"self-test count {measurements.get('selftest_count')} != gate "
            f"{measurements.get('selftest_gate')} (known-CLK self-test count)"
        )
    if measurements.get("nonoverlap_violations") != 0:
        failures.append(
            f"phi1 and phi2 overlapped on {measurements.get('nonoverlap_violations')} CLK cycles"
        )
    if measurements.get("width_errors") != 0:
        failures.append(
            f"{measurements.get('width_errors')} phase widths or dead times differ from "
            "eff_high / eff_dead"
        )
    if not measurements.get("phases_judged"):
        failures.append("the width monitor judged no phase")
    tags = sorted(
        {
            name.removeprefix("count_")
            for name in measurements
            if name.startswith("count_")
        }
    )
    for tag in tags:
        count, gate, period = (
            measurements.get(f"count_{tag}"),
            measurements.get(f"gate_{tag}"),
            measurements.get(f"period_{tag}"),
        )
        if None in (count, gate, period) or gate <= 0 or period <= 0:
            failures.append(f"{tag}: incomplete measurement")
            continue
        error_cycles = count * period - gate
        if not -period / 2 <= error_cycles <= period / 2:
            failures.append(
                f"{tag}: count * period off the gate by {error_cycles} cycles (half a period "
                f"is {period / 2:g})"
            )
        bands[tag] = (
            count * CLK_HZ / (gate + period / 2),
            count * CLK_HZ / gate,
            count * CLK_HZ / (gate - period / 2),
        )
    for tag, target, name in (
        ("div2", CEILING_HZ, "the 6.25 MHz ceiling"),
        ("div65535", FLOOR_HZ, "the 190.7 Hz floor"),
    ):
        if tag in bands and not bands[tag][0] <= target <= bands[tag][2]:
            failures.append(
                f"{tag}: f_CBCM band [{bands[tag][0]:.3f}, {bands[tag][2]:.3f}] Hz does not "
                f"contain {name}"
            )
    return failures, bands


def write_record(
    measurements: dict[str, int],
    frequencies: dict[str, tuple[float, float, float]],
    transcript: str,
    inputs: dict[str, str],
    failures: list[str],
) -> Path:
    git = report_mod.git_provenance(ROOT)
    started = _dt.datetime.now(_dt.UTC)
    record_id = report_mod.format_record_id(git["short"], started)
    experiment_dir = HERE
    bundle = experiment_dir / report_mod.EVIDENCE_DIR / record_id
    bundle.mkdir(parents=True, exist_ok=False)
    try:
        (bundle / "transcript.log").write_text(transcript)
        (bundle / "inputs.sha256.json").write_text(json.dumps(inputs, indent=2) + "\n")
        evidence = RfCharExtensions(
            claim_scope="digital-function",
            structure_id="RF-INFRA",
            question=(
                "Does the shared CBCM clock generator deliver f_CLK / (2 * eff_div) from the "
                "6.25 MHz ceiling down to 190.7 Hz with strictly non-overlapping phases of the "
                "programmed widths, and does the gated frequency counter return exactly its gate "
                "when told to count the known CLK?"
            ),
            on_die_reference=(
                "the known CLK self-test count: the counter, told to count the 25 MHz die clock "
                "itself over GATE_LEN cycles, must return GATE_LEN"
            ),
            data_provenance=(
                "simulated: iverilog RTL simulation of gf180-ws-run3 src/cbcm_drive.sv and "
                "src/freq_counter.sv at the commit spec/0002 pins for the shared Run 3 die "
                f"({WS_RUN3_PIN}) with verification/tb_rf_infra_clocking.sv"
            ),
            extra={
                "RTL source": f"gf180-ws-run3 commit {WS_RUN3_PIN} (the spec/0002 pin), each "
                "file read with `git show` from a checkout holding that commit, never its "
                "working tree; SHA-256 of each file in inputs.sha256.json",
                "iverilog": _tool_version("iverilog", ["-V"]),
            },
            notes=[
                "f_CBCM per divider setting is count / gate with the 25 MHz CLK; the count "
                "agrees with the gate to within half a period at every setting, so the band is "
                "the estimate's quantization, not a drift: the cycle-exact width monitor is "
                "what pins f_CBCM = f_CLK / (2 * eff_div).",
                "eff_div runs over [2..65535]: DIV is 16 bits and DEAD 8 bits, so the map's "
                "eff_div = 65536 endpoint is one beyond the DIV register (190.738 Hz vs "
                "190.735 Hz; both round to the map's 190.7 Hz).",
                "Supersedes record 20261208-031002-c86eadd, whose Claim and Note printed the "
                "eff_div = 65535 frequency as 190.754 Hz; 25e6 / (2 * 65535) = 190.738 Hz. "
                "Only that hardcoded figure changed; the measured counts are the same.",
                (
                    "Supersedes record 20261209-234508-8394c2b, which ran against the "
                    "gf180-ws-run3 working tree (`484bf4f`, after `972221e` rewrote both "
                    "files) and so pinned `src/cbcm_drive.sv` `8a0ce4ed0fea7f04` and "
                    "`src/freq_counter.sv` `27beed7ec28ce694`: bytes spec/0002 does not "
                    f"pin. Both files are read at the spec/0002 pin {WS_RUN3_PIN} instead; "
                    "with the testbench of that record (`6f3a18b3e3d4367d`) the pinned "
                    "bytes give the same 46 `MEAS` values (`run.py --check` reproduced "
                    "them before the first record against the pin was written). That "
                    "record and its `corners/` bundle are kept."
                ),
            ],
        )
        evidence.validate()
        lines = [
            f"# {record_id}",
            "",
            f"**Status**: {'pass' if not failures else 'fail'}",
            f"**Experiment**: benches/rf_infra/{EXPERIMENT} (digital, iverilog)",
            f"**Started (UTC)**: {started.isoformat()}",
            "",
            "**Claim**: At the RTL level the shared cbcm_drive makes f_CBCM = f_CLK / (2 * "
            "eff_div) from 6.25 MHz (eff_div = 2) to 190.738 Hz (eff_div = 65535) with "
            "strictly non-overlapping phases of the programmed widths, and the shared "
            "freq_counter returns exactly its gate when counting the known CLK. This is a "
            "digital functional check; it is not a claim about silicon, timing closure or "
            "PDK model accuracy.",
            "",
            "## Evidence",
            *evidence.render_lines(),
            "- **Inputs**: "
            + ", ".join(f"`{name}` `{digest[:16]}`" for name, digest in inputs.items()),
            "",
            "## Result",
        ]
        if failures:
            lines += ["**FAIL**", *(f"- {failure}" for failure in failures)]
        else:
            lines.append(
                "**PASS** — self-test count equals the gate; every divider setting "
                "counts its gate to within half a period; no phase overlap; every "
                "judged phase width and dead time matches its programmed value."
            )
        lines += [
            "",
            "| Setting | eff_div | count | gate (CLK cycles) | f_CBCM (Hz) | band (Hz) |",
            "|---|---:|---:|---:|---:|---|",
        ]
        for tag, (low, estimate, high) in frequencies.items():
            lines.append(
                f"| {tag} | {measurements[f'period_{tag}'] // 2} | "
                f"{measurements[f'count_{tag}']} | {measurements[f'gate_{tag}']} | "
                f"{estimate:.3f} | [{low:.3f}, {high:.3f}] |"
            )
        lines += [
            "",
            f"- Self-test: counted {measurements.get('selftest_count')} for a gate of "
            f"{measurements.get('selftest_gate')} CLK cycles.",
            f"- Non-overlap violations: {measurements.get('nonoverlap_violations')}; width or "
            f"dead-time errors: {measurements.get('width_errors')} over "
            f"{measurements.get('phases_judged')} judged phases.",
            "",
            "## Raw measurements",
            "",
            "The testbench's `MEAS` lines, verbatim (`--check` replays and compares them):",
            "",
            "```",
            *(f"MEAS {name}={value}" for name, value in measurements.items()),
            "```",
            "",
            "## Environment",
            f"- iverilog: {evidence.extra['iverilog']}",
            f"- git: {git['short']} on {git['branch']}"
            + (" (dirty)" if git["dirty"] else ""),
            f"- Transcript and input digests: `corners/{record_id}/`",
            "",
        ]
        records_dir = experiment_dir / report_mod.RECORDS_DIR
        records_dir.mkdir(parents=True, exist_ok=True)
        path = records_dir / f"{record_id}.md"
        with open(path, "x", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
    except BaseException as exc:
        report_mod.mark_incomplete(
            bundle, f"record aborted: {type(exc).__name__}: {exc}"
        )
        raise
    report_mod.finalize_bundle(bundle)
    return path


def latest_record() -> dict[str, int] | None:
    records_dir = HERE / report_mod.RECORDS_DIR
    records = sorted(records_dir.glob("*.md")) if records_dir.is_dir() else []
    if not records:
        return None
    return {
        name: int(value) for name, value in _MEAS_RE.findall(records[-1].read_text())
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="replay and compare every measurement with the latest record",
    )
    args = parser.parse_args()
    root = ws_run3_root()
    if root is None:
        print(
            f"no gf180-ws-run3 checkout holds the pinned commit {WS_RUN3_PIN}: point "
            "GF180_WS_RUN3_ROOT at one that does",
            file=sys.stderr,
        )
        return 2
    if shutil.which("iverilog") is None or shutil.which("vvp") is None:
        print("iverilog/vvp not on PATH", file=sys.stderr)
        return 2
    measurements, transcript, inputs = run(root, HERE / "_build")
    if "PASS: tb_rf_infra_clocking verified" not in transcript:
        print(transcript[-3000:], file=sys.stderr)
        print("FAIL: the testbench did not pass", file=sys.stderr)
        return 1
    failures, frequencies = evaluate(measurements)
    if args.check:
        recorded = latest_record()
        if recorded is None:
            print("no record to check against", file=sys.stderr)
            return 1
        if recorded != measurements:
            print("measurements differ from the latest record:", file=sys.stderr)
            for name in sorted(set(recorded) | set(measurements)):
                if recorded.get(name) != measurements.get(name):
                    print(
                        f"  {name}: {recorded.get(name)} -> {measurements.get(name)}",
                        file=sys.stderr,
                    )
            return 1
        print(f"reproduced {len(measurements)} measurements of the latest record")
        return 0
    path = write_record(measurements, frequencies, transcript, inputs, failures)
    print(f"wrote {path}")
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
