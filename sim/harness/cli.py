"""Command-line entry point wiring the generic core together.

GENERIC CORE. Three subcommands, each a thin driver over the modules next to
this file:

    list      discover(sim/) and print every experiment with a testbench,
              directly under sim/ or nested per family (sim/benches/<family>/)
    run       load a testbench, select its corners (--corners if given, else
              the manifest's ``corners``, else corners.DEFAULT_CORNER_SET),
              resolve the PDK, check toolchain pins, build the PVT grid, run
              it, and (unless --no-write) write an append-only Markdown
              record. Selection is validated before anything is written, and
              a recorded run that is a subset of the mandated PVT matrix is
              refused unless --subset-reason gives a nonblank reason. A
              recorded run first reserves its record id by creating
              corners/<record-id>/, so each point's raw log and composed deck
              land in a bundle no other run shares; a bundle whose record was
              never written keeps an INCOMPLETE marker instead of being
              deleted
    selftest  run a testbench's selected corners (same selection rule as
              ``run``; needs >= 2 distinct corners) twice -- once normally,
              once sabotaged (corners.sabotage) -- and fail if the sabotaged
              run's per-axis sensitivity does not collapse. This is the
              harness's own negative control; see corners.sabotage's
              docstring for what it catches. Runs the same toolchain pin
              preflight as ``run`` (after corner/PDK resolution, before any
              workspace or grid); --allow-toolchain-drift overrides drift
              with a printed warning but never malformed pins.

Scratch workspaces: every ``run`` / ``selftest`` invocation simulates in its
own freshly created directory under the scratch parent -- ``--workdir`` when
given (relative paths resolve against the caller's cwd), else
``sim/<slug>/_build/`` (run) or ``sim/<slug>/_selftest/`` (selftest). Two
concurrent invocations of the same experiment therefore never share a deck,
log or simulator output file, while per-point filenames inside one
invocation's workspace stay ``<corner-id>.*``. Workspaces are kept after the
run (its location is printed) so failed runs stay diagnosable; nothing a
record links to lives there, so a workspace no run is using can be deleted
at any time. A fleet run's request and decks live under
``sim/<slug>/_build/fleet-<record-id>/``; what the record cites is copied
into the evidence bundle.

Where ``run`` executes (``--backend``, gf180-rf-char issue #8):

    auto      the host default, read from ``$KLT_SIM_BACKEND`` the way
              ``klt sim`` reads it: ``batch`` sends the grid to the batch
              fleet through ``klt sim`` (sim/harness/fleet.py); anything else
              runs it locally
    local     ``runner.run_grid``: one local ``ngspice -b`` per point, for a
              developer box. A shared dispatch worker forbids a multi-point
              local grid, so ``local`` is refused there above one point
    klt       ``sim/harness/fleet.py``: every point's composed deck shipped
              byte-for-byte as one ``klt sim`` deck-list request
              (``--submit-only --wait-for-capacity 600``), polled, attached,
              and turned back into the per-point results a local run
              produces, so the record is ``report.build_record``'s either
              way. Only a single-unit ``--no-write`` probe runs on the local
              ngspice through ``klt sim``. The record carries the batch job id
              and the worker PDK stamp under ``evidence.fleet``. If the job
              is not done within ``--fleet-wait-s`` nothing is recorded, the
              reserved bundle keeps ``fleet-pending.json``, and
              the printed ``--attach --record-id`` command collects the job
              with its original run options into the same reserved bundle.
              The marker binds the job to the decks and staged inputs it
              shipped, by digest: ``--attach`` archives
              exactly those and refuses -- nothing recorded, the bundle
              still pending -- a checkout or a fleet report that does not
              reproduce them.

A manifest whose ``evidence.monte_carlo`` declares a seeded campaign turns
each grid point into ``n`` seeded samples (corner ``<base>_mc<seed>``) plus
``controls`` mismatch-off control samples; a seeded campaign needs the
``klt`` backend (a seed is applied by the deck wrapper ``fleet.seeded``
writes).

EXTENSION POINT: a block wanting additional CLI flags (e.g.
``--allow-toolchain-drift``'s sibling for a block-specific override, or a
flag surfacing an extension corner set by name) should add a subparser here
that imports and calls into this module's functions rather than duplicating
them -- see gf180-sar-adc's harness/cli.py, which is this file's fuller,
block-specific descendant.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import difflib
import fcntl
import json
import math
import os
import shlex
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path

from . import HARNESS_VERSION
from . import fleet as fleet_mod
from . import toolchain as toolchain_mod
from .corners import (
    Corner,
    CornerSelectionError,
    DuplicateArtifactError,
    PvtPoint,
    build_grid,
    check_unique_artifact_ids,
    parse_corner_list,
    resolve_corners,
    sabotage,
    with_families,
    select_corner_names,
    supply_points,
)
from .pdk import Pdk, PdkConfigError, PdkNotFound, find_pdk
from .report import (
    EVIDENCE_DIR,
    RECORD_ID_RE,
    RECORDS_DIR,
    RecordExists,
    analyze_results,
    axis_sensitivity,
    build_record,
    describe_failure,
    finalize_bundle,
    git_provenance,
    mark_incomplete,
    matrix_conformance,
    reconcile_results,
    record_exists,
    reserve_record_id,
    write_netlist_snapshot,
    write_record,
)
from .runner import DEFAULT_TIMEOUT_S as LOCAL_TIMEOUT_S
from .runner import NgspiceMissing, absolute_path, ngspice_version, run_grid
from .testbench import MANIFEST_NAME, bind_frozen_inputs, discover, experiment_key, freeze, load

SIM_DIR = Path(__file__).resolve().parent.parent

#: The fleet kills a batch job at its whole-job ceiling and every unit of the
#: job is lost (``klt sim`` docs, "Three budgets"); a job's conservative bound
#: is ``unit timeout x units + 120 s``. ``--submit-only`` cannot split a deck
#: list, so the harness refuses to submit a grid that could hit it.
FLEET_MAX_JOB_SECONDS = 3600.0
FLEET_JOB_OVERHEAD_S = 120.0

#: Name of the marker a reserved bundle keeps while its fleet job is pending.
FLEET_PENDING = "fleet-pending.json"
FLEET_UNRECORDABLE = "fleet-unrecordable.json"


def cmd_list(args: argparse.Namespace) -> int:
    experiments = discover(SIM_DIR)
    if not experiments:
        print("no experiments with a testbench/tb.json under sim/ yet")
        return 0
    for path in experiments:
        print(experiment_key(path))
    return 0


def _resolve_pdk() -> Pdk | None:
    try:
        return find_pdk(SIM_DIR)
    except (PdkNotFound, PdkConfigError) as exc:
        print(str(exc), file=sys.stderr)
        return None


def _select_corners(args: argparse.Namespace, tb) -> list[Corner] | None:
    """Resolve the run's corner selection, or print why not and return None.

    ``--corners`` (when given) overrides the manifest; otherwise the
    testbench manifest's ``corners`` is used (which itself defaults to
    corners.DEFAULT_CORNER_SET when the manifest omits it). Called before
    PDK resolution, simulator launch, or any evidence write, so a bad
    selection costs nothing.
    """
    try:
        cli_names = parse_corner_list(args.corners) if args.corners is not None else None
        selected = resolve_corners(select_corner_names(cli_names, tb.corners))
        return with_families(selected, tb.model_families)
    except CornerSelectionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None


def allocate_workspace(parent: Path | str, kind: str) -> Path | None:
    """Create this invocation's exclusive scratch workspace under ``parent``.

    ``parent`` is ``--workdir`` (or the experiment's default scratch root);
    it is created if missing and made absolute against the caller's cwd.
    The workspace itself is ``<parent>/<kind>-<UTC timestamp>-<random>/``,
    created atomically by :func:`tempfile.mkdtemp`, so concurrent
    invocations sharing a parent each get a directory no other run writes
    to. Called once per invocation, before any record is reserved or
    simulator worker started; returns ``None`` (after printing why) if the
    workspace cannot be created.
    """
    parent = absolute_path(parent)
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    try:
        parent.mkdir(parents=True, exist_ok=True)
        workspace = Path(tempfile.mkdtemp(prefix=f"{kind}-{stamp}-", dir=parent))
    except OSError as exc:
        print(f"error: could not create a scratch workspace under {parent}: {exc}",
              file=sys.stderr)
        return None
    print(f"scratch workspace: {workspace}")
    return workspace


#: Subdirectory (of the evidence bundle or scratch workspace) holding the
#: run's frozen copy of the manifest and netlist fragment.
FROZEN_DIRNAME = "frozen"


def _freeze_inputs(tb, destination: Path) -> bool:
    """Freeze ``tb``'s captured inputs into ``destination``; False (after
    printing why) if that fails. Nothing has been simulated yet."""
    try:
        freeze(tb, destination)
    except OSError as exc:
        print(f"error: could not freeze testbench inputs into {destination}: {exc}",
              file=sys.stderr)
        return False
    return True


def subset_reason_ok(tb, points, reason: str) -> bool:
    """May this *recorded* run proceed, given its matrix coverage?

    A run covering the full mandated PVT matrix (report.matrix_conformance)
    needs no justification. A subset is only recorded with a nonblank
    ``--subset-reason``; otherwise print the gaps and return False. Called
    after point selection and before any workspace is allocated, bundle
    reserved, or simulator worker launched. The reason documents an
    intentional limitation -- the record still says "Subset of the mandated
    PVT matrix" with its gaps; it is not upgraded to full-matrix evidence.
    Disposable runs (--no-write / --sabotage) never reach this check.
    """
    matrix = matrix_conformance(tb, points)
    if matrix["full"] or reason.strip():
        return True
    print("error: this run is a subset of the mandated PVT matrix ("
          + "; ".join(matrix["missing"]) + "); a recorded subset needs "
          "--subset-reason \"<why>\" (or explore it with --no-write)", file=sys.stderr)
    return False


def _supersedes_ok(tb, supersedes: str) -> bool:
    """Does a *recorded* run's ``--supersedes`` name a prior record?

    ``supersedes`` is the append-only evidence trail's only link from a
    correction to the record it replaces, and a record cannot be edited
    once written, so a dangling reference would be permanent. Blank means
    "no supersession". Otherwise the (already stripped) value must name a
    finished Markdown record of this same experiment
    (report.record_exists: ``records/<id>.md`` only -- a snapshot or bundle
    alone does not count, and a malformed id never reaches a path join).
    On failure print the nearest existing ids and return False; nothing is
    auto-corrected. Called before any workspace is allocated, bundle
    reserved, or simulator worker launched. Disposable runs (--no-write /
    --sabotage) never reach this check.
    """
    if not supersedes or record_exists(tb.experiment_dir, supersedes):
        return True
    records_dir = tb.experiment_dir / RECORDS_DIR
    known = sorted(p.stem for p in records_dir.glob("*.md")) if records_dir.is_dir() else []
    if not known:
        hint = "this experiment has no records yet"
    else:
        near = difflib.get_close_matches(supersedes, known, n=3)
        hint = ("nearest existing records: " + ", ".join(near)) if near else \
            ("no similar record id; most recent: " + ", ".join(known[-3:]))
    print(f"error: --supersedes {supersedes!r} does not name an existing record in "
          f"{records_dir} ({hint}); nothing was simulated", file=sys.stderr)
    return False


def _toolchain_preflight(
    pdk, allow_drift: bool, warn_on_override: bool = False
) -> "int | tuple[str, dict]":
    """Shared pin preflight for ``run`` and ``selftest``.

    Returns ``(ngspice_version, toolchain_summary)`` when simulation may
    proceed, else the exit code to return (diagnostic already printed).
    Malformed pins are never bypassable; drift is refused unless
    ``allow_drift``. Absent pin files keep the unpinned semantics.
    ``warn_on_override`` prints the drift when it is overridden (for
    commands with no saved Environment section to record it in).
    """
    try:
        ngspice = ngspice_version()
    except NgspiceMissing as exc:
        print(str(exc), file=sys.stderr)
        return 1

    try:  # a malformed pin file must not read as a satisfied toolchain
        pins = toolchain_mod.load_pins(SIM_DIR)
    except toolchain_mod.PinsError as exc:
        print(f"error: invalid toolchain pins: {exc}\n"
              "Fix sim/toolchain.json (or remove the bad key); nothing was simulated.",
              file=sys.stderr)
        return 1
    drifts = toolchain_mod.check(pdk.version, ngspice, sys.version.split()[0], pins)
    if drifts and not allow_drift:
        print(toolchain_mod.format_drifts(drifts), file=sys.stderr)
        return 3
    if drifts and warn_on_override:
        print("warning: --allow-toolchain-drift given; proceeding on a toolchain that "
              "does not match sim/toolchain.json. This result is qualified by the "
              "drift below.", file=sys.stderr)
        for drift in drifts:
            print(f"  - {drift}", file=sys.stderr)
    return ngspice, toolchain_mod.summary(drifts, pins, allowed=allow_drift)


def _resolve_backend(args: argparse.Namespace, n_points: int) -> str | None:
    """``local`` or ``klt`` for this run, or None (after printing why).

    ``auto`` follows the host default the way ``klt sim`` does: a
    ``KLT_SIM_BACKEND=batch`` host sends every grid through ``klt sim``. An
    explicit ``local`` is honoured, except that a multi-point local grid is a
    hand-launched ``ngspice -b`` grid, which a ``batch`` host forbids.
    """
    host_batch = os.environ.get("KLT_SIM_BACKEND", "").strip().lower() == "batch"
    backend = args.backend
    if backend == "auto":
        backend = "klt" if host_batch else "local"
    if backend == "local" and host_batch and n_points > 1:
        print(
            "error: this host sends multi-point grids to the batch fleet (KLT_SIM_BACKEND=batch); "
            "a local ngspice grid may not be launched here. Use --backend klt, or narrow the "
            "grid to one point (--corners tt and a manifest with one temperature and no supply "
            "tolerance) for a local probe.",
            file=sys.stderr,
        )
        return None
    return backend


def _select_temperatures(args, tb) -> list[float] | None:
    """The manifest's temperatures, or the ``--temps`` subset of them, in
    manifest order. A temperature the manifest does not name is refused."""
    if args.temps is None:
        return list(tb.temperatures_c)
    try:
        wanted = {float(part) for part in args.temps.split(",")}
    except ValueError:
        print(f"error: --temps {args.temps!r} is not a comma-separated list of numbers",
              file=sys.stderr)
        return None
    unknown = sorted(wanted - {float(t) for t in tb.temperatures_c})
    if unknown:
        print(f"error: --temps names {', '.join(f'{t:g}' for t in unknown)}, not in this "
              "testbench's temperatures_c", file=sys.stderr)
        return None
    return [t for t in tb.temperatures_c if float(t) in wanted]


def _select_supplies(args, tb) -> list[float] | None:
    """The manifest's supply points, or the ``--supplies`` subset of them, low
    to high. A supply outside the manifest's points is refused."""
    points = supply_points(tb.nominal_supply_v, tb.supply_tolerance)
    if args.supplies is None:
        return points
    try:
        wanted = {round(float(part), 6) for part in args.supplies.split(",")}
    except ValueError:
        print(f"error: --supplies {args.supplies!r} is not a comma-separated list of numbers",
              file=sys.stderr)
        return None
    unknown = sorted(wanted - set(points))
    if unknown:
        print(f"error: --supplies names {', '.join(f'{v:g}' for v in unknown)}, not a supply "
              "point of this testbench", file=sys.stderr)
        return None
    return [v for v in points if v in wanted]


