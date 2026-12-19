# tbn/test_lia_axil_regs.py
#
# cocotb testbench for the AXI4-Lite register slave (adapted from the Vivado template).
#   0x00  FTW  32-bit, read/write        -> ftw_o
#   0x04  AMP  16-bit, read/write        -> amp_o
#   0x08, 0x1C: read as 0, writes ignored
#   0x0C  ADC  read-only, both ADC samples
#   0x10  X, 0x14 Y, 0x18 COUNT: read-only demodulator result; reading X latches Y and COUNT
#
# Timing convention used everywhere in this file:
#   - The DUT's ffs update on the rising edge.
#   - The tbn changes inputs on the falling edge, half a period away from any
#     ff update, so never a race between "TB writes" and "DUT samples".
#   - After driving, wait for ReadOnly -> the simulator has then settled every combinational
#     path (e.g. WREADY depends combinationally on AWVALID...). nothing changes between this point
#     and the next rising edge -> what read here is exactly what ffs will see.
#   -> i.e. when VALID and READY both 1 in snapshot == handshake happens next rising edge

import random
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

###########################################
### Parameters                          ###
###########################################


CLK_PERIOD_NS = 10
FTW, AMP = 0x0, 0x4                      # register offsets (in bytes)
UNUSED = (0x8, 0x1C)                     # 0x0C is the ADC register, 0x10..0x18 the result
ADC = 0xC                                # read-only: IN2 sample in bits [31:16], IN1 sample in bits [15:0]
RES_X, RES_Y, RES_COUNT = 0x10, 0x14, 0x18   # read-only; reading X latches Y and COUNT
ADC_MIN, ADC_MAX = -2**13, 2**13 - 1     # signed 14-bit range: -8192 .. 8191
OKAY = 0b00                              # BRESP/RRESP code for "all good"
TIMEOUT = 50                             # cycles before declare the peripheral hung

IDLE_INPUTS = dict(S_AXI_AWVALID=0, S_AXI_AWADDR=0, S_AXI_AWPROT=0,
                   S_AXI_WVALID=0, S_AXI_WDATA=0, S_AXI_WSTRB=0,
                   S_AXI_BREADY=0,
                   S_AXI_ARVALID=0, S_AXI_ARADDR=0, S_AXI_ARPROT=0,
                   S_AXI_RREADY=0)

# Outputs of the slave we look at every cycle (short name -> port name)
OUTPUTS = dict(AWREADY="S_AXI_AWREADY", WREADY="S_AXI_WREADY",
               BVALID="S_AXI_BVALID", BRESP="S_AXI_BRESP",
               ARREADY="S_AXI_ARREADY", RVALID="S_AXI_RVALID",
               RDATA="S_AXI_RDATA", RRESP="S_AXI_RRESP",
               ftw="ftw_o", amp="amp_o")

###########################################
### Helper Functions                    ###
###########################################

def start_clock(dut):
    cocotb.start_soon(Clock(dut.S_AXI_ACLK, CLK_PERIOD_NS, unit="ns").start())

def to_int(value):
    """Signal value -> int or None"""
    try:
        return int(value)
    except ValueError:
        return None

async def cycle(dut, drive, reset=False):
    """Advances one clock period.

    drive: dict {port name: value} for this cycle. each input not mentioned goes back to its
           idle value -> each call is a complete description of masters pins
    Returns dict snapshot of slave outputs as next rising edge will see """

    await FallingEdge(dut.S_AXI_ACLK)
    dut.S_AXI_ARESETN.value = 0 if reset else 1          # active low reset
    for name, val in {**IDLE_INPUTS, **HELD_INPUTS, **drive}.items():   # later dict wins -> drive overrides idle ( ** unpacks a dict into the new one, when both contain the same key, the later one wins)
        getattr(dut, name).value = val
    await ReadOnly()    # await ReadOnly() pauses coroutine until the simulator has finished all activity in current time step (let all logic paths settle before reading any values)
    return {short: to_int(getattr(dut, port).value) for short, port in OUTPUTS.items()}

