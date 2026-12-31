# SPDX-License-Identifier: Apache-2.0
"""The RF-TL mismatch campaigns follow the nominal ring benches, and their floor
table reproduces only from complete, pinned campaigns."""

import csv
import json
import shutil
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

import pytest

SIM = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM))

from benches.rf_tl import ring_mc, ring_mc_tables
from harness.fleet import check_monte_carlo_params
from harness.testbench import load

TABLES = ring_mc.HERE / "ring-mc"
CURRENT = sorted(TABLES.iterdir())[-1]
RECORDS = json.loads((CURRENT / "inputs.json").read_text())
LOG_DIGESTS = json.loads((CURRENT / "log-sha256.json").read_text())


@pytest.mark.parametrize("group", ring_mc.GROUPS)
def test_campaign_follows_the_nominal_ring_and_switches_mismatch_on(group):
    directory = ring_mc.HERE / f"ring_mc_{group}" / "testbench"
    for name, text in ring_mc.render(group).items():
        assert (directory / name).read_text() == text
    nominal = ring_mc.HERE / f"ring_{group}" / "testbench" / "ring.spice"
    assert (directory / "ring.spice").read_text().startswith(nominal.read_text().rstrip("\n"))
    assert check_monte_carlo_params(load(directory.parent)) is None


def test_committed_table_reproduces_from_the_records(tmp_path):
    shutil.copy(CURRENT / "inputs.json", tmp_path)
    shutil.copy(CURRENT / "log-sha256.json", tmp_path)
    ring_mc_tables.write(tmp_path)
    assert (tmp_path / "floor.csv").read_text() == (CURRENT / "floor.csv").read_text()


def test_mismatch_off_control_repeats_the_nominal_ring():
    nominal = {
        (row["line"], row["point"]): float(row["delta_ps"])
        for row in _csv(sorted((ring_mc.HERE / "ring-pvt").iterdir())[-1] / "delays.csv")
    }
    for row in _csv(CURRENT / "floor.csv"):
        process, temp, supply = ring_mc_tables.POINTS[row["point"]]
        assert float(row["control_delta_ps"]) == pytest.approx(
            nominal[row["line"], f"{process}_{temp}c_{supply}v"], abs=0.5
        )
        assert float(row["sigma_ps"]) > 0


def test_a_missing_sample_is_refused(tmp_path):
    group, point = "m4_s", "tt_27c_3.30v"
    record = RECORDS[group][point]
    source = ring_mc.HERE / f"ring_mc_{group}"
    bench = tmp_path / source.name
    shutil.copytree(source / "testbench", bench / "testbench")
    shutil.copytree(source / "corners" / record, bench / "corners" / record)
    (bench / "records").mkdir()
    shutil.copy(source / "records" / f"{record}.md", bench / "records")
    samples, _ = ring_mc_tables.unit_ids(point)
    archive = bench / "corners" / record / "stdout.zip"
    with ZipFile(archive) as logs:
        kept = {name: logs.read(name) for name in logs.namelist() if name != f"{samples[-1]}.log"}
    with ZipFile(archive, "w") as logs:
        for name, data in kept.items():
            logs.writestr(name, data)
    key = archive.relative_to(tmp_path).as_posix()
    repinned = {**LOG_DIGESTS, key: sha256(archive.read_bytes()).hexdigest()}
    with pytest.raises(ValueError, match="missing unit"):
        ring_mc_tables.campaign_values(group, point, record, repinned, tmp_path)
    with pytest.raises(ValueError, match="SHA-256 differs"):
        ring_mc_tables.campaign_values(group, point, record, LOG_DIGESTS, tmp_path)


def _csv(path: Path) -> list[dict]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))
