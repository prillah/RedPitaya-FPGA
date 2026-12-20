"""
reads the demodulator x,y,count registers.

Converts it into amplitude and phase:
- adc = A*cos(wt+phi)
- ref_cos = C*cos(wt), with C being the max signed 14 bit number (8191)
- ref_sin = C*sin(wt)

- mixer stage and averaging (done by CIC first, so get gain of 16 included)
-> X = 16 · (A·C/2) · cos φ  =   8 · A · C · cos φ
-> Y = 16 · (−A·C/2) · sin φ =  −8 · A · C · sin φ

- Amplitude: X² + Y² = 64 · A² · C²    →    A = sqrt(X² + Y²) / (8·C)
- phase: φ = atan2(−Y, X)

Register access -> reading X latches Y and COUNT the hardware, so X must be read first!
COUNT goes up by one with every new result (every 2.048 us) and shows whether result is new or old
"""


import math

from .adc import to_signed
from .registers import REG_COUNT, REG_X, REG_Y


REF_PEAK = 8191                   # max of the DDS references (max signed 14 bit number, from cordic)
CIC_SCALE = 16                    # X = CIC_SCALE * mean(adc * ref) (here dc gain is  2^24 / 2^20 = 16)
XY_PER_COUNT = CIC_SCALE * REF_PEAK / 2   # X or Y per ADC count of amplitude (8 * C = 65528) (to normalize into -+1)
COUNT_MOD = 2**32           # count is 32 bit register, so number modulo 2**32


def read_xy(regs):
    x = to_signed(regs.read32(REG_X), 32)
    y = to_signed(regs.read32(REG_Y), 32)
    count = regs.read32(REG_COUNT)
    return x, y, count

def to_amp_phase(x, y):
    return math.hypot(x, y) / XY_PER_COUNT, math.degrees(math.atan2(-y, x))

def count_diff(new, old):
    return (new - old) % COUNT_MOD

def read_new(regs, last_count, max_iter):
    for _ in range(max_iter):
        x, y, count = read_xy(regs)
        if count != last_count:
            return x, y, count
    raise TimeoutError(f"COUNT stayed at {last_count} for {max_iter} reads: demodulator not running?")

def read_avg(regs, n):
    """
    used only before the IIR implementation, since only CIC lets 2f component pass
    need to remove the 2f ripple from the mixer product

    -> account for fast reads later, where could read same value twice (for now is more form than function)
    """

    first = None
    _, _ , last = read_xy(regs)
    sum_x = 0
    sum_y = 0

    for _ in range(n):
        x, y, last = read_new(regs, last)
        if first is None:
            first = last
        sum_x += x
        sum_y += y

    mean_x, mean_y = sum_x / n, sum_y / n
    amplitude, phase = to_amp_phase(mean_x, mean_y)
    return dict(x=mean_x, y=mean_y, amplitude=amplitude, phase_deg=phase, n=n,
                spread=count_diff(last, first) + 1)





















































