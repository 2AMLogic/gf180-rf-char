# DR-0005 — `rf_sel_reg` SPI selector requirements

Status: proposed

The [block manifest](../../signoff/block-manifest.json) covers only the
digital selector behind `CS_N_RF`. Its five inputs are `clk`, `rst_n`,
`spi_sclk`, `spi_cs_n` and `spi_mosi`. Its seven outputs carry MISO data and
enable, four control signals and an eight-bit selector.
[`test_manifest_top_and_interface_are_the_rtl_and_the_netlist_ports`](../../verification/test_signoff.py)
checks this boundary against the RTL and synthesized netlist. The
[macro decoder, shared frequency counter and CBCM driver](../../layout/rf_char_mvp/README.md#reconciled-interface-to-gf180-ws-run3)
are outside that boundary. The RF structure rows stay unchanged.

## Requirements and coverage

[0002, SPI frame format](../0002-reuse.md#reuse-table) supplies the ratified
bus rules. The [RTL](../../rtl/rf_sel_reg.sv) supplies the proposed local
behavior. RTL references below are line numbers. Check names come from the
[selector bench](../../verification/tb_rf_sel_reg.sv). An arrow maps an
[injected fault](../../verification/test_rf_sel_reg_faults.py) to its required
first failing check. The proposed bounds come from the cited design inputs.

Absolute minimum tester frequencies are **unspecified** for both `clk` and
`spi_sclk`. The [synthesis](../../flow/request-synth.json) and
[place-and-route](../../flow/request-par.json) requests set a 40 ns `clk`
design target. The [Run 3 controller protocol at the revision in 0002](https://github.com/2AMLogic/gf180-ws-run3/blob/9da01f3356076d89fffafebddceb0f9e1d7e7cbe/docs/board/protocol.md#commands)
omits `CS_N_RF` from its list of selects, so its clock settings establish
no minimum for this selector.

Count SCLK cycles from 1. Both sequential processes run on rising `clk`
edges. The selector detects synchronized SCLK and chip-select (CS) edges.
The master samples at the pins. Raw `spi_cs_n` also gates the bus directly.

| ID | Required behavior or bound | Source | Existing check or gap |
|---|---|---|---|
| C1 | During transfers, `f_clk ≥ 8 × f_SCLK`. | 0002 | `spi_frame` uses 25 MHz `clk` and 1.25 MHz `spi_sclk` (20×). Gap at 8× and across relative clock phases. |
| C2 | At the proposed 40 ns `clk` period, require constrained setup and hold slack ≥ 0 at each declared PVT corner. | Flow requests and [T1 item 5](../../signoff/rf_sel_reg.tier-report.json) | No multi-corner static timing report. |
| C3 | Sample `spi_sclk`, `spi_cs_n` and `spi_mosi` through two flops each on rising `clk`. For SCLK and CS, compare stage 2 with its one-cycle history (stage 3) to detect edges. | 0002, RTL 71–91 | No structural check of the synchronizers or edge detectors. |
| S1 | A synchronized `spi_cs_n` fall starts a frame, clearing the count, both shift registers and `miso_o`. | RTL 123–128 | `miso_clean` checks enabled data after a read ending in 1. No direct check of internal state. |
| S2 | Use SPI Mode 0 (CPOL = CPHA = 0, SCLK idle low), 16 bits MSB first, `{RW, ADDR[6:0], DATA[7:0]}`. `RW=1` writes and `RW=0` reads. | 0002, RTL 5–8 | `spi_xfer16` exercises both directions with `ctrl_pins`, `dut_sel_readback` and `rf_id`. |
| S3 | After selection, sample synchronized MOSI on SCLK rises 1–16. | RTL 128–134 | `ctrl_pins` and `dut_sel_pins` check assembled values. No direct check of the sampling edge. |
| S4 | Commit a complete write only to the addressed writable register on the `clk` edge that detects the synchronized CS rise. Hold the old value until then. | 0002, RTL 140–147 | `ctrl_pins` and `dut_sel_pins` check after deselection. No check of the exact commit cycle. |
| S5 | Deselecting before 16 rising edges leaves both writable registers unchanged. | RTL 129–131, 142 | `short_frame` checks 8, 10 and 15 clocks. |
| S6 | Ignore clocks beyond 16 until deselection. The first 16 bits alone determine the transaction. | RTL 129–146 | `long_frame` checks 17- and 24-clock writes and a 24-clock read. `bits_past_16_keep_shifting` → `long_frame`. |
| S7 | Reads ignore the incoming data byte and leave registers unchanged. | RTL 132–134, 142 | The bench sends `DATA=0x00` on every read. No check with nonzero MOSI data. |
| M1 | Assert `miso_oe` exactly when raw and synchronized CS are both low (`~spi_cs_n & ~csn_sync[1]`). | RTL 87, 154 | `miso_oe` checks high on rises 9–16. No check of the enable assertion edge. |
| M2 | A raw `spi_cs_n` rise deasserts `miso_oe` immediately, releasing the bus without waiting for `clk`. | 0002, RTL 154 | `miso_oe` samples 1 ns after deselection, before the next `clk` edge. |
| M3 | Hold `miso_o` at zero throughout the command byte, including first enable. | RTL 123–139, 153 | `miso_clean` samples after both `clk` edges while enabled. |
| M4 | Hold `miso_o` at zero throughout write data, including writes to read-only or unmapped addresses. | RTL 132–138 | `miso_clean` and `write_miso_zero` check writes, including to nonzero registers. |
| M5 | On a read, load the addressed byte on rise 8. Shift bits 7 down to 0 onto `miso_o` on synchronized falls 8–15 for the master to sample on rises 9–16. | RTL 132–139 | `spi_frame` samples `miso_o` for `rf_id`, `ctrl_readback` and `dut_sel_readback`. No direct check of launch edges. |
| M6 | After read bit 0, hold that bit through extra clocks. Clear `miso_o` on synchronized deselection. | RTL 136–142 | No check of the held bit or its clearing. `long_frame` only samples 9–16. |
| REG1 | Reset is synchronous and active low. A rising `clk` with `rst_n=0` takes priority, resets the synchronizers to CS high and SCLK/MOSI low, clears frame state and drives all outputs low. | RTL 75–79, 114–121, 153–159 | `reset_state` checks enables, selector and `miso_oe` after reset. No direct reset-edge, internal state or reset `miso_o` check. |
| REG2 | Reset aborts a frame. If CS stays low through reset release, the synchronizer detects a fresh CS fall and counting restarts at zero. | RTL 75–91, 114–131 | `reset_mid_frame` interrupts after 10 clocks, checks that six more cannot commit and reads back zeros. No full 16-clock write under the same continuous selection. |
| REG3 | `RF_CTRL` (0x00) is read/write, reset 0x00. Bits 0, 1, 2, 3 drive `meas_en_o`, `ro3v3_en_o`, `ro6v0_en_o`, `cal_en_o` respectively and read back as stored. | RTL 14–19, 107, 120, 144, 155–158 | `reset_mid_frame` checks zero. `ctrl_pins` and `ctrl_readback` check walking ones and zeros. `ro_enables_swapped` → `ctrl_pins`, `cal_stuck_at_0` → `ctrl_pins`. |
| REG4 | `RF_CTRL[7:4]` ignores writes and reads as zero. | RTL 107, 144 | `long_frame` writes 0x81 in the first 16 clocks and reads 0x01. The bench never writes a 1 to bits 6–4. |
| REG5 | `DUT_SEL` (0x01) is read/write, reset 0x00. All eight stored bits drive `dut_sel_o[7:0]` and read back unchanged. | RTL 14–19, 108, 121, 145, 159 | `reset_mid_frame`, `dut_sel_pins` and `dut_sel_readback` cover reset, walking ones, 0xFF and 0x00. |
| REG6 | `RF_ID` (0x02) is read-only. It reads 0x52 from reset onward. Writes have no effect. | RTL 14–19, 109, 143–147 | `rf_id` checks before and after the sweep. `unmapped_write` includes 0x02. |
| REG7 | Unmapped addresses 0x03–0x7F read 0x00. | RTL 110 | All addresses swept. `unmapped_reads_return_ff` → `unmapped_read`. |
| REG8 | Writes to 0x03–0x7F change no register. | RTL 143–147 | All addresses swept. `write_0x40_hits_rf_ctrl` → `unmapped_write`. |

## T1 disposition

Item 5 still needs [ratification](../README.md), setup and hold results per
corner and bit-exact functional results per test. The bench alone supplies
no such signoff.

For item 6, **all rows are nonstatistical**. None requires Monte Carlo evidence.

- C1 compares two clock rates. C2 checks timing bounds at specified process,
  voltage and temperature corners. Neither estimates a population distribution.
- C3 specifies flop connections and edge detection. It makes no claim about
  the probability of metastability.
- S1–S7 and M1–M6 specify exact bit sequences, state transitions and Boolean
  output values for a given sequence of input edges.
- REG1–REG8 specify deterministic reset states, address decoding, access rights
  and bit values.

A future digital `not_applicable` verdict requires a ratified spec and a
committed rationale accounting for every row, with content hashes binding
both the spec and the rationale. [Items 5 and 6](../../signoff/README.md#unresolved-checks)
remain `unmet` / `no_evidence`.
