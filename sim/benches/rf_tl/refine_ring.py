#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a one-point timing or RC-discretization check from a frozen ring bench."""

import argparse
import json
from pathlib import Path


def split_line(cards, tag, sections):
    """Replace one PDK metal resistor and its two end caps with equal π sections."""
    line, = (card for card in cards if card.startswith(f"Xline_{tag} "))
    name, near, far, model, length, width = line.split()
    length_um = float(length.removeprefix("r_length=").removesuffix("u"))
    ends = []
    for side in ("a", "b"):
        cap, = (card for card in cards if card.startswith(f"Cline_{side}_{tag} "))
        ends.append(cap)
    c_ff = sum(float(c.split()[-1].removesuffix("f")) for c in ends)
    nodes = [near, *(f"ladder_{tag}_{i}" for i in range(1, sections)), far]
    resistors = [
        f"{name}_{i} {a} {b} {model} r_length={length_um / sections:g}u {width}"
        for i, (a, b) in enumerate(zip(nodes, nodes[1:]))
    ]
    # Interior nodes get one half-cap from each neighboring section. Put
    # these inside the rf_tl_group subcircuit, where the ladder nodes live.
    caps = [
        f"Cladder_{tag}_{i} {node} 0 {c_ff / sections * (0.5 if node in (near, far) else 1):.12g}f"
        for i, node in enumerate(nodes)
    ]
    at = cards.index(line)
    cards[at:at + 1] = [*resistors, *caps]
    for cap in ends:
        cards.remove(cap)


def prepare(frozen, destination, variant):
    manifest = json.loads((frozen / "tb.json").read_text())
    cards = (frozen / manifest["netlist"]).read_text().splitlines()
    if variant == "fine":
        analyses = manifest["analyses"]
        tran, = (card for card in analyses if card.split(maxsplit=1)[:1] == ["tran"])
        command, _, stop, start, _, *flags = tran.split()
        analyses[analyses.index(tran)] = " ".join([command, "7.5p", stop, start, "7.5p", *flags])
        options = manifest["options"]
        options[options.index("reltol=1e-4")] = "reltol=2e-5"
    else:
        tags = [card.split()[0].removeprefix("Xline_") for card in cards if card.startswith("Xline_")]
        if len(tags) != 2:
            raise ValueError("expected the two lines of one RF-TL group")
        for tag in tags:
            split_line(cards, tag, 8)
        manifest["netlist_provenance"] += ", each line divided into eight uniform RC sections"
        notes = manifest["evidence"]["notes"]
        original = "Each line has its PDK metal resistance and half its field capacitance at each end."
        replacement = "Each line distributes its PDK metal resistance and field capacitance over eight equal π sections."
        manifest["evidence"]["notes"] = [note.replace(original, replacement) for note in notes]
    destination.mkdir(parents=True, exist_ok=False)
    (destination / manifest["netlist"]).write_text("\n".join(cards) + "\n")
    (destination / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=["fine", "ladder"])
    parser.add_argument("frozen", type=Path)
    parser.add_argument("destination", type=Path, help="new directory for the replay inputs")
    args = parser.parse_args()
    prepare(args.frozen, args.destination, args.variant)
