# `def_arrays` — `DEF-MC` / `DEF-MS` / `DEF-GO` / `DEF-MIM` defect arrays (`GF180MCU-D`)

Deterministic Python/KLayout (`klayout.db`) generator and physical
verification for the "Defect arrays" rows of
[`spec/structure-map.md`](../../spec/structure-map.md) (issue #12, part of
#3): 13 standalone arrays of 16 sections of `3,750 µm²` each, at the
DRC-minimum geometry of the map, each with its per-section selector and
Kelvin switch overhead and its matched on-die reference member. Everything
here checks that the arrays are *measurable* (see
[`sim/benches/def_arrays/`](../../sim/benches/def_arrays/README.md));
nothing claims silicon or PDK-model accuracy.

## Cells (`build/def_arrays.gds`, top `def_arrays`)

| Cells | Section | Geometry |
|---|---|---|
| `def_mc_m1 … m5` | Interdigitated comb, comb B on the common `vbias` net | `Metal1` `0.23/0.23 µm`, `Metal2`–`Metal4` `0.28/0.28 µm`, `Metal5` `0.44/0.46 µm` (the map's rules), `≈ 40 × 94 µm` window (`Metal1`: 204 fingers) |
| `def_ms_m1 … m5` | 4-terminal Kelvin serpentine (`fp`, `sp`, `sn`, `fn`) | the same widths / spaces, `Metal1`: 36 runs, body `≈ 8.3 mm` (`≈ 3.2 kΩ` typical) |
| `def_go_03v3`, `def_go_06v0` | `6 × 25` fingers of `25 × 1 µm` `cap_nmos_03v3` / `cap_nmos_06v0` (`DF.1c` minimum finger `≥ 1 µm`) | only the gates are switched; source / drain / well bars tie to `vss` |
| `def_mim` | `6` isolated `25 × 25 µm` option-B `cap_mim_2f0_m4m5_noshield` units | isolated per-section `Metal4` bottom plates, one common `vbias` top plate |

**Drawn area** is the *section window* (bounding box of the comb fingers or
serpentine runs, gate area of a MOSCAP section, plate area of a MIM section),
the footprint convention of the map's `RF-TL` rows: every section is
`3,750.0 … 3,750.3 µm²`, so `16 × 3,750 µm² = 0.060 mm²` per array and
`0.78 mm²` for the 13. The smaller metal area a short or an open is actually
sensitive to is reported per section in `build/manifest.json`
(`section_metal_area_um2`).

## Area re-estimate (the map defers this to #3)

`build/manifest.json` records, per array, the section footprints plus the
bank (`structure_area_mm2`), the selector / routing overhead
(`selector_overhead_mm2`) and the bounding box (`core_area_mm2`):

| Family | Drawn (map) | Section footprints | Selector / Kelvin overhead | Core bounding box |
|---|---:|---:|---:|---:|
| `DEF-MC` ×5 | `0.30 mm²` | `0.332 mm²` | `0.231 mm²` | `0.563 mm²` |
| `DEF-MS` ×5 | `0.30 mm²` | `0.418 mm²` | `0.147 mm²` | `0.566 mm²` |
| `DEF-GO` ×2 | `0.12 mm²` | `0.274 mm²` | `0.098 mm²` | `0.372 mm²` |
| `DEF-MIM` ×1 | `0.06 mm²` | `0.083 mm²` | `0.043 mm²` | `0.127 mm²` |
| Total, 13 arrays | `0.78 mm²` | `1.107 mm²` | `0.520 mm²` | **`1.627 mm²`** |

The map's `0.78 mm²` is the drawn area alone; with the `504` bus-isolate
switches (`w = l = 1 µm`, the `gf180-cryo-char` geometry) and the bank lines
the 13 arrays occupy `1.63 mm²` as drawn here (`2.1 ×`). The map's site
totals (`rf-def-cap` `0.18 mm²`, `rf-def-met` `0.60 mm²`) are *not* edited by
this PR; the re-estimate is evidence for the decision record that must revise
them. The bounding boxes are not packed: a die plan can interleave the
section windows with other structures.

## Selection and on-die references

One switch per bus line (the *bank* switch) conducts only together with one
of `17` member switch groups, so a path closes only at the intersection of
the bank enable and one member enable (`ben_n/ben_p`, `men_n_k/men_p_k`); the
switch is `layout/rf_infra`'s `_draw_tgate` (`bus_isolate`), reused, not
redrawn. Per array:

- member `16` of a leakage bank (`DEF-MC`, `DEF-GO`, `DEF-MIM`) is an **open
  attach stub** — the matched `DUT`-omitted path whose reading is the
  selector leakage floor every section reading is judged against;
- member `16` of a serpentine bank is the **Kelvin short**: the four attach
  stubs joined by a plain strap; its 4-terminal reading is the residual every
  section carries (the two `2 µm × 0.4 µm` `Metal2` lead resistors sit in the
  force legs, outside the sense taps);
- the open-bus code (every enable inactive) is the global floor.

## Verification (`build/verification.json`)

- **Deterministic**: two builds hash identically (GDS, SPICE, standalone cells).
- **`klt drc --deck gf180mcu`**: `clean`, 0 violations on each of the 13
  standalone cells with its own density fill and border.
- **`klt lvs --deck gf180mcu`**: `match` with `L` / `W` (resistors, MOSFETs)
  compared, against the generator's own netlist. Capacitor `A` / `P` are
  *secondary* parameters in KLayout's comparer and are not compared by
  `klt lvs` (reported as `device.geometry_not_compared`): the MOSCAP and MIM
  geometry is pinned by the generator, not by LVS.
- **Fault control**: dropping member 0's first switch card from the reference
  must turn `match` into `mismatch`, on every cell.

`verification/test_def_arrays.py` re-checks the committed build and record.

## Reproduction

```bash
PY="$(dirname "$(readlink -f "$(which klt)")")/python"
$PY layout/def_arrays/generate.py            # build/ (standalone cells under build/cells/, git-ignored)
$PY layout/def_arrays/verify.py              # DRC + LVS + fault controls, writes build/verification.json
$PY layout/def_arrays/verify.py --out DIR    # the same run elsewhere; build/ stays as committed
```

`verify.py` uses two workers (shared host), and `--skip-determinism` builds
once instead of twice (quick re-checks). Without `--out` it rewrites the
committed `build/verification.json`, so a re-check that is not a new record
goes to a scratch directory. `layout/toolchain.json` is the `klt` pin it
checks first; `layout/verify_common.py` holds the driver it shares with
`layout/rf_infra/verify.py`.
