namespace eval relocation {
  proc logical_signature {} {
    set rows {}
    foreach inst [[ord::get_db_block] getInsts] {
      set name [$inst getName]
      lappend rows [list instance $name [[$inst getMaster] getName]]
      foreach terminal [$inst getITerms] {
        if {[$terminal getSigType] in {POWER GROUND}} {continue}
        set net [$terminal getNet]
        set net_name ""
        if {$net ne "NULL"} {set net_name [$net getName]}
        lappend rows [list terminal $name [[$terminal getMTerm] getName] $net_name]
      }
    }
    foreach terminal [[ord::get_db_block] getBTerms] {
      if {[$terminal getSigType] in {POWER GROUND}} {continue}
      set net [$terminal getNet]
      set net_name ""
      if {$net ne "NULL"} {set net_name [$net getName]}
      lappend rows [list port [$terminal getName] [$terminal getIoType] $net_name]
    }
    return [lsort $rows]
  }

  proc position {inst} {
    set box [$inst getBBox]
    return [list [$box xMin] [$box yMin] [$inst getOrient] [$inst getPlacementStatus] [[$inst getMaster] getName]]
  }

  proc overlaps {a b {halo 0}} {
    expr {[lindex $a 0] - $halo < [lindex $b 2] && [lindex $a 2] + $halo > [lindex $b 0] &&
          [lindex $a 1] - $halo < [lindex $b 3] && [lindex $a 3] + $halo > [lindex $b 1]}
  }

  proc rectangle {box} {list [$box xMin] [$box yMin] [$box xMax] [$box yMax]}

  proc validate_power {inst connected} {
    foreach terminal [$inst getITerms] {
      if {[$terminal getSigType] ni {POWER GROUND}} {continue}
      set geometry 0
      foreach pin [[$terminal getMTerm] getMPins] {if {[llength [$pin getGeometry]]} {set geometry 1}}
      if {!$geometry} {error "Macro power terminal has no physical geometry: [$inst getName]"}
      if {$connected} {
        set net [$terminal getNet]
        if {$net eq "NULL" || [$net getSigType] ne [$terminal getSigType]} {error "Macro power terminal is disconnected: [$inst getName]"}
      }
    }
  }

  proc validate_box {inst core halo} {
    if {[[$inst getMaster] isBlock]} {set halo [expr {max($halo, [layout::halo $inst])}]}
    set box [rectangle [$inst getBBox]]
    if {[lindex $box 0] - $halo < [lindex $core 0] || [lindex $box 1] - $halo < [lindex $core 1] ||
        [lindex $box 2] + $halo > [lindex $core 2] || [lindex $box 3] + $halo > [lindex $core 3]} {
      error "Relocation outside core or required halo: [$inst getName]"
    }
    set region [$inst getRegion]
    if {$region ne "NULL"} {
      set contained 0
      foreach boundary [$region getBoundaries] {
        set bounds [rectangle $boundary]
        if {[lindex $box 0] >= [lindex $bounds 0] && [lindex $box 1] >= [lindex $bounds 1] &&
            [lindex $box 2] <= [lindex $bounds 2] && [lindex $box 3] <= [lindex $bounds 3]} {set contained 1}
      }
      if {!$contained} {error "Relocation outside placement region: [$inst getName]"}
    }
    foreach blockage [[ord::get_db_block] getBlockages] {
      if {[overlaps $box [rectangle [$blockage getBBox]] $halo]} {error "Relocation intersects placement blockage: [$inst getName]"}
    }
    if {![[$inst getMaster] isBlock]} {
      foreach macro [[ord::get_db_block] getInsts] {
        if {![[$macro getMaster] isBlock] || ![$macro isPlaced]} {continue}
        if {[overlaps [rectangle [$macro getBBox]] $box [layout::halo $macro]]} {error "Cell intersects a macro or its halo: [$inst getName]"}
      }
    }
  }

