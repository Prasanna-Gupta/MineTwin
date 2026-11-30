"""
calibration.py — Interval coverage check for Section VIII-A.

A model is "calibrated" at level alpha if, across many predictions, the
true value falls inside the model's stated (1-alpha) interval close to
(1-alpha) of the time. This is the quantity Section VIII-A reports for
both the battery and demand forecasters — it is what makes the
difference between "the model outputs a number called std" and "the
model's uncertainty is actually usable by the candidacy constraint in
Eq. (7)."
"""

import numpy as np
from scipy.stats import norm


def interval_coverage(y_true: np.ndarray, mean: np.ndarray, std: np.ndarray,
                       confidence: float = 0.90) -> float:
    """
    Fraction of true values falling inside the model's stated Gaussian
    confidence interval at the given confidence level. A well-calibrated
    model returns a value close to `confidence` itself; a value far from
    it (in either direction) means the reported std is not trustworthy
    and should not be fed into Eq. (7) as-is.
    """
    z = norm.ppf(0.5 + confidence / 2.0)
    lower = mean - z * std
    upper = mean + z * std
    inside = (y_true >= lower) & (y_true <= upper)
    return float(np.mean(inside))


def calibration_curve(y_true: np.ndarray, mean: np.ndarray, std: np.ndarray,
                       levels=(0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99)):
    """
    Returns (nominal_levels, observed_coverages) — the data Section
    VIII-A's calibration figure plots. A perfectly calibrated model
    traces the diagonal; systematic deviation above/below it is exactly
    what a reviewer will ask about, so this is worth plotting for every
    model variant (persistence, linear, GP, LSTM) before picking one for
    the main comparison.
    """
    observed = [interval_coverage(y_true, mean, std, c) for c in levels]
    return list(levels), observed
