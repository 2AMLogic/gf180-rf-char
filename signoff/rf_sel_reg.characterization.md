# Routed rf_sel_reg characterization

These are estimates for the [routed selector](../flow/par/rf_sel_reg.par.json)
at a 40 ns clock. The smallest setup slack is **0.397 ns** at slow, 125 °C
and 1.62 V. The smallest hold slack is **1.239 ns** at fast, −40 °C and
1.98 V. The corners span the nominal 1.8 V family of GF180MCU-D
`gf180mcu_fd_sc_mcu9t5v0`. They share nominal wiring. These observations
establish no ratified operating limits or silicon performance.

## Results

Each corner links to its OpenROAD report. The last column links the
OpenSTA delay file and the corresponding Icarus verdict. The
[machine-readable table](../flow/postroute/results.json) records the
inputs and output hashes, with power in watts.

| Liberty corner | clk setup (ns) | clk hold (ns) | Register Fmax (MHz) | Cells (µm²) | Power (µW) | MISO release (ps) | Gate rerun |
|---|---:|---:|---:|---:|---:|---:|---|
| [tt_025C_1v80](../flow/postroute/tt_025C_1v80.rpt) | 15.643977 | 2.630380 | 61.391993 | 7818.048 | 167.97795 | 370 | [SDF](../flow/postroute/tt_025C_1v80.sdf) [pass](../flow/postroute/tt_025C_1v80.fv.json) |
| [ss_125C_1v62](../flow/postroute/ss_125C_1v62.rpt) | 0.396895 | 6.300209 | 25.250545 | 7818.048 | 140.01394 | 737 | [SDF](../flow/postroute/ss_125C_1v62.sdf) [pass](../flow/postroute/ss_125C_1v62.fv.json) |
| [ss_n40C_1v62](../flow/postroute/ss_n40C_1v62.rpt) | 2.912970 | 5.747230 | 26.963604 | 7818.048 | 133.49688 | 617 | [SDF](../flow/postroute/ss_n40C_1v62.sdf) [pass](../flow/postroute/ss_n40C_1v62.fv.json) |
| [ff_125C_1v98](../flow/postroute/ff_125C_1v98.rpt) | 17.084120 | 1.672286 | 98.147418 | 7818.048 | 217.15896 | 278 | [SDF](../flow/postroute/ff_125C_1v98.sdf) [pass](../flow/postroute/ff_125C_1v98.fv.json) |
| [ff_n40C_1v98](../flow/postroute/ff_n40C_1v98.rpt) | 17.957865 | 1.238976 | 133.437112 | 7818.048 | 201.69448 | 216 | [SDF](../flow/postroute/ff_n40C_1v98.sdf) [pass](../flow/postroute/ff_n40C_1v98.fv.json) |

- **Setup and hold** use the worst max and min slacks in path group
  `clk`, including synchronous reset and output budgets. Reset limits
  setup at TT and both FF corners. **Fmax** uses the separate rising-edge
  register-to-register setup row, `1000 / (40 − slack_ns)` MHz. This
  agrees with `report_clock_min_period` to its displayed precision and
  excludes external paths. It cannot specify the system or SPI frequency.
- **Area** sums LEF master width × height in database units for all 220
  instances in the [as-built Verilog](../flow/par/rf_sel_reg/rf_sel_reg.v),
  divided by the squared units per µm. The same area includes clock-tree
  cells and excludes the DEF's fillers, endcaps, taps and whitespace.
- **Power** uses the total of internal, switching and leakage in
  `report_power` at 25 MHz with 10 fF on each output and 100 ps input
  transitions. OpenSTA propagates vectorless activity from data inputs at
  0.1 transitions per cycle and 50% high probability. Reset stays high.
  Actual bus traffic, pads, package and other blocks are outside the estimate.

## Timing coverage

The [request](../flow/postroute.tcl) extracts the [committed DEF](../flow/par/rf_sel_reg/rf_sel_reg.def)
once with the nominal tech LEF and `rules.openrcx.gf180mcuD.nom`.
[OpenRCX](../flow/postroute/extract.rpt) extracted all 222 nets with a
50 Ω merge threshold and coupling below 0.1 fF grounded. Each fresh
OpenSTA run reads the same [SPEF](../flow/postroute/nom.spef.gz) for min
and max with coupling reduction factor 1 and Liberty pin capacitances.
This isolates Liberty variation. RC extrema, crosstalk, clock uncertainty
and on-chip variation are outside this sweep.

- Only `clk` propagates through CTS to all 50 rising-edge registers.
  Synchronous `rst_n` is budgeted at the falling edge. All outputs,
  including `miso_o` and the synchronized enable, have zero external
  setup and hold budgets relative to `clk`. This checks paths to the
  block boundary. SPI master sampling is exercised at 1.25 MHz in the bench.