  proc apply {stage out} {
    set block [ord::get_db_block]
    set dbu [$block getDbUnitsPerMicron]
    set core [rectangle [$block getCoreArea]]
    set handle [open $::env(ORA_RELOCATION) r]
    set lines [split [string trimright [read $handle] "\n"] "\n"]
    close $handle
    set header [split [lindex $lines 0] "\t"]
    if {[llength $header] != 4 || [lindex $header 0] ne "relocation_v1"} {error "Invalid relocation header"}
    lassign $header version kind limit_um halo_um
    if {!(($kind eq "macro" && $stage eq "floorplan") || ($kind eq "cell" && $stage in {placement cts}))} {
      error "Relocation kind does not belong to this stage"
    }
    if {!($limit_um >= 0.1 && $limit_um <= 100 && $halo_um >= 0 && $halo_um <= 20)} {error "Invalid relocation scope"}
    if {[llength $lines] < 2 || [llength $lines] > 9} {error "Relocation requires 1-8 moves"}
    set limit [expr {round($limit_um * $dbu)}]
    set halo [expr {round($halo_um * $dbu)}]
    set before {}
    set connections [logical_signature]
    foreach inst [$block getInsts] {dict set before [$inst getName] [position $inst]}
    set requested {}
    foreach line [lrange $lines 1 end] {
      set fields [split $line "\t"]
      if {[llength $fields] != 4} {error "Invalid relocation data row"}
      lassign $fields encoded x_um y_um orientation
      set name [encoding convertfrom utf-8 [binary decode hex $encoded]]
      if {[dict exists $requested $name]} {error "Repeated relocation instance"}
      set inst [$block findInst $name]
      if {$inst eq "NULL"} {error "Unknown relocation instance: $name"}
      if {![layout::movable $inst $stage]} {error "Instance is fixed, protected, unplaced or clock-connected: $name"}
      set master [$inst getMaster]
      if {($kind eq "macro" && ![$master isBlock]) || ($kind eq "cell" && (![$master isCore] || [$master isBlock]))} {
        error "Instance kind does not match relocation: $name"
      }
      set allowed [layout::orientations $master]
      if {$orientation ni $allowed} {error "Orientation violates master symmetry: $name"}
      set x [expr {round($x_um * $dbu)}]
      set y [expr {round($y_um * $dbu)}]
      set old [dict get $before $name]
      if {abs($x - [lindex $old 0]) > $limit || abs($y - [lindex $old 1]) > $limit} {error "Requested displacement exceeds scope: $name"}
      if {$kind eq "macro"} {
        set grid [[ord::get_db_tech] getManufacturingGrid]
        if {abs($x_um * $dbu - $x) > 0.000001 || abs($y_um * $dbu - $y) > 0.000001} {error "Macro position cannot be represented in database units"}
        if {$grid > 0 && ($x % $grid != 0 || $y % $grid != 0)} {error "Macro location is off manufacturing grid: $name"}
      }
      if {$kind eq "macro"} {$inst setPlacementStatus PLACED}
      place_inst -name $name -location [list $x_um $y_um] -orientation $orientation -status [lindex $old 3]
      if {$kind eq "macro"} {
        set padding [expr {max($halo, [layout::halo $inst])}]
        $inst setHalo $padding $padding $padding $padding 0
      }
      validate_box $inst $core $halo
      dict set requested $name $inst
    }
    if {$kind eq "macro"} {
      foreach name [dict keys $requested] {
        set inst [dict get $requested $name]
        validate_power $inst 0
        set box [rectangle [$inst getBBox]]
        set margin [layout::halo $inst]
        foreach other [$block getInsts] {
          if {[$other getName] eq $name || ![[$other getMaster] isBlock] || ![$other isPlaced]} {continue}
          if {[overlaps $box [rectangle [$other getBBox]] [expr {$margin + [layout::halo $other]}]]} {error "Macro overlap or halo violation: $name"}
        }
      }
      set macro_status {}
      foreach inst [$block getInsts] {
        if {[[$inst getMaster] isBlock]} {
          dict set macro_status [$inst getName] [$inst getPlacementStatus]
          $inst setPlacementStatus LOCKED
        }
      }
      pdngen -reset
      source $::pdn_cfg
      pdngen -ripup
      pdngen
      global_connect
      foreach name [dict keys $requested] {
        validate_power [dict get $requested $name] 1
      }
      foreach net [$block getNets] {
        if {[$net getSigType] in {POWER GROUND} && [$net isSpecial]} {
          set connected [check_power_grid -net [$net getName] -floorplanning -dont_require_terminals]
          if {$connected ne "" && !$connected} {error "Power grid is disconnected"}
        }
      }
      foreach name [dict keys $macro_status] {[$block findInst $name] setPlacementStatus [dict get $macro_status $name]}
    } else {
      set protected {}
      foreach inst [$block getInsts] {
        if {![layout::movable $inst $stage] || [[$inst getMaster] isBlock]} {
          dict set protected [$inst getName] [$inst getPlacementStatus]
          $inst setPlacementStatus LOCKED
        }
      }
      # Match the fixed stage recipe: placement uses padding; CTS builds with zero.
      set padding 0
      if {$stage eq "placement"} {set padding $::env(ORA_PADDING)}
      set_placement_padding -global -left $padding -right $padding
      set legalization_limit [expr {int(ceil($limit_um))}]
      detailed_placement -incremental -max_displacement [list $legalization_limit $legalization_limit]
      foreach name [dict keys $protected] {[$block findInst $name] setPlacementStatus [dict get $protected $name]}
      check_placement -verbose
      if {$stage eq "cts"} {set_propagated_clock [all_clocks]}
      estimate_parasitics -placement
    }
    set changed 0
    set collateral 0
    set maximum 0
    set moved_names {}
    if {[llength [$block getInsts]] != [dict size $before]} {error "Relocation changed instance inventory"}
    foreach inst [$block getInsts] {
      set name [$inst getName]
      if {![dict exists $before $name]} {error "Relocation created an instance"}
      set old [dict get $before $name]
      set now [position $inst]
      if {[lindex $old 4] ne [lindex $now 4] || [lindex $old 3] ne [lindex $now 3]} {error "Relocation changed a master or persistent placement status"}
      set distance [expr {max(abs([lindex $old 0] - [lindex $now 0]), abs([lindex $old 1] - [lindex $now 1]))}]
      if {$distance > $limit} {error "Realized displacement exceeds scope: $name"}
      set moved [expr {[lrange $old 0 2] ne [lrange $now 0 2]}]
      if {$moved} {lappend moved_names $name}
      if {$moved && ![dict exists $requested $name]} {
        if {$kind eq "macro" || ![layout::movable $inst $stage] || [[$inst getMaster] isBlock]} {error "A protected instance moved: $name"}
        incr collateral
        validate_box $inst $core 0
      }
      if {[dict exists $requested $name]} {
        incr changed $moved
        validate_box $inst $core $halo
      }
      set maximum [expr {max($maximum, $distance)}]
    }
    if {$connections ne [logical_signature]} {error "Relocation changed logical connectivity"}
    if {$changed == 0} {error "Legalization realized no requested relocation"}
    set diff [open [file join $out relocation-diff.tsv] w]
    foreach name [lsort $moved_names] {
      set old [dict get $before $name]
      set now [position [$block findInst $name]]
      puts $diff [join [list [layout::hex $name] [expr {[lindex $old 0] / double($dbu)}] [expr {[lindex $old 1] / double($dbu)}] \
                            [lindex $old 2] [expr {[lindex $now 0] / double($dbu)}] [expr {[lindex $now 1] / double($dbu)}] [lindex $now 2]] "\t"]
    }
    close $diff
    set handle [open [file join $out relocation-result.tsv] w]
    puts $handle [join [list relocation_result_v1 $changed $collateral [expr {$maximum / double($dbu)}]] "\t"]
    foreach name [lsort [dict keys $requested]] {
      set old [dict get $before $name]
      set now [position [dict get $requested $name]]
      puts $handle [join [list [layout::hex $name] [expr {[lindex $old 0] / double($dbu)}] [expr {[lindex $old 1] / double($dbu)}] \
                              [lindex $old 2] [expr {[lindex $now 0] / double($dbu)}] [expr {[lindex $now 1] / double($dbu)}] [lindex $now 2]] "\t"]
    }
    close $handle
  }
}
