# Results (synthetic data)

## 1. System identification

Source cell S0005, first 10 charge + discharge cycles.

| metric | value |
|---|---|
| fit_voltage_rmse_mV | 16.86 |
| holdout_early_voltage_rmse_mV | 20.01 |
| holdout_midlife_voltage_rmse_mV | 65.36 |
| holdout_early_voltage_rmse_5to95soc_mV | 11.48 |
| holdout_midlife_voltage_rmse_5to95soc_mV | 62.72 |
| fit_temperature_rmse_C | 0.17 |
| holdout_early_temperature_rmse_C | 0.20 |
| holdout_midlife_temperature_rmse_C | 1.38 |

Identified: R0 94.0 mΩ, R1 24.3 mΩ, τ1 310 s, C_th 45.3 J/K, R_th 16.0 K/W, Q 1.941 Ah, hysteresis M0 0.0 mV

## 2-3. State estimation and online adaptation (whole life of the source cell)

| configuration | SOC RMSE % | by life third (%) | max SOC err % | capacity MAPE % | adapt ms/cycle |
|---|---|---|---|---|---|
| frozen_model_frozen_capacity | 9.18 | 2.28 / 7.44 / 13.87 | 30.3 | 17.22 | - |
| frozen_model_ekf_capacity | 0.70 | 0.35 / 0.41 / 1.08 | 4.0 | 0.72 | - |
| adapted_model_ekf_capacity | 0.61 | 0.52 / 0.59 / 0.71 | 1.7 | 0.95 | 14.4 |
| coulomb counting, nominal capacity | 9.51 | | | | |

Wrong initial SOC (0.6 when actually full), 20 cycles right after identification: EKF RMSE 0.85% (0.89% after 10 min; 20/20 cycles get within 2%, after a median 0.0 min) vs coulomb counting 40.00%.

## 4. Transfer to new cells, SOC RMSE % on cycles 3+ of each target

Budgets: k3 = 3 labelled charge+discharge cycles, k1 = 1, partial = first half of one discharge only (no charge, labelled against the source capacity).

| target | zero_shot | zero_shot+online | few_shot_map_k3 | few_shot_map_k3+online | scratch_k3 | scratch_k3+online | few_shot_map_k1 | few_shot_map_k1+online | scratch_k1 | scratch_k1+online | few_shot_map_partial | few_shot_map_partial+online | scratch_partial | scratch_partial+online |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S0006 | 0.46 | 1.04 | 0.44 | 0.74 | 0.45 | 0.73 | 0.46 | 0.68 | 0.48 | 0.67 | 3.75 | 0.49 | 1.11 | 2.91 |
| S0007 | 0.49 | 0.34 | 0.47 | 0.30 | 1.10 | 0.37 | 0.40 | 0.28 | 1.02 | 0.35 | 0.75 | 1.79 | 5.52 | 11.22 |
| S0018 | 0.49 | 0.61 | 0.49 | 0.61 | 0.48 | 0.61 | 0.47 | 0.60 | 0.43 | 0.61 | 1.55 | 0.97 | 14.22 | 14.80 |

Voltage RMSE (mV) on the 10 cycles after the shots:

| target | zero_shot | zero_shot+online | few_shot_map_k3 | few_shot_map_k3+online | scratch_k3 | scratch_k3+online | few_shot_map_k1 | few_shot_map_k1+online | scratch_k1 | scratch_k1+online | few_shot_map_partial | few_shot_map_partial+online | scratch_partial | scratch_partial+online |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| S0006 | 19.0 | 19.0 | 19.8 | 19.8 | 19.8 | 19.8 | 21.6 | 21.6 | 21.6 | 21.6 | 39.9 | 39.9 | 171.2 | 171.2 |
| S0007 | 20.1 | 20.1 | 21.8 | 21.8 | 20.6 | 20.6 | 22.1 | 22.1 | 20.7 | 20.7 | 25.8 | 25.8 | 335.1 | 335.1 |
| S0018 | 21.3 | 21.3 | 19.4 | 19.4 | 19.4 | 19.4 | 20.0 | 20.0 | 20.1 | 20.1 | 21.3 | 21.3 | 1783.3 | 1783.3 |

## 5. Charging 10→80% under a 40 °C limit

Fixed-current baseline tuned at 25 °C on the nominal plant: fastest violation-free rate = 1.4C. Plant has +20% R0, +15% R1, +15% R_th vs the controller's model.

| scenario | policy | time (min) | max T (°C) | time over limit (s) | °C·s over | max V |
|---|---|---|---|---|---|---|
| 25C_nominal | cccv_1.4C_tuned | 30.3 | 39.9 | 0 | 0 | 4.201 |
| 25C_nominal | cccv_1C | 42.3 | 33.7 | 0 | 0 | 4.149 |
| 25C_nominal | mpc | 30.8 | 38.9 | 0 | 0 | 4.202 |
| 25C_nominal | mpc_adapted_model | 30.8 | 38.9 | 0 | 0 | 4.202 |
| 15C_cold | cccv_1.4C_tuned | 30.5 | 31.2 | 0 | 0 | 4.202 |
| 15C_cold | cccv_1C | 42.3 | 24.5 | 0 | 0 | 4.173 |
| 15C_cold | mpc | 25.0 | 38.9 | 0 | 0 | 4.206 |
| 15C_cold | mpc_adapted_model | 24.2 | 39.0 | 0 | 0 | 4.204 |
| 35C_hot | cccv_1.4C_tuned | 30.2 | 48.7 | 1460 | 8247 | 4.197 |
| 35C_hot | cccv_1C | 42.3 | 42.9 | 1740 | 3418 | 4.128 |
| 35C_hot | mpc | 61.3 | 38.7 | 0 | 0 | 4.051 |
| 35C_hot | mpc_adapted_model | 61.8 | 38.7 | 0 | 0 | 4.044 |
| 25C_aged_cell | cccv_1.4C_tuned | 27.7 | 43.9 | 870 | 2282 | 4.217 |
| 25C_aged_cell | cccv_1C | 36.2 | 37.0 | 0 | 0 | 4.217 |
| 25C_aged_cell | mpc | 32.7 | 39.0 | 0 | 0 | 4.224 |
| 25C_aged_cell | mpc_adapted_model | 32.3 | 38.8 | 0 | 0 | 4.203 |

## 6. Per-step cost (Python 3, single core, this machine)

| | p50 µs | p99 µs | peak alloc KiB | persistent floats |
|---|---|---|---|---|
| EKF step | 2.0 | 2.4 | 1.38 | 26 |
| MPC step | 280 | 292 | 22.4 | 79 |

CPU duty cycle at a 10 s sample period (p99 EKF + MPC): 0.0029%.
