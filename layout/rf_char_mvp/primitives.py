#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Grid-exact GF180MCU-D (5LM, 11K Metal5, Option-B 2.0 fF/um^2 MIM) primitive builders.

Provides pure-`klayout.db` deterministic generators (zero external PDK path imports)
for every ratified device family in `spec/structure-map.md`:
  - `3.3 V` (`nfet_03v3`, `pfet_03v3`), `6.0 V` (`nfet_06v0`, `pfet_06v0`),
    `6.0 V NVT` (`nfet_06v0_nvt`), and `10 V` asymmetric LDMOS (`nfet_10v0_asym`,
    plus `pfet_10v0_asym` when `--include-ldpmos` is enabled).
  - Option-B `2.0 fF/um^2` MIM (`cap_mim_2f0_m4m5_noshield`) unit cells and
    hierarchical `db.CellInstArray` segmented local decoupling banks (`80 pF`, `250 pF`)
    obeying `MIMTM.8a/8b/11` (`<= 10,000 um^2`) and `MSLOT5.1` (`< 30 um` unslotted).
  - Multi-finger MOS capacitors & accumulation varactors (`cap_nmos_03v3`,
    `cap_nmos_06v0`, `cap_nmos_03v3_b`, `cap_pmos_03v3_b` in isolated `DNWELL+LVPWELL`,
    `cap_nmos_06v0_b`).
  - All 5 unsalicided resistor flavors (`ppolyf_u`, `ppolyf_u_1k`, `npolyf_u`,
    `nplus_u`, `pplus_u` in `VDD`-tied `Nwell`).
  - Reusable hierarchical 5-stage TSPC CMOS `/32` ripple divider (`rf_div32_cell`)
    and CMOS digital post-divider oscillator mux cell (`rf_mux2_cell`).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import klayout.db as db

# GF180MCU-D GDSII layer map
L_NAT = (5, 0)
L_MVPSD = (11, 39)
L_DNWELL = (12, 0)
L_NWELL = (21, 0)
L_COMP = (22, 0)
L_POLY2 = (30, 0)
L_PPLUS = (31, 0)
L_NPLUS = (32, 0)
L_CONTACT = (33, 0)
L_M1 = (34, 0)
L_VIA1 = (35, 0)
L_M2 = (36, 0)
L_VIA2 = (38, 0)
L_M3 = (42, 0)
L_VIA3 = (40, 0)
L_M4 = (46, 0)
L_VIA4 = (41, 0)
L_M5 = (81, 0)

L_SAB = (49, 0)
L_DUALGATE = (55, 0)
L_RESISTOR = (62, 0)
L_BORDER = (63, 0)
L_FUSETOP = (75, 0)

L_RES_MK = (110, 5)
L_M2_RES = (110, 12)
L_M3_RES = (110, 13)
L_M4_RES = (110, 14)
L_M5_RES = (110, 15)
L_DIODE_MK = (115, 5)
L_IND_MK = (151, 5)

L_CAP_MK = (117, 5)
L_MIM_L_MK = (117, 10)
L_MOS_CAP_MK = (166, 5)
L_LVPWELL = (204, 0)
L_MVSD = (210, 0)
L_LDMOS_XTOR = (226, 0)

L_M2_LBL = (36, 10)
L_M3_LBL = (42, 10)
L_M4_LBL = (46, 10)
L_M5_LBL = (81, 10)

L_COMP_DUMMY = (22, 4)
L_POLY2_DUMMY = (30, 4)
METAL_DUMMIES = (
    ("Metal1", 34, (34, 4)),
    ("Metal2", 36, (36, 4)),
    ("Metal3", 42, (42, 4)),
    ("Metal4", 46, (46, 4)),
    ("Metal5", 81, (81, 4)),
)
LEF_LAYERS = (
    ("Metal1", 34),
    ("Metal2", 36),
    ("Metal3", 42),
    ("Metal4", 46),
    ("Metal5", 81),
)

BEOL_RULES = {
    "m2": (36, L_M2_RES, "rm2", 280, 280),
    "m3": (42, L_M3_RES, "rm3", 280, 280),
    "m4": (46, L_M4_RES, "rm4", 280, 280),
    "m5": (81, L_M5_RES, "tm11k", 440, 460),
}

LADDER_FROM_M2 = {
    36: (),
    42: ((38, 36, 42),),
    46: ((38, 36, 42), (40, 42, 46)),
    81: ((38, 36, 42), (40, 42, 46), (41, 46, 81)),
}


