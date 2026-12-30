# rf_sub benches — RF-SUB detector, calibrator and supply coupling

Simulation benches for the `RF-SUB` row of the ratified
[structure map](../../../spec/structure-map.md). They check that the
relative-attenuation readout is **measurable**. Nothing here says silicon or
the PDK models match, and **substrate transfer is not modelled**: the PDK has
no substrate network, so the tone reaches the victim through an assumed
capacitor and results are stated against the amplitude at the detector gate.

| Bench | Question | On-die reference, as bench |
|---|---|---|
| `detector` | What tone at the victim gate moves the DC bus current measurably, and what does the calibrator inject? | aggressor-off baseline copy; switched capacitive calibrator (`cal_en`) |
| `supply` | How large is the DC shift from supply/return current alone for the baseline and as-built isolated victim? | aggressor-off copy on identical rails |

Testbenches are written by `render.py`; runs go through `bench.py`
(`klt sim` batch fleet, `--wait-for-capacity 600`). Corners come from the
shared harness selection, so `python3 -m harness.cli run benches/rf_sub/<bench>`
composes the same models. `record` refuses a worker whose PDK stamp or engine
does not meet `sim/toolchain.json`, and exits `1` when the recorded grid does
not pass. For single-point bring-up, `run-local` prints the backend reported
by `klt sim`, the measurements and each failed limit. A failed check exits
`1` even when ngspice completes. Batch records identify their worker and job
from the collected report. Repeating `record` for the same accepted job and
request returns the existing record and its electrical verdict. A subset of the
mandated PVT matrix is refused at `submit` and `record` unless
`--subset-reason` justifies it; the reason given at `submit` is kept with the job
and written into the record.

The family runner accepts one deck per PVT point. For manifests declaring
`evidence.monte_carlo`, use the shared harness with `run --backend klt` to
plan seeded samples and controls.

## PVT results

Both grids ran on the batch fleet over tt/ff/ss/fs/sf, −40/27/125 °C and
2.97/3.30/3.63 V (45 points each) with the pinned PDK and ngspice 47. They use
the schematic circuit below, not a delivered layout.

| Grid | Record | Verdict |
|---|---|---|
| `detector` | [`20261230-063510-8af7a67`](detector/records/20261230-063510-8af7a67.md) | **fail** (calibration ratio) |
| `supply` | [`20261230-065532-a28d8d5`](supply/records/20261230-065532-a28d8d5.md) | pass |

**Detector gain is not qualified over PVT.** Eight of the 270 checked ratios
are below 0.9, all on the largest tone at −40 °C:

| Tone | Failing points | Ratio |
|---|---|---|
| 100 MHz | none | — |
| 200 MHz | `ss`, 2.97 and 3.30 V | 0.891–0.899 |
| 500 MHz | `ss` and `sf`, all three supplies | 0.787–0.879 |

The detector's baseline current is smallest at these corners (about 1.1 µA at
`ss` and 2.2 µA at `sf`, against 143 µA at most), so the largest tone leaves
the square-law range that the calibrator sits in. The manifest limits are
unchanged. A fixed gate bias does not hold the detector's operating point over
process and temperature; the `rf_sub` cell work has to address that.

The smallest injected tone moves the bus current by less than the assumed
10 nA resolution at all 45 points at 100 and 200 MHz and at 27 points at
500 MHz. The third tone (11–46 mV at the gate) exceeds it everywhere.

**Supply/return coupling.** The table gives the largest magnitudes from the
45-point trapezoidal sweep for the simulated buffer, load and rail network.
The isolated rows use the as-built well ties. Substrate coupling is outside
the scope of this bench.

| Victim and return | 100 MHz | 200 MHz | 500 MHz |
|---|---:|---:|---:|
| Baseline, shared | 335 nA | 541 nA | 1511 nA |
| Baseline, separated | 93 nA | 81 nA | 54 nA |
| Isolated (as built), shared | 223 nA | 391 nA | 1417 nA |
| Isolated (as built), separated | 96 nA | 84 nA | 67 nA |

Two 200 MHz results were repeated in ngspice 47 with the pinned PDK and the
same 20–60 ns averaging window. The table gives signed current shifts.
To reproduce the Gear runs, use the linked decks with `method=gear`, the
tolerance shown below and both `tran` step arguments set to 2 ps.

