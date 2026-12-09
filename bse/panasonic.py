"""Panasonic 18650PF (Kollmeyer, UW-Madison): drive cycles at -20..25 C, HPPC pulses, C/20 OCV test.

Characterisation is done the way a cell is characterised in industry, from dedicated tests rather
than from operating data:
  * OCV(SOC) from the 25 C C/20 test: the mean of the slow discharge and slow charge curves, which
    cancels both the (tiny) IR drop and the hysteresis. Half their gap gives the hysteresis M0.
  * R0, R1, tau1 per temperature from the 5-pulse HPPC test (0.5C to 6C pulses at 5% SOC steps),
    each pulse fit against its own rest voltage (so OCV and SOC-reference errors cancel).
  * A temperature-scheduled EKF looks the impedance up by measured cell temperature at each step.

Sign convention as everywhere in this project: i > 0 is discharge (the files log discharge < 0).
Ground-truth SOC is coulomb counting against the 25 C C/20 capacity, from a full start; every drive
cycle in the data starts right after a 1C/4.2 V/50 mA-cutoff charge.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from scipy.io import loadmat

from .cell import CellParams, ocv_basis
from .data import Cycle
from .ekf import TwoRCEKF

TEMPS = ["25degC", "10degC", "0degC", "-10degC", "-20degC"]
CYCLE_RE = re.compile(r"degC_(Cycle_\d|US06|HWFTa|HWFTb|HWFET|UDDS|LA92|NN)_Pan18650PF\.mat$")


def load_meas(path: Path):
    d = loadmat(path, squeeze_me=True, struct_as_record=False)["meas"]
    t = np.asarray(d.Time, float)
    out = dict(t=t - t[0], i=-np.asarray(d.Current, float), v=np.asarray(d.Voltage, float),
               ah=-np.asarray(d.Ah, float), temp=np.asarray(d.Battery_Temp_degC, float),
               amb=float(np.median(np.asarray(d.Chamber_Temp_degC, float))))
    keep = np.concatenate([[True], np.diff(out["t"]) > 0])
    fin = keep & np.isfinite(out["v"]) & np.isfinite(out["i"]) & np.isfinite(out["temp"])
    return {k: (v[fin] if isinstance(v, np.ndarray) else v) for k, v in out.items()}


def to_cycle(m, capacity, index=0, kind="discharge") -> Cycle:
    return Cycle(index, m["t"], m["i"], m["v"], m["temp"], m["amb"], capacity, kind)


# ---------------------------------------------------------------------------- characterisation
def c20_ocv(root: Path):
    """OCV coefficients, C/20 capacity (Ah) and hysteresis M0 (V) from the 25 C C/20 test."""
    path = next(Path(root).rglob("*C20 OCV Test*25dC.mat"))
    m = load_meas(path)
    dis = m["i"] > 0.1
    chg = m["i"] < -0.1
    q = float(m["ah"][dis].max() - m["ah"][dis].min())                  # Ah delivered to 2.5 V
    ah0 = m["ah"][dis].min()
    s_dis = 1.0 - (m["ah"][dis] - ah0) / q
    s_end = s_dis.min()
    s_chg = s_end + (m["ah"][dis].max() - m["ah"][chg]) / q              # charge starts from cutoff
    grid = np.linspace(0.0, 1.0, 201)
    v_dis = np.interp(grid, s_dis[::-1], m["v"][dis][::-1])
    v_chg = np.interp(grid, s_chg, m["v"][chg], right=np.nan)
    gap = v_chg - v_dis
    half = np.nanmedian(gap[(grid > 0.2) & (grid < 0.8)]) / 2           # IR at C/20 is ~10 mV of this
    ocv_pts = np.where(np.isnan(v_chg), v_dis + half, (v_dis + v_chg) / 2)
    ok = (grid > 0.005) & (grid < 0.995)
    k, *_ = np.linalg.lstsq(ocv_basis(grid[ok]), ocv_pts[ok], rcond=None)
    fit_rmse = float(np.sqrt(np.mean((ocv_basis(grid[ok]) @ k - ocv_pts[ok]) ** 2)))
    i_c20 = float(np.median(m["i"][dis]))
    return k, q, float(max(half - 0.07 * i_c20, 0.0)), {"c20_capacity_Ah": q, "ocv_fit_rmse_mV": 1e3 * fit_rmse,
                                                         "c20_half_gap_mV": 1e3 * half,
                                                         "charge_reached_soc": float(np.nanmax(s_chg))}


def hppc_pulses(root: Path, temp_label: str, max_c: float = 4.0, capacity: float = 2.9):
    """Every HPPC discharge pulse as (t from pulse start, current, voltage, rest voltage before it, SOC)."""
    path = next(p for p in (Path(root) / temp_label).rglob("*.mat") if "HPPC" in p.name)
    m = load_meas(path)
    t, i, v = m["t"], m["i"], m["v"]
    on = np.flatnonzero(i > 0.1)
    out = []
    for seg in np.split(on, np.flatnonzero(np.diff(on) > 1) + 1):
        if len(seg) < 5 or seg[0] == 0 or i[seg].mean() > max_c * capacity:
            continue
        soc = 1.0 - m["ah"][seg[0]] / capacity
        out.append((t[seg] - t[seg[0] - 1], float(i[seg].mean()), v[seg], float(v[seg[0] - 1]), soc))
    return out, float(np.median(m["temp"]))


def _fit_pulses(pulses):
    from scipy.optimize import least_squares

    def resid(x):
        r0, r1, tau = np.exp(x)
        return np.concatenate([vr - cur * (r0 + r1 * (1 - np.exp(-tt / tau))) - vv for tt, cur, vv, vr, _ in pulses])

    sol = least_squares(resid, np.log([0.03, 0.02, 5.0]),
                        bounds=(np.log([1e-3, 1e-4, 0.2]), np.log([1.0, 1.0, 120.0])))
    return np.exp(sol.x), sol.fun


def hppc_table(root: Path, temp_label: str, capacity: float):
    """R0, R1, tau1 at each HPPC SOC level for one temperature.

    The pulses at one SOC level (0.5C-4C, 10 s each) are fit together against their own rest voltage,
        V(t) = V_rest - I (R0 + R1 (1 - exp(-t / tau1))),
    so OCV-curve and SOC-reference errors cancel. This is the standard HPPC extraction."""
    pulses, temp = hppc_pulses(root, temp_label, capacity=capacity)
    levels = np.round(np.array([p[4] for p in pulses]) * 20) / 20          # HPPC steps are 5% apart
    rows, res = [], []
    for lv in sorted(set(levels)):
        group = [p for p, l in zip(pulses, levels) if l == lv]
        if len(group) < 2:
            continue
        (r0, r1, tau), fun = _fit_pulses(group)
        rows.append((float(lv), r0, r1, tau))
        res.append(fun)
    rows = np.array(rows)
    rmse = float(np.sqrt(np.mean(np.concatenate(res) ** 2)))
    mid = (rows[:, 0] >= 0.2) & (rows[:, 0] <= 0.9)
    return temp, rows, {"temp_C": temp, "soc_levels": int(len(rows)), "pulse_fit_rmse_mV": 1e3 * rmse,
                        "r0_mohm_20to90soc": 1e3 * float(np.median(rows[mid, 1])),
                        "r1_mohm_20to90soc": 1e3 * float(np.median(rows[mid, 2])),
                        "tau1_s_20to90soc": float(np.median(rows[mid, 3])),
                        "r0_mohm_at_lowest_soc": 1e3 * float(rows[0, 1])}


@dataclass
class ParamTable:
    """Impedance on a (SOC, temperature) grid: bilinear interpolation, in log space for R and tau."""
    soc: np.ndarray            # common SOC grid
    temps: np.ndarray          # ascending
    logp: np.ndarray           # [temp, soc, 3] log(r0, r1, tau)
    base: CellParams
    calib: np.ndarray | None = None   # [temp, 4]: fast-R gain, R2, tau2, M0 (from calibration cycles)

    @classmethod
    def from_hppc(cls, tables: list[tuple[float, np.ndarray]], base: CellParams):
        grid = np.linspace(0.05, 1.0, 20)
        order = sorted(tables, key=lambda x: x[0])
        logp = np.stack([np.stack([np.interp(grid, rows[:, 0], np.log(rows[:, j])) for j in (1, 2, 3)], -1)
                         for _, rows in order])
        return cls(grid, np.array([t for t, _ in order]), logp, base)

    def values(self, soc: float, temp: float):
        x = float(np.clip(temp, self.temps[0], self.temps[-1]))
        j = int(np.clip(np.searchsorted(self.temps, x) - 1, 0, len(self.temps) - 2))
        w = (x - self.temps[j]) / (self.temps[j + 1] - self.temps[j])
        s = float(np.clip(soc, self.soc[0], self.soc[-1]))
        k = int(np.clip(np.searchsorted(self.soc, s) - 1, 0, len(self.soc) - 2))
        u = (s - self.soc[k]) / (self.soc[k + 1] - self.soc[k])
        L = self.logp
        v = np.exp((1 - w) * ((1 - u) * L[j, k] + u * L[j, k + 1]) + w * ((1 - u) * L[j + 1, k] + u * L[j + 1, k + 1]))
        if self.calib is None:
            return v
        c = (1 - w) * self.calib[j] + w * self.calib[j + 1]
        return np.array([v[0] * c[0], v[1] * c[0], v[2]])

    def slow(self, temp: float):
        """(R2, tau2, M0) at this temperature, linear in temperature between calibrated points."""
        x = float(np.clip(temp, self.temps[0], self.temps[-1]))
        return tuple(float(np.interp(x, self.temps, self.calib[:, j])) for j in (1, 2, 3))

    def at(self, soc: float, temp: float) -> CellParams:
        r0, r1, tau = self.values(soc, temp)
        return replace(self.base, r0=float(r0), r1=float(r1), tau1=float(tau), alpha_t=0.0)


class ScheduledEKF(TwoRCEKF):
    """Two-RC EKF whose parameters follow (estimated SOC, measured temperature) through the table.
    Re-looked-up when temperature moves 0.25 C or SOC moves 1%, so the lookup costs little per step."""

    def __init__(self, table: ParamTable, temp0: float, soc0: float = 1.0, **kw):
        self.table = table
        r2, tau2, m0 = table.slow(temp0)
        super().__init__(replace(table.at(soc0, temp0), m0=m0), r2, tau2, soc0=soc0, **kw)
        self._sched = (soc0, temp0)

    def update(self, v, i, temp):
        s0, t0 = self._sched
        soc = self.x[0]
        if abs(temp - t0) > 0.25 or abs(soc - s0) > 0.01:
            self._sched = (soc, temp)
            self.r0, self.r1, self.tau1 = (float(x) for x in self.table.values(soc, temp))
            self.r2, self.tau2, self.m0 = self.table.slow(temp)
        return super().update(v, i, temp)


def simulate_table(table: ParamTable, cyc: Cycle, gain, r2, tau2, m0, step=10):
    """Voltage of the two-RC model along a cycle's reference SOC (for calibration), every `step` samples."""
    from .cell import hyst, ocv
    s, t, i, v, T = (x[::step] for x in (cyc.soc_ref, cyc.t, cyc.i, cyc.v, cyc.temp))
    raw, table.calib = table.calib, None
    P = np.array([table.values(a, b) for a, b in zip(s, T)])
    table.calib = raw
    dt = np.diff(t, append=t[-1])
    a1, a2 = np.exp(-dt / P[:, 2]), np.exp(-dt / tau2)
    v1, v2 = np.zeros_like(i), np.zeros_like(i)
    for n in range(len(i) - 1):
        v1[n + 1] = a1[n] * v1[n] + gain * P[n, 1] * (1 - a1[n]) * i[n]
        v2[n + 1] = a2[n] * v2[n] + r2 * (1 - a2[n]) * i[n]
    return ocv(table.base.k, s) - v1 - v2 - gain * P[:, 0] * i - hyst(m0, i), v


