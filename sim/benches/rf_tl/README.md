# RF-TL readout benches

Both benches use the 3.3 V readout subcircuits from the [standalone RF-TL
layout](../../../layout/rf_passives/README.md). The Kelvin bench instantiates
the entire LVS-matched bank. The mode bench exercises the common head used
for every line and blank, with one known capacitor. The bank bench repeats it at
the far end of the supply rails.

## Four-terminal resistance

`kelvin` drives 100 µA into each near force port and holds the far force port
at mid-supply. It measures the unloaded sense voltage difference and the
current collected at the far end. All ring drivers are disabled and their
CBCM branches deselected, with the charge clock held high. A regression test
ties the ring footer on and requires this leakage fault to fail the return-current
limit.

Nominal schematic results at TT, 27 °C, 3.3 V using ngspice 47 are below.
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

Each physical line still needs a finite-pitch capacitance extraction against
an isolated line, a CBCM length differential and a loaded/reference transient
using that geometry. The half-period difference measures the switching delay
of the line driver and its receiver, including downstream slew. Separating
intrinsic distributed line delay from that measurement requires independent
information. The extracted attach residual and Monte Carlo mismatch are also
pending. The row marks measurements below ten times
`|Δt_attach,sys| + 3σ_ring` unresolved. All eight geometry-specific delays
await that classification.

## Far head through the bank supply rails

`bank` instantiates the whole bank and drives only its published pins. Both
supply rails carry PDK `rm3` segments between consecutive heads over the full
placement pitch; head internals keep ideal rails. It selects the farthest line
head (`m4_s_3mm`, with the 200 fF fixture) and its adjacent blank together and
leaves the other ten idle. CBCM integrates two cycles. The limits are those of
`modes`. It is a `slow` test.

**The bank does not yet meet those limits**, so the test is a strict `xfail`.
At TT, 27 °C, 3.3 V with 0.8 µm rails:

| Measure | Result | Limit |
|---|---:|---:|
| `control_ff` | 186.4 fF | 190–210 fF |
| `discharged_frac` | 0.155 | ≤ 0.05 |
| `ring_pg_min_frac` | 0.805 | ≥ 0.95 |
| `ring_ng_max_frac` | 0.199 | ≤ 0.05 |

Loaded and blank rings slow to 251 and 389 MHz. The rails need less
resistance (`RAIL_W` in `rf_tl.py`) before the far head is readable.

Idle heads are not fully quiet. A released ring draws leakage only, because its
first receiver is gated by the ring enable. The reused dynamic divider has no
static state: a DC operating point leaves internal nodes near mid-supply and
conducting (the `kelvin` operating point draws about 18 mA from VDD across the
twelve heads). The `bank` transient starts from a supply ramp and lasts under
1 µs, so it does not bound the rail current after those nodes drift. That idle
state needs a divider or supply-gating decision before the rails are qualified.

## Reproduce

Run from the repository root with the pinned layout and simulation toolchains.

```sh
python3 layout/rf_passives/generate.py
python3 sim/benches/rf_tl/render.py
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/kelvin --backend local --point tt,27,3.3 --no-write --num-threads 1
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/modes --backend local --point tt,27,3.3 --no-write --num-threads 1
pytest -q verification/test_rf_tl_bench.py -k bank
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/kelvin --backend klt --unit-timeout 45
PYTHONPATH=sim python3 -m harness.cli run sim/benches/rf_tl/modes --backend klt --unit-timeout 75
```

The harness sends the 45 PVT points per bench to `klt sim` with a 600-second
capacity wait. It freezes the generated SPICE fragments from LVS, validates
worker provenance and applies the manifest limits when recording each grid.

The `bank` bench is a nominal-point check.
Both 45-point requests were composed from commit `514c7c6` and submitted to
the batch interface with that capacity wait. The AWS CLI reported that this
worker lacked the configured `batch-runner-submit` profile during the S3
input upload. Neither request reached a worker. The tables above report local
single-point checks. Fleet PVT records for both benches remain pending.
