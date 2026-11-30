# Predictor + Decision Engine

> **Status (2026-11):** the predictive layer is integrated with the live `sim_core.py` and has been
> evaluated end to end. See [experiments/FINAL_RESULTS.md](experiments/FINAL_RESULTS.md) for the results,
> the protocol, and the limitations. Run an experiment with
> `PYTHONHASHSEED=0 python -m experiments.closed_loop --arm A2 --seed 0 --duration 1800 --out <dir>`
> and the full set with `python -m experiments.run_experiments`.
>
> The text below is the original starter-implementation description and is kept for reference; the
> "needs your integration / TODO" items and the "has not been run" note are obsolete.

# Predictor + Decision Engine — Starter Implementation

This is a starter implementation of the pieces specified in **Section V
(Predictive Models)**, **Section VI (Proactive Decision Policies)**, and
**Section IV-C (Closed-Loop Integration)** of the paper. It follows the
formulas and design decisions in those sections exactly — every function
docstring cites the equation or subsection it implements — but it has
**not been run against your real simulation** (this sandbox has no
`Map/*.pkl` or your live `sim_core.py`), only tested on synthetic data.

**Scope note:** both predictors are analytical/deterministic, not
machine-learned. There is no GP, no LSTM, no training loop, no
`torch` dependency. `CalibratedPersistenceModel` (battery) and
`KinematicExtrapolationForecaster` (demand) are closed-form
extrapolations from current telemetry; the only "fitting" involved is a
one-time computation of residual statistics from a calibration sample,
not gradient-based model training. This means you can run the full
Section VII protocol as soon as your simulation is generating telemetry
— no separate training phase, no labeled dataset beyond a short
calibration pass.

## What's verified vs. what needs your integration

**Verified by smoke test** (real logic, real numbers, all passing):
- `predictors/battery_predictor.py` — persistence extrapolation and
  calibrated-persistence (residual-std fitting) both produce correct
  numbers on synthetic data; calibration curves compute correctly.
- `predictors/features.py` — drain-rate derivation and path-loss power
  both produce correct numbers on hand-checked inputs.
- `predictors/demand_predictor.py` — current-position, declared-intent,
  and kinematic-extrapolation forecasters all return correct nodes.
- `decision_engine.py` — P1's hysteresis correctly suppresses
  reassignment when there's no real improvement; P2's exclusion,
  handover, and cooldown all fire correctly in the right order.

**Needs your integration** (marked `TODO` in the code):
1. `decision_engine.py` → `astar_travel_time(...)`: wire to your existing
   A* router so `h_i(f)` (Eq. 4) uses real road-graph travel time instead
   of the placeholder constant used in testing.
2. `decision_engine.py` → `call_existing_local_search(...)`: wire to your
   **unmodified** `local_search_k_median` function. This is the whole
   point of Assumption 1 — P1 must call your real solver, not a
   reimplementation.
3. `decision_engine.py` → `send_command(...)`: wire to whatever function
   your `spatial_server.py` already uses to apply UI commands, so P2's
   actions flow through the same channel an operator uses (Section IV-C.4).
4. `_objective(...)` in `decision_engine.py` currently uses a placeholder
   distance proxy (`len(demand)`). Replace with real road-graph distance
   between the candidate node and each forecast truck position.
5. `collect_telemetry.py` assumes your WebSocket message schema matches
   Section IV-A's documented fields exactly — adjust key names if your
   actual implementation differs.

## Suggested order of work

1. Run `collect_telemetry.py` against your backend at `mu > 1` for a few
   hours to build `battery_dataset.csv` and `demand_dataset.csv`.
2. Fit the battery models (`battery_predictor.py`) on the collected data;
   check calibration with `calibration.py` **before** picking one for
   the main comparison — an uncalibrated model will make Eq. 7 useless
   regardless of its point-prediction accuracy.
3. Fit the demand models (`demand_predictor.py`) the same way.
4. Fill in the five `TODO` integration points in `decision_engine.py`.
5. Run a short manual test: force one tower's battery low, confirm P2
   fires exactly once (not repeatedly — check the cooldown), and confirm
   the provenance log records it correctly. This is your first real
   candidate for the Section VIII-D case study screenshot.

## File map

```
predictors_pkg/
├── decision_engine.py         P1 (Section VI-A) + P2 (Section VI-B)
├── collect_telemetry.py       training-data collection (Section V protocol)
├── requirements.txt
└── predictors/
    ├── __init__.py
    ├── features.py            shared feature extraction (Section IV-A fields)
    ├── battery_predictor.py   persistence / linear / GP / LSTM (Section V)
    ├── demand_predictor.py    current-position / declared-intent / learned
    └── calibration.py         interval coverage (Section VIII-A)
```

## Known limitations of this starter code

- `CalibratedPersistenceModel` uses one global residual std for the
  whole battery-percentage range. If the calibration check
  (`predictors/calibration.py`) shows coverage is systematically off at
  low vs. high battery percentages, the next step is a residual std
  computed per battery-percentage bucket rather than one global value —
  noted directly in the class docstring.
- `KinematicExtrapolationForecaster` will systematically mispredict near
  corners and load/dump endpoints, where a truck's real path curves or
  stops rather than continuing in a straight line. This is an expected,
  worth-reporting failure mode, not a bug — it's exactly what the
  forecaster-swap ablation (Section VII-D) is designed to quantify.
- `_objective()`'s placeholder distance proxy (`len(demand)`) is a stand-in
  only — real hysteresis behavior (Eq. 8) requires real road-graph
  distances, not a count of forecast nodes.
- The `fit()` step for `CalibratedPersistenceModel` requires a batch of
  logged (features, realized time-to-empty) pairs from `collect_telemetry.py`.
  This is a short calibration pass, not a training set — a few dozen
  full battery-depletion cycles should be enough to get a stable
  residual std; there's no need to run for hours the way an ML training
  campaign would.
