# SPDX-License-Identifier: Apache-2.0
"""Screen the RF-TL ring delay at the PVT points that have an extracted bank run.

Each row pairs the extracted full-bank residual at one point with the schematic
mismatch campaign at the same point. The deviation is computed at full
precision from the campaign's digest-pinned samples, not from its summary table.
"""

import json
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from benches import pvt_tables
from benches.rf_tl.attach_tables import check_steps
from benches.rf_tl.ring_mc_tables import SIGMA_UPPER_95, campaign_values
from benches.rf_tl.ring_pvt import FLOOR_RATIO, GROUPS, grade_log


def screen_row(tag, point, open_ps, bridge_ps, loaded_ps, sigma):
    """Same floor rule as the nominal screen, from one full-bank configuration."""
    systematic = max(abs(open_ps), abs(bridge_ps))
    upper = systematic + 3 * sigma * SIGMA_UPPER_95
    return {
        "line": tag, "point": point, "open_ps": open_ps, "bridge_ps": bridge_ps,
        "loaded_ps": loaded_ps, "sigma_ps": sigma, "floor_ps": systematic + 3 * sigma,
        "floor_upper95_ps": upper, "loaded_to_upper_floor": loaded_ps / upper,
        "screen": "meets" if loaded_ps >= FLOOR_RATIO * upper else "unresolved",
    }


def bank_values(bench, record, point, hashes):
    text = (bench / "records" / f"{record}.md").read_text()
    if "\n**Status**: pass\n" not in text:
        raise ValueError(f"{record}: not a passing record")
    bundle = bench / "corners" / record
    for name in ("tb.json", "attach.spice"):
        if (bundle / "frozen" / name).read_bytes() != (bench / "testbench" / name).read_bytes():
            raise ValueError(f"{record}: frozen {name} differs from the testbench")
    manifest = json.loads((bundle / "frozen/tb.json").read_text())
    log = pvt_tables.read_pinned_log(bundle / f"{point}.log", HERE, hashes).decode()
    values = grade_log(log, manifest, point)
    check_steps(log, manifest)
    return values


def write(directory, output=None):
    directory = directory.resolve()
    inputs, hashes = pvt_tables.load_inputs(directory)
    if not inputs["bank"]:
        raise ValueError("inputs.json selects no bank run")
    records, digests = pvt_tables.load_inputs(HERE / "ring-mc" / inputs["mismatch_campaign"])
    rows = []
    for point, record in inputs["bank"].items():
        values = bank_values(HERE / "attach", record, point, hashes)
        for group in GROUPS:
            samples, _ = campaign_values(group, point, records[group][point], digests, HERE)
            for length in (1, 3):
                tag = f"{group}_{length}mm"
                sigma = statistics.stdev(v[f"delta_ps_{tag}"] for v in samples)
                rows.append(screen_row(
                    tag, point, *(values[f"delta_ps_{case}_{tag}"] for case in ("open", "bridge", "loaded")),
                    sigma,
                ))
    for row in rows:
        for key, value in row.items():
            if isinstance(value, float):
                row[key] = f"{value:.6f}"
    pvt_tables.write_tables(output or directory, {"floor": rows})


if __name__ == "__main__":
    write(Path(sys.argv[1]))
