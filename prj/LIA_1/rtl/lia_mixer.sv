//  rtl/lia_mixer.sv
//
//  mixer part of Lock in: multiply each adc sample by cos and sin references from dds module
//      x_o = adc * ref_cos   (in-phase, becomes X after filtering)
//      y_o = adc * ref_sin   (quadrature, becomes Y after filtering)  
//
//  Widths are 14 x 14 bit signed -> 28 bit signed... worst case (-8192) * (-8192) = 2^26 needs all
//  28 bits, so no rounding or saturation needed -> products are exact.
//
// Latency is 2 clock cycles, same for both channels. these should map onto registers in DSP48 slice (one per product),
// that should work at clk f of 125 MHz.adc
//
// reference must be dds output before amplitude scaling, such that the LIAs gain does not change with the drive amplitude!

module lia_mixer #(
    parameter int DATA_W = 14   //data width input
) (
    input logic clk,
    input logic signed [DATA_W-1: 0]    adc,    // adc data in, 2s complement and 14 bit
    input logic signed [DATA_W-1: 0]    cos_ref,   // reference cosine (unscaled, i.e. no amp multiplication) from dds module
    input logic signed [DATA_W-1: 0]    sin_ref,    // ref sine (same as for cosine)
    output logic signed [2*DATA_W-1: 0] x_o,        // adc*cos, exact
    output logic signed [2*DATA_W-1: 0] y_o         // adc*sin, exact
);

    // input registers, to capture data (pipeline)
    logic signed [DATA_W-1: 0] adc_r, cos_r, sin_r;

    always_ff @(posedge clk) begin
        adc_r <= adc;
        cos_r <= cos_ref;
        sin_r <= sin_ref;
    end

    // next compute products. since both operands are signed the operation is signed. 
    // use synthesis attribute (* ... *) to specifiy to vivado to use a dedicated DSP slice and not build multiplication out of LUTs
    (* use_dsp="yes" *) logic signed [2*DATA_W-1: 0] x_p, y_p;
    assign x_p = adc_r * cos_r;
    assign y_p = adc_r * sin_r;

    // capture output in register
    always_ff @(posedge clk) begin
        x_o <= x_p;
        y_o <= y_p;
    end



endmodule
