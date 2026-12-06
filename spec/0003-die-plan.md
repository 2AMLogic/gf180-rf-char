# 0003 — Die plan and cut order

Status: proposed

Cores are the requested `CORE_AREA` in the template slot files of `2AMLogic/gf180-ws-run3` (`librelane/slots/`), before grid snapping. All structure areas are **proposed** estimates (frame about 0.09 mm², [map](structure-map.md)). The operator has said rf-char is prioritized for the shared Run 3 die and is floorplanned there as a region ([gf180-ws-run3#6](https://github.com/2AMLogic/gf180-ws-run3/pull/6)); no slot is otherwise secured.

| Slot | Die (µm) | Core (µm) | Core area |
|---|---|---|---|
| Quarter `0p5x0p5` | 1936 × 2531 | 1052 × 1647 | 1.733 mm² |
| Half `0p5x1` | 1936 × 5122 | 1052 × 4238 | 4.458 mm² |
| Half `1x0p5` | 3932 × 2531 | 3048 × 1647 | 5.020 mm² |
| Full `1x1` | 3932 × 5122 | 3048 × 4238 | 12.917 mm² |

## Full slot

All structures in the map: about 100 RF frames (about 9 mm²) and 2.34 mm² of defect arrays, about 11.4 mm² before routing, selector and margin, which is 88% of the core. That is a thin margin and is **unverified until #3 measures real frame areas**. If the estimate holds no further cuts apply; if it does not, use the cut order below.

## Half slot

About a third of the full RF set by frame area. Keep the full defect-array list at one site per array until the second site no longer fits. Apply cuts 1–5 below.

## Quarter slot

The quarter core cannot hold the full list. Frames dominate: a core of 1.733 mm² holds about 19 frames at 0.09 mm², with nothing left for arrays. The quarter plan keeps (all **proposed**):

- RF-T `nfet_03v3`, 3 W/L at the 8-finger count, gate contacted one side, plus its O/S/T set: 6 frames.
- RF-L one inductor (base geometry) plus its set: 4 frames.
- RF-M one MIM capacitor plus its set (1-port, about half frames): about 2 frame-equivalents.
- Defect arrays at one site: Metal1 and Metal3 combs and serpentines, plus one gate-oxide array, each at about 0.03 mm².

## Cut order, first cut first

A structure is cut together with its dummies, never apart.

1. Stretch rows already dropped (stacked-metal line, 5 sites).
2. RF-SUB: keep only 50 and 500 µm.
3. RF-TL: drop the 3 mm lines and keep 1 mm.
4. Defect-array replication from 3 sites to 1.
5. RF-T both-side gate contact, `nfet_06v0` and `pfet_06v0`, then `pfet_03v3`.
6. RF-V, RF-S, RF-R.
7. RF-L down to one inductor, RF-M down to one capacitor.
8. Defect arrays down to the quarter list above.

Cuts 1–3 lose no device class. Cuts 6–8 remove questions: a quarter chip cannot answer the varactor, MOS-capacitor and resistor questions, and the record of the delivered die says so.
