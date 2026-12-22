#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`klt sim` driver for the `RF-L` / `RF-V` LC-oscillator bench (`sim/benches/rf_lc/`).

Every grid here is a `klt sim` request. Standard library only.

    python3 sim/benches/rf_lc/run.py requests               # write requests/*.json
    python3 sim/benches/rf_lc/run.py probe startup          # one unit, local backend
    python3 sim/benches/rf_lc/run.py submit startup tank_band   # batch fleet, --wait-for-capacity 600
    python3 sim/benches/rf_lc/run.py record startup <report.json>   # append an evidence record
    python3 sim/benches/rf_lc/run.py record startup --supersedes <id> --note "<why>"   # append a corrected record
    python3 sim/benches/rf_lc/run.py summary                # re-derive every recorded verdict

What a run checks (spec/structure-map.md item 3 and the `RF-L`/`RF-V` rows):

| request            | question                                                               |
|--------------------|------------------------------------------------------------------------|
| `startup`          | tail `I_bias` sweep on `L1`: onset, prescaler-sensed onset, `gm_max >= 3x (2/R_p,tank)` |
| `tank_band`        | `f_osc` of `L1`-`L6` with their tanks across PVT (prescaler input band) |
| `l_extract`        | two-frequency `L = (1/(2 pi f2)^2 - 1/(2 pi f1)^2) / delta-C_ref`, switch off vs on |
| `loss_partition`   | small-signal tank loss per element and the core's negative conductance |
| `replica_dc`       | `gm_replica(I_bias)` from the DC replica (bus sense voltage vs forced current) |
| `mc_gm`            | replica-to-core `gm` mismatch and `delta-C_ref` branch mismatch (Monte Carlo) |
| `prescaler_fmax`   | CML /4 + CMOS + ripple /256 maximum input frequency across PVT       |
| `rfv_fvctrl`       | `RF-V` varactor-tuned `f(V_ctrl)` at the simulated tank amplitude      |
| `rfv_cbcm`         | `RF-V` charge-averaged C-V and `V_ctrl` decap ripple `delta_Vb <= 1 %` |

A simulation here checks that an on-die circuit is *measurable*; it is never
evidence that silicon or the PDK models match (CLAUDE.md).
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "layout" / "rf_lc"))
import spirals as S  # noqa: E402

sys.path.insert(0, str(REPO / "sim"))
from harness import report as harness_report  # noqa: E402

REQUESTS = HERE / "requests"
RECORDS = HERE / "records"
RUNS = HERE / "runs"

# The batch runner resolves the variant on its own install (a host path in
# `models.pdk_root` is refused off-host); a local probe pins this host's copy.
PDK_ROOT = os.environ.get("GF180MCUD_PDK", str(Path.home() / ".ciel"))
MODELS = {
    "pdk": "gf180mcuD",
    "lib": "libs.tech/ngspice/sm141064.ngspice",
    "param_file": "libs.tech/ngspice/design.ngspice",
}
# gf180mcu has no global corner switch: a corner is a MOS section plus the MIM
# and MOSCAP sections of the same library that carry their corner parameters.
PROCESS = [
    {"name": "tt", "sections": ["typical", "mimcap_typical", "moscap_typical"]},
    {"name": "ff", "sections": ["ff", "mimcap_ff", "moscap_ff"]},
    {"name": "ss", "sections": ["ss", "mimcap_ss", "moscap_ss"]},
    {"name": "fs", "sections": ["fs", "mimcap_typical", "moscap_typical"]},
    {"name": "sf", "sections": ["sf", "mimcap_typical", "moscap_typical"]},
]
TEMPS = [-40, 27, 125]
SUPPLIES = [2.97, 3.3, 3.63]
IBIAS_SWEEP_A = [1e-3, 2e-3, 3e-3, 4e-3, 6e-3, 8e-3, 10e-3, 12e-3]
IBIAS_MAX_A = IBIAS_SWEEP_A[-1]
IBIAS_NOMINAL_A = 8e-3
C_TANK_PF = 2.0  # the map's `L1` tank
C_REF_SE_PF = 0.25  # one switched MIM branch per tank node (25 um x 5 um, 2.0 fF/um^2)
# Two single-ended branches, one to ground per tank node, present C_se/2 to the
# differential tank (series pair): that is the delta-C_ref of the two-frequency method.
DELTA_C_REF_PF = C_REF_SE_PF / 2
STARTUP_MARGIN_MIN = 3.0
DECAP_RIPPLE_MAX = 0.01
AC_F_HZ = 1.8e9
AC_POINTS = 81
AC_F0_HZ = 1.6e9
AC_STEP_HZ = 5e6
AC_INDEX = int(round((AC_F_HZ - AC_F0_HZ) / AC_STEP_HZ))

TSTEP, TSTOP, TMAX = "2p", "60n", "10p"
W_EARLY = {"from": "20n", "to": "30n"}
W_LATE = {"from": "40n", "to": "60n"}


# --------------------------------------------------------------------------- helpers
def zip_params(**axes: list) -> list[dict]:
    """klt zips `corners.params` arrays by index; this builds that list of rows.

    An axis of length one is broadcast over the longer axes.
    """
    keys = list(axes)
    n = max(len(v) for v in axes.values())
    if any(len(v) not in (1, n) for v in axes.values()):
        raise ValueError(f"param axes must have equal length (or 1), got {axes}")
    return [{k: axes[k][0 if len(axes[k]) == 1 else i] for k in keys} for i in range(n)]


# The sweep spreads `f_osc` across the prescaler band (1.4-2.1 GHz): the
# lowest-`L` spiral is tanked for 2.0 GHz, the highest for 1.45 GHz.
TANK_F_MIN_GHZ, TANK_F_MAX_GHZ = 1.45, 2.0


def tank_target_f_ghz(sp: S.Spiral) -> float:
    ls = [s.l_wheeler_nh() for s in S.SPIRALS]
    lo, hi = min(ls), max(ls)
    return TANK_F_MAX_GHZ + (sp.l_wheeler_nh() - lo) * (TANK_F_MIN_GHZ - TANK_F_MAX_GHZ) / (hi - lo)


# Differential capacitance the core adds to the tank beyond the MIM (PMOS feed
# and nFET drains, replica-tap), measured on this bench at tt/27C/3.3 V with
# the 2.0 pF `L1` tank: f_osc = 1.46 GHz, i.e. ~3.0 pF effective.
C_PARASITIC_PF = 1.0


def tank_c_pf(sp: S.Spiral) -> float:
    """Fixed tank (pF, 0.25 pF grid = one 25 um MIM row) for the spiral's target frequency.

    `L1` keeps the map's 2.0 pF; the sweep spirals subtract the core's
    parasitic load so their *simulated* `f_osc` lands on the target.
    """
    if sp.name == "l1":
        return C_TANK_PF
    c = S.tank_c_pf_for(sp.l_wheeler_nh(), tank_target_f_ghz(sp)) - C_PARASITIC_PF
    return max(0.25, round(c / 0.25) * 0.25)


def tank_mim_width_m(c_pf: float) -> float:
    """`ct_w` (m) for the two parallel 25 um-long MIM units of `lc_osc_core.spice` (2.0 fF/um^2)."""
    return c_pf * 1e-12 / (2 * 2.0e-3 * 25e-6)


def spiral_axes(spirals: tuple[S.Spiral, ...] = S.SPIRALS) -> dict:
    return {
        "l_sp": [s.l_wheeler_nh() * 1e-9 for s in spirals],
        "r_sp": [s.r_dc() for s in spirals],
        "ct_w": [tank_mim_width_m(tank_c_pf(s)) for s in spirals],
    }


def windowed(name: str, reduce: str, of: str, window: dict, unit: str = "V") -> dict:
    return {"name": name, "unit": unit, "windowed": {"reduce": reduce, "of": of, **window}}


def crossing(name: str, signal: str, level, window: dict, value_from: str | None = "frequency", unit="Hz") -> dict:
    c = {"signal": signal, "level": level, "edge": "rise", **window}
    if value_from:
        c["value_from"] = value_from
    return {"name": name, "unit": unit, "crossings": c}


def transient_measurements(tank: bool = True) -> list[dict]:
    """Startup evidence: differential amplitude growth, `f_osc`, prescaler and ripple toggle."""
    diff = "v(vop)-v(von)"
    ms = [
        windowed("amp_early", "pp", diff, W_EARLY),
        windowed("amp_late", "pp", diff, W_LATE),
        windowed("vop_max", "max", "v(vop)", W_LATE),
        windowed("vop_min", "min", "v(vop)", W_LATE),
        windowed("vop_avg", "avg", "v(vop)", W_LATE),
        windowed("i_vdd_avg", "avg", "-i(vdd)", W_LATE, unit="A"),
    ]
    if tank:
        ms.append(crossing("f_osc", diff, 0, W_LATE))
    ms += [
        windowed("ck_pp", "pp", "v(xro.cmos_ck)", W_LATE),
        crossing("f_ck", "v(xro.cmos_ck)", 1.65, W_LATE),
        windowed("t0_pp", "pp", "v(xro.xrip.t0q)", W_LATE),
        crossing("f_t0", "v(xro.xrip.t0q)", 1.65, W_LATE),
        windowed("t1_pp", "pp", "v(xro.xrip.t1q)", W_LATE),
        windowed("t2_pp", "pp", "v(xro.xrip.t2q)", W_LATE),
        windowed("t4_pp", "pp", "v(xro.xrip.t4q)", W_LATE),
    ]
    return ms