| Victim and corner | Trapezoidal, 5 ps, `reltol=1e-4` | Gear, 2 ps, `reltol=1e-5` | Absolute difference |
|---|---:|---:|---:|
| Baseline, shared, [`ss`, 125 °C, 3.30 V](supply/corners/20261230-065532-a28d8d5/ss_125c_3.30v.spice) | +10.41 nA | −3.06 nA | 13.47 nA |
| Isolated, shared, [`ff`, −40 °C, 3.63 V](supply/corners/20261230-065532-a28d8d5/ff_-40c_3.63v.spice) | +390.72 nA | +363.86 nA | 26.86 nA |

The baseline shared-return shift at the `ss` point is **numerically
unresolved at 10 nA**. Its sign changes and `below_res_shr_200` changes from
0 to 1. The `ff` point sets the isolated shared-return maximum at 200 MHz in
the trapezoidal grid. Both settings pass the supply operating checks at both
points. The recorded `below_res_*` values describe the archived solver run.

### Timing correction for the archived fleet records

Each record's **Wall time** field sums the durations of 45 units whose
execution overlapped. The bundled fleet reports give the remote elapsed time
and individual unit durations.

| Grid | Summed unit durations | Remote elapsed time | Longest unit |
|---|---:|---:|---:|
| [`detector`](detector/corners/20261230-063510-8af7a67/klt-sim.report.json.gz) | 349.30 s | 139 s | 8.178 s |
| [`supply`](supply/corners/20261230-065532-a28d8d5/klt-sim.report.json.gz) | 1,279.54 s | 349 s | 33.795 s |

To repeat a grid, set `GF180_PDK_PATH` to the pinned PDK if the host default
differs. Every archived `supply` unit finished within its 70 s fleet budget.

```sh
python3 sim/benches/rf_sub/bench.py submit detector   # then status, attach, record
python3 sim/benches/rf_sub/bench.py submit supply
```

## Circuit

Per victim: the `10×10 µm` `n+` contact (diode), a 38:2 `ppolyf_u_1k`
divider (2 µm wide; `38 µm` and `2 µm` long) on the calibrator drive, an `8 µm × 2 µm`
`ppolyf_u_1k` gate-bias resistor, an `8×8 µm` MIM calibration capacitor behind
an nfet pass switch, a two-finger `4 µm / 0.28 µm` nfet square-law detector and
a series select switch. It follows the sub bay in
`layout/rf_char_mvp/rf_tl_sub.py` apart from the calibrator divider, which that
bay does not have; the `rf_sub` cell under
`layout/rf_passives/` is not drawn yet, so there are no post-layout parasitics.

`supply` also carries the as-built isolated victim. Its contact sits in an
`LVPWELL` pocket tied to the victim return inside a deep n-well on decoupled `V_DD`,
with the `pw/dnw` and `dnw/psub` junction diodes sized from the same layout.
With shared returns the deep n-well uses the aggressor's rail. With separated
returns it has its own decoupled feed. The ratified row ties **both** wells
to decoupled `V_DD`. Qualification of that bias remains open. The proposed
decision record documents the DC operating points and the row change under
consideration. [DR-0004](../../../spec/decision-records/DR-0004-rf-sub-well-bias.md)

Both victim subcircuits use the formal pin `victim_return` because ngspice
maps `gnd` to global node `0` even inside a subcircuit. The detector sources,
transistor bodies, bias resistor and bus filter follow the same local return.
The shared route uses the aggressor's `vss_*` node. The separated route uses
`gnd_*` through its own rail impedance to the common bond.

Each supply shift uses its own four-finger buffer driven by an ideal clock.
The load is the AC coupling capacitor, biased contact and local rail network.
The macro's ring stages, divider and pair decoders can change the switching
current on those rails. The shifts below apply only to the simulated buffer and
load. A bound for the macro requires the full switching path.

The bench checks the buffer's peak-to-peak output voltage relative to its local return over the
current averaging window. The assumed minimum swing is 80% of that point's
supply. Each driven contact must stay above its own aggressor return over
that window. The bench records the minimum difference and applies a 1 µV
floor to exclude zero bias. Each victim and its aggressor-off twin must also draw at least
1 µA on their respective readout buses over that window. This is a bench
assumption for an active readout. An active pair can report zero coupling.
The `detector` bench uses the baseline victim only.

