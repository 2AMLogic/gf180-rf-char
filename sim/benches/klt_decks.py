#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Execute harness-composed ngspice decks through `klt sim` instead of a local grid.

`sim/harness/runner.py` runs one local `ngspice -b` per PVT point. The AWS
dispatch workers forbid hand-launched local grids; a multi-unit simulation
goes to the Spot batch fleet through `klt sim`. This module is the transport
between the two. It takes the deck the harness already composes for a point,
makes it self-contained and portable, submits the whole grid as one
`klt sim` *deck-list* request with `--wait-for-capacity 600`, and turns every
returned unit back into a harness `PointResult`, so the append-only evidence
record is still built by the harness (`report.build_record`) and not by a
second writer.

Nothing here composes circuit text or grades an electrical result: the deck
is `runner.compose_deck`'s, measurements are parsed by
`runner.parse_measurements`, and a point counts as ok exactly on the
conditions `runner.run_point` applies (complete measurements, exit 0, no
fatal diagnostic, finite values).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from harness import report as report_mod  # noqa: E402
from harness import runner  # noqa: E402
from harness import testbench as testbench_mod  # noqa: E402
from harness.corners import PvtPoint  # noqa: E402
from harness.pdk import Pdk  # noqa: E402
from harness.testbench import Testbench  # noqa: E402

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))

#: The fleet is vCPU-budgeted; a burst gets `batch_no_capacity`. Every batch
#: submit waits with backoff instead of failing (host rule, 2am#6872).
CAPACITY_WAIT_S = 600

#: Fatal/error diagnostics, mirrored from `runner._ERROR_RE` (private there);
#: `test_klt_decks` pins the two patterns together.
_ERROR_RE = re.compile(
    r"^\s*(?:Error|ERROR|Fatal|fatal error|doAnalyses:|.*: no such command available)",
    re.MULTILINE,
)

_ACCEPTED = ("valid", "pass", "submitted", "pending")


class FleetError(RuntimeError):
    """`klt sim` refused or failed a request; nothing was recorded."""


@dataclass
class Unit:
    """One `klt sim` deck-list entry: a PVT point and its complete deck."""

    point: PvtPoint
    deck: str
    #: Extra files staged beside the deck in the unit directory (name -> bytes).
    inputs: dict[str, bytes] = field(default_factory=dict)
    timeout_s: float | None = None

    @property
    def id(self) -> str:
        return self.point.corner_id


@dataclass
class Run:
    """A prepared (and, once collected, finished) `klt sim` deck-list request."""

    request: Path
    outdir: Path
    report_path: Path
    units: list[Unit]
    report: dict | None = None

    @property
    def directory(self) -> Path:
        return self.request.parent

    def unit_report(self, unit_id: str) -> dict:
        if self.report is None:
            raise FleetError("run not collected yet (no klt sim report)")
        for entry in self.report.get("units", []):
            if entry.get("id") == unit_id:
                return entry
        raise FleetError(f"{unit_id}: no such unit in the klt sim report")


def resolve_pdk() -> Pdk:
    """The GF180MCU-D install the benches simulate against.

    Prefers the harness's own discovery (`sim/pdk.json`); until the repo has
    one, falls back to the `layout/` convention (`GF180MCUD_PDK`, else
    `~/.ciel/gf180mcuD`, as `layout/rf_char_mvp/verify.py` resolves it).
    """
    from harness.pdk import PdkConfigError, PdkNotFound, find_pdk

    try:
        return find_pdk(SIM_DIR)
    except (PdkNotFound, PdkConfigError):
        pass
    variant = "gf180mcuD"
    path = (
        Path(os.environ["GF180MCUD_PDK"])
        if "GF180MCUD_PDK" in os.environ
        else Path.home() / ".ciel" / variant
    ).resolve()
    if not (path / "libs.tech/ngspice/sm141064.ngspice").is_file():
        raise FleetError(
            f"GF180MCU-D not found at {path}; set GF180MCUD_PDK to the variant directory"
        )
    return Pdk(
        name="gf180",
        path=path,
        variant=variant,
        source="GF180MCUD_PDK or ~/.ciel (layout/ convention; no sim/pdk.json)",
        model_lib_rel="libs.tech/ngspice/sm141064.ngspice",
        design_include_rel="libs.tech/ngspice/design.ngspice",
    )


