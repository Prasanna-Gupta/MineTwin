"""
battery_predictor.py — Time-to-empty forecaster for Section V.

SCOPE (updated): analytical/deterministic predictors only, per the
paper's "Analytical, not learned, predictors" assumption
(Section III-C). No gradient-based training, no neural network, no
Gaussian process fitting — everything here is computable directly from
the telemetry the twin already logs, so evaluation can start as soon as
your simulation produces telemetry, with no separate training-data
campaign or retraining cadence.

Two models are provided:

  PersistenceModel            — pure extrapolation of the current drain
                                 rate, no calibration.
  CalibratedPersistenceModel  — the same extrapolation, with an
                                 uncertainty band fit ONCE from a batch
                                 of logged (prediction, actual) residual
                                 pairs. "Fitting" here means computing a
                                 mean and standard deviation of past
                                 errors — ordinary statistics, not model
                                 training — and is what makes this the
                                 predictor Section V should report on.

Both expose the same interface consumed by decision_engine.py:

    model.fit(X, y)            # CalibratedPersistenceModel only; a no-op
                                # for PersistenceModel
    mean, std = model.predict(X)  # std feeds the candidacy constraint (Eq. 7)
"""

import numpy as np


FEATURE_ORDER = [
    "battery_pct", "drain_rate_pct_per_s", "n_served_trucks",
    "truck_transmit_power_w", "comm_radius_m", "is_moving", "idle_move_power_w",
]


def featdict_to_vector(feats: dict) -> np.ndarray:
    return np.array([feats[k] for k in FEATURE_ORDER], dtype=float)


def _persistence_point_estimate(X: np.ndarray) -> np.ndarray:
    """Seconds-to-empty from linear extrapolation of the current drain
    rate: battery_pct / drain_rate_pct_per_s. This is the closed-form
    calculation — no fitting of any kind.

    IMPORTANT: the result is capped at MAX_REALISTIC_TTE_S. Without this
    cap, any drain rate just barely above zero (e.g. 1e-8, which is not
    literally zero but is small enough that division blows up) produces
    a point estimate in the billions of seconds -- a physically
    meaningless number for a tower that is realistically just idle right
    now. Such rows would otherwise dodge the "< 1e8 = finite" filter
    used everywhere else in this file (fit(), predict()) because a
    number in the billions still looks "finite" to a naive check, and
    would then dominate every residual/calibration computation with
    garbage. The cap converts any point estimate above a physically
    sensible ceiling into the same 1e9 "effectively never" sentinel used
    for the truly-not-draining case, so both paths are filtered
    identically downstream.

    Adjust MAX_REALISTIC_TTE_S to whatever the slowest plausible real
    depletion time is for your platform (default: 24 hours). If your
    towers can legitimately take longer than that to deplete under some
    configuration, raise this value accordingly.
    """
    X = np.atleast_2d(X)
    MAX_REALISTIC_TTE_S = 24 * 3600  # 24 hours — adjust to your platform's real range
    battery_pct = X[:, FEATURE_ORDER.index("battery_pct")]
    rate = X[:, FEATURE_ORDER.index("drain_rate_pct_per_s")]
    rate_safe = np.where(rate > 1e-9, rate, 1e-9)
    raw = battery_pct / rate_safe
    unrealistic = (rate <= 1e-9) | (raw > MAX_REALISTIC_TTE_S)
    return np.where(unrealistic, 1e9, raw)


# ---------------------------------------------------------------------
# Model 1: Persistence, uncalibrated
# ---------------------------------------------------------------------
class PersistenceModel:
    """No fitting whatsoever. The uncertainty returned is a deliberately
    uninformative placeholder (scales with the prediction itself) so
    this variant is clearly distinguishable, in the calibration check
    of Section VIII-A, from the calibrated version below — this is the
    floor baseline, not the proposed predictor."""

    def fit(self, X, y=None):
        return self  # nothing to fit; present only for interface parity

    def predict(self, X):
        mean = _persistence_point_estimate(X)
        std = 0.5 * mean + 1.0  # wide, uninformative on purpose
        return mean, std


