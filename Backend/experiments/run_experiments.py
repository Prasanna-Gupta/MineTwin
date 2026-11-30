"""
experiments/run_experiments.py
==============================
Runs the full Section VII protocol as independent subprocesses (one
ClosedLoopRun each), in parallel, resumable (finished runs are skipped).

    python -m experiments.run_experiments --workers 30

Job set (paired seeds — every arm/horizon sees the same 10 seeds):
    main      A0, A1, A2 (native horizons)
    sweep     A2 with a shared look-ahead h in HORIZONS (h = 0 must nest A0)
    decomp    A2_P1, A2_P2 (native horizons)
"""

import os
import sys
import json
import time
import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.environ.get("RESULTS_DIR", os.path.join(ROOT, "experiments", "runs"))
SEEDS = list(range(8))
HORIZONS = [0, 60, 120, 300, 600]
DURATION_S = 1800


def tag(arm, h, seed):
    return f"{arm}_h{h}_s{seed}"


def jobs():
    out = []
    for s in SEEDS:
        out += [("A0", "native", s), ("A1", "native", s), ("A2", "native", s)]
    for s in SEEDS:
        out += [("A2", str(h), s) for h in HORIZONS]
    for s in SEEDS:
        out += [("A2_P1", "native", s), ("A2_P2", "native", s)]
    return out


def run_one(job, python):
    arm, h, s = job
    d = os.path.join(RESULTS, tag(arm, h, s))
    if os.path.exists(os.path.join(d, "result.json")):
        return job, "skip", 0.0
    os.makedirs(d, exist_ok=True)
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    t0 = time.time()
    with open(os.path.join(d, "run.log"), "w", encoding="utf-8") as log:
        rc = subprocess.call([python, "-m", "experiments.closed_loop", "--arm", arm,
                              "--seed", str(s), "--horizon", h,
                              "--duration", str(DURATION_S), "--out", d],
                             cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    return job, ("ok" if rc == 0 else f"FAIL rc={rc}"), time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=30)
    ap.add_argument("--arms", default=None, help="comma-separated arm filter, e.g. A0,A1")
    a = ap.parse_args()
    todo = jobs()
    if a.arms:
        todo = [j for j in todo if j[0] in a.arms.split(",")]
    print(f"{len(todo)} jobs, {a.workers} workers", flush=True)
    done = 0
    with ThreadPoolExecutor(a.workers) as ex:
        for job, status, dt in ex.map(lambda j: run_one(j, sys.executable), todo):
            done += 1
            print(f"[{done}/{len(todo)}] {tag(*job)} {status} {dt/60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
