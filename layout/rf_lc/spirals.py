#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Octagonal `Metal5` spiral geometry shared by `layout/rf_lc/` and `sim/benches/rf_lc/`.

Standard library only (no `klayout` import) so the bench driver can import the
drawn geometry without the layout interpreter.

`RF-L` per ratified `spec/structure-map.md`: base `L1` (`4.5` turns, `w = 15 um`,
`s = 4 um`, `d_in = 100 um`) and the `L2`-`L6` sweep (the row lists turns `3.5 / 6.5`,
width `10 / 20 um`, `s = 2 um`: four combinations for five spirals; `L4` is the
undeclared-by-the-row mid-point `5.0` turns / `15 um`, see `README.md`
"Divergences from the ratified row"). Every analytical number here (`L` by the
modified-Wheeler expression for an octagon, `R_dc` from the drawn centreline at
the pinned `40 mOhm/sq` `Metal5` sheet resistance plus the `Metal4` underpass at
`90 mOhm/sq`) is a **drawn-geometry estimate**, never a measured or
field-solved value; the two-frequency on-die `L` extraction exists because this
number is not trusted.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

UM = 1000  # nm per um

# Pinned GF180MCU-D BEOL sheet resistances (spec/structure-map.md process option).
R_SQ_M5_OHMS = 0.040  # tm11k, 1.1 um Metal5 (nominal; 0.049 at the fast corner)
R_SQ_M4_OHMS = 0.090  # Metal4 underpass

# Modified-Wheeler coefficients for an octagonal spiral (Mohan et al., 1999).
WHEELER_K1 = 2.18
WHEELER_K2 = 3.55
MU0 = 4.0e-7 * math.pi

# Metal5 tm11k minimum width / space and the Via4 fixed square (klt deck gf180mcu).
M5_MIN_WIDTH_UM = 0.44
M5_MIN_SPACE_UM = 0.46
VIA4_SIZE_UM = 0.26
UNDERPASS_WIDTH_UM = 3.0
KEEPOUT_UM = 50.0


@dataclass(frozen=True)
class Spiral:
    """One drawn octagonal `Metal5` spiral; all lengths in um unless noted."""

    name: str
    turns: float
    width: float
    space: float
    d_in: float

    @property
    def pitch(self) -> float:
        return self.width + self.space

    @property
    def d_out(self) -> float:
        """Outer **centreline** diameter (um) of the last segment (not the metal edge).

        The winding is one continuous Archimedean octagon: the centreline
        apothem grows `pitch/8` per vertex, so after `turns` turns the outer
        centreline sits at `d_in/2 + turns*pitch + width/2`; the drawn metal
        edge is a further `width/2` out (`d_out_edge`; `L1`: 286 um centreline,
        301 um edge). The wheeler `L` / `R_dc` numbers and the recorded sims use
        this centreline value. (The closed-form `d_in + 2n*w + 2(n-1)*s` in the
        map assumes an integer `n`; for the half-integer `L1` it reads 263 um.)
        """
        return 2.0 * (self.d_in / 2 + self.turns * self.pitch + self.width / 2)

    @property
    def d_out_edge(self) -> float:
        """Outer diameter (um) to the drawn metal edge: the centreline value plus one width."""
        return self.d_out + self.width

    @property
    def n_segments(self) -> int:
        return int(round(self.turns * 8))

    def vertices(self) -> list[tuple[float, float]]:
        """Centreline vertices (um), counterclockwise from the inner end.

        Vertex `k` sits at angle `22.5 + 45 k` degrees so every side is a
        chord of a regular octagon; adjacent turns are parallel sides exactly
        `pitch` apart. The first vertex is `width/2` inside the inner opening
        so `d_in` is measured to the metal edge.
        """
        a0 = self.d_in / 2 + self.width / 2
        step = self.pitch / 8
        c = math.cos(math.pi / 8)
        pts = []
        for k in range(self.n_segments + 1):
            ang = math.pi / 8 + k * math.pi / 4
            r = (a0 + k * step) / c
            pts.append((r * math.cos(ang), r * math.sin(ang)))
        return pts

    def path_length(self) -> float:
        """Total `Metal5` centreline length (um)."""
        pts = self.vertices()
        return sum(math.dist(a, b) for a, b in zip(pts, pts[1:], strict=False))

    def underpass_length(self) -> float:
        """`Metal4` underpass length (um): inner-end chord under the first side, then radially out under every turn.

        The underpass leaves the inner-end vertex along a chord under the
        first side to the mid-side angle (perpendicular crossing of every
        turn) and exits `3 um` beyond the outer edge, clear of the outer lead.
        """
        r0 = (self.d_in / 2 + self.width / 2) / math.cos(math.pi / 8)
        chord = 2.0 * r0 * math.sin(math.pi / 16)
        return chord + (self.d_out / 2 + 3.0 - r0)

    def r_dc(self, r_sq_m5: float = R_SQ_M5_OHMS, r_sq_m4: float = R_SQ_M4_OHMS) -> float:
        """DC series resistance (ohm) of the winding plus the underpass (metal only)."""
        return self.path_length() / self.width * r_sq_m5 + (
            self.underpass_length() / UNDERPASS_WIDTH_UM * r_sq_m4
        )

    def d_avg(self) -> float:
        return (self.d_out + self.d_in) / 2

    def rho(self) -> float:
        return (self.d_out - self.d_in) / (self.d_out + self.d_in)

    def l_wheeler_nh(self) -> float:
        """Modified-Wheeler inductance (nH) for an octagonal spiral (estimate)."""
        return (
            WHEELER_K1
            * MU0
            * self.turns**2
            * self.d_avg()
            * 1e-6
            / (1 + WHEELER_K2 * self.rho())
        ) * 1e9

    def as_dict(self) -> dict:
        d = asdict(self)
        d.update(
            d_out=self.d_out,
            pitch=self.pitch,
            path_length_um=self.path_length(),
            underpass_length_um=self.underpass_length(),
            r_dc_ohm=self.r_dc(),
            l_wheeler_nh=self.l_wheeler_nh(),
        )
        return d