def request(name: str, netlist: str, analysis: dict, measurements: list[dict], **extra) -> dict:
    # Requests live in requests/; klt resolves `netlist` against the request file.
    req = {
        "netlist": f"../{netlist}",
        "engine": "ngspice",
        "models": MODELS,
        "backend": "batch",
        "batch": {"capacity_wait_s": 600},
        "corners": {"process": PROCESS, "temperature_c": TEMPS, "supply_v": {"vdd": SUPPLIES}},
        "analysis": analysis,
        "measurements": measurements,
        "options": {
            "timeout_s": 900,
            "keep_artifacts": True,
            "ngspice_options": {"reltol": 1e-4, "abstol": 1e-12, "vntol": 1e-7},
        },
    }
    req.update(extra)
    return req


# --------------------------------------------------------------------------- requests
def build_startup() -> dict:
    l1 = S.SPIRAL_BY_NAME["l1"]
    rows = [
        {**zip_params(ibias=[i], **spiral_axes((l1,)))[0], "k_fb": 1.0}
        for i in IBIAS_SWEEP_A
    ]
    return request(
        "startup",
        "lc_osc.spice",
        {"kind": "tran", "args": f"{TSTEP} {TSTOP} 0 {TMAX}"},
        transient_measurements(),
        corners={
            "process": PROCESS,
            "temperature_c": TEMPS,
            "supply_v": {"vdd": SUPPLIES},
            "params": {
                "ibias": [r["ibias"] for r in rows],
                "l_sp": [r["l_sp"] for r in rows],
                "r_sp": [r["r_sp"] for r in rows],
                "ct_w": [r["ct_w"] for r in rows],
            },
        },
    )


def build_tank_band() -> dict:
    ax = spiral_axes()
    n = len(ax["l_sp"])
    req = request(
        "tank_band",
        "lc_osc.spice",
        {"kind": "tran", "args": f"{TSTEP} {TSTOP} 0 {TMAX}"},
        transient_measurements(),
        corners={
            "process": PROCESS,
            "temperature_c": TEMPS,
            "supply_v": {"vdd": SUPPLIES},
            "params": {"ibias": [IBIAS_NOMINAL_A] * n, **ax},
            "variants": [{"name": "cref_off", "sources": {"vsw": 0.0}}],
        },
    )
    return req


def build_l_extract() -> dict:
    ax = spiral_axes()
    n = len(ax["l_sp"])
    return request(
        "l_extract",
        "lc_osc.spice",
        {"kind": "tran", "args": f"{TSTEP} {TSTOP} 0 {TMAX}"},
        transient_measurements(),
        corners={
            "process": PROCESS,
            "temperature_c": [27],
            "supply_v": {"vdd": [3.3]},
            "params": {"ibias": [IBIAS_NOMINAL_A] * n, **ax},
            "variants": [
                {"name": "cref_off", "sources": {"vsw": 0.0}},
                {"name": "cref_on", "sources": {"vsw": 3.3}},
            ],
        },
    )


def ac_measurements() -> list[dict]:
    i = AC_INDEX
    vd = f"(v(vop)[{i}]-v(von)[{i}])"

    def e(name: str, expr: str, unit: str = "S") -> dict:
        return {"name": name, "expr": expr, "unit": unit}

    return [
        e("yd_re", f"real(i(vdinp)[{i}]/{vd})"),
        e("yd_im", f"imag(i(vdinp)[{i}]/{vd})"),
        e("ypr_re", f"real(i(vtap_p)[{i}]/{vd})"),
        e("ypr_im", f"imag(i(vtap_p)[{i}]/{vd})"),
        e("ymim_re", f"real(i(vcs)[{i}]/{vd})"),
        e("ymim_im", f"imag(i(vcs)[{i}]/{vd})"),
        e("ysw_re", f"real(i(vsws1)[{i}]/v(vop)[{i}])"),
        e("ysw_im", f"imag(i(vsws1)[{i}]/v(vop)[{i}])"),
        e("yref_re", f"real(1/v(tapref)[{i}])"),
        e("yref_im", f"imag(1/v(tapref)[{i}])"),
        e("yrep_re", f"real(1/v(gmrep)[{i}])"),
        e("gds_n1", "@m.xn1.m0[gds]"),
        e("gm_n1", "@m.xn1.m0[gm]"),
        # Per-device transconductance from the operating point: the DC replica is
        # a DC measurement on die, and at 1.8 GHz its node admittance is set by
        # the tail-node capacitance, not by gm.
        e("gm_n2", "@m.xn2.m0[gm]"),
        e("gm_r1", "@m.xr1.m0[gm]"),
        e("gm_r2", "@m.xr2.m0[gm]"),
        e("gds_p1", "@m.xp1.m0[gds]"),
        e("gds_sw1", "@m.xsw1.m0[gds]"),
    ]


def build_loss_partition() -> dict:
    l1 = S.SPIRAL_BY_NAME["l1"]
    base = zip_params(ibias=[1e-3, 2e-3, 4e-3, 8e-3, 12e-3], **spiral_axes((l1,)))
    rows = []
    for r in base:
        for k in (0.0, 1.0):
            rows.append({**r, "k_fb": k})
    return request(
        "loss_partition",
        "lc_osc_ac.spice",
        {"kind": "ac", "args": f"lin {AC_POINTS} {AC_F0_HZ:.6g} {AC_F0_HZ + AC_STEP_HZ * (AC_POINTS - 1):.6g}"},
        ac_measurements(),
        corners={
            "process": PROCESS,
            "temperature_c": TEMPS,
            "supply_v": {"vdd": SUPPLIES},
            "params": {k: [r[k] for r in rows] for k in ("ibias", "l_sp", "r_sp", "ct_w", "k_fb")},
        },
    )


def build_replica_dc() -> dict:
    """DC sweep of the forced bus current; `V(gmrep)` and the core's `V_DS` at each point."""
    # `k` counts 0.1 mA: points k = 5, 10, ..., 120 (0.5-12.0 mA) with the
    # +0.1 mA neighbour for the central difference.
    meas = []
    for k in range(5, 121, 5):
        a = f"AT={k * 1e-4:.6g}"
        b = f"AT={(k + 1) * 1e-4:.6g}"
        meas.append({"name": f"vg_{k:03d}a", "spice": f".meas dc vg_{k:03d}a FIND v(gmrep) {a}", "unit": "V"})
        meas.append({"name": f"vg_{k:03d}b", "spice": f".meas dc vg_{k:03d}b FIND v(gmrep) {b}", "unit": "V"})
        meas.append({"name": f"vds_core_{k:03d}", "spice": f".meas dc vds_core_{k:03d} FIND par('v(vop)-v(tail)') {a}", "unit": "V"})
        meas.append({"name": f"vds_rep_{k:03d}", "spice": f".meas dc vds_rep_{k:03d} FIND par('v(gmrep)-v(reptail)') {a}", "unit": "V"})
    return request(
        "replica_dc",
        "lc_osc.spice",
        {"kind": "dc", "args": "Ibias 0.5m 12.1m 0.1m"},
        meas,
    )


def build_mc_gm() -> dict:
    l1 = S.SPIRAL_BY_NAME["l1"]
    # gf180mcu mismatch is a model-level `.param` switch (`sw_stat_mismatch`,
    # 0 in design.ngspice), not a `.lib` section: klt seeds the samples; the
    # request turns the switch on.
    rows = [
        {**zip_params(ibias=[i], **spiral_axes((l1,)))[0], "k_fb": 1.0, "sw_stat_mismatch": 1.0}
        for i in (2e-3, 8e-3)
    ]
    return request(
        "mc_gm",
        "lc_osc_ac.spice",
        {"kind": "ac", "args": f"lin {AC_POINTS} {AC_F0_HZ:.6g} {AC_F0_HZ + AC_STEP_HZ * (AC_POINTS - 1):.6g}"},
        ac_measurements(),
        corners={
            "process": PROCESS,
            "temperature_c": [27],
            "supply_v": {"vdd": [3.3]},
            "params": {k: [r[k] for r in rows] for k in ("ibias", "l_sp", "r_sp", "ct_w", "k_fb", "sw_stat_mismatch")},
            "variants": [
                {"name": "cref_off", "sources": {"vsw": 0.0}},
                {"name": "cref_on", "sources": {"vsw": 3.3}},
            ],
        },
        monte_carlo={"n": 60, "seed": 20261208, "vary": "mismatch", "quantiles": [5, 50, 95]},
    )


