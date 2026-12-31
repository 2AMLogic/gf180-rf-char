"""``klt sim`` transport for a harness grid: the batch-fleet backend.

GENERIC CORE mechanics reused, nothing re-derived: the deck is still
``runner.compose_deck``'s (models, corner ``.lib`` sections, ``.temp``, the
``.control`` measurement block), measurements are still parsed by
``runner.parse_measurements``, the first fatal diagnostic is still found by
``runner.first_fatal_diagnostic``, a point is still ok exactly on the
conditions ``runner.run_point`` applies (complete measurements, exit 0, no
fatal diagnostic, finite values), and the record is still ``report.build_record``'s.
This module only moves the decks: ``runner.run_grid`` launches one local
``ngspice -b`` per point, which the shared dispatch workers forbid, so a
multi-point grid goes to the Spot batch fleet as one ``klt sim`` *deck-list*
request (``--wait-for-capacity 600``) and every returned unit comes back as a
harness :class:`runner.PointResult`.

gf180-rf-char addition (issue #8): the shared path every family bench under
``sim/benches/`` uses instead of a private transport.

- :func:`portable_deck` makes a composed deck host-independent. ``klt sim``
  ships a deck byte-for-byte and refuses to stage an absolute path under the
  submitting host's PDK root, so every PDK reference becomes
  ``$PDK_ROOT/<variant>/...`` (expanded on the executing host) and the netlist
  fragment is inlined where its ``.include`` stood.
- :func:`seeded` turns one deck into a *seeded* unit. The GF180MCU models draw
  local mismatch when a circuit is elaborated, so the seed must be set before
  the devices are read: the wrapper's control block runs ``setseed`` and then
  ``source`` on the circuit file (the sibling precedent is ``gf180-cryo-char``
  ``sim/switch-loading/measure_mismatch.py``). A seeded campaign is therefore a
  grid of points whose corner name carries the sample (``tt_mc1001``), which
  keeps the harness's one-result-per-point reconciliation exact.
- :func:`record` builds the same append-only record a local run would, with
  the fleet identity (batch job ids, worker PDK stamp, engine version) under
  ``evidence.fleet`` -- the ``fleet_measurements`` block of a cryo-char
  ``measurements.manifest.json`` -- and refuses to record a run whose worker
  PDK stamp is not the pinned revision.
- :func:`reattach` finishes a pending job from inputs that reproduce its
  submission. The request names decks and staged inputs by path only, so the
  pending marker keeps :func:`input_digests` of what ``klt sim`` shipped; a
  recomposition that differs from it is refused before the fleet is asked,
  and a report whose per-unit ``deck_sha256`` names another deck is refused
  before anything is recorded (:func:`check_report`).

Nothing here grades an electrical result.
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
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import report as report_mod
from . import runner
from .corners import Corner, PvtPoint
from .pdk import Pdk
from .testbench import Testbench

KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))

#: The fleet is vCPU-budgeted; a burst gets ``batch_no_capacity``. Every batch
#: submit waits with backoff instead of failing (host rule, 2am#6872).
CAPACITY_WAIT_S = 600

#: Worker pool each batch job runs its units on. A unit is a short ngspice
#: run; the fleet instance is shared, so this stays modest.
MAX_WORKERS = 4

#: Default per-unit engine timeout (seconds).
DEFAULT_TIMEOUT_S = 120.0

#: How long :func:`wait_for_job` polls before handing the caller the last
#: observed state.
DEFAULT_WAIT_S = 1800.0

_ACCEPTED = ("valid", "pass", "submitted", "pending")

#: ``klt sim``'s exit code for a deck-list report with a unit that did not pass.
_EXIT_UNIT_ERRORED = 4

_SEED_RE = re.compile(r"^(?P<base>.+)_mc(?P<seed>\d+)$")


class FleetError(RuntimeError):
    """``klt sim`` refused or failed a request, or its report cannot be
    recorded; nothing was recorded."""


class ProvenanceMissing(FleetError):
    """A collected report lacks the worker identity a record needs. The job
    is over and its report will not grow one, so no record can come of it."""


@dataclass
class Unit:
    """One ``klt sim`` deck-list entry: a PVT point and its complete deck."""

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
    """A prepared (and, once collected, finished) ``klt sim`` deck-list request."""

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


# ---------------------------------------------------------------------------
# Decks
# ---------------------------------------------------------------------------
def portable_deck(
    tb: Testbench,
    pdk: Pdk,
    point: PvtPoint,
    *,
    extra_subckts: runner.ExtraSubckts | None = None,
) -> str:
    """``runner.compose_deck``'s deck, made self-contained and host-independent."""
    deck = runner.compose_deck(
        tb, pdk, point, num_threads=1, extra_subckts=extra_subckts
    )
    host = f'"{pdk.path}/'
    prefix = f'"$PDK_ROOT/{pdk.variant}/'
    if host not in deck:
        raise FleetError(
            "composed deck does not reference the PDK under its resolved path"
        )
    deck = deck.replace(host, prefix)
    include = f'.include "{runner.absolute_path(tb.include_path)}"'
    if include not in deck:
        raise FleetError("composed deck does not include the netlist fragment")
    fragment = tb.captured_netlist().decode("utf-8").rstrip("\n")
    return deck.replace(include, fragment)


