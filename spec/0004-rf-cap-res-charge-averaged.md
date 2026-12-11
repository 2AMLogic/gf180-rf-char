# 0004 — RF-M, RF-S, RF-R: charge-averaged CBCM values from the issue #11 benches

Status: RATIFIED

This record takes effect on merge after independent EE and market review and operator approval of the same revision ([CLAUDE.md](../CLAUDE.md)). It is the "later record that cites the #3 simulation evidence" that [0001](0001-rf-structure-list.md) names for the numbers of [structure-map.md](structure-map.md) that were marked **proposed**. It restates the `RF-M`, `RF-S` and `RF-R` capacitance and `ΔI` values as charge-averaged values, cites the junction parameters the `RF-R` row left uncited, and records two results that the ratified rows do not hold. The structure-map rows are not edited here; each change to a row is a decision below.

Every value is simulation of the PDK compact models at the `open_pdks` revision `f6eeac7` (`GF180MCU-D`, pinned in [0002](0002-reuse.md)) as resolved from `$PDK_ROOT` on the batch worker; the run reports record no PDK revision (klayout-tools#9399), so that revision is the pin, not a measured property of each run. **Nothing here is a silicon result or a claim about model accuracy.** The benches check that the on-die readout is measurable; they do not check that silicon matches.

## Evidence

| Bench | Evidence record | Grid | Result |
|---|---|---|---|
| `sim/benches/rf_cap_res/rf_m` | [records/20261207-235416-cf74021.md](../sim/benches/rf_cap_res/rf_m/records/20261207-235416-cf74021.md) | 5 process × −40/27/125 °C × 2.97/3.30/3.63 V | PASS |
| `sim/benches/rf_cap_res/rf_s` | [records/20261207-235821-9952f70.md](../sim/benches/rf_cap_res/rf_s/records/20261207-235821-9952f70.md) | same 45 points | PASS |
| `sim/benches/rf_cap_res/rf_r` | [records/20261208-011257-076322f.md](../sim/benches/rf_cap_res/rf_r/records/20261208-011257-076322f.md) | same 45 points | PASS (supersedes [records/20261207-234853-952bf2b.md](../sim/benches/rf_cap_res/rf_r/records/20261207-234853-952bf2b.md), see decision C) |
| `sim/benches/rf_cap_res/cbcm_floor` | [records/20261208-012003-bff1a21.md](../sim/benches/rf_cap_res/cbcm_floor/records/20261208-012003-bff1a21.md) (clean tree; re-run of the `9952f70 (dirty)` record `20261207-235728-9952f70.md`, which it reproduces to every printed digit) | 128 mismatch seeds × 5 process corners at 27 °C, 3.30 V, plus 3 mismatch-off controls per corner | PASS |

Provenance of the manifests. Each record's `Manifest SHA-256` is the SHA of the `tb.json` the grid ran with, and the retained copy at `corners/<run>/frozen/tb.json` hashes to it for all four (`rf_m` `1af9ba7a…`, `rf_s` `b3700a71…`, `rf_r` `1f071f4a…`, `cbcm_floor` `d839db82…`). None of the four equals the committed `tb.json` now (`f9622caf…`, `568a9e3c…`, `70c86369…`, `b14ebe62…`), because commit `c53ebf7` remapped each manifest onto the evidence schema after the runs. The delta is confined to the `evidence` block (`structure_id`, `question`, `on_die_reference`, `claim_scope`, `extra`, `notes` for `rf_s`, and `monte_carlo` for `cbcm_floor`); every other key — netlist reference, analyses, measures, limits, corners — is identical, and `test_record_manifests_are_the_frozen_copies` in `verification/test_rf_cap_res_benches.py` asserts both facts. Recomposing the `rf_m` grid from the committed manifest reproduces all 45 committed decks byte for byte except line 3, the host's PDK revision (issue #27). The `rf_s` record was also produced from a dirty tree (`9952f70 (dirty)`): the `6.0 V` density in its sanity-bound note read `1.777 fF/µm²` and reads `1.743 fF/µm²` (the value in section B) in the committed manifest, and its frozen `rf_s.spice` (netlist SHA `e98beb91…`, committed `83b5c2c4…`) differs from the committed netlist by one comment line that names the test file. No check, limit or deck content differs and no result moves; the records are left in place as evidence and not re-run.

All four grids ran through `klt sim` on the Spot batch fleet (`--wait-for-capacity 600`), ngspice 47, one deck per unit; the fleet result equals the local single-unit probe of the same deck to every printed digit. The closed forms below are reproduced and asserted by [`python3 spec/scripts/derive_spec_tables.py --check`](scripts/derive_spec_tables.py); the simulated columns are read from the evidence records.

Each DUT sits on a matched no-DUT CBCM reference branch at the pinned `6.25 MHz` `cbcm_drive` ceiling. `C̄` below is the charge average `Q(V_DD)/V_DD` over the `0 → 3.3 V` plate swing, the quantity the CBCM difference `(I_DUT − I_REF)/(V_DD · f)` returns — never the small-signal plateau.

## A. `RF-M` — option-B MIM

The PDK model (`cap_mim_2f0_m4m5_noshield`) is `1.99e-3 F/m²` of area plus `2.383e-10 F/m` of perimeter, voltage independent. The structure map's `0.20 pF` and `1.25 pF` are the area term alone.

| ID | PDK device | Size | `C̄` | Simulated `C̄` tt/27 °C | `ΔI` @ 6.25 MHz, 3.3 V | Simulated `ΔI` range |
|---|---|---|---:|---:|---:|---|
| `mim_10x10` | `cap_mim_2f0_m4m5_noshield` | `10 × 10 µm` | 208.53 fF | 211.49 fF (+1.41%) | 4.30 µA | 3.60–5.37 µA |
| `mim_25x25` | `cap_mim_2f0_m4m5_noshield` | `25 × 25 µm` | 1267.58 fF | 1272.97 fF (+0.42%) | 26.14 µA | 21.31–31.88 µA |

The quasi-static ramp copy returns 208.54 fF and 1267.65 fF, equal to the closed form. The `10×10 → 25×25` ratio of the CBCM reading is `6.02` (area ratio `6.25`, charge ratio `6.08`): the perimeter term is what the area-only cross-check misses.

## B. `RF-S` — 3.3 V and 6.0 V inversion-mode MOSCAPs

The PDK compact models are `c(V) = cvar1 + cvar2 · tanh(cvar3 · V + cvar4)` per unit area, `V = v(gate) − v(plate)`. Its exact charge integral over `0 → 3.3 V` at `V_b = 0` (the largest-charge point of the bias curve) gives the charge-averaged density. This confirms the structure map's `ΔI` caveat: `3.23` vs `3.98 fF/µm²`, `~0.81×`.

| ID | PDK device | Size | `C̄` density | Plateau density | Plateau / `C̄` | `C̄` | `ΔI` @ 6.25 MHz, 3.3 V | Simulated `C̄` tt/27 °C | Simulated `ΔI` range |
|---|---|---|---:|---:|---:|---:|---:|---:|---|
| `nmos03_10x10` | `cap_nmos_03v3` | `10 × 10 µm` | 3.227 fF/µm² | `3.983` | `1.234` | 322.7 fF | 6.66 µA | 323.6 fF (+0.28%) | 5.33–8.35 µA |
| `nmos03_25x25` | `cap_nmos_03v3` | `25 × 25 µm` | 3.227 fF/µm² | `3.983` | `1.234` | 2016.9 fF | 41.60 µA | 2007.6 fF (−0.46%) | 32.6–51.3 µA |
| `nmos06_10x10` | `cap_nmos_06v0` | `10 × 10 µm` | 1.743 fF/µm² | `2.177` | `1.249` | 174.3 fF | 3.59 µA | 175.9 fF (+0.95%) | 2.93–4.58 µA |
| `nmos06_25x25` | `cap_nmos_06v0` | `25 × 25 µm` | 1.743 fF/µm² | `2.177` | `1.249` | 1089.1 fF | 22.46 µA | 1089.7 fF (+0.05%) | 17.8–27.9 µA |

The structure map quotes `0.40`/`2.49 pF` and `0.22`/`1.36 pF` from the plateau and `ΔI ≈ 4.5–51 µA`; the charge-averaged values are `0.32`/`2.02 pF` and `0.17`/`1.09 pF`, `ΔI ≈ 3.6–41.6 µA`. The PDK MOSCAP corner runs the other way from the MIM corner (`moscap_ss` is `×1.1`, `moscap_ff` `×0.9`), so the simulated `ΔI` ranges above are wider than the model's typical values suggest.

**Swept-`V_b` decoupling (`δ_Vb ≤ 1%`).** No named public part publishes a swept-bias-node ripple term (an MFCMU-class CV analyzer holds the bias off-chip and stops at `5 MHz`, below the pinned `6.25 MHz`), so this row has no public comparison and is a simulated value only. With the bias node held only by the on-die MIM bank (50 isolated `50 × 50 µm` plates, `251.1 pF` at the typical MIM corner, behind a `1 MΩ` bias impedance):

| DUT | `δ_Vb = ΔV_b / V_DD` over PVT | `ΔV_b` vs charge count `C̄ · V_DD / C_dec` | 
|---|---:|---:|
| `nmos03_10x10` | 0.127–0.133% | 1.011–1.015 |
| `nmos03_25x25` | 0.761–0.822% | 0.972–1.003 |
| `nmos06_10x10` | 0.069–0.073% | 1.021–1.027 |
| `nmos06_25x25` | 0.422–0.446% | 1.000–1.006 |

The largest DUT stays inside `1%` at every point of the grid that was run (worst `0.82%`, `sf`, `3.63 V`), and the ripple equals the charge count within `3%`, so the structure map's `δ_Vb ≈ C_DUT / C_dec` is confirmed. **Scope of that statement:** all 45 grid points tie the two capacitor skews together (`ss` scales both the MOSCAP and the MIM bank `×1.1`, `ff` both `×0.9`, `tt`/`fs`/`sf` both `×1.0`), and `δ_Vb = C̄_DUT/C_dec` is a ratio of the two, so no grid point moves it; the `0.76–0.82%` spread is temperature and supply only. The binding condition, a slow MOSCAP against a fast MIM bank (`moscap_ss` × `mimcap_ff`, a relative `×1.222`), was **not run**. Scaling the worst grid value by that factor gives `0.822% × 1.222 ≈ 1.005%`, a hand estimate that would sit just over `1%`, not a simulated result. This record therefore claims `δ_Vb ≤ 1%` only over the tied-skew grid, and reports the row as **unresolved at the independent MOSCAP/MIM cross-corner**. The multiplicative shortfall of the decoupled reading against the ideal-bias copy of the same DUT is `cbar_dec/cbar_ideal − 1 = −0.97% … 0.00%`, which is the `δ_swing` term and stays under the `1.1%` the bench allows. That `1.1%` is a bench sanity threshold (the worst observed `0.97%` plus noise margin), not a ratified bound; the only ratified bound here is `δ_Vb ≤ 1%`, and `δ_swing` has no ratified limit of its own.

## C. `RF-R` — the five unsalicided resistors

The parasitic capacitance is the field-oxide capacitance `8.85e-5 F/m² · W · L` for the poly resistors (a plate-only value that excludes fringe; it is a lower bound, below the `0.0962 fF/µm²` minimum GF `elec_specs` 5.6 publishes for Poly-P-Sub), and for the diffusion resistors the charge-averaged junction capacitance `Q(V_DD)/V_DD` with the junction law now cited from `sm141064.ngspice`: `nplus_u` `cj = 0.00096797 F/m²`, `cjsw = 1.5663e-10 F/m`, `mj = 0.32071`, `mjsw = 0.1`, `pb = 0.70172 V`, `php = 0.8062 V`; `pplus_u` `cj = 0.00094344 F/m²`, `cjsw = 1.5078e-10 F/m`, `mj = 0.32084`, `mjsw = 0.05`, `pb = 0.69939 V`, `php = 0.8022 V`. The body width the model uses is `W − 2·r_dw`.

| ID | PDK device | `W × L` | `R` at tnom incl. heads | Heads | `C̄` | `ΔI` @ 6.25 MHz, 3.3 V | `C_j0` | Simulated `R` tt/27 °C | Simulated `R` over PVT | Simulated head fraction over PVT |
|---|---|---|---:|---:|---:|---:|---:|---:|---|---|
| `npolyf_u` | `npolyf_u` | `20 × 60 µm` | 936.5 Ω | 0.43% | 105.9 fF | 2.18 µA | — | 933.9 Ω | 667–1229 Ω | 0.34–0.55% |
| `ppolyf_u` | `ppolyf_u` | `20 × 56 µm` | 988.5 Ω | 0.61% | 98.9 fF | 2.04 µA | — | 988.3 Ω | 790–1196 Ω | 0.44–0.83% |
| `ppolyf_u_1k` | `ppolyf_u_1k` | `35 × 35 µm` | 1005.7 Ω | 0.49% | 108.3 fF | 2.23 µA | — | 1003.8 Ω | 749–1295 Ω | 0.28–0.96% |
| `nplus_u` | `nplus_u` | `6 × 95 µm` | 940.5 Ω | 0.64% | 426.0 fF | 8.79 µA | 592.6 fF | 943.1 Ω | 647–1341 Ω | 0.50–0.89% |
| `pplus_u` | `pplus_u` | `8 × 43 µm` | 1013.8 Ω | 1.24% | 242.7 fF | 5.01 µA | 337.7 fF | 1016.6 Ω | 732–1408 Ω | 0.76–1.90% |

The nominal resistances match the structure map's `937`, `989`, `1,006`, `941` and `1,013 Ω` to `0.1%`. The charge-averaged `C_eff` values `426.0 fF` (`nplus_u`) and `242.7 fF` (`pplus_u` at the `8 × 43 µm` of decision C) replace the row's "proposed; `mj`/`pb` not yet cited" `≈ 426 fF` and `≈ 138 fF` (the latter was for `6 × 32 µm`). The head fraction is `1 − V(body)/V(total)` from the model's internal body nodes, so it is evaluated at the simulated temperature. `ppolyf_u_1k` is not in GF `elec_specs` 5.1 (N+/P+ poly and diffusion only) but is in 6.1A, which publishes `800 / 1000 / 1200 Ω/sq` (W = 10 µm) and a TCR1 of `−1200 / −1000 / −800 ppm/K`; its simulated `749–1295 Ω` PVT spread is a model value to be compared with that row, and the claim for this DUT is limited to its heads and `C_sub`. The simulated quasi-static charge equals the closed form at every point (the junction capacitance is temperature and corner dependent: `nplus_u` `404–449 fF`, `pplus_u` `229–257 fF`).

Each DUT's own DC current at `V_DD` is `6.6 pA` at 27 °C for `nplus_u` (equal to ngspice's `GMIN`, `2 × 1e-12 S × V_DD`, so it is the simulator's floor, not a junction leakage) and below `1e-19 A` for the others; `I_leak,err/(V_DD · f)` is `0.32 aF` at `6.25 MHz`.

## D. CBCM qualification floor at schematic level

`ΔC_floor = |ΔC_route,sys| + 3σ_mismatch + I_leak,err/(V_DD · f_CBCM)`, evaluated at the pinned `6.25 MHz` ceiling:

| Term | Value | Where it comes from |
|---|---:|---|
| `3σ_mismatch` | `tt` 27.9 aF, `ff` 39.6 aF, `ss` 8.1 aF, `fs` 11.8 aF, `sf` 41.9 aF | blank-vs-blank pair, 128 seeds per corner, 27 °C; the three mismatch-off controls per corner agree to `0 aF`; the sample `σ` carries a 95% chi-square interval of `×0.89 … ×1.14` (127 degrees of freedom), so the `3σ` upper bounds are `31.8`, `45.2`, `9.3`, `13.4`, `47.8 aF` — still negligible against the injection term; 27 °C and `3.30 V` only |
| `I_leak,err/(V_DD · f)` | `≤ 0.044 fF` | the bench's own `ileak_dut_*` limit, `1 nA` at `3.63 V` and `6.25 MHz` (`1 nA / (3.63 V · 6.25 MHz)`), which every point of every grid meets; the simulated DUT DC current is far below it: `6.6 pA` for `nplus_u` (the simulator's `GMIN` floor, `0.32 aF` at `3.30 V`), nil for the others; the switches' idle leakage (`19 pA` at `ff`, `125 °C`, `0.92 aF`) is common to the DUT and reference branches |
| `\|ΔC_route,sys\|` | not visible without PEX | layout term; the structure map's `≤ 1 fF` target stands |
| DUT-vs-reference charge-injection offset | `+0.5 … +5.3 fF` | `C̄_CBCM − C̄_quasi-static` of each DUT at tt/27 °C (`+3.0` and `+5.3 fF` for `RF-M`, `+0.5 … +2.6 fF` for `RF-S` on the ideal-bias copy, `+2.7 … +4.6 fF` for `RF-R`); the maxima over the committed PVT grids are higher: `+6.10 fF` for `RF-M` (`mim25`, `ff`, `125 °C`), `+4.79 fF` for `RF-S` (`n6_25`, `sf`, `125 °C`, `2.97 V`), `+5.70 fF` for `RF-R` (`nplus_u`, `ff`, `125 °C`, `3.63 V`): the systematic part of `ΔQ_inj`, absent from the blank-vs-blank pair because it comes from the load the DUT adds |

`klt yield` is not applied to this term: it is a sample statistic that enters `ΔC_floor`, not a pass/fail quantity, and no ratified spec limit on `dc_err` exists to yield against; the interval above is the sample-size statement for it. The last term is not in the ratified formula: the blank-vs-blank pair bounds only the *mismatch* between two unloaded branches, while a loaded branch injects a different charge than its unloaded reference. At schematic level it is `0.3–4.0%` of each DUT here (the CBCM reading exceeds the quasi-static charge by `−2.8% … +4.4%` over PVT, the negative end being the `RF-S` decoupling shortfall at the slow hot corner), so every `RF-M`, `RF-S` and `RF-R` DUT qualifies: the smallest is `ppolyf_u` at `98.9 fF`, against a worst-case schematic floor over the committed PVT grids of `1 + 0.042 + 0.044 + 6.10 ≈ 7.2 fF` (the `1 fF` is the structure map's `|ΔC_route,sys|` target, not simulated; `6.10 fF` is the PVT maximum of the injection term, not its tt/27 °C value), at least `13.8×` above it (`≥ 10×` holds for every DUT). The term is not size-independent: over the `RF-M` pair it grows `+3.0 → +5.3 fF` for a `6×` DUT range, so it is bounded here only for the DUTs simulated; the `RF-T` DUTs are smaller still, and `rf_t` must measure and carry the term itself, not inherit this bound. At `+0.5 … +6.10 fF` it is about `100×` the `aF`-class offset that published offset-calibrated CBCM reports (IEDM'96 CBCM `≈ 0.01 fF`; Realov/Shepard JSSC 2013 and Baruch ICMTS 2011 `≈ 1 aF`), so the floor here is not state of the art.

## Decisions

- **A.** The `RF-M`, `RF-S` and `RF-R` capacitance and `ΔI` values in [structure-map.md](structure-map.md) are restated as the charge-averaged values in sections A–C. The plateau-based pF values stay as the model end-points they are; the `ΔI` caveat paragraph is satisfied by this record.
- **B.** `RF-S` `δ_Vb ≤ 1%` and `RF-R`'s `C_eff(0 → 3.3 V)` move from **proposed** to simulated values (sections B and C), still pending post-layout extraction of the routing capacitance and the drawn fingers' channel resistance. The `δ_Vb ≤ 1%` value is scoped to the tied-skew grid that was run (worst `0.82%`); the independent `moscap_ss` × `mimcap_ff` cross-corner was not run and its hand estimate (`≈ 1.005%`) is over the bound, so that corner is **unresolved**, not shown to hold. The bound is not changed.
- **C.** The `RF-R` row's ratified "heads `< 2%`" bound is **kept at `2%` (not relaxed)** and shown to hold **only over the deterministic resistor corners**; it is unresolved over resistor process spread (see the scope paragraph below). The bound is kept by resizing `pplus_u` from `6 × 32 µm` to `W = 8 µm`, `L = 43 µm` (`+79%` diffusion area, `1013.8 Ω` at tnom, `C_eff` `242.7 fF`). At `6 × 32 µm` the bound fails over PVT: `1.66%` typical and `2.53%` at `ff`, `−40 °C`, because the `res_ff` section lowers the body sheet resistance to `145 Ω/sq` while the head material keeps `50 Ω/sq`, and the head's `tc1 = −1.528e-3` opposes the body's `+1.375e-3`, so the share is largest cold. The first bench read of this record (`records/20261207-234853-952bf2b.md`, left in place as evidence) reported `2.30%` there because the bench took the heads from `@r.<x>.rt1[resistance]`, the `tnom` value, over a temperature-scaled Kelvin total; the bench now takes the share from the model's internal body nodes at the simulated temperature, and the corrected record (`20261208-011257-076322f.md`) supersedes it. At `8 × 43 µm` the worst case is `1.90%` (`ff`, `−40 °C`; `1.57%` at `ff`, `27 °C`; `1.24%` typical). The `1.90%` holds for the deterministic resistor corners only (the five process corners × three temperatures × three supplies of the grid): across them the body sheet resistance moves (`145 Ω/sq` at `res_ff`) while the head material stays at `50 Ω/sq`, so the grid does not bound the process spread of the head-to-body ratio itself. The PDK's `res_statistical` Monte Carlo was not run, so the margin to the ratified `2%` is not a statistical statement: decision C holds the bound over those corners, not over resistor process spread. The binding condition is not reached by the grid: at `res_ff`, `−40 °C` the head and body sheet resistances carry independent global spreads (`σ ≈ 2.4 Ω/sq` on the `50 Ω/sq` head, `σ ≈ 3.35 Ω/sq` on the `145 Ω/sq` body), and a hand estimate with the head at `+1σ` and the body at `−1σ` gives about `2.03%`, over the bound (`±3σ` about `2.3%`). Those are scaling estimates, not simulated results. The row is therefore reported as **held over the deterministic corners and unresolved over resistor process spread**, not as "held" without qualification. The weaker bound this record first proposed (`heads ≤ 2.3% over PVT`) is withdrawn: it was below the true `6 × 32 µm` worst case, and the reason given for it (head resistance is reported with every Kelvin reading) is the model's own value, which [0001](0001-rf-structure-list.md) R1 does not allow it to be trusted for, while one geometry per type cannot separate the heads on die. Layout and netlist: `layout/rf_passives` regenerated at `8 × 43 µm`, `klt drc` and both LVS checks unchanged.
- **D.** The DUT-vs-reference charge-injection offset (section D) is added to the `ΔC_floor` budget as a simulated, family-level systematic term.

## Not decided here

Post-layout values (`|ΔC_route,sys|`, the `δ_swing` driver droop, the drawn MOSCAP fingers' distributed channel RC), the bias curve of `RF-S` away from `V_b = 0`, the temperature drift the `RF-M` and `RF-R` rows name as their question (measured on die), and the `RF-TL` and `RF-SUB` families (same issue, later records).
