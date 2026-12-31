# SPDX-License-Identifier: Apache-2.0
"""Rebuild the nominal RF-TL attachment and mismatch floor from its retained runs."""

import io
import json
import math
import statistics
import sys
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from benches import pvt_tables
from benches.rf_tl.ring_mc_tables import SIGMA_UPPER_95, campaign_values
from benches.rf_tl.ring_pvt import FLOOR_RATIO, GROUPS, grade_log

POINT = "tt_27c_3.30v"
CASES = ("open", "bridge", "loaded")


def bank_point(bench, record, hashes):
    bundle = bench / "corners" / record
    frozen = bundle / "frozen"
    if "\n**Status**: pass\n" not in (bench / "records" / f"{record}.md").read_text():
        raise ValueError(f"{bench.name}/{record}: expected a passing nominal record")
    for name in ("tb.json", "attach.spice"):
        if (frozen / name).read_bytes() != (bench / "testbench" / name).read_bytes():
            raise ValueError(f"{bench.name}/{record}: frozen {name} differs from the testbench")
    manifest = json.loads((frozen / "tb.json").read_text())
    data = pvt_tables.read_pinned_log(bundle / f"{POINT}.log", HERE, hashes)
    return grade_log(data.decode(), manifest, POINT)


def group_point(archive, group, case):
    prefix = f"{group}/{case}/"
    report = json.loads(archive.read(prefix + "report.json"))
    unit, = report["units"]
    if report["status"] != "pass" or unit["status"] != "pass" or unit["id"] != POINT:
        raise ValueError(f"{group}/{case}: incomplete nominal probe")
    if sha256(archive.read(prefix + POINT + "/" + unit["deck"])).hexdigest() != unit["deck_sha256"]:
        raise ValueError(f"{group}/{case}: probe deck differs from KLT report")
    manifest = json.loads(archive.read(prefix + "frozen/tb.json"))
    if manifest["name"] != f"rf_tl_attach_{group}_{case}":
        raise ValueError(f"{group}/{case}: expected the selected group's manifest")
    log = archive.read(prefix + unit["stdout"]) + b"\n" + archive.read(prefix + unit["stderr"])
    return grade_log(log.decode(), manifest, POINT)


def timing_row(tag, ref, case, selection, hz, blank_hz, measured, slew=None):
    if min(hz, blank_hz) <= 0:
        raise ValueError(f"{tag}: invalid oscillation frequency")
    delta = 0.5e12 * (1 / hz - 1 / blank_hz)
    if not math.isclose(delta, measured, abs_tol=0.0001):
        raise ValueError(f"{tag}: half-period shift differs from ring frequencies")
    return {
        "line": tag, "reference": ref, "point": POINT, "configuration": selection,
        "case": case, "dut_mhz": hz / 1e6, "blank_mhz": blank_hz / 1e6,
        "delta_ps": delta, "receiver_delta_ps": slew if slew is not None else "",
    }


def floor_row(timings, sigma):
    """Use the largest absolute residual and the smallest loaded signal across controls."""
    omitted = [r for r in timings if r["case"] in ("open", "bridge")]
    loaded = [r for r in timings if r["case"] == "loaded"]
    worst = max(omitted, key=lambda r: abs(r["delta_ps"]))
    smallest = min(loaded, key=lambda r: r["delta_ps"])
    systematic = abs(worst["delta_ps"])
    floor = systematic + 3 * sigma
    upper = systematic + 3 * sigma * SIGMA_UPPER_95
    return {
        "line": smallest["line"], "reference": smallest["reference"], "point": POINT,
        "attach_abs_ps": systematic, "attach_configuration": worst["configuration"],
        "attach_case": worst["case"], "sigma_ps": sigma, "floor_ps": floor,
        "floor_upper95_ps": upper, "min_loaded_ps": smallest["delta_ps"],
        "sigma_limit_ps": (smallest["delta_ps"] / FLOOR_RATIO - systematic) / 3,
        "min_loaded_configuration": smallest["configuration"],
        "loaded_to_upper_floor": smallest["delta_ps"] / upper,
        "nominal_screen": "meets" if smallest["delta_ps"] >= FLOOR_RATIO * upper else "unresolved",
    }


def write(directory, output=None):
    directory = directory.resolve()
    inputs, hashes = pvt_tables.load_inputs(directory)
    bank = HERE / "attach"
    records = {"bank": bank, "bank_fine": bank / "fine"}
    values = {name: bank_point(bench, inputs[name], hashes) for name, bench in records.items()}
    mc_records, mc_hashes = pvt_tables.load_inputs(HERE / "ring-mc" / inputs["mismatch_campaign"])
    data = pvt_tables.read_pinned_log(directory / "single-point-probes.zip", HERE, hashes)
    timing, floors = [], []
    with ZipFile(io.BytesIO(data)) as probes:
        for group in GROUPS:
            selected = {case: group_point(probes, group, case) for case in CASES}
            samples, _ = campaign_values(group, POINT, mc_records[group][POINT], mc_hashes, HERE)
            for length in (1, 3):
                tag, ref = f"{group}_{length}mm", f"ref_{group}"
                rows = []
                for case, v in selected.items():
                    rows.append(timing_row(tag, ref, case, "group", v[f"freq_{tag}"], v[f"freq_{ref}"],
                                           v[f"delta_ps_{tag}"], v[f"slew_ps_{tag}"]))
                    for name, m in values.items():
                        rows.append(timing_row(tag, ref, case, name, m[f"hz_{case}_{tag}"],
                                               m[f"hz_{case}_{ref}"], m[f"delta_ps_{case}_{tag}"]))
                timing.extend(rows)
                sigma = statistics.stdev(sample[f"delta_ps_{tag}"] for sample in samples)
                summary = floor_row(rows, sigma)
                open_delta = selected["open"][f"delta_ps_{tag}"]
                summary.update({
                    "group_open_ps": open_delta,
                    "group_bridge_ps": selected["bridge"][f"delta_ps_{tag}"],
                    "group_open_floor_ps": abs(open_delta) + 3 * sigma,
                })
                floors.append(summary)
    for row in timing + floors:
        for key, value in row.items():
            if isinstance(value, float):
                row[key] = f"{value:.6f}"
    pvt_tables.write_tables(output or directory, {"timing": timing, "floor": floors})


if __name__ == "__main__":
    write(Path(sys.argv[1]))
