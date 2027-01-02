# SPDX-License-Identifier: Apache-2.0
"""Tabulate the standalone RF-SUB PVT matrix from its recorded fleet slices.

``<dir>/inputs.json`` names the records of each bench. ``<dir>/log-sha256.json``
pins the retained logs by path relative to this bench family. The slices must
share the same frozen circuit and manifest, which must be those of the bench
they are listed under, and match their submission digests. Each log must match
its digest and point. A
point whose unit did not finish is taken from a later single-supply record. A
point no record completed is refused unless ``inputs.json`` names it under
``unfinished``; it is then tabulated without values. Limits are the manifest's, so a failing point is tabulated as failing.
The script writes ``held_gain.csv`` (one row per point and bias source) and
``bias.csv`` (one row per point and detector). A failed check that belongs to
no single source or detector is listed in every row of its point. A campaign of the return-tie
benches names ``bias_return``, ``held_gain_return`` and the ``held_gain_b*``
and ``held_gain_i*`` benches of the other baseline and the isolated detectors
instead and gets a table of each; it may name any of them alone.
The AC-coupled bank uses ``bias_ac``, ``held_gain_ac_b50`` and ``held_gain_ac_i50``.
The bank with a dedicated victim supply uses ``quiet`` in place of ``ac``.

    python3 sim/benches/rf_sub/pvt.py sim/benches/rf_sub/pvt/<id>
"""

import json
import math
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from benches import pvt_tables
from benches.pvt_tables import PROCESS, SUPPLIES, TEMPS
from harness import testbench
from harness.runner import first_fatal_diagnostic, parse_measurements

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
    if not records:
        raise ValueError(f"{bench}: no records in the campaign")
    campaign_inputs = None
    points = {}
    for record in records:
        bundle = root / bench / "corners" / record
        tb = testbench.load(bundle / "frozen")
        inputs = (tb.manifest_sha256, tb.netlist_sha256)
        submitted = json.loads((bundle / "submitted-inputs.json").read_text())
        if inputs != (submitted["manifest_sha256"], submitted["netlist_sha256"]):
            raise ValueError(f"{bench}/{record}: frozen inputs differ from their submitted SHA-256")
        # Two benches may share every measurement name, so a bundle listed
        # under the wrong one would otherwise tabulate without complaint.
        if tb.name != f"rf_sub_{bench}":
            raise ValueError(f"{bench}/{record}: frozen testbench is {tb.name}")
        if campaign_inputs is not None and inputs != campaign_inputs:
            raise ValueError(f"{bench}/{record}: campaign mixes different testbenches")
        campaign_inputs = inputs
        for point in POINTS:
            log = bundle / f"{point}.log"
            if not log.is_file():
                continue
            try:
                data = pvt_tables.read_pinned_log(log, root, log_digests)
            except ValueError:
                raise ValueError(
                    f"{bench}/{record}/{point}: log SHA-256 is not the recorded one"
                ) from None
            text = data.decode("utf-8")
            headers_match = pvt_tables.circuit_headers_match(text, tb.name, point)
            if headers_match is None:
                continue
            if not headers_match:
                raise ValueError(f"{bench}/{record}: log is not of {point}")
            values = parse_measurements(text)
            complete = not first_fatal_diagnostic(text) and all(
                math.isfinite(values.get(name, math.nan)) for name in tb.measure
            )
            if complete:
                points[point] = (record, values)
    missing = [p for p in POINTS if p not in points]
    if sorted(missing) != sorted(unfinished):
        raise ValueError(
            f"{bench}: no complete log for {missing}, declared unfinished {list(unfinished)}"
        )
    return json.loads(tb.captured_manifest()), points


def failed_checks(manifest: dict, values: dict[str, float]) -> list[str]:
    return [
        name
        for name, limit in manifest["checks"].items()
        if values[name] < limit.get("min", -math.inf)
        or values[name] > limit.get("max", math.inf)
    ]


