"""
use pytest here to check the reference model for the mixer and the cic (at this moment at least)

run with: pytest tbn/check_dsp_models.py
(not named test_... here because the other cocotb tbn are named that and pytest should not try to run those)

check each stage: mixer, impulse response taps, cic output, round and shift functions

later use the reference model to check the rtl with cocotb+verilator as usual
"""


import itertools
import numpy as np

from dsp_models import (CIC_N, CIC_R, CIC_SHIFT, CIC_W, DATA_W, PROD_W, cic_impulse_response, cic_output, mixer, round_shift)




############################
### test mixer
############################

def test_mixer_extremes_fit():
    """
    check that extreme values still fit into mixer
    """
    lo, hi = -2**(DATA_W-1), 2**(DATA_W-1)-1
    for a, b in itertools.product((lo, -1, 0, 1, hi), repeat=2):
        x, _ = mixer(a,b,0)
        assert -2**(PROD_W - 1) <= x <= 2**(PROD_W - 1) - 1



############################
### test impulse response
############################

def test_taps_props():
    h = cic_impulse_response()
    assert len(h) == CIC_N * (CIC_R - 1) + 1
    assert sum(h) == CIC_R**CIC_N    # DC gain
    assert h == h[::-1]     # taps are symmetric -> linear phase response!
    assert max(h) == 49152      # peak at centre

def test_taps_small_case_by_hand():
    """
    R=3, N=3 -> (1 + z^-1 + z^-2)^3 gives: 1, 3, 6, 7, 6, 3, 1
    """
    assert cic_impulse_response(R=3, N=3) == [1, 3, 6, 7, 6, 3, 1]

# could test also that taps match the counting formula usinf binomial product and so on... for later



############################
### test output fcts
############################


def test_round_to_shift():
    assert round_shift(0x7FFFF, 20) == 0          # just below half -> rounds down
    assert round_shift(0x80000, 20) == 1          # exactly half -> rounds up
    assert round_shift(-0x80000, 20) == 0         # -0.5 rounds up to 0
    assert round_shift(-0x80001, 20) == -1

def test_output_small_example_by_hand():
    """
    h = [1, 2, 1] (R = 2, N = 2) -> input x = [1, 2, 3] (then zeros) assume no latency
    The sums sum_k h[k] x[t-k]:
        t=0: 1
        t=1: 2 + 2*1          = 4
        t=2: 3 + 2*2 + 1      = 8
        t=3: 0 + 2*3 + 2      = 8
        t=4: 0 + 0   + 3      = 3
    input scaled by 2^20 -> the outputs shift by 20 bits is exact and result is just plain sum
    """
    h = cic_impulse_response(R=2, N=2)
    assert h == [1, 2, 1]
    x = [v << 20 for v in (1, 2, 3, 0, 0)]
    assert [cic_output(x, t, delay=0, h=h) for t in range(5)] == [1, 4, 8, 8, 3]

def test_output_latency_shifts_in_time():
    """
    given delay d, the output at cycle t equals delay=0 output at cycle t-d
    """
    h = cic_impulse_response(R=2, N=2)
    x = [v << 20 for v in (1, 2, 3, 0, 0, 0, 0, 0)]
    for t in range(3, 8):
        assert cic_output(x, t, delay=3, h=h) == cic_output(x, t - 3, delay=0, h=h)

def test_out_matches_np_convolve():
    """
    test a random full range input and chaeck that cic_out is same as np.convolve result (dtype=object makes python use unlimited integers, so no overflow issues)
    """
    rng = np.random.default_rng(3)
    x = [int(v) for v in rng.integers(-2**(PROD_W - 1), 2**(PROD_W - 1), size=2000)]
    h = cic_impulse_response()
    full = np.convolve(np.array(x, dtype=object), np.array(h, dtype=object))
    for t in (0, 1, 100, 765, 766, 1000, 1999):
        assert cic_output(x, t, delay=0, h=h) == round_shift(int(full[t]), CIC_SHIFT)

def test_out_dc_gain():
    """
    constant c comes out as c * 2^(24 - 20) = 16*c
    """
    for c in (12345, -12345, 2**(PROD_W - 1) - 1, -2**(PROD_W - 1)):
        x = [c] * 2000
        assert cic_output(x, t=1500, delay=0) == 16 * c























