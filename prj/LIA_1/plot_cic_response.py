"""
plots the CIC filter frequency response that was measured by test_frequency_response (based in rtl module) vs the 
teoretical one given the reduction factor and order of the CIC filter.

use from folder where ran make file. reads cic_frequency_response.csv and saves image as cic_frequency_response.png
"""

import csv
import math

import matplotlib.pyplot as plt
import numpy as np

FS, R, N = 125e6, 256, 3

def theory_in_db(f):
    x = np.pi * f / FS
    h = np.abs(np.sin(R * x) / (R * np.sin(x)))**N
    return 20 * np.log10(np.maximum(h, 1e-12))

rows = list(csv.DictReader(open("cic_frequency_response.csv")))
f_meas = np.array([float(r["freq_hz"]) for r in rows])
h_meas = np.array([20 * math.log10(max(float(r["measured"]), 1e-12)) for r in rows])

f = np.logspace(3, math.log10(62e6), 200_000)        # dense grid, so the narrow nulls show up
fig, ax = plt.subplots(figsize=(9, 5))
ax.semilogx(f, theory_in_db(f), lw=0.8, label="theory  |sin(πfR/fs) / (R sin(πf/fs))|³")
ax.semilogx(f_meas, h_meas, "o", ms=6, label="measured (cocotb, RTL)")
for k in range(1, 5):                                  # first few alias frequencies k * fs1
    ax.axvline(k * FS / R, color="grey", lw=0.5, ls=":")
ax.set_ylim(-200, 5)
ax.set_xlabel("input frequency (Hz)")
ax.set_ylabel("|H(f)| (dB)")
ax.set_title(f"CIC decimator, R = {R}, N = {N}  (dotted: multiples of f_s1 = {FS / R / 1e3:.1f} kHz)")
ax.grid(True, which="both", alpha=0.3)
ax.legend()
fig.tight_layout()
fig.savefig("cic_frequency_response.png", dpi=150)
print("saved cic_frequency_response.png")







