def _narrow_to_point(args, corners, points):
    """``--point corner,temp,vdd``: the one grid point it names (``--no-write`` only)."""
    if not args.no_write:
        print("error: --point is a local debug probe: it needs --no-write (a one-point grid "
              "is not evidence)", file=sys.stderr)
        return None
    try:
        corner, temp, vdd = (part.strip() for part in args.point.split(","))
        temp_c, supply = float(temp), float(vdd)
    except ValueError:
        print(f"error: --point {args.point!r} is not CORNER,TEMP_C,VDD", file=sys.stderr)
        return None
    if corner not in {c.name for c in corners}:
        print(f"error: --point names corner {corner!r}, which is not in this run's selection "
              f"({', '.join(c.name for c in corners)})", file=sys.stderr)
        return None
    narrow = [
        p for p in points
        if p.corner.name == corner and round(p.temp_c, 6) == round(temp_c, 6)
        and round(p.vdd, 6) == round(supply, 6)
    ]
    if not narrow:
        print(f"error: --point {args.point!r} is not a point of this testbench's grid "
              "(temperatures_c / nominal_supply_v / supply_tolerance)", file=sys.stderr)
        return None
    return narrow


def _mc_overrides(args, tb) -> bool:
    """Apply the --mc-samples / --mc-controls probe overrides; False if misused."""
    if args.mc_samples is None and args.mc_controls is None:
        return True
    if not args.no_write:
        print("error: --mc-samples / --mc-controls are local probe overrides: they need "
              "--no-write (a thinned campaign is not the declared evidence)", file=sys.stderr)
        return False
    if tb.evidence.monte_carlo is None:
        print("error: --mc-samples / --mc-controls given but the manifest declares no "
              "evidence.monte_carlo campaign", file=sys.stderr)
        return False
    return True