def calibrate(table: ParamTable, cycles: list[Cycle]):
    """Fit fast-R gain, slow branch (R2, tau2) and hysteresis M0 at one temperature (robust loss)."""
    from scipy.optimize import least_squares

    def resid(x):
        g, r2, tau2 = np.exp(x[:3])
        return np.concatenate([np.subtract(*simulate_table(table, c, g, r2, tau2, x[3])) for c in cycles])

    lb = np.r_[np.log([0.3, 1e-4, 30.0]), 0.0]
    ub = np.r_[np.log([5.0, 2.0, 2e4]), 0.15]
    sol = least_squares(resid, np.r_[np.log([1.0, 0.05, 600.0]), 0.02], bounds=(lb, ub),
                        loss="soft_l1", f_scale=0.02)
    g, r2, tau2 = np.exp(sol.x[:3])
    return np.array([g, r2, tau2, sol.x[3]]), 1e3 * float(np.sqrt(np.mean(sol.fun ** 2)))


# --------------------------------------------------------------------------------- drive cycles
def drive_cycles(root: Path, temp_label: str, capacity: float) -> list[tuple[str, Cycle]]:
    out = []
    for p in sorted((Path(root) / temp_label).rglob("*.mat")):
        mm = CYCLE_RE.search(p.name)
        if mm and "Drive" in str(p.parent) or (mm and "drive" in str(p.parent).lower()):
            m = load_meas(p)
            out.append((mm.group(1), to_cycle(m, capacity, len(out))))
    return out
