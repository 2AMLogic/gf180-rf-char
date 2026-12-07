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

    // Mode-0 16-bit SPI transaction (f_SCLK = 1.25 MHz => f_clk / f_SCLK = 20 >= 8x oversampling)
    task automatic spi_xfer16(
        input  logic [15:0] tx,
        output logic [7:0]  rx_low
    );
        integer i;
        begin
            rx_low   = 8'h00;
            spi_sclk = 1'b0;
            spi_mosi = tx[15];
            spi_cs_n = 1'b0;
            repeat (10) @(posedge clk);

            for (i = 15; i >= 0; i = i - 1) begin
                spi_mosi = tx[i];
                repeat (10) @(posedge clk);
                spi_sclk = 1'b1; // rising edge: slave samples MOSI
                if (i < 8) begin
                    check(miso_oe === 1'b1, "miso_oe must be active while CS_N_RF is low");
                    rx_low[i] = miso_o;
                end
                repeat (10) @(posedge clk);
                spi_sclk = 1'b0; // falling edge: slave shifts MISO
            end

            repeat (10) @(posedge clk);
            spi_cs_n = 1'b1;
            #1;
            check(miso_oe === 1'b0, "miso_oe must release combinationally when CS_N_RF rises");
            repeat (8) @(posedge clk);
        end
    endtask

    logic [7:0] rbyte;

    initial begin
        rst_n    = 1'b0;
        spi_sclk = 1'b0;
        spi_mosi = 1'b0;
        spi_cs_n = 1'b1;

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

        // 3. Write RF_CTRL (0x00) = 0x07 (MEAS_EN | RO3V3_EN | RO6V0_EN) & verify readback
        spi_xfer16({1'b1, 7'h00, 8'h07}, rbyte);
        check({cal_en_o, ro6v0_en_o, ro3v3_en_o, meas_en_o} === 4'b0111, "RF_CTRL outputs updated on CS_N_RF rise");
        spi_xfer16({1'b0, 7'h00, 8'h00}, rbyte);
        check(rbyte === 8'h07, $sformatf("RF_CTRL readback expected 0x07, got 0x%02x", rbyte));

        // 4. Write DUT_SEL (0x01) = 0xA5 & verify readback
        spi_xfer16({1'b1, 7'h01, 8'hA5}, rbyte);
        check(dut_sel_o === 8'hA5, "DUT_SEL output updated to 0xA5");
        spi_xfer16({1'b0, 7'h01, 8'h00}, rbyte);
        check(rbyte === 8'hA5, $sformatf("DUT_SEL readback expected 0xA5, got 0x%02x", rbyte));

        // 5. Aborted 10-bit frame must NOT overwrite DUT_SEL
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
        check(dut_sel_o === 8'hA5, "Aborted <16-bit SPI frame must not commit");

        $display("PASS: tb_rf_sel_reg verified reset, tri-state, RF_ID, writes, readbacks, and abort immunity");
        $finish;
    end

endmodule

`default_nettype wire
