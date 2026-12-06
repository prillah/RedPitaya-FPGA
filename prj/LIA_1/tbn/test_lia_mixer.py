"""
cocotb+verilator testbench for the mixer module of the LIA project (rtl/lia_mixer.sv)

Use the bit exact model in tbn/dsp_models.py as a reference to test against

Timing convention:
-> writing on the falling edge, such that the registers (triggered on the rising edge) still see the old value at the rising edge before that
-> readonly() for output capture, wait for everything combinational to have settled
-> next rising edge updates FFs with new inputs and so on

mixer stage has a latency of 2, thus utput read in cycle t belongs to the inputs applied in cycle t - 2
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from dsp_models import DATA_W, mixer

CLK_PERIOD_NS = 8   # 125 MHz ADC clk
LATENCY = 2
LO, HI = -2**(DATA_W - 1), 2**(DATA_W - 1) - 1 



#########################
### Helper fcts
#########################

def start_clock(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())

async def stream(dut, inputs):
    """
    apply input stream of triplets (adc, cos_ref, sin_ref), one each cycle into the dut
    returns the outputs recorded in the same cycle after everything settled
    """
    outputs = []
    for adc, c, s in inputs:
        await FallingEdge(dut.clk)
        dut.adc.value = adc & 0x3FFF          # 2s complement, mask to 14 bits
        dut.cos_ref.value = c & 0x3FFF
        dut.sin_ref.value = s & 0x3FFF
        await ReadOnly()
        outputs.append((dut.x_o.value, dut.y_o.value))
    return outputs

def check(inputs, outputs):
    """
    compares every input with the output accounting for the latency of the mixer stage
    """
    for t in range(LATENCY, len(inputs)):
        expected = mixer(*inputs[t - LATENCY])
        got = (outputs[t][0].to_signed(), outputs[t][1].to_signed())
        assert got == expected, f"cycle {t}: inputs {inputs[t - LATENCY]} -> got {got}, expected {expected}"



#########################
### tests
#########################



@cocotb.test()
async def test_extremes(dut):
    """
    all combinations of the range limits Hi and Lo fit
    """
    start_clock(dut)
    values = (LO, LO + 1, -1, 0, 1, HI)
    inputs = [(a, c, s) for a in values for c in values for s in (c, -c if c != LO else HI)]
    inputs += [(0, 0, 0)] * LATENCY                 # flush pipeline
    check(inputs, await stream(dut, inputs))

@cocotb.test()
async def test_random(dut):
    """
    test mixer rtl against random inputs
    """
    start_clock(dut)
    rng = random.Random(42)
    inputs = [(rng.randint(LO, HI), rng.randint(LO, HI), rng.randint(LO, HI)) for _ in range(5000)]
    inputs += [(0, 0, 0)] * LATENCY
    check(inputs, await stream(dut, inputs))

















