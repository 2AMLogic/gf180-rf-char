# 0003 — Shared Run 3 experiment rows, reference slot cores, and cut order

Status: RATIFIED on merge

This record takes effect on merge after independent EE and market review and operator approval of the same revision. Core sizes are the requested `CORE_AREA` in the template slot files of `2AMLogic/gf180-ws-run3` (`librelane/slots/`), before grid snapping. All structure areas and learning scores below are **proposed** estimates ([structure-map.md](structure-map.md#footprints-and-pad-needs)); issue #3 replaces the area estimates with post-layout macro outlines before the 2026-12-13 freeze.

## Shared Run 3 die (filled by experiment, reinvesting probe-pad area into breadth)

Operator direction (2026-12-06, [gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6), `floorplan/experiments.csv`, `optimize.py`, packaged chip-on-board in [gf180-ws-run3#9](https://github.com/2AMLogic/gf180-ws-run3/pull/9), and issue `#2` breadth follow-up):

- The Run 3 `1x1` slot (`3932 × 5122 µm`, `12.917 mm²` core, `85%` fill cap = `10.98 mm²`, `74` pad positions = `56` signal pads + `18` power/ground pads) is shared across `antifuse`, `cryo-char`, `rf-char`, `charge-pump` and `efuse-otp`, and is filled **by experiment, not by block**, maximizing `(decides + novel + power) × ready` under the area and pad budgets. The earlier fixed block-level cut-8 proposal is withdrawn.
- **No probe station — freed area reinvested into breadth, not a smaller block:** eliminating all `636` on-wafer probe pads freed `> 12 mm²` relative to the superseded probe-frame draft (`16.83 mm²` uncut). Per operator direction (`#2` follow-up, 2026-12-06), that freed area is reinvested into **every MOSFET voltage/device class in `gf180mcuD`** (`3.3 V`, `6.0 V`, `10 V` asymmetric, `6.0 V` native) across 3 finger widths × 2 channel lengths × 2 finger counts each, plus expanded MOSCAP/varactor/resistor coverage (`122` RF DUTs total, up from `64`), rather than shrinking `rf-char` to a minimal subset or pre-cutting for schedule risk. The expanded v1 set totals **`4.14 mm²` (15 rows, all RF families + 1-site defect arrays)** and **`5.70 mm²` (16 rows, uncut with 3-site defect arrays)**, using **`1` dedicated ring pad (`CS_N_RF`)** and `0` probe pads.

### Area levers (for future floorplan trades)

If post-layout #3 areas grow tighter than estimated, the main area levers in the on-die architecture are:
1. **Shared infrastructure (`rf-infra`, `0.20 mm²`, 1 ring pad):** one SPI slave, local break-before-make decoder, non-overlapping CBCM clock generator, blank-vs-blank CBCM mismatch calibration pair, gated 24-bit frequency counter, and guarded bus isolation switch serve every `rf-char` experiment.
2. **Shared on-die references per family:** one matched no-DUT CBCM reference branch serves each CBCM device family (`RF-T` per device, `RF-M`, `RF-S`, `RF-V`, `RF-R`, `RF-TL`), and one DC `gm` replica + switched `ΔC_ref` CBCM reference serves all 6 `RF-L` LC oscillators (rather than duplicating a reference per DUT).
3. **Height-scaled folded `RF-TL` routing (`0.40 mm²` for all 8 lines):** folding the 1 mm and 3 mm lines at `gap ≥ 3h` unshielded (`22 µm` pitch on `Metal5`, `18 µm` pitch on `Metal4`) and `12 µm` pitch with flanking ground rails shielded saves `> 5 mm²` over straight probed lines while controlling equal-potential fringe shielding.
4. **Inductor sweep (`rf-l-sweep`, `0.78 mm²`) and defect-array replication (`rf-def-rep3`, `1.56 mm²`):** these two rows account for `41%` (`2.34 / 5.70 mm²`) of the uncut area and separate cleanly as optional rows in `experiments.csv`.

## Proposed `rf-char` rows for `gf180-ws-run3` `floorplan/experiments.csv`

Schema matches `gf180-ws-run3#6` (`floorplan/experiments.csv`, `optimize.py`, `value = (decides + novel + power) × ready`). Every row has `frames = 0` (no on-wafer probe frames). Prerequisites enforce that no structure is placed without its shared readout infrastructure (`rf-infra` → `cc-infra` for the shared guarded force/sense bus) or its shared on-die reference (`rf-l-sweep` and `rf-v` require `rf-l-base`'s `gm` replica / fixed-MIM tank reference).

| `id` | `experiment` | `area_mm2` | `ring_pads` | `frames` | `decides` | `novel` | `power` | `ready` | `value` | `val/mm²` | `requires` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `rf-infra` | SPI slave (`CS_N_RF`), local decoder, CBCM clock gen, blank-vs-blank CBCM ref pair, 24-bit counter, bus switch | 0.20 | 1 | 0 | 3 | 1 | 3 | 0.8 | 5.6 | 28.0 | `cc-infra` |
| `rf-t-3v` | `RF-T-3V` `nfet_03v3`/`pfet_03v3` (24 DUTs: 3 `W_f`×2 `L`×2 `nf`): CBCM `C̄_gg`, `gm,sat`, delay rings | 0.24 | 0 | 0 | 3 | 3 | 2 | 0.8 | 6.4 | 26.7 | `rf-infra` |
| `rf-t-6v` | `RF-T-6V` `nfet_06v0`/`pfet_06v0` (24 DUTs: 3 `W_f`×2 `L`×2 `nf`): CBCM `C̄_gg`, `gm,sat`, delay rings | 0.28 | 0 | 0 | 3 | 3 | 2 | 0.8 | 6.4 | 22.9 | `rf-infra` |
| `rf-t-10v` | `RF-T-10V` `nfet_10v0_asym`/`pfet_10v0_asym` (24 DUTs: 3 `W_f`×2 `L`×2 `nf`): CBCM `C̄_gg`, `gm`, 3.3 V-class-stage loaded ring | 0.28 | 0 | 0 | 3 | 3 | 2 | 0.7 | 5.6 | 20.0 | `rf-infra` |
| `rf-t-nvt` | `RF-T-NVT` `nfet_06v0_nvt` (12 DUTs: 3 `W_f`×2 `L`×2 `nf`): CBCM `C̄_gg`, `gm,sat`, delay ring | 0.14 | 0 | 0 | 2 | 3 | 2 | 0.8 | 5.6 | 40.0 | `rf-infra` |
| `rf-cap` | `RF-M` (2 option-B MIM) + `RF-S` (4 `cap_nmos_03v3`/`06v0` multi-finger MOSCAPs) via CBCM with matched refs | 0.10 | 0 | 0 | 3 | 2 | 3 | 0.9 | 7.2 | 72.0 | `rf-infra` |
| `rf-r` | `RF-R` (`npolyf_u`, `ppolyf_u`, `ppolyf_u_1k`, `nplus_u`, `pplus_u`, 5 DUTs): Kelvin `R` + CBCM `C_sub`/`C_j` | 0.06 | 0 | 0 | 2 | 2 | 2 | 0.9 | 5.4 | 90.0 | `rf-infra` |
| `rf-tl` | `RF-TL` (`Metal4` & `Metal5`, 1 & 3 mm, shielded & unshielded at `gap ≥ 3h`, 8 lines): Kelvin `R/len`, CBCM `C/len`, rings | 0.40 | 0 | 0 | 2 | 2 | 2 | 0.8 | 4.8 | 12.0 | `rf-infra` |
| `rf-l-base` | `RF-L` base `Metal5` spiral (4.5 t, w=15 µm, `L≈4.0 nH`) LC osc + CBCM switched `ΔC_ref` + DC `gm` replica | 0.18 | 0 | 0 | 3 | 3 | 2 | 0.7 | 5.6 | 31.1 | `rf-infra` |
| `rf-l-sweep` | `RF-L` 5 sweep spirals (`L≈2.4–8.9 nH`, turns/width/spacing) LC oscillators | 0.78 | 0 | 0 | 2 | 3 | 2 | 0.7 | 4.9 | 6.3 | `rf-l-base` |
| `rf-v` | `RF-V` `cap_nmos_03v3_b`/`cap_pmos_03v3_b`/`cap_nmos_06v0_b` CBCM C–V (4 DUTs) + varactor-tuned LC osc | 0.22 | 0 | 0 | 2 | 3 | 2 | 0.7 | 4.9 | 22.3 | `rf-l-base` |
| `rf-sub-near` | `RF-SUB` 50 & 100 µm baseline + DNW/guard pairs (4 pairs): aggressor + calibrated detector (relative attenuation) | 0.12 | 0 | 0 | 2 | 3 | 2 | 0.6 | 4.2 | 35.0 | `rf-infra` |
| `rf-sub-far` | `RF-SUB` 200 & 500 µm baseline + DNW/guard pairs (4 pairs): aggressor + calibrated detector (relative attenuation) | 0.36 | 0 | 0 | 2 | 2 | 1 | 0.6 | 3.0 | 8.3 | `rf-sub-near` |
| `rf-def-cap` | `DEF-GO` (`03v3`, `06v0`) + `DEF-MIM` (isolated bottom plates), 1 site (3 arrays, 48 sections, `0.18 mm²`) | 0.18 | 0 | 0 | 3 | 3 | 2 | 0.8 | 6.4 | 35.6 | `rf-infra` |
| `rf-def-met` | `DEF-MC` + `DEF-MS` (`Metal1`–`Metal5` combs & serpentines), 1 site (10 arrays, 160 sections, `0.60 mm²`) | 0.60 | 0 | 0 | 2 | 3 | 2 | 0.8 | 5.6 | 9.3 | `rf-infra` |
| `rf-def-rep3` | Defect arrays 2nd & 3rd sites (all 13 arrays, `0.78 → 2.34 mm²/die`, 3× tighter upper bound) | 1.56 | 0 | 0 | 1 | 1 | 2 | 0.8 | 3.2 | 2.1 | `rf-def-cap;rf-def-met` |
| **Total (1-site, 15 rows)** | All 8 RF families (all 4 MOSFET classes, 122 RF DUTs) + `rf-infra` + 1-site defect arrays | **4.14** | **1** | **0** | — | — | — | — | **81.6** | **19.7** | — |
| **Total (uncut, 16 rows)** | All 8 RF families + `rf-infra` + 3-site defect arrays | **5.70** | **1** | **0** | — | — | — | — | **84.8** | **14.9** | — |

### Score justification (proposed, for `gf180-ws-run3#6` review)

**Status of the scores.** `decides`, `novel`, `power` and `ready` are **proposed inputs, not ratified bounds**. R5 ratifies the row list, the areas as estimates, the rising-`val/mm²` rule and the *derivation* (`python3 spec/scripts/derive_spec_tables.py --check` re-derives every `value`, `val/mm²`, total, `%`-of-core cell and the monotonic order *from these scores*). The cut order is therefore ratified only as a function of the scores below: changing any score or area re-derives the order, and any reorder is recorded in a later decision record. **Cross-block `value` is not like-for-like:** here `ready` is circuit simplicity (`0.6–0.9`), whereas the pinned `gf180-ws-run3#6` `experiments.csv` scores the earlier `rf-char` rows `0.6` and `cryo-char` committed-layout banks `0.9`; rescaling `ready` across blocks is for `gf180-ws-run3#6` and is not decided here.

- **`ready` reflects circuit simplicity before the 2026-12-13 freeze** (CBCM & DC first): simple passive CBCM/Kelvin (`rf-cap`, `rf-r`) = `0.9`; digital/CBCM/ring-oscillator/defect arrays (`rf-infra`, `rf-t-3v`, `rf-t-6v`, `rf-t-nvt`, `rf-tl`, `rf-def-*`) = `0.8`; 10 V extended-drain FETs (requiring asymmetric layout & switch-voltage checks) and custom `Metal5` LC oscillators + prescaler (`rf-t-10v`, `rf-l-base`, `rf-l-sweep`, `rf-v`) = `0.7`; calibrated substrate power detector (`rf-sub-near`, `rf-sub-far`) = `0.6`.
- **`decides` / `novel`:** `rf-t-3v`, `rf-t-6v`, `rf-t-10v`, `rf-l-base`, and `rf-def-cap` score `3/3` because no public `GF180MCU-D` silicon data exists for 3.3 V / 6.0 V / 10 V asymmetric charge-averaged gate capacitance & `fT,qs`, thin `1.1 µm` `Metal5` spiral loaded tank `Q_tank`, or gate-oxide/MIM defect bounds, and each directly governs analog/RF circuit sizing. `rf-t-nvt`, `rf-v`, and `rf-sub-near` score `novel = 3` because native dynamic capacitance, accumulation-mode varactor tuning, and substrate-coupling attenuation lack public `GF180MCU-D` silicon data. `rf-cap` and `rf-r` score `novel = 2` (not `3`) because GF's published `elec_specs` already lists nominal sheet resistance and `MIM2` `1.5 fF/µm²` (`350 × 50 µm`); their incremental value is small-geometry option-B `2.0 fF/µm²` MIM scaling, cold/temperature drift, strong-inversion MOSCAP C–V across both oxides, and resistor head resistance plus parasitic oxide/junction capacitance (`C_sub`, `C_nd2ps`, `C_pd2nw`), which are not in `elec_specs` — their high `val/mm²` comes from very small area (`0.10` / `0.06 mm²`). `rf-def-rep3` scores `1/1` because 3 sites tighten the upper bound by 3× (`384 → 128 /cm²` at `N=1`) without enabling `0.1` vs `0.5 /cm²` separation.
- **`power`:** CBCM passives (`rf-cap`) score `3` (high SNR across every die, including cold); `rf-sub-far` scores `1` because `500 µm` coupling may fall near the detector noise floor.

### Shared Run 3 die fit check (against `gf180-ws-run3#6` @ `d59b2e03`)

- Existing non-`rf-char` core baseline in `experiments.csv`: `af-core` (`1.86 mm²`, 7 pads) + `sel-reg` (`0.50 mm²`, 1 pad) + `cc-infra` (`2.00 mm²`, 11 pads) + all 7 `cryo-char` specimen banks (`0.532 mm²`, 0 pads) = **`4.892 mm²`**, `19` signal pads.
- Adding all **15** 1-site `rf-char` experiments (**`4.14 mm²`**, `1` pad `CS_N_RF`, covering all 4 MOSFET voltage classes and all 8 RF families) brings the shared die total to **`9.032 mm²`** (`20 / 56` signal pads) — leaving **`1.95 mm²`** under the `10.98 mm²` (`85%`) cap, which fits both `cp-hv` (`0.99 mm²`, 2 pads) and `ef-2x2` (`0.93 mm²`, 2 pads) at **`10.952 mm²`** (`24 / 56` signal pads)!
- Even adding all **16** uncut `rf-char` experiments (**`5.70 mm²`**, including 3-site defect arrays `rf-def-rep3`) fits alongside `af-core` + `sel-reg` + `cc-infra` + all 7 `cryo-char` banks at **`10.592 mm²`** (`20 / 56` signal pads, under the `10.98 mm²` cap) if `cp-hv`/`ef-2x2` are not placed.
- **Reconciling against the earlier `4.25 mm²` block placeholder:** because Run 3 is filled **by experiment** (not confined to the superseded `4.25 mm²` block box) and operator direction (`#2` follow-up) explicitly invests the freed probe-pad area into device/geometry breadth, the full 15-row 1-site set (`4.14 mm²`, needing a `~4.87 mm²` region at 85% fill) is the Run 3 target rather than pre-cutting to `≤ 3.61 mm²`. If a fixed `4.25 mm²` box (`85%` cap `3.61 mm²`) were ever enforced, **Cut 3 (`3.36 mm²`, `79%`)** fits while keeping all 4 MOSFET voltage classes and all 8 RF families (dropping only `rf-def-rep3` and `rf-l-sweep`).

**Provisional fit:** the defect-array row areas are drawn areas (`3/10/26×` `0.06 mm²`) and exclude the `208` (`624` at 3 sites) per-section select/Kelvin switches and local routing that every RF row includes; the shared-die fit margin (`10.952 / 10.979 mm²`, only `0.027 mm²`) is therefore provisional until `#3` re-estimates those rows, and the cut order is re-derived then. **Proposed overhead estimate (not derived):** `0.05–0.15 mm²` for the `208` sections' select/Kelvin switches and local routing, which exceeds the `0.027 mm²` margin of the cut-2 plan with both `cp-hv` and `ef-2x2` placed. The plan is therefore stated as conditional: if `#3`'s overhead exceeds `0.027 mm²`, the shared-die target steps to **cut 3** (drops `rf-l-sweep`, frees `0.78 mm²`, `10.172 / 10.979 mm²` with both neighbours placed, margin `0.81 mm²`) before any neighbour experiment is displaced; at the `0.15 mm²` upper estimate cut 2 still fits with `cp-hv`/`ef-2x2` omitted (`9.032 + 0.15 = 9.18 mm²`). The standalone fits below use the shared-die `rf-infra` `0.20 mm²` and are likewise provisional: a standalone core expands `rf-infra` with its own bus support by an amount `#3` quantifies.

## Reference slot cores and cut order (for smaller shared-die regions or standalone slots)

The area figures below (`1.22–5.70 mm²`) and `1` dedicated ring pad (`CS_N_RF`) assume the shared Run 3 die's existing `cc-infra` guarded force/sense bus (`9` taps) and shared SPI/clock pads (`5` taps). A **standalone** tape-out of any reference slot core must additionally own those `14` shared bus pads (placed in the pad ring outside `CORE_AREA`) and expand `rf-infra` with its own bus-support circuitry.

| Slot | Die (µm) | Core (µm) | Core area | 85% cap |
|---|---|---|---|---|
| Quarter `0p5x0p5` | 1936 × 2531 | 1052 × 1647 | 1.733 mm² | 1.473 mm² |
| Half `0p5x1` | 1936 × 5122 | 1052 × 4238 | 4.458 mm² | 3.789 mm² |
| Half `1x0p5` | 3932 × 2531 | 3048 × 1647 | 5.020 mm² | 4.267 mm² |
| Full `1x1` | 3932 × 5122 | 3048 × 4238 | 12.917 mm² | 10.979 mm² |

### Cumulative cut order, first cut first

Every cut removes a complete experiment row together with its on-die reference, strictly ordered by rising learning per area (`val/mm²`: `2.1 < 6.3 < 8.3 < 9.3 < 12.0 < 20.0 < 22.3 < 22.9`) while respecting prerequisites (verified by [`scripts/derive_spec_tables.py`](scripts/derive_spec_tables.py)). The rule for "fits" is a total (`RF + Arrays`) of at most `85%` of the target core/region, leaving `15%` for top-level routing and margin (chosen by this record, not derived). When issue `#3` replaces proposed areas with post-layout macro outlines, this cut order is re-derived by the same rising-`val/mm²` rule and any reorder is recorded in a later decision record rather than edited in place.

| Cut | Action (`val/mm²` dropped) | Rows kept | RF mm² | Arrays mm² | Total mm² | % of `1x1` | % of `1x0p5` | % of `0p5x1` | % of 4.25 mm² | % of `0p5x0p5` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | Stretch rows already dropped (stacked-metal line, 5 sites); uncut instrumented v1 + 3-site arrays | 16 | 3.36 | 2.34 | 5.70 | 44% | 114% | 128% | 134% | 329% |
| 2 | Drop `rf-def-rep3` (`2.1` — defect arrays 3 sites → 1 site, `0.78 mm²`) | 15 | 3.36 | 0.78 | 4.14 | 32% | 82% | 93% | 97% | 239% |
| 3 | Drop `rf-l-sweep` (`6.3` — 5 `RF-L` sweep spirals; keep base 4.5-turn LC osc) | 14 | 2.58 | 0.78 | 3.36 | 26% | 67% | 75% | 79% | 194% |
| 4 | Drop `rf-sub-far` (`8.3` — `RF-SUB` 200 & 500 µm; keep 50 & 100 µm) | 13 | 2.22 | 0.78 | 3.00 | 23% | 60% | 67% | 71% | 173% |
| 5 | Drop `rf-def-met` (`9.3` — `DEF-MC` & `DEF-MS` metal arrays; keep `DEF-GO` & `DEF-MIM`) | 12 | 2.22 | 0.18 | 2.40 | 19% | 48% | 54% | 56% | 139% |
| 6 | Drop `rf-tl` (`12.0` — `RF-TL` 1 & 3 mm lines) | 11 | 1.82 | 0.18 | 2.00 | 15% | 40% | 45% | 47% | 115% |
| 7 | Drop `rf-t-10v` (`20.0` — 10 V asymmetric FETs) | 10 | 1.54 | 0.18 | 1.72 | 13% | 34% | 39% | 40% | 99% |
| 8 | Drop `rf-v` (`22.3` — `RF-V` varactor-tuned LC osc & C–V) | 9 | 1.32 | 0.18 | 1.50 | 12% | 30% | 34% | 35% | 87% |
| 9 | Drop `rf-t-6v` (`22.9` — 6.0 V thick-oxide FETs) | 8 | 1.04 | 0.18 | 1.22 | 9% | 24% | 27% | 29% | 70% |

### Plans by target area

- **Shared Run 3 die (filled by experiment, `10.98 mm²` shared 85% cap): cut 2, stepping to cut 3 if `#3`'s per-section overhead exceeds the `0.027 mm²` margin (see Provisional fit)** — **`4.14 mm²`** (all 15 1-site rows: all 4 MOSFET voltage classes, all 8 RF families, and all 13 defect arrays at 1 site; fits alongside `antifuse` + `sel-reg` + `cryo-char` + `cp-hv` + `ef-2x2` at `10.95 / 10.98 mm²`), or **cut 1 (`5.70 mm²`)** if `cp-hv`/`ef-2x2` are omitted.
- **Standalone full slot (`1x1`, `12.917 mm²`): cut 1 (uncut)** — `5.70 mm²` (`44%`), all 16 rows including 3-site defect arrays.
- **Standalone half slot `1x0p5` (`5.020 mm²`, 85% cap `4.267 mm²`): cut 2** — `4.14 mm²` (`82%`), keeping all 15 1-site rows (`0` device families lost).
- **Standalone half slot `0p5x1` (`4.458 mm²`, 85% cap `3.789 mm²`) or fixed `4.25 mm²` box (`3.61 mm²` cap): cut 3** — `3.36 mm²` (`75%`, `79%`), keeping 14 rows (all 4 MOSFET voltage classes, all 8 RF families, and 1-site defect arrays; dropping only `rf-def-rep3` and `rf-l-sweep`).
- **Standalone quarter slot (`0p5x0p5`, `1.733 mm²`, 85% cap `1.473 mm²`): cut 9** — `1.22 mm²` (`70%`), keeping 8 rows: `rf-infra`, `rf-t-3v`, `rf-t-nvt`, `rf-cap`, `rf-r`, `rf-l-base`, `rf-sub-near`, and `rf-def-cap` (`DEF-GO` + `DEF-MIM` at 1 site, full `0.06 mm²` drawn area per array so detection-limit math is unchanged). It drops `rf-def-rep3`, `rf-l-sweep`, `rf-sub-far`, `rf-def-met`, `rf-tl`, `rf-t-10v`, `rf-v`, and `rf-t-6v`; the record of a quarter die states those unanswered questions plainly.
