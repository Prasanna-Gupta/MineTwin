"""
diagnose_residuals.py — Find out what ACTUALLY drives residual
magnitude in your real battery_dataset.csv, instead of guessing.

This does not propose a fix. It measures, on your real data:
  1. The raw residual distribution (skew, heavy tails, sign bias)
  2. Spearman correlation between |residual| and every candidate
     feature (including the point estimate itself)
  3. A per-feature bucket table showing how residual std actually
     varies across that feature's range

Use the output to decide what to bucket on next -- or whether bucketing
on any single feature is the right approach at all.

USAGE
-----
    python diagnose_residuals.py battery_dataset.csv
"""

import sys
import csv
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.stats import spearmanr, skew, kurtosis

from predictors.battery_predictor import FEATURE_ORDER, _persistence_point_estimate

CANDIDATE_FEATURES = FEATURE_ORDER + ["point_estimate"]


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
        print("Usage: python diagnose_residuals.py battery_dataset.csv")
        sys.exit(1)

    rows = load_battery_csv(sys.argv[1])
    rows = [(f, y) for f, y in rows if y < 1e8]
    n = len(rows)
    print(f"{n} usable rows\n")
    if n < 200:
        print("WARNING: small sample -- treat everything below as tentative.")

    X = np.array([f for f, _ in rows])
    y = np.array([t for _, t in rows])
    point_est = _persistence_point_estimate(X)

    # Same "finite" filter CalibratedPersistenceModel.fit() already uses
    # internally -- without it, any row whose point estimate hit the
    # sentinel (not realistically draining) corrupts every statistic
    # below with a residual in the billions.
    finite = point_est < 1e8
    n_dropped = len(X) - finite.sum()
    if n_dropped > 0:
        print(f"Dropping {n_dropped} row(s) with unrealistic point estimates "
              f"(near-zero drain rate) before computing residual statistics.\n")
    X, y, point_est = X[finite], y[finite], point_est[finite]
    residual = y - point_est
    n = len(X)  # recompute after dropping unrealistic point estimates

    # ---- 1. Raw residual distribution shape ----
    print("=== Residual distribution (y_true - point_estimate) ===")
    print(f"mean:     {np.mean(residual):10.2f}  "
          f"(should be near 0 if the point estimate is unbiased)")
    print(f"median:   {np.median(residual):10.2f}")
    print(f"std:      {np.std(residual):10.2f}")
    print(f"skew:     {skew(residual):10.2f}  "
          f"(0 = symmetric; >0 = long right tail; <0 = long left tail)")
    print(f"kurtosis: {kurtosis(residual):10.2f}  "
          f"(0 = Gaussian-like tails; >0 = heavier tails than Gaussian)")
    print(f"fraction positive (true > predicted): {np.mean(residual > 0):.2f}")
    print()

    # ---- 2. Which feature actually correlates with |residual| ----
    print("=== Spearman correlation: |residual| vs. each candidate feature ===")
    print("(rank correlation -- catches monotonic, not just linear, relationships)")
    abs_resid = np.abs(residual)
    correlations = []
    for i, name in enumerate(FEATURE_ORDER):
        if np.std(X[:, i]) < 1e-9:
            correlations.append((name, 0.0, None))  # constant in this dataset
            continue
        rho, p = spearmanr(X[:, i], abs_resid)
        correlations.append((name, rho, p))
    rho_pe, p_pe = spearmanr(point_est, abs_resid)
    correlations.append(("point_estimate", rho_pe, p_pe))

    correlations.sort(key=lambda t: -abs(t[1]))
    for name, rho, p in correlations:
        flag = "  <-- strongest" if name == correlations[0][0] else ""
        if p is None:
            print(f"  {name:26s} constant in this dataset -- no signal possible{flag}")
        else:
            sig = "significant" if p < 0.01 else "not significant"
            print(f"  {name:26s} rho={rho:+.3f}  p={p:.2e}  ({sig}){flag}")
    print()

    # ---- 3. Bucket table for the two strongest candidates ----
    top_two = [c[0] for c in correlations[:2]]
    for name in top_two:
        vals = point_est if name == "point_estimate" else X[:, FEATURE_ORDER.index(name)]
        print(f"=== Residual std by quintile of '{name}' ===")
        edges = np.quantile(vals, np.linspace(0, 1, 6))
        for i in range(5):
            lo, hi = edges[i], edges[i + 1]
            mask = (vals >= lo) & (vals <= hi if i == 4 else vals < hi)
            if mask.sum() > 0:
                print(f"  [{lo:10.1f}, {hi:10.1f})  n={mask.sum():5d}  "
                      f"resid_std={np.std(residual[mask]):8.1f}  "
                      f"resid_mean={np.mean(residual[mask]):8.1f}")
        print()

    # ---- 4. Plots ----
    fig, axes = plt.subplots(2, 4, figsize=(16, 7))
    axes = axes.flatten()

    axes[0].hist(residual, bins=60, color="#333333")
    axes[0].axvline(0, color="red", linestyle="--", linewidth=1)
    axes[0].set_title("Residual histogram")
    axes[0].set_xlabel("y_true - point_estimate (s)")

    for i, name in enumerate(CANDIDATE_FEATURES[:7]):
        ax = axes[i + 1]
        vals = point_est if name == "point_estimate" else X[:, FEATURE_ORDER.index(name)]
        # subsample for scatter if huge, so the plot stays readable
        if n > 3000:
            idx = np.random.default_rng(0).choice(n, 3000, replace=False)
        else:
            idx = np.arange(n)
        ax.scatter(vals[idx], abs_resid[idx], s=4, alpha=0.3, color="#1a1a1a")
        ax.set_title(name, fontsize=10)
        ax.set_xlabel(name)
        ax.set_ylabel("|residual|")

    fig.suptitle("Residual diagnostics: what actually drives error magnitude?", fontsize=13)
    fig.tight_layout()
    fig.savefig("residual_diagnostics.png", dpi=200)
    print("Wrote residual_diagnostics.png -- 7 scatter plots + 1 histogram, "
          "one panel per candidate feature.")
    print("\nLook for: which scatter plot shows |residual| clearly growing (or "
          "shrinking) as the x-axis increases. That's your real bucketing "
          "variable -- not necessarily whichever had the highest Spearman rho "
          "above, since rho only catches MONOTONIC relationships, not more "
          "complex patterns (e.g. U-shapes) a scatter plot would reveal instead.")


if __name__ == "__main__":
    main()