# Inputs that keep their value from cycle to cycle (unlike the AXI inputs, which fall back to IDLE_INPUTS).
# cycle() applies them at every falling edge, together with everything else.
HELD_INPUTS = {}


def set_adc(dut, a, b):
    """Set the two ADC sample inputs (signed 14-bit); they take effect at the next falling edge.

    We only record the values here instead of writing dut.adc_a_i directly: cycle() returns
    during the ReadOnly phase, where writing a signal is not allowed. cycle() applies them
    at the next falling edge, keeping the testbench's rule: inputs change only on falling edges.
    """
    HELD_INPUTS["adc_a_i"] = a & 0x3FFF  # two's complement: mask to 14 bits, like for din in test_amp_scale
    HELD_INPUTS["adc_b_i"] = b & 0x3FFF


def set_result(dut, x, y, count):
    """Set the demodulator result inputs (x, y signed 32 bit, count unsigned 32 bit), applied at the
    next falling edge like set_adc()."""
    HELD_INPUTS["res_x_i"] = x & 0xFFFFFFFF
    HELD_INPUTS["res_y_i"] = y & 0xFFFFFFFF
    HELD_INPUTS["res_cnt_i"] = count & 0xFFFFFFFF


def pack_adc(a, b):
    """What register 0x0C must contain: both samples sign-extended to 16 bits, IN2 in the upper half."""
    return ((b & 0xFFFF) << 16) | (a & 0xFFFF)   # & 0xFFFF of a negative Python int = its 16-bit two's complement


async def reset_dut(dut, n_cycles=5):
    set_adc(dut, 0, 0)
    set_result(dut, 0, 0, 0)
    for _ in range(n_cycles):
        await cycle(dut, {}, reset=True)
    await cycle(dut, {})          # slave spends one cycle in state Idle before raising AW/W/ARREADY

###########################################
### Master Side                         ###
###########################################

async def axi_write(dut, addr, data, strb=0xF, aw_delay=0, w_delay=0, b_delay=0):
    """
    one AXI4-Lite write. the three channels run independently:
    -> AW (address) starts after aw_delay cycles
    -> W (data+strobes) after w_delay,
    -> BREADY is raised after b_delay cycles (b_delay > 0 = master applies backpressure)
    Returns BRESP and checks the slaves side of the protocol rules
    """
    aw_done = w_done = False
    bvalid_seen = False
    for n in range(TIMEOUT):    # TIMEOUT is max cycles before declare that the peripheral hangs
        drive = {}  # drive collects the pins that are not idle in this cycle
        if not aw_done and n >= aw_delay:
            drive.update(S_AXI_AWVALID=1, S_AXI_AWADDR=addr)    # d.update(...) takes key/value pairs given and writes into dictionary d. if key not exist yet, it is added. already existing key is overwritten.
        if not w_done and n >= w_delay:
            drive.update(S_AXI_WVALID=1, S_AXI_WDATA=data, S_AXI_WSTRB=strb)
        if n >= b_delay:
            drive["S_AXI_BREADY"] = 1

        s = await cycle(dut, drive) # s is snapshot taken after cycle(), so holds slave’s outputs as next rising edge will see them

        # response may only appear after both address and data have been accepted
        # BVALID is output of ff, so can only go high after rising edge where address and data were accepted
        if s["BVALID"]:
            assert aw_done and w_done, f"cycle {n}: BVALID before address and data were both accepted"
            bvalid_seen = True
            if drive.get("S_AXI_BREADY"):   # handshake check: BVALID=1 in snapshot. if also drive BREADY = 1 in same cycle then both high at next rising edge, so B transfer happens there
                return s["BRESP"]   # handshake at the next edge, return BRESP
        else:
            assert not bvalid_seen, f"cycle {n}: slave dropped BVALID before BREADY handshake"

        if drive.get("S_AXI_AWVALID") and s["AWREADY"]:
            aw_done = True
        if drive.get("S_AXI_WVALID") and s["WREADY"]:
            w_done = True
    raise AssertionError(f"write to 0x{addr:X} timed out (aw_done={aw_done}, w_done={w_done})")

