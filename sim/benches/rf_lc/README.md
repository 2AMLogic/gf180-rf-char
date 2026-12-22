# `sim/benches/rf_lc/` -- `RF-L` / `RF-V` LC-oscillator bench

Checks that the on-die LC instrumentation of `spec/structure-map.md` item 3
and the `RF-L` / `RF-V` rows is **measurable**: startup, tank band, the
two-frequency `L` extraction and its residuals, the tank loss partition, the
replica-to-core `gm` and replica-to-tank `delta-C_ref` mismatch, the
prescaler / divider chain, and the `RF-V` `V_ctrl` decap ripple and C-V
mapping. It never claims that silicon or the PDK models match (`CLAUDE.md`).

Every grid is a `klt sim` request (`requests/*.request.json`, written by
`run.py`); multi-corner and Monte Carlo grids run on the batch fleet with
`--wait-for-capacity 600`; results are append-only records under `records/`
(`YYYYMMDD-HHMMSS-<sha>-<name>.md` plus the raw `klt sim` report, gzipped).

```
python3 sim/benches/rf_lc/run.py requests            # write every request
python3 sim/benches/rf_lc/run.py probe startup        # one unit, local backend (debug probe)
python3 sim/benches/rf_lc/run.py submit startup tank_band ...   # batch fleet, --wait-for-capacity 600
python3 sim/benches/rf_lc/run.py record startup runs/startup/report.json   # append an evidence record
python3 sim/benches/rf_lc/run.py record startup --supersedes <id> --note "<why>"   # append a corrected record
python3 sim/benches/rf_lc/run.py summary              # re-derive every recorded verdict
```

## Circuit (circuit bodies for `klt sim`; no title line, no `.control`)

