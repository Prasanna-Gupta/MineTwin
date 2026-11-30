"""
experiments/make_figures.py
===========================
Builds Fig. 3 (closed-loop benefit across arms) and Fig. 4 (horizon-continuum
ablation) from the logged runs in experiments/results/, plus the paired
statistics table (Section VII-E) and the P2 false-action analysis.

Statistics: every comparison is PAIRED by seed against A0. For each metric
and arm we report mean(arm - A0) with a two-sided 95 % Student-t CI over the
n paired differences, a paired t-test p and a Wilcoxon signed-rank p.

    python -m experiments.make_figures
"""

import os
import sys
import json
import glob
from collections import defaultdict

import numpy as np
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.environ.get("RESULTS_DIR", os.path.join(ROOT, "experiments", "runs"))
OUT = os.environ.get("FIGURES_DIR", os.path.join(ROOT, "experiments", "figures"))
P2_WINDOW_S = 300.0                      # Table II s_i (native A1/A2 window)

INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
ARM_COLOR = {"A0": "#52514e", "A1": "#2a78d6", "A2": "#eb6834"}

METRICS = [   # key, label, transform
    ("coverage_pct",         "Fleet coverage (%)",            lambda r: r["coverage_pct"]),
    ("unplanned_depletions", "Unplanned depletions / run",     lambda r: r["unplanned_depletions"]),
    ("max_gap_s",            "Longest coverage gap (s)",       lambda r: r["max_gap_s"]),
    ("swaps",                "Battery swaps / run",            lambda r: r["unplanned_depletions"] + r["planned_swaps"]),
]

plt.rcParams.update({
    "font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"],
    "font.size": 7.5, "axes.titlesize": 7.5, "axes.labelsize": 7.5,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 6.5,
    "axes.linewidth": 0.6, "axes.edgecolor": INK2, "axes.labelcolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.major.width": 0.6,
    "ytick.major.width": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "savefig.dpi": 600, "pdf.fonttype": 42, "ps.fonttype": 42,
})


def load():
    runs = defaultdict(dict)                 # (arm, horizon) -> seed -> result
    for p in glob.glob(os.path.join(RES, "*", "result.json")):
        r = json.load(open(p))
        runs[(r["arm"], str(r["horizon"]))][r["seed"]] = r
    return runs


def paired(runs, key_arm, key_base, f):
    a, b = runs[key_arm], runs[key_base]
    seeds = sorted(set(a) & set(b))
    x = np.array([f(a[s]) for s in seeds], float)
    y = np.array([f(b[s]) for s in seeds], float)
    d = x - y
    n = len(d)
    mean_d = d.mean() if n else np.nan
    if n > 1 and d.std(ddof=1) > 0:
        half = stats.t.ppf(0.975, n - 1) * d.std(ddof=1) / np.sqrt(n)
        p_t = stats.ttest_rel(x, y).pvalue
        try:
            p_w = stats.wilcoxon(d).pvalue
        except ValueError:
            p_w = 1.0
    else:
        half, p_t, p_w = 0.0, 1.0, 1.0
    return dict(n=n, seeds=seeds, x=x, y=y, mean_x=x.mean() if n else np.nan,
                sd_x=x.std(ddof=1) if n > 1 else 0.0, mean_y=y.mean() if n else np.nan,
                d=mean_d, lo=mean_d - half, hi=mean_d + half, p_t=p_t, p_w=p_w)


def mean_ci(v):
    v = np.asarray(v, float)
    if len(v) < 2:
        return v.mean(), 0.0
    return v.mean(), stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / np.sqrt(len(v))


def fmt_p(p):
    return "p<0.001" if p < 0.001 else f"p={p:.3f}"