def build_prescaler_fmax() -> dict:
    freqs = [1.0e9, 1.2e9, 1.4e9, 1.6e9, 1.8e9, 2.0e9, 2.1e9, 2.3e9, 2.6e9, 3.0e9]
    amps = [0.15, 0.25, 0.4]
    rows = [{"f_drv": f, "amp": a} for f in freqs for a in amps]
    w = {"from": "150n", "to": "200n"}
    meas = [
        windowed("inp_pp", "pp", "v(inp)-v(inm)", w),
        windowed("d1_pp", "pp", "v(xro.d1p)-v(xro.d1m)", w),
        crossing("f_d1", "v(xro.d1p)-v(xro.d1m)", 0, {"from": "100n", "to": "200n"}),
        windowed("d2_pp", "pp", "v(xro.d2p)-v(xro.d2m)", w),
        crossing("f_d2", "v(xro.d2p)-v(xro.d2m)", 0, {"from": "100n", "to": "200n"}),
        windowed("ck_pp", "pp", "v(xro.cmos_ck)", w),
        crossing("f_ck", "v(xro.cmos_ck)", 1.65, {"from": "100n", "to": "200n"}),
        windowed("t0_pp", "pp", "v(xro.xrip.t0q)", w),
        crossing("f_t0", "v(xro.xrip.t0q)", 1.65, {"from": "100n", "to": "200n"}),
        windowed("t1_pp", "pp", "v(xro.xrip.t1q)", w),
        windowed("t2_pp", "pp", "v(xro.xrip.t2q)", w),
        windowed("t3_pp", "pp", "v(xro.xrip.t3q)", w),
    ]
    return request(
        "prescaler_fmax",
        "prescaler.spice",
        {"kind": "tran", "args": "2p 200n 0 20p"},
        meas,
        corners={
            "process": PROCESS,
            "temperature_c": TEMPS,
            "supply_v": {"vdd": SUPPLIES},
            "params": {"f_drv": [r["f_drv"] for r in rows], "amp": [r["amp"] for r in rows]},
        },
    )


def build_rfv_fvctrl() -> dict:
    l1 = S.SPIRAL_BY_NAME["l1"]
    ct = tank_mim_width_m(1.0)  # 1.0 pF fixed + 0.5 pF held-on switched branches
    vctrls = [round(0.3 * i, 3) for i in range(12)]
    ms = transient_measurements() + [windowed("vctrl_pp", "pp", "v(vctrl)", W_LATE)]
    return request(
        "rfv_fvctrl",
        "lc_osc_rfv.spice",
        {"kind": "tran", "args": f"{TSTEP} {TSTOP} 0 {TMAX}"},
        ms,
        corners={
            "process": PROCESS,
            "temperature_c": TEMPS,
            "supply_v": {"vdd": [3.3]},
            "params": {
                "ibias": [IBIAS_NOMINAL_A] * len(vctrls),
                "l_sp": [l1.l_wheeler_nh() * 1e-9] * len(vctrls),
                "r_sp": [l1.r_dc()] * len(vctrls),
                "ct_w": [ct] * len(vctrls),
                "vctrl": vctrls,
            },
            "variants": [{"name": "cref_on", "sources": {"vsw": 3.3}}],
        },
    )


def build_rfv_cbcm() -> dict:
    vctrls = [round(0.25 * i, 3) for i in range(14)]
    w = {"from": "2u", "to": "3.2u"}
    meas = [
        windowed("idut", "avg", "-i(vdd_dut)", w, unit="A"),
        windowed("iref", "avg", "-i(vdd_ref)", w, unit="A"),
        windowed("vctrl_pp", "pp", "v(vctrl)", w),
        windowed("vctrl_avg", "avg", "v(vctrl)", w),
        windowed("gdut_max", "max", "v(gdut)", w),
        windowed("gdut_min", "min", "v(gdut)", w),
        windowed("gref_max", "max", "v(gref)", w),
        windowed("gref_min", "min", "v(gref)", w),
    ]
    return request(
        "rfv_cbcm",
        "rfv_cbcm.spice",
        {"kind": "tran", "args": "0.5n 3.2u 0 0.5n"},
        meas,
        corners={
            "process": PROCESS,
            "temperature_c": TEMPS,
            "supply_v": {"vdd_dut": SUPPLIES, "vdd_ref": SUPPLIES},
            "params": {"vctrl": vctrls},
        },
    )


BUILDERS = {
    "startup": build_startup,
    "tank_band": build_tank_band,
    "l_extract": build_l_extract,
    "loss_partition": build_loss_partition,
    "replica_dc": build_replica_dc,
    "mc_gm": build_mc_gm,
    "prescaler_fmax": build_prescaler_fmax,
    "rfv_fvctrl": build_rfv_fvctrl,
    "rfv_cbcm": build_rfv_cbcm,
}


# --------------------------------------------------------------------------- klt sim
KLT = shutil.which("klt")


def _single_unit(req: dict) -> dict:
    """Keep one unit of every axis so a local probe runs exactly one debug point."""
    out = json.loads(json.dumps(req))
    c = out["corners"]
    c["process"] = c["process"][:1]
    c["temperature_c"] = c["temperature_c"][:1]
    c["supply_v"] = {k: v[:1] for k, v in c["supply_v"].items()}
    if "params" in c:
        c["params"] = {k: v[:1] for k, v in c["params"].items()}
    if "variants" in c:
        c["variants"] = c["variants"][:1]
    out.pop("monte_carlo", None)
    out["backend"] = "local"
    out["models"] = {**out["models"], "pdk_root": PDK_ROOT}
    out["options"]["timeout_s"] = 900
    return out


def run_klt(args: list[str], timeout: int = 7200) -> dict:
    proc = subprocess.run([KLT, "sim", *args, "--format", "json"], capture_output=True, text=True, timeout=timeout)
    try:
        rep = json.loads(proc.stdout)
    except json.JSONDecodeError:
        rep = {"error": {"message": proc.stdout[-2000:] + proc.stderr[-2000:]}}
    rep["_exit_code"] = proc.returncode
    if proc.stderr:
        rep["_stderr_tail"] = proc.stderr[-3000:]
    return rep


def cmd_requests(names: list[str]) -> None:
    REQUESTS.mkdir(parents=True, exist_ok=True)
    for n in names:
        req = BUILDERS[n]()
        (REQUESTS / f"{n}.request.json").write_text(json.dumps(req, indent=1) + "\n")
        n_units = 1
        c = req["corners"]
        n_units *= len(c["process"]) * len(c["temperature_c"])
        n_units *= len(next(iter(c["supply_v"].values())))
        if "params" in c:
            n_units *= len(next(iter(c["params"].values())))
        n_units *= len(c.get("variants", [1]))
        if "monte_carlo" in req:
            n_units *= req["monte_carlo"]["n"]
        print(f"{n}: {n_units} units -> requests/{n}.request.json")


def _report_path(name: str) -> Path:
    RUNS.mkdir(parents=True, exist_ok=True)
    return RUNS / f"{name}.report.json"


def cmd_probe(name: str) -> int:
    """One unit on the local backend (a debug probe is allowed on the host)."""
    RUNS.mkdir(parents=True, exist_ok=True)
    single = _single_unit(BUILDERS[name]())
    single["netlist"] = str(HERE / Path(single["netlist"]).name)
    rp = RUNS / f"{name}.probe.json"  # `runs/` is gitignored; never write a probe into requests/
    rp.write_text(json.dumps(single, indent=1) + "\n")
    rep = run_klt([str(rp), "-o", str(RUNS / f"{name}-probe"), "--report-out", str(RUNS / f"{name}.probe.report.json")])
    print(json.dumps({k: v for k, v in rep.items() if k != "corners"}, indent=1)[:1500])
    for c in rep.get("corners", []):
        print(c.get("corner_id"), c.get("status"), "runtime_s", c.get("runtime_s"))
        for m in c.get("measurements", []):
            print(f"  {m.get('name'):<14} {m.get('value')} {m.get('status')}")
        for d in c.get("diagnostics", [])[:5]:
            print("  diag", d.get("code"), str(d.get("message"))[:220])
    return rep["_exit_code"]


def cmd_submit(names: list[str], capacity_wait: int, dry_run: bool) -> int:
    cmd_requests(names)
    files = [str(REQUESTS / f"{n}.request.json") for n in names]
    if dry_run:
        return subprocess.run([KLT, "sim", "--dry-run", *files[:1]], timeout=600).returncode
    rep = run_klt(
        [
            "--batch-set", *files,
            "--wait-for-capacity", str(capacity_wait),
            "--capacity-retries", "3",
            "--max-in-flight", "3",
            "--max-units-per-job", "400",
            "-o", str(RUNS),
            "--report-out", str(RUNS / "batch-set.report.json"),
        ],
        timeout=6 * 3600,
    )
    print("batch-set exit", rep.get("_exit_code"), rep.get("status"), rep.get("error"))
    for r in rep.get("requests", []):
        print(" ", r.get("request"), r.get("status"), r.get("report"))
    if rep.get("_stderr_tail"):
        print(rep["_stderr_tail"][-1500:])
    return rep["_exit_code"]


# --------------------------------------------------------------------------- analysis
def _corners(report: dict) -> list[dict]:
    """Units with a result; a shard the fleet never launched (`lost_shard`) is not a result."""
    return [
        c
        for c in report.get("corners", [])
        if c.get("status") in ("pass", "fail", "error")
        and not any(d.get("code") == "lost_shard" for d in c.get("diagnostics", []))
    ]


def _m(c: dict, name: str, *, require_valid: bool = False) -> float | None:
    for m in c.get("measurements", []):
        if m.get("name") == name:
            try:
                value = float(m["value"])
            except (TypeError, ValueError, KeyError):
                return None
            if require_valid and (m.get("status", "pass") not in ("pass", "fail") or not math.isfinite(value)):
                return None
            return value
    return None


def _crossing_observed(c: dict, name: str, value: float | None) -> bool:
    """A valid rate, or evidence that the crossing measurement found too few edges."""
    if value is not None:
        return value >= 0
    # klt reports a null/error measurement and a diagnostic naming that measurement.
    return any(
        m.get("name") == name and m.get("status") == "error" and "value" in m and m["value"] is None
        for m in c.get("measurements", [])
    ) and any(
        d.get("code") == "measurement"
        and (d.get("message") or "").startswith(f"[crossings_insufficient_edges] measurement '{name}':")
        for d in c.get("diagnostics", [])
    )


