#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Drive the RF-T measurability campaign: render, dry-run, submit, reduce, record.

  python3 sim/benches/rf_t/run.py render            # netlists/ + requests/ from bench.plans()
  python3 sim/benches/rf_t/run.py dry-run            # klt sim --dry-run on every request (no simulator)
  python3 sim/benches/rf_t/run.py submit             # klt sim --batch-set ... --wait-for-capacity 600
  python3 sim/benches/rf_t/run.py local-nominal      # single-corner run on this host (2 workers)
  python3 sim/benches/rf_t/run.py reduce             # reports -> summary.json + evidence records

Multi-corner and Monte Carlo runs go to the batch fleet through `klt sim`; nothing
here launches a local `ngspice -b` grid. Results are append-only evidence under
`evidence/` (record ids and bundle reservation from `sim/harness/report.py`).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import shutil
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "sim"))
sys.path.insert(0, str(HERE))
import bench
from harness import evidence as harness_evidence
from harness import report as harness_report

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))
CAMPAIGN = "rf_t_measurability_v1"
MAX_IN_FLIGHT = 4
CAPACITY_WAIT_S = 600
CLAIM_TAIL = " This is a measurability check of simulated circuits, never a model-accuracy claim."


def claim_for(
    floors_run: bool,
    blank_run: bool,
    errored: bool,
    floors: dict | None = None,
) -> str:
    """Per-record claim: only what the data in that record establishes."""
    head = (
        "At the recorded corner(s) the CBCM branch current difference Delta I = Cbar_gg * V_DD * f "
        "is nonzero for every DUT, measured against the matched no-device branch B of the same CBCM "
        "cell, the K = 1 loaded-ring "
        "delay difference Delta t_d against the DUT-omitted reference ring is resolvable, and the DC "
        "Kelvin gm / fT,qs points inside the proposed current and power budget are identified; "
        "out-of-budget points are reported as unresolved."
    )
    floors_txt = (
        " Mismatch floors, including the 3 sigma of the CBCM blank pair, were run; "
        "qualification against them is tabulated per DUT."
        if floors_run and blank_run
        else " The K = 1 ring and CBCM DUT mismatch floors were run, but the CBCM blank-pair floor "
        "is UNRESOLVED in this record, so CBCM floor qualification is too."
        if floors_run
        else " Mismatch floors (CBCM blank-pair and K = 1 ring Delta t_floor) and therefore "
        "floor qualification are UNRESOLVED in this record: not yet run."
    )
    pex_txt = ""
    if floors:
        c, t = floors["cbcm"], floors["ring"]
        if c["evaluated"]:
            pex_txt += (
                f" The CBCM floor dC_floor = |dC_route,sys| + 3 sigma_mismatch was evaluated per DUT from"
                f" post-layout extraction and Monte Carlo ({c['evaluated']} of {c['total']} geometries):"
                f" Cbar_gg >= 10 x dC_floor, with the DUT-node swing bias taken at its worst case, holds for"
                f" {c['qualified']} of {c['evaluated']}; the leakage"
                " term I_leak,err / (V_DD f) is not simulated here (RF-INFRA open-bus code)."
            )
        else:
            pex_txt += (
                " The CBCM floor is UNRESOLVED in this record: its post-layout |dC_route,sys| and / or"
                " 3 sigma_mismatch term is missing."
            )
        if t["evaluated"]:
            pex_txt += (
                f" The ring floor dt_floor = |dt_attach,sys| + 3 sigma_ring was evaluated per DUT from"
                f" post-layout extraction and Monte Carlo ({t['evaluated']} of {t['total']} geometries):"
                f" the device-only dt_d (post-layout less dt_attach,sys) >= 10 x dt_floor holds for {t['qualified']} of {t['evaluated']}."
            )
        else:
            pex_txt += (
                " The ring floor is UNRESOLVED in this record: its post-layout |dt_attach,sys| and / or"
                " 3 sigma_ring term is missing."
            )
    return head + floors_txt + pex_txt + CLAIM_TAIL + (" Some points errored." if errored else "")


def run_klt(args: list[str], *, timeout: int | None = None) -> dict:
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"klt {args[:3]} exited {proc.returncode} without JSON:\n{proc.stdout[-800:]}\n{proc.stderr[-800:]}"
        ) from exc


def cmd_render(args: argparse.Namespace) -> int:
    written = bench.render(HERE, bench.plans())
    for rel in sorted(written):
        print(rel)
    print(f"{len(written)} files")
    return 0


