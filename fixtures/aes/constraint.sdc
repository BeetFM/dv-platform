# Timing-stress experiment; fixed throughout the agent run.
set_units -time ns -capacitance fF
create_clock -name core_clock -period 0.50 [get_ports clk]
set_clock_uncertainty 0.025 [get_clocks core_clock]
set_input_delay 0.10 -clock core_clock [all_inputs -no_clocks]
set_output_delay 0.10 -clock core_clock [all_outputs]
set_load 5.0 [all_outputs]
