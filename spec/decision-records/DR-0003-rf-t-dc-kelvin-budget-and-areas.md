# DR-0003 — RF-T DC Kelvin Bias Budget, Post-Layout Family Areas and Attach-Floor Terms

- **Status:** proposed
- **Date:** 2026-12-08
- **Issue / PR:** `2AMLogic/gf180-rf-char#9` (parent `#3`)
- **Applies to:** `spec/structure-map.md` rows `RF-T-3V`, `RF-T-6V`, `RF-T-10V`, `RF-T-NVT` (Area (proposed) column), the "Simulation verification (issue #3, proposed)" paragraph's DC Kelvin budget, and the CBCM / ring measurement-error floors of the "On-die instrumentation and reference rule"

> **Process note (`CLAUDE.md`):** This record is proposed (`Status: proposed`). It records the evidence issue `#9` produced and asks for the EE ruling the map defers to issue `#3`; nothing in it changes a ratified bound until a ratifying PR carries an EE review, a market review and operator approval of the same head. The Builder does not relax the spec: both items below are open questions with ranked options, not decisions.

## Context

The structure map makes two numbers of the `RF-T` rows conditional on issue `#3`:

1. **DC Kelvin bias budget.** "`gm,sat` is claimed only at bias points inside the budget `#3` states" (`spec/structure-map.md`, Simulation verification), because the shared guarded force/sense bus is leakage-class and an EE reviewer's operating point of the largest `nfet_03v3` DUT (`W_f = 20 µm × nf = 32`) at `V_gs = V_ds = V_max` is `~326 mA / 1.08 W`. No bound is ratified.
2. **Family areas.** The `RF-T` areas (`0.24 / 0.28 / 0.28 / 0.14 mm²`) are "proposed estimates ... to be replaced by #3 post-layout macro outlines".

`sim/benches/rf_t/` and `layout/rf_t/` now exist (PR `#15` and its follow-up), so both can be stated from evidence.

**Premise of every DC Kelvin count below.** The `gm` bench biases the DUT from ideal sources with no selection switch, force/sense lead or bus IR in the loop, so each "in budget" / "bias-limited" count is **DUT-intrinsic** and an upper bound on what the readout can claim. The RF-INFRA bus record (`sim/benches/rf_infra/bus_on_state/records/20261208-025607-b9faf19.md`) puts the force-switch drop at 1.40 – 2.33 V at 100 µA and 3.46 – 4.46 V at 1 mA against a 2.97 – 3.63 V rail: the present force path resolves `gm,sat` only at `≲ 0.1 mA`-class currents. The bus-in-the-loop re-tabulation is a follow-on (`#8` / a revision of this record), not part of this one.

## Recorded result: two negative characterizations (operator ruling 2026-12-09, `r33-q28`)

This record states two outcomes as **measured negative results about the drawn structures**, not as capability the block delivers and not as a basis for ratifying any bound:

1. **DC Kelvin force-path envelope.** Through the present force path the `gm` readout resolves `gm,sat` only at `≲ 0.1 mA`-class currents (Premise above). On the DUT-intrinsic bench, `I_D` is in budget at `V_gs = V_ds = 3.3 V` for **35 of 84** DUTs at the nominal corner and for **22 of 84** at every one of the five corners × three temperatures (§1). `fT,qs` is published at that point for **30 of the 35** at nominal (five in-budget `rf-t-10v` DUTs have a sub-floor `C̄_gg`, so no denominator); the other 54 DUTs publish `unresolved`. No per-corner `fT,qs` is formed: the records carry `ft_qs_*` at the nominal corner only. None of the `10 / 40 / 330 mA` budgets of Q1 is reachable through the force path as drawn, so the block **does not** deliver the proposed bias envelope; closing that gap is a force-path redesign, spun off from this record (see Q1).
2. **`|ΔC_route,sys| > 1 fF` CBCM systematic.** The `≤ 1 fF` target is missed on **84 of 84** CBCM cells (`4.68 – 100.19 fF`). Cause (Q3): the DUT branch carries a `Via1`, a `Metal1` gate bus and poly gate pads that the reference branch's bare `Metal2` stub does not, so the term scales with `nf` and `L`. The structure as drawn therefore does **not** meet the matched-reference rule at the `1 fF` level; the floor terms below are what a reader must subtract, and Q3 option C is the redesign (a separate issue), not something this record claims to have done.

