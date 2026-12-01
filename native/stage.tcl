# Fixed stage implementations; model decisions only supply validated parameters.
source [file join [file dirname [info script]] layout.tcl]
if {[info exists ::env(ORA_RELOCATION_POLICY)]} {layout::load_policy $::env(ORA_RELOCATION_POLICY)}
set stage $::env(ORA_STAGE)
set out $::env(ORA_OUTPUT)
set technology_dir $::env(ORA_PLATFORM)
source [file join $technology_dir Nangate45.vars]
foreach name {tech_lef std_cell_lef liberty_file tracks_file pdn_cfg layer_rc_file rcx_rules_file} {
  set $name [file join $technology_dir [file tail [set $name]]]
}
set_thread_count 1
sta::set_thread_count 1
read_liberty $liberty_file
if {$stage eq "floorplan" && $::env(ORA_OPERATION) eq "run"} {
  read_lef $tech_lef
  read_lef $std_cell_lef
  read_verilog $::env(ORA_NETLIST)
  link_design $::env(ORA_TOP)
} else {
  read_db $::env(ORA_CHECKPOINT)
}
read_sdc $::env(ORA_SDC)
source $layer_rc_file
set_wire_rc -signal -layer $wire_rc_layer
set_wire_rc -clock -layer $wire_rc_layer_clk
set_dont_use $dont_use
if {$stage ne "floorplan"} {
  set_global_routing_layer_adjustment metal2-metal10 0.5
  set_routing_layers -signal $global_routing_layers -clock $global_routing_clock_layers
}

if {$::env(ORA_OPERATION) eq "relocate"} {
  source [file join [file dirname [info script]] relocate.tcl]
  relocation::apply $stage $out
} elseif {$::env(ORA_OPERATION) eq "repair"} {
  if {$stage ni {placement cts}} {error "Unsupported local repair stage"}
  if {$stage eq "cts"} {set_propagated_clock [all_clocks]}
  set_placement_padding -global -left $::env(ORA_PADDING) -right $::env(ORA_PADDING)
  estimate_parasitics -placement
  foreach repair $::env(ORA_REPAIRS) {
    switch -- $repair {
      remove_buffers {
        if {$stage ne "placement"} {error "Cannot remove clock-tree buffers"}
        remove_buffers
      }
      electrical {repair_design}
      setup {repair_timing -setup}
      hold {
        if {$stage ne "cts"} {error "Hold repair requires CTS"}
        repair_timing -hold
      }
      default {error "Unsupported local repair"}
    }
    detailed_placement
    estimate_parasitics -placement
  }
  check_placement -verbose
} elseif {$::env(ORA_OPERATION) eq "run"} {
switch -- $stage {
  floorplan {
    set size $::env(ORA_CORE_SIZE_UM)
    set die [expr {$size + 20.0}]
    set edge [expr {$size + 10.0}]
    initialize_floorplan -site $site -die_area [list 0 0 $die $die] -core_area [list 10 10 $edge $edge]
    source $tracks_file
    eval tapcell $tapcell_args
    source $pdn_cfg
    pdngen
    place_pins -hor_layers $io_placer_hor_layer -ver_layers $io_placer_ver_layer
  }
  placement {
    set flags {}
    if {$::env(ORA_TIMING_DRIVEN)} {lappend flags -timing_driven}
    global_placement -density $::env(ORA_DENSITY) -routability_driven {*}$flags
    estimate_parasitics -placement
    if {$::env(ORA_REPAIR_DESIGN)} {repair_design}
    repair_tie_fanout -separation $tie_separation $tielo_port
    repair_tie_fanout -separation $tie_separation $tiehi_port
    set_placement_padding -global -left $::env(ORA_PADDING) -right $::env(ORA_PADDING)
    detailed_placement
    if {$::env(ORA_REPAIR_SETUP)} {
      estimate_parasitics -placement
      repair_timing -setup
      detailed_placement
    }
    check_placement -verbose
    estimate_parasitics -placement
  }
  cts {
    repair_clock_inverters
    clock_tree_synthesis -root_buf $cts_buffer -buf_list $cts_buffer -sink_clustering_enable
    repair_clock_nets
    detailed_placement
    set_propagated_clock [all_clocks]
    estimate_parasitics -placement
    if {$::env(ORA_REPAIR_SETUP)} {repair_timing -setup}
    if {$::env(ORA_REPAIR_HOLD)} {repair_timing -hold}
    detailed_placement
    check_placement -verbose
    estimate_parasitics -placement
  }
  global_route {
    set_propagated_clock [all_clocks]
    # Tie fanout repair can leave unused constant stubs that TritonRoute rejects.
    foreach net [[ord::get_db_block] getNets] {
      if {[$net getSigType] in {POWER GROUND} && ![$net isSpecial] &&
          [llength [$net getITerms]] == 0 && [llength [$net getBTerms]] == 0} {
        puts "Removing unused constant net [$net getName]"
        odb::dbNet_destroy $net
      }
    }
    pin_access
    global_route -guide_file [file join $out route.guide] -congestion_iterations 100
    estimate_parasitics -global_routing
  }
  detailed_route {
    set_thread_count 4
    sta::set_thread_count 1
    set_propagated_clock [all_clocks]
    detailed_route -output_drc [file join $out drc.rpt] -no_pin_access -verbose 1
    define_process_corner -ext_model_index 0 X
    extract_parasitics -ext_model_file $rcx_rules_file
    write_spef [file join $out design.spef]
    read_spef [file join $out design.spef]
    write_def [file join $out design.def]
    write_verilog [file join $out design.v]
  }
  default {error "Unknown stage"}
}
} else {error "Unknown native operation"}

# New repair/CTS cells need the existing power connection rules reapplied.
global_connect
write_db [file join $out design.odb]
write_sdc -no_timestamp [file join $out design.sdc]
layout::catalog $stage $out
set report [open [file join $out metrics.json] w]
puts $report "\{"
puts $report "  \"stage\": \"$stage\","
puts $report "  \"cell_area_um2\": [sta::format_area [rsz::design_area] 6],"
puts $report "  \"instances\": [llength [[ord::get_db_block] getInsts]],"
puts $report "  \"clocks\": [llength [all_clocks]],"
if {$stage ne "floorplan"} {
  puts $report "  \"setup_slack_ns\": [sta::worst_slack -max],"
  puts $report "  \"hold_slack_ns\": [sta::worst_slack -min],"
  puts $report "  \"tns_ns\": [sta::total_negative_slack -max],"
}
if {$stage eq "detailed_route"} {
  puts $report "  \"route_drc\": [detailed_route_num_drvs],"
  puts $report "  \"routed\": [expr {[design_is_routed] ? {true} : {false}}],"
}
puts $report "  \"complete\": true"
puts $report "\}"
close $report
report_checks -path_delay min_max -group_count 5 -fields {slew capacitance} -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_design_area