def sample_point(
    base: PvtPoint, index: int, seed: int, *, control: bool = False
) -> PvtPoint:
    """The ``index``-th seeded sample (or mismatch-off control) of ``base``.

    The sample keeps ``base``'s PVT identity and model sections; only the
    corner name changes, to ``<base>_mc<seed>``, so one result per point still
    reconciles. A control is marked in the corner description; its deck must
    be produced with :func:`patch_param` so the description tells the truth.
    """
    if index < 0 or seed < 1:
        raise FleetError(
            f"sample index {index} / seed {seed}: index >= 0 and seed >= 1 required"
        )
    if _SEED_RE.match(base.corner.name):
        raise FleetError(
            f"{base.corner_id}: already a seeded sample of {base.corner.name}"
        )
    corner = Corner(
        name=f"{base.corner.name}_mc{seed}",
        sections=base.corner.sections,
        description=(
            f"{base.corner.name}, seed {seed}, "
            + ("mismatch off (control)" if control else "local mismatch on")
        ),
    )
    return PvtPoint(corner, base.temp_c, base.vdd, index)


def seeded(point: PvtPoint, deck: str, seed: int) -> Unit:
    """Split a complete deck into a control-only wrapper and a staged circuit.

    The corner name must end in ``_mc<seed>`` (build it with
    :func:`sample_point`): the staged circuit is named after the unit, since
    every unit of a seeded campaign stages the same *kind* of file and a shared
    name would ship one circuit for all of them. Everything the composed deck
    runs after ``.control`` -- analyses and measurements -- is kept verbatim
    after the ``setseed`` / ``source`` pair.
    """
    match = _SEED_RE.match(point.corner.name)
    if not match or int(match.group("seed")) != seed:
        raise FleetError(
            f"seeded unit {point.corner_id}: corner name {point.corner.name!r} does not end in "
            f"_mc{seed} (build it with fleet.sample_point)"
        )
    return seeded_unit(point, deck, seed, emitter="sim/harness/fleet.py")


def seeded_unit(point: PvtPoint, deck: str, seed: int, *, emitter: str) -> Unit:
    """The one seeded-deck constructor, with no corner-name policy of its own.

    The staged circuit is named after the unit ID, so ``point``'s ID must be
    unique across the campaign. ``emitter`` is written into the wrapper's first
    comment line. It is part of the submitted bytes that pending and accepted
    jobs are verified against, so changing a caller's value invalidates them.
    Callers that want the ``_mc<seed>`` naming check use :func:`seeded`.
    """
    marker = "\n.control\n"
    if marker not in deck or "\n.endc" not in deck:
        raise FleetError("composed deck has no control block to seed")
    circuit, control = deck.split(marker, 1)
    control, _ = control.split("\n.endc", 1)
    name = f"{point.corner_id}.dut.cir"
    wrapper = (
        f"* seeded wrapper ({emitter}), seed {seed}\n"
        "* the circuit is sourced after setseed, so model mismatch follows this seed\n"
        "\n.control\n"
        f"setseed {seed}\n"
        f"source {name}\n"
        f"{control}\n"
        ".endc\n"
        ".end\n"
    )
    return Unit(
        point, wrapper, {name: (circuit.rstrip("\n") + "\n.end\n").encode("utf-8")}
    )


def patch_param(deck: str, old: str, new: str) -> str:
    """Replace exactly one ``.param`` assignment in a deck, or refuse.

    Used for a seeded campaign's mismatch-off control units: the manifest's
    ``params`` turn local mismatch on for every point, and a control unit is
    the same deck with that one assignment turned off.
    """
    if deck.count(old) != 1:
        raise FleetError(
            f"expected exactly one {old!r} in the composed deck, found {deck.count(old)}"
        )
    return deck.replace(old, new)


def base_corner_name(name: str) -> str:
    """``tt_mc1001`` -> ``tt``; a name without a sample suffix is returned as is."""
    match = _SEED_RE.match(name)
    return match.group("base") if match else name


#: GF180MCU's local-mismatch switch as ``runner.compose_deck`` emits it from a
#: manifest's ``params`` (``design.ngspice`` sets both switches to 0 first; the
#: later assignment wins).
MISMATCH_ON = ".param sw_stat_mismatch=1"
MISMATCH_OFF = ".param sw_stat_mismatch=0"


def statistical_switches(tb: Testbench) -> dict[str, str]:
    """The GF180MCU statistical switches a testbench's deck ends up with.

    ``runner.compose_deck`` emits a manifest's ``params`` *before* it includes
    ``design.ngspice``, whose own ``sw_stat_global=0`` / ``sw_stat_mismatch=0``
    would win; so a bench that wants mismatch on assigns the switches again at
    the top level of its netlist fragment, which the deck includes last. The
    last top-level assignment in the fragment wins; a switch the fragment
    never names keeps the PDK default (0).
    """
    values = {"sw_stat_global": "0", "sw_stat_mismatch": "0"}
    text = tb.captured_netlist().decode("utf-8")
    depth = 0
    for raw in text.splitlines():
        line = raw.strip()
        word = line.split()[0].lower() if line else ""
        if word.startswith(".subckt") or word.startswith(".macro"):
            depth += 1
        elif word.startswith(".ends") or word.startswith(".eom"):
            depth = max(0, depth - 1)
        if depth or not word.startswith(".param"):
            continue
        for name in values:
            match = re.search(rf"(?<![\w.]){name}\s*=\s*([^\s;]+)", line, re.IGNORECASE)
            if match:
                values[name] = match.group(1).strip().strip("'\"")
    return values


