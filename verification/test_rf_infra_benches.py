# SPDX-License-Identifier: Apache-2.0
"""Pytest suite for the `RF-INFRA` deliverables of issue #8: the
`layout/rf_infra/` generator (deterministic, `klt drc` clean and `klt lvs`
matched on every cell), the bench netlist fragments rendered from it, the
evidence records of the four `sim/benches/rf_infra/` benches, and the
clocking bench's evaluation.

The simulator itself is not launched here: the records under
`sim/benches/rf_infra/*/records/` are the append-only evidence of runs made
through `klt sim` on the batch fleet, and these tests pin what makes that
evidence trustworthy -- the committed inputs hash to what each record says
it ran, a layout change cannot reach a bench fragment without re-rendering
it, and a layout change cannot land without passing DRC and LVS again.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SIM_DIR = ROOT / "sim"
LAYOUT_DIR = ROOT / "layout" / "rf_infra"
BUILD_DIR = LAYOUT_DIR / "build"
BENCH_DIR = SIM_DIR / "benches" / "rf_infra"
sys.path.insert(0, str(SIM_DIR))

from harness import testbench as tb_mod  # noqa: E402

NGSPICE_EXPERIMENTS = ("bus_leakage", "bus_on_state", "cbcm_floor")
CELLS = ("cbcm_blank_pair", "bus_isolate", "bus_isolate_bank")


def _klt_python() -> str:
    """The Python paired with `klt` (it carries `klayout.db`)."""
    klt_bin = shutil.which("klt")
    if klt_bin is not None:
        candidate = Path(klt_bin).resolve().with_name("python")
        if candidate.exists():
            return str(candidate)
    return sys.executable


def _clocking():
    spec = importlib.util.spec_from_file_location(
        "rf_infra_clocking", BENCH_DIR / "clocking" / "run.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _recorded_measurements(record: Path) -> dict[str, int]:
    block = re.search(r"```\n(MEAS .*?)```", record.read_text(), re.S)
    assert block, record.name
    return {
        name: int(value)
        for name, value in re.findall(r"^MEAS (\w+)=(-?\d+)$", block.group(1), re.M)
    }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=bench",
            "-c",
            "user.email=bench@localhost",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _scratch_checkout(path: Path, files: dict[str, bytes], message: str) -> None:
    for name, data in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_bytes(data)
    _git(path, "init", "-q")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", message)


def _spec_reuse_pin() -> str:
    """The one commit `spec/0002-reuse.md` pins both instruments at."""
    pin = re.search(
        r"`([0-9a-f]{40})`, `src/freq_counter\.sv`, `src/cbcm_drive\.sv`",
        (ROOT / "spec" / "0002-reuse.md").read_text(),
    )
    assert pin, "spec/0002-reuse.md no longer names one commit for both instruments"
    return pin.group(1)


# ---------------------------------------------------------------------------
# Layout generator
# ---------------------------------------------------------------------------
def test_generator_is_deterministic_and_matches_the_committed_build() -> None:
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    script = (
        "import json, sys, tempfile\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(LAYOUT_DIR)!r})\n"
        "import generate\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    m = generate.build(Path(td))\n"
        "    print(json.dumps(m))\n"
    )
    proc = subprocess.run(
        [_klt_python(), "-c", script], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, f"generate.build failed:\n{proc.stdout}\n{proc.stderr}"
    fresh = json.loads(proc.stdout.strip().splitlines()[-1])
    committed = json.loads((BUILD_DIR / "manifest.json").read_text())
    assert fresh["gds_sha256"] == committed["gds_sha256"]
    assert fresh["spice_sha256"] == committed["spice_sha256"]
    assert tuple(fresh["cells"]) == CELLS
    for cell in CELLS:
        assert fresh["cells"][cell]["standalone_gds_sha256"] == (
            committed["cells"][cell]["standalone_gds_sha256"]
        ), cell
    assert _sha256((BUILD_DIR / "rf_infra.gds").read_bytes()) == committed["gds_sha256"]
    assert _sha256((BUILD_DIR / "rf_infra.spice").read_bytes()) == committed["spice_sha256"]


def test_committed_verification_records_drc_clean_and_lvs_match_per_cell() -> None:
    rep = json.loads((BUILD_DIR / "verification.json").read_text())
    manifest = json.loads((BUILD_DIR / "manifest.json").read_text())
    assert rep["structure_id"] == "RF-INFRA" and tuple(rep["cells"]) == CELLS
    assert rep["gds_sha256"] == manifest["gds_sha256"]
    assert rep["spice_sha256"] == manifest["spice_sha256"]
    assert rep["klt"]["pinned_commit"] == json.loads(
        (ROOT / "layout" / "toolchain.json").read_text()
    )["klt_last_verified_commit"]
    assert rep["deterministic"].startswith("two builds hash identically")
    for cell in CELLS:
        assert rep["drc"][cell]["status"] == "clean", cell
        assert rep["drc"][cell]["violations"] == 0, cell
        assert rep["drc"][cell]["rules_checked"] > 0, cell
        lvs = rep["lvs"][cell]
        assert lvs["status"] == "match" and lvs["error_count"] == 0, cell
        for kind in ("nets", "devices", "pins"):
            counts = lvs["counts"][kind]
            assert counts["layout"] == counts["reference"] == counts["matched"] > 0, (
                f"{cell}: {kind}"
            )
        assert lvs["fault_control"]["status"] == "mismatch", cell
        assert lvs["fault_control"]["error_count"] > 0, cell


def test_rf_infra_cells_pass_drc_and_lvs_now() -> None:
    """The acceptance criterion, re-run: every cell `klt drc` clean on its own
    and `klt lvs` matched against the generator's netlist, each with a fault
    control that must mismatch."""
    if shutil.which("klt") is None:
        pytest.skip("klt binary not on PATH")
    with subprocess.Popen(
        [_klt_python(), str(LAYOUT_DIR / "verify.py")],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as proc:
        out, _ = proc.communicate()
    assert proc.returncode == 0, f"verify.py failed:\n{out[-3000:]}"
    assert "DRC clean, LVS match, 3 fault controls mismatch" in out
    test_committed_verification_records_drc_clean_and_lvs_match_per_cell()


def test_each_cell_carries_its_on_die_reference() -> None:
    spice = (BUILD_DIR / "rf_infra.spice").read_text()
    pair = _subckt(spice, "cbcm_blank_pair")
    # The blank-vs-blank pair: two identical no-DUT branches, each behind its
    # own Kelvin force/sense tap, on the same phases.
    for side in ("a", "b"):
        assert any(line.startswith(f"Rkelvin_{side} ") for line in pair), side
        assert any(line.startswith(f"Xmp_{side} dut_node" if side == "a" else
                                    f"Xmp_{side} ref_node") for line in pair), side
        assert any(line.startswith(f"Xmn_{side} ") for line in pair), side
    assert "dut_node" in "\n".join(pair) and "ref_node" in "\n".join(pair)
    gate_a = next(line for line in pair if line.startswith("Xmp_a "))
    gate_b = next(line for line in pair if line.startswith("Xmp_b "))
    assert gate_a.split()[-4:] == gate_b.split()[-4:]  # same sizing: a matched pair
    leaf = _subckt(spice, "bus_isolate")
    assert [line.split()[0] for line in leaf if line.startswith("X")] == ["Xmn", "Xmp"]
    bank = _subckt(spice, "bus_isolate_bank")
    switches = [line for line in bank if line.startswith("Xsw_")]
    assert [line.split()[1] for line in switches] == [
        f"pad_{line}" for line in ("f1", "s1", "f2", "s2", "f3", "s3", "f4", "s4")
    ]
    # One break-before-make enable pair for the whole bank; the open-bus code
    # (both off) is the bank's on-die reference.
    assert all(line.split()[3:5] == ["en_n", "en_p"] for line in switches)
    assert "guard" in bank[0].split()


# ---------------------------------------------------------------------------
# Bench fragments
# ---------------------------------------------------------------------------
def test_bench_fragments_are_rendered_from_the_generator_netlist() -> None:
    proc = subprocess.run(
        [sys.executable, str(BENCH_DIR / "render.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stale bench fragment:\n{proc.stdout}{proc.stderr}"


def _subckt(spice: str, name: str) -> list[str]:
    match = re.search(rf"^\.subckt {name}\b.*?^\.ends", spice, re.S | re.M)
    assert match, name
    return match.group(0).splitlines()


def test_bench_fragment_inlines_the_lvs_matched_cell_and_marks_its_reference() -> None:
    layout_spice = (BUILD_DIR / "rf_infra.spice").read_text()
    uses = {
        "cbcm_floor": ("cbcm_blank_pair",),
        "bus_leakage": ("bus_isolate", "bus_isolate_bank"),
        "bus_on_state": ("bus_isolate", "bus_isolate_bank"),
    }
    for slug, cells in uses.items():
        text = (BENCH_DIR / slug / "testbench" / f"{slug}.spice").read_text()
        assert "GENERATED by" in text.splitlines()[0]
        assert "On-die reference:" in text, slug
        assert "rm2 l=" not in text, f"{slug}: the LVS resistor card is not ngspice"
        for cell in cells:
            for line in _subckt(layout_spice, cell):
                if line.startswith(("Xmn", "Xmp", "Xsw_")):
                    assert line in text, f"{slug}: {line}"
        for other in set(CELLS) - set(cells):
            assert f".subckt {other} " not in text, f"{slug} carries {other}"
    kelvin = (BENCH_DIR / "cbcm_floor" / "testbench" / "cbcm_floor.spice").read_text()
    assert "Xkelvin_a fa sa rm2 r_length=2u r_width=0.4u" in kelvin


def test_every_ngspice_bench_has_a_record_of_the_committed_inputs() -> None:
    for slug in NGSPICE_EXPERIMENTS:
        tb = tb_mod.load(BENCH_DIR / slug)
        records = sorted((BENCH_DIR / slug / "records").glob("*.md"))
        assert records, slug
        latest = records[-1].read_text()
        assert "**Status**: characterized" in latest, slug
        assert f"**Manifest SHA-256**: `{_sha256(tb.manifest_bytes)}`" in latest, (
            f"{slug}: tb.json changed since {records[-1].name}; run the bench again"
        )
        assert f"**Netlist fragment SHA-256**: `{_sha256(tb.netlist_bytes)}`" in latest, (
            f"{slug}: {slug}.spice changed since {records[-1].name}; run the bench again"
        )
        bundle = BENCH_DIR / slug / "corners" / records[-1].stem
        assert (bundle / "klt-sim-report.json").is_file(), slug
        report = json.loads((bundle / "klt-sim-report.json").read_text())
        assert report["backend"] == "batch" and report["status"] == "pass", slug
        assert report["errored"] == 0 and report["timed_out"] == 0, slug
        remote = report["environment"]["remote"]
        assert remote["provider"] == "aws-batch-fleet" and remote["job_id"], slug
        assert remote["worker_environment"]["pdk"]["stamp_text"] == (
            "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"
        )
        for line in latest.splitlines():
            if line.startswith("- `") and " ok: log `" in line:
                log = re.search(r"log `([^`]+)`", line).group(1)
                deck = re.search(r"deck `([^`]+)`", line).group(1)
                assert (BENCH_DIR / slug / log).is_file(), (slug, log)
                assert (BENCH_DIR / slug / deck).is_file(), (slug, deck)


def test_recorded_grids_are_complete_and_above_their_floors() -> None:
    leakage = (BENCH_DIR / "bus_leakage" / "records").glob("*.md")
    text = sorted(leakage)[-1].read_text()
    assert "45 of 45 requested points completed" in text
    assert "Full PVT matrix." in text
    assert "`leak_guard`: min 0 (@tt_-40c_2.97v), max 0" in text
    floor = sorted((BENCH_DIR / "cbcm_floor" / "records").glob("*.md"))[-1]
    text = floor.read_text()
    assert "655 of 655 requested points completed" in text
    assert "**Supersedes**: 20261208-030539-c86eadd" in text
    first = (BENCH_DIR / "cbcm_floor" / "records" / "20261208-030539-c86eadd.md").read_text()

    def stat_lines(record: str) -> list[str]:
        return [line for line in record.splitlines() if " dc_err**: " in line]

    # The same seeds on two batch jobs: every printed statistic repeats.
    assert len(stat_lines(text)) == 5 and stat_lines(text) == stat_lines(first)
    samples = (BENCH_DIR / "cbcm_floor" / "corners" / floor.stem).joinpath(
        "samples.csv"
    ).read_text().splitlines()
    assert samples[0] == "base_corner,seed,control,corner_id,status,dc_err"
    assert len(samples) == 1 + 655
    assert sum(line.split(",")[2] == "1" for line in samples[1:]) == 15
    assert all(line.split(",")[4] == "ok" for line in samples[1:])
    assert "control spread 0.000000e+00 over 3 mismatch-off samples" in text
    assert "- git: " in text and "(dirty)" not in text
    # The mismatch floor must stay far under the smallest DUT the map
    # qualifies (tens of fF); a value near it would end the 10x rule.
    for base in ("tt", "ff", "ss", "fs", "sf"):
        three_sigma = float(
            re.search(rf"\*\*{base} dc_err\*\*:.*?3 sigma ([0-9.e+-]+)", text).group(1)
        )
        assert 1e-19 < three_sigma < 1e-15, base


# ---------------------------------------------------------------------------
# Clocking bench (digital)
# ---------------------------------------------------------------------------
def test_clocking_record_passes_its_evaluation() -> None:
    clocking = _clocking()
    record = sorted((BENCH_DIR / "clocking" / "records").glob("*.md"))[-1]
    text = record.read_text()
    assert "**Status**: pass" in text and "**PASS**" in text
    assert "**Claim scope**: digital-function" in text
    measurements = _recorded_measurements(record)
    assert measurements["selftest_count"] == measurements["selftest_gate"] == 1000
    failures, bands = clocking.evaluate(measurements)
    assert failures == []
    assert bands["div2"][0] <= clocking.CEILING_HZ <= bands["div2"][2]
    assert bands["div65535"][0] <= clocking.FLOOR_HZ <= bands["div65535"][2]
    assert bands["div2"][1] == pytest.approx(6.25e6, rel=1e-3)
    # 40 counts over the gate: the estimate is one count wide, so the floor
    # is judged by its band, which is what the record tabulates.
    assert bands["div65535"][2] - bands["div65535"][0] < 2 * clocking.FLOOR_HZ / 40
    inputs = json.loads(
        (BENCH_DIR / "clocking" / "corners" / record.stem / "inputs.sha256.json").read_text()
    )
    assert inputs["verification/tb_rf_infra_clocking.sv"] == _sha256(
        (ROOT / "verification" / "tb_rf_infra_clocking.sv").read_bytes()
    ), "the testbench changed since the record; run the bench again"


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"selftest_count": 999}, "self-test count 999 != gate 1000"),
        ({"nonoverlap_violations": 3}, "overlapped on 3 CLK cycles"),
        ({"width_errors": 2}, "2 phase widths or dead times differ"),
        ({"phases_judged": 0, "phases_judged_div2": 0}, "judged no phase"),
        ({"count_div2": 1003}, "div2: count * period off the gate"),
        ({"gate_div65535": 1}, "div65535: f_CBCM band"),
        ({"count_div3": None}, "div3: incomplete measurement"),
    ],
)
def test_clocking_evaluation_catches_a_broken_generator(
    change: dict[str, object], fragment: str
) -> None:
    clocking = _clocking()
    record = sorted((BENCH_DIR / "clocking" / "records").glob("*.md"))[-1]
    measurements = {**_recorded_measurements(record), **change}
    failures, _ = clocking.evaluate(measurements)
    assert any(fragment in failure for failure in failures), failures


def test_clocking_bench_replays_and_matches_its_record() -> None:
    clocking = _clocking()
    root = clocking.ws_run3_root()
    if root is None or shutil.which("iverilog") is None or shutil.which("vvp") is None:
        pytest.skip("gf180-ws-run3 checkout holding the pin or iverilog not available")
    proc = subprocess.run(
        [sys.executable, str(BENCH_DIR / "clocking" / "run.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"
    assert "reproduced" in proc.stdout
    record = sorted((BENCH_DIR / "clocking" / "records").glob("*.md"))[-1]
    inputs = json.loads(
        (BENCH_DIR / "clocking" / "corners" / record.stem / "inputs.sha256.json").read_text()
    )
    # The RTL is read at the spec's pinned commit, never copied and never
    # taken from a working tree: the record names exactly the bytes the pin
    # holds, wherever the checkout is parked.
    for name in clocking.RTL_FILES:
        pinned = subprocess.run(
            ["git", "-C", str(root), "show", f"{_spec_reuse_pin()}:{name}"],
            capture_output=True,
            check=True,
        ).stdout
        assert inputs[name] == _sha256(pinned), (
            f"{name}: the record does not pin the bytes at the spec/0002 commit; "
            "run the bench again"
        )


def test_clocking_bench_pins_the_commit_spec_0002_pins() -> None:
    assert _clocking().WS_RUN3_PIN == _spec_reuse_pin(), (
        "run.py's WS_RUN3_PIN and the spec/0002 reuse pin have drifted apart"
    )


def test_clocking_bench_refuses_a_checkout_without_the_pinned_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clocking = _clocking()
    checkout = tmp_path / "ws-run3"
    _scratch_checkout(
        checkout,
        {name: b"module stand_in; endmodule\n" for name in clocking.RTL_FILES},
        "other bytes on disk, but not the pin",
    )
    monkeypatch.setenv("GF180_WS_RUN3_ROOT", str(checkout))
    proc = subprocess.run(
        [sys.executable, str(BENCH_DIR / "clocking" / "run.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2, f"{proc.stdout}\n{proc.stderr}"
    assert clocking.WS_RUN3_PIN in proc.stderr
    assert clocking.ws_run3_root() is None
    with pytest.raises(clocking.PinMissing, match=clocking.WS_RUN3_PIN):
        clocking.stage_rtl(checkout, tmp_path / "build")


def test_clocking_stages_the_pinned_commit_not_the_working_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clocking = _clocking()
    pinned = {name: f"// pinned {name}\n".encode() for name in clocking.RTL_FILES}
    repo = tmp_path / "ws-run3"
    _scratch_checkout(repo, pinned, "the pinned revision")
    monkeypatch.setattr(clocking, "WS_RUN3_PIN", _git(repo, "rev-parse", "HEAD"))
    for name, data in pinned.items():
        (repo / name).write_bytes(data.replace(b"pinned", b"later"))
    _git(repo, "commit", "-qam", "a later revision, now on disk")
    build = tmp_path / "build"
    staged, inputs = clocking.stage_rtl(repo, build)
    assert [path.relative_to(build).as_posix() for path in staged] == list(
        clocking.RTL_FILES
    )
    assert [path.read_bytes() for path in staged] == list(pinned.values())
    assert inputs == {name: _sha256(data) for name, data in pinned.items()}
