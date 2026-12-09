# Results (Panasonic 18650PF drive cycles)

Held-out cycles per temperature: 25degC: 9, 10degC: 8, 0degC: 8, -10degC: 8, -20degC: 8. Calibration cycles: Cycle_4. Tuned voltage noise: {'temp_scheduled_startup_trust': (0.3, 0.2, 1800), 'temp_scheduled_variance_trust': (0.2, 0.01), 'temp_scheduled': 0.2, 'no_temp_schedule': 0.5, 'joint_fit_ocv': 0.5}.

## Characterisation

C/20 capacity 2.995 Ah; OCV fit 9.6 mV; C/20 hysteresis (half gap) 55 mV.

| temperature | HPPC R0 mΩ (20-90% SOC) | R1 mΩ | τ1 s | pulse fit mV | fast-R gain | R2 mΩ | τ2 s | M0 mV | calib fit mV |
|---|---|---|---|---|---|---|---|---|---|
| 25degC | 29.5 | 10.1 | 5.51 | 25 | 0.99 | 116 | 2008 | 1.6 | 58 |
| 10degC | 42.5 | 12.1 | 4.35 | 41 | 0.98 | 123 | 1091 | 5.4 | 35 |
| 0degC | 59.8 | 14.9 | 2.57 | 61 | 1.05 | 107 | 465 | 43.7 | 46 |
| -10degC | 79.4 | 48.9 | 1.48 | 100 | 1.04 | 122 | 340 | 85.7 | 67 |
| -20degC | 100.3 | 123.2 | 0.70 | 108 | 0.96 | 137 | 339 | 145.0 | 93 |

## SOC RMSE % on held-out cycles: known_start

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 0.48 | 0.94 | 1.66 | 1.64 | 2.53 | 1.45 |
| temp_scheduled_variance_trust | 0.56 | 1.10 | 2.01 | 2.10 | 3.30 | 1.82 |
| temp_scheduled | 0.55 | 1.09 | 2.00 | 2.08 | 3.26 | 1.79 |
| no_temp_schedule | 0.34 | 0.96 | 1.97 | 3.07 | 4.22 | 2.11 |
| joint_fit_ocv | 0.22 | 1.31 | 3.62 | 5.49 | 6.77 | 3.48 |
| coulomb_counting | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |

Max absolute error %:

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 2.2 | 3.6 | 13.3 | 5.1 | 8.1 |
| temp_scheduled_variance_trust | 2.4 | 3.9 | 13.7 | 5.9 | 8.9 |
| temp_scheduled | 2.4 | 3.9 | 13.7 | 5.9 | 8.9 |
| no_temp_schedule | 1.9 | 4.8 | 13.0 | 9.6 | 13.4 |
| joint_fit_ocv | 1.8 | 5.6 | 12.5 | 13.1 | 18.9 |
| coulomb_counting | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |

Cycles that get and stay within 5% (median minutes to get there):

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 8/8 (0 min) | 6/8 (0 min) |
| temp_scheduled_variance_trust | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 7/8 (0 min) | 5/8 (0 min) |
| temp_scheduled | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 7/8 (0 min) | 5/8 (0 min) |
| no_temp_schedule | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 5/8 (0 min) | 4/8 (0 min) |
| joint_fit_ocv | 9/9 (0 min) | 8/8 (0 min) | 2/8 (0 min) | 0/8 | 1/8 (0 min) |
| coulomb_counting | 9/9 (0 min) | 8/8 (0 min) | 8/8 (0 min) | 8/8 (0 min) | 8/8 (0 min) |

## SOC RMSE % on held-out cycles: unknown_start

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 2.92 | 3.85 | 4.63 | 6.26 | 9.16 | 5.36 |
| temp_scheduled_variance_trust | 2.45 | 3.08 | 4.05 | 4.73 | 7.01 | 4.26 |
| temp_scheduled | 2.93 | 3.88 | 4.67 | 6.15 | 9.03 | 5.33 |
| no_temp_schedule | 2.98 | 6.70 | 14.17 | 25.50 | 40.15 | 17.90 |
| joint_fit_ocv | 0.60 | 4.16 | 12.22 | 23.09 | 38.50 | 15.71 |
| coulomb_counting | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 |

Max absolute error %:

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 12.3 | 11.7 | 13.6 | 19.5 | 25.4 |
| temp_scheduled_variance_trust | 8.7 | 9.6 | 13.7 | 16.4 | 22.6 |
| temp_scheduled | 12.3 | 11.7 | 13.7 | 19.5 | 25.4 |
| no_temp_schedule | 23.3 | 23.1 | 28.7 | 47.4 | 78.5 |
| joint_fit_ocv | 20.9 | 20.7 | 26.8 | 45.9 | 70.9 |
| coulomb_counting | 30.0 | 30.0 | 30.0 | 30.0 | 30.0 |