async def axi_read(dut, addr, ar_delay=0, r_delay=0):
    """
    one AXI4-Lite read. Returns (RDATA, RRESP).
    -> r_delay > 0 makes the master hold RREADY low for a while (backpressure), during which
       the slave must keep RVALID high and RDATA/RRESP unchanged
    """
    ar_done = False
    held = None                      # memory that saves (RDATA, RRESP) when RVALID first went high (so saves original, first offered data)
    # After data is offered is no longer None and thus no longer updated. Lets us compare data on bus now with first offered data.
    # If they differ, the slave changed RDATA or RRESP while RVALID was high and no handshake had happened yet -> stability rule violation
    # the write function doesn’t need it, because the payload is only BRESP (2 bits), and in this slave it is constant
    for n in range(TIMEOUT):
        drive = {}
        if not ar_done and n >= ar_delay:
            drive.update(S_AXI_ARVALID=1, S_AXI_ARADDR=addr)
        if n >= r_delay:
            drive["S_AXI_RREADY"] = 1

        s = await cycle(dut, drive)

        if s["RVALID"]:
            assert ar_done, f"cycle {n}: RVALID before the read address was accepted"
            now = (s["RDATA"], s["RRESP"])
            if held is None:    # save original data (first offer) after that no longer update held
                held = now
            assert now == held, f"cycle {n}: RDATA/RRESP changed while RVALID high: {held} -> {now}"
            if drive.get("S_AXI_RREADY"):
                return held
        else:
            assert held is None, f"cycle {n}: slave dropped RVALID before RREADY handshake"

        if drive.get("S_AXI_ARVALID") and s["ARREADY"]:
            ar_done = True
    raise AssertionError(f"read from 0x{addr:X} timed out (ar_done={ar_done})")

async def peek(dut):
    """
    Returns snapshot of outputs without doing anything on bus
    """
    return await cycle(dut, {})

###########################################
### Reference model                     ###
###########################################

class RegModel:
    """
    What the register file SHOULD contain. Reference to compare with Verilog DUT output. Important to keep track of
    many random write/read and strobe combinations and their history.
    """
    def __init__(self): # like hardwares reset values, start at 0
        self.ftw = 0
        self.amp = 0
        self.adc_a = 0  # not register contents but inputs: the model must know them to predict reads of 0x0C
        self.adc_b = 0
        self.res = (0, 0, 0)       # demodulator inputs (x, y, count), as 32-bit unsigned words
        self.y_hold = 0            # registers inside the slave: Y and COUNT latched by the last X read
        self.cnt_hold = 0

    def write(self, addr, data, strb=0xF):
        mask = sum(0xFF << (8 * i) for i in range(4) if (strb >> i) & 1)   # build byte mask from the strobe bits
        # (strb >> i) & 1 extracts bit i of strb, i.e. “is byte lane i enabled?”
        # 0xFF << (8 * i) is a byte of ones placed at lane i
        # this generator expression produces one such byte for each enabled lane and sum combines them 
        # since the lanes never overlap, adding is the same as OR operation
        idx = (addr >> 2) & 0b111                                          # bits [4:2] select register (mirrors axi_awaddr[ADDR_LSB+OPT_MEM_ADDR_BITS:ADDR_LSB] in Verilog)
        if idx == 0:
            self.ftw = (self.ftw & ~mask & 0xFFFFFFFF) | (data & mask)    # merge old and new data using mask
            # self.ftw & ~mask keeps old data in the lanes that were not enabled
            # data & mask takes new bytes in the enabled lanes -> merge old and new using |
        elif idx == 1:
            self.amp = ((self.amp & ~mask) | (data & mask)) & 0xFFFF      # only 16 bits exist

    def read(self, addr):
        idx = (addr >> 2) & 0b111
        if idx == 4:                                   # reading X latches Y and COUNT
            self.y_hold, self.cnt_hold = self.res[1], self.res[2]
        return {0: self.ftw, 1: self.amp, 3: pack_adc(self.adc_a, self.adc_b),
                4: self.res[0], 5: self.y_hold, 6: self.cnt_hold}.get(idx, 0)    # .get(key, 0) returns value of key or default 0 when key is missing

    # When traffic is tested, then apply every write/read to both dut and ref model as follows
    # await axi_write(dut, addr, data, strb, ...)   # real hardware (simulated using cocotb+verilator)
    # model.write(addr, data, strb)                 # reference

