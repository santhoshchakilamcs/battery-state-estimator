"""Per-step latency and memory of the on-device loop (estimator + controller)."""
from __future__ import annotations

import gc
import time
import tracemalloc

import numpy as np

from .cell import CellParams
from .ekf import JointEKF
from .mpc import ChargeSpec, MPCCharger


def _time(fn, n):
    ts = np.empty(n)
    for k in range(n):
        t0 = time.perf_counter_ns()
        fn(k)
        ts[k] = time.perf_counter_ns() - t0
    return {"p50_us": float(np.percentile(ts, 50) / 1e3), "p99_us": float(np.percentile(ts, 99) / 1e3),
            "mean_us": float(ts.mean() / 1e3)}


def _peak_kib(fn, n):
    gc.collect()
    tracemalloc.start()
    tracemalloc.reset_peak()
    base = tracemalloc.get_traced_memory()[0]
    for k in range(n):
        fn(k)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return (peak - base) / 1024.0


def benchmark(p: CellParams, cycle, n=20000):
    ekf = JointEKF(p)
    v, i, temp, dt = (cycle.v.astype(float).tolist(), cycle.i.astype(float).tolist(),
                      cycle.temp.astype(float).tolist(), cycle.dt.astype(float).tolist())
    m = len(v)

    def ekf_step(k):
        j = k % m
        if j == 0:
            ekf.reset_full()
        ekf.step(v[j], i[j], temp[j], dt[j] if dt[j] > 0 else 10.0)

    mpc = MPCCharger(p, ChargeSpec(), horizon=30, n_cand=61, margin=1.0)

    def mpc_step(k):
        mpc(0.3 + 0.4 * (k % 100) / 100, 0.0, 30.0, 4.0)

    for f in (ekf_step, mpc_step):   # warm-up
        for k in range(200):
            f(k)
    out = {
        "ekf_step": _time(ekf_step, n),
        "mpc_step": _time(mpc_step, max(n // 10, 500)),
        "ekf_peak_alloc_KiB": _peak_kib(ekf_step, 2000),
        "mpc_peak_alloc_KiB": _peak_kib(mpc_step, 200),
        # persistent state: EKF 3 states + 3x3 covariance + 3 noise terms; model 6 OCV + 4 impedance + 2 thermal
        "ekf_persistent_floats": 3 + 9 + 4 + 10,
        "mpc_persistent_floats": 12 + 61 + 6,
        "sample_period_s": 10.0,
    }
    out["cpu_duty_cycle_pct_at_10s"] = 100 * (out["ekf_step"]["p99_us"] + out["mpc_step"]["p99_us"]) / 1e7
    return out
