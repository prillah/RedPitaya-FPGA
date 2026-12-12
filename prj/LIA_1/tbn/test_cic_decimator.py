"""
cocotb+verilator testbench for the CIC decimator stage rtl/cic_decimator.sv, compared against CIC reference in dsp_models.py

tbn applies one input sample per clk cycle. as in other tbns apply at fallings edge to not interfere with sampling
action of FFs. record then every output together with cycle it appeared in. the dout_valid is high in the ReadOnly phase.
Model computes for this cycle t the sum sum_k h[k]*x[t-LATENCY-k] (rounded to nearest and shifted).
Model uses actual output cycles, so no need to model the decimation phase at all. Only need the fixed pipeline LATENCY!

"""

import random
import math
import csv

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

from dsp_models import CIC_LOG2_R, CIC_N, CIC_R, CIC_W, PROD_W, cic_impulse_response, cic_output

CLK_PERIOD_NS = 8   # 125 MHz ADC clk
IN_MIN, IN_MAX = -2**(PROD_W - 1), 2**(PROD_W - 1) - 1

H = cic_impulse_response()

# pipeline latency of cic stage. do one example with decim being high in cycle d (for N=3)
#   d-3 -> d      N = 3 integrator registers                            3 cycles
#   d   -> d+1    comb 1 takes integ[N=3] at the decim edge             1 cycle
#   d+1 -> d+513  comb 2 and comb 3 each take their input at the
#                 next decim edge (all combs update only on decim)      (N-1) * R = 512 cycles
#   d+513 -> d+514  output register loads rounded comb[N]
#                 (decim_d marks the cycle comb[3] is new)              1 cycle
#   L = N + 1 + (N-1)*R + 1 = 517.
LATENCY = CIC_N + 1 + (CIC_N - 1) * CIC_R + 1



#########################
### Helper fcts
#########################

def start_clock(dut):
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())

async def reset(dut, cycles=5):
    for _ in range(cycles):
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        dut.din.value = 0   # reset and flush
    await FallingEdge(dut.clk)
    dut.rst.value = 0

async def stream(dut, x):
    """
    apply input stream x[i] one each cycle into the dut
    returns [(cycle, dout)] for every valid output in the same cycle after everything settled (ReadOnly phase)
    """
    outputs = []

    for t, v in enumerate(x):
        if t>0:
            await FallingEdge(dut.clk)  # cycle 0 starts at the falling edge where reset is released
        dut.din.value = v & ((1 << PROD_W) - 1)
        await ReadOnly()
        if dut.dout_valid.value:
            outputs.append((t, dut.dout.value.to_signed()))
    return outputs

def check(x, outputs, latency=LATENCY):
    """
    compares every input with the output accounting for the latency of the mixer stage
    """
    for t, out in outputs:
        expected = cic_output(x, t, latency, H)
        assert out == expected, f"output at cycle {t}: got {got}, expected {expected}"



#########################
### CIC tests
#########################

@cocotb.test()
async def test_out_rate(dut):
    """
    check new sample every R cycles
    """
    start_clock(dut)
    await reset(dut)
    outputs = await stream(dut, [0] * (10 * CIC_R))
    times = [t for t,_ in outputs]
    gaps = {b - a for a, b in zip(times, times[1:])}    # {} deduplicates result into a set
    assert gaps == {CIC_R}, f"gaps between outputs: {gaps}"

@cocotb.test()
async def test_impulse_response(dut):
    """
    apply one sharp full signal delta impulse. should reproduce h exactly and also confirm picked right LATENCY
    """
    start_clock(dut)
    await reset(dut)
    x = [0]*50 + [IN_MAX] + [0]*((CIC_N + 1) * CIC_R)   
    # starting 50 zeros to get clean baseline after reset/startup settles. (CIC_N + 1) * CIC_R zeros at the end to have enough cycles for 
    # impulse to propogate through all the stages
    outputs = await stream(dut, x)
    matching = [d for d in range(0, 5*CIC_R) if all(got == cic_output(x, t, d, H) for t, got in outputs)]   
    # outer loop goes through all the possible delays (0-5*CIC_R). all() checks for which delay d the outputs mach the model outputs with delay d for each t (all() only true if all (t, out) pairs mach for certain delay d)
    assert matching == [LATENCY], f"latencies consistent with the hardware: {matching}, assumed {LATENCY}"
    # could do some more checks here...

@cocotb.test()
async def test_dc_gain(dut):
    """
    constant c comes out as c * 2^(24 - 20) = 16*c
    """
    start_clock(dut)
    for c in (12345, -12345, 1, -1, IN_MAX, IN_MIN):
        await reset(dut)
        outputs = await stream(dut, [c]*(10 * CIC_R))
        settled = [v for t,v in outputs if t-LATENCY >= len(H)] # only keep values after the intital settling period of len(H) and the LATENCY period
        assert all(v == 16*c for v in settled), f"c={c}: got {settled[:3]}..., expected {16 * c}"

@cocotb.test()
async def test_random(dut):
    """
    test random long stream
    """
    start_clock(dut)
    await reset(dut)
    rng = random.Random(42)
    x = [rng.randint(IN_MIN, IN_MAX) for _ in range(40*CIC_R)]
    check(x, await stream(dut, x))

@cocotb.test()
async def test_full_scale_wraparound(dut):
    """
    long full scale input st integrators overflow many times, output must stay exact
    """
    start_clock(dut)
    await reset(dut)
    n = 30*CIC_R
    x = [IN_MIN]*n
    check(x, await stream(dut,x ))

