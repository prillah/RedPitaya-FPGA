"""
tbn/test_lia_demod.py



"""

import math
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from dsp_models import CIC_LOG2_R, CIC_R, DATA_W, DEMOD_LATENCY, cic_impulse_response, cic_output, to_signed

CLK_PERIOD_NS = 8                     # 125 MHz
F_CLK = 125e6
REF_PEAK = 8191                       # peak of the DDS outputs (CORDIC, 14 bit)
ADC_MIN, ADC_MAX = -2**(DATA_W - 1), 2**(DATA_W - 1) - 1
RESET_CYCLES = 4

H = cic_impulse_response()



#########################
### Helper fcts
#########################

def start_clock(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())

async def run(dut, adc, cos_ref, sin_ref, rst=None):
    """
    reset DUT, then apply one sample per clk cycle

    adc, ref_cos and ref_sin are all list of integers, with the same length
    rst is an optional list of 0/1, one per sample st can reset e.g. in the middle of a run

    returns (valid, x, y, count) tuple per sample cycle/input (convert x, y to signed integers)
    """

    rst = rst or [0]*len(adc)
    cycles = [(0, 0, 0, 1)]*RESET_CYCLES + list(zip(adc, cos_ref, sin_ref, rst))    # first reset the dut then apply the specified inputs
    out = []
    for i, (a, c, s, r) in enumerate(cycles):
        await FallingEdge(dut.clk)
        dut.reset.value = r
        dut.adc.value = a
        dut.cos_ref.value = c
        dut.sin_ref.value = s
        await ReadOnly()
        if i>=RESET_CYCLES: # before that outputs might still be undefined
            out.append((int(dut.valid_o.value), to_signed(int(dut.x_o.value), 32),
                        to_signed(int(dut.y_o.value), 32), int(dut.count_o.value)))

    return out

def updates(out):
    """
    gives (x,y,count) for every cycle where valid=1, i.e. every cycle where result registers update
    """
    return [(n, x, y, count) for n, (valid, x, y, count) in enumerate(out) if valid]

def expected(adc, cos_ref, sin_ref, cycles):
    """
    (x, y) of the model for each cycle in cycles (list of clk cycle numbers)
    Use same input list to compute out
    """
    prod_x = [a * c for a, c in zip(adc, cos_ref)]
    prod_y = [a * s for a, s in zip(adc, sin_ref)]
    return [(cic_output(prod_x, t, DEMOD_LATENCY, H), cic_output(prod_y, t, DEMOD_LATENCY, H))
            for t in cycles]

def sine_inputs(n_samples, amp, phase, freq):
    """
    get adc samples (A*cos(w n + phi)) and references (C*cos(w n), C*sin(w n)) rounded to integers
    """
    w = 2 * math.pi * freq / F_CLK
    adc = [round(amp * math.cos(w * n + phase)) for n in range(n_samples)]
    ref_cos = [round(REF_PEAK * math.cos(w * n)) for n in range(n_samples)]
    ref_sin = [round(REF_PEAK * math.sin(w * n)) for n in range(n_samples)]
    return adc, ref_cos, ref_sin



#########################
### Tests
#########################

@cocotb.test()
async def test_random(dut):
    """
    random adc/ref values. check that over full range get same as bit exact model.
    any wrong delays or crossings/swaps would show up here
    """
    start_clock(dut)
    rng = random.Random(42)

    n = 20*CIC_R
    adc = [rng.randint(ADC_MIN, ADC_MAX) for _ in range(n)]
    cos_ref = [rng.randint(ADC_MIN, ADC_MAX) for _ in range(n)]
    sin_ref = [rng.randint(ADC_MIN, ADC_MAX) for _ in range(n)]

    ups = updates( await run(dut, adc, cos_ref, sin_ref))

    for (t, x, y, _), want in zip(ups, expected(adc, cos_ref, sin_ref, [u[0] for u in ups])):
        assert (x, y) == want, f"cycle {t}: got ({x}, {y}), model {want}"