- `spi_sclk`, `spi_cs_n` and `spi_mosi` are asynchronous data. Their
  paths to the respective first-stage pins `_373_/D`, `_376_/D` and
  `_379_/D` are false paths. All subsequent stages and reset paths remain
  timed. Static analysis cannot establish metastability immunity.
  The zero input delay supplies a time origin for measuring direct CS
  feedthrough. That path to `miso_oe` has its own 0–5 ns min/max
  characterization window independent of clock latency. The report
  breaks out CS rising to OE falling for comparison with the bench.
- Every corner passes `check_setup` with no setup or hold violations.
  The only unconstrained paths and unannotated drivers terminate at the
  three intentionally open `clkload0/ZN` through `clkload2/ZN` outputs.
  Each violates Liberty minimum capacitance by 1 fF at every corner.
  Their inputs load the clock tree. No partially annotated driver was
  reported.

## Delay coverage and fault control

The [runner](../flow/postroute.py) calls `klt functional-verification` with
the [original checks](../verification/tb_rf_sel_reg.sv), including both
1 ns release samples, the bus monitor and per-bit readback. Extra monitors
observe timing without driving signals or moving any sample.
[Transcript excerpts](../flow/postroute/simulation.rpt) show 2 ps between
`clkbuf_0_clk/Z` and `clkbuf_2_0__f_clk/I` in every run. The first CS
release matches the falling `_165_/A2 → ZN` delay at each corner. Both
adjacent wires individually round to zero at 1 ps resolution. The first
rise and fall of `_176_/Z` after `_176_/S` rises match the STA's two
select delays at each corner. At slow, 125 °C they are 4.899 ns and 6.259 ns.

Icarus 13.0 needs three changes confined to build copies. Nine continuous
assignments alias `miso_q` and the eight `dut_sel_q` bits to ports.
Replacing those wire names with their port names throughout lets
Icarus resolve the nine nonzero port interconnects. For `mux2_1` the
two edge-sensitive S-to-Z paths are the only paths from S. Removing
their redundant `ifnone` qualifiers keeps Icarus from discarding them.
Cell logic and pins are unchanged.

The third change is to the SDF. OpenSTA writes two unqualified
`IOPATH S Z` entries for each of the 12 muxes. The first holds the
positive-unate delays (S↑ to Z↑, S↓ to Z↓) and the second the
negative-unate delays (S↓ to Z↑, S↑ to Z↓). Icarus applies each entry to
both S-to-Z paths, so the second silently replaces the first. The runner
regroups the same four triples into one `posedge S` and one `negedge S`
entry, which Icarus applies separately. No value is changed or merged.
It rejects any SDF that still repeats an arc. An
[independent OpenSTA report](../flow/postroute/mux_select.rpt) of these arcs by
edge, made with OpenROAD 26Q3-1510-g6cb3f2b704, matches all 240 max
delays. The [STA files](../flow/postroute/) stay as written. The runner
recreates all three build copies from them and checks the hashes.

All runs use the max member of each corner's own SDF triplets.
**Annotation is partial.** The files contain 545 interconnect entries
and 493 unconditional IOPATH entries. klt drops 519 compound-condition
IOPATH entries unsupported by Icarus. The corresponding unconditional
arcs remain, losing state-dependent detail. The klt report does not
count 48 more entries with simple conditions on the mux data inputs.
Icarus ignores them, warning only in its verbose SDF mode. They
differ from their unconditional arcs by less than 1 ps. Across all 567
conditional entries, no max delay exceeds its unconditional arc by more
than 0.14 ps. Icarus also ignores all 50
TIMINGCHECK sections. Setup and hold come from STA. The runner requires
`annotated: true`, these specific omissions, matching source and SDF
hashes, and the measured delays. A simulator pass alone is insufficient.

Three negative controls each edit one entry of the TT STA file before the
regrouping. The [release control](../flow/postroute/fault.fv.json) changes only the
fall triple of the TT `_165_` A2-to-ZN arc to `2:2:2` ns in scratch.
It compiles and annotates with the same sources. The 370 ps passing
control becomes `FAIL: miso_oe: miso_oe must release combinationally when CS_N_RF rises`
on the first 1 ns sample. Setting both delays of the
[first](../flow/postroute/fault_select_first.fv.json) or the
[second](../flow/postroute/fault_select_second.fv.json) `_176_` select entry
to 100 ns fails `dut_sel_pins`, on the 0xA5 write and the 0x01 write
respectively. The faults are excluded from the five passing manifest citations.

See [reproduction and grading](README.md#post-route-verification-and-characterization)
for the tool revisions, checks and regeneration commands.
