// New orchestration fixture; synchronous reset, increment when enabled.
module counter(input clk, input reset, input enable, output reg [15:0] count);
  always @(posedge clk)
    if (reset) count <= 16'b0;
    else if (enable) count <= count + 1'b1;
endmodule