# `RF-L` spirals: `L1` is the base oscillator / `RF-V` tank spiral, `L2`-`L6` the sweep.
SPIRALS: tuple[Spiral, ...] = (
    Spiral("l1", 4.5, 15.0, 4.0, 100.0),
    Spiral("l2", 3.5, 10.0, 2.0, 100.0),
    Spiral("l3", 3.5, 20.0, 2.0, 100.0),
    Spiral("l4", 5.0, 15.0, 2.0, 100.0),
    Spiral("l5", 6.5, 10.0, 2.0, 100.0),
    Spiral("l6", 6.5, 20.0, 2.0, 100.0),
)
SPIRAL_BY_NAME: dict[str, Spiral] = {s.name: s for s in SPIRALS}


def tank_f_ghz(l_nh: float, c_pf: float) -> float:
    """LC resonance `f = 1 / (2 pi sqrt(L C))` in GHz."""
    return 1.0 / (2.0 * math.pi * math.sqrt(l_nh * 1e-9 * c_pf * 1e-12)) / 1e9


def tank_c_pf_for(l_nh: float, f_ghz: float) -> float:
    """Tank capacitance (pF) that resonates `l_nh` at `f_ghz`."""
    return 1.0 / ((2.0 * math.pi * f_ghz * 1e9) ** 2 * l_nh * 1e-9) * 1e12


def q_dc(l_nh: float, r_dc: float, f_ghz: float) -> float:
    """DC-only `Q_dc = w0 L / R_dc` (metal resistance only; an upper bound on `Q_tank`)."""
    return 2.0 * math.pi * f_ghz * 1e9 * l_nh * 1e-9 / r_dc


def validate(spirals: tuple[Spiral, ...] = SPIRALS) -> None:
    """Geometry invariants the drawn cells and the bench both rely on."""
    for s in spirals:
        if s.width < M5_MIN_WIDTH_UM or s.space < M5_MIN_SPACE_UM:
            raise ValueError(f"{s.name}: w/s {s.width}/{s.space} below tm11k minimum")
        if abs(s.n_segments / 8 - s.turns) > 1e-9:
            raise ValueError(f"{s.name}: turns must be a multiple of 1/8")
        pts = s.vertices()
        if len(pts) != s.n_segments + 1:
            raise ValueError(f"{s.name}: vertex count mismatch")
        # Adjacent turns are parallel sides `pitch` apart: check the first full turn.
        for k in range(8):
            (x0, y0), (x1, y1) = pts[k], pts[k + 8]
            sep = math.hypot(x1 - x0, y1 - y0)
            if abs(sep - s.pitch / math.cos(math.pi / 8)) > 1e-6:
                raise ValueError(f"{s.name}: turn separation {sep} != pitch/cos(22.5)")
    base = spirals[0]
    if abs(base.l_wheeler_nh() - 4.0) > 0.25:
        raise ValueError(f"L1 modified-Wheeler L {base.l_wheeler_nh():.3f} nH != spec ~4.0 nH")


if __name__ == "__main__":
    validate()
    for sp in SPIRALS:
        print(sp.as_dict())
