#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Per-array screening summary of the `DEF-*` benches, from the latest records.

Reads the raw per-point logs retained under
`sim/benches/def_arrays/<experiment>/corners/<record id>/` (the newest record
of each experiment, or `--record <experiment>=<id>`) and the layout manifest,
and writes `summary.json` plus a Markdown table: per array, the drawn area,
the section count, the selector leakage floor (reference member and open-bus
code, worst case over the 45-point PVT matrix), what an injected defect
reads, and the resulting detection limit.

Detection limits here are *readout* limits of the bench's injected defects:

* leakage arrays: the weakest short / leak resistance `R` whose added current
  `V_DD / R` still exceeds `MARGIN` x the *floor* of the same PVT point (worst
  case over the matrix), the floor being the larger of the reference-member
  and the healthy-section readings (a leaky oxide reads above the open stub);
* serpentines: the Kelvin-short residual and healthy-section resistance, and
  the open-over-healthy ratio of the sense voltage.

They are not defect densities. The statistical bound is the map's Poisson
`D_95 = 2.9957 / (A * N)` over the drawn area, reported beside them.

    python3 sim/benches/def_arrays/summarize.py            # print + rewrite summary.json
    python3 sim/benches/def_arrays/summarize.py --check    # exit 1 if summary.json is stale
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MANIFEST = ROOT / "layout" / "def_arrays" / "build" / "manifest.json"
MARGIN = 3.0
POISSON_95 = -math.log(0.05)
EXPERIMENTS = ("def_mc", "def_ms", "def_go", "def_mim", "def_go_bias", "def_mim_bias")
_LINE = re.compile(r"^m_(\w+)\s*=\s*(\S+)\s*$")
_POINT = re.compile(r"^(?P<proc>\w+)_(?P<t>-?\d+)c_(?P<v>[\d.]+)v\.log$")


def latest_bundle(exp: str, pinned: dict[str, str]) -> Path:
    base = HERE / exp / "corners"
    if exp in pinned:
        return base / pinned[exp]
    bundles = sorted(p for p in base.iterdir() if p.is_dir() and not (p / "INCOMPLETE").exists())
    if not bundles:
        raise SystemExit(f"{exp}: no complete record bundle under {base}")
    return bundles[-1]


def read_points(bundle: Path) -> dict[str, dict[str, float]]:
    points: dict[str, dict[str, float]] = {}
    for log in sorted(bundle.glob("*.log")):
        m = _POINT.match(log.name)
        if not m:
            continue
        values = {}
        for line in log.read_text().splitlines():
            hit = _LINE.match(line.strip())
            if hit:
                values[hit.group(1)] = float(hit.group(2))
        points[log.stem] = values
    if len(points) != 45:
        raise SystemExit(f"{bundle}: {len(points)} point logs, expected 45")
    return points


def vdd_of(point: str) -> float:
    return float(_POINT.match(point + ".log")["v"])


def eng(x: float) -> str:
    return f"{x:.3e}"


def leakage_array(cell: str, points: dict[str, dict[str, float]]) -> dict:
    def col(tag: str) -> dict[str, float]:
        return {p: v[f"{cell}_{tag}_i"] for p, v in points.items()}

    ref, off, healthy, weak, hard = (col(t) for t in ("ref", "off", "healthy", "weak", "hard"))
    # A healthy section is itself read above the open stub where the device
    # leaks (MOSCAP gate leakage): the floor a defect must clear is the larger.
    base = {p: max(abs(ref[p]), abs(healthy[p])) for p in points}
    r_det = min(vdd_of(p) / (MARGIN * base[p]) for p in points)
    weak_over_ref = min(abs(weak[p]) / base[p] for p in points)
    hard_over_ref = min(abs(hard[p]) / base[p] for p in points)
    healthy_over_ref = max(abs(healthy[p]) / abs(ref[p]) for p in points)
    return {
        "floor_ref_max_a": max(abs(x) for x in ref.values()),
        "floor_off_max_a": max(abs(x) for x in off.values()),
        "healthy_max_a": max(abs(x) for x in healthy.values()),
        "healthy_over_ref_max": healthy_over_ref,
        "weak_100g_over_base_min": weak_over_ref,
        "hard_1m_over_base_min": hard_over_ref,
        "r_detect_ohm": r_det,
        "weak_100g_above_margin_every_point": weak_over_ref >= 1 + MARGIN,
    }


