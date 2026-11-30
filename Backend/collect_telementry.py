"""
collect_telemetry.py — Data collection for calibrating the analytical
predictors of Section V.

Both predictors (CalibratedPersistenceModel, KinematicExtrapolationForecaster)
are closed-form — there is no gradient-based training here, only a
one-time empirical calibration: log enough (features, realized outcome)
pairs to compute the residual statistics CalibratedPersistenceModel.fit()
needs, and to measure the extrapolation error of the kinematic demand
forecaster in the forecaster-swap ablation (Section VII-D). This is a
much shorter data-collection pass than a real ML training campaign would
need — a calibration sample, not a training set.

Per Section IV-C.1, this connects to the SAME WebSocket telemetry stream
a browser client uses — no privileged access — so calibration is against
exactly what the predictor sees at inference time in production.

Run this against your running spatial_server.py at an accelerated
sim-speed (mu > 1) for calibration-data collection ONLY, per Section
VII-B's rule that mu=1 is reserved for evaluation timing. Two labeled
datasets are written:

  battery_dataset.csv  — one row per (tower, tick), label = seconds until
                         that tower's battery_pct next reaches 0 (filled
                         in retroactively once it does).
  demand_dataset.csv    — one row per (truck, tick, horizon), label = the
                         node the truck actually occupied `horizon`
                         seconds later (filled in retroactively).

Both files are append-only CSV so a long-running collection session can
be interrupted and resumed.
"""

import asyncio
import csv
import json
import time
from collections import defaultdict, deque

import websockets

from predictors.features import BatteryFeatureTracker, truck_demand_features

WS_URL = "ws://localhost:8765"          # match your spatial_server.py
HORIZONS_S = [10, 30, 60, 120]          # demand-forecast horizons to label
BATTERY_CSV = "battery_dataset.csv"
DEMAND_CSV = "demand_dataset.csv"


async def collect():
    battery_tracker = BatteryFeatureTracker()
    # pending battery rows: tower_id -> list of (row_dict, features_at_time)
    # closed out (label filled) once that tower's battery_pct hits 0
    battery_open_rows = defaultdict(list)

    # pending demand rows: keyed by (truck_id, logged_at_s, horizon_s)
    # closed out once now_s >= logged_at_s + horizon_s
    demand_open_rows = deque()

    battery_file = open(BATTERY_CSV, "a", newline="")
    demand_file = open(DEMAND_CSV, "a", newline="")
    battery_writer = csv.writer(battery_file)
    demand_writer = csv.writer(demand_file)

    async with websockets.connect(WS_URL) as ws:
        node_positions = {}  # populated from the init payload

        async for raw in ws:
            msg = json.loads(raw)

            if msg["type"] == "init":
                node_positions = {name: tuple(coords[:2])
                                   for name, coords in msg["nodes"].items()}
                continue

            if msg["type"] != "telemetry":
                continue

            data = msg["data"]
            now_s = data.get("stats", {}).get("timestamp", time.time())

            # ---- battery samples ----
            for tw in data.get("towers", []):
                feats = battery_tracker.update(tw["id"], tw, now_s)
                battery_open_rows[tw["id"]].append((now_s, feats))
                if tw.get("battery_pct", 100) <= 0:
                    # close out every open row for this tower: label = time
                    # from that row's timestamp until NOW (depletion moment)
                    for logged_at, row_feats in battery_open_rows[tw["id"]]:
                        ttE_s = now_s - logged_at
                        battery_writer.writerow(
                            [tw["id"], logged_at] +
                            [row_feats[k] for k in row_feats] + [ttE_s]
                        )
                    battery_open_rows[tw["id"]].clear()
                    battery_file.flush()

            # ---- demand samples ----
            for truck in data.get("trucks", []):
                feats = truck_demand_features(truck)
                x, y, _z = truck.get("position", [0, 0, 0])
                for h in HORIZONS_S:
                    demand_open_rows.append(
                        (truck["id"], now_s, h, feats, (x, y))
                    )

            # close out any demand rows whose horizon has now elapsed
            still_open = deque()
            for truck_id, logged_at, h, feats, _origin_xy in demand_open_rows:
                if now_s >= logged_at + h:
                    # find this truck's CURRENT position -> realized node
                    cur = next((t for t in data.get("trucks", [])
                                if t["id"] == truck_id), None)
                    if cur is not None:
                        cx, cy, _ = cur.get("position", [0, 0, 0])
                        realized_node = min(
                            node_positions,
                            key=lambda n: (node_positions[n][0]-cx)**2 +
                                          (node_positions[n][1]-cy)**2,
                        ) if node_positions else None
                        demand_writer.writerow(
                            [truck_id, logged_at, h] +
                            [feats[k] for k in feats] + [realized_node]
                        )
                else:
                    still_open.append((truck_id, logged_at, h, feats, _origin_xy))
            demand_open_rows.clear()
            demand_open_rows.extend(still_open)
            demand_file.flush()


if __name__ == "__main__":
    print(f"Connecting to {WS_URL} — run spatial_server.py at mu>1 for data "
          f"generation only (never during an evaluation run, per Section VII-B).")
    print(f"Writing {BATTERY_CSV} and {DEMAND_CSV} (append mode).")
    asyncio.run(collect())