###########################################
### Tests                               ###
###########################################

@cocotb.test()
async def resettest_reset_values(dut):
    """
    after every reset both registers should be 0, the outputs 0, and all addresses read 0 with OKAY
    """
    start_clock(dut)
    await reset_dut(dut)
    s = await peek(dut)
    assert s["ftw"] == 0 and s["amp"] == 0, f"outputs not zero after reset but: {s}"
    for addr in (FTW, AMP, *UNUSED, ADC, RES_X, RES_Y, RES_COUNT):   # ADC inputs are 0 after reset_dut, so 0x0C reads 0 too; the * operator performs iterable unpacking (** is to unpack dictionaries not iterable lists)
        data, resp = await axi_read(dut, addr)
        assert (data, resp) == (0, OKAY), f"0x{addr:X} read {data:#x}, resp {resp}"   
        # :X gives the formatting instructions for the string -> X is hexadecimal
        # :x formats the number as a lowercase hexadecimal string (ff)
        # :#x automatically includes the base prefix (0x for hex) so 0xff for example

@cocotb.test()
async def test_write_then_read(dut):
    """
    Basic operation, write FTW and AMP, check outputs to DDS and then read them back and check again
    """
    start_clock(dut)
    await reset_dut(dut)

    assert await axi_write(dut, FTW, 0x12345678) == OKAY
    assert await axi_write(dut, AMP, 0xABCD) == OKAY

    s = await peek(dut)

    assert s["ftw"] == 0x12345678, f"ftw out is {s['ftw']:#x}"  # check success of write operation to both registers
    assert s["amp"] == 0xABCD, f"amp out is {s['amp']:#x}"

    assert await axi_read(dut, FTW) == (0x12345678, OKAY)
    assert await axi_read(dut, AMP) == (0xABCD, OKAY)

@cocotb.test()
async def test_amp_upper_half(dut):
    """
    since AMP only stores bits 15:0, the upper ones are lost. check that this actually happens (upper ones stay 0)
    """
    start_clock(dut)
    await reset_dut(dut)
    await axi_write(dut, AMP, 0xDEADBEEF)
    assert (await peek(dut))["amp"] == 0xBEEF
    assert await axi_read(dut, AMP) == (0x0000BEEF, OKAY)

@cocotb.test()
async def test_unused_addresses(dut):
    """
    writes to upper addresses 0x08 and 0x0C must complete with no hang and OKAY, and must not touch FTW and AMP
    """
    start_clock(dut)
    await reset_dut(dut)
    await axi_write(dut, FTW, 0x11111111)
    await axi_write(dut, AMP, 0x2222)
    for addr in UNUSED:
        assert await axi_write(dut, addr, 0xFFFFFFFF) == OKAY
        assert await axi_read(dut, addr) == (0, OKAY)
    s = await peek(dut)
    assert (s["ftw"], s["amp"]) == (0x11111111, 0x2222), f"unused address write leaked into FTW/AMP: {s}"

@cocotb.test()
async def test_write_strobes(dut):
    """
    Test all different strobe patterns. range(16) covers 0000 to 1111 which are all possible patterns, since each strobe has one bit per byte of the write data bus
    """
    start_clock(dut)
    await reset_dut(dut)
    model = RegModel()  # instantiate a reference model
    for strb in range(16):  # goes through all strobe possibilities (2**4 possibilities since 4 bytes)
        for addr in (FTW, AMP):
            data = random.getrandbits(32)   # generate random data for all different strobe patterns
            await axi_write(dut, addr, data, strb=strb)
            model.write(addr, data, strb)
        s = await peek(dut)
        assert (s["ftw"], s["amp"]) == (model.ftw, model.amp), (
            f"strb={strb:04b}: dut ftw={s['ftw']:#x} amp={s['amp']:#x}, "
            f"model ftw={model.ftw:#x} amp={model.amp:#x}")

