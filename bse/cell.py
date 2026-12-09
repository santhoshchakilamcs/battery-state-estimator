"""Identified thermal-electrical cell model: 1-RC equivalent circuit + lumped thermal mass.

Sign convention everywhere: current i > 0 is discharge, i < 0 is charge.

Electrical:   v_k   = OCV(soc_k) - v1_k - R0(T_k) * i_k - M0 * tanh(i_k / I_H)
              v1_k+1 = a * v1_k + R1 (1 - a) i_k,           a = exp(-dt / tau1)
              soc_k+1 = soc_k - i_k dt / (3600 Q)
Thermal:      C_th dT/dt = i^2 R0(T) + v1^2 / R1 - (T - T_amb) / R_th   (solved exactly per step)
Resistance:   R0(T) = R0 * exp(-alpha_T (T - 25 C))      (resistance drops as the cell warms)
OCV:          k0 + k1 s + k2 s^2 + k3 s^3 + k4 ln(s + e) + k5 ln(1 + e - s)   (linear in k)
Hysteresis:   M0 * tanh(i / I_H): instantaneous hysteresis (Plett's ESC model), a voltage offset whose
              sign follows the current direction, smoothed through zero so the EKF stays differentiable.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

EPS = 0.004
T_REF = 25.0
I_H = 0.05   # A, width of the smooth sign used for hysteresis


def hyst(m0, i):
    return m0 * np.tanh(np.asarray(i) / I_H)


def hyst_scalar(m0, i):
    return m0 * math.tanh(i / I_H)


def ocv_basis(s):
    s = np.clip(s, 0.0, 1.0)
    return np.stack([np.ones_like(s), s, s**2, s**3, np.log(s + EPS), np.log(1.0 + EPS - s)], axis=-1)


def ocv(k, s):
    return ocv_basis(np.asarray(s, dtype=float)) @ k


def ocv_scalar(k, s):
    s = 0.0 if s < 0.0 else (1.0 if s > 1.0 else s)
    return k[0] + s * (k[1] + s * (k[2] + s * k[3])) + k[4] * math.log(s + EPS) + k[5] * math.log(1.0 + EPS - s)


def docv_scalar(k, s):
    s = 0.0 if s < 0.0 else (1.0 if s > 1.0 else s)
    return k[1] + s * (2 * k[2] + 3 * s * k[3]) + k[4] / (s + EPS) - k[5] / (1.0 + EPS - s)


@dataclass
class CellParams:
    k: np.ndarray                      # 6 OCV coefficients
    r0: float = 0.08                   # ohm at 25 C
    r1: float = 0.03                   # ohm
    tau1: float = 60.0                 # s
    alpha_t: float = 0.01              # 1/K
    c_th: float = 45.0                 # J/K
    r_th: float = 15.0                 # K/W
    capacity: float = 2.0              # Ah (nominal / current estimate)
    m0: float = 0.0                    # V, instantaneous hysteresis
    meta: dict = field(default_factory=dict)

    # --- packing for the electrical fit -------------------------------------------------
    def elec_vector(self) -> np.ndarray:
        return np.concatenate([self.k, [math.log(self.r0), math.log(self.r1), math.log(self.tau1), self.alpha_t,
                                        self.m0]])

    def with_elec_vector(self, th: np.ndarray) -> "CellParams":
        return replace(self, k=np.array(th[:6]), r0=math.exp(th[6]), r1=math.exp(th[7]),
                       tau1=math.exp(th[8]), alpha_t=float(th[9]), m0=float(th[10]))

    def r0_at(self, temp):
        return self.r0 * np.exp(-self.alpha_t * (np.asarray(temp) - T_REF))

    def to_dict(self):
        return {"ocv_k": [float(x) for x in self.k], "r0_ohm": self.r0, "r1_ohm": self.r1, "tau1_s": self.tau1,
                "alpha_T_per_K": self.alpha_t, "C_th_J_per_K": self.c_th, "R_th_K_per_W": self.r_th,
                "capacity_Ah": self.capacity, "hysteresis_M0_mV": 1e3 * self.m0}


def simulate_voltage(p: CellParams, t, i, temp, soc):
    """Predict terminal voltage given measured current/temperature and a reference SOC path."""
    dt = np.diff(t, append=t[-1])
    a = np.exp(-dt / p.tau1)
    v1 = np.zeros_like(i)
    for n in range(len(i) - 1):
        v1[n + 1] = a[n] * v1[n] + p.r1 * (1 - a[n]) * i[n]
    return ocv(p.k, soc) - v1 - p.r0_at(temp) * i - hyst(p.m0, i), v1


def simulate_temperature(p: CellParams, t, i, v1, t_amb, temp0):
    """Lumped thermal response driven by the identified electrical losses."""
    dt = np.diff(t, append=t[-1])
    temp = np.empty_like(i)
    temp[0] = temp0
    tau = p.r_th * p.c_th
    for n in range(len(i) - 1):
        q = i[n] ** 2 * p.r0 * math.exp(-p.alpha_t * (temp[n] - T_REF)) + v1[n] ** 2 / p.r1
        ss = t_amb + q * p.r_th
        temp[n + 1] = ss + (temp[n] - ss) * math.exp(-dt[n] / tau)
    return temp


def step(p: CellParams, soc, v1, temp, i, dt, t_amb):
    """One plant/model step with scalar math. Returns (v_now, soc_next, v1_next, temp_next)."""
    r0 = p.r0 * math.exp(-p.alpha_t * (temp - T_REF))
    v = ocv_scalar(p.k, soc) - v1 - r0 * i - hyst_scalar(p.m0, i)
    a = math.exp(-dt / p.tau1)
    q = i * i * r0 + v1 * v1 / p.r1
    ss = t_amb + q * p.r_th
    temp_n = ss + (temp - ss) * math.exp(-dt / (p.r_th * p.c_th))
    return v, soc - i * dt / (3600.0 * p.capacity), a * v1 + p.r1 * (1 - a) * i, temp_n
