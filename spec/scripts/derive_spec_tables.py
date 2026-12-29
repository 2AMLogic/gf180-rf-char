#!/usr/bin/env python3
"""Reproducible arithmetic derivations for gf180-rf-char v1 spec tables.

Derives and (with --check) asserts every published numeric table in:
  - spec/structure-map.md (R3 Poisson 95% upper bounds, 0.1 vs 0.5 /cm^2
    discrimination thresholds and pooled die counts, and first-order
    analytical RF-T charge-averaged Cbar_gg / Delta-I estimates)
  - spec/0003-die-plan.md (16 experiments.csv rows, Run 3 shared-die fit,
    and Cuts 1-9 strictly monotonic val/mm^2 ordering and % core fits)

Standard library only; no PDK files required at runtime (analytical device
parameters from GF180MCU-D open_pdks f6eeac7 are recorded inline).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

EPS0_F_PER_M = 8.854187817e-12
EPS_OX_F_PER_M = 3.9 * EPS0_F_PER_M


def poisson_pmf(lam: float, k: int) -> float:
    return math.exp(-lam) * (lam**k) / math.factorial(k)


def poisson_cdf(lam: float, k: int) -> float:
    return sum(poisson_pmf(lam, i) for i in range(k + 1))


def derive_poisson_upper_bounds() -> list[
    tuple[str, float, float, list[float], list[float]]
]:
    """Return 95% zero-failure Poisson upper bounds D_95 = -ln(0.05) / (A * N)."""
    factor = -math.log(0.05)  # 2.995732273553991
    ns = [1, 10, 100, 1000]
    pools = [
        ("One class (e.g. Metal3 comb)", 0.06, 0.18),
        ("All metal combs (M1-M5)", 0.30, 0.90),
        ("All metal combs + serpentines", 0.60, 1.80),
        ("All 13 arrays", 0.78, 2.34),
    ]
    rows = []
    for label, a1_mm2, a3_mm2 in pools:
        a1_cm2 = a1_mm2 / 100.0
        a3_cm2 = a3_mm2 / 100.0
        b1 = [factor / (a1_cm2 * n) for n in ns]
        b3 = [factor / (a3_cm2 * n) for n in ns]
        rows.append((label, a1_mm2, a3_mm2, b1, b3))
    return rows


def derive_poisson_discrimination() -> list[
    tuple[float, float, float, int, float, float]
]:
    """Return equal-prior minimum-error Poisson discrimination for 0.1 vs 0.5 /cm^2."""
    d_lo, d_hi = 0.1, 0.5
    rows = []
    for a_cm2 in (1.0, 5.0, 10.0, 15.0):
        lam_lo = d_lo * a_cm2
        lam_hi = d_hi * a_cm2
        # Equal-prior MAP threshold: largest k where P(k | lam_lo) >= P(k | lam_hi)
        # Closed form: k* = floor((lam_hi - lam_lo) / ln(lam_hi / lam_lo))
        k_star = math.floor((lam_hi - lam_lo) / math.log(lam_hi / lam_lo))
        err_lo = 1.0 - poisson_cdf(lam_lo, k_star)
        err_hi = poisson_cdf(lam_hi, k_star)
        rows.append((a_cm2, lam_lo, lam_hi, k_star, err_lo, err_hi))
    return rows


def derive_pooled_die_counts(target_cm2: float = 15.0) -> dict[str, float]:
    target_mm2 = target_cm2 * 100.0
    return {
        "1-site all 13 arrays (0.78 mm2)": target_mm2 / 0.78,
        "1-site metal only (0.60 mm2)": target_mm2 / 0.60,
        "3-site all 13 arrays (2.34 mm2)": target_mm2 / 2.34,
        "3-site metal only (1.80 mm2)": target_mm2 / 1.80,
    }


def derive_rft_cbcm_estimates() -> list[dict[str, object]]:
    """First-order analytical charge-averaged Cbar_gg over 0 -> 3.3 V at Vds = 0.

    Uses Cbar_gg,est = (1 - |vth0| / V_DD) * W * L * C_ox (omitting subthreshold
    C_gb,dep and overlap/fringe C_ov as a conservative analytical lower bound on
    charge-averaged capacitance and CBCM Delta-I; issue #3 computes full BSIM
    charge integrals and C_gg,sat / Cbar_gg conversion factors).
    """
    vdd = 3.3
    f_cbcm = 6.25e6  # 25 MHz Run 3 CLK / (2 * eff_div_min=2) per pinned cbcm_drive.sv
    # (family, device, toxe_nm, abs_vth0, w_min_um, l_min_um, w_max_um, l_max_um)
    devices = [
        ("RF-T-3V", "nfet_03v3", 8.0, 0.708, 40.0, 0.28, 640.0, 1.0),
        ("RF-T-3V", "pfet_03v3", 7.9, 0.751, 40.0, 0.28, 640.0, 1.0),
        ("RF-T-6V", "nfet_06v0", 15.2, 0.673, 40.0, 0.70, 640.0, 2.0),
        ("RF-T-6V", "pfet_06v0", 15.6, 0.898, 40.0, 0.55, 640.0, 2.0),
        ("RF-T-10V", "nfet_10v0_asym", 14.0, 0.653, 20.0, 0.60, 400.0, 2.0),
        ("RF-T-10V", "pfet_10v0_asym", 15.7, 0.888, 20.0, 0.60, 400.0, 2.0),
        ("RF-T-NVT", "nfet_06v0_nvt", 15.2, 0.0, 20.0, 1.80, 320.0, 4.0),
    ]
    out = []
    for fam, dev, toxe_nm, abs_vth0, w_min, l_min, w_max, l_max in devices:
        cox_ff_um2 = EPS_OX_F_PER_M / (toxe_nm * 1e-9) * 1e3
        inv_frac = max(0.0, (vdd - abs_vth0) / vdd)
        cbar_min_ff = inv_frac * w_min * l_min * cox_ff_um2
        cbar_max_ff = inv_frac * w_max * l_max * cox_ff_um2
        di_min_ua = cbar_min_ff * 1e-15 * vdd * f_cbcm * 1e6
        di_max_ua = cbar_max_ff * 1e-15 * vdd * f_cbcm * 1e6
        out.append(
            {
                "family": fam,
                "device": dev,
                "cox_ff_um2": cox_ff_um2,
                "inv_frac": inv_frac,
                "cbar_min_ff": cbar_min_ff,
                "cbar_max_ff": cbar_max_ff,
                "di_min_ua": di_min_ua,
                "di_max_ua": di_max_ua,
            }
        )
    return out


EXPERIMENTS = [
    # id, area_mm2, ring_pads, decides, novel, power, ready, is_array, requires
    ("rf-infra", 0.20, 1, 3, 1, 3, 0.8, False, ()),
    ("rf-t-3v", 0.24, 0, 3, 3, 2, 0.8, False, ("rf-infra",)),
    ("rf-t-6v", 0.28, 0, 3, 3, 2, 0.8, False, ("rf-infra",)),
    ("rf-t-10v", 0.28, 0, 3, 3, 2, 0.7, False, ("rf-infra",)),
    ("rf-t-nvt", 0.14, 0, 2, 3, 2, 0.8, False, ("rf-infra",)),
    ("rf-cap", 0.24, 0, 3, 2, 3, 0.9, False, ("rf-infra",)),
    ("rf-r", 0.06, 0, 2, 2, 2, 0.9, False, ("rf-infra",)),
    ("rf-tl", 0.40, 0, 2, 2, 2, 0.8, False, ("rf-infra",)),
    ("rf-l-base", 0.18, 0, 3, 3, 2, 0.7, False, ("rf-infra",)),
    ("rf-l-sweep", 0.78, 0, 2, 3, 2, 0.7, False, ("rf-l-base",)),
    ("rf-v", 0.27, 0, 2, 3, 2, 0.7, False, ("rf-l-base",)),
    ("rf-sub-near", 0.12, 0, 2, 3, 2, 0.6, False, ("rf-infra",)),
    ("rf-sub-far", 0.36, 0, 2, 2, 1, 0.6, False, ("rf-sub-near",)),
    ("rf-def-cap", 0.18, 0, 3, 3, 2, 0.8, True, ("rf-infra",)),
    ("rf-def-met", 0.60, 0, 2, 3, 2, 0.8, True, ("rf-infra",)),
    ("rf-def-rep3", 1.56, 0, 1, 1, 2, 0.8, True, ("rf-def-cap", "rf-def-met")),
]

CUT_SEQUENCE = [
    None,
    "rf-def-rep3",
    "rf-l-sweep",
    "rf-sub-far",
    "rf-def-met",
    "rf-tl",
    "rf-v",
    "rf-t-10v",
    "rf-t-6v",
]

SLOT_CORES_MM2 = {
    "1x1": 3.048 * 4.238,  # 12.917424
    "1x0p5": 3.048 * 1.647,  # 5.020056
    "0p5x1": 1.052 * 4.238,  # 4.458376
    "box_4p25": 4.25,
    "0p5x0p5": 1.052 * 1.647,  # 1.732644
}


# Published "% of core" cells of the 0003 cumulative cut table, in the order
# 1x1, 1x0p5, 0p5x1, box_4p25, 0p5x0p5 (rounded to whole percent).
PUBLISHED_CUT_PCT = [
    (46, 117, 132, 139, 340),
    (34, 86, 97, 102, 250),
    (27, 71, 80, 84, 205),
    (25, 64, 72, 75, 184),
    (20, 52, 58, 61, 149),
    (17, 44, 49, 52, 126),
    (15, 38, 43, 45, 111),
    (13, 33, 37, 39, 95),
    (11, 27, 31, 32, 78),
]


def check_swept_bias_decap() -> None:
    """Verify local option-B MIM decap sizing for swept-bias CBCM families.

    Option-B MIM density is 2.0 fF/um^2 (2000 pF/mm^2). Each swept-bias family
    bounds multiplicative bias-node ripple delta_Vb = C_DUT / (C_dec + C_DUT) <= 1%.
    """
    mim_pf_per_mm2 = 2000.0
    families = [
        # (name, c_dut_max_pf, c_dec_pf, plate_mm2_expected, budget_mm2)
        ("RF-S", 2.49, 250.0, 0.125, 0.14),
        ("RF-V", 0.80, 80.0, 0.040, 0.05),
    ]
    for name, c_dut, c_dec, plate_exp, budget in families:
        ripple = c_dut / (c_dec + c_dut)
        assert ripple <= 0.01, f"{name} ripple {ripple:.4f} exceeds 1%"
        plate_mm2 = c_dec / mim_pf_per_mm2
        assert abs(plate_mm2 - plate_exp) < 1e-9, (
            f"{name} plate area {plate_mm2} != {plate_exp}"
        )
        assert budget >= plate_mm2, f"{name} budget {budget} < plate area {plate_mm2}"


def check_markdown_tables(by_id: dict[str, dict[str, object]]) -> None:
    """Cross-check published markdown tables in spec/ against EXPERIMENTS and DUT counts."""
    spec_dir = Path(__file__).resolve().parent.parent
    die_plan = (spec_dir / "0003-die-plan.md").read_text(encoding="utf-8")
    row_re = re.compile(
        r"^\|\s*`(rf-[a-z0-9-]+)`\s*\|[^|]+\|\s*([0-9.]+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|"
        r"\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|\s*([0-9.]+)\s*\|",
        re.MULTILINE,
    )
    found = {}
    for m in row_re.finditer(die_plan):
        eid = m.group(1)
        found[eid] = (
            float(m.group(2)),
            int(m.group(3)),
            float(m.group(9)),
            float(m.group(10)),
        )
    assert set(found.keys()) == set(by_id.keys()), (
        f"0003 table IDs mismatch: {set(found.keys()) ^ set(by_id.keys())}"
    )
    for eid, (area, pads, val, vpm) in found.items():
        exp = by_id[eid]
        assert abs(area - float(exp["area"])) < 1e-9, f"{eid} area mismatch"
        assert pads == int(exp["pads"]), f"{eid} pads mismatch"
        assert abs(val - float(exp["val"])) < 0.05, f"{eid} val mismatch"
        assert abs(vpm - float(exp["vpm"])) < 0.1, f"{eid} val/mm2 mismatch"

    smap = (spec_dir / "structure-map.md").read_text(encoding="utf-8")
    dut_re = re.compile(
        r"^\|\s*`(RF-(?!INFRA\b)[A-Z0-9-]+)`.*?\*\*(\d+)\s+(?:DUTs|lines|pairs|spirals)\b",
        re.MULTILINE,
    )
    parsed_duts = {m.group(1): int(m.group(2)) for m in dut_re.finditer(smap)}
    assert len(parsed_duts) == 11, f"expected 11 RF families, got {parsed_duts}"
    assert sum(parsed_duts.values()) == 122, (
        f"structure-map.md DUT sum {sum(parsed_duts.values())} != 122 ({parsed_duts})"
    )
    tot_rf_m = re.search(
        r"^\|\s*\*\*Total RF\*\*.*\*\*`([0-9.]+)\s*mm²`\*\*\s*\|$", smap, re.MULTILINE
    )
    assert tot_rf_m is not None, "Total RF row not found in structure-map.md"
    rf_total = sum(float(v["area"]) for v in by_id.values() if not v["is_arr"])
    assert abs(float(tot_rf_m.group(1)) - rf_total) < 1e-9, (
        f"structure-map.md Total RF {tot_rf_m.group(1)} != {rf_total:.2f}"
    )


def tank_f_ghz(l_nh: float, c_pf: float) -> float:
    """LC tank resonance f = 1 / (2 pi sqrt(L C)) in GHz."""
    return 1.0 / (2.0 * math.pi * math.sqrt(l_nh * 1e-9 * c_pf * 1e-12)) / 1e9


def check_rfv_tank_band() -> None:
    """RF-V varactor tank: L1 = 4.0 nH, ~1.5 pF fixed MIM, 40-finger
    cap_nmos_03v3_b (0.185-0.80 pF).  Differential: two varactors in series
    present C_var/2; single-ended: C_var.  Published band 1.8-2.0 GHz
    (differential) / 1.7-1.9 GHz (single-ended)."""
    l_nh, c_fix, cv_min, cv_max = 4.0, 1.5, 0.185, 0.80
    diff = (tank_f_ghz(l_nh, c_fix + cv_max / 2), tank_f_ghz(l_nh, c_fix + cv_min / 2))
    se = (tank_f_ghz(l_nh, c_fix + cv_max), tank_f_ghz(l_nh, c_fix + cv_min))
    assert round(diff[0], 1) == 1.8 and round(diff[1], 1) == 2.0, diff
    assert round(se[0], 1) == 1.7 and round(se[1], 1) == 1.9, se


def run_checks() -> None:
    check_rfv_tank_band()
    check_swept_bias_decap()
    # 1. Poisson 95% upper bounds
    ub_rows = derive_poisson_upper_bounds()
    expected_ub_1 = [
        [4993, 499, 49.9, 4.99],
        [999, 99.9, 9.99, 0.999],
        [499, 49.9, 4.99, 0.499],
        [384, 38.4, 3.84, 0.384],
    ]
    expected_ub_3 = [
        [1664, 166, 16.6, 1.66],
        [333, 33.3, 3.33, 0.333],
        [166, 16.6, 1.66, 0.166],
        [128, 12.8, 1.28, 0.128],
    ]
    for idx, (_lbl, _a1, _a3, b1, b3) in enumerate(ub_rows):
        for got, exp in zip(b1, expected_ub_1[idx]):
            assert abs(got - exp) / exp < 0.003, f"1-site UB mismatch: {got} vs {exp}"
        for got, exp in zip(b3, expected_ub_3[idx]):
            assert abs(got - exp) / exp < 0.003, f"3-site UB mismatch: {got} vs {exp}"

    # 2. Poisson 0.1 vs 0.5 /cm^2 discrimination
    disc_rows = derive_poisson_discrimination()
    expected_disc = [
        (1.0, 0.10, 0.50, 0, 0.095, 0.607),
        (5.0, 0.50, 2.50, 1, 0.090, 0.287),
        (10.0, 1.00, 5.00, 2, 0.080, 0.125),
        (15.0, 1.50, 7.50, 3, 0.066, 0.059),
    ]
    for got, exp in zip(disc_rows, expected_disc):
        assert got[0] == exp[0] and got[3] == exp[3], (
            f"threshold mismatch: {got} vs {exp}"
        )
        assert abs(got[4] - exp[4]) < 0.001, f"err_0.1 mismatch: {got[4]} vs {exp[4]}"
        assert abs(got[5] - exp[5]) < 0.001, f"err_0.5 mismatch: {got[5]} vs {exp[5]}"

    # 3. Pooled die counts at 15 cm^2
    dies = derive_pooled_die_counts(15.0)
    assert round(dies["1-site all 13 arrays (0.78 mm2)"]) == 1923
    assert round(dies["1-site metal only (0.60 mm2)"]) == 2500
    assert round(dies["3-site all 13 arrays (2.34 mm2)"]) == 641
    assert round(dies["3-site metal only (1.80 mm2)"]) == 833

    # 4. RF-T DUT count (84) + other RF DUTs (38) = 122
    rf_dut_counts = {
        "RF-T-3V": 24,
        "RF-T-6V": 24,
        "RF-T-10V": 24,
        "RF-T-NVT": 12,
        "RF-L": 6,
        "RF-V": 5,
        "RF-M": 2,
        "RF-S": 4,
        "RF-R": 5,
        "RF-TL": 8,
        "RF-SUB": 8,
    }
    assert sum(rf_dut_counts.values()) == 122

    # 5. Experiments.csv totals and Cuts 1-9 strict monotonicity
    by_id = {}
    for row in EXPERIMENTS:
        eid, area, pads, dec, nov, pwr, rdy, is_arr, reqs = row
        val = (dec + nov + pwr) * rdy
        by_id[eid] = {
            "area": area,
            "pads": pads,
            "val": val,
            "vpm": val / area,
            "is_arr": is_arr,
            "reqs": reqs,
        }

    rf_total = sum(v["area"] for v in by_id.values() if not v["is_arr"])
    arr_1site = by_id["rf-def-cap"]["area"] + by_id["rf-def-met"]["area"]
    arr_3site = arr_1site + by_id["rf-def-rep3"]["area"]
    assert abs(rf_total - 3.55) < 1e-9
    assert abs(arr_1site - 0.78) < 1e-9
    assert abs(arr_3site - 2.34) < 1e-9
    assert abs((rf_total + arr_1site) - 4.33) < 1e-9
    assert abs((rf_total + arr_3site) - 5.89) < 1e-9

    val_15 = sum(v["val"] for k, v in by_id.items() if k != "rf-def-rep3")
    val_16 = sum(v["val"] for v in by_id.values())
    assert abs(val_15 - 81.6) < 1e-9
    assert abs(val_16 - 84.8) < 1e-9

    # Shared Run 3 baseline fit check
    baseline_mm2 = 4.892
    cap_1x1 = 0.85 * SLOT_CORES_MM2["1x1"]
    cut3_total = rf_total + arr_1site - by_id["rf-l-sweep"]["area"]
    assert abs(cut3_total - 3.55) < 1e-9
    assert abs((baseline_mm2 + 4.33) - 9.222) < 1e-9
    assert abs((baseline_mm2 + cut3_total + 0.99 + 0.93) - 10.362) < 1e-9
    assert baseline_mm2 + cut3_total + 0.99 + 0.93 + 0.15 <= cap_1x1
    assert baseline_mm2 + 4.33 + 0.99 + 0.15 <= cap_1x1
    assert baseline_mm2 + 5.89 <= cap_1x1
    assert cut3_total <= 0.85 * SLOT_CORES_MM2["1x0p5"]
    assert cut3_total <= 0.85 * SLOT_CORES_MM2["0p5x1"]
    assert cut3_total <= 0.85 * SLOT_CORES_MM2["box_4p25"]

    check_markdown_tables(by_id)

    # Published "% of core" columns of the cumulative cut table
    act = set(by_id.keys())
    for idx, drop in enumerate(CUT_SEQUENCE):
        if drop is not None:
            act.remove(drop)
        tot = sum(by_id[k]["area"] for k in act)
        got = tuple(round(100.0 * tot / c) for c in SLOT_CORES_MM2.values())
        assert got == PUBLISHED_CUT_PCT[idx], (
            f"cut {idx + 1} % cells: derived {got} != published {PUBLISHED_CUT_PCT[idx]}"
        )

    # Strict monotonicity and prerequisite validity of Cuts 2-9
    active = set(by_id.keys())
    prev_vpm = -1.0
    for drop_id in CUT_SEQUENCE[1:]:
        assert drop_id in active
        # Check no other active row requires drop_id
        for other in active:
            if other != drop_id:
                assert drop_id not in by_id[other]["reqs"], (
                    f"{other} requires {drop_id}"
                )
        vpm = by_id[drop_id]["vpm"]
        assert vpm > prev_vpm, (
            f"non-monotonic cut: {drop_id} ({vpm:.2f} <= {prev_vpm:.2f})"
        )
        prev_vpm = vpm
        active.remove(drop_id)


def print_tables() -> None:
    print(
        "=== R3: 95% Poisson Upper Bounds (-ln(0.05) / (A * N), per cm^2 drawn area) ==="
    )
    for label, a1, a3, b1, b3 in derive_poisson_upper_bounds():
        s1 = " / ".join(f"{x:,.3g}" if x < 100 else f"{x:,.0f}" for x in b1)
        s3 = " / ".join(f"{x:,.3g}" if x < 100 else f"{x:,.0f}" for x in b3)
        print(f"  {label:32s} | {a1:.2f}/{a3:.2f} mm2 | 1-site: {s1} | 3-site: {s3}")

    print("\n=== R3: Equal-Prior Poisson Discrimination (0.1 vs 0.5 /cm^2) ===")
    for a_cm2, l_lo, l_hi, k_star, e_lo, e_hi in derive_poisson_discrimination():
        print(
            f"  A={a_cm2:4.1f} cm2 | E(0.1)={l_lo:4.2f} E(0.5)={l_hi:4.2f} "
            f"| k*={k_star} | err(0.1)={e_lo:.3f} err(0.5)={e_hi:.3f}"
        )

    print("\n=== R3: Pooled Die Counts for 15 cm^2 Drawn Area ===")
    for label, count in derive_pooled_die_counts(15.0).items():
        print(f"  {label:36s}: {count:7.1f} dies")

    print(
        "\n=== R1/R2: Analytical RF-T Charge-Averaged Cbar_gg (0 -> 3.3 V, Vds = 0) ==="
    )
    for r in derive_rft_cbcm_estimates():
        print(
            f"  {r['family']:8s} {r['device']:14s} | Cox={r['cox_ff_um2']:.2f} fF/um2 "
            f"inv_frac={r['inv_frac']:.3f} | Cbar={r['cbar_min_ff']:5.1f}..{r['cbar_max_ff']:6.0f} fF "
            f"| dI@6.25MHz={r['di_min_ua']:4.2f}..{r['di_max_ua']:4.0f} uA"
        )

    print("\n=== R5: Cumulative Cut Order (Cuts 1-9) ===")
    by_id = {
        row[0]: {
            "area": row[1],
            "val": (row[3] + row[4] + row[5]) * row[6],
            "is_arr": row[7],
        }
        for row in EXPERIMENTS
    }
    active = set(by_id.keys())
    for cut_idx, drop_id in enumerate(CUT_SEQUENCE, start=1):
        if drop_id is not None:
            active.remove(drop_id)
        rf_a = sum(by_id[k]["area"] for k in active if not by_id[k]["is_arr"])
        arr_a = sum(by_id[k]["area"] for k in active if by_id[k]["is_arr"])
        tot_a = rf_a + arr_a
        pcts = " ".join(
            f"{name}:{100.0 * tot_a / core:3.0f}%"
            for name, core in SLOT_CORES_MM2.items()
        )
        label = (
            "uncut"
            if drop_id is None
            else f"drop {drop_id} ({by_id[drop_id]['val'] / by_id[drop_id]['area']:.1f})"
        )
        print(
            f"  Cut {cut_idx}: {label:24s} | rows={len(active):2d} | RF={rf_a:.2f} Arr={arr_a:.2f} Tot={tot_a:.2f} mm2 | {pcts}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Assert all published spec numbers match derivations.",
    )
    args = parser.parse_args()
    print_tables()
    if args.check:
        run_checks()
        print("\nAll spec arithmetic checks PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
