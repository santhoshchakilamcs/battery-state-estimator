# Adaptive battery state estimator and thermal charge controller

A physics-informed estimator and controller for a lithium-ion cell. It estimates the state of charge
(SOC) and state of health (capacity) from streaming voltage, current and temperature. It adapts its
model as the cell ages and across cells, and it runs a model-predictive charge controller that charges
as fast as a temperature limit allows. Per-step latency and memory are measured too. Aging and
transfer are evaluated on NASA's real Li-ion aging cells (B0005, B0006, B0007, B0018). SOC estimation
under realistic conditions is evaluated on real automotive drive cycles from −20 to 25 °C (Panasonic
18650PF). A synthetic plant serves as a controlled check.

```
sensors (V, I, T) ──► Joint EKF [SOC, v_RC, 1/capacity] ──► MPC charge current ──► cell
                              ▲                                   ▲
       per-cycle MAP refit of R0, R1, τ, α, M0 (between cycles)   online heat-gain estimate
```

| Part | What it does | Code |
|---|---|---|
| 1. System identification | Equivalent-circuit model (R0, one RC pair, hysteresis) with a lumped thermal model (I²R and polarisation heating, Newton cooling), fit from charge and discharge data with a robust loss | [bse/cell.py](bse/cell.py), [bse/sysid.py](bse/sysid.py) |
| 2. State estimation | Joint extended Kalman filter for SOC and capacity (SOH). On the drive cycles, a 3-state EKF with fast and slow RC branches, its parameters looked up by (SOC, temperature). The hot path uses plain floats only | [bse/ekf.py](bse/ekf.py), [bse/panasonic.py](bse/panasonic.py) |
| 3. Adaptation | Online: a MAP refit of the impedance parameters after each cycle, with no labels. Transfer: a MAP fit centred on the source cell, from k labelled cycles | [bse/adapt.py](bse/adapt.py) |
| 4. Control | Receding-horizon MPC that maximises charge current subject to predicted temperature and voltage limits, with offset-free heat-gain learning and a slew limit | [bse/mpc.py](bse/mpc.py) |
| Resources | Per-step latency (p50/p99), peak allocation and persistent state size | [bse/bench.py](bse/bench.py) |

## Run

```bash
pip install -r requirements.txt
```

```bash
python fetch_nasa.py && python run_all.py --data nasa
```

```bash
python fetch_panasonic.py && python run_panasonic.py
```

```bash
python run_all.py
```

