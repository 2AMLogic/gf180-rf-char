# SPDX-License-Identifier: Apache-2.0
"""The RF-TL timing tables reproduce from the recorded slices, and only from a full matrix."""

import json
import shutil
import sys
from pathlib import Path

import pytest

SIM = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM))

from benches.rf_tl import ring_pvt

TABLES = ring_pvt.HERE / "ring-pvt"
CURRENT = sorted(TABLES.iterdir())[-1]


def test_committed_tables_reproduce_from_the_records(tmp_path):
    shutil.copy(CURRENT / "inputs.json", tmp_path)
    ring_pvt.write(tmp_path)
    for name in ("delays.csv", "summary.csv"):
        assert (tmp_path / name).read_text() == (CURRENT / name).read_text()
    _, summary = ring_pvt.tabulate(json.loads((CURRENT / "inputs.json").read_text()))
    assert len(summary) == 8
    assert all(row["points"] == 45 for row in summary)


def test_a_missing_point_is_refused(tmp_path):
    records = json.loads((CURRENT / "inputs.json").read_text())
    record = records["m4_s"]["ss"]
    bench = tmp_path / "ring_m4_s"
    shutil.copytree(ring_pvt.HERE / "ring_m4_s/testbench", bench / "testbench")
    shutil.copytree(ring_pvt.HERE / "ring_m4_s/corners" / record, bench / "corners" / record)
    (bench / "records").mkdir()
    shutil.copy(ring_pvt.HERE / f"ring_m4_s/records/{record}.md", bench / "records")
    assert len(ring_pvt.slice_points(bench, record, "ss")) == 9
    (bench / "corners" / record / "ss_125c_2.97v.log").unlink()
    with pytest.raises(ValueError, match="missing point ss_125c_2.97v"):
        ring_pvt.slice_points(bench, record, "ss")


def test_a_failing_slice_is_refused():
    # The retained record taken with the early divide-ratio window.
    with pytest.raises(ValueError, match="not a passing record"):
        ring_pvt.slice_points(ring_pvt.HERE / "ring_m4_s", "20261230-144821-53509a7", "ss")
