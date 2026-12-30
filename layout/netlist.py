# SPDX-License-Identifier: Apache-2.0
"""Shared SPICE-netlist helpers (`subckt_blocks`, `LVS_RESISTOR_RE`,
`simulation_form`) for the `layout/<family>/verify.py` verifiers and the
`sim/benches/<family>/render.py` bench renderers.

Both read the same generator netlist: a verifier hands each `.subckt` block to
`klt lvs` as its reference, and a renderer carries the same blocks into its
deck. They import this one copy because a per-module copy can drift, and a
bench deck that differs from the netlist `klt lvs` matched is the failure that
matters.
"""

from __future__ import annotations

import re


def subckt_blocks(spice_text: str) -> dict[str, list[str]]:
    """`.subckt <name>` ... `.ends` blocks of the generator's netlist, by name."""
    blocks: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in spice_text.splitlines():
        if line.startswith(".subckt "):
            current = [line]
        elif current is not None:
            current.append(line)
            if line.startswith(".ends"):
                name = current[0].split()[1]
                blocks[name] = current
                current = None
    return blocks


#: An ``lvs``-form marked-resistor card: ``R<name> <a> <b> [body] <model> l=<L> w=<W>``.
LVS_RESISTOR_RE = re.compile(
    r"^(?P<kind>[Rr])(?P<name>\w+)\s+(?P<a>\S+)\s+(?P<b>\S+)\s+(?P<body>\S+\s+)?(?P<model>\w+)"
    r"\s+l=(?P<l>\S+)\s+w=(?P<w>\S+)\s*$"
)


def simulation_form(lines: list[str]) -> list[str]:
    """A generator subcircuit's lines with every marked resistor rewritten from
    its `klt lvs` card to the PDK subcircuit call ngspice can elaborate."""
    out = []
    for line in lines:
        m = LVS_RESISTOR_RE.match(line)
        out.append(
            f"X{m['name']} {m['a']} {m['b']} {m['body'] or ''}{m['model']} r_length={m['l']} r_width={m['w']}"
            if m
            else line
        )
    return out
