# SPDX-License-Identifier: Apache-2.0
"""The RF-SUB switching-bank PVT table rebuilds from its pinned logs."""

import csv
import json
import sys
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parents[1] / "sim"
sys.path.insert(0, str(SIM_DIR))

from benches import pvt_tables  # noqa: E402
from benches.rf_sub import bank_supply_pvt  # noqa: E402

DIRECTORIES = sorted(
    path.parent
    for path in (SIM_DIR / "benches/rf_sub/pvt").glob("*/bank_supply.csv")
)


def test_a_campaign_is_recorded() -> None:
    assert DIRECTORIES


@pytest.mark.parametrize("directory", DIRECTORIES, ids=lambda p: p.name)
def test_table_rebuilds_from_the_recorded_logs(directory: Path) -> None:
    inputs, digests = pvt_tables.load_inputs(directory)
    with (directory / "bank_supply.csv").open(newline="") as handle:
        assert list(csv.DictReader(handle)) == bank_supply_pvt.rows(
            inputs["records"], digests
        )


def test_an_unpinned_log_is_refused() -> None:
    records = json.loads((DIRECTORIES[0] / "inputs.json").read_text())["records"]
    with pytest.raises(ValueError, match="SHA-256"):
        bank_supply_pvt.rows(records, {})


def test_a_point_listed_twice_is_refused() -> None:
    inputs, digests = pvt_tables.load_inputs(DIRECTORIES[0])
    with pytest.raises(ValueError, match="listed twice"):
        bank_supply_pvt.rows(inputs["records"][:1] * 2, digests)
