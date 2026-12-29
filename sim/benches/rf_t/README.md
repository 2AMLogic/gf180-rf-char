# `sim/benches/rf_t/` — RF-T measurability benches

Schematic benches for the `layout/rf_t/` structure cells, swept through `klt
sim` over every `W_f x L x nf` geometry of the seven `RF-T` MOSFETs. They check
that each on-die readout is **measurable** (CBCM current above the branch floor,
DC Kelvin bias inside a stated budget, `K = 1` ring delay resolvable). Nothing
here is evidence that silicon or the PDK models match simulation.

## Benches (`bench.py`)

| Bench | Netlist (one per device) | Reports |
|---|---|---|
| `gm` | `netlists/gm_<model>.spice` — 4-terminal DUT, `analysis_steps` at `V_gs` 3.3/2.5/1.8/1.2 V × `V_ds` 3.3/0.1 V, rail-referenced for pFETs | `I_D`, intrinsic `gm`, extrinsic `gm` (25 mV finite difference), `g_ds`, `C_gg,sat` |
| `cbcm` | `netlists/cbcm_<model>.spice` — the layout cell's DUT branch + matched no-DUT branch, 3.3 V pseudo-inverter drivers, active-high non-overlapping `phi1`/`phi2` at the pinned 6.25 MHz | `C̄_gg = (I_DUT − I_REF) / (V_sense · f)`, DUT-node swing, branch `V_DD` |
| `cbcm_blank` | both branches without a DUT (the `RF-INFRA` blank-vs-blank pair on this driver) | mismatch floor of the pair |
| `ring` | `netlists/ring_<model>.spice` — loaded + DUT-omitted reference 21-stage ring, `n10` (stage 11's input) a port | `f_loaded`, `f_ref`, `Δt_d`, stage 10's own extra delay `Δt_stage`, downstream-stage slew term `δt_slew`, residual |

Geometry is a `corners.params` axis (`wf`, `l`, `m`) so one request sweeps the
twelve geometries of a device; the ring uses `analysis_overrides` to give each
geometry its own transient window. Process corners are `.lib` bundles
(`typical`, `ss`, `ff`, `fs`, `sf` — gf180mcu names its nominal section
`typical`; the 10 V devices add `smbb000149.ngspice`, the CBCM adds `res_*` for
the `rm2` Kelvin leads).

### How a DUT is instantiated

The PDK's binned models stop at a total width of **100 µm** (`nfet_03v3.0..15`,
`nfet_06v0`, `nfet_06v0_nvt`: `wmax = 100.01 µm`; the LDMOS core bin is 4–50 µm
per finger), and `nf` does not multiply the model width (checked: `w=20u nf=32`
draws the current of one 20 µm finger). A DUT is therefore `m` parallel model
instances of one finger unit: `w = W_f, nf = 1, m = nf` for the standard
devices and `w = 2·W_f, nf = 2, m = nf/2` for the two-finger LDMOS PCell. With
that form the 640 µm `nfet_03v3` DUT at `V_gs = V_ds = 3.3 V` draws 325.7 mA,
matching the EE reviewer's operating point quoted in the structure map.

The layout LVS reference keeps the MVP's `Rkelvin fa sa rm2 l= w=` spelling that
`klt lvs` reads; ngspice needs `Xkelvin fa sa rm2 r_length= r_width=`, which is
what the bench netlists use.

## Campaign (`run.py`)

```sh
python3 sim/benches/rf_t/run.py render          # netlists/ + requests/ (36 requests)
python3 sim/benches/rf_t/run.py dry-run          # klt sim --dry-run on every request
python3 sim/benches/rf_t/run.py submit           # fleet: --batch-set, --wait-for-capacity 600
python3 sim/benches/rf_t/run.py local-nominal    # single-corner run on this host, 2 workers
python3 sim/benches/rf_t/run.py reduce           # reports -> evidence/summary.json + records
python3 sim/benches/rf_t/pex.py run              # klt pex on every CBCM and ring cell
python3 sim/benches/rf_t/pex.py reduce           # envelopes -> evidence/pex/summary.json
```