def portable_deck(
    tb: Testbench,
    pdk: Pdk,
    point: PvtPoint,
    *,
    extra_subckts: runner.ExtraSubckts | None = None,
) -> str:
    """`runner.compose_deck`'s deck, made self-contained and host-independent.

    `klt sim` ships a deck byte-for-byte and refuses to stage an absolute path
    under the submitting host's PDK root, so every PDK reference is rewritten
    to the runner-side spelling `$PDK_ROOT/<variant>/...`, which the engine
    expands wherever the deck runs. The netlist fragment is inlined in place
    of its `.include`, so replaying the deck needs no file outside itself.
    """
    deck = runner.compose_deck(
        tb, pdk, point, num_threads=1, extra_subckts=extra_subckts
    )
    prefix = f"$PDK_ROOT/{pdk.variant}"
    host = f'"{pdk.path}/'
    if host not in deck:
        raise FleetError(
            "composed deck does not reference the PDK under its resolved path"
        )
    deck = deck.replace(host, f'"{prefix}/')
    include = f'.include "{runner.absolute_path(tb.include_path)}"'
    if include not in deck:
        raise FleetError("composed deck does not include the netlist fragment")
    fragment = tb.captured_netlist().decode("utf-8").rstrip("\n")
    return deck.replace(include, fragment)


def seeded_deck(deck: str, seed: int, dut_name: str) -> tuple[str, dict[str, bytes]]:
    """Split a complete deck into a control-only wrapper and a staged circuit file.

    The GF180MCU models draw local mismatch when the circuit is elaborated, so
    the seed must be set *before* the devices are read: the wrapper's control
    block runs `setseed` and then `source <dut_name>` (the sibling precedent is
    `gf180-cryo-char` `sim/switch-loading/measure_mismatch.py`). Everything the
    composed deck runs after `.control` -- analyses and measurements -- is kept
    verbatim. `dut_name` must be unique to the unit (it is staged into the
    unit's own directory): a seeded campaign whose units all staged
    `dut.cir` would ship one file for all of them. Returns
    `(wrapper_text, {dut_name: bytes})`.
    """
    marker = "\n.control\n"
    if marker not in deck or "\n.endc" not in deck:
        raise FleetError("composed deck has no control block to seed")
    circuit, control = deck.split(marker, 1)
    control, _ = control.split("\n.endc", 1)
    wrapper = (
        f"* seeded wrapper (sim/benches/klt_decks.py), seed {seed}\n"
        "* the circuit is sourced after setseed, so model mismatch follows this seed\n"
        "\n.control\n"
        f"setseed {seed}\n"
        f"source {dut_name}\n"
        f"{control}\n"
        ".endc\n"
        ".end\n"
    )
    return wrapper, {dut_name: (circuit.rstrip("\n") + "\n.end\n").encode("utf-8")}


def write_run(
    units: list[Unit],
    directory: Path,
    *,
    pdk: Pdk,
    backend: str = "batch",
    timeout_s: float = 600.0,
    max_units_per_job: int | None = None,
) -> Run:
    """Write every deck (and its staged inputs) plus the `klt sim` request."""
    directory = Path(directory).resolve()
    decks_dir = directory / "decks"
    decks_dir.mkdir(parents=True, exist_ok=True)
    staged: dict[str, bytes] = {}
    for unit in units:
        (decks_dir / f"{unit.id}.spice").write_text(unit.deck)
        for name, data in unit.inputs.items():
            if name in staged and staged[name] != data:
                raise FleetError(
                    f"units stage different bytes under the same name {name!r}; give each "
                    "unit's inputs unit-unique names"
                )
            staged[name] = data
    for name, data in staged.items():
        (decks_dir / name).write_bytes(data)
    entries = []
    for unit in units:
        entry: dict = {"id": unit.id, "deck": f"decks/{unit.id}.spice"}
        if unit.inputs:
            entry["inputs"] = [f"decks/{name}" for name in unit.inputs]
        if unit.timeout_s is not None:
            entry["timeout_s"] = unit.timeout_s
        entries.append(entry)
    models: dict = {"pdk": pdk.variant}
    if backend == "local":
        # The local engine resolves $PDK_ROOT itself; pin it to this install.
        models["pdk_root"] = str(pdk.path.parent)
    request: dict = {
        "engine": "ngspice",
        "backend": backend,
        "models": models,
        "decks": entries,
        "options": {"timeout_s": timeout_s, "max_workers": 4},
    }
    if backend == "batch":
        request["batch"] = {"capacity_wait_s": CAPACITY_WAIT_S}
        if max_units_per_job is not None:
            request["batch"]["max_units_per_job"] = max_units_per_job
    request_path = directory / "request.json"
    request_path.write_text(json.dumps(request, indent=2) + "\n")
    return Run(
        request=request_path,
        outdir=directory / "klt-sim",
        report_path=directory / "report.json",
        units=units,
    )


