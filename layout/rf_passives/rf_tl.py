# SPDX-License-Identifier: Apache-2.0
"""Standalone four-terminal RF-TL lines, CBCM branches and hard-wired delay rings."""

from itertools import groupby

from klayout import db

from layout.netlist import simulation_form
from layout.rf_char_mvp.primitives import (
    L_M2,
    L_M3,
    L_M3_LBL,
    L_M3_RES,
    L_M4,
    Pen,
    build_cbcm_sel_branch_cell,
    build_div32_cell,
    draw_mos_array,
    mos_spice_cards,
    spice_u,
)
from layout.rf_char_mvp.rf_tl_sub import (
    RF_TL_SPECS,
    _draw_tl_meander,
    build_k1_ro21_cell,
)

# Readout pins are on M3. Each translated head taps the same four horizontal buses.
BUS_Y = {"vdd": -20_000, "vss": -12_000, "phi1": -4_000, "phi2": -2_000}
LINE_Y = 43_000
# The supplies are wide: a running head draws milliamps through the whole bank.
RAIL_W = 6_000
CLOCK_W = 800
BUS_W = {"vdd": RAIL_W, "vss": RAIL_W, "phi1": CLOCK_W, "phi2": CLOCK_W}
# Divider supply header: finger width, length, fingers (120 um of pfet_03v3).
HEADER = (12_000, 280, 10)
HEADER_ORIGIN = (23_300, 60_000)


def _readout(layout):
    """One identical CBCM / tri-state K=1 ring / digital divider per line or blank."""
    cb, cp, cb_sp = build_cbcm_sel_branch_cell(layout, export_n23=True)
    ro, rp, ro_sp = build_k1_ro21_cell(layout, release_tap=True)
    div, dp, div_sp = build_div32_cell(layout)
    cell = layout.create_cell("rf_tl_readout")
    p = Pen(layout, cell)
    # Both long cells fold alongside the line. The M45 mirror puts the
    # load tap on the outside edge, facing the first leg of the meander.
    ring_origin = db.Trans(db.Trans.M45, 34_000, 23_000)
    div_origin = db.Trans(db.Trans.R90, 22_000, 27_000)
    for child, trans in ((cb, db.Trans()), (ro, ring_origin), (div, div_origin)):
        cell.insert(db.CellInstArray(child.cell_index(), trans))

    def placed(pins, trans, name):
        point = trans * db.Point(*pins[name])
        return point.x, point.y

    def to_bus(pt, x, bus):
        _, py = pt
        p.route(L_M3, [pt, (x, py)], 500)
        p.via_stack(x, py, 42, 46, pad=680)
        p.route(L_M4, [(x, py), (x, BUS_Y[bus])], 500)
        p.via_stack(x, BUS_Y[bus], 42, 46, pad=680)

    for pin, x, bus in (
        ("a1", -2_000, "vdd"),
        ("a3", -2_000, "vdd"),
        ("vdd", -2_000, "vdd"),
        ("vss", -3_500, "vss"),
        ("phi1", -5_000, "phi1"),
        ("phi2", -6_500, "phi2"),
    ):
        to_bus(cp[pin], x, bus)
    for bus in ("vss", "vdd"):
        pt = placed(rp, ring_origin, bus)
        to_bus(pt, pt[0], bus)

    # a2=analog, a3=VDD: n23 = !analog. The very net that disallows
    # charging/discharging the line enables its ring, even if clocks run.
    en = placed(rp, ring_origin, "en")
    for pt in (cp["n23"], en):
        p.via_stack(*pt, 42, 46, pad=680)
        p.route(L_M4, [pt, (pt[0], 22_000)], 500)
        p.via_stack(pt[0], 22_000, 42, 46, pad=680)
    p.route(L_M3, [(cp["n23"][0], 22_000), (en[0], 22_000)], 500)

    load = placed(rp, ring_origin, "load_tap")
    tap = (74_000, LINE_Y - 3_000)
    p.route(L_M3, [cp["drain"], (tap[0], cp["drain"][1]), tap], 600)
    p.route(L_M3, [load, (load[0], 35_000), (tap[0], 35_000)], 600)

    # Only the twice-buffered digital output drives the divider.
    out = placed(rp, ring_origin, "out")
    clk = placed(dp, div_origin, "clk_in")
    p.via_stack(*out, 42, 46, pad=680)
    p.via_stack(*clk, 42, 46, pad=680)
    p.route(L_M4, [out, (clk[0], out[1]), clk], 500)
    # The dynamic divider has no static state: a parked one conducts about
    # 1.5 mA. Its VDD (and n-well) is switched by a header that is off while
    # `analog` is high, the same level that stops the ring.
    header = draw_mos_array(layout, cell, *HEADER_ORIGIN, "pfet_03v3", *HEADER)
    pt = placed(dp, div_origin, "vss")
    to_bus(pt, pt[0], "vss")
    for terminal in ("S", "B"):
        to_bus(header[terminal], header[terminal][0], "vdd")

    def bridge(a, b, y):
        """M4 risers at both ends, joined by an M3 run below the divider."""
        for pt in (a, (a[0], y), (b[0], y), b):
            p.via_stack(*pt, 42, 46, pad=680)
        p.route(L_M4, [a, (a[0], y)], 500)
        p.route(L_M3, [(a[0], y), (b[0], y)], 500)
        p.route(L_M4, [(b[0], y), b], 500)

    bridge(header["D"], placed(dp, div_origin, "vdd"), 25_200)
    gate_tap = (-500, cp["a2"][1])
    p.route(L_M3, [cp["a2"], gate_tap], 500)
    bridge(header["G"], gate_tap, 23_600)

    # Connect the drops within the head as well as at its parent boundary.
    bus_pins = {}
    for bus, y in BUS_Y.items():
        bus_pins[bus] = (-10_000, y)
        p.route(L_M3, [bus_pins[bus], (tap[0], y)], BUS_W[bus])

    pins = {
        **bus_pins,
        "sel": cp["a0"],
        "analog": cp["a2"],
        "isup": cp["vsup"],
        "tap": tap,
        "count": placed(dp, div_origin, "div_out"),
    }
    spice = [
        *ro_sp,
        *cb_sp,
        *div_sp,
        f".subckt {cell.name} {' '.join(pins)}",
        f"Xcb sel vdd analog vdd phi1 phi2 isup tap vdd vss ring_en {cb.name}",
        f"Xro ring_en tap buffered vdd vss {ro.name}",
        *mos_spice_cards("hdr", "vdiv", "analog", "vdd", "vdd", "pfet_03v3", *HEADER),
        f"Xdiv buffered count vdiv vss {div.name}",
        ".ends",
    ]
    return cell, pins, spice


