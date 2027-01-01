#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic KLayout generators for the ratified `RF-T` MOSFET structure families.

Every `RF-T` DUT geometry of `spec/structure-map.md` (84 DUTs over 7 devices) is
generated as three standalone cells, each with its matched on-die reference where
the readout needs one:

  rft_dut_<dev>_w<W>_l<L>_nf<N>    4-terminal DC Kelvin DUT (`d g s b`)
  rft_cbcm_<dev>_w<W>_l<L>_nf<N>   CBCM DUT branch + adjacent matched no-DUT reference branch
  rft_ring_<dev>_w<W>_l<L>_nf<N>   K = 1 DUT-gate-loaded 21-stage ring + matched DUT-omitted
                                   attach-path reference ring

Families (`W_f` x `L` x `nf` per device):

  rf-t-3v   nfet_03v3 / pfet_03v3      5/10/20 um x 0.28/1.0 um   x 8/32   (24 DUTs)
  rf-t-6v   nfet_06v0 / pfet_06v0      5/10/20 um x Lmin/2.0 um   x 8/32   (24 DUTs)
  rf-t-10v  nfet_10v0_asym / pfet_..   5/10/25 um x 0.60/2.0 um   x 4/16   (24 DUTs)
  rf-t-nvt  nfet_06v0_nvt              5/10/20 um x 1.8/4.0 um    x 4/16   (12 DUTs)

