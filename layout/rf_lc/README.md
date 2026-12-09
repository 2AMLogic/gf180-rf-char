# `layout/rf_lc/` -- `RF-L` spirals and `RF-V` varactors (GF180MCU-D)

Deterministic pure-KLayout (`klayout.db`) generators for the `RF-L` / `RF-V`
structure cells of ratified `spec/structure-map.md` (issue #10), following the
`layout/rf_char_mvp/` pattern: one standalone GDS per cell, a schematic-
equivalent SPICE reference, and a `verify.py` that runs `klt drc` / `klt lvs` /
`klt components` on every cell.

| Cell | What it is | Checks |
|---|---|---|
| `spiral_l1` .. `spiral_l6` | `Metal5` (`tm11k`) octagonal spiral from the geometry table in `spirals.py`: `L1` = 4.5 turns, `w = 15 um`, `s = 4 um`, `d_in = 100 um`; `L2`-`L6` = the row's `3.5 / 6.5` turns x `10 / 20 um`, `s = 2 um` (`L2`, `L3`, `L5`, `L6`) plus a fifth mid-point `L4` (5.0 turns, `w = 15 um`) that the row does **not** list (see *Divergences*). One mitered path for the whole winding plus a radial outer lead; a `Via4` array at the inner end lands on a `Metal4` underpass that leaves under the first side and exits radially under every turn at the mid-side angle; `Metal3` pins `inn` / `out`. | `klt drc`; `klt components`: one connected component across `Metal3`/`Via3`/`Metal4`/`Via4`/`Metal5` carrying both labels. No devices, so no LVS. |
| `varcap_nmos033_10f`, `varcap_nmos033_40f` | `cap_nmos_03v3_b` (n+ in n-well), 10 / 40 fingers of `1 um x 5 um` under `MOS_CAP_MK`; S/D and well tied on pin `b`, gate rail on pin `g`, p+ substrate tap on `vss`. | `klt drc`, `klt lvs` (match) + a `g`-`b` short fault control (must mismatch). |
| `varcap_pmos033_40f` | `cap_pmos_03v3_b` (p+ in p-substrate), 40 fingers. | same |
| `varcap_nmos060_40f` | `cap_nmos_06v0_b` (n+ in n-well under `Dualgate`), 40 fingers. | same |

Every spiral number in `build/cells/manifest.json` (`l_wheeler_nh`,
`r_dc_ohm`, `path_length_um`, `d_out`) is a **drawn-geometry estimate**:
modified-Wheeler for an octagon, and DC resistance from the drawn centreline
at the pinned `40 mOhm/sq` `Metal5` plus the `Metal4` underpass at
`90 mOhm/sq`. It is not a measured or field-solved value. `klt mom` cannot
extract a winding with 45-degree segments as drawn
([2AMLogic/klayout-tools#9434](https://github.com/2AMLogic/klayout-tools/issues/9434)),
so the bench (`sim/benches/rf_lc/`) uses these estimates and measures the
on-die two-frequency method's residual against them.

## Divergences from the ratified `RF-L` row

Reported, not resolved here; `spec/` is not edited by this PR. The decision-record
proposal for 1-3 is `spec/decision-records/DR-0002-rf-l-sweep-geometry-divergences.md`
(`Status: proposed`).

1. **`L4` geometry.** The row lists turns `3.5 / 6.5`, width `10 / 20 um`
   (a 2x2 gives four spirals, the row asks for five). `L4` is drawn at
   `5.0` turns / `15 um`, a value the row does not name.
2. **Inductance range.** The row quotes `L ~ 2.4-8.9 nH`; the drawn-geometry
   modified-Wheeler table is `2.311 / 2.367 / 4.872 / 8.115 / 9.305 nH`
   (`L2`/`L3`/`L4`/`L5`/`L6`): both ends fall outside the quoted range.
3. **`L1` `R_dc`.** The row quotes `~ 8.8 ohm`; `spirals.py` computes
   `11.218 ohm` (winding centreline plus the `Metal4` underpass).
4. **`d_out` is the outer *centreline* diameter** (`L1`: 286 um; the drawn metal
   edge is 301 um, `Spiral.d_out_edge`). The recorded sims use the centreline
   numbers, so the manifest `d_out` and the footprint/keepout figures are
   centreline-relative: add one metal width. The `inn` pin and `Metal4`
   underpass end are placed at `d_out/2 + 3 um` (146 um for `L1`), which lies
   *under* the outermost turn (apothem 135.5-150.5 um), not clear of it; this is
   DRC/connectivity-clean (different layers) but must be moved outward to
   `d_out_edge/2 + 3 um` before `rf_l_core` instantiates these cells. Moving it
   shifts `R_dc` slightly, so the sims are not re-run until that is done.

## On-die references

The spiral is the DUT; its references live in the oscillator core that reads
it (the switched `delta-C_ref` step and the DC `gm` replica,
`sim/benches/rf_lc/lc_osc_core.spice`). Each varactor's references are the
CBCM no-DUT branch (`rfv_cbcm.spice`) and the fixed-MIM `rf-l-base` tank.

## Not in this generator yet (tracked on #10)

The `rf_l_core` transistor/MIM core (cross-coupled pair, bias mirrors,
PMOS feed, switched `delta-C_ref` branches, tank MIM, `gm` replica) and the
`rf_l_base` / `rf_v` top-level assemblies with the prescaler. Their topology
and sizing are exercised at schematic level in `sim/benches/rf_lc/`; the
sizing the bench asks for (a larger core and a smaller `delta-C_ref` switch)
should be fixed before the core is drawn.

## Reproduction & verification

```bash
python3 layout/rf_lc/generate.py           # -> build/cells/*.gds, manifest.json, reference.spice
python3 layout/rf_lc/verify.py             # klt drc / lvs / components -> build/verification_report.json
pytest -q verification/test_rf_lc.py       # skips the klt checks when klt is not on PATH
```

`generate.py` and `verify.py` need the interpreter that carries
`klayout.db` (the one paired with `klt`, see `verification/test_rf_char_mvp.py::_klt_python`).
`spirals.py` and `sim/benches/rf_lc/run.py` are standard library only.
