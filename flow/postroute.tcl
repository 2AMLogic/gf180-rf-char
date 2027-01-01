# SPDX-License-Identifier: Apache-2.0
# OpenROAD request for the committed route. Run through flow/postroute.py.
set pdk $::env(PDK_ROOT)/gf180mcuD
set lib gf180mcu_fd_sc_mcu9t5v0
set sc $pdk/libs.ref/$lib
set route flow/par/rf_sel_reg/rf_sel_reg
set out flow/postroute
set corner $::env(RF_CORNER)

read_lef $sc/techlef/${lib}__nom.tlef
read_lef $sc/lef/$lib.lef

if {$corner eq "extract"} {
    read_def $route.def
    define_process_corner -ext_model_index 0 nominal
    set_extraction_rules_file $pdk/libs.tech/librelane/rules.openrcx.gf180mcuD.nom
    extract_parasitics -max_res 50 -coupling_threshold 0.1
    write_spef flow/build/rf_sel_reg.spef
    exit
}

# Fresh process per Liberty. Link the actual signal netlist so the SDF has
# exactly the simulation instances, including the three CTS dummy loads.
read_liberty $sc/lib/${lib}__$corner.lib
read_verilog $route.v
link_design rf_sel_reg
set block [ord::get_db_block]
set area 0
foreach inst [$block getInsts] {
    set master [$inst getMaster]
    incr area [expr {[$master getWidth] * [$master getHeight]}]
}
puts "Routed cells: [llength [$block getInsts]]"
puts "LEF area (um^2): [expr {double($area) / [$block getDbUnitsPerMicron] ** 2}]"

read_spef -coupling_reduction_factor 1.0 $out/nom.spef.gz
report_parasitic_annotation -report_unannotated
create_clock -name clk -period 40 [get_ports clk]
set_propagated_clock [get_clocks clk]
set_input_transition 0.1 [all_inputs]
set_load 0.010 [all_outputs]
set_input_delay -clock clk -clock_fall 0 [get_ports rst_n]
set_output_delay -clock clk 0 [all_outputs]

# Zero time origin for measuring the combinational CS path. Only paths
# into the first synchronizer D pins have no external phase relationship.
set_input_delay -clock clk 0 [get_ports {spi_sclk spi_mosi spi_cs_n}]
set_false_path -from [get_ports spi_sclk] -to [get_pins _373_/D]
set_false_path -from [get_ports spi_cs_n] -to [get_pins _376_/D]
set_false_path -from [get_ports spi_mosi] -to [get_pins _379_/D]
set_min_delay -ignore_clock_latency -from [get_ports spi_cs_n] -to [get_ports miso_oe] 0
set_max_delay -ignore_clock_latency -from [get_ports spi_cs_n] -to [get_ports miso_oe] 5

puts "Registers on clk: [llength [all_registers -clock clk]]"
puts "check_setup: [check_setup -verbose]"
report_checks -path_delay min_max -path_group clk -format full_clock -digits 6
puts "Register to register setup"
report_checks -from [all_registers -clock_pins] -to [all_registers -data_pins] \
    -path_delay max -format summary -digits 6
report_clock_min_period
puts "Synchronous reset, registered outputs, CS feedthrough (min then max)"
report_checks -from [get_ports rst_n] -path_delay min_max -format summary -digits 6
report_checks -from [all_registers -clock_pins] -to [all_outputs] \
    -path_delay min_max -format summary -digits 6
report_checks -from [get_ports spi_cs_n] -to [get_ports miso_oe] \
    -path_delay min_max -format summary -digits 6
puts "CS rising to OE falling"
report_checks -rise_from [get_ports spi_cs_n] -fall_to [get_ports miso_oe] \
    -path_delay max -digits 6
puts "Unconstrained paths"
report_checks -unconstrained -path_group unconstrained -format summary -group_path_count 1000
puts "Violations"
report_check_types -violators -digits 6 -max_count 1000

set_power_activity -input -activity 0.1 -duty 0.5
set_power_activity -input_ports [get_ports rst_n] -activity 0 -duty 1
report_power -digits 7
write_sdf -include_typ -no_timestamp -digits 5 $out/$corner.sdf
