"""Run every experiment, write results/metrics.json, figures, and results/REPORT.md.

    python run_all.py                         # synthetic stand-in data (no download)
    python run_all.py --data nasa --nasa-dir data/nasa
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from bse.adapt import adapt_to_plant, summarise, track_cell, transfer
from bse.bench import benchmark
from bse.data import load_cells
from bse.ekf import JointEKF, coulomb_count, run_cycle
from bse.mpc import CCCV, ChargeSpec, MPCCharger, perturbed_plant, run_charge
from bse.sysid import identify, temperature_rmse, voltage_rmse

# validated default categorical palette, fixed order; gray for baselines
C1, C2, C3, GRAY = "#257de0", "#f47230", "#00b894", "#8c8c8c"
INK, INK2 = "#191919", "#666666"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": "#cccccc", "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.grid": True, "grid.color": "#eeeeee", "axes.spines.top": False,
                     "axes.spines.right": False, "axes.axisbelow": True, "legend.frameon": False, "lines.linewidth": 2})

N_ID = 10      # cycles used for identification on the source cell
K_SHOT = 3     # transfer targets are always evaluated on cycles K_SHOT.. so every budget is comparable
BUDGETS = ("k3", "k1", "partial")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", choices=["synthetic", "nasa"], default="synthetic")
    ap.add_argument("--nasa-dir", type=Path, default=Path("data/nasa"))
    ap.add_argument("--out", type=Path, default=Path("results"))
    args = ap.parse_args()
    out = args.out / args.data
    out.mkdir(parents=True, exist_ok=True)
    R = {"data": args.data}
    t_all = time.time()

    D, C = load_cells(args.data, args.nasa_dir)
    names = list(D)
    src_name, targets = names[0], names[1:]
    src = D[src_name]
    R["cells"] = {n: {"discharges": len(D[n]), "charges": len(C[n]), "capacity_first_Ah": D[n][0].capacity,
                      "capacity_last_Ah": D[n][-1].capacity} for n in names}
    print("cells:", json.dumps(R["cells"], indent=1))

    # ---------------------------------------------------------------- 1. system identification
    p, info = identify(src[:N_ID] + C[src_name][:N_ID])
    mid = src[len(src) // 2: len(src) // 2 + 10]
    info["holdout_early_voltage_rmse_mV"] = 1e3 * voltage_rmse(p, src[N_ID:N_ID + 10])
    info["holdout_midlife_voltage_rmse_mV"] = 1e3 * voltage_rmse(p, mid)
    info["holdout_early_voltage_rmse_5to95soc_mV"] = 1e3 * voltage_rmse(p, src[N_ID:N_ID + 10], interior=True)
    info["holdout_midlife_voltage_rmse_5to95soc_mV"] = 1e3 * voltage_rmse(p, mid, interior=True)
    info["holdout_early_temperature_rmse_C"] = temperature_rmse(p, src[N_ID:N_ID + 10])
    info["holdout_midlife_temperature_rmse_C"] = temperature_rmse(p, mid)
    R["sysid"] = {**info, "params": p.to_dict(), "source_cell": src_name, "id_cycles": N_ID}
    print("sysid:", json.dumps(R["sysid"], indent=1))

    # ---------------------------------------------------------------- 2-3. estimation + adaptation
    configs = {
        "frozen_model_frozen_capacity": (False, False),
        "frozen_model_ekf_capacity": (False, True),
        "adapted_model_ekf_capacity": (True, True),
    }
    runs = {}
    for name, (ad, tc) in configs.items():
        rows, ms = track_cell(src, p, ad, tc, charges=C[src_name])
        runs[name] = rows
        R.setdefault("estimation", {})[name] = {**summarise(rows),
                                                "adapt_ms_per_cycle": float(np.mean(ms)) if ms else None}
    # baselines: coulomb counting with nominal capacity (true start), and EKF/CC from a wrong start
    cc = [np.sqrt(np.mean((coulomb_count(c, p.capacity) - c.soc_ref) ** 2)) for c in src]
    R["estimation"]["coulomb_counting_nominal_capacity"] = {"soc_rmse_pct": 100 * float(np.sqrt(np.mean(np.square(cc))))}
    # wrong start, on cycles where the identified model is still valid (isolates the initial-SOC effect)
    late = src[N_ID:N_ID + 20]
    ekf = JointEKF(p, sig_q=0.0, p_q=0.0)
    ekf.x[2] = p.capacity / np.mean([c.capacity for c in late])
    errs_ekf, errs_cc = [], []
    for c in late:
        ekf.reset_unknown(0.6, p_soc=0.2 ** 2)
        s = np.array(run_cycle(ekf, c))
        errs_ekf.append(np.abs(s - c.soc_ref))
        errs_cc.append(np.abs(coulomb_count(c, c.capacity, 0.6) - c.soc_ref))
    conv = [float(c.t[np.argmax(e < 0.02)]) / 60 if np.any(e < 0.02) else None for c, e in zip(late, errs_ekf)]
    R["estimation"]["wrong_start_soc0_0.6_cycles_after_id"] = {
        "ekf_soc_rmse_pct": 100 * float(np.sqrt(np.mean(np.concatenate(errs_ekf) ** 2))),
        "ekf_soc_rmse_after_10min_pct": 100 * float(np.sqrt(np.mean(np.concatenate(
            [e[c.t > 600] for c, e in zip(late, errs_ekf)]) ** 2))),
        "coulomb_counting_soc_rmse_pct": 100 * float(np.sqrt(np.mean(np.concatenate(errs_cc) ** 2))),
        "ekf_minutes_to_within_2pct_median": (float(np.median([x for x in conv if x is not None]))
                                              if any(x is not None for x in conv) else None),
        "cycles_reaching_2pct": f"{sum(x is not None for x in conv)}/{len(conv)}",
    }
    print("estimation:", json.dumps(R["estimation"], indent=1))

    # ---------------------------------------------------------------- 4. transfer across cells
    R["transfer"] = {}
    for tname in targets:
        T = D[tname]
        models = {"zero_shot": p}
        for b in BUDGETS:
            models.update(transfer(p, T, C[tname], b))
        res = {}
        for mname, q in models.items():
            for ad in (False, True):
                rows, _ = track_cell(T[K_SHOT:], q, ad, True, charges=C[tname])
                s = summarise(rows)
                res[f"{mname}{'+online' if ad else ''}"] = {
                    "soc_rmse_pct": s["soc_rmse_pct"], "capacity_mape_pct": s["capacity_mape_pct"],
                    "voltage_rmse_mV_next10": 1e3 * voltage_rmse(q, T[K_SHOT:K_SHOT + 10])}
        R["transfer"][tname] = res
    print("transfer:", json.dumps(R["transfer"], indent=1))

    # ---------------------------------------------------------------- 5. thermally constrained charging
    spec0 = ChargeSpec()
    nominal_plant = perturbed_plant(p)
    # fixed-current baseline tuned the way a fixed charger is: fastest rate with no violation at 25 C, fresh
    sweep = []
    for cr in np.round(np.arange(0.5, 3.0001, 0.05), 2):
        r, _ = run_charge(nominal_plant, p, CCCV(p, spec0, cr), spec0)
        sweep.append({"c_rate": float(cr), **r})
    safe = [s for s in sweep if s["time_over_limit_s"] == 0 and s["reached_target"]]
    tuned = max(s["c_rate"] for s in safe)
    scenarios = {
        "25C_nominal": (25.0, nominal_plant),
        "15C_cold": (15.0, nominal_plant),
        "35C_hot": (35.0, nominal_plant),
        "25C_aged_cell": (25.0, replace(nominal_plant, r0=nominal_plant.r0 * 1.5, r1=nominal_plant.r1 * 1.4,
                                        capacity=nominal_plant.capacity * 0.85)),
    }
    R["charging"] = {"spec": spec0.__dict__, "cccv_tuned_c_rate": tuned, "cccv_sweep_25C": sweep, "scenarios": {}}
    logs = {}
    for sname, (amb, plant) in scenarios.items():
        spec = replace(spec0, t_amb=amb)
        r_c, log_c = run_charge(plant, p, CCCV(p, spec, tuned), spec)
        r_1c, _ = run_charge(plant, p, CCCV(p, spec, 1.0), spec)
        r_m, log_m = run_charge(plant, p, MPCCharger(p, spec, horizon=30, margin=1.0), spec)
        # the same controller after the part-3 adaptation loop has seen one cycle of this plant
        pa = adapt_to_plant(plant, p, amb)
        r_ma, _ = run_charge(plant, pa, MPCCharger(pa, spec, horizon=30, margin=1.0), spec)
        R["charging"]["scenarios"][sname] = {f"cccv_{tuned}C_tuned": r_c, "cccv_1C": r_1c, "mpc": r_m,
                                             "mpc_adapted_model": r_ma}
        R["charging"].setdefault("adapted_models", {})[sname] = {
            "r0_ratio_vs_plant": pa.r0 / plant.r0, "r1_ratio_vs_plant": pa.r1 / plant.r1,
            "capacity_ratio_vs_plant": pa.capacity / plant.capacity}
        logs[sname] = (log_c, log_m)
    print("charging:", json.dumps(R["charging"]["scenarios"], indent=1))

    # ---------------------------------------------------------------- 6. latency and memory
    R["resources"] = benchmark(p, src[0])
    print("resources:", json.dumps(R["resources"], indent=1))
    R["runtime_s"] = time.time() - t_all

    (out / "metrics.json").write_text(json.dumps(R, indent=1, default=float))
    figures(out, src, runs, R, logs, spec0, tuned)
    report(out, R)
    print(f"done in {R['runtime_s']:.0f}s -> {out}")


# ===================================================================================== figures
def figures(out, src, runs, R, logs, spec, tuned):
    # capacity tracking across life
    fig, ax = plt.subplots(figsize=(7.5, 4))
    x = [r["cycle"] for r in runs["adapted_model_ekf_capacity"]]
    ax.plot(x, [r["cap_true"] for r in runs["adapted_model_ekf_capacity"]], color=INK, lw=1.2, label="measured")
    for (name, col, lab) in [("frozen_model_ekf_capacity", C2, "EKF, frozen model"),
                             ("adapted_model_ekf_capacity", C1, "EKF + online adaptation")]:
        ax.plot(x, [r["cap_est"] for r in runs[name]], color=col, label=lab)
    ax.set_xlabel("discharge cycle")
    ax.set_ylabel("capacity (Ah)")
    ax.set_title(f"Capacity (state of health) tracking, {R['sysid']['source_cell']}", loc="left", color=INK)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "capacity_tracking.png", dpi=150)
    plt.close(fig)

    # SOC error over life
    fig, ax = plt.subplots(figsize=(7.5, 4))
    for (name, col, lab) in [("frozen_model_frozen_capacity", GRAY, "frozen model + nominal capacity"),
                             ("frozen_model_ekf_capacity", C2, "frozen model + EKF capacity"),
                             ("adapted_model_ekf_capacity", C1, "online adaptation + EKF capacity")]:
        ax.plot(x, [100 * r["soc_rmse"] for r in runs[name]], color=col, label=lab)
    ax.set_xlabel("discharge cycle")
    ax.set_ylabel("SOC RMSE per cycle (%)")
    ax.set_yscale("log")
    ax.set_title("SOC estimation error as the cell ages", loc="left", color=INK)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "soc_error_vs_age.png", dpi=150)
    plt.close(fig)

    # charging trajectories, hot scenario + nominal, small multiples (one y-scale each)
    fig, axes = plt.subplots(2, 2, figsize=(10, 6), sharex="col")
    for col, sname in enumerate(["25C_nominal", "35C_hot"]):
        log_c, log_m = logs[sname]
        for row, key, lab in [(0, "T", "temperature (°C)"), (1, "u", "charge current (A)")]:
            a = axes[row, col]
            a.plot(np.array(log_c["t"]) / 60, log_c[key], color=C2, label=f"CC-CV {tuned}C (tuned at 25 °C)")
            a.plot(np.array(log_m["t"]) / 60, log_m[key], color=C1, label="MPC")
            if key == "T":
                a.axhline(spec.t_max, color=INK2, lw=1, ls="--")
                a.annotate("limit", xy=(1.0, spec.t_max), xycoords=("axes fraction", "data"), xytext=(-4, 3),
                           textcoords="offset points", ha="right", color=INK2, fontsize=8)
                a.set_title(sname.replace("_", " "), loc="left", color=INK)
            a.set_ylabel(lab)
        axes[1, col].set_xlabel("minutes")
    axes[0, 0].legend(loc="lower right")
    fig.tight_layout()
    fig.savefig(out / "charging_trajectories.png", dpi=150)
    plt.close(fig)

    # time vs violation per scenario
    sc = R["charging"]["scenarios"]
    fig, ax = plt.subplots(figsize=(7.5, 4))
    labels = list(sc)
    xs = np.arange(len(labels))
    keys = [(f"cccv_{tuned}C_tuned", C2, f"CC-CV {tuned}C"), ("cccv_1C", GRAY, "CC-CV 1C"), ("mpc", C1, "MPC"),
            ("mpc_adapted_model", C3, "MPC, adapted model")]
    w = 0.2
    for j, (k, col, lab) in enumerate(keys):
        tvals = [sc[s][k]["charge_time_min"] for s in labels]
        bars = ax.bar(xs + (j - 1.5) * w, tvals, w - 0.02, color=col, label=lab)
        for b, s in zip(bars, labels):
            v = sc[s][k]["time_over_limit_s"]
            if v > 0:
                ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.5, f"{v / 60:.0f} min\nover", ha="center",
                        fontsize=7, color=INK)
    ax.set_xticks(xs, [s.replace("_", " ") for s in labels])
    ax.set_ylabel("time 10→80% SOC (min)")
    ax.set_title("Charge time; annotation = time above the temperature limit", loc="left", color=INK)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "charging_scenarios.png", dpi=150)
    plt.close(fig)


# ====================================================================================== report
def report(out, R):
    e, s, tr, ch, rs = R["estimation"], R["sysid"], R["transfer"], R["charging"], R["resources"]
    L = [f"# Results ({R['data']} data)", ""]
    L += ["## 1. System identification", "",
          f"Source cell {s['source_cell']}, first {s['id_cycles']} charge + discharge cycles.", "",
          "| metric | value |", "|---|---|"]
    for k in ["fit_voltage_rmse_mV", "holdout_early_voltage_rmse_mV", "holdout_midlife_voltage_rmse_mV",
              "holdout_early_voltage_rmse_5to95soc_mV", "holdout_midlife_voltage_rmse_5to95soc_mV",
              "fit_temperature_rmse_C", "holdout_early_temperature_rmse_C", "holdout_midlife_temperature_rmse_C"]:
        L.append(f"| {k} | {s[k]:.2f} |")
    pp = s["params"]
    L += ["", f"Identified: R0 {pp['r0_ohm']*1e3:.1f} mΩ, R1 {pp['r1_ohm']*1e3:.1f} mΩ, τ1 {pp['tau1_s']:.0f} s, "
          f"C_th {pp['C_th_J_per_K']:.1f} J/K, R_th {pp['R_th_K_per_W']:.1f} K/W, Q {pp['capacity_Ah']:.3f} Ah, "
          f"hysteresis M0 {pp['hysteresis_M0_mV']:.1f} mV", ""]
    L += ["## 2-3. State estimation and online adaptation (whole life of the source cell)", "",
          "| configuration | SOC RMSE % | by life third (%) | max SOC err % | capacity MAPE % | adapt ms/cycle |",
          "|---|---|---|---|---|---|"]
    for k in ["frozen_model_frozen_capacity", "frozen_model_ekf_capacity", "adapted_model_ekf_capacity"]:
        r = e[k]
        am = "-" if r["adapt_ms_per_cycle"] is None else f"{r['adapt_ms_per_cycle']:.1f}"
        L.append(f"| {k} | {r['soc_rmse_pct']:.2f} | {' / '.join(f'{x:.2f}' for x in r['soc_rmse_pct_by_life_third'])}"
                 f" | {r['soc_max_abs_err_pct']:.1f} | {r['capacity_mape_pct']:.2f} | "
                 f"{am} |")
    L.append(f"| coulomb counting, nominal capacity | {e['coulomb_counting_nominal_capacity']['soc_rmse_pct']:.2f} | | | | |")
    w = e["wrong_start_soc0_0.6_cycles_after_id"]
    L += ["", f"Wrong initial SOC (0.6 when actually full), 20 cycles right after identification: EKF RMSE {w['ekf_soc_rmse_pct']:.2f}% "
          f"({w['ekf_soc_rmse_after_10min_pct']:.2f}% after 10 min; {w['cycles_reaching_2pct']} cycles get within 2%"
          + (f", after a median {w['ekf_minutes_to_within_2pct_median']:.1f} min"
             if w['ekf_minutes_to_within_2pct_median'] is not None else "")
          + f") vs coulomb counting {w['coulomb_counting_soc_rmse_pct']:.2f}%.", ""]
    L += [f"## 4. Transfer to new cells, SOC RMSE % on cycles {K_SHOT}+ of each target",
          "", "Budgets: k3 = 3 labelled charge+discharge cycles, k1 = 1, partial = first half of one discharge "
          "only (no charge, labelled against the source capacity).", ""]
    cols = list(next(iter(tr.values())))
    L += ["| target | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for t, res in tr.items():
        L.append(f"| {t} | " + " | ".join(f"{res[c]['soc_rmse_pct']:.2f}" for c in cols) + " |")
    L += ["", "Voltage RMSE (mV) on the 10 cycles after the shots:", "",
          "| target | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    for t, res in tr.items():
        L.append(f"| {t} | " + " | ".join(f"{res[c]['voltage_rmse_mV_next10']:.1f}" for c in cols) + " |")
    L += ["", f"## 5. Charging 10→80% under a {ch['spec']['t_max']:.0f} °C limit", "",
          f"Fixed-current baseline tuned at 25 °C on the nominal plant: fastest violation-free rate = "
          f"{ch['cccv_tuned_c_rate']}C. Plant has +20% R0, +15% R1, +15% R_th vs the controller's model.", "",
          "| scenario | policy | time (min) | max T (°C) | time over limit (s) | °C·s over | max V |",
          "|---|---|---|---|---|---|---|"]
    for sname, pol in ch["scenarios"].items():
        for k, r in pol.items():
            L.append(f"| {sname} | {k} | {r['charge_time_min']:.1f} | {r['max_temp_C']:.1f} | "
                     f"{r['time_over_limit_s']:.0f} | {r['violation_degC_s']:.0f} | {r['max_voltage_V']:.3f} |")
    L += ["", "## 6. Per-step cost (Python 3, single core, this machine)", "",
          "| | p50 µs | p99 µs | peak alloc KiB | persistent floats |", "|---|---|---|---|---|",
          f"| EKF step | {rs['ekf_step']['p50_us']:.1f} | {rs['ekf_step']['p99_us']:.1f} | "
          f"{rs['ekf_peak_alloc_KiB']:.2f} | {rs['ekf_persistent_floats']} |",
          f"| MPC step | {rs['mpc_step']['p50_us']:.0f} | {rs['mpc_step']['p99_us']:.0f} | "
          f"{rs['mpc_peak_alloc_KiB']:.1f} | {rs['mpc_persistent_floats']} |", "",
          f"CPU duty cycle at a 10 s sample period (p99 EKF + MPC): {rs['cpu_duty_cycle_pct_at_10s']:.4f}%.", ""]
    (out / "REPORT.md").write_text("\n".join(L))


if __name__ == "__main__":
    main()