The first command fetches the four NASA cells (56 MB), checking every file against a pinned hash,
and runs the aging, transfer and charging experiments on them (about 3 minutes). The second fetches
the Panasonic 18650PF drive-cycle data (130 MB, checked against Mendeley's SHA-256 hashes) and runs
SOC estimation from −20 to 25 °C (about 6 minutes). The third runs on synthetic data instead, in
about 35 s, with no download. Each run writes `results/<data>/metrics.json`, `REPORT.md` and
figures.

## Data

**NASA PCoE Li-ion Battery Aging, cells B0005/6/7/18.** These are 2 Ah 18650 cells, cycled at 24 °C
until they lost 30% of capacity. Each cycle is a 2 A constant-current discharge to cutoff (2.7, 2.5,
2.2 and 2.5 V for the four cells) followed by a CC-CV charge (1.5 A to 4.2 V, then constant voltage
down to 20 mA). That gives 168, 168, 168 and 132 discharges, with capacity falling from about 1.86 Ah
to 1.33 Ah on B0005.

NASA no longer hosts these files. The data.nasa.gov entry is empty, the DASHlink host is offline, and
the PCoE S3 archive returns 403. [fetch_nasa.py](fetch_nasa.py) pulls them from a GitHub mirror.
Three unrelated repositories hold byte-identical copies, which is the evidence they are NASA's
originals (MATLAB v5 files, created 1 October 2008). The script checks each file against a pinned
Git hash and aborts on any mismatch.

Loader details, all driven by the real data:
- Each charge is paired with the next charge in the cell's own test sequence. NASA logs
  charge → discharge with occasional double charges, so pairing by index drifts by one cycle.
- Charges that don't start right after a discharge are dropped, because their starting SOC is
  unknown.
- The one-sample 3.4 A discharge spike at the start of every NASA charge record is removed.
- NaN samples are removed (one B0018 charge has them).

**Synthetic plant.** A deliberately richer plant than the model: 2-RC dynamics, Arrhenius
resistance, capacity fade with regeneration bumps, resistance growth, OCV sag with age, and sensor
noise and bias. Four cells with spread similar to NASA's. It is a controlled setting with known
ground truth.

In both settings, ground-truth SOC is defined as for NASA: coulomb counting against the capacity
measured on that discharge.

## Results on real NASA cells

### 1. System identification (B0005, first 10 charge + discharge cycles)
Voltage RMSE over the 5–95% SOC range is **14 mV on the 10 held-out cycles**, and 53 mV at mid-life
once the cell has aged. Over the full curve it is 58 mV: the last ~1% of each discharge, where
voltage collapses at cutoff, misses by up to 400 mV. Temperature RMSE is 2.2 °C held out. Identified
parameters: R0 103 mΩ, R1 32 mΩ, C_th 34 J/K, R_th 14.5 K/W, hysteresis M0 16.6 mV.

What the real data taught (none of this showed up on the synthetic plant):
1. **Hysteresis matters.** One OCV curve for both directions fit discharges or charges, but never
   both: 7 mV on one meant 600 mV or more on the other. Adding a hysteresis term (Plett's ESC model),
   a voltage offset whose sign follows the current direction, halved the joint error.
2. **The cutoff knee hijacks least squares.** A few samples with 400 mV error steered the whole fit
   and produced unphysical parameters. A robust soft-L1 loss fixes this, and the report shows both
   full-curve and interior RMSE.
3. **Discharge data alone can't separate RC polarisation from an OCV offset.** Under constant
   current they look identical. Charge data, with its opposite current sign and the CV taper, breaks
   the tie.
4. **NASA's ~19 s discharge sampling can't resolve fast dynamics.** τ1 settles at its 2 s floor, so
   the fast RC branch is effectively folded into R0. A 2-RC model did not reduce the error: the
   mismatch was static, not dynamic.

### 2–3. SOC/SOH estimation and online adaptation (B0005, 168 cycles to end of life)

| Configuration | SOC RMSE | by life third | Max SOC error | Capacity MAPE |
|---|---|---|---|---|
| Coulomb counting, nominal capacity | 10.44% | | | |
| Frozen model, frozen capacity | 9.26% | 1.8 / 8.2 / 13.7% | 26.1% | 19.5% |
| Frozen model + EKF capacity tracking | 3.47% | 1.3 / 2.9 / 5.1% | 11.7% | 4.65% |
| **Online adaptation + EKF capacity** | **1.79%** | 1.8 / 1.8 / 1.8% | 6.7% | 4.40% |

- **Adaptation halves SOC error and holds it flat across the cell's whole life.** Without it, error
  climbs from 1.3% to 5.1% as the cell ages. Each refit takes about 105 ms, runs between cycles off
  the real-time path, and uses no labels: the SOC path comes from the device's own amp-hour count and
  the EKF's capacity estimate.
- **Capacity tracking follows the fade trend and NASA's regeneration jumps,** but reads a steady
  ~0.06 Ah (about 3.5%) low from the first cycle. That's a calibration bias, most likely from the
  unmodelled cutoff knee, not drift, and it is reported as-is rather than tuned away.
- **Wrong initial SOC** (the filter believes 0.6 when the cell is full): 0.62% RMSE, and all 20
  cycles get within 2% on the first samples, against 40% for coulomb counting. This test starts at
  full charge, where the OCV curve is steep, so it is an easy start. The harder mid-plateau start is
  tested on the Panasonic drive cycles below.
- Adaptation only refits impedance (R0, R1, τ, α, M0). Letting it also move the OCV curve made
  error rise, because the curve and the capacity trade off against each other.

### 4. Transfer to new cells (source B0005 → B0006, B0007, B0018)
Three characterisation budgets on the new cell: 3 labelled charge + discharge cycles, 1 cycle, or
only **the first half of one discharge** (no charge, no full-capacity label: what a device sees if it
is never run flat). Every budget is scored on the same cycles (3 onwards), mean SOC RMSE over the
three targets:

| Budget | Model | Without online adaptation | With online adaptation |
|---|---|---|---|
| None | Zero-shot (source model) | 5.02% | 2.62% |
| 3 cycles | Few-shot MAP (source prior) | 3.53% | 1.62% |
| | From scratch | 3.44% | 1.56% |
| 1 cycle | Few-shot MAP | 3.31% | 1.58% |
| | From scratch | 3.22% | **1.51%** |
| Half a discharge | Few-shot MAP | 4.93% | **1.83%** |
| | From scratch | 7.97% | 15.6% |

- **One full cycle is as good as three.** A single charge + discharge already pins this model's
  11 parameters; extra cycles add nothing measurable.
- **The source prior earns its keep only when data is thin.** With a full cycle or more, prior and
  scratch are equal. With half a discharge, fitting from scratch breaks (8% error, and online
  adaptation makes it worse, 15.6%, because it refines a wrong OCV curve). The MAP fit stays near the
  source model and, with online adaptation, reaches 1.83%: 30% better than the source model alone.
- Online adaptation roughly halves the error whatever the starting model, as long as that model's
  OCV curve is sound.

### 5. Thermally constrained charging (10 → 80% SOC, 40 °C limit)
The plant is the model identified on NASA data, with +20% R0, +15% R1 and +15% R_th, so the
controller always works with a wrong model. NASA has no fast-charge thermal data, so this part is
simulated on real-cell parameters. The fixed-current baseline is the fastest rate with no violation
at 25 °C, found by sweep: 1.6C.

"MPC, adapted" is the same controller after the part-3 adaptation loop has seen one discharge and
one charge of the plant it is charging (sensor noise included, no labels): it refits the impedance and
reads capacity from the amp-hours, exactly as the online adapter does between cycles.

| Scenario | CC-CV 1.6C (tuned) | CC-CV 1C | MPC | MPC, adapted model |
|---|---|---|---|---|
| 25 °C nominal | 44.0 min, 0 s over | 49.8 min, 0 s over | 45.7 min, 0 s over | **42.8 min**, 0 s over |
| 15 °C cold | 44.0 min, 0 s over | 49.8 min, 0 s over | 45.3 min, 0 s over | **42.5 min**, 0 s over |
| 35 °C hot | 44.0 min, **35 min over (50.0 °C peak)** | 49.8 min, **37 min over** | 67.3 min, **0 s over** | 66.7 min, **0 s over** |
| Aged cell (R ×1.5, Q −15%) | 65.3 min, **4.385 V peak** | 64.8 min, 4.204 V | 65.0 min, 4.251 V | **52.5 min, 4.204 V** |

- **On this real cell, charging is voltage-limited, not heat-limited, at 25 °C and below.** Its
  0.14 Ω total resistance makes the 4.2 V ceiling bind first, so every policy spends most of the
  charge in a CV-like taper and MPC can't beat the tuned fixed rate. (The synthetic cell has lower
  resistance, so it is heat-limited, and there MPC is 18% faster in the cold.)
- **Heat binds in the hot case, and there MPC is the only safe policy.** Both fixed rates exceed 40 °C
  for over half an hour. MPC holds 38.7 °C by trading time for safety.
- **Aged cell:** the tuned fixed charger overshoots 4.2 V by 185 mV, because its CV switch-over uses
  the fresh cell's resistance. MPC with the stale model holds the overshoot to 51 mV.
- **Closing the loop with adaptation fixes it.** With the adapted model, MPC on the aged cell peaks at
  4.204 V (4 mV over, the same as plain 1C) and finishes in 52.5 min: **19% faster than every other
  policy**, because it now knows how much headroom the aged cell really has instead of hedging with
  voltage feedback. On the nominal and cold plants the adapted controller is also 6% faster than the
  tuned fixed rate, so MPC now beats it everywhere, not just in the heat. (On the synthetic plant the
  gains are small, 0–3%, because the controller's model was already close.)

### 6. Per-step cost (Python 3.12, one core, Apple Silicon)

| | p50 | p99 | Peak allocation | Persistent state |
|---|---|---|---|---|
| EKF step | 2.0 µs | 2.5 µs | 1.3 KiB | 26 floats |
| MPC step (61 candidates × 30-step horizon) | 288 µs | 323 µs | 22 KiB | 79 floats |

At a 10 s sample period the loop uses about 0.003% of one core. The EKF stays off numpy so that it
ports directly to C on a microcontroller. The MPC is vectorised numpy; on an MCU, the same 1-D search
would be a bisection (about 6 horizon rollouts instead of 61).

## Results on real drive cycles, −20 to 25 °C (Panasonic 18650PF)

NASA's constant-current discharges at a fixed 24 °C are the easiest case for a SOC estimator. This
section tests the estimator where it is hard: automotive drive cycles (US06, HWFET, UDDS, LA92 and
mixes of them) at five temperatures, with regenerative charging pulses and 0.1 s sampling.

**Data:** P. Kollmeyer, *Panasonic 18650PF Li-ion Battery Data*, Mendeley Data, 2018 (CC BY 4.0,
[doi:10.17632/wykht8y7tg.1](https://data.mendeley.com/datasets/wykht8y7tg)). It is one new 2.9 Ah
cell tested in a thermal chamber. [fetch_panasonic.py](fetch_panasonic.py) downloads only the tests
used here.

**Protocol** ([run_panasonic.py](run_panasonic.py), [bse/panasonic.py](bse/panasonic.py)):
1. **Characterise from dedicated tests**, not from operating data:
   - OCV comes from the 25 °C C/20 test, as the mean of the slow discharge and charge curves.
     That cancels both IR drop and hysteresis.
   - Fast impedance (R0, R1, τ1) comes from a **(SOC × temperature) lookup table** fit to the HPPC
     pulses. Each pulse is fit against its own rest voltage, so OCV errors cancel.
2. **Calibrate per temperature on one drive cycle (Cycle_4):** a slow diffusion branch (R2, τ2),
   hysteresis, and a gain on the HPPC resistance. Cycle_4 is the only mixed cycle whose starting
   voltage confirms a full charge at every temperature. The EKF noise is tuned on these cycles only.
3. **Evaluate on the other 8 cycles at each temperature (41 held out).** The filter is the 3-state
   EKF [SOC, v_fast, v_slow], with its parameters looked up by estimated SOC and measured cell
   temperature at each step. The scenarios:
   - **Known start:** the filter starts at full charge, which is correct.
   - **Unknown start:** the filter is told 70% when the cell is full.
   - **Biased current sensor:** +1% gain and +50 mA offset, which is realistic for a low-cost Hall
     sensor.
   - **Mid-plateau unknown start:** the estimate starts partway through the drive, where true SOC is
     60% (the flat part of the OCV curve, where voltage says least about SOC), and the filter is told
     90%. The RC states are unknown there too, since the cell is mid-drive, not at rest.

   Every scenario is compared against coulomb counting under the same conditions. One noise setting
   serves all four scenarios, as it would on a device that can't know which one it is in.

**SOC RMSE on held-out drive cycles** (mean over the 8–9 cycles at each temperature):

| Scenario | Estimator | 25 °C | 10 °C | 0 °C | −10 °C | −20 °C | Mean |
|---|---|---|---|---|---|---|---|
| Known start | **EKF, temperature-scheduled** | 0.55% | 1.09% | 2.00% | 2.08% | 3.26% | **1.79%** |
| | EKF, 25 °C model only | 0.34% | 0.96% | 1.97% | 3.07% | 4.22% | 2.11% |
| | EKF, OCV fit from drive data (NASA-style) | 0.22% | 1.31% | 3.62% | 5.49% | 6.77% | 3.48% |
| Unknown start (70% vs 100%) | **EKF, temperature-scheduled** | 2.93% | 3.88% | 4.67% | 6.15% | 9.03% | **5.33%** |
| | EKF, 25 °C model only | 2.98% | 6.70% | 14.2% | 25.5% | 40.2% | 17.9% |
| | EKF, OCV fit from drive data | 0.60% | 4.16% | 12.2% | 23.1% | 38.5% | 15.7% |
| | Coulomb counting | 30% | 30% | 30% | 30% | 30% | 30% |
| Biased current sensor | **EKF, temperature-scheduled** | 2.30% | 2.59% | 2.54% | 2.56% | 3.09% | **2.62%** |
| | EKF, 25 °C model only | 2.71% | 3.88% | 4.53% | 6.11% | 7.25% | 4.90% |
| | EKF, OCV fit from drive data | 2.27% | 3.81% | 5.76% | 8.29% | 10.4% | 6.11% |
| | Coulomb counting | 3.51% | 3.99% | 3.28% | 3.61% | 3.31% | 3.54% |
| Mid-plateau unknown start (90% vs 60%) | **EKF, temperature-scheduled** | 4.74% | 5.54% | 6.68% | 7.19% | 11.1% | **7.05%** |
| | EKF, 25 °C model only | 5.12% | 9.62% | 17.9% | 29.2% | 43.0% | 21.0% |
| | EKF, OCV fit from drive data | 0.78% | 5.27% | 14.6% | 27.9% | 40.0% | 17.7% |
| | Coulomb counting | 30% | 30% | 30% | 30% | 30% | 30% |

Cycles that reach and stay within 5% SOC after the mid-plateau wrong start: 27 of 41 for the
temperature-scheduled EKF (7/9, 7/8, 6/8, 5/8, 2/8 from warm to cold), against 13 of 41 for the
25 °C model and 13 of 41 for the NASA-style model (none below 10 °C for either), and 0 for coulomb
counting.

![SOC error vs temperature](results/panasonic/soc_rmse_vs_temperature.png)

What this shows:
- **Temperature scheduling is the single biggest gain, and it shows most when the filter has to
  correct itself.** With a wrong start at −20 °C it holds 9.0% (from full) and 11.1% (mid-plateau)
  against 40–43% for a 25 °C-only model; with a biased sensor, 3.1% against 7.3%.
- **The mid-plateau start is harder, as expected, and it is a real test.** Mean error rises from
  5.3% to 7.1%, and at −20 °C only 2 of 8 cycles settle within 5%. Starting mid-drive, the filter has
  to untangle a wrong SOC from unknown polarization on the part of the curve where voltage says
  least.
- **There is a trade-off between trusting the model and recovering from errors.** Tuned over all
  four scenarios, the best voltage-noise setting is 0.2 V. That makes the filter correct faster
  (wrong starts and sensor bias improved) but lets model error leak in when the start is right:
  known-start error is 1.79% mean (0.55% at 25 °C, 3.3% at −20 °C). Tuned without the mid-plateau
  scenario, the setting was 0.5 V and known-start error was 0.91%, but recovery was slower. The
  temperature-scheduled filter is best on every scenario except the known start, where the 25 °C
  model edges it at 25–10 °C.
- **Scheduling the voltage trust doesn't remove that trade-off.** Two variants were tried, each
  tuned on the calibration cycles like everything else (mean SOC RMSE on held-out cycles):

  | Voltage trust | Known start | Unknown start | Sensor bias | Mid-plateau start | Mean |
  |---|---|---|---|---|---|
  | Fixed, 0.2 V (shown above) | 1.79% | 5.33% | 2.62% | 7.05% | 4.20% |
  | Scheduled by the filter's SOC uncertainty (0.01 → 0.2 V) | 1.82% | **4.26%** | 2.61% | 7.76% | 4.11% |
  | Start-up window (0.2 V rising to 0.3 V over 30 min) | **1.45%** | 5.36% | 2.76% | 7.16% | 4.18% |

  Each variant wins one scenario and loses another, so on average they are a draw (4.1 to 4.2%).
  Scheduling by uncertainty fails for a specific reason: with 0.1 s samples and model error that is
  correlated in time rather than random, the filter's SOC variance collapses within seconds of a
  wrong start, long before the SOC is actually right. So it returns to low trust too early. The
  start-up window avoids that, but tuning settled on a mild one. The real limit is the 35–90 mV
  voltage error of the linear model: no trust setting turns a biased voltage into an accurate SOC.
  The fixed setting stays the default because it is the simplest; the variants are in
  [bse/ekf.py](bse/ekf.py) and reported in the REPORT.
- **Pinning the OCV with a dedicated test generalises; fitting it from operating data doesn't.** The
  NASA-style model, which fits the OCV jointly with everything else from 25 °C drive cycles, is the
  most accurate at 25 °C (0.22% known start, 0.60% unknown start). It is in-distribution there. It is
  also the worst in the cold. This is the strongest argument for characterising a cell from dedicated
  tests.
- **Under current-sensor bias the EKF beats coulomb counting at every temperature** (2.62% against
  3.54% mean). Even so the filter trusts voltage loosely, because the model's voltage error on
  aggressive cycles is 35–90 mV, so it corrects only partly: in the cold trace below, a 30-point
  wrong start shrinks to about 3 points during the opening rest, and 4 to 6 points remain through
  the drive.
- **The slow branch matters.** Leaving it out put the 25 °C model's voltage 70–90 mV off, and SOC
  6% off. It is diffusion polarization with τ2 of 6 to 33 minutes, invisible to 10-second HPPC
  pulses.
- **Time constants are resolved now.** τ1 runs from 5.5 s at 25 °C down to 0.7 s at −20 °C. NASA's
  19-second sampling could not see these.

![Cold held-out trace](results/panasonic/trace_cold_unknown_start.png)

**Limits found in this data:**
- **Linear model at high current.** A linear circuit model cannot follow the cell's nonlinear
  response to current (resistance per amp falls as current rises), which grows in the cold. HPPC
  pulse fits are 25 mV at 25 °C and 108 mV at −20 °C. The aggressive US06 profile is always the
  worst cycle.
- **Uncertain reference for some cold cycles.** Several cold-temperature cycles start 40 to 130 mV
  below a full cell's resting voltage. Charging was only done at 12 °C or warmer, so their "starts
  full" reference SOC is uncertain by a few percent. The REPORT also gives every table over only the
  cycles that verifiably start full, and the conclusions are unchanged.
- **OCV at one temperature.** The OCV curve comes from 25 °C only, so any temperature dependence of
  OCV is absorbed into the calibrated parameters.

## Results on the synthetic plant (controlled check)
- **System identification:** recovers the plant's thermal constants (C_th 45.3 against 42 J/K; R_th
  16.0 against 16 K/W).
- **Estimation:** SOC RMSE is 0.70% with capacity tracking and 0.61% with online adaptation (flat at
  0.5 / 0.6 / 0.7% across life), with capacity MAPE under 1%.
- **Transfer:** with one or three full cycles every method lands at 0.3 to 1.1%; the synthetic
  cells are too similar for transfer to matter. With half a discharge, fitting from scratch breaks
  here too (up to 14% error) while the source-prior fit stays at 0.5 to 1.8% after online adaptation.
- **Charging:** MPC is 18% faster than the tuned fixed rate in the cold (25.0 against 30.5 min). It
  has zero violations in the hot and aged cases, where the tuned fixed rate is over the limit for 24
  and 15 minutes.

The full tables are in [results/synthetic/REPORT.md](results/synthetic/REPORT.md) and
[results/nasa/REPORT.md](results/nasa/REPORT.md).

## Challenges and how they were overcome

What broke along the way, why, and what fixed it. Most of these were found by running on real data;
none showed up on the synthetic plant.

### Getting the data
| Challenge | What was done |
|---|---|
| NASA's own download links returned 403 or empty dataset pages. | Used a public GitHub mirror of the same `.mat` files. Every file is pinned by its Git blob SHA-1 in [fetch_nasa.py](fetch_nasa.py), so a changed mirror fails loudly. |
| Mendeley rejected Python's default user agent for the Panasonic data. | The fetch script identifies itself by name and checks every file against Mendeley's published SHA-256. |
| NASA charge and discharge records drifted out of pairing, and one B0018 charge contains NaNs. | Records keep their original sequence number, and each discharge is paired with the charge that actually follows it. NaN samples are dropped, and a refit is skipped if anything non-finite gets through. |

### Identifying the model
| Challenge | What was done |
|---|---|
| Fitting on discharges alone gave a 149 mΩ polarization resistance: with constant-current discharge, RC polarization and an OCV offset look the same. | Charge cycles are added to every identification. The current reversal separates the two. |
| The fit chased the sharp cutoff knee at the end of discharge. | Robust (soft-L1) loss, plus an interior (5–95% SOC) voltage error reported next to the full one. |
| The fit drifted to unphysical values (a negative temperature coefficient), and charge and discharge voltages sat apart by a steady offset the model had no term for. | Bounded the temperature coefficient at ≥ 0 and added an explicit hysteresis term. |
| NASA samples every ~19 s, too slow to see the fast time constant. | Added the Panasonic data (0.1 s sampling), which resolves τ1 from 5.5 s at 25 °C down to 0.7 s at −20 °C. |
| On Panasonic drive cycles the model's voltage sat 70–90 mV off, giving 6% SOC error. | Diagnosed as slow diffusion polarization that 10-second pulses can't see. A second, slow RC branch (τ2 of 6–33 min) cut the 25 °C voltage error from 78 to 27 mV. |
| A whole-file fit to the pulse (HPPC) tests was poor. | Each pulse is fit against its own rest voltage, per SOC level, so OCV errors cancel. |
| Some cold drive cycles start well below a full cell's voltage, because the lab only charged at 12 °C or warmer. Calibrating on them skewed the model. | Calibration uses the one cycle that verifiably starts full at every temperature, and every result is also reported over only the verified-full cycles. |

### Estimation and adaptation
| Challenge | What was done |
|---|---|
| After a large first correction the EKF got stuck above 100% SOC, where the OCV curve is flat. | SOC is projected back onto [0, 1] after every update. |
| Online adaptation first made SOC error worse. | Restricted it to impedance parameters (the OCV curve and capacity trade off against each other), added charge cycles to each refit, and anchored it to the current model with a prior. Error then fell from 3.5% to 1.8% and stayed flat across life. |
| A model characterised at 25 °C fell apart in the cold (40% error after a wrong start at −20 °C). | Impedance looked up from a (SOC × temperature) table built from pulse tests, with the slow branch calibrated per temperature: 9% at −20 °C. |
| Transfer to a new cell from half a discharge broke fitting from scratch (8–16% error). | A MAP fit centred on the source cell's model stays sound (1.8% after adaptation). With one full cycle or more the prior isn't needed. |
| Recovering from wrong starts and staying accurate from a right start pull the voltage-noise setting in opposite directions. | Tried scheduling the trust on the filter's uncertainty and on a start-up window. Neither beats a fixed setting overall, because the root cause is the linear model's voltage error. **Still open**; reported as-is. |

### Charging control
| Challenge | What was done |
|---|---|
| The MPC overshot the voltage limit and chattered. | Slew limit on current, voltage-error feedback, a least-squares heat-gain estimate for offset-free tracking, and halving the current (not dropping to zero) when no move is feasible. |
| A floating-point mismatch between the candidate grid and the slew limit made the optimizer reject feasible currents. | A small tolerance on the slew check. |
| On an aged cell the charger overshot 4.2 V by 51 mV (the tuned fixed charger by 185 mV). | Feed the adapted model from the online estimator into the controller: 4 mV overshoot and a 19% faster charge. |
| On real NASA cell parameters, charging is voltage-limited rather than heat-limited at 25 °C and below, so MPC had nothing to gain there. | Reported as a finding. MPC's advantage shows in the heat (the only safe policy at 35 °C) and once it uses the adapted model. |

## Design notes and limitations
- The capacity state is q = Q_nom/Q, which keeps the coulomb-counting equation linear in the state.
  Its process noise scales with charge throughput, because aging follows throughput, not time.
- After each update the EKF projects SOC onto [0, 1]. Without this, a large first correction can
  overshoot past 100%, where the OCV curve is clipped flat, and the filter stays stuck there.
- The MPC holds one current over the horizon. Heating rises with current, so the feasible set is an
  interval and the optimum is its upper end. Offset-free behaviour comes from a forgetting-factor
  least-squares estimate of a heat-gain factor. A slew limit stops the current from jumping. When no
  candidate is feasible, the current backs off by half per step instead of dropping to zero.
- The thermal model is lumped (surface temperature equals core temperature), which is reasonable for
  18650 cells and optimistic for large-format cells.
- All tuning (EKF noise, prior weight, loss scale) was done on the source cell only. Transfer targets
  are held out.