| File | Content |
|---|---|
| `lc_osc_core.spice` | Everything but the pair: `R_dc` + `L` spiral between `vop`/`von` (drawn-geometry estimate from `layout/rf_lc/spirals.py`), fixed differential MIM tank (`ct_w`), one switched `delta-C_ref` MIM branch per node (`nfet_03v3` switch to ground), `nfet_03v3` tail and bias mirrors (the bus forces `I_bias` into the nFET diode on pin `ibias`), `pfet_03v3` current-source DC feed (the spiral has no centre tap, so this is the tail current's DC path; its `g_ds` is a named loss term), the DC `gm` replica (two core-matched diode-connected devices fed the full `I_bias`, sensed at pin `gmrep`), a matched replica of the switched branch (pin `tapref`) for the switch-parasitic mismatch, and the readout tap. |
| `lc_osc.spice` | Transient top: directly cross-coupled pair + a 1 ns startup kick. |
| `lc_osc_ac.spice` | Small-signal top: `k_fb = 1` restores the pair, `k_fb = 0` drives both gates from the tank common mode so the passive loss is measured with the pair biased; 1 A differential, replica and branch excitations. |
| `lc_osc_rfv.spice` | `RF-V`: the `L1` tank with 1.0 pF fixed MIM plus the held-on branches (~1.5 pF fixed), a differential 40-finger `cap_nmos_03v3_b` pair on `V_ctrl` and the 80 pF MIM decap. The varactor is the charge form (exact integral) of the PDK `c='f(v)'` model, which does not converge inside the free-running oscillator. |
| `rfv_cbcm.spice` | `RF-V` CBCM: pseudo-inverter driver at 6.25 MHz switching the varactor gate 0 -> `V_DD` against a matched no-DUT branch; `V_ctrl` held by the 80 pF decap through a 10 kOhm bus tie. Keeps the PDK `cap_nmos_03v3_b` subcircuit itself. |
| `dividers.spice`, `prescaler.spice` | CML `/2` x 2 (steering and latch pairs twice the sample pair's width so the latch holds through a slow clock edge), NMOS source-follower + OTA + inverter CML-to-CMOS converter, ripple chain of 8 transmission-gate T flip-flops (`/256`); the `prescaler.spice` top drives the chain from an ideal differential sine. |

Model bins cap one `nfet_03v3`/`pfet_03v3` instance at `W = 100 um`, so wide
devices are parallel multiples (`m=`); `ln` is an ngspice function name and
is not used as a parameter.

## Requests and what they grade

| Request | Grid | Verdict |
|---|---|---|
| `startup` | `L1`, `I_bias` 1-12 mA (8 points), 5 corners x 3 temps x 3 supplies (360 units) | graded against the requested grid: **fail** if a requested PVT point or `I_bias` unit returned no result, a PVT point never oscillates, or the prescaler never senses it within the sweep; reports the highest observed onset and its corner |
| `tank_band` | `L1`-`L6` with their tanks, `I_bias` = 8 mA, switch off, 5 x 3 x 3 (270) | **fail** if a unit does not oscillate, the CML `/4` is wrong, or `f_osc` leaves 1.4-2.1 GHz |
| `l_extract` | `L1`-`L6`, switch off vs on, 5 corners (60) | characterized: `L_ext` vs the Wheeler estimate |
| `loss_partition` | `L1`, 5 `I_bias`, `k_fb` 0/1, 5 x 3 x 3 (450 AC units) | characterized: `R_p,tank`, partition, `G_neg`, loop gain |
| `replica_dc` | `Ibias` DC sweep 0.5-12 mA, 5 x 3 x 3 (45) | characterized: `gm_replica(I_bias)` |
| `mc_gm` | Monte Carlo mismatch, `n = 60`, 2 `I_bias` x 2 switch states x 5 corners | characterized: `sigma(gm_replica/gm_core - 1)`, branch C mismatch |
| `prescaler_fmax` | 1.0-3.0 GHz x 3 amplitudes x 5 x 3 x 3 (1350) | **fail** if the chain does not toggle to 2.1 GHz at 0.25 V on every PVT point |
| `rfv_fvctrl` | `V_ctrl` 0-3.3 V (12), `I_bias` = 8 mA, 5 corners x 3 temps (180) | **fail** if a unit does not oscillate; tables DC, amplitude-weighted and analytical CBCM charge-average C |
| `rfv_cbcm` | `V_ctrl` 0-3.25 V (14), 5 x 3 x 3 (630) | **fail** if `delta_Vb = pp(V_ctrl)/V_DD` exceeds 1 % |

Units a shard never ran (`lost_shard`, a fleet capacity refusal) are not
results; the batch is resubmitted or the gap is reported on the PR. The
`startup` verdict counts each requested PVT point and bias combination once.
It uses the early and late tank amplitudes to check for growth and the clock
amplitude to check prescaler sensing. When both signals have sufficient
amplitude, the divide-by-four check also requires both frequency observations.
A crossing measurement that found too few edges is evidence of absent sensing.
A missing unit or an unavailable required measurement leaves the sweep
incomplete and the verdict is `fail`.
The observed oscillator onset uses the two tank amplitudes. The observed
prescaler onset uses the late tank amplitude, clock amplitude and crossing
rates independently of the early tank amplitude. The top-of-sweep table
identifies the highest bias with a late tank amplitude or oscillator frequency
reading and shows the available readings at that bias.

## Reading the records

- `Verdict` is `pass`, `fail` or `characterized`; a `fail` is a finding about
  the design or the spec bound, never relaxed here: it goes to the PR and, if
  the bound itself is in question, to a decision-record proposal. A `fail`
  can also state that the requested grid did not come back complete
  (`startup`, `rfv_cbcm`): that is missing coverage, named in the record, not
  a finding about the design.
- `Data provenance: simulated`. The spiral model is DC-only (`R_dc` + Wheeler
  `L`), so `Q_tank` is an upper bound; substrate and skin loss are not modelled.
- A correction is a new record, never an edit: `record <name> --supersedes <id>
  --note "<why>"` re-derives the table from the superseded record's own raw
  report, cites that report and leaves the earlier record in place.
- In the `rfv_fvctrl` C(V) table, `c_cbcm_charge_avg_analytical_fF_um2` is an
  analytical comparison, not a simulation: the model charge over the CBCM plate
  excursion `v(1,2) = -V_ctrl -> V_DD - V_ctrl`, divided by `V_DD`. Raising
  `V_ctrl` lowers both end-points of that excursion, so the column falls with
  `V_ctrl`. The simulated CBCM is the `rfv_cbcm` record. The
  `c_cbcm_charge_avg_fF_um2` column of `20261208-045847-33eb236-rfv_fvctrl`
  (a sinusoidal mean about `+V_ctrl`, rising with `V_ctrl`) is withdrawn.
