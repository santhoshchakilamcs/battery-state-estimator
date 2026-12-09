"""Online adaptation and cross-cell transfer.

Online (unlabelled): after each discharge the model is refit to that cycle by MAP around the current
parameters. The SOC path used for the refit comes from the device itself: the cycle started full
(charger saw the CV tail) and the EKF's capacity estimate turns amp-hours into SOC. No ground-truth
capacity is used. The refit runs between cycles, off the real-time path.

Transfer (few-shot, labelled): a model identified on a source cell is moved to a new cell with
k characterisation cycles, as a MAP fit centred on the source parameters.
"""
from __future__ import annotations

import time
from dataclasses import replace

import numpy as np

from .cell import CellParams
from .data import Cycle, next_charge
from .ekf import JointEKF, run_cycle
from .sysid import IMPEDANCE_ONLY, fit_electrical, initial_params


def rmse(a, b):
    a, b = np.asarray(a), np.asarray(b)
    return float(np.sqrt(np.mean((a - b) ** 2)))


def track_cell(cycles: list[Cycle], p: CellParams, adapt_params: bool, track_capacity: bool,
               charges: list[Cycle] | None = None, prior_weight: float = 5.0, adapt_every: int = 1,
               q0: float = 1.0):
    """Run the estimator over a cell's life. Returns per-cycle metrics and timing.

    With `charges`, each refit also uses the charge that follows the discharge in the test sequence:
    charge data has the opposite current sign, which separates RC polarisation from OCV."""
    ekf = JointEKF(p, q0=q0, sig_q=3e-3 if track_capacity else 0.0, p_q=0.02 ** 2 if track_capacity else 0.0)
    cur = p
    rows, adapt_ms = [], []
    for c in cycles:
        ekf.reset_full()
        soc = np.array(run_cycle(ekf, c))
        rows.append({"cycle": c.index, "soc_rmse": rmse(soc, c.soc_ref),
                     "soc_max_abs": float(np.max(np.abs(soc - c.soc_ref))),
                     "cap_est": ekf.capacity, "cap_true": c.capacity})
        if adapt_params and c.index % adapt_every == 0:
            t0 = time.perf_counter()
            q_hat = ekf.capacity
            soc_dev = 1.0 - c.ah / q_hat                   # device-side SOC path, no labels
            cyc, paths = [c], [soc_dev]
            ch = next_charge(c, charges) if charges is not None else None
            if ch is not None:
                cyc.append(ch)                             # charge starts where the discharge ended
                paths.append(soc_dev[-1] - ch.ah / q_hat)
            if not (np.isfinite(q_hat) and q_hat > 0 and all(np.all(np.isfinite(x)) for x in paths)):
                continue                                   # estimator not in a usable state: skip refit
            cur, _ = fit_electrical(cyc, cur, soc_paths=paths, prior=cur, prior_weight=prior_weight,
                                    max_nfev=15, free=IMPEDANCE_ONLY)
            ekf.set_params(cur)
            adapt_ms.append(1e3 * (time.perf_counter() - t0))
    return rows, adapt_ms


def summarise(rows, n_bins=3):
    soc = np.array([r["soc_rmse"] for r in rows])
    ce = np.array([r["cap_est"] - r["cap_true"] for r in rows])
    ct = np.array([r["cap_true"] for r in rows])
    bins = np.array_split(np.arange(len(rows)), n_bins)
    return {
        "soc_rmse_pct": 100 * float(np.sqrt(np.mean(soc ** 2))),
        "soc_rmse_pct_by_life_third": [100 * float(np.sqrt(np.mean(soc[b] ** 2))) for b in bins],
        "soc_max_abs_err_pct": 100 * max(r["soc_max_abs"] for r in rows),
        "capacity_rmse_Ah": float(np.sqrt(np.mean(ce ** 2))),
        "capacity_mape_pct": 100 * float(np.mean(np.abs(ce) / ct)),
    }


def transfer(source_p: CellParams, target: list[Cycle], target_charges: list[Cycle], budget: str,
             prior_weight: float = 1.0):
    """Get a model for a new cell from a small characterisation budget. Returns name -> params.

    budget "k3" / "k1": the first 3 / 1 labelled discharges plus the charge recorded after each.
    budget "partial":   only the first half (by amp-hours) of the first discharge and no charge, labelled
                        against the source cell's capacity: what a device sees if it is never run flat.
    """
    if budget == "partial":
        c = target[0]
        cap = source_p.capacity
        cut = int(np.searchsorted(c.ah, 0.5 * c.capacity)) + 1
        shots = [replace(c, t=c.t[:cut], i=c.i[:cut], v=c.v[:cut], temp=c.temp[:cut], capacity=cap)]
    else:
        k = int(budget[1:])
        cap = float(np.mean([c.capacity for c in target[:k]]))
        shots = list(target[:k]) + [ch for ch in (next_charge(c, target_charges) for c in target[:k]) if ch]
    few, _ = fit_electrical(shots, source_p, prior=source_p, prior_weight=prior_weight, max_nfev=100)
    few.capacity = cap
    scratch0 = initial_params(shots, cap)
    scratch0.c_th, scratch0.r_th = source_p.c_th, source_p.r_th
    scratch, _ = fit_electrical(shots, scratch0, max_nfev=200)
    return {f"few_shot_map_{budget}": few, f"scratch_{budget}": scratch}


def adapt_to_plant(plant: CellParams, model: CellParams, t_amb: float, seed: int = 0, dt: float = 10.0):
    """The adaptation loop of part 3, run on the charging plant: record one 1C discharge and one CC-CV
    charge with sensor noise, then MAP-refit the impedance around the current model, exactly as the
    online adapter does between cycles. Capacity comes from the amp-hours of the full discharge.
    Returns the adapted model the controller (and its EKF) should use."""
    from .cell import T_REF, ocv_scalar, step
    rng = np.random.default_rng(seed)

    def record(kind, soc):
        v1, temp, t, rows = 0.0, t_amb, 0.0, []
        while True:
            r0 = plant.r0 * np.exp(-plant.alpha_t * (temp - T_REF))
            if kind == "discharge":
                i = 0.0 if t < dt else plant.capacity
            else:
                u_cv = (4.2 - ocv_scalar(plant.k, soc) + v1 - plant.m0) / r0
                i = 0.0 if t < dt else -min(1.5, max(u_cv, 0.0))
            v, soc_n, v1_n, temp_n = step(plant, soc, v1, temp, i, dt, t_amb)
            rows.append((t, i + rng.normal(0, 0.005), v + rng.normal(0, 0.004), temp + rng.normal(0, 0.15)))
            if t > dt and ((kind == "discharge" and (v < 2.7 or soc < 0.01)) or (kind == "charge" and -i < 0.05)):
                break
            soc, v1, temp, t = soc_n, v1_n, temp_n, t + dt
        a = np.array(rows)
        cyc = Cycle(0, a[:, 0], a[:, 1], a[:, 2], a[:, 3], t_amb, 1.0, kind)
        cyc.capacity = abs(float(cyc.ah[-1]))
        return cyc, soc

    dis, soc_end = record("discharge", 1.0)
    chg, _ = record("charge", soc_end)
    q = dis.capacity                                       # device-side: Ah delivered from full to cutoff
    paths = [1.0 - dis.ah / q, (1.0 - dis.ah[-1] / q) - chg.ah / q]
    adapted, _ = fit_electrical([dis, chg], replace(model, capacity=q), soc_paths=paths, prior=model,
                                prior_weight=5.0, max_nfev=60, free=IMPEDANCE_ONLY)
    adapted.capacity = q
    return adapted
