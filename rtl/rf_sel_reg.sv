// SPDX-License-Identifier: Apache-2.0
//
// rf_sel_reg: Mode-0 16-bit SPI control register for gf180-rf-char (`CS_N_RF`, south 13).
//
// Reuses the 16-bit Mode-0 SPI framing and double-flop oversampled CDC pattern of
// `gf180-ws-run3/src/spi_reg_bridge.sv` and `gf180-antifuse` (`spec/0002-reuse.md`):
//   - Frame: `{RW, ADDR[6:0], DATA[7:0]}` (`RW=1` write on CS_N_RF rising edge,
//     `RW=0` readback on SPI_MISO; `miso_oe` strictly 0 when `spi_cs_n == 1`).
//   - Connects to `rf_char_block` static control enables (`ro3v3_en`, `ro6v0_en`,
//     `dut_sel[7:0]`, `meas_en`, `cal_en`), while `cbcm_phi1`/`cbcm_phi2` come from
//     `chip_core.i_cbcm_drive` and `ro3v3_out`/`ro6v0_out` feed
//     `chip_core.i_freq_counter.osc_in[2:1]`.
//
// Register map:
//   | Addr | Name    | R/W | Reset | Description                                     |
//   |------|---------|-----|-------|-------------------------------------------------|
//   | 0x00 | RF_CTRL | R/W | 0x00  | [0]=MEAS_EN, [1]=RO3V3_EN, [2]=RO6V0_EN, [3]=CAL|
//   | 0x01 | DUT_SEL | R/W | 0x00  | [7:0]=local structure / defect-section index    |
//   | 0x02 | RF_ID   | R   | 0x52  | 'R' (0x52) silicon signature for rf-char MVP v1 |

`default_nettype none

module rf_sel_reg (
    input  wire       clk,        // 25 MHz die clock
    input  wire       rst_n,      // synchronous active-low reset

    input  wire       spi_sclk,   // shared SPI_SCLK (south 5)
    input  wire       spi_mosi,   // shared SPI_MOSI (south 6)
    input  wire       spi_cs_n,   // dedicated CS_N_RF (south 13, bidir[9])
    output wire       miso_o,     // shared SPI_MISO data (south 7)
    output wire       miso_oe,    // shared SPI_MISO output enable

    output wire       meas_en_o,
    output wire       ro3v3_en_o,
    output wire       ro6v0_en_o,
    output wire       cal_en_o,
    output wire [7:0] dut_sel_o
);

    localparam [6:0] ADDR_RF_CTRL = 7'h00;
    localparam [6:0] ADDR_DUT_SEL = 7'h01;
    localparam [6:0] ADDR_RF_ID   = 7'h02;

    (* ASYNC_REG = "TRUE" *) logic [2:0] sclk_sync;
    (* ASYNC_REG = "TRUE" *) logic [2:0] csn_sync;
    (* ASYNC_REG = "TRUE" *) logic [1:0] mosi_sync;

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            sclk_sync <= 3'b000;
            csn_sync  <= 3'b111;
            mosi_sync <= 2'b00;
        end else begin
            sclk_sync <= {sclk_sync[1:0], spi_sclk};
            csn_sync  <= {csn_sync[1:0],  spi_cs_n};
            mosi_sync <= {mosi_sync[0],   spi_mosi};
        end
    end

    wire csn_active = ~csn_sync[1];
    wire csn_fall   =  csn_sync[2] & ~csn_sync[1];
    wire csn_rise   = ~csn_sync[2] &  csn_sync[1];
    wire sclk_rise  = ~sclk_sync[2] & sclk_sync[1];
    wire sclk_fall  =  sclk_sync[2] & ~sclk_sync[1];

    logic [15:0] shreg_in;
    logic [7:0]  shreg_out;
    logic [4:0]  bit_cnt;
    logic        miso_q;

    logic [3:0]  ctrl_q;
    logic [7:0]  dut_sel_q;

    function automatic [7:0] read_mux(
        input logic [6:0] addr,
        input logic [3:0] ctrl,
        input logic [7:0] sel
    );
        case (addr)
            ADDR_RF_CTRL: read_mux = {4'b0000, ctrl};
            ADDR_DUT_SEL: read_mux = sel;
            ADDR_RF_ID:   read_mux = 8'h52;
            default:      read_mux = 8'h00;
        endcase
    endfunction

    always_ff @(posedge clk) begin
        if (!rst_n) begin
            shreg_in  <= 16'h0000;
            shreg_out <= 8'h00;
            bit_cnt   <= 5'd0;
            miso_q    <= 1'b0;
            ctrl_q    <= 4'h0;
            dut_sel_q <= 8'h00;
        end else begin
            if (csn_fall) begin
                bit_cnt   <= 5'd0;
                shreg_in  <= 16'h0000;
                shreg_out <= 8'h00;
                miso_q    <= 1'b0;
            end else if (csn_active) begin
                if (sclk_rise && bit_cnt < 5'd16) begin
                    shreg_in <= {shreg_in[14:0], mosi_sync[1]};
                    bit_cnt  <= bit_cnt + 5'd1;
                    if (bit_cnt == 5'd7) begin
                        shreg_out <= shreg_in[6] ? 8'h00 : read_mux({shreg_in[5:0], mosi_sync[1]}, ctrl_q, dut_sel_q);
                    end
                end
                if (sclk_fall && bit_cnt >= 5'd8 && bit_cnt <= 5'd15) begin
                    miso_q    <= shreg_out[7];
                    shreg_out <= {shreg_out[6:0], 1'b0};
                end
            end else begin
                miso_q <= 1'b0;
                if (csn_rise && bit_cnt == 5'd16 && shreg_in[15]) begin
                    case (shreg_in[14:8])
                        ADDR_RF_CTRL: ctrl_q    <= shreg_in[3:0];
                        ADDR_DUT_SEL: dut_sel_q <= shreg_in[7:0];
                        default: ;
                    endcase
                end
            end
        end
    end

    assign miso_o     = miso_q;
    assign miso_oe    = ~spi_cs_n & csn_active;
    assign meas_en_o  = ctrl_q[0];
    assign ro3v3_en_o = ctrl_q[1];
    assign ro6v0_en_o = ctrl_q[2];
    assign cal_en_o   = ctrl_q[3];
    assign dut_sel_o  = dut_sel_q;

endmodule

`default_nettype wire
