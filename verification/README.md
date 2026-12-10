# verification

cocotb testbenches. Recorded results are append-only evidence.

- `tb_rf_sel_reg.sv` — the `rf_sel_reg` SPI companion (Icarus)
- `tb_rf_infra_clocking.sv` — the shared `cbcm_drive` / `freq_counter` RTL against the
  `RF-INFRA` row; run and recorded by `sim/benches/rf_infra/clocking/run.py`
- `test_def_arrays.py` — the `DEF-*` arrays: build determinism, DRC/LVS record, reference members, bench fragments and records
- `test_rf_char_mvp.py`, `test_rf_infra_benches.py`, `test_harness.py`,
  `test_netlist.py` (the shared `layout/netlist.py` helpers) — pytest
  (`pytest -q` from the repo root)