Assumed values (not PDK data) are the `.param` lines at the top of each netlist:
injection capacitor, bus resistance and voltage, rail and common-return
impedance, isolated-victim well tie resistances, detector gate bias, and a `10 nA` readout resolution for a current
difference.

## Solver settings

`supply` subtracts two ringing waveforms. At `tt`, `27 °C`, `3.3 V` both
solvers passed the supply checks in ngspice 47 with the pinned PDK. The largest
absolute difference across the twelve shifts was `15.96 nA` on the isolated
victim, shared return, at `200 MHz`. The baseline on that rail differed by
`15.27 nA`. The Gear repeat used `reltol=1e-5`; at `1e-6` it did not converge. Both differences exceed the assumed `10 nA` readout resolution.
The [PVT results](#pvt-results) include two additional corner comparisons.
The `supply` manifest notes carry these observations into new records. Each
record also reports `below_res_*`, which is 1 where that run's shift magnitude
is at or below the assumed `10 nA` resolution.

## Single-corner bring-up (not evidence)

One local debug corner (`tt`, `27 °C`, `3.3 V`), for orientation only:

| Quantity | 100 MHz | 200 MHz | 500 MHz |
|---|---|---|---|
| Smallest injected tone at the gate (mV) | 1.5 | 2.7 | 4.3 |
| Bus current shift for that tone (nA) | 1.7 | 5.5 | 14 |
| Calibrator level at the gate (mV) | 68 | 61 | 47 |
| Calibrator bus current shift (µA) | 1.15 | 1.83 | 2.04 |
| `cal_ratio`, two largest tones | 0.988, 0.996 | 0.992, 1.018 | 0.999, 1.065 |

The detector's baseline current is `31.6 µA`.

The `supply` bench averages the difference between switching and static bus
currents from 20 to 60 ns. Each cell gives the signed shift in nA with the
committed 5 ps trapezoidal setting (`reltol=1e-4`) followed by the 2 ps Gear
repeat (`reltol=1e-5`).

| Victim and return | 100 MHz | 200 MHz | 500 MHz |
|---|---:|---:|---:|
| Baseline, shared | +55.59 / +55.08 | +81.35 / +66.08 | +318.44 / +304.32 |
| Baseline, separated | +32.07 / +31.72 | +28.29 / +28.11 | +21.02 / +18.84 |
| Isolated, shared | +29.73 / +28.70 | +29.61 / +13.65 | +148.91 / +134.48 |
| Isolated, separated | +32.95 / +32.71 | +30.10 / +30.22 | +30.15 / +28.49 |

All twelve shifts exceed the assumed 10 nA readout resolution under both
solvers, and are larger than the bus current shift for the smallest injected
tones above. Each victim's calibrator drive is its own aggressor's output, as
on die, so the shifts include the divider's current. With the drive held static
low instead, every trapezoidal shift was 35–38 nA lower. All twelve loaded
outputs passed the swing check (1.07–1.12 times the applied supply
peak-to-peak, including ringing). Local engine time on a loaded shared host
exceeded 70 s. The fleet measurements are given in the
[timing correction](#timing-correction-for-the-archived-fleet-records).

## Calibration qualification

`detector` divides each bus current shift by the mean-square gate voltage about
the bias, for every transfer tone (`gain_<f>_<k>`) and for the calibrator
(`cal_gain_<f>`). `cal_ratio_<f>_<k>` is calibrator over transfer. The checks
require the ratio within `10 %` (an assumed band) for the two largest tones at
each frequency; where that fails the detector gain is **unresolved**.

A point that fails a ratio check fails the record, and the record then supports
no detector gain claim.

The calibrator drive is divided before the `cal_en` switch so that its level at
the gate is 47–68 mV at the nominal corner. At 200 and 500 MHz that is inside
the transfer sweep; at 100 MHz it is above the largest tone (50 mV). Without
the divider it was 0.67–0.96 V and the six checked ratios were 0.488–0.575. The
nominal ratios are now 0.988–1.065 and the point passes; the corners that do
not are listed under [PVT results](#pvt-results). The divider draws current from the drive whenever the drive is high,
about 0.17 mA at 3.3 V by its nominal 20 kΩ, whatever `cal_en` is, and returns
it into the victim return. On die that drive is the aggressor's own output, so
the current is synchronous with the measurement; `supply` includes it. The
`rf_sub` cell has to carry the divider or replace it with one that draws less.
