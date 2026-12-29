#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""RF-SUB bench runner (`detector`, `supply`): one deck per PVT point through `klt sim`.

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
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parents[1]
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from benches import klt_decks as kd  # noqa: E402
from harness import fleet, testbench  # noqa: E402
from harness.corners import Corner, PvtPoint, build_grid  # noqa: E402

REPO_ROOT = SIM_DIR.parent
EXPERIMENTS = ("detector", "supply")

#: GF180MCU-D sections per process corner: MOS, n+/psub diode, resistor, MIM.
#: fs/sf have no diode/resistor/MIM sections in the PDK and take typical.
SECTIONS: dict[str, tuple[str, ...]] = {
    "tt": ("typical", "diode_typical", "res_typical", "mimcap_typical"),
    "ff": ("ff", "diode_ff", "res_ff", "mimcap_ff"),
    "ss": ("ss", "diode_ss", "res_ss", "mimcap_ss"),
    "fs": ("fs", "diode_typical", "res_typical", "mimcap_typical"),
    "sf": ("sf", "diode_typical", "res_typical", "mimcap_typical"),
}
TEMPERATURES_C = (-40.0, 27.0, 125.0)
SUPPLIES_V = (2.97, 3.3, 3.63)
TIMEOUT_S = 70.0


def corner(name: str) -> Corner:
    return Corner(name, SECTIONS[name], f"GF180MCU-D {', '.join(SECTIONS[name])}")


def plan(experiment: str, point: tuple[str, float, float] | None = None):
    tb = testbench.load(HERE / experiment)
    pdk = kd.resolve_pdk()
    points = (
        [PvtPoint(corner(point[0]), point[1], point[2])]
        if point
        else build_grid(
            [corner(n) for n in SECTIONS], list(TEMPERATURES_C), list(SUPPLIES_V)
        )
    )
    return tb, pdk, [kd.Unit(p, fleet.portable_deck(tb, pdk, p)) for p in points]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("submit", "status", "attach", "record", "run-local")
    )
    parser.add_argument("experiment", choices=EXPERIMENTS)
    parser.add_argument("--point", help="corner:temp_c:vdd, for run-local")
    parser.add_argument("--job-id", help="default: latest accepted job")
    parser.add_argument("--max-wait-s", type=float, default=1500.0)
    args = parser.parse_args(argv)
    point = None
    if args.action == "run-local":
        if not args.point:
            parser.error("run-local needs --point corner:temp_c:vdd")
        name, temp, vdd = args.point.split(":")
        point = (name, float(temp), float(vdd))
    try:
        build = HERE / args.experiment / "_build"
        root = build / "fleet"
        tb, pdk, units = plan(args.experiment, point)
        if args.action == "run-local":
            run = fleet.write_run(units, build / "local", pdk=pdk, timeout_s=600)
            run = fleet.run_local(run, pdk, timeout=900)
            for res in kd.to_results(run, tb):
                print(res.status, res.point.corner_id, res.message)
                for key, value in res.measurements.items():
                    print(f"  {key} = {value:.6g}")
        elif args.action == "submit":
            job = kd.submit(root, units, tb, pdk, TIMEOUT_S)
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
                fleet.read_report(run)
                out = kd.record(
                    run, tb, pdk, [u.point for u in units], repo_root=REPO_ROOT
                )
                print(f"wrote record {out['record_id']}: {out['status']}")
    except (fleet.FleetError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