def cmd_local_nominal(args: argparse.Namespace) -> int:
    """Single-corner characterization on the local host (one process corner, one
    temperature): `klt sim --backend local-parallel` with two workers. Corner
    sweeps and Monte Carlo never run here."""
    out = HERE / "nominal"
    bench.render(out, bench.nominal_plans())
    run_dir = HERE / "runs" / CAMPAIGN / "nominal"
    run_dir.mkdir(parents=True, exist_ok=True)
    jobs = sorted(
        (out / "requests").glob("*.request.json"),
        key=lambda p: (p.name.startswith("ring_"), p.name),
    )
    workers = args.workers
    started = time.time()
    for req in jobs:
        name = req.name[: -len(".request.json")]
        dest = run_dir / name
        if (dest / "report.json").is_file():
            print(f"{name}: already done")
            continue
        dest.mkdir(exist_ok=True)
        cmd = [
            KLT,
            "sim",
            str(req),
            "--backend",
            "local-parallel",
            "--max-workers",
            str(workers),
            "-o",
            str(dest),
            "--report-out",
            str(dest / "report.json"),
            "--format",
            "json",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        try:
            rep = json.loads(proc.stdout)
            print(
                f"{name}: {rep.get('status')} corners={rep.get('corner_count')} passed={rep.get('passed')} "
                f"errored={rep.get('errored')} ({time.time() - started:.0f}s)",
                flush=True,
            )
        except json.JSONDecodeError:
            print(
                f"{name}: klt exit {proc.returncode}: {proc.stdout[-300:]} {proc.stderr[-300:]}",
                flush=True,
            )
    return 0


def cmd_dry_run(args: argparse.Namespace) -> int:
    bad = 0
    for name in sorted(bench.plans()):
        rep = run_klt(["sim", str(HERE / "requests" / f"{name}.request.json"), "--dry-run"])
        status = rep.get("status") or rep.get("error", {}).get("message", "?")
        units = rep.get("unit_count", "?")
        print(f"{name}: {status} units={units}")
        if rep.get("status") != "valid":
            bad += 1
    return 1 if bad else 0


def cmd_submit(args: argparse.Namespace) -> int:
    run_dir = HERE / "runs" / CAMPAIGN
    run_dir.mkdir(parents=True, exist_ok=True)
    # Monte Carlo floors first: they are the term the records cannot do without, so
    # they are the members a stalled fleet must not leave pending.
    requests = sorted(
        (HERE / "requests").glob("*.request.json"),
        key=lambda p: ("_mc" not in p.stem.replace(".request", ""), p.name),
    )
    if args.requests:
        wanted = tuple(args.requests.split(","))
        requests = [p for p in requests if any(p.name.startswith(w) for w in wanted)]
    cmd = [
        KLT,
        "sim",
        "--batch-set",
        *[str(p) for p in requests],
        "--max-in-flight",
        str(MAX_IN_FLIGHT),
        "--wait-for-capacity",
        str(CAPACITY_WAIT_S),
        "--capacity-retries",
        "4",
        "--retry-interrupted",
        "2",
        "-o",
        str(run_dir),
        "--format",
        "json",
    ]
    started = time.time()
    print(
        f"submitting {len(requests)} requests to the batch fleet (wait-for-capacity {CAPACITY_WAIT_S}s)",
        flush=True,
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    (run_dir / "envelope.json").write_text(proc.stdout)
    (run_dir / "submit.stderr.log").write_text(proc.stderr)
    try:
        env = json.loads(proc.stdout)
    except json.JSONDecodeError:
        print(proc.stdout[-2000:], proc.stderr[-2000:])
        return 1
    (run_dir / "environment.json").write_text(
        json.dumps(
            {
                "klt_exit": proc.returncode,
                "wall_seconds": round(time.time() - started, 1),
                "remote": env.get("environment", {}).get("remote"),
                "provenance": env.get("provenance"),
                "schema_version": env.get("schema_version"),
            },
            indent=2,
            default=str,
        )
        + "\n"
    )
    for member in env.get("requests", []):
        rep_path = Path(member.get("report") or "")
        status = member.get("status") or "?"
        print(f"{Path(member.get('request', rep_path)).stem}: {status} -> {rep_path}")
    print(f"exit {proc.returncode}, {time.time() - started:.0f}s")
    return 0 if proc.returncode in (0, 3) else 1


# ---------------------------------------------------------------------------
# Reduction
# ---------------------------------------------------------------------------
def _rows(report: dict, bench_name: str, model: str, name: str) -> list[dict]:
    rows = []
    for corner in report.get("corners", []):
        if corner.get("monte_carlo"):
            continue
        p = corner.get("params") or {}
        row = {
            "request": name,
            "bench": bench_name,
            "model": model,
            "family": bench.FAMILY_OF[model],
            "process": corner.get("process"),
            "temperature_c": corner.get("temperature_c"),
            "status": corner.get("status"),
            "wf_m": p.get("wf"),
            "l_m": p.get("l"),
            "m": p.get("m"),
        }
        if p.get("wf"):
            row["geometry"] = bench.geometry_of(model, p["wf"], p["l"], p["m"])
        for m in corner.get("measurements", []):
            if m.get("value") is not None:
                row[m["name"]] = m["value"]
        row["diagnostics"] = sorted({d.get("code") for d in corner.get("diagnostics", [])})
        rows.append(row)
    return rows


def _mc_rows(report: dict, bench_name: str, model: str, name: str) -> list[dict]:
    """Per geometry: mismatch statistics of every measurement over the samples."""
    by_geo: dict[tuple, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for corner in report.get("corners", []):
        p = corner.get("params") or {}
        key = (p.get("wf"), p.get("l"), p.get("m"))
        for m in corner.get("measurements", []):
            if m.get("value") is not None and isinstance(m.get("value"), (int, float)):
                by_geo[key][m["name"]].append(m["value"])
    out = []
    for (w, l, nf), meas in sorted(by_geo.items(), key=lambda kv: (kv[0][0] or 0, kv[0][1] or 0)):
        for meas_name, values in meas.items():
            row = {
                "request": name,
                "bench": bench_name,
                "model": model,
                "family": bench.FAMILY_OF[model],
                "wf_m": w,
                "l_m": l,
                "m": nf,
                "measurement": meas_name,
                "n": len(values),
                "mean": statistics.fmean(values),
                "sigma": statistics.stdev(values) if len(values) > 1 else 0.0,
                "min": min(values),
                "max": max(values),
            }
            row["sigma_3"] = 3 * row["sigma"]
            out.append(row)
    return out


def collect(run_dir: Path) -> tuple[list[dict], list[dict], dict]:
    """Rows from every finished report: the fleet campaign under `run_dir` and the
    local single-corner run under `run_dir / nominal`."""
    rows, mc = [], []
    # Keyed on (origin, request name): the fleet and local plans share 14 request names.
    reports: dict[tuple[str, str], Path] = {}
    # Measurement identity of every non-MC fleet report: its sweep already holds the
    # typical/27 point of that (bench, model), whatever the two plans call the request.
    fleet_points: set[tuple[str, str]] = set()
    plans = {"fleet": bench.plans(), "local": bench.nominal_plans()}
    candidates = []
    for req in sorted((HERE / "requests").glob("*.request.json")):
        name = req.name[: -len(".request.json")]
        candidates.append(("fleet", name, run_dir / name / "report.json"))
    for req in sorted((HERE / "nominal" / "requests").glob("*.request.json")):
        name = req.name[: -len(".request.json")]
        candidates.append(("local", name, run_dir / "nominal" / name / "report.json"))
    for origin, name, rep_path in candidates:
        if not rep_path.is_file():
            continue
        bench_name, model, _corners, mc_on = plans[origin][name]
        # Keyed on (bench, model), not the request name (the ring plans name the same point
        # differently): a fleet report already holds typical/27, so a local one would
        # count every nominal row twice.
        if origin == "local" and (bench_name, model) in fleet_points:
            continue
        if origin == "fleet" and not mc_on:
            fleet_points.add((bench_name, model))
        report = json.loads(rep_path.read_text())
        reports[(origin, name)] = rep_path
        if mc_on:
            mc += _mc_rows(report, bench_name, model, name)
        else:
            rows += _rows(report, bench_name, model, name)
    return rows, mc, reports


def cmd_reduce(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir).resolve() if args.run_dir else HERE / "runs" / CAMPAIGN
    rows, mc, reports = collect(run_dir)
    if not rows:
        print("no reports found; run `submit` first")
        return 1
    summary_dir = Path(args.out).resolve() if args.out else HERE / "evidence"
    summary_dir.mkdir(parents=True, exist_ok=True)
    (summary_dir / "summary.json").write_text(
        json.dumps({"campaign": CAMPAIGN, "rows": rows, "monte_carlo": mc}, indent=1) + "\n"
    )
    by_family: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_family[r["family"]].append(r)
    by_family_mc: dict[str, list[dict]] = defaultdict(list)
    for r in mc:
        by_family_mc[r["family"]].append(r)
    # The one blank-vs-blank CBCM pair is a shared RF-INFRA structure (spec/0001 R2): its
    # floor applies to every family. It already sits in its own family's rows (nfet_03v3 -> 3v).
    plans = {"fleet": bench.plans(), "local": bench.nominal_plans()}
    blank_mc = [m for m in mc if m["request"] == "cbcm_blank_mc"]
    for family in by_family:
        if family != bench.FAMILY_OF["nfet_03v3"]:
            by_family_mc[family] += blank_mc
    for family, frows in sorted(by_family.items()):
        family_models = {m for m, f in bench.FAMILY_OF.items() if f == family}
        # Bundle file labels stay the request name for fleet reports; local ones get a
        # `nominal_` prefix so the two origins never overwrite each other.
        family_reports = {}
        origins = set()
        for (origin, name), path in reports.items():
            model = plans[origin][name][1]
            if model in family_models or name == "cbcm_blank_mc":
                family_reports[name if origin == "fleet" else f"nominal_{name}"] = path
                origins.add(origin)
        # Provenance follows the origin tag of each archived report, not a path shape.
        local_only = origins == {"local"}
        write_record(family, frows, by_family_mc[family], family_reports, summary_dir, local_only)
    print(f"{len(rows)} corner rows, {len(mc)} monte-carlo statistics -> {summary_dir}")
    return 0


# ---------------------------------------------------------------------------
# Qualification floors (spec/structure-map.md, CBCM dC_floor and ring dt_floor)
# ---------------------------------------------------------------------------
PEX_SUMMARY = HERE / "evidence" / "pex" / "summary.json"
PEX_RUN = HERE / "runs" / "pex"
DC_KELVIN_NOTE = (
    "the gm bench biases the DUT from ideal sources with no selection switch, force/sense lead or bus"
    " IR in the loop, so every in-budget / bias-limited count and in-budget V_gs is DUT-intrinsic: an"
    " upper bound on what the readout can claim, not a statement about the bus. The RF-INFRA"
    " bus_on_state record (20261208-025607-b9faf19) puts the force-switch drop at 1.4 - 2.3 V at"
    " 100 uA and 3.5 - 4.5 V at 1 mA against a 2.97 - 3.63 V rail, so the present force path resolves"
    " gm,sat only at <~ 0.1 mA-class currents and none of the 10 / 40 / 330 mA budgets is reachable"
    " through it without a force-path upgrade; the bus-in-the-loop re-tabulation is a follow-on"
    " (#8 / a DR-0003 revision)"
)
SUMMARY_NOTE = (
    "the ## Summary block below is the raw-row envelope over every geometry, the unresolved ones"
    " included; its extrema are not published per-DUT measurements, and a geometry named there that"
    " the tables mark unresolved stays unresolved"
)
LEAK_NOTE = "I_leak,err / (V_DD f) is not simulated here (RF-INFRA open-bus code)"


def load_pex() -> dict:
    """PEX rows of `pex.py reduce` keyed by (model, W_f um, L um, nf) per bench."""
    if not PEX_SUMMARY.is_file():
        return {"cbcm": {}, "ring": {}, "provenance": [], "rows": []}
    summary = json.loads(PEX_SUMMARY.read_text())
    out: dict = {"cbcm": {}, "ring": {}, "provenance": summary.get("provenance", []), "rows": []}
    for r in summary.get("rows", []):
        if r.get("status") != "pass":
            continue
        out["rows"].append(r)
        key = (r["model"], round(r["wf_m"] * 1e6, 6), round(r["l_m"] * 1e6, 6), r["m"])
        if r["bench"] == "cbcm" and "d_c_route_sys_f" in r:
            out["cbcm"][key] = r
        elif r["bench"] == "ring" and "d_t_attach_sys_s" in r:
            out["ring"][key] = r
    return out


def _sigma3(mc: list[dict], request: str, measurement: str, key: tuple | None = None) -> float | None:
    """Largest 3 sigma of `measurement` over one request's rows (one geometry with `key`)."""
    vals = [
        m["sigma_3"]
        for m in mc
        if m["request"] == request
        and m["measurement"] == measurement
        and (key is None or (m["wf_m"], m["l_m"], m["m"]) == key)
    ]
    return max(vals) if vals else None


def _sigma3_nearest(mc: list[dict], request: str, measurement: str, geometry: tuple) -> float | None:
    """3 sigma of `measurement` at the request's Monte Carlo member nearest in gate
    area (W_total x L); the campaign samples the smallest and largest W_total only."""
    rows = [m for m in mc if m["request"] == request and m["measurement"] == measurement]
    if not rows:
        return None
    area = geometry[0] * geometry[1] * geometry[2]

    def member_area(m: dict) -> float:
        return m["wf_m"] * 1e6 * m["l_m"] * 1e6 * m["m"]

    best = min(rows, key=lambda m: abs(math.log(member_area(m) / area)))
    return best["sigma_3"]


def live_mc_requests(mc: list[dict]) -> set[str]:
    """Requests whose samples actually spread. A Monte Carlo whose every row has
    sigma = 0 sampled nothing (gf180mcu's `sw_stat_mismatch` left at 0), and a
    zero from such a run is a dead sampler, not a floor."""
    return {
        req
        for req in {m["request"] for m in mc}
        if any(m["sigma"] > 0 for m in mc if m["request"] == req)
    }


def swing_bias_factor(r: dict) -> float:
    """`V_sense / DUT-node swing` of one CBCM row, capped at 1: the worst-case factor by which
    `c_bar = dI / (v_sense * f)` can overstate the DUT capacitance."""
    return min(1.0, r["v_sense"] / (r["dut_hi"] - r["dut_lo"]))


def floor_rows(nominal: list[dict], mc: list[dict], pex: dict) -> tuple[list[dict], dict]:
    """One row per DUT geometry with both qualification floors and their verdicts,
    plus the per-bench tallies the claim quotes."""
    live = live_mc_requests(mc)
    blank3 = _sigma3(mc, "cbcm_blank_mc", "c_bar", (None, None, None)) if "cbcm_blank_mc" in live else None
    rows: dict[tuple, dict] = {}
    for r in nominal:
        key = (r["model"], r.get("geometry"))
        if key[1] is None:
            continue
        row = rows.setdefault(key, {"model": r["model"], "geometry": r["geometry"]})
        pex_key = (r["model"], *(round(v, 6) for v in r["geometry"]))
        if r["bench"] == "cbcm":
            p = pex["cbcm"].get(pex_key)
            req = f"cbcm_mc_{r['model']}"
            s3 = _sigma3_nearest(mc, req, "c_bar", r["geometry"]) if req in live else None
            row.update(
                c_bar_f=r["c_bar"],
                d_c_route_sys_f=p["d_c_route_sys_f"] if p else None,
                d_c_route_source=p.get("d_c_route_source") if p else None,
                d_c_repr_f=p.get("d_c_repr_f") if p else None,
                dut_model_mismatch=bool(p and p.get("dut_model_mismatch")),
                sigma3_mismatch_f=s3,
                c_bar_pex_f=p.get("c_bar_extracted_f") if p else None,
            )
            # c_bar divides by v_sense while the DUT node swings further (driver feedthrough). The
            # correction is not characterized, so the verdict takes the whole excess as bias
            row["swing_bias_factor"] = swing_bias_factor(r)
            if p and s3 is not None:
                row["d_c_floor_f"] = abs(p["d_c_route_sys_f"]) + s3
                # the verdict is taken on the SCHEMATIC C̄_gg (the DUT's own capacitance, as the map's
                # `C_DUT >= 10 x dC_floor` reads); the extracted C̄_gg is the sensitivity beside it
                need = bench.QUALIFICATION_FACTOR * row["d_c_floor_f"]
                row["cbc_qualified"] = r["c_bar"] * row["swing_bias_factor"] >= need
                if row["c_bar_pex_f"] is not None:
                    row["cbc_qualified_pex"] = row["c_bar_pex_f"] * row["swing_bias_factor"] >= need
        elif r["bench"] == "ring":
            p = pex["ring"].get(pex_key)
            req = f"ring_mc_{r['model']}"
            s3 = _sigma3(mc, req, "dt_d") if req in live else None
            row.update(
                dt_d_s=r["dt_d"],
                dt_d_pex_s=p["dt_d_extracted_s"] if p and not p.get("dut_model_mismatch") else None,
                d_t_attach_sys_s=p["d_t_attach_sys_s"] if p else None,
                d_t_repr_s=p.get("d_t_repr_s") if p else None,
                sigma3_ring_s=s3,
            )
            if p and s3 is not None:
                row["d_t_floor_s"] = abs(p["d_t_attach_sys_s"]) + s3
                # the floor's first term is inside the post-layout delay, so it is taken out of
                # the numerator: the verdict grades the DUT's own (device-only) delay, as the map's
                # `C_DUT >= 10 x floor` form does
                dt = r["dt_d"]
                if row["dt_d_pex_s"] is not None:
                    # never graded above the post-layout delay, whatever the attach term's sign
                    row["dt_d_dev_s"] = row["dt_d_pex_s"] - max(p["d_t_attach_sys_s"], 0.0)
                    dt = row["dt_d_dev_s"]
                row["ring_qualified"] = dt >= bench.QUALIFICATION_FACTOR * row["d_t_floor_s"]
                if row["dt_d_pex_s"] is not None:
                    # sensitivity: the bench (schematic) dt_d against the same floor; where the
                    # extraction binds another device the verdict above is already the schematic one
                    row["ring_qualified_sch"] = r["dt_d"] >= bench.QUALIFICATION_FACTOR * row["d_t_floor_s"]
                # no post-layout delay for a DUT-model mismatch: the schematic delay is graded
                # against a floor extracted on the default-flavour device (klayout-tools#9443)
                row["ring_verdict_mixed_devices"] = row["dt_d_pex_s"] is None
    ordered = [rows[k] for k in sorted(rows, key=lambda k: (k[0], k[1]))]

    def tally(flag: str) -> dict:
        ev = [r for r in ordered if flag in r]
        return {
            "evaluated": len(ev),
            "total": len(ordered),
            "qualified": sum(bool(r[flag]) for r in ev),
        }

    tallies = {
        "cbcm": tally("cbc_qualified"),
        "ring": tally("ring_qualified"),
        "cbcm_pex": tally("cbc_qualified_pex"),
        "ring_sch": tally("ring_qualified_sch"),
        "blank_sigma3_f": blank3,
        "mc_live": sorted(live),
        "mc_dead": sorted({m["request"] for m in mc} - live),
    }
    return ordered, tallies


def _geometry_key(r: dict) -> tuple:
    """(model, W_f um, L um, nf) of a nominal row, rounded as the PEX keys are."""
    return (r["model"], *(round(v, 6) for v in bench.geometry_of(r["model"], r["wf_m"], r["l_m"], r["m"])))


def unresolved_geometries(floors: list[dict]) -> tuple[set, set]:
    """Geometries that miss the CBCM / ring qualification floor (verdict `NO`)."""
    key = lambda f: (f["model"], *(round(v, 6) for v in f["geometry"]))
    return (
        {key(f) for f in floors if f.get("cbc_qualified") is False},
        {key(f) for f in floors if f.get("ring_qualified") is False},
    )


def mask_unresolved(floors: list[dict]) -> list[dict]:
    """Copies of the floor rows with the measured C̄_gg / dt_d of every geometry that misses
    its floor removed (spec/0001 R1: reported unresolved, never as a measured value). The floor
    terms and the verdict stay: they are why the geometry is unresolved."""
    out = []
    for f in floors:
        g = dict(f)
        if f.get("cbc_qualified") is False:
            g.pop("c_bar_f", None)
            g["c_bar_unresolved"] = True
        if f.get("ring_qualified") is False:
            for k in ("dt_d_s", "dt_d_pex_s", "dt_d_dev_s"):
                g.pop(k, None)
            g["dt_d_unresolved"] = True
        out.append(g)
    return out


def mask_unresolved_mc(mc: list[dict], unresolved_c: set, unresolved_t: set) -> list[dict]:
    """Monte Carlo statistics with the mean (a measured C̄_gg / dt) of a member that is an
    unresolved geometry removed; its 3 sigma is a floor term and stays."""
    out = []
    for m in mc:
        g = dict(m)
        if m.get("wf_m") is not None:
            key = _geometry_key(m)
            if (m["measurement"] == "c_bar" and key in unresolved_c) or (
                m["measurement"] in ("dt_d", "dt_slew") and key in unresolved_t
            ):
                g["mean"] = None
                g["mean_unresolved"] = True
        out.append(g)
    return out


def _cell(v, scale: float, digits: int) -> str:
    return "n/a" if v is None else _num(v * scale, digits)


def _verdict(row: dict, flag: str) -> str:
    return "n/a" if flag not in row else ("yes" if row[flag] else "NO")


def _repr(row: dict, key: str, scale: float, digits: int) -> str:
    if row.get("dut_model_mismatch"):
        return "n/a (DUT model)"
    return _cell(row.get(key), scale, digits)


def render_floor_table(rows: list[dict]) -> list[str]:
    lines = [
        "| Model | Geometry | Cbar_gg (fF) | Cbar_gg PEX (fF) | dC_route,sys PEX (fF) | dC device repr. (fF) | 3sigma mismatch (fF) | dC_floor (fF) | V_sense / swing | Cbar_gg x V_sense/swing >= 10 dC_floor (schematic) | Cbar_gg PEX x V_sense/swing >= 10 dC_floor (sensitivity) | dt_d (ps) | dt_d PEX (ps) | dt_d device-only PEX (ps) | dt_attach,sys PEX (ps) | dt device repr. (ps) | 3sigma ring (ps) | dt_floor (ps) | dt_d device-only >= 10 dt_floor | dt_d >= 10 dt_floor (schematic, sensitivity) |",
        "|" + "---|" * 20,
    ]
    for r in rows:
        lines.append(
            "| {model} | {geometry} | {c} | {cp} | {dc} | {dcr} | {s3c} | {fc} | {sw} | {qc} | {qcp} | {t} | {tp} | {td} | {dt} | {dtr} | {s3t} | {ft} | {qt} | {qts} |".format(
                model=r["model"],
                geometry=f"W_f={r['geometry'][0]:g}um L={r['geometry'][1]:g}um nf={r['geometry'][2]}",
                c="unresolved" if r.get("c_bar_unresolved") else _cell(r.get("c_bar_f"), 1e15, 2),
                cp=_cell(r.get("c_bar_pex_f"), 1e15, 2),
                dc=_cell(r.get("d_c_route_sys_f"), 1e15, 2),
                dcr=_repr(r, "d_c_repr_f", 1e15, 2),
                s3c=_cell(r.get("sigma3_mismatch_f"), 1e15, 3),
                fc=_cell(r.get("d_c_floor_f"), 1e15, 2),
                sw=_cell(r.get("swing_bias_factor"), 1.0, 4),
                td="unresolved" if r.get("dt_d_unresolved") else _cell(r.get("dt_d_dev_s"), 1e12, 1),
                qc=_verdict(r, "cbc_qualified"),
                qcp=_verdict(r, "cbc_qualified_pex"),
                t="unresolved" if r.get("dt_d_unresolved") else _cell(r.get("dt_d_s"), 1e12, 1),
                tp="unresolved" if r.get("dt_d_unresolved") else _cell(r.get("dt_d_pex_s"), 1e12, 1),
                dt=_cell(r.get("d_t_attach_sys_s"), 1e12, 1),
                dtr=_repr(r, "d_t_repr_s", 1e12, 1),
                s3t=_cell(r.get("sigma3_ring_s"), 1e12, 2),
                ft=_cell(r.get("d_t_floor_s"), 1e12, 1),
                qt=_verdict(r, "ring_qualified")
                + (" (schematic dt_d vs other-device floor)" if r.get("ring_verdict_mixed_devices") else ""),
                qts=_verdict(r, "ring_qualified_sch"),
            )
        )
    return lines


def _span(values: list[float], scale: float, digits: int) -> str:
    vals = [v * scale for v in values if v is not None]
    if not vals:
        return "n/a"
    return f"{min(vals):.{digits}g}" if max(vals) == min(vals) else f"{min(vals):.{digits}g} - {max(vals):.{digits}g}"


def floor_evidence(rows: list[dict], tallies: dict, pex: dict) -> list[tuple[str, str]]:
    """(key, value) evidence lines for the two floors; `n/a` names a missing term."""
    c_ev = [r for r in rows if "d_c_floor_f" in r]
    t_ev = [r for r in rows if "d_t_floor_s" in r]
    c_route = [abs(r["d_c_route_sys_f"]) for r in rows if r.get("d_c_route_sys_f") is not None]
    t_attach = [abs(r["d_t_attach_sys_s"]) for r in rows if r.get("d_t_attach_sys_s") is not None]
    s3c = [r["sigma3_mismatch_f"] for r in rows if r.get("sigma3_mismatch_f") is not None]
    s3t = [r["sigma3_ring_s"] for r in rows if r.get("sigma3_ring_s") is not None]
    blank3 = tallies["blank_sigma3_f"]
    accounted = [
        r for r in rows if str(r.get("d_c_route_source", "")).startswith("ground")
    ]
    flavoured = [r for r in rows if r.get("dut_model_mismatch")]
    lines = [
        (
            "CBCM floor terms (fF)",
            (
                f"|dC_route,sys| (PEX) {_span(c_route, 1e15, 3)}; 3sigma_mismatch (CBCM pair MC at the"
                f" Monte Carlo member nearest in gate area; it carries the DUT's own gate-capacitance"
                f" mismatch as well as the driver offset) {_span(s3c, 1e15, 3)}; blank-pair 3sigma"
                f" {_span([blank3] if blank3 is not None else [], 1e15, 3)}; dC_floor = |dC_route,sys| +"
                f" 3sigma_mismatch = {_span([r['d_c_floor_f'] for r in c_ev], 1e15, 3)}; {LEAK_NOTE};"
                f" target |dC_route,sys| <= {bench.DC_ROUTE_SYS_F * 1e15:g} fF"
                + ("" if c_route else " (PEX term not run)")
                + ("" if s3c else " (Monte Carlo term not run)")
                + (
                    f"; for {len(accounted)} geometries the device-only leg did not converge and the"
                    " PEX term is the extracted netlist's ground and coupling capacitance difference"
                    if accounted
                    else ""
                )
            ),
        ),
        (
            "CBCM qualification",
            (
                f"Cbar_gg x V_sense/swing >= 10 x dC_floor for {tallies['cbcm']['qualified']} of {tallies['cbcm']['evaluated']}"
                f" evaluated geometries ({tallies['cbcm']['total']} in the family)"
                if c_ev
                else "UNRESOLVED: dC_floor not evaluated for any geometry"
            ),
        ),
        (
            "Ring floor terms (ps)",
            (
                f"|dt_attach,sys| (PEX) {_span(t_attach, 1e12, 3)}; 3sigma_ring (ring MC at the smallest"
                f" DUT, applied to every geometry of the device) {_span(s3t, 1e12, 3)}; dt_floor ="
                f" |dt_attach,sys| + 3sigma_ring = {_span([r['d_t_floor_s'] for r in t_ev], 1e12, 3)}"
                + ("" if t_attach else " (PEX term not run)")
                + ("" if s3t else " (Monte Carlo term not run)")
            ),
        ),
        (
            "Ring qualification",
            (
                f"device-only dt_d >= 10 x dt_floor for {tallies['ring']['qualified']} of {tallies['ring']['evaluated']}"
                f" evaluated geometries ({tallies['ring']['total']} in the family)"
                if t_ev
                else "UNRESOLVED: dt_floor not evaluated for any geometry"
            ),
        ),
    ]
    if flavoured:
        lines.append(
            (
                "PEX DUT model",
                "for "
                + ", ".join(sorted({r["model"] for r in flavoured}))
                + " the extraction binds the drawn native device to the default flavour, so the"
                " extracted legs carry another DUT model than the schematic: the interconnect terms"
                " are read with that caveat and no post-layout delay or representation term is"
                " published; the ring-qualified verdict of these geometries compares the schematic"
                " dt_d against a floor extracted on the other device and carries the same caveat"
                " (klayout-tools#9443)",
            )
        )
    c_pex = [r for r in rows if "cbc_qualified_pex" in r]
    flips = [r for r in c_pex if r.get("cbc_qualified") is False and r["cbc_qualified_pex"]]
    r_sch = [r for r in rows if "ring_qualified_sch" in r]
    r_flips = [r for r in r_sch if r["ring_qualified"] and not r["ring_qualified_sch"]]
    lines.append(
        (
            "Qualification numerators",
            "the CBCM verdict grades the schematic Cbar_gg (the DUT's own capacitance), scaled by"
            " V_sense / DUT-node swing as a worst-case bound on the uncorrected swing bias, against the"
            " post-layout dC_floor; the ring verdict grades the device-only dt_d (post-layout less"
            " dt_attach,sys) against the post-layout dt_floor (schematic dt_d where the extraction binds"
            " another device); the two"
            " benches therefore differ. Sensitivity: on the extracted Cbar_gg (the nf vs nf / 2"
            " representation inflates it, DR-0003 Q4) Cbar_gg >= 10 x dC_floor holds for"
            f" {tallies['cbcm_pex']['qualified']} of {tallies['cbcm_pex']['evaluated']} evaluated"
            f" geometries ({len(flips)} unresolved on the schematic numerator flip"
            + (
                ": "
                + ", ".join(
                    f"{r['model']} {r['geometry'][0]:g}x{r['geometry'][1]:g}x{r['geometry'][2]}" for r in flips
                )
                if flips
                else ""
            )
            + "); the 'Cbar_gg PEX' columns of the floor table carry it. Ring sensitivity: "
            + (
                "no geometry here has a post-layout ring leg, so the ring verdict is already the"
                " schematic one"
                if not r_sch
                else (
                    "on the bench (schematic) dt_d, dt_d >= 10 x dt_floor holds for"
                    f" {tallies['ring_sch']['qualified']} of {tallies['ring_sch']['evaluated']} geometries,"
                    f" against {sum(bool(r['ring_qualified']) for r in r_sch)} of {len(r_sch)} on the"
                    f" device-only dt_d ({len(r_flips)} verdicts flip"
                    + (
                        ": "
                        + ", ".join(
                            f"{r['model']} {r['geometry'][0]:g}x{r['geometry'][1]:g}x{r['geometry'][2]}"
                            for r in r_flips
                        )
                        if r_flips
                        else ""
                    )
                    + "); the ring counts are contingent on the representation question (DR-0003 Q4)"
                )
            ),
        )
    )
    for label, flag in (("CBCM", "cbc_qualified"), ("ring", "ring_qualified")):
        per_model = []
        for model in sorted({r["model"] for r in rows}):
            ok = [r for r in rows if r["model"] == model and r.get(flag)]
            if not ok:
                per_model.append(f"{model}: none")
                continue
            best = min(ok, key=lambda r: (r["geometry"][0] * r["geometry"][2], r["geometry"][1]))
            per_model.append(
                f"{model}: W_f={best['geometry'][0]:g}um L={best['geometry'][1]:g}um nf={best['geometry'][2]}"
            )
        lines.append(
            (
                f"Smallest {label}-qualified geometry per device",
                "; ".join(per_model)
                + f" (of {tallies['cbcm' if label == 'CBCM' else 'ring']['qualified']} qualified;"
                " geometries below are reported unresolved per spec/0001 R1)",
            )
        )
    if tallies["mc_dead"]:
        lines.append(
            (
                "Monte Carlo without spread",
                "every sample of "
                + ", ".join(tallies["mc_dead"])
                + " equals the nominal run (sigma = 0 on every row): a dead sampler, not a floor; its"
                " sigma is not used",
            )
        )
    if c_route or t_attach:
        lines.append(
            (
                "PEX",
                "klt pex on the layout/rf_t family banks (SHA-256 per verification.json), deck gf180mcu,"
                " legs schematic / device-only / extracted, one typical 27 C corner each, hard substrate"
                " tie (0.001 ohm); the floor term is extracted minus device-only; lateral sidewall"
                " coupling on the unlabeled internal test nodes is not in the extraction model"
                + (f"; klt {', '.join(pex['provenance'])}" if pex.get("provenance") else ""),
            )
        )
    return lines


_GIT_STAMP: dict | None = None


def _git_once() -> dict:
    """Git provenance read once per reduce: records written earlier in the same run must not
    make the tree look dirty to the later ones (sim/harness/report.py documents the hazard)."""
    global _GIT_STAMP
    if _GIT_STAMP is None:
        _GIT_STAMP = harness_report.git_provenance(ROOT)
    return _GIT_STAMP


def write_record(
    family: str,
    rows: list[dict],
    mc: list[dict],
    reports: dict[str, Path],
    summary_dir: Path,
    local_only: bool,
) -> Path:
    """One append-only evidence record per structure family (format: sim/harness)."""
    experiment_dir = summary_dir
    git = _git_once()
    record_id, bundle = harness_report.reserve_record_id(ROOT, experiment_dir, git=git)
    started = bench.started_utc()
    pex = load_pex()
    digests = {
        name: harness_report.bundle_report(bundle / "reports", name, path.read_bytes(), ROOT)
        for name, path in sorted(reports.items())
    }
    # the PEX envelopes and extracted netlists behind the floor terms of this family
    for r in pex.get("rows", []):
        if r["family"] != family:
            continue
        cell_dir = PEX_RUN / r["bench"] / r["cell"]
        for src, tag in ((cell_dir / "pex.json", "pex.json"), (cell_dir / f"{r['cell']}.extracted.spice", "extracted.spice")):
            if src.is_file():
                with gzip.GzipFile(bundle / f"{r['bench']}-{r['cell']}.{tag}.gz", "wb", mtime=0) as fh:
                    fh.write(src.read_bytes())

    nominal = [r for r in rows if r["process"] == "typical" and r["temperature_c"] == 27]
    errored = [r for r in rows if r["status"] not in ("pass", "fail")]
    status = "error" if errored else "characterized"

    # per-geometry measurability table at the nominal corner
    table = []
    # The qualification verdict comes first: a DUT that misses its floor is reported unresolved
    # and never as a measured value (spec/0001 R1/R2), so its C̄_gg / dt_d must not reach any
    # published table. `summary.json` and the archived reports stay raw.
    floors, tallies = floor_rows(nominal, mc, pex)
    unresolved_c, unresolved_t = unresolved_geometries(floors)
    floors = mask_unresolved(floors)
    mc = mask_unresolved_mc(mc, unresolved_c, unresolved_t)
    # C̄_gg of the same DUT from the CBCM bench (the spec's fT,qs denominator); an unresolved
    # C̄_gg is not a denominator either
    cbar_of = {
        (r["model"], r["wf_m"], r["l_m"], r["m"]): r["c_bar"]
        for r in nominal
        if r["bench"] == "cbcm"
        and isinstance(r.get("c_bar"), float)
        and _geometry_key(r) not in unresolved_c
    }
    # only Monte Carlo requests whose samples spread feed a floor or a sigma column
    mc_live = [m for m in mc if m["request"] in live_mc_requests(mc)]
    for r in sorted(nominal, key=lambda r: (r["model"], r["wf_m"], r["l_m"], r["m"])):
        geo = geometry_label(r)
        entry = {"model": r["model"], "geometry": geo, "bench": r["bench"], "status": r["status"]}
        if r["bench"] == "gm":
            entry.update(gm_row(r, cbar_of.get((r["model"], r["wf_m"], r["l_m"], r["m"]))))
        elif r["bench"] == "cbcm":
            entry.update(cbcm_row(r, mc_live, unresolved=_geometry_key(r) in unresolved_c))
        elif r["bench"] == "ring":
            entry.update(ring_row(r, mc_live, unresolved=_geometry_key(r) in unresolved_t))
        table.append(entry)
    lines = render_family_table(table)
    mc_table = render_mc_table(mc_live)
    floor_table = render_floor_table(floors)
    blank_floor = tallies["blank_sigma3_f"]
    pex_run = any(r.get("d_c_route_sys_f") is not None or r.get("d_t_attach_sys_s") is not None for r in floors)

    processes = sorted({r["process"] for r in rows})
    temps = sorted({r["temperature_c"] for r in rows})
    full_matrix = set(processes) == set(bench.PROCESS) and set(temps) == set(bench.TEMPS)
    extensions = harness_evidence.BaseExtensions(
        record_kind="characterization",
        data_provenance=(
            "simulated with ngspice through klt sim "
            + (
                "(single-corner run on the local host; the corner sweep and Monte Carlo floors are submitted to the batch fleet) "
                if local_only
                else "(batch fleet and single-corner local runs) "
            )
            + "against gf180mcuD (open_pdks f6eeac7); schematic netlists of the layout/rf_t cells; "
            + (
                "post-layout extraction of the layout/rf_t cells through klt pex (schematic, device-only and extracted legs); "
                if pex_run
                else ""
            )
            + "measurability only, no model-accuracy claim"
        ),
        extra={
            "Family": f"rf-t-{family}",
            "Campaign": CAMPAIGN,
            "Corner rows": str(len(rows)),
            "Errored rows": str(len(errored)),
            "DC Kelvin budget (proposed)": f"I_D <= {bench.ID_BUDGET_A * 1e3:g} mA, P_D <= {bench.PD_BUDGET_W * 1e3:g} mW",
            "CBCM": f"f_CBCM = {bench.F_CBCM:g} Hz, V_DD = {bench.VDD:g} V, window {bench.CBCM_MEAS_FROM:g}-{bench.CBCM_MEAS_TO:g} s",
            "DC Kelvin readout path": DC_KELVIN_NOTE,
            "Summary envelope": SUMMARY_NOTE,
            "Blank-pair 3 sigma (fF)": "n/a" if blank_floor is None else f"{blank_floor * 1e15:.3g}",
            **dict(floor_evidence(floors, tallies, pex)),
        },
        notes=[],
    )
    extensions.validate()
    record = {
        "record_id": record_id,
        "experiment": f"sim/benches/rf_t#{family}",
        "status": status,
        "started_utc": started,
        "wall_seconds": 0.0,
        "claim": claim_for(bool(mc_live), blank_floor is not None, bool(errored), floors=tallies),
        "supersedes": "",
        "statistical_convention": (
            f"Monte Carlo: mismatch only (sw_stat_mismatch), n = {bench.MC_N} per point, seed {bench.MC_SEED}, "
            "3 sigma from the sample standard deviation."
        ),
        "subset_reason": ""
        if full_matrix
        else (
            "single-corner (typical, 27 C) characterization recorded from the local run; the "
            "five-corner x three-temperature sweep and the mismatch floors are queued on the "
            "batch fleet (klt sim --batch-set, wait-for-capacity 600 s) and land as a later record"
        ),
        "matrix": {
            "full": full_matrix,
            "missing": []
            if full_matrix
            else [
                f"process: only {', '.join(processes)}",
                f"temperature: only {temps}",
                "Monte Carlo mismatch floors: not yet run",
            ],
        },
        "grid": {
            "corners": [{"name": p, "sections": [p], "description": ""} for p in processes],
            "temperatures_c": temps,
            "supplies_v": [bench.VDD],
            "points": len(rows),
            "points_ok": len(rows) - len(errored),
            "results": len(rows),
        },
        "testbench": {
            "netlist_sha256": hashlib.sha256(
                "".join(f"{name} {digest}\n" for name, digest in digests.items()).encode()
            ).hexdigest(),
            "netlist_provenance": "schematic",
        },
        "environment": {
            "harness_version": "sim-harness-core (record ids / bundles only; runs go through klt sim)",
            "harness_upstream": "https://github.com/2AMLogic/gf180-sar-adc/tree/main/sim/harness",
            "ngspice": "ngspice via klt sim (engine version inside each reports/*.report.json.gz)",
            "pdk": {
                "name": "gf180mcuD",
                "variant": "gf180mcuD",
                "version": "open_pdks f6eeac7",
                "discovered_via": "klt sim models.pdk",
            },
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "git": git,
        },
        "evidence": extensions.as_dict(),
        "reconciliation": {
            "complete": not errored,
            "requested": len(rows),
            "results": len(rows),
            "problems": [],
        },
        "measure": {},
        "checks": {"spec": {}, "passed": True, "failures": []},
        "summary": measurement_summary(rows),
        "sensitivity": {},
        "evidence_dir": f"corners/{record_id}",
        "points": [],
        "_evidence_lines": extensions.render_lines()
        + [
            "",
            "## Nominal-corner measurability (typical, 27 C, 3.3 V)",
            *lines,
            "",
            "## Mismatch floors (3 sigma, mismatch only)",
            *mc_table,
            "",
            "## Qualification floors (nominal corner; spec/structure-map.md dC_floor and dt_floor)",
            *floor_table,
            "",
            "## Per-point status",
            *[
                f"- `{r['request']}` {r['process']} {r['temperature_c']} C {geometry_label(r)}: {r['status']}"
                for r in errored[:60]
            ],
        ],
    }
    text = harness_report.render_markdown(record)
    records_dir = experiment_dir / harness_report.RECORDS_DIR
    records_dir.mkdir(exist_ok=True)
    path = records_dir / f"{record_id}.md"
    with open(path, "x", encoding="utf-8") as fh:  # append-only: never overwrite
        fh.write(text)
    (records_dir / f"{record_id}.json").write_text(
        json.dumps({"table": table, "monte_carlo": mc, "floors": floors}, indent=1) + "\n"
    )
    harness_report.finalize_bundle(bundle)
    return path


def geometry_label(r: dict) -> str:
    if r.get("wf_m") is None:
        return "-"
    w_f, length, nf = bench.geometry_of(r["model"], r["wf_m"], r["l_m"], r["m"])
    return f"W_f={w_f:g}um L={length:g}um nf={nf}"


def gm_row(r: dict, c_bar: float | None) -> dict:
    """DC Kelvin readout. A bias point outside the proposed budget (I_D and P_D = I_D * V_ds,
    V_ds = 3.3 V here) is unresolved: its I_D / gm are not published, only the flag.
    `c_bar` is the same DUT's CBCM charge-averaged C̄_gg (F); without it fT,qs is not formed."""
    out: dict = {"unresolved_points_V": []}
    for vgs in (3.3, 2.5, 1.8, 1.2):
        pt = f"vgs{bench._num(vgs)}_vds3p3"
        if f"id_{pt}" not in r:
            continue
        i_d = r[f"id_{pt}"]
        out[f"cgg_{vgs:g}"] = r[f"cgg_{pt}"]
        if c_bar:
            # spec/0001 R2 conversion factor, shipped with fT,qs: fT,qs / fT = C_gg,sat / C̄_gg
            out[f"cgg_ratio_{vgs:g}"] = r[f"cgg_{pt}"] / c_bar
        if i_d <= bench.ID_BUDGET_A and i_d * 3.3 <= bench.PD_BUDGET_W:
            out[f"id_{vgs:g}"] = i_d
            out[f"gm_{vgs:g}"] = r[f"gm_{pt}"]
            out[f"gme_{vgs:g}"] = r[f"gme_{pt}"]
            # spec/structure-map.md: fT,qs = gm,sat / (2 pi C̄_gg) on the charge-averaged CBCM
            # C̄_gg, never fT and never gm / (2 pi C_gg,sat) (that quotient is the spec's fT)
            if c_bar:
                out[f"ft_qs_{vgs:g}"] = r[f"gm_{pt}"] / (2 * math.pi * c_bar)
        else:
            out["unresolved_points_V"].append(vgs)
    out["bias_limited"] = 3.3 in out["unresolved_points_V"]
    return out


def _mc_sigma(mc: list[dict], request: str, key: tuple, measurement: str) -> float | None:
    for m in mc:
        if (
            m["request"] == request
            and (m["wf_m"], m["l_m"], m["m"]) == key
            and m["measurement"] == measurement
        ):
            return m["sigma_3"]
    return None


def cbcm_row(r: dict, mc: list[dict], unresolved: bool = False) -> dict:
    out = {"swing_V": (r.get("dut_hi", 0) - r.get("dut_lo", 0))}
    if unresolved:
        out["c_bar_unresolved"] = True
    else:
        out["c_bar_fF"] = r.get("c_bar", float("nan")) * 1e15
    key = (r["wf_m"], r["l_m"], r["m"])
    s3 = _mc_sigma(mc, f"cbcm_mc_{r['model']}", key, "c_bar")
    if s3 is not None:
        out["sigma3_cbar_fF"] = s3 * 1e15
    return out


def ring_row(r: dict, mc: list[dict], unresolved: bool = False) -> dict:
    out: dict = {"dt_d_unresolved": True} if unresolved else {
        "f_loaded_MHz": r.get("f_loaded", float("nan")) / 1e6,
        "dt_d_ps": r.get("dt_d", float("nan")) * 1e12,
        "dt_stage_ps": r.get("dt_stage", float("nan")) * 1e12,
        "dt_slew_ps": r.get("dt_slew", float("nan")) * 1e12,
    }
    s3 = _mc_sigma(mc, f"ring_mc_{r['model']}", (r["wf_m"], r["l_m"], r["m"]), "dt_d")
    if s3 is not None:
        out["sigma3_dt_ps"] = s3 * 1e12
    return out


def render_family_table(table: list[dict]) -> list[str]:
    lines = [
        "| Model | Geometry | Bench | Cbar_gg (fF) | swing (V) | 3sigma Cbar (fF) | I_D @3.3V (mA) | gm @3.3V (mS) | fT,qs @3.3V (GHz) | C_gg,sat (fF) | C_gg,sat / Cbar_gg | in-budget V_gs (V) | bias-limited | f_loaded (MHz) | dt_d (ps) | dt_stage (ps) | dt_slew (ps) | 3sigma dt (ps) |",
        "|" + "---|" * 18,
    ]
    for e in table:
        lines.append(
            "| {model} | {geometry} | {bench} | {c} | {sw} | {s3} | {i} | {g} | {ft} | {cg} | {cr} | {ib} | {bl} | {f} | {d} | {ds} | {dw} | {sd} |".format(
                model=e["model"],
                geometry=e["geometry"],
                bench=e["bench"],
                c="unresolved" if e.get("c_bar_unresolved") else _num(e.get("c_bar_fF"), 2),
                sw=_num(e.get("swing_V"), 2),
                s3=_num(e.get("sigma3_cbar_fF"), 2),
                i=_gm_cell(e, "id_3.3", 1e3, 3),
                g=_gm_cell(e, "gm_3.3", 1e3, 3),
                ft=_gm_cell(e, "ft_qs_3.3", 1e-9, 3),
                cg=_num((e.get("cgg_3.3") or float("nan")) * 1e15, 1) if e["bench"] == "gm" else "",
                cr=_num(e.get("cgg_ratio_3.3"), 2) if e["bench"] == "gm" else "",
                ib=_in_budget(e),
                bl=("yes" if e.get("bias_limited") else "no") if e["bench"] == "gm" else "",
                f=_ring_cell(e, "f_loaded_MHz", 1),
                d=_ring_cell(e, "dt_d_ps", 1),
                ds=_ring_cell(e, "dt_stage_ps", 1),
                dw=_ring_cell(e, "dt_slew_ps", 1),
                sd=_num(e.get("sigma3_dt_ps"), 2) if e["bench"] == "ring" else "",
            )
        )
    return lines


def _ring_cell(e: dict, key: str, digits: int) -> str:
    if e["bench"] != "ring":
        return ""
    return "unresolved" if e.get("dt_d_unresolved") else _num(e.get(key), digits)


def _gm_cell(e: dict, key: str, scale: float, digits: int) -> str:
    if e["bench"] != "gm":
        return ""
    if key not in e:
        return "unresolved" if 3.3 in e.get("unresolved_points_V", []) else "n/a"
    return _num(e[key] * scale, digits)


def _in_budget(e: dict) -> str:
    if e["bench"] != "gm":
        return ""
    pts = [v for v in (3.3, 2.5, 1.8, 1.2) if f"id_{v:g}" in e]
    return ", ".join(f"{v:g}" for v in pts) if pts else "none"


def render_mc_table(mc: list[dict]) -> list[str]:
    lines = [
        "| Request | Geometry | Measurement | n | mean | 3 sigma |",
        "|---|---|---|---|---|---|",
    ]
    for m in mc:
        if m["measurement"] in ("c_bar", "dt_d", "dt_slew"):
            lines.append(
                f"| {m['request']} | {geometry_label(m)} | {m['measurement']} | {m['n']} | {'unresolved' if m.get('mean_unresolved') else _sig(m['mean'], 4)} | {_sig(m['sigma_3'], 4)} |"
            )
    return lines


def _sig(value, digits: int) -> str:
    """Significant figures: for raw SI-unit statistics (seconds, amperes, farads)."""
    return f"{value:.{digits}g}"


def _num(value, digits: int) -> str:
    """Decimal places (the call sites pass places, not significant figures)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value:.{digits}f}"


def measurement_summary(rows: list[dict]) -> dict:
    names = sorted(
        {
            k
            for r in rows
            for k, v in r.items()
            if isinstance(v, (int, float)) and k not in ("wf_m", "l_m", "m", "temperature_c")
        }
    )
    out = {}
    for name in names:
        samples = [
            (r[name], f"{r['request']}:{geometry_label(r)}:{r['process']}/{r['temperature_c']}C")
            for r in rows
            if isinstance(r.get(name), (int, float))
        ]
        if samples:
            lo_v, lo_at = min(samples)
            hi_v, hi_at = max(samples)
            mean = statistics.fmean(v for v, _ in samples)
            out[name] = {
                "n": len(samples),
                "min": lo_v,
                "min_at": lo_at,
                "max": hi_v,
                "max_at": hi_at,
                "mean": mean,
                "spread_pct": (hi_v - lo_v) / abs(mean) * 100 if mean else None,
            }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("render", "dry-run"):
        sub.add_parser(name)
    submit = sub.add_parser("submit", help="fleet: --batch-set, --wait-for-capacity 600")
    submit.add_argument(
        "--requests", help="comma-separated request-name prefixes to submit (default: all 36)"
    )
    reduce = sub.add_parser("reduce", help="reports -> summary.json + evidence records")
    reduce.add_argument("--out", help="write evidence elsewhere (debug)")
    reduce.add_argument("--run-dir", help="read reports from another campaign directory (debug)")
    local = sub.add_parser("local-nominal", help="single-corner characterization on this host")
    local.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    handlers = {
        "render": cmd_render,
        "dry-run": cmd_dry_run,
        "submit": cmd_submit,
        "reduce": cmd_reduce,
        "local-nominal": cmd_local_nominal,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
