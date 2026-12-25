# `sim/benches/rf_infra/` — the `RF-INFRA` bench

The bench path of the `RF-INFRA` row of `spec/structure-map.md`: *CBCM
blank-vs-blank floor, counter, bus leakage/IR*. Each experiment settles one
question about the shared instrumentation, names its on-die reference, and
records its result append-only under `<experiment>/records/`. Everything
here is a simulation of **measurability** (or of digital function); no
record claims silicon or PDK-model accuracy, and the harness evidence schema
(`sim/harness/evidence.py:RfCharExtensions`) has no value for such a claim.

## Experiments

| Experiment | Engine | Settles | On-die reference |
|---|---|---|---|
| `cbcm_floor/` | ngspice, seeded Monte Carlo on the batch fleet | The local-mismatch term (3 σ) of the CBCM blank-vs-blank offset floor `ΔC_err = (I_REF1 − I_REF2) / (V_DD · f_CBCM)` at the pinned `6.25 MHz` `cbcm_drive` ceiling, per process corner. | The other blank branch of `cbcm_blank_pair`. |
| `bus_leakage/` | ngspice, 45-point PVT grid on the batch fleet | The open-bus floor: the current a `0 V` instrument reads on each local-bus line of `bus_isolate_bank` with every switch off, pad side at both rails. | The open-bus reference code (all switches off). |
| `bus_on_state/` | ngspice, 45-point PVT grid on the batch fleet | The on-state drop and resistance of each force-line switch at `1 µA … 1 mA`, and the error the matched sense switch leaves in a Kelvin reading. | The matched sense-line switch of the same bank (carries no current). |
| `clocking/` | iverilog (RTL) | `f_CBCM = f_CLK / (2 · eff_div)` from `6.25 MHz` to the `190.7 Hz` floor with strictly non-overlapping phases, and the gated counter's self-test count. | The known-`CLK` self-test count. |

### `cbcm_floor` (seeded campaign)

`evidence.monte_carlo` in `testbench/tb.json` declares the campaign: 128
local-mismatch samples per process corner at `27 °C` / `3.3 V` (seeds
`1001..1128`, `sw_stat_global = 0`, `sw_stat_mismatch = 1`) plus 3
mismatch-off controls (`1129..1131`). `sim/harness/fleet.py` writes each
sample as a deck wrapper that runs `setseed` *before* `source`-ing the
circuit (the GF180MCU models draw mismatch at elaboration) and the control
units turn `sw_stat_mismatch` off. The record keeps one representative deck
per base corner, every sample's value in `corners/<id>/samples.csv`, and the
per-corner mean / σ / 3 σ.

Record `20261208-034302-f245f7f` supersedes `20261208-030539-c86eadd`
(the first record's seeded rows cited `samples.csv` relative to the bundle
instead of the experiment). Both are the same campaign on the batch fleet,
and their per-corner statistics are identical to every printed digit: the
seeded deck wrappers reproduce. 3 σ of `dc_err` is `8.1 aF` (`ss`) to
`42 aF` (`sf`) over the five corners; the mismatch-off controls collapse to
a spread of `0`.

