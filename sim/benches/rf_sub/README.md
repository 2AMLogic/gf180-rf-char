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
(`klt sim` batch fleet, `--wait-for-capacity 600`). Evidence records are under
`<bench>/records/`.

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
