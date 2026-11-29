"""
test for lia.adc using fake register backend
"""

import pytest

from lia.adc import ADC_MIN, ADC_MAX, read_adc, to_signed, unpack_adc
from lia.registers import REG_ADC, FakeRegisters

@pytest.mark.parametrize("raw, bits, expected", [
    (0x0000, 16, 0), (0x0001, 16, 1), (0x7FFF, 16, 32767),
    (0x8000, 16, -32768), (0xFFFF, 16, -1),
    (0x1FFF, 14, 8191), (0x2000, 14, -8192), (0x3FFF, 14, -1),
    (0x12345, 16, 0x2345),     # bits above `bits` are ignored
])
def test_to_signed(raw, bits, expected):
    assert to_signed(raw, bits) == expected

@pytest.mark.parametrize("word, in1, in2", [
    (0x00000000, 0, 0),
    (0x0002_0001, 1, 2),
    (0xFFFE_FFFF, -1, -2),
    (0xE000_1FFF, ADC_MAX, ADC_MIN),   # the extremes, sign-extended to 16 bits by the hardware
    (0x1FFF_E000, ADC_MIN, ADC_MAX),
])
def test_unpack_adc(word, in1, in2):
    assert unpack_adc(word) == (in1, in2)

@pytest.mark.parametrize("in1, in2", [(0, 0), (1234, -4321), (ADC_MIN, ADC_MAX), (-1, 1)])
def test_read_adc_round_trip(in1, in2):
    regs = FakeRegisters()
    regs.adc_a, regs.adc_b = in1, in2
    assert read_adc(regs) == (in1, in2)

def test_adc_register_is_read_only():
    regs = FakeRegisters()
    regs.adc_a = 5
    regs.write32(REG_ADC, 0xFFFFFFFF)
    assert read_adc(regs) == (5, 0)