def _ident(c: dict) -> dict:
    cid = c.get("corner_id", "")
    out = {"corner_id": cid}
    # tt/2.970V/27C/params:... or tt/vdd=2.970_vsw=0.000V/27C/@cref_off/params:...
    m = re.match(r"(\w+)/(?:[a-z_]+=)?([\d.]+)(?:_[^/]*)?V/(-?\d+)C", cid)
    if m:
        out.update(process=m.group(1), vdd=float(m.group(2)), temp_c=int(m.group(3)))
    sv = c.get("supply_v") or {}
    if sv:
        out["supply_v"] = sv
        out["vdd"] = sv.get("vdd", next(iter(sv.values())))
    pm = re.search(r"params:([^/]+)", cid)
    if pm:
        for kv in pm.group(1).split(","):
            if "=" in kv:
                k, v = kv.split("=", 1)
                try:
                    out[k] = float(v)
                except ValueError:
                    out[k] = v
    vm = re.search(r"/@(\w+)(/|$)", cid)
    out["variant"] = vm.group(1) if vm else ""
    return out


def _mc_sigma(values: list[float]) -> tuple[float, float]:
    n = len(values)
    if n < 2:
        return (float("nan"), float("nan"))
    mu = sum(values) / n
    sd = math.sqrt(sum((v - mu) ** 2 for v in values) / (n - 1))
    return mu, sd


def startup_grid(req: dict | None = None) -> dict:
    """The requested `startup` sweep: every PVT point and the `I_bias` units swept at each."""
    c = (req or BUILDERS["startup"]())["corners"]
    points = [
        (p["name"], vdd, temp) for p in c["process"] for vdd in c["supply_v"]["vdd"] for temp in c["temperature_c"]
    ]
    return {
        "points": points,
        "ibias_a": sorted(c["params"]["ibias"]),
        "units": len(points) * len(c["params"]["ibias"]),
        "process": [p["name"] for p in c["process"]],
        "supplies_v": list(c["supply_v"]["vdd"]),
        "temperatures_c": list(c["temperature_c"]),
    }


def analyse_startup(rep: dict, req: dict | None = None) -> dict:
    """Onset per PVT point from the `I_bias` sweep, prescaler-sensed onset, and the coverage of the requested grid.

    Each requested bias needs valid early and late tank amplitudes for the growth comparison
    and a clock amplitude for the prescaler check. When both signals have sufficient amplitude,
    it also needs both crossing observations to grade the divide-by-four ratio.
    A unit short of any of these is missing coverage. The observed tank growth,
    prescaler sensing, and top-of-sweep readings each use their own measurements.
    """
    grid = startup_grid(req)
    requested_points = set(grid["points"])
    requested_biases = set(grid["ibias_a"])
    amplitudes = ("amp_early", "amp_late", "ck_pp")
    frequencies = ("f_osc", "f_ck")
    min_clock_pp = 2.5
    points: dict[tuple, list[tuple[float, dict]]] = {}
    for c in _corners(rep):
        i = _ident(c)
        key = (i.get("process"), i.get("vdd"), i.get("temp_c"))
        ib = i.get("ibias")
        if key in requested_points and ib in requested_biases:
            points.setdefault(key, []).append((ib, c))

    rows = []
    units_returned = 0
    returned_points = set()
    for key, items in sorted(points.items()):
        covered = set()
        onset = sensed = None
        top_bias = None
        top = {"f_osc": None, "amp_late": None}
        for ib, c in sorted(items, key=lambda item: item[0]):
            values = {name: _m(c, name, require_valid=True) for name in (*amplitudes, *frequencies)}
            if all(value is None for value in values.values()):
                continue
            returned_points.add(key)
            early, amp, ck_pp = (values[name] for name in amplitudes)
            f_osc, f_ck = (values[name] for name in frequencies)

            if onset is None and early is not None and amp is not None:
                if amp > OSC_MIN_V and (early <= 0 or amp >= early * 0.98):
                    onset = ib
            can_sense = amp is not None and amp >= OSC_MIN_V and ck_pp is not None and ck_pp > min_clock_pp
            if sensed is None and can_sense and f_osc is not None and f_ck is not None and f_osc > 0 and f_ck > 0:
                if abs(f_ck / f_osc - 0.25) < 0.02:
                    sensed = ib

            if all(values[name] is not None for name in amplitudes) and (
                not can_sense or all(_crossing_observed(c, name, values[name]) for name in frequencies)
            ):
                covered.add(ib)

            # Use the highest bias with a tank reading. At a repeated bias,
            # prefer a result containing both readings; keep them from the same unit.
            tank = {"amp_late": amp, "f_osc": f_osc if f_osc is not None and f_osc >= 0 else None}
            available = sum(value is not None for value in tank.values())
            if available and (
                top_bias is None or ib > top_bias or available > sum(value is not None for value in top.values())
            ):
                top_bias, top = ib, tank

        if key not in returned_points:
            continue
        units_returned += len(covered)
        rows.append(
            {
                "process": key[0], "vdd": key[1], "temp_c": key[2],
                "i_onset_a": onset, "i_onset_prescaler_sensed_a": sensed,
                "ibias_missing_a": [v for v in grid["ibias_a"] if v not in covered],
                "ibias_at_top_a": top_bias,
                "f_osc_at_top_hz": top["f_osc"],
                "amp_at_top_v": top["amp_late"],
            }
        )
    onsets = [p["i_onset_a"] for p in rows if p["i_onset_a"]]
    highest = max(onsets, default=None)
    return {
        "points": rows,
        "requested": grid,
        "units_returned": units_returned,
        "missing_points": [
            {"process": k[0], "vdd": k[1], "temp_c": k[2]}
            for k in sorted(grid["points"])
            if k not in returned_points
        ],
        "i_onset_highest_a": highest,
        "i_onset_highest_at": [
            (p["process"], p["vdd"], p["temp_c"]) for p in rows if p["i_onset_a"] and p["i_onset_a"] == highest
        ],
        "i_onset_lowest_a": min(onsets, default=None),
    }


def analyse_l_extract(rep: dict, gm_rep_by_key=None) -> dict:
    """Two-frequency L per spiral at each corner, against the drawn-geometry estimate."""
    by = {}
    for c in _corners(rep):
        i = _ident(c)
        key = (i.get("process"), round(i.get("l_sp", 0) * 1e9, 4))
        by.setdefault(key, {})[i.get("variant")] = c
    rows = []
    for (proc, l_nh), v in sorted(by.items()):
        a1 = _m(v.get("cref_off", {}), "amp_late") or 0.0
        a2 = _m(v.get("cref_on", {}), "amp_late") or 0.0
        f1 = _m(v.get("cref_off", {}), "f_osc") if a1 >= 0.05 else None
        f2 = _m(v.get("cref_on", {}), "f_osc") if a2 >= 0.05 else None
        if not f1 or not f2:
            rows.append({"process": proc, "spiral_l_wheeler_nh": l_nh, "f1_hz": f1, "f2_hz": f2, "amp1_v": a1, "amp2_v": a2, "status": "not oscillating in both switch states"})
            continue
        l_ext = ((1 / (2 * math.pi * f2) ** 2) - (1 / (2 * math.pi * f1) ** 2)) / (DELTA_C_REF_PF * 1e-12)
        c0 = 1 / ((2 * math.pi * f1) ** 2 * l_ext)
        rows.append(
            {
                "process": proc, "spiral_l_wheeler_nh": l_nh,
                "f1_hz": f1, "f2_hz": f2,
                "amp1_v": a1, "amp2_v": a2,
                "amp_ratio": (a2 / a1) if a1 else None,
                "l_extracted_nh": l_ext * 1e9,
                "l_error_vs_wheeler_pct": (l_ext * 1e9 / l_nh - 1) * 100,
                "c0_pf": c0 * 1e12,
            }
        )
    return {"rows": rows, "delta_c_ref_pf": DELTA_C_REF_PF}