`submit` is the only path for multi-corner and Monte Carlo runs (five process
corners × −40/27/125 °C for the `cbcm_*` and `gm_*` requests; `ring_nominal_*`
is 12 units, typical/27 °C only; `sw_stat_mismatch` Monte Carlo, n = 64, for the
blank pair, the smallest and largest `W_total` of each device on the CBCM bench
and the smallest on the ring bench). It puts the Monte Carlo members first and
takes `--requests cbcm_mc,ring_mc` to re-run a subset. `local-nominal` runs one
process corner at one temperature and nothing else.

**The Monte Carlo must declare `mismatch_scale: 1`.** gf180mcu gates per-instance
mismatch on `sw_stat_mismatch`, which `design.ngspice` sets to `0`, and a
`.lib` section cannot turn it on; `mismatch_scale: 1` makes `klt sim` write
`.param sw_stat_mismatch=1` after the netlist include. Without it every sample
is the nominal run, `sigma` is `0` on every row and the report still says
`family_mismatch: mosfet active: true` (klayout-tools#9441). `reduce` treats a
Monte Carlo request whose every row has `sigma = 0` as not run, so a dead
sampler cannot become a zero floor.

## Post-layout extraction (`pex.py`)

Every CBCM cell and every ring cell of `layout/rf_t/` is extracted from the
committed family bank (SHA-256 checked against `layout/rf_t/build/verification.json`)
and its schematic bench is re-run on three legs through `klt pex`:

| Leg | Netlist |
|---|---|
| schematic | the `bench.py` topology wrapped as the cell's `.subckt`, fixed geometry |
| device-only | the layout's own devices (drawn fingers, AS/AD/PS/PD), no parasitics |
| extracted | the layout's devices plus the lumped-RC parasitic network |

The floor terms of the map are what the interconnect adds to the DUT-vs-reference
difference, so they are `extracted − device-only`:
`dC_route,sys = c_bar(extracted) − c_bar(device-only)` and
`dt_attach,sys = dt_d(extracted) − dt_d(device-only)`. The device-representation
term (`device-only − schematic`) is recorded beside them, so what the drawn
devices change can be told from what the wires change. Each leg is one
`typical` / 27 °C corner, which `klt sim` runs locally. Modelling choices,
stated in every record: hard substrate tie (`--substrate-tie-ohms 0`, since the
cells tap the substrate everywhere; the default 1e12 Ω tie leaves it floating in
transient and moves `c_bar` by several %), vertical-overlap coupling only
(lateral sidewall coupling on the unlabeled internal test nodes is not in the
extraction model), and a 1.8× transient window for the ring bench because the
extracted ring oscillates about 35 % slower than its schematic.

`evidence/pex/summary.json` carries one row per cell (the three legs of `c_bar`
or `dt_d`, the two floor terms, the ground-and-coupling capacitance of both test
nodes straight from the extracted netlist, and the flags below); `run.py reduce`
folds them into each family record's "Qualification floors" table and archives
every envelope and extracted netlist in the record's bundle.

### What the extraction shows (klt `0.10.1.dev1136`, 168 / 168 cells pass)

| Family | `dC_route,sys` per CBCM cell | `dt_attach,sys` per ring cell | device-representation term |
|---|---:|---:|---|
| `rf-t-3v` | 4.7 – 26.1 fF | 18.9 – 217 ps | `C̄_gg` −1.1 – −1.4 fF, `Δt_d` +3 – +615 ps |
| `rf-t-6v` | 5.3 – 40.8 fF | 34.1 – 469 ps | `C̄_gg` −1.3 – −1.4 fF, `Δt_d` +9 – +1127 ps |
| `rf-t-10v` | 7.3 – 100 fF | 29 – 161 ps | `C̄_gg` +180 – +1287 fF, `Δt_d` +572 – +2019 ps |
| `rf-t-nvt` | 4.8 – 36.7 fF | 19.2 – 228.2 ps | not published (DUT model, below) |

- **The map's proposed target `|ΔC_route,sys| ≤ 1 fF` is missed on all 84 CBCM
  cells.** The term is the attach difference the cells draw: the DUT branch adds
  one `Via1`, the `Metal1` gate bus and the poly gate pads over the reference
  branch's bare `Metal2` stub, so it scales with `nf` and `L` (4.7 fF at
  `nf = 8` and 18.5 fF at `nf = 32` for `rf-t-3v`). The simulated term tracks the
  extracted netlist's own capacitance cards to within 0.3 fF on the 3.3 V and
  6 V cells, to within 1 fF on the `rf-t-10v` cells and to within 0.2 fF on the
  native cells except the largest (`nf = 16`, `L = 4 µm`, 4.4 fF), whose
  extracted legs carry the default-flavour DUT model.
