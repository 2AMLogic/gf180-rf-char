# SPDX-License-Identifier: Apache-2.0
"""Shared helpers for the `layout/<family>/verify.py` verifiers that follow the
`def_arrays` / `rf_infra` pattern (`lvs_request`, `pins_of`, `closure`,
`write_reference`, `drc_cell`, `check_determinism`, `require_match`,
`verify_family`).

Each verifier carried a byte-identical copy of these; they live here because a
per-module copy can drift (see `layout/netlist.py`), and a fix to the DRC
invocation or the determinism check must reach every family's evidence.

Families wrap `lvs_request` to apply their own device policy to the shared
`klt lvs` request. `subckt_header_pins` reads ordered LVS pins from deck text
for `rf_t`, `rf_passives` and `rf_char_mvp`.

`require_mismatch` is the one definition of "the LVS fault control was caught",
for every family including `rf_passives`; each family injects its own fault.
`require_match` is its clean-LVS counterpart and returns the three fields a
verifier records per cell.

`check_determinism` builds into the caller's output directory and compares
against a temporary second build, returning the first build's manifest, and
`drc_cell` takes the directory of standalone cell GDS files.

`verify_family` is the driver `layout/def_arrays/verify.py` and
`layout/rf_infra/verify.py` run: the command line (`--out`, defaulting to the
generator's `DEFAULT_OUT`, and `--skip-determinism`), the capability check, the
one or two builds, the DRC and LVS pools and the `verification.json` report.
Each family keeps its own `lvs_cell`, which carries its device classes and its
fault control.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from layout.toolchain_pin import check_klt_capabilities, klt_version, run_klt

#: Two workers: this host is shared (keep builds and tests modest).
WORKERS = 2


def lvs_request(
    gds: Path,
    spice: Path,
    top: str,
    pins: list[str],
    classes: dict[str, list[str]] | None = None,
    *,
    combine_devices: bool = False,
    compare_mos_flavour: bool | None = None,
    device_map: Mapping[str, object] | None = None,
) -> dict:
    """`klt lvs` request in the flat, pin-anchored GF180 form every family
    uses, with that family's device policy left to its call site.

    `classes` are the device classes whose parameters are compared (`klt lvs`
    refuses a class present on neither side, so a cell names only what it
    draws). `combine_devices`, `compare_mos_flavour` and `device_map` mirror the
    `klt lvs` fields they set. A class map, a flavour or a device map that is
    not given is not written, so a family that omits one keeps it absent."""
    reference: dict[str, object] = {
        "netlist": str(spice),
        "top": top,
        "form": "subckt-call",
        "deck": "gf180mcu",
    }
    if device_map is not None:
        reference["device_map"] = device_map
    options: dict[str, object] = {
        "flatten_layout": True,
        "flatten_reference": True,
        "combine_devices": combine_devices,
        "anchor_top_level_pins": True,
    }
    if compare_mos_flavour is not None:
        options["compare_mos_flavour"] = compare_mos_flavour
    if classes is not None:
        options["compare_parameters"] = classes
    return {
        "layout": {
            "file": str(gds),
            "top": top,
            "deck": "gf180mcu",
            "deck_options": {"metal_top": "11K"},
            "declared_pins": pins,
        },
        "reference": reference,
        "options": options,
    }


def require_mismatch(label: str, request: dict) -> dict:
    """Run a fault-control `klt lvs` request and return its report, requiring a
    mismatch with a nonzero `error_count`. Exit 0 is accepted from `klt` so that
    an escaped control is reported by name here; other exit codes still raise
    from `run_klt`."""
    rep = run_klt(["lvs", "-"], request=request, codes=(0, 3))
    if rep["status"] != "mismatch" or rep["error_count"] == 0:
        raise AssertionError(
            f"{label} fault control escaped LVS "
            f"(status {rep['status']}, errors {rep['error_count']})"
        )
    return rep


def require_match(label: str, request: dict) -> dict:
    """Run a clean `klt lvs` request and return the three fields a verifier
    records for the cell (`status`, `error_count`, `counts`), requiring `match`
    with zero errors. The counterpart of `require_mismatch`."""
    rep = run_klt(["lvs", "-"], request=request)
    if rep["status"] != "match" or rep["error_count"] != 0:
        raise AssertionError(
            f"{label} LVS: status={rep['status']}, errors={rep['error_count']}, "
            f"counts={rep.get('counts')}"
        )
    return {"status": rep["status"], "error_count": rep["error_count"], "counts": rep["counts"]}


def pins_of(block: list[str]) -> list[str]:
    return block[0].split()[2:]


def subckt_header_pins(spice_text: str, name: str) -> list[str] | None:
    """Ordered pins on the header of the first `.subckt <name>` in `spice_text`,
    or `None` if there is none. Callers must reject `None` before running LVS.
    Case-sensitive. `pins_of` is the form for an already split block."""
    header = re.search(rf"^\.subckt\s+{name}\s+([^\n]*)", spice_text, re.MULTILINE)
    return None if header is None else header.group(1).split()


def closure(blocks: dict[str, list[str]], top: str) -> list[str]:
    """`top` and every subcircuit it instantiates, transitively, `top` first."""
    needed = [top]
    for name in needed:
        for line in blocks[name]:
            token = re.findall(r"\b([A-Za-z_][\w]*)\s*$", line)
            if token and token[0] in blocks and token[0] not in needed:
                needed.append(token[0])
    return needed


def write_reference(directory: Path, blocks: dict[str, list[str]], top: str) -> Path:
    path = directory / f"{top}.spice"
    text = (
        "\n".join("\n".join(blocks[name]) for name in reversed(closure(blocks, top)))
        + "\n"
    )
    path.write_text(text)
    return path


def native_drc_command(
    prefix: Sequence[str],
    deck: Path | str,
    gds: Path | str,
    report: Path | str,
    *,
    top: str,
    decks: str,
    workers: int | str,
) -> list[str]:
    """Build the gf180mcu.drc command using paths visible to the chosen KLayout process."""
    command = [*prefix, "-b", "-r", str(deck)]
    for setting in (
        f"input={gds}",
        f"report={report}",
        f"topcell={top}",
        "variant=gf180mcuD",
        f"decks={decks}",
        "run_mode=deep",
        f"workers={workers}",
        "threads=2",
    ):
        command.extend(["-rd", setting])
    return command


def drc_cell(cells_dir: Path, cell: str) -> dict:
    gds = cells_dir / f"{cell}.gds"
    rep = run_klt(["drc", str(gds), "--deck", "gf180mcu", "--top", cell])
    if rep["status"] != "clean" or rep["violation_count"] != 0:
        raise AssertionError(f"{cell} failed DRC: {rep.get('rule_counts')}")
    return {
        "status": rep["status"],
        "violations": rep["violation_count"],
        "rules_checked": len(rep["coverage"]["rules_checked"]),
        "deck_hash": rep["provenance"]["deck"]["content_hash"],
    }


def check_determinism(generate, out_dir: Path) -> dict:
    """Build `generate` twice -- into `out_dir`, then into a temporary second
    directory -- and return the first build's manifest once the two agree on
    every hash, so a verifier's GDS hash and cell list come from one build."""
    first = generate.build(out_dir)
    with tempfile.TemporaryDirectory() as td:
        second = generate.build(Path(td))
    for key in ("gds_sha256", "spice_sha256"):
        if first[key] != second[key]:
            raise AssertionError(
                f"Non-deterministic output: {key} {first[key]} != {second[key]}"
            )
    for cell, info in first["cells"].items():
        if (
            info["standalone_gds_sha256"]
            != second["cells"][cell]["standalone_gds_sha256"]
        ):
            raise AssertionError(f"Non-deterministic standalone GDS for {cell}")
    return first