def analyse_loss_partition(rep: dict) -> dict:
    """Per-corner `R_p,tank` and its partition; the core's negative conductance and loop gain."""
    by = {}
    for c in _corners(rep):
        i = _ident(c)
        key = (i.get("process"), i.get("vdd"), i.get("temp_c"), i.get("ibias"), round(i.get("l_sp", 0) * 1e9, 4))
        by.setdefault(key, {})[i.get("k_fb")] = c
    rows = []
    for key, v in sorted(by.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2], kv[0][4], kv[0][3])):
        c0, c1 = v.get(0.0), v.get(1.0)
        if not c0 or not c1:
            continue
        g_pass = _m(c0, "yd_re")
        g_tot = _m(c1, "yd_re")
        b_tot = _m(c1, "yd_im")
        if g_pass is None or g_tot is None:
            continue
        g_sp = None
        r_sp = _m(c0, "r_sp")
        l_sp = _m(c0, "l_sp")
        f = AC_F_HZ
        if c0.get("params") and "r_sp" in c0["params"]:
            r_sp = c0["params"]["r_sp"]
            l_sp = c0["params"]["l_sp"]
            x = 2 * math.pi * f * l_sp
            g_sp = r_sp / (r_sp**2 + x**2)
        parts = {
            "spiral_dc_only": g_sp,
            "mim_model": _m(c0, "ymim_re"),
            "delta_c_ref_switches": (_m(c0, "ysw_re") or 0.0) / 2,
            "prescaler_tap": (_m(c0, "ypr_re") or 0.0),
            "core_gds": (_m(c0, "gds_n1") or 0.0) / 2,
            "pmos_feed_gds": (_m(c0, "gds_p1") or 0.0) / 2,
        }
        g_neg = g_tot - g_pass
        gm_core = -2 * g_neg
        gm_rep = _m(c1, "yrep_re")
        rows.append(
            {
                "process": key[0], "vdd": key[1], "temp_c": key[2], "ibias_a": key[3], "spiral_l_nh": key[4],
                "rp_tank_ohm": 1 / g_pass if g_pass > 0 else float("inf"),
                "partition_s": parts,
                "partition_sum_s": sum(x for x in parts.values() if x is not None),
                "y_total_re_s": g_tot, "y_total_im_s": b_tot,
                "g_neg_core_s": g_neg,
                "gm_core_s": gm_core, "gm_replica_s": gm_rep,
                "loop_gain": (-g_neg / g_pass) if g_pass > 0 else float("nan"),
                "c_tank_eff_pf": (-b_tot / (2 * math.pi * f)) * 1e12,
                "f_osc_small_signal_ghz": (
                    math.sqrt(1 / (l_sp * (-b_tot / (2 * math.pi * f)))) / (2 * math.pi) / 1e9
                    if b_tot < 0 and l_sp
                    else None
                ),
            }
        )
    return {"rows": rows}


def analyse_replica_dc(rep: dict) -> dict:
    """`gm_replica(I_bias)` by central difference of the bus sense voltage."""
    rows = []
    for c in _corners(rep):
        i = _ident(c)
        for k in range(5, 121, 5):
            va = _m(c, f"vg_{k:03d}a")
            vb = _m(c, f"vg_{k:03d}b")
            if va is None or vb is None or abs(vb - va) < 1e-9:
                continue
            gm = 1e-4 / (vb - va)  # replica pair (two devices): total transconductance
            rows.append(
                {
                    "process": i.get("process"), "vdd": i.get("vdd"), "temp_c": i.get("temp_c"),
                    "ibias_a": k * 1e-4, "v_gmrep_v": va,
                    "gm_replica_pair_s": gm, "gm_per_core_device_s": gm / 2,
                    "vds_core_v": _m(c, f"vds_core_{k:03d}"), "vds_replica_v": _m(c, f"vds_rep_{k:03d}"),
                }
            )
    return {"rows": rows}


def analyse_mc_gm(rep: dict) -> dict:
    """Per-sample replica-to-core `gm` mismatch and switched-branch mismatch.

    `gm_core = gm(Xn1) + gm(Xn2)` and `gm_replica = gm(Xr1) + gm(Xr2)` are read
    from each sample's operating point; the switched branches are compared as
    the capacitance of the in-tank branch against its matched replica.
    """
    groups: dict[tuple, list] = {}
    for c in _corners(rep):
        i = _ident(c)
        gmn1, gmn2, gmr1, gmr2 = (_m(c, k) for k in ("gm_n1", "gm_n2", "gm_r1", "gm_r2"))
        if None in (gmn1, gmn2, gmr1, gmr2):
            continue
        key = (i.get("process"), i.get("ibias"), i.get("variant"))
        sw_t = abs(_m(c, "ysw_im") or 0.0) / (2 * math.pi * AC_F_HZ)
        sw_r = abs(_m(c, "yref_im") or 0.0) / (2 * math.pi * AC_F_HZ)
        groups.setdefault(key, []).append((gmn1 + gmn2, gmr1 + gmr2, sw_t, sw_r))
    rows = []
    for (proc, ib, var), items in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2])):
        core = [g for g, _, _, _ in items]
        replica = [r for _, r, _, _ in items]
        delta = [(r - cc) / cc for cc, r in zip(core, replica, strict=True) if cc > 0]
        mu, sd = _mc_sigma(delta)
        d_c = [(t - r) / r for _, _, t, r in items if r > 1e-15 and t > 1e-15]
        mu_c, sd_c = _mc_sigma(d_c) if d_c else (float("nan"), float("nan"))
        rows.append(
            {
                "process": proc, "ibias_a": ib, "variant": var, "n": len(delta),
                "gm_core_mean_s": sum(core) / len(core), "gm_replica_mean_s": sum(replica) / len(replica),
                "gm_replica_to_core_mean_pct": mu * 100,
                "gm_replica_to_core_sigma_pct": sd * 100,
                "c_branch_tank_fF": (sum(t for _, _, t, _ in items) / len(items)) * 1e15,
                "c_branch_ref_fF": (sum(r for _, _, _, r in items) / len(items)) * 1e15,
                "c_branch_mean_mismatch_pct": mu_c * 100,
                "c_branch_replica_to_tank_sigma_pct": sd_c * 100,
            }
        )
    return {"rows": rows}


def _lost(c: dict) -> bool:
    return any(d.get("code") == "lost_shard" for d in c.get("diagnostics", []))


def analyse_prescaler(rep: dict) -> dict:
    rows = []
    lost = []
    for c in rep.get("corners", []):
        if _lost(c):
            i = _ident(c)
            lost.append((i.get("process"), i.get("vdd"), i.get("temp_c"), i.get("amp"), i.get("f_drv")))
    for c in _corners(rep):
        i = _ident(c)
        f = i.get("f_drv")
        if not f:
            continue
        f_ck = _m(c, "f_ck")
        f_t0 = _m(c, "f_t0")
        ok = (
            f_ck and f_t0 and abs(f_ck / f - 0.25) < 0.01 and abs(f_t0 / f - 0.125) < 0.02
            and (_m(c, "ck_pp") or 0) > 3.0 and (_m(c, "t0_pp") or 0) > 3.0
            and all((_m(c, f"t{k}_pp") or 0) > 0.05 for k in (1, 2, 3))
        )
        rows.append(
            {
                "process": i.get("process"), "vdd": i.get("vdd"), "temp_c": i.get("temp_c"),
                "f_in_hz": f, "amp_v": i.get("amp"), "f_ck_hz": f_ck, "f_t0_hz": f_t0,
                "toggling": bool(ok),
                "f_cml_max_ghz": None,
            }
        )
    # maximum toggling input per PVT x amplitude (the first failure bounds f_max)
    by = {}
    for r in rows:
        by.setdefault((r["process"], r["vdd"], r["temp_c"], r["amp_v"]), []).append(r)
    gap_groups = 0
    for key, rs in by.items():
        rs.sort(key=lambda r: r["f_in_hz"])
        fmax = 0.0
        stop = None  # first failing frequency
        for r in rs:
            if r["toggling"]:
                fmax = r["f_in_hz"]
            else:
                stop = r["f_in_hz"]
                break
        # a lost unit below the first failure (or anywhere when none failed) means
        # the walk may have stepped over a failing frequency it never saw
        gap = any(lk[:4] == key and lk[4] and (stop is None or lk[4] < stop) for lk in lost)
        gap_groups += gap
        for r in rs:
            r["f_cml_max_ghz"] = fmax / 1e9
            r["f_max_walk_has_gap"] = gap
    return {"rows": rows, "lost_units": len(lost), "groups": len(by), "groups_with_gap": gap_groups}


OSC_MIN_V = 0.05  # differential peak-to-peak that counts as oscillating


def analyse_tank_band(rep: dict) -> dict:
    rows = []
    for c in _corners(rep):
        i = _ident(c)
        amp = _m(c, "amp_late") or 0.0
        f_osc = _m(c, "f_osc") if amp >= OSC_MIN_V else None
        f_ck = _m(c, "f_ck")
        rows.append(
            {
                "process": i.get("process"), "vdd": i.get("vdd"), "temp_c": i.get("temp_c"),
                "spiral_l_nh": round(i.get("l_sp", 0) * 1e9, 3),
                "f_osc_hz": f_osc, "amp_late_v": _m(c, "amp_late"),
                "oscillating": amp >= OSC_MIN_V,
                "prescaler_ok": bool(f_osc and f_ck and abs(f_ck / f_osc - 0.25) < 0.01 and (_m(c, "ck_pp") or 0) > 2.5),
            }
        )
    return {"rows": rows}


CV_A, CV_B, CV_C, CV_D = 0.002458, 0.001533, 1.515152, 0.560606  # cap_nmos_03v3_b, typical
CV_AREA_UM2 = 200.0


def c_var_fF_um2(v: float) -> float:
    """The PDK varactor's C(V) density (fF/um^2) at v = V(gate) - V(bottom).

    The model's `cvar1..4` are in pF/um^2 (`c_length*c_width*(cvar1+cvar2*tanh)`
    with lengths in metres), i.e. 2.458 fF/um^2 at the top of the tanh."""
    return 1e3 * (CV_A + CV_B * math.tanh(CV_C * v + CV_D))


def c_amplitude_weighted_fF_um2(v_dc: float, amp: float, n: int = 64) -> float:
    """Mean of C(V) over a sinusoidal swing of amplitude `amp` about `v_dc`."""
    return sum(c_var_fF_um2(v_dc + amp * math.sin(2 * math.pi * k / n)) for k in range(n)) / n


