#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""RF-SUB detector, supply and standalone-bank benches: one deck per PVT point through `klt sim`.

`sim/benches/klt_decks.py` is the fleet transport and the evidence record is
the harness's own. A single `--point` may run on the local ngspice.

    python3 sim/benches/rf_sub/bench.py run-local detector --point tt:27:3.3
    python3 sim/benches/rf_sub/bench.py submit detector            # batch fleet
    python3 sim/benches/rf_sub/bench.py status detector
    python3 sim/benches/rf_sub/bench.py attach detector
    python3 sim/benches/rf_sub/bench.py record detector
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parents[1]
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from benches import klt_decks as kd  # noqa: E402
from harness import cli, fleet, testbench, toolchain  # noqa: E402
from harness.corners import (  # noqa: E402
    PvtPoint,
    build_grid,
    resolve_corners,
    supply_points,
    with_families,
)

REPO_ROOT = SIM_DIR.parent
AC_BENCHES = {
    "bias_ac": "RF-SUB AC-coupled bank bias trim",
    "held_gain_ac_b50": "RF-SUB AC-coupled B50 held gain",
    "held_gain_ac_i50": "RF-SUB AC-coupled I50 held gain",
    "bank_supply_ac_b50": "RF-SUB AC-coupled B50 switching bank",
    "bank_supply_ac_i50": "RF-SUB AC-coupled I50 switching bank",
}
EXPERIMENTS = (
    *AC_BENCHES,
    "detector",
    "supply",
    "bias",
    "bias_return",
    "held_gain",
    "held_gain_return",
    "held_gain_b100",
    "held_gain_b200",
    "held_gain_b500",
    "held_gain_i50",
    "held_gain_i100",
    "held_gain_i200",
    "held_gain_i500",
    "bank_supply",
    "bank_supply_fine",
    "bank_supply_clamped",
    "bank_supply_buffered",
    "bank_supply_return",
    "bank_supply_i50",
    "bank_handoff",
    "bank_handoff_fine",
)

