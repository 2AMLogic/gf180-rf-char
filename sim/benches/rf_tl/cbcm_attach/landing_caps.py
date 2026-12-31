# SPDX-License-Identifier: Apache-2.0
"""Static line/blank route capacitance from Magic's archived line-omitted extraction."""

import csv
import json
import sys
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from sim.benches.rf_tl import attach


def joined_landing_ff(caps, tag):
    """Charge in fC for a 1 V step on the joined faces, holding all other nets fixed."""
    faces = {f"sense_a_{tag}"}
    if not tag.startswith("ref_"):
        faces.add(f"sense_b_{tag}")
    if not faces.issubset(node for pair in caps for node in pair):
        raise ValueError(f"{tag}: missing landing in archived extraction")
    return sum(ff for (a, b), ff in caps.items() if (a in faces) != (b in faces))


def main():
    source = attach.HERE / "attach/nominal/magic-extraction.zip"
    with ZipFile(source) as archive:
        caps = attach.flat_capacitances(
            archive.read("rf_tl_attach.ext").decode(),
            archive.read("caps.spice").decode(),
        )
    lines = json.loads(attach.render.FIELD_RECORD.read_text())["lines"]
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        ("line", "reference", "landing_ff", "reference_ff", "difference_ff")
    )
    for tag, line in sorted(lines.items()):
        ref = line["reference"]
        dut_ff = joined_landing_ff(caps, tag)
        ref_ff = joined_landing_ff(caps, ref)
        writer.writerow(
            (tag, ref, f"{dut_ff:.6f}", f"{ref_ff:.6f}", f"{dut_ff - ref_ff:.6f}")
        )


if __name__ == "__main__":
    main()