@cocotb.test()
async def test_valid_rate_and_count(dut):
    """
    get valid every 2^LOG2_R = 256 cycles, count_o goes 1,2,3,... starting at rst
    """
    start_clock(dut)
    n = 10*CIC_R + 10
    ups = updates(await run(dut, [0]*n, [0]*n, [0]*n,))
    cycles = [u[0] for u in ups]
    assert all(b - a == 1 << CIC_LOG2_R for a, b in zip(cycles, cycles[1:])), cycles
    assert [u[3] for u in ups] == list(range(1, len(ups) + 1))


@cocotb.test()
async def test_reset_clears(dut):
    """
    rst in middle clears x,y,count together, afterwards results start again from 0 and count 1
    """
    start_clock(dut)
    n_signal, n_after = 5 * CIC_R, 4 * CIC_R
    adc, ref_cos, ref_sin = sine_inputs(n_signal, 5000, 0.3, 200e3)
    adc += [0] * (RESET_CYCLES + n_after)              # silence after the reset
    ref_cos += [0] * (RESET_CYCLES + n_after)
    ref_sin += [0] * (RESET_CYCLES + n_after)
    rst = [0] * n_signal + [1] * RESET_CYCLES + [0] * n_after
    out = await run(dut, adc, ref_cos, ref_sin, rst)
    ups = updates(out)
    assert any(x != 0 for t, x, _, _ in ups if t < n_signal), "no signal before the reset"
    assert out[n_signal + RESET_CYCLES][1:] == (0, 0, 0), "X, Y, COUNT not cleared by the reset"
    after = [u for u in ups if u[0] >= n_signal]
    assert after and all(u[1:] == (0, 0, i + 1) for i, u in enumerate(after)), after[:3]


async def test_scale_and_sign(dut):
    """
    input is at freq f = f_s/512 = 244.14 kHz -> the higher harmonics of it (like 2f) sit ontop of the CIC nulls.
    (Decimation by 256 folds every frequency k·488.28 kHz ± δ on top of δ...
    -> After the mixer, signal at 488.28 kHz + 10 Hz would end up as a fake 10 Hz signal
    -> CICs nulls sit exactly at k·488.28 kHz, so dangerous bands are strongly attenuated)

    need to remove any ripples left to numerically compare the settled x,y to 8*A*C*cos(phi) and -8*A*C*sin(phi)
    (model does not check for these physics formulas, but only if hardware matches python model)
    """

    start_clock(dut)
    freq = F_CLK / (2 * CIC_R)
    for amp, phase_deg in [(4000, 0), (4000, 90), (8000, -135), (1000, 30), (100, 200)]:
        phase = math.radians(phase_deg)
        ups = updates(await run(dut, *sine_inputs(14 * CIC_R, amp, phase, freq)))
        settled = ups[4:]                              # the CIC needs N = 3 outputs to fill
        x = sum(u[1] for u in settled) / len(settled)
        y = sum(u[2] for u in settled) / len(settled)
        full = 8 * amp * REF_PEAK
        tol = full * (2 / amp + 1e-4)                  # rounding of A*cos and C*cos to integers
        assert abs(x - full * math.cos(phase)) < tol and abs(y + full * math.sin(phase)) < tol, (
            f"A={amp}, phi={phase_deg}: X={x:.0f}, Y={y:.0f}")
        a_meas, phi_meas = math.hypot(x, y) / (8 * REF_PEAK), math.degrees(math.atan2(-y, x))
        dphi = (phi_meas - phase_deg + 180) % 360 - 180
        dut._log.info(f"A={amp:5d} phi={phase_deg:5d} deg -> A={a_meas:9.3f}  phi={phi_meas:8.3f} deg")
        assert abs(a_meas - amp) < 2 + 1e-4 * amp
        assert abs(dphi) < math.degrees(2 / amp) + 0.01

    n = 8 * CIC_R                                      # worst case: full-scale DC
    ups = updates(await run(dut, [ADC_MIN] * n, [ADC_MIN] * n, [ADC_MAX] * n))
    _, x, y, _ = ups[-1]
    assert x == 2**30, f"X = {x}, expected 2^30"
    assert y == 16 * ADC_MIN * ADC_MAX










































