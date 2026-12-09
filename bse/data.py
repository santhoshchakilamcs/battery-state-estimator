"""Discharge-cycle data: NASA PCoE Li-ion aging set (B0005/6/7/18) or a physics-based stand-in.

Both sources produce the same `Cycle` objects, and nothing downstream knows which one it got.
The estimator never sees simulator internals: SOC ground truth is defined exactly as it is for
the NASA data, by coulomb counting against the capacity measured on that discharge.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

NASA_CELLS = ["B0005", "B0006", "B0007", "B0018"]


@dataclass
class Cycle:
    index: int
    t: np.ndarray        # s, starts at 0
    i: np.ndarray        # A, + = discharge
    v: np.ndarray        # V terminal
    temp: np.ndarray     # C, surface
    amb: float           # C
    capacity: float      # Ah moved on this cycle (discharge: the ground-truth capacity)
    kind: str = "discharge"
    seq: int = -1        # position in the cell's original test sequence (for pairing charge/discharge)

    @property
    def soc0(self):
        # discharges start full; charges start from the previous discharge's cutoff (SOC 0)
        return 1.0 if self.kind == "discharge" else 0.0

    @property
    def ah(self):
        dt = np.diff(self.t, prepend=self.t[0])
        return np.cumsum(np.concatenate([[0.0], self.i[:-1] * dt[1:]])) / 3600.0

    @property
    def soc_ref(self):
        return self.soc0 - self.ah / self.capacity

    @property
    def dt(self):
        return np.diff(self.t, append=self.t[-1])


# ----------------------------------------------------------------------------------- NASA
def load_nasa(cell: str, root: Path, kind: str = "discharge") -> list[Cycle]:
    from scipy.io import loadmat

    path = next(Path(root).rglob(f"{cell}.mat"), None)
    if path is None:
        raise FileNotFoundError(f"{cell}.mat not found under {root}")
    m = loadmat(path, squeeze_me=True, struct_as_record=False)[cell]
    out = []
    prev = None   # previous non-impedance cycle type
    for pos, c in enumerate(m.cycle):
        typ = str(c.type).strip()
        follows_discharge = prev == "discharge"
        if typ != "impedance":
            prev = typ
        if typ != kind:
            continue
        if kind == "charge" and not follows_discharge:
            continue   # SOC reference assumes the charge starts at the previous discharge's cutoff
        d = c.data
        t = np.asarray(d.Time, float)
        i = -np.asarray(d.Current_measured, float)
        sgn = 1.0 if kind == "discharge" else -1.0
        v = np.asarray(d.Voltage_measured, float)
        temp = np.asarray(d.Temperature_measured, float)
        # keep the loaded part: from the first sample up to the last sample still under load
        on = np.where(sgn * i > (0.5 if kind == "discharge" else 0.02))[0]
        if len(on) < 20:
            continue
        end = on[-1] + 1
        t, i, v, temp = t[:end] - t[0], i[:end], v[:end], temp[:end]
        fin = np.isfinite(t) & np.isfinite(i) & np.isfinite(v) & np.isfinite(temp)
        if kind == "charge":
            fin &= i < 0.1   # NASA charge records open with a one-sample discharge-sign current spike
        t, i, v, temp = t[fin], i[fin], v[fin], temp[fin]
        keep = np.concatenate([[True], np.diff(t) > 0])
        t, i, v, temp = t[keep], i[keep], v[keep], temp[keep]
        cyc = Cycle(len(out), t, i, v, temp, float(c.ambient_temperature), 1.0, kind, pos)
        cyc.capacity = abs(float(cyc.ah[-1] + i[-1] * cyc.dt[-2] / 3600.0))
        if cyc.capacity < 0.5:
            continue
        out.append(cyc)
    return out


# ------------------------------------------------------------------------------ synthetic
@dataclass
class TrueCell:
    """Higher-fidelity stand-in plant: 2-RC, Arrhenius resistance, aging, regeneration, sensor noise.

    Deliberately richer than the identified 1-RC model so the estimator faces real model mismatch.
    """
    q0: float = 1.95
    r0: float = 0.075
    r1: float = 0.018
    tau1: float = 25.0
    r2: float = 0.030
    tau2: float = 450.0
    ea_k: float = 2600.0       # Arrhenius activation / R, K
    c_th: float = 42.0
    r_th: float = 16.0
    fade_lin: float = 1.4e-3   # per cycle
    fade_quad: float = 3.0e-6
    r_growth: float = 3.5e-3   # per cycle
    ocv_shift: float = 0.0
    cutoff: float = 2.7
    seed: int = 0

    def ocv(self, s, n):
        s = min(max(s, 0.0), 1.0)
        sag = 0.04 * n / 168.0  # plateau sag with aging
        return (3.42 + self.ocv_shift + 0.62 * s - 0.45 * s * s + 0.55 * s ** 3 + 0.07 * math.log(s + 0.004)
                - 0.01 * math.log(1.004 - s) - sag * s * (1 - s))


def synth_cycles(tc: TrueCell, n_cycles: int, amb=24.0, current=2.0, dt=10.0,
                 i_chg=1.5, v_max=4.2, i_end=0.02) -> tuple[list[Cycle], list[Cycle]]:
    """NASA-like protocol: CC discharge to cutoff, rest, CC-CV charge (1.5 A to 4.2 V, CV to 20 mA)."""
    rng = np.random.default_rng(tc.seed)
    regen_at = set(rng.choice(np.arange(15, n_cycles), size=max(1, n_cycles // 30), replace=False).tolist())
    regen = 0.0
    dis, chg = [], []

    def run(n, q, g, soc, temp, mode):
        v1 = v2 = 0.0                                   # fully relaxed after rest
        i_bias = rng.normal(0, 0.004)
        rows, t, i = [], 0.0, 0.0
        while True:
            tk = temp + 273.15
            arr = math.exp(tc.ea_k * (1 / tk - 1 / 298.15))
            r0, r1, r2 = tc.r0 * g * arr, tc.r1 * g * arr, tc.r2 * g
            e = tc.ocv(soc, n) - v1 - v2
            if mode == "discharge":
                i = 0.0 if t < dt else current
            else:
                i = 0.0 if t < dt else -min(i_chg, (v_max - e) / r0)   # CC then CV
            v = e - r0 * i
            rows.append((t, i + i_bias + rng.normal(0, 0.003), v + rng.normal(0, 0.004), temp + rng.normal(0, 0.15)))
            if t > dt and ((mode == "discharge" and (v < tc.cutoff or soc < -0.05))
                           or (mode == "charge" and (-i < i_end or soc > 1.05))):
                break
            a1, a2 = math.exp(-dt / tc.tau1), math.exp(-dt / tc.tau2)
            heat = i * i * r0 + v1 * v1 / r1 + v2 * v2 / r2
            ss = amb + heat * tc.r_th
            temp = ss + (temp - ss) * math.exp(-dt / (tc.r_th * tc.c_th))
            v1 = a1 * v1 + r1 * (1 - a1) * i
            v2 = a2 * v2 + r2 * (1 - a2) * i
            soc -= i * dt / (3600 * q)
            t += dt
        a = np.array(rows)
        cyc = Cycle(n, a[:, 0], a[:, 1], a[:, 2], a[:, 3], amb, 1.0, mode, 2 * n + (mode == "charge"))
        cyc.capacity = abs(float(cyc.ah[-1]))
        return cyc, soc

    soc_full = 1.0
    for n in range(n_cycles):
        if n in regen_at:
            regen = 0.025
        regen *= 0.75
        q = tc.q0 * (1 - tc.fade_lin * n - tc.fade_quad * n * n + regen)
        g = 1 + tc.r_growth * n
        d, soc_end = run(n, q, g, soc_full, amb + rng.normal(0, 0.3), "discharge")
        c, soc_full = run(n, q, g, soc_end, amb + rng.normal(0, 0.3), "charge")
        soc_full = min(soc_full, 1.0)
        dis.append(d)
        chg.append(c)
    return dis, chg


SYNTH_CELLS = {
    # four cells with NASA-like spread: different capacity, fade rate, resistance, OCV offset, cutoff
    "S0005": (TrueCell(q0=1.86, seed=5, cutoff=2.7), 168),
    "S0006": (TrueCell(q0=2.03, r0=0.085, fade_lin=2.0e-3, fade_quad=4e-6, ocv_shift=0.02, seed=6, cutoff=2.5), 168),
    "S0007": (TrueCell(q0=1.89, r0=0.07, fade_lin=1.0e-3, r_growth=2.5e-3, ocv_shift=-0.015, seed=7, cutoff=2.2), 168),
    "S0018": (TrueCell(q0=1.86, r0=0.08, fade_lin=1.7e-3, r_th=18.0, seed=18, cutoff=2.5), 132),
}


def next_charge(dis: Cycle, charges: list[Cycle]) -> Cycle | None:
    """The first charge recorded after this discharge in the original test sequence."""
    after = [c for c in charges if c.seq > dis.seq]
    return min(after, key=lambda c: c.seq) if after else None


def load_cells(source: str, nasa_dir: Path | None = None):
    """Returns (discharges, charges): two dicts cell -> list[Cycle]."""
    if source == "nasa":
        return ({c: load_nasa(c, nasa_dir, "discharge") for c in NASA_CELLS},
                {c: load_nasa(c, nasa_dir, "charge") for c in NASA_CELLS})
    dis, chg = {}, {}
    for name, (tc, n) in SYNTH_CELLS.items():
        dis[name], chg[name] = synth_cycles(tc, n)
    return dis, chg
