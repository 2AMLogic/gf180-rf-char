# `layout/rf_t/` — RF-T MOSFET structure generators (`GF180MCU-D`)

Deterministic KLayout generators for the ratified `RF-T` rows of
`spec/structure-map.md`: every `W_f x L x nf` geometry of the seven MOSFET
devices (84 DUTs), each with its matched on-die reference where the readout
needs one. Pure `klayout.db` drawing on the transistor primitives of
`layout/rf_char_mvp/`; DRC and LVS go through `klt`. Nothing here claims
silicon or PDK-model accuracy — the cells exist to be measured, and
`sim/benches/rf_t/` checks that they are measurable.

## Cells

| Cell | Pins | On-die reference |
|---|---|---|
| `rft_dut_<dev>_w<W>_l<L>_nf<N>` | `d g s b` (Metal3) | — (4-terminal DC Kelvin DUT) |
| `rft_cbcm_<dev>_w<W>_l<L>_nf<N>` | `fa sa fb sb phi1 phi2 vdd vss` | branch B: identical pseudo-inverter, Kelvin tap and test-node stub with the DUT omitted |
| `rft_ring_<dev>_w<W>_l<L>_nf<N>` | `en out_l out_r vdd vss` | `out_r`: identical 21-stage ring with the same K = 1 tap stub and the DUT gate omitted |

`<W>`, `<L>` are written `w5`/`w10`/`w25` and `l0p28`/`l0p7`/`l1`/`l2`/…;
`<dev>` is the PDK model name. 84 DUTs x 3 cells = 252 standalone cells.

| Family | Devices (`W_f um` x `L um` x `nf`) | Ring stages | DUTs |
|---|---|---|---|
| `rf-t-3v` | `nfet_03v3`, `pfet_03v3`: 5/10/20 x 0.28/1.0 x 8/32 | 3.3 V (`L = 0.54 um`) | 24 |
| `rf-t-6v` | `nfet_06v0`, `pfet_06v0`: 5/10/20 x Lmin/2.0 x 8/32 | 6.0 V `Dualgate` (`L = 0.70 um`) | 24 |
| `rf-t-10v` | `nfet_10v0_asym`, `pfet_10v0_asym`: 5/10/25 x 0.60/2.0 x 4/16 | 3.3 V, loaded by the DUT gate | 24 |
| `rf-t-nvt` | `nfet_06v0_nvt`: 5/10/20 x 1.8/4.0 x 4/16 | 3.3 V, loaded by the DUT gate | 12 |

### DUT primitive

- 3.3 V, 6.0 V and native DUTs are hand-drawn multi-finger devices: straps at
  `x = k*P` alternate S/D, each gate sits between two straps, and **the gate is
  contacted on one side only** (the map drops the both-side split). Every gate
  ends in a poly pad hosting a contact, all joined by one Metal1 gate bus.
  6.0 V devices carry `Dualgate`; the native device carries `NAT` (enclosing
  the whole gate, as `NAT.9`/`NAT.12` require) inside `Dualgate`.
- 10 V asymmetric DUTs are `nf / 2` instances of the PDK's own
  `nfet_10v0_asym` / `pfet_10v0_asym` PCell (`klt gen --pdk-pcell`, the
  sanctioned headless path). One PCell is a two-finger source-drain-source unit
  of finger width `W_f`, so the SPICE instance is the model's own
  `w = W_f*nf, nf = nf`. Gates, sources, drains and the body ring are strapped
  on Metal2 buses that cross the PCell's Metal1 guard-ring walls; the PMOS's
  outer P+ ring is the substrate tie.
- CBCM and ring cells bias the DUT as the map's window says: nFET
  `V_s = V_d = V_b = 0 V`, pFET `V_s = V_d = V_b = 3.3 V` (its own N+ well
  tie, routed to `vdd`). The nFET body tap is the same P+ substrate tap as the
  row's VSS tap and is grown up to it.

### Instrumentation