# ─────────────────────────────────────────────────────────────────────────────
def fig3(runs):
    base = ("A0", "native")
    fig, axes = plt.subplots(2, 2, figsize=(3.5, 3.15))
    for ax, (key, label, f) in zip(axes.flat, METRICS):
        a0 = [f(runs[base][s]) for s in sorted(runs[base])]
        m0, h0 = mean_ci(a0)
        pts = {"A0": (m0, m0 - h0, m0 + h0)}
        info = {}
        for arm in ("A1", "A2"):
            pr = paired(runs, (arm, "native"), base, f)
            info[arm] = pr
            pts[arm] = (m0 + pr["d"], m0 + pr["lo"], m0 + pr["hi"])
        # per-seed pairing lines (recessive)
        seeds = sorted(set(runs[base]) & set(runs[("A1", "native")]) & set(runs[("A2", "native")]))
        for s in seeds:
            ys = [f(runs[(arm, "native")][s]) for arm in ("A0", "A1", "A2")]
            ax.plot([0, 1, 2], ys, color=GRID, lw=0.6, zorder=1)
            ax.scatter([0, 1, 2], ys, s=3, color="#c3c2b7", zorder=2, linewidths=0)
        for i, arm in enumerate(("A0", "A1", "A2")):
            m, lo, hi = pts[arm]
            ax.errorbar(i, m, yerr=[[m - lo], [hi - m]], fmt="o", ms=4.2,
                        color=ARM_COLOR[arm], mec="white", mew=0.6, elinewidth=1.1,
                        capsize=2.2, capthick=1.1, zorder=4,
                        ls="none", alpha=0.55 if arm == "A0" else 1.0)
        # Δ annotation for A2 (A1 is identically 0 by construction)
        pr = info["A2"]
        ax.annotate(f"A2 Δ={pr['d']:+.2f} [{pr['lo']:+.2f}, {pr['hi']:+.2f}]",
                    xy=(0.99, 0.985), xycoords="axes fraction",
                    ha="right", va="top", fontsize=5.6, color=INK2)
        ax.set_xticks([0, 1, 2], ["A0", "A1", "A2"])
        ax.set_xlim(-0.45, 2.45)
        ax.set_title(label, loc="left", color=INK, pad=3)
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        lo_all = min(min(p[1] for p in pts.values()),
                     min(f(runs[(a, "native")][s]) for a in ("A0", "A1", "A2")
                         for s in runs[(a, "native")]))
        hi_all = max(max(p[2] for p in pts.values()),
                     max(f(runs[(a, "native")][s]) for a in ("A0", "A1", "A2")
                         for s in runs[(a, "native")]))
        pad = 0.22 * (hi_all - lo_all or 1.0)
        ax.set_ylim(lo_all - 0.05 * (hi_all - lo_all or 1.0), hi_all + pad)
    n = len(runs[base])
    fig.text(0.01, 0.005,
             f"n = {n} paired seeds. A1/A2 whiskers: 95% CI of the paired difference vs. A0, "
             "anchored at the A0 mean;\nA0 whisker (faded): 95% CI of its own mean. "
             "Grey lines: individual seeds.",
             fontsize=5.4, color=INK2, va="bottom")
    fig.tight_layout(rect=(0, 0.06, 1, 1), h_pad=0.9, w_pad=1.0)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(OUT, f"fig3_arms.{ext}"))
    plt.close(fig)


