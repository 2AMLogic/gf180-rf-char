# RF-TL readout benches

Both benches use the 3.3 V readout subcircuits from the [standalone RF-TL
layout](../../../layout/rf_passives/README.md). The Kelvin bench instantiates
the entire LVS-matched bank. The mode bench exercises the common head used
for every line and blank, with one known capacitor. The bank bench repeats it at
the far end of the supply rails.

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

## PVT results

Both grids ran on the batch fleet over tt/ff/ss/fs/sf, −40/27/125 °C and
2.97/3.30/3.63 V (45 points each) with the pinned PDK and ngspice 47.

| Grid | Record | Verdict |
|---|---|---|
| `kelvin` | [`20261230-065004-a28d8d5`](kelvin/records/20261230-065004-a28d8d5.md) | pass |
| `modes` | [`20261230-062312-6f02cac`](modes/records/20261230-062312-6f02cac.md) | pass |

For the eight Kelvin DUTs, the collected current is 99.9897–99.9927% of the
forced current. The four short references return 99.9916–99.9942%. Both ranges
include the load from the 1 GΩ numerical shunts. At TT, 27 °C, 3.30 V the
1 mm unshielded Metal5 line's current deficit rises from 0.0037 nA in the
unshunted deck to 8.26 nA in the passing deck. Length ratios are 1 within
10⁻⁶, and the 3 mm minus 1 mm increment spans 30.6–68.0 Ω/mm on Metal4 and
11.8–33.6 Ω/mm on Metal5.

Modes: the fixture reads 201.9–204.4 fF, `ring_pg_min_frac` is at least 0.982,
`ring_ng_max_frac` at most 0.0014, and both divide ratios are 31.99–32.02.
The ring-mode gate levels pass with the ideal rails of this bench. The bank
bench below, with resistive rails, has been run at the nominal point only.

Two earlier Kelvin records are `fail`
([`…062312`](kelvin/records/20261230-062312-6f02cac.md),
[`…064048`](kelvin/records/20261230-064048-8af7a67.md)) and are superseded. The
idle heads leave nodes with no DC path, so at some points ngspice fell through
to its transient-op fallback, and some of those solutions returned up to 2.5 %
more current than was forced. With `.option rshunt=1e9`, the passing grid
converges directly at 8 points, by gmin stepping at 27 and by source stepping
at 10. All 45 points avoid transient-op fallback. The first failed record
used no shunt and the second used 1 TΩ.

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
`ring_pg_min_frac` is small here and is not established over PVT with
resistive rails.

The reused dynamic divider has no static state, so each head switches the
divider's supply with a PMOS header that is off while `analog=1`. A released
ring draws leakage only, because its first receiver is gated by the ring enable.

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
The harness refuses a PDK other than the pinned one. On a host whose default
install differs, point `GF180_PDK_PATH` at the pinned `gf180mcuD` directory.