def q_var_fV_um2(v: float) -> float:
    """Model charge density (fF V/um^2) at v = V(gate) - V(bottom): the exact
    integral of `c_var_fF_um2`, i.e. the charge law `lc_osc_rfv.spice` simulates."""
    return 1e3 * (CV_A * v + (CV_B / CV_C) * math.log(math.cosh(CV_C * v + CV_D)))


def c_charge_avg_fF_um2(v_lo: float, v_hi: float) -> float:
    """Charge-averaged C(V) density over the plate excursion `v_lo` -> `v_hi`:
    `(Q(v_hi) - Q(v_lo)) / (v_hi - v_lo)`, in closed form."""
    return (q_var_fV_um2(v_hi) - q_var_fV_um2(v_lo)) / (v_hi - v_lo)


def c_cbcm_charge_avg_fF_um2(vctrl: float, vdd: float) -> float:
    """Analytical stand-in for the CBCM reading at `V_ctrl` (fF/um^2).

    The CBCM driver swings the gate 0 -> `vdd` while the bottom plate sits at
    `vctrl`, so v(gate, bottom) runs `-vctrl` -> `vdd - vctrl`: raising the
    bottom plate lowers both end-points of that window."""
    return c_charge_avg_fF_um2(-vctrl, vdd - vctrl)


def analyse_rfv_fvctrl(rep: dict) -> dict:
    rows = []
    for c in _corners(rep):
        i = _ident(c)
        amp = _m(c, "amp_late") or 0.0
        f = _m(c, "f_osc") if amp >= OSC_MIN_V else None
        v = i.get("vctrl")
        row = {
            "process": i.get("process"), "temp_c": i.get("temp_c"), "vdd_v": i.get("vdd"), "vctrl_v": v,
            "f_osc_hz": f, "amp_diff_late_v": _m(c, "amp_late"),
            "vctrl_ripple_pp_v": _m(c, "vctrl_pp"),
            "oscillating": amp >= OSC_MIN_V,
        }
        if f:
            # Implied differential tank C from the simulated f_osc and the drawn L, then the
            # varactor's share once the fixed part (MIM + held-on branches + core parasitics,
            # calibrated on the tt/27C/3.3 V, V_ctrl = 0 unit) is removed.
            c_eff = 1 / ((2 * math.pi * f) ** 2 * (i.get("l_sp") or 0))
            row["c_tank_implied_pf"] = c_eff * 1e12
        rows.append(row)
    return {"rows": rows}


def analyse_rfv_cbcm(rep: dict) -> dict:
    """Charge-averaged C(V_ctrl) from `(I_DUT - I_REF)/(V_DD f)` and the decap ripple."""
    f = 6.25e6
    area_um2 = 40 * 5.0  # 40 fingers x (1 um x 5 um)
    rows = []
    for c in _corners(rep):
        i = _ident(c)
        idut, iref = _m(c, "idut"), _m(c, "iref")
        vpp = _m(c, "vctrl_pp")
        vdd = (i.get("supply_v") or {}).get("vdd_dut")
        if idut is None or iref is None or vpp is None or not vdd:
            continue
        cbar = (idut - iref) / (vdd * f)
        rows.append(
            {
                "process": i.get("process"), "temp_c": i.get("temp_c"), "vdd_v": vdd, "vctrl_v": i.get("vctrl"),
                "i_dut_a": idut, "i_ref_a": iref, "c_bar_pf": cbar * 1e12,
                "c_bar_fF_um2": cbar * 1e15 / area_um2,
                "delta_vb_pct": vpp / vdd * 100,
                "ripple_ok": vpp / vdd <= DECAP_RIPPLE_MAX,
            }
        )
    no_result = [
        {"corner_id": (c.get("corner_id") or "")[:64], "diagnostic": (c.get("diagnostics") or [{}])[0].get("code")}
        for c in rep.get("corners", [])
        if c.get("status") != "pass" and not _lost(c)
    ]
    return {"rows": rows, "f_cbcm_hz": f, "dut_area_um2": area_um2, "no_result": no_result}


ANALYSERS = {
    "startup": analyse_startup,
    "tank_band": analyse_tank_band,
    "l_extract": analyse_l_extract,
    "loss_partition": analyse_loss_partition,
    "replica_dc": analyse_replica_dc,
    "mc_gm": analyse_mc_gm,
    "prescaler_fmax": analyse_prescaler,
    "rfv_fvctrl": analyse_rfv_fvctrl,
    "rfv_cbcm": analyse_rfv_cbcm,
}


# --------------------------------------------------------------------------- evidence
def _fmt(v, nd=4):
    if v is None:
        return "n/a"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (list, tuple)):
        return ", ".join(_fmt(x, nd) for x in v) or "none"
    if isinstance(v, float):
        if math.isnan(v):
            return "nan"
        if v == 0:
            return "0"
        if abs(v) < 1e-3 or abs(v) >= 1e5:
            return f"{v:.{nd}e}"
        return f"{v:.{nd}g}"
    return str(v)


def _table(rows: list[dict], cols: list[str]) -> list[str]:
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join(_fmt(r.get(k)) for k in cols) + " |")
    return out