@cocotb.test()
async def test_channel_orderings(dut):
    """
    AXI4Lite protocol lets AW and W arrive in any order and lets BREADY be late. Check that all these combinations work
    """
    start_clock(dut)
    await reset_dut(dut)
    cases = [   # (aw_delay, w_delay, b_delay, description)
        (0, 0, 0, "addresses and data together"),
        (0, 3, 0, "address first, data 3 cycles later"),
        (3, 0, 0, "data first, address 3 cycles later"),
        (0, 0, 5, "master holds BREADY low for 5 cycles"),
        (2, 5, 9, "everything is late"),
    ]

    for i, (aw_d, w_d, b_d, what) in enumerate(cases):
        value = 0x1000 + i  # write different values for each case (space them by 1 and non zero)
        resp = await axi_write(dut, FTW, value, aw_delay=aw_d, w_delay=w_d, b_delay=b_d)
        assert resp == OKAY, f"{what}: BRESP={resp}"
        got = await axi_read(dut, FTW)
        assert got == (value, OKAY), f"{what}: read back {got}, expected {value:#x}"
        dut._log.info(f"ok: {what}")

@cocotb.test()
async def test_read_backpressure(dut):
    """
    Check that when master delays RREADY, that slave holds RVALID and RDATA (check inside axi_read)
    """
    start_clock(dut)
    await reset_dut(dut)
    await axi_write(dut, FTW, 0xCAFE0001)
    assert await axi_read(dut, FTW, r_delay=6) == (0xCAFE0001, OKAY), f"read backpressure test failed with r_delay=6"
    assert await axi_read(dut, FTW, ar_delay=3, r_delay=6) == (0xCAFE0001, OKAY), f"read backpressure test failed with ar_delay=3, r_delay=6"

@cocotb.test()
async def test_early_next_address(dut):
    """
    Case if address of write 1 is accepted, but before data of write 1 comes, master already puts address of write 2 on AW.
    Since in AXI channels are independent this is allowed. But data needs to still go to address of write 1. Check if that is the case.
    """
    start_clock(dut)
    await reset_dut(dut)

    # write 1 address phase only
    s = await cycle(dut, dict(S_AXI_AWVALID=1, S_AXI_AWADDR=FTW))
    assert s["AWREADY"], "slave not ready for address"
    # write 1 data, but already showing write 2 address (AMP)
    s = await cycle(dut, dict(S_AXI_AWVALID=1, S_AXI_AWADDR=AMP,
                              S_AXI_WVALID=1, S_AXI_WDATA=0x5555, S_AXI_WSTRB=0xF,
                              S_AXI_BREADY=1))
    assert s["WREADY"], "slave did not accept the data"
    assert s["AWREADY"] == 0, "slave accepted a second address while the first write was still open"
    # wait and check succesfull write (wait for response)
    for _ in range(3):
        s = await cycle(dut, dict(S_AXI_BREADY=1))
    assert s["ftw"] == 0x5555, f"data sent to wrong register: ftw={s['ftw']:#x}, amp={s['amp']:#x}"
    assert s["amp"] == 0, f"AMP was written although data belongs to FTW (amp={s['amp']:#x})"

@cocotb.test()
async def test_read_data_stable_during_write(dut):
    """
    When read response is waiting for RREADY, write can not changes the same register. Once RVALID is high, RDATA must not change
    until the handshake. master must receive value from moment of read and not new one.
    """
    start_clock(dut)
    await reset_dut(dut)
    await axi_write(dut, FTW, 0xAAAA_AAAA)  # use underscore as a visual separator, the value of the number does not change

    # read address phase only, RREADY stays low, no read yet
    for _ in range(TIMEOUT):
        s = await cycle(dut, dict(S_AXI_ARVALID=1, S_AXI_ARADDR=FTW))   # ready to send address
        if s["ARREADY"]:    # if AR handshake good break at that point
            break
    s = await peek(dut)
    assert s["RVALID"] and s["RDATA"] == 0xAAAA_AAAA

    # meanwhile the PS writes to FTW (write helper keeps RREADY low and untouched)
    await axi_write(dut, FTW, 0xBBBB_BBBB)

    s = await cycle(dut, dict(S_AXI_RREADY=1))  # set RREADY to 1 to start the read phase
    assert s["RVALID"], "RVALID disappeared without handshake"
    assert s["RDATA"] == 0xAAAA_AAAA, (
        f"RDATA changed under RVALID: got {s['RDATA']:#x}, the value at read time was 0xaaaaaaaa")

