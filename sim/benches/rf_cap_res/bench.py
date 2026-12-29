#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""rf_cap_res benches: RF-M, RF-S and RF-R CBCM measurability plus the CBCM mismatch floor.

Every experiment under this directory is a standard `sim/harness` testbench
(`testbench/tb.json` + a netlist fragment) that checks one question for the
on-die readout: is the structure measurable at the pinned 6.25 MHz `cbcm_drive`
ceiling, against its matched on-die reference. Nothing here is evidence that
silicon or the PDK models match.

    rf_m        RF-M   10x10 and 25x25 um option-B MIM CBCM pair vs. one no-DUT branch
    rf_s        RF-S   3.3 V / 6.0 V MOSCAP CBCM pairs vs. one no-DUT branch per oxide,
                       bottom plates on the shared V_b node behind the on-die MIM
                       decoupling bank (delta_Vb <= 1%), one DUT clocked per slot
    rf_r        RF-R   five unsalicided resistors as CBCM parasitic-capacitance DUTs vs.
                       one no-DUT branch, plus 100 uA 4-terminal DC Kelvin copies
    cbcm_floor blank-vs-blank CBCM pair, local mismatch on, one seeded deck per sample
                       (the 3-sigma term of the CBCM qualification floor)

The grids run through `klt sim` on the batch fleet (`--wait-for-capacity 600`),
never as a hand-launched local grid; `sim/benches/klt_decks.py` is the transport
and the evidence record is the harness's own. The corner set is the GF180MCU-D
`.lib` section list each device family needs (MOS, resistor, MIM and MOSCAP
sections), named after the classic five corners; the harness registry is not
touched.

    python3 sim/benches/rf_cap_res/bench.py compose rf_m
    python3 sim/benches/rf_cap_res/bench.py submit rf_m          # batch fleet
    python3 sim/benches/rf_cap_res/bench.py attach rf_m --job-id <id>
    python3 sim/benches/rf_cap_res/bench.py record rf_m
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import io
import json
import math
import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parents[1]
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from benches import klt_decks as kd  # noqa: E402
from harness import report as report_mod  # noqa: E402
from harness import testbench  # noqa: E402
from harness.corners import Corner, PvtPoint, build_grid  # noqa: E402

REPO_ROOT = SIM_DIR.parent
EXPERIMENTS = ("rf_m", "rf_s", "rf_r", "cbcm_floor", "rf_r_heads")
FLOOR = "cbcm_floor"
HEADS = "rf_r_heads"

#: GF180MCU-D model-library sections per process corner: the MOS section plus
#: the resistor, MIM and MOSCAP sections the rf_cap_res DUTs need. fs/sf have
#: no resistor/MIM/MOSCAP sections in the PDK and take the typical ones.
SECTIONS: dict[str, tuple[str, ...]] = {
    "tt": ("typical", "res_typical", "mimcap_typical", "moscap_typical"),
    "ff": ("ff", "res_ff", "mimcap_ff", "moscap_ff"),
    "ss": ("ss", "res_ss", "mimcap_ss", "moscap_ss"),
    "fs": ("fs", "res_typical", "mimcap_typical", "moscap_typical"),
    "sf": ("sf", "res_typical", "mimcap_typical", "moscap_typical"),
}

#: RF-S independent MOSCAP/MIM cross-corner (slow MOSCAP, fast MIM bank), the
#: binding condition for delta_Vb that the tied-skew grid cannot reach.
CROSS_SECTIONS: dict[str, tuple[str, ...]] = {
    f"{mos}_mosss_mimff": (section, "res_typical", "mimcap_ff", "moscap_ss")
    for mos, section in (("tt", "typical"), ("ff", "ff"), ("ss", "ss"))
}

#: RF-R head share over the PDK's `res_statistical` global resistor spread.
HEADS_SECTIONS = ("typical", "res_statistical", "mimcap_typical", "moscap_typical")
HEADS_SEEDS = 256
HEADS_CONTROL_SEEDS = 1
HEADS_TEMPERATURES_C = (-40.0, 27.0)

#: The mandated evidence matrix: five process corners x three temperatures x
#: nominal supply +/-10 %.
TEMPERATURES_C = (-40.0, 27.0, 125.0)
SUPPLIES_V = (2.97, 3.3, 3.63)