The 3.3 V, 6.0 V and native DUTs are drawn with the transistor primitives of
`layout/rf_char_mvp/generate.py`. The 10 V asymmetric (drain-extended) DUTs reuse
the PDK's own `nfet_10v0_asym` / `pfet_10v0_asym` PCells through `klt gen
--pdk-pcell`: one PCell is a two-finger unit (`nf = 2`), so an `nf`-finger DUT is
`nf / 2` PCell instances strapped in parallel. CBCM drivers are always the 3.3 V
pseudo-inverter; ring stages are 3.3 V primitives for `rf-t-3v`, `rf-t-10v` and
`rf-t-nvt` and 6.0 V (`Dualgate`) primitives for `rf-t-6v`, per the map's
per-family stage-device-class note.

Simulation checks measurability only; nothing here claims silicon or PDK-model
accuracy.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import klayout.db as db  # noqa: PLR0402  (the MVP generator's spelling)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from layout import artifacts
from layout.rf_char_mvp import generate as mvp
from layout.rf_char_mvp import primitives as prim

L_COMP = mvp.L_COMP
L_NWELL = mvp.L_NWELL
L_POLY2 = mvp.L_POLY2
L_PPLUS = mvp.L_PPLUS
L_NPLUS = mvp.L_NPLUS
L_CONTACT = mvp.L_CONTACT
L_M1 = mvp.L_M1
L_VIA1 = mvp.L_VIA1
L_M2 = mvp.L_M2
L_M3 = mvp.L_M3
L_DUALGATE = mvp.L_DUALGATE
L_M2_LBL = mvp.L_M2_LBL
L_M3_LBL = mvp.L_M3_LBL

L_NAT = (5, 0)
L_MVSD = (210, 0)
L_MVPSD = (11, 39)
L_DNWELL = (12, 0)

# Gate contacted on one side only (the map drops the both-side split).
GATE_END_NM = 1500  # poly end-cap beyond COMP on the gate-contact side
FIELD_END_NM = 400  # poly end-cap beyond COMP on the far side
GATE_CONTACT_Y_NM = 1100  # gate contact centre above COMP (>= CO.8 0.17 um)
SD_RAIL_Y_NM = -600  # source rail centre below COMP
TAP_STRIP_X_NM = (-3600, -2800)  # body tap strip left of the device COMP
LAND_Y_NM = -3100  # test-node landing pad centre below the instrumented row
GATE_PAD_NM = 640  # poly end-cap pad hosting the gate contact (CO.3 needs 0.07 um)


@dataclass(frozen=True)
class Device:
    model: str
    polar: str  # "n" | "p"
    l_min_um: float
    ldmos: bool = False
    native: bool = False


@dataclass(frozen=True)
class Family:
    key: str  # rf-t-<key>
    devices: tuple[Device, ...]
    w_f_um: tuple[float, ...]
    l_um: tuple[float, ...]
    nf: tuple[int, ...]
    ring_stage_class: str  # "3v3" | "6v0"


FAMILIES: tuple[Family, ...] = (
    Family(
        "3v",
        (Device("nfet_03v3", "n", 0.28), Device("pfet_03v3", "p", 0.28)),
        (5.0, 10.0, 20.0),
        (0.28, 1.0),
        (8, 32),
        "3v3",
    ),
    Family(
        "6v",
        (Device("nfet_06v0", "n", 0.70), Device("pfet_06v0", "p", 0.55)),
        (5.0, 10.0, 20.0),
        (None, 2.0),  # None = the device's own L_min
        (8, 32),
        "6v0",
    ),
    Family(
        "10v",
        (
            Device("nfet_10v0_asym", "n", 0.60, ldmos=True),
            Device("pfet_10v0_asym", "p", 0.60, ldmos=True),
        ),
        (5.0, 10.0, 25.0),
        (0.60, 2.0),
        (4, 16),
        "3v3",
    ),
    Family(
        "nvt",
        (Device("nfet_06v0_nvt", "n", 1.80, native=True),),
        (5.0, 10.0, 20.0),
        (1.8, 4.0),
        (4, 16),
        "3v3",
    ),
)


@dataclass(frozen=True)
class Geometry:
    device: Device
    family: Family
    w_f_um: float
    l_um: float
    nf: int

    @property
    def tag(self) -> str:
        return f"{self.device.model}_w{fmt_um(self.w_f_um)}_l{fmt_um(self.l_um)}_nf{self.nf}"

    @property
    def dut_cell(self) -> str:
        return f"rft_dut_{self.tag}"

    @property
    def cbcm_cell(self) -> str:
        return f"rft_cbcm_{self.tag}"

    @property
    def ring_cell(self) -> str:
        return f"rft_ring_{self.tag}"

    @property
    def w_total_um(self) -> float:
        return round(self.w_f_um * self.nf, 6)


def fmt_um(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".").replace(".", "p")


def spice_u(nm: int) -> str:
    return mvp.spice_u(nm)


def um_to_nm(value: float) -> int:
    return round(value * 1000)


def all_geometries() -> list[Geometry]:
    out: list[Geometry] = []
    for family in FAMILIES:
        for device in family.devices:
            for w_f in family.w_f_um:
                for l in family.l_um:
                    l_um = device.l_min_um if l is None else l
                    for nf in family.nf:
                        out.append(Geometry(device, family, w_f, l_um, nf))
    return out


@dataclass(frozen=True)
class DutMetrics:
    """Analytic DUT-local (nm) footprint shared by the drawer and the placers."""

    bbox: tuple[int, int, int, int]
    gate_x: tuple[int, int]  # gate bus extent
    gate_y: int  # gate bus centre line
    rail: tuple[int, int]  # S = D = B bias-rail landing
    body: tuple[int, int] | None  # body-ring landing (LDMOS only)
    sub: tuple[int, int] | None  # substrate-ring landing (LDMOS pFET only)


def land_y_nm(geo: Geometry) -> int:
    """Test-node landing y below the row: low enough that the DUT's top
    (guard ring, Dualgate or NAT box) clears the row's substrate tap."""
    m = dut_metrics(geo)
    return LAND_Y_NM - max(0, (m.bbox[3] - m.gate_y) - 1500)


def dut_metrics(geo: Geometry) -> DutMetrics:
    dev = geo.device
    w = um_to_nm(geo.w_f_um)
    length = um_to_nm(geo.l_um)
    if not dev.ldmos:
        h = max(1040, length // 2 + 300)
        x_end = geo.nf * 2 * h + 2 * GATE_PAD_NM
        return DutMetrics(
            bbox=(-4300, -2600, x_end + 2600, w + 2600),
            gate_x=(GATE_PAD_NM + h - 320, x_end + 2600),
            gate_y=w + GATE_CONTACT_Y_NM,
            rail=(x_end + 1500, SD_RAIL_Y_NM),
            body=None,
            sub=None,
        )
    half_w = w // 2
    n_cells = geo.nf // 2
    pcell_dx = ldmos_pitch(geo)
    x_lo = -pcell_dx // 2 + 200
    x_hi = (n_cells - 1) * pcell_dx + pcell_dx // 2 + length + 2400  # past the last source stripe
    gate_y = half_w + (1210 if dev.polar == "p" else 910)
    s_y = -half_w + 300
    y_extent = half_w + (6180 if dev.polar == "p" else 4860)
    body = (x_hi + 600, -(half_w + (2160 if dev.polar == "p" else 1860)) + 180)
    sub = (x_hi + 600, -(half_w + 5680) + 180) if dev.polar == "p" else None
    return DutMetrics(
        bbox=(-pcell_dx // 2, -y_extent, (n_cells - 1) * pcell_dx + pcell_dx // 2, y_extent),
        gate_x=(x_lo, x_hi + 800),
        gate_y=gate_y,
        rail=(x_hi + 600, s_y),
        body=body,
        sub=sub,
    )


# ---------------------------------------------------------------------------
# 1. DUT primitives
# ---------------------------------------------------------------------------
def _draw_dut_standard(p: mvp.Pen, geo: Geometry, *, four_terminal: bool) -> None:
    """Multi-finger MOSFET, gate contacted on one side (top), S at the bottom rail.

    Local frame: device COMP spans x in [0, nf*P], y in [0, W_f]. Straps at
    x = k*P (k = 0..nf) alternate S (even k) / D (odd k); each gate sits at
    x = k*P + h. In `four_terminal` mode the drain straps rise to a Metal2 rail
    and the body tap strip is its own terminal; otherwise S, D and B share the
    bottom rail (the CBCM / ring bias, `V_s = V_d = V_b`).
    """
    dev = geo.device
    m = dut_metrics(geo)
    w = um_to_nm(geo.w_f_um)
    length = um_to_nm(geo.l_um)
    polar = dev.polar
    mv = dev.model.endswith("06v0")  # 6.0 V class: Dualgate marker
    impl = L_NPLUS if polar == "n" else L_PPLUS
    tap_impl = L_PPLUS if polar == "n" else L_NPLUS

    h = max(1040, length // 2 + 300)
    pitch = 2 * h
    straps = [GATE_PAD_NM + k * pitch for k in range(geo.nf + 1)]
    x_end = geo.nf * pitch + 2 * GATE_PAD_NM
    gates = [x + h for x in straps[:-1]]

    p.box(L_COMP, 0, 0, x_end, w)
    p.box(impl, -300, -300, x_end + 300, w + 300)
    for gx in gates:
        p.box(L_POLY2, gx - length // 2, -FIELD_END_NM, gx + length // 2, w + GATE_END_NM)
        p.square(L_POLY2, gx, w + GATE_CONTACT_Y_NM, GATE_PAD_NM)
        p.square(L_CONTACT, gx, w + GATE_CONTACT_Y_NM, 220)

    # Gate bus: one Metal1 strip joining every gate contact (one-sided contact).
    bus_x0, bus_x1 = m.gate_x
    p.box(L_M1, bus_x0, w + GATE_CONTACT_Y_NM - 320, bus_x1, w + GATE_CONTACT_Y_NM + 320)

    for k, x in enumerate(straps):
        prim.draw_sd_contact_col(p, x, 0, w)
        if four_terminal and k % 2 == 1:
            p.box(L_M1, x - 250, 0, x + 250, w + 500)
            p.square(L_M1, x, w + 200, 600)
            p.square(L_VIA1, x, w + 200, 260)
            p.square(L_M2, x, w + 200, 600)
        else:
            p.box(L_M1, x - 250, SD_RAIL_Y_NM - 200, x + 250, w)
    # Source rail (and, when tied, the drain and body rail).
    p.box(L_M1, -250, SD_RAIL_Y_NM - 200, x_end + 2300, SD_RAIL_Y_NM + 200)

    # Body tap strip: P+ substrate tap (nFET) or N+ well tap (pFET) left of the device.
    tx0, tx1 = TAP_STRIP_X_NM
    tap_top = w + GATE_END_NM
    p.box(L_COMP, tx0, -2000, tx1, tap_top)
    p.box(tap_impl, tx0 - 160, -2160, tx1 + 160, tap_top + 160)
    prim.draw_sd_contact_col(p, (tx0 + tx1) // 2, -2000, tap_top)
    p.box(L_M1, tx0 + 150, -2000, tx1 - 150, tap_top)
    if four_terminal:
        p.box(L_M1, tx0 + 150, -1850, -5300, -1350)
    else:
        p.box(L_M1, tx0 + 150, SD_RAIL_Y_NM - 200, -250, SD_RAIL_Y_NM + 200)

    if polar == "p":
        p.box(L_NWELL, -4300, -2500, x_end + 2500, w + 2500)
    if mv:
        p.box(L_DUALGATE, -4300, -2600, x_end + 2600, w + 2600)
    if dev.native:
        p.box(L_NAT, -2000, -2000, x_end + 2000, w + 2000)

    if four_terminal:
        p.box(L_M2, straps[1] - 200, w, x_end + 2000, w + 400)
        p.via_stack(x_end + 2000, w + 200, 36, 42, pad=600)
        p.via_stack(x_end + 2000, w + 1150, 34, 42, pad=600)
        p.via_stack(x_end + 2000, SD_RAIL_Y_NM, 34, 42, pad=600)
        p.via_stack(-5000, -1600, 34, 42, pad=600)


def ldmos_pitch(geo: Geometry) -> int:
    """Centre-to-centre pitch of LDMOS PCell instances: their drawn footprints
    (NMOS half-width `L + 2.64 um`, PMOS `L + 6.16 um`) plus a 1 um gap."""
    return 2 * (um_to_nm(geo.l_um) + (6160 if geo.device.polar == "p" else 2640)) + 1000


def _ldmos_pcell(geo: Geometry, cache_dir: Path) -> db.Layout:
    """One PDK LDMOS PCell (`w = W_f`, `l = L`) through `klt gen --pdk-pcell`.

    Callers share a fresh cache within each run because the geometry depends on
    the running `klt gen` build. The layout holds the flattened PCell centred
    on the origin.
    """
    klt = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    stem = f"pcell_{geo.device.model}_w{fmt_um(geo.w_f_um)}_l{fmt_um(geo.l_um)}"
    gds = cache_dir / f"{stem}.gds"
    report = cache_dir / f"{stem}.json"
    if not gds.is_file():
        proc = subprocess.run(
            [
                klt,
                "gen",
                "--pdk-pcell",
                f"gf180mcu_klayoutapi/{geo.device.model}",
                "--pdk",
                "gf180mcuD",
                "--params",
                json.dumps({"w": geo.w_f_um, "l": geo.l_um}),
                "--cell-name",
                stem,
                "-o",
                str(gds),
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or not gds.is_file():
            raise RuntimeError(
                f"klt gen failed for {stem} (exit {proc.returncode}):\n{proc.stdout[-800:]}\n{proc.stderr[-400:]}"
            )
        report.write_text(proc.stdout)
    ly = db.Layout()
    ly.read(str(gds))
    return ly


def _draw_dut_ldmos(p: mvp.Pen, geo: Geometry, cache_dir: Path, *, four_terminal: bool) -> None:
    """Drain-extended DUT: `nf / 2` PDK LDMOS PCells in parallel, strapped on Metal2.

    One PCell is a two-finger source-drain-source unit inside its guard ring
    (finger width `W_f`). Gate pads, source stripes, drain stripes and the body
    ring are strapped on Metal2 buses that cross the guard-ring Metal1 walls.
    The body is the PCell's own guard ring: the P+ ring for the NMOS, the N+
    ring in the DNWELL for the PMOS (whose outer P+ ring is the substrate tie).
    """
    dev = geo.device
    m = dut_metrics(geo)
    half_w = um_to_nm(geo.w_f_um) // 2
    length = um_to_nm(geo.l_um)
    n_cells = geo.nf // 2
    pcell_dx = ldmos_pitch(geo)
    src = _ldmos_pcell(geo, cache_dir)
    src_top = src.top_cell()
    src_top.flatten(-1)
    gate_pad_x = (340 + length + 940) // 2
    s_x = length + 1190  # source-stripe centres: x = +-[L + 1.0 um, L + 1.38 um]
    s_y = m.rail[1]
    ring_y = m.body[1]
    pad_top = half_w + (1020 if dev.polar == "p" else 720)

    for i in range(n_cells):
        ox = i * pcell_dx + pcell_dx // 2
        trans = db.Trans(p.offset[0] + ox, p.offset[1])
        for li in src.layer_indices():
            dst = p.cell.shapes(p.layout.layer(src.get_info(li)))
            for shape in src_top.shapes(li).each():
                dst.insert(shape, trans)
        vias = [
            (ox - s_x, s_y),
            (ox + s_x, s_y),
            (ox - gate_pad_x, pad_top + 190),
            (ox + gate_pad_x, pad_top + 190),
            (ox, 0),
            (ox, ring_y),
        ]
        if dev.polar == "p":
            vias.append((ox + 6080, m.sub[1]))
        for vx, vy in vias:
            p.square(L_M1, vx, vy, 600)
            p.square(L_VIA1, vx, vy, 260)
            p.square(L_M2, vx, vy, 600)
        if not four_terminal:
            p.box(L_M2, ox - 200, ring_y - 200, ox + 200, 200)

    x_lo = m.gate_x[0]
    x_pin = m.rail[0]
    p.box(L_M2, x_lo, m.gate_y - 200, x_pin, m.gate_y + 200)  # gate bus
    p.box(L_M2, x_lo, -200, x_pin, 200)  # drain bus
    p.box(L_M2, x_lo, s_y - 190, x_pin, s_y + 190)  # source bus
    p.box(L_M2, x_lo, ring_y - 190, x_pin, ring_y + 190)  # body-ring bus
    if dev.polar == "p":
        p.box(L_M2, x_lo, m.sub[1] - 190, x_pin, m.sub[1] + 190)
    if four_terminal:
        for name, (px, py), lo in (
            ("d", (x_pin, 0), 36),
            ("g", (x_pin, m.gate_y), 36),
            ("s", (x_pin, s_y), 36),
            ("b", (x_pin, ring_y), 36),
        ):
            p.via_stack(px, py, lo, 42, pad=600)
            p.square(L_M3, px, py, 1000)
            p.label(name, px, py, L_M3_LBL)


def draw_dut(p: mvp.Pen, geo: Geometry, cache_dir: Path, *, four_terminal: bool) -> None:
    if geo.device.ldmos:
        _draw_dut_ldmos(p, geo, cache_dir, four_terminal=four_terminal)
    else:
        _draw_dut_standard(p, geo, four_terminal=four_terminal)


# ---------------------------------------------------------------------------
# 2. Standalone 4-terminal DUT cell
# ---------------------------------------------------------------------------
def dut_spice(geo: Geometry) -> str:
    return (
        f"Xdut d g s b {geo.device.model} w={spice_u(um_to_nm(geo.w_total_um))} "
        f"l={spice_u(um_to_nm(geo.l_um))} nf={geo.nf}"
    )


def build_dut_cell(
    layout: db.Layout, geo: Geometry, cache_dir: Path
) -> tuple[db.Cell, dict, list[str]]:
    cell = layout.create_cell(geo.dut_cell)
    ox, oy = 10_000, 10_000
    p = mvp.Pen(layout, cell, (ox, oy))
    draw_dut(p, geo, cache_dir, four_terminal=True)
    pins_nm = {}
    if not geo.device.ldmos:
        m = dut_metrics(geo)
        w = um_to_nm(geo.w_f_um)
        local = {
            "d": (m.bbox[2] - 600, w + 200),
            "g": (m.bbox[2] - 600, w + 1150),
            "s": (m.bbox[2] - 600, SD_RAIL_Y_NM),
            "b": (-5000, -1600),
        }
        for name, (px, py) in local.items():
            p.square(L_M3, px, py, 600)
            p.label(name, px, py, L_M3_LBL)
            pins_nm[name] = (px + ox, py + oy)
    else:
        m = dut_metrics(geo)
        local = {"d": (m.rail[0], 0), "g": (m.rail[0], m.gate_y), "s": m.rail, "b": m.body}
        pins_nm = {k: (v[0] + ox, v[1] + oy) for k, v in local.items()}
    spice = [f".subckt {geo.dut_cell} d g s b", dut_spice(geo), ".ends"]
    info = {
        "cell": geo.dut_cell,
        "family": f"rf-t-{geo.family.key}",
        "device": geo.device.model,
        "w_f_um": geo.w_f_um,
        "l_um": geo.l_um,
        "nf": geo.nf,
        "pins_nm": pins_nm,
        "bbox_nm": [cell.bbox().left, cell.bbox().bottom, cell.bbox().right, cell.bbox().top],
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 3. Instrumented cells: CBCM pair and K = 1 ring pair
# ---------------------------------------------------------------------------
def _place_pins(p: mvp.Pen, local_pins: dict[str, tuple[int, int, int]]) -> dict:
    """Promote each pin to Metal3 with a label; value = (x, y, lowest metal)."""
    pins_nm = {}
    for name, (px, py, lo) in local_pins.items():
        p.via_stack(px, py, lo, 42, pad=700)
        p.square(L_M3, px, py, 1000)
        p.label(name, px, py, L_M3_LBL)
        pins_nm[name] = (px + p.offset[0], py + p.offset[1])
    return pins_nm


def _place_dut(
    p: mvp.Pen, layout: db.Layout, cell: db.Cell, geo: Geometry, cache_dir: Path, land_x: int
) -> tuple[int, int]:
    """Draw the tied-bias DUT below the row with its gate bus centred on `land_x`.

    Returns the DUT-local origin in cell coordinates.
    """
    m = dut_metrics(geo)
    gate_cx = (m.gate_x[0] + m.gate_x[1]) // 2
    dut_dx, dut_dy = land_x - gate_cx, land_y_nm(geo) - m.gate_y
    draw_dut(
        mvp.Pen(layout, cell, (p.offset[0] + dut_dx, p.offset[1] + dut_dy)),
        geo,
        cache_dir,
        four_terminal=False,
    )
    return dut_dx, dut_dy


def _tie_dut_rail(p: mvp.Pen, geo: Geometry, dut_off: tuple[int, int]) -> None:
    """Connect the DUT's S = D = B net to the family bias rail.

    nFET DUTs bias at VSS (`V_b = V_body = 0 V`): the body-tap strip is the
    same P+ substrate tap as the row's VSS tap and is grown up to it. pFET DUTs
    bias at VDD (`V_b = V_well = 3.3 V`): their own well tie is routed on Metal3
    up the left margin to the row's VDD pin. The LDMOS pFET's outer P+ ring is
    the substrate tie and is routed to VSS the same way.
    """
    dx, dy = dut_off
    dev = geo.device
    m = dut_metrics(geo)
    if dev.polar == "n" and not dev.ldmos:
        tx0, tx1 = TAP_STRIP_X_NM
        x = dx + (tx0 + tx1) // 2
        p.box(L_COMP, dx + tx0, dy - 2000, dx + tx1, -270)
        p.box(L_PPLUS, dx + tx0 - 160, dy - 2160, dx + tx1 + 160, -100)
        p.box(L_M1, x - 250, dy - 2000, x + 250, 0)
        return
    rx, ry = m.rail
    x_v = -7500
    lo = 34 if not dev.ldmos else 36
    p.via_stack(dx + rx, dy + ry, lo, 42, pad=600)
    p.route(L_M3, [(dx + rx, dy + ry), (x_v, dy + ry), (x_v, 12_400)], 500)
    if m.sub is not None:
        # Substrate ring -> VSS on Metal2 (it never crosses the VDD Metal3 riser).
        sx, sy = m.sub
        x_s = x_v - 3000
        p.box(L_M2, x_s - 200, dy + sy - 200, dx + sx, dy + sy + 200)
        p.box(L_M2, x_s - 200, -200, x_s + 200, dy + sy + 200)
        p.box(L_M2, x_s - 200, -200, -2000, 200)


def build_cbcm_cell(
    layout: db.Layout, geo: Geometry, cache_dir: Path
) -> tuple[db.Cell, dict, list[str]]:
    """CBCM DUT branch + adjacent matched no-DUT reference branch.

    Both branches are the MVP's 3.3 V pseudo-inverter with its own Kelvin
    force/sense tap; the local VDD-powered phase conditioner turns the shared
    active-high `phi1`/`phi2` into non-overlapping gate drives. Branch A's test
    node drops through a Metal2 stub onto the DUT gate; branch B's stub is the
    same geometry with the DUT (and its landing via) omitted.
    """
    dev = geo.device
    cell = layout.create_cell(geo.cbcm_cell)
    ox, oy = 10_000, 40_000
    p = mvp.Pen(layout, cell, (ox, oy))
    m = dut_metrics(geo)
    gate_cx = (m.gate_x[0] + m.gate_x[1]) // 2
    half_left, half_right = gate_cx - m.bbox[0], m.bbox[2] - gate_cx

    x_a = max(17_000, 2_000 + half_left - 3_140)  # branch A (DUT), clear of the phase conditioner
    x_b = max(x_a + 12_000, x_a + 3_140 + half_right + 8_000)  # branch B (reference)
    row_w = x_b + 7_200
    prim.draw_cmos_rails_and_taps(p, 0, row_w, dualgate=False)

    p1_in, p1_out = mvp._draw_inv_stage(p, 600, 540)
    p2a_in, p2a_out = mvp._draw_inv_stage(p, 5_400, 540)
    p2b_in, p2b_out = mvp._draw_inv_stage(p, 10_200, 540)
    p.route(L_M2, [p2a_out, p2b_in], 400)
    br_a = mvp._draw_cbcm_branch(p, x_a, 540)
    br_b = mvp._draw_cbcm_branch(p, x_b, 540)

    p.via_stack(p1_out[0], p1_out[1], 36, 42, pad=600)
    for pt in (br_a["pgate"], br_b["pgate"]):
        p.via_stack(pt[0], pt[1], 36, 42, pad=600)
    p.route(L_M3, [p1_out, (p1_out[0], 6_000), br_a["pgate"], br_b["pgate"]], 600)
    p.via_stack(p2b_out[0], p2b_out[1], 36, 42, pad=600)
    for pt in (br_a["ngate"], br_b["ngate"]):
        p.via_stack(pt[0], pt[1], 36, 42, pad=600)
    p.route(L_M3, [p2b_out, (p2b_out[0], 4_000), br_a["ngate"], br_b["ngate"]], 600)

    phi1_pin = (p1_in[0], 20_000, 36)
    phi2_pin = (p2a_in[0], 20_000, 36)
    p.route(L_M2, [p1_in, phi1_pin[:2]], 500)
    p.route(L_M2, [p2a_in, phi2_pin[:2]], 500)

    y_k = 20_000
    kelvin: dict[str, tuple[int, int, int]] = {}
    for tag, br, side in (("a", br_a, -1), ("b", br_b, 1)):
        sx = br["psrc"][0]
        fx = sx + side * 3_200
        p.route(L_M2, [br["psrc"], (sx, y_k)], 440)
        p.route(L_M2, [(sx, 15_600), (fx, 15_600)], 400)
        p.box(L_M2, fx - 200, 15_400, fx + 200, y_k + 400)
        p.box(mvp.L_M2_RES, fx - 200, 16_600, fx + 200, 18_600)
        kelvin[f"f{tag}"] = (fx, y_k, 36)
        kelvin[f"s{tag}"] = (sx, y_k, 36)

    # Matched test-node attach stubs: both branches drop to the same landing pad.
    for br in (br_a, br_b):
        dx = br["drain"][0]
        p.route(L_M2, [(dx, br["drain"][1]), (dx, land_y_nm(geo))], 440)
        p.square(L_M2, dx, land_y_nm(geo), 600)
    land_x = br_a["drain"][0]
    dut_off = _place_dut(p, layout, cell, geo, cache_dir, land_x)
    if not dev.ldmos:
        p.via_stack(land_x, land_y_nm(geo), 34, 36, pad=600)
    _tie_dut_rail(p, geo, dut_off)

    if dev.polar == "p":
        p.route(L_M3, [(-7500, 12_400), (-5000, 12_400)], 500)
    vss_pin = (-2000, 0, 34)
    p.box(L_M1, -2300, -450, 0, 450)
    vdd_pin = (-5000, 12_400, 34)
    p.box(L_M1, -5300, 11_950, 0, 12_850)
    local_pins = {**kelvin, "phi1": phi1_pin, "phi2": phi2_pin, "vdd": vdd_pin, "vss": vss_pin}
    pins_nm = _place_pins(p, local_pins)

    bias = "vss" if dev.polar == "n" else "vdd"
    spice = [
        f".subckt {geo.cbcm_cell} fa sa fb sb phi1 phi2 vdd vss",
        "* Local VDD-powered phase conditioner for active-high cbcm_drive phi1/phi2",
        "Xmp_p1 phi1_n phi1 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p1 phi1_n phi1 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2a phi2_n phi2 vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2a phi2_n phi2 vss vss nfet_03v3 w=2u l=0.54u",
        "Xmp_p2b phi2_b phi2_n vdd vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_p2b phi2_b phi2_n vss vss nfet_03v3 w=2u l=0.54u",
        "* Branch A (DUT) with Kelvin force/sense supply tap",
        "Rkelvin_a fa sa rm2 l=2u w=0.4u",
        "Xmp_a dut_node phi1_n sa vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_a dut_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        (
            f"Xdut {bias} dut_node {bias} {bias} {dev.model} w={spice_u(um_to_nm(geo.w_total_um))} "
            f"l={spice_u(um_to_nm(geo.l_um))} nf={geo.nf}"
        ),
        "* Branch B (matched no-DUT reference) with Kelvin force/sense supply tap",
        "Rkelvin_b fb sb rm2 l=2u w=0.4u",
        "Xmp_b ref_node phi1_n sb vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_b ref_node phi2_b vss vss nfet_03v3 w=2u l=0.54u",
        ".ends",
    ]
    info = {
        "cell": geo.cbcm_cell,
        "family": f"rf-t-{geo.family.key}",
        "device": dev.model,
        "w_f_um": geo.w_f_um,
        "l_um": geo.l_um,
        "nf": geo.nf,
        "dut_bias": bias,
        "pins_nm": pins_nm,
        "reference": "adjacent matched no-DUT branch B on fb/sb",
        "bbox_nm": [cell.bbox().left, cell.bbox().bottom, cell.bbox().right, cell.bbox().top],
    }
    return cell, info, spice


def _draw_ring_row(p: mvp.Pen, x0: int, dualgate: bool) -> dict:
    """One 21-stage enable-gated ring in the MVP's orientation (VSS at y = 0)."""
    l_nm = 700 if dualgate else 540
    inv_pitch = 4_600
    nand_w = 7_200
    n_ring_inv = 20
    n_buf_inv = 2
    total_w = nand_w + (n_ring_inv + n_buf_inv) * inv_pitch + 1_600
    prim.draw_cmos_rails_and_taps(p, x0, x0 + total_w, dualgate=dualgate)
    in_fb, in_en, nand_out = mvp._draw_nand2_stage(p, x0 + 400, l_nm)
    prev_out = nand_out
    stage_out = {}
    for idx in range(n_ring_inv + n_buf_inv):
        sx = x0 + 400 + nand_w + idx * inv_pitch
        s_in, s_out = mvp._draw_inv_stage(p, sx, l_nm)
        p.route(L_M2, [prev_out, s_in], 400)
        prev_out = s_out
        stage_out[idx] = s_out
    stage20_out = stage_out[n_ring_inv - 1]
    p.via_stack(stage20_out[0], stage20_out[1], 36, 42, pad=600)
    p.via_stack(in_fb[0], in_fb[1], 36, 42, pad=600)
    p.route(L_M3, [stage20_out, (stage20_out[0], 2_600), (in_fb[0], 2_600), in_fb], 440)
    p.via_stack(in_en[0], in_en[1], 36, 42, pad=600)
    en_pin = (x0 + total_w + 5_200, 9_800)
    p.route(L_M3, [in_en, (in_en[0], 9_800), en_pin], 500)
    p.via_stack(prev_out[0], prev_out[1], 36, 42, pad=600)
    out_pin = (x0 + total_w + 2_000, 5_000)
    p.route(L_M3, [prev_out, out_pin], 500)
    vss_pin = (x0 - 2_000, 0)
    p.box(L_M1, vss_pin[0] - 300, -450, x0, 450)
    vdd_pin = (x0 - 5_000, 12_400)
    p.box(L_M1, vdd_pin[0] - 300, 11_950, x0, 12_850)
    return {
        "tap": stage_out[9],  # loaded stage 11's input node = stage 10 output
        "en": en_pin,
        "out": out_pin,
        "vss": vss_pin,
        "vdd": vdd_pin,
        "width": total_w,
        "l_nm": l_nm,
    }


def build_ring_cell(
    layout: db.Layout, geo: Geometry, cache_dir: Path
) -> tuple[db.Cell, dict, list[str]]:
    """K = 1 DUT-gate-loaded 21-stage ring + matched DUT-omitted reference ring.

    Both rings are identical (stage count, sizing, stage device class, enable
    NAND, output buffer) and both carry the same Metal2 tap stub from stage 11's
    input to a landing pad below the row; only the loaded ring lands a via onto
    the DUT gate.
    """
    dev = geo.device
    dualgate = geo.family.ring_stage_class == "6v0"
    cell = layout.create_cell(geo.ring_cell)
    ox, oy = 10_000, 40_000
    p = mvp.Pen(layout, cell, (ox, oy))
    m = dut_metrics(geo)
    gate_cx = (m.gate_x[0] + m.gate_x[1]) // 2
    half_left = gate_cx - m.bbox[0]

    x_l = max(10_000, 2_000 + half_left - 56_740)  # loaded ring
    loaded = _draw_ring_row(p, x_l, dualgate)
    dut_right = x_l + 56_740 - gate_cx + m.bbox[2]
    x_r = max(x_l + loaded["width"] + 22_000, dut_right + 8_000)
    ref = _draw_ring_row(p, x_r, dualgate)

    for ring in (loaded, ref):
        tx, ty = ring["tap"]
        p.route(L_M2, [(tx, ty), (tx, land_y_nm(geo))], 440)
        p.square(L_M2, tx, land_y_nm(geo), 600)
    land_x = loaded["tap"][0]
    dut_off = _place_dut(p, layout, cell, geo, cache_dir, land_x)
    if not dev.ldmos:
        p.via_stack(land_x, land_y_nm(geo), 34, 36, pad=600)
    _tie_dut_rail(p, geo, dut_off)

    if dev.polar == "p":
        p.route(L_M3, [(-7500, 12_400), loaded["vdd"], ref["vdd"]], 500)
    else:
        p.route(L_M3, [loaded["vss"], ref["vss"]], 500)
        p.route(L_M3, [loaded["vdd"], ref["vdd"]], 500)
    p.route(L_M3, [loaded["en"], ref["en"]], 500)
    for pin in (ref["vdd"], ref["vss"]):
        p.via_stack(pin[0], pin[1], 34, 42, pad=700)
    local_pins = {
        "en": (*loaded["en"], 42),
        "out_l": (*loaded["out"], 42),
        "out_r": (*ref["out"], 42),
        "vdd": (*loaded["vdd"], 34),
        "vss": (*loaded["vss"], 34),
    }
    pins_nm = _place_pins(p, local_pins)

    nf_m = "nfet_06v0" if dualgate else "nfet_03v3"
    pf_m = "pfet_06v0" if dualgate else "pfet_03v3"
    l_str = spice_u(loaded["l_nm"])
    bias = "vss" if dev.polar == "n" else "vdd"
    name = geo.ring_cell
    dut = dut_spice(geo).replace("Xdut d g s b", f"Xdut {bias} n10_l {bias} {bias}")
    spice = [
        f".subckt {name}_inv a y vdd vss",
        f"Xmn y a vss vss {nf_m} w=2u l={l_str}",
        f"Xmp y a vdd vdd {pf_m} w=4u l={l_str}",
        ".ends",
        f".subckt {name}_nand2 a b y vdd vss",
        f"Xmn1 nmid a vss vss {nf_m} w=2u l={l_str}",
        f"Xmn2 y b nmid vss {nf_m} w=2u l={l_str}",
        f"Xmp1 y a vdd vdd {pf_m} w=4u l={l_str}",
        f"Xmp2 y b vdd vdd {pf_m} w=4u l={l_str}",
        ".ends",
        "* `n10` (stage 11's input) is a port: the K = 1 attach stub leaves the ring there",
        f".subckt {name}_ro en out n10 vdd vss",
        f"Xnand n20 en n0 vdd vss {name}_nand2",
        *(f"Xinv{i} n{i - 1} n{i} vdd vss {name}_inv" for i in range(1, 21)),
        f"Xbuf0 n20 b0 vdd vss {name}_inv",
        f"Xbuf1 b0 out vdd vss {name}_inv",
        ".ends",
        f".subckt {name} en out_l out_r vdd vss",
        f"Xloaded en out_l n10_l vdd vss {name}_ro",
        "* K = 1: the DUT gate is the single load on the loaded ring's tap (stage 11 input)",
        dut,
        f"Xref en out_r n10_r vdd vss {name}_ro",
        ".ends",
    ]
    info = {
        "cell": name,
        "family": f"rf-t-{geo.family.key}",
        "device": dev.model,
        "w_f_um": geo.w_f_um,
        "l_um": geo.l_um,
        "nf": geo.nf,
        "stage_class": geo.family.ring_stage_class,
        "stages": 21,
        "loaded_stage": 11,
        "pins_nm": pins_nm,
        "reference": "matched DUT-omitted attach-path ring (out_r)",
        "bbox_nm": [cell.bbox().left, cell.bbox().bottom, cell.bbox().right, cell.bbox().top],
    }
    return cell, info, spice


# ---------------------------------------------------------------------------
# 4. Family banks, deterministic export
# ---------------------------------------------------------------------------
BUILDERS = (("dut", build_dut_cell), ("cbcm", build_cbcm_cell), ("ring", build_ring_cell))


def build_family(
    layout: db.Layout, family: Family, cache_dir: Path
) -> tuple[db.Cell, dict, list[str]]:
    """Place every cell of one family in a bank: one row per cell kind."""
    geos = [g for g in all_geometries() if g.family is family]
    top = layout.create_cell(f"rf_t_{family.key}")
    p = mvp.Pen(layout, top)
    sub_spice: list[str] = []
    entries = []
    row_y = 0
    x_max = 0
    for kind, builder in BUILDERS:
        x = 0
        row_h = 0
        for geo in geos:
            cell, info, spice = builder(layout, geo, cache_dir)
            bb = cell.bbox()
            origin = (x - bb.left, row_y - bb.bottom)
            top.insert(db.CellInstArray(cell.cell_index(), db.Trans(*origin)))
            sub_spice.extend(["", *spice])
            entries.append({"kind": kind, "cell": cell.name, "origin_nm": list(origin)})
            x += bb.width() + 12_000
            row_h = max(row_h, bb.height())
        x_max = max(x_max, x)
        row_y += row_h + 12_000
    p.box(mvp.L_BORDER, 0, 0, x_max - 12_000, row_y - 12_000)
    info = {
        "cell": top.name,
        "family": f"rf-t-{family.key}",
        "outline_nm": [0, 0, x_max - 12_000, row_y - 12_000],
        "cells": entries,
        "dut_count": len(geos),
    }
    return top, info, sub_spice


def export_family(family: Family, out_dir: Path, cache_dir: Path) -> dict:
    """Build one family bank GDS + its LVS reference SPICE + a manifest."""
    artifacts.start_build("rf_t", out_dir)
    ly = db.Layout()
    ly.dbu = 0.001
    top, info, spice = build_family(ly, family, cache_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    gds_path = out_dir / f"{top.name}.gds"
    sha = mvp.write_deterministic_gds(ly, gds_path)
    (out_dir / f"{top.name}.spice").write_text(
        "\n".join(
            [
                f"* rf_t_{family.key}: LVS reference netlist (generated by layout/rf_t/generate.py)",
                *spice,
                "",
            ]
        )
    )
    info["gds_sha256"] = sha
    (out_dir / f"{top.name}.json").write_text(json.dumps(info, indent=2) + "\n")
    return info


def export_standalone_cells(
    out_dir: Path, cache_dir: Path, only: set[str] | None = None
) -> list[str]:
    """Write every cell as its own GDS + SPICE + pin JSON under `out_dir/cells/`."""
    artifacts.require_scratch(out_dir)
    names: list[str] = []
    cells_dir = out_dir / "cells"
    cells_dir.mkdir(parents=True, exist_ok=True)
    for geo in all_geometries():
        for kind, builder in BUILDERS:
            name = getattr(geo, f"{kind}_cell")
            if only is not None and name not in only:
                continue
            ly = db.Layout()
            ly.dbu = 0.001
            _cell, info, spice = builder(ly, geo, cache_dir)
            mvp.write_deterministic_gds(ly, cells_dir / f"{name}.gds")
            (cells_dir / f"{name}.spice").write_text("\n".join(spice) + "\n")
            (cells_dir / f"{name}.json").write_text(json.dumps(info, indent=2) + "\n")
            names.append(name)
    return names


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=artifacts.SCRATCH / "rf_t")
    parser.add_argument("--family", choices=[f.key for f in FAMILIES], action="append")
    parser.add_argument("--no-cells", action="store_true", help="skip standalone cell export")
    args = parser.parse_args()
    families = [f for f in FAMILIES if not args.family or f.key in args.family]
    manifest = {"generator": "layout/rf_t/generate.py", "families": []}
    with tempfile.TemporaryDirectory(prefix="rf-t-pcells-") as td:
        cache = Path(td)
        for family in families:
            info = export_family(family, args.out, cache)
            manifest["families"].append(
                {
                    "family": info["cell"],
                    "dut_count": info["dut_count"],
                    "cells": len(info["cells"]),
                    "gds_sha256": info["gds_sha256"],
                }
            )
            print(
                f"{info['cell']}: {info['dut_count']} DUTs, {len(info['cells'])} cells, sha256={info['gds_sha256'][:16]}..."
            )
        if not args.no_cells:
            names = export_standalone_cells(args.out, cache)
            print(f"standalone cells: {len(names)}")
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
