# SPDX-License-Identifier: Apache-2.0
"""RF-TL residuals must retain both unmarked landings and their local blank."""

import json
import sys
from pathlib import Path

from klayout import db
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from layout.rf_passives.rf_tl import build_rf_tl_cell
from sim.benches.rf_tl import attach


def test_omit_only_marked_line_metal():
    layout = db.Layout()
    layout.dbu = 0.001
    top, info, *_ = build_rf_tl_cell(layout)
    top.flatten(-1, True)
    regions = {
        layer: db.Region(top.shapes(layout.layer(*layer))).merged()
        for layer in ((46, 0), (81, 0), (110, 14), (110, 15), (36, 0), (36, 3), (42, 0))
    }
    attach.omit_bodies(layout, top, info)
    for metal, marker in ((46, 14), (81, 15), (36, 3)):
        mask = (36, 3) if metal == 36 else (110, marker)
        remaining = db.Region(top.shapes(layout.layer(metal, 0)))
        assert (regions[metal, 0] - regions[mask] ^ remaining).is_empty()
        assert top.shapes(layout.layer(*mask)).is_empty()
    assert (regions[42, 0] ^ db.Region(top.shapes(layout.layer(42, 0)))).is_empty()
    assert top.shapes(layout.layer(110, 13)).is_empty()


def test_missing_line_metal_is_refused():
    layout = db.Layout()
    top, info, *_ = build_rf_tl_cell(layout)
    top.flatten(-1, True)
    top.shapes(layout.layer(81, 0)).clear()
    with pytest.raises(ValueError, match="marked body"):
        attach.omit_bodies(layout, top, info)
