# spec

Specification and decision records. Each record's `Status:` line states whether it is proposed or ratified (`RATIFIED on merge` takes effect when its ratifying PR merges after independent EE review, market review, and operator approval).

- [structure-map.md](structure-map.md) — the v1 on-die instrumented structure list (RF experiments with on-die references, defect arrays, pad needs, out-of-scope list)
- [0001-rf-structure-list.md](0001-rf-structure-list.md) — the decision and its ratifiable rows
- [0002-reuse.md](0002-reuse.md) — reuse from sibling designs and pinned GF180MCU-D process option
- [0003-die-plan.md](0003-die-plan.md) — shared Run 3 experiment rows (`experiments.csv`), reference slot cores, and cut order
- [0004-rf-cap-res-charge-averaged.md](0004-rf-cap-res-charge-averaged.md) — RF-M, RF-S and RF-R charge-averaged CBCM values from the issue #11 benches (`Status: RATIFIED`)
- [scripts/derive_spec_tables.py](scripts/derive_spec_tables.py) — reproducible Python derivation and `--check` verifier for the Poisson bounds, `0.1` vs `0.5 /cm²` discrimination table, analytical `RF-T` charge-averaged `C̄_gg` estimates, `0003` cut-order arithmetic, and the `0004` charge-averaged RF-M/RF-S/RF-R tables
