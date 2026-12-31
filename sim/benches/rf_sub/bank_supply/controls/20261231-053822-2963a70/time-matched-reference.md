# Time-matched reference for record 20261231-053822-2963a70

The [record](../../records/20261231-053822-2963a70.md) is kept unchanged. Its
`shift_dummy_a`, `shift_pair_a` and `pair_minus_dummy_a` are superseded: they
subtract the 60–80 ns parked mean, and the parked bus current keeps falling
after that window by more than the assumed 10 nA resolution.

Here the same bank, held code 189 and 420 ns control handoff run with the
oscillator never enabled. The bus is averaged over each solver run's own
switching windows, and that reference is subtracted from the recorded means.
tt, 27 °C, 3.30 V, local ngspice 47.

| Quantity (nA) | 5 ps, reltol 1e-5 | 2.5 ps, reltol 2e-6 |
|---|---:|---:|
| Parked drift, dummy window | −10.76 | −10.76 |
| Parked drift, B50 window | −24.71 | −24.74 |
| Dummy shift | +437.39 | +441.18 |
| B50 shift | +167.35 | +166.55 |
| B50 minus dummy | −270.04 | −274.63 |

Decks, logs and simulator reports: [`reference/`](reference/) and
[`reference-fine/`](reference-fine/). The divided count in the record still
fails.
