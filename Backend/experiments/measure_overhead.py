"""
experiments/measure_overhead.py
===============================
Fig. 7 data: wall-clock cost of one server tick of the CLOSED LOOP (arm A2,
native horizons) vs. truck count, split into

  baseline  SimulationCore.step(1/15 s) + telemetry snapshot — everything the
            platform already does per tick, including the UNMODIFIED K-Median
            call (A0 makes exactly one solver call per placement cycle);
  predictor BatteryFeatureTracker.update + BiasCorrectedBucketedModel.predict
            for every tower (every tick, at telemetry rate);
  decision  P2 decision cycle (BatteryRiskP2.step, 1 Hz) + service bookkeeping
            + P1's ADDED cost inside the solver wrapper (forecasting, the Eq. 4
            stage-1 solver call, hysteresis) — i.e. wrapper time minus the one
            solver call the baseline would have made anyway.

The tick is the 15 Hz network tick of the platform's scalability figure
(make_scalability.py), budget 1000/15 = 66.7 ms; towers = 20 as there.
Run on an otherwise idle machine, one configuration at a time.

    python -m experiments.measure_overhead
"""

import os
import sys
import json
import time

import numpy as np

import experiments.closed_loop as cl
import sim_core

TRUCK_COUNTS = [1, 10, 20, 30, 40, 50]
TOWERS = 20
TICK_S = 1.0 / 15.0
WARMUP_S = 5.0
MEASURE_S = float(os.environ.get("MEASURE_S", 125.0))   # covers two 60 s placement cycles
OUT = os.path.join(os.environ.get("FIGURES_DIR", os.path.join(cl.ROOT, "experiments", "figures")), "overhead.json")


def measure(n_trucks, seed=0):
    run = cl.ClosedLoopRun("A2", seed, None, trucks=n_trucks, towers=TOWERS)

    # time every ORIGINAL solver call, and every wrapper call
    solver_calls = []
    orig = cl._ORIG_SOLVER

    def timed_orig(*a, **k):
        t0 = time.perf_counter()
        r = orig(*a, **k)
        solver_calls.append(time.perf_counter() - t0)
        return r
    cl._ORIG_SOLVER = timed_orig

    p1_extra = [0.0]
    in_step = [False]          # wrapper calls outside core.step are already
    wrapper = run._solver_wrapper   # inside the decision timer (P2 handover)

    def timed_wrapper(*a, **k):
        if not in_step[0]:
            return wrapper(*a, **k)
        n0 = len(solver_calls)
        t0 = time.perf_counter()
        r = wrapper(*a, **k)
        total = time.perf_counter() - t0
        inner = solver_calls[n0:]
        # A0 would have made exactly one solver call; everything else is P1/P2
        p1_extra[0] += total - (inner[-1] if inner else 0.0)
        return r
    sim_core.local_search_k_median = timed_wrapper

    rows = []
    n_ticks = int(round((WARMUP_S + MEASURE_S) / TICK_S))
    for i in range(n_ticks):
        p1_extra[0] = 0.0
        t0 = time.perf_counter()
        in_step[0] = True
        run.core.step(TICK_S)
        in_step[0] = False
        snap = run.core.snapshot()
        t1 = time.perf_counter()
        run.t = round(run.t + TICK_S, 6)
        run._snap = snap
        run._predict(snap)
        t2 = time.perf_counter()
        if run.t + 1e-9 >= run._next_decide:
            run._next_decide += cl.DECIDE_EVERY_S
            run._decide(snap)
        run._service_tick()
        t3 = time.perf_counter()
        if run.t >= WARMUP_S:
            extra = p1_extra[0]
            rows.append(((t1 - t0 - extra) * 1e3, (t2 - t1) * 1e3, (t3 - t2 + extra) * 1e3))
    cl._ORIG_SOLVER = orig
    a = np.array(rows)
    tot = a.sum(axis=1)
    res = {"trucks": n_trucks, "towers": TOWERS, "ticks": len(a),
           "baseline_ms": float(a[:, 0].mean()), "predictor_ms": float(a[:, 1].mean()),
           "decision_ms": float(a[:, 2].mean()), "total_ms": float(tot.mean()),
           "total_p50_ms": float(np.percentile(tot, 50)),
           "total_p95_ms": float(np.percentile(tot, 95)),
           "total_p99_ms": float(np.percentile(tot, 99)),
           "total_max_ms": float(tot.max()),
           "overrun_frac": float((tot > 1000.0 / 15.0).mean()),
           "predictor_p99_ms": float(np.percentile(a[:, 1], 99)),
           "decision_p99_ms": float(np.percentile(a[:, 2], 99)),
           "decision_max_ms": float(a[:, 2].max())}
    print(json.dumps(res), flush=True)
    return res


def main():
    if len(sys.argv) > 1:                       # child: one configuration
        res = measure(int(sys.argv[1]))
        with open(OUT + f".{sys.argv[1]}", "w") as f:
            json.dump(res, f)
        return
    # parent: each configuration in a fresh process, strictly one at a time
    import subprocess
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    out = []
    for n in TRUCK_COUNTS:
        subprocess.check_call([sys.executable, "-m", "experiments.measure_overhead", str(n)],
                              cwd=cl.ROOT, env=env, stdout=subprocess.DEVNULL)
        out.append(json.load(open(OUT + f".{n}")))
        os.remove(OUT + f".{n}")
        print(json.dumps(out[-1]), flush=True)
    with open(OUT, "w") as f:
        json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