- **CBCM pair**: the MVP's 3.3 V pseudo-inverter branches with Kelvin
  force/sense taps (`rm2` leads) and the local VDD-powered phase conditioner
  for the shared active-high `phi1`/`phi2`. Both branches drop their test node
  through the same-width Metal2 stub to the same landing pad; only branch A
  lands a via onto the DUT gate bus. The irreducible DUT-vs-reference attach
  difference is therefore one Via1 plus the gate bus. Post-layout extraction
  puts that difference at 4.7 – 100 fF of CBCM branch capacitance and 19 – 469 ps
  of ring delay per cell (`sim/benches/rf_t/README.md`, "Post-layout
  extraction"): the map's `|ΔC_route,sys| ≤ 1 fF` target is missed on every
  CBCM cell, and a reference attach matched to the DUT branch's is an open
  design question (`spec/decision-records/DR-0003-rf-t-dc-kelvin-budget-and-areas.md`, Q3).
- **K = 1 ring pair**: two identical enable-gated 21-stage rings (NAND2 + 20
  inverters + 2-stage output buffer, `W_n = 2 um`, `W_p = 4 um`). Stage 11's
  input of each ring carries the same Metal2 stub to a landing pad; the loaded
  ring alone lands a via onto the DUT gate. `n10` is a port of the ring
  subcircuit so LVS sees the attach path.

## Committed deliverables (`build/`)

- `rf_t_{3v,6v,10v,nvt}.gds.gz` — family banks (every cell placed in three
  rows, deterministic GDS, zeroed timestamps). Uncompressed SHA-256 per bank is
  in `verification.json`.
- `rf_t_*.spice` — LVS reference netlists; `rf_t_*.json` — cell origins and pins.
- `verification.json` — the record below. `build/cells/` contains regenerable
  scratch (gitignored). Generation and verification each use a temporary PCell
  cache so a reused build directory picks up geometry from the running toolchain.

## Verification record (klt `0.10.1.dev1055`, first run `0.10.1.dev1039`, KLayout 0.30.14, `open_pdks f6eeac7`)

- Deterministic: two builds of every family bank hash identically.
- `klt drc --deck gf180mcu`: **252/252** standalone cells clean.
- `klt lvs --deck gf180mcu` (11K top metal, pins anchored, `L`/`W` compared,
  `combine_devices` for the LDMOS cells): **252/252** match with the expected
  net/device/pin counts per cell kind.
- Fault controls: a dropped DUT-gate via (CBCM and ring) and a swapped `d`/`g`
  pin (DUT) each report `mismatch`.
- Native `open_pdks` DRC (`all,-density,-cup`, `deep`): `rf_t_3v`, `rf_t_6v`
  and `rf_t_nvt` banks clean. `rf_t_10v` reports 2,520 markers, all of the
  PDK PCell's own making: the bare `nfet_10v0_asym` PCell carries 4
  (`DF.6_MV` 2, `PL.4_MV` 2) and the bare `pfet_10v0_asym` 13 (`DF.13_MV` 3,
  `DF.6_MV` 2, `MDN.17` 6, `PL.4_MV` 2), independent of `W_f`/`L`. Weighted by
  the 180 instances of each in the bank that predicts `DF.6_MV` 720,
  `PL.4_MV` 720, `DF.13_MV` 540, `MDN.17` 1,080; the bank measures exactly
  the first three and 540 `MDN.17` (the guard-ring *guideline* rule, which the
  abutting rings satisfy more often). `verify.py` asserts that attribution on
  every run and fails on any category the PCells do not produce.

The record's `toolchain.pinned_commit` shows the historical default from
`layout/toolchain.json`. Its `toolchain.klt_version` identifies the build used
to generate the record (issue #85). The 10 V cells embed what
`klt gen --pdk-pcell` renders. The RF-T install spec
(`klt_evidence_pins.rf_t.klt_install`) selects build `72edc8f`, which CI also
installs. `verification/test_rf_t.py` compares all 252 standalone cell hashes
with the record. The four family bank hashes were verified separately under
the same build.

## Drawn areas (cell bounding boxes, before floorplanning)

`python3 layout/rf_t/areas.py` re-derives these from the SHA-checked GDS banks into
`build/areas.json` (one bounding box per cell, sums per family).

| Family | DUT cells | CBCM cells | ring cells | total | map (proposed) |
|---|---:|---:|---:|---:|---:|
| `rf-t-3v` | 0.020 mm² | 0.070 mm² | 0.198 mm² | 0.287 mm² | 0.24 mm² |
| `rf-t-6v` | 0.023 mm² | 0.075 mm² | 0.209 mm² | 0.307 mm² | 0.28 mm² |
| `rf-t-10v` | 0.037 mm² | 0.100 mm² | 0.246 mm² | 0.383 mm² | 0.28 mm² |
| `rf-t-nvt` | 0.008 mm² | 0.032 mm² | 0.096 mm² | 0.136 mm² | 0.14 mm² |

The map replaces its proposed areas with post-layout outlines; `rf-t-10v` is
0.10 mm² over its proposal because each LDMOS PCell brings its own guard rings.
Replacing the ratified areas by these outlines needs an EE ruling
(`spec/decision-records/DR-0003-rf-t-dc-kelvin-budget-and-areas.md`, Q2); the outlines are catalog sums of
standalone cells, not the integrated macro.

## Integration notes (not decided here)

- Each geometry is generated as three cells, so a bank holds three transistor
  copies per DUT. The map counts 84 RF-T DUTs; whether the CBCM branch and the
  loaded ring share one DUT (which needs the ring's supply switched off while
  the CBCM drives the common gate node) or use counted copies is a die-plan /
  `RF-INFRA` decision.
- Pin multiplexing onto the shared guarded bus and the frequency counter
  (`RF-INFRA`, #8) is not part of these cells; the banks are catalog placements
  with 12 um spacing, not floorplanned macros.

## Reproduction

`verify.py` and `verification/test_rf_t.py` require a clean build at the RF-T
install revision. A throwaway environment supplies both the pinned `klt` and
its Python with `klayout.db`.

```sh
RF_T_KLT="$(jq -r .klt_evidence_pins.rf_t.klt_install layout/toolchain.json)"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python "$RF_T_KLT" klayout==0.30.14 pytest
export PATH="$PWD/.venv/bin:$PATH"
python layout/rf_t/generate.py     # banks + standalone cells into layout/.scratch/rf_t/
python layout/rf_t/verify.py       # writes layout/.scratch/rf_t/verification.json
python -m pytest verification/test_rf_t.py
```

`verify.py` needs `klt` (`drc`, `lvs`, `gen`), and `klayout` plus a
`gf180mcuD` install (`~/.ciel/gf180mcuD` or `$GF180MCUD_PDK`) for the native
deck. It takes about eight minutes on two workers.

The original `build/` archives stay in Git. The verifier now gzips only
banks at or below 5,000,000 raw bytes. See [layout revisions](../README.md#layout-revisions)
to record or replay a new bank set.
