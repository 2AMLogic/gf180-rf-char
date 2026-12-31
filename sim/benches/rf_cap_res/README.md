# rf_cap_res benches — RF-M, RF-S, RF-R and the CBCM mismatch floor

Simulation benches for the capacitor and resistor families of the ratified
[structure map](../../../spec/structure-map.md) (`RF-M`, `RF-S`, `RF-R`). Each one
asks a single question of the on-die readout: **is the structure measurable**
at the pinned `6.25 MHz` `cbcm_drive` ceiling, against its matched on-die
reference. No result here says silicon or the PDK models match; the benches
check measurability, never model accuracy.

| Bench | Structure | On-die reference, as bench | Evidence record |
|---|---|---|---|
| `rf_m` | `cap_mim_2f0_m4m5_noshield` `10×10` and `25×25 µm` | one matched no-DUT branch | [PASS](rf_m/records/20261207-235416-cf74021.md) |
| `rf_s` | `cap_nmos_03v3` / `cap_nmos_06v0` `10×10` and `25×25 µm`, bottom plates on the `V_b` MIM bank | no-DUT branch per oxide, an ideal-bias copy of the largest DUT | [PASS](rf_s/records/20261207-235821-9952f70.md) |
| `rf_r` | `npolyf_u`, `ppolyf_u`, `ppolyf_u_1k`, `nplus_u`, `pplus_u` 8×43 µm (~1 kΩ each) | no-DUT branch; 100 µA 4-terminal Kelvin copy | [PASS](rf_r/records/20261208-011257-076322f.md); supersedes the [FAIL](rf_r/records/20261207-234853-952bf2b.md) at `pplus_u` 6×32 µm, whose head fraction was read at `tnom` |
| `rf_r_heads` | the five resistors' 100 µA Kelvin copies under `res_statistical` | the Kelvin bus short (on die) | [FAIL](rf_r_heads/records/20261229-032020-067d1b4.md) · [replay supplement](rf_r_heads/supplements/20261229-032020-067d1b4/README.md) |
| `cbcm_floor` | the blank-vs-blank CBCM pair every family is read against | itself | [PASS](cbcm_floor/records/20261208-012003-bff1a21.md) |

The tables below summarize simulation evidence for the proposed charge-averaged
values. The structure map retains its published bounds pending a separate
decision on record 0004.

## What each bench does

Every experiment is a standard `sim/harness` testbench (`testbench/tb.json` plus
a netlist fragment) that mirrors the `layout/rf_passives` `rf_cap` and `rf_r`
SPICE: the VDD-powered phase conditioner (`pmos_gate = ~phi1`,
`nmos_gate = phi2`, zero shoot-through with the active-high non-overlapping
`phi1`/`phi2`), a pseudo-inverter branch per DUT with its 2 µm `rm2` Kelvin
force/sense lead, and the DUT from the drain node to its reference rail.

- **CBCM reading.** Each branch has its own supply source; `I_DUT` and `I_REF`
  are the time-weighted averages of their currents over 8 whole periods after
  6 settling periods (`win_cycles` asserts the window is exactly 8 periods, so
  a skipped transient cannot pass silently). `cbar = (I_DUT − I_REF)/(V_DD·f)`.
- **Quasi-static cross-check.** An isolated copy of each DUT is charged by a
  1 µs `0 → V_DD` ramp; `cqs = Q(V_DD)/V_DD` is the charge the CBCM reading
  should return, measured without any switch. `cbc_err = cbar/cqs − 1`.
- **Held-level copies.** A copy with the PMOS held on gives the settled high
  level and, through a sense source in the DUT's reference leg, the DUT's own
  DC current at `V_DD` (`ileak_dut`, the `I_leak,err` term); one with the NMOS
  held on gives the low level. `ileak_idle` is the branch supply current with
  both switches off.
