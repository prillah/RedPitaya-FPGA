"""
Bit exact python reference model for the lock in signal chain

What hardware must compute (independent of RTL implementation details):
    - mixer: is a plain integer product
    - CIC: calculate direct convolution with the impulse response function

integers in python have unlimited width, so not worry about overflow and wrap around.
gives mathematically exact result therefore
"""

####################################
### Design parameters / Config
####################################

DATA_W = 14         # data input width (from ADC)
PROD_W = 2*DATA_W   # width of mixer outputs (multpliers)
CIC_R = 256         # decimation rate of CIC filter
CIC_N = 3           # order of CIC filter
CIC_LOG2_R = 8      # log2(R)
CIC_W = PROD_W + CIC_N*CIC_LOG2_R   # internal register width for unpruned CIC filter
CIC_OUT_W = 32      # width of CIC output
CIC_SHIFT = CIC_W - CIC_OUT_W   # how many bits are dropped at the output stage -> 20

# Latencies in clock cycles, from an input sample to the output register (checked against the hardware):
MIXER_LATENCY = 2                                          # two pipeline stages (lia_mixer.sv)
CIC_LATENCY = CIC_N + 1 + (CIC_N - 1) * CIC_R + 1          # 517, derivation in test_cic_decimator.py
RESULT_LATENCY = 1                                         # result register in lia_demod.sv
DEMOD_LATENCY = MIXER_LATENCY + CIC_LATENCY + RESULT_LATENCY   # 520


def to_signed(value, bits):
    """
    interpret the lowest "bits" bits as a 2s complement number
    """
    value &= (1 << bits) - 1    # keep only lowest "bits" bits of value and others to 0 (for bits = 4, 0b10000 - 1 is 0b01111, or 15)
    return value - (1 << bits) if value >> (bits - 1) else value    # value >> (bits - 1) gives us the sign bit, if 1 do the 2s complement adjustement


####################################
### Mixer stage
####################################

def mixer(adc, ref_cos, ref_sin):
    """
    mixer (X_raw, Y_raw) = (adc * cos, adc * sin) exact
    """
    return adc*ref_cos, adc*ref_sin


####################################
### CIC filter stage
####################################

def cic_impulse_response(R=CIC_R, N=CIC_N):
    """
    a single CIC stage is just a moving average (moving sum of the last R inputs), impulse response is R ones therefore.
    get y1[n] = (x[n] - x[n-R]) + y1[n-1]. this is the output of each stage. feed this into new stage (yi[n] = (yi-1[n] - yi-1[n-R]) + yi[n-1])

    impulse response is the output when the input is a single 1 at n = 0

    repeatedly convolving a block of R ones -> each convolution is computed
    with running sum, so this stays fast even for R = 256

    The N stages are applied one after the other, starting from the impulse
    Result: N*(R-1) + 1 integer taps, summing to R**N.
    """

    h = [1]     # impulse delta[n]: 1 at n = 0, 0 elsewhere
    for _ in range(N):  # apply one CIC stage N times
        x = h + [0]*(R - 1)                 # stage input; each stage makes the sequence R-1 longer (added length due to convolution, only on positive index side, assume 0 implicitely before the pulse)
        y = []      # stage output
        y_prev = 0      # save y[n-1], is 0 before the start
        for n in range(len(x)):
            x_old = x[n-R] if n>=R else 0   # x[n-R], but before the start (if n<R) assume input is 0 (implicit padding for first stage)
            y_n = y_prev + x[n] - x_old     # y[n] = y[n-1] + x[n] - x[n-R]
            y.append(y_n)
            y_prev = y_n
        h = y       # this stages output is the next stages input
    return h


def round_shift(value, shift):
    """
    simulate the output stage of the CIC where one rounds to nearest and then drops shift bits
    """
    return (value + (1 << (shift - 1))) >> shift

def cic_output(x, t, delay, h=None, shift=CIC_SHIFT):
    """
    calc the expected CIC output at time t
    x -> list of input samples
    t -> cycle at which output is observed
    delay -> pipeline latency of CIC filter stage in cycles (input applied at cycle t - delay is the newest sample contained in the output observed at cycle t)

    output is sum_k h[k] * x[t - delay - k], rounded and shifted.
    """
    if h is None:
        h = cic_impulse_response()

    newest = t - delay  # output that appears at cycle t was computed from inputs that entered delay cycles earlier -> newest input sample contained in this output is x[t - delay]
    acc = 0     # accumulator for sum
    for k, hk in enumerate(h):
        i = newest - k  # input sample that tap k multiplies, i.e. the one k steps before newest -> x[newest - k]
        if i<0:     # sample is before start of the input
            break
        acc += hk * x[i]
    return round_shift(acc, shift)




