Neither result relaxes a ratified row or bound; both stay open questions for the EE. A simulation here checks that the on-die circuit is measurable; it is not evidence that silicon will match the PDK models (`CLAUDE.md`).

## Evidence (`sim/benches/rf_t/evidence/records/`; schematic bench at `typical` / `27 °C` / `3.3 V` unless stated)

### 1. Drain current at `V_gs = V_ds = 3.3 V` against the proposed budget `I_D ≤ 10 mA`, `P_D ≤ 33 mW`

`P_D = I_D · V_ds` with `V_ds = 3.3 V`, so the two bounds coincide at `I_D = 10 mA`.

| Device | `I_D` range over its 12 geometries | Geometries inside the budget | Smallest geometry |
|---|---:|---:|---|
| `nfet_03v3` | 9.95 – 325.7 mA | 1 of 12 | `5 × 0.28 × 8`: 20.4 mA (out); `5 × 1.0 × 8`: 9.95 mA (in) |
| `pfet_03v3` | 2.90 – 159.6 mA | 3 of 12 | `5 × 0.28 × 8`: 9.98 mA (in) |
| `nfet_06v0` | 4.20 – 146.5 mA | 3 of 12 | `5 × 0.70 × 8`: 9.21 mA (in) |
| `pfet_06v0` | 0.94 – 62.5 mA | 7 of 12 | `5 × 0.55 × 8`: 3.87 mA (in) |
| `nfet_10v0_asym` | 1.70 – 41.3 mA | 7 of 12 | `5 × 0.60 × 4`: 4.43 mA (in) |
| `pfet_10v0_asym` | 0.44 – 18.3 mA | 11 of 12 | `5 × 0.60 × 4`: 1.65 mA (in) |
| `nfet_06v0_nvt` | 2.73 – 82.4 mA | 3 of 12 | `5 × 1.8 × 4`: 5.20 mA (in) |

- **49 of 84 DUTs are bias-limited at `V_gs = V_ds = 3.3 V`**; 35 fit. The `3.3 V` nFET is the most affected class (one geometry in budget).
- At `V_gs = 2.5 V`, `V_ds = 3.3 V`, 46 of 84 DUTs fit; at `1.8 V`, 59 of 84; at `1.2 V`, 75 of 84. The nine DUTs over budget even at `V_gs = 1.2 V` are the `W_total ≥ 160 µm` geometries of `nfet_03v3` (5), `nfet_06v0` (1), `nfet_06v0_nvt` (2) and `pfet_03v3` (1): for them no `V_ds = 3.3 V` point is in budget and the record reports `in-budget V_gs: none`.
- The largest `nfet_03v3` DUT measures 325.7 mA / 1.07 W, reproducing the EE reviewer's operating point quoted in the map.
- The records publish no `I_D`, `gm` or `fT,qs` for an out-of-budget point (`spec/0001` R1: unresolved, never a measured value).
- Over the five-corner × three-temperature sweep (`records/20261208-0853{32,33,34,35}-6135ed1`) 22 of 84 DUTs stay inside the budget at every corner and 43 at at least one corner; the largest `nfet_03v3` DUT reaches 415 mA / 1.37 W at `ff / −40 °C`.

### 2. Drawn family areas (sums of the cell bounding boxes of the committed `layout/rf_t/build/rf_t_<family>.gds.gz` banks, cells named in `rf_t_<family>.json`; also tabulated in `layout/rf_t/README.md` § "Drawn areas")

