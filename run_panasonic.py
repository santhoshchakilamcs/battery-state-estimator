"""SOC estimation on real automotive drive cycles, -20 to 25 C (Panasonic 18650PF).

    python fetch_panasonic.py && python run_panasonic.py

Protocol
  characterise   OCV from the 25 C C/20 test; fast impedance R0/R1/tau1 per (SOC, temperature)
                 from HPPC pulses.
  calibrate      per temperature, on Cycle_4: fast-R gain, slow diffusion branch R2/tau2, hysteresis
                 M0. EKF noise is tuned on these cycles too. Cycle_4 is the only mixed cycle whose
                 starting rest voltage confirms a full charge at every temperature (see FULL_V).
  evaluate       the other 8 drive cycles at each temperature, never seen in characterisation,
                 calibration or tuning. Reported over all of them, and over the subset that
                 verifiably starts full: the SOC reference assumes a full start, and several cold
                 cycles start 40-130 mV below a full cell's rest voltage (charging was only done at
                 12 C or warmer), so their reference is uncertain by a few percent.
Scenarios: known start (full), unknown start (filter told 70% when full), a biased current sensor
(+1% gain, +50 mA offset), and an unknown start mid-drive on the flat part of the OCV curve (true
60%, filter told 90%). Each is compared with coulomb counting under the same conditions.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from bse.cell import CellParams
from bse.ekf import JointEKF
from bse.panasonic import (TEMPS, ParamTable, ScheduledEKF, c20_ocv, calibrate, drive_cycles, hppc_table)
from bse.sysid import identify

ROOT = Path("data/panasonic")
OUT = Path("results/panasonic")
CALIB = ("Cycle_4",)
FULL_V = 4.16          # V: starting rest voltage that confirms a full charge (a full cell rests at 4.17-4.19 V)
SCENARIOS = {
    "known_start": dict(soc0=1.0, p_soc=1e-6, gain=1.0, offset=0.0),
    "unknown_start": dict(soc0=0.7, p_soc=0.3 ** 2, gain=1.0, offset=0.0),
    "sensor_bias": dict(soc0=1.0, p_soc=1e-6, gain=1.01, offset=0.05),
    # starts mid-drive where true SOC is 60%, on the flat part of the OCV curve, and the filter is told 90%;
    # the RC states are also unknown there (the filter starts them at zero)
    "unknown_start_mid": dict(start_soc=0.6, guess_offset=0.3, p_soc=0.3 ** 2, gain=1.0, offset=0.0),
}
SIG_V_GRID = (0.05, 0.1, 0.2, 0.3, 0.5)
# adaptive trust: (sig_v when confident, sig_v when SOC std >= 5%)
ADAPTIVE_GRID = tuple((hi, lo) for hi in (0.2, 0.3, 0.5, 0.8) for lo in (0.01, 0.02, 0.05, 0.1))
# start-up trust window: (sig_v after the window, sig_v at start, window seconds)
WINDOW_GRID = tuple((hi, lo, w) for hi in (0.3, 0.5, 0.8) for lo in (0.05, 0.1, 0.2) for w in (600, 1800, 3600))

C1, C2, C3, GRAY, INK, INK2 = "#257de0", "#f47230", "#00b894", "#8c8c8c", "#191919", "#666666"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": "#cccccc", "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.grid": True, "grid.color": "#eeeeee", "axes.spines.top": False,
                     "axes.spines.right": False, "axes.axisbelow": True, "legend.frameon": False,
                     "lines.linewidth": 2})


# --------------------------------------------------------------------------------------- setup
def build_models():
    k, q, m0, ocv_info = c20_ocv(ROOT)
    base = CellParams(k=k, capacity=q, m0=m0)
    hppc, info = [], {}
    for T in TEMPS:
        temp, rows, inf = hppc_table(ROOT, T, q)
        hppc.append((temp, rows))
        info[T] = inf
    table = ParamTable.from_hppc(hppc, base)
    cycles = {T: dict(drive_cycles(ROOT, T, q)) for T in TEMPS}
    calib, calib_info = [], {}
    order = sorted(TEMPS, key=lambda T: info[T]["temp_C"])               # table temps are ascending
    for T in order:
        c, rmse = calibrate(table, [cycles[T][n] for n in CALIB])
        calib.append(c)
        calib_info[T] = {"fast_R_gain": c[0], "r2_mohm": 1e3 * c[1], "tau2_s": c[2], "m0_mV": 1e3 * c[3],
                         "calib_voltage_rmse_mV": rmse}
    table.calib = np.array(calib)
    # ablation: NASA-style joint identification (OCV + impedance + hysteresis from operating data, 25 C)
    ds = [replace(cycles["25degC"][n], t=cycles["25degC"][n].t[::10], i=cycles["25degC"][n].i[::10],
                  v=cycles["25degC"][n].v[::10], temp=cycles["25degC"][n].temp[::10]) for n in CALIB]
    joint, joint_info = identify(ds)
    joint.capacity = q
    return dict(table=table, joint=joint, cycles=cycles, q=q,
                info={"ocv": ocv_info, "hysteresis_m0_from_c20_mV": 1e3 * m0, "hppc": info,
                      "calibration": calib_info, "joint_fit_ablation": {**joint_info, "params": joint.to_dict()}})


# ----------------------------------------------------------------------------------- estimation
def make_ekf(kind, models, temp0, sc, sig_v):
    if kind == "joint_fit_ocv":
        return JointEKF(models["joint"], soc0=sc["soc0"], p_soc=sc["p_soc"], sig_v=sig_v, sig_q=0.0, p_q=0.0)
    if isinstance(sig_v, tuple) and len(sig_v) == 3:
        return ScheduledEKF(models["table"], temp0, soc0=sc["soc0"], p_soc=sc["p_soc"], sig_v=sig_v[0],
                            sig_v_lo=sig_v[1], trust_window_s=sig_v[2])
    if isinstance(sig_v, tuple):
        return ScheduledEKF(models["table"], temp0, soc0=sc["soc0"], p_soc=sc["p_soc"], sig_v=sig_v[0],
                            sig_v_lo=sig_v[1])
    return ScheduledEKF(models["table"], temp0, soc0=sc["soc0"], p_soc=sc["p_soc"], sig_v=sig_v)


def prepare(cyc, sc):
    """(cycle seen by the estimator, its reference SOC, initial guess). Mid-drive starts slice the cycle."""
    if "start_soc" not in sc:
        return cyc, cyc.soc_ref, sc["soc0"]
    j = int(np.argmax(cyc.soc_ref <= sc["start_soc"]))
    ref = cyc.soc_ref[j:]
    sl = replace(cyc, t=cyc.t[j:] - cyc.t[j], i=cyc.i[j:], v=cyc.v[j:], temp=cyc.temp[j:])
    return sl, ref, float(min(ref[0] + sc["guess_offset"], 1.0))


def run(kind, models, cyc, sc, sig_v):
    """Returns (estimated SOC array, mean step time in microseconds)."""
    cyc, _, soc0 = prepare(cyc, sc)
    sc = {**sc, "soc0": soc0}
    i_meas = (cyc.i * sc["gain"] + sc["offset"]).tolist()
    v, dt = cyc.v.tolist(), cyc.dt.tolist()
    temp = cyc.temp.tolist() if kind != "no_temp_schedule" else [25.8] * len(v)
    ekf = make_ekf(kind, models, temp[0], sc, sig_v)
    out = [0.0] * len(v)
    t0 = time.perf_counter()
    for n in range(len(v)):
        out[n] = ekf.step(v[n], i_meas[n], temp[n], dt[n] if dt[n] > 0 else 0.1)
    return np.array(out), 1e6 * (time.perf_counter() - t0) / len(v)


def coulomb(cyc, sc, q):
    cyc, _, soc0 = prepare(cyc, sc)
    i = cyc.i * sc["gain"] + sc["offset"]
    return soc0 - np.concatenate([[0.0], np.cumsum(i[:-1] * np.diff(cyc.t))]) / 3600.0 / q


def score(est, cyc, sc):
    cyc, ref, _ = prepare(cyc, sc)
    e = est - ref
    late = cyc.t > 600
    bad = np.flatnonzero(np.abs(e) >= 0.05)
    settle = 0.0 if len(bad) == 0 else (None if bad[-1] == len(e) - 1 else float(cyc.t[bad[-1] + 1]) / 60)
    return {"rmse": float(np.sqrt(np.mean(e ** 2))), "max_abs": float(np.max(np.abs(e))),
            "rmse_after_10min": float(np.sqrt(np.mean(e[late] ** 2))), "final_abs": float(abs(e[-1])),
            "minutes_to_stay_within_5pct": settle}


def _job(args):
    models, kind, T, name, scn, sig_v = args
    cyc = models["cycles"][T][name]
    if kind == "coulomb_counting":
        return args[1:], score(coulomb(cyc, SCENARIOS[scn], models["q"]), cyc, SCENARIOS[scn]), 0.0
    est, us = run(kind, models, cyc, SCENARIOS[scn], sig_v)
    return args[1:], score(est, cyc, SCENARIOS[scn]), us


def pool_map(jobs):
    with ProcessPoolExecutor() as ex:
        return list(ex.map(_job, jobs, chunksize=1))


# -------------------------------------------------------------------------------------------- main
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    models = build_models()
    print(json.dumps(models["info"], indent=1, default=float))

    # tune sig_v per estimator on the calibration cycles only (all temperatures, all scenarios)
    kinds = ["temp_scheduled_startup_trust", "temp_scheduled_variance_trust", "temp_scheduled",
             "no_temp_schedule", "joint_fit_ocv"]
    grid = {k: SIG_V_GRID for k in kinds}
    grid["temp_scheduled_variance_trust"] = ADAPTIVE_GRID
    grid["temp_scheduled_startup_trust"] = WINDOW_GRID
    tune_jobs = [(models, k, T, n, s, sv) for k in kinds for T in TEMPS for n in CALIB for s in SCENARIOS
                 for sv in grid[k]]
    tuned = {}
    res = pool_map(tune_jobs)
    for k in kinds:
        tuned[k] = min(grid[k], key=lambda sv: np.mean([r["rmse"] for (kk, T, n, s, v), r, _ in res
                                                            if kk == k and v == sv]))
    print("tuned sig_v:", tuned)

    held = {T: [n for n in models["cycles"][T] if n not in CALIB] for T in TEMPS}
    jobs = [(models, k, T, n, s, tuned.get(k, 0.0)) for k in kinds + ["coulomb_counting"] for T in TEMPS
            for n in held[T] for s in SCENARIOS]
    res = pool_map(jobs)
    table = {}
    us_all = []
    for (k, T, n, s, _), r, us in res:
        full = bool(models["cycles"][T][n].v[0] >= FULL_V)
        table.setdefault(s, {}).setdefault(k, {}).setdefault(T, []).append({"cycle": n, "full_start": full, **r})
        if us:
            us_all.append((k, us))
    def agg(rows):
        return {"soc_rmse_pct": 100 * float(np.mean([x["rmse"] for x in rows])),
                "soc_rmse_after_10min_pct": 100 * float(np.mean([x["rmse_after_10min"] for x in rows])),
                "max_abs_err_pct": 100 * float(max(x["max_abs"] for x in rows)),
                "final_abs_err_pct": 100 * float(np.mean([x["final_abs"] for x in rows])), "n_cycles": len(rows),
                "cycles_settled_within_5pct": f"{sum(x['minutes_to_stay_within_5pct'] is not None for x in rows)}/{len(rows)}",
                "median_minutes_to_settle": (float(np.median([x["minutes_to_stay_within_5pct"] for x in rows
                                                              if x["minutes_to_stay_within_5pct"] is not None]))
                                             if any(x["minutes_to_stay_within_5pct"] is not None for x in rows) else None)}

    summary = {s: {k: {T: agg(rows) for T, rows in byT.items()} for k, byT in byK.items()} for s, byK in table.items()}
    summary_full = {s: {k: {T: agg([x for x in rows if x["full_start"]]) for T, rows in byT.items()}
                        for k, byT in byK.items()} for s, byK in table.items()}
    step_us = {k: float(np.mean([u for kk, u in us_all if kk == k])) for k in kinds}
    R = {"protocol": {"calibration_cycles": CALIB, "held_out": held, "scenarios": SCENARIOS},
         "characterisation": models["info"], "tuned_sig_v": tuned, "summary": summary,
         "summary_full_start_only": summary_full,
         "start_voltage": {T: {n: float(c.v[0]) for n, c in models["cycles"][T].items()} for T in TEMPS},
         "per_cycle": table, "ekf_step_us_mean_incl_python_loop": step_us, "runtime_s": time.time() - t_all}
    (OUT / "metrics.json").write_text(json.dumps(R, indent=1, default=float))
    figures(models, summary, tuned)
    report(R)
    (OUT / "REPORT.md").write_text((OUT / "REPORT.md").read_text() + "\n" + report_full(R))
    print(f"done in {R['runtime_s']:.0f}s -> {OUT}")


# ----------------------------------------------------------------------------------------- output
LABEL = {"temp_scheduled_startup_trust": "EKF, temperature-scheduled, start-up trust window",
         "temp_scheduled_variance_trust": "EKF, temperature-scheduled, variance-scheduled trust",
         "temp_scheduled": "EKF, temperature-scheduled (proposed)", "no_temp_schedule": "EKF, 25 °C model only",
         "joint_fit_ocv": "EKF, OCV fit from drive data (NASA-style)", "coulomb_counting": "Coulomb counting"}
COLOR = {"temp_scheduled_startup_trust": "#9b6ad6", "temp_scheduled_variance_trust": "#c9a227", "temp_scheduled": C1, "no_temp_schedule": C2, "joint_fit_ocv": C3, "coulomb_counting": GRAY}


def figures(models, summary, tuned):
    fig, axes = plt.subplots(1, 4, figsize=(17, 4), sharey=False)
    temps_c = [25, 10, 0, -10, -20]
    for ax, (scn, title) in zip(axes, [("known_start", "Known start"), ("unknown_start", "Start guessed 70% (truly 100%)"),
                                       ("sensor_bias", "Current sensor +1% gain, +50 mA"),
                                       ("unknown_start_mid", "Mid-drive start: told 90%, truly 60%")]):
        for k in ["coulomb_counting", "joint_fit_ocv", "no_temp_schedule", "temp_scheduled"]:
            ax.plot(temps_c, [summary[scn][k][T]["soc_rmse_pct"] for T in TEMPS], marker="o", markersize=5,
                    color=COLOR[k], label=LABEL[k])
        ax.set_title(title, loc="left", color=INK)
        ax.set_xlabel("ambient temperature (°C)")
        ax.invert_xaxis()
    axes[0].set_ylabel("SOC RMSE, held-out drive cycles (%)")
    axes[3].legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "soc_rmse_vs_temperature.png", dpi=150)
    plt.close(fig)

    # one held-out trace in the cold, unknown start
    T, name = "-10degC", "LA92"
    cyc = models["cycles"][T][name]
    sc = SCENARIOS["unknown_start"]
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(cyc.t / 60, 100 * cyc.soc_ref, color=INK, lw=1.2, label="reference (coulomb count from full)")
    ax.plot(cyc.t / 60, 100 * coulomb(cyc, sc, models["q"]), color=GRAY, label="coulomb counting from 70%")
    for k in ["joint_fit_ocv", "temp_scheduled"]:
        est, _ = run(k, models, cyc, sc, tuned[k])
        ax.plot(cyc.t / 60, 100 * est, color=COLOR[k], label=LABEL[k])
    ax.set_xlabel("minutes")
    ax.set_ylabel("SOC (%)")
    ax.set_title(f"Held-out LA92 drive cycle at −10 °C, filter started at 70% (truly 100%)", loc="left", color=INK)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "trace_cold_unknown_start.png", dpi=150)
    plt.close(fig)


def report(R):
    s, ch = R["summary"], R["characterisation"]
    L = ["# Results (Panasonic 18650PF drive cycles)", "",
         f"Held-out cycles per temperature: {', '.join(f'{T}: {len(v)}' for T, v in R['protocol']['held_out'].items())}. "
         f"Calibration cycles: {', '.join(R['protocol']['calibration_cycles'])}. Tuned voltage noise: {R['tuned_sig_v']}.", "",
         "## Characterisation", "",
         f"C/20 capacity {ch['ocv']['c20_capacity_Ah']:.3f} Ah; OCV fit {ch['ocv']['ocv_fit_rmse_mV']:.1f} mV; "
         f"C/20 hysteresis (half gap) {ch['ocv']['c20_half_gap_mV']:.0f} mV.", "",
         "| temperature | HPPC R0 mΩ (20-90% SOC) | R1 mΩ | τ1 s | pulse fit mV | fast-R gain | R2 mΩ | τ2 s | M0 mV | calib fit mV |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for T in TEMPS:
        h, c = ch["hppc"][T], ch["calibration"][T]
        L.append(f"| {T} | {h['r0_mohm_20to90soc']:.1f} | {h['r1_mohm_20to90soc']:.1f} | {h['tau1_s_20to90soc']:.2f} | "
                 f"{h['pulse_fit_rmse_mV']:.0f} | {c['fast_R_gain']:.2f} | {c['r2_mohm']:.0f} | {c['tau2_s']:.0f} | "
                 f"{c['m0_mV']:.1f} | {c['calib_voltage_rmse_mV']:.0f} |")
    for scn in s:
        L += ["", f"## SOC RMSE % on held-out cycles: {scn}", "",
              "| estimator | " + " | ".join(TEMPS) + " | mean |", "|---" * (len(TEMPS) + 2) + "|"]
        for k, byT in s[scn].items():
            vals = [byT[T]["soc_rmse_pct"] for T in TEMPS]
            L.append(f"| {k} | " + " | ".join(f"{x:.2f}" for x in vals) + f" | {np.mean(vals):.2f} |")
        L += ["", "Max absolute error %:", "", "| estimator | " + " | ".join(TEMPS) + " |", "|---" * (len(TEMPS) + 1) + "|"]
        for k, byT in s[scn].items():
            L.append(f"| {k} | " + " | ".join(f"{byT[T]['max_abs_err_pct']:.1f}" for T in TEMPS) + " |")
        L += ["", "Cycles that get and stay within 5% (median minutes to get there):", "",
              "| estimator | " + " | ".join(TEMPS) + " |", "|---" * (len(TEMPS) + 1) + "|"]
        for k, byT in s[scn].items():
            L.append(f"| {k} | " + " | ".join(
                f"{byT[T]['cycles_settled_within_5pct']}" + (f" ({byT[T]['median_minutes_to_settle']:.0f} min)"
                                                             if byT[T]['median_minutes_to_settle'] is not None else "")
                for T in TEMPS) + " |")
    L += ["", f"Mean EKF step time including the Python loop (µs): "
          + ", ".join(f"{k} {v:.1f}" for k, v in R["ekf_step_us_mean_incl_python_loop"].items()), ""]
    (OUT / "REPORT.md").write_text("\n".join(L))


def report_full(R):
    s = R["summary_full_start_only"]
    L = ["## Held-out cycles that verifiably start full (start voltage >= %.2f V)" % FULL_V, ""]
    for scn in s:
        n = {T: s[scn]["temp_scheduled"][T]["n_cycles"] for T in TEMPS}
        L += [f"### {scn} (cycles per temperature: {n})", "",
              "| estimator | " + " | ".join(TEMPS) + " | mean |", "|---" * (len(TEMPS) + 2) + "|"]
        for k, byT in s[scn].items():
            vals = [byT[T]["soc_rmse_pct"] for T in TEMPS]
            L.append(f"| {k} | " + " | ".join(f"{x:.2f}" for x in vals) + f" | {np.mean(vals):.2f} |")
        L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    main()