def snap5(v: int) -> int:
    """Snap integer nm coordinate to the 5 nm GF180MCU manufacturing grid."""
    return (v // 5) * 5


def um_str(nm: int) -> str:
    return f"{nm / 1000:.3f}"


def spice_u(nm: int) -> str:
    s = f"{nm // 1000}.{nm % 1000:03d}".rstrip("0").rstrip(".")
    return f"{s}u"


def insert_region_sorted(shapes: db.Shapes, reg: db.Region) -> None:
    """Insert `reg` polygons into `shapes` in canonical lexicographical coordinate order
    so GDSII byte streams are identical across C++ standard libraries (`libc++` vs `libstdc++`).
    """
    items: list[tuple[tuple[int, int, int, int, int], db.Box | db.Polygon]] = []
    for poly in reg.each():
        bb = poly.bbox()
        if poly.is_box():
            items.append(((bb.bottom, bb.left, bb.top, bb.right, 4), bb))
        else:
            items.append(((bb.bottom, bb.left, bb.top, bb.right, poly.num_points()), poly))
    items.sort(key=lambda item: item[0])
    for _, geom in items:
        shapes.insert(geom)


def write_deterministic_gds(layout: db.Layout, path: Path) -> str:
    opts = db.SaveLayoutOptions()
    opts.gds2_write_timestamps = False
    path.parent.mkdir(parents=True, exist_ok=True)
    layout.write(str(path), opts)
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Pen:
    """Grid-exact integer-nm shape helper."""

    def __init__(self, layout: db.Layout, cell: db.Cell, offset: tuple[int, int] = (0, 0)):
        self.layout = layout
        self.cell = cell
        self.offset = offset

    def box(self, layer: tuple[int, int] | int, x0: int, y0: int, x1: int, y1: int) -> db.Box:
        info = layer if isinstance(layer, tuple) else (layer, 0)
        dx, dy = self.offset
        b = db.Box(min(x0, x1) + dx, min(y0, y1) + dy, max(x0, x1) + dx, max(y0, y1) + dy)
        self.cell.shapes(self.layout.layer(*info)).insert(b)
        return b

    def region(self, layer: tuple[int, int] | int, reg: db.Region) -> None:
        info = layer if isinstance(layer, tuple) else (layer, 0)
        dx, dy = self.offset
        insert_region_sorted(self.cell.shapes(self.layout.layer(*info)), reg.moved(dx, dy))

    def square(self, layer: tuple[int, int] | int, cx: int, cy: int, size: int) -> db.Box:
        h = size // 2
        return self.box(layer, cx - h, cy - h, cx + h, cy + h)

    def wire(
        self,
        layer: tuple[int, int] | int,
        p0: tuple[int, int],
        p1: tuple[int, int],
        width: int,
    ) -> db.Box:
        x0, y0 = p0
        x1, y1 = p1
        if x0 != x1 and y0 != y1:
            raise ValueError(f"Non-Manhattan segment {p0} -> {p1}")
        h = width // 2
        return self.box(
            layer,
            min(x0, x1) - h,
            min(y0, y1) - h,
            max(x0, x1) + h,
            max(y0, y1) + h,
        )

    def route(
        self,
        layer: tuple[int, int] | int,
        pts: list[tuple[int, int]],
        width: int,
    ) -> None:
        for a, b in zip(pts, pts[1:]):
            self.wire(layer, a, b, width)

    def label(self, text: str, x: int, y: int, layer: tuple[int, int]) -> None:
        dx, dy = self.offset
        self.cell.shapes(self.layout.layer(*layer)).insert(
            db.Text(text, db.Trans(x + dx, y + dy))
        )

    def via_stack(self, cx: int, cy: int, lo_metal: int, hi_metal: int, pad: int = 620) -> None:
        """Connect between Metal1..Metal5 at (cx, cy) with 5-nm-aligned pads & 260 nm vias."""
        order = [34, 36, 42, 46, 81]
        vias = [35, 38, 40, 41]
        i0, i1 = sorted((order.index(lo_metal), order.index(hi_metal)))
        for idx in range(i0, i1 + 1):
            m = order[idx]
            mpad = max(pad, 680) if m == 81 else pad
            self.square((m, 0), cx, cy, mpad)
            if idx < i1:
                self.square((vias[idx], 0), cx, cy, 260)

    def contacts_col(self, cx: int, y0: int, y1: int, pitch: int = 500) -> None:
        span = max(0, (y1 - y0) - 220)
        n = max(1, span // pitch + 1)
        used = (n - 1) * pitch
        start = snap5((y0 + y1 - used) // 2)
        for i in range(n):
            cy = start + i * pitch
            self.box(L_CONTACT, cx - 110, cy - 110, cx + 110, cy + 110)

    def contacts_row(self, x0: int, x1: int, cy: int, pitch: int = 500) -> None:
        span = max(0, (x1 - x0) - 220)
        n = max(1, span // pitch + 1)
        used = (n - 1) * pitch
        start = snap5((x0 + x1 - used) // 2)
        for i in range(n):
            cx = start + i * pitch
            self.box(L_CONTACT, cx - 110, cy - 110, cx + 110, cy + 110)

    def rm2_lead(
        self,
        x0: int,
        y_center: int,
        length: int = 2_000,
        width: int = 400,
        vertical: bool = False,
    ) -> None:
        h = width // 2
        if not vertical:
            self.box(L_M2, x0 - 400, y_center - h, x0 + length + 400, y_center + h)
            self.box(L_M2_RES, x0, y_center - h, x0 + length, y_center + h)
        else:
            self.box(L_M2, x0 - h, y_center - 400, x0 + h, y_center + length + 400)
            self.box(L_M2_RES, x0 - h, y_center, x0 + h, y_center + length)


# ---------------------------------------------------------------------------
# 10 V Asymmetric LDMOS 2-Finger Mirrored Pair Cells (`fd_pr#59` 360 nm drain)
# ---------------------------------------------------------------------------


def get_or_build_ldnmos_pair_cell(
    ly: db.Layout, wf_nm: int, l_nm: int
) -> tuple[db.Cell, dict[str, tuple[int, int]], tuple[int, int, int, int]]:
    """Return cached 2-finger mirrored `nfet_10v0_asym` cell (origin at center)."""
    cname = f"unit_ldnmos_w{wf_nm}_l{l_nm}"
    cmp2cont = 70
    cont_size = 220
    drain_half = cont_size // 2 + cmp2cont  # 180 nm -> 360 nm drain COMP (CO.4 clean)
    np_enc_cmp = 160
    pp_enc_cmp = 160
    cont2ply = 150
    metal_w = 380
    ply_ext_cmp = 400
    np_enc_gate = 230
    cmp2cmp = 360
    cmp2gr = 400
    mvsd_ext_cmp = 500
    mvsd_ov_cmp = 400
    mvsd2gr = 1_000
    ply2gr = 400
    drain2ply = 160
    dg_enc_cmp = 500
    wh = wf_nm // 2

    gr_in_x = drain_half + cmp2cmp + mvsd_ov_cmp + l_nm + cont2ply + cont_size + cmp2cont + cmp2gr
    gr_w = 2 * cmp2cont + cont_size  # 360 nm
    gr_out_x = gr_in_x + gr_w
    gr_in_y = wh + mvsd_ext_cmp + mvsd2gr
    gr_out_y = gr_in_y + gr_w
    dg_x = gr_out_x + dg_enc_cmp
    dg_y = gr_out_y + dg_enc_cmp

    g_top_y = gr_in_y - ply2gr
    g_cy = snap5(g_top_y - metal_w // 2)
    s_cx = drain_half + cmp2cmp + mvsd_ov_cmp + l_nm + cont2ply + cont_size // 2
    gr_cx_r = snap5((gr_in_x + gr_out_x) // 2)
    gr_cy_t = snap5((gr_in_y + gr_out_y) // 2)

    pins = {"D": (0, -600), "G": (0, g_cy), "S": (s_cx, 400), "B": (-gr_cx_r, -gr_cy_t)}
    bbox = (-dg_x, -dg_y, dg_x, dg_y)

    existing = ly.cell(cname)
    if existing is not None:
        return existing, pins, bbox

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    p.box(L_DUALGATE, -dg_x, -dg_y, dg_x, dg_y)
    p.box(L_LDMOS_XTOR, -dg_x, -dg_y, dg_x, dg_y)

    p.box(L_COMP, -drain_half, -wh, drain_half, wh)
    mvsd_x = drain_half + cmp2cmp + mvsd_ov_cmp
    p.box(L_MVSD, -mvsd_x, -wh - mvsd_ext_cmp, mvsd_x, wh + mvsd_ext_cmp)

    src_in_x = drain_half + cmp2cmp
    src_out_x = drain_half + cmp2cmp + mvsd_ov_cmp + l_nm + cont2ply + cont_size + cmp2cont
    p.box(L_COMP, src_in_x, -wh, src_out_x, wh)
    p.box(L_COMP, -src_out_x, -wh, -src_in_x, wh)
    np_x = src_out_x + np_enc_cmp
    p.box(L_NPLUS, -np_x, -wh - np_enc_gate, np_x, wh + np_enc_gate)

    g_in_x = drain_half + drain2ply
    g_out_x = drain_half + cmp2cmp + mvsd_ov_cmp + l_nm
    g_bot_y = -wh - ply_ext_cmp
    p.box(L_POLY2, g_in_x, g_bot_y, g_out_x, g_top_y)
    p.box(L_POLY2, -g_out_x, g_bot_y, -g_in_x, g_top_y)

    p.contacts_row(g_in_x + 70, g_out_x - 70, g_cy)
    p.contacts_row(-g_out_x + 70, -g_in_x - 70, g_cy)
    p.box(L_M1, -g_out_x, g_top_y - metal_w, g_out_x, g_top_y)

    p.contacts_col(0, -wh + 70, wh - 70)
    p.box(L_M1, -(metal_w // 2 + 70), -wh, metal_w // 2 + 70, wh)

    p.contacts_col(s_cx, -wh + 70, wh - 70)
    p.contacts_col(-s_cx, -wh + 70, wh - 70)
    p.box(L_M1, src_out_x - metal_w, -wh, src_out_x, wh)
    p.box(L_M1, -src_out_x, -wh, -src_out_x + metal_w, wh)

    # Tie mirrored sources on Metal2 at y=+400, promote S/D/G/B to Metal3
    p.via_stack(-s_cx, 400, 34, 36, pad=520)
    p.via_stack(s_cx, 400, 34, 36, pad=520)
    p.box(L_M2, -s_cx - 260, 180, s_cx + 260, 620)
    p.via_stack(s_cx, 400, 36, 42, pad=560)
    p.via_stack(0, -600, 34, 42, pad=560)
    p.via_stack(0, g_cy, 34, 42, pad=560)

    outer_comp = db.Region(db.Box(-gr_out_x, -gr_out_y, gr_out_x, gr_out_y))
    inner_comp = db.Region(db.Box(-gr_in_x, -gr_in_y, gr_in_x, gr_in_y))
    p.region(L_COMP, outer_comp - inner_comp)
    outer_pp = db.Region(db.Box(-gr_out_x - pp_enc_cmp, -gr_out_y - pp_enc_cmp, gr_out_x + pp_enc_cmp, gr_out_y + pp_enc_cmp))
    inner_pp = db.Region(db.Box(-gr_in_x + pp_enc_cmp, -gr_in_y + pp_enc_cmp, gr_in_x - pp_enc_cmp, gr_in_y - pp_enc_cmp))
    p.region(L_PPLUS, outer_pp - inner_pp)
    p.region(L_M1, outer_comp - inner_comp)

    p.contacts_col(gr_cx_r, -gr_in_y + 100, gr_in_y - 100)
    p.contacts_col(-gr_cx_r, -gr_in_y + 100, gr_in_y - 100)
    p.contacts_row(-gr_in_x + 100, gr_in_x - 100, gr_cy_t)
    p.contacts_row(-gr_in_x + 100, gr_in_x - 100, -gr_cy_t)
    p.via_stack(-gr_cx_r, -gr_cy_t, 34, 42, pad=560)

    return c, pins, bbox


def get_or_build_ldpmos_pair_cell(
    ly: db.Layout, wf_nm: int, l_nm: int
) -> tuple[db.Cell, dict[str, tuple[int, int]], tuple[int, int, int, int]]:
    """Return cached 2-finger mirrored `pfet_10v0_asym` cell (gated behind `--include-ldpmos`)."""
    cname = f"unit_ldpmos_w{wf_nm}_l{l_nm}"
    cmp2cont = 70
    cont_size = 220
    drain_half = cont_size // 2 + cmp2cont
    np_enc_cmp = 160
    pp_enc_cmp = 160
    cont2ply = 150
    metal_w = 380
    ply_ext_cmp = 400
    np_enc_gate = 230
    cmp2cmp = 360
    cmp2gr = 400
    mvpsd_ext_cmp = 800
    mvpsd_ov_cmp = 400
    mvpsd2gr = 1_000
    ply2gr = 400
    drain2ply = 160
    dnw_enc_cmp = 660
    pcmp_gr2dnw = 2_600
    dg_enc_pcmp = 500
    wh = wf_nm // 2

    gr_in_x = drain_half + cmp2cmp + mvpsd_ov_cmp + l_nm + cont2ply + cont_size + cmp2cont + cmp2gr
    gr_w = 2 * cmp2cont + cont_size
    gr_out_x = gr_in_x + gr_w
    gr_in_y = wh + mvpsd_ext_cmp + mvpsd2gr
    gr_out_y = gr_in_y + gr_w

    dnw_x = gr_out_x + dnw_enc_cmp
    dnw_y = gr_out_y + dnw_enc_cmp
    pgr_in_x = dnw_x + pcmp_gr2dnw
    pgr_out_x = pgr_in_x + gr_w
    pgr_in_y = dnw_y + pcmp_gr2dnw
    pgr_out_y = pgr_in_y + gr_w
    dg_x = pgr_out_x + dg_enc_pcmp
    dg_y = pgr_out_y + dg_enc_pcmp

    g_top_y = gr_in_y - ply2gr
    g_cy = snap5(g_top_y - metal_w // 2)
    s_cx = drain_half + cmp2cmp + mvpsd_ov_cmp + l_nm + cont2ply + cont_size // 2
    gr_cx_r = snap5((gr_in_x + gr_out_x) // 2)
    gr_cy_t = snap5((gr_in_y + gr_out_y) // 2)
    pgr_cx = snap5((pgr_in_x + pgr_out_x) // 2)
    pgr_cy = snap5((pgr_in_y + pgr_out_y) // 2)

    pins = {
        "D": (0, -600),
        "G": (0, g_cy),
        "S": (s_cx, 400),
        "B": (-gr_cx_r, -gr_cy_t),
        "PSUB": (-pgr_cx, -pgr_cy),
    }
    bbox = (-dg_x, -dg_y, dg_x, dg_y)

    existing = ly.cell(cname)
    if existing is not None:
        return existing, pins, bbox

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    p.box(L_DNWELL, -dnw_x, -dnw_y, dnw_x, dnw_y)
    p.box(L_NWELL, -dnw_x, -dnw_y, dnw_x, dnw_y)
    p.box(L_DUALGATE, -dg_x, -dg_y, dg_x, dg_y)
    p.box(L_LDMOS_XTOR, -dg_x, -dg_y, dg_x, dg_y)

    p.box(L_COMP, -drain_half, -wh, drain_half, wh)
    mvpsd_x = drain_half + cmp2cmp + mvpsd_ov_cmp
    p.box(L_MVPSD, -mvpsd_x, -wh - mvpsd_ext_cmp, mvpsd_x, wh + mvpsd_ext_cmp)

    src_in_x = drain_half + cmp2cmp
    src_out_x = drain_half + cmp2cmp + mvpsd_ov_cmp + l_nm + cont2ply + cont_size + cmp2cont
    p.box(L_COMP, src_in_x, -wh, src_out_x, wh)
    p.box(L_COMP, -src_out_x, -wh, -src_in_x, wh)
    pp_x = src_out_x + pp_enc_cmp
    p.box(L_PPLUS, -pp_x, -wh - np_enc_gate, pp_x, wh + np_enc_gate)

    g_in_x = drain_half + drain2ply
    g_out_x = drain_half + cmp2cmp + mvpsd_ov_cmp + l_nm
    g_bot_y = -wh - ply_ext_cmp
    p.box(L_POLY2, g_in_x, g_bot_y, g_out_x, g_top_y)
    p.box(L_POLY2, -g_out_x, g_bot_y, -g_in_x, g_top_y)
    p.contacts_row(g_in_x + 70, g_out_x - 70, g_cy)
    p.contacts_row(-g_out_x + 70, -g_in_x - 70, g_cy)
    p.box(L_M1, -g_out_x, g_top_y - metal_w, g_out_x, g_top_y)

    p.contacts_col(0, -wh + 70, wh - 70)
    p.box(L_M1, -(metal_w // 2 + 70), -wh, metal_w // 2 + 70, wh)

    p.contacts_col(s_cx, -wh + 70, wh - 70)
    p.contacts_col(-s_cx, -wh + 70, wh - 70)
    p.box(L_M1, src_out_x - metal_w, -wh, src_out_x, wh)
    p.box(L_M1, -src_out_x, -wh, -src_out_x + metal_w, wh)

    p.via_stack(-s_cx, 400, 34, 36, pad=520)
    p.via_stack(s_cx, 400, 34, 36, pad=520)
    p.box(L_M2, -s_cx - 260, 180, s_cx + 260, 620)
    p.via_stack(s_cx, 400, 36, 42, pad=560)
    p.via_stack(0, -600, 34, 42, pad=560)
    p.via_stack(0, g_cy, 34, 42, pad=560)

    # Inner NCOMP body guard ring inside DNWELL
    outer_n = db.Region(db.Box(-gr_out_x, -gr_out_y, gr_out_x, gr_out_y))
    inner_n = db.Region(db.Box(-gr_in_x, -gr_in_y, gr_in_x, gr_in_y))
    p.region(L_COMP, outer_n - inner_n)
    outer_np = db.Region(db.Box(-gr_out_x - np_enc_cmp, -gr_out_y - np_enc_cmp, gr_out_x + np_enc_cmp, gr_out_y + np_enc_cmp))
    inner_np = db.Region(db.Box(-gr_in_x + np_enc_cmp, -gr_in_y + np_enc_cmp, gr_in_x - np_enc_cmp, gr_in_y - np_enc_cmp))
    p.region(L_NPLUS, outer_np - inner_np)
    p.region(L_M1, outer_n - inner_n)
    p.contacts_col(gr_cx_r, -gr_in_y + 100, gr_in_y - 100)
    p.contacts_col(-gr_cx_r, -gr_in_y + 100, gr_in_y - 100)
    p.contacts_row(-gr_in_x + 100, gr_in_x - 100, gr_cy_t)
    p.contacts_row(-gr_in_x + 100, gr_in_x - 100, -gr_cy_t)
    p.via_stack(-gr_cx_r, -gr_cy_t, 34, 42, pad=560)

    # Outer PCOMP substrate guard ring surrounding DNWELL (DN.3!)
    outer_p = db.Region(db.Box(-pgr_out_x, -pgr_out_y, pgr_out_x, pgr_out_y))
    inner_p = db.Region(db.Box(-pgr_in_x, -pgr_in_y, pgr_in_x, pgr_in_y))
    p.region(L_COMP, outer_p - inner_p)
    outer_pp = db.Region(db.Box(-pgr_out_x - pp_enc_cmp, -pgr_out_y - pp_enc_cmp, pgr_out_x + pp_enc_cmp, pgr_out_y + pp_enc_cmp))
    inner_pp = db.Region(db.Box(-pgr_in_x + pp_enc_cmp, -pgr_in_y + pp_enc_cmp, pgr_in_x - pp_enc_cmp, pgr_in_y - pp_enc_cmp))
    p.region(L_PPLUS, outer_pp - inner_pp)
    p.region(L_M1, outer_p - inner_p)
    p.contacts_col(pgr_cx, -pgr_in_y + 100, pgr_in_y - 100)
    p.contacts_col(-pgr_cx, -pgr_in_y + 100, pgr_in_y - 100)
    p.contacts_row(-pgr_in_x + 100, pgr_in_x - 100, pgr_cy)
    p.contacts_row(-pgr_in_x + 100, pgr_in_x - 100, -pgr_cy)
    p.via_stack(-pgr_cx, -pgr_cy, 34, 42, pad=560)

    return c, pins, bbox


# ---------------------------------------------------------------------------
# Unified Multi-Finger MOSFET Drawer (`03v3`, `06v0`, `06v0_nvt`, `10v0_asym`)
# ---------------------------------------------------------------------------


def draw_mos_array(
    ly: db.Layout,
    cell: db.Cell,
    ox: int,
    oy: int,
    model: str,
    wf_nm: int,
    l_nm: int,
    nf: int,
    *,
    sd_w: int = 560,
    double_sided_gate: bool = False,
) -> dict[str, object]:
    """Draw an `nf`-finger MOSFET of `model` at `(ox, oy)` (bottom-left of active COMP)
    and return Metal3 terminal coordinates `{'D', 'G', 'S', 'B', 'PSUB', 'bbox'}`."""
    p = Pen(ly, cell)

    if model in ("nfet_10v0_asym", "pfet_10v0_asym"):
        if nf % 2 != 0:
            raise ValueError(f"{model} requires even finger count, got {nf}")
        n_pairs = nf // 2
        if model == "nfet_10v0_asym":
            u_cell, u_pins, u_box = get_or_build_ldnmos_pair_cell(ly, wf_nm, l_nm)
        else:
            u_cell, u_pins, u_box = get_or_build_ldpmos_pair_cell(ly, wf_nm, l_nm)
        ux0, uy0, ux1, uy1 = u_box
        uw = ux1 - ux0
        uh = uy1 - uy0
        pair_pitch = snap5(uw + 1_200)
        base_cx = snap5(ox - ux0)
        base_cy = snap5(oy - uy0)

        d_xs, g_xs, s_xs, b_xs, psub_xs = [], [], [], [], []
        for idx in range(n_pairs):
            pcx = base_cx + idx * pair_pitch
            cell.insert(db.CellInstArray(u_cell.cell_index(), db.Trans(pcx, base_cy)))
            d_xs.append(pcx + u_pins["D"][0])
            g_xs.append(pcx + u_pins["G"][0])
            s_xs.append(pcx + u_pins["S"][0])
            b_xs.append(pcx + u_pins["B"][0])
            if "PSUB" in u_pins:
                psub_xs.append(pcx + u_pins["PSUB"][0])

        dy = base_cy + u_pins["D"][1]
        gy = base_cy + u_pins["G"][1]
        sy = base_cy + u_pins["S"][1]
        by = base_cy + u_pins["B"][1]
        if n_pairs > 1:
            p.route(L_M3, [(min(d_xs), dy), (max(d_xs), dy)], 500)
            p.route(L_M3, [(min(g_xs), gy), (max(g_xs), gy)], 500)
            p.route(L_M3, [(min(s_xs), sy), (max(s_xs), sy)], 500)
            p.route(L_M3, [(min(b_xs), by), (max(b_xs), by)], 500)
            if psub_xs:
                py = base_cy + u_pins["PSUB"][1]
                p.route(L_M3, [(min(psub_xs), py), (max(psub_xs), py)], 500)

        psub_pin = (psub_xs[0], base_cy + u_pins["PSUB"][1]) if psub_xs else None
        total_x1 = base_cx + (n_pairs - 1) * pair_pitch + ux1
        return {
            "D": (d_xs[0], dy),
            "G": (g_xs[0], gy),
            "S": (s_xs[-1], sy),
            "B": (b_xs[0], by),
            "PSUB": psub_pin,
            "bbox": (ox, oy, total_x1, oy + uh),
        }

    is_pmos = model.startswith("pfet")
    is_thick = "06v0" in model
    is_nvt = model == "nfet_06v0_nvt"
    imp = L_PPLUS if is_pmos else L_NPLUS
    tap_imp = L_NPLUS if is_pmos else L_PPLUS

    pitch = sd_w + l_nm
    comp_w = nf * pitch + sd_w
    cx0, cy0 = snap5(ox), snap5(oy)
    cx1, cy1 = cx0 + comp_w, cy0 + wf_nm

    p.box(L_COMP, cx0, cy0, cx1, cy1)

    if is_nvt:
        nat_x0, nat_y0 = cx0 - 2_200, cy0 - 2_200
        nat_x1, nat_y1 = cx1 + 2_200, cy1 + 2_200
        p.box(L_NAT, nat_x0, nat_y0, nat_x1, nat_y1)
        p.box(L_DUALGATE, nat_x0 - 1_000, nat_y0 - 3_400, nat_x1 + 1_000, nat_y1 + 1_000)
        p.box(L_NPLUS, cx0 - 300, cy0 - 300, cx1 + 300, cy1 + 1_100)

        gate_y0, gate_y1 = cy1 + 260, cy1 + 860
        g_cy = snap5((gate_y0 + gate_y1) // 2)
        for f in range(nf):
            gx0 = cx0 + sd_w + f * pitch
            gx1 = gx0 + l_nm
            p.box(L_POLY2, gx0, cy0 - 400, gx1, gate_y1)
            p.contacts_row(gx0 + 180, gx1 - 180, g_cy)
        tx0, tx1 = cx0 + sd_w, cx0 + sd_w + (nf - 1) * pitch + l_nm
        g_pin_x = snap5(cx0 + 100)
        p.box(L_M1, g_pin_x - 310, gate_y0, tx1, gate_y1)
        p.via_stack(g_pin_x, g_cy, 34, 42)

        s_bus_y = nat_y0 - 700
        d_bus_y = gate_y1 + 1_300
        tap_y0, tap_y1 = nat_y0 - 2_400, nat_y0 - 1_800
    elif double_sided_gate:
        if wf_nm < 4_000:
            raise ValueError(f"double_sided_gate requires wf_nm >= 4000, got {wf_nm}")
        gate_y0, gate_y1 = cy1 + 360, cy1 + 960
        gate_bot_y0, gate_bot_y1 = cy0 - 960, cy0 - 360
        g_cy = snap5((gate_y0 + gate_y1) // 2)
        g_bot_cy = snap5((gate_bot_y0 + gate_bot_y1) // 2)
        p.box(imp, cx0 - 260, gate_bot_y0 - 260, cx1 + 260, gate_y1 + 260)
        for f in range(nf):
            gx0 = cx0 + sd_w + f * pitch
            p.box(L_POLY2, gx0, gate_bot_y0, gx0 + l_nm, gate_y1)
        tx0, tx1 = cx0 + sd_w, cx0 + sd_w + (nf - 1) * pitch + l_nm
        p.box(L_POLY2, tx0, gate_y0, tx1, gate_y1)
        p.box(L_POLY2, tx0, gate_bot_y0, tx1, gate_bot_y1)
        p.contacts_row(tx0 + 140, tx1 - 140, g_cy)
        p.contacts_row(tx0 + 140, tx1 - 140, g_bot_cy)
        g_pin_x = snap5(cx0 - 650)
        g_ring_r = snap5(cx1 + 650)
        p.box(L_M1, g_pin_x - 250, gate_y0, g_ring_r + 250, gate_y1)
        p.box(L_M1, g_pin_x - 250, gate_bot_y0, g_ring_r + 250, gate_bot_y1)
        p.box(L_M1, g_pin_x - 250, gate_bot_y0, g_pin_x + 250, gate_y1)
        p.box(L_M1, g_ring_r - 250, gate_bot_y0, g_ring_r + 250, gate_y1)
        p.via_stack(g_pin_x, g_cy, 34, 42)

        s_bus_y = gate_bot_y0 - 1_200
        d_bus_y = gate_y1 + 1_300
        tap_y0, tap_y1 = s_bus_y - 1_700, s_bus_y - 1_100
    else:
        poly_ext = 360 if is_thick else 280
        gate_y0, gate_y1 = cy1 + 360, cy1 + 960
        g_cy = snap5((gate_y0 + gate_y1) // 2)
        p.box(imp, cx0 - 260, cy0 - 320, cx1 + 260, gate_y1 + 260)
        for f in range(nf):
            gx0 = cx0 + sd_w + f * pitch
            p.box(L_POLY2, gx0, cy0 - poly_ext, gx0 + l_nm, gate_y1)
        tx0, tx1 = cx0 + sd_w, cx0 + sd_w + (nf - 1) * pitch + l_nm
        p.box(L_POLY2, tx0, gate_y0, tx1, gate_y1)
        p.contacts_row(tx0 + 140, tx1 - 140, g_cy)
        g_pin_x = snap5(cx0 + 100)
        p.box(L_M1, g_pin_x - 310, gate_y0, tx1 + 60, gate_y1)
        p.via_stack(g_pin_x, g_cy, 34, 42)

        s_bus_y = cy0 - 800
        d_bus_y = gate_y1 + 1_300
        tap_y0, tap_y1 = cy0 - 2_400, cy0 - 1_800

        if is_pmos:
            nw_margin = 1_100 if is_thick else 800
            p.box(L_NWELL, cx0 - nw_margin, tap_y0 - nw_margin, cx1 + nw_margin, d_bus_y + nw_margin)
        if is_thick:
            dg_margin = 1_600
            p.box(L_DUALGATE, cx0 - dg_margin, tap_y0 - dg_margin, cx1 + dg_margin, d_bus_y + dg_margin)

    s_xs, d_xs = [], []
    mid_y = snap5((cy0 + cy1) // 2)
    if double_sided_gate and not is_nvt:
        s_via_y = snap5(cy0 + 1_100)
        d_via_y = snap5(cy1 - 1_100)
        for k in range(nf + 1):
            scx = snap5(cx0 + k * pitch + sd_w // 2)
            p.contacts_col(scx, cy0 + 160, cy1 - 160)
            p.box(L_M1, scx - 190, cy0 + 100, scx + 190, cy1 - 100)
            if k % 2 == 0:
                s_xs.append(scx)
                p.via_stack(scx, s_via_y, 34, 36, pad=500)
                p.box(L_M2, scx - 210, s_bus_y - 250, scx + 210, s_via_y + 250)
            else:
                d_xs.append(scx)
                p.via_stack(scx, d_via_y, 34, 36, pad=500)
                p.box(L_M2, scx - 210, d_via_y - 250, scx + 210, d_bus_y + 250)
        s_cx = snap5(cx0 - 1_900)
        p.box(L_M2, min(s_cx, min(s_xs)) - 250, s_bus_y - 250, max(s_xs) + 250, s_bus_y + 250)
        p.via_stack(s_cx, s_bus_y, 36, 42)
    else:
        for k in range(nf + 1):
            scx = snap5(cx0 + k * pitch + sd_w // 2)
            p.contacts_col(scx, cy0 + 160, cy1 - 160)
            if k % 2 == 0:
                s_xs.append(scx)
                p.box(L_M1, scx - 190, s_bus_y - 250, scx + 190, cy1 - 100)
            else:
                d_xs.append(scx)
                p.box(L_M1, scx - 190, cy0 + 100, scx + 190, cy1 - 100)
                p.via_stack(scx, mid_y, 34, 36, pad=500)
                p.box(L_M2, scx - 210, mid_y - 250, scx + 210, d_bus_y + 250)

        p.box(L_M1, min(s_xs) - 250, s_bus_y - 250, max(s_xs) + 250, s_bus_y + 250)
        s_cx = snap5(cx0 - 1_200)
        p.route(L_M1, [(s_cx, s_bus_y), (s_xs[0], s_bus_y)], 500)
        p.via_stack(s_cx, s_bus_y, 34, 42)

    d_cx = snap5(max(d_xs[-1], g_pin_x + 1_500))
    p.box(L_M2, min(d_xs) - 250, d_bus_y - 250, max(max(d_xs), d_cx) + 250, d_bus_y + 250)
    p.via_stack(d_cx, d_bus_y, 36, 42)

    # Full-width well / substrate tap strip extending to b_cx >= d_cx + 1_500
    b_cx = snap5(max(cx1 + (900 if double_sided_gate else 0), d_cx + 1_500))
    x_enc_lo = min(cx0, s_cx - 300) if double_sided_gate else cx0
    p.box(L_COMP, cx0, tap_y0, b_cx + 300, tap_y1)
    p.box(tap_imp, cx0 - 220, tap_y0 - 220, b_cx + 520, tap_y1 + 220)
    if is_pmos and not is_nvt:
        nw_margin = 1_100 if is_thick else 800
        p.box(L_NWELL, x_enc_lo - nw_margin, tap_y0 - nw_margin, b_cx + 300 + nw_margin, d_bus_y + nw_margin)
    if is_thick and not is_nvt:
        dg_margin = 1_600
        p.box(L_DUALGATE, x_enc_lo - dg_margin, tap_y0 - dg_margin, b_cx + 300 + dg_margin, d_bus_y + dg_margin)
    b_cy = snap5((tap_y0 + tap_y1) // 2)
    p.contacts_row(cx0 + 200, b_cx + 100, b_cy)
    p.box(L_M1, cx0, tap_y0, b_cx + 300, tap_y1)
    p.via_stack(b_cx, b_cy, 34, 42)

    bx0 = x_enc_lo - (3_200 if is_nvt else (1_600 if is_thick else 1_000))
    by0 = tap_y0 - (1_600 if is_thick else 1_000)
    bx1 = b_cx + 300 + (3_200 if is_nvt else (1_600 if is_thick else 1_000))
    by1 = d_bus_y + (1_600 if is_thick else 1_000)
    return {
        "D": (d_cx, d_bus_y),
        "G": (g_pin_x, g_cy),
        "S": (s_cx, s_bus_y),
        "B": (b_cx, b_cy),
        "PSUB": None,
        "bbox": (bx0, by0, bx1, by1),
    }


def mos_spice_cards(
    prefix: str,
    d: str,
    g: str,
    s: str,
    b: str,
    model: str,
    wf_nm: int,
    l_nm: int,
    nf: int,
) -> list[str]:
    """Emit `nf` individual finger X-cards matching `combine_devices=False` LVS."""
    w_s = spice_u(wf_nm)
    l_s = spice_u(l_nm)
    return [f"X{prefix}_f{i} {d} {g} {s} {b} {model} w={w_s} l={l_s}" for i in range(nf)]


# ---------------------------------------------------------------------------
# Option-B MIM Unit & Hierarchical Decoupling Bank (`MIMTM.8b` & `MSLOT5.1` safe)
# ---------------------------------------------------------------------------


def draw_option_b_mim(
    p: Pen,
    x0: int,
    y0: int,
    w_nm: int,
    l_nm: int,
    *,
    add_top_m3_tab: bool = True,
) -> dict[str, tuple[int, int]]:
    """Draw Option-B 2.0 fF/um^2 MIM (`w_nm <= 25_000`, `l_nm <= 25_000` so Metal5 < 30 um).
    When `add_top_m3_tab=True`, extends a Metal5 tab north outside `CAP_MK`/`Metal4` bottom plate
    and drops down to `Metal3` (`top_m3`) so top and bottom plates are never shorted!
    """
    m4_enc = 800
    p.box(L_M4, x0 - m4_enc, y0 - m4_enc, x0 + w_nm + m4_enc, y0 + l_nm + m4_enc)
    p.box(L_FUSETOP, x0, y0, x0 + w_nm, y0 + l_nm)
    p.box(L_M5, x0, y0, x0 + w_nm, y0 + l_nm)
    p.box(L_CAP_MK, x0 - m4_enc, y0 - m4_enc, x0 + w_nm + m4_enc, y0 + l_nm + m4_enc)
    p.box(L_MIM_L_MK, x0, y0, x0 + 100, y0 + l_nm)

    margin = 1_000
    pitch = 1_500
    nx = max(2, (w_nm - 2 * margin) // pitch + 1)
    ny = max(2, (l_nm - 2 * margin) // pitch + 1)
    sx = snap5((w_nm - (nx - 1) * pitch) // 2)
    sy = snap5((l_nm - (ny - 1) * pitch) // 2)
    for ix in range(nx):
        for iy in range(ny):
            p.square(L_VIA4, x0 + sx + ix * pitch, y0 + sy + iy * pitch, 260)

    top_x = snap5(x0 + w_nm // 2 - 900)
    top_y = y0 + l_nm - 500
    bot_x = snap5(x0 + w_nm // 2 + 900)
    bot_y = y0 - m4_enc - 1_100
    p.box(L_M4, bot_x - 600, bot_y - 500, bot_x + 600, y0 - m4_enc + 200)
    p.via_stack(bot_x, bot_y, 42, 46, pad=900)

    top_m3 = (top_x, y0 + l_nm + m4_enc + 2_400)
    if add_top_m3_tab:
        p.box(L_M5, top_x - 600, y0 + l_nm - 400, top_x + 600, top_m3[1] + 600)
        p.via_stack(top_m3[0], top_m3[1], 42, 81, pad=900)
    return {"top_m5": (top_x, top_y), "top_m3": top_m3, "bot_m3": (bot_x, bot_y)}


def draw_ant_diode_m3(
    p: Pen,
    ox: int,
    oy: int,
    tag: str,
    sig_net: str,
    vss_net: str = "vss",
) -> tuple[tuple[int, int], tuple[int, int], str]:
    """Draw a compact `2 x 2 um` (`A = 4p, P = 8u`) `diode_nd2ps_06v0` reverse-biased `n+/p-sub`
    antenna protection clamp promoted directly `Contact -> Metal1 -> Via1 -> Metal2 -> Via2 -> Metal3`
    (zero `Metal4` hop so `Metal3` trunks have `4.0 um^2` active diode area at the `Metal3` etch step).
    Returns `(sig_m3_pt, vss_m3_pt, spice_card)`.
    """
    p.box(L_COMP, ox, oy, ox + 2_000, oy + 2_000)
    p.box(L_NPLUS, ox - 260, oy - 260, ox + 2_260, oy + 2_260)
    p.box(L_DIODE_MK, ox, oy, ox + 2_000, oy + 2_000)
    for dx in (650, 1_350):
        for dy in (650, 1_350):
            p.square(L_CONTACT, ox + dx, oy + dy, 220)
    p.box(L_M1, ox + 200, oy + 200, ox + 1_800, oy + 1_800)
    sig_pt = (ox + 1_000, oy + 1_000)
    p.via_stack(sig_pt[0], sig_pt[1], 34, 42, pad=620)

    p.box(L_COMP, ox, oy - 2_000, ox + 2_000, oy - 1_200)
    p.box(L_PPLUS, ox - 260, oy - 2_260, ox + 2_260, oy - 940)
    for dx in (650, 1_350):
        p.square(L_CONTACT, ox + dx, oy - 1_600, 220)
    p.box(L_M1, ox + 100, oy - 2_000, ox + 1_900, oy - 1_200)
    vss_pt = (ox + 1_000, oy - 1_600)
    p.via_stack(vss_pt[0], vss_pt[1], 34, 42, pad=620)

    p.box(L_DUALGATE, ox - 800, oy - 2_800, ox + 2_800, oy + 2_800)
    return sig_pt, vss_pt, f"Dant_{tag} {vss_net} {sig_net} diode_nd2ps_06v0 A=4p P=8u"



def build_mim_decap_bank_cell(
    ly: db.Layout,
    name: str,
    cols: int,
    rows: int,
    unit_nm: int = 25_000,
) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Hierarchical `cols x rows` Option-B MIM decoupling bank using `db.CellInstArray`.
    Each unit has isolated `Metal4` bottom plate (`625 um^2 <= 10,000 um^2` `MIMTM.8b`/`MIMTM.11`)
    and `25 um < 30 um` `Metal5` top plate (`MSLOT5.1` clean!).
      - `8 x 8` (`64` units) = `80.0 pF` (`RF-V` `V_ctrl` decap)
      - `20 x 10` (`200` units) = `250.0 pF` (`RF-S` `V_b` decap)
    """
    unit_name = f"unit_mim_decap_{unit_nm // 1000}u"
    pitch_x = unit_nm + 4_000  # 29.0 um
    pitch_y = unit_nm + 5_000  # 30.0 um

    u_cell = ly.cell(unit_name)
    if u_cell is None:
        u_cell = ly.create_cell(unit_name)
        up = Pen(ly, u_cell)
        taps = draw_option_b_mim(up, 2_000, 3_000, unit_nm, unit_nm, add_top_m3_tab=False)
        # Continuous horizontal Metal5 strap (`w = 1.6 um`) across [0 .. pitch_x] tying top plates in each row
        ty = taps["top_m5"][1]
        up.box(L_M5, 0, ty - 800, pitch_x, ty + 800)
        # Continuous horizontal Metal3 strap (`w = 1.6 um`) across [0 .. pitch_x] tying isolated M4 bottom plates to VSS
        by = taps["bot_m3"][1]
        up.box(L_M3, 0, by - 800, pitch_x, by + 800)

    bank = ly.create_cell(name)
    bp = Pen(ly, bank)
    arr_x0 = 4_000
    bank.insert(
        db.CellInstArray(
            u_cell.cell_index(),
            db.Trans(arr_x0, 2_000),
            db.Vector(pitch_x, 0),
            db.Vector(0, pitch_y),
            cols,
            rows,
        )
    )
    # Left vertical Metal5 spine tying all `rows` top-plate rows -> promote down to Metal3 pin `bias_node` (>= 3.5 um from MIM M4!)
    top_x_spine = 1_200
    row0_ty = 2_000 + 3_000 + unit_nm - 500
    rowN_ty = row0_ty + (rows - 1) * pitch_y
    for r in range(rows):
        ry = row0_ty + r * pitch_y
        bp.box(L_M5, top_x_spine - 800, ry - 800, arr_x0 + 200, ry + 800)
    bp.box(L_M5, top_x_spine - 800, row0_ty - 800, top_x_spine + 800, rowN_ty + 800)
    bp.via_stack(top_x_spine, row0_ty, 42, 81, pad=1_400)

    # Right vertical Metal3 spine tying all `rows` bottom-plate rows -> `vss`
    bot_x_spine = arr_x0 + cols * pitch_x + 1_200
    row0_by = 2_000 + 3_000 - 800 - 1_100
    rowN_by = row0_by + (rows - 1) * pitch_y
    for r in range(rows):
        ry = row0_by + r * pitch_y
        bp.box(L_M3, arr_x0 + cols * pitch_x - 200, ry - 800, bot_x_spine + 800, ry + 800)
    bp.box(L_M3, bot_x_spine - 800, row0_by - 800, bot_x_spine + 800, rowN_by + 800)

    u_str = spice_u(unit_nm)
    n_total = cols * rows
    spice = [
        f".subckt {name} bias_node vss",
        *[
            f"Xcdec_{i} bias_node vss cap_mim_2f0_m4m5_noshield c_width={u_str} c_length={u_str}"
            for i in range(n_total)
        ],
        ".ends",
    ]
    pins = {
        "bias_node": (top_x_spine, row0_ty),
        "vss": (bot_x_spine, row0_by),
        "size_nm": (bot_x_spine + 2_000, 2_000 + rows * pitch_y + 2_000),
    }
    return bank, pins, spice


# ---------------------------------------------------------------------------
# Multi-Finger MOS Capacitors & Accumulation Varactors (`RF-S`, `RF-V`, `DEF-GO`)
# ---------------------------------------------------------------------------


def draw_moscap_array(
    ly: db.Layout,
    cell: db.Cell,
    ox: int,
    oy: int,
    kind: str,
    finger_w: int,
    finger_l: int,
    nf: int,
) -> dict[str, object]:
    """Draw multi-finger MOSCAP / varactor (`finger_l >= 1000` for `DF.1c`), Foundry `gf180mcu.lvs` + `klt lvs` clean."""
    p = Pen(ly, cell)
    is_thick = "06v0" in kind
    is_pmos_b = kind == "cap_pmos_03v3_b"
    is_pmos_nw = kind in ("cap_pmos_03v3", "cap_pmos_06v0")
    is_nmos_pw = kind in ("cap_nmos_03v3", "cap_nmos_06v0")
    in_nwell = kind in ("cap_nmos_03v3_b", "cap_nmos_06v0_b")
    implant = L_PPLUS if (is_pmos_b or is_pmos_nw) else L_NPLUS

    sd_w = 560
    pitch = sd_w + finger_l
    comp_w = nf * pitch + sd_w
    cx0, cy0 = snap5(ox), snap5(oy)
    cx1, cy1 = cx0 + comp_w, cy0 + finger_w
    gt_y0, gt_y1 = cy1 + 500, cy1 + 1_100

    vdd_pin = None
    vss_pin = None
    if is_pmos_b:
        lvp_x0, lvp_y0 = cx0 - 1_600, cy0 - 2_400
        lvp_x1, lvp_y1 = cx1 + 1_600, cy1 + 2_400
        p.box(L_LVPWELL, lvp_x0, lvp_y0, lvp_x1, lvp_y1)
        dnw_x0, dnw_y0 = lvp_x0 - 3_400, lvp_y0 - 3_400
        dnw_x1, dnw_y1 = lvp_x1 + 3_400, lvp_y1 + 3_400
        p.box(L_DNWELL, dnw_x0, dnw_y0, dnw_x1, dnw_y1)
        nw_out = db.Region(db.Box(dnw_x0 + 600, dnw_y0 + 600, dnw_x1 - 600, dnw_y1 - 600))
        nw_in = db.Region(db.Box(lvp_x0 - 400, lvp_y0 - 400, lvp_x1 + 400, lvp_y1 + 400))
        p.region(L_NWELL, nw_out - nw_in)
        nt_x0, nt_y0 = dnw_x0 + 1_200, dnw_y0 + 1_200
        nt_x1, nt_y1 = dnw_x0 + 1_800, dnw_y1 - 1_200
        p.box(L_COMP, nt_x0, nt_y0, nt_x1, nt_y1)
        p.box(L_NPLUS, nt_x0 - 200, nt_y0 - 200, nt_x1 + 200, nt_y1 + 200)
        p.contacts_col((nt_x0 + nt_x1) // 2, nt_y0 + 200, nt_y1 - 200)
        p.box(L_M1, nt_x0, nt_y0, nt_x1, nt_y1)
        vdd_pin = (snap5((nt_x0 + nt_x1) // 2), snap5((nt_y0 + nt_y1) // 2 + 2_000))
        p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42)

        gr_in = db.Region(db.Box(dnw_x0 - 2_800, dnw_y0 - 2_800, dnw_x1 + 2_800, dnw_y1 + 2_800))
        gr_out = db.Region(db.Box(dnw_x0 - 3_400, dnw_y0 - 3_400, dnw_x1 + 3_400, dnw_y1 + 3_400))
        p.region(L_COMP, gr_out - gr_in)
        pp_in = db.Region(db.Box(dnw_x0 - 2_600, dnw_y0 - 2_600, dnw_x1 + 2_600, dnw_y1 + 2_600))
        pp_out = db.Region(db.Box(dnw_x0 - 3_600, dnw_y0 - 3_600, dnw_x1 + 3_600, dnw_y1 + 3_600))
        p.region(L_PPLUS, pp_out - pp_in)
        p.region(L_M1, gr_out - gr_in)
        gr_x = dnw_x0 - 3_100
        p.contacts_col(gr_x, dnw_y0 - 2_600, dnw_y1 + 2_600)
        vss_pin = (gr_x, snap5((dnw_y0 + dnw_y1) // 2))
        p.via_stack(vss_pin[0], vss_pin[1], 34, 42)

    if is_nmos_pw:
        # Foundry `gf180mcu.lvs` (`moscap_extraction.lvs`) requires `LVPWELL (204/0)` as `'P2' => lvpwell_con`.
        p.box(L_LVPWELL, cx0 - 1_000, cy0 - 4_000, cx1 + 1_000, gt_y1 + 800)
    if in_nwell:
        p.box(L_NWELL, cx0 - 1_400, cy0 - 1_800, cx1 + 1_400, cy1 + 2_200)
    if is_pmos_nw:
        nt_y0, nt_y1 = cy0 - 2_800, cy0 - 2_200
        p.box(L_NWELL, cx0 - 1_200, nt_y0 - 1_200, cx1 + 1_200, gt_y1 + 1_200)
        p.box(L_COMP, cx0, nt_y0, cx1, nt_y1)
        p.box(L_NPLUS, cx0 - 260, nt_y0 - 260, cx1 + 260, nt_y1 + 260)
        p.contacts_row(cx0 + 200, cx1 - 200, snap5((nt_y0 + nt_y1) // 2))
        p.box(L_M1, cx0, nt_y0, cx1, nt_y1)
        vdd_pin = (snap5(cx0 + 200), snap5((nt_y0 + nt_y1) // 2))
        p.via_stack(vdd_pin[0], vdd_pin[1], 34, 42)
    if is_thick:
        dg_y0 = cy0 - 6_800 if is_pmos_nw else cy0 - 4_200
        p.box(L_DUALGATE, cx0 - 2_000, dg_y0, cx1 + 2_000, gt_y1 + 1_600)

    p.box(L_COMP, cx0, cy0, cx1, cy1)
    imp_y0 = cy0 - 650 if is_pmos_nw else cy0 - 800
    imp_y1 = gt_y1 + 260 if is_pmos_nw else cy1 + 800
    p.box(implant, cx0 - 300, imp_y0, cx1 + 300, imp_y1)
    p.box(L_MOS_CAP_MK, cx0 - 400, cy0 - 900, cx1 + 400, cy1 + 900)

    for f in range(nf):
        gx0 = cx0 + sd_w + f * pitch
        p.box(L_POLY2, gx0, cy0 - 400, gx0 + finger_l, gt_y1)
    tx0 = cx0 + sd_w
    tx1 = cx0 + sd_w + (nf - 1) * pitch + finger_l
    p.box(L_POLY2, tx0, gt_y0, tx1, gt_y1)
    g_cy = snap5((gt_y0 + gt_y1) // 2)
    p.contacts_row(tx0 + 150, tx1 - 150, g_cy)
    p.box(L_M1, tx0, gt_y0, tx1, gt_y1)
    a_cx = snap5(cx0 + 1_600)
    p.via_stack(a_cx, g_cy, 34, 42)

    # Strap S/D fingers on south bar
    b_y = cy0 - 700
    for k in range(nf + 1):
        sx = snap5(cx0 + k * pitch + sd_w // 2)
        p.contacts_col(sx, cy0 + 180, cy1 - 180)
        p.box(L_M1, sx - 190, b_y - 250, sx + 190, cy1 - 120)
    p.box(L_M1, cx0, b_y - 250, cx1, b_y + 250)
    b_cx = snap5(cx0 + 3_400)
    p.via_stack(b_cx, b_y, 34, 42)

    if not is_pmos_b:
        pt_y0, pt_y1 = (cy0 - 6_200, cy0 - 5_600) if is_pmos_nw else (cy0 - 3_400, cy0 - 2_800)
        p.box(L_COMP, cx0, pt_y0, cx1, pt_y1)
        p.box(L_PPLUS, cx0 - 200, pt_y0 - 200, cx1 + 200, pt_y1 + 200)
        p.contacts_row(cx0 + 200, cx1 - 200, snap5((pt_y0 + pt_y1) // 2))
        p.box(L_M1, cx0, pt_y0, cx1, pt_y1)
        vss_pin = (snap5(cx0 + 200), snap5((pt_y0 + pt_y1) // 2))
        p.via_stack(vss_pin[0], vss_pin[1], 34, 42)

    return {"A": (a_cx, g_cy), "B": (b_cx, b_y), "VDD": vdd_pin, "VSS": vss_pin}


def moscap_spice_cards(
    prefix: str, a: str, b: str, kind: str, finger_w: int, finger_l: int, nf: int
) -> list[str]:
    w_s = spice_u(finger_w)
    l_s = spice_u(finger_l)
    return [
        f"X{prefix}_f{i} {a} {b} {kind} c_width={w_s} c_length={l_s}" for i in range(nf)
    ]


# ---------------------------------------------------------------------------
# Unsalicided Resistors (`RF-R`: `ppolyf_u`, `ppolyf_u_1k`, `npolyf_u`, `nplus_u`, `pplus_u`)
# ---------------------------------------------------------------------------


def draw_unsalicided_resistor(
    ly: db.Layout,
    cell: db.Cell,
    ox: int,
    oy: int,
    kind: str,
    w_nm: int,
    l_nm: int,
) -> dict[str, tuple[int, int] | None]:
    """Draw one of the 5 unsalicided resistors at `(ox, oy)` (`[ox..ox+l_nm] x [oy..oy+w_nm]`)."""
    p = Pen(ly, cell)
    x0, y0 = snap5(ox), snap5(oy)
    x1, y1 = x0 + l_nm, y0 + w_nm
    cy = snap5((y0 + y1) // 2)

    if kind in ("ppolyf_u", "npolyf_u"):
        imp = L_PPLUS if kind == "ppolyf_u" else L_NPLUS
        head_ext = 600
        p.box(L_POLY2, x0 - head_ext, y0, x1 + head_ext, y1)
        p.box(L_RES_MK, x0, y0, x1, y1)
        p.box(L_SAB, x0, y0 - 300, x1, y1 + 300)
        p.box(imp, x0 - head_ext - 320, y0 - 320, x1 + head_ext + 320, y1 + 320)
        ax, bx = x0 - 360, x1 + 360
        p.contacts_col(ax, y0 + 150, y1 - 150)
        p.contacts_col(bx, y0 + 150, y1 - 150)
        p.box(L_M1, ax - 200, y0, ax + 140, y1)
        p.box(L_M1, bx - 140, y0, bx + 200, y1)
        p.via_stack(ax, cy, 34, 42)
        p.via_stack(bx, cy, 34, 42)
        return {"A": (ax, cy), "B": (bx, cy), "WELL": None, "VSS": None}

    if kind == "ppolyf_u_1k":
        head_ext = 640
        p.box(L_POLY2, x0 - head_ext, y0, x1 + head_ext, y1)
        p.box(L_RES_MK, x0, y0, x1, y1)
        p.box(L_SAB, x0 - 100, y0 - 300, x1 + 100, y1 + 300)
        p.box(L_RESISTOR, x0 - head_ext - 420, y0 - 420, x1 + head_ext + 420, y1 + 420)
        p.box(L_PPLUS, x0 - head_ext - 220, y0 - 220, x0, y1 + 220)
        p.box(L_PPLUS, x1, y0 - 220, x1 + head_ext + 220, y1 + 220)
        ax, bx = x0 - 440, x1 + 440
        p.contacts_col(ax, y0 + 220, y1 - 220)
        p.contacts_col(bx, y0 + 220, y1 - 220)
        p.box(L_M1, ax - 200, y0, ax + 180, y1)
        p.box(L_M1, bx - 180, y0, bx + 200, y1)
        p.via_stack(ax, cy, 34, 42)
        p.via_stack(bx, cy, 34, 42)
        return {"A": (ax, cy), "B": (bx, cy), "WELL": None, "VSS": None}

    if kind in ("nplus_u", "pplus_u"):
        imp = L_NPLUS if kind == "nplus_u" else L_PPLUS
        head_ext = 540
        p.box(L_COMP, x0 - head_ext, y0, x1 + head_ext, y1)
        p.box(L_RES_MK, x0, y0, x1, y1)
        p.box(L_SAB, x0, y0 - 260, x1, y1 + 260)
        p.box(imp, x0 - head_ext - 200, y0 - 200, x1 + head_ext + 200, y1 + 200)
        ax, bx = x0 - 320, x1 + 320
        p.contacts_col(ax, y0 + 150, y1 - 150)
        p.contacts_col(bx, y0 + 150, y1 - 150)
        p.box(L_M1, ax - 200, y0, ax + 160, y1)
        p.box(L_M1, bx - 160, y0, bx + 200, y1)
        p.via_stack(ax, cy, 34, 42)
        p.via_stack(bx, cy, 34, 42)
        if kind == "nplus_u":
            pt_y0, pt_y1 = y0 - 3_600, y0 - 3_000
            p.box(L_COMP, x0, pt_y0, x1, pt_y1)
            p.box(L_PPLUS, x0 - 200, pt_y0 - 200, x1 + 200, pt_y1 + 200)
            p.contacts_row(x0 + 200, x1 - 200, snap5((pt_y0 + pt_y1) // 2))
            p.box(L_M1, x0, pt_y0, x1, pt_y1)
            vss_pin = (x0 + 1_500, snap5((pt_y0 + pt_y1) // 2))
            p.via_stack(vss_pin[0], vss_pin[1], 34, 42)
            return {"A": (ax, cy), "B": (bx, cy), "WELL": None, "VSS": vss_pin}

        nw_x0, nw_y0 = x0 - head_ext - 1_600, y0 - 1_600
        nw_x1, nw_y1 = x1 + head_ext + 1_600, y1 + 2_600
        p.box(L_NWELL, nw_x0, nw_y0, nw_x1, nw_y1)
        nt_y0, nt_y1 = y1 + 1_200, y1 + 1_800
        p.box(L_COMP, x0, nt_y0, x0 + 4_000, nt_y1)
        p.box(L_NPLUS, x0 - 200, nt_y0 - 200, x0 + 4_200, nt_y1 + 200)
        p.contacts_row(x0 + 200, x0 + 3_800, snap5((nt_y0 + nt_y1) // 2))
        p.box(L_M1, x0, nt_y0, x0 + 4_000, nt_y1)
        well_pin = (x0 + 2_000, snap5((nt_y0 + nt_y1) // 2))
        p.via_stack(well_pin[0], well_pin[1], 34, 42)
        # Adjacent local p+ sub tap outside Nwell
        pt_y0, pt_y1 = nw_y0 - 2_000, nw_y0 - 1_400
        p.box(L_COMP, x0, pt_y0, x0 + 4_000, pt_y1)
        p.box(L_PPLUS, x0 - 200, pt_y0 - 200, x0 + 4_200, pt_y1 + 200)
        p.contacts_row(x0 + 200, x0 + 3_800, snap5((pt_y0 + pt_y1) // 2))
        p.box(L_M1, x0, pt_y0, x0 + 4_000, pt_y1)
        vss_pin = (x0 + 2_000, snap5((pt_y0 + pt_y1) // 2))
        p.via_stack(vss_pin[0], vss_pin[1], 34, 42)
        return {"A": (ax, cy), "B": (bx, cy), "WELL": well_pin, "VSS": vss_pin}

    raise ValueError(f"Unknown resistor kind {kind}")


# ---------------------------------------------------------------------------
# Reusable Hierarchical 5-Stage TSPC `/32` Divider (`rf_div32_cell`) & CMOS Mux2
# ---------------------------------------------------------------------------


def build_div2_stage_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build 11-transistor Yuan-Svensson TSPC `/2` frequency divider stage (`rf_div2_stage`).

    Transistors (3.3 V thin-oxide, L=0.28u, Wn=2u, Wp=4u):
      Branch 1 (`s1`): Mp1(VDD, qb, p12), Mp2(p12, clk, s1), Mn1(s1, qb, VSS)
      Branch 2 (`s2`): Mp3(VDD, clk, s2), Mn2(s2, s1, n23), Mn3(n23, clk, VSS)
      Branch 3 (`qn`): Mp4(VDD, s2, qn), Mn4(qn, clk, n45), Mn5(n45, s1, VSS)
      Branch 4 (`qb`): Mp5(VDD, qn, qb), Mn6(qb, qn, VSS) -> feeds back `qb` and outputs `qb`!
    """
    cname = "rf_div2_stage"
    existing = ly.cell(cname)
    vss_y = 2_000
    vdd_y = 18_000
    w_cell = 46_000
    pins = {
        "clk": (1_200, 10_000),
        "q_out": (w_cell - 1_400, 10_000),
        "vdd": (1_200, vdd_y),
        "vss": (1_200, vss_y),
        "size_nm": (w_cell, 20_000),
    }
    spice = [
        f".subckt {cname} clk q_out vdd vss",
        "Xmp1 p12 q_out vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp2 s1 clk p12 vdd pfet_03v3 w=4u l=0.28u",
        "Xmn1 s1 q_out vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp3 s2 clk vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn2 s2 s1 n23 vss nfet_03v3 w=2u l=0.28u",
        "Xmn3 n23 clk vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp4 qn s2 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn4 qn clk n45 vss nfet_03v3 w=2u l=0.28u",
        "Xmn5 n45 s1 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp5 q_out qn vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn6 q_out qn vss vss nfet_03v3 w=2u l=0.28u",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)

    # Nwell across PMOS upper half [y = 10_600 .. 19_400]
    p.box(L_NWELL, 400, 10_600, w_cell - 400, 19_400)
    # VDD M1+M3 rail + N+ tap at y = 18_000; VSS M1+M3 rail + P+ tap at y = 2_000
    p.box(L_COMP, 1_000, 17_700, w_cell - 1_000, 18_300)
    p.box(L_NPLUS, 800, 17_500, w_cell - 800, 18_500)
    p.contacts_row(1_200, w_cell - 1_200, vdd_y, pitch=1_200)
    p.box(L_M1, 800, 17_550, w_cell - 800, 18_450)
    p.box(L_M3, 800, 17_550, w_cell - 800, 18_450)
    p.via_stack(1_200, vdd_y, 34, 42)
    p.via_stack(w_cell - 1_400, vdd_y, 34, 42)

    p.box(L_COMP, 1_000, 1_700, w_cell - 1_000, 2_300)
    p.box(L_PPLUS, 800, 1_500, w_cell - 800, 2_500)
    p.contacts_row(1_200, w_cell - 1_200, vss_y, pitch=1_200)
    p.box(L_M1, 800, 1_550, w_cell - 800, 2_450)
    p.box(L_M3, 800, 1_550, w_cell - 800, 2_450)
    p.via_stack(1_200, vss_y, 34, 42)
    p.via_stack(w_cell - 1_400, vss_y, 34, 42)

    # Helper to draw an isolated 1-finger or 2-finger series island at x_left
    # PMOS y=[12_400..16_400] (W=4u), NMOS y=[4_000..6_000] (W=2u)
    pm_y0, pm_y1 = 12_400, 16_400
    nm_y0, nm_y1 = 4_000, 6_000
    sd = 1_400
    gl = 280

    def pmos_1(xl: int) -> tuple[int, int, int]:
        p.box(L_COMP, xl, pm_y0, xl + 2 * sd + gl, pm_y1)
        p.box(L_PPLUS, xl - 200, pm_y0 - 240, xl + 2 * sd + gl + 200, pm_y1 + 240)
        gx = xl + sd
        p.box(L_POLY2, gx, pm_y0 - 1_100, gx + gl, pm_y1 + 300)
        sx, dx = xl + sd // 2, xl + sd + gl + sd // 2
        p.contacts_col(sx, pm_y0 + 200, pm_y1 - 200)
        p.contacts_col(dx, pm_y0 + 200, pm_y1 - 200)
        p.box(L_M1, sx - 180, pm_y0, sx + 180, pm_y1)
        p.box(L_M1, dx - 180, pm_y0, dx + 180, pm_y1)
        # Gate pad at pm_y0 - 800
        g_cx = gx + gl // 2
        p.box(L_POLY2, g_cx - 260, pm_y0 - 1_100, g_cx + 260, pm_y0 - 500)
        p.square(L_CONTACT, g_cx, pm_y0 - 800, 220)
        p.box(L_M1, g_cx - 240, pm_y0 - 1_040, g_cx + 240, pm_y0 - 560)
        return sx, g_cx, dx

    def pmos_2(xl: int) -> tuple[int, int, int, int]:
        # 2 series PMOS sharing mid node (p12): left=S(VDD), mid=p12, right=D(s1)
        w2 = 3 * sd + 2 * gl
        p.box(L_COMP, xl, pm_y0, xl + w2, pm_y1)
        p.box(L_PPLUS, xl - 200, pm_y0 - 240, xl + w2 + 200, pm_y1 + 240)
        g1x = xl + sd
        g2x = xl + 2 * sd + gl
        p.box(L_POLY2, g1x, pm_y0 - 1_100, g1x + gl, pm_y1 + 300)
        p.box(L_POLY2, g2x, pm_y0 - 1_100, g2x + gl, pm_y1 + 300)
        sx = xl + sd // 2
        mx = xl + sd + gl + sd // 2
        dx = xl + 2 * sd + 2 * gl + sd // 2
        for cx in (sx, mx, dx):
            p.contacts_col(cx, pm_y0 + 200, pm_y1 - 200)
            p.box(L_M1, cx - 180, pm_y0, cx + 180, pm_y1)
        gc1 = g1x + gl // 2
        gc2 = g2x + gl // 2
        for gcx in (gc1, gc2):
            p.box(L_POLY2, gcx - 260, pm_y0 - 1_100, gcx + 260, pm_y0 - 500)
            p.square(L_CONTACT, gcx, pm_y0 - 800, 220)
            p.box(L_M1, gcx - 240, pm_y0 - 1_040, gcx + 240, pm_y0 - 560)
        return sx, gc1, gc2, dx

    def nmos_1(xl: int) -> tuple[int, int, int]:
        p.box(L_COMP, xl, nm_y0, xl + 2 * sd + gl, nm_y1)
        p.box(L_NPLUS, xl - 200, nm_y0 - 240, xl + 2 * sd + gl + 200, nm_y1 + 240)
        gx = xl + sd
        p.box(L_POLY2, gx, nm_y0 - 300, gx + gl, nm_y1 + 1_100)
        sx, dx = xl + sd // 2, xl + sd + gl + sd // 2
        p.contacts_col(sx, nm_y0 + 200, nm_y1 - 200)
        p.contacts_col(dx, nm_y0 + 200, nm_y1 - 200)
        p.box(L_M1, sx - 180, nm_y0, sx + 180, nm_y1)
        p.box(L_M1, dx - 180, nm_y0, dx + 180, nm_y1)
        g_cx = gx + gl // 2
        p.box(L_POLY2, g_cx - 260, nm_y1 + 500, g_cx + 260, nm_y1 + 1_100)
        p.square(L_CONTACT, g_cx, nm_y1 + 800, 220)
        p.box(L_M1, g_cx - 240, nm_y1 + 560, g_cx + 240, nm_y1 + 1_040)
        return sx, g_cx, dx

    def nmos_2(xl: int) -> tuple[int, int, int, int]:
        w2 = 3 * sd + 2 * gl
        p.box(L_COMP, xl, nm_y0, xl + w2, nm_y1)
        p.box(L_NPLUS, xl - 200, nm_y0 - 240, xl + w2 + 200, nm_y1 + 240)
        g1x = xl + sd
        g2x = xl + 2 * sd + gl
        p.box(L_POLY2, g1x, nm_y0 - 300, g1x + gl, nm_y1 + 1_100)
        p.box(L_POLY2, g2x, nm_y0 - 300, g2x + gl, nm_y1 + 1_100)
        sx = xl + sd // 2
        mx = xl + sd + gl + sd // 2
        dx = xl + 2 * sd + 2 * gl + sd // 2
        for cx in (sx, mx, dx):
            p.contacts_col(cx, nm_y0 + 200, nm_y1 - 200)
            p.box(L_M1, cx - 180, nm_y0, cx + 180, nm_y1)
        gc1 = g1x + gl // 2
        gc2 = g2x + gl // 2
        for gcx in (gc1, gc2):
            p.box(L_POLY2, gcx - 260, nm_y1 + 500, gcx + 260, nm_y1 + 1_100)
            p.square(L_CONTACT, gcx, nm_y1 + 800, 220)
            p.box(L_M1, gcx - 240, nm_y1 + 560, gcx + 240, nm_y1 + 1_040)
        return sx, gc1, gc2, dx

    pg_y = pm_y0 - 800   # 11_600
    ng_y = nm_y1 + 800   # 6_800

    # Branch 1 (x = 2_400): Mp1+Mp2 series, Mn1 single
    p1_s, p1_g1, p1_g2, p1_d = pmos_2(2_400)
    n1_s, n1_g, n1_d = nmos_1(2_400)
    p.box(L_M1, p1_s - 180, pm_y1, p1_s + 180, vdd_y)  # Mp1.S -> VDD
    p.box(L_M1, n1_s - 180, vss_y, n1_s + 180, nm_y0)  # Mn1.S -> VSS

    # Branch 2 (x = 13_400): Mp3 single, Mn2+Mn3 series (Mn3.S=VSS, Mn3.G=clk, Mn2.G=s1, Mn2.D=s2)
    p3_s, p3_g, p3_d = pmos_1(13_400)
    n3_s, n3_g, n2_g, n2_d = nmos_2(13_400)
    p.box(L_M1, p3_s - 180, pm_y1, p3_s + 180, vdd_y)
    p.box(L_M1, n3_s - 180, vss_y, n3_s + 180, nm_y0)

    # Branch 3 (x = 24_400): Mp4 single, Mn5+Mn4 series (Mn5.S=VSS, Mn5.G=s1, Mn4.G=clk, Mn4.D=qn)
    p4_s, p4_g, p4_d = pmos_1(24_400)
    n5_s, n5_g, n4_g, n4_d = nmos_2(24_400)
    p.box(L_M1, p4_s - 180, pm_y1, p4_s + 180, vdd_y)
    p.box(L_M1, n5_s - 180, vss_y, n5_s + 180, nm_y0)

    # Branch 4 (x = 35_400): Mp5 single, Mn6 single (`qn -> q_out`)
    p5_s, p5_g, p5_d = pmos_1(35_400)
    n6_s, n6_g, n6_d = nmos_1(35_400)
    p.box(L_M1, p5_s - 180, pm_y1, p5_s + 180, vdd_y)
    p.box(L_M1, n6_s - 180, vss_y, n6_s + 180, nm_y0)
    # Tie Mp5.G & Mn6.G (`qn`) vertically on M1 (same x: p5_g == n6_g), and Mp5.D & Mn6.D (`q_out`) on M1!
    p.box(L_M1, p5_g - 180, ng_y, p5_g + 180, pg_y)
    p.box(L_M1, p5_d - 180, nm_y1, p5_d + 180, pm_y0)

    # Clean non-overlapping horizontal Metal2 routing tracks + vertical Metal3 drops:
    # Track Y1 = 10_000 (M3): `clk` bus across `p1_g2`, `p3_g`, `n3_g`, `n4_g`!
    clk_y = 10_000
    p.route(L_M3, [(1_200, clk_y), (n4_g, clk_y)], 400)
    for gx, gy in ((p1_g2, pg_y), (p3_g, pg_y), (n3_g, ng_y), (n4_g, ng_y)):
        p.via_stack(gx, gy, 34, 36, pad=500)
        p.route(L_M2, [(gx, gy), (gx, clk_y)], 340)
        p.via_stack(gx, clk_y, 36, 42, pad=540)

    # Track Y2 = 8_400 (M3): `s1` (`p1_d` + `n1_d` -> `n2_g` + `n5_g`)
    s1_y = 8_400
    p.via_stack(p1_d, 14_400, 34, 36, pad=500)
    p.route(L_M2, [(p1_d, 14_400), (p1_d, s1_y)], 340)
    p.via_stack(p1_d, s1_y, 36, 42, pad=540)

    p.via_stack(n1_d, 5_000, 34, 36, pad=500)
    p.route(L_M2, [(n1_d, 5_000), (n1_d, s1_y)], 340)
    p.via_stack(n1_d, s1_y, 36, 42, pad=540)

    for gx in (n2_g, n5_g):
        p.via_stack(gx, ng_y, 34, 36, pad=500)
        p.route(L_M2, [(gx, ng_y), (gx, s1_y)], 340)
        p.via_stack(gx, s1_y, 36, 42, pad=540)
    p.route(L_M3, [(min(n1_d, p1_d), s1_y), (n5_g, s1_y)], 400)

    # Track Y3 = 13_400 (M3): `s2` (`p3_d` + `n2_d` -> `p4_g`)
    s2_y = 13_400
    p.via_stack(p3_d, 15_200, 34, 36, pad=500)
    p.route(L_M2, [(p3_d, 15_200), (p3_d, s2_y)], 340)
    p.via_stack(p3_d, s2_y, 36, 42, pad=540)

    p.via_stack(n2_d, 5_000, 34, 36, pad=500)
    p.route(L_M2, [(n2_d, 5_000), (n2_d, s2_y)], 340)
    p.via_stack(n2_d, s2_y, 36, 42, pad=540)

    p.via_stack(p4_g, pg_y, 34, 36, pad=500)
    p.route(L_M2, [(p4_g, pg_y), (p4_g, s2_y)], 340)
    p.via_stack(p4_g, s2_y, 36, 42, pad=540)
    p.route(L_M3, [(min(p3_d, n2_d), s2_y), (p4_g, s2_y)], 400)

    # Track Y4 = 15_200 (M3): `qn` (`p4_d` + `n4_d` -> `p5_g`)
    qn_y = 15_200
    p.via_stack(p4_d, 15_200, 34, 42, pad=540)
    p.via_stack(n4_d, 5_000, 34, 36, pad=500)
    p.route(L_M2, [(n4_d, 5_000), (n4_d, qn_y)], 340)
    p.via_stack(n4_d, qn_y, 36, 42, pad=540)
    p.via_stack(p5_g, 9_200, 34, 36, pad=500)
    p.route(L_M2, [(p5_g, 9_200), (p5_g, qn_y)], 340)
    p.via_stack(p5_g, qn_y, 36, 42, pad=540)
    p.route(L_M3, [(min(p4_d, n4_d), qn_y), (p5_g, qn_y)], 400)

    # Track Y5 = 3_100 (M3): feedback `q_out` (`p5_d` -> `p1_g1` + `n1_g` + east `q_out` pin at w_cell - 1_400, 10_000)
    fb_y = 3_100
    q_pin_x = w_cell - 1_400
    p.box(L_M1, p1_g1 - 180, ng_y, p1_g1 + 180, pg_y)  # p1_g1 == n1_g!
    p.via_stack(p1_g1, 9_200, 34, 36, pad=500)
    p.route(L_M2, [(p1_g1, 9_200), (p1_g1, fb_y)], 340)
    p.via_stack(p1_g1, fb_y, 36, 42, pad=540)

    p.via_stack(p5_d, 10_000, 34, 36, pad=500)
    p.route(L_M2, [(p5_d, 10_000), (p5_d, fb_y)], 340)
    p.via_stack(p5_d, fb_y, 36, 42, pad=540)
    p.route(L_M3, [(p1_g1, fb_y), (q_pin_x, fb_y)], 400)
    p.via_stack(q_pin_x, fb_y, 36, 42, pad=540)
    p.route(L_M2, [(q_pin_x, fb_y), (q_pin_x, 10_000)], 400)
    p.via_stack(q_pin_x, 10_000, 36, 42, pad=560)

    return c, pins, spice


def build_div32_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build 5-stage cascaded TSPC `/32` ripple divider (`rf_div32_cell`, 55 transistors)."""
    st_cell, st_pins, st_spice = build_div2_stage_cell(ly)
    cname = "rf_div32_cell"
    existing = ly.cell(cname)
    pitch_x = 46_000
    q_rel = pitch_x - 1_400
    pins = {
        "clk_in": (1_200, 10_000),
        "div_out": (4 * pitch_x + q_rel, 10_000),
        "vdd": (1_200, 18_000),
        "vss": (1_200, 2_000),
        "size_nm": (5 * pitch_x, 20_000),
    }
    spice = [
        *st_spice,
        "",
        f".subckt {cname} clk_in div_out vdd vss",
        "Xst0 clk_in d1 vdd vss rf_div2_stage",
        "Xst1 d1 d2 vdd vss rf_div2_stage",
        "Xst2 d2 d3 vdd vss rf_div2_stage",
        "Xst3 d3 d4 vdd vss rf_div2_stage",
        "Xst4 d4 div_out vdd vss rf_div2_stage",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    c.insert(
        db.CellInstArray(
            st_cell.cell_index(),
            db.Trans(0, 0),
            db.Vector(pitch_x, 0),
            db.Vector(0, 0),
            5,
            1,
        )
    )
    # Connect VDD (y=18_000), VSS (y=2_000), and inter-stage q_out -> clk (y=10_000) across all 5 stages on M3
    p.box(L_M3, 800, 17_550, 5 * pitch_x - 800, 18_450)
    p.box(L_M3, 800, 1_550, 5 * pitch_x - 800, 2_450)
    for idx in range(4):
        qx = idx * pitch_x + q_rel
        nx = (idx + 1) * pitch_x + 1_200
        p.route(L_M3, [(qx, 10_000), (nx, 10_000)], 500)

    return c, pins, spice


def build_mux2_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build static CMOS 2:1 digital oscillator mux cell (`rf_mux2_cell`, 12 transistors):
      `sn = ~sel` (inverter), `yn = ~((d0 & sn) | (d1 & sel))` (AOI22), `y = ~yn` (inverter).
      Zero tri-state floating nodes, rail-to-rail CMOS restoration at every tree level!
    """
    cname = "rf_mux2_cell"
    existing = ly.cell(cname)
    vss_y, vdd_y = 2_000, 18_000
    w_cell = 46_000
    pins = {
        "d0": (1_200, 8_400),
        "d1": (1_200, 10_000),
        "sel": (1_200, 13_400),
        "y": (w_cell - 1_400, 10_000),
        "vdd": (1_200, vdd_y),
        "vss": (1_200, vss_y),
        "size_nm": (w_cell, 20_000),
    }
    spice = [
        f".subckt {cname} d0 d1 sel y vdd vss",
        # Inverter 1: sn = ~sel
        "Xmp_inv sn sel vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_inv sn sel vss vss nfet_03v3 w=2u l=0.28u",
        # AOI22: yn = ~((d0 & sn) | (d1 & sel))
        # Pull-up: (Mp_a0(d0) || Mp_a1(sn)) in series with (Mp_b0(d1) || Mp_b1(sel)) via mid node `pmid`
        "Xmp_a0 pmid d0 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_a1 pmid sn vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_b0 yn d1 pmid vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_b1 yn sel pmid vdd pfet_03v3 w=4u l=0.28u",
        # Pull-down: (Mn_a0(d0) on c0=VSS..c1=nmid_a -- Mn_a1(sn) on c1=nmid_a..c2=yn)
        "Xmn_a0 nmid_a d0 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_a1 yn sn nmid_a vss nfet_03v3 w=2u l=0.28u",
        "Xmn_b0 nmid_b d1 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_b1 yn sel nmid_b vss nfet_03v3 w=2u l=0.28u",
        # Output buffer inverter: y = ~yn
        "Xmp_out y yn vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_out y yn vss vss nfet_03v3 w=2u l=0.28u",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    p.box(L_NWELL, 400, 10_600, w_cell - 400, 19_400)

    p.box(L_COMP, 1_000, 17_700, w_cell - 1_000, 18_300)
    p.box(L_NPLUS, 800, 17_500, w_cell - 800, 18_500)
    p.contacts_row(1_200, w_cell - 1_200, vdd_y, pitch=1_200)
    p.box(L_M1, 800, 17_550, w_cell - 800, 18_450)
    p.box(L_M3, 800, 17_550, w_cell - 800, 18_450)
    p.via_stack(1_200, vdd_y, 34, 42)
    p.via_stack(w_cell - 1_400, vdd_y, 34, 42)

    p.box(L_COMP, 1_000, 1_700, w_cell - 1_000, 2_300)
    p.box(L_PPLUS, 800, 1_500, w_cell - 800, 2_500)
    p.contacts_row(1_200, w_cell - 1_200, vss_y, pitch=1_200)
    p.box(L_M1, 800, 1_550, w_cell - 800, 2_450)
    p.box(L_M3, 800, 1_550, w_cell - 800, 2_450)
    p.via_stack(1_200, vss_y, 34, 42)
    p.via_stack(w_cell - 1_400, vss_y, 34, 42)

    pm_y0, pm_y1 = 12_400, 16_400
    nm_y0, nm_y1 = 4_000, 6_000
    pg_y, ng_y = pm_y0 - 800, nm_y1 + 800
    sd, gl = 1_400, 280

    def draw_pair_island(xl: int, is_p: bool) -> tuple[int, int, int, int, int]:
        y0, y1 = (pm_y0, pm_y1) if is_p else (nm_y0, nm_y1)
        imp = L_PPLUS if is_p else L_NPLUS
        w2 = 3 * sd + 2 * gl
        p.box(L_COMP, xl, y0, xl + w2, y1)
        p.box(imp, xl - 200, y0 - 240, xl + w2 + 200, y1 + 240)
        g1x, g2x = xl + sd, xl + 2 * sd + gl
        gy0, gy1 = (y0 - 1_100, y1 + 300) if is_p else (y0 - 300, y1 + 1_100)
        p.box(L_POLY2, g1x, gy0, g1x + gl, gy1)
        p.box(L_POLY2, g2x, gy0, g2x + gl, gy1)
        c0, c1, c2 = xl + sd // 2, xl + sd + gl + sd // 2, xl + 2 * sd + 2 * gl + sd // 2
        for cx in (c0, c1, c2):
            p.contacts_col(cx, y0 + 200, y1 - 200)
            p.box(L_M1, cx - 180, y0, cx + 180, y1)
        gc1, gc2 = g1x + gl // 2, g2x + gl // 2
        gy = pg_y if is_p else ng_y
        for gcx in (gc1, gc2):
            p.box(L_POLY2, gcx - 260, gy - 300, gcx + 260, gy + 300)
            p.square(L_CONTACT, gcx, gy, 220)
            p.box(L_M1, gcx - 240, gy - 240, gcx + 240, gy + 240)
        return c0, gc1, c1, gc2, c2

    def draw_single_island(xl: int, is_p: bool) -> tuple[int, int, int]:
        y0, y1 = (pm_y0, pm_y1) if is_p else (nm_y0, nm_y1)
        imp = L_PPLUS if is_p else L_NPLUS
        w1 = 2 * sd + gl
        p.box(L_COMP, xl, y0, xl + w1, y1)
        p.box(imp, xl - 200, y0 - 240, xl + w1 + 200, y1 + 240)
        gx = xl + sd
        gy0, gy1 = (y0 - 1_100, y1 + 300) if is_p else (y0 - 300, y1 + 1_100)
        p.box(L_POLY2, gx, gy0, gx + gl, gy1)
        c0, c1 = xl + sd // 2, xl + sd + gl + sd // 2
        for cx in (c0, c1):
            p.contacts_col(cx, y0 + 200, y1 - 200)
            p.box(L_M1, cx - 180, y0, cx + 180, y1)
        gc = gx + gl // 2
        gy = pg_y if is_p else ng_y
        p.box(L_POLY2, gc - 260, gy - 300, gc + 260, gy + 300)
        p.square(L_CONTACT, gc, gy, 220)
        p.box(L_M1, gc - 240, gy - 240, gc + 240, gy + 240)
        return c0, gc, c1

    # 1. Inverter 1 (x = 2_400): sel -> sn
    pi_s, pi_g, pi_d = draw_single_island(2_400, True)
    ni_s, ni_g, ni_d = draw_single_island(2_400, False)
    p.box(L_M1, pi_s - 180, pm_y1, pi_s + 180, vdd_y)
    p.box(L_M1, ni_s - 180, vss_y, ni_s + 180, nm_y0)
    p.box(L_M1, pi_g - 180, ng_y, pi_g + 180, pg_y)
    p.box(L_M1, pi_d - 180, nm_y1, pi_d + 180, pm_y0)

    # 2. AOI branch A (x = 11_400)
    pa_c0, pa_g1, pa_c1, pa_g2, pa_c2 = draw_pair_island(11_400, True)
    na_c0, na_g1, na_c1, na_g2, na_c2 = draw_pair_island(11_400, False)
    p.box(L_M1, pa_c0 - 180, pm_y1, pa_c0 + 180, vdd_y)
    p.box(L_M1, pa_c2 - 180, pm_y1, pa_c2 + 180, vdd_y)
    p.box(L_M1, na_c0 - 180, vss_y, na_c0 + 180, nm_y0)

    # 3. AOI branch B (x = 23_400)
    pb_c0, pb_g1, pb_c1, pb_g2, pb_c2 = draw_pair_island(23_400, True)
    nb_c0, nb_g1, nb_c1, nb_g2, nb_c2 = draw_pair_island(23_400, False)
    p.box(L_M1, nb_c0 - 180, vss_y, nb_c0 + 180, nm_y0)

    # 4. Output Inverter (x = 35_400): yn -> y
    po_s, po_g, po_d = draw_single_island(35_400, True)
    no_s, no_g, no_d = draw_single_island(35_400, False)
    p.box(L_M1, po_s - 180, pm_y1, po_s + 180, vdd_y)
    p.box(L_M1, no_s - 180, vss_y, no_s + 180, nm_y0)
    p.box(L_M1, po_g - 180, ng_y, po_g + 180, pg_y)
    p.box(L_M1, po_d - 180, nm_y1, po_d + 180, pm_y0)

    # Tie aligned PMOS/NMOS gates vertically on M1:
    # pa_g1==na_g1 (d0), pa_g2==na_g2 (sn), pb_g1==nb_g1 (d1), pb_g2==nb_g2 (sel)
    for gcx in (pa_g1, pa_g2, pb_g1, pb_g2):
        p.box(L_M1, gcx - 180, ng_y, gcx + 180, pg_y)

    # Horizontal M3 tracks (non-overlapping Y levels) + single vertical M2 drop per column:
    # Track 1: `d0` at y = 8_400 -> pa_g1 (8_400)
    p.route(L_M3, [(1_200, 8_400), (pa_g1, 8_400)], 400)
    p.via_stack(pa_g1, 8_400, 34, 42, pad=540)

    # Track 2: `d1` at y = 10_000 -> pb_g1 (10_000)
    p.route(L_M3, [(1_200, 10_000), (pb_g1, 10_000)], 400)
    p.via_stack(pb_g1, 10_000, 34, 42, pad=540)

    # Track 3: `sel` at y = 13_400 -> pi_g (9_200), pb_g2 (9_200)
    p.route(L_M3, [(1_200, 13_400), (pb_g2, 13_400)], 400)
    for gx, gy in ((pi_g, 9_200), (pb_g2, 9_200)):
        p.via_stack(gx, gy, 34, 36, pad=500)
        p.route(L_M2, [(gx, gy), (gx, 13_400)], 340)
        p.via_stack(gx, 13_400, 36, 42, pad=540)

    # Track 4: `sn` at y = 3_100 -> pi_d (9_200), pa_g2 (9_200)
    p.route(L_M3, [(pi_d, 3_100), (pa_g2, 3_100)], 400)
    for gx, gy in ((pi_d, 9_200), (pa_g2, 9_200)):
        p.via_stack(gx, gy, 34, 36, pad=500)
        p.route(L_M2, [(gx, gy), (gx, 3_100)], 340)
        p.via_stack(gx, 3_100, 36, 42, pad=540)

    # Track 5: `pmid` at y = 16_000 -> pa_c1 (16_000), pb_c0 (16_000), pb_c2 (16_000)
    p.route(L_M3, [(pa_c1, 16_000), (pb_c2, 16_000)], 400)
    for cx in (pa_c1, pb_c0, pb_c2):
        p.via_stack(cx, 16_000, 34, 42, pad=540)

    # Track 6: `yn` at y = 5_000 -> na_c2 (5_000), nb_c2 (5_000), pb_c1 (14_400), po_g (9_200)
    p.route(L_M3, [(na_c2, 5_000), (po_g, 5_000)], 400)
    for cx in (na_c2, nb_c2):
        p.via_stack(cx, 5_000, 34, 42, pad=540)
    for cx, cy in ((pb_c1, 14_400), (po_g, 9_200)):
        p.via_stack(cx, cy, 34, 36, pad=500)
        p.route(L_M2, [(cx, cy), (cx, 5_000)], 340)
        p.via_stack(cx, 5_000, 36, 42, pad=540)

    # Output `y`: po_d (10_000) -> east pin (w_cell - 1_400, 10_000) on M3
    p.via_stack(po_d, 10_000, 34, 42, pad=540)
    p.route(L_M3, [(po_d, 10_000), (w_cell - 1_400, 10_000)], 500)

    return c, pins, spice


def _init_logic_cell_rails(p: Pen, w_cell: int, vss_y: int = 2_000, vdd_y: int = 18_000) -> None:
    """Draw standard 20 um-tall 3.3 V CMOS Nwell + VDD/VSS M1/M3 rails."""
    p.box(L_NWELL, 400, 10_600, w_cell - 400, 19_400)

    p.box(L_COMP, 1_000, 17_700, w_cell - 1_000, 18_300)
    p.box(L_NPLUS, 800, 17_500, w_cell - 800, 18_500)
    p.contacts_row(1_200, w_cell - 1_200, vdd_y, pitch=1_200)
    p.box(L_M1, 800, 17_550, w_cell - 800, 18_450)
    p.box(L_M3, 800, 17_550, w_cell - 800, 18_450)
    p.via_stack(1_200, vdd_y, 34, 42)
    p.via_stack(w_cell - 1_200, vdd_y, 34, 42)

    p.box(L_COMP, 1_000, 1_700, w_cell - 1_000, 2_300)
    p.box(L_PPLUS, 800, 1_500, w_cell - 800, 2_500)
    p.contacts_row(1_200, w_cell - 1_200, vss_y, pitch=1_200)
    p.box(L_M1, 800, 1_550, w_cell - 800, 2_450)
    p.box(L_M3, 800, 1_550, w_cell - 800, 2_450)
    p.via_stack(1_200, vss_y, 34, 42)
    p.via_stack(w_cell - 1_200, vss_y, 34, 42)


def _draw_logic_pair(p: Pen, xl: int, is_p: bool, gl: int = 280) -> tuple[int, int, int, int, int]:
    pm_y0, pm_y1 = 12_400, 16_400
    nm_y0, nm_y1 = 4_000, 6_000
    pg_y, ng_y = pm_y0 - 800, nm_y1 + 800
    sd = 1_400
    y0, y1 = (pm_y0, pm_y1) if is_p else (nm_y0, nm_y1)
    imp = L_PPLUS if is_p else L_NPLUS
    w2 = 3 * sd + 2 * gl
    p.box(L_COMP, xl, y0, xl + w2, y1)
    p.box(imp, xl - 200, y0 - 240, xl + w2 + 200, y1 + 240)
    g1x, g2x = xl + sd, xl + 2 * sd + gl
    gy0, gy1 = (y0 - 1_100, y1 + 300) if is_p else (y0 - 300, y1 + 1_100)
    p.box(L_POLY2, g1x, gy0, g1x + gl, gy1)
    p.box(L_POLY2, g2x, gy0, g2x + gl, gy1)
    c0, c1, c2 = xl + sd // 2, xl + sd + gl + sd // 2, xl + 2 * sd + 2 * gl + sd // 2
    for cx in (c0, c1, c2):
        p.contacts_col(cx, y0 + 200, y1 - 200)
        p.box(L_M1, cx - 180, y0, cx + 180, y1)
    gc1, gc2 = g1x + gl // 2, g2x + gl // 2
    gy = pg_y if is_p else ng_y
    for gcx in (gc1, gc2):
        p.box(L_POLY2, gcx - 260, gy - 300, gcx + 260, gy + 300)
        p.square(L_CONTACT, gcx, gy, 220)
        p.box(L_M1, gcx - 240, gy - 240, gcx + 240, gy + 240)
    return c0, gc1, c1, gc2, c2


def _draw_logic_single(p: Pen, xl: int, is_p: bool, gl: int = 280) -> tuple[int, int, int]:
    pm_y0, pm_y1 = 12_400, 16_400
    nm_y0, nm_y1 = 4_000, 6_000
    pg_y, ng_y = pm_y0 - 800, nm_y1 + 800
    sd = 1_400
    y0, y1 = (pm_y0, pm_y1) if is_p else (nm_y0, nm_y1)
    imp = L_PPLUS if is_p else L_NPLUS
    w1 = 2 * sd + gl
    p.box(L_COMP, xl, y0, xl + w1, y1)
    p.box(imp, xl - 200, y0 - 240, xl + w1 + 200, y1 + 240)
    gx = xl + sd
    gy0, gy1 = (y0 - 1_100, y1 + 300) if is_p else (y0 - 300, y1 + 1_100)
    p.box(L_POLY2, gx, gy0, gx + gl, gy1)
    c0, c1 = xl + sd // 2, xl + sd + gl + sd // 2
    for cx in (c0, c1):
        p.contacts_col(cx, y0 + 200, y1 - 200)
        p.box(L_M1, cx - 180, y0, cx + 180, y1)
    gc = gx + gl // 2
    gy = pg_y if is_p else ng_y
    p.box(L_POLY2, gc - 260, gy - 300, gc + 260, gy + 300)
    p.square(L_CONTACT, gc, gy, 220)
    p.box(L_M1, gc - 240, gy - 240, gc + 240, gy + 240)
    return c0, gc, c1


def _m2_to_m3(p: Pen, x: int, y_m1: int, y_m3: int) -> None:
    if y_m1 == y_m3:
        p.via_stack(x, y_m3, 34, 42, pad=540)
    else:
        p.via_stack(x, y_m1, 34, 36, pad=500)
        p.route(L_M2, [(x, y_m1), (x, y_m3)], 540 if abs(y_m1 - y_m3) < 900 else 340)
        p.via_stack(x, y_m3, 36, 42, pad=540)


def build_inv_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build compact 3.3 V CMOS inverter cell (`rf_inv_cell`, `9.0 x 20.0 um`, 2 transistors)."""
    cname = "rf_inv_cell"
    existing = ly.cell(cname)
    w_cell = 9_000
    vss_y, vdd_y = 2_000, 18_000
    pins = {
        "a": (1_200, 9_200),
        "y": (w_cell - 1_200, 10_400),
        "vdd": (1_200, vdd_y),
        "vss": (1_200, vss_y),
        "size_nm": (w_cell, 20_000),
    }
    spice = [
        f".subckt {cname} a y vdd vss",
        "Xmp y a vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn y a vss vss nfet_03v3 w=2u l=0.28u",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    _init_logic_cell_rails(p, w_cell)
    ps, pg, pd = _draw_logic_single(p, 2_800, True)
    ns, ng, nd = _draw_logic_single(p, 2_800, False)
    p.box(L_M1, ps - 180, 16_400, ps + 180, vdd_y)
    p.box(L_M1, ns - 180, vss_y, ns + 180, 4_000)
    p.box(L_M1, pg - 180, 6_800, pg + 180, 11_600)
    p.box(L_M1, pd - 180, 6_000, pd + 180, 12_400)
    p.via_stack(pg, 9_200, 34, 42, pad=540)
    p.route(L_M3, [(1_200, 9_200), (pg, 9_200)], 440)
    p.via_stack(pd, 10_400, 34, 42, pad=540)
    p.route(L_M3, [(pd, 10_400), (w_cell - 1_200, 10_400)], 440)
    return c, pins, spice


def build_bank_clk_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build 4-input static CMOS bank/pair decoder + dual clock gate (`rf_bank_clk_cell`, `44 x 20 um`):
      `en = b0 & b1 & b2 & b3` (`NAND2` + `NAND2` -> `NOR2`),
      `phi1_g = phi1 & en` (`NAND2` + `INV`), `phi2_g = phi2 & en` (`NAND2` + `INV`).
    """
    cname = "rf_bank_clk_cell"
    existing = ly.cell(cname)
    w_cell = 44_000
    vss_y, vdd_y = 2_000, 18_000
    pins = {
        "b0": (1_200, 3_100),
        "b1": (1_200, 4_250),
        "b2": (1_200, 5_400),
        "b3": (1_200, 6_550),
        "phi1": (1_200, 13_450),
        "phi2": (1_200, 14_600),
        "en": (w_cell - 1_200, 10_000),
        "phi1_g": (w_cell - 1_200, 11_150),
        "phi2_g": (w_cell - 1_200, 12_300),
        "vdd": (1_200, vdd_y),
        "vss": (1_200, vss_y),
        "size_nm": (w_cell, 20_000),
    }
    spice = [
        f".subckt {cname} b0 b1 b2 b3 phi1 phi2 en phi1_g phi2_g vdd vss",
        # NAND2(b0, b1) -> n01
        "Xmp_01a n01 b0 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_01b n01 b1 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_01a m01 b0 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_01b n01 b1 m01 vss nfet_03v3 w=2u l=0.28u",
        # NAND2(b2, b3) -> n23
        "Xmp_23a n23 b2 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_23b n23 b3 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_23a m23 b2 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_23b n23 b3 m23 vss nfet_03v3 w=2u l=0.28u",
        # NOR2(n01, n23) -> en
        "Xmp_nora pnor n01 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_norb en n23 pnor vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_nora en n01 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_norb en n23 vss vss nfet_03v3 w=2u l=0.28u",
        # NAND2(phi1, en) -> p1_n -> INV -> phi1_g
        "Xmp_c1a p1_n phi1 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_c1b p1_n en vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_c1a mc1 phi1 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_c1b p1_n en mc1 vss nfet_03v3 w=2u l=0.28u",
        "Xmp_i1 phi1_g p1_n vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_i1 phi1_g p1_n vss vss nfet_03v3 w=2u l=0.28u",
        # NAND2(phi2, en) -> p2_n -> INV -> phi2_g
        "Xmp_c2a p2_n phi2 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_c2b p2_n en vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_c2a mc2 phi2 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_c2b p2_n en mc2 vss nfet_03v3 w=2u l=0.28u",
        "Xmp_i2 phi2_g p2_n vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_i2 phi2_g p2_n vss vss nfet_03v3 w=2u l=0.28u",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    _init_logic_cell_rails(p, w_cell)

    def nand2_blk(xl: int, y_out: int) -> tuple[int, int, int]:
        pc0, pg1, pc1, pg2, pc2 = _draw_logic_pair(p, xl, True)
        nc0, _ng1, _nc1, _ng2, nc2 = _draw_logic_pair(p, xl, False)
        p.box(L_M1, pc0 - 180, 16_400, pc0 + 180, vdd_y)
        p.box(L_M1, pc2 - 180, 16_400, pc2 + 180, vdd_y)
        p.box(L_M1, nc0 - 180, vss_y, nc0 + 180, 4_000)
        p.box(L_M1, pg1 - 180, 6_800, pg1 + 180, 11_600)
        p.box(L_M1, pg2 - 180, 6_800, pg2 + 180, 11_600)
        _m2_to_m3(p, pc1, 14_400, y_out)
        _m2_to_m3(p, nc2, 5_000, y_out)
        p.route(L_M3, [(pc1, y_out), (nc2, y_out)], 380)
        return pg1, pg2, nc2

    def nor2_blk(xl: int, y_out: int) -> tuple[int, int, int]:
        pc0, pg1, _pc1, pg2, pc2 = _draw_logic_pair(p, xl, True)
        nc0, _ng1, nc1, _ng2, nc2 = _draw_logic_pair(p, xl, False)
        p.box(L_M1, pc0 - 180, 16_400, pc0 + 180, vdd_y)
        p.box(L_M1, nc0 - 180, vss_y, nc0 + 180, 4_000)
        p.box(L_M1, nc2 - 180, vss_y, nc2 + 180, 4_000)
        p.box(L_M1, pg1 - 180, 6_800, pg1 + 180, 11_600)
        p.box(L_M1, pg2 - 180, 6_800, pg2 + 180, 11_600)
        _m2_to_m3(p, nc1, 5_000, y_out)
        _m2_to_m3(p, pc2, 14_400, y_out)
        p.route(L_M3, [(nc1, y_out), (pc2, y_out)], 380)
        return pg1, pg2, pc2

    def inv_blk(xl: int) -> tuple[int, int]:
        ps, pg, pd = _draw_logic_single(p, xl, True)
        ns, _ng, _nd = _draw_logic_single(p, xl, False)
        p.box(L_M1, ps - 180, 16_400, ps + 180, vdd_y)
        p.box(L_M1, ns - 180, vss_y, ns + 180, 4_000)
        p.box(L_M1, pg - 180, 6_800, pg + 180, 11_600)
        p.box(L_M1, pd - 180, 6_000, pd + 180, 12_400)
        return pg, pd

    # 7 stages across x = 2_000 .. 41_800 (`pair=4760` + `1240` gap = `6000`; `single=3080` + `1220` gap = `4300`):
    g_b0, g_b1, out_01 = nand2_blk(2_000, 7_700)       # 2_000..6_760
    g_b2, g_b3, out_23 = nand2_blk(8_000, 8_850)       # 8_000..12_760
    g_n1, g_n2, out_en = nor2_blk(14_000, 10_000)      # 14_000..18_760
    g_p1, g_e1, out_c1 = nand2_blk(20_000, 15_750)     # 20_000..24_760
    g_i1, out_i1 = inv_blk(26_000)                     # 26_000..29_080
    g_p2, g_e2, out_c2 = nand2_blk(30_400, 16_800)     # 30_400..35_160 (480 nm below 17_550 VDD M3)
    g_i2, out_i2 = inv_blk(36_400)                     # 36_400..39_480 (< 44_000!)

    # Inputs b0..b3, phi1, phi2
    for pin_y, gx in ((3_100, g_b0), (4_250, g_b1), (5_400, g_b2), (6_550, g_b3), (13_450, g_p1), (14_600, g_p2)):
        _m2_to_m3(p, gx, 9_200, pin_y)
        p.route(L_M3, [(1_200, pin_y), (gx, pin_y)], 380)

    # Internal n01 (7_700) -> g_n1; n23 (8_850) -> g_n2
    _m2_to_m3(p, g_n1, 9_200, 7_700)
    p.route(L_M3, [(out_01, 7_700), (g_n1, 7_700)], 380)
    _m2_to_m3(p, g_n2, 9_200, 8_850)
    p.route(L_M3, [(out_23, 8_850), (g_n2, 8_850)], 380)

    # `en` (10_000) -> g_e1, g_e2, and east pin (w_cell - 1_200, 10_000)
    _m2_to_m3(p, g_e1, 9_200, 10_000)
    _m2_to_m3(p, g_e2, 9_200, 10_000)
    p.route(L_M3, [(out_en, 10_000), (w_cell - 1_200, 10_000)], 380)

    # `p1_n` (15_750) -> g_i1; `phi1_g` (11_150) -> east pin
    _m2_to_m3(p, g_i1, 9_200, 15_750)
    p.route(L_M3, [(out_c1, 15_750), (g_i1, 15_750)], 380)
    _m2_to_m3(p, out_i1, 10_000, 11_150)
    p.route(L_M3, [(out_i1, 11_150), (w_cell - 1_200, 11_150)], 380)

    # `p2_n` (16_800) -> g_i2; `phi2_g` (12_300) -> east pin
    _m2_to_m3(p, g_i2, 9_200, 16_800)
    p.route(L_M3, [(out_c2, 16_800), (g_i2, 16_800)], 380)
    _m2_to_m3(p, out_i2, 10_000, 12_300)
    p.route(L_M3, [(out_i2, 12_300), (w_cell - 1_200, 12_300)], 380)

    return c, pins, spice


def build_cbcm_sel_branch_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build per-DUT selectable 3.3 V CBCM branch (`cbcm_sel_branch`, `44 x 20 um`, 24 transistors):
      `sel = a0 & a1 & a2 & a3` (`NAND2` + `NAND2` -> `NOR2`),
      `pg = ~(phi1 & sel)` (`NAND2` -> PMOS gate; `1` = OFF when `sel=0`),
      `ng = phi2 & sel` (`NAND2` + `INV` -> NMOS gate; `0` = OFF when `sel=0`),
      `Xmp(drain, pg, vsup, vdd)` (`L=0.54u, W=4u`) + `Xmn(drain, ng, vss, vss)` (`L=0.54u, W=2u`).
    """
    cname = "cbcm_sel_branch"
    existing = ly.cell(cname)
    w_cell = 44_000
    vss_y, vdd_y = 2_000, 18_000
    pins = {
        "a0": (1_200, 3_100),
        "a1": (1_200, 4_250),
        "a2": (1_200, 5_400),
        "a3": (1_200, 6_550),
        "phi1": (1_200, 13_450),
        "phi2": (1_200, 14_600),
        "vsup": (w_cell - 1_200, 15_750),
        "drain": (w_cell - 1_200, 11_150),
        "vdd": (1_200, vdd_y),
        "vss": (1_200, vss_y),
        "size_nm": (w_cell, 20_000),
    }
    spice = [
        f".subckt {cname} a0 a1 a2 a3 phi1 phi2 vsup drain vdd vss",
        "Xmp_01a n01 a0 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_01b n01 a1 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_01a m01 a0 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_01b n01 a1 m01 vss nfet_03v3 w=2u l=0.28u",
        "Xmp_23a n23 a2 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_23b n23 a3 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_23a m23 a2 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_23b n23 a3 m23 vss nfet_03v3 w=2u l=0.28u",
        "Xmp_nora pnor n01 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_norb sel n23 pnor vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_nora sel n01 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_norb sel n23 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp_pga pg phi1 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_pgb pg sel vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_pga mpg phi1 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_pgb pg sel mpg vss nfet_03v3 w=2u l=0.28u",
        "Xmp_nga ng_n phi2 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmp_ngb ng_n sel vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_nga mng phi2 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmn_ngb ng_n sel mng vss nfet_03v3 w=2u l=0.28u",
        "Xmp_ngi ng ng_n vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn_ngi ng ng_n vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp_cb drain pg vsup vdd pfet_03v3 w=4u l=0.54u",
        "Xmn_cb drain ng vss vss nfet_03v3 w=2u l=0.54u",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    _init_logic_cell_rails(p, w_cell)

    def nand2_blk(xl: int, y_out: int) -> tuple[int, int, int]:
        pc0, pg1, pc1, pg2, pc2 = _draw_logic_pair(p, xl, True)
        nc0, _ng1, _nc1, _ng2, nc2 = _draw_logic_pair(p, xl, False)
        p.box(L_M1, pc0 - 180, 16_400, pc0 + 180, vdd_y)
        p.box(L_M1, pc2 - 180, 16_400, pc2 + 180, vdd_y)
        p.box(L_M1, nc0 - 180, vss_y, nc0 + 180, 4_000)
        p.box(L_M1, pg1 - 180, 6_800, pg1 + 180, 11_600)
        p.box(L_M1, pg2 - 180, 6_800, pg2 + 180, 11_600)
        _m2_to_m3(p, pc1, 14_400, y_out)
        _m2_to_m3(p, nc2, 5_000, y_out)
        p.route(L_M3, [(pc1, y_out), (nc2, y_out)], 380)
        return pg1, pg2, nc2

    def nor2_blk(xl: int, y_out: int) -> tuple[int, int, int]:
        pc0, pg1, _pc1, pg2, pc2 = _draw_logic_pair(p, xl, True)
        nc0, _ng1, nc1, _ng2, nc2 = _draw_logic_pair(p, xl, False)
        p.box(L_M1, pc0 - 180, 16_400, pc0 + 180, vdd_y)
        p.box(L_M1, nc0 - 180, vss_y, nc0 + 180, 4_000)
        p.box(L_M1, nc2 - 180, vss_y, nc2 + 180, 4_000)
        p.box(L_M1, pg1 - 180, 6_800, pg1 + 180, 11_600)
        p.box(L_M1, pg2 - 180, 6_800, pg2 + 180, 11_600)
        _m2_to_m3(p, nc1, 5_000, y_out)
        _m2_to_m3(p, pc2, 14_400, y_out)
        p.route(L_M3, [(nc1, y_out), (pc2, y_out)], 380)
        return pg1, pg2, pc2

    g_a0, g_a1, out_01 = nand2_blk(2_000, 7_700)       # 2_000..6_760
    g_a2, g_a3, out_23 = nand2_blk(8_000, 8_850)       # 8_000..12_760
    g_n1, g_n2, out_sel = nor2_blk(14_000, 10_000)     # 14_000..18_760
    g_p1, g_s1, out_pg = nand2_blk(20_000, 12_300)     # 20_000..24_760
    g_p2, g_s2, out_ngn = nand2_blk(26_000, 16_800)    # 26_000..30_760

    # Stage 6 (`x = 32_000..35_080`): INV(`ng_n -> ng`)
    ps_i, pg_i, pd_i = _draw_logic_single(p, 32_000, True)
    ns_i, _ng_i, _nd_i = _draw_logic_single(p, 32_000, False)
    p.box(L_M1, ps_i - 180, 16_400, ps_i + 180, vdd_y)
    p.box(L_M1, ns_i - 180, vss_y, ns_i + 180, 4_000)
    p.box(L_M1, pg_i - 180, 6_800, pg_i + 180, 11_600)
    p.box(L_M1, pd_i - 180, 6_000, pd_i + 180, 12_400)

    # Stage 7 (`x = 36_400..39_740`): Split-gate `L = 540 nm` CBCM pseudo-inverter (`vsup` PMOS source, `drain` common)
    ps_c, pg_c, pd_c = _draw_logic_single(p, 36_400, True, gl=540)
    ns_c, ng_c, _nd_c = _draw_logic_single(p, 36_400, False, gl=540)
    p.box(L_M1, ns_c - 180, vss_y, ns_c + 180, 4_000)
    p.box(L_M1, pd_c - 180, 6_000, pd_c + 180, 12_400)  # common drain! (gates pg_c at 11_600 & ng_c at 6_800 stay separate!)

    # Wire external inputs
    for pin_y, gx in ((3_100, g_a0), (4_250, g_a1), (5_400, g_a2), (6_550, g_a3), (13_450, g_p1), (14_600, g_p2)):
        _m2_to_m3(p, gx, 9_200, pin_y)
        p.route(L_M3, [(1_200, pin_y), (gx, pin_y)], 380)

    # Internal n01 (7_700), n23 (8_850), sel (10_000)
    _m2_to_m3(p, g_n1, 9_200, 7_700)
    p.route(L_M3, [(out_01, 7_700), (g_n1, 7_700)], 380)
    _m2_to_m3(p, g_n2, 9_200, 8_850)
    p.route(L_M3, [(out_23, 8_850), (g_n2, 8_850)], 380)

    _m2_to_m3(p, g_s1, 9_200, 10_000)
    _m2_to_m3(p, g_s2, 9_200, 10_000)
    p.route(L_M3, [(out_sel, 10_000), (g_s2, 10_000)], 380)

    # `pg` (12_300) -> `pg_c` (11_600)
    _m2_to_m3(p, pg_c, 11_600, 12_300)
    p.route(L_M3, [(out_pg, 12_300), (pg_c, 12_300)], 380)

    # `ng_n` (16_800) -> `pg_i` (9_200)
    _m2_to_m3(p, pg_i, 9_200, 16_800)
    p.route(L_M3, [(out_ngn, 16_800), (pg_i, 16_800)], 380)

    # `ng` (`pd_i` at 9_200 -> M3 at 7_700, clear right of g_n1=15_540!) -> `ng_c` (6_800)
    _m2_to_m3(p, pd_i, 9_200, 7_700)
    _m2_to_m3(p, ng_c, 6_800, 7_700)
    p.route(L_M3, [(pd_i, 7_700), (ng_c, 7_700)], 380)

    # `vsup` (`ps_c` at 14_400 -> M3 at 15_750 -> east pin w_cell - 1_200, 15_750)
    _m2_to_m3(p, ps_c, 14_400, 15_750)
    p.route(L_M3, [(ps_c, 15_750), (w_cell - 1_200, 15_750)], 440)

    # `drain` (`pd_c` at 11_150 -> east pin w_cell - 1_200, 11_150)
    p.via_stack(pd_c, 11_150, 34, 42, pad=540)
    p.route(L_M3, [(pd_c, 11_150), (w_cell - 1_200, 11_150)], 440)

    return c, pins, spice


def build_inv4_cell(ly: db.Layout) -> tuple[db.Cell, dict[str, tuple[int, int]], list[str]]:
    """Build quad 3.3 V CMOS inverter cell (`rf_inv4_cell`, `44 x 20 um`, 8 transistors)
    matching the `44 x 20 um` frame and pin Y-grid of `rf_bank_clk_cell` and `cbcm_sel_branch`.
    """
    cname = "rf_inv4_cell"
    existing = ly.cell(cname)
    w_cell = 44_000
    vss_y, vdd_y = 2_000, 18_000
    pins = {
        "a0": (1_200, 3_100),
        "a1": (1_200, 4_250),
        "a2": (1_200, 5_400),
        "a3": (1_200, 6_550),
        "y0": (w_cell - 1_200, 10_000),
        "y1": (w_cell - 1_200, 11_150),
        "y2": (w_cell - 1_200, 12_300),
        "y3": (w_cell - 1_200, 15_750),
        "vdd": (1_200, vdd_y),
        "vss": (1_200, vss_y),
        "size_nm": (w_cell, 20_000),
    }
    spice = [
        f".subckt {cname} a0 a1 a2 a3 y0 y1 y2 y3 vdd vss",
        "Xmp0 y0 a0 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn0 y0 a0 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp1 y1 a1 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn1 y1 a1 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp2 y2 a2 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn2 y2 a2 vss vss nfet_03v3 w=2u l=0.28u",
        "Xmp3 y3 a3 vdd vdd pfet_03v3 w=4u l=0.28u",
        "Xmn3 y3 a3 vss vss nfet_03v3 w=2u l=0.28u",
        ".ends",
    ]
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    _init_logic_cell_rails(p, w_cell)

    in_ys = (3_100, 4_250, 5_400, 6_550)
    out_ys = (10_000, 11_150, 12_300, 15_750)
    for idx, xl in enumerate((3_000, 12_500, 22_000, 31_500)):
        ps, pg, pd = _draw_logic_single(p, xl, True)
        ns, _ng, _nd = _draw_logic_single(p, xl, False)
        p.box(L_M1, ps - 180, 16_400, ps + 180, vdd_y)
        p.box(L_M1, ns - 180, vss_y, ns + 180, 4_000)
        p.box(L_M1, pg - 180, 6_800, pg + 180, 11_600)
        p.box(L_M1, pd - 180, 6_000, pd + 180, 12_400)
        _m2_to_m3(p, pg, 9_200, in_ys[idx])
        p.route(L_M3, [(1_200, in_ys[idx]), (pg, in_ys[idx])], 380)
        _m2_to_m3(p, pd, 10_000, out_ys[idx])
        p.route(L_M3, [(pd, out_ys[idx]), (w_cell - 1_200, out_ys[idx])], 380)

    return c, pins, spice


def cbcm_code_literals(item: int) -> tuple[str, str, str, str]:
    """Return 4-literal tuple `(bit3, bit2, bit1, bit0)` decoding `item` in `0..15`."""
    return (
        "s3" if (item & 8) else "s3_n",
        "s2" if (item & 4) else "s2_n",
        "s1" if (item & 2) else "s1_n",
        "s0" if (item & 1) else "s0_n",
    )


def place_cbcm_logic_grid(
    ly: db.Layout,
    cell: db.Cell,
    ox: int,
    oy: int,
    *,
    n_cols: int,
    include_predec: bool,
    bank_ids: list[int],
    branches: list[tuple[str, int, tuple[str, str, str, str], bool]],
    emit_branch_drains_north: bool = True,
    export_predec_west: bool = False,
) -> dict[str, object]:
    """Place a conflict-free `n_cols`-wide grid of `44 x 20 um` digital/CBCM cells at `(ox, oy)`
    with a dedicated horizontal `Metal3` crossbar channel below the cell rows and non-overlapping
    per-(col, row) vertical `Metal4` drops.

    When `include_predec=True`, instantiates `2 x rf_inv4_cell` (`s0..s7 -> s0_n..s7_n`) and
    `len(bank_ids) x rf_bank_clk_cell` (`dut_sel[7]==0 & dut_sel[6:4]==bank_id` gating `phi1`/`phi2`).
    When `include_predec=False`, expects external `s0..s3, s0_n..s3_n` and `phi1_b{id}, phi2_b{id}`
    to be tied onto the returned `tracks_y` Metal3 endpoints at `x = ox`.
    """
    inv4_c, inv4_p, inv4_sp = build_inv4_cell(ly)
    bclk_c, bclk_p, bclk_sp = build_bank_clk_cell(ly)
    cbr_c, cbr_p, cbr_sp = build_cbcm_sel_branch_cell(ly)
    p = Pen(ly, cell)

    ops: list[tuple[str, object]] = []
    if include_predec:
        ops.append(("inv_lo", None))
        ops.append(("inv_hi", None))
        for bid in bank_ids:
            ops.append(("bclk", bid))
    for br in branches:
        ops.append(("cbr", br))

    n_total = len(ops)
    n_rows = (n_total + n_cols - 1) // n_cols
    if n_rows == 1:
        left_apron = 0
        right_apron = 0
        pitch_x = 44_800
    elif n_rows == 2:
        left_apron = 12 * 1_000 + 1_200
        right_apron = 4 * 1_000 + 1_200
        pitch_x = snap5(44_000 + left_apron + right_apron)
    else:
        left_apron = n_rows * 6 * 1_050 + 1_600
        right_apron = n_rows * 4 * 1_050 + 1_600
        pitch_x = snap5(44_000 + left_apron + right_apron)

    # Allocate horizontal M3 crossbar tracks starting at `oy` (`1_050 nm` pitch):
    track_names: list[str] = ["vss", "vdd", "vdut", "vref"]
    if include_predec:
        track_names += ["phi1", "phi2"]
        track_names += [f"s{i}" for i in range(8)]
        track_names += [f"s{i}_n" for i in range(8)]
    else:
        track_names += [f"s{i}" for i in range(4)]
        track_names += [f"s{i}_n" for i in range(4)]
    for bid in bank_ids:
        track_names += [f"phi1_b{bid}", f"phi2_b{bid}"]
    if not emit_branch_drains_north:
        for tag, _bid, _lits, _is_ref in branches:
            track_names.append(f"nd_{tag}")

    tracks_y: dict[str, int] = {tname: oy + idx * 1_020 for idx, tname in enumerate(track_names)}
    y_rows_base = oy + len(track_names) * 1_020 + 2_000
    y_rows = [y_rows_base + r * 21_500 for r in range(n_rows)]
    top_y = y_rows[-1] + 20_000

    # West M4 power spines inside `[ox .. ox + 4_600]` stitching all cell rows to `tracks_y["vss"/"vdd"]`
    vss_sx, vdd_sx = ox + 1_600, ox + 3_800
    grid_x0 = ox + 6_500 + left_apron
    grid_right = grid_x0 + (min(n_total, n_cols) - 1) * pitch_x + 44_000 + right_apron

    track_spans: dict[str, list[int]] = {
        "vss": [ox, vss_sx],
        "vdd": [ox, vdd_sx],
        "vdut": [ox],
        "vref": [ox],
    }
    if include_predec:
        for k in ("phi1", "phi2", *(f"s{i}" for i in range(8))):
            track_spans[k] = [ox]
        if export_predec_west:
            for k in (*(f"s{i}_n" for i in range(4)),):
                track_spans[k] = [ox]
            for bid in bank_ids:
                track_spans[f"phi1_b{bid}"] = [ox]
                track_spans[f"phi2_b{bid}"] = [ox]
    else:
        for k in (*(f"s{i}" for i in range(4)), *(f"s{i}_n" for i in range(4))):
            track_spans[k] = [ox]
        for bid in bank_ids:
            track_spans[f"phi1_b{bid}"] = [ox]
            track_spans[f"phi2_b{bid}"] = [ox]

    p.via_stack(vss_sx, tracks_y["vss"], 42, 46, pad=760)
    p.route(L_M4, [(vss_sx, tracks_y["vss"]), (vss_sx, y_rows[-1] + 2_000)], 700)
    p.via_stack(vdd_sx, tracks_y["vdd"], 42, 46, pad=760)
    p.route(L_M4, [(vdd_sx, tracks_y["vdd"]), (vdd_sx, y_rows[-1] + 18_000)], 700)

    row_max_col = [0] * n_rows
    for idx in range(n_total):
        r = idx % n_rows
        col = idx // n_rows
        row_max_col[r] = max(row_max_col[r], col)

    for r, yr in enumerate(y_rows):
        x_end_r = grid_x0 + row_max_col[r] * pitch_x + 43_200
        p.route(L_M3, [(vss_sx, yr + 2_000), (x_end_r, yr + 2_000)], 900)
        p.via_stack(vss_sx, yr + 2_000, 42, 46, pad=760)
        p.route(L_M3, [(vdd_sx, yr + 18_000), (x_end_r, yr + 18_000)], 900)
        p.via_stack(vdd_sx, yr + 18_000, 42, 46, pad=760)

    def drop_to_track(pt: tuple[int, int], slot_x: int, tname: str) -> None:
        ty = tracks_y[tname]
        if slot_x != pt[0]:
            p.route(L_M3, [pt, (slot_x, pt[1])], 380)
        p.via_stack(slot_x, pt[1], 42, 46, pad=580)
        p.route(L_M4, [(slot_x, pt[1]), (slot_x, ty)], 400)
        p.via_stack(slot_x, ty, 42, 46, pad=580)
        track_spans.setdefault(tname, []).append(slot_x)

    drains: dict[str, tuple[int, int]] = {}
    sp_inst: list[str] = []

    for idx, (kind, payload) in enumerate(ops):
        r = idx % n_rows
        col = idx // n_rows
        cx0 = grid_x0 + col * pitch_x
        cy0 = y_rows[r]
        if n_rows == 1:
            l_slots = [cx0 + 1_400 + k * 1_100 for k in range(6)]
            r_slots = [cx0 + 38_400 + k * 1_100 for k in range(4)]
        elif n_rows == 2:
            l_slots = [cx0 - left_apron + 800 + (r * 6 + k) * 1_000 for k in range(6)]
            r_slots = [
                cx0 + 44_400 + (r * 2 + 0) * 1_000,
                cx0 + 44_400 + (r * 2 + 1) * 1_000,
                cx0 + 39_200 + r * 1_050,
                cx0 + 41_300 + r * 1_050,
            ]
        else:
            l_slots = [cx0 - left_apron + 800 + (r * 6 + k) * 1_050 for k in range(6)]
            r_slots = [cx0 + 44_400 + (r * 4 + k) * 1_050 for k in range(4)]

        if kind in ("inv_lo", "inv_hi"):
            base_bit = 0 if kind == "inv_lo" else 4
            cell.insert(db.CellInstArray(inv4_c.cell_index(), db.Trans(cx0, cy0)))
            for b in range(4):
                drop_to_track((cx0 + inv4_p[f"a{b}"][0], cy0 + inv4_p[f"a{b}"][1]), l_slots[b], f"s{base_bit + b}")
                drop_to_track((cx0 + inv4_p[f"y{b}"][0], cy0 + inv4_p[f"y{b}"][1]), r_slots[b], f"s{base_bit + b}_n")
            ins = " ".join(f"s{base_bit + b}" for b in range(4))
            outs = " ".join(f"s{base_bit + b}_n" for b in range(4))
            sp_inst.append(f"X{kind}_{ox}_{oy} {ins} {outs} vdd vss rf_inv4_cell")

        elif kind == "bclk":
            bid = int(payload)
            cell.insert(db.CellInstArray(bclk_c.cell_index(), db.Trans(cx0, cy0)))
            b_lits = (
                "s7_n",
                "s6" if (bid & 4) else "s6_n",
                "s5" if (bid & 2) else "s5_n",
                "s4" if (bid & 1) else "s4_n",
            )
            for k_i, blit in enumerate(b_lits):
                drop_to_track((cx0 + bclk_p[f"b{k_i}"][0], cy0 + bclk_p[f"b{k_i}"][1]), l_slots[k_i], blit)
            drop_to_track((cx0 + bclk_p["phi1"][0], cy0 + bclk_p["phi1"][1]), l_slots[4], "phi1")
            drop_to_track((cx0 + bclk_p["phi2"][0], cy0 + bclk_p["phi2"][1]), l_slots[5], "phi2")
            if kind == "bclk":
                r1_slot = r_slots[0] if n_rows == 2 else r_slots[1]
                r2_slot = r_slots[1] if n_rows == 2 else r_slots[2]
            drop_to_track((cx0 + bclk_p["phi1_g"][0], cy0 + bclk_p["phi1_g"][1]), r1_slot, f"phi1_b{bid}")
            drop_to_track((cx0 + bclk_p["phi2_g"][0], cy0 + bclk_p["phi2_g"][1]), r2_slot, f"phi2_b{bid}")
            sp_inst.append(
                f"Xbclk_{bid}_{ox}_{oy} {' '.join(b_lits)} phi1 phi2 en_b{bid}_{ox}_{oy} "
                f"phi1_b{bid} phi2_b{bid} vdd vss rf_bank_clk_cell"
            )

        else:
            tag, bid, lits, is_ref = payload
            cell.insert(db.CellInstArray(cbr_c.cell_index(), db.Trans(cx0, cy0)))
            for k_i, alit in enumerate(lits):
                drop_to_track((cx0 + cbr_p[f"a{k_i}"][0], cy0 + cbr_p[f"a{k_i}"][1]), l_slots[k_i], alit)
            drop_to_track((cx0 + cbr_p["phi1"][0], cy0 + cbr_p["phi1"][1]), l_slots[4], f"phi1_b{bid}")
            drop_to_track((cx0 + cbr_p["phi2"][0], cy0 + cbr_p["phi2"][1]), l_slots[5], f"phi2_b{bid}")
            sup_tr = "vref" if is_ref else "vdut"
            sup_net = "v_cbcm_ref" if is_ref else "v_cbcm_dut"
            drop_to_track((cx0 + cbr_p["vsup"][0], cy0 + cbr_p["vsup"][1]), r_slots[0], sup_tr)

            d_pt = (cx0 + cbr_p["drain"][0], cy0 + cbr_p["drain"][1])
            d_slot = r_slots[1]
            if emit_branch_drains_north:
                d_north = (d_slot, top_y + 1_600)
                p.route(L_M3, [d_pt, (d_slot, d_pt[1])], 400)
                p.via_stack(d_slot, d_pt[1], 42, 46, pad=600)
                p.route(L_M4, [(d_slot, d_pt[1]), d_north], 440)
                p.via_stack(d_north[0], d_north[1], 42, 46, pad=600)
                drains[tag] = d_north
            else:
                drop_to_track(d_pt, d_slot, f"nd_{tag}")
                drains[tag] = (d_slot, tracks_y[f"nd_{tag}"])

            lit_nets = ["vdd" if x == "vdd" else x for x in lits]
            sp_inst.append(
                f"Xcbr_{tag} {' '.join(lit_nets)} phi1_b{bid} phi2_b{bid} "
                f"{sup_net} nd_{tag} vdd vss cbcm_sel_branch"
            )

    for tname, xs in track_spans.items():
        if len(xs) >= 2:
            ty = tracks_y[tname]
            rw = 580 if tname in ("vss", "vdd", "vdut", "vref") else 380
            p.route(L_M3, [(min(xs), ty), (max(xs), ty)], rw)

    return {
        "tracks_y": tracks_y,
        "west_pins": {k: (ox, ty) for k, ty in tracks_y.items()},
        "drains": drains,
        "bbox": (ox, oy, grid_right, top_y + (2_000 if emit_branch_drains_north else 0)),
        "subckt_defs": [*inv4_sp, "", *bclk_sp, "", *cbr_sp],
        "inst_spice": sp_inst,
    }
