# SPDX-License-Identifier: Apache-2.0
"""Screen the RF-TL ring delay at the PVT points that have an extracted bank run.

Each row pairs the extracted full-bank residual at one point with the schematic
mismatch campaign at the same point. The deviation is computed at full
precision from the campaign's digest-pinned samples, not from its summary table.

A wider grid names ``mismatch_point`` in ``inputs.json``. No campaign was sampled
at most of its points, so every row then takes the deviation of that one point and
says so in ``sigma_point``. That point must hold the largest deviation the campaign
sampled for each line. ``sigma_limit_ps`` is the deviation the row could tolerate.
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


def deviations(point, records, digests):
    """Sample standard deviation of each line's paired shift at one campaign point."""
    sigma = {}
    for group in GROUPS:
        samples, _ = campaign_values(group, point, records[group][point], digests, HERE)
        for length in (1, 3):
            tag = f"{group}_{length}mm"
            sigma[tag] = statistics.stdev(v[f"delta_ps_{tag}"] for v in samples)
    return sigma


def largest_deviations(point, records, digests):
    """The deviations at ``point``, refused unless no sampled point has a larger one."""
    sampled = {p: deviations(p, records, digests) for p in records[GROUPS[0]]}
    for other, sigma in sampled.items():
        for tag, value in sigma.items():
            if value > sampled[point][tag]:
                raise ValueError(f"{tag}: {other} has a larger sampled deviation than {point}")
    return sampled[point]


def worst_rows(rows):
    """Per line, the point with the smallest shift-to-floor ratio, and the residual range."""
    summary = []
    for tag in dict.fromkeys(row["line"] for row in rows):
        mine = [row for row in rows if row["line"] == tag]
        worst = min(mine, key=lambda row: row["loaded_to_upper_floor"])
        summary.append({
            "line": tag, "points": len(mine),
            "meets": sum(row["screen"] == "meets" for row in mine),
            "open_min_ps": min(row["open_ps"] for row in mine),
            "open_max_ps": max(row["open_ps"] for row in mine),
            "bridge_min_ps": min(row["bridge_ps"] for row in mine),
            "bridge_max_ps": max(row["bridge_ps"] for row in mine),
            "loaded_min_ps": min(row["loaded_ps"] for row in mine),
            "loaded_max_ps": max(row["loaded_ps"] for row in mine),
            "worst_point": worst["point"],
            "worst_loaded_to_upper_floor": worst["loaded_to_upper_floor"],
            "min_sigma_limit_ps": min(row["sigma_limit_ps"] for row in mine),
        })
    return summary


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
    shared = inputs.get("mismatch_point")
    bound = largest_deviations(shared, records, digests) if shared else None
    rows = []
    for point, record in inputs["bank"].items():
        values = bank_values(HERE / "attach", record, point, hashes)
        for tag, sigma in (bound or deviations(point, records, digests)).items():
            row = screen_row(
                tag, point, *(values[f"delta_ps_{case}_{tag}"] for case in ("open", "bridge", "loaded")),
                sigma,
            )
            if shared:
                systematic = max(abs(row["open_ps"]), abs(row["bridge_ps"]))
                row["sigma_point"] = shared
                row["sigma_limit_ps"] = (row["loaded_ps"] / FLOOR_RATIO - systematic) / 3
            rows.append(row)
    tables = {"floor": rows}
    if shared:
        tables["summary"] = worst_rows(rows)
    for table in tables.values():
        for row in table:
            for key, value in row.items():
                if isinstance(value, float):
                    row[key] = f"{value:.6f}"
    pvt_tables.write_tables(output or directory, tables)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
