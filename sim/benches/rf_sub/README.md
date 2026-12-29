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

**No evidence records yet.** The 45-point grids have not run: the batch fleet
refused every submit on 2026-12-29 (`batch_no_capacity`,
`batch_concurrency_cap`). The claims in each `tb.json` are untested over PVT.
To record them:

```sh
python3 sim/benches/rf_sub/bench.py submit detector   # then status, attach, record
python3 sim/benches/rf_sub/bench.py submit supply
```

## Circuit

Per victim: the `10×10 µm` `n+` contact (diode), an `8 µm × 2 µm`
`ppolyf_u_1k` gate-bias resistor, an `8×8 µm` MIM calibration capacitor behind
an nfet pass switch, a two-finger `4 µm / 0.28 µm` nfet square-law detector and
a series select switch. It follows the sub bay in
`layout/rf_char_mvp/rf_tl_sub.py`; the `rf_sub` cell under
`layout/rf_passives/` is not drawn yet, so there are no post-layout parasitics.

`supply` also carries the as-built isolated victim. Its contact sits in an
`LVPWELL` pocket tied to the victim return inside a deep n-well on decoupled `V_DD`,
with the `pw/dnw` and `dnw/psub` junction diodes sized from the same layout.
With shared returns the deep n-well uses the aggressor's rail. With separated
returns it has its own decoupled feed. The ratified row ties **both** wells
to decoupled `V_DD`. Qualification of that bias remains open. The proposed
decision record documents the DC operating points and the row change under
consideration. [DR-0004](../../../spec/decision-records/DR-0004-rf-sub-well-bias.md)

Each supply shift uses its own loaded aggressor buffer. The bench checks its
peak-to-peak output voltage relative to the buffer's local return over the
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

`supply` differences two ringing waveforms, and its result depends on the
solver. At `tt`, `27 °C`, `3.3 V`, the largest difference across all twelve
shifts between the committed `5 ps` trapezoidal setting and `2 ps` Gear
with `reltol=1e-6` was `4.36 nA`. It occurred on the shared-return baseline
at `500 MHz` (`14.11 nA` and `18.47 nA` respectively). Allow about `5 nA`
for solver sensitivity at this point. Its magnitude at other corners is open.

## Single-corner bring-up (not evidence)

One local debug corner (`tt`, `27 °C`, `3.3 V`), for orientation only:

| Quantity | 100 MHz | 200 MHz | 500 MHz |
|---|---|---|---|
| Smallest injected tone at the gate (mV) | 1.5 | 2.7 | 4.3 |
| Bus current shift for that tone (nA) | 1.7 | 5.5 | 14 |
| Calibrator level at the gate (V) | 0.96 | 0.87 | 0.67 |
| Calibrator bus current shift (µA) | 103 | 172 | 212 |
| Supply-only shift, shared return, baseline (nA) | 2 | 5 | 14 |

The detector's baseline current is `31.6 µA`.

At this point all twelve loaded outputs passed the swing check
(1.08–1.12 times the applied supply peak-to-peak, including ringing).
The full `supply` deck took 32 s of local engine time against the 70 s
fleet-unit budget.

## Calibration qualification

`detector` divides each bus current shift by the mean-square gate voltage about
the bias, for every transfer tone (`gain_<f>_<k>`) and for the calibrator
(`cal_gain_<f>`). `cal_ratio_<f>_<k>` is calibrator over transfer. The checks
require the ratio within `10 %` (an assumed band) for the two largest tones at
each frequency; where that fails the detector gain is **unresolved**.

The calibrator puts `0.7–1 V` on the detector gate, far above the transfer
sweep. At `100 MHz` (`tt`, `27 °C`, `3.3 V`) review measured `1.535 mA/V²` for a
`5 mV` tone against `0.748 mA/V²` for the calibrator. The six checked
nominal ratios were 0.488–0.575, all below 0.9. Sizing the injection down
belongs with the `rf_sub` cell.