#: Seeded blank-vs-blank campaign: mismatch draws per process corner at 27 C
#: and nominal supply (the sibling precedent, gf180-cryo-char, uses 128), plus
#: three mismatch-off control seeds per corner that must collapse the spread.
#: Per-unit engine timeout and the batch job split. The fleet kills a job at
#: its whole-job ceiling (3600 s) and bounds a job conservatively as
#: timeout_s x units + 120 s, so the split keeps every job under it.
UNIT_TIMEOUT_S = {
    "rf_m": 30.0,
    "rf_s": 30.0,
    "rf_r": 30.0,
    "cbcm_floor": 4.0,
    "rf_r_heads": 4.0,
}
MAX_UNITS_PER_JOB: dict[str, int] = {}

FLOOR_SEEDS = 128
FLOOR_CONTROL_SEEDS = 3
FLOOR_TEMPERATURE_C = 27.0
FLOOR_SUPPLY_V = 3.3
SEED_BASE = 1001


def corners(processes: list[str]) -> list[Corner]:
    table = {**SECTIONS, **CROSS_SECTIONS}
    return [
        Corner(name, table[name], f"GF180MCU-D sections {', '.join(table[name])}")
        for name in processes
    ]


def load(experiment: str) -> testbench.Testbench:
    if experiment not in EXPERIMENTS:
        raise SystemExit(
            f"unknown experiment {experiment!r}; known: {', '.join(EXPERIMENTS)}"
        )
    return testbench.load(HERE / experiment)


def run_dir(experiment: str, processes: list[str] | None = None) -> Path:
    cross = processes and all(p in CROSS_SECTIONS for p in processes)
    return HERE / experiment / "_build" / ("fleet-cross" if cross else "fleet")


def plan(
    experiment: str, processes: list[str], point: tuple[str, float, float] | None = None
) -> tuple[testbench.Testbench, list[kd.Unit]]:
    """The testbench and every unit of one experiment's grid, in grid order.

    `point` (`(corner, temp_c, vdd)`) narrows the grid to one PVT point: the
    single-unit debug probe that may run on the local ngspice.
    """
    tb = load(experiment)
    pdk = kd.resolve_pdk()
    if experiment == HEADS:
        return tb, _heads_units(tb, pdk, point)
    if experiment != FLOOR:
        if point is not None:
            points = [PvtPoint(corners([point[0]])[0], point[1], point[2])]
        else:
            points = build_grid(
                corners(processes), list(TEMPERATURES_C), list(SUPPLIES_V)
            )
        return tb, [kd.Unit(p, kd.portable_deck(tb, pdk, p)) for p in points]
    if point is not None:
        proc, seed = point[0], int(point[1])
        # seeds below SEED_BASE are the campaign's mismatch-off controls
        return tb, _seeded_units(tb, pdk, proc, [(seed, seed >= SEED_BASE)])
    seeds = [(s, True) for s in range(SEED_BASE, SEED_BASE + FLOOR_SEEDS)]
    seeds += [(s, False) for s in range(FLOOR_CONTROL_SEEDS)]
    units = [u for proc in processes for u in _seeded_units(tb, pdk, proc, seeds)]
    return tb, units


def _seeded_units(tb, pdk, proc: str, seeds: list[tuple[int, bool]]) -> list[kd.Unit]:
    units: list[kd.Unit] = []
    for seed, mismatch in seeds:
        name = f"{proc}_s{seed:04d}" if mismatch else f"{proc}_ctrl{seed}"
        point = PvtPoint(
            Corner(
                name,
                SECTIONS[proc],
                f"{proc}, seed {seed}, mismatch {'on' if mismatch else 'off'}",
            ),
            FLOOR_TEMPERATURE_C,
            FLOOR_SUPPLY_V,
        )
        deck = kd.portable_deck(tb, pdk, point)
        if not mismatch:
            deck = deck.replace(
                ".param sw_stat_mismatch=1", ".param sw_stat_mismatch=0"
            )
        wrapper, inputs = kd.seeded_deck(deck, seed, f"{point.corner_id}.dut.cir")
        units.append(kd.Unit(point, wrapper, inputs))
    return units


