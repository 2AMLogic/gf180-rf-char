#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Shared klayout-tools invocation helpers (`KLT`, `run_klt`, `klt_version`, `klt_python`) and the
capability check against `layout/toolchain.json`."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN_FILE = HERE / "toolchain.json"
KLT = shutil.which("klt") or str(Path(sys.executable).with_name("klt"))


def run_klt(
    args: list[str], *, request: dict | None = None, codes: tuple[int, ...] = (0,)
) -> dict:
    """Run `klt <args> --format json` and return the parsed report; a `request` is fed
    on stdin (`klt lvs -`), and any exit code outside `codes` raises."""
    proc = subprocess.run(
        [KLT, *args, "--format", "json"],
        input=json.dumps(request) if request is not None else None,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode not in codes:
        raise RuntimeError(
            f"klt {args} exited {proc.returncode} (expected {codes}):\n"
            f"STDOUT: {proc.stdout[-1200:]}\nSTDERR: {proc.stderr[-800:]}"
        )
    return json.loads(proc.stdout)


def klt_python() -> str:
    """The Python interpreter paired with `klt` (it carries `klayout.db`); falls back to
    `sys.executable` when no `python` sits next to the `klt` binary."""
    klt_bin = shutil.which("klt")
    if klt_bin is not None:
        candidate = Path(klt_bin).resolve().with_name("python")
        if candidate.exists():
            return str(candidate)
    return sys.executable


def sha256_hex(data: bytes) -> str:
    """Hex SHA-256 digest of `data`."""
    return hashlib.sha256(data).hexdigest()


def klt_version() -> str:
    """`klt --version` output as printed (``klt <version>``), raising if it fails."""
    return subprocess.run(
        [KLT, "--version"], capture_output=True, text=True, check=True
    ).stdout.strip()


def check_klt_capabilities(
    klt_bin: str | Path | None = None,
    *,
    extra_required: Sequence[str] = (),
    evidence: str | None = None,
) -> dict:
    """Verify every subcommand listed in `layout/toolchain.json`, plus each
    `extra_required` one a caller invokes, exists in `klt --help`.

    `evidence` names the caller's `klt_evidence_pins` entry instead of the default
    pin. The running build must report a clean identity at the revision selected
    by that entry's install spec. The default pin is only reported."""
    pin = json.loads(PIN_FILE.read_text())
    build = pin if evidence is None else pin.get("klt_evidence_pins", {}).get(evidence)
    if build is None:
        raise RuntimeError(f"{PIN_FILE} declares no klt_evidence_pins.{evidence}")
    install = build["klt_install"]
    resolved = str(klt_bin) if klt_bin is not None else KLT
    proc = subprocess.run([resolved, "--help"], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Unable to run `{resolved} --help` (exit {proc.returncode}). "
            f"Install via: uv tool install \"{install}\""
        )
    # Parse 4-space-indented subcommand rows under `<command>` in `klt --help`
    available = set(re.findall(r"^    ([a-z][a-z0-9-]*)\b", proc.stdout, re.M))
    required = [*pin["klt_required_commands"], *extra_required]
    missing = [cmd for cmd in required if cmd not in available]
    if missing:
        raise RuntimeError(
            f"`{resolved}` is missing required subcommands {missing} "
            f"(pinned commands are declared in {PIN_FILE}). "
            f"Install pinned revision via: uv tool install \"{install}\""
        )
    pinned = (
        pin["klt_last_verified_commit"]
        if evidence is None
        else _check_evidence_build(resolved, install, evidence)
    )
    return {
        "klt_binary": Path(resolved).name,
        "required_commands": pin["klt_required_commands"],
        "pinned_commit": pinned,
    }


def _check_evidence_build(resolved: str, install: str, evidence: str) -> str:
    """Verify the executable reports a clean build of the install revision."""
    source, _, want = install.rpartition("@")
    if not source or not re.fullmatch(r"[0-9a-f]{40}", want):
        raise RuntimeError(
            f"{PIN_FILE} must pin klt_evidence_pins.{evidence}.klt_install to a full commit"
        )
    proc = subprocess.run(
        [resolved, "version", "--format", "json"], capture_output=True, text=True, check=False
    )
    try:
        identity = json.loads(proc.stdout) if proc.returncode == 0 else {}
    except json.JSONDecodeError:
        identity = {}
    if not isinstance(identity, dict):
        identity = {}
    commit = identity.get("git_commit") or "unknown"
    dirty = identity.get("dirty")
    if commit != want or dirty is not False:
        raise RuntimeError(
            f"`{resolved}` reports klt {identity.get('version') or 'unknown'} "
            f"(commit {commit}, dirty={dirty!r}). "
            f"{PIN_FILE} (klt_evidence_pins.{evidence}) requires a clean build at {want}. "
            f"Install via: uv tool install \"{install}\""
        )
    return want


if __name__ == "__main__":
    info = check_klt_capabilities()
    print(f"Verified klt capabilities: {info}")
