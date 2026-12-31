# SPDX-License-Identifier: Apache-2.0
"""Replay one ring group's original timing probes on the extracted full bank."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from sim.benches.rf_tl.attach import CELL, HERE, subckt_header_pins

CASES = ("open", "bridge", "loaded")


def probe_nodes(devices, tag):
    """Trace the loaded driver, its NAND receiver and the two CBCM switches."""
    tap = f"sense_a_{tag}"
    # The LVS-checked resistance partition names each physical node by its tap.
    def on_tap(node):
        return node == tap or node.startswith(tap + ".at_")

    terminals = {}
    for device in devices:
        _, drain, gate, source, _, kind, *params = device
        pins = {drain, source}
        if on_tap(gate) and "l=0.28u" in params and not any(map(on_tap, pins)):
            # The receiver NAND's own gates, behind the extracted route from the landing.
            terminals.setdefault("rx.pg" if kind == "pfet_03v3" else "rx.ng", set()).add(gate)
        if kind == "pfet_03v3" and on_tap(gate) and "vdd" in pins:
            output, = pins - {"vdd"}
            terminals.setdefault("xro.n2", set()).add(output)
        if not any(map(on_tap, pins)):
            continue
        if "l=0.54u" in params:
            terminal = "xcb.pg" if kind == "pfet_03v3" else "xcb.ng"
        elif "l=0.28u" in params:
            terminal = "xro.n0"
        else:
            raise ValueError(f"{tag}: unexpected tap device length")
        terminals.setdefault(terminal, set()).add(gate)
    if set(terminals) != {"xro.n0", "xro.n2", "xcb.pg", "xcb.ng", "rx.pg", "rx.ng"}:
        raise ValueError(f"{tag}: incomplete extracted timing probes")
    if any(len(nodes) != 1 for nodes in terminals.values()):
        raise ValueError(f"{tag}: ambiguous extracted timing probe")
    return {role: next(iter(nodes)) for role, nodes in terminals.items()}


def prepare(group, case, frozen, destination):
    """Reuse the same line models, topology, edge definitions and local blank."""
    text = (frozen / "attach.spice").read_text()
    ports = subckt_header_pins(text, CELL)
    tags = (f"{group}_1mm", f"{group}_3mm", f"ref_{group}")
    cards = text.splitlines()
    bank, = [i for i, card in enumerate(cards) if card.startswith("Xbank ")]
    nets = cards[bank].split()[1:-1]
    if len(nets) != len(ports):
        raise ValueError("top-level bank port count differs")
    for i, port in enumerate(ports):
        if port.startswith("sel_") and port[4:] not in tags:
            nets[i] = "0"
        if port.startswith("analog_") and port[7:] not in tags:
            nets[i] = "vdd"
    cards[bank] = " ".join(["Xbank", *nets, CELL])
    cards[cards.index(".param line_case=0")] = f".param line_case={CASES.index(case)}"

    ring = json.loads((HERE / f"ring_{group}/testbench/tb.json").read_text())
    devices = [line.split() for line in cards[:cards.index(".ends")] if line.startswith("X")]
    for tag in tags:
        for role, node in probe_nodes(devices, tag).items():
            old = f"xbank.xhead_{tag}.{role}"
            ring["analyses"] = [command.replace(old, "xbank." + node) for command in ring["analyses"]]
    # The extracted banks use the same startup and integration as the full-bank
    # standard deck. Preserve the original ring bench's edge and check windows.
    index, = [i for i, command in enumerate(ring["analyses"]) if command.startswith("tran ")]
    ring["analyses"][index] = "tran 10p 560n 0 10p uic"
    if case != "loaded":
        ring["checks"] = {k: v for k, v in ring["checks"].items()
                          if not k.startswith(("delta_ps_", "length_delta_ps_"))}
    ring["name"] = f"rf_tl_attach_{group}_{case}"
    ring["netlist"] = "attach.spice"
    ring["netlist_provenance"] = "extracted (RF-TL full bank with distributed attach resistance)"
    ring["claim"] = f"The {group} heads oscillate, divide by 32 and inhibit CBCM in the {case} case."
    ring["evidence"]["notes"] = [
        "Two lines and their shared blank are selected. The other nine heads have sel=0 and analog=VDD.",
        "Receiver delay is measured from the near landing crossing to the first receiver output. Both searches start at the driver input edge.",
    ]
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "attach.spice").write_text("\n".join(cards) + "\n")
    (destination / "tb.json").write_text(json.dumps(ring, indent=2) + "\n")


def prepare_receiver(group, case, frozen, destination):
    """The same circuit, cut after the timing edges, probing both receiver gates.

    Convention: on each edge the receiver contribution is the NAND output's VDD/2
    crossing minus the mean of its NMOS and PMOS gate VDD/2 crossings. The
    reported value averages the rising and falling input edges. ``land_ps`` keeps
    the landing-referenced interval to tie this run to the full-window probes.
    """
    prepare(group, case, frozen, destination)
    cards = (destination / "attach.spice").read_text().splitlines()
    devices = [line.split() for line in cards[:cards.index(".ends")] if line.startswith("X")]
    save, analyses, measure = ["v(vdd)"], [], {}
    tags = (f"{group}_1mm", f"{group}_3mm", f"ref_{group}")
    for tag in tags:
        nodes = probe_nodes(devices, tag)
        tap = f"v(sense_a_{tag})"
        start, out, ng, pg = (f"v(xbank.{nodes[r]})" for r in ("xro.n0", "xro.n2", "rx.ng", "rx.pg"))
        save += [tap, start, out, ng, pg]
        for edge, before, after, td in (("rise", "fall", "fall", "rise"), ("fall", "rise", "rise", "fall")):
            analyses.append(f"meas tran start_{edge}_{tag} when {start}=$&mid {before}=4 td=155n")
            for name, node in (("tap", tap), ("ng", ng), ("pg", pg)):
                analyses.append(
                    f"meas tran {name}_{edge}_{tag} when {node}=$&mid {td}=1 td=$&start_{edge}_{tag}")
            analyses.append(f"meas tran rx_{edge}_{tag} when {out}=$&mid {after}=1 td=$&start_{edge}_{tag}")
        for key, origin in (("land", "tap"), ("rx_ng", "ng"), ("rx_pg", "pg")):
            measure[f"{key}_ps_{tag}"] = (
                f"((rx_rise_{tag}-{origin}_rise_{tag})+(rx_fall_{tag}-{origin}_fall_{tag}))*0.5e12")
        measure[f"rx_ps_{tag}"] = f"(m_rx_ng_ps_{tag}+m_rx_pg_ps_{tag})*0.5"
    for tag in tags[:2]:
        for key in ("land", "rx_ng", "rx_pg", "rx"):
            measure[f"{key}_delta_ps_{tag}"] = f"m_{key}_ps_{tag}-m_{key}_ps_ref_{group}"
    manifest = json.loads((destination / "tb.json").read_text())
    manifest["name"] = f"rf_tl_attach_rx_{group}_{case}"
    manifest["claim"] = f"The {group} receivers switch after their gate inputs in the {case} case."
    manifest["analyses"] = ["save " + " ".join(save), "tran 10p 200n 0 10p uic",
                            "let mid = v(vdd)[length(time)-1]/2", *analyses]
    manifest["measure"] = measure
    manifest["checks"] = {f"rx_ps_{tag}": {"min": 1} for tag in tags}
    manifest["evidence"]["notes"] = [
        "Two lines and their shared blank are selected. The other nine heads have sel=0 and analog=VDD.",
        "Receiver delay runs from the mean of the NAND's NMOS and PMOS gate crossings to its output crossing.",
    ]
    (destination / "tb.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("m4_s", "m4_u", "m5_s", "m5_u"))
    parser.add_argument("case", choices=CASES)
    parser.add_argument("frozen", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--receiver", action="store_true", help="short run probing the receiver gates")
    args = parser.parse_args()
    (prepare_receiver if args.receiver else prepare)(args.group, args.case, args.frozen, args.destination)
