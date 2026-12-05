//  rtl/cic_decimator.sv
//
//
//
//
//
//
//
//
//
//
//
//
//
//
//
//
//
//



module cic_decimator #(
    parameter int IN_W = 28,    // width of input
    parameter int LOG2_R = 8,   // makes some calc easier if define log2(R)=log2(256)=8 here
    parameter int N = 3,        // order of cic filter, i.e. how many stages
    parameter int OUT_W = 32    // output width in bits, the cic gain leads to internal 52 bits, so 24 bits are due to gain and carry no information -> due to averaging in cic a few bits of the 24 become meaningful -> n_eff \approx 465.5 and thus log2(sqrt(n_eff)) = 4 (probably not needed but 32 is anyway power of 2 so no real hardware usage difference if 28 or 32)
) (
    input logic clk,
    input logic signed [IN_W-1: 0] din,
    input logic rst,
    output logic signed [OUT_W-1: 0] dout,
    output logic dout_valid         // strobe signal to next LPF stage that tells them when the output of the decimated signal actually changes (reducing the "clk") -> could use a counter in LPF stage but then would need to sync CIC and this counter in the LPF...

);

localparam int W = IN_W + N*LOG2_R; // register width such that there is no overflow using 2s complement (-> formula in Understanding DSP by Lyon)
localparam int R = 1 << LOG2_R;     // 2**LOG2_R gives back R = 256
localparam int SHIFT = W - OUT_W;       // number of lower bits to drop at the output

// Check at elaboration that rounding cant overflow only if OUT_W >= IN_w
if (OUT_W<IN_W) begin: g_bad_width
    $error("cic_decimator: OUT_W must be >= IN_W");
end



// Integrator stage (pipelined architecture since needs to run at 125 MHz -> Lyon understanding DSP Fig. 10–42)
logic signed [W-1:0] integ [1:N];   // registers for the pipelined integrator stage (N integrators)
logic signed [W-1:0] din_ext;   // for sign extended input data, to fit the CIC stage width

assign din_ext = W'(din);   // size cast of a signed value

for (genvar i=1; i<= N; i++) begin: g_integ
    logic signed [W-1:0] integ_in;  // input of the i-th intgerator stage
    logic signed [W-1:0] sum;       // adder output of the integrators
    if (i == 1) begin: g_first
        assign integ_in = din_ext;  // take in the external input in the first integrator stage
    end else begin: g_nex
        assign integ_in = integ[i-1];   // afterwards input is the previous integrator stage
    end

    assign sum = integ[i] + integ_in;   // adder part

    always_ff @(posedge clk) begin:     // registers of pipeline and z^-1 operation/delay
        if (rst) begin
            integ[i] <= '0;
        end else begin
            integ[i]<= sum;
        end
    end
end



// decimation strob (decimate by R=256)








// comb stage/ derivative filter stage


































    
endmodule













































