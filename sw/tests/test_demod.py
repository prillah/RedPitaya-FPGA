"""
test demod.py in sw folder

- 
"""


def xy_ref(amp, phase_deg):
    """
    hardware gives this result for given amp, phase (factor 16 from CIC averager)
    """
    phi = math.radians(phase_deg)
    return round(8 * amp * REF_PEAK * math.cos(phi)), round(-8 * amp * REF_PEAK * math.sin(phi))

def 