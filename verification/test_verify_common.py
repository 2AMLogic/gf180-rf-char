# SPDX-License-Identifier: Apache-2.0
"""The one per-cell DRC policy behind `layout/verify_common.py::drc_cell`, which
the `def_arrays`, `rf_infra` and `rf_lc` verifiers all call: the `klt drc`
command on the standalone GDS, its two rejection conditions, and the four
fields a family's evidence records.

`klt` is not run here: `run_klt` is replaced, so these checks need no toolchain.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import layout.verify_common as verify_common  # noqa: I001

DECK_HASH = "sha256:" + "ab" * 32


def _drc_report(*, status: str = "clean", violations: int = 0) -> dict:
    """A `klt drc --format json` report with only the keys `drc_cell` reads."""
    return {
        "status": status,
        "violation_count": violations,
        "rule_counts": {"met2.space.1": violations} if violations else {},
        "coverage": {"rules_checked": ["met2.space.1", "met2.width.1", "via2.enclosing.met2.1"]},
        "provenance": {"deck": {"content_hash": DECK_HASH}},
    }


def test_drc_cell_checks_the_standalone_gds_under_the_given_cells_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run_klt(
        args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)
    ) -> dict:
        calls.append(list(args))
        return _drc_report()

    monkeypatch.setattr(verify_common, "run_klt", fake_run_klt)
    entry = verify_common.drc_cell(tmp_path, "spiral_l1")
    assert calls == [["drc", str(tmp_path / "spiral_l1.gds"), "--deck", "gf180mcu", "--top", "spiral_l1"]]
    assert entry == {"status": "clean", "violations": 0, "rules_checked": 3, "deck_hash": DECK_HASH}


@pytest.mark.parametrize(
    "report", [_drc_report(status="violations"), _drc_report(violations=2)], ids=["not-clean", "violations"]
)
def test_drc_cell_rejects_anything_but_clean_with_zero_violations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report: dict
) -> None:
    monkeypatch.setattr(verify_common, "run_klt", lambda args, **kwargs: report)
    with pytest.raises(AssertionError) as excinfo:
        verify_common.drc_cell(tmp_path, "def_mim")
    assert str(excinfo.value) == f"def_mim failed DRC: {report['rule_counts']}"
