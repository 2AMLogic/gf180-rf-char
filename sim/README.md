# sim

Testbenches and PVT corner results (ngspice). `harness/` is the sim-harness-core
scaffold this repo extends in place (see [harness/README.md](harness/README.md)):
GF180MCU-D corner bundles, the `RfCharExtensions` evidence schema, and the
`klt sim` transport that sends every multi-point grid to the batch fleet.

`benches/<family>/` holds one directory per structure family, each with the
experiments that settle its readout; their `records/` are append-only evidence.
Started so far: [`benches/rf_infra/`](benches/rf_infra/README.md) (issue #8).
Also started: `benches/rf_t/` — the `RF-T` measurability benches run through `klt sim` (fleet for corner and Monte Carlo sweeps), with append-only evidence records (see [benches/rf_t/README.md](benches/rf_t/README.md)).
- `benches/rf_lc/`: the `RF-L` / `RF-V` LC-oscillator bench (`klt sim` requests, `run.py`, append-only evidence records; see [its README](benches/rf_lc/README.md)).
- `benches/def_arrays/`: the `DEF-*` defect-array benches (six experiments through `klt sim` on the batch fleet, `render.py` / `summarize.py`, append-only records; see [its README](benches/def_arrays/README.md)).