- The `rf-t-10v` device-representation term is large because `nfet_10v0_asym` /
  `pfet_10v0_asym` carry per-instance fixed gate capacitors: the layout extracts
  as `nf` single-finger instances while the bench instantiates `nf / 2`
  two-finger units, and the layout's devices carry 1.49 – 3.10× the bench's gate
  charge over the 14 `rf-t-10v` CBCM cells whose schematic `C̄_gg` the records publish (20 of 24 cells have a device-only leg; the four `pfet_10v0_asym` `5×2×16`, `10×0.6×16`, `10×2×16`, `25×0.6×16` cells do not converge, and the upper end is not stated for cells whose schematic `C̄_gg` is withheld); 1.42 – 5.69× in ring `Δt_d` over all 24 ring cells. Which instantiation represents the drawn PCell group is an open model
  question (`spec/decision-records/DR-0003-rf-t-dc-kelvin-budget-and-areas.md`, Q4); the `rf-t-10v` `C̄_gg` and
  `fT,qs` rows are representation-dependent.
- **Recorded negative results (operator ruling 2026-12-09; `DR-0003` "Recorded result").**
  (1) The DC Kelvin force path resolves `gm,sat` only at `≲ 0.1 mA`-class
  currents, so no Q1 budget (`10 / 40 / 330 mA`) is reachable; on the
  DUT-intrinsic bench `I_D` is in budget at `V_gs = V_ds = 3.3 V` for 35 of 84
  DUTs at nominal and 22 of 84 at every corner; `fT,qs` is published for 29 of
  the 35 at nominal (five `rf-t-10v` DUTs and `pfet_06v0` `5 × 0.55 × 8` have a sub-floor `C̄_gg`) and no
  per-corner `fT,qs` is formed. (2) `|ΔC_route,sys|` is `4.68 – 100.19 fF` on 84 of 84
  CBCM cells against the `1 fF` target: the DUT branch draws a `Via1`, `Metal1`
  gate bus and poly pads the reference stub lacks. Both are characterizations of
  the drawn structures, not capability claims; redesigns are separate issues.
- The `rf-t-3v` / `rf-t-6v` post-layout ring delay delta (`+3.2 – 1127.4 ps`) is
  load-proportional and not a gate-capacitance effect; the extracted DUT cards
  carry layout `AS/AD/PS/PD` that the schematic card lacks (candidate cause, not
  isolated; `DR-0003` Q4).
- **Every qualification row is provisional.** The floors are at `typical / 27 °C` only and
  most geometries borrow another geometry's `σ`; cornered, per-geometry mismatch floors need
  a new fleet campaign, which has not been run.
- CBCM verdicts exclude the `I_leak,err / (V_DD · f)` floor term (`0.0485 fF` per
  nA at `3.3 V`, `6.25 MHz`); read a `yes` as qualified before that term.