def check_monte_carlo_params(tb: Testbench) -> str | None:
    """Is the manifest's declared ``monte_carlo.vary`` what its deck does?

    Returns a one-line problem, or None. GF180MCU draws local mismatch only
    with ``sw_stat_mismatch=1`` and global variation only with
    ``sw_stat_global=1``, so a campaign that says it varies ``mismatch`` must
    end up with ``sw_stat_mismatch=1`` and ``sw_stat_global=0`` in its deck
    (and likewise for ``process`` and ``both``); otherwise the seeds would
    vary nothing, or vary something the record does not say.
    """
    monte_carlo = tb.evidence.monte_carlo
    if monte_carlo is None:
        return None
    vary = monte_carlo["vary"]
    switches = statistical_switches(tb)
    want = {
        "mismatch": {"sw_stat_global": "0", "sw_stat_mismatch": "1"},
        "process": {"sw_stat_global": "1", "sw_stat_mismatch": "0"},
        "both": {"sw_stat_global": "1", "sw_stat_mismatch": "1"},
    }[vary]
    if switches != want:
        return (
            f"{tb.name}: evidence.monte_carlo.vary is {vary!r} but the deck ends up with "
            f"sw_stat_global={switches['sw_stat_global']}, "
            f"sw_stat_mismatch={switches['sw_stat_mismatch']}; varying {vary} needs "
            f"sw_stat_global={want['sw_stat_global']}, "
            f"sw_stat_mismatch={want['sw_stat_mismatch']}"
        )
    return None


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------
def request_sha256(run: Run) -> str:
    """SHA-256 of the request file on disk (what a pending job was submitted from).

    The request names decks and staged inputs by path only, so two requests
    that differ only in those files' bytes digest the same: what a job was
    shipped is bound by :func:`input_digests`, never by this.
    """
    return hashlib.sha256(run.request.read_bytes()).hexdigest()


def request_document(
    units: list[Unit],
    *,
    pdk: Pdk,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_workers: int = MAX_WORKERS,
    job_timeout_s: float | None = None,
) -> dict:
    """The ``klt sim`` deck-list request of ``units``, before it is written.

    ``job_timeout_s`` states the whole job's wall bound (``batch.job_timeout_s``)
    where the serial bound, units times ``timeout_s``, overstates a job whose
    units run ``max_workers`` at a time.
    """
    entries = []
    for unit in units:
        entry: dict = {"id": unit.id, "deck": f"decks/{unit.id}.spice"}
        if unit.inputs:
            entry["inputs"] = [f"decks/{name}" for name in unit.inputs]
        if unit.timeout_s is not None:
            entry["timeout_s"] = unit.timeout_s
        entries.append(entry)
    batch: dict = {"capacity_wait_s": CAPACITY_WAIT_S}
    if job_timeout_s is not None:
        batch["job_timeout_s"] = job_timeout_s
    return {
        "engine": "ngspice",
        "backend": "batch",
        "models": {"pdk": pdk.variant},
        "decks": entries,
        "options": {"timeout_s": timeout_s, "max_workers": max_workers},
        "batch": batch,
    }


def request_bytes(request: dict) -> bytes:
    """A request document exactly as ``write_run`` writes it to disk."""
    return (json.dumps(request, indent=2) + "\n").encode("utf-8")


def document_sha256(request: dict) -> str:
    """:func:`request_sha256` of a run written from ``request``."""
    return hashlib.sha256(request_bytes(request)).hexdigest()


def _open(directory: Path, units: list[Unit]) -> Run:
    directory = Path(directory).resolve()
    return Run(
        request=directory / "request.json",
        outdir=directory / "klt-sim",
        report_path=directory / "report.json",
        units=units,
    )


def _write_decks(directory: Path, units: list[Unit], *, overwrite: bool) -> None:
    """Write the decks and staged inputs under ``directory/decks/``; with
    ``overwrite`` False only the missing ones, so a pending run's own copies
    are left as its submission wrote them."""
    decks_dir = directory / "decks"
    decks_dir.mkdir(parents=True, exist_ok=True)
    staged: dict[str, bytes] = {}
    ids: set[str] = set()

    def put(name: str, data: bytes) -> None:
        if overwrite or not (decks_dir / name).is_file():
            (decks_dir / name).write_bytes(data)

    for unit in units:
        if unit.id in ids:
            raise FleetError(f"two units share the id {unit.id}")
        if "/" in unit.id or unit.id.startswith("."):
            raise FleetError(f"unit id {unit.id!r} is not a single path segment")
        ids.add(unit.id)
        put(f"{unit.id}.spice", unit.deck.encode("utf-8"))
        for name, data in unit.inputs.items():
            if name in staged and staged[name] != data:
                raise FleetError(
                    f"units stage different bytes under the same name {name!r}; give each "
                    "unit's inputs unit-unique names (fleet.seeded does)"
                )
            staged[name] = data
    for name, data in staged.items():
        put(name, data)


def write_run(
    units: list[Unit],
    directory: Path,
    *,
    pdk: Pdk,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_workers: int = MAX_WORKERS,
    job_timeout_s: float | None = None,
) -> Run:
    """Write every deck (and its staged inputs) plus the ``klt sim`` request.

    ``--submit-only`` cannot split a deck list (``batch_decks_split_unsupported``),
    so the whole grid is one job and must fit the fleet's whole-job ceiling,
    which ``klt sim`` bounds conservatively as ``timeout_s * units + 120 s``.
    """
    directory = Path(directory).resolve()
    request = request_document(
        units, pdk=pdk, timeout_s=timeout_s, max_workers=max_workers,
        job_timeout_s=job_timeout_s,
    )
    _write_decks(directory, units, overwrite=True)
    (directory / "request.json").write_bytes(request_bytes(request))
    return _open(directory, units)


def read_run(
    directory: Path, units: list[Unit], *, binding: dict | None = None
) -> Run:
    """Re-open a prepared run directory after its report has been collected.

    The report must name the decks in ``units`` (:func:`check_report`), and
    ``units`` must be the submission's: held against ``binding``
    (:func:`input_digests` of it), or without one against the worker's digests
    alone (:func:`check_unbound`).
    """
    if binding is not None:
        check_inputs(units, binding)
    run = check_report(read_report(_open(directory, units)))
    if binding is None:
        check_unbound(run)
    return run


