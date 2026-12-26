module rf_sel_reg (cal_en_o,
    clk,
    meas_en_o,
    miso_oe,
    miso_o,
    ro3v3_en_o,
    ro6v0_en_o,
    rst_n,
    spi_cs_n,
    spi_mosi,
    spi_sclk,
    dut_sel_o);
 output cal_en_o;
 input clk;
 output meas_en_o;
 output miso_oe;
 output miso_o;
 output ro3v3_en_o;
 output ro6v0_en_o;
 input rst_n;
 input spi_cs_n;
 input spi_mosi;
 input spi_sclk;
 output [7:0] dut_sel_o;

 wire _000_;
 wire _001_;
 wire _002_;
 wire _003_;
 wire _004_;
 wire _005_;
 wire _006_;
 wire _007_;
 wire _008_;
 wire _009_;
 wire _010_;
 wire _011_;
 wire _012_;
 wire _013_;
 wire _014_;
 wire _015_;
 wire _016_;
 wire _017_;
 wire _018_;
 wire _019_;
 wire _020_;
 wire _021_;
 wire _022_;
 wire _023_;
 wire _024_;
 wire _025_;
 wire _026_;
 wire _027_;
 wire _028_;
 wire _029_;
 wire _030_;
 wire _031_;
 wire _032_;
 wire _033_;
 wire _034_;
 wire _035_;
 wire _036_;
 wire _037_;
 wire _038_;
 wire _039_;
 wire _040_;
 wire _041_;
 wire _042_;
 wire _043_;
 wire _044_;
 wire _045_;
 wire _046_;
 wire _047_;
 wire _048_;
 wire _049_;
 wire _050_;
 wire _051_;
 wire _052_;
 wire _053_;
 wire _054_;
 wire _055_;
 wire _056_;
 wire _057_;
 wire _058_;
 wire _059_;
 wire _060_;
 wire _061_;
 wire _062_;
 wire _063_;
 wire _064_;
 wire _065_;
 wire _066_;
 wire net2;
 wire _068_;
 wire _069_;
 wire clknet_2_0__leaf_clk;
 wire _071_;
 wire _072_;
 wire clknet_2_2__leaf_clk;
 wire _074_;
 wire _075_;
 wire _076_;
 wire _077_;
 wire clknet_0_clk;
 wire _079_;
 wire _080_;
 wire _081_;
 wire _082_;
 wire _083_;
 wire _084_;
 wire _085_;
 wire _086_;
 wire _087_;
 wire _088_;
 wire _089_;
 wire _090_;
 wire _091_;
 wire clknet_2_1__leaf_clk;
 wire _093_;
 wire _094_;
 wire _095_;
 wire _096_;
 wire _097_;
 wire _098_;
 wire _099_;
 wire _100_;
 wire _101_;
 wire _102_;
 wire _103_;
 wire _104_;
 wire _105_;
 wire _106_;
 wire _107_;
 wire _108_;
 wire _109_;
 wire _110_;
 wire _111_;
 wire _112_;
 wire _113_;
 wire _114_;
 wire _115_;
 wire _116_;
 wire _117_;
 wire _118_;
 wire _119_;
 wire _120_;
 wire _121_;
 wire _122_;
 wire _123_;
 wire _124_;
 wire _125_;
 wire _126_;
 wire _127_;
 wire _128_;
 wire _129_;
 wire _130_;
 wire _131_;
 wire _132_;
 wire _133_;
 wire _134_;
 wire _135_;
 wire _136_;
 wire _137_;
 wire _138_;
 wire _139_;
 wire _140_;
 wire _141_;
 wire _142_;
 wire _143_;
 wire _144_;
 wire _145_;
 wire _146_;
 wire _147_;
 wire _148_;
 wire _149_;
 wire _150_;
 wire _151_;
 wire _152_;
 wire _153_;
 wire _154_;
 wire _155_;
 wire _156_;
 wire _157_;
 wire _158_;
 wire _159_;
 wire _160_;
 wire _161_;
 wire _162_;
 wire _163_;
 wire _164_;
 wire miso_q;
 wire clknet_2_3__leaf_clk;
 wire [4:0] bit_cnt;
 wire [2:0] csn_sync;
 wire [7:0] dut_sel_q;
 wire [1:0] mosi_sync;
 wire [2:0] sclk_sync;
 wire [15:0] shreg_in;
 wire [7:0] shreg_out;

 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _165_ (.A1(csn_sync[1]),
    .A2(spi_cs_n),
    .ZN(miso_oe));
 gf180mcu_fd_sc_mcu9t5v0__buf_1 _166_ (.I(rst_n),
    .Z(_050_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _167_ (.I(shreg_in[8]),
    .ZN(_051_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _168_ (.A1(shreg_in[9]),
    .A2(shreg_in[10]),
    .ZN(_052_));
 gf180mcu_fd_sc_mcu9t5v0__nor4_1 _169_ (.A1(shreg_in[11]),
    .A2(shreg_in[12]),
    .A3(shreg_in[13]),
    .A4(shreg_in[14]),
    .ZN(_053_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _170_ (.A1(_052_),
    .A2(_053_),
    .ZN(_054_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _171_ (.I(csn_sync[2]),
    .ZN(_055_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _172_ (.A1(shreg_in[15]),
    .A2(csn_sync[1]),
    .Z(_056_));
 gf180mcu_fd_sc_mcu9t5v0__nor4_1 _173_ (.A1(bit_cnt[0]),
    .A2(bit_cnt[1]),
    .A3(bit_cnt[2]),
    .A4(bit_cnt[3]),
    .ZN(_057_));
 gf180mcu_fd_sc_mcu9t5v0__nand4_1 _174_ (.A1(bit_cnt[4]),
    .A2(_055_),
    .A3(_056_),
    .A4(_057_),
    .ZN(_058_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_2 _175_ (.A1(_051_),
    .A2(_054_),
    .A3(_058_),
    .ZN(_059_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _176_ (.I0(dut_sel_q[2]),
    .I1(shreg_in[2]),
    .S(_059_),
    .Z(_060_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _177_ (.A1(_050_),
    .A2(_060_),
    .Z(_000_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _178_ (.I0(dut_sel_q[1]),
    .I1(shreg_in[1]),
    .S(_059_),
    .Z(_061_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _179_ (.A1(_050_),
    .A2(_061_),
    .Z(_001_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _180_ (.I0(dut_sel_q[0]),
    .I1(shreg_in[0]),
    .S(_059_),
    .Z(_062_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _181_ (.A1(_050_),
    .A2(_062_),
    .Z(_002_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _182_ (.A1(_050_),
    .A2(spi_mosi),
    .Z(_003_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _183_ (.I(csn_sync[0]),
    .ZN(_063_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _184_ (.A1(_050_),
    .A2(_063_),
    .ZN(_004_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _185_ (.I(csn_sync[1]),
    .ZN(_064_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _186_ (.A1(bit_cnt[4]),
    .A2(sclk_sync[2]),
    .ZN(_065_));
 gf180mcu_fd_sc_mcu9t5v0__and3_1 _187_ (.A1(sclk_sync[1]),
    .A2(_064_),
    .A3(_065_),
    .Z(_066_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _189_ (.A1(shreg_in[14]),
    .A2(_066_),
    .ZN(_068_));
 gf180mcu_fd_sc_mcu9t5v0__nand3_1 _190_ (.A1(sclk_sync[1]),
    .A2(_064_),
    .A3(_065_),
    .ZN(_069_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _192_ (.A1(shreg_in[15]),
    .A2(_069_),
    .ZN(_071_));
 gf180mcu_fd_sc_mcu9t5v0__oai21_1 _193_ (.A1(csn_sync[1]),
    .A2(_055_),
    .B(rst_n),
    .ZN(_072_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _195_ (.A1(_068_),
    .A2(_071_),
    .B(net2),
    .ZN(_005_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _196_ (.I(shreg_out[7]),
    .ZN(_074_));
 gf180mcu_fd_sc_mcu9t5v0__or2_1 _197_ (.A1(bit_cnt[4]),
    .A2(sclk_sync[1]),
    .Z(_075_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _198_ (.A1(bit_cnt[3]),
    .A2(sclk_sync[2]),
    .ZN(_076_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _199_ (.A1(_075_),
    .A2(_076_),
    .ZN(_077_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _201_ (.A1(_064_),
    .A2(_077_),
    .ZN(_079_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _202_ (.I(bit_cnt[3]),
    .ZN(_080_));
 gf180mcu_fd_sc_mcu9t5v0__and4_1 _203_ (.A1(bit_cnt[0]),
    .A2(sclk_sync[1]),
    .A3(_064_),
    .A4(_065_),
    .Z(_081_));
 gf180mcu_fd_sc_mcu9t5v0__nand4_1 _204_ (.A1(bit_cnt[1]),
    .A2(bit_cnt[2]),
    .A3(_080_),
    .A4(_081_),
    .ZN(_082_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _205_ (.A1(_079_),
    .A2(_082_),
    .Z(_083_));
 gf180mcu_fd_sc_mcu9t5v0__or3_1 _206_ (.A1(shreg_in[3]),
    .A2(shreg_in[4]),
    .A3(shreg_in[5]),
    .Z(_084_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _207_ (.I(shreg_in[0]),
    .ZN(_085_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _208_ (.I(shreg_in[6]),
    .ZN(_086_));
 gf180mcu_fd_sc_mcu9t5v0__oai211_1 _209_ (.A1(_075_),
    .A2(_076_),
    .B(_085_),
    .C(_086_),
    .ZN(_087_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _210_ (.A1(shreg_in[1]),
    .A2(shreg_in[2]),
    .ZN(_088_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _211_ (.A1(mosi_sync[1]),
    .A2(_088_),
    .ZN(_089_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_1 _212_ (.A1(_084_),
    .A2(_087_),
    .A3(_089_),
    .ZN(_090_));
 gf180mcu_fd_sc_mcu9t5v0__aoi222_1 _213_ (.A1(shreg_out[6]),
    .A2(_077_),
    .B1(_079_),
    .B2(_082_),
    .C1(_090_),
    .C2(dut_sel_q[7]),
    .ZN(_091_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _215_ (.A1(_074_),
    .A2(_083_),
    .B(_091_),
    .C(net2),
    .ZN(_006_));
 gf180mcu_fd_sc_mcu9t5v0__and3_1 _216_ (.A1(bit_cnt[1]),
    .A2(bit_cnt[2]),
    .A3(_081_),
    .Z(_093_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _217_ (.A1(bit_cnt[3]),
    .A2(_093_),
    .B(bit_cnt[4]),
    .ZN(_094_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _218_ (.A1(net2),
    .A2(_094_),
    .ZN(_007_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _219_ (.I(net2),
    .ZN(_095_));
 gf180mcu_fd_sc_mcu9t5v0__oai211_1 _220_ (.A1(miso_q),
    .A2(_077_),
    .B(_095_),
    .C(_064_),
    .ZN(_096_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _221_ (.A1(_074_),
    .A2(_077_),
    .B(_096_),
    .ZN(_008_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_1 _222_ (.A1(shreg_in[8]),
    .A2(_054_),
    .A3(_058_),
    .ZN(_097_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _223_ (.I0(cal_en_o),
    .I1(shreg_in[3]),
    .S(_097_),
    .Z(_098_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _224_ (.A1(_050_),
    .A2(_098_),
    .Z(_009_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _225_ (.I0(dut_sel_q[7]),
    .I1(shreg_in[7]),
    .S(_059_),
    .Z(_099_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _226_ (.A1(_050_),
    .A2(_099_),
    .Z(_010_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _227_ (.I0(ro6v0_en_o),
    .I1(shreg_in[2]),
    .S(_097_),
    .Z(_100_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _228_ (.A1(_050_),
    .A2(_100_),
    .Z(_011_));
 gf180mcu_fd_sc_mcu9t5v0__buf_1 _229_ (.I(rst_n),
    .Z(_101_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _230_ (.I0(ro3v3_en_o),
    .I1(shreg_in[1]),
    .S(_097_),
    .Z(_102_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _231_ (.A1(_101_),
    .A2(_102_),
    .Z(_012_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _232_ (.I0(meas_en_o),
    .I1(shreg_in[0]),
    .S(_097_),
    .Z(_103_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _233_ (.A1(_101_),
    .A2(_103_),
    .Z(_013_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _234_ (.I(spi_cs_n),
    .ZN(_104_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _235_ (.A1(_050_),
    .A2(_104_),
    .ZN(_014_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _236_ (.A1(sclk_sync[1]),
    .A2(_101_),
    .Z(_015_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _237_ (.A1(_101_),
    .A2(sclk_sync[0]),
    .Z(_016_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _238_ (.A1(_101_),
    .A2(spi_sclk),
    .Z(_017_));
 gf180mcu_fd_sc_mcu9t5v0__oai21_1 _239_ (.A1(bit_cnt[3]),
    .A2(_093_),
    .B(_095_),
    .ZN(_105_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _240_ (.A1(bit_cnt[3]),
    .A2(_093_),
    .B(_105_),
    .ZN(_018_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _241_ (.A1(bit_cnt[1]),
    .A2(_081_),
    .Z(_106_));
 gf180mcu_fd_sc_mcu9t5v0__oai21_1 _242_ (.A1(bit_cnt[2]),
    .A2(_106_),
    .B(_095_),
    .ZN(_107_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _243_ (.A1(_093_),
    .A2(_107_),
    .ZN(_019_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _244_ (.A1(bit_cnt[1]),
    .A2(_081_),
    .ZN(_108_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_1 _245_ (.A1(net2),
    .A2(_106_),
    .A3(_108_),
    .ZN(_020_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _246_ (.A1(bit_cnt[0]),
    .A2(_066_),
    .ZN(_109_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_1 _247_ (.A1(net2),
    .A2(_081_),
    .A3(_109_),
    .ZN(_021_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _248_ (.I(shreg_out[6]),
    .ZN(_110_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _249_ (.A1(dut_sel_q[6]),
    .A2(_090_),
    .ZN(_111_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_1 _250_ (.A1(shreg_in[3]),
    .A2(shreg_in[4]),
    .A3(shreg_in[5]),
    .ZN(_112_));
 gf180mcu_fd_sc_mcu9t5v0__nor3_1 _251_ (.A1(mosi_sync[1]),
    .A2(shreg_in[1]),
    .A3(shreg_in[2]),
    .ZN(_113_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _252_ (.A1(_112_),
    .A2(_113_),
    .ZN(_114_));
 gf180mcu_fd_sc_mcu9t5v0__nor4_1 _253_ (.A1(_085_),
    .A2(shreg_in[6]),
    .A3(_077_),
    .A4(_114_),
    .ZN(_115_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _254_ (.A1(shreg_out[5]),
    .A2(_077_),
    .B1(_079_),
    .B2(_082_),
    .C(_115_),
    .ZN(_116_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _255_ (.A1(_110_),
    .A2(_083_),
    .B1(_111_),
    .B2(_116_),
    .C(net2),
    .ZN(_022_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _256_ (.I(shreg_out[5]),
    .ZN(_117_));
 gf180mcu_fd_sc_mcu9t5v0__aoi222_1 _257_ (.A1(shreg_out[4]),
    .A2(_077_),
    .B1(_079_),
    .B2(_082_),
    .C1(_090_),
    .C2(dut_sel_q[5]),
    .ZN(_118_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _258_ (.A1(_117_),
    .A2(_083_),
    .B(_118_),
    .C(net2),
    .ZN(_023_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _259_ (.I(shreg_out[4]),
    .ZN(_119_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _260_ (.A1(dut_sel_q[4]),
    .A2(_090_),
    .ZN(_120_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _261_ (.A1(shreg_out[3]),
    .A2(_077_),
    .B1(_079_),
    .B2(_082_),
    .C(_115_),
    .ZN(_121_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _262_ (.A1(_119_),
    .A2(_083_),
    .B1(_120_),
    .B2(_121_),
    .C(net2),
    .ZN(_024_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _263_ (.I(shreg_out[3]),
    .ZN(_122_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _264_ (.A1(dut_sel_q[3]),
    .A2(_090_),
    .ZN(_123_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _265_ (.A1(_087_),
    .A2(_114_),
    .ZN(_124_));
 gf180mcu_fd_sc_mcu9t5v0__aoi222_1 _266_ (.A1(shreg_out[2]),
    .A2(_077_),
    .B1(_079_),
    .B2(_082_),
    .C1(_124_),
    .C2(cal_en_o),
    .ZN(_125_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _267_ (.A1(_122_),
    .A2(_083_),
    .B1(_123_),
    .B2(_125_),
    .C(net2),
    .ZN(_025_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _268_ (.I(shreg_out[2]),
    .ZN(_126_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _269_ (.A1(dut_sel_q[2]),
    .A2(_090_),
    .ZN(_127_));
 gf180mcu_fd_sc_mcu9t5v0__aoi222_1 _270_ (.A1(shreg_out[1]),
    .A2(_077_),
    .B1(_079_),
    .B2(_082_),
    .C1(_124_),
    .C2(ro6v0_en_o),
    .ZN(_128_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _271_ (.A1(_126_),
    .A2(_083_),
    .B1(_127_),
    .B2(_128_),
    .C(net2),
    .ZN(_026_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _272_ (.I(shreg_out[1]),
    .ZN(_129_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _273_ (.A1(shreg_out[0]),
    .A2(_077_),
    .B1(_090_),
    .B2(dut_sel_q[1]),
    .C(_115_),
    .ZN(_130_));
 gf180mcu_fd_sc_mcu9t5v0__aoi22_1 _274_ (.A1(_079_),
    .A2(_082_),
    .B1(_124_),
    .B2(ro3v3_en_o),
    .ZN(_131_));
 gf180mcu_fd_sc_mcu9t5v0__aoi221_1 _275_ (.A1(_129_),
    .A2(_083_),
    .B1(_130_),
    .B2(_131_),
    .C(net2),
    .ZN(_027_));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 _276_ (.I(shreg_out[0]),
    .ZN(_132_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _277_ (.A1(meas_en_o),
    .A2(_113_),
    .ZN(_133_));
 gf180mcu_fd_sc_mcu9t5v0__nand3_1 _278_ (.A1(mosi_sync[1]),
    .A2(dut_sel_q[0]),
    .A3(_088_),
    .ZN(_134_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _279_ (.A1(_133_),
    .A2(_134_),
    .B(_084_),
    .C(_087_),
    .ZN(_135_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _280_ (.A1(_079_),
    .A2(_082_),
    .B(_135_),
    .ZN(_136_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _281_ (.A1(_132_),
    .A2(_083_),
    .B(_136_),
    .C(net2),
    .ZN(_028_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _282_ (.I0(dut_sel_q[6]),
    .I1(shreg_in[6]),
    .S(_059_),
    .Z(_137_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _283_ (.A1(_101_),
    .A2(_137_),
    .Z(_029_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _284_ (.A1(shreg_in[13]),
    .A2(_066_),
    .ZN(_138_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _285_ (.A1(shreg_in[14]),
    .A2(_069_),
    .ZN(_139_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _286_ (.A1(_138_),
    .A2(_139_),
    .B(net2),
    .ZN(_030_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _287_ (.A1(shreg_in[12]),
    .A2(_066_),
    .ZN(_140_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _288_ (.A1(shreg_in[13]),
    .A2(_069_),
    .ZN(_141_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _289_ (.A1(_140_),
    .A2(_141_),
    .B(net2),
    .ZN(_031_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _290_ (.A1(shreg_in[11]),
    .A2(_066_),
    .ZN(_142_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _291_ (.A1(shreg_in[12]),
    .A2(_069_),
    .ZN(_143_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _292_ (.A1(_142_),
    .A2(_143_),
    .B(net2),
    .ZN(_032_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _293_ (.A1(shreg_in[10]),
    .A2(_066_),
    .ZN(_144_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _294_ (.A1(shreg_in[11]),
    .A2(_069_),
    .ZN(_145_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _295_ (.A1(_144_),
    .A2(_145_),
    .B(net2),
    .ZN(_033_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _296_ (.A1(shreg_in[9]),
    .A2(_066_),
    .ZN(_146_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _297_ (.A1(shreg_in[10]),
    .A2(_069_),
    .ZN(_147_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _298_ (.A1(_146_),
    .A2(_147_),
    .B(net2),
    .ZN(_034_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _299_ (.A1(shreg_in[9]),
    .A2(_066_),
    .ZN(_148_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _300_ (.A1(_051_),
    .A2(_066_),
    .B(_148_),
    .C(net2),
    .ZN(_035_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _301_ (.A1(shreg_in[7]),
    .A2(_069_),
    .ZN(_149_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _302_ (.A1(_051_),
    .A2(_069_),
    .B(_149_),
    .C(net2),
    .ZN(_036_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _303_ (.A1(shreg_in[7]),
    .A2(_066_),
    .ZN(_150_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _304_ (.A1(_086_),
    .A2(_066_),
    .B(_150_),
    .C(net2),
    .ZN(_037_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _305_ (.A1(shreg_in[5]),
    .A2(_069_),
    .ZN(_151_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _306_ (.A1(_086_),
    .A2(_069_),
    .B(_151_),
    .C(net2),
    .ZN(_038_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _307_ (.A1(_064_),
    .A2(_050_),
    .ZN(_039_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _308_ (.A1(shreg_in[4]),
    .A2(_066_),
    .ZN(_152_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _309_ (.A1(shreg_in[5]),
    .A2(_069_),
    .ZN(_153_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _310_ (.A1(_152_),
    .A2(_153_),
    .B(net2),
    .ZN(_040_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _311_ (.A1(shreg_in[3]),
    .A2(_066_),
    .ZN(_154_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _312_ (.A1(shreg_in[4]),
    .A2(_069_),
    .ZN(_155_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _313_ (.A1(_154_),
    .A2(_155_),
    .B(net2),
    .ZN(_041_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _314_ (.A1(shreg_in[2]),
    .A2(_066_),
    .ZN(_156_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _315_ (.A1(shreg_in[3]),
    .A2(_069_),
    .ZN(_157_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _316_ (.A1(_156_),
    .A2(_157_),
    .B(net2),
    .ZN(_042_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _317_ (.A1(shreg_in[1]),
    .A2(_066_),
    .ZN(_158_));
 gf180mcu_fd_sc_mcu9t5v0__nand2_1 _318_ (.A1(shreg_in[2]),
    .A2(_069_),
    .ZN(_159_));
 gf180mcu_fd_sc_mcu9t5v0__aoi21_1 _319_ (.A1(_158_),
    .A2(_159_),
    .B(net2),
    .ZN(_043_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _320_ (.A1(shreg_in[1]),
    .A2(_066_),
    .ZN(_160_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _321_ (.A1(_085_),
    .A2(_066_),
    .B(_160_),
    .C(net2),
    .ZN(_044_));
 gf180mcu_fd_sc_mcu9t5v0__nor2_1 _322_ (.A1(mosi_sync[1]),
    .A2(_069_),
    .ZN(_161_));
 gf180mcu_fd_sc_mcu9t5v0__aoi211_1 _323_ (.A1(_085_),
    .A2(_069_),
    .B(_161_),
    .C(net2),
    .ZN(_045_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _324_ (.I0(dut_sel_q[5]),
    .I1(shreg_in[5]),
    .S(_059_),
    .Z(_162_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _325_ (.A1(_101_),
    .A2(_162_),
    .Z(_046_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _326_ (.I0(dut_sel_q[4]),
    .I1(shreg_in[4]),
    .S(_059_),
    .Z(_163_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _327_ (.A1(_101_),
    .A2(_163_),
    .Z(_047_));
 gf180mcu_fd_sc_mcu9t5v0__mux2_1 _328_ (.I0(dut_sel_q[3]),
    .I1(shreg_in[3]),
    .S(_059_),
    .Z(_164_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _329_ (.A1(_101_),
    .A2(_164_),
    .Z(_048_));
 gf180mcu_fd_sc_mcu9t5v0__and2_1 _330_ (.A1(_101_),
    .A2(mosi_sync[0]),
    .Z(_049_));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _331_ (.D(_045_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(shreg_in[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _332_ (.D(_044_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[1]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _333_ (.D(_043_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(shreg_in[2]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _334_ (.D(_042_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(shreg_in[3]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _335_ (.D(_041_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[4]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _336_ (.D(_040_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[5]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _337_ (.D(_038_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(shreg_in[6]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _338_ (.D(_037_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[7]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _339_ (.D(_036_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[8]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _340_ (.D(_035_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[9]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _341_ (.D(_034_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[10]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _342_ (.D(_033_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[11]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _343_ (.D(_032_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[12]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _344_ (.D(_031_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[13]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _345_ (.D(_030_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[14]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _346_ (.D(_005_),
    .CLK(clknet_2_1__leaf_clk),
    .Q(shreg_in[15]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _347_ (.D(_028_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _348_ (.D(_027_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[1]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _349_ (.D(_026_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[2]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _350_ (.D(_025_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[3]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _351_ (.D(_024_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[4]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _352_ (.D(_023_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[5]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _353_ (.D(_022_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[6]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _354_ (.D(_006_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(shreg_out[7]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _355_ (.D(_021_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(bit_cnt[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _356_ (.D(_020_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(bit_cnt[1]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _357_ (.D(_019_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(bit_cnt[2]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _358_ (.D(_018_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(bit_cnt[3]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _359_ (.D(_007_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(bit_cnt[4]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _360_ (.D(_008_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(miso_q));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _361_ (.D(_013_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(meas_en_o));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _362_ (.D(_012_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(ro3v3_en_o));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _363_ (.D(_011_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(ro6v0_en_o));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _364_ (.D(_009_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(cal_en_o));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _365_ (.D(_002_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(dut_sel_q[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _366_ (.D(_001_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(dut_sel_q[1]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _367_ (.D(_000_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(dut_sel_q[2]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _368_ (.D(_048_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(dut_sel_q[3]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _369_ (.D(_047_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(dut_sel_q[4]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _370_ (.D(_046_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(dut_sel_q[5]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _371_ (.D(_029_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(dut_sel_q[6]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _372_ (.D(_010_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(dut_sel_q[7]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _373_ (.D(_017_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(sclk_sync[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _374_ (.D(_016_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(sclk_sync[1]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _375_ (.D(_015_),
    .CLK(clknet_2_2__leaf_clk),
    .Q(sclk_sync[2]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _376_ (.D(_014_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(csn_sync[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _377_ (.D(_004_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(csn_sync[1]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _378_ (.D(_039_),
    .CLK(clknet_2_3__leaf_clk),
    .Q(csn_sync[2]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _379_ (.D(_003_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(mosi_sync[0]));
 gf180mcu_fd_sc_mcu9t5v0__dffq_1 _380_ (.D(_049_),
    .CLK(clknet_2_0__leaf_clk),
    .Q(mosi_sync[1]));
 gf180mcu_fd_sc_mcu9t5v0__buf_4 clkbuf_0_clk (.I(clk),
    .Z(clknet_0_clk));
 gf180mcu_fd_sc_mcu9t5v0__buf_4 clkbuf_2_0__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_0__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__buf_4 clkbuf_2_1__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_1__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__buf_4 clkbuf_2_2__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_2__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__buf_4 clkbuf_2_3__f_clk (.I(clknet_0_clk),
    .Z(clknet_2_3__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_3 clkload0 (.I(clknet_2_1__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__clkinv_1 clkload1 (.I(clknet_2_2__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__inv_4 clkload2 (.I(clknet_2_3__leaf_clk));
 gf180mcu_fd_sc_mcu9t5v0__buf_12 place2 (.I(_072_),
    .Z(net2));
 assign dut_sel_o[0] = dut_sel_q[0];
 assign dut_sel_o[1] = dut_sel_q[1];
 assign dut_sel_o[2] = dut_sel_q[2];
 assign dut_sel_o[3] = dut_sel_q[3];
 assign dut_sel_o[4] = dut_sel_q[4];
 assign dut_sel_o[5] = dut_sel_q[5];
 assign dut_sel_o[6] = dut_sel_q[6];
 assign dut_sel_o[7] = dut_sel_q[7];
 assign miso_o = miso_q;
endmodule
