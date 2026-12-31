# SPDX-License-Identifier: Apache-2.0
"""Tabulate the random part of the RF-TL ring delay floor from recorded campaigns.

``<dir>/inputs.json`` names one record per ring group and PVT point, and
``<dir>/log-sha256.json`` pins each record's ``stdout.zip``, the simulator output
of every unit, by path relative to this bench family. Each record must pass, match
the live testbench and hold every sample; each log must name its unit and seed,
agree with ``samples.csv`` and carry no fatal diagnostic.

For each line at each point the table holds the mismatch-off delay, the sample
mean and standard deviation, a one-sided 95 % upper bound on that deviation
(chi-square, assuming normal samples), and what R2 leaves for the attach
residual: ``delta / 10 - 3 sigma``. A negative value means the line is
unresolved at that point whatever the attach residual is.

    python3 sim/benches/rf_tl/ring_mc_tables.py sim/benches/rf_tl/ring-mc/<id>
"""

import csv
import io
import json
import math
import statistics
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from benches import pvt_tables
from benches.rf_tl import ring_mc
from benches.rf_tl.ring_pvt import FLOOR_RATIO, grade_log

#: sqrt(99 / chi2(0.05, 99 degrees of freedom)), for 100 samples.
SIGMA_UPPER_95 = 1.1335
#: Point key in ``inputs.json`` -> (process, temperature, supply).
POINTS = {
    "tt_27c_3.30v": ("tt", "27", "3.30"),
    "ff_-40c_3.63v": ("ff", "-40", "3.63"),
    "ss_125c_2.97v": ("ss", "125", "2.97"),
}


def unit_ids(point: str) -> tuple[list[str], str]:
    """``(sample unit ids, mismatch-off control id)`` of one campaign."""
    process, temp, supply = POINTS[point]
    ids = [
        f"{process}_mc{ring_mc.SEED + i}_{temp}c_{supply}v"
        for i in range(ring_mc.SAMPLES + ring_mc.CONTROLS)
    ]
    return ids[: ring_mc.SAMPLES], ids[-1]


def campaign_values(
    group: str, point: str, record: str, log_digests: dict[str, str], root: Path
) -> tuple[list[dict], dict]:
    """``(sample measurements, control measurements)`` of one recorded campaign."""
    bench = root / f"ring_mc_{group}"
    text = (bench / "records" / f"{record}.md").read_text()
    if "\n**Status**: pass\n" not in text:
        raise ValueError(f"{bench.name}/{record}: not a passing record")
    bundle = bench / "corners" / record
    for name in ("ring.spice", "tb.json"):
        if (bundle / "frozen" / name).read_bytes() != (bench / "testbench" / name).read_bytes():
            raise ValueError(f"{bench.name}/{record}: frozen {name} differs from the testbench")
    manifest = json.loads((bundle / "frozen" / "tb.json").read_text())

    # One archive holds every unit's simulator output, including the samples
    # whose logs the harness does not keep beside the record.
    archive = bundle / "stdout.zip"
    try:
        data = pvt_tables.read_pinned_log(archive, bench.parent, log_digests)
    except ValueError as error:
        raise ValueError(f"{bench.name}/{record}: {error}") from error
    with (bundle / "samples.csv").open(newline="") as handle:
        table = {row["corner_id"]: row for row in csv.DictReader(handle)}

    samples, control = unit_ids(point)
    with zipfile.ZipFile(io.BytesIO(data)) as logs:

        def read(unit: str) -> dict:
            if f"{unit}.log" not in logs.namelist():
                raise ValueError(f"{bench.name}/{record}: missing unit {unit}")
            text = logs.read(f"{unit}.log").decode("utf-8")
            # A seeded unit's log names its wrapper, which carries the seed,
            # before the sourced circuit, which carries the unit.
            seed = unit.split("_mc")[1].split("_")[0]
            wrapper = f"Circuit: * seeded wrapper (sim/harness/fleet.py), seed {seed}\n"
            try:
                if wrapper not in text:
                    raise ValueError(f"log is not of seed {seed}")
                values = grade_log(text.replace(wrapper, ""), manifest, unit)
                if any(float(table[unit][name]) != values[name] for name in manifest["measure"]):
                    raise ValueError("samples.csv differs from the log")
            except ValueError as error:
                raise ValueError(f"{bench.name}/{record}/{unit}: {error}") from error
            return values

        return [read(unit) for unit in samples], read(control)


def tabulate(records: dict, log_digests: dict[str, str], root: Path = HERE) -> list[dict]:
    rows = []
    for group in ring_mc.GROUPS:
        for point in POINTS:
            record = records[group][point]
            samples, control = campaign_values(group, point, record, log_digests, root)
            for length in (1, 3):
                name = f"delta_ps_{group}_{length}mm"
                values = [v[name] for v in samples]
                sigma = statistics.stdev(values)
                budget = control[name] / FLOOR_RATIO - 3 * sigma
                budget_upper = control[name] / FLOOR_RATIO - 3 * sigma * SIGMA_UPPER_95
                rows.append(
                    {
                        "line": f"{group}_{length}mm",
                        "point": point,
                        "record": record,
                        "samples": len(values),
                        "control_delta_ps": f"{control[name]:.3f}",
                        "mean_delta_ps": f"{statistics.fmean(values):.3f}",
                        "sigma_ps": f"{sigma:.3f}",
                        "sigma_upper95_ps": f"{sigma * SIGMA_UPPER_95:.3f}",
                        # Rounded down: these are limits on an unmeasured residual.
                        "attach_limit_ps": f"{math.floor(budget * 10) / 10:.1f}",
                        "attach_limit_upper95_ps": f"{math.floor(budget_upper * 10) / 10:.1f}",
                    }
                )
    return rows


def write(directory: Path) -> None:
    rows = tabulate(*pvt_tables.load_inputs(directory))
    pvt_tables.write_tables(directory, {"floor": rows})


if __name__ == "__main__":
    write(Path(sys.argv[1]))