Cycles that get and stay within 5% (median minutes to get there):

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 8/9 (13 min) | 7/8 (83 min) | 6/8 (58 min) | 6/8 (40 min) | 2/8 (90 min) |
| temp_scheduled_variance_trust | 8/9 (10 min) | 7/8 (84 min) | 5/8 (97 min) | 5/8 (0 min) | 4/8 (6 min) |
| temp_scheduled | 8/9 (12 min) | 7/8 (84 min) | 5/8 (86 min) | 5/8 (36 min) | 2/8 (89 min) |
| no_temp_schedule | 8/9 (14 min) | 5/8 (99 min) | 0/8 | 0/8 | 0/8 |
| joint_fit_ocv | 9/9 (0 min) | 5/8 (15 min) | 0/8 | 0/8 | 0/8 |
| coulomb_counting | 0/9 | 0/8 | 0/8 | 0/8 | 0/8 |

## SOC RMSE % on held-out cycles: sensor_bias

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 2.45 | 2.78 | 2.66 | 2.77 | 3.12 | 2.76 |
| temp_scheduled_variance_trust | 2.30 | 2.58 | 2.53 | 2.56 | 3.09 | 2.61 |
| temp_scheduled | 2.30 | 2.59 | 2.54 | 2.56 | 3.09 | 2.62 |
| no_temp_schedule | 2.71 | 3.88 | 4.53 | 6.11 | 7.25 | 4.90 |
| joint_fit_ocv | 2.27 | 3.81 | 5.76 | 8.29 | 10.40 | 6.11 |
| coulomb_counting | 3.51 | 3.99 | 3.28 | 3.61 | 3.31 | 3.54 |

Max absolute error %:

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 6.1 | 6.5 | 13.3 | 5.6 | 7.0 |
| temp_scheduled_variance_trust | 5.8 | 6.1 | 13.6 | 5.5 | 7.0 |
| temp_scheduled | 5.8 | 6.2 | 13.6 | 5.5 | 7.0 |
| no_temp_schedule | 6.6 | 9.1 | 13.7 | 15.3 | 19.6 |
| joint_fit_ocv | 4.1 | 9.0 | 13.0 | 18.0 | 25.2 |
| coulomb_counting | 11.3 | 12.3 | 7.9 | 9.1 | 8.0 |

Cycles that get and stay within 5% (median minutes to get there):

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 8/8 (0 min) | 5/8 (0 min) |
| temp_scheduled_variance_trust | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 8/8 (0 min) | 6/8 (0 min) |
| temp_scheduled | 9/9 (0 min) | 8/8 (0 min) | 6/8 (0 min) | 8/8 (0 min) | 6/8 (0 min) |
| no_temp_schedule | 9/9 (0 min) | 3/8 (0 min) | 3/8 (0 min) | 1/8 (0 min) | 1/8 (0 min) |
| joint_fit_ocv | 9/9 (0 min) | 2/8 (196 min) | 0/8 | 0/8 | 0/8 |
| coulomb_counting | 3/9 (0 min) | 2/8 (0 min) | 5/8 (0 min) | 4/8 (0 min) | 4/8 (0 min) |

## SOC RMSE % on held-out cycles: unknown_start_mid

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 4.76 | 5.69 | 6.83 | 7.32 | 11.22 | 7.16 |
| temp_scheduled_variance_trust | 4.73 | 5.42 | 6.52 | 7.17 | 14.95 | 7.76 |
| temp_scheduled | 4.74 | 5.54 | 6.68 | 7.19 | 11.12 | 7.05 |
| no_temp_schedule | 5.12 | 9.62 | 17.92 | 29.24 | 43.01 | 20.98 |
| joint_fit_ocv | 0.78 | 5.27 | 14.58 | 27.88 | 40.00 | 17.70 |
| coulomb_counting | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 |

Max absolute error %:

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 13.6 | 20.7 | 21.7 | 27.6 | 40.9 |
| temp_scheduled_variance_trust | 16.4 | 20.7 | 23.8 | 32.2 | 60.0 |
| temp_scheduled | 13.6 | 20.7 | 21.7 | 27.6 | 40.9 |
| no_temp_schedule | 20.5 | 24.3 | 34.6 | 52.3 | 60.0 |
| joint_fit_ocv | 21.2 | 19.5 | 27.6 | 54.3 | 56.7 |
| coulomb_counting | 30.0 | 30.0 | 30.0 | 30.0 | 30.0 |