def _verdict(name: str, an: dict) -> tuple[str, list[str]]:
    """Pass/fail per the spec-named bound; `characterized` where no bound is named."""
    lines = []
    if name == "startup":
        pts, missing, grid = an["points"], an["missing_points"], an["requested"]
        # Only a point with every requested `I_bias` unit back is graded: a gap is coverage, never a finding.
        partial = [p for p in pts if p["ibias_missing_a"]]
        graded = [p for p in pts if not p["ibias_missing_a"]]
        bad = [p for p in graded if p["i_onset_a"] is None]
        unsensed = [p for p in graded if p["i_onset_a"] and not p["i_onset_prescaler_sensed_a"]]
        ib = grid["ibias_a"]
        span = f"{_fmt(ib[0])}-{_fmt(ib[-1])} A" if ib else "n/a"
        n_pvt, n_partial = len(grid["points"]), len(partial)

        def where(p: dict) -> str:
            return f"{p['process']}/{p['vdd']:g} V/{p['temp_c']}C"

        def named(ps: list[dict]) -> str:
            return ", ".join(where(p) for p in ps) or "none"

        def gap(p: dict) -> str:
            state = "; no onset observed" if p["i_onset_a"] is None else ""
            return f"{where(p)} (missing {_fmt(p['ibias_missing_a'])} A{state})"

        lines.append(
            f"- Requested grid: {n_pvt} PVT points ({len(grid['process'])} process x {len(grid['supplies_v'])} supplies"
            f" x {len(grid['temperatures_c'])} temperatures) x {len(ib)} `I_bias` units ({span})"
            f" = {grid['units']} units; returned with a result: {an['units_returned']} units on {len(pts)} PVT points;"
            f" PVT points with no returned unit: {len(missing)};"
            f" PVT points with an incomplete `I_bias` sweep: {n_partial}"
        )
        at = ", ".join(f"{p}/{v:g} V/{t}C" for p, v, t in an["i_onset_highest_at"]) or "n/a"
        with_onset = sum(p["i_onset_a"] is not None for p in pts)
        lines.append(
            f"- Highest observed onset `I_start` = {_fmt(an['i_onset_highest_a'])} A at {at};"
            f" lowest {_fmt(an['i_onset_lowest_a'])} A;"
            f" {with_onset} of {n_pvt} requested PVT points with an observed onset"
        )
        lines.append(
            f"- No onset within the sweep (never oscillates through `I_bias` = {_fmt(ib[-1] if ib else None)} A):"
            f" {len(bad)}: {named(bad)}"
        )
        lines.append(
            f"- Oscillates but the prescaler never senses it within the sweep: {len(unsensed)}: {named(unsensed)}"
        )
        lines.append(f"- PVT points with no returned unit (not graded): {len(missing)}: {named(missing)}")
        gaps = ", ".join(gap(p) for p in partial) or "none"
        lines.append(f"- PVT points with an incomplete `I_bias` sweep (not graded): {n_partial}: {gaps}")
        lines.append(
            "- `ibias_at_top_a`: highest returned `I_bias` with a late tank amplitude or oscillator frequency reading;"
            " `f_osc_at_top_hz` and `amp_at_top_v` are the available readings at that bias"
        )
        cols = ["process", "vdd", "temp_c", "i_onset_a", "i_onset_prescaler_sensed_a", "ibias_missing_a"]
        lines += _table(pts, [*cols, "ibias_at_top_a", "f_osc_at_top_hz", "amp_at_top_v"])
        complete = bool(pts) and not missing and not partial
        return ("pass" if complete and not bad and not unsensed else "fail"), lines
    if name == "tank_band":
        rows = an["rows"]
        osc = [r for r in rows if r["oscillating"]]
        fs = [r["f_osc_hz"] for r in osc]
        no_osc = [r for r in rows if not r["oscillating"]]
        bad_div = [r for r in osc if not r["prescaler_ok"]]
        by_l = {}
        for r in osc:
            by_l.setdefault(r["spiral_l_nh"], []).append(r["f_osc_hz"] / 1e9)
        lines.append(f"- {len(rows)} units at `I_bias` = {IBIAS_NOMINAL_A} A, switch off; oscillating (>= {OSC_MIN_V} V pp differential): {len(osc)}; not oscillating: {len(no_osc)}; oscillating but prescaler `/4` wrong: {len(bad_div)}")
        if fs:
            lines.append(f"- `f_osc` range {min(fs) / 1e9:.3f}-{max(fs) / 1e9:.3f} GHz; in-band (1.4-2.1 GHz): {sum(1 for f in fs if 1.4e9 <= f <= 2.1e9)} of {len(fs)}")
        lines.append("- per spiral (GHz): " + ", ".join(f"{lh:.2f} nH {min(v):.3f}-{max(v):.3f}" for lh, v in sorted(by_l.items())))
        lines += _table([r for r in no_osc], ["process", "vdd", "temp_c", "spiral_l_nh", "amp_late_v"]) if no_osc else []
        lines += _table(bad_div[:12], ["process", "vdd", "temp_c", "spiral_l_nh", "f_osc_hz", "amp_late_v"])
        ok = not no_osc and not bad_div and fs and all(1.4e9 <= f <= 2.1e9 for f in fs)
        return ("pass" if ok else "fail"), lines
    if name == "l_extract":
        rows = an["rows"]
        lines.append(f"- `delta-C_ref` (differential) = {an['delta_c_ref_pf']} pF; `L_ext = (1/(2 pi f2)^2 - 1/(2 pi f1)^2)/delta-C_ref` with `f1` = switch off, `f2` = switch on")
        lines += _table(rows, ["process", "spiral_l_wheeler_nh", "f1_hz", "f2_hz", "amp1_v", "amp2_v", "l_extracted_nh", "l_error_vs_wheeler_pct", "c0_pf"])
        errs = [abs(r["l_error_vs_wheeler_pct"]) for r in rows if "l_error_vs_wheeler_pct" in r]
        lines.append(
            f"- |L_ext / L_wheeler - 1| range: {_fmt(min(errs)) if errs else 'n/a'} - {_fmt(max(errs)) if errs else 'n/a'} % "
            "(amplitude and switch parasitics included; this is the systematic residual the on-die method carries)"
        )
        return "characterized", lines
    if name == "loss_partition":
        rows = an["rows"]
        lines.append("- `R_p,tank = 1/Re(Y_diff)` with the pair biased but not regenerating (`k_fb = 0`); `G_neg = Re(Y_diff, k_fb = 1) - Re(Y_diff, k_fb = 0)`; `gm_core = -2 G_neg` (sum of the two devices)")
        lines += _table(rows, ["process", "vdd", "temp_c", "ibias_a", "rp_tank_ohm", "loop_gain", "gm_core_s", "gm_replica_s", "c_tank_eff_pf", "f_osc_small_signal_ghz"])
        parts = rows[0]["partition_s"] if rows else {}
        lines.append("- partition at the first row (S, differential-equivalent): " + ", ".join(f"{k} = {_fmt(v)}" for k, v in parts.items()) + f"; sum = {_fmt(rows[0]['partition_sum_s']) if rows else 'n/a'} S vs measured Re(Y) = {_fmt(1 / rows[0]['rp_tank_ohm']) if rows else 'n/a'} S")
        rp = [r["rp_tank_ohm"] for r in rows]
        lg = [r["loop_gain"] for r in rows if r["ibias_a"] == IBIAS_MAX_A]
        lines.append(f"- `R_p,tank` range {_fmt(min(rp))} - {_fmt(max(rp))} ohm; worst small-signal loop gain at `I_bias` = {IBIAS_MAX_A} A: {_fmt(min(lg)) if lg else 'n/a'}")
        if not lg:
            lines.append(f"- startup-margin bound `gm_max >= {STARTUP_MARGIN_MIN:g}x (2/R_p,tank)` (spec `RF-L`, inherited by `RF-V`): not evaluable, no row at `I_bias` = {IBIAS_MAX_A} A")
            return "fail", lines
        met = min(lg) >= STARTUP_MARGIN_MIN
        lines.append(f"- startup-margin bound `gm_max >= {STARTUP_MARGIN_MIN:g}x (2/R_p,tank)` (spec `RF-L`, inherited by `RF-V`), i.e. loop gain >= {STARTUP_MARGIN_MIN:g} at `I_bias` = {IBIAS_MAX_A} A: worst case {_fmt(min(lg))}: {'pass' if met else 'FAIL'}")
        return ("pass" if met else "fail"), lines
    if name == "replica_dc":
        rows = an["rows"]
        lines.append("- `gm_replica` = d(I_bias)/d(V_gmrep) of the two-device replica pair (central difference, 0.1 mA); the spec's per-device `gm(I_start)` is half of it")
        lines += _table([r for r in rows if round(r["ibias_a"] * 1e4) % 10 == 0], ["process", "vdd", "temp_c", "ibias_a", "v_gmrep_v", "gm_replica_pair_s", "vds_core_v", "vds_replica_v"])
        return "characterized", lines
    if name == "mc_gm":
        rows = an["rows"]
        lines.append("- per-sample `(gm_replica - gm_core)/gm_core` from each sample's operating point (gf180mcu `sw_stat_mismatch = 1`, klt-seeded); sigma is the 1:1 `Q_tank` uncertainty term. The PDK MIM model carries no per-instance mismatch (`mc_c_cox_2p0ff` is a global `agauss`), so the `delta-C_ref` MIM Pelgrom term is **not modelled**; only the switch-parasitic part is.")
        sig = [r["gm_replica_to_core_sigma_pct"] for r in rows if r["n"] >= 10]
        if sig:
            lines.append(f"- replica-to-core `gm` mismatch sigma over {len(sig)} groups: {min(sig):.2f} - {max(sig):.2f} % (worst case maps 1:1 into `Q_tank`)")
        lines += _table(rows, ["process", "ibias_a", "variant", "n", "gm_core_mean_s", "gm_replica_mean_s", "gm_replica_to_core_sigma_pct", "c_branch_tank_fF", "c_branch_ref_fF", "c_branch_replica_to_tank_sigma_pct"])
        return "characterized", lines
    if name == "prescaler_fmax":
        rows = [r for r in an["rows"] if r["amp_v"] == 0.25]
        by = {}
        for r in rows:
            by.setdefault((r["process"], r["vdd"], r["temp_c"]), r["f_cml_max_ghz"])
        lines.append("- `toggling` = CML `/4` and ripple stage 0 within 1 % / 2 % of ratio with full-swing outputs and stages 1-3 moving; the later ripple stages run slower on identical cells and are inferred")
        lines += _table([{"process": k[0], "vdd": k[1], "temp_c": k[2], "f_max_ghz_at_0p25v": v} for k, v in sorted(by.items())], ["process", "vdd", "temp_c", "f_max_ghz_at_0p25v"])
        amps = sorted({r["amp_v"] for r in an["rows"]})
        lines.append(f"- amplitudes swept (V, single-ended): {amps}; the band requirement is 1.4-2.1 GHz")
        worst = min(by.values()) if by else 0
        lines.append(f"- units lost to fleet shard loss and excluded: {an.get('lost_units', 0)}; (process, vdd, temp, amplitude) groups: {an.get('groups', 0)}, of which {an.get('groups_with_gap', 0)} have a missing frequency at or below their reported `f_max` walk, so those `f_max` values are upper bounds the record cannot confirm")
        return ("pass" if worst >= 2.1 else "fail"), lines
    if name == "rfv_fvctrl":
        rows = an["rows"]
        tt = [r for r in rows if r["process"] == "tt" and r["temp_c"] == 27 and r["f_osc_hz"]]
        fs = [r["f_osc_hz"] / 1e9 for r in tt]
        lines.append(f"- `RF-V` `f(V_ctrl)` on tt/27C/3.3 V: {min(fs):.4f} - {max(fs):.4f} GHz ({(max(fs) / min(fs) - 1) * 100:.1f} % tuning, {len(tt)} oscillating points)")
        # Amplitude-weighted vs DC vs CBCM charge average, at the simulated tank amplitude.
        mapping = []
        for r in sorted(tt, key=lambda r: r["vctrl_v"]):
            v_dc = r.get("vctrl_v")
            amp = (r["amp_diff_late_v"] or 0.0) / 4  # single-ended amplitude = differential pp / 4
            v_g = 2.5 - v_dc  # tank node DC ~2.5 V (simulated vop_avg); v(1,2) = V_g - V_ctrl
            cbcm = c_cbcm_charge_avg_fF_um2(v_dc, r["vdd_v"]) if v_dc is not None and r.get("vdd_v") else None
            mapping.append(
                {
                    "vctrl_v": v_dc,
                    "f_osc_ghz": r["f_osc_hz"] / 1e9,
                    "amp_se_v": amp,
                    "c_dc_fF_um2": c_var_fF_um2(v_g),
                    "c_amp_weighted_fF_um2": c_amplitude_weighted_fF_um2(v_g, amp) if amp else None,
                    "c_cbcm_charge_avg_analytical_fF_um2": cbcm,
                }
            )
        lines.append(
            "- C(V) of `cap_nmos_03v3_b` around the tank operating point (v(1,2) = 2.5 V - V_ctrl): DC value, "
            "amplitude-weighted at the simulated single-ended swing, and the analytical comparison to the CBCM charge "
            "average at the same V_ctrl: the model charge over the CBCM plate excursion "
            "v(1,2) = -V_ctrl -> V_DD - V_ctrl divided by V_DD, for an ideal full-swing gate (fF/um^2)"
        )
        lines += _table(mapping, ["vctrl_v", "f_osc_ghz", "amp_se_v", "c_dc_fF_um2", "c_amp_weighted_fF_um2", "c_cbcm_charge_avg_analytical_fF_um2"])
        allfs = [r["f_osc_hz"] for r in rows if r["f_osc_hz"]]
        non = [r for r in rows if not r["oscillating"]]
        lines.append(f"- all corners: {min(allfs) / 1e9:.3f} - {max(allfs) / 1e9:.3f} GHz over {len(allfs)} oscillating units of {len(rows)}; not oscillating at `I_bias` = {IBIAS_NOMINAL_A} A: {len(non)}")
        if non:
            lines += _table(non[:12], ["process", "temp_c", "vctrl_v", "amp_diff_late_v"])
        return ("pass" if rows and not non else "fail"), lines
    if name == "rfv_cbcm":
        rows = an["rows"]
        if not rows:
            lines.append(f"- no unit produced a result ({len(an.get('no_result', []))} without one); `delta_Vb` bound not evaluable")
            return "fail", lines
        worst = max(r["delta_vb_pct"] for r in rows)
        tt = [r for r in rows if r["process"] == "tt" and r["temp_c"] == 27]
        lo = min(r["c_bar_fF_um2"] for r in rows)
        hi = max(r["c_bar_fF_um2"] for r in rows)
        lines.append(f"- `delta_Vb = pp(V_ctrl)/V_DD` worst case {_fmt(worst, 3)} % (bound <= 1 %): {'pass' if worst <= 1 else 'FAIL'}")
        lines.append(f"- charge-averaged density range over all corners: {_fmt(lo)} - {_fmt(hi)} fF/um^2 (ratio {_fmt(hi / lo)}); model end-points are 0.925-3.991 fF/um^2 and are not reachable by the 0-3.3 V average")
        lines += _table(tt, ["vctrl_v", "i_dut_a", "i_ref_a", "c_bar_pf", "c_bar_fF_um2", "delta_vb_pct"])
        non = an.get("no_result", [])
        if non:
            lines.append(f"- units without a result: {len(non)} of {len(an['rows']) + len(non)} (fleet per-unit timeout at 900 s or a transient that did not converge); these carry no `delta_Vb` verdict")
            lines += _table([{"corner_id": c.get("corner_id", "")[:60], "diagnostic": (c.get("diagnostics") or [{}])[0].get("code")} for c in non[:12]], ["corner_id", "diagnostic"])
        return ("pass" if worst <= DECAP_RIPPLE_MAX * 100 and rows and not non else "fail"), lines
    return "characterized", lines