@cocotb.test()
async def test_suppress_alias(dut):
    """
    if one has a tone exactly at output sample rate f_s1 = f_s/R then this gets aliased into DC and adds noise to the lockin signal (also at DC) -> CIC needs to remove it
    """
    start_clock(dut)
    await reset(dut)
    amp = 2**26
    x = [round(amp * math.cos(2 * math.pi * i / CIC_R)) for i in range(20 * CIC_R)]
    outputs = await stream(dut, x)
    check(x, outputs)
    settled = [v for t,v in outputs if t - LATENCY >= len(H)]
    assert all(abs(v) <= 2 for v in settled), f"alias not suppressed: {settled}" # without filter tone would be DC value with amplitude of about amp*16 roughly 1e9

@cocotb.test()
async def test_reset(dut):
    """
    test the reset
    """
    start_clock(dut)
    await reset(dut)
    await stream(dut, [IN_MAX] * (3 * CIC_R))
    await reset(dut)
    x = [0] * (4 * CIC_R)
    out = await stream(dut, x)
    assert all(v == 0 for _, v in out), f"state survived the reset: {out[:4]}"



#########################
### check frequency response of CIC stage
#########################

FS = 125e6  # sampling frequency
OUT_GAIN = 2 ** (CIC_N * CIC_LOG2_R - (CIC_W - 32))  # DC gain is 2^24 / 2^20 = 16 as before

# Passband, near-nulls, and stopband (avoiding exact multiples of fs_out = 488.28 kHz)
RESPONSE_FREQS = [
    1e3, 10e3, 50e3, 100e3, 200e3, 300e3, 400e3, 450e3, 480e3, 500e3,
    600e3, 750e3, 950e3, 1.2e6, 2.1e6, 5.1e6, 10.1e6, 20.1e6, 40.1e6, 61.9e6,
]

def theoretical_cic(f, R=CIC_R, N=CIC_N):
    """
    returns theoretical |H(f)| normalized to 1 at f=0 DC
    """
    if f==0:
        return 1.0
    x = math.pi *f/FS
    return abs(math.sin(R * x) / (R * math.sin(x))) ** N

def lest_squares_amp_fit(times, values, f):
    """
    least squares fit of a*cos(w*t) + b*sin(w*t)
    returns sqrt(a^2 + b^2) amplitude
    USe least squares instead of FFT to avoid any spectral leaking and such
    From minimizing $$E(a, b) = \sum_m \big( y_m - a\cos(\omega t_m) - b\sin(\omega t_m) \big)^2 .$$ least square error (i.e. dE/da=dE/db=0)
    """
    w = 2 * math.pi * f / FS
    cos_t = [math.cos(w * t) for t in times]
    sin_t = [math.sin(w * t) for t in times]

    scc = sum(c * c for c in cos_t)
    sss = sum(s * s for s in sin_t)
    scs = sum(c * s for c, s in zip(cos_t, sin_t))
    syc = sum(y * c for y, c in zip(values, cos_t))
    sys_ = sum(y * s for y, s in zip(values, sin_t))

    det = scc * sss - scs * scs
    a = (syc * sss - sys_ * scs) / det
    b = (sys_ * scc - syc * scs) / det
    return math.hypot(a, b)

def to_db(mag):
    return 20*math.log10(max(mag, 1e-15))

@cocotb.test()
async def test_freq_response(dut):
    """
    measure rtl output |H(f)| and compare it to theory
    export results in csv for plotting later
    """
    start_clock(dut)
    amp = 2**26  # half of full scale
    dc_scale = OUT_GAIN * amp
    n_out = 40
    n_cycles = LATENCY + len(H) + (n_out + 1) * CIC_R
    rows = []

    for f in RESPONSE_FREQS:
        await reset(dut)
        w = 2 * math.pi * f / FS
        x = [round(amp * math.cos(w * i)) for i in range(n_cycles)]
        outputs = await stream(dut, x)
        settled = [(t - LATENCY, v) for t, v in outputs if t - LATENCY >= len(H)][:n_out]   # keep the first n_out=40 of the settled ones

        times, values = zip(*settled)
        measured_lsb = lest_squares_amp_fit(times, values, f)   # least squares gives output amplitude in LSB 
        measured = measured_lsb / dc_scale  # dividing by dc scale gives the measured |H(f)|
        expected = theoretical_cic(f)
        expected_lsb = expected * dc_scale
        rows.append((f, measured, expected))

        measured_lsb, expected_lsb = measured * OUT_GAIN * amp, expected * OUT_GAIN * amp
        # within 0.1 % or 1 LSB, whichever is larger (1 LSB covers the output rounding noise)
        assert math.isclose(measured_lsb, expected_lsb, rel_tol=1e-3, abs_tol=1.0), (
            f"f={f:.0f} Hz: measured {measured_lsb:.2f} LSB, theory {expected_lsb:.2f} LSB")

        dut._log.info(
            f"f = {f / 1e3:10.1f} kHz: measured {to_db(measured):8.2f} dB, theory {to_db(expected):8.2f} dB"
        )   # printing statement

    with open("cic_frequency_response.csv", "w") as fh:
        fh.write("freq_hz,measured,theory\n")
        for f, m, e in rows:
            fh.write(f"{f},{m:.10g},{e:.10g}\n")


