Cycles that get and stay within 5% (median minutes to get there):

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC |
|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 8/9 (31 min) | 8/8 (21 min) | 6/8 (17 min) | 4/8 (9 min) | 3/8 (6 min) |
| temp_scheduled_variance_trust | 7/9 (23 min) | 7/8 (17 min) | 6/8 (13 min) | 5/8 (9 min) | 2/8 (8 min) |
| temp_scheduled | 7/9 (25 min) | 7/8 (21 min) | 6/8 (15 min) | 5/8 (9 min) | 2/8 (8 min) |
| no_temp_schedule | 9/9 (31 min) | 3/8 (52 min) | 0/8 | 0/8 | 0/8 |
| joint_fit_ocv | 9/9 (0 min) | 4/8 (2 min) | 0/8 | 0/8 | 0/8 |
| coulomb_counting | 0/9 | 0/8 | 0/8 | 0/8 | 0/8 |

Mean EKF step time including the Python loop (µs): temp_scheduled_startup_trust 2.7, temp_scheduled_variance_trust 2.8, temp_scheduled 2.6, no_temp_schedule 2.6, joint_fit_ocv 1.9

## Held-out cycles that verifiably start full (start voltage >= 4.16 V)

### known_start (cycles per temperature: {'25degC': 8, '10degC': 5, '0degC': 5, '-10degC': 5, '-20degC': 5})

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 0.51 | 1.29 | 1.22 | 2.03 | 3.06 | 1.62 |
| temp_scheduled_variance_trust | 0.59 | 1.48 | 1.55 | 2.54 | 3.88 | 2.01 |
| temp_scheduled | 0.59 | 1.47 | 1.53 | 2.52 | 3.83 | 1.99 |
| no_temp_schedule | 0.37 | 1.27 | 1.77 | 4.18 | 5.80 | 2.68 |
| joint_fit_ocv | 0.23 | 1.44 | 3.41 | 6.54 | 7.79 | 3.88 |
| coulomb_counting | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |

### unknown_start (cycles per temperature: {'25degC': 8, '10degC': 5, '0degC': 5, '-10degC': 5, '-20degC': 5})

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 2.97 | 4.39 | 4.73 | 6.42 | 8.99 | 5.50 |
| temp_scheduled_variance_trust | 2.66 | 4.43 | 4.67 | 6.18 | 8.75 | 5.34 |
| temp_scheduled | 2.99 | 4.49 | 4.75 | 6.38 | 8.96 | 5.51 |
| no_temp_schedule | 2.95 | 6.98 | 14.71 | 26.20 | 40.37 | 18.24 |
| joint_fit_ocv | 0.55 | 4.18 | 12.39 | 23.01 | 37.31 | 15.49 |
| coulomb_counting | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 |

### sensor_bias (cycles per temperature: {'25degC': 8, '10degC': 5, '0degC': 5, '-10degC': 5, '-20degC': 5})

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 2.45 | 3.18 | 2.50 | 3.51 | 3.93 | 3.11 |
| temp_scheduled_variance_trust | 2.30 | 2.97 | 2.22 | 3.28 | 3.85 | 2.92 |
| temp_scheduled | 2.31 | 2.98 | 2.23 | 3.28 | 3.85 | 2.93 |
| no_temp_schedule | 2.72 | 4.50 | 4.73 | 8.00 | 9.71 | 5.93 |
| joint_fit_ocv | 2.25 | 4.12 | 5.95 | 10.03 | 12.73 | 7.02 |
| coulomb_counting | 3.52 | 4.63 | 3.69 | 4.59 | 4.27 | 4.14 |

### unknown_start_mid (cycles per temperature: {'25degC': 8, '10degC': 5, '0degC': 5, '-10degC': 5, '-20degC': 5})

| estimator | 25degC | 10degC | 0degC | -10degC | -20degC | mean |
|---|---|---|---|---|---|---|
| temp_scheduled_startup_trust | 4.82 | 5.87 | 6.67 | 8.18 | 12.78 | 7.66 |
| temp_scheduled_variance_trust | 4.83 | 5.59 | 6.21 | 7.95 | 17.78 | 8.47 |
| temp_scheduled | 4.82 | 5.71 | 6.45 | 8.04 | 12.59 | 7.52 |
| no_temp_schedule | 5.15 | 9.73 | 18.27 | 29.45 | 42.89 | 21.10 |
| joint_fit_ocv | 0.82 | 5.23 | 14.90 | 27.89 | 39.48 | 17.66 |
| coulomb_counting | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 | 30.00 |