def _fleet_units(
    tb, pdk, points: list[PvtPoint], *, samples: int | None = None, controls: int | None = None
) -> list[fleet_mod.Unit] | None:
    """The grid as fleet units: one plain deck per point, or the seeded
    campaign the manifest declares (each point expanded into samples and
    controls). ``samples`` / ``controls`` are the ``--mc-samples`` /
    ``--mc-controls`` probe overrides. None (after printing why) when the
    campaign is inconsistent."""
    monte_carlo = tb.evidence.monte_carlo
    if monte_carlo is None:
        return [fleet_mod.Unit(p, fleet_mod.portable_deck(tb, pdk, p)) for p in points]
    problem = fleet_mod.check_monte_carlo_params(tb)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return None
    n = int(monte_carlo["n"]) if samples is None else samples
    n_controls = int(monte_carlo.get("controls", 0)) if controls is None else controls
    seed = int(monte_carlo["seed"])
    units: list[fleet_mod.Unit] = []
    index = 0
    for base in points:
        for offset in range(n + n_controls):
            control = offset >= n
            sample_seed = seed + offset
            point = fleet_mod.sample_point(base, index, sample_seed, control=control)
            deck = fleet_mod.portable_deck(tb, pdk, point)
            if control:
                deck = fleet_mod.patch_param(deck, fleet_mod.MISMATCH_ON, fleet_mod.MISMATCH_OFF)
            units.append(fleet_mod.seeded(point, deck, sample_seed))
            index += 1
    return units


