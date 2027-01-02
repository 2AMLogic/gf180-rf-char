#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""`RF-TL` (8 folded 1.0 mm & 3.0 mm Metal4/Metal5 transmission lines + K=1 21-stage delay rings
+ matched line-omitted attach-path reference ring) and `RF-SUB` (8 substrate-coupling pairs across
50, 100, 200, 500 um spacing, baseline vs. p+ guard ring + DNWELL, AC-coupled aggressor + /32 divider
+ calibrated victim envelope power detectors).

Also provides the reusable `build_k1_ro21_cell(ly, volt)` (`k1_ro21_3v3` and `k1_ro21_6v0`) used by
both `RF-TL` and `RF-T`:
  - 21 inverting stages (`1` `NAND2` enable gate + `20` `INV`) + 2-stage output buffer.
  - Stage 1 (`n0 -> load_tap`) includes an extended `43.2 um^2` contacted drain diffusion diode
    (`n_diode` + `p_diode`) so even `3.0 mm` `Metal5` lines pass `ANT.16_i_ANT.6` with >4x margin,
    and an identical cell with `load_tap` left on a matched open stub serves as the exact
    `DUT-omitted` / `line-omitted` attach-path reference ring (`spec/structure-map.md:49`).
"""

from __future__ import annotations

import sys
from functools import partial
from pathlib import Path

import klayout.db as db

# The original MVP generator loads this file as a sibling script. Family
# generators also import it as layout.rf_char_mvp.rf_tl_sub.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from layout.rf_char_mvp.primitives import (  # noqa: E402
    L_COMP,
    L_CONTACT,
    L_DNWELL,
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
    build_bank_clk_cell,
    build_div32_cell,
    build_inv4_cell,
    draw_cmos_rails_and_taps,
    draw_mos_array,
    draw_option_b_mim,
    draw_sd_contact_col,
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
    draw_sd_contact_col(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 240, 0, sx + 240, 3_600)
    draw_sd_contact_col(p, sx, 6_600, 10_600)
    p.box(L_M1, sx - 240, 6_600, sx + 240, 12_400)

    dx = x0 + 3_140
    draw_sd_contact_col(p, dx, 1_600, 3_600)
    draw_sd_contact_col(p, dx, 6_600, 10_600)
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
    draw_sd_contact_col(p, sx, 1_600, 3_600)
    p.box(L_M1, sx - 240, 0, sx + 240, 3_600)
    draw_sd_contact_col(p, sx, 6_600, 10_600)
    p.box(L_M1, sx - 240, 6_600, sx + 240, 12_400)

    for dcol in (x0 + 3_300, x0 + 5_100, x0 + 6_900, x0 + 8_700):
        draw_sd_contact_col(p, dcol, 1_600, 3_600)
        draw_sd_contact_col(p, dcol, 6_600, 10_600)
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
    draw_sd_contact_col(p, x_left, 1_600, 3_600)
    p.box(L_M1, x_left - 240, 0, x_left + 240, 3_600)
    draw_sd_contact_col(p, x_mid, 1_600, 3_600)
    p.box(L_M1, x_mid - 240, 1_600, x_mid + 240, 3_600)
    draw_sd_contact_col(p, x_right, 1_600, 3_600)

    draw_sd_contact_col(p, x_mid, 6_600, 10_600)
    p.box(L_M1, x_mid - 240, 6_600, x_mid + 240, 12_400)

    draw_sd_contact_col(p, x_left, 6_600, 10_600)
    p.box(L_M1, x_left - 240, 6_600, x_left + 240, 10_600)
    p.square(L_VIA1, x_left, 8_600, 260)
    p.square(L_M2, x_left, 8_600, 600)

    draw_sd_contact_col(p, x_right, 6_600, 10_600)
    p.box(L_M1, x_right - 240, 1_600, x_right + 240, 10_600)
    p.square(L_VIA1, x_right, 8_600, 260)
    p.square(L_M2, x_right, 8_600, 600)
    p.route(L_M2, [(x_left, 8_600), (x_right, 8_600)], 500)

    p.square(L_VIA1, x_right, 5_000, 260)
    p.square(L_M2, x_right, 5_000, 600)
    return (ga, 4_600), (gb, 5_500), (x_right, 5_000)


def build_k1_ro21_cell(
    ly: db.Layout, volt: str = "3v3", *, release_tap: bool = False, feedback_tap: bool = False
) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Reuse the 21-stage ring. RF-SUB takes its pre-driver input from the feedback wire."""
    dualgate = volt == "6v0"
    l_nm = 700 if dualgate else 280
    poly_ext = 380 if dualgate else 300
    nfet_m = "nfet_06v0" if dualgate else "nfet_03v3"
    pfet_m = "pfet_06v0" if dualgate else "pfet_03v3"
    cname = f"k1_ro21_{volt}"
    if release_tap:
        if dualgate:
            raise ValueError("the releasable RF-TL driver uses 3.3 V devices")
        cname += "_hiz"
    cell_name = f"{cname}_fb" if feedback_tap else cname

    ox, oy = 6_000, 3_000
    inv_pitch = 4_600
    nand_w = 7_200
    k1_w = 10_800
    n_rem_ring = 19  # 1 NAND2 + 1 K=1 INV + 19 INV = 21 ring stages
    n_buf = 2
    # The releasable ring's first receiver is a NAND2: a released (floating)
    # load tap must not bias a receiver into static conduction.
    rx_extra = nand_w - inv_pitch if release_tap else 0
    total_w = nand_w + k1_w + (n_rem_ring + n_buf) * inv_pitch + rx_extra + 1_600
    # n20 is the high-when-parked stage on the Metal3 NAND feedback route.
    # The same x position lands on the stage-1 drain riser in the loadable rings.
    tap_node = "n20" if feedback_tap else "load_tap"

    pins = {
        "en": (ox - 2_000, oy + 8_000),
        tap_node: (ox + 400 + nand_w + 5_900, oy + (2_600 if feedback_tap else 14_800)),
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
        f".subckt {cell_name} en {tap_node} out vdd vss",
        f"Xnand n20 en n0 vdd vss {cname}_nand2",
        *(
            [
                f"Xpullup load_tap n0 vdd vdd {pfet_m} w=4u l={l_str}",
                f"Xpulldown load_tap n0 foot vss {nfet_m} w=2u l={l_str}",
                f"Xfooter foot en vss vss {nfet_m} w=2u l={l_str}",
            ]
            if release_tap else [f"Xinv1 n0 load_tap vdd vss {cname}_inv"]
        ),
        (f"Xrx load_tap en n2 vdd vss {cname}_nand2" if release_tap
         else f"Xinv2 load_tap n2 vdd vss {cname}_inv"),
        *(f"Xinv{i} n{i - 1} n{i} vdd vss {cname}_inv" for i in range(3, 21)),
        f"Xbuf0 n20 b0 vdd vss {cname}_inv",
        f"Xbuf1 b0 out vdd vss {cname}_inv",
        ".ends",
    ]
    existing = ly.cell(cell_name)
    if existing is not None:
        return existing, pins, spice

    c = ly.create_cell(cell_name)
    p = Pen(ly, c, (ox, oy))
    draw_cmos_rails_and_taps(p, 0, total_w, dualgate=dualgate, nwell_ext=600, dualgate_ext=1_800)

    in_fb, in_en, nand_out = _draw_ro_nand2(p, 400, l_nm, poly_ext)
    k1_in, k1_out, _k1_tap = _draw_ro_k1_driver_inv(p, 400 + nand_w, l_nm, poly_ext)
    p.route(L_M2, [nand_out, k1_in], 400)

    prev_out = k1_out
    stage20_out = None
    for idx in range(n_rem_ring + n_buf):
        sx = 400 + nand_w + k1_w + idx * inv_pitch
        if release_tap and idx == 0:
            s_in, rx_en, s_out = _draw_ro_nand2(p, sx, l_nm, poly_ext)
            p.route(L_M2, [prev_out, (s_in[0], prev_out[1]), s_in], 400)
        else:
            sx += rx_extra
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

    if release_tap:
        # With en low the NAND holds n0 high (PMOS off). A second gate in
        # the driver's source diffusion now also opens the NMOS return.
        # The line stays hard-wired to the original K=1 drain.
        gx = 400 + nand_w + 1_580
        contact_x = gx - 300
        p.box(L_POLY2, gx - 140, 1_300, gx + 140, 4_290)
        p.box(L_POLY2, contact_x, 4_010, gx, 4_290)
        _draw_poly_contact_pad(p, contact_x, 4_150)
        p.route(L_M2, [(contact_x, 4_150), (contact_x, 850), (-2_000, 850), (-2_000, 8_000)], 400)
        p.via_stack(-2_000, 8_000, 36, 42, pad=600)
        # Extend the same Metal2 enable run to the receiver, below the tap riser.
        p.route(L_M2, [(contact_x, 850), (rx_en[0], 850), rx_en], 400)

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
    *,
    continuous_shield: bool = False,
) -> dict[str, object]:
    """Draw folded `w = 2.0 um` meander of exact LVS-extracted resistor length `total_len_nm`.

    The full `total_len_nm` serpentine body (`n_legs` vertical legs + `n_legs - 1` non-overlapping
    horizontal bridges, area = `w * total_len_nm`) is covered by `res_lyr` (`L_M4_RES` / `L_M5_RES`),
    with unmarked terminal landing caps at the driven near end (`tl_a`) and open far end (`tl_b`),
    so KLayout extracts the true `L = 1000u` / `3000u`, `W = 2u` resistance (`45 / 135 ohm` on M4).
    """
    w = 2_000
    hw = w // 2
    space = pitch - w
    u_len = (n_legs - 1) * space
    rem = total_len_nm - u_len
    if rem <= 0 or (rem // n_legs) % 5 != 0 or rem % n_legs != 0 or n_legs % 2 != 0:
        raise ValueError(f"Invalid meander geometry for total={total_len_nm}, pitch={pitch}, n_legs={n_legs}")
    leg_len = rem // n_legs
    y_top = y_bot + leg_len

    for lyr in ((metal, 0), res_lyr):
        for k in range(n_legs):
            lx = x_start + k * pitch
            p.box(lyr, lx - hw, y_bot, lx + hw, y_top)
            if k + 1 < n_legs:
                nx = x_start + (k + 1) * pitch
                uy0, uy1 = (y_top - w, y_top) if (k % 2 == 0) else (y_bot, y_bot + w)
                p.box(lyr, lx + hw, uy0, nx - hw, uy1)

    # Unmarked terminal caps abutting the marked meander ends (`k=0` bottom and `k=n_legs-1` bottom)
    tla_y = y_bot - 3_000
    p.box((metal, 0), x_start - hw, tla_y - 700, x_start + hw, y_bot)
    p.via_stack(x_start, tla_y, 42, metal, pad=1_200)
    x_last = x_start + (n_legs - 1) * pitch
    p.box((metal, 0), x_last - hw, y_bot - 2_000, x_last + hw, y_bot)

    vss_pt = None
    if shielded:
        # Slotted Metal2 ground plane underneath + 4.0 um shared flanking ground rails on `metal`
        gx_min = x_start - pitch // 2
        gx_max = x_start + (n_legs - 1) * pitch + pitch // 2
        if continuous_shield:
            # Continuous M2 under every leg and bend. Place foundry slot
            # marks under the intervening rails, clear of stitches and bends.
            p.box(L_M2, gx_min - 4_000, y_bot - 8_000, gx_max + 4_000, y_top + 8_000)
            for j in range(1, n_legs):
                slot_x = gx_min + j * pitch
                mid_y = snap5((y_top + y_bot) // 2)
                for lo, hi in ((y_bot + 6_000, mid_y - 6_000), (mid_y + 6_000, y_top - 6_000)):
                    p.box((36, 3), slot_x - 1_000, lo, slot_x + 1_000, hi)
            vss_pt = (gx_min - 2_000, y_bot - 4_500)
            p.via_stack(*vss_pt, 36, 42, pad=1_000)
        else:
            vss_pt = _draw_slotted_m2_ground_mesh(p, gx_min - 4_000, y_bot - 8_000, gx_max + 4_000, y_top + 8_000)
        ghw = 2_000  # 4.0 um flanking ground rails
        for j in range(n_legs + 1):
            gx = gx_min + j * pitch
            # Stop interior rails 4 um clear of top/bottom signal U-turns
            if j == 0 or j == n_legs:
                gy0, gy1 = y_bot - 5_000, y_top + 5_000
                stitch_y = y_bot - 4_500
            elif j % 2 == 1:
                gy0, gy1 = y_bot - 5_000, y_top - 4_000
                stitch_y = y_bot - 4_500
            else:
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
    """Build `1,300 x 392 um` `RF-TL` bay (`8` folded `1 mm` & `3 mm` lines + `9` `k1_ro21_3v3` rings)."""
    cname = "rf_tl_bay"
    ro_cell, ro_pins, ro_sp = build_k1_ro21_cell(ly, "3v3")
    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, 392_000

    vss_y = 4_000
    vdd_y = 69_000
    en_y = 66_500
    p.route(L_M3, [(6_000, vss_y), (bay_w - 6_000, vss_y)], 1_600)
    p.route(L_M3, [(6_000, vdd_y), (bay_w - 6_000, vdd_y)], 1_600)
    p.route(L_M3, [(6_000, en_y), (bay_w - 6_000, en_y)], 800)

    tie_m4 = partial(p.tie_m4, m3_width=500, m4_width=500, pad=700)

    # 1. Draw all 8 folded meanders across `y_bot = 92_000` (`x = 24_000 .. 1_260_000`)
    #    Keep `>= 32 um` lateral separation between adjacent meanders and >= 6.5 um Y gap above `lry <= 80_600`.
    x_cur = 24_000
    tl_taps: list[tuple[str, str, int, tuple[int, int]]] = []
    for tag, mnum, rlyr, rmod, pitch, nlegs, tlen, shld in RF_TL_SPECS:
        x_origin = x_cur + (pitch // 2 + 4_000 if shld else 0)
        info = _draw_tl_meander(p, x_origin, 92_000, mnum, rlyr, pitch, nlegs, tlen, shld)
        tl_taps.append((tag, rmod, tlen, info["tl_a"]))
        if info["vss_mesh"] is not None:
            vm = info["vss_mesh"]
            tie_m4(vm, vss_y)
        x_cur = snap5(info["x_end"] + 34_000)

    # 2. Place 9 `k1_ro21_3v3` rings in 2 clean rows (`Row 0` y=8_000: 5 rings; `Row 1` y=36_000: 4 rings)
    #    Offset Row 1 by +7_000 nm in X so zero Metal4 risers ever share an X column between Row 0 and Row 1.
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

    out_ys = [27_000, 29_000, 31_000, 33_000, 35_000, 58_000, 60_000, 62_000, 64_000]
    load_route_ys = [71_500 + i * 1_300 for i in range(8)]

    for idx in range(9):
        rx, ry = ro_placements[idx]
        c.insert(db.CellInstArray(ro_cell.cell_index(), db.Trans(rx, ry)))
        tie_m4((rx + ro_pins["vss"][0], ry + ro_pins["vss"][1]), vss_y)
        tie_m4((rx + ro_pins["vdd"][0], ry + ro_pins["vdd"][1]), vdd_y)
        tie_m4((rx + ro_pins["en"][0], ry + ro_pins["en"][1]), en_y, rx + ro_pins["en"][0] - 1_600)

        ox_pt = (rx + ro_pins["out"][0], ry + ro_pins["out"][1])
        oy_tr = out_ys[idx]
        tie_m4(ox_pt, oy_tr)
        p.route(L_M3, [(ox_pt[0], oy_tr), (bay_w - 6_000, oy_tr)], 500)
        pname = f"tl_out_{idx}" if idx < 8 else "tl_ref_out"
        pins[pname] = (bay_w - 6_000, oy_tr)

        lt_pt = (rx + ro_pins["load_tap"][0], ry + ro_pins["load_tap"][1])
        if idx < 8:
            tag, rmod, tlen, tla_pt = tl_taps[idx]
            lry = load_route_ys[idx]
            lt_x = lt_pt[0] + (2_500 if abs(lt_pt[0] - tla_pt[0]) < 2_000 else 0)
            tie_m4(lt_pt, lry, x_jog=lt_x)
            p.route(L_M3, [(min(lt_x, tla_pt[0]), lry), (max(lt_x, tla_pt[0]), lry)], 600)
            tie_m4(tla_pt, lry)
            sub_inst_sp.append(f"Xro_{tag} osc_en tl_a_{tag} {pname} vdd vss k1_ro21_3v3")
            sub_inst_sp.append(f"Rtl_{tag} tl_a_{tag} tl_b_{tag} {rmod} l={spice_u(tlen)} w=2u")
        else:
            # Matched `line-omitted` attach-path reference ring: identical 2.0 um north M3/M4 landing stub, line omitted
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
    p: Pen, cx: int, cy: int, isolated: bool, *, tap_side: int = -1, split_pocket: bool = False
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
    if split_pocket:
        pocket_pt = (cx + 6_500, cy + 2_600)
        p.via_stack(pocket_pt[0], pocket_pt[1], 34, 42, pad=600)
        p.via_stack(gr_pt[0], gr_pt[1], 34, 42, pad=700)
        return {"PAD": pad_pt, "VDD_DNW": dnw_pt, "VSS_GR": gr_pt, "VPW": pocket_pt}
    p.via_stack(cx + 6_500, cy + 2_600, 34, 36, pad=600)
    p.via_stack(gr_pt[0], gr_pt[1], 34, 42, pad=700)
    p.route(L_M2, [(cx + 6_500, cy + 2_600), (cx + 6_500, gr_pt[1]), gr_pt], 500)
    return {"PAD": pad_pt, "VDD_DNW": dnw_pt, "VSS_GR": gr_pt}


def build_rf_sub_bay(
    ly: db.Layout, *, standalone: bool = False, ac_victims: bool = False, quiet_vdd: bool = False
) -> tuple[db.Cell, dict[str, object], list[str]]:
    """Build `1,300 x 228 um` `RF-SUB` bay (`8` pairs at `50, 100, 200, 500 um` spacings,
    baseline row + `p+` guard ring & `DNWELL` isolated row, CMOS aggressor RO + `/32` divider,
    per-pair `dut_sel` (`0xC0..0xC7` / `0xE0..0xE7`) aggressor gating & victim detector pass-switch
    selection, AC-coupled reverse-biased aggressors, calibrated victim envelope detectors, and MIM decap).

    `standalone=True` builds the `rf_sub` cell of `layout/rf_passives` (the default output is
    unchanged). It adds the calibrator divider, a separate victim return `vss_q`, a separate
    isolated-pocket tie `v_pw_iso`, a dummy-load control enabled by `ctl_en`, and victim-side
    decoupling, and it moves `i500` to a third row so that no pair's line of sight holds another
    pair's contact. The standalone AC variant separates each detector's DC
    gate bias from the victim diffusion, including on the four baseline pairs.
    With quiet_vdd, one dedicated VDD pin feeds all victim pads, both wells
    and the victim decouplers, separately from the oscillator supply.
    """
    if ac_victims and not standalone:
        raise ValueError("AC victim inputs require the standalone RF-SUB bank")
    cname = "rf_sub_ac" if ac_victims else "rf_sub" if standalone else "rf_sub_bay"
    if quiet_vdd:
        if not ac_victims:
            raise ValueError("The quiet supply requires AC-coupled victim inputs")
        cname = "rf_sub_quiet"
    ro_cell, ro_pins, ro_sp = build_k1_ro21_cell(ly, "3v3", feedback_tap=standalone)
    div_cell, div_pins, div_sp = build_div32_cell(ly)
    inv4_c, inv4_p, inv4_sp = build_inv4_cell(ly)
    bclk_c, bclk_p, bclk_sp = build_bank_clk_cell(ly)

    c = ly.create_cell(cname)
    p = Pen(ly, c)
    bay_w, bay_h = 1_300_000, 340_000 if standalone else 228_000

    # 1. Global Row-A (`y = 4k..18k`) and Row-B (`y = 138k..148k`) horizontal Metal3 rails
    #    stitched along West spine `x = 5_000..12_200`.
    vss_y, vdd_y, cal_y, vbias_y, det_y = 4_000, 7_500, 11_000, 14_500, 18_000
    vss_by, vdd_by, cal_by, vbias_by, det_by = 138_000, 140_500, 143_000, 145_500, 148_000

    rail_pairs = (
        (vss_y, vss_by, 1_400, 5_000),
        (vdd_y, vdd_by, 1_400, 6_800),
        (cal_y, cal_by, 600, 8_600),
        (vbias_y, vbias_by, 800, 10_400),
        (det_y, det_by, 800, 12_200),
    )
    for ya, yb, rw, sx in rail_pairs:
        p.route(L_M3, [(4_500, ya), (bay_w - 6_000, ya)], rw)
        p.route(L_M3, [(4_500, yb), (bay_w - 6_000, yb)], rw)
        p.via_stack(sx, ya, 42, 46, pad=800)
        p.route(L_M4, [(sx, ya), (sx, yb)], 600)
        p.via_stack(sx, yb, 42, 46, pad=800)

    # Standalone only: quiet victim return (rows A and B joined by one Metal4 spine
    # east of the oscillator block) and the isolated-pocket tie.
    vssq_y, vssq_by, vpw_y = 1_000, 130_500, 133_100
    vddq_y = 2_500  # between the row A returns
    vssq_spine_x = 383_000
    if standalone:
        p.route(L_M3, [(4_500, vssq_y), (bay_w - 6_000, vssq_y)], 1_400)
        p.route(L_M3, [(vssq_spine_x, vssq_by), (bay_w - 6_000, vssq_by)], 1_400)
        p.via_stack(vssq_spine_x, vssq_y, 42, 46, pad=800)
        p.route(L_M4, [(vssq_spine_x, vssq_y), (vssq_spine_x, vssq_by)], 600)
        p.via_stack(vssq_spine_x, vssq_by, 42, 46, pad=800)
        p.route(L_M3, [(vssq_spine_x, vpw_y), (bay_w - 6_000, vpw_y)], 600)
        if quiet_vdd:
            # Extend the pocket rail to the baseline pads. Keep its spine
            # alongside the victim return, clear of the oscillator block.
            sx = vssq_spine_x + 2_000
            p.route(L_M3, [(4_500, vddq_y), (bay_w - 6_000, vddq_y)], 600)
            p.via_stack(sx, vddq_y, 42, 46, pad=800)
            p.route(L_M4, [(sx, vddq_y), (sx, vpw_y)], 600)
            p.via_stack(sx, vpw_y, 42, 46, pad=800)

    tie_m4 = partial(p.tie_m4, m3_width=500, m4_width=500, pad=700)

    sp_body: list[str] = []
    # Return-terminal points, probed on the drawn metal by `rf_passives/verify_sub.py`.
    returns: dict[str, list[tuple[int, int]]] = {"vss": [], "vss_q": []}

    # 2. West Aggressor Tone Generator + Pre-Driver + `/32` Divider + MIM Decaps (`y = 92.5k..136k`, `x >= 26k`)
    rox, roy = 26_000, 92_500
    c.insert(db.CellInstArray(ro_cell.cell_index(), db.Trans(rox, roy)))
    tie_m4((rox + ro_pins["vss"][0], roy + ro_pins["vss"][1]), vss_by)
    tie_m4((rox + ro_pins["vdd"][0], roy + ro_pins["vdd"][1]), vdd_by)

    div_ox, div_oy = 36_000, 114_000
    c.insert(db.CellInstArray(div_cell.cell_index(), db.Trans(div_ox, div_oy)))
    tie_m4((div_ox + div_pins["vss"][0], div_oy + div_pins["vss"][1]), vss_by, div_ox + div_pins["vss"][0] - 2_500)
    tie_m4((div_ox + div_pins["vdd"][0], div_oy + div_pins["vdd"][1]), vdd_by, div_ox + div_pins["vdd"][0] + 2_500)

    ro_out_pt = (rox + ro_pins["out"][0], roy + ro_pins["out"][1])
    div_in_pt = (div_ox + div_pins["clk_in"][0], div_oy + div_pins["clk_in"][1])
    ro_bus_y = 111_500
    mbuf_n = draw_mos_array(ly, c, 272_000, 94_000, "nfet_03v3", 10_000, 280, 4)
    mbuf_p = draw_mos_array(ly, c, 290_000, 109_000, "pfet_03v3", 20_000, 280, 4)
    # In the standalone bank the 120 µm pre-driver gate load sets the tone
    # at the ring feedback node. Only the divider sees the twice-buffered output.
    if standalone:
        tap = (rox + ro_pins["n20"][0], roy + ro_pins["n20"][1])
        buffer_y = 113_000
        p.wire(L_M3, (tap[0], buffer_y), (mbuf_p["G"][0], buffer_y), 500)
        tie_m4(tap, buffer_y)
        clock_end_x = ro_out_pt[0]
    else:
        buffer_y = ro_bus_y
        clock_end_x = mbuf_p["G"][0]
    p.wire(L_M3, (div_in_pt[0], ro_bus_y), (clock_end_x, ro_bus_y), 500)
    tie_m4(ro_out_pt, ro_bus_y)
    tie_m4(div_in_pt, ro_bus_y)
    tie_m4(mbuf_n["G"], buffer_y)
    tie_m4(mbuf_p["G"], buffer_y)
    tie_m4(mbuf_n["S"], vss_by)
    tie_m4(mbuf_n["B"], vss_by)
    tie_m4(mbuf_p["S"], vdd_by)
    tie_m4(mbuf_p["B"], vdd_by)

    aggr_buf_m3_y = 133_500
    p.route(L_M3, [(23_200, aggr_buf_m3_y), (mbuf_p["D"][0], aggr_buf_m3_y)], 500)
    tie_m4(mbuf_n["D"], aggr_buf_m3_y)
    tie_m4(mbuf_p["D"], aggr_buf_m3_y)

    div_out_pt = (div_ox + div_pins["div_out"][0], div_oy + div_pins["div_out"][1])
    sub_div_y = 135_600
    tie_m4(div_out_pt, sub_div_y)
    p.route(L_M3, [(div_out_pt[0], sub_div_y), (bay_w - 6_000, sub_div_y)], 600)

    c_vdd_dec = draw_option_b_mim(p, 310_000, 98_000, 25_000, 25_000)
    tie_m4(c_vdd_dec["top_m3"], vdd_by, x_jog=305_500)
    tie_m4(c_vdd_dec["bot_m3"], vss_by, x_jog=338_500)

    c_det_flt = draw_option_b_mim(p, 350_000, 98_000, 25_000, 25_000)
    tie_m4(c_det_flt["top_m3"], det_by, x_jog=345_500)
    tie_m4(c_det_flt["bot_m3"], vssq_y if standalone else vss_by, x_jog=378_500)

    tap_net = "aggr_raw" if standalone else "aggr_ro_stub"
    count_clock = "div_clk" if standalone else "aggr_raw"
    sp_body.extend(
        [
            f"Xaggr_ro ro_en {tap_net} {count_clock} vdd vss {ro_cell.name}",
            f"Xaggr_div {count_clock} sub_div_out vdd vss rf_div32_cell",
            *mos_spice_cards("mabuf_n", "aggr_buf", "aggr_raw", "vss", "vss", "nfet_03v3", 10_000, 280, 4),
            *mos_spice_cards("mabuf_p", "aggr_buf", "aggr_raw", "vdd", "vdd", "pfet_03v3", 20_000, 280, 4),
            "Xc_dnw_dec vdd vss cap_mim_2f0_m4m5_noshield c_width=25u c_length=25u",
            f"Xc_det_flt sub_det_out {'vss_q' if standalone else 'vss'} "
            "cap_mim_2f0_m4m5_noshield c_width=25u c_length=25u",
        ]
    )

    # 3. Per-Pair `dut_sel` Decoder Grid (`5 cols x 2 rows` in `x = 26_000..373_500, y = 150_500..222_500`)
    #    Decodes `sub_en = s7 & s6`, `ro_en = sub_en & meas_en`, and for each pair `k in 0..7`:
    #      `psel_k = sub_en & (s2..s0 == k)` (enables victim detector switch `msel_k` even when `meas_en=0`),
    #      `adrv_k = aggr_buf & psel_k` (`0` static LOW on all 7 unselected aggressors!).
    dec_ox, dec_oy = 26_000, 150_500
    dec_tracks = [
        "vss",
        "vdd",
        "meas_en",
        "s0",
        "s1",
        "s2",
        "s6",
        "s7",
        "aggr_buf",
        "s0_n",
        "s1_n",
        "s2_n",
        "sub_en",
        "ro_en",
        *(f"psel_{k}" for k in range(4)),
        *(f"adrv_{k}" for k in range(4)),
        *(f"psel_{k}" for k in range(4, 8)),
        *(f"adrv_{k}" for k in range(4, 8)),
        *(("ctl_en", "ctl_en_n", "aggr_pair", "adrv_ctl", "ctl_sel") if standalone else ()),
    ]
    dtr_y: dict[str, int] = {t: dec_oy + i * 950 for i, t in enumerate(dec_tracks)}
    n_rows, n_cols = (3, 4) if standalone else (2, 5)
    left_apron = n_rows * 6 * 1_050 + 1_600
    right_apron = n_rows * 4 * 1_050 + 1_600
    pitch_x = snap5(44_000 + left_apron + right_apron)
    y_rows = [dec_oy + len(dec_tracks) * 950 + 1_500 + r * 22_000 for r in range(n_rows)]

    vss_sx, vdd_sx = dec_ox + 1_600, dec_ox + 3_800
    grid_x0 = dec_ox + 6_500 + left_apron
    tr_spans: dict[str, list[int]] = {
        "vss": [5_000, vss_sx],
        "vdd": [6_800, vdd_sx],
        "aggr_buf": [23_200],
        "ro_en": [24_300],
    }
    for ext_in in ("meas_en", "s0", "s1", "s2", "s6", "s7", *(("ctl_en",) if standalone else ())):
        tr_spans[ext_in] = [4_500]
    if standalone:
        tr_spans["adrv_ctl"] = [25_400]
    for k in range(4):
        tr_spans[f"psel_{k}"] = [14_400 + k * 2_200]
        tr_spans[f"adrv_{k}"] = [14_400 + k * 2_200 + 1_100]
    for k in range(4, 8):
        tr_spans[f"psel_{k}"] = [bay_w - 6_000]
        tr_spans[f"adrv_{k}"] = [bay_w - 6_000]

    # Stitch decoder `vss`/`vdd` tracks onto West global power spine `(5_000, 6_800)`
    p.via_stack(5_000, vss_by, 42, 46, pad=760)
    p.route(L_M4, [(5_000, vss_by), (5_000, dtr_y["vss"])], 560)
    p.via_stack(5_000, dtr_y["vss"], 42, 46, pad=600)

    p.via_stack(6_800, vdd_by, 42, 46, pad=760)
    p.route(L_M4, [(6_800, vdd_by), (6_800, dtr_y["vdd"])], 560)
    p.via_stack(6_800, dtr_y["vdd"], 42, 46, pad=600)

    # Stitch `aggr_buf` (`x=23_200`) and `ro_en` (`x=24_300`) between RO block and decoder crossbar
    p.via_stack(23_200, aggr_buf_m3_y, 42, 46, pad=700)
    p.route(L_M4, [(23_200, aggr_buf_m3_y), (23_200, dtr_y["aggr_buf"])], 500)
    p.via_stack(23_200, dtr_y["aggr_buf"], 42, 46, pad=700)

    ro_en_y = roy + ro_pins["en"][1]
    p.route(L_M3, [(24_300, ro_en_y), (rox + ro_pins["en"][0], ro_en_y)], 500)
    p.via_stack(24_300, ro_en_y, 42, 46, pad=700)
    p.route(L_M4, [(24_300, ro_en_y), (24_300, dtr_y["ro_en"])], 500)
    p.via_stack(24_300, dtr_y["ro_en"], 42, 46, pad=700)

    p.via_stack(vss_sx, dtr_y["vss"], 42, 46, pad=760)
    p.route(L_M4, [(vss_sx, dtr_y["vss"]), (vss_sx, y_rows[-1] + 2_000)], 700)
    p.via_stack(vdd_sx, dtr_y["vdd"], 42, 46, pad=760)
    p.route(L_M4, [(vdd_sx, dtr_y["vdd"]), (vdd_sx, y_rows[-1] + 18_000)], 700)

    x_end_dec = grid_x0 + (n_cols - 1) * pitch_x + 43_200
    for yr in y_rows:
        p.route(L_M3, [(vss_sx, yr + 2_000), (x_end_dec, yr + 2_000)], 900)
        p.via_stack(vss_sx, yr + 2_000, 42, 46, pad=760)
        p.route(L_M3, [(vdd_sx, yr + 18_000), (x_end_dec, yr + 18_000)], 900)
        p.via_stack(vdd_sx, yr + 18_000, 42, 46, pad=760)

    def drop_dec(pt: tuple[int, int], slot_x: int, tname: str) -> None:
        ty = dtr_y[tname]
        p.tie_m4(pt, ty, slot_x, m3_width=380, m4_width=400, pad=580)
        tr_spans.setdefault(tname, []).append(slot_x)

    for idx in range(12 if standalone else 10):
        r = idx % n_rows
        col = idx // n_rows
        cx0 = grid_x0 + col * pitch_x
        cy0 = y_rows[r]
        l_slots = [cx0 - left_apron + 800 + (r * 6 + j) * 1_050 for j in range(6)]
        r_slots = [cx0 + 44_400 + (r * 4 + j) * 1_050 for j in range(4)]

        if idx == 0:
            c.insert(db.CellInstArray(inv4_c.cell_index(), db.Trans(cx0, cy0)))
            fourth_in, fourth_out = ("ctl_en", "ctl_en_n") if standalone else ("vss", None)
            for b_i, net_in in enumerate(("s0", "s1", "s2", fourth_in)):
                drop_dec((cx0 + inv4_p[f"a{b_i}"][0], cy0 + inv4_p[f"a{b_i}"][1]), l_slots[b_i], net_in)
            inv_outs = ("s0_n", "s1_n", "s2_n", *((fourth_out,) if standalone else ()))
            for b_i, net_out in enumerate(inv_outs):
                drop_dec((cx0 + inv4_p[f"y{b_i}"][0], cy0 + inv4_p[f"y{b_i}"][1]), r_slots[b_i], net_out)
            sp_body.append(
                f"Xsub_inv s0 s1 s2 {fourth_in} s0_n s1_n s2_n {fourth_out or 'sub_inv_unused'} "
                "vdd vss rf_inv4_cell"
            )
        elif idx == 1:
            c.insert(db.CellInstArray(bclk_c.cell_index(), db.Trans(cx0, cy0)))
            for b_i, net_in in enumerate(("s7", "s6", "vdd", "vdd")):
                drop_dec((cx0 + bclk_p[f"b{b_i}"][0], cy0 + bclk_p[f"b{b_i}"][1]), l_slots[b_i], net_in)
            drop_dec((cx0 + bclk_p["phi1"][0], cy0 + bclk_p["phi1"][1]), l_slots[4], "meas_en")
            drop_dec((cx0 + bclk_p["phi2"][0], cy0 + bclk_p["phi2"][1]), l_slots[5], "vss")
            drop_dec((cx0 + bclk_p["en"][0], cy0 + bclk_p["en"][1]), r_slots[0], "sub_en")
            drop_dec((cx0 + bclk_p["phi1_g"][0], cy0 + bclk_p["phi1_g"][1]), r_slots[1], "ro_en")
            sp_body.append("Xsub_en_dec s7 s6 vdd vdd meas_en vss sub_en ro_en sub_p2_unused vdd vss rf_bank_clk_cell")
        elif idx >= 10:
            # Standalone only. ctl_en = 0: the pair drivers get aggr_buf. ctl_en = 1: they are
            # held off and the dummy-load driver gets aggr_buf; victim k stays selected.
            c.insert(db.CellInstArray(bclk_c.cell_index(), db.Trans(cx0, cy0)))
            ctl = idx == 10
            bits = ("sub_en", "ctl_en", "vdd", "vdd") if ctl else ("ctl_en_n", "vdd", "vdd", "vdd")
            out = "adrv_ctl" if ctl else "aggr_pair"
            for b_i, blit in enumerate(bits):
                drop_dec((cx0 + bclk_p[f"b{b_i}"][0], cy0 + bclk_p[f"b{b_i}"][1]), l_slots[b_i], blit)
            drop_dec((cx0 + bclk_p["phi1"][0], cy0 + bclk_p["phi1"][1]), l_slots[4], "aggr_buf")
            drop_dec((cx0 + bclk_p["phi2"][0], cy0 + bclk_p["phi2"][1]), l_slots[5], "aggr_buf" if ctl else "vss")
            en_net = "ctl_sel" if ctl else "aggr_pair_en"
            if ctl:
                drop_dec((cx0 + bclk_p["en"][0], cy0 + bclk_p["en"][1]), r_slots[0], en_net)
            drop_dec((cx0 + bclk_p["phi1_g"][0], cy0 + bclk_p["phi1_g"][1]), r_slots[1], out)
            if ctl:
                drop_dec((cx0 + bclk_p["phi2_g"][0], cy0 + bclk_p["phi2_g"][1]), r_slots[2], out)
            phi2, g2 = ("aggr_buf", out) if ctl else ("vss", "aggr_pair_p2_unused")
            sp_body.append(
                f"Xsub_{'ctl' if ctl else 'pair'}_drv {' '.join(bits)} aggr_buf {phi2} "
                f"{en_net} {out} {g2} vdd vss rf_bank_clk_cell"
            )
        else:
            k = idx - 2
            drive = "aggr_pair" if standalone else "aggr_buf"
            c.insert(db.CellInstArray(bclk_c.cell_index(), db.Trans(cx0, cy0)))
            plits = (
                "sub_en",
                "s2" if (k & 4) else "s2_n",
                "s1" if (k & 2) else "s1_n",
                "s0" if (k & 1) else "s0_n",
            )
            for b_i, blit in enumerate(plits):
                drop_dec((cx0 + bclk_p[f"b{b_i}"][0], cy0 + bclk_p[f"b{b_i}"][1]), l_slots[b_i], blit)
            drop_dec((cx0 + bclk_p["phi1"][0], cy0 + bclk_p["phi1"][1]), l_slots[4], drive)
            drop_dec((cx0 + bclk_p["phi2"][0], cy0 + bclk_p["phi2"][1]), l_slots[5], drive)
            drop_dec((cx0 + bclk_p["en"][0], cy0 + bclk_p["en"][1]), r_slots[0], f"psel_{k}")
            drop_dec((cx0 + bclk_p["phi1_g"][0], cy0 + bclk_p["phi1_g"][1]), r_slots[1], f"adrv_{k}")
            drop_dec((cx0 + bclk_p["phi2_g"][0], cy0 + bclk_p["phi2_g"][1]), r_slots[2], f"adrv_{k}")
            sp_body.append(
                f"Xsub_pdec_{k} {' '.join(plits)} {drive} {drive} psel_{k} adrv_{k} adrv_{k} vdd vss rf_bank_clk_cell"
            )

    for tname, xs in tr_spans.items():
        if len(xs) >= 2:
            rw = 560 if tname in ("vss", "vdd") else 380
            p.route(L_M3, [(min(xs), dtr_y[tname]), (max(xs), dtr_y[tname])], rw)

    # Route Row-A per-pair tracks (`psel_0..3, adrv_0..3`) down `x = 14_400..22_100` to `y = 21_000..30_800`
    rowa_psel_y: dict[int, int] = {}
    rowa_adrv_y: dict[int, int] = {}
    for k in range(4):
        py_a = 21_000 + (2 * k) * 1_400
        ay_a = 21_000 + (2 * k + 1) * 1_400
        px_sp = 14_400 + k * 2_200
        ax_sp = px_sp + 1_100
        rowa_psel_y[k] = py_a
        rowa_adrv_y[k] = ay_a
        for sx, y_top_tr, y_bot_tr in ((px_sp, dtr_y[f"psel_{k}"], py_a), (ax_sp, dtr_y[f"adrv_{k}"], ay_a)):
            p.via_stack(sx, y_top_tr, 42, 46, pad=640)
            p.route(L_M4, [(sx, y_top_tr), (sx, y_bot_tr)], 440)
            p.via_stack(sx, y_bot_tr, 42, 46, pad=640)
            p.route(L_M3, [(sx, y_bot_tr), (bay_w - 6_000, y_bot_tr)], 440)

    # 4. 8 Substrate-Coupling Pairs (`50, 100, 200, 500 um` spacings x `{Baseline, Isolated}`)
    # Clear the new I50 input network with the neighboring I100 driver.
    i100_x = 526_000 if ac_victims else 516_000
    pair_specs = (
        ("b50", 48_000, 98_000, 80_000, 38_000, False),
        ("b100", 174_000, 274_000, 80_000, 38_000, False),
        ("b200", 360_000, 560_000, 80_000, 38_000, False),
        ("b500", 660_000, 1_160_000, 80_000, 38_000, False),
        ("i50", 406_000, 456_000, 198_000, 106_000, True),
        ("i100", i100_x, i100_x + 100_000, 198_000, 106_000, True),
        ("i200", 700_000, 900_000, 198_000, 106_000, True),
        ("i500", 752_000, 1_252_000, 198_000, 106_000, True),
    )
    if standalone:
        # Keep the eastern edge of the I500 input inside the original outline.
        i500_x = 746_000 if ac_victims else 752_000
        pair_specs = (*pair_specs[:-1], ("i500", i500_x, i500_x + 500_000, 300_000, 255_000, True))

    victim_supply = "vdd_q" if quiet_vdd else "vdd"
    for k, (tag, xa, xv, ypad, yinst, iso) in enumerate(pair_specs):
        r_vss = vss_by if iso else vss_y
        r_vdd = vdd_by if iso else vdd_y
        r_victim = (vpw_y if iso else vddq_y) if quiet_vdd else r_vdd
        r_cal = cal_by if iso else cal_y
        r_vbias = vbias_by if iso else vbias_y
        r_det = det_by if iso else det_y
        r_psel = dtr_y[f"psel_{k}"] if iso else rowa_psel_y[k]
        r_adrv = dtr_y[f"adrv_{k}"] if iso else rowa_adrv_y[k]

        # (a) 10x10 um n+ aggressor contact + 8x8 um Option-B MIM AC-coupling cap + 2x8 um ppolyf_u_1k VDD bias
        r_ret = (vssq_by if iso else vssq_y) if standalone else r_vss  # victim return
        ret = "vss_q" if standalone else "vss"
        ag_pad = _draw_sub_nplus_contact(p, xa, ypad, isolated=False, tap_side=-1)
        returns["vss"].append(ag_pad["VSS_GR"])
        tie_m4(ag_pad["VSS_GR"], r_vss, x_jog=xa - 19_500)

        cac = draw_option_b_mim(p, xa - 12_000, yinst, 8_000, 8_000)
        rac = draw_unsalicided_resistor(ly, c, xa + 2_000, yinst + 4_000, "ppolyf_u_1k", 2_000, 8_000)

        tie_m4(cac["bot_m3"], r_adrv, x_jog=(xa - 17_500 if iso else None))
        ag_tr_y = yinst + 15_500
        p.route(L_M3, [(xa - 15_500, ag_tr_y), (rac["A"][0], ag_tr_y)], 500)
        tie_m4(cac["top_m3"], ag_tr_y, x_jog=xa - 15_500)
        tie_m4(rac["A"], ag_tr_y)
        tie_m4(ag_pad["PAD"], ag_tr_y)
        tie_m4(rac["B"], r_vdd)

        # (b) 10x10 um n+ victim contact (+ DNWELL + LVPWELL + p+ guard ring when `iso=True`)
        vc_pad = _draw_sub_nplus_contact(
            p, xv, ypad, isolated=iso, tap_side=1, split_pocket=standalone
        )
        if iso:
            tie_m4(vc_pad["VDD_DNW"], r_victim)
            row_c = ypad > 250_000
            returns["vss_q"].append(vc_pad["VSS_GR"])
            tie_m4(vc_pad["VSS_GR"], r_ret, x_jog=xv + 21_000 if row_c else None)
            if standalone:
                # row C: clear of the detector's body tie, which drops past here
                tie_m4(vc_pad["VPW"], vpw_y, x_jog=xv + 12_500 if row_c else None)
                # below the row-B devices; west of the row-C ones
                cx_d, cy_d = (xv - 60_000, yinst) if row_c else (xv - 7_500, yinst - 24_000)
                cdec = draw_option_b_mim(p, cx_d, cy_d, 15_000, 15_000)
                tie_m4(cdec["top_m3"], r_victim, x_jog=cx_d - (4_000 if row_c else 16_000))
                returns["vss_q"].append(cdec["bot_m3"])
                tie_m4(cdec["bot_m3"], r_ret, x_jog=cx_d + 19_000)
                sp_body.append(
                    f"Xc_vdec_{tag} {victim_supply} vss_q cap_mim_2f0_m4m5_noshield c_width=15u c_length=15u"
                )
        else:
            returns["vss_q"].append(vc_pad["VSS_GR"])
            tie_m4(vc_pad["VSS_GR"], r_ret, x_jog=xv - 24_000)

        # Victim square-law NMOS envelope detector + series `msel` pass-switch + ppolyf_u_1k gate bias + `cal_en` MIM
        ccal = draw_option_b_mim(p, xv - 18_000, yinst, 8_000, 8_000)
        mcal = draw_mos_array(ly, c, xv - 5_500, yinst + 2_000, "nfet_03v3", 2_000, 280, 2)
        mdet = draw_mos_array(ly, c, xv + 3_500, yinst + 2_000, "nfet_03v3", 4_000, 280, 2)
        msel = draw_mos_array(ly, c, xv + 16_800, yinst + 2_000, "nfet_03v3", 4_000, 280, 2)
        rvb = draw_unsalicided_resistor(ly, c, xv + 24_500, yinst + 4_000, "ppolyf_u_1k", 2_000, 8_000)

        if standalone:
            # 38:2 ppolyf_u_1k divider from the aggressor drive to the victim return.
            div_y = yinst + 20_000
            rtop = draw_unsalicided_resistor(
                ly, c, xv - 28_000, div_y, "ppolyf_u_1k", 2_000, 38_000
            )
            rbot = draw_unsalicided_resistor(
                ly, c, xv + 24_000, div_y, "ppolyf_u_1k", 2_000, 2_000
            )
            cdiv_y = rtop["B"][1]
            p.route(L_M3, [rtop["B"], rbot["A"]], 500)
            tie_m4(rtop["A"], r_adrv)
            tie_m4(mcal["S"], cdiv_y)
            p.route(L_M3, [(mcal["S"][0], cdiv_y), (rtop["B"][0], cdiv_y)], 500)
            returns["vss_q"].append(rbot["B"])
            tie_m4(rbot["B"], r_ret)
            sp_body.extend(
                [
                    f"Rcdtop_{tag} adrv_{k} cdiv_{tag} vss_q ppolyf_u_1k l=38u w=2u",
                    f"Rcdbot_{tag} cdiv_{tag} vss_q vss_q ppolyf_u_1k l=2u w=2u",
                ]
            )
        else:
            tie_m4(mcal["S"], r_adrv)
        returns["vss_q" if standalone else "vss"].extend(
            [mcal["B"], mdet["S"], mdet["B"], msel["B"]]
        )
        tie_m4(mcal["B"], r_ret)
        tie_m4(mcal["G"], r_cal)
        cal_mid_y = yinst - 3_500
        p.route(L_M3, [(ccal["bot_m3"][0], cal_mid_y), (mcal["D"][0], cal_mid_y)], 500)
        tie_m4(ccal["bot_m3"], cal_mid_y)
        tie_m4(mcal["D"], cal_mid_y)

        vc_tr_y = yinst + 15_500
        p.route(L_M3, [(xv - 21_500, vc_tr_y), (rvb["A"][0], vc_tr_y)], 500)
        tie_m4(ccal["top_m3"], vc_tr_y, x_jog=xv - 21_500)
        gate = f"vc_{tag}"
        if ac_victims:
            # The isolated pocket and deep n-well can now both go to VDD.
            # Bias the pad to VDD through poly. Couple only its AC signal
            # to the detector gate, keeping the calibrator on the gate side.
            gate = f"gate_{tag}"
            cc = draw_option_b_mim(p, xv + 35_500, yinst, 8_000, 8_000)
            rp = draw_unsalicided_resistor(
                ly, c, xv + 30_000, yinst + 19_000, "ppolyf_u_1k", 2_000, 16_000
            )
            pad_y = yinst + 23_000
            p.wire(L_M3, (xv, pad_y), (rp["B"][0], pad_y), 500)
            tie_m4(vc_pad["PAD"], pad_y)
            tie_m4(rp["A"], r_victim)
            tie_m4(cc["bot_m3"], pad_y, x_jog=rp["B"][0])
            p.via_stack(*rp["B"], 42, 46, pad=700)
            tie_m4(cc["top_m3"], vc_tr_y)
            p.wire(L_M3, (rvb["A"][0], vc_tr_y), (cc["top_m3"][0], vc_tr_y), 500)
            sp_body.extend([
                f"Rpad_{tag} {victim_supply} vc_{tag} vss_q ppolyf_u_1k l=16u w=2u",
                f"Xcin_{tag} {gate} vc_{tag} cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u",
            ])
        else:
            tie_m4(vc_pad["PAD"], vc_tr_y)
        tie_m4(mdet["G"], vc_tr_y)
        tie_m4(rvb["A"], vc_tr_y)
        tie_m4(rvb["B"], r_vbias)

        det_mid_y = yinst + 11_500
        p.route(L_M3, [(mdet["D"][0], det_mid_y), (msel["S"][0], det_mid_y)], 500)
        tie_m4(mdet["D"], det_mid_y)
        tie_m4(msel["S"], det_mid_y)

        tie_m4(mdet["S"], r_ret)
        tie_m4(mdet["B"], r_ret)
        tie_m4(msel["G"], r_psel)
        tie_m4(msel["D"], r_det)
        tie_m4(msel["B"], r_ret)

        sp_body.extend(
            [
                f"Xcac_{tag} ag_{tag} adrv_{k} cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u",
                f"Rbias_{tag} ag_{tag} vdd vss ppolyf_u_1k l=8u w=2u",
                *mos_spice_cards(f"mcal_{tag}", f"cmid_{tag}", "cal_en", f"cdiv_{tag}" if standalone else f"adrv_{k}", ret, "nfet_03v3", 2_000, 280, 2),
                f"Xccal_{tag} {gate} cmid_{tag} cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u",
                f"Rvb_{tag} {gate} v_sub_bias {ret} ppolyf_u_1k l=8u w=2u",
                *mos_spice_cards(f"mdet_{tag}", f"det_mid_{tag}", gate, ret, ret, "nfet_03v3", 4_000, 280, 2),
                *mos_spice_cards(f"msel_{tag}", "sub_det_out", f"psel_{k}", f"det_mid_{tag}", ret, "nfet_03v3", 4_000, 280, 2),
            ]
        )

    if standalone:
        # Dummy-load control: the pair aggressors' coupling capacitor and bias
        # resistor, with a MIM to the aggressor return in place of the n+ contact.
        xd, yd, adrv_row_y = 1_240_000, 38_000, 32_600
        p.via_stack(25_400, dtr_y["adrv_ctl"], 42, 46, pad=640)
        p.route(L_M4, [(25_400, dtr_y["adrv_ctl"]), (25_400, adrv_row_y)], 440)
        p.via_stack(25_400, adrv_row_y, 42, 46, pad=640)
        p.route(L_M3, [(25_400, adrv_row_y), (bay_w - 6_000, adrv_row_y)], 440)
        cac = draw_option_b_mim(p, xd - 12_000, yd, 8_000, 8_000)
        rac = draw_unsalicided_resistor(ly, c, xd + 2_000, yd + 4_000, "ppolyf_u_1k", 2_000, 8_000)
        cdum = draw_option_b_mim(p, xd + 20_000, yd, 6_000, 6_000)
        ag_tr_y = yd + 15_500
        p.route(L_M3, [(xd - 15_500, ag_tr_y), (rac["A"][0], ag_tr_y)], 500)
        tie_m4(cac["bot_m3"], adrv_row_y)
        tie_m4(cac["top_m3"], ag_tr_y, x_jog=xd - 15_500)
        tie_m4(rac["A"], ag_tr_y)
        tie_m4(rac["B"], vdd_y)
        # cdum: top plate on the driven node, bottom plate on the aggressor return
        dum_tr_y = ag_tr_y + 4_000
        p.route(L_M3, [(rac["A"][0], dum_tr_y), (xd + 17_000, dum_tr_y)], 500)
        tie_m4(rac["A"], dum_tr_y)
        tie_m4(cdum["top_m3"], dum_tr_y, x_jog=xd + 17_000)
        returns["vss"].append(cdum["bot_m3"])
        tie_m4(cdum["bot_m3"], vss_y, x_jog=xd + 30_000)
        sp_body.extend(
            [
                "Xcac_ctl ag_ctl adrv_ctl cap_mim_2f0_m4m5_noshield c_width=8u c_length=8u",
                "Rbias_ctl ag_ctl vdd vss ppolyf_u_1k l=8u w=2u",
                "Xc_dummy ag_ctl vss cap_mim_2f0_m4m5_noshield c_width=6u c_length=6u",
            ]
        )

    pins: dict[str, object] = {
        "meas_en": (4_500, dtr_y["meas_en"]),
        "cal_en": (4_500, cal_y),
        "s0": (4_500, dtr_y["s0"]),
        "s1": (4_500, dtr_y["s1"]),
        "s2": (4_500, dtr_y["s2"]),
        "s6": (4_500, dtr_y["s6"]),
        "s7": (4_500, dtr_y["s7"]),
        "v_sub_bias": (4_500, vbias_y),
        "sub_det_out": (bay_w - 6_000, det_y),
        "sub_div_out": (bay_w - 6_000, sub_div_y),
        "vdd": (4_500, vdd_y),
        "vss": (4_500, vss_y),
        "size_nm": (bay_w, bay_h),
    }
    if standalone:
        pins = {
            "ctl_en": (4_500, dtr_y["ctl_en"]),
            "vss_q": (4_500, vssq_y),
            ("vdd_q" if quiet_vdd else "v_pw_iso"): (bay_w - 6_000, vpw_y),
            **pins,
        }
    port_order = [k for k in pins if k != "size_nm"]
    spice = [
        *ro_sp,
        "",
        *div_sp,
        "",
        *inv4_sp,
        "",
        *bclk_sp,
        "",
        f".subckt {cname} {' '.join(port_order)}",
        *sp_body,
        ".ends",
    ]
    if standalone:
        pins["qualification"] = {
            "pairs": [
                {"tag": tag, "xa_nm": xa, "xv_nm": xv, "y_nm": ypad, "isolated": iso}
                for tag, xa, xv, ypad, _yinst, iso in pair_specs
            ],
            "returns_nm": returns,
        }
    return c, pins, spice
