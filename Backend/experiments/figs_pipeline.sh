#!/bin/bash
cd "$(dirname "$0")/.."
source experiments/chosen2.env
export PYTHONHASHSEED=0 PYTHONIOENCODING=utf-8
export RESULTS_DIR=$PWD/experiments/runs_final2 FIGURES_DIR=$PWD/experiments/figures_final2
(python -m http.server 8090 --directory client > experiments/http2.log 2>&1 &)
sleep 3
python -m experiments.make_screenshots > experiments/screens2.log 2>&1; echo "screens rc=$?" > experiments/figs2.status
pkill -f "http.server 8090"
python -m experiments.measure_overhead > experiments/overhead2.log 2>&1; echo "overhead rc=$?" >> experiments/figs2.status
python -m experiments.make_figures > experiments/figures2.log 2>&1; echo "figures rc=$?" >> experiments/figs2.status
echo done >> experiments/figs2.status
