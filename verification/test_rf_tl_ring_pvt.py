# SPDX-License-Identifier: Apache-2.0
"""The RF-TL timing tables reproduce from the recorded slices, and only from a full matrix."""

import json
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

SIM = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM))

from benches.rf_tl import ring_pvt

TABLES = ring_pvt.HERE / "ring-pvt"
CURRENT = sorted(TABLES.iterdir())[-1]
RECORDS = json.loads((CURRENT / "inputs.json").read_text())
LOG_DIGESTS = json.loads((CURRENT / "log-sha256.json").read_text())
M4_S = ring_pvt.HERE / "ring_m4_s"


def test_committed_tables_reproduce_from_the_records(tmp_path):
    shutil.copy(CURRENT / "inputs.json", tmp_path)
    shutil.copy(CURRENT / "log-sha256.json", tmp_path)
    ring_pvt.write(tmp_path)
    for name in ("delays.csv", "summary.csv"):
        assert (tmp_path / name).read_text() == (CURRENT / name).read_text()
    _, summary = ring_pvt.tabulate(RECORDS, LOG_DIGESTS)
    assert len(summary) == 8
    assert all(row["points"] == 45 for row in summary)


def _copy_of_passing_slice(tmp_path, corner):
    record = RECORDS["m4_s"][corner]
    bench = tmp_path / "ring_m4_s"
    shutil.copytree(M4_S / "testbench", bench / "testbench")
    shutil.copytree(M4_S / "corners" / record, bench / "corners" / record)
    (bench / "records").mkdir()
    shutil.copy(M4_S / f"records/{record}.md", bench / "records")
    return bench, record


def test_a_missing_point_is_refused(tmp_path):
    bench, record = _copy_of_passing_slice(tmp_path, "ss")
    assert len(ring_pvt.slice_points(bench, record, "ss", LOG_DIGESTS)) == 9
    (bench / "corners" / record / "ss_125c_2.97v.log").unlink()
    with pytest.raises(ValueError, match="missing point ss_125c_2.97v"):
        ring_pvt.slice_points(bench, record, "ss", LOG_DIGESTS)


def test_a_missing_log_digest_is_refused():
    record = RECORDS["m4_s"]["tt"]
    digests = LOG_DIGESTS.copy()
    del digests[f"ring_m4_s/corners/{record}/tt_27c_3.30v.log"]
    with pytest.raises(ValueError, match="tt_27c_3.30v: no recorded log SHA-256"):
        ring_pvt.slice_points(M4_S, record, "tt", digests)


@pytest.mark.parametrize("variant", ["fine", "ladder"])
def test_same_point_from_a_passing_control_cannot_supply_a_fleet_row(tmp_path, variant):
    bench, record = _copy_of_passing_slice(tmp_path, "tt")
    bundle = bench / "corners" / record
    archive = ring_pvt.HERE / "ring-checks/20261230-123134-d6867ed/single-point-probes.zip"
    point = "tt_27c_3.30v"
    log = bundle / f"{point}.log"
    with ZipFile(archive) as probes:
        output = b"".join(
            probes.read(f"m4_s/{variant}/{point}/{stream}.bin") for stream in ("stdout", "stderr")
        )
    manifest = json.loads((bundle / "frozen/tb.json").read_text())
    control = ring_pvt.grade_log(output.decode("utf-8"), manifest, point)
    fleet = ring_pvt.grade_log(log.read_text(), manifest, point)
    assert control["delta_ps_m4_s_3mm"] != fleet["delta_ps_m4_s_3mm"]

    log.write_bytes(output)
    with pytest.raises(ValueError, match=f"{point}: log SHA-256 differs from the record"):
        ring_pvt.slice_points(bench, record, "tt", LOG_DIGESTS)


def test_a_failing_slice_is_refused():
    # The retained record taken with the early divide-ratio window.
    with pytest.raises(ValueError, match="not a passing record"):
        ring_pvt.slice_points(M4_S, "20261230-144821-53509a7", "ss", LOG_DIGESTS)


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        (("ring.spice",), "frozen ring.spice differs from the testbench"),
        (("tb.json",), "frozen tb.json differs from the testbench"),
        (("tb.json", "ring.spice"), "frozen ring.spice differs from the testbench"),
    ],
)
def test_a_slice_with_another_frozen_input_is_refused(tmp_path, changed, reason):
    bench, record = _copy_of_passing_slice(tmp_path, "tt")
    for name in changed:
        frozen = bench / "corners" / record / "frozen" / name
        frozen.write_bytes(frozen.read_bytes() + b"\n")
    with pytest.raises(ValueError, match=f"^ring_m4_s/{record}: {reason}$"):
        ring_pvt.slice_points(bench, record, "tt", LOG_DIGESTS)


#: The retained logs taken with the early divide-ratio window.
FAILED = M4_S / "corners/20261230-144821-53509a7"
MANIFEST = json.loads((M4_S / "testbench/tb.json").read_text())


@pytest.mark.parametrize(
    ("source", "target", "reason"),
    [
        ("ss_125c_2.97v", "ss_125c_2.97v", "outside the manifest limits: divide_ratio"),
        ("ss_27c_2.97v", "ss_27c_2.97v", "fatal diagnostic"),
        ("ss_27c_3.30v", "ss_27c_3.63v", "log is not of"),
    ],
)
def test_a_bad_log_is_refused(source, target, reason):
    with pytest.raises(ValueError, match=reason):
        ring_pvt.grade_log((FAILED / f"{source}.log").read_text(), MANIFEST, target)


def test_a_log_without_a_required_measurement_is_refused():
    record = RECORDS["m4_s"]["ss"]
    point = "ss_125c_2.97v"
    log = M4_S / "corners" / record / f"{point}.log"
    kept = [s for s in log.read_text().splitlines() if not s.startswith("m_slew_ps_m4_s_1mm ")]
    with pytest.raises(ValueError, match="missing or nonfinite measurements: slew_ps_m4_s_1mm"):
        ring_pvt.grade_log("\n".join(kept), MANIFEST, point)


def test_the_floor_bound_never_relaxes_the_ratio():
    delays, summary = ring_pvt.tabulate(RECORDS, LOG_DIGESTS)
    for row in summary:
        smallest = min(float(d["delta_ps"]) for d in delays if d["line"] == row["line"])
        assert float(row["floor_needed_ps"]) * ring_pvt.FLOOR_RATIO <= smallest