def _heads_units(tb, pdk, point=None) -> list[kd.Unit]:
    """Seeded `res_statistical` draws (global spread on) plus nominal controls."""
    seeds = [(s, True) for s in range(SEED_BASE, SEED_BASE + HEADS_SEEDS)]
    seeds += [(s, False) for s in range(HEADS_CONTROL_SEEDS)]
    temps = HEADS_TEMPERATURES_C
    if point is not None:
        temps, seeds = (point[1],), [(SEED_BASE, True)]
    units = []
    for temp in temps:
        for seed, spread in seeds:
            name = f"mc_s{seed:04d}" if spread else f"mc_ctrl{seed}"
            state = "on" if spread else "off"
            corner = Corner(
                name, HEADS_SECTIONS, f"res_statistical, seed {seed}, spread {state}"
            )
            pvt = PvtPoint(corner, temp, FLOOR_SUPPLY_V)
            deck = kd.portable_deck(tb, pdk, pvt)
            if not spread:
                deck = deck.replace(
                    ".param sw_stat_global=1", ".param sw_stat_global=0"
                )
            wrapper, inputs = kd.seeded_deck(deck, seed, f"{pvt.corner_id}.dut.cir")
            units.append(kd.Unit(pvt, wrapper, inputs))
    return units


def compose(
    experiment: str,
    processes: list[str],
    *,
    backend: str,
    point: tuple[str, float, float] | None = None,
) -> kd.Run:
    _, units = plan(experiment, processes, point)
    return kd.write_run(
        units,
        run_dir(experiment, processes),
        pdk=kd.resolve_pdk(),
        backend=backend,
        timeout_s=UNIT_TIMEOUT_S[experiment],
        max_units_per_job=MAX_UNITS_PER_JOB.get(experiment),
    )


def read(
    experiment: str, processes: list[str], point: tuple[str, float, float] | None = None
) -> kd.Run:
    _, units = plan(experiment, processes, point)
    return kd.read_run(run_dir(experiment, processes), units)


def reopen(experiment: str, processes: list[str]) -> kd.Run:
    """A submitted run that may not have a report yet (status, attach)."""
    _, units = plan(experiment, processes)
    return kd.open_run(run_dir(experiment, processes), units)


#: Mismatch-off controls run identical circuits: they must agree (0.001 aF).
CONTROL_SPREAD_MAX_F = 1e-21


def control_failures(stats: dict[str, dict]) -> list[dict]:
    """Check failures for a missing or divergent mismatch-off control."""
    failures = []
    for proc, s in stats.items():
        spread = s["control_spread_f"]
        if s["control_n"] < FLOOR_CONTROL_SEEDS or spread is None:
            note = f"{proc}: {s['control_n']} of {FLOOR_CONTROL_SEEDS} controls ok"
        elif spread > CONTROL_SPREAD_MAX_F:
            note = f"{proc}: mismatch-off controls differ by {spread * 1e18:.4f} aF"
        else:
            continue
        failures.append(
            {"measurement": "dc_err", "kind": "control_spread", "note": note}
        )
    return failures


def floor_stats(results: list) -> dict[str, dict]:
    """Per process corner: mean, sample sigma and 3 sigma of dc_err over the seeds."""
    stats: dict[str, dict] = {}
    for proc in SECTIONS:
        seeds = [
            r
            for r in results
            if r.status == "ok"
            and r.point.corner.name.startswith(f"{proc}_s")
            and "dc_err" in r.measurements
        ]
        ctrl = [
            r.measurements["dc_err"]
            for r in results
            if r.status == "ok"
            and r.point.corner.name.startswith(f"{proc}_ctrl")
            and "dc_err" in r.measurements
        ]
        if not seeds:
            continue
        values = [r.measurements["dc_err"] for r in seeds]
        mean = sum(values) / len(values)
        sigma = (
            math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
            if len(values) > 1
            else 0.0
        )
        stats[proc] = {
            "n": len(values),
            "mean_f": mean,
            "sigma_f": sigma,
            "three_sigma_f": 3.0 * sigma,
            "control_spread_f": (max(ctrl) - min(ctrl)) if ctrl else None,
            "control_n": len(ctrl),
        }
    return stats


def _fmt(value: float) -> str:
    return f"{value * 1e18:.4f}"


