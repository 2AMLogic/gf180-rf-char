# Structure map (v1)

Status: proposed

This is the structure list for issue #2. Every number marked **(proposed)** is a design proposal or an estimate from drawn geometry, not a measured or simulated result. Numbers that need the two-port benches and structure generators of issue #3 name that dependency. Nothing here says the silicon, or the PDK models, will match a simulation.

Questions come from the public characterization wish-list ([characterization-chip.md](https://github.com/deepai-org/svalbard/blob/main/docs/characterization-chip.md)); this repo links it and does not copy it. v1 covers its section 1 (RF devices and passives) except noise parameters, which are out of scope below, and its section 3 (defect-density arrays). Everything else is listed under [Out of scope](#out-of-scope-for-v1).

Reuse choices are in [0002](0002-reuse.md), the die plan in [0003](0003-die-plan.md), the ratified rows in [0001](0001-rf-structure-list.md).

## README target-table disposition

| README row | Disposition |
|---|---|
| Die | Mapped: [0003](0003-die-plan.md). |
| RF transistor set | Mapped: RF-T. Cut to 2 gate-contacted-both-sides points per device (below), 8 in total; every device keeps 3 W/L and 2 finger counts. |
| RF passive set | Mapped: RF-L, RF-V, RF-M, RF-S, RF-R. |
| De-embedding | Mapped: [RF pad frame and de-embedding](#rf-pad-frame-and-de-embedding). |
| RF access | Mapped: same section. Stretch band (0.1–10 GHz) is the intended band, not a claim. |
| Transmission lines | Mapped: RF-TL. The stretch-goal stacked-metal line is dropped: no question in v1 needs it. |
| Substrate coupling | Mapped: RF-SUB, partly. v1 tests baseline against guard ring plus deep n-well together. Guard ring alone and deep n-well alone are dropped to fit the die; the combined case answers whether isolation helps at all. |
| Metal defect arrays | Mapped: DEF-MC, DEF-MS. |
| Capacitor defect arrays | Mapped: DEF-GO, DEF-MIM. |
| Site replication | Mapped: up to three sites per die for every DC-measured structure (the defect arrays); the full-slot plan cuts this to one site ([0003](0003-die-plan.md), cut 4). RF structures are not replicated in v1 (area). The 5-site stretch is dropped. RF results therefore carry no within-die spread. |
| Verification | Not a structure. Kept as the delivery gate in [0001](0001-rf-structure-list.md) row R6. |

## RF pad frame and de-embedding

**Frame (proposed).** Ground-signal-ground probe pads at 100 µm pitch, top metal (Metal5) pads about 60 × 60 µm. Every frame is a two-port frame: two GSG sites facing each other, 6 probe pads, about 0.28 × 0.32 mm (0.0896 mm², called 0.09 mm² below). There are no one-port frames: a one-port frame cannot carry a thru, so the capacitors RF-M and RF-S are measured as two-port shunt structures (DUT from the through-path signal to ground). A DUT that needs a longer pad-to-pad length (RF-TL, RF-SUB) keeps the same pad frame and the same 0.28 mm width and gets its own length, listed under [Footprints](#footprints-and-pad-count). The pitch must match a probe the measurement lab has; that is an open question for the operator, not settled here.

**De-embedding method (proposed).** Open-short two-step as the primary method. The thru dummy is a validity check: after de-embedding, the thru must show the line it physically is, or the frame is not trusted. Length pairs on RF-TL support a line-difference extraction.

**Dummies.** Each frame class carries an open (pads, no DUT), a short (DUT replaced by a short at the DUT reference plane) and a thru (pads joined by the through path of the same length and metal as the DUT zone), all in the identical pad frame and orientation. One O/S/T set serves one class of DUTs that share the same frame and routing, placed within 1 mm of them. A DUT with routing different from its class's dummies gets its own set; RF-SUB therefore has one set per distinct frame length (3 sets: 0.32, 0.40 and 0.70 mm; the 50 and 100 µm spacings share the 0.32 mm set, and the guard-ring and deep n-well variant uses the same pad frame as the baseline). RF-TL dummies are the standard 0.28 × 0.32 mm frame (one set per metal): the 1 mm and 3 mm lines are extracted by length difference, which does not need a dummy of line length, and the frame thru is the validity check. A structure whose dummies are cut is cut with them.

**Pad parasitics.** Not stated. No number appears here because no simulation record exists yet; producing one needs the two-port bench of issue #3. Stated as **proposed**: the bench extracts open-frame shunt capacitance and short-frame series resistance and inductance of this frame, and the record goes in `sim/` before ratification of any number.

**Validity band (proposed expectation, geometric basis only).** The lumped open-short model is expected to hold while the frame is small against the guided wavelength. At 10 GHz in an oxide-like dielectric (relative permittivity taken as 4, **not traced against a source**) the wavelength is about 15 mm, and the frame is about 0.3 mm, a ratio near 0.02. That makes 0.1–10 GHz the intended band. The measured band is set by the thru-validity check above, not by this arithmetic.

## RF structures

IDs are final; counts are the uncut list. The cut order, which sets what each slot or region holds, is in [0003](0003-die-plan.md).

| ID | Question answered | Device / geometry | Dimensions and fingers | Frame | Answering measurement | Dummies |
|---|---|---|---|---|---|---|
| RF-T | How do small-signal gain, input and output admittance of the PDK transistor models compare with S-parameters measured on this process? | `nfet_03v3`, `pfet_03v3`, `nfet_06v0`, `pfet_06v0`; source and body grounded, gate to port 1, drain to port 2 | Per finger W of 5, 10, 20 µm, minimum drawn L of each device; 3 W × 2 finger counts (8 and 32) with gate contacted on one side, plus 2 gate-contacted-both-sides points (see cut below): 8 per device | 2-port | 2-port S-parameters at a fixed bias grid, de-embedded; extract Cgs, Cgd, gm, gds, fT estimate | O/S/T per device type: 4 sets |
| RF-L | What Q, inductance and self-resonance does the process give for a spiral? | Custom Metal5 octagonal spiral. The PDK ships no inductor primitive or pcell (none in the installed `gf180mcuD` models), so the spiral is drawn by the generator | One-at-a-time sweep about the base (2.5 turns, 10 µm width, 4 µm spacing): turns 1.5 / 2.5 / 4.5, width 5 / 10 / 20 µm, spacing 2 / 4 µm: 6 distinct inductors. Largest radial build is 4.5 × (10 + 4) = 63 µm or 2.5 × (20 + 4) = 60 µm, so outer size is about 0.17 mm with a 40 µm inner opening (estimate); it fits inside the standard frame | 2-port, spiral in series between the two signal pads | Two-port S-parameters, de-embedded, to L, Q, SRF | 1 set |
| RF-V | How far does a MOS capacitor's value tune with DC bias, and does the tuning hold at frequency? RF-S answers value and loss at one bias; this answers the change with bias. | `cap_nmos_03v3`, used as a varactor. The PDK ships no varactor primitive or model (`gf180mcuD` says so in its Magic tech file), so the question is asked of the MOS capacitor model, whose bias-dependent capacitance is a fit and is not a varactor model | 10 and 40 fingers, each 1 µm long × 5 µm wide (proposed): 50 and 200 µm² of gate, about 0.2 and 0.8 pF at full accumulation (estimate from the model's capacitance per area) | 2-port shunt | S-parameters at several DC biases applied through a bias tee; capacitance versus bias | 1 set |
| RF-M | What is the MIM capacitor's value, Q and series resistance? | 2 fF/µm² MIM (`cap_mim_2f0_m4m5_noshield`) | 10 × 10 µm and 25 × 25 µm: 0.2 and 1.25 pF at 2 fF/µm². The 25 µm side is chosen so the capacitor stays below its series resonance with the frame inductance across the band (about 50 pH assumed, **not measured**: self-resonance near 20 GHz, impedance about 13 Ω at 10 GHz). A larger capacitor would resonate inside the band | 2-port shunt | Two-port S-parameters, de-embedded; capacitance and Q from the shunt admittance | 1 set |
| RF-S | What are the MOS capacitor's value and loss? | `cap_nmos_03v3` | Gate area 10 × 10 µm and 25 × 25 µm (proposed), drawn as fingers 1 µm long with source/drain straps at both ends of each finger, because an unsegmented gate has channel resistance that dominates Q at frequency. At full accumulation (3.98 fF/µm², from the model) 0.4 and 2.5 pF; self-resonance with about 50 pH of frame inductance (assumed) near 14 GHz for the larger one | 2-port shunt | Two-port S-parameters at a DC bias, de-embedded; capacitance and loss from the shunt admittance | 1 set |
| RF-R | What do the resistors look like at frequency? | Unsalicided (`_u`) resistors, so the value is set by the sheet resistance rather than a silicide: `npolyf_u`, `ppolyf_u`, `nplus_u`, `pplus_u`. Salicided `_s` variants are not drawn | One value each, 4 total, all aimed at about 100 Ω nominal (proposed) using the model sheet resistances 310, 350, 60 and 185 Ω/sq and ignoring contacts and end effects: `npolyf_u` 3 × 1 µm, `ppolyf_u` 3.5 × 1 µm, `nplus_u` 3 × 5 µm, `pplus_u` 4 × 2.2 µm (W × L). #3 checks minimum widths and the real value | 2-port series | S-parameters, de-embedded, to R and parasitic C | 1 set |
| RF-TL | What are loss, effective permittivity and impedance of long lines, with and without a shield? | Metal4 and Metal5 lines, with and without a ground shield | 1 mm and 3 mm each: 8 lines | 2-port, pad-to-pad 1.2 mm (1 mm lines) and 3.2 mm (3 mm lines) | Length-difference extraction between the 1 mm and 3 mm line; thru-check against the frame thru. Without the 3 mm lines (cut 3) only open-short de-embedding of the 1 mm lines remains and loss is not separated from the pad frame | 1 standard-frame set per metal (2 sets) |
| RF-SUB | How much does an aggressor couple into a victim through the substrate, and does isolation help? | Two n+ diffusion contacts as aggressor and victim | Spacing 50, 100, 200, 500 µm; baseline and guard ring plus deep n-well: 8 pairs | 2-port, pad-to-pad length spacing + 0.2 mm (at least 0.32 mm); isolated variant 0.36 mm wide | S21 versus frequency and spacing, de-embedded | 1 set per frame length (3 sets) |

**RF-T cut (the README row).** The full cross product is 4 devices × 3 W/L × 2 finger counts × 2 gate contacts = 48. v1 draws 6 one-side points per device (3 W/L × 2 finger counts) plus 2 both-side points per device (smallest and largest W/L, at the 8-finger count): 8 per device, 32 total. The cut is for area. It leaves the both-side question answerable at two points only.

## Footprints and pad count

All areas are **proposed** estimates from the frame geometry above, before routing, selector and margin. A standard frame is 0.28 × 0.32 mm = 0.0896 mm².

| ID | DUT frames: footprint | Dummy frames | Frames | Area (mm²) |
|---|---|---|---|---|
| RF-T | 32 × standard | 12 (4 sets) | 44 | 3.94 |
| RF-L | 6 × standard | 3 (1 set) | 9 | 0.81 |
| RF-V | 2 × standard | 3 | 5 | 0.45 |
| RF-M | 2 × standard | 3 | 5 | 0.45 |
| RF-S | 2 × standard | 3 | 5 | 0.45 |
| RF-R | 4 × standard | 3 | 7 | 0.63 |
| RF-TL | 4 × 0.28 × 1.2 mm (0.336 each) + 4 × 0.28 × 3.2 mm (0.896 each) | 6 (2 sets) | 14 | 5.47 |
| RF-SUB | 4 lengths 0.32 / 0.32 / 0.40 / 0.70 mm × 0.28 mm wide (baseline) and × 0.36 mm wide (guard ring plus deep n-well) | 9 (3 sets) | 17 | 2.31 |
| **Total** | 64 DUTs | 42 (14 sets) | **106** | **14.49** |

Every frame is two-port with 6 probe pads: **636 probe pads** for the full list, at 100 µm GSG pitch (proposed). The pad count at each cut level is in [0003](0003-die-plan.md). The full list plus the 2.34 mm² of defect arrays is 16.83 mm², larger than the 12.917 mm² full-slot core, so the full-slot plan applies cuts 1–4 of the cut order; see [0003](0003-die-plan.md).

## Pad needs for the shared Run 3 die (proposed)

For [gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6). The primary row is the plan that fits the 4.25 mm² placeholder region (cuts 1–10 in [0003](0003-die-plan.md)); the full-slot and uncut totals are given for reference, and the region size set in that PR chooses the cut level.

| Need | Count | Type | Note |
|---|---|---|---|
| On-wafer RF probe pads | 186 at cuts 1–10 (31 frames), the plan that fits the 4.25 mm² placeholder region; 570 at cuts 1–4 for a full slot and 636 for the uncut list, per [0003](0003-die-plan.md) | GSG, Metal5, about 60 × 60 µm at 100 µm pitch, inside the core | Not ring positions. Pitch must match the lab's probe (open). |
| Ring pads, dedicated | 0 (proposed) | none | The defect arrays join the shared guarded force/sense measurement bus as extra selection codes, as the ws-run3 floorplan already assumes. |
| Bus taps | the shared bus (force, sense, guard) | DC, guarded | Each rf-char branch is off and guarded when not selected. |
| Selection codes | 208 at one site (13 arrays × 16 sections), the count every plan in [0003](0003-die-plan.md) uses; 624 only for the uncut three-site list | selection space | Whether that many codes fit alongside cryo-char's 10-bit space is open; if not, the fallback is one spare chip-select pad for an rf-char select register (1 ring pad). |

**Reading the pad need.** The reused selector ([0002](0002-reuse.md)) has fixed address ranges for cryo-char; rf-char's sections need their own decode table or codes allocated in the shared space. That is a #3 item and is not settled here. Probe-pad count and pitch are as stated; nothing here says the shared die has room, which is the question [gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6) answers using the area table in [0003](0003-die-plan.md).

## Defect arrays

All counts are per die for the uncut list. Array areas are **drawn** array areas, not critical areas; a density quoted per drawn area. Sections are individually selectable through the reused selector ([0002](0002-reuse.md)).

| ID | Question answered | Geometry | Area per array per site | Sections | Answering measurement |
|---|---|---|---|---|---|
| DEF-MC (×5) | How often do adjacent lines short on each metal? | Interdigitated comb, Metal1…Metal5 | 0.06 mm² (proposed) | 16 | Leakage between combs per section; a short is a failed section |
| DEF-MS (×5) | How often does a line open on each metal? | Serpentine, Metal1…Metal5 | 0.06 mm² (proposed) | 16 | Series resistance per section; an open is a failed section |
| DEF-GO (×2) | How often does gate oxide fail? | Thin `cap_nmos_03v3` and thick `cap_nmos_06v0` moscap arrays | 0.06 mm² oxide each | 16 | Leakage at a screening bias per section |
| DEF-MIM | How often does the MIM dielectric fail? | 2 fF/µm² MIM array | 0.06 mm² | 16 | Leakage at a screening bias per section |

Three sites per die in the uncut list (cut 4 reduces this to one). Per die: comb 0.9 mm², serpentine 0.9 mm², oxide and MIM 0.54 mm² (3 × 0.06 × 3 sites): **2.34 mm²** drawn array area. The bias used for oxide and MIM screening is not set here and [0002](0002-reuse.md) does not supply it (it takes only device names and a minimum width). It needs the leakage and breakdown limits of the reused cells, which are an item for the #3 bench. DEF-GO and DEF-MIM screen by leakage through the reused selector, whose ratified T4 row in `gf180-cryo-char` `spec/0001` discloses that the switch leakage exceeds its target; a selector leakage floor is therefore part of that bench before any array leakage is read as a defect.

**Detection limit.** Per site the arrays are 0.78 mm²; the table below is for the 2.34 mm² of the three-site uncut list. Every plan in [0003](0003-die-plan.md) uses one site, where the bound is 3 times higher (for all arrays: 384 / cm² at N = 1, 3.84 / cm² at N = 100, 0.384 / cm² at N = 1000). The bound is per drawn area; the 0.1 and 0.5 / cm² values of the wish-list are not stated per drawn area, so the two are not directly comparable. With zero failures over total drawn area A (in cm²) pooled across N dies, a Poisson model gives an upper bound on density of −ln(0.05)/(A·N) ≈ 3.0/(A·N) per cm² at 95% confidence. (Poisson reasoning, not traced against a source here. The 95% level is chosen by this record.)

| Pool (per die area) | N = 1 | N = 100 | N = 1000 |
|---|---|---|---|
| One class, e.g. Metal3 comb: 0.18 mm² | 1,660 / cm² | 16.6 / cm² | 1.66 / cm² |
| All metal combs: 0.9 mm² | 333 / cm² | 3.33 / cm² | 0.333 / cm² |
| All metal combs and serpentines: 1.8 mm² | 166 / cm² | 1.66 / cm² | 0.166 / cm² |
| All arrays: 2.34 mm² | 128 / cm² | 1.28 / cm² | 0.128 / cm² |

**Can 0.1 /cm² and 0.5 /cm² be told apart?** Expected defect counts over total area A: 0.1·A and 0.5·A. A threshold rule, with the threshold chosen so both misclassification errors are as small as possible, gives (Poisson, computed for this record):

| A (cm²) | Expected at 0.1 | Expected at 0.5 | Best threshold | Error if 0.1 | Error if 0.5 |
|---|---|---|---|---|---|
| 1 | 0.10 | 0.50 | 0 | 0.095 | 0.607 |
| 5 | 0.50 | 2.50 | 1 | 0.090 | 0.287 |
| 10 | 1.00 | 5.00 | 2 | 0.080 | 0.125 |
| 15 | 1.50 | 7.50 | 3 | 0.066 | 0.059 |

Both errors fall near 6% only at about 15 cm² of pooled array area, i.e. 1,500 mm². At 2.34 mm² of arrays per die that is about 640 dies pooled across every array type, or about 830 dies for metal only. **A single array class cannot separate the two assumed values at any plausible die count; pooling needs an equal-density assumption across layers that nothing supports.** The v1 arrays can show gross systematic defects and put an upper bound on density; they cannot resolve 0.1 against 0.5 /cm². The number of dies available is unknown (rf-char is prioritized for the shared Run 3 die, but its region and die count are not set); the answer above is the formula, not a forecast.

## Reuse

See [0002](0002-reuse.md): the selection mux and its selection codes, the oxide cap cells, and the die frame. The DC device arrays and ring oscillators of `gf180-cryo-char` are not needed by sections 1 and 3 and are not instantiated in v1.

## Die plan

See [0003](0003-die-plan.md).

## Out of scope for v1

| Item | Why |
|---|---|
| Power delivery and package | Needs the package and a power-integrity bench, and none of v1's questions depend on it. |
| Regulator and oscillator calibration blocks | The wish-list's blocks use another project's custom cells, which are not available here. |
| Noise parameters | Needs a noise bench and a source-pull; the v1 two-port benches do not measure noise. |
| ESD and latch-up | Destructive, needs a dedicated pad set and test equipment that v1 does not define. |
| Antenna damage | Needs plasma-process charging gates and a different layout pattern; no v1 question needs it. |
| Thermal pairs | Needs heater and sensor calibration that v1 does not define. |
| Any structure that needs another project's custom cells | They are not available to this repo ([CLAUDE.md](../CLAUDE.md)). |
| Stacked-metal line, 5-site replication, other stretch rows | Dropped for area; see the disposition table. |
