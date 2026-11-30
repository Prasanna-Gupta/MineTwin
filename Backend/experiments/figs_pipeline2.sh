#!/bin/bash
cd "$(dirname "$0")/.."
until grep -q "^done" experiments/figs2.status; do sleep 30; done
source experiments/chosen2.env
export PYTHONHASHSEED=0 PYTHONIOENCODING=utf-8
export RESULTS_DIR=$PWD/experiments/runs_final2 FIGURES_DIR=$PWD/experiments/figures_final2
(python -m http.server 8090 --directory client > experiments/http2.log 2>&1 &)
sleep 3
python -m experiments.make_screenshots > experiments/screens2.log 2>&1; echo "screens2 rc=$?" > experiments/figs3.status
pkill -f "http.server 8090"
echo done >> experiments/figs3.status