- For `rf-t-nvt` the extraction binds the drawn native device to the default
  flavour (`nfet_03v3`, klayout-tools#9443). `klt pex` reports it as a
  `model_set` mismatch; the interconnect terms are read with that caveat, and no
  post-layout delay or representation term is published.
- Four `rf-t-10v` pFET CBCM cells (`W_f x L` = 5x2, 10x0.6, 10x2 and 25x0.6 µm, `nf = 16`) have a device-only
  leg that does not converge (ngspice `timestep too small`, with `method=gear` as
  well); their `dC_route,sys` is the extracted netlist's ground-and-coupling
  capacitance difference and the row says so (`d_c_route_source`).

## Evidence (`evidence/`)

Append-only, one record per structure family, ids and bundle reservation from
`sim/harness/report.py` (`<YYYYMMDD>-<HHMMSS>-<sha>`, `corners/<id>/`,
`INCOMPLETE` until written); the extension block is `harness.evidence.BaseExtensions`
(`record_kind: characterization`). `records/<id>.json` carries the per-geometry
table, the Monte Carlo statistics and the per-geometry floor rows,
`corners/<id>/reports/` the gzipped `klt sim` reports, `corners/<id>/` the
gzipped `klt pex` envelopes and extracted netlists, `summary.json` every
reduced row.

### What is recorded — five corners × three temperatures, Monte Carlo floors, post-layout floors

The current set is `20261229-{210450,210454,210501,210510}-27cbb91` (minted at `27cbb91`, a clean
tree; git provenance is read once per reduce, so no record is stamped `(dirty)`; the id's sha is `HEAD` at mint
time, not the merge commit). 2,604 corner rows, no errored row; the ids are minted at record time
and the earlier sets stay as evidence.

| Family | `C̄_gg` (fF), nominal | `C̄_gg` (fF), all corners | `Δt_d` (ps) | CBCM-qualified | ring-qualified |
|---|---:|---:|---:|---:|---:|
| `rf-t-3v` | 58 – 2529 | 55.7 – 2686 | 410 – 2942 | 24 of 24 | 22 of 24 |
| `rf-t-6v` | 71 – 2557 | 70.2 – 2731 | 666 – 4112 | 23 of 24 | 21 of 24 |
| `rf-t-10v` | 86 – 1510 | 73.9 – 1590 | 301 – 2501 | 15 of 24 | 24 of 24 |
| `rf-t-nvt` | 90 – 2790 | 83.8 – 2838 | 315 – 2936 | 12 of 12 | 12 of 12 |

Findings the records state:

- Every DUT's CBCM branch draws `ΔI = C̄_gg · V_DD · f` between 1.15 µA and
  58.5 µA at 6.25 MHz over all corners, against a reference branch of 0.08 µA.
  `C̄_gg` moves 2 – 28 % over the corner grid (most at the shortest `L`); its
  smallest value anywhere is 55.7 fF (`nfet_03v3`, `5 × 0.28 × 8`, `ff / −40 °C`).
- **Mismatch floors are small and the attach term is not.** Monte Carlo
  (`sw_stat_mismatch`, n = 64, mismatch on): the blank pair's `c_bar` 3σ is
  0.034 fF; the DUT pair's is 0.033 – 2.03 fF (it carries the DUT's own
  gate-capacitance mismatch as well as the driver offset); the ring's `Δt_d` 3σ
  is 6.5 – 12 ps. One Monte Carlo sample of `ring_mc_pfet_10v0_asym` did not
  converge (`timestep_too_small`), so that request reports n = 63.
- `ΔC_floor = |ΔC_route,sys| + 3σ_mismatch` (3σ at the Monte Carlo member nearest
  in gate area) runs 4.81 – 100.24 fF and `Δt_floor = |Δt_attach,sys| + 3σ_ring`
  25 – 480 ps. With the map's `10×` rule, 74 of 84 DUTs are CBCM-qualified (`pfet_06v0`
  `5 × 0.55 × 8` fails on the swing-bias bound below, and nine
  `rf-t-10v` geometries are unresolved and their `C̄_gg` is published as
  `unresolved`: eight of the twelve `nf = 16` geometries plus `nfet_10v0_asym`
  `25 × 0.6 × 4`; the records cannot show they are inside the sub-`~50–80 fF`
  class `spec/0001` R1 declares expected-unqualifiable, see `DR-0003` Q3) and 79 of 84 are
  ring-qualified (the smallest `rf-t-3v` and `rf-t-6v` loads and `pfet_06v0`
  `5 × 0.55 × 32` are unresolved, judged on the device-only `Δt_d`). The `I_leak,err / (V_DD · f)` term of the
  CBCM floor is RF-INFRA's open-bus code (#8) and is not simulated here.
