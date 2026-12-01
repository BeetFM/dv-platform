namespace eval layout {
  variable allowed_macros {}
  proc load_policy {path} {
    variable allowed_macros
    set handle [open $path r]
    set lines [split [string trimright [read $handle] "\n"] "\n"]
    close $handle
    if {[lindex $lines 0] ne "macro_policy_v1" || [llength $lines] > 65} {error "Invalid macro relocation policy"}
    foreach line [lrange $lines 1 end] {dict set allowed_macros [encoding convertfrom utf-8 [binary decode hex $line]] 1}
  }

  proc hex {value} {binary encode hex [encoding convertto utf-8 $value]}

  proc clock_connected {inst} {
    foreach terminal [$inst getITerms] {
      set net [$terminal getNet]
      if {$net ne "NULL" && [$net getSigType] eq "CLOCK"} {return 1}
    }
    return 0
  }

  proc movable {inst stage} {
    variable allowed_macros
    if {![$inst isPlaced] || [$inst isDoNotTouch] || [$inst isPhysicalOnly]} {return 0}
    if {[[$inst getMaster] isBlock]} {return [expr {$stage eq "floorplan" && [dict exists $allowed_macros [$inst getName]]}]}
    if {[$inst isFixed]} {return 0}
    if {$stage eq "cts" && [clock_connected $inst]} {return 0}
    return 1
  }

  proc halo {inst} {
    set box [$inst getHalo]
    if {$box eq "NULL"} {return 0}
    expr {max([$box xMin], [$box yMin], [$box xMax], [$box yMax])}
  }

  proc orientations {master} {
    set allowed {R0}
    if {[$master getSymmetryX]} {lappend allowed MX}
    if {[$master getSymmetryY]} {lappend allowed MY}
    if {[$master getSymmetryX] && [$master getSymmetryY]} {lappend allowed R180}
    if {[$master getSymmetryR90]} {
      lappend allowed R90 R180 R270
      if {[$master getSymmetryX] || [$master getSymmetryY]} {lappend allowed MX MY MXR90 MYR90}
    }
    return [lsort -unique $allowed]
  }

  proc catalog {stage out} {
    set block [ord::get_db_block]
    set dbu [$block getDbUnitsPerMicron]
    set core [$block getCoreArea]
    set handle [open [file join $out layout.tsv] w]
    puts $handle [join [list layout_v1 $dbu [$core xMin] [$core yMin] [$core xMax] [$core yMax] [[ord::get_db_tech] getManufacturingGrid]] "\t"]
    set critical {}
    if {$stage ne "floorplan"} {
      foreach path [find_timing_paths -path_delay max -group_path_count 5 -sort_by_slack] {
        foreach point [get_property $path points] {
          set pin [get_full_name [get_property $point pin]]
          set separator [string last / $pin]
          if {$separator < 0} {continue}
          set name [string range $pin 0 [expr {$separator - 1}]]
          if {[$block findInst $name] ne "NULL" && $name ni $critical} {lappend critical $name}
        }
      }
    }
    set names {}
    foreach inst [$block getInsts] {lappend names [$inst getName]}
    set ordered $critical
    set seen {}
    foreach name $critical {dict set seen $name 1}
    foreach name [lsort $names] {if {![dict exists $seen $name]} {lappend ordered $name}}
    set cells 0
    set macros 0
    foreach name $ordered {
      set inst [$block findInst $name]
      set master [$inst getMaster]
      if {[$master isBlock]} {
        if {$macros >= 32} {continue}
        set kind macro
        incr macros
      } elseif {[$master isCore] && [movable $inst $stage]} {
        if {$cells >= 64} {continue}
        set kind cell
        incr cells
      } else {continue}
      set box [$inst getBBox]
      puts $handle [join [list $kind [hex $name] [hex [$master getName]] [$box xMin] [$box yMin] \
                              [$box getDX] [$box getDY] [$inst getOrient] [movable $inst $stage] [expr {$name in $critical}] [halo $inst] \
                              [join [orientations $master] ,]] "\t"]
    }
    close $handle
  }
}
