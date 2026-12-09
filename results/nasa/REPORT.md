# Results (nasa data)

## 1. System identification

Source cell B0005, first 10 charge + discharge cycles.

| metric | value |
|---|---|
| fit_voltage_rmse_mV | 25.42 |
| holdout_early_voltage_rmse_mV | 58.39 |
| holdout_midlife_voltage_rmse_mV | 79.58 |
| holdout_early_voltage_rmse_5to95soc_mV | 14.22 |
| holdout_midlife_voltage_rmse_5to95soc_mV | 53.12 |
| fit_temperature_rmse_C | 1.56 |
| holdout_early_temperature_rmse_C | 2.20 |
| holdout_midlife_temperature_rmse_C | 2.96 |

Identified: R0 103.2 mΩ, R1 32.2 mΩ, τ1 2 s, C_th 34.0 J/K, R_th 14.5 K/W, Q 1.854 Ah, hysteresis M0 16.6 mV

## 2-3. State estimation and online adaptation (whole life of the source cell)

| configuration | SOC RMSE % | by life third (%) | max SOC err % | capacity MAPE % | adapt ms/cycle |
|---|---|---|---|---|---|
| frozen_model_frozen_capacity | 9.26 | 1.77 / 8.24 / 13.65 | 26.1 | 19.45 | - |
| frozen_model_ekf_capacity | 3.47 | 1.26 / 2.93 / 5.09 | 11.7 | 4.65 | - |
| adapted_model_ekf_capacity | 1.79 | 1.78 / 1.82 / 1.77 | 6.7 | 4.40 | 98.9 |
| coulomb counting, nominal capacity | 10.44 | | | | |

Wrong initial SOC (0.6 when actually full), 20 cycles right after identification: EKF RMSE 0.62% (0.54% after 10 min; 20/20 cycles get within 2%, after a median 0.0 min) vs coulomb counting 40.00%.

## 4. Transfer to new cells, SOC RMSE % on cycles 3+ of each target

Budgets: k3 = 3 labelled charge+discharge cycles, k1 = 1, partial = first half of one discharge only (no charge, labelled against the source capacity).

| target | zero_shot | zero_shot+online | few_shot_map_k3 | few_shot_map_k3+online | scratch_k3 | scratch_k3+online | few_shot_map_k1 | few_shot_map_k1+online | scratch_k1 | scratch_k1+online | few_shot_map_partial | few_shot_map_partial+online | scratch_partial | scratch_partial+online |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0006 | 6.89 | 1.93 | 4.65 | 1.02 | 4.55 | 1.00 | 4.29 | 0.96 | 4.17 | 0.93 | 7.51 | 1.97 | 2.46 | 11.60 |
| B0007 | 4.10 | 3.84 | 2.46 | 1.81 | 2.41 | 1.75 | 2.30 | 1.74 | 2.25 | 1.66 | 4.07 | 1.77 | 7.94 | 14.76 |
| B0018 | 4.06 | 2.08 | 3.47 | 2.02 | 3.37 | 1.93 | 3.34 | 2.04 | 3.24 | 1.95 | 3.22 | 1.74 | 13.50 | 20.57 |

Voltage RMSE (mV) on the 10 cycles after the shots:

| target | zero_shot | zero_shot+online | few_shot_map_k3 | few_shot_map_k3+online | scratch_k3 | scratch_k3+online | few_shot_map_k1 | few_shot_map_k1+online | scratch_k1 | scratch_k1+online | few_shot_map_partial | few_shot_map_partial+online | scratch_partial | scratch_partial+online |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B0006 | 74.2 | 74.2 | 61.6 | 61.6 | 61.4 | 61.4 | 59.4 | 59.4 | 59.1 | 59.1 | 79.2 | 79.2 | 144.1 | 144.1 |
| B0007 | 116.3 | 116.3 | 98.2 | 98.2 | 98.0 | 98.0 | 97.4 | 97.4 | 97.1 | 97.1 | 116.5 | 116.5 | 252.5 | 252.5 |
| B0018 | 64.0 | 64.0 | 61.9 | 61.9 | 61.5 | 61.5 | 63.2 | 63.2 | 62.7 | 62.7 | 59.4 | 59.4 | 500.6 | 500.6 |

## 5. Charging 10→80% under a 40 °C limit

Fixed-current baseline tuned at 25 °C on the nominal plant: fastest violation-free rate = 1.6C. Plant has +20% R0, +15% R1, +15% R_th vs the controller's model.

| scenario | policy | time (min) | max T (°C) | time over limit (s) | °C·s over | max V |
|---|---|---|---|---|---|---|
| 25C_nominal | cccv_1.6C_tuned | 44.0 | 40.0 | 0 | 0 | 4.221 |
| 25C_nominal | cccv_1C | 49.8 | 33.9 | 0 | 0 | 4.190 |
| 25C_nominal | mpc | 45.7 | 38.5 | 0 | 0 | 4.217 |
| 25C_nominal | mpc_adapted_model | 42.8 | 38.7 | 0 | 0 | 4.208 |
| 15C_cold | cccv_1.6C_tuned | 44.0 | 30.0 | 0 | 0 | 4.221 |
| 15C_cold | cccv_1C | 49.8 | 23.9 | 0 | 0 | 4.190 |
| 15C_cold | mpc | 45.3 | 29.4 | 0 | 0 | 4.217 |
| 15C_cold | mpc_adapted_model | 42.5 | 29.5 | 0 | 0 | 4.209 |
| 35C_hot | cccv_1.6C_tuned | 44.0 | 50.0 | 2110 | 12208 | 4.221 |
| 35C_hot | cccv_1C | 49.8 | 43.9 | 2190 | 5516 | 4.190 |
| 35C_hot | mpc | 67.3 | 38.7 | 0 | 0 | 4.195 |
| 35C_hot | mpc_adapted_model | 66.7 | 38.7 | 0 | 0 | 4.204 |
| 25C_aged_cell | cccv_1.6C_tuned | 65.3 | 35.5 | 0 | 0 | 4.385 |
| 25C_aged_cell | cccv_1C | 64.8 | 35.1 | 0 | 0 | 4.204 |
| 25C_aged_cell | mpc | 65.0 | 35.5 | 0 | 0 | 4.251 |
| 25C_aged_cell | mpc_adapted_model | 52.5 | 35.5 | 0 | 0 | 4.204 |

## 6. Per-step cost (Python 3, single core, this machine)

| | p50 µs | p99 µs | peak alloc KiB | persistent floats |
|---|---|---|---|---|
| EKF step | 1.9 | 2.3 | 1.34 | 26 |
| MPC step | 278 | 288 | 21.7 | 79 |

CPU duty cycle at a 10 s sample period (p99 EKF + MPC): 0.0029%.