def verify_family(
    generate,
    lvs_cell: Callable[[Path, str, str], dict],
    *,
    description: str,
    family: str,
    structure_id: str | list[str],
    netlist: str,
) -> int:
    """The driver behind `layout/def_arrays/verify.py` and
    `layout/rf_infra/verify.py`: the command line, the `klt` capability check,
    one build or the two-build determinism check, the DRC and LVS pools over
    the standalone cells, and the `verification.json` report -- all written
    into `--out`, which defaults to the generator's `DEFAULT_OUT` (the
    committed record) so a re-check elsewhere passes `--out` and leaves the
    record untouched.

    `generate` is the family's generator module (`build`, `DEFAULT_OUT`) and
    `netlist` names its schematic netlist in the output directory.
    `lvs_cell(cells_dir, cell, spice_text)` is the family's own LVS check: its
    device classes and its fault control stay there."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--out",
        type=Path,
        default=generate.DEFAULT_OUT,
        help="directory for generated layouts, netlists and the verification report",
    )
    parser.add_argument(
        "--skip-determinism",
        action="store_true",
        help="build once instead of twice (quick re-checks)",
    )
    args = parser.parse_args()
    out_dir = args.out.resolve()
    capabilities = check_klt_capabilities()
    if args.skip_determinism:
        manifest = generate.build(out_dir)
        deterministic = "skipped (--skip-determinism)"
    else:
        manifest = check_determinism(generate, out_dir)
        deterministic = "two builds hash identically (GDS, SPICE, standalone cells)"
    cells = list(manifest["cells"])
    spice_text = (out_dir / netlist).read_text()
    cells_dir = out_dir / "cells"
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        drc = dict(
            zip(cells, pool.map(lambda c: drc_cell(cells_dir, c), cells), strict=True)
        )
        lvs = dict(
            zip(
                cells,
                pool.map(lambda c: lvs_cell(cells_dir, c, spice_text), cells),
                strict=True,
            )
        )
    report = {
        "family": family,
        "structure_id": structure_id,
        "klt": {
            "binary": capabilities["klt_binary"],
            "version": klt_version(),
            "pinned_commit": capabilities["pinned_commit"],
            "required_commands": capabilities["required_commands"],
        },
        "gds_sha256": manifest["gds_sha256"],
        "spice_sha256": hashlib.sha256(spice_text.encode()).hexdigest(),
        "deterministic": deterministic,
        "drc": drc,
        "lvs": lvs,
        "cells": cells,
    }
    out = out_dir / "verification.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{out}: {len(cells)} cells, DRC clean, LVS match, fault controls mismatch")
    return 0
