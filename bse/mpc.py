"""Thermally constrained fast charging: receding-horizon MPC vs fixed-current CC-CV.

Problem at every step k (dt = 10 s, horizon H steps):
    maximise   charge added over the horizon
    subject to predicted T_j <= T_max - margin           for j = 1..H
               predicted V_1 <= V_max                    (first step: gives a CV-like taper)
               0 <= u <= I_max,   u - u_prev <= slew   (current ramps up, never jumps)
with the identified 1-RC + thermal model, started from the EKF's SOC / v1 and the measured T.

Move blocking (one constant current over the horizon) turns this into a 1-D problem whose feasible
set is an interval [0, u*], because heat grows monotonically with current. The optimum is u*, found
by evaluating a vector of candidate currents through the horizon at once. Offset-free: a heat-gain
factor is learned online from one-step temperature residuals, so plant/model mismatch in R0 or R_th
does not turn into steady constraint violation.

The plant is the identified model with deliberately perturbed parameters, so the controller never
sees the true dynamics.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .cell import T_REF, CellParams, hyst, hyst_scalar, ocv, step
from .ekf import JointEKF

DT = 10.0


@dataclass
class ChargeSpec:
    soc0: float = 0.10
    soc_target: float = 0.80
    t_amb: float = 25.0
    t_max: float = 40.0
    v_max: float = 4.2
    i_max_c: float = 3.0      # max current in C-rate
    t_limit_s: float = 4 * 3600


def perturbed_plant(p: CellParams) -> CellParams:
    """Plant/model mismatch: aged-looking cell that heats more and cools worse than the model thinks."""
    return replace(p, r0=p.r0 * 1.2, r1=p.r1 * 1.15, r_th=p.r_th * 1.15, c_th=p.c_th * 0.9)


class MPCCharger:
    def __init__(self, p: CellParams, spec: ChargeSpec, horizon=30, n_cand=61, margin=1.0, slew_c=0.1):
        self.p, self.spec, self.h, self.margin = p, spec, horizon, margin
        self.slew = slew_c * p.capacity   # max current increase per step (A); decreases are unlimited
        self.u_prev = 0.0
        self.u = np.linspace(0.0, spec.i_max_c * p.capacity, n_cand)
        self.g = 1.0            # online heat-gain correction (plant heat / model heat)
        self.sxy, self.sxx = 0.0, 0.0   # forgetting-factor least squares for g
        self.dv = 0.0           # filtered terminal-voltage prediction error
        self.v_pred = None
        self.last = None        # (temp, heat) at the previous step, for the gain update
        self.a1 = math.exp(-DT / p.tau1)
        self.at = math.exp(-DT / (p.r_th * p.c_th))

    def _adapt_gain(self, temp):
        """One-step thermal residual -> multiplicative heat-gain estimate (offset-free MPC)."""
        if self.last is None:
            return
        t_prev, heat = self.last
        gain_term = heat * self.p.r_th * (1 - self.at)
        pred_no_heat = self.spec.t_amb + (t_prev - self.spec.t_amb) * self.at
        y = temp - pred_no_heat                      # = g * gain_term + sensor noise
        lam = 0.98
        self.sxy = lam * self.sxy + gain_term * y
        self.sxx = lam * self.sxx + gain_term * gain_term
        if self.sxx > 0.05:                          # enough heating seen to be informative
            self.g = float(np.clip(self.sxy / self.sxx, 0.5, 3.0))

    def __call__(self, soc, v1, temp, v_meas):
        p, s = self.p, self.spec
        self._adapt_gain(temp)
        if self.v_pred is not None:
            self.dv = float(np.clip(0.7 * self.dv + 0.3 * (v_meas - self.v_pred), -0.3, 0.3))
        i = -self.u                                   # charging is negative current
        soc_v = np.full_like(i, soc)
        v1_v = np.full_like(i, v1)
        t_v = np.full_like(i, temp)
        ok = self.u <= self.u_prev + self.slew + 1e-9
        for j in range(self.h):
            r0 = p.r0 * np.exp(-p.alpha_t * (t_v - T_REF))
            if j == 0:
                v0 = ocv(p.k, soc_v) - v1_v - r0 * i - hyst(p.m0, i)
                ok &= v0 + max(self.dv, 0.0) <= s.v_max
            heat = self.g * (i * i * r0 + v1_v * v1_v / p.r1)
            if j == 0:
                heat0 = heat
            ss = s.t_amb + heat * p.r_th
            t_v = ss + (t_v - ss) * self.at
            ok &= t_v <= s.t_max - self.margin
            v1_v = self.a1 * v1_v + p.r1 * (1 - self.a1) * i
            soc_v = soc_v - i * DT / (3600.0 * p.capacity)
        idx = np.flatnonzero(ok)
        # infeasible (e.g. one noisy temperature sample over the line): back off by half, not to zero;
        # it keeps halving every step for as long as the problem stays infeasible
        k = idx[-1] if len(idx) else int(np.searchsorted(self.u, 0.5 * self.u_prev, side="right") - 1)
        self.u_prev = float(self.u[k])
        self.last = (temp, float(heat0[k]) / self.g)
        # next step's voltage is predicted one step ahead (state advanced by this step's current)
        r0n = p.r0 * math.exp(-p.alpha_t * (temp - T_REF))
        sn = soc + self.u[k] * DT / (3600.0 * p.capacity)
        v1n = self.a1 * v1 - p.r1 * (1 - self.a1) * self.u[k]
        self.v_pred = float(ocv(p.k, sn)) - v1n + r0n * self.u[k] - hyst_scalar(p.m0, -self.u[k])
        return float(self.u[k])


class CCCV:
    def __init__(self, p: CellParams, spec: ChargeSpec, c_rate: float):
        self.p, self.spec, self.i_cc = p, spec, c_rate * p.capacity

    def __call__(self, soc, v1, temp, v_meas=None):
        p = self.p
        r0 = p.r0 * math.exp(-p.alpha_t * (temp - T_REF))
        # current that puts V exactly at V_max (charging: hysteresis adds +M0)
        u_cv = (self.spec.v_max - float(ocv(p.k, soc)) + v1 - p.m0) / r0
        return max(0.0, min(self.i_cc, u_cv))


def run_charge(plant: CellParams, model: CellParams, policy, spec: ChargeSpec, seed=0):
    """Closed loop: plant -> noisy sensors -> EKF -> policy -> plant."""
    rng = np.random.default_rng(seed)
    soc, v1, temp = spec.soc0, 0.0, spec.t_amb
    ekf = JointEKF(model, soc0=spec.soc0 + 0.03, p_soc=0.05 ** 2, sig_q=0.0, p_q=0.0)
    log = {"t": [], "u": [], "T": [], "V": [], "soc": [], "soc_est": []}
    u, t = 0.0, 0.0
    while t < spec.t_limit_s and soc < spec.soc_target:
        v, soc_n, v1_n, temp_n = step(plant, soc, v1, temp, -u, DT, spec.t_amb)
        vm, tm, im = v + rng.normal(0, 0.004), temp + rng.normal(0, 0.15), -u + rng.normal(0, 0.005)
        ekf.update(vm, im, tm)
        soc_hat, v1_hat = ekf.x[0], ekf.x[1]
        for key, val in zip(log, (t, u, temp, v, soc, soc_hat)):
            log[key].append(val)
        u = policy(soc_hat, v1_hat, tm, vm)
        ekf.predict(im, DT)
        soc, v1, temp = soc_n, v1_n, temp_n
        t += DT
    T = np.array(log["T"])
    over = np.clip(T - spec.t_max, 0, None)
    return {
        "reached_target": bool(soc >= spec.soc_target),
        "charge_time_min": t / 60.0,
        "max_temp_C": float(T.max()),
        "time_over_limit_s": float(DT * np.count_nonzero(over > 0)),
        "violation_degC_s": float(DT * over.sum()),
        "max_voltage_V": float(np.max(log["V"])),
    }, log