@cocotb.test()
async def test_random_traffic(dut):
    """
    check many different reads/writes with random addresses, strobes and channel delays. compare to reference model
    """
    start_clock(dut)
    await reset_dut(dut)
    rng = random.Random(1234)          # creates random number gen with fixed seed -> makes failures reproducible
    model = RegModel()

    for i in range(500):
        if rng.random() < 0.1:   # now and then the ADC delivers new samples; the model must follow
            model.adc_a, model.adc_b = rng.randint(ADC_MIN, ADC_MAX), rng.randint(ADC_MIN, ADC_MAX)
            set_adc(dut, model.adc_a, model.adc_b)
        if rng.random() < 0.1:   # and the demodulator delivers a new result
            model.res = tuple(rng.getrandbits(32) for _ in range(3))
            set_result(dut, *model.res)
        addr = rng.choice((FTW, AMP, *UNUSED, ADC, RES_X, RES_Y, RES_COUNT)) | rng.randrange(4)   # random addresses including unaligned addresses loke 0x07 from 0x4 | 3 = 0x7 for example (rng.randrange(4) gives 0, 1, 2 or 3)
        d = lambda: rng.choice((0, 0, 0, 1, 2, 5))                  # delay function, but with mostly zero delay
        if rng.random() < 0.5:  # coin flip to decide between read or write
            data, strb = rng.getrandbits(32), rng.randrange(16)
            assert await axi_write(dut, addr, data, strb, d(), d(), d()) == OKAY
            model.write(addr, data, strb)
        else:
            got = await axi_read(dut, addr, d(), d())
            assert got == (model.read(addr), OKAY), (
                f"txn {i}: read 0x{addr:X} -> {got}, model {model.read(addr):#x}")
        s = await peek(dut)
        assert (s["ftw"], s["amp"]) == (model.ftw, model.amp), f"txn {i}: outputs diverged"


###########################################
### ADC register (0x0C)                 ###
###########################################

@cocotb.test()
async def test_adc_read(dut):
    """Register 0x0C returns both samples, sign-extended, IN2 in the upper half; includes the range limits."""
    start_clock(dut)
    await reset_dut(dut)
    for a, b in [(1, 2), (-1, -2), (ADC_MAX, ADC_MIN), (ADC_MIN, ADC_MAX), (1234, -4321), (0, -1)]:
        set_adc(dut, a, b)
        data, resp = await axi_read(dut, ADC)
        assert (data, resp) == (pack_adc(a, b), OKAY), f"a={a}, b={b}: read {data:#010x}, expected {pack_adc(a, b):#010x}"
        # decode like the software will: lower/upper 16 bits, interpreted as signed
        lo, hi = data & 0xFFFF, data >> 16
        assert lo - (lo >> 15) * 0x10000 == a and hi - (hi >> 15) * 0x10000 == b, "sign extension broken"


@cocotb.test()
async def test_adc_writes_ignored(dut):
    """0x0C is read-only: a write completes with OKAY and changes nothing (including FTW and AMP)."""
    start_clock(dut)
    await reset_dut(dut)
    await axi_write(dut, FTW, 0x11111111)
    await axi_write(dut, AMP, 0x2222)
    set_adc(dut, 100, -100)
    assert await axi_write(dut, ADC, 0xFFFFFFFF) == OKAY
    assert await axi_read(dut, ADC) == (pack_adc(100, -100), OKAY)
    s = await peek(dut)
    assert (s["ftw"], s["amp"]) == (0x11111111, 0x2222), f"write to 0x0C leaked: {s}"


