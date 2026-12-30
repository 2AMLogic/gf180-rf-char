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
the schematic circuit below, not a delivered layout, and the current-set
[detector bias](#detector-bias).

| Grid | Record | Verdict |
|---|---|---|
| `detector` | [`20261230-085846-5eb129d`](detector/records/20261230-085846-5eb129d.md) | pass |
| `supply` | [`20261230-090051-5eb129d`](supply/records/20261230-090051-5eb129d.md) | pass |

Two earlier records used a fixed 0.7 V gate bias and are superseded:
[`detector 20261230-063510-8af7a67`](detector/records/20261230-063510-8af7a67.md)
(**fail**) and
[`supply 20261230-065532-a28d8d5`](supply/records/20261230-065532-a28d8d5.md).
In the first, eight of the 270 checked ratios were below 0.9, all on the largest
tone at −40 °C (0.891–0.899 at 200 MHz in `ss`, 0.787–0.879 at 500 MHz in `ss`
and `sf`). The detector's current fell to about 1.1 µA at `ss` there, and the
largest tone left the range the calibrator sits in.

**Detector gain check.** All 270 checked ratios are within 0.9–1.1, as are the
other 270 on the two smaller tones. The overall range is 0.974–1.0995. **The
upper margin is very small**: 1.0995 at 500 MHz, largest tone, `fs`, −40 °C,
2.97 V, against a limit of 1.1. At that point both finer Gear runs stayed
below the limit. The detector's baseline current is 34.3–40.2 µA over the
45 points. The ratio limits are unchanged. [Solver comparison](#solver-settings)

| Tone | Ratio, two checked tones | Largest tone at the gate (mV) | Calibrator at the gate (mV) |
|---|---|---:|---:|
| 100 MHz | 0.975–1.004 | 38–63 | 56–79 |
| 200 MHz | 0.980–1.041 | 71–105 | 50–75 |
| 500 MHz | 0.994–1.0995 | 130–152 | 38–58 |

**Sensitivity** against the assumed 10 nA difference resolution:

| Injected tone | 100 MHz, gate (mV) | 200 MHz, gate (mV) | 500 MHz, gate (mV) | Points at or below 10 nA (100 / 200 / 500 MHz) |
|---|---:|---:|---:|---|
| Smallest | 1.1–1.9 | 2.1–3.2 | 3.9–4.6 | 45 / 45 / 15 |
| Second | 3.8–6.3 | 7.1–10.5 | 13.0–15.2 | 3 / 0 / 0 |
| Third | 11–19 | 21–32 | 39–46 | 0 / 0 / 0 |

The smallest tone is unresolved at 100 and 200 MHz at every point.

**Supply/return coupling.** The table gives the largest magnitudes from the
45-point trapezoidal sweep for the simulated buffer, load and rail network.
The isolated rows use the as-built well ties. Substrate coupling is outside
the scope of this bench.

| Victim and return | 100 MHz | 200 MHz | 500 MHz |
|---|---:|---:|---:|
| Baseline, shared | 345 nA | 584 nA | 1634 nA |
| Baseline, separated | 59 nA | 51 nA | 32 nA |
| Isolated (as built), shared | 233 nA | 432 nA | 1524 nA |
| Isolated (as built), separated | 67 nA | 58 nA | 59 nA |

Some shared-return shifts are at or below 10 nA at individual points: baseline
at 1 point (100 MHz) and 4 (200 MHz), isolated at 9 and 6. All separated-return
shifts and all 500 MHz shifts exceed it in the trapezoidal grid.

Across all 540 checks, the loaded outputs' peak-to-peak swing, including
ringing, was 1.0565–1.1824 times the applied supply voltage. All exceeded
the bench minimum of 0.8.

### Timing correction for the superseded fleet records

Each superseded record's **Wall time** field sums the durations of 45 units whose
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
bay does not have. The
[`rf_sub` cell](../../../layout/rf_passives/README.md#the-rf-sub-cell) now draws
the divider. Its parasitics have not been extracted, so the records here are of
the schematic circuit. The statements in these records, and in `render.py`, that
the divider is in no layout predate that cell.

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
impedance, isolated-victim well tie resistances, the 30 µA detector bias current, and a `10 nA` readout resolution for a current
difference.

## Detector bias

The gate bias is set by current. A diode-connected copy of the detector pair
carries 30 µA, and a unity buffer holds `vbias` at its gate voltage, so the
detector's current stays nearly constant over process, temperature and supply.
The replica and buffer are ideal-fed bench elements that stand in for a tester
setting `v_sub_bias` for each die and temperature; neither is drawn, the replica
sits at global ground, and the error of the tester's procedure is not modelled.
The procedure (for example, adjusting `v_sub_bias` until the aggressor-off bus
current reaches a target) or an on-die replica has to be chosen with the
`rf_sub` cell. The bias node must be held stiffly at the tone frequencies: a
bare diode-connected replica with no buffer or decoupling failed the ratio check
in bring-up.

30 µA is an assumed operating target. In single-point bring-up, 20 and 40 µA also
passed at `ss` −40 °C 2.97 V, `ff` 125 °C 3.63 V and `tt` 27 °C 3.3 V.
These probes are not evidence records.

## Solver settings

**Detector gain at the limiting corner.** At `fs`, −40 °C, 2.97 V, the local
20 ps replay of the largest 500 MHz tone reproduced the fleet ratio to all
printed digits. All three runs used ngspice 47, the pinned PDK, Gear
integration and the same 20–120 ns averaging window. To reproduce the finer
runs, set both step arguments of `tran` in the archived deck to the listed
step and set `.options reltol` to the listed tolerance.
[Corner deck](detector/corners/20261230-085846-5eb129d/fs_-40c_2.97v.spice) ·
[Fleet log](detector/corners/20261230-085846-5eb129d/fs_-40c_2.97v.log) ·
[Local measurements and deck hashes](detector/solver-check/fs_-40c_2.97v.csv)

| Step | `reltol` | `cal_ratio_500_4` |
|---:|---:|---:|
| 20 ps | 1e-5 | 1.09950551 |
| 5 ps | 1e-6 | 1.09948563 |
| 2 ps | 1e-6 | 1.09948575 |

The 5 ps ratio fell by 0.00001988 from the fleet value, compared with
0.00049449 of headroom below 1.1 in the fleet run. Refining from 5 ps to
2 ps moved the ratio by +0.00000012. All 19 detector checks passed at this
corner under each setting.

`supply` subtracts two ringing waveforms. Three points were repeated in ngspice
47 with the pinned PDK and the same 20–60 ns window, using `method=gear`,
`reltol=1e-5` and a 2 ps step in place of the committed trapezoidal 5 ps,
`reltol=1e-4`. To repeat the comparison, apply the Gear settings to the
linked decks, setting both `tran` step arguments to 2 ps. The table gives
the largest absolute difference in any shift.

| Point | Shared return | Separated return |
|---|---:|---:|
| [`tt`, 27 °C, 3.30 V](supply/corners/20261230-090051-5eb129d/tt_27c_3.30v.spice) | 17.3 nA | 2.2 nA |
| [`ss`, 125 °C, 3.30 V](supply/corners/20261230-090051-5eb129d/ss_125c_3.30v.spice) | 18.6 nA | 4.3 nA |
| [`ff`, −40 °C, 3.63 V](supply/corners/20261230-090051-5eb129d/ff_-40c_3.63v.spice) | 20.0 nA | 7.3 nA |

Shared-return differences exceed the assumed 10 nA resolution. At the `ss` point
the 200 MHz baseline shared-return shift is −0.82 nA (trapezoidal) against
−12.15 nA (Gear): it is **numerically unresolved at 10 nA**, and its
`below_res_shr_200` flag changes from 1 to 0. Both settings pass the supply
operating checks at all three points. The `supply` manifest notes carry these
observations into new records. Each record's `below_res_*` values describe its
own solver run.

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
the divider it was 0.67–0.96 V and the six checked ratios were 0.488–0.575
(measured with the earlier fixed bias). With the divider and the current-set bias
the nominal ratios are 0.989–1.060. The divider draws current from the drive whenever the drive is high,
about 0.17 mA at 3.3 V by its nominal 20 kΩ, whatever `cal_en` is, and returns
it into the victim return. On die that drive is the aggressor's own output, so
the current is synchronous with the measurement; `supply` includes it. The
`rf_sub` cell carries this divider.