def _kelvin_end(p, metal, x, side, *, existing_force_via=False):
    """Distinct force and sense vias land directly on the unmarked line end."""
    force_y, sense_y = LINE_Y - 3_000, LINE_Y - 1_000
    p.box(metal, x - 1_000, force_y - 700, x + 1_000, LINE_Y)
    if not existing_force_via:
        p.via_stack(x, force_y, 42, metal, pad=1_200)
    p.via_stack(x, sense_y, 42, metal, pad=1_200)
    force = (x + side * 6_000, force_y)
    p.route(L_M3, [(x, force_y), force], 600)
    p.box(L_M3_RES, x + side * 2_000, force_y - 300, x + side * 4_000, force_y + 300)
    return force, (x, sense_y)


def build_rf_tl_cell(layout):
    cell = layout.create_cell("rf_tl")
    head, hp, children = _readout(layout)
    pins, lines, references = {}, {}, {}
    branches = []
    keepouts = []

    def pin(p, name, x, y):
        p.square(L_M3, x, y, 640)
        p.label(name, x, y, L_M3_LBL)
        pins[name] = (x + p.offset[0], y + p.offset[1])
        return name

    origin = 0
    # Each pair brackets its reference. Retain both terminal landings and
    # via stacks on the reference, with their edges touching as a Kelvin short.
    specs = []
    for prefix, group in groupby(RF_TL_SPECS, key=lambda s: s[0].rsplit("_", 1)[0]):
        short, long = group
        specs.extend((short, (f"ref_{prefix}", short[1], None, None, 0, 0, 0, short[-1]), long))

    for tag, metal, mark, model, pitch, legs, length, shield in specs:
        p = Pen(layout, cell, (origin, 0))
        cell.insert(db.CellInstArray(head.cell_index(), db.Trans(origin, 0)))
        ax, _ = hp["tap"]
        bx = ax + ((legs - 1) * pitch if length else 2_000)
        layer_name = "Metal4" if metal == 46 else "Metal5"
        if length:
            info = _draw_tl_meander(
                p, ax, LINE_Y, metal, mark, pitch, legs, length, shield, continuous_shield=shield
            )
            ground = info["vss_mesh"]
            leg_length = (length - (legs - 1) * (pitch - 2_000)) // legs
            lines[tag] = {
                "metal": layer_name,
                "length_nm": length,
                "width_nm": 2_000,
                "legs": legs,
                "pitch_nm": pitch,
                "shielded": shield,
                "first_leg_nm": [origin + ax, LINE_Y],
                "reference": "ref_" + tag.rsplit("_", 1)[0],
            }
        else:
            leg_length = 0
            references[tag] = {"metal": layer_name, "shielded": shield}
            ground = None
            if shield:
                p.box(L_M2, ax - 10_000, LINE_Y - 8_000, bx + 10_000, LINE_Y + 8_000)
                ground = (ax - 8_000, LINE_Y - 4_500)
                p.via_stack(*ground, 36, 42, pad=1_000)
                rails = (ax - 6_000, bx + 6_000)
                references[tag]["flanks_nm"] = [[origin + rail, LINE_Y] for rail in rails]
                references[tag]["plane_nm"] = [origin + ax, LINE_Y]
                for rail in rails:
                    p.box(metal, rail - 2_000, LINE_Y - 5_000, rail + 2_000, LINE_Y + 5_000)
                    p.via_stack(rail, LINE_Y - 4_500, 36, metal, pad=1_200)
        if ground:
            gx, gy = ground
            p.via_stack(gx, gy, 42, 46, pad=760)
            p.route(L_M4, [ground, (gx, BUS_Y["vss"])], 700)
            p.via_stack(gx, BUS_Y["vss"], 42, 46, pad=760)
        keepouts.append(
            [origin + ax - 10_000, LINE_Y - 8_000, origin + bx + 10_000, LINE_Y + leg_length + 8_000]
        )

        fa, sa = _kelvin_end(p, metal, ax, -1, existing_force_via=bool(length))
        fb, sb = _kelvin_end(p, metal, bx, 1)
        sense_a = pin(p, f"sense_a_{tag}", *sa)
        sense_b = pin(p, f"sense_b_{tag}", *sb) if length else sense_a
        for side, fxy, sense in (("a", fa, sense_a), ("b", fb, sense_b)):
            force = pin(p, f"force_{side}_{tag}", *fxy)
            branches.append(f"R{force} {force} {sense} rm3 l=2u w=0.6u")
        if length:
            branches.append(f"Rline_{tag} {sense_a} {sense_b} {model} l={spice_u(length)} w=2u")
        ports = [
            *BUS_Y,
            *(pin(p, f"{n}_{tag}", *hp[n]) for n in ("sel", "analog", "isup")),
            sense_a,
            pin(p, f"count_{tag}", *hp["count"]),
        ]
        branches.append(f"Xhead_{tag} {' '.join(ports)} {head.name}")
        last_origin = origin
        origin += max(head.bbox().right, bx + 10_000) + 18_000

    p = Pen(layout, cell)
    for bus, y in BUS_Y.items():
        p.route(L_M3, [hp[bus], (last_origin + hp[bus][0], y)], BUS_W[bus])
        pin(p, bus, *hp[bus])
    netlist = [*children, f".subckt rf_tl {' '.join(pins)}", *branches, ".ends"]
    # Subckt instances stay hierarchical in both references. Only the PDK
    # primitive call syntax differs between the foundry reader and ngspice.
    foundry = [("M" + ln[1:]) if ln.startswith("X") and " w=" in ln else ln for ln in netlist]
    first_x, first_y = lines[RF_TL_SPECS[0][0]]["first_leg_nm"]
    info = {
        "cell": cell.name,
        "pins_nm": pins,
        "lines": lines,
        "supply_rail_width_nm": RAIL_W,
        "references": references,
        "metal_fill_keepouts_nm": keepouts,
        "fault_controls": {
            "line_open": ("cut", 81, first_x - 1_100, first_y + 6_000, first_x + 1_100, first_y + 7_000),
            "force_via4_open": ("cut", 41, first_x - 150, first_y - 3_150, first_x + 150, first_y - 2_850),
            "force_lead_bypassed": ("add", 42, first_x - 6_000, first_y - 4_200, first_x, first_y - 3_100),
        },
    }
    return cell, info, simulation_form(netlist), foundry