@cocotb.test()
async def test_adc_value_latched_at_read(dut):
    """The value is captured when the read address is accepted. If the ADC changes while the master
    is still holding RREADY low, the master must still receive the value from the moment of the read."""
    start_clock(dut)
    await reset_dut(dut)
    set_adc(dut, 10, 20)
    for _ in range(TIMEOUT):                        # read address phase only, RREADY stays low
        s = await cycle(dut, dict(S_AXI_ARVALID=1, S_AXI_ARADDR=ADC))
        if s["ARREADY"]:
            break
    set_adc(dut, -30, -40)                          # new samples arrive while the response waits
    for _ in range(3):
        await cycle(dut, {})
    s = await cycle(dut, dict(S_AXI_RREADY=1))
    assert s["RVALID"] and s["RDATA"] == pack_adc(10, 20), (
        f"got {s['RDATA']:#010x}, expected the value at read time {pack_adc(10, 20):#010x}")


###########################################
### Result registers (0x10 .. 0x18)     ###
###########################################

@cocotb.test()
async def test_result_read(dut):
    """X, Y, COUNT read back as given, including negative values and the extremes."""
    start_clock(dut)
    await reset_dut(dut)
    for x, y, count in [(1, 2, 3), (-1, -2, 0xFFFFFFFF), (2**31 - 1, -2**31, 12345),
                        (-123456789, 987654321, 0)]:
        set_result(dut, x, y, count)
        assert await axi_read(dut, RES_X) == (x & 0xFFFFFFFF, OKAY)
        assert await axi_read(dut, RES_Y) == (y & 0xFFFFFFFF, OKAY)
        assert await axi_read(dut, RES_COUNT) == (count, OKAY)


@cocotb.test()
async def test_result_latched_by_x_read(dut):
    """Y and COUNT come from the instant X was read, even if the demodulator has moved on since,
    and they keep that value for any number of reads until the next X read."""
    start_clock(dut)
    await reset_dut(dut)
    set_result(dut, 100, 200, 7)
    assert await axi_read(dut, RES_X) == (100, OKAY)
    set_result(dut, -300, -400, 8)                    # new sample arrives after the X read
    for _ in range(3):
        await cycle(dut, {})
    for _ in range(2):                                # repeated reads: still the latched values
        assert await axi_read(dut, RES_Y) == (200, OKAY), "Y not from the X-read instant"
        assert await axi_read(dut, RES_COUNT) == (7, OKAY), "COUNT not from the X-read instant"
    assert await axi_read(dut, RES_X) == (-300 & 0xFFFFFFFF, OKAY)   # next X read latches the new set
    assert await axi_read(dut, RES_Y) == (-400 & 0xFFFFFFFF, OKAY)
    assert await axi_read(dut, RES_COUNT) == (8, OKAY)


@cocotb.test()
async def test_result_y_without_x_read(dut):
    """Y and COUNT show only what an X read latched: before the first X read they read 0."""
    start_clock(dut)
    await reset_dut(dut)
    set_result(dut, 5, 6, 9)
    assert await axi_read(dut, RES_Y) == (0, OKAY)
    assert await axi_read(dut, RES_COUNT) == (0, OKAY)


@cocotb.test()
async def test_result_writes_ignored(dut):
    """The result registers are read-only: writes complete with OKAY and change nothing."""
    start_clock(dut)
    await reset_dut(dut)
    await axi_write(dut, FTW, 0x11111111)
    await axi_write(dut, AMP, 0x2222)
    set_result(dut, 1, 2, 3)
    for addr in (RES_X, RES_Y, RES_COUNT):
        assert await axi_write(dut, addr, 0xFFFFFFFF) == OKAY
    assert await axi_read(dut, RES_X) == (1, OKAY)
    assert await axi_read(dut, RES_Y) == (2, OKAY)
    assert await axi_read(dut, RES_COUNT) == (3, OKAY)
    s = await peek(dut)
    assert (s["ftw"], s["amp"]) == (0x11111111, 0x2222), f"write to a result register leaked: {s}"