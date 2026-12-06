# Structure map (v1 — on-die instrumented)

Status: RATIFIED on merge

This record takes effect on merge after independent EE and market review and operator approval of the same revision. Every number marked **(proposed)** is a design proposal or an analytical/drawn-geometry estimate, not a measured or simulated result; numbers that require issue #3 circuit simulation and post-layout extraction name that dependency and are not ratified bounds until a later record cites those simulations. Nothing here claims that silicon or the PDK models will match simulation.

**Process option (pinned):** `GF180MCU-D` (`open_pdks` `f6eeac7`), 5 metal layers (`Metal1`–`Metal5`), `1.1 µm` (`tm11k`, nominal `40 mΩ/sq`) top metal `Metal5`, `2 fF/µm²` MIM option B (`cap_mim_2f0_m4m5_noshield`, Metal4–Metal5).

**Measurement approach (operator direction, 2026-12-06): no probe station — instrument on die.** Parts are measured packaged on the chip-on-board assembly ([gf180-ws-run3#9](https://github.com/2AMLogic/gf180-ws-run3/pull/9)) with nothing faster than digital (`CLK`, SPI) and DC leaving the die. Every RF question is answered by an on-die circuit (CBCM, DC `gm` + ring oscillators, LC oscillators, or on-die aggressor + victim power detector) read out as a frequency count over the shared SPI bus or a DC current/voltage over the shared guarded force/sense bus (or `gf180-current-adc` where current is too small for the bus). This removes all on-wafer RF probe pads, lets every packaged die be measured, and supports cryogenic and temperature-swept measurement where RF probing is impractical.

**What this loses, stated plainly:** no two-port S-parameters (`S11/S21/S12/S22`), no broadband small-signal model fit across frequency (no 0.1–10 GHz VNA sweep), no direct RF `fmax` or broadband `R_g` extraction, no GHz line `Z0`/skin-loss extraction, and no RF probe-pad S-parameters. Results are extracted quantities (`C`, quasi-static `fT = gm / (2π Cgg)`, loaded ring delay, `L`, `Q`, `R/len`, `C/len`, substrate coupling, varactor tuning) at the operating frequencies of the on-die circuits.

Questions come from the public characterization wish-list ([characterization-chip.md](https://github.com/deepai-org/svalbard/blob/main/docs/characterization-chip.md)); this repo links it and does not copy it. v1 addresses the subset of its section 1 (RF devices and passives) answerable by on-die instrumentation (excluding S-parameter broadband fits, noise parameters, RF pad S-parameters, and transformers/baluns) and its section 3 (defect-density arrays, as 95% upper bounds). Everything omitted is listed under [Out of scope for v1](#out-of-scope-for-v1).

Reuse choices are in [0002](0002-reuse.md), the shared Run 3 experiment rows and die plan in [0003](0003-die-plan.md), and the ratifiable rows in [0001](0001-rf-structure-list.md).

## README target-table disposition

| README row | Disposition |
|---|---|
| Die | Mapped: [0003](0003-die-plan.md) — shared Run 3 die filled by experiment (`gf180-ws-run3#6`), plus reference slot cores. |
| RF transistor set | Mapped: `RF-T` (`rf-t-3v` and `rf-t-6v`). Keeps all 4 devices (`nfet_03v3`, `pfet_03v3`, `nfet_06v0`, `pfet_06v0`), 3 W/L × 2 finger counts one-side gate contact + 2 custom-drawn both-side gate-contact points per device (8 geometries per device, 32 DUTs total), instrumented by CBCM `Cgg` + DC Kelvin `gm` (`fT`) + loaded/unloaded delay rings. |
| RF passive set | Mapped: `RF-L`, `RF-V`, `RF-M`, `RF-S`, `RF-R` via CBCM, LC oscillators, and Kelvin DC. |
| De-embedding | **Superseded by [On-die instrumentation and reference rule](#on-die-instrumentation-and-reference-rule)** (operator direction, 2026-12-06): on-wafer O/S/T probe dummies are replaced by an adjacent on-die reference per structure; a structure without its on-die reference is cut. |
| RF access | **Superseded** (operator direction, 2026-12-06): no GSG probe pads and no 0.1–10 GHz VNA band. Access is digital (`CLK` + shared SPI with `CS_N_RF`) and DC (shared guarded force/sense bus, optional `gf180-current-adc` tap). |
| Transmission lines | Mapped: `RF-TL` (`Metal4` and `Metal5`, 1 mm and 3 mm, shielded and unshielded, 8 wide-pitch folded lines) via DC Kelvin `R/len`, CBCM `C/len`, and line-loaded ring-oscillator delay. Stretch stacked-metal line dropped (no v1 question needs it). |
| Substrate coupling | Mapped: `RF-SUB` (`rf-sub-near` 50/100 µm, `rf-sub-far` 200/500 µm), baseline vs. `p+` guard ring + deep n-well together (8 pairs) via on-die aggressor + calibrated victim power detector. Guard-ring-alone and deep-n-well-alone dropped for area; the combined case answers whether isolation helps at all. |
| Metal defect arrays | Mapped: `DEF-MC`, `DEF-MS` (unchanged DC method). |
| Capacitor defect arrays | Mapped: `DEF-GO`, `DEF-MIM` (unchanged DC method; isolated per-section bottom plates on `DEF-MIM`). |
| Site replication | Mapped: 1 site (`0.78 mm²`) in the default shared Run 3 / half-slot plans (`rf-def-cap` + `rf-def-met`), with 3-site replication (`2.34 mm²`, `rf-def-rep3`) as an explicit experiment row in [0003](0003-die-plan.md). RF structures are not site-replicated in v1 (area), so RF results carry no within-die spread. 5-site stretch dropped. |
| Verification | Not a structure. Updated in [0001](0001-rf-structure-list.md) row `R6` for shared Run 3 macro delivery (`GDS`, `LEF`, netlist, GDS hash); standalone shuttle precheck applies only to a standalone tape-out. |

## On-die instrumentation and reference rule

**The rule replacing probe-frame de-embedding dummies:** every instrumented structure ships with its matched **on-die reference** placed adjacent in the same local environment and switched through matched routing. A structure without its on-die reference is not done and is cut. Probe-frame and pad-parasitic acceptance items are dropped (operator direction, 2026-12-06).

1. **Charge-Based Capacitance Measurement (CBCM)** — used for `RF-T` `Cgg`, `RF-M`, `RF-S`, `RF-V` C–V, `RF-R` `C_sub`, `RF-TL` `C/len`, and `RF-L`'s reference capacitor `ΔC_ref`:
   - Each CBCM cell uses a non-overlapping-clock (`φ1`, `φ2`, eliminating shoot-through) pseudo-inverter pair driven from a programmable divide-down of `CLK` (e.g. `1–20 MHz`, selectable `/1…/16` in `RF-INFRA`).
   - **On-die reference:** an identical adjacent **no-DUT reference branch** (same pseudo-inverter sizing, clock buffers, routing geometry, and supply-sense tap, with the DUT omitted). Subtracting average supply currents gives `C_DUT = (I_DUT − I_REF) / (V_DD · f_CBCM)`, canceling driver switching charge, interconnect capacitance up to the DUT node, and common-mode switch leakage.
   - **Readout & floor:** `I_DUT` and `I_REF` are measured as DC currents through the shared guarded force/sense bus (`F1–F4, S1–S4, GUARD`), or routed to `gf180-current-adc` when placed for sub-microamp branches. At `V_DD = 3.3 V` and `f_CBCM = 10 MHz`, `100 fF` draws `3.30 µA` (`330 nA` at `1 MHz`), orders of magnitude above nanoamp bus leakage (`#3` verifies exact currents and bus/ADC margins across corners).
2. **DC Kelvin `gm` / `R` + loaded ring oscillators** — used for `RF-T` (`fT` and switching delay), `RF-TL` (line delay and `R/len`), and `RF-R` (`R`):
   - `fT = gm / (2π Cgg)` combines 4-terminal DC Kelvin `gm` (on the shared guarded bus) with CBCM `Cgg` on matched geometries (explicitly a **quasi-static** extraction, not a multi-GHz `|h21|` roll-off measurement).
   - **On-die reference for delay rings:** an identical **unloaded reference ring oscillator** (same stage count, inverter sizing, and `cryo-char`-style ripple divider) right beside each loaded ring (`RF-T` gate-loaded rings and `RF-TL` line-loaded rings), so `Δt_d = 1/(2 N f_loaded) − 1/(2 N f_ref)` isolates DUT/line RC delay from process variation.
3. **LC oscillators with switched `ΔC_ref` and DC `gm` replica** — used for `RF-L` (`L` and `Q`) and `RF-V` (varactor RF tuning):
   - Each spiral drives a differential cross-coupled `nfet_03v3` LC oscillator with a local high-speed prescaler feeding a `cryo-char`-style ripple divider and `RF-INFRA`'s gated 24-bit frequency counter (read over `SPI_MISO`).
   - **On-die references:** (a) a switched MIM reference capacitor step `ΔC_ref` inside the tank, whose exact capacitance is measured on die by a matched CBCM cell — measuring `f_1` (base `C_0`) and `f_2` (`C_0 + ΔC_ref`) yields `L = (1/(2π f_2)² − 1/(2π f_1)²) / ΔC_ref` without trusting any transistor parasitic capacitance model; (b) a **DC replica of the cross-coupled transistor pair** on the guarded force/sense bus to measure `gm(I_bias)` directly on silicon so tank startup current `I_start` (swept on the DC bus until the frequency counter transitions from `0` to oscillating) gives `R_p ≈ 2 / gm(I_start)` and `Q ≈ R_p / (ω_0 L)`. For `RF-V`, the fixed-MIM `RF-L` base oscillator serves as the untuned reference tank.
4. **On-die substrate aggressor and calibrated victim power detector** — used for `RF-SUB`:
   - A selectable CMOS oscillator/buffer drives an `n+` diffusion aggressor contact at known frequency (`~100–500 MHz`, counted by `RF-INFRA`) and `3.3 V` swing; an adjacent victim `n+` contact feeds a local square-law/envelope power detector producing a DC voltage/current on the guarded bus.
   - **On-die references:** (a) **aggressor-off DC baseline** (identical detector read with aggressor disabled, canceling DC offset and leakage); (b) **known-input detector calibration path** (a switched capacitive/resistive attenuator injecting a known fraction of the aggressor drive directly into the detector input at the exact aggressor frequency).
5. **Defect-array open/short bus references** — used for `DEF-MC`, `DEF-MS`, `DEF-GO`, `DEF-MIM`:
   - Open-bus reference code (all array switches off) measures guarded-bus + selector switch leakage floor, and a Kelvin short code bounds series resistance, matching `gf180-cryo-char`'s calibration discipline.

**Simulation verification (issue #3, proposed):** no circuit simulation exists yet. Issue #3 builds the ngspice/xyce benches that verify measurability (CBCM `ΔI` vs. bus/ADC floor, LC startup margin across PVT, prescaler toggle speed, victim detector sensitivity, oxide/MIM screening bias and selector leakage floor) before layout freeze.

## Instrumented RF structures

IDs are final; areas are **proposed** estimates (including local switches, active instrumentation circuits, keepout, and adjacent on-die references) to be replaced by #3 post-layout macro outlines.

| ID | Question answered | PDK device / geometry | Dimensions and counts | On-die method | On-die reference | Readout path | Area (proposed) |
|---|---|---|---|---|---|---|---|
| `RF-INFRA` | Shared control, timing, frequency counting, and guarded bus isolation for all `rf-char` experiments | `gf180-antifuse` 16-bit SPI slave (`CS_N_RF`), local break-before-make select decoder, programmable CBCM non-overlapping clock gen (`/1…/16` of `CLK`), gated 24-bit frequency counter, `cryo-char`-style guarded bus isolation switch | 1 shared block (`~260` local select codes covering 208 1-site defect sections + RF cells; expandable to `680` if 3-site) | Digital control + gated cycle count against `CLK`; break-before-make analog muxing | Open-bus reference code + known `CLK` self-test count | Shared `SPI_SCLK/MOSI/MISO`, `CLK`, `RST_N`, **`CS_N_RF` (1 ring pad)**; north `F1–F4, S1–S4, GUARD` tap; optional `gf180-current-adc` tap | `0.18 mm²` |
| `RF-T` (`rf-t-3v`, `rf-t-6v`) | What are quasi-static `fT = gm / (2π Cgg)` and loaded switching delay (including 1-side vs. both-side gate contact) of 3.3 V and 6.0 V nFET/pFETs? | `nfet_03v3` / `pfet_03v3` (`L = 0.28 µm`, `PL.2`) and `nfet_06v0` (`L = 0.70 µm`, `PL.2`) / `pfet_06v0` (`L = 0.55 µm`, `PL.2`). Both-side gate contacts are custom-drawn (PDK pcell only offers top/bottom/alternating) | Per-finger `W = 5, 10, 20 µm` × `nf = 8, 32` one-side gate contact (6 pts/dev) + 2 both-side pts/dev (`5 µm × 8` and `20 µm × 32`): 8 geometries/dev, 16 DUTs in `rf-t-3v` and 16 DUTs in `rf-t-6v` (32 DUTs total), plus 21-stage delay rings | CBCM `Cgg(Vgs)` (`I ≈ 1.8–29 µA` @ 10 MHz) + 4-terminal DC Kelvin `gm(Vgs, Vds)` → `fT = gm/(2π Cgg)`; loaded ring oscillators (1-side vs. both-side gate load) for switching delay | Adjacent matched no-DUT CBCM branch per device type (4 refs) + unloaded reference ring oscillator per supply domain (2 refs) | DC `I_DUT/I_REF` & Kelvin `I-V` on guarded bus (optional `current-adc`); divided ring counts over `SPI_MISO` | `0.16 mm²` (`3V`) + `0.18 mm²` (`6V`) = `0.34 mm²` |
| `RF-L` (`rf-l-base`, `rf-l-sweep`) | What `L` and `Q` does `GF180MCU-D`'s `1.1 µm` (`40 mΩ/sq`) `Metal5` octagonal spiral with `Metal4` underpass achieve across turns, width, and spacing? | Custom `Metal5` octagonal spiral + `Metal4` (`90 mΩ/sq`) underpass + multi-via `Via4` array (no PDK inductor primitive/pcell exists in `gf180mcuD`), inside a differential cross-coupled `nfet_03v3` LC oscillator with `50 µm` keepout | Base `L1`: `4.5` turns, `w = 15 µm`, `s = 4 µm`, `d_in = 100 µm` (`d_out = 263 µm`, modified-Wheeler `L ≈ 4.0 nH`, `R_dc ≈ 8.8 Ω`, `f_osc ≈ 1.8 GHz` w/ `2.0 pF` MIM tank, `Q_dc ≈ 5.1`, `R_p ≈ 227 Ω`). One-at-a-time sweep (`L2`–`L6`): turns `3.5 / 6.5`, width `10 / 20 µm`, space `2 µm` (6 spirals total; `L ≈ 2.4–8.9 nH`, `f_osc ≈ 1.4–2.1 GHz`, `Q_dc ≈ 4.0–6.0`, `R_p ≈ 146–413 Ω`, analytical estimates) | Differential LC oscillator per spiral: switched `ΔC_ref` two-frequency `L` extraction; tail-bias `I_bias` sweep to oscillation onset `I_start` for `R_p ≈ 2/gm(I_start)` and `Q` | CBCM-measured switched MIM step `ΔC_ref` (with no-DUT CBCM ref) + DC replica of the cross-coupled pair for silicon `gm(I_bias)` calibration | Divided oscillation count over `SPI_MISO`; tail `I_bias` sweep and `gm`-replica DC on guarded bus | `0.18 mm²` (`L1` + refs) + `0.78 mm²` (`L2`–`L6`) = `0.96 mm²` |
| `RF-V` (`rf-v`) | What C–V tuning range and RF oscillator tuning ratio does an accumulation-mode MOS varactor achieve, and does GHz LC tuning match MHz CBCM C–V? | `cap_nmos_03v3_b` (accumulation-mode NMOS-in-nwell; `gf180mcuD.tech:105` notes GF provides no separate varactor model and line 4119 maps `nvaractor` to `cap_nmos_03v3_b`, model `0.925–3.991 fF/µm²`, ~4.3:1) | Multi-finger `1 µm × 5 µm` fingers (`DF.1c`): CBCM C–V cells at 10 fingers (`50 µm²`, `~0.046–0.20 pF`) and 40 fingers (`200 µm²`, `~0.185–0.80 pF`), plus 1 varactor-tuned LC oscillator (base `L1` spiral + differential 40-finger varactors + `~1.5 pF` fixed MIM, `~1.5–1.9 GHz`) | CBCM `C(V_ctrl)` (`I ≈ 1.5–26 µA` @ 10 MHz) + varactor-tuned LC oscillator `f(V_ctrl)` | Matched no-DUT CBCM branch + fixed-MIM `RF-L` base oscillator (`rf-l-base`) as untuned reference tank | `V_ctrl` and CBCM current on guarded bus; divided oscillation count over `SPI_MISO` | `0.20 mm²` |
| `RF-M` (in `rf-cap`) | What are the area capacitance density and size scaling of the `2 fF/µm²` MIM capacitor? | `cap_mim_2f0_m4m5_noshield` (`Metal4`–`Metal5`) | `10 × 10 µm` (`0.20 pF`) and `25 × 25 µm` (`1.25 pF`): 2 DUTs (`ΔI ≈ 6.6` and `41.3 µA` @ 10 MHz; no self-resonance issue at MHz CBCM frequencies) | CBCM pseudo-inverter pair | Adjacent matched no-DUT CBCM reference branch | DC `I_DUT`, `I_REF` on guarded bus (optional `current-adc` at low `f_CBCM`) | `0.04 mm²` |
| `RF-S` (in `rf-cap`) | What are the capacitance density and bias curve of `cap_nmos_03v3` in **strong inversion** and depletion? | `cap_nmos_03v3` (inversion-mode NMOS capacitor; model `tanh(6.25 V − 3.9375)` transitions near `V ≈ 0.63 V ≈ Vth` to strong-inversion plateau `3.98 fF/µm²`, not accumulation) | Gate area `10 × 10 µm` (`~0.40 pF`) and `25 × 25 µm` (`~2.49 pF`), drawn as multi-finger `L = 1 µm` fingers with source/drain straps at both ends (lowers distributed channel RC so the cap settles within a CBCM half-cycle) | CBCM with bottom-plate/body DC bias swept on `F2/S2` (`ΔI ≈ 13.1` and `82.2 µA` @ 10 MHz) | Adjacent matched no-DUT CBCM reference branch | DC `I_DUT`, `I_REF` & bias sweep on guarded bus | `0.04 mm²` |
| `RF-R` (`rf-r`) | What are the DC sheet resistance (with head resistance separated) and substrate parasitic capacitance of the four unsalicided (`_u`) resistor types? | Unsalicided `npolyf_u`, `ppolyf_u`, `nplus_u`, `pplus_u` (salicided `_s` not drawn) | Scaled `W × L` targeting `~1 kΩ` (including `sm141064.ngspice` `rt1`/`rt2` 1 µm heads and `r_dw`, keeping head R `< 2%` and `C_sub ≥ 99 fF`): `npolyf_u` `20 × 60 µm` (`937 Ω`, `C_sub ≈ 106 fF`), `ppolyf_u` `20 × 56 µm` (`989 Ω`, `C_sub ≈ 99 fF`), `nplus_u` `6 × 95 µm` (`941 Ω`, `C_sub ≈ 552 fF`), `pplus_u` `6 × 32 µm` (`1,013 Ω`, `C_sub ≈ 181 fF`): 4 DUTs | 4-terminal DC Kelvin `R` + CBCM substrate capacitance `C_sub` (both resistor terminals tied to CBCM test node; `ΔI ≈ 3.3–18.2 µA` @ 10 MHz) | Matched no-DUT CBCM reference branch + Kelvin bus short ref | DC Kelvin `I-V` and CBCM current on guarded bus | `0.05 mm²` |
| `RF-TL` (`rf-tl`) | What are DC `R/mm`, CBCM `C/mm`, and loaded propagation delay of `Metal4` and `Metal5` lines, with and without a ground shield? | `Metal4` (`90 mΩ/sq`) and `Metal5` (`40 mΩ/sq`), conductor width `w = 2.0 µm`, wide-pitch folded meander (`12 µm` pitch, `10 µm` gap ≥ `5w` to suppress inter-leg coupling); shielded variant over continuous `Metal2` ground plane + flanking `4 µm` ground rails vs. unshielded over substrate | `1.0 mm` (`~0.012 mm²` each) and `3.0 mm` (`~0.036 mm²` each) × 2 metals × shielded/unshielded = 8 lines | 4-terminal DC Kelvin `R` (`ΔR = R_3mm − R_1mm` cancels contacts); CBCM `C` (`ΔC = C_3mm − C_1mm`, `~100–300 fF`); line-loaded ring oscillators for RC propagation delay | Matched no-line CBCM branch + unloaded reference ring oscillator + `3 mm − 1 mm` length difference | DC Kelvin & CBCM on guarded bus; divided ring counts over `SPI_MISO` | `0.32 mm²` |
| `RF-SUB` (`rf-sub-near`, `rf-sub-far`) | How much switching noise couples through the substrate vs. spacing (`50–500 µm`), and how much attenuation does a guard ring + deep n-well give? | `10 × 10 µm` `n+` diffusion aggressor contact (driven by selectable `~100–500 MHz` `3.3 V` CMOS oscillator/buffer) and identical `10 × 10 µm` `n+` victim contact feeding a local square-law/envelope power detector; isolated victims surrounded by `p+` guard ring + deep n-well, each pair placed with an unobstructed line of sight | Spacings `50, 100 µm` (`rf-sub-near`, 4 pairs) and `200, 500 µm` (`rf-sub-far`, 4 pairs), baseline and isolated: 8 pairs total | On-die aggressor tone + victim DC power detector output vs. spacing and guard type | Aggressor-off DC baseline (offset/leakage cancel) + switched capacitive/resistive **known-input calibration path** injecting a known fraction of the aggressor drive into the victim detector | Victim detector DC voltage/current on guarded bus; aggressor frequency counted via `SPI_MISO` | `0.12 mm²` (`near`) + `0.36 mm²` (`far`) = `0.48 mm²` |
| **Total RF** | All 8 RF families + `RF-INFRA` | — | 64 RF DUTs + `RF-INFRA` + all on-die references | — | — | 1 ring pad (`CS_N_RF`), 0 probe pads | **`2.61 mm²`** |

**`RF-T` geometry cut (from the README row):** the full cross-product is `4 devices × 3 W/L × 2 finger counts × 2 gate contacts = 48`. v1 keeps all `6` one-side points per device plus `2` custom-drawn both-side points per device (smallest `5 µm × 8` and largest `20 µm × 32`): `8` per device, `32` DUTs total, paired with loaded/unloaded delay rings.

## Footprints and pad needs

All areas are **proposed** estimates from drawn/analytical sizing before #3 post-layout extraction. Combined with the defect arrays below:
- **All RF + 1-site defect arrays (13 experiment rows in [0003](0003-die-plan.md)):** `2.61 + 0.78 =` **`3.39 mm²`** (`79.8%` of `gf180-ws-run3#6`'s `4.25 mm²` placeholder).
- **All RF + 3-site defect arrays (uncut, 14 experiment rows):** `2.61 + 2.34 =` **`4.95 mm²`** (`38.3%` of a standalone `1x1` core).

### Pad needs for the shared Run 3 die (`gf180-ws-run3#6`, proposed)

| Need | Count | Type | Note |
|---|---:|---|---|
| On-wafer RF probe pads | **0** | none | No probe station; all RF experiments are instrumented on die (operator direction, 2026-12-06). |
| Dedicated ring pads | **1** | digital bidir (`CS_N_RF`, south edge) | Taken from the 28 spare signal pads in `gf180-ws-run3#6` `floorplan/pads.csv` (5 spare on south). Needed because (a) `cryo-char`'s `rtl/selector.v` (`wire [8:0] code`) leaves only `137` free primary codes (`< 208` 1-site defect sections), and (b) `rf-char` reads back its 24-bit frequency counter and programs CBCM/oscillator/detector modes over SPI. |
| Shared digital bus taps | 5 (already placed) | `CLK`, `RST_N`, `SPI_SCLK`, `SPI_MOSI`, `SPI_MISO` | Reuses `gf180-antifuse` 16-bit SPI mode-0 frame format; tri-states `SPI_MISO` unless `CS_N_RF` is low. |
| Shared measurement bus taps | 9 (already placed) | north `F1–F4`, `S1–S4`, `GUARD` (DC, guarded) | Joins via an off-and-guarded isolation switch (`cryo-char` `layout/selection/` discipline) on `rf-char`'s north edge. `cryo-char` bus-loading bounds must be recomputed with `rf-char`'s off-state switch attached. |
| Optional `gf180-current-adc` tap | 0 ring pads (internal) | internal analog mux tap | Optional low-current path for small-capacitance CBCM or low-leakage oxide/MIM array screening if `gf180-current-adc` is placed on the die; guarded bus remains the primary path. |

## Defect arrays

Unchanged DC measurement method through the shared guarded force/sense bus (and optional `gf180-current-adc` tap), addressed by `RF-INFRA`'s local decoder. Array areas are **drawn** array areas, not critical areas (`A_c < A_drawn`); every density bound below is quoted per drawn area.

| ID | Question answered (upper-bound scope) | Geometry & DRC basis (`GF180MCU-D`) | Drawn area per array per site | Sections | Answering measurement |
|---|---|---|---|---:|---|
| `DEF-MC` (×5) | What 95% upper bound on adjacent-line short density (and what gross systematic shorts) occur on each metal? (Cannot separate `0.1` from `0.5 /cm²`.) | Interdigitated comb, `Metal1`–`Metal5` at minimum DRC width/space: `M1` `0.23/0.23 µm` (`M1.1/M1.2a`), `M2`–`M4` `0.28/0.28 µm` (`M2.1–M4.2a`), `M5` `0.44/0.46 µm` (`MT.1/MT.2a`) | `0.06 mm²` (proposed) | 16 (`3,750 µm²` each) | DC leakage between combs per section against open-bus reference; a short is a failed section |
| `DEF-MS` (×5) | What 95% upper bound on line-open density (and what gross systematic opens) occur on each metal? (Cannot separate `0.1` from `0.5 /cm²`.) | Serpentine, `Metal1`–`Metal5` at minimum DRC width/space above | `0.06 mm²` (proposed) | 16 (`3,750 µm²` each) | 4-terminal DC series resistance per section against Kelvin short reference; an open is a failed section |
| `DEF-GO` (×2) | What 95% upper bound on gate-oxide defect density occurs on thin (`3.3 V`) and thick (`6.0 V`) oxides? (Cannot separate `0.1` from `0.5 /cm²`.) | `cap_nmos_03v3` and `cap_nmos_06v0` moscap arrays, finger width `≥ 1 µm` (`DF.1c`, [0002](0002-reuse.md)) | `0.06 mm²` oxide each | 16 (`3,750 µm²` each) | DC leakage at #3 screening bias per section against open-bus/selector floor |
| `DEF-MIM` (×1) | What 95% upper bound on MIM dielectric defect density occurs on `2 fF/µm²` MIM? (Cannot separate `0.1` from `0.5 /cm²`.) | `cap_mim_2f0_m4m5_noshield` (`Metal4`–`Metal5`), 16 sections of `3,750 µm²` each with **isolated per-section `Metal4` bottom plates** (unit plates `≥ 25 µm²` per `MIMTM.8a`; each section `3,750 µm² < 10,000 µm²` satisfies both `MIMTM.8b` and `MIMTM.11`) | `0.06 mm²` | 16 (`3,750 µm²` each) | DC leakage at #3 screening bias per section against open-bus/selector floor |

**Site totals and screening floor:**
- **1 site** (`rf-def-cap` `0.18 mm²` + `rf-def-met` `0.60 mm²`): `13` arrays × `16` sections = `208` sections, **`0.78 mm²`** drawn area (`0.30 mm²` combs, `0.30 mm²` serpentines, `0.18 mm²` oxide + MIM).
- **3 sites** (adding `rf-def-rep3` `1.56 mm²`): `624` sections, **`2.34 mm²`** drawn area (`0.90 mm²` combs, `0.90 mm²` serpentines, `0.54 mm²` oxide + MIM).
- **Screening bias & selector leakage floor (proposed, #3):** the bias used for `DEF-GO` and `DEF-MIM` screening is not set here (`0002` supplies only device choices and `DF.1c` minimum width). Issue #3's bench sets the bias from the cells' leakage/breakdown curves and establishes the selector leakage floor — necessary because `gf180-cryo-char` `spec/0001` T4 discloses that the reference switch exceeds its `5 fA` target (and pad clamp currents reach `~107 pA` hot), so an array leakage reading is valid only above the measured open-bus/selector floor (or through `gf180-current-adc` if placed).

**Detection limit (95% Poisson upper bound per drawn area):** with zero failures over total drawn area `A` (in `cm²`) pooled across `N` dies, a Poisson model gives `D_95 = −ln(0.05) / (A·N) ≈ 3.0 / (A·N)` per `cm²` at 95% confidence (`−ln(0.05) = 2.9957`; Poisson reasoning, 95% level chosen by this record). Note that the wish-list's `0.1` and `0.5 /cm²` are per **critical** area (`A_c < A_drawn`), not drawn area, so critical-area bounds are higher by `A_drawn / A_c` and require proportionally more dies.

| Pool | Per-die drawn area (1 site / 3 sites) | 1-site: `N = 1` / `100` / `1000` | 3-site: `N = 1` / `100` / `1000` |
|---|---|---|---|
| One class (e.g. `Metal3` comb) | `0.06` / `0.18 mm²` | `4,993` / `49.9` / `4.99 /cm²` | `1,664` / `16.6` / `1.66 /cm²` |
| All metal combs (`M1`–`M5`) | `0.30` / `0.90 mm²` | `999` / `9.99` / `0.999 /cm²` | `333` / `3.33` / `0.333 /cm²` |
| All metal combs + serpentines | `0.60` / `1.80 mm²` | `499` / `4.99` / `0.499 /cm²` | `166` / `1.66` / `0.166 /cm²` |
| All 13 arrays | `0.78` / `2.34 mm²` | `384` / `3.84` / `0.384 /cm²` | `128` / `1.28` / `0.128 /cm²` |

**Can `0.1 /cm²` and `0.5 /cm²` be told apart?** Expected defect counts over total area `A` (`cm²`) are `0.1·A` and `0.5·A`. An equal-prior minimum-error Poisson threshold gives (computed for this record):

| `A` (`cm²`) | Expected at `0.1` | Expected at `0.5` | Best threshold | Error if `0.1` | Error if `0.5` |
|---:|---:|---:|---:|---:|---:|
| 1 | 0.10 | 0.50 | 0 | 0.095 | 0.607 |
| 5 | 0.50 | 2.50 | 1 | 0.090 | 0.287 |
| 10 | 1.00 | 5.00 | 2 | 0.080 | 0.125 |
| 15 | 1.50 | 7.50 | 3 | 0.066 | 0.059 |

Both errors fall near `6%` only at about **`15 cm²`** (`1,500 mm²`) of pooled area:
- At **1 site (`0.78 mm²/die`, default shared-die plan)**: **`~1,920` dies** pooled across all 13 arrays, or **`~2,500` dies** for metal only (`0.60 mm²/die`).
- At **3 sites (`2.34 mm²/die`, uncut plan)**: **`~640` dies** pooled across all 13 arrays, or **`~830` dies** for metal only (`1.80 mm²/die`).
- Because `A_c < A_drawn`, separating `0.1` vs. `0.5 /cm²` per **critical** area requires even more dies (`A_drawn / A_c` times higher).

**Conclusion:** a single array class cannot separate `0.1` from `0.5 /cm²` at any plausible die count, and pooling across classes requires an unsupported equal-density assumption. The v1 arrays detect gross systematic defects and set a 95% upper bound on density; **the wish-list's dead-chip-rule (`0.1` vs. `0.5 /cm²`) question is unanswered by v1.**

## Reuse

See [0002](0002-reuse.md): `gf180-cryo-char` ring-oscillator/divider/selection architecture and guarded bus, `gf180-antifuse` 16-bit SPI frame format and MOSCAP rules, optional `gf180-current-adc` tap, and the `gf180-ws-run3` shared `1x1` die frame.

## Die plan

See [0003](0003-die-plan.md): 14 fine-grained `rf-char` experiment rows for `gf180-ws-run3#6` `floorplan/experiments.csv`, shared-die fit check, reference slot cores, and Cuts 1–7.

## Out of scope for v1

| Item | Why |
|---|---|
| Two-port S-parameters, broadband small-signal model fit, direct `fmax` and broadband `R_g` | Dropped with the probe station (operator direction, 2026-12-06); packaged COB measurement uses on-die circuits (CBCM, oscillators, detectors) with only digital and DC off-die. |
| On-wafer RF probe pads, bond-pad S-parameters, pad return loss, ESD diode RF C–V | No RF probe pads exist on the die; packaged COB pad/bondwire characterization is outside v1's on-die instrumentation scope. |
| Transformers and baluns | Not required by v1's wish-list questions; on-die LC oscillators measure single-spiral `L` and `Q` first, while coupled-coil transformers require additional area and differential coupling calibration. |
| Power delivery and package | Needs package-level power-integrity benches and is outside v1's on-die device questions. |
| Regulator and oscillator calibration blocks | The wish-list's blocks use another project's custom cells, which are not available here. |
| Noise parameters (including induced gate noise) | Needs a noise bench and source-pull; on-die CBCM/oscillator circuits do not measure RF noise figures or induced gate noise. |
| ESD and latch-up | Destructive; needs dedicated pad sets and test equipment outside v1. |
| Antenna damage | Needs plasma-charging gates and a separate layout pattern; no v1 question needs it. |
| Thermal pairs | Needs heater and sensor calibration outside v1. |
| Any structure needing another project's custom cells | Not available to this repo ([CLAUDE.md](../CLAUDE.md)). |
| Stacked-metal line, 5-site replication, guard-ring-only / deep-n-well-only substrate splits | Dropped for area; see the disposition table. |