def render_floor_markdown(record: dict) -> str:
    """The harness record layout with the per-seed point list replaced by a
    per-corner statistics table (a seeded campaign has 655 near-identical decks)."""
    env = record["environment"]
    grid = record["grid"]
    lines = [
        f"# {record['record_id']}",
        "",
        f"**Status**: {record['status']}",
        f"**Experiment**: {record['experiment']}",
        f"**Started (UTC)**: {record['started_utc']}",
        "",
        f"**Claim**: {record['claim'] or '(none stated)'}",
        "",
        "- **Corner matrix run**:",
        f"  - Process: {', '.join(c['name'] for c in grid['corners'][:1])} ... "
        f"({len(grid['corners'])} seeded or control corners)",
        "  - Temperature: " + ", ".join(f"{t:g} C" for t in grid["temperatures_c"]),
        "  - Supply: " + ", ".join(f"{v:.2f} V" for v in grid["supplies_v"]),
        f"  - Requested matrix coverage: {grid['points']} points requested",
        f"  - Completed result coverage: {grid['points_ok']} of {grid['points']} requested points completed",
    ]
    if record["matrix"]["full"]:
        lines.append("  - Full PVT matrix.")
    else:
        lines.append(
            "  - **Subset of the mandated PVT matrix.** Gaps: "
            + "; ".join(record["matrix"]["missing"])
            + "."
        )
    lines.append("  - Justification: " + (record["subset_reason"] or "(none given)"))
    tbp = record.get("testbench") or {}
    lines += [
        "",
        "## Input provenance",
        f"- **Netlist provenance**: {tbp.get('netlist_provenance')}",
        f"- **Manifest SHA-256**: `{tbp.get('manifest_sha256')}`",
        f"- **Netlist fragment SHA-256**: `{tbp.get('netlist_sha256')}`",
    ]
    lines += ["", "## Evidence"]
    lines += record.get("_evidence_lines") or ["- (no extension fields)"]
    lines += ["", "## Result"]
    if record["status"] == "pass":
        lines.append("**PASS** — all spec checks satisfied on every seed.")
    elif record["status"] == "error":
        lines.append(
            f"**ERROR** — {grid['points'] - grid['points_ok']} of {grid['points']} seeds did not "
            "complete; see the klt sim report in the evidence bundle."
        )
    else:
        lines.append("**FAIL**")
        lines += [
            f"- {report_mod.describe_failure(f)}" for f in record["checks"]["failures"]
        ]
    lines += [
        "",
        "### Blank-vs-blank mismatch floor per process corner",
        "",
        "| Process | Seeds | mean dc_err (aF) | sigma (aF) | 3 sigma (aF) | mismatch-off control spread (aF) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    stats = record["_floor_stats"]
    for proc, s in stats.items():
        ctrl = "n/a" if s["control_spread_f"] is None else _fmt(s["control_spread_f"])
        lines.append(
            f"| {proc} | {s['n']} | {_fmt(s['mean_f'])} | {_fmt(s['sigma_f'])} | "
            f"{_fmt(s['three_sigma_f'])} | {ctrl} |"
        )
    lines += [
        "",
        "sigma is the sample standard deviation over the seeds; 3 sigma is the "
        "local-mismatch term of Delta_C_floor = |Delta C_route,sys| + 3 sigma_mismatch "
        "+ I_leak,err/(V_DD*f) in farads. Per-seed values are in `samples.csv` in the "
        "evidence bundle.",
        "",
    ]
    lines += ["## Summary"]

    def shown(name: str, value) -> str:
        return f"{value * 1e18:.4f} aF" if name == "dc_err" else f"{value:.6g}"

    for name, st in record["summary"].items():
        if st.get("n", 0) == 0:
            lines.append(f"- `{name}`: no successful measurements")
            continue
        spread = "n/a" if st["spread_pct"] is None else f"{st['spread_pct']:.6g}%"
        lines.append(
            f"- `{name}`: min {shown(name, st['min'])}, max {shown(name, st['max'])}, "
            f"mean {shown(name, st['mean'])}, spread {spread}"
        )
    lines += [
        "",
        "## Environment",
        f"- Harness: v{env['harness_version']} (upstream pattern: {env['harness_upstream']})",
        f"- ngspice: {env['ngspice']}",
        (
            f"- PDK: {env['pdk'].get('name')} {env['pdk'].get('variant')} "
            f"({env['pdk'].get('version')}, via {env['pdk'].get('discovered_via')})"
        ),
        f"- Python: {env['python']} on {env['platform']}",
        f"- git: {env['git'].get('short')} on {env['git'].get('branch')}"
        + (" (dirty)" if env["git"].get("dirty") else ""),
        f"- Evidence bundle: `{record['evidence_dir']}/`",
        "",
    ]
    return "\n".join(lines)


def record(
    run: kd.Run, experiment: str, processes: list[str], *, subset_reason: str = ""
) -> Path:
    """Append the harness evidence record for a collected run."""
    tb, _ = plan(experiment, processes)
    pdk = kd.resolve_pdk()
    report_bytes = run.report_path.read_bytes()
    if experiment != FLOOR:
        if experiment == HEADS:
            subset_reason = subset_reason or (
                "seeded res_statistical campaign at -40 and 27 C, nominal supply: the "
                "head share is a resistor-spread statistic, not a PVT sweep"
            )
        elif all(p in CROSS_SECTIONS for p in processes):
            subset_reason = (
                "independent slow-MOSCAP / fast-MIM cross-corner of the RF-S ripple "
                "bound; complements the tied-skew 5-corner grid"
            )
        out = kd.record(
            run,
            tb,
            pdk,
            [u.point for u in run.units],
            repo_root=REPO_ROOT,
            subset_reason=subset_reason,
        )
        return tb.experiment_dir / report_mod.RECORDS_DIR / f"{out['record_id']}.md"

    kd.verify_inputs(run, tb)
    results = kd.to_results(run, tb, log_dir=None)
    stats = floor_stats(results)
    worst = max((s["three_sigma_f"] for s in stats.values()), default=0.0)
    receipt = run.directory / "submit-receipt.json"
    launched = (
        json.loads(receipt.read_text()).get("launched_at")
        if receipt.is_file()
        else None
    )
    started = (
        _dt.datetime.fromisoformat(launched.replace("Z", "+00:00"))
        if launched
        else _dt.datetime.now(_dt.timezone.utc)
    )
    git = report_mod.git_provenance(REPO_ROOT)
    record_id, bundle = report_mod.reserve_record_id(
        REPO_ROOT, tb.experiment_dir, started, git
    )
    try:
        testbench.freeze(tb, bundle / "frozen")
        report_digest = report_mod.bundle_report(
            bundle, "klt-sim", report_bytes, REPO_ROOT
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(
            [
                "process",
                "corner",
                "seed",
                "mismatch",
                "status",
                "dc_err_f",
                "i_a_a",
                "i_b_a",
            ]
        )
        for r in results:
            name = r.point.corner.name
            proc, _, tag = name.partition("_")
            seed = int(tag.lstrip("sctrl"))
            writer.writerow(
                [
                    proc,
                    name,
                    seed,
                    "off" if tag.startswith("ctrl") else "on",
                    r.status,
                    r.measurements.get("dc_err", ""),
                    r.measurements.get("i_a", ""),
                    r.measurements.get("i_b", ""),
                ]
            )
        (bundle / "samples.csv").write_text(buffer.getvalue())
        evidence = replace(
            tb.evidence,
            extra={
                **tb.evidence.extra,
                "Mismatch floor (3 sigma)": "; ".join(
                    f"{proc}: {_fmt(s['three_sigma_f'])} aF over {s['n']} seeds"
                    for proc, s in stats.items()
                ),
                "Worst-corner 3 sigma": f"{_fmt(worst)} aF",
                "klt sim report (paths redacted) sha256": report_digest,
            },
        )
        out = report_mod.build_record(
            replace(tb, evidence=evidence),
            pdk,
            [u.point for u in run.units],
            results,
            kd.engine_version(run),
            REPO_ROOT,
            record_id,
            started.isoformat(),
            sum(r.seconds for r in results),
            subset_reason=subset_reason
            or (
                "seeded mismatch campaign at 27 C and nominal supply: the floor is a "
                "local-mismatch statistic per process corner, not a PVT sweep"
            ),
            statistical_convention=(
                f"{FLOOR_SEEDS} independent seeds per process corner with sw_stat_global=0 and "
                f"sw_stat_mismatch=1 (setseed before the circuit is sourced); sigma is the sample "
                f"standard deviation; {FLOOR_CONTROL_SEEDS} mismatch-off seeds per corner are the "
                "collapse control"
            ),
            git=git,
            evidence_dir=bundle,
        )
        failures = control_failures(stats)
        if failures:
            out["checks"]["failures"] = [*out["checks"]["failures"], *failures]
            if out["status"] == "pass":
                out["status"] = "fail"
        out["_floor_stats"] = stats
        report_mod.write_netlist_snapshot(tb, tb.experiment_dir, record_id)
        path = kd.write_record_text(out, render_floor_markdown(out), tb.experiment_dir)
    except BaseException as exc:
        report_mod.mark_incomplete(
            bundle, f"record aborted: {type(exc).__name__}: {exc}"
        )
        raise
    report_mod.finalize_bundle(bundle)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "action",
        choices=(
            "compose",
            "submit",
            "status",
            "attach",
            "record",
            "run-local",
            "list",
        ),
    )
    parser.add_argument("experiment", nargs="?", choices=EXPERIMENTS)
    parser.add_argument(
        "--corners", default=",".join(SECTIONS), help="process corners to run"
    )
    parser.add_argument("--job-id", help="batch job id for status/attach")
    parser.add_argument(
        "--subset-reason",
        default="",
        help="justification for a recorded subset of the matrix",
    )
    parser.add_argument(
        "--max-wait-s", type=float, default=1500.0, help="polling cap for status"
    )
    parser.add_argument(
        "--point",
        help="single PVT point `corner:temp_c:vdd` (or `corner:seed` for the floor), "
        "for a local debug probe",
    )
    args = parser.parse_args(argv)
    if args.action == "list":
        for name in EXPERIMENTS:
            print(name)
        return 0
    if args.experiment is None:
        parser.error("an experiment is required")
    processes = [p.strip() for p in args.corners.split(",") if p.strip()]
    known = {**SECTIONS, **(CROSS_SECTIONS if args.experiment == "rf_s" else {})}
    unknown = [p for p in processes if p not in known]
    if unknown:
        parser.error(f"unknown corner(s) {unknown}; known: {', '.join(SECTIONS)}")
    subset_reason = args.subset_reason or (
        ""
        if len(processes) == len(SECTIONS)
        else f"bring-up subset: corners {', '.join(processes)} only"
    )
    point = None
    if args.point:
        fields = args.point.split(":")
        if args.experiment == FLOOR:
            point = (fields[0], float(fields[1]), FLOOR_SUPPLY_V)
        else:
            point = (fields[0], float(fields[1]), float(fields[2]))
    try:
        if args.action == "compose":
            run = compose(args.experiment, processes, backend="batch")
            print(f"{run.request}: {len(run.units)} units")
        elif args.action == "submit":
            run = compose(args.experiment, processes, backend="batch")
            kd.freeze_inputs(run, load(args.experiment))
            receipt = kd.submit(run)
            job = receipt.get("job_id") or (receipt.get("job") or {}).get("job_id")
            print(f"job {job}: {len(run.units)} units submitted")
        elif args.action == "status":
            run = reopen(args.experiment, processes)
            if not args.job_id:
                receipt = json.loads(
                    (run.directory / "submit-receipt.json").read_text()
                )
                args.job_id = receipt.get("job_id") or (receipt.get("job") or {}).get(
                    "job_id"
                )
            state = kd.wait_for_job(run, args.job_id, max_wait_s=args.max_wait_s)
            print(f"job {args.job_id}: {state}")
            return 0 if state in ("done", "succeeded", "collected") else 3
        elif args.action == "attach":
            run = reopen(args.experiment, processes)
            if not args.job_id:
                receipt = json.loads(
                    (run.directory / "submit-receipt.json").read_text()
                )
                args.job_id = receipt.get("job_id") or (receipt.get("job") or {}).get(
                    "job_id"
                )
            run = kd.attach(run, args.job_id)
            print(
                f"{run.report_path}: status {run.report['status']}, "
                f"{run.report['passed']} passed, {run.report['errored']} errored"
            )
        elif args.action == "record":
            run = read(args.experiment, processes)
            path = record(run, args.experiment, processes, subset_reason=subset_reason)
            print(f"wrote {path}")
        elif args.action == "run-local":
            if point is None:
                parser.error("run-local needs --point corner:temp_c:vdd")
            run = compose(args.experiment, processes, backend="local", point=point)
            if len(run.units) != 1:
                raise kd.FleetError(
                    f"run-local is for a single-unit debug probe; this grid has {len(run.units)} units "
                    "(submit it to the batch fleet)"
                )
            run = kd.run_local(run, kd.resolve_pdk())
            tb = load(args.experiment)
            for res in kd.to_results(run, tb):
                print(res.status, res.point.corner_id, res.message)
                for name, value in res.measurements.items():
                    print(f"  {name:24s} {value:.6e}")
    except kd.FleetError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