TIMEOUT_S = 70.0
# A longer single-supply unit for the parked trim and switching-bank benches.
SINGLE_SUPPLY_TIMEOUT_S = 3400.0
# Run the standalone transients and the 8192-point trim in fleet slices.
# Fine runs need the single-supply budget even at the fastest points.
SLICED_TIMEOUT_S = {
    **dict.fromkeys(AC_BENCHES, 1100.0),
    "bias": 1100.0,
    "bias_return": 1100.0,
    "held_gain": 1100.0,
    "held_gain_return": 1100.0,
    "held_gain_b100": 1100.0,
    "held_gain_b200": 1100.0,
    "held_gain_b500": 1100.0,
    "held_gain_i50": 1100.0,
    "held_gain_i100": 1100.0,
    "held_gain_i200": 1100.0,
    "held_gain_i500": 1100.0,
    "bank_supply": 1100.0,
    "bank_supply_fine": SINGLE_SUPPLY_TIMEOUT_S,
    "bank_supply_clamped": 1100.0,
    "bank_supply_buffered": 1100.0,
    "bank_supply_return": 1100.0,
    "bank_supply_i50": 1100.0,
    "bank_handoff": SINGLE_SUPPLY_TIMEOUT_S,
    "bank_handoff_fine": SINGLE_SUPPLY_TIMEOUT_S,
}
#: Benches whose every fleet job is one point: a unit needs the longer budget.
SINGLE_SUPPLY_ONLY = ("bank_supply_fine", "bank_handoff", "bank_handoff_fine")
#: Benches that take a three-supply slice or, with VDD, one longer point.
EITHER_SLICE = (
    *AC_BENCHES,
    "bias",
    "bias_return",
    "bank_supply",
    "bank_supply_clamped",
    "bank_supply_buffered",
    "bank_supply_return",
    "bank_supply_i50",
)
#: Benches that also take a whole process as one job: its nine points share
#: one worker, eight at a time, inside the fleet's whole-job ceiling.
PROCESS_SLICE = (
    *AC_BENCHES,
    "bias_return",
    "held_gain_return",
    "held_gain_b100",
    "held_gain_b200",
    "held_gain_b500",
    "held_gain_i50",
    "held_gain_i100",
    "held_gain_i200",
    "held_gain_i500",
    "bank_supply_clamped",
    "bank_supply_buffered",
    "bank_supply_return",
    "bank_supply_i50",
)
PROCESS_WORKERS = 8
PROCESS_UNIT_TIMEOUT_S = 1500.0
PROCESS_JOB_TIMEOUT_S = 3400.0
SLICE_REASONS = {
    **AC_BENCHES,
    "bias": "RF-SUB bias trim sweep",
    "bias_return": "RF-SUB bias trim sweep with the isolated pockets on the victim return",
    "held_gain": "RF-SUB held-bias gain",
    "held_gain_return": "RF-SUB held-bias gain of B50 with the isolated pockets on the victim return",
    "held_gain_b100": "RF-SUB held-bias gain of B100 with the isolated pockets on the victim return",
    "held_gain_b200": "RF-SUB held-bias gain of B200 with the isolated pockets on the victim return",
    "held_gain_b500": "RF-SUB held-bias gain of B500 with the isolated pockets on the victim return",
    "held_gain_i50": "RF-SUB held-bias gain of I50 with the isolated pockets on the victim return",
    "held_gain_i100": "RF-SUB held-bias gain of I100 with the isolated pockets on the victim return",
    "held_gain_i200": "RF-SUB held-bias gain of I200 with the isolated pockets on the victim return",
    "held_gain_i500": "RF-SUB held-bias gain of I500 with the isolated pockets on the victim return",
    "bank_supply": "RF-SUB switching-bank supply coupling",
    "bank_supply_fine": "RF-SUB switching-bank finer-step replay",
    "bank_supply_clamped": "RF-SUB switching bank with clamped rails",
    "bank_supply_buffered": "RF-SUB switching bank with the buffered-select what-if",
    "bank_supply_return": "RF-SUB switching bank addressing B50 with the isolated pockets on the victim return",
    "bank_supply_i50": "RF-SUB switching bank addressing I50 with the isolated pockets on the victim return",
    "bank_handoff": "RF-SUB handoff-phase sweep",
    "bank_handoff_fine": "RF-SUB handoff-phase sweep at the finer step",
}
#: The justification given at `submit` for a subset of the PVT matrix, kept in
#: the job's directory for `record`.
SUBSET_REASON = "subset-reason.txt"


def plan(experiment: str, point: tuple[str, float, float] | None = None):
    """The testbench and its units. Corners are the harness's own selection, so
    `python3 -m harness.cli run` composes the same models."""
    tb = testbench.load(HERE / experiment)
    if tb.evidence.monte_carlo is not None:
        raise ValueError(
            "RF-SUB plans one deck per PVT point. Use harness.cli run --backend klt "
            "for evidence.monte_carlo campaigns."
        )
    pdk = kd.resolve_pdk()
    if point:
        [corner] = with_families(resolve_corners([point[0]]), tb.model_families)
        points = [PvtPoint(corner, point[1], point[2])]
    else:
        points = build_grid(
            with_families(resolve_corners(tb.corners), tb.model_families),
            tb.temperatures_c,
            supply_points(tb.nominal_supply_v, tb.supply_tolerance),
        )
    return tb, pdk, [kd.Unit(p, fleet.portable_deck(tb, pdk, p)) for p in points]


