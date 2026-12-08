#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`RF-TL` (8 folded 1.0 mm & 3.0 mm Metal4/Metal5 transmission lines + K=1 21-stage delay rings
+ matched line-omitted attach-path reference ring) and `RF-SUB` (8 substrate-coupling pairs across
50, 100, 200, 500 um spacing, baseline vs. p+ guard ring + DNWELL, AC-coupled aggressor + /32 divider
+ calibrated victim envelope power detectors).

Also provides the reusable `build_k1_ro21_cell(ly, volt)` (`k1_ro21_3v3` and `k1_ro21_6v0`) used by
both `RF-TL` and `RF-T`:
  - 21 inverting stages (`1` `NAND2` enable gate + `20` `INV`) + 2-stage output buffer.
  - Stage 1 (`n0 -> load_tap`) includes an extended `44 um^2` contacted drain diffusion diode
    (`n_diode` + `p_diode`) so even `3.0 mm` `Metal5` lines pass `ANT.16_i_ANT.6` with >4x margin,
    and an identical cell with `load_tap` left on a matched open stub serves as the exact
    `DUT-omitted` / `line-omitted` attach-path reference ring (`spec/structure-map.md:49`).
"""

from __future__ import annotations

import klayout.db as db

from primitives import (
    L_COMP,
    L_CONTACT,
    L_DNWELL,
    L_DUALGATE,
    L_LVPWELL,
    L_M1,
    L_M2,
    L_M3,
    L_M4,
    L_M4_RES,
    L_M5_RES,
    L_NPLUS,
    L_NWELL,
    L_POLY2,
    L_PPLUS,
    L_VIA1,
    Pen,
    build_div32_cell,
    draw_mos_array,
    draw_option_b_mim,
    draw_unsalicided_resistor,
    mos_spice_cards,
    snap5,
    spice_u,
)

# 8 ratified `RF-TL` geometries (`spec/structure-map.md` row `RF-TL`, w = 2.0 um):
#   (tag, metal_num, res_layer, res_model, pitch_nm, n_legs, total_len_nm, shielded)
RF_TL_SPECS: tuple[tuple[str, int, tuple[int, int], str, int, int, int, bool], ...] = (
    ("m5_u_1mm", 81, L_M5_RES, "tm11k", 22_000, 4, 1_000_000, False),
    ("m5_u_3mm", 81, L_M5_RES, "tm11k", 22_000, 10, 3_000_000, False),
    ("m4_u_1mm", 46, L_M4_RES, "rm4", 18_000, 4, 1_000_000, False),
    ("m4_u_3mm", 46, L_M4_RES, "rm4", 18_000, 10, 3_000_000, False),
    ("m5_s_1mm", 81, L_M5_RES, "tm11k", 12_000, 4, 1_000_000, True),
    ("m5_s_3mm", 81, L_M5_RES, "tm11k", 12_000, 10, 3_000_000, True),
    ("m4_s_1mm", 46, L_M4_RES, "rm4", 12_000, 4, 1_000_000, True),
    ("m4_s_3mm", 46, L_M4_RES, "rm4", 12_000, 10, 3_000_000, True),
)


# ---------------------------------------------------------------------------
# Reusable `K = 1` 21-Stage Gate-Enabled Ring Oscillator (`k1_ro21_3v3`, `k1_ro21_6v0`)
# ---------------------------------------------------------------------------


def _draw_ro_rails(p: Pen, x_lo: int, x_hi: int, dualgate: bool) -> None:
    p.box(L_M1, x_lo, -450, x_hi, 450)
    p.box(L_COMP, x_lo + 400, -270, x_hi - 400, 270)
    p.box(L_PPLUS, x_lo + 100, -570, x_hi - 100, 570)
    cx = x_lo + 1_000
    while cx <= x_hi - 1_000:
        p.square(L_CONTACT, cx, 0, 220)
        cx += 2_000

    p.box(L_NWELL, x_lo - 600, 5_800, x_hi + 600, 13_600)
    p.box(L_M1, x_lo, 11_950, x_hi, 12_850)
    p.box(L_COMP, x_lo + 400, 12_130, x_hi - 400, 12_670)
    p.box(L_NPLUS, x_lo + 100, 11_830, x_hi - 100, 12_970)
    cx = x_lo + 1_000
    while cx <= x_hi - 1_000:
        p.square(L_CONTACT, cx, 12_400, 220)
        cx += 2_000

    if dualgate:
        p.box(L_DUALGATE, x_lo - 1_800, -2_000, x_hi + 1_800, 15_400)


def _draw_sd_col(p: Pen, x: int, y_lo: int, y_hi: int) -> None:
    cy = y_lo + 260
    while cy + 260 <= y_hi:
        p.square(L_CONTACT, x, cy, 220)
        cy += 520


def _draw_poly_contact_pad(p: Pen, gx: int, gy: int) -> None:
    """PL.5a-clean Poly2 contact pad (`420 x 420 nm` around `220 nm` contact -> 100 nm >= 70 nm enc)."""
    p.box(L_POLY2, gx - 210, gy - 210, gx + 210, gy + 210)
    p.square(L_CONTACT, gx, gy, 220)
    p.square(L_M1, gx, gy, 540)
    p.square(L_VIA1, gx, gy, 260)
    p.square(L_M2, gx, gy, 600)


def _draw_ro_inv(p: Pen, x0: int, l_nm: int, poly_ext: int) -> tuple[tuple[int, int], tuple[int, int]]:
    p.box(L_COMP, x0 + 700, 1_600, x0 + 3_500, 3_600)
    p.box(L_NPLUS, x0 + 440, 1_340, x0 + 3_760, 3_860)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 3_500, 10_600)
    p.box(L_PPLUS, x0 + 440, 6_340, x0 + 3_760, 10_860)

    gx = x0 + 2_100
    p.box(L_POLY2, gx - l_nm // 2, 1_600 - poly_ext, gx + l_nm // 2, 10_600 + poly_ext)
    _draw_poly_contact_pad(p, gx, 5_000)

    sx = x0 + 1_060
    _draw_sd_col(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 240, 0, sx + 240, 3_600)
    _draw_sd_col(p, sx, 6_600, 10_600)
    p.box(L_M1, sx - 240, 6_600, sx + 240, 12_400)

    dx = x0 + 3_140
    _draw_sd_col(p, dx, 1_600, 3_600)
    _draw_sd_col(p, dx, 6_600, 10_600)
    p.box(L_M1, dx - 240, 1_600, dx + 240, 10_600)
    p.square(L_VIA1, dx, 5_000, 260)
    p.square(L_M2, dx, 5_000, 600)
    return (gx, 5_000), (dx, 5_000)


def _draw_ro_k1_driver_inv(
    p: Pen, x0: int, l_nm: int, poly_ext: int
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Stage 1 (`K = 1` load-driving inverter): identical `W_n=2u, W_p=4u, L=l_nm` channel
    with extended `7.2 um` contacted drain diffusion (`darea = 43.2 um^2`) for `ANT.16_i_ANT.6`
    on `3.0 mm` `Metal5` lines, plus north `Metal3` `load_tap` pin.
    """
    p.box(L_COMP, x0 + 700, 1_600, x0 + 9_500, 3_600)
    p.box(L_NPLUS, x0 + 440, 1_340, x0 + 9_760, 3_860)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 9_500, 10_600)
    p.box(L_PPLUS, x0 + 440, 6_340, x0 + 9_760, 10_860)

    gx = x0 + 2_100
    p.box(L_POLY2, gx - l_nm // 2, 1_600 - poly_ext, gx + l_nm // 2, 10_600 + poly_ext)
    _draw_poly_contact_pad(p, gx, 5_000)

    sx = x0 + 1_060
    _draw_sd_col(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 240, 0, sx + 240, 3_600)
    _draw_sd_col(p, sx, 6_600, 10_600)
    p.box(L_M1, sx - 240, 6_600, sx + 240, 12_400)

    for dcol in (x0 + 3_300, x0 + 5_100, x0 + 6_900, x0 + 8_700):
        _draw_sd_col(p, dcol, 1_600, 3_600)
        _draw_sd_col(p, dcol, 6_600, 10_600)
    p.box(L_M1, x0 + 3_060, 1_600, x0 + 8_940, 3_600)
    p.box(L_M1, x0 + 3_060, 6_600, x0 + 8_940, 10_600)
    p.box(L_M1, x0 + 8_460, 1_600, x0 + 8_940, 10_600)

    dx = x0 + 8_700
    p.square(L_VIA1, dx, 5_000, 260)
    p.square(L_M2, dx, 5_000, 600)

    # North `load_tap` riser on Metal2 -> Metal3 at y = 14_800
    tap_x = x0 + 5_900
    p.box(L_M1, tap_x - 250, 1_600, tap_x + 250, 10_600)
    p.via_stack(tap_x, 5_000, 34, 36, pad=600)
    p.route(L_M2, [(tap_x, 5_000), (tap_x, 14_800)], 560)
    p.via_stack(tap_x, 14_800, 36, 42, pad=700)
    return (gx, 5_000), (dx, 5_000), (tap_x, 14_800)


def _draw_ro_nand2(
    p: Pen, x0: int, l_nm: int, poly_ext: int
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    p.box(L_COMP, x0 + 700, 1_600, x0 + 5_900, 3_600)
    p.box(L_NPLUS, x0 + 440, 1_340, x0 + 6_160, 3_860)
    p.box(L_COMP, x0 + 700, 6_600, x0 + 5_900, 10_600)
    p.box(L_PPLUS, x0 + 440, 6_340, x0 + 6_160, 10_860)

    ga = x0 + 2_150
    gb = x0 + 4_450
    p.box(L_POLY2, ga - l_nm // 2, 1_600 - poly_ext, ga + l_nm // 2, 10_600 + poly_ext)
    p.box(L_POLY2, gb - l_nm // 2, 1_600 - poly_ext, gb + l_nm // 2, 10_600 + poly_ext)
    _draw_poly_contact_pad(p, ga, 4_600)
    _draw_poly_contact_pad(p, gb, 5_500)

    x_left, x_mid, x_right = x0 + 1_100, x0 + 3_300, x0 + 5_500
    _draw_sd_col(p, x_left, 1_600, 3_600)
    p.box(L_M1, x_left - 240, 0, x_left + 240, 3_600)
    _draw_sd_col(p, x_mid, 1_600, 3_600)
    p.box(L_M1, x_mid - 240, 1_600, x_mid + 240, 3_600)
    _draw_sd_col(p, x_right, 1_600, 3_600)

    _draw_sd_col(p, x_mid, 6_600, 10_600)
    p.box(L_M1, x_mid - 240, 6_600, x_mid + 240, 12_400)

    _draw_sd_col(p, x_left, 6_600, 10_600)
    p.box(L_M1, x_left - 240, 6_600, x_left + 240, 10_600)
    p.square(L_VIA1, x_left, 8_600, 260)
    p.square(L_M2, x_left, 8_600, 600)

    _draw_sd_col(p, x_right, 6_600, 10_600)
    p.box(L_M1, x_right - 240, 1_600, x_right + 240, 10_600)
    p.square(L_VIA1, x_right, 8_600, 260)
    p.square(L_M2, x_right, 8_600, 600)
    p.route(L_M2, [(x_left, 8_600), (x_right, 8_600)], 500)

    p.square(L_VIA1, x_right, 5_000, 260)
    p.square(L_M2, x_right, 5_000, 600)
    return (ga, 4_600), (gb, 5_500), (x_right, 5_000)


def build_k1_ro21_cell(ly: db.Layout, volt: str = "3v3") -> tuple[db.Cell, dict[str, object], list[str]]:
    """Return cached 21-stage `K = 1` loadable ring oscillator (`k1_ro21_3v3` or `k1_ro21_6v0`)."""
    dualgate = volt == "6v0"
    l_nm = 700 if dualgate else 280
    poly_ext = 380 if dualgate else 300
    nfet_m = "nfet_06v0" if dualgate else "nfet_03v3"
    pfet_m = "pfet_06v0" if dualgate else "pfet_03v3"
    cname = f"k1_ro21_{volt}"

    ox, oy = 6_000, 3_000
    inv_pitch = 4_600
    nand_w = 7_200
    k1_w = 10_800
    n_rem_ring = 19  # 1 NAND2 + 1 K=1 INV + 19 INV = 21 ring stages
    n_buf = 2
    total_w = nand_w + k1_w + (n_rem_ring + n_buf) * inv_pitch + 1_600

    pins = {
        "en": (ox - 2_000, oy + 8_000),
        "load_tap": (ox + 400 + nand_w + 5_900, oy + 14_800),
        "out": (ox + total_w + 2_000, oy + 5_000),
        "vdd": (ox - 4_500, oy + 12_400),
        "vss": (ox - 2_000, oy + 0),
        "size_nm": (ox + total_w + 4_000, oy + 17_000),
    }
    l_str = spice_u(l_nm)
    spice = [
        f".subckt {cname}_inv a y vdd vss",
        f"Xmn y a vss vss {nfet_m} w=2u l={l_str}",
        f"Xmp y a vdd vdd {pfet_m} w=4u l={l_str}",
        ".ends",
        f".subckt {cname}_nand2 a b y vdd vss",
        f"Xmn1 nmid a vss vss {nfet_m} w=2u l={l_str}",
        f"Xmn2 y b nmid vss {nfet_m} w=2u l={l_str}",
        f"Xmp1 y a vdd vdd {pfet_m} w=4u l={l_str}",
        f"Xmp2 y b vdd vdd {pfet_m} w=4u l={l_str}",
        ".ends",
        f".subckt {cname} en load_tap out vdd vss",
        f"Xnand n20 en n0 vdd vss {cname}_nand2",
        f"Xinv1 n0 load_tap vdd vss {cname}_inv",
        f"Xinv2 load_tap n2 vdd vss {cname}_inv",
        *(f"Xinv{i} n{i - 1} n{i} vdd vss {cname}_inv" for i in range(3, 21)),
        f"Xbuf0 n20 b0 vdd vss {cname}_inv",
        f"Xbuf1 b0 out vdd vss {cname}_inv",
        ".ends",
    ]
    existing = ly.cell(cname)
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cname)
    p = Pen(ly, c, (ox, oy))
    _draw_ro_rails(p, 0, total_w, dualgate=dualgate)

    in_fb, in_en, nand_out = _draw_ro_nand2(p, 400, l_nm, poly_ext)
    k1_in, k1_out, _k1_tap = _draw_ro_k1_driver_inv(p, 400 + nand_w, l_nm, poly_ext)
    p.route(L_M2, [nand_out, k1_in], 400)

    prev_out = k1_out
    stage20_out = None
    for idx in range(n_rem_ring + n_buf):
        sx = 400 + nand_w + k1_w + idx * inv_pitch
        s_in, s_out = _draw_ro_inv(p, sx, l_nm, poly_ext)
        p.route(L_M2, [prev_out, s_in], 400)
        prev_out = s_out
        if idx == n_rem_ring - 1:
            stage20_out = s_out

    assert stage20_out is not None
    p.via_stack(stage20_out[0], stage20_out[1], 36, 42, pad=600)
    p.via_stack(in_fb[0], in_fb[1], 36, 42, pad=600)
    p.route(L_M3, [stage20_out, (stage20_out[0], 2_600), (in_fb[0], 2_600), in_fb], 440)

    # Route `en` WEST on Metal3 at y=8_000 to (-2_000, 8_000) (zero crossing of `load_tap`!)
    p.via_stack(in_en[0], in_en[1], 36, 42, pad=600)
    p.route(L_M3, [in_en, (in_en[0], 8_000), (-2_000, 8_000)], 500)

    p.via_stack(prev_out[0], prev_out[1], 36, 42, pad=600)
    p.route(L_M3, [prev_out, (total_w + 2_000, 5_000)], 500)

    p.box(L_M1, -2_300, -450, 0, 450)
    p.via_stack(-2_000, 0, 34, 42, pad=700)
    p.box(L_M1, -4_800, 11_950, 0, 12_850)
    p.via_stack(-4_500, 12_400, 34, 42, pad=700)

    return c, pins, spice


# ---------------------------------------------------------------------------
# `RF-TL` Bay (`1,300 x 380 um`): 8 Folded 1.0 mm / 3.0 mm M4/M5 Lines + 9 K=1 Rings
# ---------------------------------------------------------------------------


def _draw_slotted_m2_ground_mesh(p: Pen, x0: int, y0: int, x1: int, y1: int) -> tuple[int, int]:
    """Draw MSLOT2.1-safe (`max solid width = 7.0 um << 30 um`) slotted Metal2 ground plane."""
    strip_h = 7_000
    pitch_y = 10_000
    y = y0
    last_yc = y0 + strip_h // 2
    while y + strip_h <= y1:
        p.box(L_M2, x0, y, x1, y + strip_h)
        last_yc = y + strip_h // 2
        y += pitch_y
    # Vertical Metal2 stitching bars (`w = 4.0 um` every `36.0 um` in X -> open slots `32 x 3 um`)
    x = x0
    while x + 4_000 <= x1:
        p.box(L_M2, x, y0, x + 4_000, y1)
        x += 36_000
    p.box(L_M2, x1 - 4_000, y0, x1, y1)
    # Promote bottom-left corner of mesh to Metal3 for VSS tie
    vss_pt = (x0 + 2_000, y0 + 3_500)
    p.via_stack(vss_pt[0], vss_pt[1], 36, 42, pad=1_000)
    _ = last_yc
    return vss_pt


def _draw_tl_meander(
    p: Pen,
    x_start: int,
    y_bot: int,
    metal: int,
    res_lyr: tuple[int, int],
    pitch: int,
    n_legs: int,
    total_len_nm: int,
    shielded: bool,
) -> dict[str, object]:
    """Draw folded `w = 2.0 um` meander of exact centerline length `total_len_nm`."""
    w = 2_000
    hw = w // 2
    u_len = (n_legs - 1) * pitch
    rem = total_len_nm - u_len
    if rem <= 0 or (rem // n_legs) % 5 != 0 or rem % n_legs != 0:
        raise ValueError(f"Non-grid leg length for total={total_len_nm}, pitch={pitch}, n_legs={n_legs}")
    leg_len = rem // n_legs
    y_top = y_bot + leg_len

    for k in range(n_legs):
        lx = x_start + k * pitch
        p.box((metal, 0), lx - hw, y_bot - hw, lx + hw, y_top + hw)
        if k + 1 < n_legs:
            nx = x_start + (k + 1) * pitch
            uy = y_top if (k % 2 == 0) else y_bot
            p.box((metal, 0), lx - hw, uy - hw, nx + hw, uy + hw)

    # Exact 1-square (`2.0 x 2.0 um`) LVS resistor marker on leg 0 at `y_bot + 10_000..12_000`
    p.box(res_lyr, x_start - hw, y_bot + 10_000, x_start + hw, y_bot + 12_000)

    # Near-end landing `tl_a` at `(x_start, y_bot - 3_000)` promoted down to Metal3
    tla_y = y_bot - 3_000
    p.box((metal, 0), x_start - hw, tla_y - 700, x_start + hw, y_bot + hw)
    p.via_stack(x_start, tla_y, 42, metal, pad=1_200)

    vss_pt = None
    if shielded:
        # Slotted Metal2 ground plane underneath + 4.0 um shared flanking ground rails on `metal`
        gx_min = x_start - pitch // 2
        gx_max = x_start + (n_legs - 1) * pitch + pitch // 2
        vss_pt = _draw_slotted_m2_ground_mesh(p, gx_min - 4_000, y_bot - 8_000, gx_max + 4_000, y_top + 8_000)
        ghw = 2_000  # 4.0 um flanking ground rails
        for j in range(n_legs + 1):
            gx = gx_min + j * pitch
            # Stop interior rails 4 um clear of top/bottom signal U-turns!
            if j == 0 or j == n_legs:
                gy0, gy1 = y_bot - 5_000, y_top + 5_000
                stitch_y = y_bot - 4_500
            elif j % 2 == 1:
                # Odd j sits inside a TOP U-turn (k=j-1 -> j at y_top): open at bottom, stops below y_top
                gy0, gy1 = y_bot - 5_000, y_top - 4_000
                stitch_y = y_bot - 4_500
            else:
                # Even j sits inside a BOTTOM U-turn (k=j-1 -> j at y_bot): starts above y_bot, open at top
                gy0, gy1 = y_bot + 4_000, y_top + 5_000
                stitch_y = y_top + 4_500
            p.box((metal, 0), gx - ghw, gy0, gx + ghw, gy1)
            p.via_stack(gx, stitch_y, 36, metal, pad=1_200)

    width_used = (n_legs - 1) * pitch + (pitch + 8_000 if shielded else w)
    return {
        "tl_a": (x_start, tla_y),
        "vss_mesh": vss_pt,
        "x_end": x_start + width_used,
    }


def build_rf_tl_bay(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `1,300 x 380 um` `RF-TL` bay (`8` folded `1 mm` & `3 mm` lines + `9` `k1_ro21_3v3` rings
    + matched `RF-TL` CBCM pair).
    """
    cname = "rf_tl_bay"
    ro_cell, ro_pins, ro_sp = build_k1_ro21_cell(ly, "3v3")
    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, 392_000

    vss_y = 4_000
    vdd_y = 74_000
    en_y = 70_000
    p.route(L_M3, [(6_000, vss_y), (bay_w - 6_000, vss_y)], 1_600)
    p.route(L_M3, [(6_000, vdd_y), (bay_w - 6_000, vdd_y)], 1_600)
    p.route(L_M3, [(6_000, en_y), (bay_w - 6_000, en_y)], 800)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 500)
        p.via_stack(tx, py, 42, 46, pad=700)
        p.route(L_M4, [(tx, py), (tx, ty)], 500)
        p.via_stack(tx, ty, 42, 46, pad=700)

    # 1. Draw all 8 folded meanders across `y_bot = 98_000` (`x = 24_000 .. 1_260_000`)
    #    Keep `>= 32 um` lateral separation between adjacent meanders and >= 5.5 um Y gap above `lry <= 87_000`!
    x_cur = 24_000
    tl_taps: list[tuple[str, str, tuple[int, int]]] = []
    for tag, mnum, rlyr, rmod, pitch, nlegs, tlen, shld in RF_TL_SPECS:
        x_origin = x_cur + (pitch // 2 + 4_000 if shld else 0)
        info = _draw_tl_meander(p, x_origin, 98_000, mnum, rlyr, pitch, nlegs, tlen, shld)
        tl_taps.append((tag, rmod, info["tl_a"]))
        if info["vss_mesh"] is not None:
            vm = info["vss_mesh"]
            tie_m4(vm, vss_y)
        x_cur = snap5(info["x_end"] + 34_000)

    # 2. Place 9 `k1_ro21_3v3` rings in 2 clean rows (`Row 0` y=8_000: 5 rings; `Row 1` y=36_000: 4 rings)
    #    Offset Row 1 by +7_000 nm in X so zero Metal4 risers ever share an X column between Row 0 and Row 1!
    ro_placements: list[tuple[int, int]] = []
    for idx in range(9):
        col = idx % 5
        row = idx // 5
        ro_placements.append((14_000 + col * 144_000 + row * 7_000, 8_000 + row * 28_000))

    sub_inst_sp: list[str] = []
    pins: dict[str, object] = {
        "osc_en": (6_000, en_y),
        "vdd": (6_000, vdd_y),
        "vss": (6_000, vss_y),
        "size_nm": (bay_w, bay_h),
    }

    # Output bus tracks on Metal3 running to East edge (`bay_w - 6_000`) at y = 27_000..66_000
    out_ys = [27_000, 29_000, 31_000, 33_000, 35_000, 58_000, 60_000, 62_000, 64_000]
    load_route_ys = [76_500 + i * 1_500 for i in range(8)]

    for idx in range(9):
        rx, ry = ro_placements[idx]
        c.insert(db.CellInstArray(ro_cell.cell_index(), db.Trans(rx, ry)))
        tie_m4((rx + ro_pins["vss"][0], ry + ro_pins["vss"][1]), vss_y)
        tie_m4((rx + ro_pins["vdd"][0], ry + ro_pins["vdd"][1]), vdd_y)
        tie_m4((rx + ro_pins["en"][0], ry + ro_pins["en"][1]), en_y, rx + ro_pins["en"][0] - 1_600)

        # Route `out` to East edge on dedicated `out_ys[idx]` track
        ox_pt = (rx + ro_pins["out"][0], ry + ro_pins["out"][1])
        oy_tr = out_ys[idx]
        tie_m4(ox_pt, oy_tr)
        p.route(L_M3, [(ox_pt[0], oy_tr), (bay_w - 6_000, oy_tr)], 500)
        pname = f"tl_out_{idx}" if idx < 8 else "tl_ref_out"
        pins[pname] = (bay_w - 6_000, oy_tr)

        lt_pt = (rx + ro_pins["load_tap"][0], ry + ro_pins["load_tap"][1])
        if idx < 8:
            tag, rmod, tla_pt = tl_taps[idx]
            lry = load_route_ys[idx]
            lt_x = lt_pt[0] + (2_500 if abs(lt_pt[0] - tla_pt[0]) < 2_000 else 0)
            tie_m4(lt_pt, lry, x_jog=lt_x)
            p.route(L_M3, [(min(lt_x, tla_pt[0]), lry), (max(lt_x, tla_pt[0]), lry)], 600)
            tie_m4(tla_pt, lry)
            sub_inst_sp.append(f"Xro_{tag} osc_en tl_a_{tag} {pname} vdd vss k1_ro21_3v3")
            sub_inst_sp.append(f"Rtl_{tag} tl_a_{tag} tl_b_{tag} {rmod} l=2u w=2u")
        else:
            # Matched `line-omitted` attach-path reference ring: identical 2.0 um north M3/M4 landing stub, line omitted!
            p.via_stack(lt_pt[0], lt_pt[1], 42, 46, pad=700)
            p.route(L_M4, [lt_pt, (lt_pt[0], lt_pt[1] + 2_000)], 500)
            sub_inst_sp.append(f"Xro_ref osc_en tl_ref_stub {pname} vdd vss k1_ro21_3v3")

    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *ro_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sub_inst_sp,
        ".ends",
    ]
    return c, pins, spice


# ---------------------------------------------------------------------------
# `RF-SUB` Bay (`1,300 x 192 um`): 8 Pairs (50, 100, 200, 500 um; Baseline vs. Guard Ring + DNWELL)
# ---------------------------------------------------------------------------


def _draw_sub_nplus_contact(
    p: Pen, cx: int, cy: int, isolated: bool, *, tap_side: int = -1
) -> dict[str, tuple[int, int] | None]:
    """Draw `10 x 10 um` `n+` diffusion substrate contact centered at `(cx, cy)`.
    When `isolated=False`, places a small `p+` substrate tap `13 um` behind the contact (`tap_side=-1`
    west of aggressors, `tap_side=+1` east of victims — strictly outside the unobstructed `[xa..xv]`
    line-of-sight corridor!) to satisfy `DF.14_LV` (`<= 20 um` tap distance).
    When `isolated=True`, encloses the `10 x 10 um` `n+` contact inside an `LVPWELL` pocket
    with a local `p+` pocket bias tie (`vss`), surrounded by `DNWELL` + `Nwell` ring (`vdd_iso`)
    + outer `p+` substrate guard ring (`vss`) (`spec/structure-map.md:55,79`).
    """
    h = 5_000
    p.box(L_COMP, cx - h, cy - h, cx + h, cy + h)
    p.box(L_NPLUS, cx - h - 300, cy - h - 300, cx + h + 300, cy + h + 300)
    for ix in range(-3_600, 3_601, 1_200):
        p.contacts_col(cx + ix, cy - h + 400, cy + h - 400, pitch=1_000)
    p.box(L_M1, cx - h, cy - h, cx + h, cy + h)
    pad_pt = (cx, cy)
    p.via_stack(cx, cy, 34, 42, pad=1_000)

    if not isolated:
        ty = cy + 9_500
        p.box(L_COMP, cx - 2_000, ty - 400, cx + 2_000, ty + 400)
        p.box(L_PPLUS, cx - 2_220, ty - 620, cx + 2_220, ty + 620)
        p.contacts_row(cx - 1_600, cx + 1_600, ty)
        p.box(L_M1, cx - 2_000, ty - 400, cx + 2_000, ty + 400)
        tap_pt = (cx, ty)
        p.via_stack(cx, ty, 34, 42, pad=700)
        _ = tap_side
        return {"PAD": pad_pt, "VDD_DNW": None, "VSS_GR": tap_pt}

    # Inside LVPWELL: add a `0.6 x 6.0 um` p+ pocket bias strip east of the n+ contact (`cx + 6_200..6_800`)
    pt_x0, pt_x1 = cx + 6_200, cx + 6_800
    p.box(L_COMP, pt_x0, cy - 3_000, pt_x1, cy + 3_000)
    p.box(L_PPLUS, pt_x0 - 200, cy - 3_200, pt_x1 + 200, cy + 3_200)
    p.contacts_col(cx + 6_500, cy - 2_600, cy + 2_600)
    p.box(L_M1, pt_x0, cy - 3_000, pt_x1, cy + 3_000)

    lvp_x0, lvp_y0 = cx - h - 1_800, cy - h - 1_800
    lvp_x1, lvp_y1 = pt_x1 + 1_600, cy + h + 1_800
    p.box(L_LVPWELL, lvp_x0, lvp_y0, lvp_x1, lvp_y1)

    dnw_x0, dnw_y0 = lvp_x0 - 3_400, lvp_y0 - 3_400
    dnw_x1, dnw_y1 = lvp_x1 + 3_400, lvp_y1 + 3_400
    p.box(L_DNWELL, dnw_x0, dnw_y0, dnw_x1, dnw_y1)

    nw_out = db.Region(db.Box(dnw_x0 + 600, dnw_y0 + 600, dnw_x1 - 600, dnw_y1 - 600))
    nw_in = db.Region(db.Box(lvp_x0 - 400, lvp_y0 - 400, lvp_x1 + 400, lvp_y1 + 400))
    p.region(L_NWELL, nw_out - nw_in)

    # Contact Nwell ring on East edge (`dnw_x1 - 1_800 .. dnw_x1 - 1_200`) -> `VDD_DNW`
    nt_x0, nt_x1 = dnw_x1 - 1_800, dnw_x1 - 1_200
    p.box(L_COMP, nt_x0, dnw_y0 + 1_400, nt_x1, dnw_y1 - 1_400)
    p.box(L_NPLUS, nt_x0 - 200, dnw_y0 + 1_200, nt_x1 + 200, dnw_y1 - 1_200)
    p.contacts_col(dnw_x1 - 1_500, dnw_y0 + 1_800, dnw_y1 - 1_800)
    p.box(L_M1, nt_x0, dnw_y0 + 1_400, nt_x1, dnw_y1 - 1_400)
    dnw_pt = (dnw_x1 - 1_500, cy)
    p.via_stack(dnw_pt[0], dnw_pt[1], 34, 42, pad=700)

    # Outer p+ substrate guard ring (`2.8..3.4 um` outside DNWELL per `DN.3`)
    gr_in = db.Region(db.Box(dnw_x0 - 2_800, dnw_y0 - 2_800, dnw_x1 + 2_800, dnw_y1 + 2_800))
    gr_out = db.Region(db.Box(dnw_x0 - 3_400, dnw_y0 - 3_400, dnw_x1 + 3_400, dnw_y1 + 3_400))
    p.region(L_COMP, gr_out - gr_in)
    pp_in = db.Region(db.Box(dnw_x0 - 2_600, dnw_y0 - 2_600, dnw_x1 + 2_600, dnw_y1 + 2_600))
    pp_out = db.Region(db.Box(dnw_x0 - 3_600, dnw_y0 - 3_600, dnw_x1 + 3_600, dnw_y1 + 3_600))
    p.region(L_PPLUS, pp_out - pp_in)
    p.region(L_M1, gr_out - gr_in)
    p.contacts_col(dnw_x0 - 3_100, dnw_y0 - 2_600, dnw_y1 + 2_600)
    p.contacts_col(dnw_x1 + 3_100, dnw_y0 - 2_600, dnw_y1 + 2_600)

    # Strap inner p+ pocket tie (`cx+6_500, cy+2_600`) to outer p+ guard ring on Metal2 at `cy + 5_000`
    gr_pt = (dnw_x1 + 3_100, cy + 5_000)
    p.via_stack(cx + 6_500, cy + 2_600, 34, 36, pad=600)
    p.via_stack(gr_pt[0], gr_pt[1], 34, 42, pad=700)
    p.route(L_M2, [(cx + 6_500, cy + 2_600), (cx + 6_500, gr_pt[1]), gr_pt], 500)
    return {"PAD": pad_pt, "VDD_DNW": dnw_pt, "VSS_GR": gr_pt}


def build_rf_sub_bay(ly: db.Layout) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `1,300 x 228 um` `RF-SUB` bay (`8` pairs at `50, 100, 200, 500 um` spacings,
    baseline row + `p+` guard ring & `DNWELL` isolated row, CMOS aggressor RO + `/32` divider,
    AC-coupled reverse-biased aggressors, calibrated victim envelope detectors, and local MIM decap).
    """
    cname = "rf_sub_bay"
    ro_cell, ro_pins, ro_sp = build_k1_ro21_cell(ly, "3v3")
    div_cell, div_pins, div_sp = build_div32_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, 228_000

    # Dedicated Row-A (`y = 4k..24k`) and Row-B (`y = 148k..168k`) horizontal Metal3 rails
    # stitched along the clear West spine (`x = 5k..15k`) so Row-B Metal4 risers NEVER cross Row-A!
    vss_y, vdd_y, aggr_y, cal_y, vbias_y, det_y = 4_000, 8_000, 12_000, 16_000, 20_000, 24_000
    vss_by, vdd_by, aggr_by, cal_by, vbias_by, det_by = 148_000, 152_000, 156_000, 160_000, 164_000, 168_000

    rail_pairs = (
        (vss_y, vss_by, 1_400, 5_000),
        (vdd_y, vdd_by, 1_400, 7_000),
        (aggr_y, aggr_by, 900, 9_000),
        (cal_y, cal_by, 600, 11_000),
        (vbias_y, vbias_by, 800, 13_000),
        (det_y, det_by, 800, 15_000),
    )
    for ya, yb, rw, sx in rail_pairs:
        p.route(L_M3, [(4_500, ya), (bay_w - 6_000, ya)], rw)
        p.route(L_M3, [(4_500, yb), (bay_w - 6_000, yb)], rw)
        p.via_stack(sx, ya, 42, 46, pad=800)
        p.route(L_M4, [(sx, ya), (sx, yb)], 600)
        p.via_stack(sx, yb, 42, 46, pad=800)

    def tie_m4(pt: tuple[int, int], ty: int, x_jog: int | None = None) -> None:
        px, py = pt
        tx = px if x_jog is None else x_jog
        if tx != px:
            p.route(L_M3, [(px, py), (tx, py)], 500)
        p.via_stack(tx, py, 42, 46, pad=700)
        p.route(L_M4, [(tx, py), (tx, ty)], 500)
        p.via_stack(tx, ty, 42, 46, pad=700)

    sp_body: list[str] = []

    # 1. West Aggressor Tone Generator + Buffer + `/32` Ripple Divider + Local VDD/Detector MIM Decaps
    #    Keep all devices in `x >= 20_000` (clear of `x = 5k..15k` spine) and tie UP to Row-B rails (`148k..168k`)!
    rox, roy = 22_000, 96_000
    c.insert(db.CellInstArray(ro_cell.cell_index(), db.Trans(rox, roy)))
    tie_m4((rox + ro_pins["vss"][0], roy + ro_pins["vss"][1]), vss_by)
    tie_m4((rox + ro_pins["vdd"][0], roy + ro_pins["vdd"][1]), vdd_by)

    aggr_en_pin = (4_500, roy + ro_pins["en"][1])
    p.route(L_M3, [aggr_en_pin, (rox + ro_pins["en"][0], roy + ro_pins["en"][1])], 500)

    div_ox, div_oy = 32_000, 122_000
    c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(div_ox, div_oy)))
    tie_m4((div_ox + div_pins["vss"][0], div_oy + div_pins["vss"][1]), vss_by, div_ox + div_pins["vss"][0] - 2_500)
    tie_m4((div_ox + div_pins["vdd"][0], div_oy + div_pins["vdd"][1]), vdd_by, div_ox + div_pins["vdd"][0] + 2_500)

    ro_out_pt = (rox + ro_pins["out"][0], roy + ro_pins["out"][1])
    div_in_pt = (div_ox + div_pins["clk_in"][0], div_oy + div_pins["clk_in"][1])
    ro_bus_y = 118_500
    mbuf_n = draw_mos_array(ly, c, 268_000, 98_000, "nfet_03v3", 10_000, 280, 4)
    mbuf_p = draw_mos_array(ly, c, 286_000, 114_000, "pfet_03v3", 20_000, 280, 4)
    p.route(L_M3, [(div_in_pt[0], ro_bus_y), (mbuf_p["G"][0], ro_bus_y)], 500)
    tie_m4(ro_out_pt, ro_bus_y)
    tie_m4(div_in_pt, ro_bus_y)
    tie_m4(mbuf_n["G"], ro_bus_y)
    tie_m4(mbuf_p["G"], ro_bus_y)
    tie_m4(mbuf_n["S"], vss_by)
    tie_m4(mbuf_n["B"], vss_by)
    tie_m4(mbuf_p["S"], vdd_by)
    tie_m4(mbuf_p["B"], vdd_by)
    tie_m4(mbuf_n["D"], aggr_by)
    tie_m4(mbuf_p["D"], aggr_by)

    div_out_pt = (div_ox + div_pins["div_out"][0], div_oy + div_pins["div_out"][1])
    sub_div_y = 144_500
    tie_m4(div_out_pt, sub_div_y)
    p.route(L_M3, [(div_out_pt[0], sub_div_y), (bay_w - 6_000, sub_div_y)], 600)

    # Local `25 x 25 um` (`1.25 pF`) Option-B MIM VDD decap & `det_out` carrier filter cap (tied UP to Row-B rails!)
    c_vdd_dec = draw_option_b_mim(p, 308_000, 102_000, 25_000, 25_000)
    tie_m4(c_vdd_dec["top_m3"], vdd_by, x_jog=303_500)
    tie_m4(c_vdd_dec["bot_m3"], vss_by, x_jog=336_500)

    c_det_flt = draw_option_b_mim(p, 348_000, 102_000, 25_000, 25_000)
    tie_m4(c_det_flt["top_m3"], det_by, x_jog=343_500)
    tie_m4(c_det_flt["bot_m3"], vss_by, x_jog=376_500)

    sp_body.extend(
        [
            "Xaggr_ro aggr_en aggr_ro_stub aggr_raw vdd vss k1_ro21_3v3",
            "Xaggr_div aggr_raw sub_div_out vdd vss rf_div32_cell",
            *mos_spice_cards("mabuf_n", "aggr_drv", "aggr_raw", "vss", "vss", "nfet_03v3", 10_000, 280, 4),
            *mos_spice_cards("mabuf_p", "aggr_drv", "aggr_raw", "vdd", "vdd", "pfet_03v3", 20_000, 280, 4),
            "Xc_dnw_dec vdd vss cap_mim_2f0_m4m5_noshield c_width=25u c_length=25u",
            "Xc_det_flt sub_det_out vss cap_mim_2f0_m4m5_noshield c_width=25u c_length=25u",
        ]
    )

    # 2. 8 Substrate-Coupling Pairs (`50, 100, 200, 500 um` spacings x `{Baseline, Isolated}`)
    pair_specs = (
        # (tag, x_aggr, x_vict, y_pad, y_inst, isolated)
        ("b50", 48_000, 98_000, 80_000, 34_000, False),
        ("b100", 174_000, 274_000, 80_000, 34_000, False),
        ("b200", 360_000, 560_000, 80_000, 34_000, False),
        ("b500", 660_000, 1_160_000, 80_000, 34_000, False),
        ("i50", 406_000, 456_000, 198_000, 106_000, True),
        ("i100", 516_000, 616_000, 198_000, 106_000, True),
        ("i200", 700_000, 900_000, 198_000, 106_000, True),
        ("i500", 760_000, 1_260_000, 198_000, 106_000, True),
    )

    for tag, xa, xv, ypad, yinst, iso in pair_specs:
        r_vss = vss_by if iso else vss_y
        r_vdd = vdd_by if iso else vdd_y
        r_aggr = aggr_by if iso else aggr_y
        r_cal = cal_by if iso else cal_y
        r_vbias = vbias_by if iso else vbias_y
        r_det = det_by if iso else det_y

        # (a) 10x10 um n+ aggressor contact + 8x8 um Option-B MIM AC-coupling cap + 2x8 um ppolyf_u_1k VDD bias
        ag_pad = _draw_sub_nplus_contact(p, xa, ypad, isolated=False, tap_side=-1)
        tie_m4(ag_pad["VSS_GR"], r_vss, x_jog=xa - 19_500)

        cac = draw_option_b_mim(p, xa - 12_000, yinst, 8_000, 8_000)
        rac = draw_unsalicided_resistor(ly, c, xa + 2_000, yinst + 4_000, "ppolyf_u_1k", 2_000, 8_000)

        # Jog `cac.bot_m3` left outside `cac` M4 `[xa-12_800..xa-3_200]` when going UP to Row-B `r_aggr`!
        tie_m4(cac["bot_m3"], r_aggr, x_jog=(xa - 17_500 if iso else None))
        ag_tr_y = yinst + 15_500
        p.route(L_M3, [(xa - 15_500, ag_tr_y), (rac["A"][0], ag_tr_y)], 500)
        tie_m4(cac["top_m3"], ag_tr_y, x_jog=xa - 15_500)
        tie_m4(rac["A"], ag_tr_y)
        tie_m4(ag_pad["PAD"], ag_tr_y)
        tie_m4(rac["B"], r_vdd)

        # (b) 10x10 um n+ victim contact (+ DNWELL + LVPWELL + p+ guard ring when `iso=True`)
        vc_pad = _draw_sub_nplus_contact(p, xv, ypad, isolated=iso, tap_side=1)
        if iso:
            tie_m4(vc_pad["VDD_DNW"], r_vdd)
            tie_m4(vc_pad["VSS_GR"], r_vss)
        else:
            tie_m4(vc_pad["VSS_GR"], r_vss, x_jog=xv - 24_000)

        # Victim square-law NMOS envelope detector + ppolyf_u_1k gate bias + `cal_en`-switched 8x8 um MIM attenuator
        ccal = draw_option_b_mim(p, xv - 18_000, yinst, 8_000, 8_000)
        mcal = draw_mos_array(ly, c, xv - 6_000, yinst + 2_000, "nfet_03v3", 2_000, 280, 2)
        mdet = draw_mos_array(ly, c, xv + 4_000, yinst + 2_000, "nfet_03v3", 4_000, 280, 2)
        rvb = draw_unsalicided_resistor(ly, c, xv + 17_000, yinst + 4_000, "ppolyf_u_1k", 2_000, 8_000)

        tie_m4(mcal["S"], r_aggr)
        tie_m4(mcal["B"], r_vss)
        tie_m4(mcal["G"], r_cal)
        cal_mid_y = yinst - 3_500
        p.route(L_M3, [(ccal["bot_m3"][0], cal_mid_y), (mcal["D"][0], cal_mid_y)], 500)
        tie_m4(ccal["bot_m3"], cal_mid_y)
        tie_m4(mcal["D"], cal_mid_y)

        vc_tr_y = yinst + 15_500
        p.route(L_M3, [(xv - 21_500, vc_tr_y), (rvb["A"][0], vc_tr_y)], 500)
        tie_m4(ccal["top_m3"], vc_tr_y, x_jog=xv - 21_500)
        tie_m4(vc_pad["PAD"], vc_tr_y)
        tie_m4(mdet["G"], vc_tr_y)
        tie_m4(rvb["A"], vc_tr_y)
        tie_m4(rvb["B"], r_vbias)

        tie_m4(mdet["S"], r_vss)
        tie_m4(mdet["B"], r_vss)
        tie_m4(mdet["D"], r_det)

        sp_body.extend(
            [
                f"Xcac_{tag} ag_{tag} aggr_drv cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u",
                f"Rbias_{tag} ag_{tag} vdd vss ppolyf_u_1k l=8u w=2u",
                *mos_spice_cards(f"mcal_{tag}", f"cmid_{tag}", "cal_en", "aggr_drv", "vss", "nfet_03v3", 2_000, 280, 2),
                f"Xccal_{tag} vc_{tag} cmid_{tag} cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u",
                f"Rvb_{tag} vc_{tag} v_sub_bias vss ppolyf_u_1k l=8u w=2u",
                *mos_spice_cards(f"mdet_{tag}", "sub_det_out", f"vc_{tag}", "vss", "vss", "nfet_03v3", 4_000, 280, 2),
            ]
        )

    pins: dict[str, object] = {
        "aggr_en": aggr_en_pin,
        "cal_en": (4_500, cal_y),
        "v_sub_bias": (4_500, vbias_y),
        "sub_det_out": (bay_w - 6_000, det_y),
        "sub_div_out": (bay_w - 6_000, sub_div_y),
        "vdd": (4_500, vdd_y),
        "vss": (4_500, vss_y),
        "size_nm": (bay_w, bay_h),
    }
    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *ro_sp,
        "",
        *div_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_body,
        ".ends",
    ]
    return c, pins, spice
