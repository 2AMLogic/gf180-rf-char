// SPDX-License-Identifier: Apache-2.0
//
// Self-checking Mode-0 16-bit SPI testbench for `rtl/rf_sel_reg.sv` (`CS_N_RF`, south 13).
//
// Every check carries a stable tag and fails as `FAIL: <tag>: <detail>`.
// `verification/test_rf_sel_reg_faults.py` injects one fault at a time into a copy of the
// RTL and requires the first `FAIL:` line to name the check that covers that fault
// (issue #77), so a tag is part of this file's contract: rename one together with the
// `caught_by` of the faults that name it there.

`timescale 1ns/1ps
`default_nettype none

module tb_rf_sel_reg;

    logic       clk;
    logic       rst_n;
    logic       spi_sclk;
    logic       spi_mosi;
    logic       spi_cs_n;
    wire        miso_o;
    wire        miso_oe;
    wire        meas_en_o;
    wire        ro3v3_en_o;
    wire        ro6v0_en_o;
    wire        cal_en_o;
    wire [7:0]  dut_sel_o;

    rf_sel_reg dut (
        .clk        (clk),
        .rst_n      (rst_n),
        .spi_sclk   (spi_sclk),
        .spi_mosi   (spi_mosi),
        .spi_cs_n   (spi_cs_n),
        .miso_o     (miso_o),
        .miso_oe    (miso_oe),
        .meas_en_o  (meas_en_o),
        .ro3v3_en_o (ro3v3_en_o),
        .ro6v0_en_o (ro6v0_en_o),
        .cal_en_o   (cal_en_o),
        .dut_sel_o  (dut_sel_o)
    );

    // 25 MHz die clock (40 ns period)
    initial clk = 1'b0;
    always #20 clk = ~clk;