SUBMITTED = "submitted-inputs.json"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def input_digests(units: list[Unit], tb: Testbench) -> dict:
    """Digests of everything a submission depends on: manifest, netlist, decks."""
    return {
        "manifest_sha256": _digest(tb.captured_manifest()),
        "netlist_sha256": _digest(tb.captured_netlist()),
        "units": {
            u.id: {
                "deck": _digest(u.deck.encode("utf-8")),
                "inputs": {n: _digest(d) for n, d in u.inputs.items()},
            }
            for u in units
        },
    }


def freeze_inputs(run: Run, tb: Testbench) -> None:
    """Record, at submission, the digests the collected run is checked against."""
    (run.directory / SUBMITTED).write_text(
        json.dumps(input_digests(run.units, tb), indent=2) + "\n"
    )


def verify_inputs(run: Run, tb: Testbench) -> None:
    """Refuse to publish evidence unless the inputs are the submitted ones."""
    path = run.directory / SUBMITTED
    if not path.is_file():
        raise FleetError(f"{path}: no frozen submission inputs; nothing recorded")
    if json.loads(path.read_text()) != input_digests(run.units, tb):
        raise FleetError(
            "the checkout no longer composes the submitted inputs (manifest, netlist, "
            "deck or staged file changed); nothing recorded"
        )
    verify_deck_digests(run)


def verify_deck_digests(run: Run) -> None:
    """Every unit's deck must hash to the `deck_sha256` the fleet reported."""
    bad = [
        u.id
        for u in run.units
        if run.unit_report(u.id).get("deck_sha256") != _digest(u.deck.encode("utf-8"))
    ]
    if bad:
        raise FleetError(
            f"{len(bad)} deck(s) differ from the fleet's deck_sha256 (first: {bad[0]}); "
            "these measurements belong to a different deck"
        )


def open_run(directory: Path, units: list[Unit]) -> Run:
    """Re-open a prepared run directory, collected or not (status, attach)."""
    directory = Path(directory).resolve()
    return Run(
        request=directory / "request.json",
        outdir=directory / "klt-sim",
        report_path=directory / "report.json",
        units=units,
    )


def read_run(directory: Path, units: list[Unit]) -> Run:
    """Re-open a prepared run directory after its report has been collected."""
    return read_report(open_run(directory, units))


