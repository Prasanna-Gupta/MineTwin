"""
fit_and_plot_calibration.py — The full real pipeline: reads your actual
battery_dataset.csv (written by collect_telemetry.py), fits
CalibratedPersistenceModel on a training split, computes calibration on
a held-out split, and produces both the real Fig. 2 and the real
Table IV values -- ready to paste into paper.tex.

USAGE
-----
    python fit_and_plot_calibration.py battery_dataset.csv

Requires: numpy, scipy, matplotlib, and the predictors/ package
(from predictors_and_decision_engine.zip) importable from this
directory.

WHAT THIS DOES NOT DO
----------------------
It does not generate, simulate, or invent any data. If your CSV has too
few rows, or too few completed depletion cycles, this script will tell
you so explicitly rather than silently producing a smooth-looking curve
from too little evidence.
"""

import sys
import csv
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from predictors.battery_predictor import CalibratedPersistenceModel, FEATURE_ORDER
from predictors.calibration import calibration_curve

CONFIDENCE_LEVELS = (0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)  # matches Table IV exactly
MIN_ROWS_WARN = 200  # below this, the fitted std is likely noisy -- warn, don't block


def load_battery_csv(path):
    """
    Column order, exactly as written by collect_telemetry.py:
        tower_id, logged_at_s, <FEATURE_ORDER columns...>, ttE_s
    """
    rows = []
    with open(path, newline="") as f:
        for row in csv.reader(f):
            if len(row) != 2 + len(FEATURE_ORDER) + 1:
                continue  # skip malformed / partial lines
            feats = [float(v) for v in row[2:2 + len(FEATURE_ORDER)]]
            ttE = float(row[-1])
            rows.append((feats, ttE))
    return rows


def main():
    if len(sys.argv) != 2:
        print("Usage: python fit_and_plot_calibration.py battery_dataset.csv")
        sys.exit(1)

    rows = load_battery_csv(sys.argv[1])
    n_total = len(rows)
    print(f"Loaded {n_total} rows from {sys.argv[1]}")
    if n_total == 0:
        print("No valid rows found -- check that collect_telemetry.py actually "
              "logged data (battery_dataset.csv should be non-empty and each "
              "row should have "
              f"{2 + len(FEATURE_ORDER) + 1} comma-separated fields).")
        sys.exit(1)

    # Drop the "effectively never draining" sentinel rows (ttE >= 1e8) --
    # these carry no calibration information about real depletion behavior.
    rows = [(f, y) for f, y in rows if y < 1e8]
    n_valid = len(rows)
    print(f"{n_valid} rows after dropping non-depleting samples")
    if n_valid < MIN_ROWS_WARN:
        print(f"WARNING: only {n_valid} usable rows (<{MIN_ROWS_WARN}). "
              "The fitted residual std, and therefore the calibration curve "
              "below, is likely noisy. Consider collecting more depletion "
              "cycles before treating this as the final figure.")

    X = np.array([f for f, _ in rows])
    y = np.array([t for _, t in rows])

    # Fixed 80/20 split, shuffled once with a fixed seed for reproducibility.
    rng = np.random.default_rng(0)
    idx = rng.permutation(n_valid)
    n_train = int(0.8 * n_valid)
    train_idx, test_idx = idx[:n_train], idx[n_train:]
    print(f"Split: {len(train_idx)} fit / {len(test_idx)} held-out")

    model = CalibratedPersistenceModel().fit(X[train_idx], y[train_idx])
    print(f"Fitted residual std (sigma-hat): {model.residual_std:.3f} s")

    mean_pred, std_pred = model.predict(X[test_idx])
    y_true = y[test_idx]

    levels, observed = calibration_curve(y_true, mean_pred, std_pred,
                                          levels=CONFIDENCE_LEVELS)

    # ---- Table IV values, ready to paste into paper.tex ----
    print("\n--- Table IV values (replace the [V] cells) ---")
    print("Nominal c :", "  ".join(f"{c:.2f}" for c in levels))
    print("Observed  :", "  ".join(f"{o:.2f}" for o in observed))
    print("\nLaTeX row (paste over the 'Observed & [V] & [V] & ...' line):")
    print("Observed & " + " & ".join(f"{o:.2f}" for o in observed) + r" \\")

    # ---- Figure, identical layout to the paper's Fig. 2 spec ----
    plt.rcParams.update({
        "font.family": "serif", "font.size": 11,
        "axes.linewidth": 1.0, "figure.dpi": 200,
    })
    fig, ax = plt.subplots(figsize=(4.6, 4.2))
    ax.plot([0, 1], [0, 1], linestyle=(0, (5, 3)), color="#888888",
             linewidth=1.2, label="Perfect calibration")
    ax.plot(levels, observed, marker="o", markersize=6, color="#1a1a1a",
             linewidth=1.8, label="Battery predictor")
    ax.set_xlim(0.45, 1.02)
    ax.set_ylim(0.45, 1.02)
    ax.set_xlabel("Nominal confidence")
    ax.set_ylabel("Observed coverage")
    ax.set_title("Battery time-to-empty calibration", fontsize=12, pad=10)
    ax.legend(loc="upper left", frameon=True, fontsize=9.5)
    ax.grid(True, linewidth=0.4, alpha=0.5)
    ax.set_aspect("equal")
    fig.tight_layout()
    fig.savefig("calibration_curve.pdf")
    fig.savefig("calibration_curve.png", dpi=300)
    print("\nWrote calibration_curve.pdf and calibration_curve.png "
          "(real data, no watermark).")


if __name__ == "__main__":
    main()