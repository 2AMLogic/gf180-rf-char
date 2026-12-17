"""RF-T measurability benches: netlist bodies, `klt sim` requests, reduction and evidence.

Three schematic benches per MOSFET device, each the exact topology of the
`layout/rf_t/` cell it verifies, swept over the device's twelve `W_f x L x nf`
geometries through `klt sim` (`corners.params` zips the three axes):

  gm      4-terminal DC Kelvin DUT at |Vgs|, |Vds| <= 3.3 V. Reports the drain
          current against the DC budget, intrinsic and extrinsic gm, and the
          saturation gate capacitance `C_gg,sat` that `C_gg,sat / Cbar_gg` needs.
  cbcm    DUT branch beside the matched no-DUT branch. Reports `Cbar_gg` over
          the 0 -> 3.3 V swing at the pinned 6.25 MHz, the sensed branch V_DD,
          the DUT-node swing (`delta_swing`) and the blank-pair mismatch floor.
  ring    K = 1 DUT-gate-loaded 21-stage ring beside the DUT-omitted reference
          ring. Reports `f_loaded`, `f_ref`, `Delta t_d`, the loaded stage's own
          extra delay and the downstream-stage slew term `delta t_slew`.

Everything here checks that an on-die circuit is measurable. Nothing here is
evidence that silicon or the PDK models match simulation; no model accuracy is
claimed.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import statistics
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]

VDD = 3.3
F_CBCM = 6.25e6
CBCM_PERIOD = 1 / F_CBCM  # 160 ns
CBCM_TSTOP = 2e-6
CBCM_MEAS_FROM, CBCM_MEAS_TO = 1e-6, 1.96e-6  # six whole periods
RING_STAGES = 21
RING_THRESHOLD = 1.65
RING_EDGES = (8, 26)
MC_SEED = 20261207
MC_N = 64
DV_GS = 0.025  # extrinsic gm finite difference

# DC Kelvin budget (PROPOSED, pending an EE decision record): the guarded
# force/sense bus is leakage-class, so a DUT is biased only where its drain
# current and dissipation stay within these bounds.
ID_BUDGET_A = 10e-3
PD_BUDGET_W = 33e-3

# CBCM qualification target from the map: |Delta C_route,sys| <= 1 fF and a
# claimed capacitance needs C_DUT >= 10 x Delta C_floor.
DC_ROUTE_SYS_F = 1e-15
QUALIFICATION_FACTOR = 10

TEMPS = [-40, 27, 125]
# gf180mcu's sm141064.ngspice names its nominal MOS section `typical`, not `tt`.
PROCESS = ("typical", "ss", "ff", "fs", "sf")
LDMOS_BUNDLE = {"typical": "typical", "ss": "ss", "ff": "ff", "fs": "fs", "sf": "sf"}


@dataclass(frozen=True)
class Device:
    model: str
    polar: str
    bias: str  # CBCM / ring DUT source-drain-bulk rail
    ldmos: bool


DEVICES: tuple[Device, ...] = (
    Device("nfet_03v3", "n", "vss", False),
    Device("pfet_03v3", "p", "vdd", False),
    Device("nfet_06v0", "n", "vss", False),
    Device("pfet_06v0", "p", "vdd", False),
    Device("nfet_10v0_asym", "n", "vss", True),
    Device("pfet_10v0_asym", "p", "vdd", True),
    Device("nfet_06v0_nvt", "n", "vss", False),
)

FAMILY_OF = {
    "nfet_03v3": "3v",
    "pfet_03v3": "3v",
    "nfet_06v0": "6v",
    "pfet_06v0": "6v",
    "nfet_10v0_asym": "10v",
    "pfet_10v0_asym": "10v",
    "nfet_06v0_nvt": "nvt",
}
RING_CLASS_OF = {"3v": "3v3", "6v": "6v0", "10v": "3v3", "nvt": "3v3"}

# (W_f um, L um, nf) per device, straight from the structure map's RF-T rows.
GEOMETRIES: dict[str, tuple[tuple[float, float, int], ...]] = {
    "nfet_03v3": tuple(
        (w, l, nf) for w in (5.0, 10.0, 20.0) for l in (0.28, 1.0) for nf in (8, 32)
    ),
    "pfet_03v3": tuple(
        (w, l, nf) for w in (5.0, 10.0, 20.0) for l in (0.28, 1.0) for nf in (8, 32)
    ),
    "nfet_06v0": tuple(
        (w, l, nf) for w in (5.0, 10.0, 20.0) for l in (0.70, 2.0) for nf in (8, 32)
    ),
    "pfet_06v0": tuple(
        (w, l, nf) for w in (5.0, 10.0, 20.0) for l in (0.55, 2.0) for nf in (8, 32)
    ),
    "nfet_10v0_asym": tuple(
        (w, l, nf) for w in (5.0, 10.0, 25.0) for l in (0.60, 2.0) for nf in (4, 16)
    ),
    "pfet_10v0_asym": tuple(
        (w, l, nf) for w in (5.0, 10.0, 25.0) for l in (0.60, 2.0) for nf in (4, 16)
    ),
    "nfet_06v0_nvt": tuple(
        (w, l, nf) for w in (5.0, 10.0, 20.0) for l in (1.8, 4.0) for nf in (4, 16)
    ),
}


def _num(value: float) -> str:
    return f"{value:g}".replace(".", "p")


def geometry_tag(w: float, l: float, nf: int) -> str:
    text = f"{l:.3f}".rstrip("0").rstrip(".").replace(".", "p")
    return f"w{w:g}_l{text}_nf{nf}"


# ---------------------------------------------------------------------------
# Netlist bodies (circuit only: klt sim owns .control/.end, models, .temp)
# ---------------------------------------------------------------------------
def fingers(model: str) -> int:
    """Fingers per model instance: 1 for the standard subckts, 2 for the LDMOS
    PCell unit (`nf = 2`, per-finger width `W_f`)."""
    return 2 if FAMILY_OF[model] == "10v" else 1


def _params_block(model: str) -> str:
    """Geometry in SI units, matching the `corners.params` axis (`alterparam`
    writes metres). The PDK's binned models stop at a total width of 100 um
    (50 um per finger for the LDMOS core), so a DUT is `m` parallel model
    instances of one finger unit each: `w = fingers * W_f`, `nf = fingers`."""
    w, l, nf = GEOMETRIES[model][0]
    f = fingers(model)
    return f".param wf={w * f * 1e-6:g} l={l * 1e-6:g} m={nf // f}\n"


def dut_card(model: str, d: str, g: str, s: str, b: str) -> str:
    return f"Xdut {d} {g} {s} {b} {model} w={{wf}} l={{l}} nf={fingers(model)} m={{m}}\n"


def _cbcm_pair_lines(dev: Device, *, blank: bool) -> list[str]:
    """Devices inside the CBCM pair, in netlist order (the `cbcm_pair` body).

    Shared by the schematic bench (`_cbcm_body`) and the per-cell PEX reference
    DUT (`pex.py`), so the two cannot drift apart."""
    dut = (
        "" if blank else dut_card(dev.model, dev.bias, "dut_node", dev.bias, dev.bias).rstrip("\n")
    )
    return [
        "Xmp_p1 phi1_n phi1 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p1 phi1_n phi1 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2a phi2_n phi2 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2a phi2_n phi2 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2b phi2_b phi2_n vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2b phi2_b phi2_n vss vss nfet_03v3 w=2u l=0.54u",
        "Xkelvin_a fa sa rm2 r_length=2u r_width=0.4u",
        "Xmp_a dut_node phi1_n sa vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_a dut_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        dut,
        "Xkelvin_b fb sb rm2 r_length=2u r_width=0.4u",
        "Xmp_b ref_node phi1_n sb vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_b ref_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
    ]


def _cbcm_body(dev: Device, *, blank: bool) -> str:
    return (
        "* RF-T CBCM pair: DUT branch (A) + matched no-DUT reference branch (B).\n"
        "* Active-high non-overlapping phi1/phi2 from cbcm_drive at the pinned 6.25 MHz;\n"
        "* the local VDD-powered phase conditioner gives pmos_gate = ~phi1, nmos_gate = phi2.\n"
        "* CBCM displacement current returns through the Kelvin force taps fa/fb.\n"
        + ("" if blank else _params_block(dev.model))
        + "Vfa fa 0 3.3\nVfb fb 0 3.3\nVdd vdd 0 3.3\nVss vss 0 0\n"
        f"Vphi1 phi1 0 PULSE(0 3.3 0 1n 1n {CBCM_PERIOD * 0.44:g} {CBCM_PERIOD:g})\n"
        f"Vphi2 phi2 0 PULSE(0 3.3 {CBCM_PERIOD * 0.5:g} 1n 1n {CBCM_PERIOD * 0.44:g} {CBCM_PERIOD:g})\n"
        + ".subckt cbcm_pair fa sa fb sb phi1 phi2 vdd vss\n"
        + "".join(line + "\n" for line in _cbcm_pair_lines(dev, blank=blank) if line)
        + ".ends cbcm_pair\n"
        "Xcbcm fa sa fb sb phi1 phi2 vdd vss cbcm_pair\n"
    )


def _gm_body(dev: Device) -> str:
    if dev.polar == "n":
        rails = "Vs s 0 0\nVb b 0 0\n"
        sign = "-"
    else:
        rails = f"Vs s 0 {VDD}\nVb b 0 {VDD}\n"
        sign = ""
    return (
        "* RF-T DC Kelvin bench: 4-terminal DUT, |Vgs|, |Vds| <= 3.3 V (the pad/switch rating).\n"
        "* Vg/Vd are altered per analysis step; for a pFET they are rail-referred (Vs = Vb = 3.3 V).\n"
        + _params_block(dev.model)
        + "Vg g 0 0\nVd d 0 0\n"
        + rails
        + dut_card(dev.model, "d", "g", "s", "b")
        + f"* drain current is {sign}i(Vd) into the DUT\n"
    )


def _ring_body(dev: Device) -> str:
    cls = RING_CLASS_OF[FAMILY_OF[dev.model]]
    nf_m, pf_m = ("nfet_06v0", "pfet_06v0") if cls == "6v0" else ("nfet_03v3", "pfet_03v3")
    length = "0.7u" if cls == "6v0" else "0.54u"
    return (
        f"* RF-T K = 1 ring pair with {cls} stages: loaded ring + DUT-omitted attach-path reference.\n"
        "* Stage 11's input (n10) of each ring is a port; only the loaded\n"
        "* ring lands the DUT gate there, exactly as the layout cell does.\n"
        + _params_block(dev.model)
        + "Ven en 0 PULSE(0 3.3 5n 1n 1n 1 1)\n"
        f"Vdd vdd 0 {VDD}\nVss vss 0 0\n"
        f".subckt inv a y vdd vss\nXmn y a vss vss {nf_m} w=2u l={length}\nXmp y a vdd vdd {pf_m} w=4u l={length}\n.ends inv\n"
        f".subckt nand2 a b y vdd vss\nXmn1 nmid a vss vss {nf_m} w=2u l={length}\nXmn2 y b nmid vss {nf_m} w=2u l={length}\n"
        f"Xmp1 y a vdd vdd {pf_m} w=4u l={length}\nXmp2 y b vdd vdd {pf_m} w=4u l={length}\n.ends nand2\n"
        ".subckt ro21 en out n10 vdd vss\n"
        "Xnand n20 en n0 vdd vss nand2\n"
        + "".join(f"Xinv{i} n{i - 1} n{i} vdd vss inv\n" for i in range(1, 21))
        + "Xbuf0 n20 b0 vdd vss inv\nXbuf1 b0 out vdd vss inv\n"
        ".ends ro21\n"
        "Xloaded en out_l n10_l vdd vss ro21\n"
        + dut_card(dev.model, dev.bias, "n10_l", dev.bias, dev.bias)
        + "Xref en out_r n10_r vdd vss ro21\n"
    )


def netlist_text(bench: str, model: str) -> str:
    dev = next(d for d in DEVICES if d.model == model)
    if bench == "cbcm":
        return _cbcm_body(dev, blank=False)
    if bench == "cbcm_blank":
        return _cbcm_body(dev, blank=True)
    if bench == "gm":
        return _gm_body(dev)
    if bench == "ring":
        return _ring_body(dev)
    raise ValueError(bench)


# ---------------------------------------------------------------------------
# klt sim requests
# ---------------------------------------------------------------------------
RES_BUNDLE = {
    "typical": "res_typical",
    "ss": "res_ss",
    "ff": "res_ff",
    "fs": "res_typical",
    "sf": "res_typical",
}
MOS_LIB = "libs.tech/ngspice/sm141064.ngspice"
LDMOS_LIB = "libs.tech/ngspice/smbb000149.ngspice"


def process_axis(
    model: str, process: tuple[str, ...] = PROCESS, *, resistors: bool = False
) -> list:
    """Process corners as `.lib` bundles: MOS, the LDMOS library for the 10 V
    devices, and the resistor section the CBCM Kelvin leads (`rm2`) need."""
    if FAMILY_OF[model] != "10v" and not resistors:
        return list(process)
    out = []
    for p in process:
        sections = [{"lib": MOS_LIB, "section": p}]
        if resistors:
            sections.append({"lib": MOS_LIB, "section": RES_BUNDLE[p]})
        if FAMILY_OF[model] == "10v":
            sections.append({"lib": LDMOS_LIB, "section": LDMOS_BUNDLE[p]})
        out.append({"name": p, "sections": sections})
    return out


def geometry_params(model: str) -> dict[str, list]:
    """`corners.params` axis: the twelve geometries zipped by index, in SI units
    (metres, since `alterparam` writes bare numbers); `wf` = finger-unit width,
    `m` = parallel finger units."""
    geos = GEOMETRIES[model]
    f = fingers(model)
    return {
        "wf": [w * f * 1e-6 for w, _l, _nf in geos],
        "l": [l * 1e-6 for _w, l, _nf in geos],
        "m": [nf // f for _w, _l, nf in geos],
    }


def geometry_of(model: str, wf_m: float, l_m: float, m: int) -> tuple[float, float, int]:
    """(W_f um, L um, nf) of a `corners.params` point."""
    f = fingers(model)
    return wf_m * 1e6 / f, l_m * 1e6, m * f


def probe_request(bench: str, model: str) -> dict:
    """A single-unit local variant (tt, 27 C, first geometry) for a debug probe."""
    req = build_request(bench, model, corners=False, monte_carlo=False)
    req["backend"] = "local"
    req.pop("batch", None)
    if "params" in req["corners"]:
        req["corners"]["params"] = {k: v[:1] for k, v in req["corners"]["params"].items()}
    req.pop("analysis_overrides", None)
    return req


def cbcm_measurements() -> list[dict]:
    win = f"FROM={CBCM_MEAS_FROM:g} TO={CBCM_MEAS_TO:g}"
    meas = [
        {"name": "i_dut", "spice": f".meas tran i_dut AVG par('-i(Vfa)') {win}", "unit": "A"},
        {"name": "i_ref", "spice": f".meas tran i_ref AVG par('-i(Vfb)') {win}", "unit": "A"},
        {"name": "v_sense", "spice": f".meas tran v_sense AVG v(sa) {win}", "unit": "V"},
        {"name": "dut_hi", "spice": f".meas tran dut_hi MAX v(xcbcm.dut_node) {win}", "unit": "V"},
        {"name": "dut_lo", "spice": f".meas tran dut_lo MIN v(xcbcm.dut_node) {win}", "unit": "V"},
        {"name": "delta_i", "spice": ".meas tran delta_i PARAM='i_dut - i_ref'", "unit": "A"},
        {
            "name": "c_bar",
            "spice": f".meas tran c_bar PARAM='delta_i / (v_sense * {F_CBCM:g})'",
            "unit": "F",
        },
    ]
    return meas


def ring_args(model: str, w: float, l: float, nf: int) -> str:
    """Transient window: `Cbar_gg ~ 0.75 W L C_ox` on a ~0.6 mA stage gives a
    first-order loaded period; the window holds RISE=26 with 45 periods plus
    20 ns of start-up, and the floor is 60 ns."""
    load = 0.75 * (w * nf) * l * 4.3  # fF, W and L in um, C_ox = 4.3 fF/um^2
    t_load = load * 1e-15 * RING_THRESHOLD / 0.6e-3
    period = 2 * (RING_STAGES * 80e-12 + 1.6 * t_load)
    tstop = max(45 * period + 20e-9, 60e-9)
    return f"{max(tstop / 12000, 0.01e-9):g} {tstop:g}"


def ring_measurements(prefix: str, node_prefix: str) -> list[dict]:
    out = []
    for k in RING_EDGES:
        out.append(
            {
                "name": f"{prefix}{k}",
                "spice": f".meas tran {prefix}{k} WHEN v({node_prefix})={RING_THRESHOLD:g} RISE={k}",
                "unit": "s",
            }
        )
    # Stage 10 drives the loaded node n10 (the ring's port, parent net n10_l /
    # n10_r); stage 11 downstream of it sees the slowed input. n9 FALL, n10
    # RISE, n11 FALL and n12 RISE are the same edge k around the loaded stage.
    ring = "loaded" if prefix == "l" else "ref"
    for stage, edge in (("n9", "FALL"), ("n10", "RISE"), ("n11", "FALL"), ("n12", "RISE")):
        node = f"{stage}_{prefix}" if stage == "n10" else f"x{ring}.{stage}"
        out.append(
            {
                "name": f"{prefix}s_{stage}",
                "spice": f".meas tran {prefix}s_{stage} WHEN v({node})={RING_THRESHOLD:g} {edge}={RING_EDGES[0]}",
                "unit": "s",
            }
        )
    return out


def build_request(bench: str, model: str, *, corners: bool, monte_carlo: bool) -> dict:
    dev = next(d for d in DEVICES if d.model == model)
    req: dict = {
        "netlist": f"../netlists/{bench}_{model}.spice",
        "engine": "ngspice",
        "models": {
            "pdk": "gf180mcuD",
            "lib": "libs.tech/ngspice/sm141064.ngspice",
            "param_file": "libs.tech/ngspice/design.ngspice",
        },
        "corners": {},
        "options": {
            "timeout_s": 900,
            "keep_artifacts": True,
            "stage_model_inputs": True,
            "pdk_revision": "open_pdks f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7",
            "ngspice_options": {"reltol": 1e-4, "abstol": 1e-14, "vntol": 1e-7},
        },
        "backend": "batch",
        "batch": {"capacity_wait_s": 600, "job_timeout_s": 3400},
    }
    process = PROCESS if corners else ("typical",)
    temps = TEMPS if corners else [27]
    req["corners"] = {
        "process": process_axis(model, process, resistors=bench in ("cbcm", "cbcm_blank")),
        "temperature_c": temps,
    }
    if bench != "cbcm_blank":  # the blank pair has no DUT geometry to sweep
        req["corners"]["params"] = geometry_params(model)
    if bench in ("cbcm", "cbcm_blank"):
        req["corners"]["supply_v"] = {"vfa": [VDD], "vfb": [VDD], "vdd": [VDD]}
        req["analysis"] = {"kind": "tran", "args": f"0.25n {CBCM_TSTOP:g}"}
        req["measurements"] = cbcm_measurements()
    elif bench == "gm":
        steps = []
        for vgs in (3.3, 2.5, 1.8, 1.2):
            for vds in (3.3, 0.1):
                pt = f"vgs{_num(vgs)}_vds{_num(vds)}"
                # finite difference upward, or downward at the 3.3 V rail
                vb = vgs + DV_GS if vgs + DV_GS <= VDD else vgs - DV_GS
                for tag, vg in (("a", vgs), ("b", vb)):
                    g_src = vg if dev.polar == "n" else VDD - vg
                    d_src = vds if dev.polar == "n" else VDD - vds
                    steps.append(
                        {
                            "name": f"{pt}_{tag}",
                            "analysis": {"kind": "op", "args": ""},
                            "alter": {"Vg": g_src, "Vd": d_src},
                            "reset": tag == "a",
                            "measurements": [
                                {
                                    "name": "id",
                                    "expr": f"{'-' if dev.polar == 'n' else ''}i(Vd)",
                                    "unit": "A",
                                },
                                {"name": "gm", "expr": "@m.xdut.m0[gm]", "unit": "S"},
                                {"name": "gds", "expr": "@m.xdut.m0[gds]", "unit": "S"},
                                {"name": "cgg", "expr": "@m.xdut.m0[cgg]", "unit": "F"},
                            ],
                        }
                    )
        meas = []
        for vgs in (3.3, 2.5, 1.8, 1.2):
            for vds in (3.3, 0.1):
                pt = f"vgs{_num(vgs)}_vds{_num(vds)}"
                a, b = f"{pt}_a", f"{pt}_b"
                meas += [
                    {"name": f"id_{pt}", "expr": f"{a}.id", "unit": "A"},
                    {"name": f"gm_{pt}", "expr": f"{b}.gm", "unit": "S"},
                    {
                        "name": f"gme_{pt}",
                        "expr": f"({b}.id - {a}.id) / {DV_GS if vgs + DV_GS <= VDD else -DV_GS:g}",
                        "unit": "S",
                    },
                    {"name": f"cgg_{pt}", "expr": f"{a}.cgg", "unit": "F"},
                    {"name": f"gds_{pt}", "expr": f"{b}.gds", "unit": "S"},
                ]
        req["analysis_steps"] = steps
        req["measurements"] = meas
    elif bench == "ring":
        req["corners"]["supply_v"] = {"vdd": [VDD]}
        geos = GEOMETRIES[model]
        req["analysis"] = {"kind": "tran", "args": ring_args(model, *geos[0])}
        req["analysis_overrides"] = [
            {
                "match": {
                    "params": {
                        "wf": w * fingers(model) * 1e-6,
                        "l": l * 1e-6,
                        "m": nf // fingers(model),
                    }
                },
                "args": ring_args(model, w, l, nf),
            }
            for w, l, nf in geos
            if (w, l, nf) != geos[0]
        ]
        req["measurements"] = (
            ring_measurements("l", "out_l")
            + ring_measurements("r", "out_r")
            + [
                {
                    "name": "f_loaded",
                    "spice": f".meas tran f_loaded PARAM='{RING_EDGES[1] - RING_EDGES[0]} / (l{RING_EDGES[1]} - l{RING_EDGES[0]})'",
                    "unit": "Hz",
                },
                {
                    "name": "f_ref",
                    "spice": f".meas tran f_ref PARAM='{RING_EDGES[1] - RING_EDGES[0]} / (r{RING_EDGES[1]} - r{RING_EDGES[0]})'",
                    "unit": "Hz",
                },
                {
                    "name": "dt_d",
                    "spice": ".meas tran dt_d PARAM='1 / (2 * f_loaded) - 1 / (2 * f_ref)'",
                    "unit": "s",
                },
                {
                    # stage 10's own extra delay driving the DUT gate (its slow output ramp)
                    "name": "dt_stage",
                    "spice": ".meas tran dt_stage PARAM='(ls_n10 - ls_n9) - (rs_n10 - rs_n9)'",
                    "unit": "s",
                },
                {
                    # downstream stage 11's 50 % delay growth from that slowed input slew
                    "name": "dt_slew",
                    "spice": ".meas tran dt_slew PARAM='(ls_n11 - ls_n10) - (rs_n11 - rs_n10)'",
                    "unit": "s",
                },
                {
                    "name": "dt_residual",
                    "spice": ".meas tran dt_residual PARAM='dt_d - dt_stage - dt_slew'",
                    "unit": "s",
                },
                {
                    "name": "dt_downstream",
                    "spice": ".meas tran dt_downstream PARAM='(ls_n12 - ls_n11) - (rs_n12 - rs_n11)'",
                    "unit": "s",
                },
            ]
        )
    else:
        raise ValueError(bench)
    if monte_carlo:
        req["corners"] = {
            "process": process_axis(model, ("typical",), resistors=bench in ("cbcm", "cbcm_blank")),
            "temperature_c": [27],
        }
        if bench != "cbcm_blank":
            # CBCM floors at both end members (smallest / largest W_total); the ring
            # floor at the smallest DUT only, whose loaded ring stays fast.
            full = geometry_params(model)
            members = (0, -1) if bench == "cbcm" else (0,)
            req["corners"]["params"] = {k: [v[i] for i in members] for k, v in full.items()}
            if "analysis_overrides" in req:
                kept = {(full["wf"][i], full["l"][i], full["m"][i]) for i in members}
                req["analysis_overrides"] = [
                    o
                    for o in req["analysis_overrides"]
                    if (
                        o["match"]["params"]["wf"],
                        o["match"]["params"]["l"],
                        o["match"]["params"]["m"],
                    )
                    in kept
                ]
        if bench in ("cbcm", "cbcm_blank"):
            req["corners"]["supply_v"] = {"vfa": [VDD], "vfb": [VDD], "vdd": [VDD]}
        elif bench == "ring":
            req["corners"]["supply_v"] = {"vdd": [VDD]}
        # mismatch_scale: 1 -> klt sim writes `.param sw_stat_mismatch=1` (design.ngspice pins it to 0)
        req["monte_carlo"] = {
            "n": MC_N,
            "seed": MC_SEED,
            "vary": "mismatch",
            "mismatch_scale": 1,
            "quantiles": [5, 50, 95],
        }
    return req


def render(out_dir: Path, plans: dict[str, dict]) -> dict[str, Path]:
    """Write every netlist and request of `plans` ({name: (bench, model, corners, mc)})."""
    net_dir, req_dir = out_dir / "netlists", out_dir / "requests"
    net_dir.mkdir(parents=True, exist_ok=True)
    req_dir.mkdir(parents=True, exist_ok=True)
    written = {}
    nets = {(bench, model) for bench, model, _c, _m in plans.values()}
    for bench, model in sorted(nets):
        path = net_dir / f"{bench}_{model}.spice"
        path.write_text(netlist_text(bench, model))
        written[str(path.relative_to(out_dir))] = path
    for name, (bench, model, corners, mc) in plans.items():
        path = req_dir / f"{name}.request.json"
        path.write_text(
            json.dumps(build_request(bench, model, corners=corners, monte_carlo=mc), indent=2)
            + "\n"
        )
        written[str(path.relative_to(out_dir))] = path
    return written


def nominal_plans() -> dict[str, tuple[str, str, bool, bool]]:
    """Single-corner (typical, 27 C) characterization of every DUT on every bench."""
    return {
        f"{bench}_{dev.model}": (bench, dev.model, False, False)
        for dev in DEVICES
        for bench in ("gm", "cbcm", "ring")
    }


def plans() -> dict[str, tuple[str, str, bool, bool]]:
    """The fleet campaign: corner sweeps for every DUT, mismatch floors for the end members."""
    out = {}
    for dev in DEVICES:
        m = dev.model
        out[f"gm_{m}"] = ("gm", m, True, False)
        out[f"cbcm_{m}"] = ("cbcm", m, True, False)
        out[f"ring_nominal_{m}"] = ("ring", m, False, False)
    out["cbcm_blank_mc"] = ("cbcm_blank", "nfet_03v3", False, True)
    for dev in DEVICES:
        m = dev.model
        # ring mismatch floor at the smallest DUT only: its loaded ring stays fast
        out[f"ring_mc_{m}"] = ("ring", m, False, True)
        out[f"cbcm_mc_{m}"] = ("cbcm", m, False, True)
    return out


# ---------------------------------------------------------------------------
# Reduction
# ---------------------------------------------------------------------------
def _corner_key(corner: dict) -> tuple:
    p = corner.get("params") or {}
    return (
        corner.get("process") or "typical",
        corner.get("temperature_c"),
        round((corner.get("supply_v") or {}).get("vdd", VDD), 3),
        p.get("wf"),
        p.get("l"),
        p.get("m"),
        corner.get("variant"),
    )


def measurements_by_point(report: dict) -> dict[tuple, dict[str, float]]:
    out: dict[tuple, dict[str, float]] = {}
    for corner in report.get("corners", []):
        if corner.get("status") not in ("pass", "fail"):
            continue
        vals = {
            m["name"]: m["value"]
            for m in corner.get("measurements", [])
            if m.get("value") is not None
        }
        key = _corner_key(corner) + ((corner.get("monte_carlo") or {}).get("sample_index"),)
        out[key] = vals
    return out


def mc_sigma(report: dict, name: str) -> dict | None:
    """Mismatch statistics of measurement `name` (pooled over the request's points)."""
    samples = []
    for corner in report.get("corners", []):
        for m in corner.get("measurements", []):
            if m["name"] == name and m.get("value") is not None:
                samples.append(m["value"])
    if len(samples) < 8:
        return None
    mean = statistics.fmean(samples)
    sigma = statistics.stdev(samples)
    return {"n": len(samples), "mean": mean, "sigma": sigma, "sigma_3": 3 * sigma}


def summarize(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    lo, hi = min(values), max(values)
    mean = statistics.fmean(values)
    return {
        "n": len(values),
        "min": lo,
        "max": hi,
        "mean": mean,
        "spread_pct": (hi - lo) / abs(mean) * 100.0 if mean else None,
    }


def format_si(value: float | None, unit: str) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "n/a"
    prefixes = {
        (1e-15): "f",
        (1e-12): "p",
        (1e-9): "n",
        (1e-6): "u",
        (1e-3): "m",
        (1): "",
        (1e3): "k",
        (1e6): "M",
        (1e9): "G",
    }
    a = abs(value) or 1
    for scale, prefix in sorted(prefixes.items()):
        if a < scale * 1000 or scale == 1e9:
            return f"{value / scale:.4g} {prefix}{unit}"
    return f"{value:g} {unit}"


def started_utc() -> str:
    return dt.datetime.now(dt.UTC).isoformat()