# ---------------------------------------------------------------------------
# Submitted inputs
# ---------------------------------------------------------------------------
def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_digest(path: Path) -> str | None:
    return _sha256(path.read_bytes()) if path.is_file() else None


def unit_digests(unit: Unit) -> dict:
    """``{"deck": <sha256>, "inputs": {<staged name>: <sha256>}}`` of a unit."""
    return {
        "deck": _sha256(unit.deck.encode("utf-8")),
        "inputs": {name: _sha256(data) for name, data in unit.inputs.items()},
    }


def input_digests(run: Run) -> dict[str, dict]:
    """What a prepared run ships, per unit, as :func:`unit_digests` of the
    files in its run directory -- the bytes ``klt sim`` stages. The pending
    marker keeps this, so a later reattachment can tell the submission from a
    recomposition (:func:`check_inputs`)."""
    request = json.loads(run.request.read_text())

    def file_digest(rel: str) -> str:
        return _sha256((run.directory / rel).read_bytes())

    digests: dict[str, dict] = {}
    for entry in request["decks"]:
        digests[entry["id"]] = {
            "deck": file_digest(entry["deck"]),
            "inputs": {
                Path(rel).name: file_digest(rel) for rel in entry.get("inputs", [])
            },
        }
    return digests


def check_inputs(units: list[Unit], binding: dict[str, dict]) -> None:
    """Refuse ``units`` that are not, byte for byte, what a pending job was
    submitted with (:class:`FleetError`; nothing is written).

    ``binding`` is :func:`input_digests` of the submission. The recomposed
    request can digest the same while a deck or a staged circuit under the
    same name has changed, so every unit's bytes are held against it.
    """
    for unit in units:
        bound = binding.get(unit.id)
        if not isinstance(bound, dict) or "deck" not in bound:
            raise FleetError(
                f"{unit.id}: the pending job's input binding does not name this unit"
            )
        have = unit_digests(unit)
        bound_inputs = bound.get("inputs") or {}
        if have["deck"] == bound["deck"] and have["inputs"] == bound_inputs:
            continue
        if have["deck"] != bound["deck"]:
            raise FleetError(
                f"{unit.id}: the composed deck is not the one the pending job was "
                f"submitted with (submitted {bound['deck'][:16]}..., recomposed "
                f"{have['deck'][:16]}...): the testbench, its netlist or the grid changed"
            )
        for name in sorted(set(have["inputs"]) | set(bound_inputs)):
            if have["inputs"].get(name) != bound_inputs.get(name):
                raise FleetError(
                    f"{unit.id}: the staged input {name} is not the one the pending job "
                    f"was submitted with (submitted {str(bound_inputs.get(name, 'none'))[:16]}..., "
                    f"recomposed {have['inputs'].get(name, 'none')[:16]}...)"
                )


# ---------------------------------------------------------------------------
# klt sim
# ---------------------------------------------------------------------------
def _klt(
    args: list[str],
    *,
    timeout: float | None = None,
    env: dict | None = None,
    deck_verdict: bool = False,
) -> dict:
    """One ``klt sim`` call's JSON envelope, or :class:`FleetError`.

    With ``deck_verdict`` a deck-list report that ``klt sim`` exits 4 on (a
    unit did not pass) is an outcome to grade, not a failed call. An error
    envelope (transport, fleet refusal) still raises, so it can be retried.
    """
    try:
        proc = subprocess.run(
            [KLT, "sim", *args, "--format", "json"],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except FileNotFoundError as exc:
        raise FleetError(f"klt not found at {KLT}") from exc
    text = proc.stdout.strip() or proc.stderr.strip()
    try:
        envelope = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FleetError(
            f"klt sim {' '.join(args)} exited {proc.returncode} without a JSON envelope:\n"
            f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}"
        ) from exc
    status = envelope.get("status")
    if (
        deck_verdict
        and proc.returncode == _EXIT_UNIT_ERRORED
        and "error" not in envelope
        and envelope.get("mode") == "decks"
    ):
        return envelope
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


def submit(run: Run, *, capacity_wait_s: int = CAPACITY_WAIT_S) -> dict:
    """Launch a prepared run on the batch fleet; returns the submit receipt.

    Collection is a separate step (:func:`attach`) so a caller can poll the
    job within its own time budget instead of holding one long-lived process.
    """
    receipt = _klt(
        [
            str(run.request),
            "--backend",
            "batch",
            "--wait-for-capacity",
            str(capacity_wait_s),
            "--submit-only",
        ]
    )
    (run.directory / "submit-receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n"
    )
    return receipt


def job_id_of(receipt: dict) -> str:
    """The batch job id of a submit receipt."""
    for source in (receipt, receipt.get("job") or {}):
        if isinstance(source, dict) and source.get("job_id"):
            return str(source["job_id"])
    raise FleetError(f"submit receipt carries no job_id: {json.dumps(receipt)[:500]}")


def job_status(run: Run, job_id: str) -> str:
    """One fleet status read for ``job_id`` (``pending``, ``running``, ``done``...)."""
    envelope = _klt([str(run.request), "--job-status", job_id])
    for source in (envelope, envelope.get("job") or {}, envelope.get("status") or {}):
        if isinstance(source, dict) and isinstance(source.get("state"), str):
            return source["state"]
    return "unknown"


