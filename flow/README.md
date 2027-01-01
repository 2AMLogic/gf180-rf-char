# flow

Synthesis and place-and-route recipes (Yosys, OpenROAD), driven through klt.

## Synthesis (`request-synth.json`)

`klt synthesize flow/request-synth.json --pdk gf180mcuD` maps
`rtl/rf_sel_reg.sv` to `gf180mcu_fd_sc_mcu9t5v0` at `tt_025C_1v80` and writes the
netlist, by `outputs.dir`, to the committed `flow/synth/rf_sel_reg/` (the mapped
`rf_sel_reg_synth.v` plus the commit-safe `synth_rf_sel_reg.ys`; the engine logs
and the rehydrated `.run.ys` embed host paths and are gitignored scratch). The
report of record is `flow/synth/rf_sel_reg.synth.json`;
`klt synthesize flow/request-synth.json --pdk gf180mcuD --check flow/synth/rf_sel_reg.synth.json`
re-hashes the RTL, the liberty and the netlist against it with no Yosys run.
That chain is what [`signoff/`](../signoff/README.md) binds as T1 item 1 for
`rf_sel_reg`. After an RTL edit, repeat synthesis, routing and physical checks
before updating the attestations and tier report.

## Place and route (`request-par.json`)

OpenROAD reads [the mapped netlist](synth/rf_sel_reg/rf_sel_reg_synth.v)
and constrains `clk` to 40 ns. The square floorplan uses the 9-track site.

| Setting | Choice | Reason |
|---|---|---|
| Core utilization | 35% | Leave room for tap columns, clock buffers and signal routes around the straps. |
| Core margin | 6 µm | Reserve more than one 5.04 µm row height for pin access at the boundary. |
| Horizontal IO | Metal3 | Follow the tech LEF's horizontal tracks above local Metal2 wiring. |
| Vertical IO | Metal4 | Use the next vertical layer for north/south access below the Metal5 straps. |

The starter's 100 µm tap pitch left 362 diffusion-to-tap violations. Its
0.128 µm Metal3 split cuts added 1,590 grid and via-width violations.
The request now sets a 14 µm tap distance for the 15 µm reach rules and
uses unsplit vias on the Metal2–Metal4 tracks. The strap dimensions are
unchanged. The [curated DRC report](par/rf_sel_reg.drc.json) measures the
result on the GDS. See [signoff coverage](../signoff/README.md#physical-evidence)
for limits on that result.

## Structural power delivery (T1 item 11)

**Every `klt place-and-route` request in this directory carries a `power`
block, and every digital claim built on one is gated on three reads, not
one.** Without `request.power`, `klt place-and-route` still reaches
`target_stage: "route"` and reports `status: "ok"` having run no `tapcell`,
no `global_connect`, no `pdngen` and no filler placement — the routed DEF
has no `SPECIALNETS` section at all, and gate-level LVS still reports
`match`, because a signal-only compare has nothing to say about power. That
is the exact shape `sky130-fpga#41` and `sky130-usb2-phy#59` shipped with.

**`power.row_rail.emitted: true` in a response is not evidence of a PDN
either.** It is a `sky130_fd_sc_hd`-only routing-obstruction fallback
(klayout-tools issue #1442): a real, drawn row-rail shape that keeps the
router from treating a standard cell's own `VPWR`/`VGND` rail as open space
even when `request.power` was omitted entirely. It draws no strap grid, runs
no `tapcell`, and inserts no filler — `emitted: true` only means the
fallback fired, never that a PDN exists.

The three gates, and where each is read:

1. **`power.pdn: true`** in the P&R response, with a named tapcell master.
2. **`power_connectivity.status: "match"`** in a `klt lvs` response — which
   requires `reference.form: "gate-level-verilog"`, the only reference form
   for which `klt lvs` runs the power/ground half of the compare at all.
   Gate on **both** `status` and `power_connectivity.status`; the exit code
   reflects the signal verdict only.
3. **A `klt erc` supply read** declaring `power_net`/`ground_net` as
   `"kind": "supply"` over every strap layer, reporting one electrical
   island per supply and zero `missing_tie`.

[`request-lvs.json`](request-lvs.json) extracts the GDS inline with standard
cells abstracted and compares it to the same route's [as-built Verilog](par/rf_sel_reg/rf_sel_reg.v).
It uses the GDS port labels. Recovering internal DEF names anchored only
10 of 19 signal pins and missed an open on `spi_mosi`. With port labels all
19 anchor and the same cut produces `net.split`. The power check explicitly
maps VDD and VSS to their expected nets.

[`request-erc.json`](request-erc.json) follows Poly2 through Metal5 and the
intervening cuts. For VDD it checks N+ diffusion inside Nwell. For VSS it
checks P+ diffusion in the substrate, defined as the complement of Nwell.
Both taps must reach Metal1 through a drawn contact.

## Reproduce the route and checks

Run from the repo root in a disposable checkout with the
[pinned klt and GF180MCU-D](../signoff/README.md#reproduce-from-a-clean-checkout).
Only the first step needs OpenROAD (recorded build `26Q3-1510-g6cb3f2b704`).
The output directory must be absent or empty. Save the previous route first.
The committed DEF trims trailing spaces on OpenROAD's `RECT` lines. Tcl,
databases, intermediate DEFs and logs stay local. A second run reproduced
the GDS, normalized DEF, Verilog and three physical reports byte for byte.
The P&R report's `engine_logs` contains per-run paths and invocation IDs.

```bash
backup=$(mktemp -d)
mv flow/par/rf_sel_reg "$backup/"
klt place-and-route flow/request-par.json --pdk gf180mcuD --threads 1 --format json > flow/par/rf_sel_reg.par.json
sed -i.bak 's/ *$//' flow/par/rf_sel_reg/rf_sel_reg.def
mv flow/par/rf_sel_reg/rf_sel_reg.def.bak "$backup/"
```

To regenerate the physical reports from the committed GDS, start here.
A findings-only ERC run
exits 4 because antenna ratios are unchecked. Inspect `erc_status`, the
island counts and the checked tie classes before accepting the report.

```bash
klt drc flow/request-drc.json --format json > flow/par/rf_sel_reg.drc.json
klt lvs flow/request-lvs.json --format json > flow/par/rf_sel_reg.lvs.json
klt erc flow/par/rf_sel_reg/rf_sel_reg.gds flow/request-erc.json --top rf_sel_reg \
  --deck gf180mcu --findings-only --compact --format json > flow/par/rf_sel_reg.erc.json || test "$?" -eq 4
```

After a new route, follow the [attestation and grading steps](../signoff/README.md#generate-new-evidence).
Run `python -m pytest -q verification/test_signoff.py` with klt on `PATH`
to exercise the committed record and negative controls.

## Extracted timing, gate verification and characterization

Start from the committed route using the [signoff instructions](../signoff/README.md#generate-new-evidence).
The [OpenROAD request](postroute.tcl) extracts the DEF once, then reads
the as-built Verilog and nominal SPEF in a fresh timing process per Liberty
corner. The [runner](postroute.py) drives the five SDF regressions and
three timing fault controls. The earlier P&R report retains its original estimates.
See the [characterization report](../signoff/rf_sel_reg.characterization.md)
for extracted results, constraints, coverage limits and power assumptions.
