"""
fit_and_plot_calibration_v3.py — Uses BiasCorrectedBucketedModel, the
model that emerged from diagnosing your REAL data (not a synthetic
guess): buckets on drain_rate_pct_per_s (the variable diagnose_residuals.py
showed actually drives error magnitude) and corrects the systematic
negative bias the residual histogram revealed, not just the variance.

Compares against the global-std baseline so you can see the real
improvement, and prints Table IV values plus the bias values (worth
reporting in Section V-C alongside the calibration numbers, since the
bias correction is itself part of the finding).

USAGE
-----
    python fit_and_plot_calibration_v3.py battery_dataset.csv
"""

import sys
import csv
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from predictors.battery_predictor import (
    CalibratedPersistenceModel, BiasCorrectedBucketedModel, FEATURE_ORDER,
)
from predictors.calibration import calibration_curve

CONFIDENCE_LEVELS = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)
MIN_ROWS_WARN = 200
N_BUCKETS = 5


def load_battery_csv(path):
    rows = []
    with open(path, newline="") as f:
        for row in csv.reader(f):
            if len(row) != 2 + len(FEATURE_ORDER) + 1:
                continue
            feats = [float(v) for v in row[2:2 + len(FEATURE_ORDER)]]
            ttE = float(row[-1])
            rows.append((feats, ttE))
    return rows


def main():
    if len(sys.argv) != 2:
        print("Usage: python fit_and_plot_calibration_v3.py battery_dataset.csv")
        sys.exit(1)

    rows = load_battery_csv(sys.argv[1])
    print(f"Loaded {len(rows)} rows from {sys.argv[1]}")
    rows = [(f, y) for f, y in rows if y < 1e8]
    n_valid = len(rows)
    print(f"{n_valid} rows after dropping non-depleting label sentinels")
    if n_valid < MIN_ROWS_WARN:
        print(f"WARNING: only {n_valid} usable rows -- results may be noisy.")

    X = np.array([f for f, _ in rows])
    y = np.array([t for _, t in rows])

    rng = np.random.default_rng(0)
    idx = rng.permutation(n_valid)
    n_train = int(0.8 * n_valid)
    train_idx, test_idx = idx[:n_train], idx[n_train:]
    print(f"Split: {len(train_idx)} fit / {len(test_idx)} held-out\n")

    print("=== Baseline: global std (uncorrected bias) ===")
    m_base = CalibratedPersistenceModel().fit(X[train_idx], y[train_idx])
    print(f"sigma-hat: {m_base.residual_std:.1f} s")
    mean_b, std_b = m_base.predict(X[test_idx])
    levels, obs_base = calibration_curve(y[test_idx], mean_b, std_b, levels=CONFIDENCE_LEVELS)
    dev_base = max(abs(o - l) for o, l in zip(obs_base, levels))
    print(f"observed: {[round(o,3) for o in obs_base]}  max dev: {dev_base:.3f}\n")

    print("=== Bias-corrected, drain-rate-bucketed (diagnosed from your real data) ===")
    m_new = BiasCorrectedBucketedModel(n_buckets=N_BUCKETS).fit(X[train_idx], y[train_idx])
    mean_n, std_n = m_new.predict(X[test_idx])
    levels, obs_new = calibration_curve(y[test_idx], mean_n, std_n, levels=CONFIDENCE_LEVELS)
    dev_new = max(abs(o - l) for o, l in zip(obs_new, levels))
    print(f"observed: {[round(o,3) for o in obs_new]}  max dev: {dev_new:.3f}\n")

    print(f"Improvement: max deviation {dev_base:.3f} -> {dev_new:.3f} "
          f"({'better' if dev_new < dev_base else 'WORSE -- do not use this result'})\n")

    print("--- Table IV values (bias-corrected model) ---")
    print("Nominal c :", "  ".join(f"{c:.2f}" for c in levels))
    print("Observed  :", "  ".join(f"{o:.2f}" for o in obs_new))
    print("\nLaTeX row:")
    print("Observed & " + " & ".join(f"{o:.2f}" for o in obs_new) + r" \\")

    # ---- comparison figure ----
    plt.rcParams.update({"font.family": "serif", "font.size": 11,
                          "axes.linewidth": 1.0, "figure.dpi": 200})
    fig, ax = plt.subplots(figsize=(5.0, 4.6))
    ax.plot([0, 1], [0, 1], linestyle=(0, (5, 3)), color="#888888",
             linewidth=1.2, label="Perfect calibration")
    ax.plot(levels, obs_base, marker="s", markersize=6, color="#a83232",
             linewidth=1.6, label=f"Global std (max dev {dev_base:.2f})")
    ax.plot(levels, obs_new, marker="o", markersize=6, color="#1a1a1a",
             linewidth=1.8, label=f"Bias-corrected (max dev {dev_new:.2f})")
    ax.set_xlim(0.45, 1.02); ax.set_ylim(0.45, 1.02)
    ax.set_xlabel("Nominal confidence"); ax.set_ylabel("Observed coverage")
    ax.set_title("Battery time-to-empty calibration:\nglobal vs. bias-corrected", fontsize=12, pad=10)
    ax.legend(loc="upper left", frameon=True, fontsize=8.5)
    ax.grid(True, linewidth=0.4, alpha=0.5)
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig("calibration_curve_final.pdf")
    fig.savefig("calibration_curve_final.png", dpi=300)
    print("\nWrote calibration_curve_final.pdf/.png")


if __name__ == "__main__":
    main()