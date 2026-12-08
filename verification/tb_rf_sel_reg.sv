// SPDX-License-Identifier: Apache-2.0
//
// Self-checking Mode-0 16-bit SPI testbench for `rtl/rf_sel_reg.sv` (`CS_N_RF`, south 13).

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

    task automatic check(input bit cond, input string msg);
        if (!cond) begin
            $display("FAIL: %s", msg);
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
            check(miso_o === 1'b0, "SPI_MISO drove non-zero bit during command phase, CS_N_RF fall, or write frame");
        end
    end

    // Mode-0 16-bit SPI transaction (f_SCLK = 1.25 MHz => f_clk / f_SCLK = 20 >= 8x oversampling)
    task automatic spi_xfer16(
        input  logic [15:0] tx,
        output logic [7:0]  rx_low
    );
        integer i;
        begin
            rx_low           = 8'h00;
            expect_miso_zero = 1'b1; // command byte (and entire frame if tx[15]==1 write) must keep MISO==0
            spi_sclk         = 1'b0;
            spi_mosi         = tx[15];
            spi_cs_n         = 1'b0;
            repeat (10) @(posedge clk);

            for (i = 15; i >= 0; i = i - 1) begin
                spi_mosi = tx[i];
                repeat (10) @(posedge clk);
                spi_sclk = 1'b1; // rising edge: slave samples MOSI
                if (i < 8) begin
                    check(miso_oe === 1'b1, "miso_oe must be active while CS_N_RF is low");
                    rx_low[i] = miso_o;
                    if (tx[15]) begin
                        check(miso_o === 1'b0, "Write frame (RW=1) must hold SPI_MISO == 0 across bits 8..15");
                    end
                end
                repeat (10) @(posedge clk);
                if (i == 8 && !tx[15]) begin
                    // Read frame (`RW == 0`) begins shifting readback data on bit 8 falling edge
                    expect_miso_zero = 1'b0;
                end
                spi_sclk = 1'b0; // falling edge: slave shifts MISO
            end

            repeat (10) @(posedge clk);
            spi_cs_n         = 1'b1;
            expect_miso_zero = 1'b1;
            #1;
            check(miso_oe === 1'b0, "miso_oe must release combinationally when CS_N_RF rises");
            repeat (8) @(posedge clk);
        end
    endtask

    logic [7:0] rbyte;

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
        check(miso_oe === 1'b0, "miso_oe low after reset");
        check({cal_en_o, ro6v0_en_o, ro3v3_en_o, meas_en_o} === 4'h0, "ctrl outputs 0 after reset");
        check(dut_sel_o === 8'h00, "dut_sel 0 after reset");

        // 2. Read RF_ID (0x02) -> must return 8'h52 ('R')
        spi_xfer16({1'b0, 7'h02, 8'h00}, rbyte);
        check(rbyte === 8'h52, $sformatf("RF_ID expected 0x52, got 0x%02x", rbyte));

        // 3. Write RF_CTRL (0x00) = 0x07 (MEAS_EN | RO3V3_EN | RO6V0_EN) & verify readback (LSB == 1!)
        spi_xfer16({1'b1, 7'h00, 8'h07}, rbyte);
        check(rbyte === 8'h00, $sformatf("Write frame to 0x00 must return MISO 0x00, got 0x%02x", rbyte));
        check({cal_en_o, ro6v0_en_o, ro3v3_en_o, meas_en_o} === 4'b0111, "RF_CTRL outputs updated on CS_N_RF rise");
        spi_xfer16({1'b0, 7'h00, 8'h00}, rbyte);
        check(rbyte === 8'h07, $sformatf("RF_CTRL readback expected 0x07, got 0x%02x", rbyte));

        // 4. Immediately after LSB==1 read (0x07), assert CS_N_RF fall (`R2` regression) + write DUT_SEL (0x01) = 0xA5 (`R1` regression on non-zero reg)
        spi_xfer16({1'b1, 7'h01, 8'hA5}, rbyte);
        check(rbyte === 8'h00, $sformatf("Write frame to 0x01 must return MISO 0x00, got 0x%02x", rbyte));
        check(dut_sel_o === 8'hA5, "DUT_SEL output updated to 0xA5");
        spi_xfer16({1'b0, 7'h01, 8'h00}, rbyte);
        check(rbyte === 8'hA5, $sformatf("DUT_SEL readback expected 0xA5, got 0x%02x", rbyte));

        // 5. Formal R1/R2 regressions: after LSB==1 read (0xA5), send write frames to read-only RF_ID (0x8200) and non-zero DUT_SEL (0x81A5)
        spi_xfer16({1'b1, 7'h02, 8'h00}, rbyte);
        check(rbyte === 8'h00, $sformatf("Write frame 0x8200 to RF_ID must hold MISO 0x00, got 0x%02x", rbyte));
        check(dut_sel_o === 8'hA5, "Write to read-only RF_ID must not alter DUT_SEL");
        spi_xfer16({1'b1, 7'h01, 8'h3C}, rbyte);
        check(rbyte === 8'h00, $sformatf("Write frame to non-zero DUT_SEL must hold MISO 0x00, got 0x%02x", rbyte));
        check(dut_sel_o === 8'h3C, "DUT_SEL updated to 0x3C");

        // 6. Aborted 10-bit frame must NOT overwrite DUT_SEL
        expect_miso_zero = 1'b1;
        spi_cs_n = 1'b0;
        repeat (8) @(posedge clk);
        repeat (10) begin
            spi_mosi = 1'b1;
            repeat (10) @(posedge clk);
            spi_sclk = 1'b1;
            repeat (10) @(posedge clk);
            spi_sclk = 1'b0;
        end
        spi_cs_n = 1'b1;
        repeat (8) @(posedge clk);
        check(dut_sel_o === 8'h3C, "Aborted <16-bit SPI frame must not commit");

        $display("PASS: tb_rf_sel_reg verified reset, tri-state, RF_ID, writes, readbacks, R1 write-zero MISO, R2 CS_N_RF fall glitch-free MISO, and abort immunity");
        $finish;
    end

endmodule

`default_nettype wire