def fig4(runs, horizons):
    base = ("A0", "native")
    panels = [METRICS[0], METRICS[1]]
    fig, axes = plt.subplots(1, 2, figsize=(3.5, 1.85))
    for ax, (key, label, f) in zip(axes, panels):
        a0 = [f(runs[base][s]) for s in sorted(runs[base])]
        m0, h0 = mean_ci(a0)
        ax.axhspan(m0 - h0, m0 + h0, color=ARM_COLOR["A0"], alpha=0.12, lw=0, zorder=0)
        ax.axhline(m0, color=ARM_COLOR["A0"], lw=0.9, ls=(0, (4, 2)), zorder=1)
        hs, ms, los, his = [], [], [], []
        for h in horizons:
            k = ("A2", str(float(h)) if ("A2", str(float(h))) in runs else str(h))
            if k not in runs:
                continue
            pr = paired(runs, k, base, f)
            hs.append(h); ms.append(m0 + pr["d"])
            los.append(m0 + pr["lo"]); his.append(m0 + pr["hi"])
            if h == 0:
                zero = pr
        ax.fill_between(hs, los, his, color=ARM_COLOR["A2"], alpha=0.18, lw=0, zorder=2)
        ax.plot(hs, ms, color=ARM_COLOR["A2"], lw=1.4, marker="o", ms=3.6,
                mec="white", mew=0.5, zorder=3)
        if hs and hs[0] == 0:
            ax.plot([0], [ms[0]], marker="D", ms=5.2, mfc="white",
                    mec=ARM_COLOR["A2"], mew=1.2, zorder=5, ls="none")
            ax.annotate(f"h=0 vs A0: Δ={zero['d']:+.2f} [{zero['lo']:+.2f}, {zero['hi']:+.2f}]",
                        xy=(0.99, 0.985), xycoords="axes fraction", ha="right", va="top",
                        fontsize=5.4, color=INK2)
        ax.set_xlabel("Look-ahead horizon h (s), symlog")
        ax.set_title(label, loc="left", color=INK, pad=3)
        ax.set_xscale("symlog", linthresh=60, linscale=0.8)
        ax.set_xticks(hs, [f"{h:g}" for h in hs])
        ax.minorticks_off()
        ax.tick_params(axis="x", labelsize=6)
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        ax.margins(x=0.04)
        lo, hi = ax.get_ylim()
        ax.set_ylim(lo, hi + 0.18 * (hi - lo))   # headroom for the h=0 note
    handles = [plt.Line2D([], [], color=ARM_COLOR["A2"], lw=1.4, marker="o", ms=3.4),
               plt.Line2D([], [], color=ARM_COLOR["A0"], lw=0.9, ls=(0, (4, 2)))]
    fig.legend(handles, ["A2 at fixed h (band: 95% paired CI vs. A0)",
                         "A0 mean (band: 95% CI)"],
               loc="lower center", ncol=2, frameon=False, handlelength=1.8,
               bbox_to_anchor=(0.5, 0.0))
    fig.tight_layout(w_pad=1.2, rect=(0, 0.09, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(OUT, f"fig4_horizon.{ext}"))
    plt.close(fig)


def fig7(path):
    """Real-time overhead of the closed loop vs. truck count (data from
    measure_overhead.py). (a) mean tick, stacked by component; (b) the tail
    (p99 per component and total, log scale) — budget overruns live there."""
    rows = json.load(open(path))
    n = [r["trucks"] for r in rows]
    budget = 1000.0 / 15.0
    comp = [("baseline_ms", "Baseline (sim + telemetry)", "#52514e"),
            ("predictor_ms", "Predictor", "#2a78d6"),
            ("decision_ms", "Decision engine (P1 + P2)", "#eb6834")]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(3.5, 2.4))
    x = np.arange(len(n))
    bottom = np.zeros(len(n))
    for key, label, col in comp:
        v = np.array([r[key] for r in rows])
        a1.bar(x, v, 0.62, bottom=bottom, color=col, label=label,
               edgecolor="white", linewidth=0.5)
        bottom += v
    a1.axhline(budget, color=INK, lw=0.9, ls=(0, (4, 2)))
    a1.set_xticks(x, n)
    a1.set_xlabel("Truck count (20 towers)")
    a1.set_ylabel("Tick time (ms)")
    a1.set_title("(a) Mean per tick", loc="left", color=INK, pad=3)
    a1.set_ylim(0, max(budget, bottom.max()) * 1.18)
    a1.grid(axis="y", color=GRID, lw=0.5); a1.set_axisbelow(True)

    a2.plot(n, [r["total_max_ms"] for r in rows], color=INK, lw=1.0, ls=(0, (1, 1.2)),
            marker="o", ms=2.8, mfc="white", label="Total, worst tick")
    a2.plot(n, [r["total_p99_ms"] for r in rows], color=INK, lw=1.3, marker="o", ms=3.0,
            label="Total, p99")
    a2.plot(n, [r["decision_max_ms"] for r in rows], color="#eb6834", lw=1.1, marker="s",
            ms=2.8, label="Decision engine, worst tick")
    a2.plot(n, [r["predictor_p99_ms"] for r in rows], color="#2a78d6", lw=1.1, marker="^",
            ms=2.8, label="Predictor, p99")
    a2.axhline(budget, color=INK, lw=0.9, ls=(0, (4, 2)), label=f"{budget:.1f} ms budget (15 Hz)")
    a2.set_yscale("log")
    a2.set_xticks(n)
    a2.set_xlabel("Truck count (20 towers)")
    a2.set_title("(b) Tail per tick (log)", loc="left", color=INK, pad=3)
    a2.grid(axis="y", color=GRID, lw=0.5, which="major"); a2.set_axisbelow(True)
    h1, l1 = a1.get_legend_handles_labels()
    h2, l2 = a2.get_legend_handles_labels()
    fig.legend(h1 + h2, [s + " (mean)" for s in l1] + l2, loc="lower center", ncol=3,
               frameon=False, fontsize=5.4, handlelength=1.8, columnspacing=0.9,
               bbox_to_anchor=(0.5, 0.0))
    fig.tight_layout(w_pad=1.0, rect=(0, 0.17, 1, 1))
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(OUT, f"fig7_overhead.{ext}"))
    plt.close(fig)


