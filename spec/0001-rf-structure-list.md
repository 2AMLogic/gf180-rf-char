# 0001 — v1 RF and defect-array structure list

Status: proposed

This record is open for review. Nothing in it is ratified until the status line above is changed in this PR, both reviews are recorded against that head, and the operator ratifies. A push starts the reviews over. The rows change the spec, so an EE review and a market review both apply ([CLAUDE.md](../CLAUDE.md)).

## Decision

Build the structure list in [structure-map.md](structure-map.md): RF transistors, passives, lines and substrate-coupling pairs, each with open, short and thru dummies in the same pad frame, plus metal, gate-oxide and MIM defect arrays with the detection limits stated there. The questions come from sections 1 and 3 of the public wish-list linked in the map. This record claims no model accuracy and no silicon result.

| Row | Bound on ratification | Verification before delivery |
|---|---|---|
| R1. Structure list | The structures, counts and dimensions in the map, each naming its question and answering measurement. A structure without its dummies is cut. | One evidence record per structure family; each cell passes `klt drc` on its own. |
| R2. De-embedding | Open-short as the primary method with the thru as validity check; GSG probe pads at 100 µm pitch (proposed). | The #3 two-port bench states the frame's open and short parasitics and the thru check; no band is claimed before it does. |
| R3. Defect arrays | Areas and sections as in the map; detection limit stated as 3.0 / (A·N) at 95%. The v1 arrays do not separate 0.1 from 0.5 per cm². | Section-level access test on the assembled arrays; counts reported with the area and N used. |
| R4. Reuse | As [0002](0002-reuse.md). | Cells traced to the sibling commit cited. |
| R5. Die plan | As [0003](0003-die-plan.md). | Floorplan check against each slot's core. |
| R6. Delivery | DRC and LVS clean per structure and on the assembled die; shuttle precheck clean. | Precheck log and GDS hash at the delivered commit. |

Numbers in the map that need issue #3 (pad parasitics, frame area, bias for oxide and MIM screening) are **proposed** and are not bounds. They become bounds only through a later record that cites the simulation.

## Not decided here

Drawing any structure, writing generators (issue #3), the probe pitch actually available, and the number of dies the run provides.