- **`rf_s` only.** Each decoupled DUT's bottom plate sits on a `V_b` node held
  by its own copy of the on-die bank (50 isolated `50×50 µm` MIM plates,
  `251 pF`, each far below the `10,000 µm²` MIM limit) behind a 1 MΩ bias
  impedance. With one DUT clocked at a time the die's shared node is
  electrically a private copy, because an idle DUT's plate is floating.
  `dvb` is the peak-to-peak `V_b` ripple over `V_DD`;
  `ripple_ratio` compares it with the charge count `cqs·V_DD/C_dec`;
  `dcs_n3_25 = cbar_dec/cbar_ideal − 1` isolates the multiplicative shortfall.
- **`rf_r` only.** `r_kelvin = V/I` at 100 µA includes the model's `rt1`/`rt2`
  1 µm heads; `head_frac` is their share, taken as `1 − V(body)/V(total)` from the model's body nodes so it is at the simulated temperature.
- **`cbcm_floor`.** Two identical no-DUT branches; `dc_err = (I_A − I_B)/(V_DD·f)`
  per seed with `sw_stat_global=0`, `sw_stat_mismatch=1`. The GF180MCU models
  draw mismatch when the circuit is elaborated, so each deck is a control-only
  wrapper that runs `setseed` and then sources the circuit
  (`harness.fleet.seeded_unit`). Three mismatch-off seeds per corner must agree.

The MOSCAPs of `rf_s` are the PDK compact models written in charge form: the
PDK gives them as `c='…tanh(…)'`, which ngspice expands into a
`1e9 S / 1e-9 Ω / 1 F` current-measure network that fails with *timestep too
small* once more than a few instances share a circuit. The charge integral of
the same law is a native nonlinear capacitor with no internal nodes;
`verification/test_rf_cap_res_benches.py` proves both forms give the same
`C(V)` at seven biases (`3.983` and `2.177 fF/µm²` plateau for the two oxides).

## Running

Grids run through `klt sim` on the Spot batch fleet, never as a hand-launched
local grid: `sim/benches/klt_decks.py` takes the deck `runner.compose_deck`
already builds for a PVT point, makes it self-contained (`$PDK_ROOT/<variant>`
model references, fragment inlined), submits the grid as one deck-list request
with `--wait-for-capacity 600`, and returns each unit as a harness
`PointResult`, so the record is the harness's own (`report.build_record`).

```sh
python3 sim/benches/rf_cap_res/bench.py compose rf_m      # decks + request, 45 units
python3 sim/benches/rf_cap_res/bench.py submit rf_m       # batch fleet, prints the job id
python3 sim/benches/rf_cap_res/bench.py attach rf_m       # collect the latest accepted job
python3 sim/benches/rf_cap_res/bench.py record rf_m       # append the evidence record
python3 sim/benches/rf_cap_res/bench.py run-local rf_m --point tt:27:3.3   # one-unit probe only
python3 sim/benches/rf_cap_res/bench.py submit rf_s --corners tt_mosss_mimff,ff_mosss_mimff,ss_mosss_mimff   # RF-S cross-corner, 27 units
python3 sim/benches/rf_cap_res/bench.py submit rf_r_heads   # RF-R head share over res_statistical
```

`submit` stores each accepted job's request, decks, staged circuits, frozen
testbench and receipt under `_build/fleet/jobs/<job-id>/` (`fleet-cross` for
the independent RF-S cross-corner). A failed retry leaves the latest accepted
job available. Use `--job-id <id>` with `status`, `attach` or `record` to
select an earlier job. Recording checks the report's fleet job ID, the input
digests and the worker's deck digests before writing evidence. Each retained
wrapper has its sourced circuit beside it. The bundle retains the job ID and
submission hashes in `submitted-inputs.json`. Older scratch directories support
status and collection; publication requires a job-bound submission.
The bundle stores the path-redacted
fleet report as `klt-sim.report.json.gz`.

