# 0003 — Die plan and cut order

Status: proposed

Cores are the requested `CORE_AREA` in the template slot files of `2AMLogic/gf180-ws-run3` (`librelane/slots/`), before grid snapping. All structure areas are **proposed** estimates ([footprints](structure-map.md#footprints-and-pad-count); standard frame 0.0896 mm²).

**Slot status.** The operator has said rf-char is prioritized for the shared Run 3 die (comments on #2, 2026-12-06; freeze 2026-12-13, GDS 2026-12-16) and that the die is floorplanned as regions once this list exists ([gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6)). rf-char therefore gets a **region** of the shared `1x1` die, not a whole slot, and the region size is not yet set; that PR's placeholder is 4.25 mm² (1748 × 2434 µm). The slot cores below are reference sizes; the table of cut levels maps any region area to a plan.

| Slot | Die (µm) | Core (µm) | Core area |
|---|---|---|---|
| Quarter `0p5x0p5` | 1936 × 2531 | 1052 × 1647 | 1.733 mm² |
| Half `0p5x1` | 1936 × 5122 | 1052 × 4238 | 4.458 mm² |
| Half `1x0p5` | 3932 × 2531 | 3048 × 1647 | 5.020 mm² |
| Full `1x1` | 3932 × 5122 | 3048 × 4238 | 12.917 mm² |

## Cut order, first cut first

A structure is cut together with its dummies, never apart. The rule for "fits" is a total (RF plus defect arrays) of at most 85% of the core, leaving room for routing, selector and margin; that threshold is chosen by this record, not derived. Area totals are cumulative, computed from the footprints in the [map](structure-map.md#footprints-and-pad-count).

| Cut | Action | Frames | Probe pads | RF mm² | Arrays mm² | Total mm² | % of 1x1 | % of 1x0p5 | % of 0p5x1 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Stretch rows already dropped (stacked-metal line, 5 sites); the uncut list | 106 | 636 | 14.49 | 2.34 | 16.83 | 130% | 335% | 378% |
| 2 | RF-SUB: keep only 50 and 500 µm | 99 | 594 | 13.70 | 2.34 | 16.04 | 124% | 319% | 360% |
| 3 | RF-TL: drop the 3 mm lines, keep 1 mm | 95 | 570 | 10.11 | 2.34 | 12.45 | 96% | 248% | 279% |
| 4 | Defect-array replication from 3 sites to 1 | 95 | 570 | 10.11 | 0.78 | 10.89 | 84% | 217% | 244% |
| 5 | RF-T both-side gate-contact points (8 DUTs) | 87 | 522 | 9.39 | 0.78 | 10.17 | 79% | 203% | 228% |
| 6 | RF-T `nfet_06v0` and `pfet_06v0` with their sets (12 DUTs, 6 dummies) | 69 | 414 | 7.78 | 0.78 | 8.56 | 66% | 171% | 192% |
| 7 | RF-V, RF-S, RF-R | 52 | 312 | 6.26 | 0.78 | 7.04 | 54% | 140% | 158% |
| 8 | RF-L down to the base inductor, RF-M down to one capacitor | 46 | 276 | 5.72 | 0.78 | 6.50 | 50% | 129% | 146% |
| 9 | RF-TL, both metals, with their sets | 36 | 216 | 3.84 | 0.78 | 4.62 | 36% | 92% | 104% |
| 10 | RF-SUB: keep only 50 µm | 31 | 186 | 2.80 | 0.78 | 3.58 | 28% | 71% | 80% |

The 130% in row 1 is the point: the uncut list does not fit a full slot, and the earlier estimate that it did (88%) used a flat 0.09 mm² for every frame, which undercounts RF-TL and RF-SUB.

## Plans

- **Full slot (12.917 mm²): cuts 1–4**, 10.89 mm² (84%), 95 frames, 570 probe pads. A thin margin that is **unverified until #3 measures real frame areas**. Cut 5 (79%) is the first to apply if more margin is needed. Cuts 1–4 lose no device class, but cut 3 loses the length-difference extraction on RF-TL (only open-short de-embedding of the 1 mm lines remains) and cut 4 reduces replication.
- **Half slot (either): cuts 1–10**, 3.58 mm² (71% of `1x0p5`, 80% of `0p5x1`), 31 frames, 186 probe pads. This plan keeps RF-T for `nfet_03v3` and `pfet_03v3` at one-side points, one inductor, one MIM capacitor, one RF-SUB spacing (baseline against isolation at 50 µm only) and the defect arrays at one site. It cannot answer the thick-oxide RF transistor, varactor, MOS-capacitor, resistor and transmission-line questions, nor how substrate coupling varies with spacing; the record of the delivered die says so. Cut 9 alone (92% and 104%) does not fit either half, so cut 10 is required.
- **Shared-die region, 4.25 mm² (placeholder):** 85% is 3.61 mm², so the half-slot plan, cuts 1–10 (3.58 mm²), just fits. The region size set in gf180-ws-run3#6 chooses the cut level: take the last cut whose total is at most 85% of the region area.
- **Quarter slot (1.733 mm²):** a cut level does not reach it (cut 10 is 207%). The quarter plan keeps (all **proposed**):
  - RF-T `nfet_03v3`, 3 W/L at the 8-finger count, gate contacted one side, plus its O/S/T set: 6 frames.
  - RF-L one inductor (base geometry) plus its set: 4 frames.
  - RF-M one MIM capacitor plus its set: 4 frames.
  - Defect arrays at one site: Metal1 and Metal3 combs and serpentines, plus one gate-oxide array, each at about 0.03 mm² (0.15 mm²).

  That is 14 frames (84 probe pads), 1.25 mm² of RF plus 0.15 mm² of arrays = 1.40 mm², 81% of the core.

Cuts 1–5 lose no device class. Cuts 6–10 remove questions: the half and quarter chips cannot answer the questions named above.
