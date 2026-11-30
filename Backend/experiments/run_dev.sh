#!/bin/bash
# dev seeds (100-103) only: used for tuning, kept separate from the evaluation seeds 0-7
cd "$(dirname "$0")/.."
export PYTHONHASHSEED=0 PYTHONIOENCODING=utf-8 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
for s in 100 101 102 103; do for arm in A0 A2; do
  d=experiments/dev_runs/${arm}_new_s$s; mkdir -p $d
  python -m experiments.closed_loop --arm $arm --seed $s --horizon native --duration 1800 --out $d > $d/run.log 2>&1 &
done; done; wait
