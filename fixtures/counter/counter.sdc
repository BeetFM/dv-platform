set_units -time ns -capacitance fF
create_clock -name core_clock -period 2.0 [get_ports clk]
set_clock_uncertainty 0.05 [get_clocks core_clock]
set_input_delay 0.2 -clock core_clock [get_ports {reset enable}]
set_output_delay 0.2 -clock core_clock [get_ports {count[*]}]
set_load 5.0 [all_outputs]