**What it does not see:** without post-layout extraction the two branches
carry no routing capacitance and no clock skew, so `|ΔC_route,sys|` and the
non-overlap asymmetry are absent. The record is the `3σ_mismatch` term of
`ΔC_floor` only; the other terms need PEX (issue #3).

### `bus_leakage` / `bus_on_state` (PVT grids)

Both run the mandated matrix — `tt/ff/ss/fs/sf × −40/27/125 °C ×
2.97/3.30/3.63 V`, 45 points — through `klt sim` as one deck-list request
(`--wait-for-capacity 600`). Records: `20261208-025429-b9faf19`
(`bus_leakage`), `20261208-025607-b9faf19` (`bus_on_state`).

- Open-bus floor, all eight lines alike: `18 fA` (`ss`, `−40 °C`) to
  `43 pA` (`ff`, `125 °C`, pad at `V_DD`); `≤ 0.32 pA` with the pad at
  `0 V`; the guard net reads the solver's zero.
- On-state: the `W = L = 1 µm` switch is Ohmic only at the smallest probe —
  `10 … 23 kΩ` at `1 µA` (`10 … 23 mV`) — and drops `0.10 … 0.25 V` at
  `10 µA`, `1.4 … 2.3 V` at `100 µA` and `3.5 … 4.5 V` at `1 mA`. The sense
  switch's error stays under `75 µV` up to `100 µA`.

The probe currents are the bench's, not a spec bound; the bus current budget
is issue #3's to state.

### `clocking` (digital)

`clocking/run.py` compiles `verification/tb_rf_infra_clocking.sv` against
`gf180-ws-run3`'s `src/cbcm_drive.sv` and `src/freq_counter.sv` at the commit
`spec/0002-reuse.md` pins (`9da01f3`, `WS_RUN3_PIN` in `run.py`). Each file is
read with `git show <pin>:<file>` from a checkout of that repository holding
the commit (`$GF180_WS_RUN3_ROOT`, else `../gf180-ws-run3`; the RTL is never
copied here), never from the checkout's working tree, so a sibling `git pull`
changes neither what the bench runs nor whether its replay guard passes. A
checkout without the commit makes the bench exit 2 naming the pin, and the
replay test skips. The record pins the bytes it ran by SHA-256. Record:
`20261210-072618-c423abb`, which supersedes `20261209-234508-8394c2b`: that
one ran against a working tree at `484bf4f` and pinned RTL bytes the spec
does not. Self-test count equals the gate; every divider setting counts its
gate to within half a period from `eff_div = 2` (`6.25 MHz`) to `65535`
(band `186.1 … 190.7 Hz`, which contains the map's `190.7 Hz`); 0 overlaps
and 0 width or dead-time errors over 7406 judged phases. `eff_div` ends at
`65535`, not the map's `65536`: `DIV` is 16 bits (`190.738 Hz` vs
`190.735 Hz`; both round to `190.7 Hz`).

## Netlist fragments

Every `testbench/<experiment>.spice` is **generated** by
`sim/benches/rf_infra/render.py` from `layout/rf_infra/build/rf_infra.spice`
— the generator's schematic netlist, which `klt lvs` has matched against the
GDS — followed by the bench's own stimulus. The one rewrite is the marked
resistor: `klt lvs`'s `R… rm2 l= w=` card becomes the PDK subcircuit call
`X… rm2 r_length= r_width=` ngspice can elaborate. `render.py --check` exits
nonzero on a stale fragment and `verification/test_rf_infra_benches.py` runs
it, so a layout change cannot reach a bench fragment without re-rendering.

## Running

From `sim/`, with the host default (`KLT_SIM_BACKEND=batch` sends every
multi-point grid to the batch fleet):

```bash
python3 -m harness.cli list
python3 -m harness.cli run benches/rf_infra/bus_leakage            # 45 units -> fleet
python3 -m harness.cli run benches/rf_infra/cbcm_floor --supersedes <record-id>
python3 -m harness.cli run benches/rf_infra/bus_on_state --backend klt --point tt,27,3.3 --no-write
python3 -m harness.cli run benches/rf_infra/cbcm_floor --backend klt --point tt,27,3.3 \
    --mc-samples 1 --mc-controls 0 --no-write                      # one seeded unit, local
python3 ../sim/benches/rf_infra/clocking/run.py --check
```

A `--point` probe is one unit and runs on the local `ngspice` through
`klt sim`; a recorded run is never a probe. If a fleet job outlives
`--fleet-wait-s`, the reserved bundle keeps `fleet-pending.json` and
`run … --backend klt --attach` finishes it — from the same inputs: the
marker binds the job to the decks it shipped, so `--attach` refuses a
testbench or fragment that no longer recomposes them and leaves the bundle
pending. A testbench or fragment edit makes the latest record's manifest /
netlist SHA-256 stale; run the bench again with `--supersedes` rather than
editing a record.
