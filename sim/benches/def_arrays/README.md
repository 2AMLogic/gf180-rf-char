# `sim/benches/def_arrays/` — the `DEF-*` defect-array bench

The bench path of the `DEF-*` rows of `spec/structure-map.md` (issue #12,
part of #3): *screening bias, selector leakage floor*. Each experiment settles
one question about one array family, names its on-die reference, and records
its result append-only under `<experiment>/records/`. Everything here is a
simulation of **measurability** (is a short, leak or open in one `3,750 µm²`
section distinguishable, at the guarded force/sense bus, from the on-die
reference?); no record claims silicon or PDK-model accuracy, and the harness
evidence schema (`sim/harness/evidence.py:RfCharExtensions`) has no value for
such a claim. The injected defect strengths are the bench's own, not a spec
bound and not a statement about real defects.

## Experiments

All six run the mandated 45-point matrix (`tt/ff/ss/fs/sf × −40/27/125 °C ×
2.97/3.30/3.63 V`) through `klt sim` on the batch fleet
(`--wait-for-capacity 600`). One record id per experiment:

| Experiment | Structure | Settles | On-die reference | Record |
|---|---|---|---|---|
| `def_mc/` | `DEF-MC` ×5 | Is a comb-to-comb short in one section above the selector floor? | member 16 (open stub); open-bus code | `20261208-143539-d5867bb` |
| `def_ms/` | `DEF-MS` ×5 | Is an open in one serpentine section distinguishable from a healthy section and from the Kelvin short? | member 16 (Kelvin short); open-bus code | `20261208-150511-d5867bb` |
| `def_go/` | `DEF-GO` ×2 | Is a gate-oxide leak in one MOSCAP section above the floor at the screening bias? | member 16 (open stub); open-bus code | `20261208-150022-d5867bb` |
| `def_mim/` | `DEF-MIM` | Is a dielectric leak in one MIM section above the floor at the screening bias? | member 16 (open stub); open-bus code | `20261208-150300-d5867bb` |
| `def_go_bias/` | `DEF-GO` | How does a defect-free section leak from `0` to `V_DD`, against the reference member (screening-bias derivation)? | member 16 swept over the same bias | `20261208-150627-d5867bb` |
| `def_mim_bias/` | `DEF-MIM` | Same, for the MIM section. | member 16 swept over the same bias | `20261208-151117-d5867bb` |

**Method.** A `Vcode` source is DC-swept over the member codes `0 … 17`
(`B`-source enables: code `k ≤ 16` closes the bank switch and member switch
`k` only; code `17` closes nothing, the open-bus code), so one sweep point is
one array reading and healthy / defect / reference / open-bus readings come
from the same deck. Each leakage array carries two injected defects, a
`100 GΩ` ("weak") and a `1 MΩ` ("hard") resistor from the section node to the
far plate / `vss`; each serpentine array one open (body replaced by `1 TΩ`).
The defects are added by `render.py` to the bench copy of the cell; the
layout netlist carries none.

## Per-array table (generated: `python3 sim/benches/def_arrays/summarize.py`)

Worst case over the 45 points. "Floor" is the larger of the reference-member
and healthy-section readings; "short detectable" is the largest short / leak
resistance `V_DD / R` still `3×` that floor. `D_95` is the map's Poisson
`−ln(0.05) / (A · N)` per `cm²` of drawn area at `N = 1` die (it falls as
`1/N`): pooling `N` dies divides it by `N`.

| Array | Drawn area | Sections | `D_95`, 1 die (/cm²) | Floor: ref member, open-bus (worst, A) | Readout |
|---|---:|---:|---:|---|---|
| `def_mc_m1` | 0.060 mm² | 16 | 4992.9 | 4.787e-11, 1.945e-11 | short detectable to 2.2e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.61× floor; 1 MΩ ≥ 6.4e+04× floor |
| `def_mc_m2` | 0.060 mm² | 16 | 4992.7 | 4.787e-11, 1.945e-11 | short detectable to 2.2e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.61× floor; 1 MΩ ≥ 6.4e+04× floor |
| `def_mc_m3` | 0.060 mm² | 16 | 4992.7 | 4.787e-11, 1.945e-11 | short detectable to 2.2e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.61× floor; 1 MΩ ≥ 6.4e+04× floor |
| `def_mc_m4` | 0.060 mm² | 16 | 4992.7 | 4.787e-11, 1.945e-11 | short detectable to 2.2e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.61× floor; 1 MΩ ≥ 6.4e+04× floor |
| `def_mc_m5` | 0.060 mm² | 16 | 4992.5 | 4.787e-11, 1.945e-11 | short detectable to 2.2e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.61× floor; 1 MΩ ≥ 6.4e+04× floor |
| `def_ms_m1` | 0.060 mm² | 16 | 4992.9 | force current open-bus ≤ 6.257e-12 | section 2199–4892 Ω; Kelvin short ≤ 1.8e-08 Ω; open reads ≥ 196304× healthy |
| `def_ms_m2` | 0.060 mm² | 16 | 4992.8 | force current open-bus ≤ 6.257e-12 | section 1490–3314 Ω; Kelvin short ≤ 1.1e-08 Ω; open reads ≥ 289717× healthy |
| `def_ms_m3` | 0.060 mm² | 16 | 4992.8 | force current open-bus ≤ 6.257e-12 | section 1490–3314 Ω; Kelvin short ≤ 1.1e-08 Ω; open reads ≥ 289717× healthy |
| `def_ms_m4` | 0.060 mm² | 16 | 4992.8 | force current open-bus ≤ 6.257e-12 | section 1490–3314 Ω; Kelvin short ≤ 1.1e-08 Ω; open reads ≥ 289717× healthy |
| `def_ms_m5` | 0.060 mm² | 16 | 4992.8 | force current open-bus ≤ 6.257e-12 | section 230–655 Ω; Kelvin short ≤ 7.1e-08 Ω; open reads ≥ 1465011× healthy |
| `def_go_03v3` | 0.060 mm² | 16 | 4992.9 | 5.545e-11, 1.948e-11 | short detectable to 2.0e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.54× floor; 1 MΩ ≥ 5.6e+04× floor |
| `def_go_06v0` | 0.060 mm² | 16 | 4992.9 | 5.545e-11, 1.948e-11 | short detectable to 2.0e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.54× floor; 1 MΩ ≥ 5.6e+04× floor |
| `def_mim` | 0.060 mm² | 16 | 4992.9 | 4.823e-11, 1.945e-11 | short detectable to 2.2e+10 Ω (margin 3× floor); 100 GΩ leak ≥ 1.60× floor; 1 MΩ ≥ 6.4e+04× floor |

## What the records say

- **Selector leakage floor** (reference member, open stub): `≤ 48 pA`
  (`ff`, `125 °C`, `3.63 V`) for the comb and MIM banks, `≤ 55 pA` for the
  MOSCAP banks, `≥ 0.2 pA` at `ss`, `−40 °C`; the open-bus code reads
  `≤ 19 pA`. This is the quantity the map's note says must be measured
  before an array leakage reading is valid (the same order as the
  `rf_infra` bank's `43 pA` open-bus ceiling). It is bounded below by the solver (`gmin = 1e-16`), so a reading under
  `~0.1 pA` is solver-limited.
- **Short / leak detection.** A `1 MΩ` short reads `≥ 5.6e4 ×` the floor at
  every point. A `100 GΩ` leak reads `1.5 … 1.7 ×` the floor at the three hot
  `ff` points and `≥ 4 ×` (3 × added) at 39 of the 45 points, so the limit
  stated above (`≈ 2 × 10¹⁰ Ω`) is the *worst-corner* limit; a die measured
  cold sees weaker defects.
- **`DEF-GO`**: a *healthy* MOSCAP section reads up to `3.5 ×` the open stub
  (model gate leakage), so a defect has to clear the healthy section, not the
  stub, and the arrays are screened against a *per-section distribution* on
  silicon rather than a single threshold.
- **Open detection (`DEF-MS`)**: an open section reads `≥ 2 × 10⁵ ×` the
  healthy sense voltage (the sense voltage saturates at the force source, the
  force current collapses to `~ 4 nA`); the Kelvin-short member reads
  `< 1 × 10⁻⁷ Ω`, so the residual the section reading carries is nil and the
  lead resistors do not enter it. Healthy sections span
  `1.5 … 4.9 kΩ` (`Metal1 … Metal4`) and `0.23 … 0.66 kΩ` (`Metal5`) over PVT.
  The open-bus force current (`≤ 6 pA`) is `gmin = 10⁻¹² S` limited
  (see the solver note) and is not a leakage measurement.
- **Screening bias.** `def_go_bias/` and `def_mim_bias/` sweep a defect-free
  section and the reference member from `0` to `V_DD`. Both curves are
  dominated by the selector (junction leakage of the `17` switch pairs at the
  ends of the sweep, `≲ 10 pA`); the section curve sits within a few × of
  the reference over the whole range. The **screening bias is `V_DD` of the
  point** — the largest the 3.3 V selector passes (above it the PMOS n-well
  forward-biases), and the one that maximizes a defect's added current — for
  all of `DEF-GO` `3v3`, `DEF-GO` `6v0` and `DEF-MIM`. **`DEF-GO` `6v0` is
  therefore bias-limited**: it is screened at `≤ 3.63 V`, below its `6.0 V`
  rating, and any result from it is reported as bias-limited, never as a
  thick-oxide measurement at its rated field (`spec/0001` R1 governs the
  same way for a bias-limited DUT). Reaching the rated field needs a
  separate high-voltage select path, which this PR does not add; that is a
  spec question for #3, not a relaxation made here.
- **Spec rows.** No row or bound of `spec/` is edited. The area re-estimate
  the map defers to #3 is in
  [`layout/def_arrays/README.md`](../../../layout/def_arrays/README.md).

## What it does not see

No post-layout parasitics: the comb-to-comb capacitance, the serpentine
distributed RC and the bus lines' leakage to the guard are absent (so an AC
or transient reading is out of scope; these are DC screens). A real defect's
resistance and its voltage dependence are unknown; `100 GΩ` / `1 MΩ` / open
are probes of the *readout*, and the density bounds come from the Poisson
count, not from these numbers. The PDK models are unverified at these
conditions; a `PASS` here means "above the simulated floor", never "silicon
will match".

## Solver options

`render.py` sets `abstol=1e-15`, `gmin=1e-16` for the leakage banks. The
serpentine decks fall into ngspice's gmin-stepping fallback below
`gmin = 1e-12` at the hot fast corners (the first fleet runs timed out at the
60 s unit budget); their readings are microamps, so `gmin = 1e-12`,
`abstol=1e-14` does not touch them but makes their open-bus current
`gmin`-limited. Two earlier fleet submissions of `def_ms` failed on that and
recorded nothing (their reserved, `INCOMPLETE` bundles were removed; no
record was edited or deleted).

## Netlist fragments

Every `<experiment>/testbench/` (`tb.json` and `<experiment>.spice`) is
**generated** by `render.py` from `layout/def_arrays/build/def_arrays.spice`
(the generator's schematic netlist, `klt lvs`-matched to the GDS) plus the
bench stimulus and injected defects. `render.py --check` and
`summarize.py --check` exit nonzero on a stale file, and
`verification/test_def_arrays.py` runs both.

## Running

From `sim/`:

```bash
python3 -m harness.cli run benches/def_arrays/def_mc --unit-timeout 60      # 45 units -> fleet
python3 -m harness.cli run benches/def_arrays/def_ms --backend klt --point tt,27,3.3 --no-write   # one local probe
python3 benches/def_arrays/summarize.py                                      # per-array table + summary.json
```

A testbench or fragment edit makes the latest record's manifest / netlist
SHA-256 stale; run the bench again with `--supersedes` rather than editing a
record.
