# SPDX-License-Identifier: Apache-2.0
"""Shared inputs, log checks and CSV output for recorded PVT tables."""

import csv
import json
from hashlib import sha256
from pathlib import Path

from harness.strict_json import no_duplicate_keys

PROCESS = ("tt", "ff", "ss", "fs", "sf")
TEMPS = ("-40", "27", "125")
SUPPLIES = ("2.97", "3.30", "3.63")


def load_inputs(directory: Path) -> tuple[dict, dict[str, str]]:
    records = json.loads((directory / "inputs.json").read_text())
    log_digests = json.loads(
        (directory / "log-sha256.json").read_text(), object_pairs_hook=no_duplicate_keys
    )
    return records, log_digests


def read_pinned_log(log: Path, root: Path, log_digests: dict[str, str]) -> bytes:
    """Return the verified bytes using the pin relative to the bench family root."""
    expected = log_digests.get(log.relative_to(root).as_posix())
    if expected is None:
        raise ValueError("no recorded log SHA-256")
    data = log.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError("log SHA-256 differs from the record")
    return data


def circuit_headers_match(text: str, bench: str, point: str) -> bool | None:
    """Return None for a headerless log, otherwise whether every header matches."""
    circuits = [line for line in text.splitlines() if line.startswith("Circuit:")]
    if not circuits:
        return None
    header = f"Circuit: * {bench} @ {point} --".lower()
    return all(line.lower().startswith(header) for line in circuits)


def write_tables(
    directory: Path,
    tables: dict[str, list[dict]],
    columns: dict[str, list[str]] | None = None,
) -> None:
    """Write each table as ``<name>.csv``.

    ``columns`` gives the header of a table that may have no rows. An empty
    table without one is refused before any file is opened.
    """
    headers = {}
    for name, rows in tables.items():
        headers[name] = (columns or {}).get(name) or (list(rows[0]) if rows else None)
        if headers[name] is None:
            raise ValueError(f"{name}: an empty table needs explicit columns")
    for name, rows in tables.items():
        with (directory / f"{name}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=headers[name], lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
