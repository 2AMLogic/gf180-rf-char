#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Shared klayout-tools capability check against `layout/toolchain.json`."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIN_FILE = HERE / "toolchain.json"


def check_klt_capabilities(klt_bin: str | Path | None = None) -> dict:
    """Verify every subcommand listed in `layout/toolchain.json` exists in `klt --help`."""
    pin = json.loads(PIN_FILE.read_text())
    resolved = (
        str(klt_bin)
        if klt_bin is not None
        else (shutil.which("klt") or str(Path(sys.executable).with_name("klt")))
    )
    proc = subprocess.run([resolved, "--help"], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Unable to run `{resolved} --help` (exit {proc.returncode}). "
            f"Install via: uv tool install \"{pin['klt_install']}\""
        )
    # Parse 4-space-indented subcommand rows under `<command>` in `klt --help`
    available = set(re.findall(r"^    ([a-z][a-z0-9-]*)\b", proc.stdout, re.M))
    missing = [cmd for cmd in pin["klt_required_commands"] if cmd not in available]
    if missing:
        raise RuntimeError(
            f"`{resolved}` is missing required subcommands {missing} declared in {PIN_FILE}. "
            f"Install pinned revision via: uv tool install \"{pin['klt_install']}\""
        )
    return {
        "klt_binary": Path(resolved).name,
        "required_commands": pin["klt_required_commands"],
        "pinned_commit": pin["klt_last_verified_commit"],
    }


if __name__ == "__main__":
    info = check_klt_capabilities()
    print(f"Verified klt capabilities: {info}")
