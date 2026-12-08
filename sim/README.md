# sim

Testbenches and PVT corner results (ngspice). `harness/` is the sim-harness-core
scaffold this repo extends in place (see [harness/README.md](harness/README.md)):
GF180MCU-D corner bundles, the `RfCharExtensions` evidence schema, and the
`klt sim` transport that sends every multi-point grid to the batch fleet.

`benches/<family>/` holds one directory per structure family, each with the
experiments that settle its readout; their `records/` are append-only evidence.
Started so far: [`benches/rf_infra/`](benches/rf_infra/README.md) (issue #8).
