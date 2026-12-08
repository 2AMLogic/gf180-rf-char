# layout

GDS and DRC/LVS reports, one deterministic generator per structure family, each
cell passing `klt drc` on its own and `klt lvs` where it has devices. `toolchain.json`
is the `klt` pin every runner checks first (`toolchain_pin.py`).

- [`rf_char_mvp/`](rf_char_mvp/README.md) — the `rf_char_block` MVP slice v1 macro
- [`rf_infra/`](rf_infra/README.md) — the `RF-INFRA` analog cells (issue #8)
