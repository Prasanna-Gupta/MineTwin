#!/bin/bash
cd "$(dirname "$0")/.."
until [ $(ls experiments/dev_runs/P*/result.json 2>/dev/null | wc -l) -ge 32 ]; do sleep 120; done
python -I experiments/select_config.py > experiments/select.log 2>&1 || (cd experiments && python -I select_config.py > select.log 2>&1)
cd experiments && python -I select_config.py > select.log 2>&1; cd ..
source experiments/chosen.env
mkdir -p experiments/runs_final
for d in experiments/runs/A0_* experiments/runs/A2_h0_*; do cp -r $d experiments/runs_final/; done
export RESULTS_DIR=$PWD/experiments/runs_final PYTHONIOENCODING=utf-8
python -m experiments.run_experiments --workers 32 > experiments/final_run.log 2>&1
FIGURES_DIR=$PWD/experiments/figures_final python -m experiments.make_figures > experiments/final_figures.log 2>&1
echo done > experiments/FINAL_DONE