- **Which `C̄_gg` / `Δt_d` each verdict is taken on.** The CBCM verdict grades the
  **schematic** `C̄_gg` (the DUT's own capacitance, as the map's `C_DUT ≥ 10 × ΔC_floor`
  reads), multiplied by `V_sense / DUT-node swing` (`0.906 – 0.997`; a worst-case bound on
  the uncorrected swing bias, not a settled-swing correction), against the **post-layout**
  `ΔC_floor`; the ring verdict grades the **device-only** `Δt_d` (post-layout less
  `Δt_attach,sys`, which is the floor's own first term) against the post-layout `Δt_floor`,
  so the two benches differ. For `rf-t-nvt` the
  extraction binds the native device to `nfet_03v3` (klayout-tools#9443): there is no
  post-layout `Δt_d`, the schematic `Δt_d` is graded against a floor extracted on the other
  device, and the table cell and the record's `PEX DUT model` line say so. **Sensitivity,
  published beside the verdict** (`Cbar_gg PEX` and `Cbar_gg PEX x V_sense/swing >= 10 dC_floor` columns of
  the floor table, `cbc_qualified_pex` in `records/<id>.json`): on the extracted `C̄_gg`
  all 84 CBCM cells qualify, and the ten unresolved geometries flip. The extracted
  `C̄_gg` carries the `nf` vs `nf / 2` representation inflation (`DR-0003` Q4), so it is a
  sensitivity, not a replacement numerator; the schematic `C̄_gg` of the ten stays
  `unresolved`. The ring verdict has the same sensitivity (`dt_d >= 10 dt_floor (schematic, sensitivity)`
  column, `ring_qualified_sch` in the record, the `Qualification numerators` evidence line): on
  the bench `Δt_d` **62 of 84** rings qualify against **79 of 84** on the device-only `Δt_d`; `rf-t-10v` goes
  `24 of 24 → 12 of 24`, `rf-t-6v` `21 → 16`, `rf-t-3v` is unchanged (22) and `rf-t-nvt` (12) has no post-layout leg. The
  ring counts are therefore contingent on `DR-0003` Q4.
- **The `gm` bench is DUT-intrinsic.** It biases the DUT from four ideal sources
  (`netlists/gm_*.spice`): no selection switch, force/sense lead or bus IR is in
  the loop (the CBCM bench, by contrast, models its Kelvin lead). Every
  "in budget" / "bias-limited" count below is therefore an upper bound on what
  the readout can claim. `sim/benches/rf_infra/bus_on_state/records/20261208-025607-b9faf19.md`
  puts the force-switch drop at 1.40 – 2.33 V at 100 µA and 3.46 – 4.46 V at
  1 mA against a 2.97 – 3.63 V rail, so the present force path resolves `gm,sat`
  only at `≲ 0.1 mA`-class currents and no `DR-0003` Q1 option is reachable
  through it without a force-path upgrade. The bus-in-the-loop re-tabulation is
  a follow-on (`#8` / a `DR-0003` revision). The ring bench likewise uses ideal
  `Vdd` / `Vss` with no divider or mux in the loop; it carries no current-budget claim.
- With the **proposed** DC budget (`I_D ≤ 10 mA`, `P_D ≤ 33 mW`, both evaluated
  per bias point at `V_ds = 3.3 V`), `gm,sat` at `V_gs = V_ds = 3.3 V` is
  bias-limited for 49 of 84 DUTs at the nominal corner, and only 22 of 84 DUTs
  are in budget at every corner of the sweep; the largest `nfet_03v3` DUT
  reaches 415 mA / 1.37 W at `ff / −40 °C`. For a bias-limited point the records
  publish no `I_D`, `gm` or `fT,qs`: the table cell reads `unresolved`, the
  `bias-limited` column is `yes`, and `in-budget V_gs` lists the points that do
  fit (down to `none`). `records/<id>.json` omits the out-of-budget values too.
  `summary.json` and the gzipped `reports/` stay the raw, unmasked simulator
  output, and so does the record's own `## Summary` envelope (it spans every
  geometry, unresolved ones included, and names the geometry at each extremum);
  none of them are published measurements. The budget is a proposal awaiting
  an EE decision record (`spec/decision-records/DR-0003-rf-t-dc-kelvin-budget-and-areas.md`).
- `fT,qs = gm,sat / (2π C̄_gg)` at `V_gs = V_ds = 3.3 V` is published for the
  in-budget DUTs whose `C̄_gg` is above the CBCM floor only. Sub-`3.3 V` readings
  (including 13 points at `≤ 0.1 mA`) are in `records/<id>.json`, not the `.md` tables. It is a quasi-static proxy, never `fT`; the companion
  conversion factor `C_gg,sat / C̄_gg` is tabulated per DUT.
- The two-stage ring decomposition `Δt_d = Δt_stage,load + δt_slew` holds within
  the measurement residual for light loads; above roughly 1 ns of `Δt_d` the
  50 %-crossing decomposition stops being additive, so the record tabulates all
  three terms rather than folding them.
- `C̄_gg` is derived with `V_sense ≈ V_DD`, but the DUT node swings up to about
  3.65 V (driver feedthrough; `swing` column), so `C̄_gg` carries a scale bias of
  order 7 % at the smallest DUTs. Published values are not corrected (the spec defers
  `δ_swing` to PEX); the CBCM qualification verdict alone takes it at its worst case.

### Record lineage

`20261229-{210450,210454,210501,210510}-27cbb91` supersede `20261208-0853{32,33,34,35}-6135ed1`
(same reports and PEX artifacts, re-reduced after the EE review: the CBCM verdict takes the
DUT-node swing bias at its worst case and the ring verdict grades the device-only `Δt_d`, so
`pfet_06v0` `5 × 0.55 × 8` (CBCM) and `5 × 0.55 × 32` (ring) become `unresolved`).
`20261208-0853{32,33,34,35}-6135ed1` supersede `20261208-0830{52,54,55,57}-2855bf7`
(same data, same verdicts; the ring verdict now publishes its bench-`Δt_d` sensitivity beside the post-layout one, and the records are clean-stamped), which supersede `20261208-0805{27,29,30,31}-5d5d8e5`
(same data, same verdicts; the records now state which representation each verdict's numerator is,
publish the extracted-`C̄_gg` sensitivity beside the schematic one, and extend the `rf-t-nvt` DUT-model
caveat to its ring verdict), which supersede `20261208-0741{28,29,30,32}-590698b`
(same data, same reduction; the record header states the ideal-source DC Kelvin premise and
that the `## Summary` envelope is raw-row), which supersede `20261208-0638{38,39,41,42}-4042007`
(same data, re-reduced: the geometries that miss a qualification floor are published
as `unresolved` instead of as measured `C̄_gg` / `Δt_d`; `spec/0001` R1/R2), which
supersede `20261208-0259{20..23}-3b5cfbd`, which
supersede `20261208-0236{39..42}-dd261ce`, which supersede
`20261208-0213{44..47}-82170bb`, which supersede `20261208-0142{36..39}-1d5de67`.
The first set is the nominal-corner local run (same data, re-reduced each time;
the per-correction rationale is in this README's git history and the PR
thread, not in the earlier bundles, which carry only reports). The
current set adds the fleet campaign, the mismatch floors, the post-layout floors
and the qualification verdicts. The earlier records stay as evidence and are not
to be quoted.

### Fleet campaign notes

The first submission of 2026-12-08 (PR #15) was not launched: the fleet was over
its vCPU budget past the 600 s capacity wait. The 2026-12-08 re-run launched
every member; 35 of 36 passed and `ring_mc_pfet_10v0_asym` returned 63 of 64
samples. Two `klt` behaviours were met on the way and are filed upstream: a
`--batch-set` member whose launch succeeds at the capacity-wait edge is recorded
`not_launched` although its job ran and its report was collected
(klayout-tools#7114), and the Monte Carlo switch above (klayout-tools#9441).
