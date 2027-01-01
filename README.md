# gf180-rf-char

An RF and process characterization test chip on the [gf180mcu](https://github.com/google/gf180mcu-pdk) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — cocotb + Icarus and Yosys/OpenROAD on the digital side, xschem + ngspice
on the analog side.

It is a chip of test structures, not a product: RF transistors, passives,
interconnect lines and substrate-coupling pairs instrumented on die (CBCM
capacitance circuits, ring and LC oscillators, and on-die substrate
aggressors/detectors, each paired with its on-die reference) so every packaged
die can be measured with digital and DC signals only (no probe station), plus
large arrays that bound metal-short, metal-open, gate-oxide and MIM defect
densities. The open PDK's models have little published silicon correlation at
gigahertz frequencies and no published defect densities; this chip is meant to
measure those on-die RF quantities and bound those defect densities (as 95%
Poisson upper bounds). The list of questions comes from a published
characterization wish-list written for an open GF180 transceiver design
([characterization-chip.md](https://github.com/deepai-org/svalbard/blob/main/docs/characterization-chip.md)).

## Status

```
Area (measured, post-layout): not yet measured
Design stage: spec
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Just opened, specification phase.** Nothing is designed yet, nothing has been
taped out, and nothing has been measured.

The target specification is in [spec/](spec/README.md) (see each record's `Status:` line), with no layout and no testbench yet. This block is prioritized for the shared wafer.space Run 3 die (operator direction, 2026-12-06; filled by experiment in [gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6) for packaged chip-on-board measurement in [gf180-ws-run3#9](https://github.com/2AMLogic/gf180-ws-run3/pull/9), with no probe station). The target table below is the original draft written when the repo opened and is not the specification. Everything waits on issue #2 (the target specification) and issue #3 (the on-die circuit benches and structure generators).

The first version covers two parts of the source list: the RF device and
passive set, and the defect-density arrays. Deliberately left for a later
version: power-delivery and package measurements, regulator and oscillator
calibration blocks, noise-parameter structures, ESD and latch-up structures,
antenna-damage gates and thermal pairs. Structures that copy another project's
own cells (its custom pads, regulators and oscillators) are out of scope until
that project supplies the layouts.

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using gf180mcu, not just this repo.

## Target specification (DRAFT — engineering to ratify, see issue #2)

The row-by-row disposition and the on-die instrumented structure list are in [spec/structure-map.md](spec/structure-map.md) (see its `Status:` line). The table below is the original draft (written before the 2026-12-06 decision to instrument on die without a probe station) and is not the specification.

| Parameter | Target | Stretch |
|---|---|---|
| Die | *(Superseded — see [spec/0003-die-plan.md](spec/0003-die-plan.md))* Shared wafer.space Run 3 die filled by experiment (`gf180-ws-run3#6`), packaged COB (no probe station) | — |
| RF transistor set | nfet and pfet, 3.3 V and 6 V, at least 3 W/L and 2 finger counts each, gate contacted on one side and on both *(expanded in [spec/structure-map.md](spec/structure-map.md) to 3.3 V, 6 V, 10 V asymmetric, and 6 V native; both-side gate-contact split dropped because on-die circuits cannot resolve distributed `R_g`)* | Wider W/L and finger sweep |
| RF passive set | Inductors swept in turns, width and spacing; varactor; MIM capacitor; MOS capacitor; poly and diffusion resistors | — |
| De-embedding | *(Superseded — see [spec/structure-map.md](spec/structure-map.md#on-die-instrumentation-and-reference-rule))* Replaced by adjacent on-die references per structure (original draft: open, short and thru dummies in the same pad frame) | — |
| RF access | *(Superseded — see [spec/structure-map.md](spec/structure-map.md#on-die-instrumentation-and-reference-rule))* Digital (`CLK`, SPI) and DC guarded force/sense bus only; no GSG probe pads (original draft: GSG probe pads, 0.1–10 GHz) | — |
| Transmission lines | Metal4 and Metal5 lines, 1 to 3 mm, with and without ground shield | *(Dropped)* Stacked-metal line |
| Substrate coupling | Aggressor/victim pairs at 50, 100, 200 and 500 µm, with and without guard ring and deep n-well | — |
| Metal defect arrays | Comb and serpentine arrays per metal layer, each array's area and resulting detection limit stated | — |
| Capacitor defect arrays | Gate-oxide and MIM capacitor arrays split into individually testable sections, area and detection limit stated | — |
| Site replication | *(Updated — see [spec/0003-die-plan.md](spec/0003-die-plan.md))* Default plan is 1 site (`0.78 mm²`) for defect arrays with 3-site replication (`rf-def-rep3`) as an optional experiment row; RF structures are not site-replicated in v1 (original draft: every DC-measured structure at 3 or more sites per die) | *(Dropped)* 5 sites |
| Verification | *(Updated for Run 3 macro delivery — see [spec/0001-rf-structure-list.md](spec/0001-rf-structure-list.md) R6)* DRC and LVS clean per structure and macro; shuttle precheck clean for standalone tape-out | — |

Every row is a first proposal written when the repo was opened. The chip's
"specification" is a structure list: issue #2 turns each row into named
structures with dimensions, or drops it with the reason.

Issue #2 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read centrally pinned
instructions and record their reviews against the PR's current head; the
operator then ratifies, and the `2am/ratification` status turns green. The
review instructions are not stored in this repo, and a new push to the PR
starts the reviews over.

## RF selection register

`rf_sel_reg` is the 16-bit Mode 0 SPI register selected by `CS_N_RF`. It
selects the device under test and controls measurement, oscillator and
calibration enables. The [RTL register table](rtl/rf_sel_reg.sv#L14-L19)
lists addresses, access modes and reset values for the implemented
interface. No selector specification has been ratified.

Follow the [selector reproduction steps](signoff/README.md#reproduce-from-a-clean-checkout)
to check the synthesis, layout and verification records and reproduce the
selector's evidence grade.

## Repo layout

```
design/        schematics (xschem)
flow/          synthesis + place-and-route (Yosys, OpenROAD)
layout/        GDS + DRC/LVS reports (klayout-tools driven)
measurements/  silicon characterization (empty until tape-out)
rtl/           Verilog sources
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
verification/  cocotb testbenches
```

See [layout revisions](layout/README.md#layout-revisions) for how to find and
verify a released GDS before staging it in a downstream checkout.

## License

Apache License 2.0 — see [LICENSE](LICENSE).