def row_failures(failed: list[str], owner: str, owners: tuple[str, ...]) -> str:
    """The failures of one row: its own, and those of the whole point.

    A check names the source or detector it judges. One that names none, such
    as ``ro_en_max_frac``, invalidates every row of the point.
    """
    return " ".join(
        name
        for name in failed
        if owner in name.split("_") or not set(owners) & set(name.split("_"))
    )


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
            margin = 0.1 - abs(ratios[worst] - 1)
            # Five decimals, or the log's own digits where five print no margin.
            digits = 5 if round(margin, 5) else 9
            row = {
                "point": point,
                "arm": arm,
                "record": record,
                "code": f"{v['code_r50']:.0f}",
                "min_ratio": f"{min(ratios.values()):.{digits}f}",
                "max_ratio": f"{max(ratios.values()):.{digits}f}",
                "limiting_tone": f"{worst[0]}MHz_tone{worst[1]}",
                "margin": f"{margin:.{digits}f}",
                "failed_checks": row_failures(failed, arm, ARMS),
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
                row[f"smallest_resolved_mv_{f}"] = f"{1e3 * min(resolved):.2f}" if resolved else ""
                if f"pad_pk_v_{arm}_{f}_tone1" in manifest["measure"]:
                    pads = [v[f"pad_pk_v_{arm}_{f}_tone{k}"] for k in range(1, 5)]
                    row[f"tone_pad_mv_{f}"] = f"{1e3 * min(pads):.2f}-{1e3 * max(pads):.2f}"
            rows.append(row)
    return rows


def bias_rows(manifest: dict, points: dict) -> list[dict]:
    # With the pockets on the return the pin carries nanoamps, below the
    # digits of the milliamp column, and the bench meters the pocket pin.
    returned = f"pocket_a_{TAGS[0]}" in manifest["measure"]
    coupled = f"pad_v_{TAGS[0]}" in manifest["measure"]
    extra = ("sink_na", "pocket_na") if returned else ("sink_ma",)
    if coupled:
        extra = ("sink_na", "pad_v", "gate_v", "error_na")
    rows = []
    for point in POINTS:
        if point not in points:
            empty = dict.fromkeys(
                ("record", "reachable", "code", "pin_v", "bus_ua", *extra), ""
            )
            rows.extend(
                {"point": point, "detector": tag, **empty, "failed_checks": "unfinished"}
                for tag in TAGS
            )
            continue
        record, v = points[point]
        failed = failed_checks(manifest, v)
        for tag in TAGS:
            if coupled:
                pin = {
                    "sink_na": f"{1e9 * v[f'sink_a_{tag}']:.2f}",
                    "pad_v": f"{v[f'pad_v_{tag}']:.6f}",
                    "gate_v": f"{v[f'gate_v_{tag}']:.6f}",
                    "error_na": f"{1e9 * v[f'error_a_{tag}']:.2f}",
                }
            elif returned:
                pin = {
                    "sink_na": f"{1e9 * v[f'sink_a_{tag}']:.2f}",
                    "pocket_na": f"{1e9 * v[f'pocket_a_{tag}']:.3f}",
                }
            else:
                pin = {"sink_ma": f"{1e3 * v[f'sink_a_{tag}']:.3f}"}
            rows.append(
                {
                    "point": point,
                    "detector": tag,
                    "record": record,
                    "reachable": f"{v[f'reachable_{tag}']:.0f}",
                    "code": f"{v[f'code_{tag}']:.0f}",
                    "pin_v": f"{v[f'pin_v_{tag}']:.5f}",
                    "bus_ua": f"{1e6 * v[f'bus_a_{tag}']:.3f}",
                    **pin,
                    "failed_checks": row_failures(failed, tag, TAGS),
                }
            )
    return rows


#: The table of each bench. A return-tie bench keeps the measurement names of
#: the bench it varies, so it shares that bench's rows.
ROWS = {
    "bias_ac": bias_rows,
    "held_gain_ac_b50": held_gain_rows,
    "held_gain_ac_i50": held_gain_rows,
    "bias_quiet": bias_rows,
    "held_gain_quiet_b50": held_gain_rows,
    "held_gain_quiet_i50": held_gain_rows,
    "held_gain": held_gain_rows,
    "held_gain_return": held_gain_rows,
    "held_gain_b100": held_gain_rows,
    "held_gain_b200": held_gain_rows,
    "held_gain_b500": held_gain_rows,
    "held_gain_i50": held_gain_rows,
    "held_gain_i100": held_gain_rows,
    "held_gain_i200": held_gain_rows,
    "held_gain_i500": held_gain_rows,
    "bias": bias_rows,
    "bias_return": bias_rows,
}


def tabulate(records: dict, log_digests: dict[str, str], root: Path = HERE) -> dict:
    benches = [bench for bench in ROWS if bench in records]
    unknown = records.keys() - ROWS.keys() - {"unfinished"}
    unfinished = records.get("unfinished", {})
    # Only a bias table has rows for a point that no record completed.
    unlisted = [b for b in unfinished if b not in benches or ROWS[b] is not bias_rows]
    if not benches or unknown or unlisted:
        raise ValueError(
            f"campaign must name benches among {sorted(ROWS)}; unknown "
            f"{sorted(unknown)}, unfinished points not tabulated for {sorted(unlisted)}"
        )
    return {
        bench: ROWS[bench](
            *completed_points(
                bench, records[bench], log_digests, root, tuple(unfinished.get(bench, ()))
            )
        )
        for bench in benches
    }


def write(directory: Path) -> None:
    tables = tabulate(*pvt_tables.load_inputs(directory))
    pvt_tables.write_tables(directory, tables)


if __name__ == "__main__":
    write(Path(sys.argv[1]))