def _pending_bundle(tb, record_id: str | None) -> Path | None:
    """Locate a candidate reservation. Its marker is read under the collector lock."""
    corners_dir = tb.experiment_dir / EVIDENCE_DIR
    if record_id is not None:
        if not RECORD_ID_RE.fullmatch(record_id):
            raise ValueError(f"invalid pending record ID {record_id!r}")
        bundle = corners_dir / record_id
        return bundle if (bundle / FLEET_PENDING).is_file() else None
    markers = sorted(p for p in corners_dir.glob(f"*/{FLEET_PENDING}") if p.is_file())
    if len(markers) > 1:
        ids = ", ".join(p.parent.name for p in markers)
        raise ValueError(f"multiple pending bundles, select one with --record-id: {ids}")
    return markers[0].parent if markers else None


def _read_pending(bundle: Path) -> dict:
    marker = bundle / FLEET_PENDING
    pending = json.loads(marker.read_bytes())
    if pending.get("record_id") != bundle.name:
        raise ValueError(f"{marker} names record {pending.get('record_id')!r}")
    return pending


class _CollectorBusy(Exception):
    pass


@contextmanager
def _collector_lock(bundle: Path):
    """The reservation directory outlives its markers. Closing the fd releases ownership."""
    fd = os.open(bundle, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise _CollectorBusy(f"another collector is active for {bundle}") from exc
        yield
    finally:
        os.close(fd)


def _resume_command(args, manifest: Path, record_id: str) -> str:
    """A shell command to recompose this request and finish the reserved record."""
    command = [
        "python3", "-m", "harness.cli", "run", str(manifest), "--backend", "klt",
        "--attach", "--record-id", record_id, f"--unit-timeout={args.unit_timeout}",
    ]
    if args.job_timeout:
        command.append(f"--job-timeout={args.job_timeout}")
    for name in ("corners", "temps", "supplies", "subset_reason", "claim", "supersedes"):
        value = getattr(args, name)
        if value:
            command.append(f"--{name.replace('_', '-')}={value}")
    if args.allow_toolchain_drift:
        command.append("--allow-toolchain-drift")
    return shlex.join(command)


def _fleet_run(
    args, tb, pdk, units, record_id, bundle, workdir_name: str, *, pending=None
) -> tuple[fleet_mod.Run, str] | int:
    """Submit (or finish) the fleet job and collect its report.

    Returns ``(run, job_id)`` -- ``job_id`` is ``""`` for a single-unit local
    probe -- or an exit code. A recorded run reserves its bundle before the
    submit, so a job still pending at the end of the wait leaves
    ``fleet-pending.json`` there and exits 2 for ``--attach`` to finish.
    ``--attach`` collects the job only from inputs that reproduce the
    submission (``fleet.reattach``); anything else exits 2 with the bundle
    still pending and the job still available.
    """
    # Even a one-unit record needs the batch worker's provenance.
    local_probe = record_id is None and len(units) == 1
    if not local_probe:
        bound = args.unit_timeout * len(units) + FLEET_JOB_OVERHEAD_S
        if args.job_timeout:
            # The caller's stated wall bound replaces the serial one.
            if args.job_timeout > FLEET_MAX_JOB_SECONDS:
                print(f"error: --job-timeout {args.job_timeout:g} s is above the fleet's "
                      f"{FLEET_MAX_JOB_SECONDS:g} s whole-job ceiling.", file=sys.stderr)
                return 2
        elif bound > FLEET_MAX_JOB_SECONDS:
            print(
                f"error: the batch job bound is {bound:g} s ({len(units)} × "
                f"{args.unit_timeout:g} s + {FLEET_JOB_OVERHEAD_S:g} s overhead), above the "
                f"fleet's {FLEET_MAX_JOB_SECONDS:g} s whole-job ceiling. Pass --unit-timeout at most "
                f"{(FLEET_MAX_JOB_SECONDS - FLEET_JOB_OVERHEAD_S) / len(units):.3g}.",
                file=sys.stderr,
            )
            return 2

    if pending is not None:
        # Collected from inputs that reproduce the submission (fleet.reattach
        # refuses a recomposition that differs, before the fleet is asked and
        # against its report); never recomposed over the pending run.
        job_id = pending["job_id"]
        print(f"reattaching fleet job {job_id}")
        try:
            run = fleet_mod.reattach(
                Path(pending["run_dir"]),
                units,
                job_id=job_id,
                request_digest=pending.get("request_sha256"),
                binding=pending.get("inputs"),
                pdk=pdk,
                timeout_s=args.unit_timeout,
                job_timeout_s=args.job_timeout,
            )
        except fleet_mod.FleetError as exc:
            print(f"error: {exc}", file=sys.stderr)
            print("Nothing was recorded; the job can be attached again: the pending bundle "
                  f"stays marked at {bundle}.", file=sys.stderr)
            return 2
        return run, job_id

    run_dir = tb.experiment_dir / "_build" / f"fleet-{record_id or workdir_name}"
    run = fleet_mod.write_run(
        units, run_dir, pdk=pdk, timeout_s=args.unit_timeout, job_timeout_s=args.job_timeout
    )
    if local_probe:
        # Leave klt time to start the engine and collect its report even for
        # a probe whose requested ngspice budget exceeds the 900 s default.
        timeout = max(900.0, args.unit_timeout + 120.0)
        return fleet_mod.run_local(run, pdk, timeout=timeout), ""

    # Bind the job to what it ships: the request names decks and staged
    # inputs by path only, so the marker keeps their digests too.
    binding = fleet_mod.input_digests(run)
    receipt = fleet_mod.submit(run)
    job_id = fleet_mod.job_id_of(receipt)
    if record_id:
        resume = _resume_command(args, tb.directory / MANIFEST_NAME, record_id)
        marker = {
            "record_id": record_id,
            "job_id": job_id,
            "run_dir": str(run_dir),
            "request_sha256": fleet_mod.request_sha256(run),
            "inputs": binding,
            "resume_command": resume,
        }
        fleet_mod.write_pending(bundle / FLEET_PENDING, marker)
    print(f"fleet job {job_id} submitted ({len(units)} units); waiting up to "
          f"{args.fleet_wait_s:g} s", flush=True)
    state = fleet_mod.wait_for_job(run, job_id, max_wait_s=args.fleet_wait_s)
    if state != "done":
        print(f"fleet job {job_id} is {state} after {args.fleet_wait_s:g} s; nothing was recorded.",
              file=sys.stderr)
        if record_id:
            print(f"Finish it with: {resume}", file=sys.stderr)
        return 2
    return fleet_mod.attach(run, job_id), job_id


def _fleet_and_record(
    args, tb, pdk, units, bundle, started, git, tc_summary, record_id, workdir=None, *, pending=None
) -> int | None:
    """Run the grid on the fleet; write its record into the reserved bundle.

    Returns the exit code, or ``None`` if the reserved record could not be
    written (the caller then marks the bundle incomplete). ``record_id``
    None is a disposable run: the report is read and diagnosed, nothing is
    kept.
    """
    if pending is not None:
        path = tb.experiment_dir / RECORDS_DIR / f"{bundle.name}.md"
        try:
            published = fleet_mod.published_status(path, pending)
            if published is not None:
                fleet_mod.checked_request(
                    units, pdk, args.unit_timeout, pending.get("request_sha256"),
                    pending.get("inputs"), job_timeout_s=args.job_timeout,
                )
                print(f"already published {path}")
                return 0 if published in PASSING_STATUSES else 1
        except (RecordExists, fleet_mod.FleetError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    try:
        outcome = _fleet_run(
            args, tb, pdk, units, record_id, bundle, workdir.name if workdir else "", pending=pending
        )
    except fleet_mod.FleetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if isinstance(outcome, int):
        return outcome
    run, job_id = outcome
    points = [u.point for u in run.units]
    if record_id is None:
        results_list = fleet_mod.results(run, tb)
        status = check_run_results(tb, points, results_list)
        print("--no-write: nothing recorded")
        print(f"klt sim report: {run.report_path}")
        return status

    pins = toolchain_mod.load_pins(SIM_DIR)
    statistical_convention = (
        str(tb.evidence.monte_carlo["convention"]) if tb.evidence.monte_carlo is not None else ""
    )
    try:
        record = fleet_mod.record(
            run, tb, pdk, repo_root=SIM_DIR.parent, record_id=record_id, bundle=bundle,
            started=started, git=git, claim=args.claim or tb.claim,
            supersedes=args.supersedes or "", subset_reason=getattr(args, "subset_reason", ""),
            statistical_convention=statistical_convention,
            toolchain=tc_summary,
            ngspice_min_major=pins.get("ngspice_min_major"),
            wall_seconds=(_dt.datetime.now(_dt.timezone.utc) - started).total_seconds(),
        )
    except fleet_mod.ProvenanceMissing as exc:
        print(f"error: {exc}", file=sys.stderr)
        if job_id:
            _retire_pending(bundle, run, str(exc))
        return 1
    except fleet_mod.FleetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    # The record already carries the run's one analysis; print its failures
    # and reconciliation so the terminal output, exit status and saved
    # evidence cannot disagree.
    _print_diagnostics(
        record["grid"]["points_ok"], len(run.units),
        record["checks"]["failures"], record["reconciliation"],
    )
    try:
        path = fleet_mod.write_record(tb, record, pending_marker=bundle / FLEET_PENDING)
    except RecordExists as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    print(f"wrote {path}")
    print(f"raw logs and decks: {bundle}")
    # The exit status is the record's verdict, so the two cannot disagree.
    return 0 if record["status"] in PASSING_STATUSES else 1


def _retire_pending(bundle: Path, run: fleet_mod.Run, reason: str) -> None:
    """The terminal disposition of a job whose report cannot be recorded for
    want of worker provenance: keep the report and receipt in the bundle (which
    stays INCOMPLETE) and rename the pending marker, its content intact, so
    ``--attach`` no longer takes this job for pending."""
    (bundle / "klt-sim-report.json").write_text(json.dumps(run.report, indent=2) + "\n")
    receipt = run.directory / "submit-receipt.json"
    if receipt.is_file():
        (bundle / "submit-receipt.json").write_bytes(receipt.read_bytes())
    marker = bundle / FLEET_PENDING
    if not marker.is_file():
        return
    marker.replace(bundle / FLEET_UNRECORDABLE)
    print(
        f"No record can be made of this job ({reason}); it is no longer pending. Its report "
        f"is kept in {bundle}. Run the experiment again, or, if the report was collected "
        f"incompletely, rename {FLEET_UNRECORDABLE} back to {FLEET_PENDING} and --attach.",
        file=sys.stderr,
    )


def _finalize_if_recorded(tb, bundle: Path, record_id: str) -> None:
    """Clear INCOMPLETE after publication, then retire the pending job last.

    A run can leave without a record while still returning a non-``None``
    code (a refused fleet submit, the job-ceiling refusal, a ``FleetError``
    while recording). Those bundles are diagnostics, not evidence, so the
    marker stays (``report.reserve_record_id`` documents the contract).
    """
    if (tb.experiment_dir / RECORDS_DIR / f"{record_id}.md").is_file():
        finalize_bundle(bundle)
        (bundle / FLEET_PENDING).unlink(missing_ok=True)
    else:
        mark_incomplete(bundle, "run ended without writing a record (see stderr of that run)")


def cmd_run(args: argparse.Namespace) -> int:
    # Keep a fleet reservation locked through every return, including marker cleanup.
    try:
        with ExitStack() as ownership:
            return _run(args, ownership)
    except _CollectorBusy as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _run(args: argparse.Namespace, ownership: ExitStack) -> int:
    try:
        tb = load(args.experiment)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.record_id is not None and not args.attach:
        print("error: --record-id requires --attach", file=sys.stderr)
        return 2
    pending = None
    if args.attach:
        if args.no_write or args.sabotage:
            print("error: --attach writes a record and cannot be used with --no-write or --sabotage",
                  file=sys.stderr)
            return 2
        if args.backend == "local":
            print("error: --attach requires a KLT fleet job", file=sys.stderr)
            return 2
        args.backend = "klt"
        try:
            bundle = _pending_bundle(tb, args.record_id)
            if bundle is None:
                raise ValueError(f"no pending fleet bundle for {args.record_id or tb.experiment_dir}")
            ownership.enter_context(_collector_lock(bundle))
            # A collector may have finished between discovery and lock acquisition.
            pending = _read_pending(bundle)
            bind_frozen_inputs(tb, bundle / FROZEN_DIRNAME)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    corners = _select_corners(args, tb)
    if corners is None:
        return 2

    pdk = _resolve_pdk()
    if pdk is None:
        return 1

    pre = _toolchain_preflight(pdk, args.allow_toolchain_drift)
    if isinstance(pre, int):
        return pre
    ngspice, tc_summary = pre

    seeded_campaign = tb.evidence.monte_carlo is not None
    if args.sabotage and (seeded_campaign or args.backend == "klt"):
        print("error: --sabotage runs the local runner on an unseeded grid (use --backend local "
              "on a developer box)", file=sys.stderr)
        return 2

    if args.sabotage:
        corners = sabotage(corners, tb.model_families)
        args.no_write = True  # a sabotaged run must never enter the evidence tree

    temperatures = _select_temperatures(args, tb)
    if temperatures is None:
        return 2
    supplies = _select_supplies(args, tb)
    if supplies is None:
        return 2
    points = build_grid(corners, temperatures, supplies)
    if args.point:
        points = _narrow_to_point(args, corners, points)
        if points is None:
            return 2
    backend = _resolve_backend(args, len(points))
    if backend is None:
        return 2
    if args.unit_timeout is None:
        args.unit_timeout = fleet_mod.DEFAULT_TIMEOUT_S if backend == "klt" else LOCAL_TIMEOUT_S
    if backend == "local" and seeded_campaign:
        print("error: a seeded campaign (evidence.monte_carlo) needs --backend klt: its seed "
              "is applied by the deck wrapper sim/harness/fleet.py writes", file=sys.stderr)
        return 2
    units = None
    if backend == "klt":
        if not _mc_overrides(args, tb):
            return 2
        try:
            units = _fleet_units(
                tb, pdk, points, samples=args.mc_samples, controls=args.mc_controls
            )
        except fleet_mod.FleetError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if units is None:
            return 2
        points = [u.point for u in units]
    try:  # before any record/bundle is reserved or worker launched
        check_unique_artifact_ids(points)
    except DuplicateArtifactError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not args.no_write and not subset_reason_ok(tb, points, getattr(args, "subset_reason", "")):
        return 2
    args.supersedes = (args.supersedes or "").strip()
    if not args.no_write and not _supersedes_ok(tb, args.supersedes):
        return 2

    git = git_provenance(SIM_DIR.parent)
    if pending is None:
        started = _dt.datetime.now(_dt.timezone.utc)
        # Allocate scratch before reserving a record so a failed allocation
        # leaves no evidence bundle.
        workdir = allocate_workspace(
            args.workdir or tb.experiment_dir / "_build",
            "sabotage" if args.sabotage else "nowrite" if args.no_write else "run",
        )
        if workdir is None:
            return 1
        if args.no_write:
            # Disposable run: decks, logs and the frozen inputs stay in the
            # workspace, nothing is reserved or recorded.
            if not _freeze_inputs(tb, workdir / FROZEN_DIRNAME):
                return 1
            return _simulate_and_record(
                args, tb, pdk, points, workdir, None,
                started, git, ngspice, tc_summary, record_id=None, units=units,
            )

        # Recorded run: reserve the record id -- and with it the evidence bundle
        # corners/<record-id>/ -- *before* simulating, so every raw log and deck
        # lands in a directory this run alone owns and no later run overwrites.
        try:
            _, bundle = reserve_record_id(SIM_DIR.parent, tb.experiment_dir, started, git)
        except OSError as exc:
            print(f"error: could not reserve an evidence bundle: {exc}", file=sys.stderr)
            return 1
        if units is not None:
            ownership.enter_context(_collector_lock(bundle))
    else:
        workdir = None
        started = _dt.datetime.fromisoformat(
            json.loads((bundle / "started.json").read_bytes())["started_utc"]
        )

    record_id = bundle.name
    try:
        if pending is None:
            # Freeze before any point launches: every deck includes this copy,
            # and the bundle keeps the exact inputs beside the evidence.
            if not _freeze_inputs(tb, bundle / FROZEN_DIRNAME):
                mark_incomplete(bundle, "could not freeze testbench inputs")
                return 1
            (bundle / "started.json").write_text(
                json.dumps({"started_utc": started.isoformat(), "record_id": record_id}) + "\n"
            )
        rc = _simulate_and_record(
            args, tb, pdk, points, workdir, bundle, started, git, ngspice, tc_summary,
            record_id=record_id, units=units, pending=pending,
        )
    except BaseException as exc:
        # Interrupted or crashed: keep the diagnostics, say plainly that this
        # bundle has no finished record, and let the exception propagate.
        mark_incomplete(bundle, f"run aborted: {type(exc).__name__}: {exc}")
        raise
    if rc is None:
        mark_incomplete(bundle, "record could not be written (see stderr of that run)")
        return 1
    if rc == 2 and (bundle / FLEET_PENDING).is_file():
        # A fleet job still pending: the bundle stays reserved and marked, so
        # --attach can finish it. Not a failed run and not evidence yet.
        return 2
    _finalize_if_recorded(tb, bundle, record_id)
    return rc


def _simulate_and_record(
    args, tb, pdk, points, workdir, log_dir, started, git, ngspice, tc_summary, record_id,
    units=None, pending=None,
) -> int | None:
    """Run the grid and, for a recorded run (``record_id`` set), write its
    snapshot and record. Returns the exit code, or ``None`` if a reserved
    record could not be written."""
    if units is not None:
        return _fleet_and_record(
            args, tb, pdk, units, log_dir, started, git, tc_summary, record_id, workdir=workdir,
            pending=pending,
        )
    results = run_grid(
        tb, pdk, points, workdir, jobs=args.jobs, log_dir=log_dir, num_threads=args.num_threads,
        timeout_s=args.unit_timeout,
    )

    if record_id is None:
        status = check_run_results(tb, points, results)
        print("--no-write (or --sabotage): nothing recorded")
        print(f"decks and logs: {workdir}")
        return status

    wall_seconds = (_dt.datetime.now(_dt.timezone.utc) - started).total_seconds()
    statistical_convention = (
        str(tb.evidence.monte_carlo["convention"]) if tb.evidence.monte_carlo is not None else ""
    )
    record = build_record(
        tb, pdk, points, results, ngspice, SIM_DIR.parent, record_id,
        started.isoformat(), wall_seconds, claim=args.claim or tb.claim,
        supersedes=args.supersedes or "", subset_reason=getattr(args, "subset_reason", ""),
        statistical_convention=statistical_convention,
        git=git, toolchain=tc_summary, evidence_dir=log_dir,
        extensions=replace(tb.evidence, extra={**tb.evidence.extra, "Execution": "local ngspice"}),
    )
    # The record already carries the run's one analysis (build_record ran
    # it); print its failures and reconciliation so the terminal output,
    # exit status and saved evidence cannot disagree.
    _print_diagnostics(
        record["grid"]["points_ok"], len(results),
        record["checks"]["failures"], record["reconciliation"],
    )
    try:
        write_netlist_snapshot(tb, tb.experiment_dir, record_id)
        path = write_record(record, tb.experiment_dir)
    except RecordExists as exc:
        print(f"error: {exc}", file=sys.stderr)
        return None
    print(f"wrote {path}")
    print(f"raw logs and decks: {log_dir}")
    # The exit status is the record's verdict, so the two cannot disagree.
    return 0 if record["status"] in PASSING_STATUSES else 1


#: Record verdicts a recorded `run` exits 0 for (``error`` / ``fail`` exit 1).
PASSING_STATUSES = frozenset({"pass", "characterized"})


def check_run_results(tb, points, results) -> int:
    """Print the record builder's point and limit diagnostics for a disposable run."""
    analysis = analyze_results(tb, points, results)
    n_ok = analysis["n_ok"]
    failures = analysis["failures"]
    reconciliation = analysis["reconciliation"]
    _print_diagnostics(n_ok, len(results), failures, reconciliation)
    passed = reconciliation["complete"] and n_ok == len(results) and not failures
    return 0 if passed else 1


def _print_diagnostics(n_ok: int, n_results: int, failures, reconciliation: dict) -> None:
    """A run's terminal diagnostics, printed from one shared analysis: a
    disposable run from its own report.analyze_results call, a recorded run
    from the record that analysis already produced."""
    print(f"{n_ok}/{n_results} points ok")
    for failure in failures:
        print(f"FAIL: {describe_failure(failure)}", file=sys.stderr)
    _print_reconciliation(reconciliation)


def _print_reconciliation(reconciliation: dict) -> None:
    """Explain, on stderr, why a result set does not match its grid."""
    if reconciliation["complete"]:
        return
    print(f"ERROR: results do not reconcile with the requested grid "
          f"({reconciliation['results']} result(s) for "
          f"{reconciliation['requested']} requested point(s))", file=sys.stderr)
    for problem in reconciliation["problems"]:
        print(f"  - {problem}", file=sys.stderr)
    for kind in ("missing", "duplicate", "unexpected"):
        samples = reconciliation.get(f"{kind}_samples") or []
        if samples:
            shown = ", ".join(
                f"{s['corner']}/{s['temp_c']:g}C/{s['vdd']:g}V" for s in samples)
            more = reconciliation[kind] - len(samples)
            print(f"    {kind}: {shown}" + (f" (+{more} more)" if more > 0 else ""),
                  file=sys.stderr)


def _grid_incomplete(results, points, measure_names) -> str | None:
    """Why a selftest grid cannot support a sensitivity verdict, or None.

    A grid is usable only if it returned one result per requested point and
    every result is status ``ok`` with no ``missing`` and every requested
    measurement present (``axis_sensitivity`` silently drops anything else).
    """
    # Identity, not count: a duplicate replacing a missing point preserves
    # the length, so reconcile by PVT identity exactly as `run` does.
    reconciliation = reconcile_results(points, results)
    if not reconciliation["complete"]:
        return "; ".join(reconciliation["problems"])
    bad = [r for r in results if r.status != "ok"]
    if bad:
        return f"{len(bad)}/{len(results)} points did not succeed (status {bad[0].status})"
    for r in results:
        absent = sorted({*r.missing, *(n for n in measure_names if n not in r.measurements)})
        if absent:
            return f"point is missing measurements: {', '.join(absent)}"
    return None


def cmd_selftest(args: argparse.Namespace) -> int:
    """Negative-control self-test: sabotaged corners must fail sensitivity."""
    try:
        tb = load(args.experiment)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Same selection contract as `run`: --corners, else the manifest, else
    # the generic default -- so the negative control exercises the corners
    # the testbench actually records evidence with.
    normal = _select_corners(args, tb)
    if normal is None:
        return 2
    if len({corner.sections for corner in normal}) < 2:
        names = ", ".join(corner.name for corner in normal)
        print(f"error: selftest needs at least two corners with different model sections "
              f"to show corner switching takes effect; selection resolves to: {names}",
              file=sys.stderr)
        return 2

    pdk = _resolve_pdk()
    if pdk is None:
        return 1

    # Same pin preflight as `run`, before any workspace or grid launch.
    pre = _toolchain_preflight(pdk, args.allow_toolchain_drift, warn_on_override=True)
    if isinstance(pre, int):
        return pre

    sabotaged = sabotage(normal, tb.model_families)
    temperatures = tb.temperatures_c
    supplies = supply_points(tb.nominal_supply_v, tb.supply_tolerance)

    normal_points = build_grid(normal, temperatures, supplies)
    sabotaged_points = build_grid(sabotaged, temperatures, supplies)

    # One exclusive workspace per invocation, with the two grids as children,
    # so concurrent selftests never share a deck.
    workdir = allocate_workspace(args.workdir or tb.experiment_dir / "_selftest", "selftest")
    if workdir is None:
        return 1
    if not _freeze_inputs(tb, workdir / FROZEN_DIRNAME):
        return 1
    normal_results = run_grid(tb, pdk, normal_points, workdir / "normal", jobs=args.jobs)
    sabotaged_results = run_grid(tb, pdk, sabotaged_points, workdir / "sabotaged", jobs=args.jobs)

    measure_names = list(tb.measure)
    # Simulator failure is not a collapsed sensitivity: both grids must be
    # complete and successful before process movement is judged. Scratch
    # dirs are kept for diagnosis.
    for label, results, points in (
        ("normal", normal_results, normal_points),
        ("sabotaged", sabotaged_results, sabotaged_points),
    ):
        problem = _grid_incomplete(results, points, measure_names)
        if problem:
            print(f"FAIL: {label} grid incomplete or failed — {problem}; "
                  f"diagnostics kept in {workdir}", file=sys.stderr)
            return 1
    normal_sensitivity = axis_sensitivity(normal_results, measure_names)
    sabotaged_sensitivity = axis_sensitivity(sabotaged_results, measure_names)

    process_moved_normally = any(
        (normal_sensitivity.get(name) or {}).get("process", {}).get("max_pct") not in (None, 0)
        for name in measure_names
    )
    process_moved_sabotaged = any(
        (sabotaged_sensitivity.get(name) or {}).get("process", {}).get("max_pct") not in (None, 0)
        for name in measure_names
    )

    # Sabotage keeps corner names, so a verifiable process comparison still
    # shows >= 2 levels; a measure with a zero mean has no defined spread, so
    # at least one measure must yield a measured (possibly zero) spread.
    sab_process = [(sabotaged_sensitivity.get(n) or {}).get("process", {}) for n in measure_names]
    if any(p.get("levels", 0) < 2 for p in sab_process) or all(
        p.get("max_pct") is None for p in sab_process
    ):
        print("FAIL: sabotaged grid has no measurable process comparison "
              "(fewer than two process levels or no defined spread)", file=sys.stderr)
        return 1
    if not process_moved_normally:
        print("FAIL: process corner had no measurable effect even without sabotage — "
              "the corner sweep may not be taking effect at all", file=sys.stderr)
        return 1
    if process_moved_sabotaged:
        print("FAIL: sabotaged run still shows process-corner sensitivity — corner "
              "switching is not taking effect (every corner simulated as typical)",
              file=sys.stderr)
        return 1
    print("ok: corner switching demonstrably changes the simulated result")
    return 0


def _int_at_least(minimum: int):
    """argparse type: an integer >= minimum, else a usage error (exit 2)."""
    def parse(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"invalid integer value: {text!r}") from None
        if value < minimum:
            raise argparse.ArgumentTypeError(f"must be >= {minimum} (got {value})")
        return value
    return parse


def _float_positive(text: str) -> float:
    """argparse type: a finite number > 0, else a usage error (exit 2)."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid number: {text!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"must be > 0 (got {text!r})")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sim-harness", description=__doc__)
    parser.add_argument("--version", action="version", version=f"sim-harness-core {HARNESS_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="list experiments with a testbench")
    p_list.set_defaults(func=cmd_list)

    p_run = sub.add_parser("run", help="run a testbench's PVT grid")
    p_run.add_argument("experiment", help="sim/<experiment-slug>/ (or its testbench/ dir)")
    p_run.add_argument("--corners", default=None,
                       help="comma-separated corner or corner-set names; overrides the "
                            "manifest's 'corners' (default: the manifest's selection)")
    p_run.add_argument("--temps", default=None,
                       help="comma-separated subset of the manifest's temperatures_c: a slice "
                            "of a grid too long for one fleet job. A recorded slice needs "
                            "--subset-reason")
    p_run.add_argument("--supplies", default=None,
                       help="comma-separated subset of the testbench's supply points, in "
                            "volts; a slice, under the same rules as --temps")
    p_run.add_argument("--jobs", type=_int_at_least(1), default=1)
    p_run.add_argument("--num-threads", type=_int_at_least(0), default=0)
    p_run.add_argument("--workdir", default="",
                       help="parent directory for this run's own scratch workspace "
                            "(default: sim/<slug>/_build/)")
    p_run.add_argument("--claim", default="")
    p_run.add_argument("--supersedes", default="")
    p_run.add_argument("--subset-reason", default="",
                       help="why this recorded run covers only part of the mandated PVT "
                            "matrix; required (nonblank) for a recorded subset, recorded "
                            "verbatim beside the subset warning; not needed for a "
                            "full-matrix, --no-write or --sabotage run")
    p_run.add_argument("--no-write", action="store_true", help="simulate but write no record")
    p_run.add_argument("--sabotage", action="store_true",
                        help="force every corner to typical (implies --no-write)")
    p_run.add_argument("--allow-toolchain-drift", action="store_true")
    p_run.add_argument("--backend", choices=("auto", "local", "klt"), default="auto",
                       help="where the grid runs: auto follows $KLT_SIM_BACKEND (batch -> klt); "
                            "local is one ngspice -b per point (one point only on a batch host); "
                            "klt uses the batch fleet for recorded runs and multi-unit grids. "
                            "A single-unit --no-write probe runs locally through `klt sim`")
    p_run.add_argument("--unit-timeout", type=_float_positive,
                       help=f"per-point engine timeout in seconds (local default {LOCAL_TIMEOUT_S:g}, "
                            f"klt default {fleet_mod.DEFAULT_TIMEOUT_S:g}); the batch job "
                            "must stay under the fleet's whole-job ceiling "
                            "(unit-timeout x units + 120 s <= 3600 s, or --job-timeout)")
    p_run.add_argument("--job-timeout", type=_float_positive,
                       help="whole-job wall bound in seconds (batch.job_timeout_s, at most "
                            "3600), for a job whose units run concurrently and finish well "
                            "inside the serial bound; --attach needs the same value")
    p_run.add_argument("--fleet-wait-s", type=_float_positive, default=fleet_mod.DEFAULT_WAIT_S,
                       help="how long to poll a submitted batch job before giving up with "
                            "nothing recorded (finish it later with --attach)")
    p_run.add_argument("--attach", action="store_true",
                       help="finish a recorded --backend klt run whose batch job was still "
                            "pending: collect it into its reserved bundle and write the record")
    p_run.add_argument("--record-id", help="with --attach, select this pending record ID "
                                           "(required if more than one bundle is pending)")
    p_run.add_argument("--point", default="", metavar="CORNER,TEMP_C,VDD",
                       help="narrow the grid to one PVT point (e.g. tt,27,3.3): the single-unit "
                            "debug probe that may run on the local ngspice; --no-write only")
    p_run.add_argument("--mc-samples", type=_int_at_least(0), default=None,
                       help="probe override: run this many seeded samples per grid point "
                            "instead of evidence.monte_carlo.n; --no-write only")
    p_run.add_argument("--mc-controls", type=_int_at_least(0), default=None,
                       help="probe override: mismatch-off control samples per grid point "
                            "instead of evidence.monte_carlo.controls; --no-write only")
    p_run.set_defaults(func=cmd_run)

    p_selftest = sub.add_parser("selftest", help="negative-control corner-switching self-test")
    p_selftest.add_argument("experiment")
    p_selftest.add_argument("--corners", default=None,
                            help="comma-separated corner or corner-set names; overrides the "
                                 "manifest's 'corners' (default: the manifest's selection)")
    p_selftest.add_argument("--jobs", type=_int_at_least(1), default=1)
    p_selftest.add_argument("--workdir", default="",
                            help="parent directory for this selftest's own scratch "
                                 "workspace (default: sim/<slug>/_selftest/)")
    p_selftest.add_argument("--allow-toolchain-drift", action="store_true",
                            help="proceed despite toolchain drift (printed as a warning; "
                                 "malformed pins still fail)")
    p_selftest.set_defaults(func=cmd_selftest)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