The historical RF-R manifests used an inclusive 2% check. Both current
manifests enforce the strict upper bound. The 45-point deterministic grid has
no values at the boundary. The seeded record still has six cold failures.

The process set is the GF180MCU-D `.lib` section list each family needs (MOS
plus resistor, MIM and MOSCAP sections); `fs`/`sf` have no resistor, MIM or
MOSCAP sections in the PDK and take the typical ones. The mandated matrix is
5 corners × `−40/27/125 °C` × `2.97/3.30/3.63 V`. A recorded subset needs
`--subset-reason`. `--point` (or `corner:seed` for the floor) is the only way
to run on the local ngspice: the fleet's whole-job ceiling and the host rule
both forbid a local grid.

Evidence is append-only: `records/<id>.md`, `netlist-snapshots/<id>.spice`,
and `corners/<id>/` with the frozen inputs, each point's deck and log, and the
`klt sim` report (job id under `environment.remote`). A later record supersedes
an earlier one by citing it, never by editing it.

## Results (tt, 27 °C, 3.3 V unless a range is given)

| Quantity | Value |
|---|---|
| `RF-M` `C̄` CBCM vs quasi-static (model predictions; the size-dependent injection offset leaves the perimeter coefficient unextractable) | `211.5` vs `208.5 fF`, `1273.0` vs `1267.6 fF` (+1.4%, +0.4%) |
| `RF-S` `C̄` density, `V_b = 0` | `3.227 fF/µm²` (3.3 V), `1.743 fF/µm²` (6.0 V); plateau / `C̄` = `1.23`, `1.25` |
| `RF-S` `δ_Vb`, tied MOSCAP/MIM skews | `0.82%` maximum (`nmos03_25x25`). Ripple agrees with the charge count within 3%, with readout shortfall `≤ 0.97%`. One local probe at `moscap_ss` × `mimcap_ff` (MOS `ss`, 125 °C, 3.63 V, [log](rf_s/probes/20261229-ss_mosss_mimff_125c_3.63v.log)) reads `0.988%`; the `≤ 1%` ripple bound is unresolved over the rest of that cross-corner. |
| `RF-R` `C̄` | `106`, `99`, `108 fF` (poly `C_sub`); `426 fF`, `243 fF` (charge-averaged junction capacitance) |
| `RF-R` `R` Kelvin | `934`, `988`, `1004`, `943`, `1017 Ω`; heads `0.43–1.24%` typical |
| `RF-R` `pplus_u` heads, deterministic resistor corners | `0.76–1.90%` at `8×43 µm` (previously `2.53%` at `6×32 µm`, `ff`, `−40 °C`). The `< 2%` bound holds on this grid. |
| `RF-R` `pplus_u` heads, `res_statistical` (256 draws each at −40 and 27 °C, 3.30 V) | **FAIL**: `≥ 2%` in 6 of 256 draws at −40 °C (maximum `2.12%`); none at 27 °C (maximum `1.75%`) ([record](rf_r_heads/records/20261229-032020-067d1b4.md)). |
| CBCM `3σ_mismatch` | `8–42 aF` per corner, 128 seeds; mismatch-off controls agree to `0 aF` |
| DUT-vs-reference injection offset | `+0.5 … +5.3 fF` systematic at tt/27 °C (`cbc_err` `−2.8% … +4.4%` over PVT). The smallest DUT is `RF-R` `ppolyf_u` at `98.9 fF` |

## Limits

- Schematic level only: no routing capacitance (`|ΔC_route,sys|`), no driver
  droop (`δ_swing`), no distributed channel RC of the drawn 1 µm MOSCAP
  fingers. Those are post-layout terms.
- `cbar`/`cqs` limits in the manifests are bench sanity bounds (model charge
  times the PDK corner factors with 5% margin), not spec bounds.
- The bias curve away from `V_b = 0` and the `I ∝ f` divider sweep are not
  simulated here; the closed form in `derive_spec_tables.py` covers the
  former, the die the latter.
