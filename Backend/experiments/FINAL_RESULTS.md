# Final results — predictive battery-risk handling (P2) and predictive placement (P1)

All numbers below are from `experiments/runs_final2/` (evaluation seeds 0-7, 1800 s each,
5 trucks, 3 towers, 250 m comm radius). Statistics and figures are in
`experiments/figures_final2/` (`paired_stats.md`, `fig3`-`fig7`). Every comparison is paired
by seed against A0; CIs are 95% Student-t on the paired differences.

## Headline

| Metric (n = 8 paired seeds) | A0 baseline | A2 (P1 + P2) | A2_P2 (P2 only) | A2_P1 (P1 only) |
|---|---|---|---|---|
| Unplanned depletions / run | 2.12 | **0.12** (p<0.001) | **0.00** (p<0.001) | 2.50 (n.s.) |
| Fleet coverage (%) | 42.55 | 40.10 (n.s., p=0.29) | 42.41 (n.s., p=0.95) | 42.27 (n.s.) |
| Longest coverage gap (s) | 433 | 467 (n.s.) | 419 (n.s.) | 482 (n.s.) |
| Outage (truck-s) | 4829 | 5034 (n.s.) | 4840 (n.s.) | 4852 (n.s.) |
| Battery swaps / run | 2.12 | 3.38 (p=0.002) | 3.12 (p=0.018) | 2.50 (n.s.) |
| Tower travel (km) | 10.18 | 9.72 (n.s.) | 9.18 (p=0.001) | 10.35 (n.s.) |

n.s. = not significant at 0.05. A1 (observe-only) and A2 at h=0 reproduce A0 exactly, as designed.

**What the data support**
- Predictive battery-risk handling removes nearly all unplanned tower depletions.
  P2 alone: 0 depletions, with coverage statistically and practically equal to the baseline.
- All 17 depletions scored for the false-action analysis were preceded by a P2 warning
  (median lead 39 s).
- False-action rate (P2 fired but the tower would not have depleted within 300 s): 46% (38/82).
- Look-ahead horizon (A2, shared P1/P2 horizon): h = 120-300 s removes depletions at no
  significant coverage cost; h = 600 s over-swaps and loses coverage (-4.9 points, p=0.010).

**What the data do NOT support**
- The full closed loop (A2) does not improve coverage: -2.4 points vs. A0 (n.s.), and it needs
  ~1.3 more battery swaps per run (p=0.002). The coverage cost comes from the 120 s a tower is
  offline per swap.
- Predictive placement (P1) shows no significant benefit (A2_P1 vs. A0: -0.3 coverage points, n.s.).
- A2 is not better than P2 alone.

## Changes made after the first evaluation (and why)

The first evaluation (kept in `experiments/runs_legacy/`, `experiments/figures_legacy/`) was
clearly worse: A2 coverage 31.7% (p=0.001), 27.6 swaps/run, 87% false-action rate, and P1
alone cost 5.4 coverage points (p=0.03).

1. **Battery predictor** (`predictors/battery_predictor.py: RelativeRateModel`). The old bucketed
   persistence model extrapolated a ~3 s drain-rate estimate and had residual stds of 200-2000 s,
   so P2 fired on healthy towers (one at 62% battery at t=3 s). In the logged data the realised
   drain is nearly constant (0.086 %/s, CV 0.26). The new model is `mean = pct / r0`,
   `std = 0.246 * mean`. Held-out MAE 133 s; median relative error 9% (old persistence: 52%).
2. **Placement forecaster** (`predictors/demand_predictor.py: RoadFollowingForecaster`). The straight-line
   kinematic forecaster projects a truck ~3.6 km at a 300 s horizon on a ~1.3 km map, so it snapped to
   arbitrary far nodes. The new one walks the road graph along the truck's heading, capped at 300 m.
3. **Settings:** hysteresis margin 200 m, P2 risk threshold p = 0.5 (was 5 m and 0.1).

## Protocol hygiene (state this in the paper)

- All tuning used development seeds 100-107. Evaluation seeds 0-7 were never used for tuning;
  each final configuration was run on them once. Round-1 settings looked better on the dev seeds
  than on the evaluation seeds (A2 coverage was +1.0 point over baseline on the 8 dev seeds, 38.3% vs. 37.3%, but -2.4 on the evaluation seeds), the
  usual optimism of tuning on a small sample.
- A second tuning round (shorter risk windows, higher thresholds) did not beat round 1 on the dev
  seeds, so the round-1 settings are final. `run_dev.sh`, `run_tune.sh`, `batch1.txt`, `batch2.txt`,
  `select_config.py`, `select2.py` reproduce the selection; the rule is fixed in code.
- The battery-swap service model (120 s swap, make-before-break handover) is part of the experiment
  harness (`closed_loop.py`), not the original simulator, and is identical in every arm.

## Overhead (Fig. 7) — known limitation

Predictor cost is negligible (<= 0.31 ms/tick) and the decision step is <= 15 ms/tick on average.
But the platform's own tick (`SimulationCore.step` + snapshot) dominates and misses the 15 Hz budget
(66.7 ms) from 10 trucks upward in this measurement (1 truck 5.7 ms; 10: 61 ms; 20: 325 ms;
30: 591 ms; 50: 1050 ms; overrun fractions 0.33-1.0). The overhead claim is therefore only that
the predictive layer adds little to the platform's own cost; the platform does not keep real time
at scale on this machine. The measurement ran on a shared workstation, so absolute numbers are
upper bounds.

## Figures

| File | Content |
|---|---|
| `fig3_arms` | A0 / A1 / A2 across four metrics, paired seeds |
| `fig4_horizon` | A2 horizon sweep |
| `fig5_A2_intervention`, `fig5b_A2_at_depletion` | P2 intervention (arm A2_P2, P2 only), seed 3, tower 1: at t=399 s the predicted time-to-empty is 279 +/- 69 s (risk 0.51 > p=0.50), the tower is excluded and its trucks are handed over to tower 2 |
| `fig6_A1_counterfactual`, `fig6b_A1_at_depletion` | same world, not actuated (A1): tower 1 keeps serving trucks and depletes at t=706 s, 307 s after the P2 decision |
| `fig7_overhead` | per-tick cost vs. truck count |

There is no Figure 8 in the codebase.

**Case-study pairing note.** Figs. 5/6 pair A2_P2 (P2 only) with A1, not full A2. Full A2 also actuates
P1 placement, which makes its trajectory diverge from A1's 6-219 s into the run (checked on the 1 Hz
series for all 8 seeds), so an A1 screenshot would not be a counterfactual of an A2 one. A2_P2 and A1
agree until 1-5 s after P2's first action. The short-term cost is visible in the figures: at t=419 s
the intervened world has 3/5 trucks covered vs. 4/5 in the A1 world, before the A1 tower depletes.