| Family | DUT cells | CBCM cells | ring cells | total drawn | map (proposed) | delta |
|---|---:|---:|---:|---:|---:|---:|
| `rf-t-3v` | 0.020 mm² | 0.070 mm² | 0.198 mm² | 0.287 mm² | 0.24 mm² | +0.047 mm² |
| `rf-t-6v` | 0.023 mm² | 0.075 mm² | 0.209 mm² | 0.307 mm² | 0.28 mm² | +0.027 mm² |
| `rf-t-10v` | 0.037 mm² | 0.100 mm² | 0.246 mm² | 0.383 mm² | 0.28 mm² | +0.103 mm² |
| `rf-t-nvt` | 0.008 mm² | 0.032 mm² | 0.096 mm² | 0.136 mm² | 0.14 mm² | −0.004 mm² |
| **`RF-T` total** | 0.088 mm² | 0.276 mm² | 0.749 mm² | **1.113 mm²** | **0.94 mm²** | **+0.173 mm²** |

- Each geometry is drawn as three standalone cells (DUT, CBCM pair, ring pair), so these are catalog outlines before floorplanning, not a placed macro.
- `rf-t-10v` is 37 % over its proposal because each `nfet_10v0_asym` / `pfet_10v0_asym` PCell carries its own guard rings and the strap buses cross the PCell's `Metal1` guard-ring walls.
- These are bounding-box sums of standalone cells; the shared-die macro (`DR-0001`) reuses one DUT copy where it can, so the integrated figure is smaller than this sum.

## Open questions for the EE ruling

### Q1. DC Kelvin bias budget (scoped to what the recorded bias grid can rule on)

Which drain-current / dissipation bound does the guarded bus support, so that `gm,sat` points can be claimed?

**What the evidence can rule on.** The recorded grid is `V_gs ∈ {3.3, 2.5, 1.8, 1.2} V` at `V_ds = 3.3 V`; its lowest point is `1.2 V`, where 75 of 84 DUTs are inside `10 mA` and nine have no in-budget point (§1). The records publish no `I_D` for an out-of-budget point, and the published set already reaches the `≲ 0.1 mA` class: **13 in-budget points across 12 DUTs** (215 in-budget points in all; minimum `I_D = 6.77 µA`), 12 of them (11 DUTs) with `fT,qs` published; the remaining one has a sub-floor `C̄_gg`. These are DUT-intrinsic points taken from ideal sources at `V_ds = 3.3 V`, so what the grid does **not** establish is that they are claimable through the bus: the force-path `V_ds` at those currents needs the bus-in-the-loop re-tabulation deferred to `#8`. The grid supports a ruling on the **DUT-intrinsic envelope** (rows A–C, counts as tabulated, each *conditional on a force-path upgrade*) and tabulates option D for 12 of 84 DUTs; D is not claimable through the present force path until `#8` re-tabulates it. The per-point values are in `records/<id>.json`.

| Option | Bound | `V_gs = V_ds = 3.3 V` points inside the bound | Consequence |
|---|---|---:|---|
| A | `I_D ≤ 10 mA`, `P_D ≤ 33 mW` (as proposed) | 35 of 84 DUTs (DUT-intrinsic) | `gm,sat` at full gate bias unresolved for 49 DUTs; the `3.3 V` nFET class loses 11 of 12; **not reachable through the present force path** (switch drop 3.5 – 4.5 V at 1 mA) |
| B | `I_D ≤ 40 mA`, `P_D ≤ 132 mW` | 66 of 84 DUTs | Needs switch, pad and bus electromigration / IR evidence the bus does not have (`gf180-cryo-char` switch and pad ratings); not reachable through the present force path |
| C | `I_D ≤ 330 mA`, `P_D ≤ 1.1 W` | 84 of 84 DUTs | Covers the EE reviewer's worst operating point; far above the leakage-class bus design; not reachable through the present force path |
| D | Compliance-limited: bound at the `≲ 0.1 mA` class the force path resolves; claim only the `V_gs` points that stay in compliance | 13 points across 12 of 84 DUTs (`V_gs = 1.2` V for 12 points, `1.8` V for one; DUT-intrinsic, `V_ds = 3.3 V`) | The only option consistent with the present force path; the bus-in-the-loop `V_ds` at these currents is still open (`#8`) |

