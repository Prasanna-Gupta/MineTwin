#!/bin/bash
cd "$(dirname "$0")/.."
bash experiments/run_tune.sh experiments/batch2.txt
(cd experiments && python -I select2.py > select2.log 2>&1)
source experiments/chosen2.env
mkdir -p experiments/runs_final2
for d in experiments/runs_final/*; do
  case $(basename $d) in A1_*|A2_hnative_*|A2_P2_hnative_*) ;; *) cp -r $d experiments/runs_final2/;; esac
done
export RESULTS_DIR=$PWD/experiments/runs_final2 PYTHONIOENCODING=utf-8
python -m experiments.run_experiments --workers 32 --arms A1,A2,A2_P2 > experiments/final_run2.log 2>&1
FIGURES_DIR=$PWD/experiments/figures_final2 python -m experiments.make_figures > experiments/final_figures2.log 2>&1
echo done > experiments/FINAL2_DONE
