`timescale 1ns/1ps
module aes_kat;
  reg clk = 0;
  reg rst = 0;
  reg ld = 0;
  reg [127:0] key = 128'h000102030405060708090a0b0c0d0e0f;
  reg [127:0] text_in = 128'h00112233445566778899aabbccddeeff;
  wire done;
  wire [127:0] text_out;
  aes_cipher_top dut(clk, rst, ld, done, key, text_in, text_out);
  always #5 clk = ~clk;
  initial begin
    repeat (3) @(negedge clk);
    rst = 1;
    ld = 1;
    @(negedge clk);
    ld = 0;
    wait (done === 1'b1);
    #2;
    if (text_out !== 128'h69c4e0d86a7b0430d8cdb78070b4c55a)
      $fatal(1, "AES-128 known-answer mismatch: %h", text_out);
    $display("AES-128 known-answer vector passed");
    $finish;
  end
  initial #1000 $fatal(1, "AES-128 known-answer timeout");
endmodule
