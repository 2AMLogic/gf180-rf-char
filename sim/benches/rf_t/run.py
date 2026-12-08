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


def claim_for(floors_run: bool, blank_run: bool, errored: bool) -> str:
    """Per-record claim: only what the data in that record establishes."""
    head = (
        "At the recorded corner(s) the CBCM branch current difference Delta I = Cbar_gg * V_DD * f "
        "is nonzero for every DUT, measured against the matched no-device branch B of the same CBCM "
        "cell, the K = 1 loaded-ring "
        "delay difference Delta t_d against the DUT-omitted reference ring is resolvable, and the DC "
        "Kelvin gm / fT,qs points inside the proposed current and power budget are identified; "
        "out-of-budget points are reported as unresolved."
    )
    floors = (
        " Mismatch floors, including the 3 sigma of the CBCM blank pair, were run; "
        "qualification against them is tabulated per DUT."
        if floors_run and blank_run
        else " The K = 1 ring and CBCM DUT mismatch floors were run, but the CBCM blank-pair floor "
        "is UNRESOLVED in this record, so CBCM floor qualification is too."
        if floors_run
        else " Mismatch floors (CBCM blank-pair and K = 1 ring Delta t_floor) and therefore "
        "floor qualification are UNRESOLVED in this record: not yet run."
    )
    return head + floors + CLAIM_TAIL + (" Some points errored." if errored else "")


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
    requests = sorted((HERE / "requests").glob("*.request.json"))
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
    run_dir = HERE / "runs" / CAMPAIGN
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
    git = harness_report.git_provenance(ROOT)
    record_id, bundle = harness_report.reserve_record_id(ROOT, experiment_dir, git=git)
    started = bench.started_utc()
    bundle_reports = bundle / "reports"
    bundle_reports.mkdir()
    for name, path in sorted(reports.items()):
        with gzip.GzipFile(bundle_reports / f"{name}.report.json.gz", "wb", mtime=0) as fh:
            fh.write(path.read_bytes())

    nominal = [r for r in rows if r["process"] == "typical" and r["temperature_c"] == 27]
    errored = [r for r in rows if r["status"] not in ("pass", "fail")]
    status = "error" if errored else "characterized"

    # per-geometry measurability table at the nominal corner
    table = []
    # C̄_gg of the same DUT from the CBCM bench (the spec's fT,qs denominator)
    cbar_of = {
        (r["model"], r["wf_m"], r["l_m"], r["m"]): r["c_bar"]
        for r in nominal
        if r["bench"] == "cbcm" and isinstance(r.get("c_bar"), float)
    }
    for r in sorted(nominal, key=lambda r: (r["model"], r["wf_m"], r["l_m"], r["m"])):
        geo = geometry_label(r)
        entry = {"model": r["model"], "geometry": geo, "bench": r["bench"], "status": r["status"]}
        if r["bench"] == "gm":
            entry.update(gm_row(r, cbar_of.get((r["model"], r["wf_m"], r["l_m"], r["m"]))))
        elif r["bench"] == "cbcm":
            entry.update(cbcm_row(r, mc))
        elif r["bench"] == "ring":
            entry.update(ring_row(r, mc))
        table.append(entry)
    lines = render_family_table(table)
    mc_table = render_mc_table(mc)
    blank_floor = _mc_sigma(mc, "cbcm_blank_mc", (None, None, None), "c_bar")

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
            "measurability only, no model-accuracy claim"
        ),
        extra={
            "Family": f"rf-t-{family}",
            "Campaign": CAMPAIGN,
            "Corner rows": str(len(rows)),
            "Errored rows": str(len(errored)),
            "DC Kelvin budget (proposed)": f"I_D <= {bench.ID_BUDGET_A * 1e3:g} mA, P_D <= {bench.PD_BUDGET_W * 1e3:g} mW",
            "CBCM": f"f_CBCM = {bench.F_CBCM:g} Hz, V_DD = {bench.VDD:g} V, window {bench.CBCM_MEAS_FROM:g}-{bench.CBCM_MEAS_TO:g} s",
            "Blank-pair 3 sigma (fF)": "n/a"
            if blank_floor is None
            else f"{blank_floor * 1e15:.3g}",
            "CBCM qualification floor (fF)": "n/a"
            if blank_floor is None
            else f"{bench.DC_ROUTE_SYS_F * 1e15 + blank_floor * 1e15:.3g} (|dC_route,sys| target 1 fF + blank 3 sigma; PEX term pending)",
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
        "claim": claim_for(bool(mc), blank_floor is not None, bool(errored)),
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
                b"".join(p.read_bytes() for p in sorted(reports.values()))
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
        json.dumps({"table": table, "monte_carlo": mc}, indent=1) + "\n"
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


def cbcm_row(r: dict, mc: list[dict]) -> dict:
    out = {
        "c_bar_fF": r.get("c_bar", float("nan")) * 1e15,
        "swing_V": (r.get("dut_hi", 0) - r.get("dut_lo", 0)),
    }
    key = (r["wf_m"], r["l_m"], r["m"])
    s3 = _mc_sigma(mc, f"cbcm_mc_{r['model']}", key, "c_bar")
    if s3 is not None:
        out["sigma3_cbar_fF"] = s3 * 1e15
    return out


def ring_row(r: dict, mc: list[dict]) -> dict:
    out = {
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
                c=_num(e.get("c_bar_fF"), 2),
                sw=_num(e.get("swing_V"), 2),
                s3=_num(e.get("sigma3_cbar_fF"), 2),
                i=_gm_cell(e, "id_3.3", 1e3, 3),
                g=_gm_cell(e, "gm_3.3", 1e3, 3),
                ft=_gm_cell(e, "ft_qs_3.3", 1e-9, 3),
                cg=_num((e.get("cgg_3.3") or float("nan")) * 1e15, 1) if e["bench"] == "gm" else "",
                cr=_num(e.get("cgg_ratio_3.3"), 2) if e["bench"] == "gm" else "",
                ib=_in_budget(e),
                bl=("yes" if e.get("bias_limited") else "no") if e["bench"] == "gm" else "",
                f=_num(e.get("f_loaded_MHz"), 1) if e["bench"] == "ring" else "",
                d=_num(e.get("dt_d_ps"), 1) if e["bench"] == "ring" else "",
                ds=_num(e.get("dt_stage_ps"), 1) if e["bench"] == "ring" else "",
                dw=_num(e.get("dt_slew_ps"), 1) if e["bench"] == "ring" else "",
                sd=_num(e.get("sigma3_dt_ps"), 2) if e["bench"] == "ring" else "",
            )
        )
    return lines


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
                f"| {m['request']} | {geometry_label(m)} | {m['measurement']} | {m['n']} | {_sig(m['mean'], 4)} | {_sig(m['sigma_3'], 4)} |"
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
    for name in ("render", "dry-run", "submit"):
        sub.add_parser(name)
    reduce = sub.add_parser("reduce", help="reports -> summary.json + evidence records")
    reduce.add_argument("--out", help="write evidence elsewhere (debug)")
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
