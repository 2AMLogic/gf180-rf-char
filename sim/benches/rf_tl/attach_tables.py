# SPDX-License-Identifier: Apache-2.0
"""Rebuild the nominal RF-TL attachment and mismatch floor from its retained runs."""

import io
import json
import math
import re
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
# Recorded before the fine variant had its own manifest name; only its solver step tells it apart.
UNNAMED_FINE_RECORD = "20261231-103146-0024523"


def check_steps(log, manifest):
    """Refuse a log whose transients were not integrated at the manifest's maximum step."""
    trans = [line.split() for line in manifest["analyses"] if line.startswith("tran ")]
    rows = [int(n) for n in re.findall(r"No\. of Data Rows : (\d+)", log)]
    if len(rows) != len(trans):
        raise ValueError(f"solver step: {len(rows)} transients logged, {len(trans)} requested")
    for (_, step, stop, *_), count in zip(trans, rows):
        nominal = _picoseconds(stop) / _picoseconds(step)
        if not nominal <= count < 2 * nominal:
            raise ValueError(f"solver step: {count} rows do not come from a {step} run")


def _picoseconds(text):
    return float(text[:-1]) * {"p": 1, "n": 1000}[text[-1]]


def grade_bank(log, manifest):
    values = grade_log(log, manifest, POINT)
    check_steps(log, manifest)
    return values


def bank_point(bench, evidence, record, hashes):
    """``bench`` holds the current testbench, ``evidence`` the retained run."""
    bundle = evidence / "corners" / record
    frozen = bundle / "frozen"
    if "\n**Status**: pass\n" not in (evidence / "records" / f"{record}.md").read_text():
        raise ValueError(f"{bench.name}/{record}: expected a passing nominal record")
    for name in ("tb.json", "attach.spice"):
        expected = (bench / "testbench" / name).read_bytes()
        if name == "tb.json" and record == UNNAMED_FINE_RECORD and evidence != bench:
            expected = expected.replace(b'"name": "rf_tl_attach_fine"', b'"name": "rf_tl_attach"')
        if (frozen / name).read_bytes() != expected:
            raise ValueError(f"{bench.name}/{record}: frozen {name} differs from the testbench")
    manifest = json.loads((frozen / "tb.json").read_text())
    data = pvt_tables.read_pinned_log(bundle / f"{POINT}.log", HERE, hashes)
    return grade_bank(data.decode(), manifest)


def group_point(archive, group, case):
    prefix = f"{group}/{case}/"
    report = json.loads(archive.read(prefix + "report.json"))
    unit, = report["units"]
    if report["status"] != "pass" or unit["status"] != "pass" or unit["id"] != POINT:
        raise ValueError(f"{group}/{case}: incomplete nominal probe")
    deck = prefix + POINT + "/" + unit["deck"]
    streams = [prefix + unit["stdout"], prefix + unit["stderr"]]
    return _probe(archive, prefix, f"rf_tl_attach_{group}_{case}", unit, deck, streams)


def receiver_point(archive, group, case):
    """One unit of the receiver-gate deck list, which ran all twelve cases together."""
    report = json.loads(archive.read("report.json"))
    uid = f"{group}_{case}"
    unit, = [u for u in report["units"] if u["id"] == uid]
    if unit["status"] != "pass":
        raise ValueError(f"{group}/{case}: incomplete receiver probe")
    streams = [f"{uid}/stdout.bin", f"{uid}/stderr.bin"]
    return _probe(archive, f"{group}/{case}/", f"rf_tl_attach_rx_{group}_{case}", unit,
                  f"decks/{uid}.spice", streams)


def _probe(archive, prefix, name, unit, deck, streams):
    if sha256(archive.read(deck)).hexdigest() != unit["deck_sha256"]:
        raise ValueError(f"{name}: probe deck differs from KLT report")
    manifest = json.loads(archive.read(prefix + "frozen/tb.json"))
    if manifest["name"] != name:
        raise ValueError(f"{name}: expected the selected group's manifest")
    log = b"\n".join(archive.read(stream) for stream in streams)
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
    fine = HERE / "attach_fine"
    records = {"bank": (bank, bank), "bank_fine": (fine, bank / "fine")}
    if inputs["bank_fine"] != UNNAMED_FINE_RECORD:
        records["bank_fine"] = (fine, fine)
    values = {name: bank_point(bench, evidence, inputs[name], hashes)
              for name, (bench, evidence) in records.items()}
    mc_records, mc_hashes = pvt_tables.load_inputs(HERE / "ring-mc" / inputs["mismatch_campaign"])
    data = pvt_tables.read_pinned_log(directory / "single-point-probes.zip", HERE, hashes)
    gates = pvt_tables.read_pinned_log(directory / "receiver-probes.zip", HERE, hashes)
    timing, floors = [], []
    with ZipFile(io.BytesIO(data)) as probes, ZipFile(io.BytesIO(gates)) as receivers:
        for group in GROUPS:
            selected = {case: group_point(probes, group, case) for case in CASES}
            at_gates = {case: receiver_point(receivers, group, case) for case in CASES}
            samples, _ = campaign_values(group, POINT, mc_records[group][POINT], mc_hashes, HERE)
            for length in (1, 3):
                tag, ref = f"{group}_{length}mm", f"ref_{group}"
                rows = []
                for case, v in selected.items():
                    gate = at_gates[case]
                    # The landing-referenced interval ties the two runs; it is not the receiver's.
                    if not math.isclose(gate[f"land_delta_ps_{tag}"], v[f"slew_ps_{tag}"], abs_tol=0.25):
                        raise ValueError(f"{tag}/{case}: receiver run does not reproduce the landing probe")
                    rows.append(timing_row(tag, ref, case, "group", v[f"freq_{tag}"], v[f"freq_{ref}"],
                                           v[f"delta_ps_{tag}"], gate[f"rx_delta_ps_{tag}"]))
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
