//  rtl/cic_decimator.sv
//
//  CIC decimation filter (Hogenauer architecture -> comb stage on decimated side (noble identites))
//      This first version is unpruned to have it as a baseline and compare to the pruned version (following hogenauer)
//      Params: -> decimation factor R = 2**LOG2_R (256), N stages (3) and delay M=1
//      Transfer fct -> H(z) = ((1 - z^-R) / (1 - z^-1))^N
//      DC gain -> R^N = 2^(N*LOG2_R)
//
//  Current default params are: IN_W = 28, LOG2_R = 8 (R = 256), N = 3
//                              -> internal width W = 28 + 3*8 = 52 bits, output 32 bits = input scale + 4 extra bits
//
//  Architecture/Structure: N integrators at full rate (pipelined) -> sample every Rth value -> N combs at low rate -> round to nearest 
//                          -> dout (with a one-cycle dout_valid strobe every R clock cycles)
//  
//  Account for Wraparound: integrator width W chosen using 2s complement and equation (10–35) in Understanding DSP by Lyon
//                          -> final result is guaranteed to fit into W bits (the wrap arounds cancel exactly)
//
//  Pipelined:  integrator uses pipeline architecture from figure 10–42 from UDSP by Lyon. combs have one stage per clock cycle after the
//              decimation instant. Total latency is fixed number of cycles (testbench checks it)
//
//  Reset is synchronous and active high (like for DDS) -> it clears all states such that filter starts from all zero history
//
// latency is i think now 517 cycles: 3 for integrator regs, 2 × 256 = 512 cycles, because comb 2 and comb 3 each take the 
//      previous stages result from one decimation period earlier, 2 cycles for decim_d and the output register.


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


////////////////////////////////////////////
// Integrator stage (pipelined architecture since needs to run at 125 MHz -> Lyon understanding DSP Fig. 10–42)
////////////////////////////////////////////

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


////////////////////////////////////////////
// decimation strobe (decimate by R=256)
////////////////////////////////////////////

logic [LOG2_R-1: 0] cnt;    // counter to R
logic decim;    //pulled high for one cycle every R cycles

always_ff @(posedge clk) begin  // counter ff
    if (rst) begin
        cnt <= '0;
    end else begin
        cnt <= cnt + 1'b1;  // wraps from R-1 to 0
    end
end

assign decim = (cnt == LOG2_R'(R-1));    // use a system verilog sizecast command: take existing expression (R-1) here and forces it to a bit width of LOG"_R bits. 


////////////////////////////////////////////
// comb stage/ derivative filter stage
////////////////////////////////////////////

/* there is a low latency alternative for the comb stage (but then update adders still at main clk speed not clk/R) (LATENCY is 4 clk cycles)
logic signed [W-1:0] comb [0:N];
logic signed [W-1:0] prev [1:N];
logic        [N:0]   vld;

always_ff @(posedge clk) begin
    if (rst) begin
        comb[0] <= '0;
        vld[0]  <= 1'b0;
    end else begin
        vld[0] <= decim;
        if (decim) comb[0] <= integ[N];    // take the decimated sample
    end
end

for (genvar j = 1; j <= N; j++) begin : g_comb
    always_ff @(posedge clk) begin
        if (rst) begin
            comb[j] <= '0;
            prev[j] <= '0;
            vld[j]  <= 1'b0;
        end else begin
            vld[j] <= vld[j-1];
            if (vld[j-1]) begin
                comb[j] <= comb[j-1] - prev[j];   // y[m] = x[m] - x[m-1]
                prev[j] <= comb[j-1];
            end
        end
    end
end
*/

// LATENCY is 3 decimation periods (still much shorter than the shortest time constant of the IIR filter, so should not be a problem)
logic signed [W-1:0] comb [0:N]; // pipeline registers of N comb stages
logic signed [W-1:0] prev [0:N]; // delay registers of the comb stages

for (genvar j = 1; j <= N; j++) begin : g_comb
    logic signed [W-1:0] comb_in;   // input of the jth comb stage

    if (j == 1) begin : g_first
        assign comb_in = integ[N];     // the decimated integrator output
    end else begin : g_next
        assign comb_in = comb[j-1];
    end

    always_ff @(posedge clk) begin
        if (rst) begin
            comb[j] <= '0;
            prev[j] <= '0;
        end else if (decim) begin   // only update on Rth cycle using decim as the strobe/clock enable signal
            comb[j] <= comb_in - prev[j];   // y[m] = x[m] - x[m-1]
            prev[j] <= comb_in;
        end
    end
end



////////////////////////////////////////////
//  output stage -> round to nearest and drop lower SHIFT bits
////////////////////////////////////////////

localparam logic signed [W-1:0] HALF = W'(1) <<< (SHIFT - 1); // is exactly half of an output LSB -> used for rounding to avoid DC offset of truncation
logic decim_d;  // since comb[N] is a register, we need to delay the decim signal to the next stage by one cycle (what it takes for comb[N] to update to new value)
                // -> marks the cycle in which comb[N] already holds the new value!

always_ff @(posedge clk) begin

    if (rst) begin
        decim_d <= 1'b0;
        dout <= '0;
        dout_valid <= 1'b0;
    end else begin
        decim_d <= decim;
        dout_valid <= decim_d;
        if (decim_d) begin
            dout <= OUT_W'((comb[N] + HALF) >>> SHIFT);     // round and shift to keep only OUT_W bits
        end 
    end
    
end


    
endmodule













