# ---------------------------------------------------------------------
# Model 2: Calibrated persistence — the proposed analytical predictor
# ---------------------------------------------------------------------
class CalibratedPersistenceModel:
    """
    Same point estimate as PersistenceModel, but the uncertainty band is
    fit once from logged residuals rather than guessed. "Fitting" is a
    single pass over a batch of (features, true_time_to_empty_s) pairs
    collected from your running simulation (see collect_telemetry.py):
    compute the residual of the persistence estimate against what
    actually happened, and use the residual's standard deviation as a
    constant uncertainty band. This is ordinary empirical calibration,
    not model training — there is no gradient descent, no iteration,
    and nothing to overfit.

    A single global std is the simplest workable choice and is what
    Section V should report calibration numbers for; if the calibration
    check (predictors/calibration.py) shows coverage is systematically
    off at low vs. high battery percentages, the natural next step is a
    residual std computed per battery-percentage bucket rather than one
    global value — noted here as the first thing to try if the single-
    band version doesn't calibrate well on your real data.
    """

    def __init__(self):
        self.residual_std = None  # set by fit()

    def fit(self, X, y):
        """X: feature rows: y: TRUE time-to-empty in seconds for each row
        (from collect_telemetry.py's battery_dataset.csv). Computes the
        residual std of the persistence point estimate against ground
        truth — one number, computed once."""
        point_estimate = _persistence_point_estimate(X)
        # ignore rows where the "effectively never" sentinel dominates,
        # since a residual against 1e9 is meaningless
        finite = point_estimate < 1e8
        residual = y[finite] - point_estimate[finite]
        self.residual_std = float(np.std(residual)) if finite.any() else 1.0
        return self

    def predict(self, X):
        if self.residual_std is None:
            raise RuntimeError(
                "CalibratedPersistenceModel.fit() must be called with "
                "logged residual data before predict() — see "
                "collect_telemetry.py for how to build the training set."
            )
        mean = _persistence_point_estimate(X)
        std = np.full_like(mean, self.residual_std)
        return mean, std


# ---------------------------------------------------------------------
# Model 3: Bucketed calibrated persistence — fixes battery-percentage-
# dependent miscalibration (Section V-B's pre-registered fallback)
# ---------------------------------------------------------------------
class BucketedCalibratedPersistenceModel:
    """
    Same point estimate as CalibratedPersistenceModel, but fits a
    SEPARATE residual std per bucket instead of one global value.

    IMPORTANT: buckets are formed on the PREDICTED TIME-TO-EMPTY
    (the point estimate T_e_hat itself), NOT on raw battery_pct.
    Empirically, battery_pct is only a weak proxy for what actually
    drives error scale: T_e_hat = battery_pct / drain_rate, so two rows
    can share the same battery_pct but have very different drain_rate
    (moving vs. idle tower, many vs. few served trucks) and therefore
    very different point estimates and error scales that a battery_pct
    bucket cannot distinguish. Bucketing directly on T_e_hat --- the
    quantity that actually determines how much room a linear
    extrapolation has to drift --- captures this correctly. This
    refinement is the practical outcome of testing Section V-B's
    pre-registered fallback (bucket by battery_pct) and finding it
    insufficient; bucketing by point estimate is the next natural
    variable to try once that's established, and is what this class
    does by default. Still just ordinary statistics -- one std per
    bucket, computed once, no iterative fit.
    """

    def __init__(self, n_buckets=5, min_bucket_size=30, bucket_on="point_estimate"):
        """
        bucket_on: "point_estimate" (recommended; buckets on T_e_hat) or
                   "battery_pct" (Section V-B's original fallback, kept
                   available for the direct before/after comparison).
        """
        if bucket_on not in ("point_estimate", "battery_pct"):
            raise ValueError("bucket_on must be 'point_estimate' or 'battery_pct'")
        self.n_buckets = n_buckets
        self.min_bucket_size = min_bucket_size
        self.bucket_on = bucket_on
        self.bucket_edges = None
        self.bucket_stds = None

    def _bucket_values(self, X, point_estimate):
        return point_estimate if self.bucket_on == "point_estimate" \
            else X[:, FEATURE_ORDER.index("battery_pct")]

    def fit(self, X, y):
        point_estimate = _persistence_point_estimate(X)
        finite = point_estimate < 1e8
        X_f, y_f, point_f = X[finite], y[finite], point_estimate[finite]
        bucket_vals = self._bucket_values(X_f, point_f)

        edges = np.unique(np.quantile(bucket_vals, np.linspace(0, 1, self.n_buckets + 1)))
        if len(edges) < 3:
            edges = np.array([bucket_vals.min(), bucket_vals.max()])
        self.bucket_edges = edges
        n_buckets = len(edges) - 1

        stds = np.full(n_buckets, np.nan)
        counts = np.zeros(n_buckets, dtype=int)
        for i in range(n_buckets):
            lo, hi = edges[i], edges[i + 1]
            mask = (bucket_vals >= lo) & (bucket_vals <= hi if i == n_buckets - 1
                                           else bucket_vals < hi)
            counts[i] = mask.sum()
            if counts[i] >= self.min_bucket_size:
                stds[i] = np.std(y_f[mask] - point_f[mask])

        if np.any(np.isnan(stds)):
            valid = np.where(~np.isnan(stds))[0]
            if len(valid) == 0:
                stds[:] = np.std(y_f - point_f)  # degenerate fallback: global std
            else:
                for i in np.where(np.isnan(stds))[0]:
                    stds[i] = stds[valid[np.argmin(np.abs(valid - i))]]

        self.bucket_stds = stds
        print(f"[BucketedCalibratedPersistenceModel bucket_on={self.bucket_on!r}] "
              f"{n_buckets} buckets (edges={np.round(edges,1).tolist()}), "
              f"counts={counts.tolist()}, stds={np.round(stds,1).tolist()}")
        return self

    def predict(self, X):
        if self.bucket_stds is None:
            raise RuntimeError("fit() must be called before predict().")
        mean = _persistence_point_estimate(X)
        bucket_vals = self._bucket_values(X, mean)
        idx = np.searchsorted(self.bucket_edges, bucket_vals, side="right") - 1
        idx = np.clip(idx, 0, len(self.bucket_stds) - 1)
        return mean, self.bucket_stds[idx]