The Builder does not recommend ratifying A, B or C: none is reachable, so a ratified A/B/C would publish an envelope the readout cannot meet. The recommendation is to **record the envelope above as the characterization result, rule on D once `#8` re-tabulates it through the bus, and treat a force-path upgrade as a separate redesign issue (`#8`)**. The records already tabulate the in-budget `V_gs` points of every bias-limited DUT, so no geometry is left without a DUT-intrinsic `gm` reading.

### Q2. `rf-t-10v` drawn area

Does the `0.383 mm²` outline replace the `0.28 mm²` proposal, or is the family cut?

| Option | Change | Consequence |
|---|---|---|
| A | Replace the `RF-T` areas by the drawn outlines (`0.287 / 0.307 / 0.383 / 0.136 mm²`; total `1.113 mm²`) and carry `+0.173 mm²` into the die-plan fit | No geometry is lost; `spec/0003` fit margins shrink by `0.173 mm²` (RF + 1-site defect arrays `4.33 → 4.50 mm²`) |
| B | Keep `0.28 mm²` for `rf-t-10v` and drop the four largest `rf-t-10v` geometries (`25 µm × {0.60, 2.0} µm × 16` n/p) | Their 12 cells sum to `0.097 mm²`, so the family lands at `0.286 mm²`, still above the proposal; loses the four `10 V` DUTs with the largest gate charge; the `C̄_gg` and `Δt_d` ranges of the family shrink |
| C | Redraw the `rf-t-10v` DUT cells with a shared guard ring around the PCell group | Recovers an unquantified part of the `+0.103 mm²`; needs a new generator pass and a full DRC / LVS re-verification; the PCell's own rings are drawn by the PDK and may not be removable |

The Builder's recommendation is **A**: the map already provides for the proposed areas to be replaced by post-layout outlines, and `DR-0001` owns the shared-die fit where the integrated figure is what counts.

### Q3. Post-layout attach terms against the `|ΔC_route,sys| ≤ 1 fF` target

