# DR-0002 — `RF-L` sweep geometry and drawn-estimate divergences from the ratified row

- **Status:** proposed
- **Date:** 2026-12-08
- **Issue / PR:** `2AMLogic/gf180-rf-char#10` / `2AMLogic/gf180-rf-char#20`

> **Process note (`CLAUDE.md`):** proposed only. This touches a spec row (`RF-L` in `spec/structure-map.md`), so ratification needs a dedicated PR with an EE review and a market review. `spec/structure-map.md` is **not** modified here.

## Context

`layout/rf_lc/spirals.py` draws the `RF-L` spirals. Against the ratified `RF-L` row:

1. **Fifth sweep spiral.** The row lists `L2`-`L6` as 5 spirals over turns `3.5 / 6.5`, width `10 / 20 µm`, space `2 µm` (a 2×2 = 4 combinations). `L4` is drawn at `5.0` turns, `15 µm`, `2 µm`: values the row does not list.
2. **Inductance range.** Row: `L ≈ 2.4–8.9 nH`. Drawn-geometry modified-Wheeler: `2.311 / 2.367 / 4.872 / 8.115 / 9.305 nH`.
3. **`L1` `R_dc`.** Row: `≈ 8.8 Ω`. Drawn: `11.218 Ω` (centreline plus the `Metal4` underpass).

All are drawn-geometry estimates, never measured or field-solved values.

## Proposal

Choose one for the `L4` geometry: (a) keep `5.0 t / 15 µm` and amend the row to list it; (b) replace `L4` with a combination the row lists (which duplicates one of `L2`, `L3`, `L5`, `L6`); or (c) cut to four sweep spirals. Amend the row's `L` range and `L1` `R_dc` quote to the drawn estimates, or keep the quotes and record the drawn numbers as the estimate. Until ratified, the PR reports all three as divergences and relaxes nothing.
