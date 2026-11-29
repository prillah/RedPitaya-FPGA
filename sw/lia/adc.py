"""
File to read the raw ADC samples from register 0x0C

register holds IN2 and IN1 at once, then they are always from the same clk cycle
IN2: bits 31:16 -> signed 14 bit sign extended to 16 bit
IN1: bits 15:0  -> signed 14 bit sign extended to 16 bit

values are for now raw adc counts (-8192 to 8191), need a calibration for converting it to values (depends on range jumper on red pitaya board!)

"""

from .registers import REG_ADC

ADC_BITS = 14
ADC_MIN = -2**(ADC_BITS - 1)        # -8192
ADC_MAX = 2**(ADC_BITS - 1) - 1     #  8191


def to_signed(value, bits):
    """
    interprets lowest "bits" bits of passed value as a 2s complement
    example with bits=16: 0x0001 -> 1, 0x7FFF -> 32767, 0x8000 -> -32768, 0xFFFF -> -1.
    """

    value &= (1 << bits) - 1             # keep only the lowest `bits` bits
    if value & (1 << (bits - 1)):        # sign bit set -> negative number
        value -= 1 << bits
    return value

def unpack_adc(word):
    """
    get 32 bit register value (int1, int2)
    """
    return to_signed(word & 0xFFFF, 16), to_signed(word >> 16, 16)

def read_adc(regs):
    """
    read both inputs with one register access
    return (int1, int2)
    """
    return unpack_adc(regs.read32(REG_ADC))