`klt pex` on every CBCM and ring cell (`sim/benches/rf_t/pex.py`, three legs: schematic, the layout's devices without parasitics, the full extraction; hard substrate tie). The floor term is the parasitic network's contribution to the DUT-vs-reference difference, `extracted − device-only`.

| Family | `|ΔC_route,sys|` per CBCM cell | `|Δt_attach,sys|` per ring cell | CBCM-qualified geometries | ring-qualified geometries |
|---|---:|---:|---:|---:|
| `rf-t-3v` | 4.7 – 26.1 fF | 18.9 – 217 ps | 24 of 24 | 22 of 24 |
| `rf-t-6v` | 5.3 – 40.8 fF | 34.1 – 469 ps | 24 of 24 | 22 of 24 |
| `rf-t-10v` | 7.3 – 100 fF | 29 – 161 ps | 15 of 24 | 24 of 24 |
| `rf-t-nvt` | 4.8 – 36.7 fF | 19.2 – 228.2 ps | 12 of 12 | 12 of 12 |

- Floors as the map defines them, at the nominal corner: `ΔC_floor = |ΔC_route,sys| + 3σ_mismatch` with `3σ_mismatch = 0.033 – 2.03 fF` (CBCM pair Monte Carlo; blank pair `0.034 fF`; the `I_leak,err` term is RF-INFRA's and is not simulated), `Δt_floor = |Δt_attach,sys| + 3σ_ring` with `3σ_ring = 6.5 – 12 ps`. Verdicts: `C̄_gg ≥ 10 ΔC_floor` on the **schematic** `C̄_gg` and `Δt_d ≥ 10 Δt_floor` on the **post-layout** `Δt_d`; the two benches grade different representations. The ring counts are contingent on Q4: `80 of 84` on the post-layout `Δt_d`, `62 of 84` on the bench (schematic) `Δt_d` (`rf-t-10v` `24 of 24 → 12 of 24`, `rf-t-6v` `22 → 16`, `rf-t-3v` and `rf-t-nvt` unchanged), as the records' `dt_d >= 10 dt_floor (schematic, sensitivity)` column shows. For `rf-t-nvt` the verdict compares the schematic `Δt_d` with a floor extracted on the default-flavour device (klayout-tools#9443) and is read with that caveat. **Sensitivity:** on the extracted `C̄_gg` (inflated by the `nf` vs `nf / 2` representation of Q4) all 84 of 84 CBCM cells qualify, the nine geometries named below flip, and the records carry the `Cbar_gg PEX` columns.
- **The proposed target `|ΔC_route,sys| ≤ 1 fF` is missed on all 84 CBCM cells.** The term is the attach difference the cells draw: the DUT branch adds one `Via1`, the `Metal1` gate bus and the poly gate pads over the reference branch's bare `Metal2` stub, so it scales with `nf` and `L` (4.7 fF at `nf = 8`, 18.5 fF at `nf = 32` for `rf-t-3v`).
- With the systematic kept in the floor, 75 of 84 DUTs are CBCM-qualified (nine `rf-t-10v` geometries miss the floor: `nfet_10v0_asym` `W_f × L × nf` = `5×0.6×16`, `5×2×16`, `10×0.6×16`, `25×0.6×4`, `25×0.6×16` and `pfet_10v0_asym` `5×0.6×16`, `5×2×16`, `10×0.6×16`, `25×0.6×16`; the records publish their `C̄_gg` as `unresolved`, not as a measured value. Judgment for the EE: these are the *largest* `rf-t-10v` DUTs at 125 – 529 fF, not the sub-`~50–80 fF` DUTs `spec/0001` R1 declares expected-unqualifiable, so R1's exception does not cover them; they are reported unresolved here because the floor verdict fails, and the ruling below decides whether they are cut or kept as an extension of R1) and 80 of 84 are ring-qualified (the smallest `rf-t-3v` and `rf-t-6v` loads are unresolved).
- **Floor term the records omit, bounded.** The map's floor has a third term, `I_leak,err / (V_DD · f)`, that is RF-INFRA's and is not simulated here, so every CBCM verdict is **excluding it**. At `V_DD = 3.3 V`, `f = 6.25 MHz` each `1 nA` of leakage error adds `1 nA / (3.3 V · 6.25 MHz) = 0.0485 fF` to `ΔC_floor` and so `0.485 fF` to the `C̄_gg` needed for `10×`; a nanoamp-class error therefore moves only cells already within a few percent of the `10×` bar, and this record does not state which of the 75 qualified cells those are. Treat a CBCM `yes` as *qualified before the leakage term*; the term belongs to the ratifying evidence, not to this record.
- **Floor and counts are nominal-corner only.** Floors and all verdicts are at `typical / 27 °C`, and `3σ_mismatch` is the Monte Carlo of the pair itself for the two geometries per device that carry one and the nearest-gate-area (CBCM) or smallest-DUT (ring) value for the rest. The ring rule is **anti-conservative** (absolute `σ` grows with `√(W·L)`). Cornering the floors is campaign work for the ruling to ask for.
- Modelling limits: lateral sidewall coupling on the unlabeled internal test nodes is not in the extraction model; four `rf-t-10v` pFET CBCM cells take the term from the extracted netlist's capacitance cards because their device-only leg did not converge.

| Option | Change | Consequence |
|---|---|---|
| A | Keep the map's floor as written (systematic in the floor) and publish the qualified / unresolved tables as they stand | No design change; nine `10 V` and four smallest-ring geometries stay unresolved |
| B | Treat the PEX attach term as a known correction to `C̄_gg` / `Δt_d` and floor the claim on its PEX uncertainty plus `3σ` | Every DUT qualifies on paper; needs a stated PEX uncertainty, and the on-die blank pair cannot verify a correction that belongs to the DUT branch only |
| C | Redraw the reference branch and the reference ring with a matched attach: the same via, gate bus and poly pads over field oxide, no channel | Removes the term rather than bounding it and is what the map's "same routing geometry" reference rule describes; needs a generator change, full DRC / LVS re-verification and a PEX re-run |

The Builder's recommendation is **C, with A's tables published meanwhile**: the reference cells do not yet carry the attach the DUT branch carries.

### Q4. DUT model representation in the post-layout legs (`rf-t-10v`, `rf-t-nvt`)

- `nfet_10v0_asym` / `pfet_10v0_asym` carry per-instance fixed gate capacitors. The layout extracts as `nf` single-finger instances; the schematic bench instantiates `nf / 2` two-finger units. The device-only leg's `C̄_gg` is 1.49 – 8.41× the bench's value over the 24 `rf-t-10v` CBCM cells (3.1× at the smallest `W_total` geometry and 1.9× at the largest), and its `Δt_d` is 1.42 – 5.69× over the 24 ring cells (2.18 – 2.97× at 20 µm `W_total`, 1.44 – 2.58× at 400 µm). The `rf-t-10v` `C̄_gg` and `fT,qs` rows therefore depend on which instantiation represents the drawn PCell group; the Builder does not choose.
- The extraction binds the native device to `nfet_03v3` (klayout-tools#9443), so for `rf-t-nvt` the interconnect terms are read with that caveat and no post-layout delay or representation term is published.

**Post-layout `Δt_d` delta on `rf-t-3v` / `rf-t-6v` (what is and is not established).** The device-only-minus-schematic ring delay (`d_t_repr_s`) is `+3.2 – 614.8 ps` on `rf-t-3v` (`1.5 – 20.9 %` of the schematic `Δt_d`) and `+8.9 – 1127.4 ps` on `rf-t-6v` (`2.4 – 27.4 %`), growing with `W_total`. It is **not** a gate-capacitance effect: the instantiation is identical in both legs for these families (`bench.fingers() = 1`) and the CBCM representation term is only `−1.08 – −1.40 fF` (at most `2.3 %` of the schematic `C̄_gg`, at the smallest cells), so Q4's `nf` vs `nf / 2` mechanism does not apply. What the committed netlists do show is a difference in the junction geometry: the extracted DUT cards carry layout-derived `AS` / `AD` / `PS` / `PD` (e.g. `AS=10.8P AD=10.8P` on `nfet_03v3 W=20U L=1U`), whereas the schematic DUT card (`bench.dut_card`) passes none. A load-proportional delay is what extra drain / source junction capacitance on the loaded stage would produce, and the record names this as the **candidate cause**; it is **not isolated** (no run with `AS/AD/PS/PD` added to the schematic card exists), so the six `rf-t-6v` and twelve `rf-t-10v` ring verdicts that flip between the two representations stay contingent, and the six `rf-t-6v` flips are `nf = 32` loads, outside `spec/0001` R1's smallest-load exception.

Question for the EE: which `nfet_10v0_asym` instantiation (`nf` single-finger instances, `nf / 2` two-finger units, or one `w = W_total` card) represents the drawn PCell group, and should the bench move to it?

## Reviews

| Review | Reviewer | Head | Verdict |
|---|---|---|---|
| EE | _pending_ | — | — |
| Market | _pending_ (required: Q2 changes a spec row's area) | — | — |
| Operator ratification | _pending_ | — | — |

Reviewer files are kept out of this repository (`CLAUDE.md`).
