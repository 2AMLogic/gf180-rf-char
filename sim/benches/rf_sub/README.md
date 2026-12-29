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
| `supply` | How large is the DC shift from supply/return current alone, with no substrate path? | aggressor-off copy on identical rails |

Testbenches are written by `render.py`; runs go through `bench.py`
(`klt sim` batch fleet, `--wait-for-capacity 600`).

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

Assumed values (not PDK data) are the `.param` lines at the top of each netlist:
injection capacitor, bus resistance and voltage, rail and common-return
impedance, detector gate bias, and a `10 nA` readout resolution for a current
difference.

## Solver settings

`supply` differences two ringing waveforms, and its result depends on the
solver. At `20 ps` Gear the shared-return shift at `500 MHz` read `113 nA`;
`2 ps` / `reltol 1e-6` Gear reads `17 nA`, and the committed `5 ps`
trapezoidal setting reads `12 nA` (single local corner, `tt` `27 °C` `3.3 V`).
Treat `supply` shifts as resolved to about `±5 nA`. This convergence check was
not repeated at other corners.

## Single-corner bring-up (not evidence)

One local debug corner (`tt`, `27 °C`, `3.3 V`), for orientation only:

| Quantity | 100 MHz | 200 MHz | 500 MHz |
|---|---|---|---|
| Smallest injected tone at the gate (mV) | 1.5 | 2.7 | 4.3 |
| Bus current shift for that tone (nA) | 1.7 | 5.5 | 14 |
| Calibrator level at the gate (V) | 0.96 | 0.87 | 0.67 |
| Calibrator bus current shift (µA) | 103 | 172 | 212 |
| Supply-only shift, shared return (nA) | 2 | 5 | 12 |

The detector's baseline current is `31.6 µA`.

**Open design point.** The calibrator puts `0.7–1 V` on the detector gate, far
above the tones the transfer sweep covers (up to about `150 mV`), and moves the
bus current by several times its baseline. A gain calibration at that level
says little about the small-signal response. Sizing the injection down belongs
with the `rf_sub` cell.
