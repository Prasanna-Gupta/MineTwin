#!/bin/bash
# usage: run_tune.sh <batch-file>   lines: name|ARM|ENV=.. ENV=..
# Dev seeds only (100-103). Results in experiments/dev_runs/<name>_s<seed>.
cd "$(dirname "$0")/.."
export PYTHONHASHSEED=0 PYTHONIOENCODING=utf-8 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
while IFS='|' read -r name arm envs seeds; do
  [ -z "$name" ] && continue
  for s in ${seeds:-100 101 102 103}; do
    d=experiments/dev_runs/${name}_s$s
    [ -f $d/result.json ] && continue
    mkdir -p $d
    env $envs python -m experiments.closed_loop --arm $arm --seed $s --horizon native --duration 1800 --out $d > $d/run.log 2>&1 &
  done
done < "$1"
wait