`ifdef RF_SEL_SDF_PROBE
    // Measure a routed clock branch between pins, excluding buffer delay.
    initial begin
        realtime launch;
        @(posedge clk);
        @(posedge dut.clkbuf_0_clk.Z);
        launch = $realtime;
        @(posedge dut.clkbuf_2_0__f_clk.I);
        $display("Clock wire (ps): %0d", $rtoi(1000 * ($realtime - launch) + 0.5));
    end

    // Observe the first complete frame independently of the #1 release
    // checks. The runner compares this interval with the annotated NOR arc.
    initial begin
        realtime cs_rise;
        @(negedge spi_cs_n);
        @(posedge spi_cs_n);
        cs_rise = $realtime;
        @(negedge miso_oe);
        $display("MISO release (ps): %0d", $rtoi(1000 * ($realtime - cs_rise) + 0.5));
    end

    // Time the first rise and fall of DUT_SEL[2]'s load mux after its select
    // rises. OpenSTA writes these two arcs in different SDF entries.
    realtime  select_rise;
    bit [1:0] select_seen = 2'b00;
    always @(posedge dut._176_.S) select_rise = $realtime;
    always @(posedge dut._176_.Z or negedge dut._176_.Z) begin
        if (rst_n && dut._176_.S === 1'b1 && !select_seen[dut._176_.Z]) begin
            select_seen[dut._176_.Z] = 1'b1;
            $display("Select to Z=%0d (ps): %0d", dut._176_.Z, $rtoi(1000 * ($realtime - select_rise) + 0.5));
        end
    end
`endif

    wire [3:0] ctrl_pins = {cal_en_o, ro6v0_en_o, ro3v3_en_o, meas_en_o};

    integer      i;
    logic [7:0]  addr;
    logic [3:0]  exp;
    logic [7:0]  exp8;
    logic [15:0] frame16;
    logic [7:0]  rbyte;

    task automatic check(input bit cond, input string tag, input string msg);
        if (!cond) begin
            $display("FAIL: %s: %s", tag, msg);
            $fatal(1);
        end
    endtask

    // Continuous bus-cleanliness monitor (`R1` write-frame MISO==0 & `R2` CS_N_RF fall glitch-free):
    // While `expect_miso_zero` is asserted (throughout the entire command byte of every frame,
    // including the first 40 ns cycle when `miso_oe` asserts on `CS_N_RF` fall, and throughout
    // bits 8..15 of every write frame `RW == 1`), `miso_o` must NEVER be non-zero while `miso_oe` is active.
    bit expect_miso_zero;
    always @(posedge clk or negedge clk) begin
        #1;
        if (rst_n && miso_oe === 1'b1 && expect_miso_zero) begin
            check(miso_o === 1'b0, "miso_clean", "SPI_MISO drove non-zero bit during command phase, CS_N_RF fall, or write frame");
        end
    end

    // Mode-0 SPI frame of `nbits` clocks, MSB first: `tx[nbits-1]` is `RW`, then `ADDR[6:0]`
    // and `DATA[7:0]`; a frame longer than 16 clocks carries its extra clocks in the low bits of
    // `tx` (f_SCLK = 1.25 MHz => f_clk / f_SCLK = 20 >= 8x oversampling). `rx` samples MISO on
    // the rising edges of clocks 9..16, as a Mode-0 master does.
    task automatic spi_frame(
        input  int          nbits,
        input  logic [31:0] tx,
        output logic [7:0]  rx
    );
        integer k;
        integer idx;
        begin
            rx               = 8'h00;
            expect_miso_zero = 1'b1; // command byte (and the entire frame when tx[nbits-1]==1, a write) must keep MISO==0
            spi_sclk         = 1'b0;
            spi_mosi         = tx[nbits-1];
            spi_cs_n         = 1'b0;
            repeat (10) @(posedge clk);

            for (k = 1; k <= nbits; k = k + 1) begin
                idx = nbits - k; // index of `tx` sent on clock k
                spi_mosi = tx[idx];
                repeat (10) @(posedge clk);
                spi_sclk = 1'b1; // rising edge: slave samples MOSI
                if (k >= 9 && k <= 16) begin
                    check(miso_oe === 1'b1, "miso_oe", "miso_oe must be active while CS_N_RF is low");
                    rx[16-k] = miso_o;
                    if (tx[nbits-1]) begin
                        check(miso_o === 1'b0, "write_miso_zero", $sformatf("Write frame (RW=1) must hold SPI_MISO == 0 across the data byte (clock %0d reads %b)", k, miso_o));
                    end
                end
                repeat (10) @(posedge clk);
                if (k == 8 && !tx[nbits-1]) begin
                    // Read frame (`RW == 0`) begins shifting readback data on bit 8 falling edge
                    expect_miso_zero = 1'b0;
                end
                spi_sclk = 1'b0; // falling edge: slave shifts MISO
            end

            repeat (10) @(posedge clk);
            spi_cs_n         = 1'b1;
            expect_miso_zero = 1'b1;
            #1;
            check(miso_oe === 1'b0, "miso_oe", "miso_oe must release combinationally when CS_N_RF rises");
            repeat (8) @(posedge clk);
        end
    endtask

    // The nominal 16-bit transaction
    task automatic spi_xfer16(
        input  logic [15:0] tx,
        output logic [7:0]  rx_low
    );
        begin
            spi_frame(16, tx, rx_low);
        end
    endtask

    // One SCLK pulse with MOSI held at `mosi_bit` (half period = 10 clk)
    task automatic sclk_pulse(input logic mosi_bit);
        begin
            spi_mosi = mosi_bit;
            repeat (10) @(posedge clk);
            spi_sclk = 1'b1;
            repeat (10) @(posedge clk);
            spi_sclk = 1'b0;
        end
    endtask

    // Write `RF_CTRL` = `val`, then require the pins and the readback to follow
    task automatic ctrl_write_check(input logic [3:0] val, input string what);
        logic [7:0] rb;
        begin
            spi_xfer16({1'b1, 7'h00, 4'h0, val}, rb);
            check(ctrl_pins === val, "ctrl_pins",
                  $sformatf("%s: RF_CTRL write 0x%02x, expected {CAL,RO6V0,RO3V3,MEAS}=%b, got %b", what, {4'h0, val}, val, ctrl_pins));
            spi_xfer16({1'b0, 7'h00, 8'h00}, rb);
            check(rb === {4'h0, val}, "ctrl_readback",
                  $sformatf("%s: RF_CTRL readback expected 0x%02x, got 0x%02x", what, {4'h0, val}, rb));
        end
    endtask

    // Write `DUT_SEL` = `val`, then require the pins and the readback to follow
    task automatic dut_write_check(input logic [7:0] val, input string what);
        logic [7:0] rb;
        begin
            spi_xfer16({1'b1, 7'h01, val}, rb);
            check(dut_sel_o === val, "dut_sel_pins",
                  $sformatf("%s: DUT_SEL write 0x%02x, got 0x%02x", what, val, dut_sel_o));
            spi_xfer16({1'b0, 7'h01, 8'h00}, rb);
            check(rb === val, "dut_sel_readback",
                  $sformatf("%s: DUT_SEL readback expected 0x%02x, got 0x%02x", what, val, rb));
        end
    endtask

    initial begin
        rst_n            = 1'b0;
        expect_miso_zero = 1'b1;
        spi_sclk         = 1'b0;
        spi_mosi         = 1'b0;
        spi_cs_n         = 1'b1;

        repeat (6) @(posedge clk);
        rst_n = 1'b1;
        repeat (6) @(posedge clk);

        // 1. Reset state & tri-state check
        check(miso_oe === 1'b0, "reset_state", "miso_oe low after reset");
        check(ctrl_pins === 4'h0, "reset_state", "ctrl outputs 0 after reset");
        check(dut_sel_o === 8'h00, "reset_state", "dut_sel 0 after reset");

        // 2. Read RF_ID (0x02) -> must return 8'h52 ('R')
        spi_xfer16({1'b0, 7'h02, 8'h00}, rbyte);
        check(rbyte === 8'h52, "rf_id", $sformatf("RF_ID expected 0x52, got 0x%02x", rbyte));

        // 3. Write RF_CTRL (0x00) = 0x07 (MEAS_EN | RO3V3_EN | RO6V0_EN) & verify readback (LSB == 1!)
        spi_xfer16({1'b1, 7'h00, 8'h07}, rbyte);
        check(rbyte === 8'h00, "write_miso_zero", $sformatf("Write frame to 0x00 must return MISO 0x00, got 0x%02x", rbyte));
        check(ctrl_pins === 4'b0111, "ctrl_pins", "RF_CTRL write 0x07: outputs must update on CS_N_RF rise");
        spi_xfer16({1'b0, 7'h00, 8'h00}, rbyte);
        check(rbyte === 8'h07, "ctrl_readback", $sformatf("RF_CTRL readback expected 0x07, got 0x%02x", rbyte));

        // 4. Immediately after LSB==1 read (0x07), assert CS_N_RF fall (`R2` regression) + write DUT_SEL (0x01) = 0xA5 (`R1` regression on non-zero reg)
        spi_xfer16({1'b1, 7'h01, 8'hA5}, rbyte);
        check(rbyte === 8'h00, "write_miso_zero", $sformatf("Write frame to 0x01 must return MISO 0x00, got 0x%02x", rbyte));
        check(dut_sel_o === 8'hA5, "dut_sel_pins", "DUT_SEL output updated to 0xA5");
        spi_xfer16({1'b0, 7'h01, 8'h00}, rbyte);
        check(rbyte === 8'hA5, "dut_sel_readback", $sformatf("DUT_SEL readback expected 0xA5, got 0x%02x", rbyte));

        // 5. Formal R1/R2 regressions: after LSB==1 read (0xA5), send write frames to read-only RF_ID (0x8200) and non-zero DUT_SEL (0x81A5)
        spi_xfer16({1'b1, 7'h02, 8'h00}, rbyte);
        check(rbyte === 8'h00, "write_miso_zero", $sformatf("Write frame 0x8200 to RF_ID must hold MISO 0x00, got 0x%02x", rbyte));
        check(dut_sel_o === 8'hA5, "dut_sel_pins", "Write to read-only RF_ID must not alter DUT_SEL");
        spi_xfer16({1'b1, 7'h01, 8'h3C}, rbyte);
        check(rbyte === 8'h00, "write_miso_zero", $sformatf("Write frame to non-zero DUT_SEL must hold MISO 0x00, got 0x%02x", rbyte));
        check(dut_sel_o === 8'h3C, "dut_sel_pins", "DUT_SEL updated to 0x3C");

        // 6. Frames shorter than 16 clocks must not commit: the `R1` 10-clock abort, a
        //    command-byte-only write (8 clocks) and the boundary one bit short (15), each a
        //    truncation of a write that would set DUT_SEL = 0xFF
        frame16 = {1'b1, 7'h01, 8'hFF};
        spi_frame(10, frame16[15:6], rbyte);
        check(ctrl_pins === 4'h7 && dut_sel_o === 8'h3C, "short_frame", $sformatf("10-clock frame must not commit, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));
        spi_frame(8, frame16[15:8], rbyte);
        check(ctrl_pins === 4'h7 && dut_sel_o === 8'h3C, "short_frame", $sformatf("8-clock frame must not commit, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));
        spi_frame(15, frame16[15:1], rbyte);
        check(ctrl_pins === 4'h7 && dut_sel_o === 8'h3C, "short_frame", $sformatf("15-clock frame must not commit, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));

        // 7. Every `RF_CTRL` and `DUT_SEL` output bit on its own, in both directions: a walking
        //    one, a walking zero, all ones and all zeros, each checked on the pins and read back
        for (i = 0; i < 4; i = i + 1) begin
            exp = 4'h1 << i;
            ctrl_write_check(exp, "RF_CTRL walking one");
        end
        for (i = 0; i < 4; i = i + 1) begin
            exp = ~(4'h1 << i);
            ctrl_write_check(exp, "RF_CTRL walking zero");
        end
        ctrl_write_check(4'hF, "RF_CTRL all ones");
        ctrl_write_check(4'h0, "RF_CTRL all zeros");
        for (i = 0; i < 8; i = i + 1) begin
            exp8 = 8'h1 << i;
            dut_write_check(exp8, "DUT_SEL walking one");
        end
        dut_write_check(8'hFF, "DUT_SEL all ones");
        dut_write_check(8'h00, "DUT_SEL all zeros");

        // 8. Unmapped addresses: reads return 0x00 and writes change nothing. Exhaustive over the
        //    7-bit space outside {RF_CTRL, DUT_SEL, RF_ID}, which includes every address that
        //    differs from a real register only in the upper bits (0x40..0x42, 0x20..0x22, ...);
        //    0x02 (read-only RF_ID) is swept by the writes as well.
        ctrl_write_check(4'h9, "unmapped-address baseline");
        dut_write_check(8'h3C, "unmapped-address baseline");
        for (addr = 8'd3; addr < 8'd128; addr = addr + 8'd1) begin
            spi_xfer16({1'b0, addr[6:0], 8'h00}, rbyte);
            check(rbyte === 8'h00, "unmapped_read", $sformatf("Read of unmapped address 0x%02x returned 0x%02x, expected 0x00", addr, rbyte));
        end
        for (addr = 8'd2; addr < 8'd128; addr = addr + 8'd1) begin
            spi_xfer16({1'b1, addr[6:0], 8'hA5}, rbyte);
            check(ctrl_pins === 4'h9 && dut_sel_o === 8'h3C, "unmapped_write", $sformatf("Write of 0xA5 to unmapped or read-only address 0x%02x changed RF_CTRL to 0x%01x / DUT_SEL to 0x%02x, expected 0x9 / 0x3c", addr, ctrl_pins, dut_sel_o));
        end
        spi_xfer16({1'b0, 7'h00, 8'h00}, rbyte);
        check(rbyte === 8'h09, "ctrl_readback", $sformatf("RF_CTRL readback expected 0x09 after the unmapped-address sweep, got 0x%02x", rbyte));
        spi_xfer16({1'b0, 7'h01, 8'h00}, rbyte);
        check(rbyte === 8'h3C, "dut_sel_readback", $sformatf("DUT_SEL readback expected 0x3c after the unmapped-address sweep, got 0x%02x", rbyte));
        spi_xfer16({1'b0, 7'h02, 8'h00}, rbyte);
        check(rbyte === 8'h52, "rf_id", $sformatf("RF_ID expected 0x52 after the unmapped-address sweep, got 0x%02x", rbyte));

        // 9. Frames longer than 16 clocks: a write commits from its first 16 clocks on CS_N_RF
        //    rise and the later clocks are ignored. In the 24-clock write the trailing byte would
        //    land in DUT_SEL (its address is DATA[6:0] of the real frame) had the shift register
        //    kept shifting past 16 clocks.
        spi_frame(17, {1'b1, 7'h00, 8'h0F, 1'b1}, rbyte);
        check(ctrl_pins === 4'hF && dut_sel_o === 8'h3C, "long_frame", $sformatf("17-clock frame must commit RF_CTRL = 0xf and nothing else, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));
        spi_frame(24, {1'b1, 7'h00, 8'h81, 8'hA5}, rbyte);
        check(ctrl_pins === 4'h1 && dut_sel_o === 8'h3C, "long_frame", $sformatf("24-clock frame must commit RF_CTRL = 0x1 and ignore its trailing byte, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));
        spi_xfer16({1'b0, 7'h00, 8'h00}, rbyte);
        check(rbyte === 8'h01, "long_frame", $sformatf("RF_CTRL readback expected 0x01 after the 24-clock frame, got 0x%02x", rbyte));
        spi_frame(24, {1'b0, 7'h02, 8'h00, 8'h00}, rbyte);
        check(rbyte === 8'h52, "long_frame", $sformatf("24-clock read of RF_ID expected 0x52, got 0x%02x", rbyte));

        // 10. Reset in the middle of a frame with CS_N_RF held low through reset release: the
        //     registers read 0, and the rest of the interrupted frame (fewer than 16 clocks once
        //     the bit counter restarts on the re-detected CS_N_RF fall) must not commit. The next
        //     frame after it must commit as usual.
        frame16 = {1'b1, 7'h01, 8'hFF}; // a write that would set DUT_SEL = 0xFF
        expect_miso_zero = 1'b1;
        spi_sclk         = 1'b0;
        spi_mosi         = frame16[15];
        spi_cs_n         = 1'b0;
        repeat (10) @(posedge clk);
        for (i = 15; i >= 6; i = i - 1) begin
            sclk_pulse(frame16[i]); // the first 10 of its 16 clocks
        end
        @(negedge clk); rst_n = 1'b0; // synchronous reset, driven off the clock edge
        repeat (4) @(posedge clk);
        @(negedge clk); rst_n = 1'b1;
        repeat (6) @(posedge clk);
        check(ctrl_pins === 4'h0 && dut_sel_o === 8'h00, "reset_mid_frame", $sformatf("registers must read 0 after a mid-frame reset, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));
        for (i = 5; i >= 0; i = i - 1) begin
            sclk_pulse(frame16[i]); // the 6 remaining clocks of the interrupted frame
        end
        repeat (10) @(posedge clk);
        spi_cs_n = 1'b1;
        #1;
        check(miso_oe === 1'b0, "miso_oe", "miso_oe must release combinationally when CS_N_RF rises");
        repeat (8) @(posedge clk);
        check(ctrl_pins === 4'h0 && dut_sel_o === 8'h00, "reset_mid_frame", $sformatf("the remaining clocks of an interrupted frame must not commit, got RF_CTRL 0x%01x DUT_SEL 0x%02x", ctrl_pins, dut_sel_o));
        spi_xfer16({1'b0, 7'h00, 8'h00}, rbyte);
        check(rbyte === 8'h00, "reset_mid_frame", $sformatf("RF_CTRL readback expected 0x00 after the mid-frame reset, got 0x%02x", rbyte));
        spi_xfer16({1'b0, 7'h01, 8'h00}, rbyte);
        check(rbyte === 8'h00, "reset_mid_frame", $sformatf("DUT_SEL readback expected 0x00 after the mid-frame reset, got 0x%02x", rbyte));
        ctrl_write_check(4'h9, "first RF_CTRL write after the mid-frame reset");
        dut_write_check(8'h5A, "first DUT_SEL write after the mid-frame reset");

        $display("PASS: tb_rf_sel_reg verified reset, tri-state, RF_ID, writes, readbacks, RF_CTRL/DUT_SEL per-bit walking patterns, unmapped-address immunity, R1 write-zero MISO, R2 CS_N_RF fall glitch-free MISO, <16-clock abort immunity, >16-clock frame truncation, and mid-frame reset");
        $finish;
    end

endmodule

`default_nettype wire
