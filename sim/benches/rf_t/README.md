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
```

`submit` is the only path for multi-corner and Monte Carlo runs (five process
corners × −40/27/125 °C for the `cbcm_*` and `gm_*` requests [`ring_nominal_*` is
12 units, typical/27 °C only]; `sw_stat_mismatch` Monte Carlo, n = 64,
for the blank pair, the smallest and largest `W_total` of each device on the
CBCM bench and the smallest on the ring bench). `local-nominal` runs one
process corner at one temperature and nothing else.

## Evidence (`evidence/`)

Append-only, one record per structure family, ids and bundle reservation from
`sim/harness/report.py` (`<YYYYMMDD>-<HHMMSS>-<sha>`, `corners/<id>/`,
`INCOMPLETE` until written); the extension block is `harness.evidence.BaseExtensions`
(`record_kind: characterization`). `records/<id>.json` carries the per-geometry
table, `corners/<id>/reports/` the gzipped `klt sim` reports, `summary.json`
every reduced row.

### What is recorded so far — nominal corner (typical, 27 °C, 3.3 V), 84/84 DUTs

Recorded in the `records/<id>.md` files (one per family; the ids are minted at record time). The
current set is `20261208-0259{20..23}-3b5cfbd`; the three earlier sets are superseded (see "Record lineage").

| Family | `C̄_gg` (fF) | `C_gg,sat / C̄_gg` | `I_D` at 3.3 V / 3.3 V, in-budget DUTs only | `Δt_d` (ps) | `δt_slew / Δt_d` |
|---|---|---|---|---|---|
| `rf-t-3v` | 58 – 2529 | 0.47 – 0.84 | 2.90 – 9.98 mA (4 of 24; 20 `unresolved`) | 210 – 2942 | 12 % at the smallest load; not additive at the largest |
| `rf-t-6v` | 57 – 2557 | 0.54 – 0.86 | 0.94 – 9.21 mA (10 of 24; 14 `unresolved`) | 352 – 4112 | idem |
| `rf-t-10v` | 86 – 1510 | 0.12 – 0.90 | 0.44 – 9.06 mA (18 of 24; 6 `unresolved`) | 301 – 2500 | idem |
| `rf-t-nvt` | 90 – 2790 | 0.58 – 0.67 | 2.73 – 5.46 mA (3 of 12; 9 `unresolved`) | 315 – 2936 | idem |

Findings the records state:

- Every DUT's CBCM branch draws `ΔI = C̄_gg · V_DD · f` between 1.18 µA and
  57.6 µA at 6.25 MHz (the measured `delta_i` of the 84 nominal CBCM rows in
  `summary.json`). The blank pair has **not been measured**: no `cbcm_blank` row
  exists in `summary.json` (the only blank request, `cbcm_blank_mc`, is part of
  the queued fleet campaign), so neither its nominal offset nor its mismatch
  floor is claimed here, and the CBCM measurability claim is bounded below by
  the blank pair that is still to be run.
- With the **proposed** DC budget (`I_D ≤ 10 mA`, `P_D ≤ 33 mW`, both
  evaluated per bias point at `V_ds = 3.3 V`), `gm,sat` at `V_gs = V_ds = 3.3 V`
  is bias-limited for 49 of 84 DUTs. For a bias-limited point the records
  publish no `I_D`, `gm` or `fT,qs`: the table cell reads `unresolved`, the
  `bias-limited` column is `yes`, and `in-budget V_gs` lists the points that
  do fit (down to `none`). `records/<id>.json` omits the out-of-budget values
  too. `summary.json` and the gzipped `reports/` stay the raw, unmasked
  simulator output; they are not published measurements. The budget is a
  proposal awaiting an EE decision record.
- The two-stage ring decomposition `Δt_d = Δt_stage,load + δt_slew` holds
  within the measurement residual for light loads (`δt_slew ≈ 12 %` of `Δt_d`,
  inside the map's 10–20 %); above roughly 1 ns of `Δt_d` the 50 %-crossing
  decomposition stops being additive (residuals to −1 ns), so the record
  tabulates all three terms rather than folding them.
- `fT,qs = gm,sat / (2π C̄_gg)` at `V_gs = V_ds = 3.3 V`, with `C̄_gg` the
  charge-averaged CBCM value of the same DUT (`spec/structure-map.md`, `spec/0001`
  R2), is computed by `write_record`/`gm_row` in `run.py` for the 35 in-budget
  DUTs only and runs 0.38 – 13.5 GHz across them (the other 49 are
  `unresolved`). It is a quasi-static proxy, never `fT`. The spec's companion
  conversion factor `C_gg,sat / C̄_gg` (`fT,qs / fT`) is tabulated per DUT in
  the `C_gg,sat / Cbar_gg` column; `C_gg,sat` is the op-point gate capacitance
  of the `V_gs = 3.3 V` step, whereas `gm` comes from the `V_gs ± 25 mV` step.
- Not-yet-run: the Monte Carlo mismatch floors, so no record claims floor
  qualification; each record's `Claim` says so.
- `C̄_gg` is derived with `V_sense ≈ V_DD`, but the DUT node swings up to
  about 3.65 V (driver feedthrough, ideal 1 ns edges; `swing` column), so
  `C̄_gg` carries a scale bias of order 7 % at the smallest DUTs. Not corrected;
  the spec defers `δ_swing` to PEX.

### Record lineage

`20261208-0259{20..23}-3b5cfbd` supersede `20261208-0236{39..42}-dd261ce`, which
supersede `20261208-0213{44..47}-82170bb`, which
supersede `20261208-0142{36..39}-1d5de67` (same data, re-reduced each time).
The first correction fixed the headline `Claim` (it asserted floor qualification
and in-budget bias points the data did not support), the out-of-budget
`I_D`/`gm` values and one-significant-figure printing. The second replaced
`fT,qs`, which `82170bb` formed with `C_gg,sat` (the spec's `fT`), by
`gm / (2π C̄_gg)` as the spec defines it, and added the `C_gg,sat / C̄_gg`
column. The third corrected the record's self-description: the provenance
line no longer names the batch fleet for a purely local run (the test compared
plan names, which collide between the local and fleet plans; it now keys on
where each report was produced), and the Claim no longer asserts a blank-pair
nominal offset that was never run (it names branch B of the CBCM cell as the
matched reference). The earlier records stay as evidence and are not to be quoted.

### Still due on the batch fleet

The five-corner × three-temperature sweep and the Monte Carlo floors were
submitted as a 36-request `--batch-set` on 2026-12-08; the fleet was over its
vCPU budget and the first four jobs stayed `pending` past the 600 s capacity
wait (`not_launched`; job ids in `runs/rf_t_measurability_v1/envelope.json`,
gitignored). Re-run `submit`, then `reduce`; the new record supersedes the
nominal one through its own id, and the nominal record stays as evidence.
