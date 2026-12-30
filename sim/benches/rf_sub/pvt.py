# SPDX-License-Identifier: Apache-2.0
"""Tabulate the standalone RF-SUB PVT matrix from its recorded fleet slices.

``<dir>/inputs.json`` names the records of each bench. ``<dir>/log-sha256.json``
pins the retained logs by path relative to this bench family. Each record must
have run the live testbench, and each log must match its digest and point. A
point whose unit did not finish is taken from a later single-supply record. A
point no record completed is refused unless ``inputs.json`` names it under
``unfinished``; it is then tabulated without values. Limits are the manifest's, so a failing point is tabulated as failing.
The script writes ``held_gain.csv`` (one row per point and bias source) and
``bias.csv`` (one row per point and detector).

    python3 sim/benches/rf_sub/pvt.py sim/benches/rf_sub/pvt/<id>
"""

import csv
import json
import math
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from harness.runner import first_fatal_diagnostic, parse_measurements
from harness.strict_json import no_duplicate_keys

PROCESS = ("tt", "ff", "ss", "fs", "sf")
TEMPS = ("-40", "27", "125")
SUPPLIES = ("2.97", "3.30", "3.63")
POINTS = tuple(f"{p}_{t}c_{v}v" for p, t, v in product(PROCESS, TEMPS, SUPPLIES))
ARMS = ("r50", "stiff")
FREQS = (100, 200, 500)
CHECKED = (3, 4)  # the two largest injected tones
TAGS = ("b50", "b100", "b200", "b500", "i50", "i100", "i200", "i500")
I_RES_A = 10e-9


def completed_points(
    bench: str,
    records: list[str],
    log_digests: dict[str, str],
    root: Path = HERE,
    unfinished: tuple[str, ...] = (),
) -> tuple[dict, dict[str, tuple[str, dict[str, float]]]]:
    """The manifest and ``{point: (record, measurements)}`` of complete logs."""
    live = root / bench / "testbench"
    manifest = json.loads((live / "tb.json").read_text())
    points = {}
    for record in records:
        bundle = root / bench / "corners" / record
        for name in (manifest["netlist"], "tb.json"):
            if (bundle / "frozen" / name).read_bytes() != (live / name).read_bytes():
                raise ValueError(f"{bench}/{record}: frozen {name} differs from the testbench")
        for point in POINTS:
            log = bundle / f"{point}.log"
            if not log.is_file():
                continue
            expected = log_digests.get(log.relative_to(root).as_posix())
            data = log.read_bytes()
            if expected is None or sha256(data).hexdigest() != expected:
                raise ValueError(f"{bench}/{record}/{point}: log SHA-256 is not the recorded one")
            text = data.decode("utf-8")
            header = f"circuit: * {manifest['name']} @ {point} --".lower()
            circuits = [ln for ln in text.splitlines() if ln.startswith("Circuit:")]
            if circuits and not all(ln.lower().startswith(header) for ln in circuits):
                raise ValueError(f"{bench}/{record}: log is not of {point}")
            values = parse_measurements(text)
            complete = bool(circuits) and not first_fatal_diagnostic(text) and all(
                math.isfinite(values.get(name, math.nan)) for name in manifest["measure"]
            )
            if complete:
                points[point] = (record, values)
    missing = [p for p in POINTS if p not in points]
    if sorted(missing) != sorted(unfinished):
        raise ValueError(
            f"{bench}: no complete log for {missing}, declared unfinished {list(unfinished)}"
        )
    return manifest, points


def failed_checks(manifest: dict, values: dict[str, float]) -> list[str]:
    return [
        name
        for name, limit in manifest["checks"].items()
        if values[name] < limit.get("min", -math.inf)
        or values[name] > limit.get("max", math.inf)
    ]


def held_gain_rows(manifest: dict, points: dict) -> list[dict]:
    rows = []
    for point in POINTS:
        record, v = points[point]
        failed = failed_checks(manifest, v)
        for arm in ARMS:
            ratios = {
                (f, k): v[f"ratio_{arm}_{f}_{k}"] for f, k in product(FREQS, CHECKED)
            }
            worst = max(ratios, key=lambda key: abs(ratios[key] - 1))
            row = {
                "point": point,
                "arm": arm,
                "record": record,
                "code": f"{v['code_r50']:.0f}",
                "min_ratio": f"{min(ratios.values()):.5f}",
                "max_ratio": f"{max(ratios.values()):.5f}",
                "limiting_tone": f"{worst[0]}MHz_tone{worst[1]}",
                "margin": f"{0.1 - abs(ratios[worst] - 1):.5f}",
                "failed_checks": " ".join(
                    n for n in failed if f"_{arm}" in n or n == "dc_match_a"
                ),
            }
            for f in FREQS:
                tones = [v[f"gate_pk_v_{arm}_{f}_tone{k}"] for k in range(1, 5)]
                resolved = [
                    v[f"gate_pk_v_{arm}_{f}_tone{k}"]
                    for k in range(1, 5)
                    if abs(v[f"di_a_{arm}_{f}_tone{k}"]) > I_RES_A
                ]
                row[f"cal_gate_mv_{f}"] = f"{1e3 * v[f'gate_pk_v_{arm}_{f}_calon']:.2f}"
                row[f"tone_gate_mv_{f}"] = f"{1e3 * min(tones):.2f}-{1e3 * max(tones):.2f}"
                row[f"smallest_resolved_mv_{f}"] = f"{1e3 * min(resolved):.2f}"
            rows.append(row)
    return rows


def bias_rows(manifest: dict, points: dict) -> list[dict]:
    rows = []
    for point in POINTS:
        if point not in points:
            empty = dict.fromkeys(
                ("record", "reachable", "code", "pin_v", "bus_ua", "sink_ma"), ""
            )
            rows.extend(
                {"point": point, "detector": tag, **empty, "failed_checks": "unfinished"}
                for tag in TAGS
            )
            continue
        record, v = points[point]
        failed = failed_checks(manifest, v)
        for tag in TAGS:
            rows.append(
                {
                    "point": point,
                    "detector": tag,
                    "record": record,
                    "reachable": f"{v[f'reachable_{tag}']:.0f}",
                    "code": f"{v[f'code_{tag}']:.0f}",
                    "pin_v": f"{v[f'pin_v_{tag}']:.5f}",
                    "bus_ua": f"{1e6 * v[f'bus_a_{tag}']:.3f}",
                    "sink_ma": f"{1e3 * v[f'sink_a_{tag}']:.3f}",
                    "failed_checks": " ".join(n for n in failed if n.endswith(f"_{tag}")),
                }
            )
    return rows


def tabulate(records: dict, log_digests: dict[str, str], root: Path = HERE) -> dict:
    return {
        "held_gain": held_gain_rows(
            *completed_points("held_gain", records["held_gain"], log_digests, root)
        ),
        "bias": bias_rows(
            *completed_points(
                "bias",
                records["bias"],
                log_digests,
                root,
                tuple(records.get("unfinished", {}).get("bias", ())),
            )
        ),
    }


def write(directory: Path) -> None:
    records = json.loads((directory / "inputs.json").read_text())
    log_digests = json.loads(
        (directory / "log-sha256.json").read_text(), object_pairs_hook=no_duplicate_keys
    )
    for name, rows in tabulate(records, log_digests).items():
        with (directory / f"{name}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
