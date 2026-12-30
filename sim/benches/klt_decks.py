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
import errno
import fcntl
import json
import os
import re
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parents[1]
if str(SIM_DIR) not in sys.path:
    sys.path.insert(0, str(SIM_DIR))

from harness import fleet, runner  # noqa: E402
from harness import report as report_mod  # noqa: E402
from harness import testbench as testbench_mod  # noqa: E402
from harness.corners import PvtPoint  # noqa: E402
from harness.fleet import FleetError, Run, Unit  # noqa: E402
from harness.pdk import Pdk  # noqa: E402
from harness.testbench import Testbench  # noqa: E402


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


RECEIPT = "submit-receipt.json"
SUBMITTED = "submitted-inputs.json"


def _job_name(job_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", job_id):
        raise FleetError(f"invalid fleet job id {job_id!r}")
    return job_id


def submit(
    root: Path, units: list[Unit], tb: Testbench, pdk: Pdk, timeout_s: float
) -> str:
    """Publish a job directory only after klt has accepted its private request."""
    jobs = root / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=jobs, prefix=".submit-") as scratch:
        run = fleet.write_run(units, Path(scratch), pdk=pdk, timeout_s=timeout_s)
        testbench_mod.freeze(tb, run.directory / "frozen")
        binding = {
            "manifest_sha256": tb.manifest_sha256,
            "netlist_sha256": tb.netlist_sha256,
            "request_sha256": fleet.request_sha256(run),
            "units": fleet.input_digests(run),
        }
        receipt = fleet.submit(run)
        job_id = _job_name(fleet.job_id_of(receipt))
        binding["job_id"] = job_id
        (run.directory / SUBMITTED).write_text(json.dumps(binding, indent=2) + "\n")
        directory = jobs / job_id
        run.directory.rename(directory)
    # Each publisher owns its temporary link. A reader sees one entire job.
    link = directory / ".latest"
    link.symlink_to(Path("jobs") / job_id)
    link.replace(root / "latest")
    return job_id


def submission(root: Path, units: list[Unit], job_id: str | None) -> tuple[Run, str]:
    """Open the selected submission once, pinning all later reads to that job."""
    root = root.resolve()
    directory = (
        root / "jobs" / _job_name(job_id) if job_id else root / "latest"
    ).resolve()
    if not directory.is_dir() and (root / RECEIPT).is_file():
        directory = root  # runs created before per-job directories
    receipt = directory / RECEIPT
    if not receipt.is_file():
        raise FleetError(f"no accepted submission for {job_id or 'latest'} in {root}")
    accepted = _job_name(fleet.job_id_of(json.loads(receipt.read_text())))
    if (job_id and accepted != job_id) or (
        directory != root and directory.name != accepted
    ):
        raise FleetError(f"receipt for {accepted} does not identify the requested job")
    collected = directory / "collected"
    if directory == root and not collected.is_dir():
        collected = directory  # legacy report and output locations
    return Run(
        directory / "request.json",
        collected / "klt-sim",
        collected / "report.json",
        units,
    ), accepted


def _check_job(run: Run, job_id: str) -> None:
    remote = ((run.report or {}).get("environment") or {}).get("remote")
    jobs = remote if isinstance(remote, list) else [remote]
    if (
        (run.report or {}).get("backend") != "batch"
        or not jobs
        or not all(
            isinstance(job, dict) and job.get("job_id") == job_id for job in jobs
        )
    ):
        raise FleetError(
            f"collected report does not identify submitted batch job {job_id}"
        )


def collect(run: Run, job_id: str) -> Run:
    """Expose logs and report together, after the job and deck checks pass."""
    destination = run.directory / "collected"
    complete = replace(
        run, report_path=destination / "report.json", outdir=destination / "klt-sim"
    )
    if not destination.exists():
        with tempfile.TemporaryDirectory(
            dir=run.directory, prefix=".attach-"
        ) as scratch:
            work = Path(scratch)
            pending = replace(
                run, report_path=work / "report.json", outdir=work / "klt-sim"
            )
            fleet.attach(pending, job_id)
            _check_job(pending, job_id)
            try:
                work.rename(destination)
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
                # Another attach finished first. Read its completed bundle.
    fleet.check_report(fleet.read_report(complete))
    _check_job(complete, job_id)
    return complete


