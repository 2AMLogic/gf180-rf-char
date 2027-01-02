# RF-TL readout benches

The electrical benches use the 3.3 V readout subcircuits from the [standalone RF-TL
layout](../../../layout/rf_passives/README.md). The Kelvin and CBCM benches
instantiate the entire LVS-matched bank. Four ring benches measure the two
field-loaded lines sharing each blank. The full-bank transient selects the
farthest line and its blank through the drawn supply rails. Separate 200 fF
fixtures exercise the common head and the far pair against a known load.
The [extracted attachment experiment](#extracted-ring-attachment-at-nominal)
measures what remains of the paired half-period shift when the meander is removed.
The [extracted CBCM scan](#extracted-cbcm-readout-with-one-selected-head)
measures the charge difference between each routed line and its local blank.

## Four-terminal resistance

`kelvin` drives 100 µA into each near force port and holds the far force port
at mid-supply. It measures the sense voltage difference and the current
collected at the far end, including the effect of the 1 GΩ numerical shunts.
All ring drivers are disabled and their CBCM branches deselected, with the
charge clock held high. A regression test ties the ring footer on and checks
that the resulting leakage violates the return-current limit.

Nominal schematic results at TT, 27 °C, 3.3 V using ngspice 47 are below
(PVT results follow [further down](#pvt-results)).
The two shield variants use the same sheet model for a given metal.

| Metal and shield | 1 mm (Ω) | 3 mm (Ω) | (3 mm − 1 mm) / 2 mm (Ω/mm) | Local reference |
|---|---:|---:|---:|---|
| Metal4, unshielded | 45.30 | 135.90 | 45.30 | `ref_m4_u` |
| Metal4, shielded | 45.30 | 135.90 | 45.30 | `ref_m4_s` |
| Metal5, unshielded | 20.15 | 60.44 | 20.15 | `ref_m5_u` |
| Metal5, shielded | 20.15 | 60.44 | 20.15 | `ref_m5_s` |

All twelve opposite force ports collect more than 99.99% of the applied
current. The line-omitted heads have a common sense node and about 0.604 Ω
between force ports, including both marked Metal3 leads. The sense difference
and the length difference both exclude these leads.

The manifest requires 99–101% current return and 1% length scaling. Its
25–70 Ω/mm Metal4 and 11–35 Ω/mm Metal5 bands cover the PDK `rm4` and
`tm11k` process and temperature coefficients at 2 µm width. These are
acceptance limits on the simulated readout. Silicon accuracy requires
packaged measurements.

## Finite-pitch line capacitance

The 3D field model uses the marked metal polygon from each folded line,
including its U-turns and end faces. On shielded lines it includes the drawn
4 µm flanks and Metal2 plane, treating the slot markers as holes. Each
isolated control unfolds the same marked length into a straight wire. A
shielded straight control retains the two outside flanks and the plane
enclosure of a single leg. Its 20 µm-wide plane extends 8 µm beyond each
end and has no interior flank or slot. The finite-pitch factor is the folded capacitance
divided by its straight control. Only the folded line is on die.

The 3D finite-volume solve holds the line at 1 V and its shields and substrate
surface at 0 V in homogeneous oxide (assumed εᵣ = 3.9). Metal bottom height
and thickness in µm come from the pinned GF180MCU-D Magic stack. They are
2.38/0.55 for Metal2, 4.68/0.55 for Metal4 and 5.83/1.0025 for Metal5.
The local model excludes dielectric interfaces, finite substrate impedance,
attach and Kelvin leads, stitches and surrounding circuitry.

The rectilinear grid places nodes on every metal face. The five outer faces
lie 96 µm beyond the solids and are grounded. A second boundary run insulates
those faces. Grid spacing grows away from conductor faces. The baseline uses
an initial spacing of up to 0.35 µm with a growth factor of 1.55. The CBCM
inputs use up to 0.18 µm and a factor of 1.45. Each record includes the
frozen conductor prisms, mesh dimensions, solver versions, relative residual,
electrode charge and twice the field energy at 1 V. Each `inputs.json` prism
is `[xmin, ymin, zmin, xmax, ymax, zmax]` in µm, relative to the start of
the first leg in plan and to the substrate surface in height. The residual target is
10⁻⁹ for the diagonally scaled system. The charge and energy estimates must
agree within one part per million. The parallel-plate regression checks the
solver against `εA/d`.
[Baseline](field/records/20261230-rf-tl-3d/results.json) ·
[Refined](field/records/20261230-rf-tl-3d-fine/results.json) ·
[Insulating outer faces](field/records/20261230-rf-tl-3d-insulating/results.json).

Across all 16 folded and straight models, the baseline capacitances differ
from the refined values by at most 2.29%. The largest change in folded/straight
factor is 0.0029. On the baseline mesh, changing the outer faces from grounded
to insulating changes capacitance by at most 1.80% and the factor by at most
0.0112, both on the 3 mm unshielded Metal5 line.

An independent FasterCap 6.0.7 boundary-element solve covers the four
unshielded line/control pairs and the shielded 1 mm Metal5 pair. It represents
the grounded substrate with reflected conductor surfaces and uses the full
thickness of the shield plane. Setting the real and image lines to +1 V
and −1 V gives `C = C[line,line] − C[line,image]`. The archived inputs use
µm, so multiplying the difference of the raw matrix entries by 10⁹ gives
fF. The final two matrices in each comparison satisfy the linear-solver
criterion. The successive-matrix tolerances are 0.25% unshielded and 0.5%
shielded. For the shielded Metal5 pair the final line-to-image coefficients
have the wrong sign (+0.47 fF folded and +0.30 fF straight). They contribute
less than 0.4% of the corresponding line diagonal. The logs retain those
warnings and the batch-mode wxBase messages. Across the ten cases the largest
charge difference between the refined volume solve and FasterCap is 2.45%,
on the shielded 1 mm Metal5 meander.
[Boundary-element inputs and results](field/records/20261230-fastercap).

### CBCM readback

The `cbcm` bench instantiates the entire LVS-matched bank. Half the folded
field capacitance goes at each end of its PDK metal resistor. This π section
preserves the quasi-static line load. Each head has its own current meter at
the branch supply, open Kelvin ports and ideal head and clock rails. All twelve heads can therefore be exercised together.
The ring enable must stay below 5% of supply. The far sense end of each
line and the common sense node of each short must charge above 95% and
discharge below 5%. At 6.25 MHz the differential charge over two cycles gives
`C = (Q_DUT − Q_blank)/(2 V_DD)`, using charge delivered by the supplies.
The bench checks each readback and each length differential against its field
input within 5%. The two lengths share one blank within each metal and shield
group, so its charge cancels in the length difference. The regression opens
the far-end capacitor of the 1 mm unshielded Metal5 line and checks that
both its readback and its length differential fail.

At TT, 27 °C and 3.30 V, all 48 checks passed. The largest single-line
readback error was +2.32% on the 1 mm unshielded Metal5 line. The four length
differences were within 0.35% of their field inputs. Across the twelve heads,
the ring enable stayed below 0.54% of supply and the far terminals or shorts
reached at least 99.9998% high and at most 0.000008% low.
[Nominal record](cbcm/records/20261230-113912-fac1dce.md) ·
[Raw ngspice readout](cbcm/corners/20261230-113912-fac1dce/tt_27c_3.30v.log).

| Line | Local blank | Folded field C (fF) | Straight control (fF) | Folded / straight | CBCM (fF/mm) |
|---|---|---:|---:|---:|---:|
| `m4_s_1mm` | `ref_m4_s` | 131.5 | 134.6 | 0.977 | 133.5 |
| `m4_s_3mm` | `ref_m4_s` | 391.0 | 403.2 | 0.970 | 131.2 |
| `m4_u_1mm` | `ref_m4_u` | 78.1 | 85.0 | 0.918 | 79.9 |
| `m4_u_3mm` | `ref_m4_u` | 227.0 | 254.3 | 0.893 | 76.4 |
| `m5_s_1mm` | `ref_m5_s` | 122.5 | 126.2 | 0.970 | 124.5 |
| `m5_s_3mm` | `ref_m5_s` | 363.4 | 377.9 | 0.962 | 122.0 |
| `m5_u_1mm` | `ref_m5_u` | 76.4 | 83.4 | 0.917 | 78.2 |
| `m5_u_3mm` | `ref_m5_u` | 222.2 | 249.1 | 0.892 | 74.8 |

The difference uses the 3 mm line minus the 1 mm line.

| Local blank | Field ΔC (fF) | CBCM ΔC (fF) | CBCM ΔC / 2 mm (fF/mm) |
|---|---:|---:|---:|
| `ref_m4_s` | 259.5 | 260.0 | 130.0 |
| `ref_m4_u` | 149.0 | 149.4 | 74.7 |
| `ref_m5_s` | 240.9 | 241.5 | 120.7 |
| `ref_m5_u` | 145.8 | 146.2 | 73.1 |

The recorded run uses Gear integration, a 0.1 ns maximum step and
`reltol=1e-4`. Repeating this point at 0.05 ns and `reltol=2e-5`
passed the same checks. The largest readback change was 0.17 fF (0.22%)
on the 1 mm unshielded Metal5 line.
[Timestep comparison](cbcm/solver-check/tt_27c_3.30v.csv).

The local blank removes the modeled readout contribution. Absolute on-die
qualification still needs the additive branch mismatch floor and routed
swing budget required by R2.

### Extracted CBCM readout with one selected head

`cbcm_attach` scans the eight lines and their four physical blanks on the
[extracted bank](#extracted-ring-attachment-at-nominal). Only one select pin is
high. All heads stay in analog mode, with open Kelvin ports, ideal supplies and
6.25 MHz phase clocks. Each handoff takes place with both clocks low. The
selected head gets one settling cycle and two measured cycles. The meter
integrates the current delivered to its own `isup` pin. Subtracting the local
blank's charge and dividing by `2 V_DD` gives the readback. The bench also
samples the far terminal (the common terminal on a blank) and checks the gate of
the ring's output PMOS and its series NMOS footer throughout integration.

The first scan restores the PDK line resistors and field-solved π loads. The
second shorts the two routed landing faces of each DUT with the meander
removed. The **bridged residual** is the differential CBCM reading from that
second scan. A separate **static route difference** comes from summing the
extracted capacitances between the joined faces and all other nodes, then
subtracting the same sum for the local blank. This assumes a 1 V step at both
faces with the other nodes fixed. The switched residual also includes the
response of the instrument and its coupled neighbors.
[Static calculation from the native Magic extraction](cbcm_attach/landing_caps.py).

At TT, 27 °C and 3.30 V all 108 checks passed. The largest single-line
readback error was +1.22% on the 1 mm unshielded Metal5 line. All four
length differences agreed with the field loads within 0.22%. The minimum
ring pull-up gate voltage was 98.92% of VDD and the maximum footer gate
voltage was 0.28% of VDD across the loaded and bridged scans. All twelve
sampled terminals reached above 99.99% high and below 0.01% low in both scans.
[Nominal record](cbcm_attach/records/20261231-160153-c7ad910.md) ·
[Raw measurements](cbcm_attach/corners/20261231-160153-c7ad910/tt_27c_3.30v.log).

Paired entries give the 1 mm and 3 mm lines in that order.

| Local blank | Loaded readback (fF/mm) | (3 mm − 1 mm) / 2 mm (fF/mm) | Static route difference (fF) | Bridged residual (fF) |
|---|---:|---:|---:|---:|
| `ref_m4_s` | 132.57 / 130.74 | 129.83 | +0.411 / +0.407 | +0.413 / +0.406 |
| `ref_m4_u` | 78.83 / 76.04 | 74.64 | +0.337 / +0.345 | +0.349 / +0.364 |
| `ref_m5_s` | 123.71 / 121.60 | 120.55 | +0.616 / +0.614 | +0.646 / +0.643 |
| `ref_m5_u` | 77.37 / 74.47 | 73.02 | +0.482 / +0.479 | +0.486 / +0.484 |

Reducing the maximum time step from 100 to 50 ps and tightening relative
tolerance from 10⁻⁴ to 2 × 10⁻⁵ preserved all 108 checks. The largest change
was 0.078 fF on a loaded line and 0.018 fF on a bridged residual.

Adding 20 fF to the unshielded Metal5 blank reduced its two loaded reads by
20.17 and 20.16 fF. Both absolute readback checks failed and all four length
differences still passed. The control also moved both corresponding bridged
residuals by −20.16 fF.
[Control decks, KLT reports and ngspice logs](cbcm_attach/controls/20261231-160153-c7ad910/probes.zip).

These nominal routing residuals fall below the proposed 1 fF systematic
target. Absolute capacitance qualification still needs the paired random
mismatch, leakage and supply-swing budgets. The extracted attachment has
ideal supply pins and models the line body with two capacitances to AC ground.
The model omits direct meander-to-head coupling and coupling to dummy fill.
At FF and −40 °C, at both 2.97 and 3.63 V, all 108 checks passed again. The
bridged residuals were +0.342 to +0.620 fF. The largest readback error was
+1.27%, the four length differences agreed within 0.29%, and the ring gates
stayed above 98.9% and below 0.28% of VDD.
[Cold fast record](cbcm_attach/records/20261231-165546-be6bf14.md).
These two points and nominal are 3 of the 45 PVT points.

To regenerate the bench and replay nominal from the repository root with
the pinned PDK and tools, run the commands below. The blank-load control
exits 1 on its two failed checks.

```sh
export PYTHONPATH=sim
tl=sim/benches/rf_tl
klt netlist "$tl/cbcm/stimulus/tl_cbcm_stimulus.sch" -o "$tl/cbcm/stimulus/tl_cbcm_stimulus.spice" --block --relative-paths --check
python3 "$tl/cbcm_attach.py"
python3 "$tl/cbcm_attach/landing_caps.py"
python3 -m harness.cli run "$tl/cbcm_attach" --backend local --no-write --point tt,27,3.30 --unit-timeout 3400 --num-threads 1
for control in fine blank-load; do
    python3 "$tl/cbcm_attach.py" --control "$control"
    python3 -m harness.cli run "$tl/cbcm_attach/_build/controls/$control" --backend klt --no-write --point tt,27,3.30 --unit-timeout 7200
done
```

## CBCM and ring isolation

`modes` loads one head with a 200 fF fixture and uses a second, unloaded
head as its reference. It integrates the difference in charge drawn from
the two CBCM supplies over three complete 6.25 MHz cycles. The loaded tap
must charge above 95% and discharge below 5% of supply. During clock dead
time the heads switch to ring mode. Selection stays asserted and both
phase clocks keep running. The CBCM PMOS gate must stay above 95% of supply
and its NMOS gate below 5%. Each digital output period must equal 32 ring
periods within the tolerance in the manifest.

At TT, 27 °C and 3.3 V, the differential charge corresponds to 202.7 fF.
The loaded and blank rings run at 367.6 and 570.2 MHz. Their divided
periods span 31.998 and 32.000 ring cycles. The resulting difference of
half-periods is 483 ps for the 200 fF fixture.

### Geometry-specific ring delay

Each group uses the LVS bank's two line resistors, three readout heads and
six Kelvin force leads. Each DUT has one loaded stage (`K = 1`). Its driver drain and
first receiver input share the near sense landing. The local blank uses the
same head and attach route with the line body omitted. Each group has ideal
head supplies and clock drives, open force ports, and a 10 fF load on each
divided output. The mode switches during clock dead time with selection
asserted. Both 6.25 MHz phase clocks keep running.

The near-landing check translates each DUT and blank to their sense via and
compares the drawn polygons through the full metal/via stack, including the
marked Metal3 force lead. All eight comparisons have zero polygon difference
up to the line-body boundary. Neighboring wires and the blank's short can
still affect the extracted timing residual.

At TT, 27 °C and 3.30 V, frequency is the reciprocal of the mean of 32
ring periods. The CMOS stage-driving-line switching delay is the difference
of half-periods, `Δt_d = (1/f_loaded − 1/f_ref)/2`. Driver and receiver
delays use the mean of rising and falling 50% propagation delays. Both
receiver-edge searches start at the preceding driver input edge so a slow
tap can cross mid-supply after the receiver output. Subtracting the blank's
receiver delay gives the downstream slew contribution, `δt_slew`.

| Line | Local blank | Loaded (MHz) | Blank (MHz) | Δt_d (ps) | Driver increase (ps) | δt_slew (ps) | Schematic-only R2 verdict |
|---|---|---:|---:|---:|---:|---:|---|
| `m4_s_1mm` | `ref_m4_s` | 417.1 | 583.3 | 341.5 | 282.8 | 50.8 | unresolved |
| `m4_s_3mm` | `ref_m4_s` | 316.9 | 583.3 | 720.7 | 594.8 | 106.1 | unresolved |
| `m4_u_1mm` | `ref_m4_u` | 467.5 | 583.3 | 212.4 | 173.7 | 34.2 | unresolved |
| `m4_u_3mm` | `ref_m4_u` | 362.4 | 583.3 | 522.4 | 434.6 | 74.8 | unresolved |
| `m5_s_1mm` | `ref_m5_s` | 424.2 | 583.2 | 321.4 | 265.8 | 48.1 | unresolved |
| `m5_s_3mm` | `ref_m5_s` | 320.0 | 583.2 | 705.3 | 585.3 | 101.2 | unresolved |
| `m5_u_1mm` | `ref_m5_u` | 469.2 | 583.3 | 208.5 | 170.5 | 33.4 | unresolved |
| `m5_u_3mm` | `ref_m5_u` | 363.2 | 583.3 | 519.5 | 433.2 | 73.4 | unresolved |

The 3 mm − 1 mm increments are 379.2, 310.0, 383.8 and 311.0 ps in table
order. The receiver accounts for 14.1–16.1% of the shift. The two probed
stage increments leave 4.6–19.9 ps of the full-loop half-period difference.
For scale, the uniform-line estimate `0.4 R_line C_line` gives 5.4–21.3 ps
for the 3 mm lines using the Kelvin and field values above. Separating that
propagation component from the ring delay would require an independent
measurement. All 12 divided outputs span 31.997–32.001 ring periods.
The CBCM pull-up gate stays above 98.6% of supply and its pull-down gate
below 0.30% throughout the ring measurement window.
[Metal4 shielded](ring_m4_s/records/20261230-123134-d6867ed.md) ·
[Metal4 unshielded](ring_m4_u/records/20261230-123134-d6867ed.md) ·
[Metal5 shielded](ring_m5_s/records/20261230-123134-d6867ed.md) ·
[Metal5 unshielded](ring_m5_u/records/20261230-123134-d6867ed.md).

Repeating each group with a 7.5 ps maximum step and `reltol=2e-5` changed
the half-period shifts by at most 0.60 ps and the receiver contributions by
at most 0.15 ps against the recorded 15 ps, `reltol=1e-4` runs. A second
control distributed each line's total resistance and capacitance over eight
equal π sections at the recorded solver settings. Its largest change was
−6.65 ps (−0.92%) on the 3 mm shielded Metal4 line. Its receiver contributions
changed by at most 0.20 ps. All eight single-point probes passed the same
timing, divider and mode-isolation checks.
[Per-line comparison](ring-checks/20261230-123134-d6867ed/tt_27c_3.30v.csv) ·
[Probe inputs, KLT reports and engine output](ring-checks/20261230-123134-d6867ed/single-point-probes.zip).

Absolute on-die qualification requires `Δt_d ≥ 10 × Δt_floor`, where
`Δt_floor = |Δt_attach,sys| + 3σ_ring`. The schematic rows above give the
signal and receiver contribution. The nominal floor combines the
[extracted attachment](#extracted-ring-attachment-at-nominal) and the
[paired ring mismatch](#paired-ring-mismatch).
For example, the 1 mm unshielded Metal5 line needs a floor at or below
20.8 ps, and the 3 mm shielded Metal4 line needs one at or below 72.0 ps.
Both limits are rounded down from the recorded nominal delays divided by 10.
The manifests' 1 ps minimum detects a missing load. The regression removes
both endpoint capacitors from one 3 mm line and checks that it still divides
by 32 while failing both delay and length checks.

## PVT results

The Kelvin and fixture-mode grids ran on the batch fleet over tt/ff/ss/fs/sf,
−40/27/125 °C and 2.97/3.30/3.63 V (45 points each) with the pinned PDK and ngspice 47.

| Grid | Record | Verdict |
|---|---|---|
| `kelvin` | [`20261230-065004-a28d8d5`](kelvin/records/20261230-065004-a28d8d5.md) | pass |
| `modes` | [`20261230-062312-6f02cac`](modes/records/20261230-062312-6f02cac.md) | pass |

The geometry-specific CBCM and ring grids are reported after the fixture-grid
notes below.

For the eight Kelvin DUTs, the collected current is 99.9897–99.9927% of the
forced current. The four short references return 99.9916–99.9942%. Both ranges
include the load from the 1 GΩ numerical shunts. At TT, 27 °C, 3.30 V the
1 mm unshielded Metal5 line's current deficit rises from 0.0037 nA in the
unshunted deck to 8.26 nA in the passing deck. Length ratios are 1 within
10⁻⁶, and the 3 mm minus 1 mm increment spans 30.6–68.0 Ω/mm on Metal4 and
11.8–33.6 Ω/mm on Metal5.

Modes: the fixture reads 201.9–204.4 fF, `ring_pg_min_frac` is at least 0.982,
`ring_ng_max_frac` at most 0.0014, and both divide ratios are 31.99–32.02.
The ring-mode gate levels pass with the ideal rails of this bench. With
resistive rails, the fixture-loaded `bank` bench has been run at the nominal
point only; the field-loaded `bank_field` bench has been run
[over PVT](#geometry-loaded-bank-over-pvt).

Two earlier Kelvin records are `fail`
([`…062312`](kelvin/records/20261230-062312-6f02cac.md),
[`…064048`](kelvin/records/20261230-064048-8af7a67.md)) and are superseded. The
idle heads leave nodes with no DC path, so at some points ngspice fell through
to its transient-op fallback, and some of those solutions returned up to 2.5 %
more current than was forced. With `.option rshunt=1e9`, the passing grid
converges directly at 8 points, by gmin stepping at 27 and by source stepping
at 10. All 45 points avoid transient-op fallback. The first failed record
used no shunt and the second used 1 TΩ.

### Geometry-specific CBCM over PVT

The 45-point `cbcm` grid passes
([record](cbcm/records/20261230-142724-53509a7.md)). Readback divided by the
field input spans 1.005–1.039. The largest value is on the 1 mm unshielded
Metal5 line at `ff`, 125 °C, 3.63 V. The four 3 mm − 1 mm differences are
within 0.54% of their field inputs. The ring enable stays below 0.60% of
supply, and every far terminal or short charges above 99.999% and discharges
below 0.0001%. The field capacitance is a fixed input, so this spread is the
readout's own and says nothing about silicon capacitance.

### Geometry-specific ring timing over PVT

Each ring group ran as five nine-point process slices, 45 points per line.
All 20 records pass. The loaded and blank rings span 200–846 MHz, the divided
counts 31.995–32.005 ring periods, the CBCM PMOS gate stays above 97.9% of
supply and its NMOS gate below 0.46%. Every line has its smallest delay at
`ff`, −40 °C, 3.63 V and its largest at `ss`, 125 °C, 2.97 V.

| Line | Δt_d min (ps) | Δt_d max (ps) | δt_slew / Δt_d (%) | Δt_floor must not exceed (ps) | Full-grid absolute delay |
|---|---:|---:|---:|---:|---|
| `m4_s_1mm` | 244.4 | 526.0 | 11.5–16.0 | 24.4 | unresolved |
| `m4_s_3mm` | 506.8 | 1137.4 | 10.3–16.1 | 50.6 | unresolved |
| `m4_u_1mm` | 152.4 | 327.0 | 12.7–17.5 | 15.2 | unresolved |
| `m4_u_3mm` | 371.1 | 812.4 | 10.7–15.4 | 37.1 | unresolved |
| `m5_s_1mm` | 230.2 | 494.6 | 11.7–16.2 | 23.0 | unresolved |
| `m5_s_3mm` | 497.2 | 1108.4 | 10.1–15.6 | 49.7 | unresolved |
| `m5_u_1mm` | 149.6 | 321.0 | 12.8–17.5 | 14.9 | unresolved |
| `m5_u_3mm` | 369.5 | 806.3 | 10.6–15.2 | 36.9 | unresolved |

The floor column is the smallest unrounded `Δt_d` divided by 10, rounded down.
The extraction covers 20 of the 45 points, and every line meets the 10× screen at
[each of them](#extracted-ring-attachment-over-pvt). The last column stays
unresolved because the other 25 points have no extraction. The conditions
covered by the schematic sweeps are ideal
head rails and clocks, and the fixed field-solved line capacitance with PDK
corner metal resistance.
[Every point](ring-pvt/20261230-dd699e7/delays.csv) ·
[Per-line extremes](ring-pvt/20261230-dd699e7/summary.csv) ·
[Record list](ring-pvt/20261230-dd699e7/inputs.json) ·
[Point log digests](ring-pvt/20261230-dd699e7/log-sha256.json). The digests
pin the exact retained log bytes from the commit that introduced the records
(`37cc9886`). Each key includes the ring group, record ID and point so a
passing log from a timing control cannot supply a fleet row. For a new
matrix, record the SHA-256 of each retained log under its path relative to
`sim/benches/rf_tl/` when assembling the record list. Rebuild the tables with
`python3 sim/benches/rf_tl/ring_pvt.py sim/benches/rf_tl/ring-pvt/20261230-dd699e7`.

#### Divider start-up and the count window

The ring records dated before this matrix read the divide ratio between the
first two count edges after 130 ns, in a 390 ns run. The divider's first count
cycle after its supply switches on is partial. At `ss`, 2.97 V that cycle or
the missing second edge fell in the window, and the
[Metal4 shielded](ring_m4_s/records/20261230-144821-53509a7.md) and
[Metal4 unshielded](ring_m4_u/records/20261230-144821-53509a7.md) `ss` slices
failed. A local rerun of the failing `ss`, 125 °C, 2.97 V point to 800 ns shows
the loaded count settling to a 160.2 ns period, 32 periods of its 199.8 MHz
ring, after an edge at 181.6 ns
([edge times](ring-checks/divider-startup/ss_125c_2.97v.csv),
[deck](ring-checks/divider-startup/ss_125c_2.97v.spice)). The live bench reads
the ratio from 200 ns in a 560 ns run. The 31.9–32.1 limits and the frequency
and delay windows are unchanged.

Discarding only the first count cycle is not enough. In that rerun the 3 mm
shielded Metal4 output rises at 100.189, 130.079, 181.593 and 341.834 ns, so the
second interval is 51.514 ns, or 10.29 ring periods, and the third is the first
to span 32. The blank also has two short intervals. The tested window starts at
200 ns, 100 ns after ring mode is enabled at about 100 ns, and takes the next two
rising edges. As simulation guidance for a silicon readout, wait at least that
long after enabling ring mode before taking two successive rising edges. The
guard has been checked only on the recorded grid with ideal head rails.

### Paired ring mismatch

`ring_mc_*` repeats each nominal ring group with GF180MCU local mismatch on
every device of its three heads (`sw_stat_mismatch=1`, `sw_stat_global=0`).
Each of the four groups ran 100 seeded samples and one mismatch-off control at
tt, 27 °C, 3.30 V and at the two points that bound `Δt_d` over the PVT grid,
ff, −40 °C, 3.63 V and ss, 125 °C, 2.97 V. The benches are generated by
[ring_mc.py](ring_mc.py) with the nominal circuit and 15 ps step. Every control
is within 0.5 ps of the recorded nominal `Δt_d`, and the sample means are within
0.22 ps of their controls.

`σ` is the standard deviation of one drawn pair's `Δt_d`. R2 asks for
`Δt_d ≥ 10 × (|Δt_attach,sys| + 3σ_ring)`, so the random term leaves
`Δt_d/10 − 3σ` for the attach residual. The last column uses the one-sided 95%
upper bound on `σ` (1.1335 × the estimate, assuming normal samples).

| Line | σ tt / ff / ss (ps) | 3σ / (Δt_d/10), worst | Attach residual must not exceed, tt / ff / ss (ps) |
|---|---:|---:|---:|
| `m4_s_1mm` | 2.03 / 1.17 / 3.81 | 22% | 27.2 / 20.4 / 39.6 |
| `m4_s_3mm` | 2.80 / 1.60 / 5.44 | 14% | 62.5 / 45.2 / 95.2 |
| `m4_u_1mm` | 1.65 / 0.95 / 3.11 | 29% | 15.6 / 12.0 / 22.1 |
| `m4_u_3mm` | 2.38 / 1.37 / 4.53 | 17% | 44.1 / 32.4 / 65.8 |
| `m5_s_1mm` | 1.97 / 1.13 / 3.70 | 22% | 25.4 / 19.1 / 36.8 |
| `m5_s_3mm` | 2.76 / 1.58 / 5.34 | 14% | 61.1 / 44.3 / 92.6 |
| `m5_u_1mm` | 1.65 / 0.94 / 3.09 | 29% | 15.2 / 11.7 / 21.5 |
| `m5_u_3mm` | 2.37 / 1.36 / 4.51 | 17% | 43.8 / 32.3 / 65.3 |

The random term alone leaves room on every line at all three points. It takes
14–29% of the `Δt_d/10` allowance at each line's worst point. The tightest
limit on the attach residual is 11.7 ps (`m5_u_1mm`,
ff). The [nominal floor](#extracted-ring-attachment-at-nominal) uses the TT
campaigns. The [extracted fast and slow residuals](#extracted-ring-attachment-at-the-ring-extremes)
meet these limits.

The samples cover device mismatch only, with ideal head rails and clocks and
fixed line capacitance and metal resistance. Three PVT points were sampled, not
the 45-point grid.
[Table](ring-mc/20261231-1f83766/floor.csv) ·
[Record list](ring-mc/20261231-1f83766/inputs.json) ·
[Archive digests](ring-mc/20261231-1f83766/log-sha256.json).

- Metal4 shielded: [tt](ring_mc_m4_s/records/20261231-080422-1f83766.md) · [ff](ring_mc_m4_s/records/20261231-074612-1f83766.md) · [ss](ring_mc_m4_s/records/20261231-084019-1f83766.md)
- Metal4 unshielded: [tt](ring_mc_m4_u/records/20261231-080423-1f83766.md) · [ff](ring_mc_m4_u/records/20261231-080434-1f83766.md) · [ss](ring_mc_m4_u/records/20261231-085235-1f83766.md)
- Metal5 shielded: [tt](ring_mc_m5_s/records/20261231-080427-1f83766.md) · [ff](ring_mc_m5_s/records/20261231-084011-1f83766.md) · [ss](ring_mc_m5_s/records/20261231-085307-1f83766.md)
- Metal5 unshielded: [tt](ring_mc_m5_u/records/20261231-074611-1f83766.md) · [ff](ring_mc_m5_u/records/20261231-074618-1f83766.md) · [ss](ring_mc_m5_u/records/20261231-090321-1f83766.md)

Each record's `corners/<id>/samples.csv` holds every sample, and `stdout.zip`
beside it holds the simulator output of all 101 units. The harness at the
records' commit did not write `samples.csv` for a bench with more than one
measurement, although each record names it. Both files were assembled after
publication from the retained `klt sim` run directories; `samples.csv` was
written with the harness writer as fixed in this change. The records themselves
are unaltered. Rebuild the table with
`python3 sim/benches/rf_tl/ring_mc_tables.py sim/benches/rf_tl/ring-mc/20261231-1f83766`.

To repeat a campaign, run each group and PVT point as its own job. A unit takes
about 100 s and four run at once, so state the job's wall bound:

```sh
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/ring_mc_m4_s --backend klt \
    --corners tt --temps=27 --supplies=3.3 --unit-timeout 400 --job-timeout 3500 \
    --fleet-wait-s 3600 --subset-reason "One PVT point of the paired-ring mismatch campaign."
```

### Extracted ring attachment at nominal

**All eight lines meet the 10× screen at TT, 27 °C and 3.30 V.** The smallest
margin is 26.4× on the 1 mm unshielded Metal5 line. Its minimum signal is
204.29 ps and its upper floor is 7.72 ps. Across the bank, the admissible
paired deviation ranges from 6.10 to 25.78 ps.

The experiment cuts the eight marked line bodies at their two landing faces in
a flat copy of the verified bank GDS. Each head keeps its routed Kelvin leads,
driver, receiver and CBCM switches. Each of the four physical blanks keeps its
short. The extraction includes the slotted shields and neighboring heads in
their drawn positions. Magic's GF180MCU-D import excludes fill on dummy-purpose
datatypes. Power, ground and clocks have ideal sources. Only the attachment
nets include distributed routing resistance. The deck carries the source GDS
and PDK hashes and the extracted-view LVS counts for all 1,680 transistors,
924 nets and 72 pins. [Generator](attach.py) · [Source layout verification](../../../layout/rf_passives/build/verify.json).

For each DUT and blank the experiment averages 32 raw periods. It repeats the
measurement with the meander removed and the far landing open (1 TΩ DC
return), with the two landing faces bridged at 0 V, and with the PDK line
resistor and field-solved π load restored. Its two endpoint capacitors return
to AC ground, so direct coupling from the meander to switching head nodes is
outside this model. Bridging the DUT's cut faces retains its far landing
load during the omission test. Its local blank stays shorted in all three
cases. The `bank` and `bank_fine` runs switch twelve
heads with 10 fF count loads and active 6.25 MHz CBCM clocks. The second
run halves the maximum step from 10 to 5 ps and tightens `reltol` from
`1e-4` to `2e-5`. The `group` controls select the two lines and their
shared blank, park the other nine heads, and reuse the original ring bench's
driver, receiver and CBCM-gate probes. The period window opens at 130 ns in
these group controls and at 240 ns in the full bank. A difference between them
can include both the operating mode and the sampling window. All three group
cases must divide by 32 and hold the CBCM pull-up and pull-down gates in their
off bands. The loaded case also retains the positive delay and length checks.
Omitted-body shifts enter the floor with either sign. [Selected-group generator](attach_group.py).

The receiver contribution starts at the receiver, past the extracted route
from the landing. On each input edge it is the NAND output's VDD/2 crossing
minus the mean of the VDD/2 crossings at its NMOS and PMOS gates. The reported
value averages both edges and subtracts the local blank. These crossings come
from a second set of twelve runs of the same circuits, cut at 200 ns and run on
the batch fleet as one `klt sim` deck list. Each also repeats the
landing-to-output interval, which must agree with the full-window probe within
0.25 ps before the tables accept it. The `slew_ps` value in the full-window
probe logs is measured from the landing and is superseded as a receiver
measure by these runs.

The nominal screen takes the largest absolute open or bridged residual across
both integration settings and the selected-group control. It adds three times
the paired sample standard deviation from 100 nominal schematic mismatch
samples. The conservative comparison uses the one-sided 95% upper bound on
that standard deviation and the smallest loaded half-period shift across the
three configurations. The confidence bound applies to the mismatch estimate
only. The loaded-group blanks run at 322.1–324.1 MHz with extraction, versus
583.2–583.3 MHz in the schematic runs. Transfer of the schematic mismatch
estimate to that operating point, ideal shared supplies and the fixed
line-body model are assumptions of the screen. The `sigma_limit_ps` column
reports the largest paired deviation each line could tolerate at nominal.

| Line | Group open / bridge (ps) | Loaded / blank (MHz)¹ | Receiver shift (ps)¹ | Smallest loaded shift (ps) | Floor / upper floor (ps) | Shift / upper floor | TT screen |
|---|---:|---:|---:|---:|---:|---:|---|
| `m4_s_1mm` | -5.16 / +1.24 | 264.12 / 322.07 | 52.70 | 340.66 | 11.25 / 12.06 | 28.2 | meets |
| `m4_s_3mm` | -5.07 / +1.34 | 210.34 / 322.07 | 121.53 | 824.20 | 13.47 / 14.60 | 56.5 | meets |
| `m4_u_1mm` | -2.02 / +0.54 | 285.60 / 324.12 | 34.10 | 208.07 | 6.99 / 7.65 | 27.2 | meets |
| `m4_u_3mm` | -1.93 / +0.64 | 238.81 / 324.12 | 82.30 | 551.06 | 9.09 / 10.05 | 54.9 | meets |
| `m5_s_1mm` | -4.48 / +2.27 | 267.07 / 322.11 | 49.68 | 319.89 | 10.39 / 11.18 | 28.6 | meets |
| `m5_s_3mm` | -4.39 / +2.38 | 213.29 / 322.11 | 115.30 | 791.53 | 12.67 / 13.77 | 57.5 | meets |
| `m5_u_1mm` | -2.07 / +1.28 | 286.11 / 323.99 | 33.53 | 204.29 | 7.06 / 7.72 | 26.4 | meets |
| `m5_u_3mm` | -1.91 / +1.48 | 239.52 / 323.99 | 80.83 | 544.26 | 9.03 / 9.99 | 54.5 | meets |

¹ Frequencies and receiver shifts are from the selected-group loaded runs.

The two full-bank settings differed by at most 0.059 ps with the faces
open, 0.052 ps with them bridged and 0.578 ps with the load restored. Both
settings measured all 36 divide ratios within 31.9997–32.0005.
[Standard record](attach/records/20261231-103146-0024523.md) ·
[Fine record](attach/fine/records/20261231-103146-0024523.md) ·
[72 timing comparisons](attach/nominal/timing.csv) ·
[Eight floors](attach/nominal/floor.csv) ·
[Input records](attach/nominal/inputs.json) ·
[Archive and log digests](attach/nominal/log-sha256.json).

With one group selected, the twelve KLT probes measured divide ratios of
31.9963–32.0029. The CBCM pull-up gate stayed at or above 98.58% of supply
and the pull-down gate stayed below 0.156%. At the standard step, the largest
differences from the full bank were 0.31 ps with open faces, 0.26 ps with
bridged faces, and 0.21 ps with the load restored. The first receiver
contributed 33.53–121.53 ps (14.6–16.4%) to the loaded
half-period shift. The result is CMOS stage-driving-line switching delay.
The ring measures driver, receiver and interconnect together, which prevents
an independent estimate of intrinsic distributed line propagation.
[Selected-group inputs, KLT reports and engine logs](attach/nominal/single-point-probes.zip) ·
[Receiver-gate decks, KLT report and engine logs](attach/nominal/receiver-probes.zip).

The fine solver control is its own bench, [`attach_fine`](attach_fine), with
manifest name `rf_tl_attach_fine`. Its retained record under `attach/fine`
predates that name and carries the standard bench's circuit header. For that
record, replay checks the logged row count of each transient against the
manifest's maximum step, so a standard-step log is refused.

Magic 8.3.683's hierarchical SPICE export changed a 0.939151 fF gate load into
0.66421 pF on one translated head. Both initial runs were stopped and retained
as errors. The replacement uses flat SPICE and checks every one of the 4,766
capacitance pairs against Magic's native extraction before simulation. It
retains the native values, including sub-attofarad terms that SPICE export
rounds to zero. The 168 extracted resistors split the driven attachment nets.
The model allocates their substrate load once, in proportion to the
resistance extractor's node weights. Cross-net coupling stays at the named terminals. LVS checks
the device projection after contracting only connected resistor networks.
The native files replay to the exact frozen SPICE fragment. Recombining its
physical subnodes gives a maximum error of 1.2 × 10⁻¹¹ fF across all pairs.
[Magic inputs, extraction and flat exports](attach/nominal/magic-extraction.zip) ·
[Initial bank record](attach/records/20261231-102057-41c2432.md) ·
[Initial fine record](attach/fine/records/20261231-102057-41c2432.md).

Regenerate the physical bench with the pinned layout tools and GF180MCU-D PDK.
For the selected-group probes, substitute any of the four groups and each of
`open`, `bridge`, and `loaded`.

```sh
export PYTHONPATH=sim
rf_tl=sim/benches/rf_tl
scratch=$(mktemp -d)
python3 layout/rf_passives/generate.py --out "$scratch/layout"
python3 "$rf_tl/attach.py" --gds "$scratch/layout/cells/rf_tl.gds" --out "$scratch/bank/testbench"
python3 "$rf_tl/attach.py" --fine --gds "$scratch/layout/cells/rf_tl.gds" --out "$scratch/fine/testbench"
for bench in bank fine; do
    python3 -m harness.cli run "$scratch/$bench" --backend local --no-write --point tt,27,3.3 --unit-timeout 8400 --num-threads 1
done
python3 "$rf_tl/attach_group.py" m4_s loaded "$scratch/bank/testbench" "$scratch/group/testbench"
python3 -m harness.cli run "$scratch/group" --backend klt --no-write --point tt,27,3.3 --unit-timeout 2800 --num-threads 1
python3 "$rf_tl/attach_group.py" --receiver m4_s loaded "$scratch/bank/testbench" "$scratch/receiver/testbench"
python3 "$rf_tl/attach_tables.py" "$rf_tl/attach/nominal"
```

### Extracted ring attachment at the ring extremes

**All eight lines meet the 10× screen at FF, −40 °C, 3.63 V and at SS, 125 °C,
2.97 V.** These are the points with every line's smallest and largest schematic
`Δt_d`, and two of the three points with a mismatch campaign. The extracted
bank and its open, bridged and loaded cases are the nominal ones, run on the
batch fleet at the standard solver step. Each floor takes the larger of the
open and bridged residuals and adds three times the schematic mismatch
deviation from the same PVT point, raised to its one-sided 95% upper bound.

| Line | FF open / bridge (ps) | FF shift / upper floor | SS open / bridge (ps) | SS shift / upper floor |
|---|---:|---:|---:|---:|
| `m4_s_1mm` | -3.59 / +0.97 | 32.3 | -7.63 / +1.93 | 25.5 |
| `m4_s_3mm` | -3.56 / +1.03 | 64.6 | -7.55 / +2.03 | 49.6 |
| `m4_u_1mm` | -1.46 / +0.49 | 31.9 | -3.07 / +1.12 | 23.4 |
| `m4_u_3mm` | -1.40 / +0.54 | 64.9 | -2.91 / +1.26 | 46.6 |
| `m5_s_1mm` | -3.11 / +1.73 | 33.0 | -6.60 / +3.54 | 25.6 |
| `m5_s_3mm` | -3.06 / +1.77 | 66.3 | -6.53 / +3.62 | 50.2 |
| `m5_u_1mm` | -1.51 / +0.95 | 31.3 | -3.19 / +1.92 | 22.9 |
| `m5_u_3mm` | -1.37 / +1.12 | 64.6 | -2.80 / +2.31 | 46.4 |

The weakest case is the 1 mm unshielded Metal5 line at SS, 22.9×. Unlike the
nominal screen, these two points have no fine-step run, no selected-group
probes and no receiver-gate delay. At nominal those controls moved the
residuals and loaded shifts by less than 0.6 ps. [Further points](#extracted-ring-attachment-over-pvt)
were run later. The mismatch campaign is a schematic one, and ideal shared
supplies and the fixed line-body model remain assumptions.
[FF record](attach/records/20261231-165541-be6bf14.md) ·
[SS record](attach/records/20261231-165544-be6bf14.md) ·
[Floors](attach/pvt/20261231-be6bf14/floor.csv) ·
[Input records](attach/pvt/20261231-be6bf14/inputs.json) ·
[Log digests](attach/pvt/20261231-be6bf14/log-sha256.json).

To repeat one point and rebuild the table, from the repository root:

```sh
export PYTHONPATH=sim
rf_tl=sim/benches/rf_tl
python3 -m harness.cli run "$rf_tl/attach" --backend klt --corners ff --temps=-40 --supplies=3.63 \
    --unit-timeout 3450 --fleet-wait-s 6000 --subset-reason "Fast-ring extreme of the extracted delay residual."
python3 "$rf_tl/attach_pvt.py" "$rf_tl/attach/pvt/20261231-be6bf14"
```

For the slow point use `--corners ss --temps=125 --supplies=2.97`.

### Extracted ring attachment over PVT

**All eight lines meet the 10× screen at all 20 points run.** They are the
temperature and supply extremes (−40 and 125 °C, 2.97 and 3.63 V) of `tt`, `ff`,
`ss` and `fs`, and 27 °C, 3.30 V for the same four processes. No `sf` point has an
extraction, nor has any point with only one of temperature and supply at nominal.

The bank, its three cases and the solver step are those of the two sections
above. The mismatch campaigns sampled three PVT points only. Here every point
takes the deviation of one of them, `ss`, 125 °C, 2.97 V, at its one-sided 95%
upper bound. It is the largest of the three for every line, and the table
script refuses a point that is not. That it also bounds the unsampled points
is an assumption: the deviation grew with the ring period across the three
campaigns, and this is the slowest ring of the 45-point schematic grid. The
last column is the deviation each line could tolerate at its tightest point,
against the upper bound used.

| Line | Open residual (ps) | Bridged residual (ps) | Loaded shift (ps) | Smallest shift / upper floor | Deviation tolerated / used (ps) |
|---|---:|---:|---:|---:|---:|
| `m4_s_1mm` | -7.63 to -3.59 | +0.97 to +1.93 | 244.4 to 523.6 | 14.8 | 6.95 / 4.31 |
| `m4_s_3mm` | -7.55 to -3.56 | +1.03 to +2.03 | 580.8 to 1292.8 | 26.3 | 18.18 / 6.17 |
| `m4_u_1mm` | -3.07 to -1.46 | +0.49 to +1.12 | 149.7 to 319.6 | 12.4 | 4.51 / 3.53 |
| `m4_u_3mm` | -2.91 to -1.40 | +0.54 to +1.26 | 392.8 to 852.1 | 23.4 | 12.63 / 5.13 |
| `m5_s_1mm` | -6.60 to -3.11 | +1.73 to +3.54 | 229.6 to 491.6 | 14.6 | 6.62 / 4.19 |
| `m5_s_3mm` | -6.53 to -3.06 | +1.77 to +3.62 | 558.7 to 1237.9 | 26.3 | 17.60 / 6.05 |
| `m5_u_1mm` | -3.19 to -1.51 | +0.95 to +1.92 | 147.0 to 313.9 | 12.2 | 4.40 / 3.50 |
| `m5_u_3mm` | -2.80 to -1.37 | +1.12 to +2.31 | 388.0 to 841.0 | 23.2 | 12.48 / 5.11 |

Every line has its smallest ratio at `ff`, −40 °C, 3.63 V, where the shift is
smallest and the borrowed deviation is most pessimistic. With that point's own
campaign the ratios there are 31.3 to 66.3
([above](#extracted-ring-attachment-at-the-ring-extremes)). The fast and slow
extremes were run again in this grid. Both repeat their earlier records with
identical measurements.

These points use the standard solver step, with no fine-step run,
selected-group probe or receiver-gate delay away from nominal. Ideal shared
supplies, the schematic mismatch campaign and the fixed line-body model remain
assumptions. The result is CMOS stage-driving-line switching delay, as at nominal.
[Every point](attach/pvt/20270102-79c93a9/floor.csv) ·
[Per-line extremes](attach/pvt/20270102-79c93a9/summary.csv) ·
[Record list](attach/pvt/20270102-79c93a9/inputs.json) ·
[Log digests](attach/pvt/20270102-79c93a9/log-sha256.json).

A point takes 18 to 55 minutes and four run at once, so the grid goes as jobs of
at most four points, each with an explicit wall bound:

```sh
export PYTHONPATH=sim
rf_tl=sim/benches/rf_tl
python3 -m harness.cli run "$rf_tl/attach" --backend klt --corners ff --temps=-40,125 --supplies=2.97,3.63 \
    --unit-timeout 3400 --job-timeout 3550 --fleet-wait-s 6600 \
    --subset-reason "Temperature and supply extremes of one process for the extracted delay floor."
python3 "$rf_tl/attach_pvt.py" "$rf_tl/attach/pvt/20270102-79c93a9"
```

## Far head through the bank supply rails

`bank` instantiates the whole bank and drives only its published pins. Both
supply rails carry PDK `rm3` segments between consecutive heads over the full
placement pitch; head internals keep ideal rails. It selects the farthest line
head (`m4_s_3mm`, with the 200 fF fixture) and its adjacent blank together and
leaves the other ten idle. CBCM integrates two cycles. The limits are those of
`modes`. It is a `slow` test.

At TT, 27 °C, 3.3 V with 6 µm VDD and VSS rails the bank meets every limit:

| Measure | Result | Limit |
|---|---:|---:|
| `control_ff` | 202.9 fF | 190–210 fF |
| `discharged_frac` | < 0.001 | ≤ 0.05 |
| `ring_pg_min_frac` | 0.966 | ≥ 0.95 |
| `ring_ng_max_frac` | 0.020 | ≤ 0.05 |
| `divide_ratio`, `blank_divide_ratio` | 32.000, 32.002 | 31.9–32.1 |

Loaded and blank rings run at 361.4 and 559.5 MHz. The ring-mode margin on
`ring_pg_min_frac` is small here. The field-loaded bank below covers it over
PVT for the far 3 mm shielded Metal4 pair.

The reused dynamic divider has no static state, so each head switches the
divider's supply with a PMOS header that is off while `analog=1`. A released
ring draws leakage only, because its first receiver is gated by the ring enable.

### Geometry-loaded bank

`bank_field` uses the same rail segments with all eight field-derived line
loads. Only the far 3 mm shielded Metal4 line and its blank are selected.
The two CBCM supplies enter through independent ideal meters. The head
supplies come through the bank rails, while the head-internal routing,
phase clocks, mode and select drives are ideal. Two CBCM cycles (265–585 ns)
measure the line against its 391.0 fF field target. During the mode handoff
both clock voltages must be below 5% of supply from the 99% to 1% crossing
of the mode input. The ring window samples both selected heads after startup.

At TT, 27 °C and 3.30 V, all 16 checks passed. Both clocks measured 0 V
during the handoff. The CBCM readback was 393.7 fF (+0.69%) and both ring
enables stayed below 1.02% of supply during integration. The far end of the
line reached 99.9999% high and less than 0.00004% low. Over the 660–910 ns
ring window, the far VDD minimum was 3.226 V and VSS maximum was 65.4 mV.
The loaded ring ran at 312.5 MHz and the blank at 572.1 MHz, giving
`Δt_d = 726.1 ps`. Across the two heads the CBCM PMOS gates stayed above
97.5% of the applied supply and the NMOS gates below 2.03%. The loaded and
blank dividers spanned 32.002 and 31.996 ring periods, respectively.
[Dead-time bank record](bank_field/records/20261230-125454-6615c60.md) ·
[Raw rail, clock and timing measurements](bank_field/corners/20261230-125454-6615c60/tt_27c_3.30v.log).

An earlier run used the existing 200 fF fixture's handoff timing with the
391.0 fF field load installed. Its mode fell at 610–611 ns, during the
charge clock's 585–625 ns pulse. The far line read 393.7 fF, and its loaded
and blank dividers delivered 32.003 and 32.002 ring periods. This record
characterizes an active-clock transition. The live bench switches at
635–636 ns, after the charge clock falls and before the discharge clock
rises at 665 ns.
[Active-clock record](bank_field/records/20261230-124248-4a07062.md).

### Geometry-loaded bank over PVT

The dead-time bench ran over tt/ff/ss/fs/sf, −40/27/125 °C and
2.97/3.30/3.63 V with the same limits. For this grid the ring window is
660–1150 ns for gate and rail extrema, and periods and count edges are read
from 735 ns, past the divider's partial first count cycle. All 45 points pass.

| Measure | Range over 45 points | Limit |
|---|---:|---:|
| `line_ff` | 393.1–395.1 fF (+0.5 to +1.0 % of 391.0 fF) | 371.5–410.6 fF |
| `ring_pg_min_frac` | 0.9545 (fs, 125 °C, 3.63 V) – 0.9753 | ≥ 0.95 |
| `blank_pg_min_frac` | 0.9544 (tt, 125 °C, 3.30 V) – 0.9749 | ≥ 0.95 |
| `ring_ng_max_frac`, `blank_ng_max_frac` | at most 0.0284 | ≤ 0.05 |
| `ring_en_*` during CBCM | at most 0.0121 | ≤ 0.05 |
| `divide_ratio`, `blank_divide_ratio` | 31.991–32.006 | 31.9–32.1 |
| Loaded ring | 196–452 MHz | reported |
| Blank ring | 358–834 MHz | reported |
| `line_delay_s` (`Δt_d`) | 507–1153 ps | ≥ 1 ps (positive shift) |
| Far VDD minimum | 2.891 V at a 2.97 V supply | reported |
| Far VSS maximum | 99.9 mV | reported |

Both clocks read 0 V through the mode handoff at every point. The smallest
ring gate margin is 0.0044 of the supply. These results cover the selected far
pair with field loads, 6 µm rails, ideal head-internal routing and ideal
drives. The other line geometries have not been run through the bank rails over
PVT, and `Δt_d` here is not compared with `Δt_floor`.

The grid ran as 15 process and temperature slices,
[`20261230-220850`](bank_field/records/20261230-220850-33d4440.md) to
[`20261230-220946`](bank_field/records/20261230-220946-33d4440.md). Fourteen
pass. The
[fs, −40 °C slice](bank_field/records/20261230-220926-33d4440.md) is `error`:
its 3.30 and 3.63 V units hit the 1150 s limit. Those two points were
[rerun with a longer limit](bank_field/records/20261230-223853-bc53c1f.md)
and pass.

## Reproduce

Run from the repository root with the pinned layout and simulation toolchains.
The field solver's pinned Python dependencies are in
[requirements.txt](field/requirements.txt). Generate records in new
directories. The extractor checks the GDS digest and the PDK revision.

```sh
python3 layout/rf_passives/generate.py
field=sim/benches/rf_tl/field
replay=$(mktemp -d)
python3 -m pip install -r "$field/requirements.txt"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
python3 "$field/extract.py" "$replay/baseline" --spacing-um 0.35 --growth 1.55
python3 "$field/extract.py" "$replay/refined"
python3 "$field/extract.py" "$replay/insulating" --spacing-um 0.35 --growth 1.55 --boundary insulating
```

To repeat an independent surface solve, extract a deck from the FasterCap
record's `inputs.zip` and run `FasterCap -b -a0.005 -f0 m5_s_1mm_folded.lst`
in that directory. Use `-a0.0025` for the unshielded cases. The recorded
Linux build used wxBase 3.2.4 and the following source revisions.
[FasterCap](https://github.com/ediloren/FasterCap/tree/b42179a8fdd25ab42fe45527282b4a738d7e7f87) ·
[Geometry](https://github.com/ediloren/Geometry/tree/de03ffebfd5013b96102bd60f71c8fe8b73870e2) ·
[LinAlgebra](https://github.com/ediloren/LinAlgebra/tree/627132d70bfd7eadd727f930286938a5a01d9914).

Replay the circuit benches using the committed field record. The retained
local deck contains absolute include paths from its run. The nominal replay
below recomposes them from the frozen inputs for the current checkout.

```sh
stimulus=sim/benches/rf_tl/cbcm/stimulus/tl_cbcm_stimulus
klt netlist "$stimulus.sch" -o "$stimulus.spice" --block --relative-paths --check
python3 sim/benches/rf_tl/render.py
frozen=sim/benches/rf_tl/cbcm/corners/20261230-113912-fac1dce/frozen
PYTHONPATH=sim python3 -m harness.cli run "$frozen" --backend local --point tt,27,3.3 --no-write --num-threads 1 --workdir "$(mktemp -d)"
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/kelvin --backend local --point tt,27,3.3 --no-write --num-threads 1
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/modes --backend local --point tt,27,3.3 --no-write --num-threads 1
pytest -q verification/test_rf_tl_bench.py -k bank
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/kelvin --backend klt --unit-timeout 45
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/modes --backend klt --unit-timeout 75
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/cbcm --backend klt --unit-timeout 75
```

To repeat the nominal ring and its two sensitivity controls, substitute any
of `m4_s`, `m4_u`, `m5_s` or `m5_u` below. The single-point KLT runs use the
local ngspice and retain their reports under each scratch directory.

```sh
export PYTHONPATH=sim
rf_tl=sim/benches/rf_tl
group=m4_s
record=20261230-123134-d6867ed
frozen="$rf_tl/ring_$group/corners/$record/frozen"
python3 -m harness.cli run "$frozen" --backend local --no-write --num-threads 1 --unit-timeout 900 --workdir "$(mktemp -d)"
replay=$(mktemp -d)
for variant in fine ladder; do
    python3 "$rf_tl/refine_ring.py" "$variant" "$frozen" "$replay/$variant/testbench"
    python3 -m harness.cli run "$replay/$variant" --backend klt --no-write --unit-timeout 900
done
python3 -m harness.cli run "$rf_tl/bank_field" --backend local --point tt,27,3.3 --no-write --num-threads 1 --unit-timeout 1200
```

On a configured fleet submitter, run the geometry-specific ring matrix in
nine-point process slices. Start slices of one group at least a second apart
if they run from separate checkouts, since record ids are per second. A 360-second unit limit leaves each slice below
the fleet's one-hour ceiling. Repeat for each of the four groups.

```sh
for corner in tt ff ss fs sf; do
    python3 -m harness.cli run "$rf_tl/ring_$group" --backend klt --corners "$corner" \
        --unit-timeout 360 --subset-reason "Nine-point $corner process slice of the RF-TL timing matrix."
done
```

The harness sends the 45 PVT points per bench to `klt sim` with a 600-second
capacity wait. It freezes the generated SPICE fragments from LVS, validates
worker provenance and applies the manifest limits when recording each grid.

The `bank` bench declares a nominal-point check. `bank_field` declares the
45-point grid, and its units need the fleet. Run it in process and temperature
slices; the slow fs, −40 °C points also need the supply slice:

```sh
for corner in tt ff ss fs sf; do
    for temp in -40 27 125; do
        python3 -m harness.cli run "$rf_tl/bank_field" --backend klt --corners "$corner" \
            --temps="$temp" --unit-timeout 1150 --subset-reason "One slice of the loaded-bank PVT grid."
    done
done
python3 -m harness.cli run "$rf_tl/bank_field" --backend klt --corners fs --temps=-40 \
    --supplies=3.3,3.63 --unit-timeout 1730 --subset-reason "Slow points of the fs, -40 C slice."
```

The harness refuses a PDK other than the pinned one. On a host whose default
install differs, point `GF180_PDK_PATH` at the pinned `gf180mcuD` directory.