def _klt(
    args: list[str], *, timeout: float | None = None, env: dict | None = None
) -> dict:
    proc = subprocess.run(
        [KLT, "sim", *args, "--format", "json"],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    text = proc.stdout.strip() or proc.stderr.strip()
    try:
        envelope = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FleetError(
            f"klt sim {' '.join(args)} exited {proc.returncode} without a JSON envelope:\n"
            f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
        ) from exc
    # Run envelopes carry `status`; a --job-status read carries `state` instead.
    status = envelope.get("status")
    failed = (
        proc.returncode != 0
        or "error" in envelope
        or (status is not None and status not in _ACCEPTED)
    )
    if failed:
        raise FleetError(
            f"klt sim {' '.join(args)} failed (exit {proc.returncode}, status {status!r}):\n"
            + json.dumps(envelope.get("error") or envelope, indent=2)[:4000]
        )
    return envelope


def submit(run: Run) -> dict:
    """Launch a prepared run on the batch fleet; returns the submit receipt.

    Collection is a separate step (`attach`) so a caller can poll the job
    within its own time budget instead of holding one long-lived process.
    """
    receipt = _klt(
        [
            str(run.request),
            "--backend",
            "batch",
            "--wait-for-capacity",
            str(CAPACITY_WAIT_S),
            "--submit-only",
        ]
    )
    (run.directory / "submit-receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n"
    )
    return receipt


def job_status(run: Run, job_id: str) -> str:
    """One fleet status read for `job_id` (`pending`, `running`, `done`, ...)."""
    envelope = _klt([str(run.request), "--job-status", job_id])
    for source in (envelope, envelope.get("job") or {}, envelope.get("status") or {}):
        if isinstance(source, dict) and isinstance(source.get("state"), str):
            return source["state"]
    return "unknown"


def attach(run: Run, job_id: str) -> Run:
    """Collect a submitted job into `run.outdir` and read its report."""
    _klt(
        [
            str(run.request),
            "--backend",
            "batch",
            "--attach",
            job_id,
            "-o",
            str(run.outdir),
            "--report-out",
            str(run.report_path),
        ],
        timeout=5400,
    )
    return read_report(run)


def run_local(run: Run, pdk: Pdk) -> Run:
    """Run a prepared request on the local ngspice (single-unit debug probes only).

    A local engine resolves `$PDK_ROOT` from its own environment, so the
    submitting host's install root is exported for the child process.
    """
    env = {**os.environ, "PDK_ROOT": str(pdk.path.parent)}
    _klt(
        [
            str(run.request),
            "--backend",
            "local",
            "-o",
            str(run.outdir),
            "--report-out",
            str(run.report_path),
        ],
        timeout=1800,
        env=env,
    )
    return read_report(run)


def read_report(run: Run) -> Run:
    if not run.report_path.is_file():
        raise FleetError(f"{run.report_path}: no klt sim report (run not collected)")
    report = json.loads(run.report_path.read_text())
    if report.get("mode") != "decks":
        raise FleetError(f"{run.report_path}: not a klt sim deck-list report")
    run.report = report
    return run


def wait_for_job(
    run: Run, job_id: str, *, poll_s: float = 30.0, max_wait_s: float = 1800.0
) -> str:
    """Block-poll a submitted job until it leaves its pending/running states.

    Bounded by `max_wait_s`: on expiry the last observed state is returned and
    the caller decides whether to poll again. Nothing is backgrounded.
    """
    waited = 0.0
    state = job_status(run, job_id)
    while (
        state in ("pending", "running", "provisioning", "unknown")
        and waited < max_wait_s
    ):
        time.sleep(poll_s)
        waited += poll_s
        state = job_status(run, job_id)
    return state


def unit_text(run: Run, unit_id: str) -> str:
    """A unit's engine stdout and stderr, as text."""
    entry = run.unit_report(unit_id)
    parts = []
    for key in ("stdout", "stderr"):
        rel = entry.get(key)
        if rel:
            text = (run.outdir / rel).read_bytes().decode("utf-8", errors="replace")
            if text.strip():
                parts.append(text if text.endswith("\n") else text + "\n")
    return "".join(parts)


def to_results(
    run: Run, tb: Testbench, *, log_dir: Path | None = None
) -> list[runner.PointResult]:
    """Turn every unit of a collected run into a harness `PointResult`.

    With `log_dir` (an evidence bundle) each unit's engine output is kept as
    `<corner-id>.log` and the exact deck the fleet ran as `<corner-id>.spice`
    -- the two files `runner.run_point` retains for a local grid -- and the
    result's `deck` / `log` name them relative to that directory.
    """
    verify_deck_digests(run)
    results: list[runner.PointResult] = []
    for unit in run.units:
        entry = run.unit_report(unit.id)
        text = unit_text(run, unit.id)
        refs: dict = {"deck": f"{unit.id}.spice", "log": f"{unit.id}.log"}
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{unit.id}.spice").write_text(unit.deck)
            (log_dir / f"{unit.id}.log").write_text(text)
            refs.update(
                deck_path=log_dir / f"{unit.id}.spice",
                log_path=log_dir / f"{unit.id}.log",
            )
        measurements = runner.parse_measurements(text)
        missing = [name for name in tb.measure if name not in measurements]
        first_error = next(
            (line.strip() for line in text.splitlines() if _ERROR_RE.match(line)), ""
        )
        exit_code = entry.get("exit_code")
        bad_exit = entry.get("status") != "pass" or (
            exit_code is not None and exit_code not in runner.ACCEPTED_EXIT_CODES
        )
        nonfinite = [n for n, v in measurements.items() if not math.isfinite(v)]
        common = {
            "point": unit.point,
            "measurements": measurements,
            "seconds": float(entry.get("duration_s") or 0.0),
            **refs,
        }
        if missing or bad_exit or first_error or nonfinite:
            if first_error:
                message = first_error
                if bad_exit:
                    message = f"ngspice exit {exit_code}: {first_error}"
            elif bad_exit:
                message = f"ngspice exit {exit_code} (klt status {entry.get('status')})"
                if missing:
                    message += ", measurements missing: " + ", ".join(missing)
            else:
                message = "nonfinite measurement(s): " + ", ".join(nonfinite)
            results.append(
                runner.PointResult(
                    status="failed", missing=missing, message=message, **common
                )
            )
        else:
            results.append(runner.PointResult(status="ok", **common))
    return results


def engine_version(run: Run) -> str:
    if run.report is None:
        raise FleetError("run not collected yet (no klt sim report)")
    env = run.report.get("environment") or {}
    return str(env.get("engine_version") or "ngspice (klt sim worker)")


def render_record_markdown(record: dict, repo_root: Path, experiment_dir: Path) -> str:
    """The harness's own record text, with the evidence-bundle location corrected.

    `report.render_markdown` prints the bundle relative to `sim/<experiment>/`;
    an experiment that lives deeper (here `sim/benches/<family>/<experiment>/`)
    needs its real path relative to the repository root.
    """
    text = report_mod.render_markdown(record)
    shown = f"`sim/{record['experiment']}/`"
    actual = "`" + experiment_dir.relative_to(repo_root).as_posix() + "/`"
    return text.replace(shown, actual) if shown in text else text


def write_record_text(record: dict, text: str, experiment_dir: Path) -> Path:
    """Append-only write of a record rendered by `render_record_markdown` (the
    same exclusive-create contract as `report.write_record`)."""
    records_dir = experiment_dir / report_mod.RECORDS_DIR
    records_dir.mkdir(parents=True, exist_ok=True)
    path = records_dir / f"{record['record_id']}.md"
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(text)
    return path


def record(
    run: Run,
    tb: Testbench,
    pdk: Pdk,
    points: list[PvtPoint],
    *,
    repo_root: Path,
    subset_reason: str = "",
    statistical_convention: str = "",
    extra_evidence: dict[str, str] | None = None,
    extra_files: dict[str, bytes] | None = None,
) -> dict:
    """Reserve, build and append one harness evidence record for a collected grid.

    The bundle keeps the frozen inputs, each point's deck and log, and
    `extra_files` -- typically the `klt sim` report, which is the proof the
    grid ran on the batch fleet (job id under `environment.remote`). The
    record starts when the fleet job launched (its submit receipt) and its
    wall time is the engine time summed over the units.
    """
    verify_inputs(run, tb)
    receipt = run.directory / "submit-receipt.json"
    launched = None
    if receipt.is_file():
        launched = json.loads(receipt.read_text()).get("launched_at")
    started = (
        _dt.datetime.fromisoformat(launched.replace("Z", "+00:00"))
        if launched
        else _dt.datetime.now(_dt.timezone.utc)
    )
    git = report_mod.git_provenance(repo_root)
    record_id, bundle = report_mod.reserve_record_id(
        repo_root, tb.experiment_dir, started, git
    )
    try:
        testbench_mod.freeze(tb, bundle / "frozen")
        results = to_results(run, tb, log_dir=bundle)
        for name, data in (extra_files or {}).items():
            (bundle / name).write_bytes(data)
        digest = report_mod.bundle_report(
            bundle, "klt-sim", run.report_path.read_bytes(), repo_root
        )
        evidence = replace(
            tb.evidence,
            extra={
                **tb.evidence.extra,
                **(extra_evidence or {}),
                "klt sim report (paths redacted) sha256": digest,
            },
        )
        recorded = replace(tb, evidence=evidence)
        record_dict = report_mod.build_record(
            recorded,
            pdk,
            points,
            results,
            engine_version(run),
            repo_root,
            record_id,
            started.isoformat(),
            sum(r.seconds for r in results),
            subset_reason=subset_reason,
            statistical_convention=statistical_convention,
            git=git,
            evidence_dir=bundle,
        )
        report_mod.write_netlist_snapshot(recorded, tb.experiment_dir, record_id)
        write_record_text(
            record_dict,
            render_record_markdown(record_dict, repo_root, tb.experiment_dir),
            tb.experiment_dir,
        )
    except BaseException as exc:
        report_mod.mark_incomplete(
            bundle, f"record aborted: {type(exc).__name__}: {exc}"
        )
        raise
    report_mod.finalize_bundle(bundle)
    return record_dict
