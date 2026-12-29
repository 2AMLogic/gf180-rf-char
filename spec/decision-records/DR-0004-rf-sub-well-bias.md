# DR-0004 — RF-SUB isolated victim pocket bias

- **Status:** proposed
- **Date:** 2026-12-29
- **Issue / PR:** [#11](https://github.com/2AMLogic/gf180-rf-char/issues/11) / [#102](https://github.com/2AMLogic/gf180-rf-char/pull/102)

The ratified RF-SUB row ties both the victim LVPWELL and its surrounding deep
n-well to local decoupled `V_DD`. In the as-built macro, the inner p+ pocket
tie is strapped to the outer p+ guard ring on the victim return. The deep
n-well has a separate `vdd_iso` tie. The supply bench models these connections
with assumed tie resistances of 50 Ω and 10 Ω respectively.
[Structure map](../structure-map.md) · [Macro layout](../../layout/rf_char_mvp/rf_tl_sub.py) · [Supply bench](../../sim/benches/rf_sub/README.md)

### Electrical consequence

In an ngspice 47 DC operating-point comparison using the pinned PDK at TT,
27 °C and 3.3 V, the only edit was the far end of `Rpw` in `victim_iso`.
Both runs used the 100 MHz separated-return, aggressor-off copy.

| Pocket tie | Detector gate (V) | Detector bus current (µA) |
|---|---:|---:|
| Victim return (`Rpw pw victim_return`) | 0.700 | 31.6 |
| Decoupled supply (`Rpw pw vwell`) | 2.471 | 1,690 |

Raising the pocket bias forward-biases the pocket-to-contact junction at the
assumed detector bias. That changes the operating point used to measure the
current shift.

### Proposed disposition

Amend the RF-SUB row in a dedicated ratification PR to specify the as-built
pocket return and the separately decoupled deep n-well. A row change requires
independent EE and market reviews and operator ratification. If the existing
row is retained, the victim design and its bench must demonstrate a usable
operating point with both wells on decoupled `V_DD`.

Until the discrepancy is resolved, isolated-victim supply shifts characterize
only the as-built topology. Qualification against the ratified row remains open.