def record(
    run, tb, pdk, points, subset_reason: str = "", slice_reason: str = ""
) -> int:
    """Append the evidence record; nonzero when the recorded grid did not pass.

    The worker's PDK stamp and engine are checked against the pins before an
    evidence record is reserved.
    A subset of the mandated PVT matrix needs a nonblank justification: the
    one given here, else the one kept at `submit`, else the slice's own.
    """
    if not subset_reason.strip() and (run.directory / SUBSET_REASON).is_file():
        subset_reason = (run.directory / SUBSET_REASON).read_text(encoding="utf-8")
    subset_reason = subset_reason.strip() or slice_reason
    if not cli.subset_reason_ok(tb, points, subset_reason):
        return 2
    fleet.read_report(run)
    pins = toolchain.load_pins(SIM_DIR)
    if pdk.version != pins.get("pdk_version", pdk.version):
        raise fleet.FleetError(
            f"local PDK {pdk.version!r} is not the pinned {pins['pdk_version']!r}"
        )
    identity = fleet.provenance(
        run, pdk, ngspice_min_major=pins.get("ngspice_min_major")
    )
    tb = replace(tb, evidence=replace(tb.evidence, fleet=identity))
    out = kd.record(
        run, tb, pdk, points, repo_root=REPO_ROOT, subset_reason=subset_reason.strip()
    )
    print(f"record {out['record_id']}: {out['status']}")
    return 0 if out["status"] in cli.PASSING_STATUSES else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("submit", "status", "attach", "record", "run-local")
    )
    parser.add_argument("experiment", choices=EXPERIMENTS)
    parser.add_argument("--point", help="corner:temp_c:vdd, for run-local")
    parser.add_argument(
        "--subset-reason",
        default="",
        help="for submit / record: why a subset of the PVT matrix is recorded",
    )
    parser.add_argument(
        "--slice",
        metavar="PROCESS[:TEMP[:VDD]]",
        help="fleet slice over the three supplies by default. "
        "bias and the 5 ps bank_supply benches accept VDD for a longer single-supply job. "
        "bank_supply_fine and the bank_handoff benches require VDD. "
        "bias_return, held_gain_return, the three held_gain_b* and four "
        "held_gain_i* benches, bank_supply_clamped, bank_supply_buffered, "
        "bank_supply_return, bank_supply_i50 and the AC-coupled bank benches "
        "also accept PROCESS alone: "
        "its nine points as one job",
    )
    parser.add_argument("--job-id", help="default: latest accepted job")
    parser.add_argument("--max-wait-s", type=float, default=1500.0)
    args = parser.parse_args(argv)
    if args.point is not None and args.action != "run-local":
        parser.error("--point is only supported by run-local")
    sliced = args.action != "run-local" and args.experiment in SLICED_TIMEOUT_S
    slice_fields = args.slice.split(":") if args.slice is not None else []
    if sliced and args.experiment in SINGLE_SUPPLY_ONLY and len(slice_fields) != 3:
        parser.error(
            f"{args.experiment} fleet actions require --slice PROCESS:TEMP:VDD"
        )
    if sliced and args.slice is None:
        parser.error("standalone bank fleet actions require --slice PROCESS:TEMP[:VDD]")
    if not sliced and args.slice is not None:
        parser.error("--slice is only supported by standalone bank fleet actions")
    point = None
    given_reason = args.subset_reason
    if args.action == "run-local":
        try:
            name, temp, vdd = (args.point or "").split(":")
            point = (name, float(temp), float(vdd))
        except ValueError:
            parser.error("run-local needs --point corner:temp_c:vdd")
    try:
        build = HERE / args.experiment / "_build"
        root = build / "fleet"
        tb, pdk, units = plan(args.experiment, point)
        unit_timeout = SLICED_TIMEOUT_S.get(args.experiment, TIMEOUT_S)
        packing = {}
        if sliced and len(slice_fields) == 1:
            if args.experiment not in PROCESS_SLICE:
                raise ValueError(
                    f"{args.experiment} needs --slice PROCESS:TEMP[:VDD]; a whole "
                    f"process is one job only for {' and '.join(PROCESS_SLICE)}"
                )
            [process] = slice_fields
            units = [u for u in units if u.point.corner.name == process]
            unit_timeout = PROCESS_UNIT_TIMEOUT_S
            packing = {
                "max_workers": PROCESS_WORKERS,
                "job_timeout_s": PROCESS_JOB_TIMEOUT_S,
            }
            # Every unit must be able to start and finish inside the job bound.
            waves = -(-len(units) // PROCESS_WORKERS)
            if (
                not units
                or waves * unit_timeout + cli.FLEET_JOB_OVERHEAD_S
                > PROCESS_JOB_TIMEOUT_S
                or PROCESS_JOB_TIMEOUT_S > cli.FLEET_MAX_JOB_SECONDS
            ):
                raise ValueError(
                    "slice must name a manifest process within the fleet budget"
                )
            root = root / process
            if not args.subset_reason:
                args.subset_reason = (
                    f"{SLICE_REASONS[args.experiment]} at {process} over the "
                    "three temperatures and supplies."
                )
        elif sliced:
            process, temp, *supply = slice_fields
            temp_c = float(temp)
            units = [
                u
                for u in units
                if u.point.corner.name == process and u.point.temp_c == temp_c
            ]
            label = f"{process}_{temp_c:g}c"
            over = "over the three supplies"
            if supply:
                if (
                    args.experiment not in (*EITHER_SLICE, *SINGLE_SUPPLY_ONLY)
                    or len(supply) != 1
                ):
                    raise ValueError(
                        f"invalid single-supply slice for {args.experiment}. "
                        "Use one VDD with bias or a bank_supply or bank_handoff bench"
                    )
                vdd = float(supply[0])
                units = [u for u in units if abs(u.point.vdd - vdd) < 1e-6]
                unit_timeout = SINGLE_SUPPLY_TIMEOUT_S
                label += f"_{vdd:.2f}v"
                over = f"at {vdd:.2f} V"
            if (
                not units
                or len(units) * unit_timeout + cli.FLEET_JOB_OVERHEAD_S
                > cli.FLEET_MAX_JOB_SECONDS
            ):
                raise ValueError(
                    "slice must name a manifest process and temperature within the fleet budget"
                )
            root = root / label
            if not args.subset_reason:
                args.subset_reason = f"{SLICE_REASONS[args.experiment]} at {process}, {temp_c:g} °C {over}."
        if args.action == "run-local":
            if args.experiment.startswith("bank_supply"):
                unit_timeout = SINGLE_SUPPLY_TIMEOUT_S
            # This probe's own request, decks, logs and report.
            workdir = cli.allocate_workspace(build, "local")
            if workdir is None:
                return 2
            run = fleet.write_run(
                units, workdir, pdk=pdk, timeout_s=max(600, unit_timeout)
            )
            run = fleet.run_local(run, pdk, timeout=max(900, unit_timeout + 120))
            results = kd.to_results(run, tb)
            print(f"klt sim backend={run.report.get('backend', 'unreported')}")
            for res in results:
                print("ngspice", res.status, res.point.corner_id, res.message)
                for key, value in res.measurements.items():
                    print(f"  {key} = {value:.6g}")
            status = cli.check_run_results(tb, [u.point for u in units], results)
            print(
                f"{args.experiment} point verdict: {'pass' if status == 0 else 'fail'}"
            )
            return status
        elif args.action == "submit":
            points = [u.point for u in units]
            if not cli.subset_reason_ok(tb, points, args.subset_reason):
                return 2
            job = kd.submit(root, units, tb, pdk, unit_timeout, **packing)
            if args.subset_reason.strip():
                (root / "jobs" / job / SUBSET_REASON).write_text(
                    args.subset_reason.strip(), encoding="utf-8"
                )
            print(f"job {job}: {len(units)} units submitted")
        else:
            run, job = kd.submission(root, units, args.job_id)
            if args.action == "status":
                state = fleet.wait_for_job(run, job, max_wait_s=args.max_wait_s)
                print(f"job {job}: {state}")
                return 0 if state in ("done", "succeeded", "collected") else 3
            if args.action == "attach":
                run = kd.collect(run, job)
                print(
                    f"{run.report_path}: status {run.report['status']}, "
                    f"{run.report['passed']} passed, {run.report['errored']} errored"
                )
            else:
                points = [u.point for u in units]
                return record(run, tb, pdk, points, given_reason, args.subset_reason)
    except (fleet.FleetError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