# ─────────────────────────────────────────────────────────────────────────────
def false_actions(runs):
    """P2 decisions logged in A1 (never acted on) vs. what then happened in the
    identical trajectory: a would-be action is TRUE if that tower actually hit
    0 % within the P2 window; otherwise it is a FALSE action. Every logged
    decision is scored (decisions are already separated by the P2 cooldown)."""
    tp = fp = 0
    caught = missed = 0
    leads = []
    for s, r in runs[("A1", "native")].items():
        ev = r["events"]
        for tid in {e["tower"] for e in ev}:
            mine = sorted((e for e in ev if e["tower"] == tid), key=lambda e: e["t"])
            fires = [e["t"] for e in mine if e["type"] == "p2_fire"]
            deps = [e["t"] for e in mine if e["type"] == "unplanned_depletion"]
            for tf in fires:
                nxt = [d for d in deps if d >= tf]
                if nxt and nxt[0] - tf <= P2_WINDOW_S:
                    tp += 1
                else:
                    fp += 1
            for d in deps:
                prior = [tf for tf in fires if tf <= d]
                if prior and d - prior[-1] <= P2_WINDOW_S * 4:
                    caught += 1; leads.append(d - prior[-1])
                else:
                    missed += 1
    return dict(scored_decisions=tp + fp, true=tp, false=fp,
                false_action_rate=fp / max(1, tp + fp),
                depletions=caught + missed, depletions_with_prior_warning=caught,
                median_warning_lead_s=float(np.median(leads)) if leads else None)


def table(runs, horizons):
    base = ("A0", "native")
    keys = [("A0", "native"), ("A1", "native"), ("A2", "native"),
            ("A2_P1", "native"), ("A2_P2", "native")]
    for h in horizons:
        k = ("A2", str(float(h)))
        keys.append(k if k in runs else ("A2", str(h)))
    extra = [("outage_truck_s", "Outage (truck-s)", lambda r: r["outage_truck_s"]),
             ("tower_travel_km", "Tower travel (km)", lambda r: r["tower_travel_km"]),
             ("p2_fires", "P2 decisions", lambda r: r["p2_fires"])]
    rows = []
    for k in keys:
        if k not in runs:
            continue
        name = k[0] if k[1] == "native" else f"A2 (h={float(k[1]):g}s)"
        for key, label, f in METRICS + extra:
            pr = paired(runs, k, base, f)
            rows.append(dict(arm=name, metric=label, n=pr["n"],
                             mean=pr["mean_x"], sd=pr["sd_x"], delta=pr["d"],
                             ci_lo=pr["lo"], ci_hi=pr["hi"], p_t=pr["p_t"], p_w=pr["p_w"]))
    import csv
    with open(os.path.join(OUT, "paired_stats.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    lines = ["| Arm | Metric | n | Mean ± SD | Δ vs A0 [95% CI] | paired t | Wilcoxon |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['arm']} | {r['metric']} | {r['n']} | {r['mean']:.2f} ± {r['sd']:.2f} | "
                     f"{r['delta']:+.2f} [{r['ci_lo']:+.2f}, {r['ci_hi']:+.2f}] | "
                     f"{fmt_p(r['p_t'])} | {fmt_p(r['p_w'])} |")
    with open(os.path.join(OUT, "paired_stats.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return rows


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    os.makedirs(OUT, exist_ok=True)
    runs = load()
    from experiments.run_experiments import HORIZONS
    print({k: len(v) for k, v in sorted(runs.items())})
    fig3(runs)
    fig4(runs, HORIZONS)
    table(runs, HORIZONS)
    ov = os.path.join(OUT, "overhead.json")
    if os.path.exists(ov):
        fig7(ov)
    fa = false_actions(runs)
    with open(os.path.join(OUT, "p2_false_actions.json"), "w") as fh:
        json.dump(fa, fh, indent=1)
    print("false actions:", fa)
    print(open(os.path.join(OUT, "paired_stats.md"), encoding="utf-8").read())


if __name__ == "__main__":
    main()
