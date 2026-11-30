"""
fit_and_plot_calibration_v2.py — Same pipeline as fit_and_plot_calibration.py,
but fits BOTH CalibratedPersistenceModel (global std) and
BucketedCalibratedPersistenceModel (per-battery-percentage-bucket std),
and plots them together so you can see whether bucketing actually helps
on YOUR real data before committing to it in the paper.

USAGE
-----
    python fit_and_plot_calibration_v2.py battery_dataset.csv

Requires the updated predictors/battery_predictor.py (with
BucketedCalibratedPersistenceModel added) importable from this directory.
"""

import sys
import csv
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from predictors.battery_predictor import (
    CalibratedPersistenceModel, BucketedCalibratedPersistenceModel, FEATURE_ORDER,
)
from predictors.calibration import calibration_curve

CONFIDENCE_LEVELS = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)
MIN_ROWS_WARN = 200
N_BUCKETS = 5  # try 3 or 7 too if you want to see the tradeoff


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
        print("Usage: python fit_and_plot_calibration_v2.py battery_dataset.csv")
        sys.exit(1)

    rows = load_battery_csv(sys.argv[1])
    n_total = len(rows)
    print(f"Loaded {n_total} rows from {sys.argv[1]}")
    rows = [(f, y) for f, y in rows if y < 1e8]
    n_valid = len(rows)
    print(f"{n_valid} rows after dropping non-depleting samples")
    if n_valid < MIN_ROWS_WARN:
        print(f"WARNING: only {n_valid} usable rows (<{MIN_ROWS_WARN}); "
              "both models' std estimates may be noisy.")

    X = np.array([f for f, _ in rows])
    y = np.array([t for _, t in rows])

    rng = np.random.default_rng(0)
    idx = rng.permutation(n_valid)
    n_train = int(0.8 * n_valid)
    train_idx, test_idx = idx[:n_train], idx[n_train:]
    print(f"Split: {len(train_idx)} fit / {len(test_idx)} held-out\n")

    print("=== Global std (CalibratedPersistenceModel) ===")
    m_global = CalibratedPersistenceModel().fit(X[train_idx], y[train_idx])
    print(f"sigma-hat: {m_global.residual_std:.1f} s")
    mean_g, std_g = m_global.predict(X[test_idx])
    levels, obs_global = calibration_curve(y[test_idx], mean_g, std_g,
                                            levels=CONFIDENCE_LEVELS)
    print("observed:", [round(o, 3) for o in obs_global])
    dev_global = max(abs(o - l) for o, l in zip(obs_global, levels))
    print(f"max |deviation from diagonal|: {dev_global:.3f}\n")

    print(f"=== Bucketed std ({N_BUCKETS} buckets, bucket_on='point_estimate') ===")
    m_bucket = BucketedCalibratedPersistenceModel(n_buckets=N_BUCKETS,
                                                    bucket_on="point_estimate").fit(X[train_idx], y[train_idx])
    mean_b, std_b = m_bucket.predict(X[test_idx])
    levels, obs_bucket = calibration_curve(y[test_idx], mean_b, std_b,
                                            levels=CONFIDENCE_LEVELS)
    print("observed:", [round(o, 3) for o in obs_bucket])
    dev_bucket = max(abs(o - l) for o, l in zip(obs_bucket, levels))
    print(f"max |deviation from diagonal|: {dev_bucket:.3f}\n")

    better = "bucketed" if dev_bucket < dev_global else "global"
    print(f"--> {better} std has lower max deviation "
          f"({min(dev_bucket, dev_global):.3f} vs {max(dev_bucket, dev_global):.3f}) "
          f"on THIS data. Use whichever wins here as the Section V-C result; "
          f"report both numbers either way -- that comparison IS the finding.")

    print("\n--- Table IV values (whichever model you choose to report) ---")
    print("Nominal c :", "  ".join(f"{c:.2f}" for c in levels))
    chosen = obs_bucket if better == "bucketed" else obs_global
    print("Observed  :", "  ".join(f"{o:.2f}" for o in chosen))
    print("\nLaTeX row:")
    print("Observed & " + " & ".join(f"{o:.2f}" for o in chosen) + r" \\")

    # ---- comparison figure ----
    plt.rcParams.update({"font.family": "serif", "font.size": 11,
                          "axes.linewidth": 1.0, "figure.dpi": 200})
    fig, ax = plt.subplots(figsize=(5.0, 4.6))
    ax.plot([0, 1], [0, 1], linestyle=(0, (5, 3)), color="#888888",
             linewidth=1.2, label="Perfect calibration")
    ax.plot(levels, obs_global, marker="s", markersize=6, color="#a83232",
             linewidth=1.6, label=f"Global std (max dev {dev_global:.2f})")
    ax.plot(levels, obs_bucket, marker="o", markersize=6, color="#1a1a1a",
             linewidth=1.8, label=f"Bucketed std (max dev {dev_bucket:.2f})")
    ax.set_xlim(0.45, 1.02); ax.set_ylim(0.45, 1.02)
    ax.set_xlabel("Nominal confidence"); ax.set_ylabel("Observed coverage")
    ax.set_title("Battery time-to-empty calibration:\nglobal vs. bucketed std", fontsize=12, pad=10)
    ax.legend(loc="upper left", frameon=True, fontsize=8.5)
    ax.grid(True, linewidth=0.4, alpha=0.5)
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig("calibration_curve_comparison.pdf")
    fig.savefig("calibration_curve_comparison.png", dpi=300)
    print("\nWrote calibration_curve_comparison.pdf/.png (both models, real data).")


if __name__ == "__main__":
    main()