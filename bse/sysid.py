"""System identification: fit the 1-RC electrical model and the lumped thermal model from data.

`fit_electrical` is also the adaptation primitive: with `prior` set it is a MAP fit that pulls the
parameters toward a previous model (Tikhonov on the parameter vector). That one function does
  * identification from scratch   (prior=None),
  * few-shot transfer to a new cell (prior = source-cell parameters),
  * per-cycle online adaptation   (prior = current parameters, SOC from the estimator, not labels).
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import least_squares

from .cell import CellParams, ocv_basis, simulate_temperature, simulate_voltage
from .data import Cycle

# prior scale per element of the electrical vector [k0..k5, ln r0, ln r1, ln tau1, alpha_T, M0]
N_EL = 11
IMPEDANCE_ONLY = np.array([False] * 6 + [True] * 5)
PRIOR_SCALE = np.array([0.05, 0.05, 0.05, 0.05, 0.01, 0.01, 0.15, 0.3, 0.3, 0.01, 0.01])


def initial_params(cycles: list[Cycle], capacity: float) -> CellParams:
    """Least-squares OCV guess from the low-current tail of each discharge plus a nominal IR drop."""
    s = np.concatenate([c.soc_ref for c in cycles])
    v = np.concatenate([c.v + 0.11 * c.i for c in cycles])
    k, *_ = np.linalg.lstsq(ocv_basis(s), v, rcond=None)
    return CellParams(k=k, capacity=capacity)


def fit_electrical(cycles: list[Cycle], init: CellParams, soc_paths=None, prior: CellParams | None = None,
                   prior_weight: float = 1.0, max_nfev: int = 60, free=None) -> tuple[CellParams, float]:
    """Return (params, voltage RMSE in V). `soc_paths` overrides each cycle's labelled SOC.
    `free` is a boolean mask over the electrical vector; frozen entries keep their `init` value."""
    socs = soc_paths if soc_paths is not None else [c.soc_ref for c in cycles]
    n_tot = sum(len(c.t) for c in cycles)
    th_prior = prior.elec_vector() if prior is not None else None

    th_full = init.elec_vector()
    free = np.ones(N_EL, bool) if free is None else np.asarray(free, bool)

    def expand(x):
        th = th_full.copy()
        th[free] = x
        return th

    def resid(x):
        th = expand(x)
        p = init.with_elec_vector(th)
        r = [(simulate_voltage(p, c.t, c.i, c.temp, s)[0] - c.v) for c, s in zip(cycles, socs)]
        r = np.concatenate(r)
        if th_prior is not None:
            # the prior weighs like `prior_weight` x the data term of ~400 samples at 10 mV error
            w = np.sqrt(prior_weight * n_tot / 400.0) * 0.01
            r = np.concatenate([r, w * ((th - th_prior) / PRIOR_SCALE)[free]])
        return r

    th0 = th_full[free]
    # alpha_T >= 0: resistance falls as the cell warms (physical); M0 in [0, 150] mV
    lb = np.r_[[-np.inf] * 6, np.log(0.005), np.log(0.001), np.log(2.0), 0.0, 0.0]
    ub = np.r_[[np.inf] * 6, np.log(0.5), np.log(0.5), np.log(3000.0), 0.08, 0.15]
    lb, ub = lb[free], ub[free]
    # robust (soft-L1, 20 mV scale): the last ~1% of a discharge, where voltage collapses at cutoff,
    # misses by hundreds of mV and would otherwise steer the whole fit through a handful of samples
    sol = least_squares(resid, np.clip(th0, lb + 1e-9, ub - 1e-9), bounds=(lb, ub), x_scale="jac",
                        max_nfev=max_nfev, loss="soft_l1", f_scale=0.02)
    p = init.with_elec_vector(expand(sol.x))
    p_tmp = init.with_elec_vector(expand(sol.x))
    rmse = float(np.sqrt(np.mean(np.concatenate(
        [simulate_voltage(p_tmp, c.t, c.i, c.temp, s)[0] - c.v for c, s in zip(cycles, socs)]) ** 2)))
    return p, rmse


def fit_thermal(cycles: list[Cycle], p: CellParams) -> tuple[CellParams, float]:
    pre = []
    for c in cycles:
        _, v1 = simulate_voltage(p, c.t, c.i, c.temp, c.soc_ref)
        pre.append(v1)

    def resid(x):
        q = CellParams(**{**p.__dict__, "c_th": np.exp(x[0]), "r_th": np.exp(x[1])})
        return np.concatenate([simulate_temperature(q, c.t, c.i, v1, c.amb, c.temp[0]) - c.temp
                               for c, v1 in zip(cycles, pre)])

    sol = least_squares(resid, np.log([p.c_th, p.r_th]), bounds=(np.log([2.0, 1.0]), np.log([2000.0, 200.0])))
    p.c_th, p.r_th = float(np.exp(sol.x[0])), float(np.exp(sol.x[1]))
    return p, float(np.sqrt(np.mean(sol.fun ** 2)))


def identify(cycles: list[Cycle]) -> tuple[CellParams, dict]:
    cap = float(np.mean([c.capacity for c in cycles]))
    p0 = initial_params(cycles, cap)
    p, v_rmse = fit_electrical(cycles, p0, max_nfev=200)
    p, t_rmse = fit_thermal(cycles, p)
    return p, {"fit_voltage_rmse_mV": 1e3 * v_rmse, "fit_temperature_rmse_C": t_rmse}


def voltage_rmse(p: CellParams, cycles: list[Cycle], interior: bool = False) -> float:
    """RMSE in V; `interior` keeps only 5-95% SOC (excludes the cutoff knee and the very first samples)."""
    e = []
    for c in cycles:
        r = simulate_voltage(p, c.t, c.i, c.temp, c.soc_ref)[0] - c.v
        e.append(r[(c.soc_ref > 0.05) & (c.soc_ref < 0.95)] if interior else r)
    return float(np.sqrt(np.mean(np.concatenate(e) ** 2)))


def temperature_rmse(p: CellParams, cycles: list[Cycle]) -> float:
    e = []
    for c in cycles:
        _, v1 = simulate_voltage(p, c.t, c.i, c.temp, c.soc_ref)
        e.append(simulate_temperature(p, c.t, c.i, v1, c.amb, c.temp[0]) - c.temp)
    return float(np.sqrt(np.mean(np.concatenate(e) ** 2)))