def wait_for_job(
    run: Run, job_id: str, *, poll_s: float = 20.0, max_wait_s: float = DEFAULT_WAIT_S
) -> str:
    """Block-poll a submitted job until it leaves its pending/running states.

    Bounded by ``max_wait_s``: on expiry the last observed state is returned
    and the caller decides whether to poll again. Nothing is backgrounded.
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


def attach(run: Run, job_id: str, *, timeout: float | None = 3000.0) -> Run:
    """Collect a submitted job into ``run.outdir`` and read its report.

    The report must name every unit's deck (:func:`check_report`): a unit the
    fleet ran from another deck says nothing about this one.
    """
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
        timeout=timeout,
        deck_verdict=True,
    )
    return check_report(read_report(run))


def run_local(run: Run, pdk: Pdk, *, timeout: float = 900.0) -> Run:
    """Run a prepared request on the local ngspice (single-unit debug probes only).

    A local engine resolves ``$PDK_ROOT`` from its own environment, so the
    submitting host's install root is exported for the child process.
    """
    if len(run.units) != 1:
        raise FleetError(
            f"run_local is for a single-unit debug probe; this run has {len(run.units)} units "
            "(submit it to the batch fleet)"
        )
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
        timeout=timeout,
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


def check_report(run: Run) -> Run:
    """Refuse a collected report that does not tie every unit to the deck it
    was submitted with (:class:`FleetError`; the report is left on disk).

    The worker reports the SHA-256 of the deck it ran (``deck_sha256``). A
    unit the report names with another digest was not run as submitted, so
    its measurements are not evidence about that deck. A unit the report
    gives no digest for never reached the engine (a job that failed before
    the deck ran is reported with every unit errored) and :func:`results`
    grades it failed; it may not pass.
    """
    for unit in run.units:
        entry = run.unit_report(unit.id)
        ran = entry.get("deck_sha256")
        if ran is None:
            if entry.get("status") == "pass":
                raise FleetError(
                    f"{unit.id}: the klt sim report grades it pass without naming the deck "
                    "it ran; its result cannot be tied to the submitted deck"
                )
            continue
        submitted = _sha256(unit.deck.encode("utf-8"))
        if ran != submitted:
            raise FleetError(
                f"{unit.id}: the fleet ran deck {str(ran)[:16]}..., not the submitted "
                f"{submitted[:16]}...; its result is not evidence about the submitted deck"
            )
    return run


def check_unbound(run: Run) -> Run:
    """Refuse a collected run with no submission binding unless the worker's
    digests tie every file that would be archived to the job.

    They cover a unit's deck but never a staged input it ``source``s, and a
    unit the report gives no digest for is tied to nothing
    (:class:`FleetError`).
    """
    for unit in run.units:
        if unit.inputs:
            raise FleetError(
                f"{unit.id}: there is no input binding, so its staged inputs cannot be "
                "tied to the submission"
            )
        if run.unit_report(unit.id).get("deck_sha256") is None:
            raise FleetError(
                f"{unit.id}: there is no input binding and the klt sim report does not "
                "name the deck it ran, so it cannot be tied to the submission"
            )
    return run


def checked_request(
    units: list[Unit],
    pdk: Pdk,
    timeout_s: float,
    request_digest: str | None,
    binding: dict | None,
    job_timeout_s: float | None = None,
) -> dict:
    """Recompose the request and verify the inputs bound to the reservation."""
    request = request_document(
        units, pdk=pdk, timeout_s=timeout_s, job_timeout_s=job_timeout_s
    )
    recomposed = document_sha256(request)
    if request_digest is None or recomposed != request_digest:
        raise FleetError(
            "the recomposed request differs from the one the pending job was submitted "
            f"from ({request_digest} != {recomposed}): the testbench, its netlist or the "
            "grid changed"
        )
    if binding is not None:
        check_inputs(units, binding)
    elif any(unit.inputs for unit in units):
        raise FleetError(
            "the pending bundle predates the input binding, so its staged inputs cannot "
            "be tied to the submission"
        )
    return request


def reattach(
    directory: Path,
    units: list[Unit],
    *,
    job_id: str,
    request_digest: str | None,
    binding: dict | None,
    pdk: Pdk,
    timeout_s: float,
    job_timeout_s: float | None = None,
) -> Run:
    """Collect a pending job into its run directory, from inputs that
    reproduce the submission.

    ``units`` is the grid recomposed from the current checkout,
    ``request_digest`` the submitted request's :func:`request_sha256` and
    ``binding`` the :func:`input_digests` its marker kept (``None`` for a
    bundle marked before that existed). A recomposition that differs from
    the request, or from the binding, is refused before the fleet is asked;
    the collected report must then name the submitted decks
    (:func:`check_report`) -- every one of them when there is no binding
    (:func:`check_unbound`).

    The run directory is scratch that ``klt sim --attach`` stages from, and
    may have been deleted. Nothing already in it is overwritten before a
    check has passed, so a refused reattachment leaves whatever the
    submission left there for the next attempt. Without a binding the decks
    are tied to the submission by the worker's own digests alone; those
    cover a wrapper but never the circuit it ``source``s, so a unit with a
    staged input cannot be verified and is refused.
    """
    run = _open(directory, units)
    request = checked_request(
        units, pdk, timeout_s, request_digest, binding, job_timeout_s=job_timeout_s
    )
    verified = binding is not None
    _write_decks(run.directory, units, overwrite=verified)
    if request_digest != _file_digest(run.request):
        run.request.write_bytes(request_bytes(request))
    attach(run, job_id)
    if not verified:
        check_unbound(run)
        _write_decks(run.directory, units, overwrite=True)
    return run


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------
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


def results(
    run: Run,
    tb: Testbench,
    *,
    log_dir: Path | None = None,
    retain: Callable[[Unit], bool] | None = None,
) -> list[runner.PointResult]:
    """Turn every unit of a collected run into a harness :class:`runner.PointResult`.

    With ``log_dir`` (an evidence bundle) each unit's engine output is kept as
    ``<corner-id>.log`` and the exact deck the fleet ran as ``<corner-id>.spice``
    -- the two files ``runner.run_point`` retains for a local grid -- beside the
    unit's staged inputs; the result's ``deck`` / ``log`` name them relative to
    that directory. ``retain`` (default: every unit) selects which units get
    those files: a seeded campaign keeps one representative sample per base
    corner and every sample's values in ``samples.csv``, instead of hundreds
    of decks that differ in one line.
    """
    out: list[runner.PointResult] = []
    for unit in run.units:
        entry = run.unit_report(unit.id)
        text = unit_text(run, unit.id)
        kept = log_dir is not None and (retain is None or retain(unit))
        refs: dict = (
            {"deck": f"{unit.id}.spice", "log": f"{unit.id}.log"} if kept else {}
        )
        if kept:
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / f"{unit.id}.spice").write_text(unit.deck)
            (log_dir / f"{unit.id}.log").write_text(text)
            for name, data in unit.inputs.items():
                (log_dir / name).write_bytes(data)
            refs.update(
                deck_path=log_dir / f"{unit.id}.spice",
                log_path=log_dir / f"{unit.id}.log",
            )
        measurements = runner.parse_measurements(text)
        missing = [name for name in tb.measure if name not in measurements]
        first_error = runner.first_fatal_diagnostic(text)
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
            out.append(
                runner.PointResult(
                    status="failed", missing=missing, message=message, **common
                )
            )
        else:
            out.append(runner.PointResult(status="ok", **common))
    return out


def provenance(run: Run, pdk: Pdk, *, ngspice_min_major: int | None = None) -> dict:
    """The fleet identity of a collected run, for ``evidence.fleet``.

    Refuses a run that did not execute on the batch fleet, whose worker PDK
    stamp is not ``pdk.version`` (the pinned revision a record is taken
    against -- a different one is silently incomparable with every other
    record), or whose engine is below ``ngspice_min_major``.
    """
    if run.report is None:
        raise FleetError("run not collected yet (no klt sim report)")
    if run.report.get("backend") != "batch":
        raise FleetError(
            f"report backend is {run.report.get('backend')!r}, not 'batch': only a batch run "
            "carries the worker identity a recorded grid needs"
        )
    env = run.report.get("environment") or {}
    remote = env.get("remote") or []
    jobs = remote if isinstance(remote, list) else [remote]
    stamps: set[str] = set()
    runners: set[str] = set()
    job_ids: list[str] = []
    for job in jobs:
        if not isinstance(job, dict):
            continue
        if job.get("job_id"):
            job_ids.append(str(job["job_id"]))
        worker = (job.get("worker_environment") or {}).get("pdk") or {}
        if worker.get("stamp_text"):
            stamps.add(str(worker["stamp_text"]))
        if job.get("runner_klt_version"):
            runners.add(str(job["runner_klt_version"]))
    if not job_ids:
        raise ProvenanceMissing("report carries no batch job id")
    if not stamps:
        raise ProvenanceMissing("report carries no worker PDK stamp")
    if stamps != {pdk.version}:
        raise FleetError(
            f"worker PDK stamp(s) {sorted(stamps)} are not the pinned {pdk.version!r}; "
            "the record would not be comparable with the other records under sim/"
        )
    engine = str(env.get("engine_version") or "")
    if not engine:
        raise ProvenanceMissing("report carries no engine version")
    match = re.fullmatch(r"(\d+)(?:\.\d+)*", engine)
    if match is None:
        raise FleetError(f"report carries no engine version (got {engine!r})")
    if ngspice_min_major is not None and int(match.group(1)) < ngspice_min_major:
        raise FleetError(
            f"worker engine ngspice-{match.group(1)} is below the pinned floor "
            f"{ngspice_min_major}"
        )
    return {
        "job_ids": job_ids,
        "request_sha256": request_sha256(run),
        "worker_pdk_stamp": pdk.version,
        "engine_version": engine,
        "runner_klt_version": ", ".join(sorted(runners)) or "not reported",
    }


def sample_statistics(
    results_list: list[runner.PointResult], measurement: str
) -> dict[str, dict]:
    """Per base corner: mean, sample sigma and 3 sigma of a seeded measurement.

    Seeded samples (corner ``<base>_mc<seed>``) and mismatch-off controls
    (``control`` in the corner description) are reduced separately, in the
    order the base corners first appear. sigma is the sample standard
    deviation over the samples (n - 1); a control's spread is max - min over
    its samples, which is what a deterministic deck must collapse to.
    """
    groups: dict[str, dict[str, list[float]]] = {}
    for result in results_list:
        if result.status != "ok" or measurement not in result.measurements:
            continue
        corner = result.point.corner
        entry = groups.setdefault(
            base_corner_name(corner.name), {"samples": [], "controls": []}
        )
        key = "controls" if "control" in corner.description else "samples"
        entry[key].append(result.measurements[measurement])
    out: dict[str, dict] = {}
    for base, entry in groups.items():
        values = entry["samples"]
        controls = entry["controls"]
        if not values:
            continue
        mean = sum(values) / len(values)
        sigma = (
            math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))
            if len(values) > 1
            else 0.0
        )
        out[base] = {
            "n": len(values),
            "mean": mean,
            "sigma": sigma,
            "three_sigma": 3.0 * sigma,
            "min": min(values),
            "max": max(values),
            "control_n": len(controls),
            "control_mean": (sum(controls) / len(controls)) if controls else None,
            "control_spread": (max(controls) - min(controls)) if controls else None,
        }
    return out


# ---------------------------------------------------------------------------
# Record
# ---------------------------------------------------------------------------
def remote_elapsed_seconds(run: Run) -> float | None:
    """Read a single remote job's elapsed time from the collected report.

    Sharded reports supply per-job durations without an overall elapsed time.
    """
    remote = ((run.report or {}).get("environment") or {}).get("remote")
    if isinstance(remote, list) and len(remote) == 1:
        remote = remote[0]
    if not isinstance(remote, dict):
        return None
    elapsed = remote.get("elapsed_seconds")
    if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float, str)):
        return None
    try:
        elapsed = float(elapsed)
    except ValueError:
        return None
    return elapsed if math.isfinite(elapsed) and elapsed >= 0 else None


def record(
    run: Run,
    tb: Testbench,
    pdk: Pdk,
    *,
    repo_root: Path,
    record_id: str,
    bundle: Path,
    started: _dt.datetime,
    git: dict | None = None,
    claim: str = "",
    supersedes: str = "",
    subset_reason: str = "",
    statistical_convention: str = "",
    toolchain: dict | None = None,
    ngspice_min_major: int | None = None,
    wall_seconds: float | None = None,
    extra_evidence: dict[str, str] | None = None,
    extra_notes: list[str] | None = None,
) -> dict:
    """Build the evidence record of a collected fleet run (not yet written).

    The caller has reserved ``record_id`` / ``bundle`` (``report.reserve_record_id``),
    marks the bundle incomplete on failure and finalizes it once
    :func:`write_record` has appended the record. ``git`` should be sampled
    before the run started. The bundle keeps every unit's deck, staged inputs
    and engine output, the ``klt sim`` report and the submit receipt. A seeded
    grid is judged -- in the record's matrix section -- on its *base* corners;
    every sample stays a point row.
    """
    fleet = provenance(run, pdk, ngspice_min_major=ngspice_min_major)
    monte_carlo = tb.evidence.monte_carlo
    results_list = results(
        run, tb, log_dir=bundle, retain=_representatives(run, monte_carlo)
    )
    (bundle / "klt-sim-report.json").write_text(json.dumps(run.report, indent=2) + "\n")
    receipt = run.directory / "submit-receipt.json"
    if receipt.is_file():
        (bundle / "submit-receipt.json").write_bytes(receipt.read_bytes())

    if monte_carlo is not None and monte_carlo.get("measurement"):
        # A seeded campaign's record carries its per-corner statistics, the
        # way a cryo-char manifest tabulates its mismatch control.
        stats = sample_statistics(results_list, str(monte_carlo["measurement"]))
        extra_evidence = {
            **(extra_evidence or {}),
            **{
                f"{base} {monte_carlo['measurement']}": _statistics_line(values)
                for base, values in stats.items()
            },
        }
        _write_samples_csv(bundle, results_list, [str(monte_carlo["measurement"])])
    elif monte_carlo is not None:
        # No single measurement to reduce over: keep every declared one, so the
        # record's per-sample table exists whatever the bench measures.
        _write_samples_csv(bundle, results_list, list(tb.measure))
    evidence = replace(
        tb.evidence,
        fleet=fleet,
        extra={**tb.evidence.extra, **(extra_evidence or {})},
        notes=[*tb.evidence.notes, *(extra_notes or [])],
    )
    evidence.validate()
    recorded = replace(tb, evidence=evidence)
    if not statistical_convention and evidence.monte_carlo is not None:
        statistical_convention = str(evidence.monte_carlo["convention"])

    points = [u.point for u in run.units]
    record_dict = report_mod.build_record(
        recorded,
        pdk,
        points,
        results_list,
        f"ngspice-{fleet['engine_version']} (klt sim batch worker, klt "
        f"{fleet['runner_klt_version']})",
        repo_root,
        record_id,
        started.isoformat(),
        wall_seconds,
        claim=claim,
        supersedes=supersedes,
        statistical_convention=statistical_convention,
        subset_reason=subset_reason,
        git=git,
        toolchain=toolchain,
        evidence_dir=bundle,
        fleet_unit_seconds=sum(r.seconds for r in results_list),
        remote_elapsed_seconds=remote_elapsed_seconds(run),
    )
    _summarise_seeded(record_dict, recorded, points)
    return record_dict


def _statistics_line(values: dict) -> str:
    def sci(x: float) -> str:
        return f"{x:.6e}"

    control = (
        f"control spread {sci(values['control_spread'])} over {values['control_n']} "
        "mismatch-off samples"
        if values["control_spread"] is not None
        else "no mismatch-off control samples"
    )
    return (
        f"mean {sci(values['mean'])}, sigma {sci(values['sigma'])}, "
        f"3 sigma {sci(values['three_sigma'])}, min {sci(values['min'])}, "
        f"max {sci(values['max'])} over {values['n']} samples; {control}"
    )


def _write_samples_csv(
    bundle: Path, results_list: list[runner.PointResult], measurements: list[str]
) -> None:
    """Every sample's values (and its controls') as ``samples.csv`` in the bundle."""
    lines = [",".join(["base_corner", "seed", "control", "corner_id", "status", *measurements])]
    for result in results_list:
        corner = result.point.corner
        match = _SEED_RE.match(corner.name)
        values = (result.measurements.get(name) for name in measurements)
        lines.append(
            ",".join(
                (
                    base_corner_name(corner.name),
                    match.group("seed") if match else "",
                    "1" if "control" in corner.description else "0",
                    result.point.corner_id,
                    result.status,
                    *("" if value is None else repr(value) for value in values),
                )
            )
        )
    (bundle / "samples.csv").write_text("\n".join(lines) + "\n")


def write_pending(marker: Path, state: dict) -> None:
    """Replace the job state atomically while the collector owns the bundle."""
    staged = marker.with_suffix(".tmp")
    try:
        staged.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
        staged.replace(marker)
    finally:
        staged.unlink(missing_ok=True)


def write_record(tb: Testbench, record_dict: dict, *, pending_marker: Path | None = None) -> Path:
    """Publish the snapshot and Markdown. A pending bundle can finish an interrupted write."""
    report_mod.write_netlist_snapshot(
        tb, tb.experiment_dir, record_dict["record_id"], reuse_identical=pending_marker is not None
    )
    markdown = report_mod.render_markdown(record_dict)
    if pending_marker is not None:
        # If the process dies between linking the Markdown and clearing the
        # markers, the next collector can recognize exactly what was published.
        state = json.loads(pending_marker.read_bytes())
        state["publication"] = {
            "sha256": _sha256(markdown.encode("utf-8")),
            "status": record_dict["status"],
        }
        write_pending(pending_marker, state)
    return report_mod.write_record(record_dict, tb.experiment_dir, markdown=markdown)


def published_status(path: Path, pending: dict) -> str | None:
    """Recover a committed verdict only if the pending job prepared these exact bytes."""
    if not path.exists():
        return None
    publication = pending.get("publication")
    if not (
        isinstance(publication, dict)
        and publication.get("status") in ("pass", "characterized", "fail", "error")
        and publication.get("sha256") == _sha256(path.read_bytes())
    ):
        raise report_mod.RecordExists(f"{path} already exists and does not match the pending job")
    return publication["status"]


def _representatives(
    run: Run, monte_carlo: dict | None
) -> Callable[[Unit], bool] | None:
    """Which units keep their deck and log in the bundle: all of a plain grid;
    for a seeded campaign a failed unit, a control unit and the first sample of
    every base corner (every sample's value is a row of ``samples.csv``)."""
    if monte_carlo is None:
        return None
    first: set[str] = set()
    seen: set[tuple] = set()
    for unit in run.units:
        key = (
            base_corner_name(unit.point.corner.name),
            round(unit.point.temp_c, 6),
            round(unit.point.vdd, 6),
        )
        if key not in seen:
            seen.add(key)
            first.add(unit.id)

    def keep(unit: Unit) -> bool:
        return (
            unit.id in first
            or "control" in unit.point.corner.description
            or run.unit_report(unit.id).get("status") != "pass"
        )

    return keep


def _summarise_seeded(record_dict: dict, tb: Testbench, points: list[PvtPoint]) -> None:
    """Rewrite a seeded grid's corner list and matrix as its base corners.

    ``build_record`` lists one corner per distinct ``corner.name``; a seeded
    campaign names every sample, so the record would carry hundreds of
    "corners" and a sparse-coverage line about samples. The record keeps every
    sample as a point row; its matrix is judged on the base corners, which is
    the PVT grid the campaign was drawn over.
    """
    base_points: list[PvtPoint] = []
    seen: set[tuple] = set()
    for point in points:
        base = base_corner_name(point.corner.name)
        key = (base, round(point.temp_c, 6), round(point.vdd, 6))
        if key in seen:
            continue
        seen.add(key)
        base_points.append(
            PvtPoint(Corner(base, point.corner.sections), point.temp_c, point.vdd)
        )
    if len(base_points) == len(points):
        return
    record_dict["matrix"] = report_mod.matrix_conformance(tb, base_points)
    # One raw-evidence line per base corner instead of one per sample; a
    # sample that did not complete keeps its own line. Every reference is
    # relative to the experiment directory, as the record's Raw evidence
    # heading promises (``report._ref``'s convention for a local run's rows).
    samples_csv = f"{report_mod.EVIDENCE_DIR}/{record_dict['record_id']}/samples.csv"
    rows = record_dict["points"]
    bad = [row for row in rows if row["status"] != "ok"]
    counted: dict[str, list[int]] = {}
    for row in rows:
        base = base_corner_name(row["corner"].rsplit("_mc", 1)[0])
        counted.setdefault(base, [0, 0])[0 if row["status"] == "ok" else 1] += 1
    record_dict["points"] = [
        {
            "corner_id": f"{base} ({n_ok} seeded samples and controls completed)",
            "status": "ok",
            "log": samples_csv,
            "deck": next(
                (
                    row["deck"]
                    for row in rows
                    if row["deck"]
                    and base_corner_name(row["corner"].rsplit("_mc", 1)[0]) == base
                ),
                "",
            ),
            "message": "every sample's value is a row of samples.csv; the deck shown is "
            "the first retained sample's (the others differ only in their seed line)",
        }
        for base, (n_ok, _n_bad) in counted.items()
    ] + bad
    corners: list[dict] = []
    named: set[str] = set()
    for point in base_points:
        if point.corner.name in named:
            continue
        named.add(point.corner.name)
        corners.append(
            {
                "name": point.corner.name,
                "sections": list(point.corner.sections),
                "description": base_description(points, point.corner.name),
            }
        )
    record_dict["grid"]["corners"] = corners
    record_dict["grid"]["seeded_samples"] = {
        "units": len(points),
        "base_points": len(base_points),
        "per_base_point": len(points) // len(base_points),
    }


def base_description(points: list[PvtPoint], base: str) -> str:
    for point in points:
        if (
            base_corner_name(point.corner.name) == base
            and "control" not in point.corner.description
        ):
            return point.corner.description.rsplit(", seed", 1)[0]
    return base
