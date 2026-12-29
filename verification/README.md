# verification

cocotb testbenches. Recorded results are append-only evidence.

- `tb_rf_sel_reg.sv` — the `rf_sel_reg` SPI companion (Icarus)
- `test_rf_sel_reg_faults.py` — the `rf_sel_reg` negative controls: five faults injected one
  at a time into a copy of the RTL, each of which `tb_rf_sel_reg.sv` must fail on its own
  check (the committed RTL is only read)
- `tb_rf_infra_clocking.sv` — the shared `cbcm_drive` / `freq_counter` RTL against the
  `RF-INFRA` row; run and recorded by `sim/benches/rf_infra/clocking/run.py`
- `test_signoff.py` checks the [selector tier report](../signoff/README.md),
  RTL interface, synthesis inputs, routed GDS, DRC, LVS and supply evidence.
  Scratch copies exercise source and layout drift and an open on `spi_mosi`.
  These checks run without OpenROAD.
- `test_ci_toolchain.py` — the CI toolchain's KLayout package contract
  (`.github/actions/pytest-toolchain`): the pinned Ubuntu package is checked against
  its SHA-256 before `apt-get install` on the download and the saved-copy path, a
  saved copy installs with no download, and a copy that fails the pin is neither
  installed nor saved
- `test_def_arrays.py` — the `DEF-*` arrays: build determinism, DRC/LVS record, reference members, bench fragments and records
- `test_rf_t.py` — the RF-T cells against their record: geometry matrix, every cell's GDS
  hash, and `klt drc`/`lvs` on a probe cell per family. The LDMOS cells embed `klt gen`
  output, so these run only under the RF-T build `layout/toolchain.json` pins
  (`klt_evidence_pins.rf_t`), which a test holds equal to the commit CI installs.
- `test_rf_char_mvp.py`, `test_rf_infra_benches.py`, `test_harness.py`,
  `test_netlist.py` (the shared `layout/netlist.py` helpers) — pytest
  (`pytest -q` from the repo root)

CI splits the pytest suite in two (`.github/workflows/`): every pull request runs the
fast subset, `pytest -q -m "not slow"`, and the nightly run (also `workflow_dispatch`)
runs the full `pytest -q`. Tests that re-run a generator plus `klt drc`/`lvs` for minutes
carry the `slow` marker (`pytest.ini`). In CI a skipped test fails the job
(`PYTEST_FAIL_ON_SKIP=1`, `conftest.py`), so a runner without `klt`, the PDK or a
simulator cannot pass by skipping; `test_ci_gate.py` pins that contract. The KLayout
package the toolchain installs is checked against its SHA-256 before `apt-get install`
and reused from the cache once verified, so an unreachable `www.klayout.org` stops a
run only when no verified copy is saved; `test_ci_toolchain.py` pins that contract.