def mint_id(name: str) -> str:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True).stdout.strip() or "nosha"
    return f"{stamp}-{sha}-{name}"


def cmd_record(
    name: str,
    report_path: str | None = None,
    rid: str | None = None,
    note: str | None = None,
    supersedes: str | None = None,
) -> int:
    """Append one evidence record; `supersedes` derives it from an earlier record's own raw report."""
    raw_report = None
    if supersedes:
        prior, bundle = RECORDS / f"{supersedes}.md", RECORDS / f"{supersedes}.report.json.gz"
        if not supersedes.endswith(f"-{name}") or not prior.is_file() or not bundle.is_file():
            print(f"error: --supersedes {supersedes!r} does not name a recorded {name} "
                  f"with its bundled raw report in {RECORDS}")
            return 2
        if not note:
            print("error: --supersedes needs --note, the reason the earlier record is withdrawn")
            return 2
        raw, raw_report = gzip.decompress(bundle.read_bytes()), bundle.name
    elif report_path:
        raw = Path(report_path).read_bytes()
    else:
        print("error: record needs a raw report path, or --supersedes <record id>")
        return 2
    rep = json.loads(raw)
    an = ANALYSERS[name](rep)
    verdict, lines = _verdict(name, an)
    minted = rid is None
    rid = rid or mint_id(name)
    if minted and (RECORDS / f"{rid}.md").exists():
        print(f"error: {RECORDS / f'{rid}.md'} exists; append-only evidence is never rewritten")
        return 2
    if raw_report:
        digest = hashlib.sha256(raw).hexdigest()
    else:
        digest = harness_report.bundle_report(RECORDS, rid, raw, REPO)
        raw_report = f"{rid}.report.json.gz"
    units = rep.get("corners", [])
    status_counts: dict[str, int] = {}
    for c in units:
        status_counts[c.get("status")] = status_counts.get(c.get("status"), 0) + 1
    env = rep.get("environment", {})
    backend = (env.get("backend") or {}).get("resolved", "unknown")
    remote = env.get("remote") or {}
    ids = [remote["job_id"]] if remote.get("job_id") else [j.get("job_id") if isinstance(j, dict) else j for j in remote.get("job_ids") or []]
    job_id = ", ".join(str(j) for j in ids if j) or "n/a"
    lines.insert(0, f"- units: {len(units)} ({', '.join(f'{k}={v}' for k, v in sorted(status_counts.items()))}); report status `{rep.get('status')}`, sha256 `{digest[:16]}`")
    lines.insert(1, f"- backend: `{backend}`; batch job id(s) `{job_id}`; engine {env.get('engine_version', rep.get('engine_version', 'n/a'))}; PDK `{MODELS['pdk']}`; request `requests/{name}.request.json`; raw report `{raw_report}`")
    body = [
        f"# {name} -- {rid}",
        "",
        f"- Record kind: characterization ({name})",
        "- Data provenance: simulated (ngspice via `klt sim`, gf180mcuD models; drawn-geometry spiral estimate)",
        f"- Verdict: **{verdict.upper()}**",
        f"- Question: {next((row.split('|')[2].strip() for row in __doc__.splitlines() if row.startswith(f'| `{name}`')), name)}",
        "- No model-accuracy claim: this checks measurability of the on-die circuit, not that silicon or the PDK models match.",
        "- Spiral model: series `R_dc` + modified-Wheeler `L` from `layout/rf_lc/spirals.py` (DC-only spiral loss; an upper bound on `Q_tank`); substrate/skin loss not modelled.",
        *([f"- Supersedes `{supersedes}`: {note}"] if supersedes else []),
        *([f"- Re-rendered: {note}"] if note and not supersedes else []),
        *lines,
        "",
    ]
    (RECORDS / f"{rid}.md").write_text("\n".join(body))
    print(f"{rid}: {verdict}")
    for row in lines[:3]:
        print("  ", row)
    return 0 if verdict != "fail" else 1


_CITED_REPORT = re.compile(r"^- backend: .*raw report `([\w.-]+\.report\.json\.gz)`", re.MULTILINE)
_RECORD_NOTE = re.compile(r"^- (?:Supersedes `([\w.-]+)`|Re-rendered: )", re.MULTILINE)


def _raw_report(rec: Path) -> Path | None:
    """The bundle a record is graded from: the one it cites, which a superseding record
    leaves with the earlier record instead of copying."""
    # cmd_record emits the backend citation after the note, which can quote earlier citations.
    citations = _CITED_REPORT.findall(rec.read_text())
    gz = RECORDS / (citations[-1] if citations else f"{rec.stem}.report.json.gz")
    return gz if gz.exists() else None


def _record_verdict(rid: str, rep: dict) -> str:
    """What `run.py` derives today from the raw report a record is graded from."""
    name = rid.split("-")[-1]
    return _verdict(name, ANALYSERS[name](rep))[0]


def cmd_summary() -> int:
    """Re-derive every record's verdict from the bundle it cites. A record that a later one
    supersedes is listed with that successor and never sets the exit status, which is 1
    only for an active `fail`."""
    recs = sorted(RECORDS.glob("*.md"))
    superseded = {}
    for rec in recs:
        # The first note header is generated by cmd_record. Its body may quote other headers.
        note = _RECORD_NOTE.search(rec.read_text())
        if note and (prior := note.group(1)):
            superseded[prior] = rec.stem
    rc = 0
    for rec in recs:
        gz = _raw_report(rec)
        if gz is None:
            continue
        verdict = _record_verdict(rec.stem, json.loads(gzip.decompress(gz.read_bytes())))
        if rec.stem in superseded:
            print(f"{rec.stem}: superseded by {superseded[rec.stem]} ({verdict})")
            continue
        print(f"{rec.stem}: {verdict}")
        rc |= verdict == "fail"
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("requests")
    p.add_argument("names", nargs="*", default=list(BUILDERS))
    p = sub.add_parser("probe")
    p.add_argument("name", choices=BUILDERS)
    p = sub.add_parser("submit")
    p.add_argument("names", nargs="+", choices=BUILDERS)
    p.add_argument("--wait-for-capacity", type=int, default=600)
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("record")
    p.add_argument("name", choices=BUILDERS)
    p.add_argument("report", nargs="?", help="a raw klt sim report; omitted with --supersedes")
    lineage = p.add_mutually_exclusive_group()
    lineage.add_argument("--rid", help="re-render an existing, unmerged record id from its unchanged raw report")
    lineage.add_argument("--supersedes", help="append a corrected record from that record's raw report; needs --note")
    p.add_argument("--note", help="why the record text was re-rendered, or why the superseded record is withdrawn")
    sub.add_parser("summary")
    a = ap.parse_args()
    if a.cmd == "requests":
        cmd_requests(a.names or list(BUILDERS))
        return 0
    if a.cmd == "probe":
        return cmd_probe(a.name)
    if a.cmd == "submit":
        return cmd_submit(a.names, a.wait_for_capacity, a.dry_run)
    if a.cmd == "record":
        return cmd_record(a.name, a.report, a.rid, a.note, a.supersedes)
    return cmd_summary()


if __name__ == "__main__":
    sys.exit(main())