def verify_inputs(run: Run, tb: Testbench) -> bytes:
    """Bind the report, submitted bytes and current testbench before publishing."""
    receipt = json.loads((run.directory / RECEIPT).read_text())
    job_id = fleet.job_id_of(receipt)
    _check_job(run, job_id)
    path = run.directory / SUBMITTED
    if not path.is_file():
        raise FleetError(f"{path}: no frozen submission inputs; nothing recorded")
    raw = path.read_bytes()
    binding = json.loads(raw)
    if "job_id" not in binding:
        # A failed retry could overwrite even the manifest hash in the old shared directory.
        raise FleetError(
            "legacy submission lacks a job-bound input snapshot; submit again to record"
        )
    if binding["job_id"] != job_id or binding.get(
        "request_sha256"
    ) != fleet.request_sha256(run):
        raise FleetError("receipt or request differs from the submitted job")
    if (
        binding.get("manifest_sha256") != tb.manifest_sha256
        or binding.get("netlist_sha256") != tb.netlist_sha256
    ):
        raise FleetError("manifest or netlist differs from the submitted inputs")
    bound = binding["units"]
    if (
        set(bound) != {unit.id for unit in run.units}
        or fleet.input_digests(run) != bound
    ):
        raise FleetError("request files differ from the submitted inputs")
    fleet.check_inputs(run.units, bound)
    fleet.check_report(run)
    reported = run.report.get("units", [])
    if len(reported) != len(bound) or not all(
        unit.get("deck_sha256") for unit in reported
    ):
        raise FleetError("expected one deck digest for every submitted unit")
    return raw


def to_results(
    run: Run, tb: Testbench, *, log_dir: Path | None = None
) -> list[runner.PointResult]:
    fleet.check_report(run)
    return fleet.results(run, tb, log_dir=log_dir)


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
    """Publish the complete Markdown at once, with exclusive creation."""
    records_dir = experiment_dir / report_mod.RECORDS_DIR
    records_dir.mkdir(parents=True, exist_ok=True)
    path = records_dir / f"{record['record_id']}.md"
    with tempfile.TemporaryDirectory(dir=records_dir, prefix=".record-") as scratch:
        staged = Path(scratch) / path.name
        staged.write_text(text, encoding="utf-8")
        os.link(staged, path)
    return path


def _existing_record(
    experiment_dir: Path, evidence_root: Path, binding: bytes
) -> dict | None:
    submitted = json.loads(binding)
    for path in sorted((experiment_dir / report_mod.RECORDS_DIR).glob("*.md")):
        bundle = evidence_root / path.stem
        snapshot = bundle / SUBMITTED
        if not snapshot.is_file():
            continue
        previous = json.loads(snapshot.read_bytes())
        if (
            previous.get("job_id") != submitted["job_id"]
            or previous.get("request_sha256") != submitted["request_sha256"]
        ):
            continue
        if previous != submitted:
            raise FleetError(f"{path}: recorded inputs differ for the same job and request")
        status = re.search(
            r"^\*\*Status\*\*: (pass|fail|error|characterized)$",
            path.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        if status is None:
            raise FleetError(f"{path}: recorded electrical verdict is missing")
        # All evidence and the snapshot precede the atomic Markdown publish.
        # A recorder interrupted after publishing can finish this last step.
        report_mod.finalize_bundle(bundle)
        return {"record_id": path.stem, "status": status[1]}
    return None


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
    """Return the record ID and verdict for a collected job and request.

    The evidence directory lock covers both lookup and publication, so a retry
    can use the record even if the original submit directory moved. The OS
    releases the lock on process exit.
    """
    binding = verify_inputs(run, tb)
    evidence_root = tb.experiment_dir / report_mod.EVIDENCE_DIR
    evidence_root.mkdir(parents=True, exist_ok=True)
    lock = os.open(evidence_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        existing = _existing_record(tb.experiment_dir, evidence_root, binding)
        if existing is not None:
            return existing
        return _publish_record(
            run,
            tb,
            pdk,
            points,
            binding,
            repo_root=repo_root,
            subset_reason=subset_reason,
            statistical_convention=statistical_convention,
            extra_evidence=extra_evidence,
            extra_files=extra_files,
        )
    finally:
        os.close(lock)


def _publish_record(
    run: Run,
    tb: Testbench,
    pdk: Pdk,
    points: list[PvtPoint],
    binding: bytes,
    *,
    repo_root: Path,
    subset_reason: str,
    statistical_convention: str,
    extra_evidence: dict[str, str] | None,
    extra_files: dict[str, bytes] | None,
) -> dict:
    receipt = run.directory / RECEIPT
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
        (bundle / SUBMITTED).write_bytes(binding)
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
            None,
            subset_reason=subset_reason,
            statistical_convention=statistical_convention,
            git=git,
            evidence_dir=bundle,
            fleet_unit_seconds=sum(r.seconds for r in results),
            remote_elapsed_seconds=fleet.remote_elapsed_seconds(run),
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
    return {"record_id": record_id, "status": record_dict["status"]}
