"""Joint Extended Kalman Filter for state of charge and state of health.

State x = [soc, v1, q] with q = Q_nom / Q (inverse normalised capacity, SOH = 1 / q).
  soc_k+1 = soc_k - i dt q / (3600 Q_nom)        (q enters linearly: capacity is observable from
  v1_k+1  = a v1_k + R1 (1 - a) i                 how fast voltage moves per amp-hour)
  q_k+1   = q_k + w                               (slow random walk = aging)
  y_k     = OCV(soc_k) - v1_k - R0(T_k) i_k - M0 tanh(i_k / I_H)

Hot path is plain-float Python (no numpy, no allocation): the whole filter is 3 states + a symmetric
3x3 covariance = 9 floats, plus the model's 12 parameters.
"""
from __future__ import annotations

import math

from .cell import T_REF, CellParams, docv_scalar, hyst_scalar, ocv_scalar


class JointEKF:
    def __init__(self, p: CellParams, soc0=1.0, q0=1.0, p_soc=1e-6, p_q=0.02 ** 2,
                 sig_v=0.03, sig_soc=2e-5, sig_v1=1e-3, sig_q=3e-3):
        self.set_params(p)
        self.qn = p.capacity
        self.x = [soc0, 0.0, q0]
        self.P = [[p_soc, 0.0, 0.0], [0.0, 1e-4, 0.0], [0.0, 0.0, p_q]]
        self.R = sig_v ** 2
        self.Qd = (sig_soc ** 2, sig_v1 ** 2, sig_q ** 2)

    def set_params(self, p: CellParams):
        """Swap in adapted model parameters without touching the state (used by online adaptation)."""
        self.k = [float(x) for x in p.k]
        self.r0, self.r1, self.tau1, self.alpha, self.m0 = p.r0, p.r1, p.tau1, p.alpha_t, p.m0

    def reset_full(self, p_soc=1e-6):
        """Charger reported full (CV tail reached): SOC is known, capacity belief is kept."""
        self.x[0], self.x[1] = 1.0, 0.0
        P = self.P
        P[0][0], P[0][1], P[1][0], P[1][1] = p_soc, 0.0, 0.0, 1e-4
        P[0][2] = P[2][0] = P[1][2] = P[2][1] = 0.0

    def reset_unknown(self, soc_guess, p_soc=0.1):
        self.reset_full()
        self.x[0] = soc_guess
        self.P[0][0] = p_soc

    @property
    def soh(self):
        return 1.0 / self.x[2]

    @property
    def capacity(self):
        return self.qn / self.x[2]

    def update(self, v, i, temp):
        soc, v1, q = self.x
        r0 = self.r0 * math.exp(-self.alpha * (temp - T_REF))
        h0 = docv_scalar(self.k, soc)
        y = v - (ocv_scalar(self.k, soc) - v1 - r0 * i - hyst_scalar(self.m0, i))
        P = self.P
        # H = [h0, -1, 0]
        ph0 = P[0][0] * h0 - P[0][1]
        ph1 = P[1][0] * h0 - P[1][1]
        ph2 = P[2][0] * h0 - P[2][1]
        s = h0 * ph0 - ph1 + self.R
        k0, k1, k2 = ph0 / s, ph1 / s, ph2 / s
        # project SOC onto its physical range: beyond [0, 1] the OCV curve is clipped flat while its
        # slope is not, and an overshooting first update would otherwise leave the filter stuck there
        soc_n = soc + k0 * y
        soc_n = 0.0 if soc_n < 0.0 else (1.0 if soc_n > 1.0 else soc_n)
        self.x = [soc_n, v1 + k1 * y, q + k2 * y]
        # Joseph-free symmetric form: P <- P - K S K^T
        for a, ka in enumerate((k0, k1, k2)):
            for b, kb in enumerate((k0, k1, k2)):
                P[a][b] -= ka * kb * s
        return y

    def predict(self, i, dt):
        soc, v1, q = self.x
        a = math.exp(-dt / self.tau1)
        c = -i * dt / (3600.0 * self.qn)
        self.x = [soc + c * q, a * v1 + self.r1 * (1 - a) * i, q]
        P = self.P
        # F = [[1, 0, c], [0, a, 0], [0, 0, 1]]
        p00, p01, p02 = P[0]
        p11, p12, p22 = P[1][1], P[1][2], P[2][2]
        n00 = p00 + 2 * c * p02 + c * c * p22 + self.Qd[0] * dt
        n01 = a * (p01 + c * p12)
        n02 = p02 + c * p22
        n11 = a * a * p11 + self.Qd[1] * dt
        n12 = a * p12
        n22 = p22 + self.Qd[2] * abs(i) * dt / 3600.0   # aging accrues with charge throughput
        self.P = [[n00, n01, n02], [n01, n11, n12], [n02, n12, n22]]

    def step(self, v, i, temp, dt):
        self.update(v, i, temp)
        out = self.x[0]
        self.predict(i, dt)
        return out


