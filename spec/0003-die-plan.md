# 0003 — Shared Run 3 experiment rows, reference slot cores, and cut order

Status: RATIFIED on merge

This record takes effect on merge after independent EE and market review and operator approval of the same revision. Core sizes are the requested `CORE_AREA` in the template slot files of `2AMLogic/gf180-ws-run3` (`librelane/slots/`), before grid snapping. All structure areas and learning scores below are **proposed** estimates ([structure-map.md](structure-map.md#footprints-and-pad-needs)); issue #3 replaces the area estimates with post-layout macro outlines before the 2026-12-13 freeze.

## Shared Run 3 die (filled by experiment, not by block)

Operator direction (2026-12-06, [gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6), `floorplan/experiments.csv`, `optimize.py`, packaged chip-on-board in [gf180-ws-run3#9](https://github.com/2AMLogic/gf180-ws-run3/pull/9)):

- The Run 3 `1x1` slot (`3932 × 5122 µm`, `12.917 mm²` core, `85%` fill cap = `10.98 mm²`, `56` signal pads) is shared across `antifuse`, `cryo-char`, `rf-char`, `charge-pump` and `efuse-otp`, and is filled **by experiment, not by block**, maximizing `(decides + novel + power) × ready` under the area and pad budgets. The earlier fixed block-level cut-8 proposal is withdrawn.
- **No probe station:** moving `rf-char` from 6-pad GSG probe frames to on-die instrumentation (CBCM, oscillators, detectors) eliminates all `636` on-wafer probe pads and shrinks the entire `rf-char` set by more than 3×: from `16.83 mm²` (uncut) / `10.89 mm²` (1-site full-slot cut) down to **`4.95 mm²` (uncut, 3-site defect arrays)** and **`3.39 mm²` (all RF families + 1-site defect arrays)**, using **`1` dedicated ring pad (`CS_N_RF`)** and `0` probe pads.

### Area levers (for future floorplan trades)

If post-layout #3 areas grow tighter than estimated, the main area levers in the on-die architecture are:
1. **Shared infrastructure (`rf-infra`, `0.18 mm²`, 1 ring pad):** one SPI slave, local break-before-make decoder, non-overlapping CBCM clock generator, gated 24-bit frequency counter, and guarded bus isolation switch serve every `rf-char` experiment.
2. **Shared on-die references per family:** one matched no-DUT CBCM reference branch serves each CBCM family (`RF-T` per device, `RF-M`, `RF-S`, `RF-V`, `RF-R`, `RF-TL`), and one DC `gm` replica + switched `ΔC_ref` CBCM reference serves all 6 `RF-L` LC oscillators (rather than duplicating a reference per DUT).
3. **Wide-pitch folded `RF-TL` routing (`0.32 mm²` for all 8 lines):** folding the 1 mm and 3 mm lines at `12 µm` pitch (`2 µm` line, `10 µm` gap) saves `> 5 mm²` over straight probed lines while preserving DC `R/len`, CBCM `C/len`, and RC ring delay.
4. **Inductor sweep (`rf-l-sweep`, `0.78 mm²`) and defect-array replication (`rf-def-rep3`, `1.56 mm²`):** these two rows account for `47%` (`2.34 / 4.95 mm²`) of the uncut area and separate cleanly as optional rows in `experiments.csv`.

## Proposed `rf-char` rows for `gf180-ws-run3` `floorplan/experiments.csv`

Schema matches `gf180-ws-run3#6` (`floorplan/experiments.csv`, `optimize.py`, `value = (decides + novel + power) × ready`). Every row has `frames = 0` (no on-wafer probe frames). Prerequisites enforce that no structure is placed without its shared readout infrastructure (`rf-infra` → `cc-infra` for the shared guarded force/sense bus) or its shared on-die reference (`rf-l-sweep` and `rf-v` require `rf-l-base`'s `gm` replica / fixed-MIM tank reference).

| `id` | `experiment` | `area_mm2` | `ring_pads` | `frames` | `decides` | `novel` | `power` | `ready` | `value` | `val/mm²` | `requires` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `rf-infra` | SPI slave (`CS_N_RF`), local select decoder, CBCM clock gen, 24-bit freq counter, guarded bus switch | 0.18 | 1 | 0 | 3 | 1 | 3 | 0.8 | 5.6 | 31.1 | `cc-infra` |
| `rf-t-3v` | `RF-T` 3.3 V `nfet_03v3`/`pfet_03v3` (16 DUTs): CBCM `Cgg`, DC `gm` (`fT`), loaded/unloaded delay rings (1-side & 2-side gate) | 0.16 | 0 | 0 | 3 | 3 | 2 | 0.8 | 6.4 | 40.0 | `rf-infra` |
| `rf-t-6v` | `RF-T` 6.0 V `nfet_06v0`/`pfet_06v0` (16 DUTs): CBCM `Cgg`, DC `gm` (`fT`), loaded/unloaded delay rings (1-side & 2-side gate) | 0.18 | 0 | 0 | 3 | 3 | 2 | 0.8 | 6.4 | 35.6 | `rf-infra` |
| `rf-cap` | `RF-M` (2 MIM) + `RF-S` (2 `cap_nmos_03v3` strong-inversion C–V) via CBCM with matched no-DUT refs | 0.08 | 0 | 0 | 3 | 2 | 3 | 0.9 | 7.2 | 90.0 | `rf-infra` |
| `rf-r` | `RF-R` (`npolyf_u`, `ppolyf_u`, `nplus_u`, `pplus_u`): 4-terminal Kelvin `R` + CBCM substrate `C` | 0.05 | 0 | 0 | 2 | 2 | 2 | 0.9 | 5.4 | 108.0 | `rf-infra` |
| `rf-tl` | `RF-TL` (`Metal4` & `Metal5`, 1 mm & 3 mm, shielded & unshielded, 8 lines): Kelvin `R/len`, CBCM `C/len`, ring delay | 0.32 | 0 | 0 | 2 | 2 | 2 | 0.8 | 4.8 | 15.0 | `rf-infra` |
| `rf-l-base` | `RF-L` base `Metal5` spiral (4.5 t, w=15 µm, `L≈4.0 nH`) LC osc + CBCM switched `ΔC_ref` + DC `gm` replica | 0.18 | 0 | 0 | 3 | 3 | 2 | 0.7 | 5.6 | 31.1 | `rf-infra` |
| `rf-l-sweep` | `RF-L` 5 sweep spirals (`L≈2.4–8.9 nH`, turns/width/spacing) LC oscillators | 0.78 | 0 | 0 | 2 | 3 | 2 | 0.7 | 4.9 | 6.3 | `rf-l-base` |
| `rf-v` | `RF-V` `cap_nmos_03v3_b` CBCM C–V (10 & 40 f) + varactor-tuned LC oscillator | 0.20 | 0 | 0 | 2 | 3 | 2 | 0.7 | 4.9 | 24.5 | `rf-l-base` |
| `rf-sub-near` | `RF-SUB` 50 & 100 µm baseline + DNW/guard pairs (4 pairs): on-die aggressor + calibrated power detector | 0.12 | 0 | 0 | 2 | 3 | 2 | 0.6 | 4.2 | 35.0 | `rf-infra` |
| `rf-sub-far` | `RF-SUB` 200 & 500 µm baseline + DNW/guard pairs (4 pairs): on-die aggressor + calibrated power detector | 0.36 | 0 | 0 | 2 | 2 | 1 | 0.6 | 3.0 | 8.3 | `rf-sub-near` |
| `rf-def-cap` | `DEF-GO` (`03v3`, `06v0`) + `DEF-MIM` (isolated bottom plates), 1 site (3 arrays, 48 sections, `0.18 mm²`) | 0.18 | 0 | 0 | 3 | 3 | 2 | 0.8 | 6.4 | 35.6 | `rf-infra` |
| `rf-def-met` | `DEF-MC` + `DEF-MS` (`Metal1`–`Metal5` combs & serpentines), 1 site (10 arrays, 160 sections, `0.60 mm²`) | 0.60 | 0 | 0 | 2 | 3 | 2 | 0.8 | 5.6 | 9.3 | `rf-infra` |
| `rf-def-rep3` | Defect arrays 2nd & 3rd sites (all 13 arrays, `0.78 → 2.34 mm²/die`, 3× tighter upper bound) | 1.56 | 0 | 0 | 1 | 1 | 2 | 0.8 | 3.2 | 2.1 | `rf-def-cap;rf-def-met` |
| **Total (1-site, 13 rows)** | All 8 RF families + `rf-infra` + 1-site defect arrays | **3.39** | **1** | **0** | — | — | — | — | **70.4** | **20.8** | — |
| **Total (uncut, 14 rows)** | All 8 RF families + `rf-infra` + 3-site defect arrays | **4.95** | **1** | **0** | — | — | — | — | **73.6** | **14.9** | — |

### Score justification (proposed, for `gf180-ws-run3#6` review)

- **`ready` reflects circuit simplicity before the 2026-12-13 freeze** (CBCM & DC first): simple passive CBCM/Kelvin (`rf-cap`, `rf-r`) = `0.9`; digital/CBCM/ring-oscillator/defect arrays (`rf-infra`, `rf-t-3v`, `rf-t-6v`, `rf-tl`, `rf-def-*`) = `0.8`; custom `Metal5` LC oscillators + prescaler (`rf-l-base`, `rf-l-sweep`, `rf-v`) = `0.7`; calibrated substrate power detector (`rf-sub-near`, `rf-sub-far`) = `0.6`.
- **`decides` / `novel`:** `rf-t-3v`, `rf-t-6v`, `rf-l-base`, and `rf-def-cap` score `3/3` because no public `GF180MCU-D` silicon data exists for 3.3 V / 6.0 V RF `fT`, thin `1.1 µm` `Metal5` spiral `Q`, or gate-oxide/MIM defect bounds, and each directly governs analog/RF circuit sizing. `rf-v` and `rf-sub-near` score `novel = 3` because the PDK ships no dedicated varactor or substrate-coupling model. `rf-def-rep3` scores `1/1` because 3 sites tighten the upper bound by 3× (`384 → 128 /cm²` at `N=1`) without enabling `0.1` vs `0.5 /cm²` separation.
- **`power`:** CBCM passives (`rf-cap`) score `3` (high SNR across every die, including cold); `rf-sub-far` scores `1` because `500 µm` coupling may fall near the detector noise floor.

### Shared Run 3 die fit check (against `gf180-ws-run3#6` @ `d59b2e03`)

- Existing non-`rf-char` core baseline in `experiments.csv`: `af-core` (`1.86 mm²`, 7 pads) + `sel-reg` (`0.50 mm²`, 1 pad) + `cc-infra` (`2.00 mm²`, 11 pads) + all 7 `cryo-char` specimen banks (`0.532 mm²`, 0 pads) = **`4.892 mm²`**, `19` signal pads.
- Adding all 13 1-site `rf-char` experiments (**`3.39 mm²`**, `1` pad `CS_N_RF`) brings the total to **`8.282 mm²`** (`20 / 56` signal pads) — leaving `2.70 mm²` under the `10.98 mm²` (`85%`) cap, enough to fit `cp-hv` (`0.99 mm²`, 2 pads) AND even `rf-def-rep3` (`1.56 mm²`, 0 pads) at **`10.832 mm²`** (`22 / 56` signal pads), OR `cp-hv` + `ef-2x2` (`0.93 mm²`, 2 pads) at **`10.202 mm²`** (`24 / 56` signal pads).
- Even against `gf180-ws-run3#6`'s `4.25 mm²` placeholder region (`1748 × 2434 µm`), all 13 1-site `rf-char` rows take **`3.39 mm²` (`79.8%`)**, fitting inside the `85%` (`3.61 mm²`) rule without dropping a single RF or defect family.

## Reference slot cores and cut order (for standalone slots or smaller regions)

| Slot | Die (µm) | Core (µm) | Core area | 85% cap |
|---|---|---|---|---|
| Quarter `0p5x0p5` | 1936 × 2531 | 1052 × 1647 | 1.733 mm² | 1.473 mm² |
| Half `0p5x1` | 1936 × 5122 | 1052 × 4238 | 4.458 mm² | 3.789 mm² |
| Half `1x0p5` | 3932 × 2531 | 3048 × 1647 | 5.020 mm² | 4.267 mm² |
| Full `1x1` | 3932 × 5122 | 3048 × 4238 | 12.917 mm² | 10.979 mm² |

### Cumulative cut order, first cut first

Every cut removes a complete experiment row together with its on-die reference, ordered by rising learning per area (`val/mm²`) while respecting prerequisites. The rule for "fits" is a total (`RF + Arrays`) of at most `85%` of the target core/region, leaving `15%` for top-level routing and margin (chosen by this record, not derived).

| Cut | Action | Rows kept | RF mm² | Arrays mm² | Total mm² | % of `1x1` | % of `1x0p5` | % of `0p5x1` | % of 4.25 mm² | % of `0p5x0p5` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | Stretch rows already dropped (stacked-metal line, 5 sites); uncut instrumented v1 + 3-site arrays | 14 | 2.61 | 2.34 | 4.95 | 38% | 99% | 111% | 116% | 286% |
| 2 | Drop `rf-def-rep3` (defect arrays 3 sites → 1 site, `0.78 mm²`) | 13 | 2.61 | 0.78 | 3.39 | 26% | 68% | 76% | 80% | 196% |
| 3 | Drop `rf-sub-far` (`RF-SUB` 200 & 500 µm; keep 50 & 100 µm) | 12 | 2.25 | 0.78 | 3.03 | 23% | 60% | 68% | 71% | 175% |
| 4 | Drop `rf-l-sweep` (5 `RF-L` sweep spirals; keep base 4.5-turn LC osc) | 11 | 1.47 | 0.78 | 2.25 | 17% | 45% | 50% | 53% | 130% |
| 5 | Drop `rf-def-met` (`DEF-MC` & `DEF-MS` metal arrays; keep `DEF-GO` & `DEF-MIM`) | 10 | 1.47 | 0.18 | 1.65 | 13% | 33% | 37% | 39% | 95% |
| 6 | Drop `rf-tl` (`RF-TL` 1 & 3 mm lines) | 9 | 1.15 | 0.18 | 1.33 | 10% | 26% | 30% | 31% | 77% |
| 7 | Drop `rf-v` (`RF-V` varactor-tuned LC osc & C–V) | 8 | 0.95 | 0.18 | 1.13 | 9% | 23% | 25% | 27% | 65% |

### Plans by target area

- **Standalone full slot (`1x1`, `12.917 mm²`): cut 1 (uncut)** — `4.95 mm²` (`38%`), all 14 rows including 3-site defect arrays.
- **Standalone half slot (`1x0p5` `5.020 mm²` or `0p5x1` `4.458 mm²`) or `4.25 mm²` Run 3 placeholder: cut 2** — `3.39 mm²` (`68%`, `76%`, `80%`), keeping all 8 RF families and all 13 defect arrays at 1 site (`0` device families lost; only defect-array site replication drops from 3 to 1).
- **Standalone quarter slot (`0p5x0p5`, `1.733 mm²`, 85% cap `1.473 mm²`): cut 6** — `1.33 mm²` (`77%`), keeping 9 rows: `rf-infra`, `rf-t-3v`, `rf-t-6v`, `rf-cap`, `rf-r`, `rf-l-base`, `rf-v`, `rf-sub-near`, and `rf-def-cap` (`DEF-GO` + `DEF-MIM` at 1 site, full `0.06 mm²` drawn area per array so detection-limit math is unchanged). It drops `rf-def-rep3`, `rf-sub-far`, `rf-l-sweep`, `rf-def-met`, and `rf-tl`; the record of a quarter die states those unanswered questions plainly. Cut 7 (`1.13 mm²`, `65%`) provides additional margin if #3 outlines grow.
