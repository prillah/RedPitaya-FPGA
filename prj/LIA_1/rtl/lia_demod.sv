// rtl/lia_demod.sv
//
// Module for the demodulation and lock in part of the LIA 
//
// ADC -> lia_mixer -> cic_decimator -> result registers (x and y components)
//
// Result registers update together once per CIC output (so every 256 clk cycles)
//
// Count counts the number of updates since reset (wraps 2**32, so after roughly 2.4 hours)
// -> gives a clear timestamp for e.g. ring downs later and also lets PS software see if there is a new value and how many were skipped btw reads
//
// Later will put the IIR lowpass between CIC out and result registers
//
// Scale: CIC DC gain 2^24, output shift 20 -> x_o = 16 * mean(adc * ref_cos)
// For adc = A*cos(wt + phi) and a reference of peak C:  x_o = 8*A*C*cos(phi),  y_o = -8*A*C*sin(phi)
//
// Latency: mixer 2 + CIC (517 from CIC input to dout) + result register 1 = 521
//
//
//


module lia_demod #(
    parameter int DATA_W = 14,
    parameter int OUT_W = 32,
    parameter int LOG2_R = 8,
    parameter int N = 3
) (
    input logic clk,
    input logic reset,
    input logic signed [DATA_W-1:0] adc,
    input logic signed [DATA_W-1:0] cos_ref,
    input logic signed [DATA_W-1:0] sin_ref,
    output logic signed [OUT_W-1:0] x_o,
    output logic signed [OUT_W-1:0] y_o,
    output logic [32-1:0] count_o,
    output logic valid_o
);

localparam int PROD_W = 2*DATA_W;

logic signed [PROD_W-1:0] x_mix, y_mix;
logic signed [OUT_W-1:0] x_cic, y_cic;
logic x_cic_valid;
/* verilator lint_off UNUSEDSIGNAL */
logic                     y_cic_valid;  // turn LINT warnings off, since this driven signal is not used later
/* verilator lint_on UNUSEDSIGNAL */

lia_mixer #(.DATA_W(DATA_W)) i_mixer (
    .clk(clk), .adc(adc), .cos_ref(cos_ref), .sin_ref(sin_ref), .x_o(x_mix), .y_o(y_mix)
);

cic_decimator #(.IN_W(PROD_W), .LOG2_R(LOG2_R), .N(N), .OUT_W(OUT_W)) i_cic_x(
    .clk(clk), .din(x_mix), .rst(reset), .dout(x_cic), .dout_valid(x_cic_valid)
);

cic_decimator #(.IN_W(PROD_W), .LOG2_R(LOG2_R), .N(N), .OUT_W(OUT_W)) i_cic_y(
    .clk(clk), .din(y_mix), .rst(reset), .dout(y_cic), .dout_valid(y_cic_valid)
);

// both CICs share reset and clk, so can use only x_cic_valid strobe to tell when output is updated

// results registers
always_ff @(posedge clk) begin

    if (reset) begin
        x_o <= '0;
        y_o <= '0;
        count_o <= '0;
        valid_o <= 1'b0;
    end else begin
        valid_o <= x_cic_valid;
        if (x_cic_valid) begin
            x_o <= x_cic;
            y_o <= y_cic;
            count_o <= count_o + 1;
        end
    end
end

endmodule