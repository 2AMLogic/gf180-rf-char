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
| `bias` | Can an external tester set 30 µA on each of the eight standalone detectors? | Selected detector on the guarded bus, with aggressor and calibrator off |
| `held_gain` | Does holding that setting through 50 Ω change the B50 gain verdict? | Same parked detector, driven calibrator on/off, and a second bank at the same DC bias with a stiff source |
| `bank_supply` | How much does the B50 detector current move when the complete bank drives the dummy or the contact? | Same bank and held code with the oscillator off over the same time windows; the on-die loaded dummy selected by `ctl_en` |
| `bank_handoff` | Does the B50 select level at the dummy-to-B50 handoff depend on the phase of the handoff? | Same bank driving its loaded dummy, over the two raw periods before each handoff |
| `bank_supply_clamped` | With the three bank rails held still, does the B50 select level still drop, and how far does the detector current then move? | `bank_supply` at the same point: the rail clamps are the only change |
| `bank_supply_buffered` | What would driving each victim select gate from its own half of the decoder cell fix, and what would the aggressor drive lose? A what-if that **no layout has**. | `bank_supply` at the same point: the rewired decoders and dummy driver are the only change |
| `bias_return` | With the isolated pockets on the victim return, the tie DR-0004 proposes, can the tester set 30 µA on each of the eight detectors? | `bias` at the same point: the `v_pw_iso` connection and a numerical shunt are the only changes |
| `held_gain_return`, `held_gain_b100`, `held_gain_b200`, `held_gain_b500`, `held_gain_i50`, `held_gain_i100`, `held_gain_i200`, `held_gain_i500` | With that tie, does the calibrator of each of the eight detectors recover the transfer gain? | `held_gain`: the tie, the shunt and, for a detector other than B50, the selected pair are the only changes |
| `bank_supply_return`, `bank_supply_i50` | With that tie, how far does the switching bank move the B50 detector, and the isolated I50 detector? | `bank_supply` at the same point: the `v_pw_iso` connection and, for I50, the addressed and probed pair are the only changes |
| `bias_ac`, `held_gain_ac_{b50,i50}`, `bank_supply_ac_{b50,i50}` | Can an AC-coupled input retain both wells at VDD and keep the detector measurable? At nominal it trims and passes the gain checks, but [supply feedthrough dominates the switching readout](#supply-feedthrough-against-the-direct-connection) | Same trim, two bias impedances, parked reference and loaded dummy on the [alternative bank](#ac-coupled-victim-inputs) |
| `bias_quiet`, `held_gain_quiet_{b50,i50}`, `bank_supply_quiet_{b50,i50}` | How much of that switching shift remains with a [separate victim supply](#separate-victim-supply)? | Same AC inputs, loads, references and limits, with a second lead from external VDD to the pad feeds, wells and victim decouplers |
| `supply_response` | How strongly does local VDD ripple reach the detector gate in each bank, and [through which connection](#supply-feedthrough-against-the-direct-connection)? | Direct-coupled bank at the same current, and the AC-coupled bank with its feeds or wells on a ripple-free supply |

The replica benches come from `render.py`. The standalone benches come from
`bias.py`, `held_gain.py`, `bank_supply.py`, `bank_handoff.py` and
`supply_response.py` and use the LVS reference for `rf_sub`, `rf_sub_ac`
or `rf_sub_quiet`.
Runs go through `bench.py`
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

## Separate victim supply

**Nominal only, tt, 27 °C, 3.30 V.** A separate VDD lead cuts the
switching shift at both 50 µm detectors. The [residual after dummy
subtraction](#switching-into-the-dummy-and-the-contact) still exceeds
the assumed 10 nA resolution.

The
[`rf_sub_quiet` layout](../../../layout/rf_passives/README.md#the-rf-sub-cell)
moves all eight pad feeds, four pocket taps, four deep n-well taps and
four victim decouplers onto one conductor, `vdd_q`. The pad feeds and both
wells see the same local decoupled VDD. The switching devices and aggressor
bias resistors retain the original supply. The
[fixture comparison](../../../verification/test_rf_sub_ac.py) reconnects
the supplies at the cell and checks that this reproduces each
[`rf_sub_ac` fixture](#ac-coupled-victim-inputs) with the same limits.

### Setting the bias and calibrating the gate

Use the [same tester and address sequence](#setting-and-holding-the-bias).
The switching VDD and returns are ideal in these tests. Each bank has its
own 1 Ω, 2 nH lead from external VDD to `vdd_q`, including independent leads
for the two bias source impedances. Both fixtures retain the 1 GΩ numerical
shunts. In the [DC sweep](bias_quiet/records/20270102-125539-fe808ad.md), all eight
detectors selected code 216/1023. A 0.696774 V command gave 0.696773 V
at the pin and 0.696768 V at the gate. The tester sourced 17.42 nA.
Each detector read 30.354 µA, 0.354 µA above target. Pad voltage stayed
within 0.002% of VDD over all 8,192 samples. Without numerical shunts,
codes 215 and 216 still bracket the I50 target. Shorting its input MIM
pulls both readings above 1 mA.

The [B50](held_gain_quiet_b50/records/20270102-125539-fe808ad.md)
and [I50](held_gain_quiet_i50/records/20270102-125539-fe808ad.md) runs replace the RO and
divider with a forced clock at the pre-driver. At each frequency, the
switched calibrator uses the same drive as the pair. Bus current change
divided by mean-square gate voltage about the parked level gives the gain.
The six ratios per arm compare calibration gain with the gain for each
of the two largest sines. The stiff arm holds the loaded DC pin voltage.

| Pair | 50 Ω ratio range | Stiff ratio range | Largest absolute change | Limiting 50 Ω sine | Margin to [0.9, 1.1] |
|---|---:|---:|---:|---|---:|
| B50 | 0.98940–1.03747 | 0.98944–1.03696 | 0.000503 | 500 MHz, 1 V | 0.06253 |
| I50 | 0.98744–1.02606 | 0.98745–1.02649 | 0.000426 | 100 MHz, 0.3 V | 0.07394 |

The 50 Ω arm sees four sines of 0.03, 0.1, 0.3 and 1 V through the
assumed 20 fF at the pad. The table gives the **actual gate amplitudes**
(half peak-to-peak). Bold currents are unresolved at the assumed 10 nA
difference resolution even with ideal returns.

| Pair | MHz | Gate tones (mV) | Bus changes (nA) | Calibration at gate (mV) |
|---|---:|---|---|---:|
| B50 | 100 | 0.64 / 2.14 / 6.41 / 21.37 | **0.21** / **3.13** / 30.32 / 347.65 | 72.41 |
| B50 | 200 | 1.45 / 4.84 / 14.53 / 48.43 | **1.41** / 17.12 / 158.66 / 1776.42 | 67.63 |
| B50 | 500 | 3.28 / 10.94 / 32.83 / 109.31 | **7.92** / 90.43 / 817.71 / 8750.44 | 54.04 |
| I50 | 100 | 0.59 / 1.95 / 5.86 / 19.53 | **0.16** / **2.57** / 25.21 / 291.13 | 69.01 |
| I50 | 200 | 1.27 / 4.24 / 12.71 / 42.37 | **1.04** / 13.04 / 121.24 / 1362.59 | 63.86 |
| I50 | 500 | 2.63 / 8.78 / 26.34 / 87.67 | **5.07** / 58.22 / 528.08 / 5717.60 | 50.22 |

At 100 and 200 MHz the calibration amplitude exceeds the largest sine
at the gate. At 500 MHz it falls between the two checked sines.

Each pair passed all 51 gain checks at both solver settings. Reducing
the step from 10 to 5 ps and `reltol` from 1e−5 to 2e−6 kept every 10 nA
classification. The stiff 100 MHz, 0.3 V ratio dropped the most, by
0.01839 for B50 and 0.03074 for I50. At 5 ps the 50 Ω ranges became
0.98799–1.03669 and 0.99282–1.02195 respectively. The largest 500 MHz
sine now set the smallest margin on both pairs. The numerical change
exceeds the observed difference between bias sources. These results
support the nominal gain verdict but leave the size of that small
impedance effect uncertain.

### Switching into the dummy and the contact

The [B50](bank_supply_quiet_b50/records/20270102-125314-fe808ad.md) and
[I50](bank_supply_quiet_i50/records/20270102-125314-fe808ad.md) benches use the complete
oscillator, pre-driver, decoder, divider and pair bank. Each VDD lead and
each return has an assumed 1 Ω and 2 nH in series. The supplies meet at
the external source. The returns share another 0.1 Ω and 0.1 nH. The
tester trims the parked circuit again through 50 Ω. Calibration stays
off. The loaded dummy switches first, then the contact. Each shift
subtracts the current with the RO off during the same 64-period window.
The switching runs have no numerical shunts. The second run halves the
maximum step and tightens `reltol` from 1e−5 to 2e−6.

Frequencies are the raw oscillator frequencies. The minimum is on the
driven aggressor relative to its own return during the pair window.
Positive shifts mean more detector current. Even with the oscillator
off, the reference current fell by up to 18.63 nA from its parked
value. That exceeds the assumed 10 nA resolution and makes the
time-matched subtraction important.

| Pair | Step (ps) | Dummy / pair (MHz) | Minimum (V) | Dummy (nA) | Pair (nA) | Pair − dummy (nA) |
|---|---:|---:|---:|---:|---:|---:|
| B50 | 5 | 417.72 / 415.49 | 1.848 | −18.58 | −55.62 | −37.04 |
| B50 | 2.5 | 417.91 / 415.68 | 1.849 | −20.52 | −59.78 | −39.26 |
| I50 | 5 | 417.68 / 415.46 | 1.848 | +81.17 | +29.84 | −51.33 |
| I50 | 2.5 | 417.88 / 415.66 | 1.849 | +78.74 | +27.14 | −51.60 |

All four runs held code 216, read 30.307 µA parked and passed the ÷32
checks. The selected gate stayed above 96% of its local rail against
a 95% minimum. Both driven aggressors remained reverse biased. At 5 ps
each swung 2.79 V peak-to-peak. The isolated **victim** n+ remains
near zero bias relative to its pocket. It spanned −1.82 to +1.98 mV
with I50 driven at 5 ps.

### What the separate lead changes

The table compares peak-to-peak swings during the pair window in mV.
The switching rail is measured against its own return in the first
voltage column. All other voltages use the quiet return. The last
column comes from the [shared-supply records](#switching-with-both-wells-on-local-vdd)
at the same solver settings.

| Pair | Step (ps) | VDD − VSS | VDD − VSS_Q | VDD_Q − VSS_Q | Gate | Gate with shared VDD |
|---|---:|---:|---:|---:|---:|---:|
| B50 | 5 | 447.51 | 213.68 | 34.65 | 13.74 | 83.59 |
| B50 | 2.5 | 447.56 | 213.68 | 34.63 | 13.72 | 83.61 |
| I50 | 5 | 445.97 | 213.16 | 34.28 | 28.40 | 168.19 |
| I50 | 2.5 | 446.01 | 213.18 | 34.26 | 28.39 | 168.20 |

**The detector gate swing falls about sixfold on both pairs.** At
5 ps the B50 pair shift changes sign, from +707.46 to −55.62 nA, and
I50 falls from +3255.35 to +29.84 nA. The four victim decouplers move
with the pad feeds and wells. The switching rail now swings more than
twice as far as the shared bank's 207–208 mV. The model assumes ideal
on-die wiring. Common supply impedance upstream of the two leads,
extracted routing and other loads on the die could change these results.

For these two loads and solver settings, the largest absolute bus
shift was **59.78 nA for B50 and 81.17 nA for I50**. The finer solver
changed individual shifts by at most 4.16 nA. The residual after
subtracting the dummy moved by 2.22 nA at B50 and 0.27 nA at I50.
Every shift and every residual remained above 10 nA in magnitude.
These are bounds for the simulated nominal cases only.

The dummy has a 6 × 6 µm MIM load and lacks the pair's calibration
divider. The two loads draw different switching currents. Even with
the lower feedthrough, subtracting the dummy leaves an electrical
residual larger than several responses in the gain table. The 20 fF
injection there tests detector sensitivity. These switching runs include
the contact and well junctions but no lateral substrate path. **Relative
attenuation by distance or guard type remains unresolved.**

### Reproducing the separate supply checks

Use the [pinned tools](../../../layout/rf_passives/README.md#reproduce-and-verify)
and set `GF180_PDK_PATH` to the pinned gf180mcuD. From the repository root
run the nominal probes below. The [regression](../../../verification/test_rf_sub_ac.py)
checks the frozen inputs, KLT report and deck hashes, regrades the logs
and checks the finer solver decks against the original ones. These local
runs began before the layout and bench commit. Before recording that
commit as the source, we matched each frozen input and portable deck
byte for byte. All printed measurements at the original solver settings
agreed with direct ngspice 47 at the same point.

```sh
src=sim/benches/rf_sub
klt netlist "$src/junctions/sub_isolated_contact.sch" -o "$src/junctions/sub_isolated_contact.spice" --block --relative-paths --check
python3 "$src/bias.py"
python3 "$src/held_gain.py"
python3 "$src/bank_supply.py" --control quiet-b50
python3 "$src/bank_supply.py" --control quiet-i50
for name in bias_quiet held_gain_quiet_b50 held_gain_quiet_i50 bank_supply_quiet_b50 bank_supply_quiet_i50
do
    python3 "$src/bench.py" run-local "$name" --point tt:27:3.30
done
python3 -m pytest -q verification/test_rf_sub_ac.py
```

For the finer replays change both step arguments in the gain transient or
all three switching transients and set `reltol=2e-6`. Leave the 0.25 ns
trim steps unchanged. Each replay directory under `solver-check/` retains
its deck, log and KLT report.

The 45-point campaigns are **pending**. The submit host lacked the fleet
provisioning script configuration, so the I50 `fs` gain slice received
no job ID. On a configured fleet submitter use
`python3 "$src/bench.py" submit held_gain_quiet_i50 --slice fs` and the
same slice with `status`, `attach` and `record`. This includes the largest
500 MHz tone at −40 °C and 2.97 V. All five benches use the same slice
interface. The nominal switching runs on this host exceeded the
1,500 s per point available in a whole-process job. Use single-supply
slices such as `submit bank_supply_quiet_i50 --slice fs:-40:2.97`
for the 3,400 s budget. Only fleet records enter the PVT tables.
The baseline and isolated pairs at 100, 200 and 500 µm have DC trim
evidence here. They still need separate gain and switching checks.

## AC-coupled victim inputs

**Nominal only, tt, 27 °C, 3.30 V.** The [direct connection](#park-select-trim-and-hold)
puts the isolated n+ victim and its detector gate on one node. Pulling that
node down toward 0.7 V with its p-well at 3.3 V forward-biases the junction.
The [alternative layout](../../../layout/rf_passives/README.md#the-rf-sub-cell)
feeds each n+ pad from VDD through a 16 × 2 µm poly resistor and couples it
through an 8 × 8 µm MIM to the detector. The gate retains its own 8 × 2 µm
bias resistor and the switched 38:2 calibrator. Both wells follow decoupled
local VDD. The bank trims and passes its gain checks, but
[couples far more supply ripple into the detector](#supply-feedthrough-against-the-direct-connection)
than the direct connection. The [junction model](junctions/sub_isolated_contact.sch)
includes 50 Ω pocket and 10 Ω deep-well access resistances. These schematic
simulations use the `rf_sub_ac` LVS reference with the junctions added.

### Setting and holding the bias

With `s7=s6=1`, `meas_en=cal_en=ctl_en=0`, select each address on `s2:s0`.
Sense `sub_det_out` from 1.2 V through 100 Ω. Sweep the shared bias from zero
to VDD through 50 Ω and hold the code nearest 30 µA on the selected branch.
The [8,192-sample sweep](bias_ac/records/20270102-095008-9b545ee.md)
found code 216/1023 for all eight detectors. A 0.696774 V command gave
0.696773 V at the pin, 0.696768 V at the gate and **30.354 µA** at the bus,
an error of +0.354 µA against a ±1 µA bench tolerance. The pads stayed
within 0.002% of VDD against the 1% limit.

The DC and gain fixtures use 1 GΩ numerical shunts. The tester sourced
17.42 nA including those shunts. In the [I50 fault test](../../../verification/test_rf_sub_ac.py)
without the shunts, codes 215 and 216 still bracket the target and the
code-216 reading changes by less than 2 nA. Shorting just the I50 input
MIM raises both readings above 1 mA.

### Gain and resolution at 50 µm

The held-gain fixtures replace the oscillator and counter with a forced
clock on ideal rails. One arm holds the trim command through 50 Ω. A stiff
control holds the measured DC pin voltage. Each arm uses the selected
detector's own parked current. The sine enters through an assumed 20 fF
at the n+ pad. Gain divides the bus current change by mean-square **gate**
voltage about its parked value. Each checked ratio divides the switched
calibration gain by that gain for one of the two largest sines.
The [B50](held_gain_ac_b50/records/20270102-102910-9b545ee.md) and
[I50](held_gain_ac_i50/records/20270102-095008-9b545ee.md) gain records
include the pad and gate swings for both arms.

| Pair | 50 Ω ratio range | Stiff ratio range | Largest absolute change | Limiting 50 Ω sine | Margin to [0.9, 1.1] |
|---|---:|---:|---:|---|---:|
| B50 | 0.98942–1.03745 | 0.98947–1.03694 | 0.000506 | 500 MHz, 1 V | 0.06255 |
| I50 | 0.99356–1.02634 | 0.99365–1.02680 | 0.000455 | 100 MHz, 0.3 V | 0.07366 |

For the 50 Ω arm the four entries follow 0.03, 0.1, 0.3 and 1 V source
amplitudes. Gate amplitudes are half peak-to-peak. Bold current changes are
unresolved at the assumed 10 nA difference resolution.

| Pair | MHz | Gate tones (mV) | Bus changes (nA) | Calibration at gate (mV) |
|---|---:|---|---|---:|
| B50 | 100 | 0.64 / 2.14 / 6.41 / 21.37 | **0.21** / **3.13** / 30.31 / 347.56 | 72.40 |
| B50 | 200 | 1.45 / 4.84 / 14.53 / 48.42 | **1.40** / 17.11 / 158.61 / 1774.32 | 67.61 |
| B50 | 500 | 3.28 / 10.94 / 32.82 / 109.29 | **7.91** / 90.40 / 817.37 / 8746.54 | 54.04 |
| I50 | 100 | 0.59 / 1.95 / 5.86 / 19.53 | **0.16** / **2.57** / 25.20 / 289.25 | 69.45 |
| I50 | 200 | 1.27 / 4.24 / 12.71 / 42.37 | **1.04** / 13.05 / 121.26 / 1357.38 | 64.34 |
| I50 | 500 | 2.64 / 8.79 / 26.37 / 87.78 | **5.08** / 58.40 / 529.33 / 5737.42 | 50.58 |

The finer gain runs halve the maximum step from 10 to 5 ps and tighten
`reltol` from 1e−5 to 2e−6. The stiff 100 MHz, 0.3 V tone moves most in
both cases. Its ratio drops by 0.01841 for B50 and 0.02141 for I50.
This numerical change exceeds the observed impedance effect. Both settings
pass all 51 checks per pair and give the same 10 nA classifications. They
support the gain verdict at this operating point. They do not establish
the small impedance effect to the precision printed in the table.

### Switching with both wells on local VDD

The [B50](bank_supply_ac_b50/records/20270102-102526-9b545ee.md) and
[I50](bank_supply_ac_i50/records/20270102-100752-9b545ee.md) switching
records use the complete RO, divider, buffer and selector. The tester trims the
parked bank again with the rail impedances present and holds that code
through 50 Ω. There are no numerical shunts here. Each supply and return
lead has an assumed 1 Ω and 2 nH in series. The two returns share another
0.1 Ω and 0.1 nH. Calibration stays off. First the loaded dummy switches,
then the selected pair. Each bus shift subtracts a second run with the
oscillator off over the same 64 raw periods. In I50 the parked reference
itself drifts by 18 nA by the pair window, already above the resolution.

The replay halves the 5 ps maximum step and tightens `reltol` from 1e−5
to 2e−6. The 0.25 ns trim step stays fixed. Frequencies are the raw RO
frequencies with each load, and the minimum is the driven aggressor
voltage during the pair window. Currents in the last three columns are
changes in the same detector's bus current.

| Pair | Step (ps) | Dummy / pair (MHz) | Minimum (V) | Dummy (nA) | Pair (nA) | Pair − dummy (nA) |
|---|---:|---:|---:|---:|---:|---:|
| B50 | 5 | 414.27 / 413.79 | 1.869 | +962.16 | +707.46 | −254.70 |
| B50 | 2.5 | 414.45 / 413.97 | 1.869 | +946.99 | +695.27 | −251.72 |
| I50 | 5 | 414.29 / 413.81 | 1.869 | +4220.60 | +3255.35 | −965.25 |
| I50 | 2.5 | 414.47 / 413.99 | 1.869 | +4204.87 | +3244.09 | −960.78 |

All four runs held code 216, read 30.306 µA parked, kept the select level
above 95% of its local rail and passed the ÷32 edge checks. At this point
the largest absolute shift across both loads and solver settings was
0.963 µA for B50 and 4.221 µA for I50, rounded up. Individual shifts moved
by up to 15.73 nA on replay. The residual after subtracting the dummy
moved by 2.98 nA at B50 and 4.47 nA at I50. Both residuals remain well
above 10 nA. The two drivers see different loads and rail waveforms.
**Dummy subtraction leaves substantial electrical feedthrough** even
without a substrate path, and more than in the
[direct-coupled bank](#supply-feedthrough-against-the-direct-connection). The numbers bound the simulated cases only.
No attenuation by guard type or distance can be inferred from them.

The positive contact limit applies to the driven aggressor relative to its
own return. The I50 **victim** n+ sits close to zero bias relative to its
local pocket and briefly goes negative. In the pair window its junction
voltage spans −22.29 to +18.98 mV. The gate still swings 168.19 mV
peak-to-peak relative to the quiet return.

### Supply feedthrough against the direct connection

**The AC-coupled input moves the detector 8 to 195 times further than the
direct one when the bank switches.** All rows are at tt, 27 °C, 3.30 V with
5 ps steps and the same assumed rail impedances. The direct
[B50](bank_supply/records/20261231-235124-c79df74.md) bank has its pockets on
VDD, like `rf_sub_ac`. The direct
[I50](bank_supply_i50/records/20270101-164701-bbf6e09.md) bank has them on the
victim return, the tie [DR-0004](../../../spec/decision-records/DR-0004-rf-sub-well-bias.md)
proposes, because that detector cannot be trimmed with them on VDD. The I50
rows therefore compare the two candidate designs, not the input circuit alone.

| Pair | Load driven | Direct `rf_sub` (nA) | `rf_sub_ac` (nA) | Ratio |
|---|---|---:|---:|---:|
| B50 | dummy | +117.35 | +962.16 | 8× |
| B50 | pair | +44.76 | +707.46 | 16× |
| B50 | pair − dummy | −72.59 | −254.70 | 4× |
| I50 | dummy | +73.68 | +4220.60 | 57× |
| I50 | pair | +16.73 | +3255.35 | 195× |
| I50 | pair − dummy | −56.95 | −965.25 | 17× |

The rails themselves barely differ. With the pair driven, the local rail moves
205.6 mV peak-to-peak in the direct B50 bank and 207.1 mV in the AC-coupled
one (203.3 and 207.6 mV for I50). The I50 pair shift is 57% of the 5737 nA that the
largest 500 MHz tone produces in the [gain bench](#gain-and-resolution-at-50-µm).

**The ripple enters from VDD.** The victim pad now hangs on the switching local VDD
through its poly feed, and on an isolated pair also through the junction to
its pocket. The series MIM passes that ripple to a gate whose source sits on
`vss_q`. The [small-signal record](supply_response/records/20270102-112619-0f0f96e.md)
puts 1 V AC on VDD at 414 MHz with the oscillator off and ideal returns:

| Case | Gate response (V/V) |
|---|---:|
| Direct B50, pockets on VDD | 0.0304 |
| Direct I50, pockets on the victim return | 0.0045 |
| AC-coupled B50 | 0.2645 |
| AC-coupled B50, pad feeds on a clean supply | 0.0145 |
| AC-coupled I50 | 0.4930 |
| AC-coupled I50, pad feeds on a clean supply | 0.4466 |
| AC-coupled I50, wells on a clean supply | 0.2105 |
| AC-coupled I50, pad feeds and wells on a clean supply | 0.0001 |

The clean cases move the feeds of all eight pairs, or the pockets and deep
n-wells of all four isolated pairs, to an ideal ripple-free supply. The
decouplers stay on switching VDD in these controls. A separate feed removes
most of the B50 coupling. I50 also needs quieter wells. Moving the feed
alone removes under a tenth of its response. These linear coefficients
at the parked point identify the coupling paths. Predicting shifts
with the bank switching requires a transient simulation.

**What this trades.** `rf_sub_ac` keeps both wells on VDD as the ratified row
asks and every detector trims. In exchange the switching readout is dominated by
supply feedthrough. The return tie keeps that feedthrough far lower but needs
the DR-0004 row change. The four baseline pairs trim with the
direct connection and do not need the MIM. They carry it deliberately, so that
baseline and isolated pairs share one input circuit. On B50, the baseline pair
simulated here, that match costs the 8–16× increase.

The [separate supply experiment](#separate-victim-supply) tests this
diagnosis with a second, finite-impedance lead and the victim decouplers
on that lead. It retains the specified well bias.

### Reproducing the AC-coupled bank

Use the [pinned layout tools](../../../layout/rf_passives/README.md#reproduce-and-verify)
and set `GF180_PDK_PATH` to the pinned gf180mcuD directory. Run from the
repository root. Each local command below runs one nominal point.

```sh
src=sim/benches/rf_sub
klt netlist "$src/junctions/sub_isolated_contact.sch" -o "$src/junctions/sub_isolated_contact.spice" --block --relative-paths --check
python3 "$src/bias.py"
python3 "$src/held_gain.py"
python3 "$src/bank_supply.py" --control ac-b50
python3 "$src/bank_supply.py" --control ac-i50
python3 "$src/supply_response.py"
for name in bias_ac held_gain_ac_b50 held_gain_ac_i50 bank_supply_ac_b50 bank_supply_ac_i50 supply_response
do
    python3 "$src/bench.py" run-local "$name" --point tt:27:3.30
done
python3 -m pytest -q verification/test_rf_sub_ac.py
```

The local records retain the portable deck, ngspice 47 log, frozen inputs
and redacted `klt sim` report. The checks compare these inputs with the live
generators, re-grade the logs and verify the solver changes. The AC bank
still needs the **45-point fleet matrix**, including the largest 500 MHz
tone at fs, −40 °C, 2.97 V. For this shared-supply bank,
`python3 "$src/bench.py" submit held_gain_ac_i50 --slice fs` schedules the
nine fs points. Use the same slice for `status`, `attach` and `record`.
`pvt.py` and `bank_supply_pvt.py` take the AC bench names for those
campaigns. The direct-coupled matrices below cannot establish the AC bank's
gain or switching margins.

## Replica PVT results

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
the schematic circuit. The statements in the archived replica records that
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

In the replica supply experiment each shift uses its own four-finger buffer
driven by an ideal clock.
The load is the AC coupling capacitor, biased contact and local rail network.
The macro's ring stages, divider and pair decoders can change the switching
current on those rails. The replica shifts describe the buffer and its load.
The [standalone B50 experiment](#standalone-switching-bank-supply-coupling)
includes the full switching path.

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
The [standalone tester experiment](#standalone-detector-bias-and-gain) measures
this setting error and the effect of finite source impedance. A
bare diode-connected replica with no buffer or decoupling failed the ratio check
in bring-up.

30 µA is an assumed operating target. In single-point bring-up, 20 and 40 µA also
passed at `ss` −40 °C 2.97 V, `ff` 125 °C 3.63 V and `tt` 27 °C 3.3 V.
These probes are not evidence records.

## Standalone detector bias and gain

The delivered bank has since run the full
[PVT matrix](#standalone-pvt-matrix), where the held-bias gain check fails at
−40 °C. The local records below use ngspice 47 and the pinned PDK at **tt, 27 °C, 3.30 V**.
Both fixtures include all eight shared-pin loads, the implemented 38:2
calibrator dividers, the selection network and the dummy branch. Both isolated
well ties go to local VDD. Models for the 10 × 10 µm contacts and surrounding
well junctions supplement the LVS reference. Pocket and deep-well access
resistances are assumed to be 50 Ω and 10 Ω. The supplies and returns are ideal.
[Standalone layout](../../../layout/rf_passives/README.md#the-rf-sub-cell) ·
[Junction schematic](junctions/sub_isolated_contact.sch)

### Park, select, trim and hold

Set `s7=s6=1` and `meas_en=cal_en=ctl_en=0`. Select the pair on `s2:s0`
and measure the DC current into `sub_det_out` from 1.2 V through 100 Ω.
Sweep the external 10-bit source from zero to VDD through its assumed 50 Ω
output. Hold the code giving the closest bus current to 30 µA, the assumed
operating target. All 8,192 address/code combinations produced one-hot
selection with the RO disabled. The full bank includes the RO and divider in
this DC sweep. Positive tester sink current means the tester must absorb
current from the bias pin. [DC record, **fail**](bias/records/20261230-182246-f18d0a6.md)

| Selected variants | Closest code | Command / loaded pin | Detector gate | Bus current | Error from 30 µA | Tester sink |
|---|---:|---:|---:|---:|---:|---:|
| Four baseline | 189 | 0.60968 / 0.69551 V | 0.69551 V | 29.877 µA | −0.123 µA | 1.717 mA |
| Four isolated | 0 | 0 / 0.11323 V | 2.45589 V | 1,684.873 µA | +1,654.873 µA | 2.265 mA |

The baseline currents ranged from below 0.1 nA to 1.890 mA. Each isolated
branch ranged from 1.685 to 1.890 mA and failed its reachability check.
Even when a baseline is selected, the four isolated pockets forward-bias
their contact junctions and feed the common pin through the bias resistors.
Two otherwise identical I50 control decks repeat codes 215 and 216. With the
pocket on VDD, both drew 1.691 mA. With the pocket on the quiet return and
the deep well still on VDD, they drew 29.150 and 30.353 µA. This comparison
locates the DC floor for this fixture. DR-0004 proposes the pocket-to-return
tie. Both standalone records use the ratified VDD tie.
[Pocket on VDD](bias/controls/20261230-182246-f18d0a6/pocket-vdd/) ·
[Pocket on return](bias/controls/20261230-182246-f18d0a6/pocket-return/) ·
[Proposed DR-0004](../../../spec/decision-records/DR-0004-rf-sub-well-bias.md)

### Gain with the B50 bias held

The 50 Ω arm holds code 189. A 0 Ω control holds the loaded DC pin voltage
from the same trim. Their parked bus currents agreed within 0.23 nA. Each
gain is the change in average bus current divided by the mean-square gate
voltage about its parked value. The implemented buffer, divider resistors and
pass switch carry the calibration waveform. An ideal clock sets the frequency
at the buffered RO output. Its source and the parallel /32 load are omitted
from this gain fixture. The measured drive swing exceeded 95% of VDD and
the driven contact stayed at least 1.508 V above its return during calibration.
[Held-gain record, **pass**](held_gain/records/20261230-182241-f18d0a6.md)

| Drive | Calibrator/transfer gain, 50 Ω | Calibrator/transfer gain, 0 Ω | Transfer gate range, 50 Ω | Calibrator gate, 50 Ω | Smallest bus shift, 50 Ω |
|---|---:|---:|---:|---:|---:|
| 100 MHz | 1.00397 / 1.00119 | 1.00415 / 1.00107 | 1.51–50.32 mV | 62.90 mV | 1.48 nA |
| 200 MHz | 1.00025 / 1.02096 | 1.00030 / 1.02049 | 2.70–89.85 mV | 56.12 mV | 5.18 nA |
| 500 MHz | 1.00392 / 1.07136 | 1.00391 / 1.07090 | 4.34–144.41 mV | 42.92 mV | 14.27 nA |

The ratio columns give the 0.3 V and 1 V injection tones in order. The
transfer range includes all four amplitudes coupled through an assumed 20 fF.
Gate amplitudes are half peak-to-peak. At 100 MHz the calibrator exceeds
the largest transfer tone. The smallest 100 and 200 MHz responses are
unresolved at 10 nA. Calibration moved the 50 Ω pin by 0.95–1.40 mV
peak-to-peak. All six ratios passed the 0.9–1.1 limits in each arm. The
smallest nominal margin to a limit was 0.02864 on the largest 500 MHz tone.
Changing source impedance moved any checked ratio by at most 0.00048.

A second nominal run halved the maximum step from 10 to 5 ps, tightened
Gear `reltol` from 1e-5 to 2e-6 and doubled settling to 40 ns. Both runs
averaged over the last 20 ns of each slot. The largest ratio change was
0.00767 on the stiff 100 MHz third tone. The limiting 50 Ω ratio moved from
1.07136 to 1.07106. All ratio and 10 nA resolution verdicts agreed. The
largest change in a bus-current shift was 7.43 nA. Numerical sensitivity
therefore exceeds the small ratio change between the two impedances.
[Refined deck, log and simulator report](held_gain/solver-check/20261230-182241-f18d0a6/)

The standalone switching-bank experiment below exercises the free-running
oscillator, buffer, divider and selection path at B50. The gain of an isolated
detector has been run with its pocket on the victim return only
([below](#isolated-pockets-on-the-victim-return)). Spacing- or guard-dependent
substrate attenuation remains unresolved.

Run the following commands from the repository root with the pinned tools and PDK.

```sh
src=sim/benches/rf_sub
klt netlist "$src/junctions/sub_isolated_contact.sch" -o "$src/junctions/sub_isolated_contact.spice" --block --relative-paths --check
python3 "$src/bias.py"
python3 "$src/held_gain.py"
python3 "$src/bench.py" run-local bias --point tt:27:3.30       # exits 1 on the four isolated checks
python3 "$src/bench.py" run-local held_gain --point tt:27:3.30
export GF180_PDK_PATH=<the pinned gf180mcuD directory>   # sim/toolchain.json
python3 "$src/bench.py" submit bias --slice ss:-40
python3 "$src/bench.py" submit bias --slice ss:-40:2.97   # one supply, longer unit limit
python3 "$src/bench.py" submit held_gain --slice fs:-40
```

Use the same slice for `status`, `attach` and `record`. A `PROCESS:TEMP`
slice covers the three supplies. Set the pinned PDK before `submit`: the deck
names the submit host's PDK revision, and `record` refuses another one.

## Standalone switching-bank supply coupling

`bank_supply` keeps the B50 detector selected and its calibrator off. The
oscillator starts at 80 ns with `ctl_en` high, driving the on-die dummy. Then
`ctl_en` goes low and routes the running buffer to the B50 contact. A short
lead-in measures the raw period, which sets the handoff and end times: each
mode settles for 55 or 60 ns and is then observed for 100 raw periods, enough
for two ÷32 output periods at any phase, down to the 100 MHz end of the range.
Both isolated wells follow the bank supply. The 1 Ω, 2 nH supply and return
leads and the common 0.1 Ω, 0.1 nH return are fixture assumptions. The victim
has its own return lead. The bank includes its drawn decoupling, the other
seven pairs and their loads on the bias pin.

The tester bisects the 10-bit DAC range on parked-bus current. Each trial
starts with discharged nodes, ramps the supply and bus sources for 10 ns
and samples the mean current from 50 to 60 ns. The two final codes must be
adjacent and bracket 30 µA. The closer code stays on the 50 Ω bias source
throughout the switching test. Its parked reading must repeat within 10 nA.
The powered transient avoids a static operating-point solve on the parked
dynamic divider.

Each active average spans 64 raw oscillator periods after settling. A second
transient gates the oscillator off and averages the bus over the same two
absolute windows, because the parked current keeps drifting after the trim.
Every successive divided-output edge in each observation span is compared with
the raw clock. A missing, extra or stopped edge fails the count without
affecting the current averages. The bench also checks the raw-to-divided
period ratio, the selected driver's frequency
and swing, the inactive driver's low level, and B50 junction bias relative
to its local return. A positive current shift means more current into the bus
than with the oscillator off at the same time. Both shifts include electrical feedthrough in the
bank. The dummy's 6 × 6 µm MIM load stands in for the contact. The B50 driver
also loads the calibrator divider, including when its switch is off. The
SPICE model uses the drawn 8 × 8 µm MIM coupling capacitor and a 10 × 10 µm
PDK diffusion diode for the contact. Its local substrate terminal follows
the aggressor return. The bus sees no lateral substrate injection in this
fixture. The divider output is sensed at the standalone pin.

### Buffered divider at tt, 27 °C and 3.30 V

**The standalone pin counted ÷32 while the dummy and B50 were driven.**
The pre-driver gates load the last stage of the ring at its feedback wire.
Two existing output inverters drive the divider on its own wire. With the
oscillator off, the feedback node parks high and the enabled driver parks
low. All 34 electrical checks passed in the schematic bank. The layout
had zero DRC violations and matched the schematic in both LVS flows. Cutting the
divider clock produced a foundry LVS mismatch.
[Nominal record](bank_supply/records/20261231-190641-ee7d051.md) ·
[Physical verification](../../../layout/rf_passives/build/verify.json)

| Nominal finite-rail measurement | Loaded dummy | B50 contact |
|---|---:|---:|
| Raw oscillator (MHz) | 414.15 | 413.67 |
| Shortest / longest pin period (raw cycles) | 32.000 / 32.000 | 32.000 / 32.000 |
| Pin rising edges in 100 raw periods | 3 | 3 |
| Peak-to-peak voltage across the local rails (mV) | 244.8 | 205.6 |
| Mean supply current (mA), 2.538 parked | 4.037 | 4.365 |
| Minimum B50 contact voltage above aggressor return (V) | 3.273 | 1.868 |
| Mean B50 detector current with oscillator off in the same window (µA) | 29.773 | 29.763 |
| Mean B50 detector current while switching (µA) | 29.891 | 29.807 |
| Change from the time-matched oscillator-off reference (nA) | +117.35 | +44.76 |

Codes 189 and 190 bracketed 30 µA. The tester held code 189 at 29.789 µA,
0.211 µA below target. In the two oscillator-off reference windows the
largest addressed driver voltage was below 0.001% of the local supply
above return. B50 select stayed at or above 95.19% of the local rail
through handoff. The smallest driven-contact bias was +1.868 V.

Moving only the divider input back onto the loaded feedback node reproduced
÷16 at 404.46 MHz (dummy) and 404.02 MHz (B50). This fault also dipped to
94.92% on B50 select during the transient. An intermediate layout loaded
the first ring stage and counted ÷32, but it parked the addressed driver
high by inversion and B50 select fell to 94.68% at handoff.
[Shared-clock deck, log and report](bank_supply/controls/20261231-190641-ee7d051/shared-clock/) ·
[Intermediate record](bank_supply/records/20261231-184845-ad19be4.md)

The detector resolved both time-matched offsets at each solver setting.
The first refinement moved the offsets by 16.98 nA (dummy) and 13.82 nA
(B50), exceeding the assumed 10 nA resolution. The second moved them by
2.31 nA and 4.10 nA. The two finest settings give a B50-minus-dummy
difference of −69.43 to −71.22 nA for these electrically unequal loads.
All three runs counted ÷32 and passed the same 34 checks.

| Maximum step | `reltol` | Dummy shift (nA) | B50 shift (nA) |
|---:|---:|---:|---:|
| 5 ps | 1e-5 | +117.35 | +44.76 |
| [2.5 ps](bank_supply/controls/20261231-190641-ee7d051/fine/) | 2e-6 | +100.37 | +30.94 |
| [1.25 ps](bank_supply/controls/20261231-190641-ee7d051/finer/) | 1e-6 | +98.06 | +26.84 |

Clamping the three rails through 100 µΩ held each within 0.67 µV of its
parked level. Both count checks still passed. The shifts fell to −0.05 nA
(dummy) and −0.24 nA (B50), below the assumed 10 nA resolution. In this
diagnostic B50 select dipped to 94.964% after startup and 94.974% in the
B50 averaging window. Both miss the 95% limit, so the clamped fixture has
a failing electrical verdict. The finite-rail and clamped runs describe the
schematic B50 fixture. Spacing and guard attenuation require separate
evidence; other corners are below.
[Clamped-rail deck, log and report](bank_supply/controls/20261231-190641-ee7d051/clamped/)

### Original shared clock at tt, 27 °C and 3.30 V

The original bank connected the pre-driver gates and the divider input to
one oscillator output. The detector resolved a switching-induced DC offset
in both drive modes, and the output pin counted ÷16 in both. This record used fixed
windows with the handoff at 420 ns and subtracted the 60–80 ns parked mean.
The parked current falls by a further 10.76 nA by the dummy window and
24.71 nA by the B50 window, so its shifts are low by those amounts. The
[time-matched reference](bank_supply/controls/20261231-053822-2963a70/time-matched-reference.md)
gives the corrected shifts of **+437.39 nA (dummy) and +167.35 nA (B50)**.
The adaptive windows and per-edge count checks postdate this record.
Code 189 delivered
29.804 µA parked, 0.196 µA below target. Codes 189 and 190 bracketed the
target at 29.807 and 30.971 µA. The held-code reading repeated within
2.6 nA. The earlier parked DC sweep failed to converge and yielded zero
completed points. [Powered-trim record](bank_supply/records/20261231-053822-2963a70.md) ·
[Superseded DC record](bank_supply/records/20261231-051332-45fe228.md)

| Nominal finite-rail measurement | Loaded dummy | B50 contact |
|---|---:|---:|
| Raw oscillator (MHz) | 615.72 | 615.84 |
| Counted division at the pin | 16.000 | 16.000 |
| Mean supply current (mA), 2.272 parked | 5.127 | 5.603 |
| Peak-to-peak local supply minus aggressor return (mV) | 529.0 | 422.2 |
| Peak-to-peak quiet return to external ground (mV) | 178.7 | 157.2 |
| Peak-to-peak voltage across the dummy MIM (V) | 2.526 | 0.054 |
| Peak-to-peak B50 contact above aggressor return (V) | 0.076 | 2.564 |
| Minimum B50 contact above aggressor return (V) | 3.251 | 1.961 |
| Mean detector bus current (µA) | 30.231 | 29.947 |
| Change from the 60–80 ns parked mean, superseded (nA) | +426.63 | +142.64 |
| Change from oscillator-off at the same time (nA) | +437.39 | +167.35 |

Both selected drivers followed the raw clock within 0.001%. Each inactive
driver stayed below 0.61% of VDD. The B50 select remained above 95.5% of
the instantaneous local rail from 60 to 800 ns. The oscillator exceeded
the structure map’s approximate 100–500 MHz range. At half the applied
supply above the aggressor return, the first divider stage repeated at the raw frequency in
both modes. The five cumulative period ratios were 1, 2, 4, 8 and 16. A
tester assuming ÷32 on this version would infer twice the actual frequency. [Stage probes and log](bank_supply/controls/20261231-053822-2963a70/stages/)

At 2.5 ps maximum step and `reltol=2e-6`, the time-matched shifts are
+441.18 nA (dummy) and +166.55 nA (B50), moving by +3.79 nA and −0.80 nA
from the 5 ps, `reltol=1e-5` run. Both modes exceed the assumed 10 nA
resolution at both settings. [Finer-step deck, log and report](bank_supply/controls/20261231-053822-2963a70/fine/)

With the finer solver, a 100 µΩ clamp on each bank rail held it within
0.77 µV of its own parked voltage. The shifts fell to 0.00 nA (dummy)
and −0.31 nA (B50). This control ties the resolved offsets to rail motion
in the fixture. The clamped run still counted ÷16. B50 selection dipped
to 94.971% of the local rail after power-up and to 94.977% within the B50
measurement window. Both miss the 95% limit. [Clamped-rail deck, log and report](bank_supply/controls/20261231-053822-2963a70/clamped/)

At nominal settings the time-matched B50-minus-dummy offset is −270.04 nA. Driving
the contact also drew 0.476 mA more supply current than driving the dummy.
Their unequal loads produce different rail disturbances. Inferring relative
substrate attenuation requires a spacing- or guard-dependent propagation
path and matched drive. The present evidence bounds the observed electrical
offset only for B50 under the stated fixture conditions.

### Reproducing the switching experiment

The record directories retain the circuit and manifest used for each revision.
To exercise the current bank, run these commands from the repository root with
the pinned tools. Each command runs one nominal point and reports the electrical
verdict. The shared-clock control reconnects the divider input to the loaded
ring node.

```sh
src=sim/benches/rf_sub
python3 "$src/bench.py" run-local bank_supply --point tt:27:3.30
python3 "$src/bank_supply.py" --control fine  # writes benches/rf_sub/bank_supply_fine
python3 "$src/bench.py" run-local bank_supply_fine --point tt:27:3.30
for control in finer clamped shared-clock; do
    python3 "$src/bank_supply.py" --control "$control"
    (cd sim && python3 -m harness.cli run \
        "benches/rf_sub/bank_supply/_build/controls/$control" --backend klt \
        --point tt,27,3.30 --unit-timeout 6600 --no-write)
done
```

The manifest covers 45 points.
`python3 "$src/bench.py" submit bank_supply --slice tt:27:3.30` gives a
single supply a 3,400 s unit budget. Use the same slice with `status`,
`attach` and `record`. The recorded matrix is listed below.

### Switching bank over the PVT matrix: **fail** at 16 of 45 points

The buffered bank has run at all 45 points (tt/ff/ss/fs/sf, −40/27/125 °C,
2.97/3.30/3.63 V) on the batch fleet, at the 5 ps solver setting, from one
submitted circuit and manifest. **Sixteen points fail a manifest limit**, so
the nominal pass does not carry over the matrix.

| Failing check | Points | Worst value | Limit |
|---|---|---:|---:|
| Oscillator frequency, both modes | `ff` −40 °C at all three supplies; `ff` 27 °C 3.63 V | 580.8 MHz | ≤ 500 MHz |
| B50 select level | 16 points, including the four above | 94.245% (`fs`, 125 °C, 3.30 V) | ≥ 95% |

| Failing points by process | −40 °C | 27 °C | 125 °C |
|---|---|---|---|
| `tt` | 3.30, 3.63 V | none | none |
| `ff` | all three | 3.63 V | none |
| `ss` | 3.30, 3.63 V | none | 2.97 V |
| `fs` | all three | all three | 3.30 V |
| `sf` | none | none | none |

- All 45 points counted ÷32 in both modes, and the driven contact stayed at
  least 1.65 V above the aggressor return. No other manifest check failed.
- The select minimum is not monotonic in supply (for example `fs`, 125 °C:
  95.865, 94.245 and 95.206% at 2.97, 3.30 and 3.63 V). All 45 points have
  a [finer-step replay](#finer-step-replay-over-the-matrix), where one more
  point fails. The 3.30 V value is a minimum at the handoff, not in an
  averaging window: [where each minimum falls](#where-the-select-minimum-falls).
- The oscillator spans 263.7–580.8 MHz over both modes.
- Among the 29 passing points the dummy shift spans −14.32 to +426.67 nA and
  the B50 shift −46.43 to +242.45 nA. Over all points they reach +1619.42 and
  +1171.19 nA, at `ff`, −40 °C, 3.63 V, which fails its operating checks.
- The dummy shift is below the assumed 10 nA resolution at one point (`ss`,
  27 °C, 2.97 V) and the B50 shift at seven. At nominal, refining from 5 ps to
  1.25 ps moved them by 19.29 and 17.92 nA, so a shift of that order is not
  established in size or sign.
- The held trim code spans 97–282, so the tester has to search at each point.

[Table](pvt/20270101-c79df74/bank_supply.csv) ·
[Record list](pvt/20270101-c79df74/inputs.json) ·
[Log digests](pvt/20270101-c79df74/log-sha256.json). Rebuild the table with
`python3 sim/benches/rf_sub/bank_supply_pvt.py sim/benches/rf_sub/pvt/20270101-c79df74`.
The table includes the nine points of the earlier
[extremes table](pvt/20261231-3521528/bank_supply.csv), unchanged. Its nominal
point is a fleet run that repeats the local nominal record. Each record's own
status grades only the points of its job.
These are schematic results with the assumed rail impedances. They bound
electrical feedthrough for this fixture and say nothing about substrate
attenuation.

### Finer-step replay over the matrix: **fail** at 17 of 45 points

**At the finer setting `tt`, 125 °C, 3.30 V also fails the B50 select limit,
and the 10 nA resolution verdict changes at five points.** `bank_supply_fine`
is the same circuit and manifest with the switching transients at a 2.5 ps
maximum step and `reltol=2e-6` instead of 5 ps and 1e-5. It has now run at all
45 points. The first 22 were chosen as
[near a limit](pvt/20270101-963325e/solver.csv); their rows are unchanged here.

| Across the 45 points, 5 ps to 2.5 ps | Change |
|---|---:|
| Supply shifts, dummy and B50 | −33.06 to +37.20 nA |
| B50 select minimum | at most 0.263 percentage points |
| B50 raw frequency | at most 0.059% |

| Point | Change of verdict | 5 ps | 2.5 ps |
|---|---|---:|---:|
| `tt`, 125 °C, 3.30 V | B50 select now fails (≥ 95%) | 95.112% | 94.849% |
| `fs`, −40 °C, 2.97 V | B50 shift resolved | −1.46 nA | −15.24 nA |
| `tt`, −40 °C, 2.97 V | B50 shift resolved | −8.60 nA | −28.61 nA |
| `tt`, 27 °C, 2.97 V | B50 shift resolved, by 0.05 nA | −6.76 nA | −10.05 nA |
| `tt`, 125 °C, 2.97 V | B50 shift resolved | 6.92 nA | 11.47 nA |
| `ss`, −40 °C, 2.97 V | dummy shift unresolved | 12.04 nA | 6.56 nA |

| Failing points at 2.5 ps, by process | −40 °C | 27 °C | 125 °C |
|---|---|---|---|
| `tt` | 3.30, 3.63 V | none | 3.30 V |
| `ff` | all three | 3.63 V | none |
| `ss` | 3.30, 3.63 V | none | 2.97 V |
| `fs` | all three | all three | 3.30 V |
| `sf` | none | none | none |

- All 17 miss the B50 select limit; the worst is 94.080% (`fs`, 125 °C,
  3.30 V). The four `ff` points also exceed 500 MHz, up to 581.0 MHz. All 16
  points that failed at 5 ps still fail the same limits.
- All 45 points count ÷32 in both modes, and the driven contact stays at least
  1.65 V above the aggressor return. The held trim code spans 97–282.
- Among the 28 passing points the dummy shift spans −11.50 to +402.40 nA and
  the B50 shift −41.51 to +216.45 nA.
- The dummy shift is at or below 10 nA at two points (`ss`, −40 and 27 °C,
  2.97 V) and the B50 shift at three (`sf`, 125 °C, 2.97 V; `sf`, 27 °C,
  3.30 V; `ss`, 125 °C, 3.63 V).
- Only two settings are compared over the matrix. The whole-run select
  minimum moved by up to 0.263 percentage points, at a handoff. Inside the
  averaging windows it moved by at most 0.0021, and no window minimum is that
  close to 95%: [where each minimum falls](#where-the-select-minimum-falls).
  A value within a few nanoamps of 10 nA is not settled.

[Comparison](pvt/20270101-d7b1471/solver.csv) ·
[Finer table](pvt/20270101-d7b1471/bank_supply_fine.csv) ·
[Record list](pvt/20270101-d7b1471/inputs.json) ·
[Log digests](pvt/20270101-d7b1471/log-sha256.json). Rebuild both tables with
`python3 sim/benches/rf_sub/bank_supply_pvt.py sim/benches/rf_sub/pvt/20270101-d7b1471`.
Fine fleet slices require an explicit supply and allow 3,400 s per point.
`python3 "$src/bench.py" submit bank_supply_fine --slice ss:-40:2.97` runs one
point.

### Where the select minimum falls

**Fourteen points miss the select limit inside the B50 averaging window, at
both solver settings. At the other failing points, two at 5 ps and three at
2.5 ps, both averaging windows pass and the run's minimum falls about 1 ns
after the handoff. That minimum depends on the phase of the handoff in the raw
clock cycle, not on the solver setting.**

Each switching-bank log gives the select minimum of the whole run, with its
time, and that of each averaging window.
[Location of each minimum](pvt/20270101-c2291c5/select_location.csv)

| Over the 45 points | 5 ps | 2.5 ps |
|---|---:|---:|
| Below 95% inside the B50 averaging window | 14 | 14 |
| Below 95% with both averaging windows passing; minimum 0.96–1.23 ns after the handoff | 2 | 3 |
| At or above 95% throughout | 29 | 28 |

- The 14 points read 94.265–94.978% in the B50 window at 2.5 ps. Between the
  two settings the minimum in either averaging window moves by at most 0.0021
  percentage points, and the window minimum closest to the limit is 0.013
  points above it (`tt`, −40 °C, 2.97 V). These verdicts do not depend on the
  handoff.
- In the dummy window the level is 98.08–99.19% at every point.
- The points that fail with both windows passing are `fs`, 125 °C, 3.30 V;
  `ss`, 125 °C, 2.97 V; and, at 2.5 ps, `tt`, 125 °C, 3.30 V. Their minima fall
  0.96–1.23 ns after `ctl_en` starts to fall and are 1.07–1.37 points below
  their B50-window levels of 95.45–95.94%.
- These logs do not show that the level is below 95% only there. The B50
  window opens 61–63 ns after the handoff at these points, and a shallower dip
  outside both windows would not change any logged minimum.
- `bank_supply` times its handoff from the lead-in period, so where the
  handoff falls in the raw clock cycle is not controlled. Each 2.5 ps run
  hands off 0.007–0.014 of a raw period later in the cycle than its 5 ps run.

#### Handoff-phase sweep at four points

`bank_handoff` uses the `bank_supply` circuit, rails, tester trim and solver
settings, and changes only when `ctl_en` falls. Each run repeats the recorded
handoff, then hands off at twelve phases of one raw period counted from the
first raw rising edge after 135 ns, then repeats the recorded phase at that
early edge. Each transient stops 15 ns after its handoff. It ran on the batch
fleet at both solver settings at the three points above and at nominal.
[Each handoff](pvt/20270101-c2291c5/handoff.csv) ·
[Each record](pvt/20270101-c2291c5/handoff_points.csv)

| Point | B50 window, switching-bank record | Recorded handoff, 5 ps | Recorded handoff, 2.5 ps | Lowest of twelve phases | Highest | Phases below 95% |
|---|---:|---:|---:|---:|---:|---:|
| `tt`, 27 °C, 3.30 V | 95.193% | 95.212% at phase 0.702 | 95.211% at 0.713 | 94.836% at 0.583 | 95.248% | 1 |
| `tt`, 125 °C, 3.30 V | 95.936% | 95.112% at 0.494 | 94.849% at 0.505 | 94.950% at 0.500 | 95.950% | 1 |
| `fs`, 125 °C, 3.30 V | 95.450% | 94.245% at 0.477 | 94.080% at 0.487 | 93.984% at 0.500 | 95.459% | 1 |
| `ss`, 125 °C, 2.97 V | 95.605% | 94.534% at 0.468 | 94.537% at 0.475 | 94.662% at 0.500 | 95.621% | 2 |

Levels are the minimum from the start of the `ctl_en` ramp to 15 ns later.
The window and sweep columns are at 2.5 ps; the lowest and highest levels at
5 ps are within 0.002 points of them.

- **Phase, not solver setting.** At one phase the two settings agree within
  0.0021 points at 47 of the 48 swept handoffs and differ by 0.0103 at the
  other (`tt`, 125 °C, 3.30 V, phase 0.583). Across the twelve phases the level
  spans 0.41–1.48 points. The 0.263-point change between the two switching-bank
  records of `tt`, 125 °C, 3.30 V goes with its handoff moving from phase 0.494
  to 0.505: at phase 0.500 both settings read 94.95%.
- **One handoff does not show the lowest level.** Every point is below 95% at
  one or two of the twelve phases and at 95.04% or more at the others.
  Nominal meets the limit in its switching-bank records and reads 94.836% when
  the handoff falls at phase 0.583. `fs`, 125 °C, 3.30 V reads 93.984% at
  phase 0.500, below both of its records. `tt`, 125 °C, 3.30 V met the limit
  at 5 ps only because of where that handoff fell.
- **The lowest level over phase is not established.** The phases are 30°
  apart and the drop is confined to one or two of them. At `tt`, 125 °C,
  3.30 V the recorded 2.5 ps handoff, at phase 0.505, reads lower than every
  swept phase. Each minimum below 95% falls 0.82–1.23 ns after `ctl_en` starts
  to fall.
- **Controls.** At the three 125 °C points each recorded handoff reproduces
  the whole-run minimum of its switching-bank record to the three decimals
  given. At nominal that minimum falls later: at 5 ps 53 ns after the handoff,
  8 ns before the B50 window opens, and at 2.5 ps inside that window. The early
  repeat of the recorded phase reads within −0.019 to +0.037 points of the
  recorded handoff, and every swept phase is within 0.0004 of a period of its
  target.
- All eight records **fail**: each has a handoff below 95%. No other check
  fails in any of them.
- Four of the 45 points were swept. Whether the other passing points stay at
  95% at every handoff phase is not established.

These are schematic results for one bench event. The bench drives `ctl_en`
with an ideal 0.2 ns ramp referred to the bank rails; on die it is a plain pin
that the tester sets. The detector shifts above are averaged in the settled
windows, which the handoff does not enter. The 95% limit is the assumed limit
of `bank_supply`. No limit, circuit or earlier record changes: the 14
B50-window failures and the four frequency failures stand.

```sh
src=sim/benches/rf_sub
python3 "$src/bank_handoff.py"                                   # writes both testbenches
python3 "$src/bench.py" submit bank_handoff --slice tt:125:3.30  # then status, attach, record
python3 "$src/bench.py" submit bank_handoff_fine --slice tt:125:3.30
python3 "$src/bank_handoff_pvt.py" "$src/pvt/20270101-c2291c5"   # rebuilds the three tables
```

#### Rails held, and a buffered-select what-if

**With the three bank rails held still, B50 select reads 94.35–95.64% in its
window and the detector current moves by 0.55 nA or less. The level is lost
inside the bank, rail movement shifts the reading by about a point either
way, and the detector shifts of `bank_supply` need the rails to move. A
what-if that drives
the select gate from its own half of the decoder cell holds the gate at
99.25% or more where it simulated, and takes 12–17% off the B50 contact
swing. No layout has that circuit, and it did not simulate at 125 °C.**

In `rf_sub` the decoded enable of each pair does two jobs. It gates the
aggressor clock in both halves of the pair's `rf_bank_clk_cell`, whose two
outputs together drive the aggressor, and it is the gate of the victim's
select switch. Two control benches each change one thing in the `bank_supply`
circuit. The rail impedances, tester trim, 5 ps solver settings and limits are
those of `bank_supply`, and each point is set beside the same point of the
[5 ps matrix](pvt/20270101-c79df74/bank_supply.csv).

- `bank_supply_clamped` holds each bank rail at its parked level through
  100 µΩ during the switching transients, as the nominal clamped-rail control
  does. Each rail gains a 10 µV excursion limit, and both detector shifts must
  stay within the assumed 10 nA resolution. The four records were submitted
  before the bench judged the shifts. The tables grade their logged values on
  that limit too, and all 30 points meet it.
- `bank_supply_buffered` rewires each pair decoder. One half still gates the
  clock and is the whole aggressor driver. The other half has its clock input
  on the supply, so it repeats the decoded enable onto the select gate. The
  dummy driver gives up the same half. The level of the decoded enable is
  reported and not judged.

**Rails held.** `tt`, `ff` and `fs` ran at all nine points and `ss` at −40 °C:
30 of the 45 points, with all 14 B50-window failures among them.
[Paired with the matrix](pvt/20270101-9962fb0-clamped/paired.csv) ·
[All columns](pvt/20270101-9962fb0-clamped/bank_supply_clamped.csv)

| Process | Points | B50 select in its window, `bank_supply` | Rails held | Below 95%: `bank_supply` / rails held | Largest shift with rails held, dummy / B50 (nA) |
|---|---:|---:|---:|---:|---:|
| `tt` | 9 | 94.71–96.37% | 94.77–95.33% | 2 / 5 | 0.05 / 0.49 |
| `ff` | 9 | 94.27–95.87% | 95.04–95.64% | 4 / 0 | 0.04 / 0.50 |
| `ss`, −40 °C | 3 | 94.87–95.07% | 94.65–94.71% | 2 / 3 | 0.02 / 0.55 |
| `fs` | 9 | 94.30–95.90% | 94.35–94.94% | 6 / 9 | 0.04 / 0.42 |

- **The level is lost inside the bank.** Every rail stayed within 1.17 µV of
  its parked level, and B50 select still read 94.35–95.64% in its window.
- **Rail movement moves the reading both ways.** The window level with real
  rails is between 0.95 points below and 1.19 points above the level with the
  rails held. The four `ff` failures read 95.04–95.35% with the rails held.
  Seven points that meet the limit with real rails read 94.65–94.98% with
  them held: `fs` at 125 °C, `ss`, −40 °C, 2.97 V, `tt`, −40 °C, 2.97 V and
  `tt`, 27 °C at 2.97 and 3.30 V. With the rails held, 17 of the 30 points
  are below 95%, against 14 with real rails.
- **At these levels the detector does not move.** With the rails held the
  shifts are −0.05 to +0.04 nA (dummy) and −0.55 to +0.50 nA (B50) at every
  point, including the lowest select level, 94.35% at `fs`, −40 °C, 2.97 V.
  With real rails the same points shift by +12 to +1,619 nA and −34 to
  +1,171 nA. In this fixture the shifts are carried by the rails.
- Held rails change the raw frequency by −0.01 to +2.52%. `fs` and `tt` at
  −40 °C, 3.63 V move from 496.9 MHz to 503.5 and 503.7 MHz and join the four
  `ff` points above 500 MHz.
- At nominal the 5 ps run reads 94.975% with shifts of +0.01 and −0.17 nA.
  The 2.5 ps nominal control read 94.974% with −0.05 and −0.24 nA.
- All four records **fail**: the limits are those of `bank_supply`.

**Buffered-select what-if.** `tt`, `ff` and `fs` ran at all nine points. The
18 points at −40 and 27 °C completed; they include 12 of the 14 B50-window
failures. `ss` and `sf` were not run.
[Paired with the matrix](pvt/20270101-9962fb0-buffered/paired.csv) ·
[All columns](pvt/20270101-9962fb0-buffered/bank_supply_buffered.csv) ·
[Aborted points](pvt/20270101-9962fb0-buffered/aborted.csv)

| Process | Points | Select gate, run minimum: `bank_supply` → what-if | Decoded enable, what-if | Drive swing (% of rail) | B50 contact swing (V) | Change in contact swing |
|---|---:|---:|---:|---:|---:|---:|
| `tt`, −40 and 27 °C | 6 | 94.70–95.31% → 99.33–99.47% | 95.99–96.38% | 98.12–101.25 → 90.98–94.67 | 2.580–3.188 → 2.177–2.796 | −15.6 to −11.7% |
| `ff`, −40 and 27 °C | 6 | 94.27–95.31% → 99.25–99.36% | 95.39–96.33% | 98.33–102.55 → 90.78–93.78 | 2.613–3.301 → 2.181–2.916 | −16.6 to −11.7% |
| `fs`, −40 and 27 °C | 6 | 94.30–94.83% → 99.32–99.45% | 95.58–96.06% | 97.82–100.65 → 89.98–93.87 | 2.559–3.164 → 2.141–2.765 | −16.3 to −12.2% |

- **The gate holds.** The select gate reads 99.25% or more through the whole
  run at all 18 points. Twelve of them are below 95% in `bank_supply`.
- **The enable still drops,** to 95.39–96.38%, which is 0.99–1.46 points
  above the level of the shared node in `bank_supply`. In the what-if it
  gates one switching clock gate, not two, and no select switch hangs on it.
- **The aggressor pays.** With one inverter driving it instead of two, the
  drive swing falls by 5.9–8.9% and the B50 contact swing by 11.7–16.6%.
  The drive, frequency-ratio and contact-bias checks still pass. Supply
  current falls by 4.1–4.7% and the raw frequency by 0.08–0.23%.
- **The shifts are not those of `bank_supply`.** The dummy shift is 15–98 nA
  smaller. The B50 shift changes by −11 to +161 nA.
- Fourteen points pass all 34 checks. The other four are the `ff` points
  above 500 MHz, as in `bank_supply`.
- **125 °C did not simulate.** At all nine 125 °C points ngspice stopped with
  "Timestep too small" in all 12 trim transients, each within 12 ns of its
  start, so the tester never read the bus and its search ended at code 1022
  of 1023. At `ff` the three switching transients stopped too. At `tt` and
  `fs` they ran, and those six logs report a 327–378 MHz clock. That bank was
  parked at 1.40–1.76 mA, not at the 30 µA trim target, so its levels, swings
  and shifts are not those of the bench and all nine points are left out of
  the tables. These points say nothing about the circuit. `bank_supply` runs
  at the same points. The three records are **errors** for that reason.

These are schematic results in this fixture. The what-if is not drawn: it has
no layout, DRC, LVS or extraction, so wiring between the select and drive
nets is not in it. The 95% limit is the assumed limit of `bank_supply`. No
limit, circuit, spec row or earlier record changes: the 14 B50-window
failures and the four frequency failures stand. These runs do not decide
whether to redraw the decoders at that cost in aggressor swing or to restate
the select limit.

```sh
src=sim/benches/rf_sub
python3 "$src/bank_supply.py" --control clamped-5p       # writes bank_supply_clamped/testbench
python3 "$src/bank_supply.py" --control buffered-select  # writes bank_supply_buffered/testbench
python3 "$src/bench.py" submit bank_supply_clamped --slice fs  # nine points, one job; then status, attach, record
python3 "$src/bank_supply_pvt.py" "$src/pvt/20270101-9962fb0-clamped"   # rebuilds its tables
python3 "$src/bank_supply_pvt.py" "$src/pvt/20270101-9962fb0-buffered"
```

## Standalone PVT matrix

The standalone bias and held-gain benches ran on the batch fleet over tt/ff/ss/fs/sf,
−40/27/125 °C and 2.97/3.30/3.63 V with the pinned PDK and ngspice 47, on the
original clock wiring. The bias results describe that parked bank. In
`held_gain`, an ideal source drives the pre-driver and the RO and divider are
removed. Its connected circuit is identical after the clock wiring change.
[Held gain per point](pvt/20261230-fcb6db6/held_gain.csv) ·
[Bias per point](pvt/20261230-fcb6db6/bias.csv) ·
[Record list](pvt/20261230-fcb6db6/inputs.json) ·
[Log digests](pvt/20261230-fcb6db6/log-sha256.json). Rebuild the tables with
`python3 sim/benches/rf_sub/pvt.py sim/benches/rf_sub/pvt/20261230-fcb6db6`.

### Held-bias gain: **fail** at −40 °C

The B50 detector does **not** support a qualified gain claim over the matrix.
All failures are the largest 500 MHz tone, with a calibrator-to-transfer ratio
above 1.1, at −40 °C. They occur at 11 of the 15 cold points, with both bias
source impedances. All other ratio checks pass, and all six ratios pass at the
30 points at 27 and 125 °C.

| Ratios, both bias arms | −40 °C | 27 and 125 °C |
|---|---:|---:|
| 100 MHz | 0.988–1.009 | 0.994–1.016 |
| 200 MHz | 0.988–1.046 | 0.991–1.029 |
| 500 MHz | 0.998–**1.110** | 0.999–1.076 |

The limiting point is `fs`, −40 °C, 2.97 V with the 50 Ω source: 1.10991, a
margin of −0.0099. The smallest margin at 27 or 125 °C is 0.024
(`fs`, 27 °C, 2.97 V). This limiting point also set the margin of the
schematic replica, which passed there at 1.09951. The two circuits differ in
their loading, drive path and bias method, and no experiment here separates
those contributions.

The limiting point was repeated with a 5 ps maximum step, `reltol=2e-6` and
40 ns of settling before each 20 ns window. The 50 Ω ratio moved from 1.10991
to 1.10976, the largest change in any checked ratio was 0.0056, and no ratio
or 10 nA resolution verdict changed.
[Deck, manifest and compressed log](held_gain/solver-check/20261230-200740-fcb6db6/)

The two bias arms differ by at most 0.0010 in any checked ratio. Their parked
currents agree within 0.34 nA and stay within 0.6 µA of 30 µA.

| Injected tone, 50 Ω arm | 100 MHz, gate (mV) | 200 MHz, gate (mV) | 500 MHz, gate (mV) | Points at or below 10 nA (100 / 200 / 500 MHz) |
|---|---:|---:|---:|---|
| Smallest | 1.15–1.89 | 2.15–3.18 | 3.93–4.58 | 45 / 45 / 9 |
| Second | 3.83–6.31 | 7.17–10.60 | 13.09–15.28 | 3 / 0 / 0 |

The calibrator reaches 33–75 mV at the gate across frequency and PVT.

### Bias trim

Every completed point **fails** because no isolated detector can
reach 30 µA with its pocket on VDD (DR-0004 is still proposed). Each isolated
branch draws 1.07–2.34 mA at code 0. All four baseline detectors reach the
target at all 44 completed points, holding 29.47–30.60 µA. The held code spans 97–282 of
1023, so one setting does not serve every die and temperature: the tester has
to search at each. The tester must also sink 1.09–3.14 mA from the pin,
which the isolated pockets feed. The search uses the aggressor-off bus current
alone and assumes an ideal, accurate source.

Three cold points (`ss` at 2.97 and 3.63 V, `sf` at 2.97 V) did not finish
within the 1100 s unit limit of their slice, and those slice records are
`error`. Each was resubmitted alone with a 3400 s limit. The two `ss` points
completed and come from those records. **`sf`, −40 °C, 2.97 V has no DC bias
result**: it timed out again (job `klt-sim-fe068b4a10f9`,
[report](pvt/20261230-fcb6db6/unfinished-sf_-40c_2.97v.report.json.gz)) and is
listed as unfinished. Its held-gain point
completed, using the trim sweep inside that fixture.

With the pockets on the victim return every detector reaches the target:
[next section](#isolated-pockets-on-the-victim-return).

## Isolated pockets on the victim return

**With the `v_pw_iso` pin on the victim return, all eight detectors reach the
30 µA target at all 45 points. The tie does not change the B50 gain verdict,
and all four isolated detectors show the same limit: the largest
500 MHz tone exceeds the ratio limit at 11 of the
15 points at −40 °C, and all six ratios pass at 27 and 125 °C.** Those counts
are at the recorded solver settings. One of the 11 I50 points is on the limit
and [passes at a finer step](#i50-at-tt-40-c-363-v-is-on-the-limit).
[The other isolated detectors](#the-other-isolated-detectors) repeat I50, and
[the other baseline detectors](#the-other-baseline-detectors) repeat B50, so
all eight detectors have a gain matrix with this tie. This
is the tie [DR-0004](../../../spec/decision-records/DR-0004-rf-sub-well-bias.md)
proposes. The ratified row ties both wells to decoupled `V_DD`, where
[no isolated detector reaches the target](#bias-trim). These records describe
the proposed tie only. DR-0004 is still proposed, the ratified row is
unchanged, and its qualification stays open.

Each bench is a recorded bench with the pocket pin moved. The deep n-wells
stay on VDD, and the pocket and deep-well access resistances are the assumed
50 Ω and 10 Ω.

- `bias_return` is `bias` with `v_pw_iso` on the victim return through a 0 V
  meter, which reads the current of the pocket pin.
- `held_gain_return` is `held_gain` (B50) with `v_pw_iso` on the victim return.
- `held_gain_b100`, `held_gain_b200` and `held_gain_b500` select the other
  three baseline pairs as well:
  [results](#the-other-baseline-detectors).
- `held_gain_i50` selects the isolated I50 pair as well. Its own driver and
  contact carry the drive and contact-bias checks.
- `held_gain_i100`, `held_gain_i200` and `held_gain_i500` do the same for the
  other three isolated pairs:
  [results](#the-other-isolated-detectors).
- All nine add a 1 GΩ numerical shunt on every node (`rshunt`), as the RF-TL
  Kelvin grid does: [why, and what it adds](#numerical-shunt).
- `bank_supply_return` and `bank_supply_i50` put the switching bank on this
  tie, addressing B50 and the isolated I50 pair:
  [results](#switching-bank-with-the-return-tie). They keep the options of
  `bank_supply` and add no shunt.

They ran on the batch fleet over tt/ff/ss/fs/sf, −40/27/125 °C and
2.97/3.30/3.63 V with the pinned PDK and ngspice 47, each process as one job.
[Bias per point](pvt/20270101-782cb5e-return/bias_return.csv) ·
[B50 gain per point](pvt/20270101-782cb5e-return/held_gain_return.csv) ·
[I50 gain per point](pvt/20270101-782cb5e-return/held_gain_i50.csv) ·
[Record list](pvt/20270101-782cb5e-return/inputs.json) ·
[Log digests](pvt/20270101-782cb5e-return/log-sha256.json). Rebuild the tables
with `python3 sim/benches/rf_sub/pvt.py sim/benches/rf_sub/pvt/20270101-782cb5e-return`.

### Bias trim with the return tie: **pass** at all 45 points

| Delivered cell at tt, 27 °C, 3.30 V | Pockets on VDD ([record, **fail**](bias/records/20270101-141108-69db6a0.md)) | Pockets on the victim return ([record, **pass**](bias_return/records/20270101-134518-782cb5e.md)) |
|---|---:|---:|
| Baseline detectors: held code, bus current | 189, 29.877 µA | 216, 30.354 µA |
| Isolated detectors: closest code, bus current | 0, 1,684.873 µA | 216, 30.354 µA |
| Isolated detector gate at that code | 2.456 V | 0.697 V |
| Tester current at the bias pin, baseline held | sinks 1.717 mA | sources 17.4 nA |

The left column repeats the earlier nominal record on the present clock
wiring and reproduces its values.

| Over the PVT matrix | Pockets on VDD ([`bias`](#bias-trim), 44 points, earlier clock wiring) | Pockets on the victim return (`bias_return`, 45 points) |
|---|---:|---:|
| Detectors reaching 30 µA | the four baseline | all eight |
| Held bus current | 29.47–30.60 µA (baseline) | 29.35–30.62 µA |
| Held code of 1023 | 97–282 | 141–298 |
| Isolated bus current at code 0 | 1.07–2.34 mA | 3.6–14.9 nA |
| Tester current at the held code | sinks 1.09–3.14 mA | sources 12.5–21.7 nA |
| Pocket pin current at the held code | not metered | 0.014–0.187 nA |

- **Every detector brackets the target.** At each point the eight detectors
  hold the same code and the same bus current to the table's digits. In this
  schematic an isolated detector differs from a baseline one only in its
  contact and well junction models.
- **The tester still has to search.** The held code spans 141–298, from `ff`,
  125 °C, 3.63 V to `ss`, −40 °C, 2.97 V, and one code step moves the bus
  current by about 1.2 µA at nominal.
- **The milliamp pin current is gone.** The 12.5–21.7 nA the tester sources
  includes the numerical shunts. At nominal it is their current: the pin
  carries 5.7 pA without them. The other points have no unshunted run. With
  the pockets on VDD the tester sinks 1.09–3.14 mA, which the four pockets
  feed even when a baseline detector is selected.
- The pocket pin current is largest at `ff`, 125 °C, 3.63 V. It is reported
  and not judged.
- All five records **pass**. The `tt` record carries the harness's `(dirty)`
  flag because the table builder was being edited; its testbench, `bench.py`
  and the harness were at `782cb5e`.

### Gain with the return tie: **fail** at −40 °C

Neither B50 nor the isolated I50 detector supports a qualified gain claim over
the matrix with this tie. Every failure is the largest 500 MHz tone with a
ratio above 1.1 at −40 °C. At the recorded solver settings (10 ps maximum
step, `reltol=1e-5`) they are the same 11 cold points as
[B50 with the pockets on VDD](#held-bias-gain-fail-at-40-c).

| Gain matrix | Pockets | Failing points, recorded settings | Failing with the 50 Ω / stiff source | Largest ratio | Smallest margin at 27 and 125 °C |
|---|---|---:|---:|---:|---:|
| B50, `held_gain` | VDD | 11 | 11 / 11 | 1.10991 | 0.024 |
| B50, `held_gain_return` | victim return | 11 | 11 / 11 | 1.10990 | 0.023 |
| I50, `held_gain_i50` | victim return | 11 | 11 / 9 | 1.10913 | 0.024 |

Each largest ratio is at `fs`, −40 °C, 2.97 V with the 50 Ω source, and each
smallest margin at `fs`, 27 °C, 2.97 V.

| Ratios with the return tie, both bias arms | B50, −40 °C | B50, 27 and 125 °C | I50, −40 °C | I50, 27 and 125 °C |
|---|---:|---:|---:|---:|
| 100 MHz | 0.988–1.009 | 0.994–1.017 | 0.988–1.006 | 0.994–1.017 |
| 200 MHz | 0.988–1.047 | 0.989–1.028 | 0.988–1.046 | 0.993–1.029 |
| 500 MHz | 0.998–**1.110** | 1.000–1.077 | 0.998–**1.109** | 0.999–1.076 |

- **The tie does not move the B50 gain.** Between the two ties any checked
  B50 ratio moves by at most 0.0060, and the same 11 points fail with both
  bias sources.
- **The isolated detector reads as the baseline one.** With the return tie
  any checked I50 ratio is within 0.0067 of the B50 one at the same point.
  At two of the 11 points the I50 stiff arm is inside the limit, by 0.0003
  and 0.0005.
- No other check fails in either matrix: the drive frequency and swing, the
  driven contact bias, the parked current and the calibrator-off feedthrough
  pass at all 45 points.
- In each matrix the two bias arms differ by at most 0.0010 in any checked
  ratio. Their parked currents agree within 0.36 nA and stay within 0.65 µA
  of 30 µA. B50 and I50 hold the same code at every point.
- All ten records **fail**.

| Injected tone at I50, 50 Ω arm | 100 MHz, gate (mV) | 200 MHz, gate (mV) | 500 MHz, gate (mV) | Points at or below 10 nA (100 / 200 / 500 MHz) |
|---|---:|---:|---:|---|
| Smallest | 1.15–1.89 | 2.15–3.18 | 3.91–4.57 | 45 / 45 / 9 |
| Second | 3.83–6.31 | 7.16–10.58 | 13.03–15.22 | 3 / 0 / 0 |

The I50 calibrator reaches 33–75 mV at the gate across frequency and PVT. The
tone is injected at the I50 gate through the assumed 20 fF, as for B50, so
this is the gain of the detector at its gate. The path from the aggressor
contact through the deep n-well and pocket is not in the model.

#### I50 at tt, −40 °C, 3.63 V is on the limit

The recorded I50 run fails one check at this point, by 0.0000024. Its deck was
replayed on the fleet with a 5 ps maximum step and `reltol=2e-6`, and nothing
else changed.
The ratio moved by −0.0000076, to the other side of the limit, and every check
passed.
[Replay: deck, compressed log and report](held_gain_i50/solver-check/20270101-140155-5eeded9/) ·
[Recorded deck](held_gain_i50/corners/20270101-140155-5eeded9/tt_-40c_3.63v.spice)

| Largest 500 MHz tone, limit 1.1 | Recorded, 10 ps, 1e-5 | Replay, 5 ps, 2e-6 |
|---|---:|---:|
| 50 Ω source (`ratio_r50_500_4`) | 1.100002378, **fail** | 1.099994755, pass |
| Stiff source (`ratio_stiff_500_4`) | 1.099459983, pass | 1.099450168, pass |
| Held code | 212 | 212 |

The recorded verdict and the 1.1 limit stand, and the record stays a fail. Both
margins are smaller than the change between the two settings, so this point is
unresolved against the limit, and 11 is the I50 count at the recorded settings
only. The other ten I50 points fail by at least 0.00066 in the 50 Ω arm, and so
do all 11 B50 points with this tie. None of those was replayed at the finer
settings. Here the two ratios above moved by at most 0.00001. The largest change in
any checked ratio was 0.0057, in the 0.3 V tone at 100 MHz, which stays within
0.02 of 1.

#### The other isolated detectors

`held_gain_i100`, `held_gain_i200` and `held_gain_i500` address the other three
isolated pairs, each through its own decoder cell, driver and calibrator.
**I100, I200 and I500 fail at the same 11 cold points as I50 at the recorded
settings and pass all six ratios at 27 and 125 °C.**
[I100 per point](pvt/20270101-b53cf53-return-isolated/held_gain_i100.csv) ·
[I200 per point](pvt/20270101-b53cf53-return-isolated/held_gain_i200.csv) ·
[I500 per point](pvt/20270101-b53cf53-return-isolated/held_gain_i500.csv) ·
[Record list](pvt/20270101-b53cf53-return-isolated/inputs.json) ·
[Log digests](pvt/20270101-b53cf53-return-isolated/log-sha256.json). Rebuild the tables with
`python3 sim/benches/rf_sub/pvt.py sim/benches/rf_sub/pvt/20270101-b53cf53-return-isolated`.

| Gain matrix, pockets on the victim return | Failing points, recorded settings | Failing with the 50 Ω / stiff source | Largest ratio | Smallest margin at 27 and 125 °C | Largest difference from I50 in a checked ratio |
|---|---:|---:|---:|---:|---:|
| I100, `held_gain_i100` | 11 | 11 / 9 | 1.10912 | 0.024 | 0.0016 |
| I200, `held_gain_i200` | 11 | 11 / 9 | 1.10912 | 0.024 | 0.0020 |
| I500, `held_gain_i500` | 11 | 11 / 9 | 1.10913 | 0.024 | 0.0019 |

- **This repeats I50. It is not a spacing result.** In this schematic the four
  isolated pairs are one circuit: a bench differs from the I50 one in the
  address on `s2:s0` and in the gate it exposes, and in nothing else
  (`verification/test_rf_sub_bias.py`). There is no substrate network, no
  extracted routing and no mismatch. What a run adds is that the address
  reaches its own detector, driver and calibrator, and that the readout
  recovers the same gain there. It says nothing about what 100, 200 or 500 µm
  of spacing does.
- Each fails in the same arms as I50 on the same two checks, with its largest
  ratio at `fs`, −40 °C, 2.97 V with the 50 Ω source and its smallest warm
  margin at `fs`, 27 °C, 2.97 V. Each holds the same code as I50 at every
  point. No other check fails.
- The last column of the table is the observed difference across addresses, not
  a measure of solver error. The select lines are driven differently: I50's
  decoder takes `s1` and `s0` through the on-cell inverter, I100's takes `s0`
  directly, I200's takes `s1` directly and I500's takes both directly. These
  runs do not separate that from numerical sensitivity.
- `tt`, −40 °C, 3.63 V is on the limit in each, as for I50: the 50 Ω ratio is
  over the limit by 0.0000024 and the stiff ratio is inside it. None was
  replayed at the finer step. The I50 replay moved that ratio by more than this
  margin, so the point is unresolved here too, and 11 is the count at the
  recorded settings only.
- All 15 records **fail**.
- I500's `tt` slice was recorded with the I100 and I200 matrices. Its `ff`,
  `ss`, `fs` and `sf` slices were recorded later, from the same frozen
  testbench.

#### The other baseline detectors

`held_gain_b100`, `held_gain_b200` and `held_gain_b500` address the other three
baseline pairs, each through its own decoder cell, driver and calibrator.
**B100, B200 and B500 fail at the same 11 cold points as B50 at the recorded
settings, with both bias sources, and pass all six ratios at 27 and 125 °C.**
[B100 per point](pvt/20270102-a8e6b73-return-baseline/held_gain_b100.csv) ·
[B200 per point](pvt/20270102-a8e6b73-return-baseline/held_gain_b200.csv) ·
[B500 per point](pvt/20270102-a8e6b73-return-baseline/held_gain_b500.csv) ·
[Record list](pvt/20270102-a8e6b73-return-baseline/inputs.json) ·
[Log digests](pvt/20270102-a8e6b73-return-baseline/log-sha256.json). Rebuild the tables with
`python3 sim/benches/rf_sub/pvt.py sim/benches/rf_sub/pvt/20270102-a8e6b73-return-baseline`.

| Gain matrix, pockets on the victim return | Failing points, recorded settings | Failing with the 50 Ω / stiff source | Largest ratio | Smallest margin at 27 and 125 °C | Largest difference from B50 in a checked ratio |
|---|---:|---:|---:|---:|---:|
| B100, `held_gain_b100` | 11 | 11 / 11 | 1.10983 | 0.023 | 0.0021 |
| B200, `held_gain_b200` | 11 | 11 / 11 | 1.10983 | 0.023 | 0.0057 |
| B500, `held_gain_b500` | 11 | 11 / 11 | 1.10986 | 0.023 | 0.0057 |

- **This repeats B50. It is not a spacing result.** In this schematic the four
  baseline pairs are one circuit: a bench differs from the B50 return-tie one
  in the address on `s1:s0` and in the gate it exposes, and in nothing else
  (`verification/test_rf_sub_bias.py`). There is no substrate network, no
  extracted routing and no mismatch. What a run adds is that the address
  reaches its own detector, driver and calibrator, and that the readout
  recovers the same gain there. It says nothing about what 100, 200 or 500 µm
  of spacing does.
- Each fails in the same arms as B50 on the same two checks, with its largest
  ratio at `fs`, −40 °C, 2.97 V with the 50 Ω source and its smallest warm
  margin at `fs`, 27 °C, 2.97 V. Each holds the same code as B50 at every
  point. No other check fails.
- The last column of the table is the observed difference across addresses, not
  a measure of solver error. The select lines are driven differently. All
  four decoders take `s2` through the on-cell inverter. B50's takes `s1` and
  `s0` through it too, B100's takes `s0` directly, B200's takes `s1` directly
  and B500's takes both directly. These runs do not separate that from
  numerical sensitivity.
- The failing ratio closest to the limit is the stiff-source one at `tt`,
  −40 °C, 3.63 V, over by 0.00011 in each. The 50 Ω ratio at that point
  is over by 0.00066. B50 with this tie is as close there. None of
  these was replayed at the finer step, so 11 is the count at the recorded
  settings only.
- All 15 records **fail**.
- These are baseline detectors under the proposed tie. Under the ratified
  one, with the pockets on VDD, B50 is still the only detector with a gain
  matrix ([above](#held-bias-gain-fail-at-40-c)).

### Numerical shunt

Without the shunt the return-tie sweep does not get going. The first nominal
run of the unshunted sweep failed gmin and source stepping at codes 0 and 1,
fell back to a transient operating point each time, and was stopped by hand
after ten minutes with two of its 8,192 codes solved. An unshunted run of
codes 215–217 over all eight addresses failed both steppings at its first
point and hit its 250 s limit there. With the shunt the nine `tt` sweeps took
76 s of simulation together.
[Stopped sweep: deck and partial log](bias_return/controls/20270101-134518-782cb5e/unshunted-sweep/) ·
[Timed-out run: deck, log and report](bias_return/controls/20270101-134518-782cb5e/no-shunt-metered/)

Two nominal controls differ in the `rshunt` option alone. They sweep codes
215–217 of B50 and I50 with the pocket pin tied straight to the return, a
form that converges unshunted.
[With the shunt](bias_return/controls/20270101-134518-782cb5e/shunt/) ·
[Without](bias_return/controls/20270101-134518-782cb5e/no-shunt/)

| At code 216, B50 and I50 alike | Without the shunt | With the shunt | Added |
|---|---:|---:|---:|
| Bus current | 30.35294 µA | 30.35401 µA | 1.07 nA |
| Tester current at the bias pin | sources 5.7 pA | sources 17.4 nA | 17.4 nA |

The shunt is in the trim sweep and in the transient of every gain bench with
this tie.
Their gains are differences from a parked current in the same run. No
unshunted gain run was made.

### Switching bank with the return tie

**With the pockets on the victim return the switching bank fails the same
limits as with them on VDD, at one point more, and the isolated I50 detector
reads a smaller shift than B50 under the same rails.** Two benches, each
`bank_supply` with one declared change, ran at all 45 points on the batch
fleet at the 5 ps setting, each process as one job. Every point is set beside
the switching-bank record of the same point.

- `bank_supply_return` moves the bank's `v_pw_iso` pin from local VDD to the
  victim return. B50 stays addressed, and its driver, contact and select gate
  stay probed.
- `bank_supply_i50` makes the same move and addresses the isolated I50 pair.
  The I50 driver, contact and select gate take the place of B50's in the
  drive, contact-bias and select checks, and B50 stays parked. Its table
  columns say `i50` where the others say `b50`.

The rail impedances, tester trim, solver settings, limits and manifest checks
are those of `bank_supply`, without the numerical shunt. The table builder
refuses a control that differs from `bank_supply` by more than its declared
change.

[Paired, B50](pvt/20270101-f9b3cc8-bank-return/paired.csv) ·
[All columns, B50](pvt/20270101-f9b3cc8-bank-return/bank_supply_return.csv) ·
[Record list](pvt/20270101-f9b3cc8-bank-return/inputs.json) ·
[Log digests](pvt/20270101-f9b3cc8-bank-return/log-sha256.json) ·
[Paired, I50](pvt/20270101-f9b3cc8-bank-i50/paired.csv) ·
[All columns, I50](pvt/20270101-f9b3cc8-bank-i50/bank_supply_i50.csv) ·
[Record list](pvt/20270101-f9b3cc8-bank-i50/inputs.json) ·
[Log digests](pvt/20270101-f9b3cc8-bank-i50/log-sha256.json)

| Over the 45 points | Pockets on VDD, `bank_supply` | Pockets on the victim return, B50 | Pockets on the victim return, I50 |
|---|---:|---:|---:|
| Points failing a limit | 16 | 17 | 17 |
| Select level in the pair window | 94.27–96.85% | 94.23–96.80% | 94.24–96.80% |
| Points below 95% in the pair window | 14 | 14 | 14 |
| Points below 95% at any time in the run | 16 | 17 | 17 |
| Held code of 1023 | 97–282 | 141–298 | 141–298 |
| Supply current, parked | 1.06–5.38 mA | 0.15–2.83 mA | 0.15–2.83 mA |
| Supply current, pair driven | 2.47–7.13 mA | 1.42–4.51 mA | 1.42–4.51 mA |
| Raw frequency, pair driven | 263.7–580.8 MHz | 263.8–580.4 MHz | 263.8–580.4 MHz |
| Driven contact above its return, lowest | 1.654 V | 1.654 V | 1.654 V |
| Dummy shift (nA) | −34.47 to +1,619.42 | −21.88 to +1,434.91 | −26.03 to +1,086.40 |
| Pair shift (nA) | −59.56 to +1,171.19 | −47.50 to +1,054.45 | −50.38 to +791.74 |
| Passing points: dummy / pair shift (nA) | 29 points: −14.32 to +426.67 / −46.43 to +242.45 | 28 points: +3.04 to +375.54 / −31.69 to +214.97 | 28 points: −11.48 to +284.44 / −44.09 to +152.44 |
| Shift within the assumed 10 nA: dummy / pair | 1 / 7 | 1 / 5 | 5 / 8 |

| Failing points, both benches | −40 °C | 27 °C | 125 °C |
|---|---|---|---|
| `tt` | 3.30, 3.63 V | none | none |
| `ff` | all three | 3.63 V | none |
| `ss` | all three | none | 2.97 V |
| `fs` | all three | all three | 3.30 V |
| `sf` | none | none | none |

- **The same 16 points fail the same limits, and both benches fail alike.**
  The four `ff` points above 500 MHz (516.7–580.4 MHz with the pair driven)
  fail the oscillator check in both modes, and the same 14 points are below
  95% in the pair window. The worst B50 window level is 94.23% at `ff`, −40 °C,
  3.63 V (94.27% with the pockets on VDD).
- **One point more at 5 ps, on the run minimum alone.** At `ss`, −40 °C, 2.97 V the
  whole-run select minimum falls from 95.043% to 94.982% (B50) and 94.984% (I50),
  while the pair window reads 95.010% and 95.012% (95.073% with the pockets on
  VDD). Both averaging windows pass there, as at the two points of the drawn
  bank whose minimum falls [outside the windows](#where-the-select-minimum-falls).
  With the pockets on VDD, the
  [2.5 ps replay](#finer-step-replay-over-the-matrix-fail-at-17-of-45-points)
  also fails at 17 points but adds a different point (`tt`, 125 °C, 3.30 V).
  Neither the finer step nor the handoff-phase sweep has been run with the
  return tie.
- **All 45 points count ÷32 in both modes in both benches**, and the driven
  contact stays at least 1.65 V above the aggressor return, lowest 1.654 V at
  `ff`, −40 °C, 2.97 V. The drive-swing and contact-bias checks pass at every
  point.
- **What the tie alone moves, B50 against B50.** The select level in the pair
  window moves by −0.125 to +0.062 percentage points. The raw frequency moves
  by at most 0.56 MHz across both modes. On VDD the four isolated pockets fed
  the shared bias pin. On the victim return they no longer draw from the bank
  supply, so the parked supply current falls by 0.89–3.13 mA and the held code
  is 16–44 codes higher. Its range of 141–298 matches the
  [`bias_return` trim](#bias-trim-with-the-return-tie-pass-at-all-45-points).
  The shifts move with the rails: against the pockets on VDD
  the dummy shift by −184.51 to +25.17 nA and the B50 shift by −116.74 to +23.05 nA,
  at 25 and 26 points by more than the assumed 10 nA. At nominal (`tt`, 27 °C,
  3.30 V) the dummy and pair shifts read +117.35 and +44.76 nA with the pockets
  on VDD and +114.56 and +48.86 nA with the return tie.
- **What the pair moves under one tie, I50 against B50.** The two benches park
  at the same code. Their oscillator-off bus currents agree within 0.1 nA.
  The supply currents agree within 0.25 µA with either load driven. When
  parked, they differ by up to 0.566 µA (`fs`, −40 °C, 3.30 V).
  Peak-to-peak rail voltages agree within 1 mV in both modes. The largest
  difference in select level is 0.00306 percentage points in the pair window
  and 0.01567 percentage points for the whole-run minimum. The driven contact
  swing spans 2.476–3.312 V in both benches. The I50 bench reads lower by
  4.15–348.51 nA for the dummy shift and 2.88–262.71 nA for the pair shift
  across the 45 points. At the 37 points where the B50 bench reads more than
  50 nA of dummy shift, the I50 bench reads 0.34–0.78 of it. At the 20 points
  where the B50 bench reads more than 50 nA of pair shift, the I50 bench reads
  0.24–0.75 of it.
  At nominal the I50 shifts read +73.68 and +16.73 nA. The two benches differ
  in which contact is driven and which detector is read; these runs do not
  separate the two.
- **Resolution.** With the return tie the dummy shift is within the assumed
  10 nA at one point (`ss`, 125 °C, 3.30 V) and the pair shift at five; with
  I50 addressed at five and eight. As in the matrix, a shift of that order is
  not established in size or sign, and only one solver setting was run.
- Eight of the ten records **fail**: the `tt`, `ff`, `ss` and `fs` record of
  each bench. The `sf` records pass. None carries the `(dirty)` flag. Each
  record's own status grades only the points of its job.

These are schematic results in this fixture, with the assumed rail
impedances and no substrate network. They describe the tie DR-0004 proposes
and do not qualify the ratified row, which ties both wells to VDD. No limit,
circuit, spec row or earlier record changes: the 14 B50-window failures and
the four frequency failures stand.

```sh
src=sim/benches/rf_sub
python3 "$src/bank_supply.py" --control return   # writes bank_supply_return/testbench
python3 "$src/bank_supply.py" --control i50      # writes bank_supply_i50/testbench
python3 "$src/bench.py" submit bank_supply_return --slice tt  # nine points, one job; then status, attach, record
python3 "$src/bench.py" submit bank_supply_i50 --slice tt
python3 "$src/bank_supply_pvt.py" "$src/pvt/20270101-f9b3cc8-bank-return"   # rebuilds its tables
python3 "$src/bank_supply_pvt.py" "$src/pvt/20270101-f9b3cc8-bank-i50"
```

### What this leaves open

These gaps describe the direct-coupled `rf_sub` bank. The
[AC-coupled bank](#ac-coupled-victim-inputs) has a separate set of records.

- **The ratified row.** These records do not qualify it and do not change it.
  Changing it takes a dedicated ratification PR for DR-0004, with independent
  EE and market reviews and the operator's ratification.
- **The switching bank under the ratified tie.** With the pockets on VDD no
  isolated detector trims, so every `bank_supply`, `bank_handoff` and control
  record with that tie addresses B50 alone. With the return tie the bank has
  run for B50 and I50 at the 5 ps setting
  ([above](#switching-bank-with-the-return-tie)); the handoff-phase sweep and
  the finer-step replay have not been rerun under it.
- **An isolated pair's supply-coupling bound.** I50 has been driven in the
  standalone bank under the return tie only. I100, I200 and I500 have not
  been driven under either tie.
- **Substrate transfer.** As everywhere here, the PDK has no substrate
  network. Nothing above says what a guard ring or deep n-well attenuates.
- **Gain under the ratified tie.** With the pockets on VDD, B50 is the only
  detector with a gain matrix. B100, B200 and B500 have not been run there,
  and no isolated detector trims there.

```sh
src=sim/benches/rf_sub
python3 "$src/bias.py"                       # writes bias and bias_return
python3 "$src/held_gain.py"                  # writes held_gain, held_gain_return, the three held_gain_b* and the four held_gain_i*
python3 "$src/bench.py" run-local bias_return --point tt:27:3.30
export GF180_PDK_PATH=<the pinned gf180mcuD directory>   # sim/toolchain.json
python3 "$src/bench.py" submit bias_return --slice tt    # nine points, one job; then status, attach, record
python3 "$src/bench.py" submit held_gain_return --slice tt
python3 "$src/bench.py" submit held_gain_i50 --slice tt
python3 "$src/bench.py" submit held_gain_i100 --slice tt     # likewise held_gain_i200 and held_gain_i500
python3 "$src/bench.py" submit held_gain_b100 --slice tt     # likewise held_gain_b200 and held_gain_b500
python3 "$src/bias.py" --control no-shunt    # writes bias_return/_build/controls/no-shunt/testbench
(cd sim && python3 -m harness.cli run benches/rf_sub/bias_return/_build/controls/no-shunt \
    --backend klt --point tt,27,3.30 --no-write)
```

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