# ---------------------------------------------------------------------
# Model 4: Bucketed persistence with BIAS correction — fixes both a
# systematic offset and heteroscedasticity, bucketed on drain rate
# ---------------------------------------------------------------------
class BiasCorrectedBucketedModel:
    """
    Corrects TWO separate problems that BucketedCalibratedPersistenceModel
    alone does not:

    1. VARIANCE that depends on drain_rate_pct_per_s specifically (not
       battery_pct, not the point estimate) -- diagnosed from real data
       via diagnose_residuals.py, where the drain_rate panel showed a
       sharp hyperbolic relationship consistent with T_e_hat =
       battery_pct / drain_rate amplifying rate-estimation noise when
       the denominator is small.

    2. BIAS: a nonzero mean residual (systematic over- or
       under-prediction), which NO amount of variance-only bucketing can
       fix, because the earlier models always centered their interval on
       the raw, uncorrected point estimate. If the point estimate itself
       is biased, the interval's center is wrong regardless of how well
       its width is calibrated. Diagnosed from a residual histogram with
       a long tail and a peak visibly off zero.

    Buckets are formed on drain_rate_pct_per_s; each bucket gets its own
    mean residual (the bias correction, added back to the point
    estimate) AND its own residual std (the variance correction), both
    computed once from the fit set -- still ordinary statistics, not an
    iterative model.
    """

    def __init__(self, n_buckets=5, min_bucket_size=30):
        self.n_buckets = n_buckets
        self.min_bucket_size = min_bucket_size
        self.bucket_edges = None
        self.bucket_bias = None
        self.bucket_stds = None

    def fit(self, X, y):
        point_estimate = _persistence_point_estimate(X)
        finite = point_estimate < 1e8
        X_f, y_f, point_f = X[finite], y[finite], point_estimate[finite]
        drain_rate = X_f[:, FEATURE_ORDER.index("drain_rate_pct_per_s")]

        edges = np.unique(np.quantile(drain_rate, np.linspace(0, 1, self.n_buckets + 1)))
        if len(edges) < 3:
            edges = np.array([drain_rate.min(), drain_rate.max()])
        self.bucket_edges = edges
        n_buckets = len(edges) - 1

        bias = np.full(n_buckets, np.nan)
        stds = np.full(n_buckets, np.nan)
        counts = np.zeros(n_buckets, dtype=int)
        for i in range(n_buckets):
            lo, hi = edges[i], edges[i + 1]
            mask = (drain_rate >= lo) & (drain_rate <= hi if i == n_buckets - 1
                                          else drain_rate < hi)
            counts[i] = mask.sum()
            if counts[i] >= self.min_bucket_size:
                resid = y_f[mask] - point_f[mask]
                bias[i] = np.mean(resid)   # bias correction (was ignored before)
                stds[i] = np.std(resid)    # variance correction

        for arr in (bias, stds):
            if np.any(np.isnan(arr)):
                valid = np.where(~np.isnan(arr))[0]
                fill = 0.0 if arr is bias else (np.std(y_f - point_f) if len(valid) == 0 else None)
                if len(valid) == 0:
                    arr[:] = fill
                else:
                    for i in np.where(np.isnan(arr))[0]:
                        arr[i] = arr[valid[np.argmin(np.abs(valid - i))]]

        self.bucket_bias, self.bucket_stds = bias, stds
        print(f"[BiasCorrectedBucketedModel] {n_buckets} buckets on drain_rate_pct_per_s "
              f"(edges={np.round(edges,4).tolist()})")
        print(f"  counts={counts.tolist()}")
        print(f"  bias  ={np.round(bias,1).tolist()}  (added back to the point estimate)")
        print(f"  stds  ={np.round(stds,1).tolist()}")
        return self

    def predict(self, X):
        if self.bucket_stds is None:
            raise RuntimeError("fit() must be called before predict().")
        point_estimate = _persistence_point_estimate(X)
        drain_rate = X[:, FEATURE_ORDER.index("drain_rate_pct_per_s")]
        idx = np.searchsorted(self.bucket_edges, drain_rate, side="right") - 1
        idx = np.clip(idx, 0, len(self.bucket_stds) - 1)
        mean = point_estimate + self.bucket_bias[idx]   # bias-corrected center
        return mean, self.bucket_stds[idx]


