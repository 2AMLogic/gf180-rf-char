# SPDX-License-Identifier: Apache-2.0
"""Tabulate the RF-SUB handoff-phase records, and where the select minimum of
each switching-bank record falls.

``<dir>/inputs.json`` lists the 5 ps handoff records under ``records``, the
2.5 ps ones under ``fine_records`` and, under ``reference``, the finer-step
switching-bank campaign whose points they examine (that campaign names its own
5 ps reference). ``<dir>/log-sha256.json`` pins the handoff logs by path
relative to this bench family; the switching-bank logs keep their own pins.

Three tables are written:

* ``select_location.csv``: for every point of the two switching-bank
  campaigns, the select minimum in each averaging window and over the whole
  run, when the whole-run minimum occurs and the phase of that run's handoff;
* ``handoff.csv``: each handoff of each handoff record, both solver settings
  side by side;
* ``handoff_points.csv``: each record's range over phase and how its recorded
  handoff compares with the switching-bank record of the same point.

    python3 sim/benches/rf_sub/bank_handoff_pvt.py sim/benches/rf_sub/pvt/<id>
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from benches import pvt_tables
from benches.rf_sub import bank_handoff, bank_supply, bank_supply_pvt

BENCH, FINE_BENCH = bank_handoff.SETTINGS
#: Reference campaign bench -> column suffix, in table order.
REFERENCE = {bank_supply_pvt.BENCH: "", bank_supply_pvt.FINE_BENCH: "_fine"}
#: How the switching-bank manifest sizes its handoff from the logged lead-in.
HANDOFF_CARDS = (
    f"let span = {bank_supply.OBSERVE_PERIODS}*lead/8",
    f"let end_dummy_s = {bank_handoff.DUMMY_OPENS_NS}n+$handoff",
)
#: The whole-run minimum is logged with its time; the levels are measurements.
MINIMUM_AT = re.compile(r"^select_min\s*=\s*\S+\s+at=\s*(\S+)", re.M)
LOGGED = re.compile(r"^(lead|start_dummy|stop_dummy)\s*=\s*(\S+)", re.M)


def select_limit(tb, name: str) -> float:
    limit = tb.checks[name]
    if set(limit) != {"min"}:
        raise ValueError(f"{name}: expected a lower limit only")
    return limit["min"]


def location(text: str, values: dict, tb) -> dict:
    """Where one switching-bank run's select minimum falls, from its log.

    The handoff time is rebuilt from the logged lead-in as the manifest sizes
    it. The log keeps six digits, so it is good to about 1 ps. The phase is
    that time after the preceding raw rising edge, with the edges extended at
    the period of the dummy window.

    ``segment`` places the whole-run minimum by its time. ``b50`` starts where
    the handoff interval ends, before the B50 averaging window opens.
    ``select_fails`` names the averaging window that misses the limit. When
    both pass and the whole run does not, it is ``handoff`` only if the minimum
    falls in the handoff interval, and ``outside`` at any other time. The log
    gives one minimum, so neither label excludes a second, shallower dip.
    """
    if not all(card in tb.analyses for card in HANDOFF_CARDS):
        raise ValueError("manifest does not size its handoff as expected")
    times = MINIMUM_AT.findall(text)
    logged = {m[1]: float(m[2]) for m in LOGGED.finditer(text)}
    if len(times) != 1 or len(logged) != 3:
        raise ValueError("log lacks the time of its select minimum or a window time")
    at = float(times[0])
    lowest = values["selected_min_frac"]
    dummy, pair = values["selected_dummy_frac"], values["selected_pair_frac"]
    handoff = (
        bank_handoff.DUMMY_OPENS_NS * 1e-9
        + bank_supply.OBSERVE_PERIODS * logged["lead"] / 8
    )
    period = (logged["stop_dummy"] - logged["start_dummy"]) / 64
    windows = min(dummy, pair)
    if at < logged["start_dummy"]:
        segment = "startup"
    elif at <= handoff:
        segment = "dummy"
    elif at <= handoff + bank_handoff.TAIL_NS * 1e-9:
        segment = "handoff"
    else:
        segment = "b50"
    limit = select_limit(tb, "selected_min_frac")
    if {select_limit(tb, f"selected_{state}_frac") for state in ("dummy", "pair")} != {limit}:
        raise ValueError("window and whole-run select limits differ")
    if dummy < limit:
        fails = "dummy"
    elif pair < limit:
        fails = "b50"
    elif lowest < limit:
        fails = "handoff" if segment == "handoff" else "outside"
    else:
        fails = ""
    return {
        "select_dummy_pct": dummy * 100,
        "select_b50_pct": pair * 100,
        "select_min_pct": lowest * 100,
        "below_windows_pp": (windows - lowest) * 100,
        "min_after_handoff_ns": (at - handoff) * 1e9,
        "segment": segment,
        "handoff_ns": handoff * 1e9,
        "handoff_phase": ((handoff - logged["start_dummy"]) / period) % 1,
        "select_fails": fails,
    }


LOCATION_FORMAT = {
    "select_dummy_pct": ".3f",
    "select_b50_pct": ".3f",
    "select_min_pct": ".3f",
    "below_windows_pp": ".3f",
    "min_after_handoff_ns": ".2f",
    "segment": "",
    "handoff_phase": ".3f",
    "select_fails": "",
}


def reference_runs(directory: Path, root: Path = HERE) -> dict[str, dict[str, dict]]:
    """Bench -> point -> location, code and frozen netlist of the two campaigns
    named by the finer-step campaign ``directory``."""
    inputs, digests = pvt_tables.load_inputs(directory)
    if inputs.get("bench") != bank_supply_pvt.FINE_BENCH:
        raise ValueError("reference must be a finer-step switching-bank campaign")
    base_inputs, base_digests = pvt_tables.load_inputs(directory / inputs["reference"])
    bank_supply_pvt.check_solver_pair(
        root, base_inputs["records"][0], inputs["records"][0]
    )
    runs = {}
    for bench, records, pins in (
        (bank_supply_pvt.BENCH, base_inputs["records"], base_digests),
        (bank_supply_pvt.FINE_BENCH, inputs["records"], digests),
    ):
        runs[bench] = {
            point: {
                **location(text, values, tb),
                "code": values["held_code"],
                "netlist_sha256": tb.netlist_sha256,
            }
            for _, point, tb, values, text in bank_supply_pvt.units(
                records, pins, root, bench
            )
        }
    if sorted(runs[bank_supply_pvt.BENCH]) != sorted(runs[bank_supply_pvt.FINE_BENCH]):
        raise ValueError("the two reference campaigns cover different points")
    return runs


def location_rows(runs: dict[str, dict[str, dict]]) -> list[dict]:
    out = []
    for point in sorted(runs[bank_supply_pvt.BENCH]):
        row = {"point": point}
        for bench, suffix in REFERENCE.items():
            for column, spec in LOCATION_FORMAT.items():
                value = runs[bench][point][column]
                row[column + suffix] = format(value, spec) if spec else value
        out.append(row)
    return out


def handoff_runs(
    records: list[str], log_digests: dict[str, str], root: Path, bench: str
) -> dict[str, dict]:
    """Point -> record, measurements, failed checks and inputs of one setting."""
    return {
        point: {
            "record": record,
            "values": values,
            "failed_checks": " ".join(
                bank_supply_pvt.failed_checks(tb.checks, point, values)
            ),
            "limit": select_limit(tb, "select_recorded_frac"),
            "netlist_sha256": tb.netlist_sha256,
        }
        for record, point, tb, values, _ in bank_supply_pvt.units(
            records, log_digests, root, bench
        )
    }


def check_against_reference(point: str, run: dict, reference: dict) -> None:
    """A handoff record must be of the circuit and tester state it examines."""
    if run["netlist_sha256"] != reference["netlist_sha256"]:
        raise ValueError(f"{point}: circuit differs from the switching-bank record")
    if run["values"]["held_code"] != reference["code"]:
        raise ValueError(f"{point}: held code differs from the switching-bank record")


def handoff_rows(coarse: dict[str, dict], fine: dict[str, dict]) -> list[dict]:
    """One row per handoff, the two solver settings side by side."""
    out = []
    for point in sorted(coarse):
        for tag in bank_handoff.HANDOFFS:
            row = {"point": point, "handoff": tag}
            levels = []
            for run, suffix in ((coarse[point], ""), (fine[point], "_fine")):
                values = run["values"]
                level = values[f"select_{tag}_frac"]
                levels.append(level)
                row[f"phase{suffix}"] = f"{values[f'phase_{tag}']:.4f}"
                row[f"select_pct{suffix}"] = f"{level * 100:.3f}"
                row[f"dip_after_ps{suffix}"] = f"{values[f'dip_{tag}_after_s'] * 1e12:.1f}"
                row[f"below_limit{suffix}"] = "yes" if level < run["limit"] else ""
            row["select_change_pp"] = f"{(levels[1] - levels[0]) * 100:.3f}"
            out.append(row)
    return out


def point_rows(
    coarse: dict[str, dict], fine: dict[str, dict], reference: dict[str, dict[str, dict]]
) -> list[dict]:
    """One row per point and setting: the range over phase and the comparison
    of the recorded handoff with the switching-bank record of that point."""
    out = []
    for point in sorted(coarse):
        for run, step, bench in (
            (coarse[point], "5ps", bank_supply_pvt.BENCH),
            (fine[point], "2.5ps", bank_supply_pvt.FINE_BENCH),
        ):
            values = run["values"]
            sweep = sorted(
                (values[f"select_{tag}_frac"], values[f"phase_{tag}"])
                for tag in bank_handoff.SWEEP
            )
            below = sum(level < run["limit"] for level, _ in sweep)
            source = reference[bench][point]
            out.append(
                {
                    "point": point,
                    "step": step,
                    "record": run["record"],
                    "raw_mhz": f"{values['raw_hz'] * 1e-6:.2f}",
                    "code": f"{values['held_code']:.0f}",
                    "handoff_recorded_ns": f"{values['handoff_recorded_s'] * 1e9:.3f}",
                    "phase_recorded": f"{values['phase_recorded']:.4f}",
                    "select_recorded_pct": f"{values['select_recorded_frac'] * 100:.3f}",
                    "bank_record_select_min_pct": f"{source['select_min_pct']:.3f}",
                    "bank_record_segment": source["segment"],
                    "select_early_pct": f"{values['select_early_frac'] * 100:.3f}",
                    "early_minus_recorded_pp": f"{values['early_minus_recorded_frac'] * 100:.3f}",
                    "select_before_pct": f"{values['select_before_frac'] * 100:.3f}",
                    "sweep_min_pct": f"{sweep[0][0] * 100:.3f}",
                    "sweep_min_phase": f"{sweep[0][1]:.4f}",
                    "sweep_max_pct": f"{sweep[-1][0] * 100:.3f}",
                    "sweep_max_phase": f"{sweep[-1][1]:.4f}",
                    "phases_below_limit": f"{below}/{len(sweep)}",
                    "failed_checks": run["failed_checks"],
                }
            )
    return out


def tables(directory: Path, root: Path = HERE) -> dict[str, list[dict]]:
    inputs, digests = pvt_tables.load_inputs(directory)
    if inputs.get("bench") != BENCH:
        raise ValueError("not a handoff-phase campaign")
    reference = reference_runs(directory / inputs["reference"], root)
    coarse = handoff_runs(inputs["records"], digests, root, BENCH)
    fine = handoff_runs(inputs["fine_records"], digests, root, FINE_BENCH)
    if sorted(coarse) != sorted(fine):
        raise ValueError("the two solver settings cover different points")
    bank_supply_pvt.check_solver_pair(
        root,
        inputs["records"][0],
        inputs["fine_records"][0],
        (BENCH, FINE_BENCH),
        1 + len(bank_handoff.HANDOFFS),
    )
    for point in coarse:
        for run, bench in (
            (coarse[point], bank_supply_pvt.BENCH),
            (fine[point], bank_supply_pvt.FINE_BENCH),
        ):
            if point not in reference[bench]:
                raise ValueError(f"{point}: no switching-bank record")
            check_against_reference(point, run, reference[bench][point])
    return {
        "select_location": location_rows(reference),
        "handoff": handoff_rows(coarse, fine),
        "handoff_points": point_rows(coarse, fine, reference),
    }


def write(directory: Path) -> None:
    pvt_tables.write_tables(directory, tables(directory))


if __name__ == "__main__":
    write(Path(sys.argv[1]))
