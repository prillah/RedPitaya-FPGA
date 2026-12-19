`timescale 1 ns / 1 ps

// lia_axil_regs: AXI4-Lite slave with two registers for the LIA project
//
// Derived from the AXI4-Lite slave template that Vivado 2025.1 generates (from "Create and Package New IP").
// Changes compared with that template is marked with "// LIA:"
//
//   offset  name  access  content
//   0x00    FTW   r/w     32-bit DDS tuning word        (reset 0) -> ftw_o
//   0x04    AMP   r/w     16-bit gain, bits 15:0 used   (reset 0) -> amp_o
//   0x08    -     r       reads 0, writes ignored
//   0x0C    ADC   r       reads adc_a and adc_b data
//	 0x10    X     r       demodulator output X, signed 32 bit. Reading X also latches Y and count -> then y and count read afterwards come from same instant as X
//	 0x14    Y     r       demodulator output Y
//   0x18   COUNT  r       number of demodulator updates since reset
//
// Read order for a consistent sample: X first, then Y and COUNT (in any order).
//
// The slave sees only the low C_S_AXI_ADDR_WIDTH address bits, so its 32-byte space repeats
// inside the larger window that the interconnect assigns to it

	module lia_axil_regs #
	(
		// Users to add parameters here

		// User parameters ends
		// Do not modify the parameters beyond this line

		// Width of S_AXI data bus
		parameter integer C_S_AXI_DATA_WIDTH	= 32,
		// Width of S_AXI address bus
		parameter integer C_S_AXI_ADDR_WIDTH	= 5
	)
	(
		// Users to add ports here
		output wire [31:0] ftw_o,   // LIA: tuning word to the DDS (register 0)
		output wire [15:0] amp_o,   // LIA: amplitude gain to the scaler (register 1)
		input wire [13:0] adc_a_i,	// ADC sample IN1, signed 14 bits, S_AXI_ACLK domain (register 3, bits 15:0)
		input wire [13:0] adc_b_i,	// ADC sample IN2, signed 14 bits, S_AXI_ACLK domain (register 3, bits 31:16)
		input wire [31:0] res_x_i,	// demodulator X     (register 4)
		input wire [31:0] res_y_i,	// demodulator Y    (register 5) -> same sample as res_x_i
		input wire [31:0] res_cnt_i,// demodulator counter COUNT     (register 6) -> same sample as res_x_i

		// User ports ends
		// Do not modify the ports beyond this line

		// Global Clock Signal
		input wire  S_AXI_ACLK,
		// Global Reset Signal. This Signal is Active LOW
		input wire  S_AXI_ARESETN,
		// Write address (issued by master, acceped by Slave)
		input wire [C_S_AXI_ADDR_WIDTH-1 : 0] S_AXI_AWADDR,
		// Write channel Protection type. This signal indicates the
    	// privilege and security level of the transaction, and whether
    	// the transaction is a data access or an instruction access.
		input wire [2 : 0] S_AXI_AWPROT,
		// Write address valid. This signal indicates that the master signaling
    	// valid write address and control information.
		input wire  S_AXI_AWVALID,
		// Write address ready. This signal indicates that the slave is ready
    	// to accept an address and associated control signals.
		output wire  S_AXI_AWREADY,
		// Write data (issued by master, acceped by Slave) 
		input wire [C_S_AXI_DATA_WIDTH-1 : 0] S_AXI_WDATA,
		// Write strobes. This signal indicates which byte lanes hold
    	// valid data. There is one write strobe bit for each eight
    	// bits of the write data bus.    
		input wire [(C_S_AXI_DATA_WIDTH/8)-1 : 0] S_AXI_WSTRB,
		// Write valid. This signal indicates that valid write
    	// data and strobes are available.
		input wire  S_AXI_WVALID,
		// Write ready. This signal indicates that the slave
    	// can accept the write data.
		output wire  S_AXI_WREADY,
		// Write response. This signal indicates the status
    	// of the write transaction.
		output wire [1 : 0] S_AXI_BRESP,
		// Write response valid. This signal indicates that the channel
    	// is signaling a valid write response.
		output wire  S_AXI_BVALID,
		// Response ready. This signal indicates that the master
    	// can accept a write response.
		input wire  S_AXI_BREADY,
		// Read address (issued by master, acceped by Slave)
		input wire [C_S_AXI_ADDR_WIDTH-1 : 0] S_AXI_ARADDR,
		// Protection type. This signal indicates the privilege
    	// and security level of the transaction, and whether the
    	// transaction is a data access or an instruction access.
		input wire [2 : 0] S_AXI_ARPROT,
		// Read address valid. This signal indicates that the channel
    	// is signaling valid read address and control information.
		input wire  S_AXI_ARVALID,
		// Read address ready. This signal indicates that the slave is
    	// ready to accept an address and associated control signals.
		output wire  S_AXI_ARREADY,
		// Read data (issued by slave)
		output wire [C_S_AXI_DATA_WIDTH-1 : 0] S_AXI_RDATA,
		// Read response. This signal indicates the status of the
    	// read transfer.
		output wire [1 : 0] S_AXI_RRESP,
		// Read valid. This signal indicates that the channel is
    	// signaling the required read data.
		output wire  S_AXI_RVALID,
		// Read ready. This signal indicates that the master can
    	// accept the read data and response information.
		input wire  S_AXI_RREADY
	);

	// AXI4LITE signals
	reg [C_S_AXI_ADDR_WIDTH-1 : 0] 	axi_awaddr;
	reg  	axi_awready;
	reg  	axi_wready;
	reg [1 : 0] 	axi_bresp;
	reg  	axi_bvalid;
	reg [C_S_AXI_ADDR_WIDTH-1 : 0] 	axi_araddr;
	reg  	axi_arready;
	reg [1 : 0] 	axi_rresp;
	reg  	axi_rvalid;
	reg [C_S_AXI_DATA_WIDTH-1 : 0] 	axi_rdata;   // LIA: registered read data (stable while RVALID)

	// Example-specific design signals
	// local parameter for addressing 32 bit / 64 bit C_S_AXI_DATA_WIDTH
	// ADDR_LSB is used for addressing 32/64 bit registers/memories
	// ADDR_LSB = 2 for 32 bits (n downto 2)
	// ADDR_LSB = 3 for 64 bits (n downto 3)
	localparam integer ADDR_LSB = (C_S_AXI_DATA_WIDTH/32) + 1;
    // byte addresses are 0000 (0x00), 0100 (0x04), 1000 (0x08), so 2 lowest bits always 0
	localparam integer OPT_MEM_ADDR_BITS = 2;
    // combined address slicing will be [ADDR_LSB + OPT_MEM_ADDR_BITS : ADDR_LSB]
	//----------------------------------------------
	//-- Signals for user logic register space example
	//------------------------------------------------
	//-- Number of Slave Registers 4 (only use 2 of 4 possible ones)
	reg [C_S_AXI_DATA_WIDTH-1:0]	slv_reg0;   // LIA: FTW (offset 0x00), 32 bit
	reg [15:0]	slv_reg1;   // LIA: AMP (offset 0x04), only 16 bit stored
	// LIA: slv_reg2 (nothing at offset 0x08)
	// -> offset 0x0C reads ADC data, no need for slave register because data already stored on PL side in register 
	//    (unlike with FTW, AMP where need place to store value on PL side st DDS can read it)

	reg [31:0] y_hold;	// LIA: Y latched when X is read (offset 0x14)
	reg [31:0] count_hold;	// LIA: COUNT latched when X is read (offset 0x18)

	integer	 byte_index;

	// I/O Connections assignments

	assign S_AXI_AWREADY	= axi_awready && !axi_bvalid;   // LIA: no new address accepted while a write response is pending
	// LIA: assign S_AXI_WREADY moved below the state machine declarations (since it uses state_write)
	assign S_AXI_BRESP	= axi_bresp;
	assign S_AXI_BVALID	= axi_bvalid;
	assign S_AXI_ARREADY	= axi_arready;
	assign S_AXI_RRESP	= axi_rresp;
	assign S_AXI_RVALID	= axi_rvalid;
	//state machine varibles 
	reg [1:0] state_write;
	reg [1:0] state_read;
	//State machine local parameters
	localparam Idle = 2'b00,Raddr = 2'b10,Rdata = 2'b11 ,Waddr = 2'b10,Wdata = 2'b11;
	// LIA: accept write data only while no response is pending, and only once the address is known
    // (arriving together with the data, or already stored: state Wdata). Data before address should wait.
	assign S_AXI_WREADY	= axi_wready && !axi_bvalid && (S_AXI_AWVALID || state_write == Wdata);
	// Implement Write state machine
	// Outstanding write transactions are not supported by the slave i.e., master should assert bready to receive response on or before it starts sending the new transaction
	always @(posedge S_AXI_ACLK)                                 
	  begin                                 
	     if (S_AXI_ARESETN == 1'b0)                                 
	       begin                                 
	         axi_awready <= 0;                                 
	         axi_wready <= 0;                                 
	         axi_bvalid <= 0;                                 
	         axi_bresp <= 0;                                 
	         axi_awaddr <= 0;                                 
	         state_write <= Idle;                                 
	       end                                 
	     else                                  
	       begin                                 
	         case(state_write)                                 
	           Idle:                                      
	             begin                                 
	               if(S_AXI_ARESETN == 1'b1)                                  
	                 begin                                 
	                   axi_awready <= 1'b1;                                 
	                   axi_wready <= 1'b1;                                 
	                   state_write <= Waddr;                                 
	                 end                                 
	               else state_write <= state_write;                                 
	             end                                 
	           Waddr:        //At this state, slave is ready to receive address along with corresponding control signals and first data packet. Response valid is also handled at this state                                 
	             begin                                 
	               if (S_AXI_AWVALID && S_AXI_AWREADY)                                 
	                  begin                                 
	                    axi_awaddr <= S_AXI_AWADDR;                                 
	                    if(S_AXI_WVALID && S_AXI_WREADY)   // LIA: was if(S_AXI_WVALID) before                                 
	                      begin                                   
	                        axi_awready <= 1'b1;                                 
	                        state_write <= Waddr;                                 
	                        axi_bvalid <= 1'b1;                                 
	                      end                                 
	                    else                                  
	                      begin                                 
	                        axi_awready <= 1'b0;                                 
	                        state_write <= Wdata;                                 
	                        if (S_AXI_BREADY && axi_bvalid) axi_bvalid <= 1'b0;                                 
	                      end                                 
	                  end                                 
	               else                                  
	                  begin                                 
	                    state_write <= state_write;                                 
	                    if (S_AXI_BREADY && axi_bvalid) axi_bvalid <= 1'b0;                                 
	                   end                                 
	             end                                 
	          Wdata:        //At this state, slave is ready to receive the data packets until the number of transfers is equal to burst length                                 
	             begin                                 
	               if (S_AXI_WVALID && S_AXI_WREADY)   // LIA: was if (S_AXI_WVALID) before                                
	                 begin                                 
	                   state_write <= Waddr;                                 
	                   axi_bvalid <= 1'b1;                                 
	                   axi_awready <= 1'b1;                                 
	                 end                                 
	                else                                  
	                 begin                                 
	                   state_write <= state_write;                                 
	                   if (S_AXI_BREADY && axi_bvalid) axi_bvalid <= 1'b0;                                 
	                 end                                              
	             end                                 
	          default: state_write <= Idle;   // LIA: unreachable encoding 2'b01 -> recover safely
	          endcase                                 
	        end                                 
	      end                                 

	// Implement memory mapped register select and write logic generation
	// The write data is accepted and written to memory mapped registers when
	// axi_awready, S_AXI_WVALID, axi_wready and S_AXI_WVALID are asserted. Write strobes are used to
	// select byte enables of slave registers while writing.
	// These registers are cleared when reset (active low) is applied.
	// Slave register write enable is asserted when valid address and data are available
	// and the slave is ready to accept the write address and write data.
	 

	always @( posedge S_AXI_ACLK )
	begin
	  if ( S_AXI_ARESETN == 1'b0 )
	    begin
	      slv_reg0 <= 0;
	      slv_reg1 <= 0;
	    end 
	  else begin
	    if (S_AXI_WVALID && S_AXI_WREADY)   // LIA: was if (S_AXI_WVALID) before
	      begin
	        // LIA: was (S_AXI_AWVALID) ? live : stored. In state Wdata the address was stored earlier,
	        // and S_AXI_AWVALID may already belong to the NEXT transaction, so decide by state instead.
	        case ( (state_write == Wdata) ? axi_awaddr[ADDR_LSB+OPT_MEM_ADDR_BITS:ADDR_LSB]
	                                      : S_AXI_AWADDR[ADDR_LSB+OPT_MEM_ADDR_BITS:ADDR_LSB] )
	          3'h0:
	            for ( byte_index = 0; byte_index <= (C_S_AXI_DATA_WIDTH/8)-1; byte_index = byte_index+1 )
	              if ( S_AXI_WSTRB[byte_index] == 1 ) begin
	                // Respective byte enables are asserted as per write strobes 
	                // Slave register 0
	                slv_reg0[(byte_index*8) +: 8] <= S_AXI_WDATA[(byte_index*8) +: 8];
	              end  
	          3'h1:
	            for ( byte_index = 0; byte_index <= 1; byte_index = byte_index+1 )   // LIA: 16-bit register, two bytes
	              if ( S_AXI_WSTRB[byte_index] == 1 ) begin
	                // Respective byte enables are asserted as per write strobes 
	                // Slave register 1
	                slv_reg1[(byte_index*8) +: 8] <= S_AXI_WDATA[(byte_index*8) +: 8];
	              end  
	          default : begin
	                      slv_reg0 <= slv_reg0;
	                      slv_reg1 <= slv_reg1;
	                    end
	        endcase
	      end
	  end
	end    

	// Implement read state machine
	  always @(posedge S_AXI_ACLK)                                       
	    begin                                       
	      if (S_AXI_ARESETN == 1'b0)                                       
	        begin                                       
	         //asserting initial values to all 0's during reset                                       
	         axi_arready <= 1'b0;                                       
	         axi_rvalid <= 1'b0;                                       
	         axi_rresp <= 2'b00;   // LIA: was 1'b0 (width mismatch, axi_rresp is 2 bits)    
			 y_hold <= 0;          // LIA
	         count_hold <= 0;        // LIA                                              
	         state_read <= Idle;                                       
	        end                                       
	      else                                       
	        begin                                       
	          case(state_read)                                       
	            Idle:     //Initial state inidicating reset is done and ready to receive read/write transactions                                       
	              begin                                                
	                if (S_AXI_ARESETN == 1'b1)                                        
	                  begin                                       
	                    state_read <= Raddr;                                       
	                    axi_arready <= 1'b1;                                       
	                  end                                       
	                else state_read <= state_read;                                       
	              end                                       
	            Raddr:        //At this state, slave is ready to receive address along with corresponding control signals                                       
	              begin                                       
	                if (S_AXI_ARVALID && S_AXI_ARREADY)                                       
	                  begin                                       
	                    state_read <= Rdata;                                       
	                    axi_araddr <= S_AXI_ARADDR;                                       
	                    axi_rvalid <= 1'b1;                                       
	                    // LIA: take a snapshot of the register NOW, so RDATA cannot change while RVALID is high
	                    case (S_AXI_ARADDR[ADDR_LSB+OPT_MEM_ADDR_BITS:ADDR_LSB])
	                      3'h0:    axi_rdata <= slv_reg0;
	                      3'h1:    axi_rdata <= {16'b0, slv_reg1};   // AMP zero-extended
						  // capture both adc samples, sign extended to 16 bits from 14. IN2 in [31:16], IN1 in [15:0]
						  // capture done at read address handshake, then both values come from the same clk cycle 
						  3'h3:	   axi_rdata <= {{2{adc_b_i[13]}}, adc_b_i, {2{adc_a_i[13]}}, adc_a_i};
						  // LIA: reading X also latches Y and COUNT of the same clock cycle, so the
	                      // three values belong together even though they need three separate bus reads
						  3'h4:	begin
	                                 axi_rdata <= res_x_i;
	                                 y_hold    <= res_y_i;
	                                 count_hold  <= res_cnt_i;
	                            end
						  3'h5: 	axi_rdata <= y_hold;
	                      3'h6:    	axi_rdata <= count_hold;
	                      default: axi_rdata <= 0;
	                    endcase
	                    axi_arready <= 1'b0;                                       
	                  end                                       
	                else state_read <= state_read;                                       
	              end                                       
	            Rdata:        //At this state, slave is ready to send the data packets until the number of transfers is equal to burst length                                       
	              begin                                           
	                if (S_AXI_RVALID && S_AXI_RREADY)                                       
	                  begin                                       
	                    axi_rvalid <= 1'b0;                                       
	                    axi_arready <= 1'b1;                                       
	                    state_read <= Raddr;                                       
	                  end                                       
	                else state_read <= state_read;                                       
	              end                                       
	            default: state_read <= Idle;   // LIA: unreachable encoding 2'b01 -> recover safely
	           endcase                                       
	          end                                       
	        end                                         
	// Implement memory mapped register select and read logic generation
	assign S_AXI_RDATA = axi_rdata;   // LIA: was a combinational mux on axi_araddr (RDATA could change under RVALID)
	// Add user logic here
	assign ftw_o = slv_reg0;   // LIA
	assign amp_o = slv_reg1;   // LIA
	// User logic ends

	endmodule