# ---------------------------------------------------------------------
# Model 5: Fleet-rate model with relative uncertainty
# ---------------------------------------------------------------------
class RelativeRateModel:
    """
    The instantaneous drain rate over a ~3 s window is extremely noisy
    (the bucketed persistence models see std of 200-2000 s and make
    P2 fire on healthy towers). In the logged data the *realised* mean
    drain, battery_pct / true_TTE, is nearly constant (~0.086 %/s,
    CV ~0.26) regardless of load. This model therefore uses
        mean = battery_pct / r0 ,  std = rel_std * mean
    with r0 and rel_std fit once on the training split (a median and a
    std of relative residuals; still plain statistics, no iterative fit).
    """

    def __init__(self):
        self.r0 = None
        self.bias = 0.0
        self.rel_std = None

    def fit(self, X, y):
        b = X[:, FEATURE_ORDER.index("battery_pct")]
        ok = (y > 1.0) & (b > 1.0) & (y < 1e8)
        self.r0 = float(np.median(b[ok] / y[ok]))
        rel = (y[ok] - b[ok] / self.r0) / (b[ok] / self.r0)
        self.bias = float(rel.mean())
        self.rel_std = float(rel.std())
        print(f"[RelativeRateModel] r0={self.r0:.4f} %/s  bias={self.bias:+.3f}  "
              f"rel_std={self.rel_std:.3f}")
        return self

    def predict(self, X):
        X = np.atleast_2d(X)
        b = X[:, FEATURE_ORDER.index("battery_pct")]
        mean = b / self.r0 * (1.0 + self.bias)
        return mean, np.maximum(self.rel_std * mean, 1.0)


# ---------------------------------------------------------------------
# Candidacy check consumed directly by decision_engine.py — Eq. (7)
# ---------------------------------------------------------------------
def prob_depletes_before(mean_ttE_s: float, std_ttE_s: float,
                          horizon_plus_service_s: float) -> float:
    """
    Pr[ T_e < h_i(f) + s_i ]  under a Gaussian assumption on T_e.
    Returns a probability in [0, 1]. This is exactly the left-hand side
    of the candidacy constraint (Eq. 7) in Section III-B. The Gaussian
    assumption is itself worth checking against your real residuals
    (Section VIII-A's calibration curve) — if residuals are visibly
    skewed, a log-normal assumption on T_e is the natural next step.
    """
    if std_ttE_s <= 1e-9:
        return 1.0 if mean_ttE_s < horizon_plus_service_s else 0.0
    from scipy.stats import norm
    z = (horizon_plus_service_s - mean_ttE_s) / std_ttE_s
    return float(norm.cdf(z))