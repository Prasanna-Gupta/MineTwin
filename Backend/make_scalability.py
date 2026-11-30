"""
Figure: Server tick time and client FPS vs. truck count (20 towers).

HOW TO USE
----------
1. Run your backend with the perf-counter logging shown in log_snippet.py
   (bottom of this file) for each truck count in TRUCK_COUNTS, at 20 towers.
2. Replace the TICK_MS_* and FPS_* arrays below with your measured values.
3. Re-run this script. That's it -- axes, styling, and the budget line
   are already set up to match the report's figure caption.

The values currently in this file are PLACEHOLDERS so the figure has the
right shape before real data exists. They are clearly labelled as such in
the figure itself (watermark) so nobody mistakes them for real results.
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

# ----------------------------------------------------------------------
# DATA -- replace these four arrays with your measured numbers.
# ----------------------------------------------------------------------
TRUCK_COUNTS = [1, 10, 20, 30, 40, 50]     # x-axis, at 20 towers
IS_PLACEHOLDER = True                       # set False once real data is in

# Placeholder tick time (ms): modest baseline + mild growth, consistent with
# the spatial-hash/grid-cache optimisations staying sub-linear in the report.
TICK_MS_PLACEHOLDER = [8.5, 14.2, 21.0, 29.5, 39.0, 49.5]

# Placeholder client FPS: stays pinned near 60 because of frame interpolation,
# only easing off if tick time approaches the network budget.
FPS_PLACEHOLDER = [60, 60, 60, 59, 58, 56]

TICK_MS = TICK_MS_PLACEHOLDER
FPS = FPS_PLACEHOLDER

NETWORK_TICK_HZ = 15
BUDGET_MS = 1000.0 / NETWORK_TICK_HZ   # 66.7 ms

# ----------------------------------------------------------------------
# STYLE -- IEEE-friendly: serif font, greyscale-safe, thin lines
# ----------------------------------------------------------------------
plt.rcParams.update({
    "font.family": "serif",
    "font.size": 11,
    "axes.linewidth": 1.0,
    "figure.dpi": 200,
})

fig, ax1 = plt.subplots(figsize=(6.6, 4.2))

color_tick = "#1a1a1a"
color_fps = "#8a1c1c"

# tick time, left axis
l1, = ax1.plot(TRUCK_COUNTS, TICK_MS, marker="o", markersize=5.5,
                color=color_tick, linewidth=1.8, label="Server tick time (ms)")
ax1.set_xlabel("Truck count (20 towers)")
ax1.set_ylabel("Server tick time (ms)", color=color_tick)
ax1.tick_params(axis="y", labelcolor=color_tick)
ax1.set_xticks(TRUCK_COUNTS)
ax1.set_ylim(0, max(BUDGET_MS, max(TICK_MS)) * 1.25)
ax1.grid(True, linewidth=0.4, alpha=0.5)

# budget line
budget = ax1.axhline(BUDGET_MS, color=color_tick, linewidth=1.2,
                      linestyle=(0, (5, 3)))
ax1.text(TRUCK_COUNTS[-1], BUDGET_MS - max(TICK_MS) * 0.05,
          f"tick budget = {BUDGET_MS:.1f} ms @ {NETWORK_TICK_HZ} Hz",
          fontsize=9.5, color=color_tick, va="top", ha="right")

# FPS, right axis
ax2 = ax1.twinx()
l2, = ax2.plot(TRUCK_COUNTS, FPS, marker="s", markersize=5.5,
                color=color_fps, linewidth=1.8, linestyle="--",
                label="Client FPS")
ax2.set_ylabel("Client FPS", color=color_fps)
ax2.tick_params(axis="y", labelcolor=color_fps)
ax2.set_ylim(0, 70)
ax2.yaxis.set_major_locator(mticker.MultipleLocator(10))

# legend (combine both axes)
lines = [l1, l2, budget]
labels = ["Server tick time (ms)", "Client FPS", "Tick budget"]
ax1.legend(lines, labels, loc="lower right", frameon=True, fontsize=9.5)

plt.title("Scalability: tick time and frame rate vs. fleet size",
          fontsize=12, pad=10)

if IS_PLACEHOLDER:
    fig.text(0.5, 0.5, "PLACEHOLDER DATA\nreplace before submission",
              fontsize=22, color="#cc3333", alpha=0.28, rotation=28,
              ha="center", va="center", weight="bold")

fig.tight_layout()
fig.savefig("scalability.pdf")
fig.savefig("scalability.png", dpi=300)
print("wrote scalability.pdf and scalability.png")