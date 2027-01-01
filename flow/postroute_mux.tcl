# SPDX-License-Identifier: Apache-2.0
# Report each mux2_1 select delay by edge for postroute.py, under the constraints that set its
# slews in postroute.tcl. write_sdf leaves the edges out of these arcs.
set pdk $::env(PDK_ROOT)/gf180mcuD
set lib gf180mcu_fd_sc_mcu9t5v0
set sc $pdk/libs.ref/$lib
set corner $::env(RF_CORNER)

read_lef $sc/techlef/${lib}__nom.tlef
read_lef $sc/lef/$lib.lef
read_liberty $sc/lib/${lib}__$corner.lib
read_verilog flow/par/rf_sel_reg/rf_sel_reg.v
link_design rf_sel_reg
read_spef -coupling_reduction_factor 1.0 flow/postroute/nom.spef.gz
create_clock -name clk -period 40 [get_ports clk]
set_propagated_clock [get_clocks clk]
set_input_transition 0.1 [all_inputs]
set_load 0.010 [all_outputs]

foreach inst [[ord::get_db_block] getInsts] {
    if {![string match *__mux2_1 [[$inst getMaster] getName]]} continue
    set name [$inst getName]
    puts "Mux $name"
    report_dcalc -from [get_pins $name/S] -to [get_pins $name/Z] -max -digits 5
}