def serpentine_array(cell: str, points: dict[str, dict[str, float]]) -> dict:
    def r(tag: str) -> dict[str, float]:
        out = {}
        for p, v in points.items():
            i = abs(v[f"{cell}_{tag}_i"])
            out[p] = v[f"{cell}_{tag}_vsense"] / i if i > 0 else math.inf
        return out

    healthy, ref, opened = r("healthy"), r("ref"), r("open")
    return {
        "r_healthy_ohm_min": min(healthy.values()),
        "r_healthy_ohm_max": max(healthy.values()),
        "r_kelvin_short_ohm_max_abs": max(abs(x) for x in ref.values()),
        "r_open_over_healthy_min": min(opened[p] / healthy[p] for p in points),
        "force_current_open_max_a": max(abs(v[f"{cell}_open_i"]) for v in points.values()),
        "force_current_off_max_a": max(abs(v[f"{cell}_off_i"]) for v in points.values()),
    }


def bias_array(cell: str, points: dict[str, dict[str, float]]) -> dict:
    out = {}
    for tag in ("sec", "ref"):
        curve = {}
        for s in range(11):
            curve[f"{s:02d}"] = max(abs(v[f"{cell}_{tag}_b{s:02d}"]) for v in points.values())
        out[f"{tag}_max_a_by_tenth_of_vdd"] = curve
    full = {tag: [abs(v[f"{cell}_{tag}_b10"]) for v in points.values()] for tag in ("sec", "ref")}
    out["sec_over_ref_at_vdd_max"] = max(s / r for s, r in zip(full["sec"], full["ref"], strict=True))
    out["sec_at_vdd_max_a"] = max(full["sec"])
    return out


def summarize(pinned: dict[str, str]) -> dict:
    layout = json.loads(MANIFEST.read_text())["cells"]
    summary: dict = {
        "margin": MARGIN,
        "poisson_95_per_cm2_numerator": round(POISSON_95, 4),
        "records": {},
        "arrays": {},
    }
    for exp in EXPERIMENTS:
        bundle = latest_bundle(exp, pinned)
        summary["records"][exp] = bundle.name
        points = read_points(bundle)
        cells = sorted({re.sub(r"_(off|ref|healthy|weak|hard|open|sec)_.*$", "", k) for k in next(iter(points.values()))})
        for cell in cells:
            info = layout[cell]
            entry = summary["arrays"].setdefault(
                cell,
                {
                    "structure_id": info["structure_id"],
                    "sections": info["sections"],
                    "section_window_um2": info["section_window_um2"],
                    "section_metal_area_um2": info["section_metal_area_um2"],
                    "drawn_area_um2": info["drawn_area_um2"],
                    "drawn_area_cm2": info["drawn_area_um2"] * 1e-8,
                    "d95_per_cm2_one_die": POISSON_95 / (info["drawn_area_um2"] * 1e-8),
                    "core_area_mm2": info["core_area_mm2"],
                    "selector_overhead_mm2": info["selector_overhead_mm2"],
                },
            )
            if exp.endswith("_bias"):
                entry["screening_bias_curve"] = bias_array(cell, points)
            elif exp == "def_ms":
                entry["readout"] = serpentine_array(cell, points)
            else:
                entry["readout"] = leakage_array(cell, points)
    return summary


def table(summary: dict) -> str:
    rows = [
        "| Array | Drawn area | Sections | `D_95`, 1 die (/cm²) | Floor: ref member, open-bus (worst, A) | Readout |",
        "|---|---:|---:|---:|---|---|",
    ]
    for cell, a in summary["arrays"].items():
        ro = a["readout"]
        if "r_healthy_ohm_min" in ro:
            readout = (
                f"section {ro['r_healthy_ohm_min']:.0f}–{ro['r_healthy_ohm_max']:.0f} Ω; Kelvin short ≤ {ro['r_kelvin_short_ohm_max_abs']:.1e} Ω; "
                f"open reads ≥ {ro['r_open_over_healthy_min']:.0f}× healthy"
            )
            floor = f"force current open-bus ≤ {eng(ro['force_current_off_max_a'])}"
        else:
            readout = (
                f"short detectable to {ro['r_detect_ohm']:.1e} Ω (margin {summary['margin']:g}× floor); "
                f"100 GΩ leak ≥ {ro['weak_100g_over_base_min']:.2f}× floor; 1 MΩ ≥ {ro['hard_1m_over_base_min']:.1e}× floor"
            )
            floor = f"{eng(ro['floor_ref_max_a'])}, {eng(ro['floor_off_max_a'])}"
        rows.append(
            f"| `{cell}` | {a['drawn_area_um2'] / 1e6:.3f} mm² | {a['sections']} | {a['d95_per_cm2_one_die']:.1f} | {floor} | {readout} |"
        )
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--record", action="append", default=[], metavar="EXPERIMENT=ID")
    args = parser.parse_args()
    pinned = dict(item.split("=", 1) for item in args.record)
    summary = summarize(pinned)
    text = json.dumps(summary, indent=2) + "\n"
    out = HERE / "summary.json"
    if args.check:
        if not out.is_file() or out.read_text() != text:
            print("stale: sim/benches/def_arrays/summary.json (run summarize.py)")
            return 1
        return 0
    out.write_text(text)
    print(table(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
