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
//   | 0x01 | DUT_SEL | R/W | 0x00  | Unified 8-bit RF DUT / osc / substrate selector |
//   | 0x02 | RF_ID   | R   | 0x52  | 'R' (0x52) silicon signature for gf180-rf-char  |
//
// `DUT_SEL[7:0]` decode inside `rf_char_block` (Slot A v2 & backward-compatible Slot B v3):
//   - Per-DUT 1:1 CBCM mode (`DUT_SEL[7] == 1'b0`, `0x00..0x7F`; parked OFF for `0x80..0xFF`):
//       `0x00..0x03`: `RF-S` MOSCAPs (`s3_10, s3_25, s6_10, s6_25`)
//       `0x04..0x07`: `RF-V` accumulation varactors (`vn10, vn40, vn6, vp3`)
//       `0x08..0x0C`: `RF-R` unsalicided resistors (`ppolyf_u, ppolyf_u_1k, npolyf_u, nplus_u, pplus_u`)
//       `0x0E`:       `RF-L` `dC_ref` MIM replica
//       `0x10..0x17`: `RF-T` `nfet_03v3` (8 CBCM geometries)
//       `0x18..0x19`: Slot B `60x60 um` ESD-clamped bondpad & standalone ESD witness (`pad_esd_60x60, esd_only_witness`)
//       `0x20..0x29`: `RF-T` `pfet_03v3` (10 CBCM geometries)
//       `0x30..0x37`: `RF-T` `nfet_06v0` (8 CBCM geometries)
//       `0x40..0x49`: `RF-T` `pfet_06v0` (10 CBCM geometries)
//       `0x50..0x59`: `RF-T` `nfet_06v0_nvt` (10 CBCM geometries)
//       `0x60..0x6F`: Slot B 1-sided vs. 2-sided gate-contact `R_g` split (`16` CBCM geometries; `--include-ldmos` on Slot A)
//       `0x70..0x7F`: Slot B OpenRCX `M2..M5` `1x/2x/4x` combs (`0x70..0x7B`), ILD overlap plates (`0x7C..0x7E`), & `pad_bare_60x60` (`0x7F`)
//   - Oscillator mux & `RF-SUB` per-pair mode (`DUT_SEL[5]=DIV4_EN`, `DUT_SEL[4:0]=CH_SEL`):
//       `DUT_SEL[7:6] == 2'b00`: `RF-L` (`ch 0..5`) & `RF-V` VCO (`ch 6`) enabled when `MEAS_EN=1`
//       `DUT_SEL[7:6] == 2'b01`: `RF-TL` 8 loaded + 1 ref rings (`ch 8..16`) enabled when `MEAS_EN=1`
//       `DUT_SEL[7:6] == 2'b10`: `RF-T` 15 `K=1` rings (`ch 17..31`) enabled when `MEAS_EN=1`
//       `DUT_SEL[7:6] == 2'b11, DUT_SEL[4:3] == 2'b00` (`0xC0..0xC7` / `0xE0..0xE7`):
//                                `RF-SUB` individual pair `k = DUT_SEL[2:0]` (`0..7`: `b50..b500, i50..i500`)
//                                victim detector selected onto `sub_det_out` (`MEAS_EN=0` dark baseline;
//                                `MEAS_EN=1` drives pair `k` aggressor & `/32` `ch 7` at `0xC7`/`0xE7`)
//       `DUT_SEL[7:6] == 2'b11, DUT_SEL[4:3] != 2'b00` (`0xC8..0xD8` direct / `0xE8..0xF8` `/4`, Slot B Page 1):
//                                `0xC8..0xCB`: Extended `RF-L` `L9_pgs_ref, L10_pgs, L7_din140, L8_sym_din180` (`/32`)
//                                `0xCC..0xD5`: Extended 1-sided vs. 2-sided `R_g` `K=1` rings (`8` loaded + `2` ref)
//                                `0xD6..0xD8`: Extended `1.0 mm` & `3.0 mm` stacked `M4+Via4+M5` shielded-TL `K=1` rings + `1` ref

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
