# `rf_passives` — passive-family cell generators (`GF180MCU-D`)

Deterministic KLayout (`klayout.db`) generators for the resistor and capacitor
families of the ratified [structure map](../../spec/structure-map.md), on the
`layout/rf_char_mvp` drawing helpers (Pen, CBCM pseudo-inverter branch, phase
conditioner, density fill, MOSCAP array, option-B MIM and segmented MIM bank).
Every cell is written standalone, bordered and density-filled, so it passes `klt drc`
on its own.

| Cell | Content | On-die reference |
|---|---|---|
| `rf_cap` | `RF-M`: `cap_mim_2f0_m4m5_noshield` 10×10 and 25×25 µm; `RF-S`: `cap_nmos_03v3` and `cap_nmos_06v0`, each 10×10 and 25×25 µm gate area; the 250 pF `V_b` MIM bank (200 × 25×25 µm) | branches 2, 5, 8 (no DUT): one for the MIM pair, one per MOSCAP oxide |
| `rf_r` | `RF-R`: `npolyf_u 20×60`, `ppolyf_u 20×56`, `ppolyf_u_1k 35×35`, `nplus_u 6×95`, `pplus_u 8×43 µm`, each on its CBCM branch | branch 5 (no DUT); `short_a`/`short_b`, a 2 µm `rm2` Kelvin bus short reference |
| `rf_r_lvs` | the same cell with only `ppolyf_u` and `ppolyf_u_1k` | branch 2 (no DUT); the same short reference |

The `RF-TL` / `RF-SUB` cells are not built yet; see the `## Progress` list on
issue #11.

## How the RF-CAP cell reads

Each DUT hangs from the drain node of its own CBCM branch. MIM bottom plates
return to `VSS`; MOSCAP source/drain straps go to the swept-bias pin `vb`, which
carries the MIM bank to `VSS`. A MOSCAP of gate area `n×n µm` is `n` fingers of
`n × 1 µm` (`draw_moscap_array`).

The nine drain-to-DUT leads are length-matched. All landings sit on one line, so
the Metal2 run is identical, and each Metal3 channel carries a dead-end spur that
makes its length identical too. A reference branch also draws its DUT's landing
(the MIM top-plate tab, or the MOSCAP gate pad) with the DUT omitted.
`verify.py` measures the lead areas from the GDS and fails on any difference.
That equalizes drawn length, not coupling: neighbours differ from channel to
channel, so `ΔC_route` still needs post-layout extraction.

Two limits of this cell:

- The MOSCAPs are the non-isolated `cap_nmos` devices. `vb` biases their
  source/drain only; their p-substrate body stays at `VSS`. The bench models
  them as two-terminal `C(V_gate − V_b)`, and the structure map words the sweep
  as a bottom-plate/body bias.
- The drawn outline is larger than the structure map's proposed `RF-M` + `RF-S`
  area (0.04 + 0.20 mm²), mostly the bank's unit pitch; `build/manifest.json`
  records it as `outline_nm`.

## How the RF-R cell reads

Terminal `a` of resistor *k* is the drain node of CBCM branch *k*; terminal `b`
is its own pin (`r_<dut>_b`). The CBCM read shorts `a` to `b` through the bus
select switch (both resistor terminals at the CBCM node); the 4-terminal Kelvin
read opens that switch and routes `b` to a second force/sense line. `nplus_u`
sits in the p-substrate with a local `p+` tap tied to `VSS`; `pplus_u` sits in an
n-well whose tap is tied to `VDD`, so the `p+/n-well` junction stays reverse-biased
over the `0 → V_DD` swing. Each body is its `l × w` region under `RES_MK` with the
salicide block running 0.3 µm beyond it on the long sides (`SB.6`/`SB.9`) and the
conductor running on through the model's 1 µm `rt1`/`rt2` heads (`SB.7`/`SB.10`).

## Reproduce and verify

```sh
python3 layout/rf_passives/generate.py     # with the Python that carries klayout.db
python3 layout/rf_passives/verify.py
pytest -q verification/test_rf_passives_layout.py
```

Use the `klt` build CI installs
(`.github/actions/pytest-toolchain/action.yml`). A newer DRC deck can report
resistor-rule violations on `rf_r` that the pinned one does not.

`generate.py` writes `build/cells/*.gds`, the netlists and `build/manifest.json`
(committed: the netlists and manifest; the GDS is regenerated). `verify.py` writes
`build/verify.json`:

- `drc`: `klt drc --deck gf180mcu`, 0 violations on each standalone cell.
- `lead_match`: the matched Metal2/Metal3 lead areas of `rf_cap`.
- `klt_lvs_parameter_control`: a wrong MIM width in the `rf_cap` netlist is a
  mismatch (capacitor area and perimeter are compared on request only).
- `klt_lvs`: against the subckt-call netlist; `rf_cap`, `rf_r_lvs` and `rf_r`
  match outright, every device class to the last device. This supersedes the earlier
  recorded verdict, where `rf_r` was a mismatch caused only by `klt`'s `gf180mcu`
  extraction deck not declaring `npolyf_u`, `nplus_u` or `pplus_u`
  ([2AMLogic/klayout-tools#9403](https://github.com/2AMLogic/klayout-tools/issues/9403));
  that issue is fixed upstream, so the check is now the strict form.
- `native_lvs`: the foundry `gf180mcu.lvs` runset of the PDK (which declares all
  five) against the flat `M`/`R`/`C` netlist `build/*.lvs.spice`: match on every
  cell, and a shorted or cut CBCM lead (or `vb` shorted to `VSS` on `rf_cap`)
  turns it into a mismatch.

The two netlists are rendered from one element list, so the `klt` and the
foundry comparisons describe the same circuit.