def run_cycle(ekf: JointEKF, cyc):
    """Filter one discharge. Returns per-sample SOC estimates (taken after the measurement update)."""
    soc = [0.0] * len(cyc.t)
    t, i, v, temp, dt = cyc.t, cyc.i, cyc.v, cyc.temp, cyc.dt
    for n in range(len(t)):
        soc[n] = ekf.step(float(v[n]), float(i[n]), float(temp[n]), float(dt[n]))
    return soc


def coulomb_count(cyc, capacity, soc0=1.0):
    return soc0 - cyc.ah / capacity


class TwoRCEKF:
    """EKF for SOC with a fast and a slow RC branch (capacity known): x = [soc, v1, v2].

        soc_k+1 = soc_k - i dt / (3600 Q)
        v1_k+1  = a1 v1_k + R1 (1 - a1) i          fast: charge transfer, seconds
        v2_k+1  = a2 v2_k + R2 (1 - a2) i          slow: diffusion, tens of minutes
        y_k     = OCV(soc_k) - v1_k - v2_k - R0 i_k - M0 tanh(i_k / I_H)

    Used for the Panasonic drive cycles, where 0.1 s sampling resolves both time scales. Plain floats,
    symmetric 3x3 covariance. Subclasses may change r0, r1, tau1, r2, tau2, m0 between steps.

    Uncertainty-scheduled voltage trust (sig_v_lo set): the voltage noise moves from sig_v (filter is
    confident: model error should not leak into SOC) down to sig_v_lo (filter is unsure: correct fast)
    as the SOC standard deviation grows from 0 to soc_std_ref. A confident filter keeps trusting the
    coulomb count; a lost one leans on voltage until its SOC variance has collapsed.

    Start-up trust window (sig_v_lo and trust_window_s set): instead of SOC variance, the schedule runs
    on time since the filter started, sig_v_lo at start ramping linearly to sig_v over trust_window_s.
    A battery controller knows when it has just woken up with an uncertain SOC, and with 0.1 s samples
    and correlated model error the SOC variance collapses within seconds, far too early to be a guide.
    """

    def __init__(self, p: CellParams, r2: float, tau2: float, soc0=1.0, p_soc=1e-6,
                 sig_v=0.05, sig_soc=2e-5, sig_v1=1e-3, sig_v2=1e-4, sig_v_lo=None, soc_std_ref=0.05,
                 trust_window_s=None):
        self.k = [float(x) for x in p.k]
        self.r0, self.r1, self.tau1, self.m0 = p.r0, p.r1, p.tau1, p.m0
        self.r2, self.tau2 = r2, tau2
        self.qn = p.capacity
        self.x = [soc0, 0.0, 0.0]
        self.P = [[p_soc, 0.0, 0.0], [0.0, 1e-4, 0.0], [0.0, 0.0, 1e-4]]
        self.R = sig_v ** 2
        self.sig_hi, self.sig_lo, self.soc_std_ref = sig_v, sig_v_lo, soc_std_ref
        self.window, self.t = trust_window_s, 0.0
        self.Qd = (sig_soc ** 2, sig_v1 ** 2, sig_v2 ** 2)

    def update(self, v, i, temp):
        soc, v1, v2 = self.x
        h0 = docv_scalar(self.k, soc)
        y = v - (ocv_scalar(self.k, soc) - v1 - v2 - self.r0 * i - hyst_scalar(self.m0, i))
        P = self.P
        H = (h0, -1.0, -1.0)
        ph = [P[a][0] * H[0] + P[a][1] * H[1] + P[a][2] * H[2] for a in range(3)]
        R = self.R
        if self.sig_lo is not None:
            if self.window:
                w = 1.0 - self.t / self.window
                w = 0.0 if w < 0.0 else w
            else:
                w = math.sqrt(max(P[0][0], 0.0)) / self.soc_std_ref
                w = 1.0 if w > 1.0 else w
            sig = self.sig_hi + (self.sig_lo - self.sig_hi) * w
            R = sig * sig
        s = H[0] * ph[0] + H[1] * ph[1] + H[2] * ph[2] + R
        K = [x / s for x in ph]
        soc_n = soc + K[0] * y
        soc_n = 0.0 if soc_n < 0.0 else (1.0 if soc_n > 1.0 else soc_n)
        self.x = [soc_n, v1 + K[1] * y, v2 + K[2] * y]
        for a in range(3):
            for b in range(3):
                P[a][b] -= K[a] * K[b] * s
        return y

    def predict(self, i, dt):
        soc, v1, v2 = self.x
        self.t += dt
        a1 = math.exp(-dt / self.tau1)
        a2 = math.exp(-dt / self.tau2)
        self.x = [soc - i * dt / (3600.0 * self.qn), a1 * v1 + self.r1 * (1 - a1) * i,
                  a2 * v2 + self.r2 * (1 - a2) * i]
        P = self.P
        f = (1.0, a1, a2)
        q = self.Qd
        self.P = [[f[a] * f[b] * P[a][b] + (q[a] * dt if a == b else 0.0) for b in range(3)] for a in range(3)]

    def step(self, v, i, temp, dt):
        self.update(v, i, temp)
        out = self.x[0]
        self.predict(i, dt)
        return out
