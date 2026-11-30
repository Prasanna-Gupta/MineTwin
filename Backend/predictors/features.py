"""
features.py — Feature extraction for the battery and demand predictors.

These features are derived directly from the telemetry schema documented
in Section IV-A of the paper (per-truck and per-tower fields already
broadcast at 15-20 Hz) plus the physical constants from config.py that
the path-loss / battery model (Section III-A.2) already uses. Nothing
here reads privileged internal simulation state — every feature is
computable from the same telemetry a browser client receives, which is
the constraint Section IV-C.1 (Predictor Placement) commits to.

You will need to adjust the exact dict/attribute access below to match
your live telemetry schema field names if they differ from what's
documented in the paper (e.g., `tw["battery_pct"]` vs `tw.battery_pct`).
"""

import math
from collections import deque, defaultdict

# ---------------------------------------------------------------------
# Physical constants (mirror config.py — keep these in sync with your
# actual config.py rather than hand-copying values twice in your repo;
# this duplication exists here only so the module is self-contained).
# ---------------------------------------------------------------------
P0_W = 5.0          # reference transmit power (W)
D0_M = 80.0         # reference distance (m)
PATH_LOSS_GAMMA = 2.5
IDLE_POWER_W = 3.0   # adjust to match your MOVE_POWER/IDLE_POWER config
MOVE_POWER_W = 4.0


def path_loss_power(distance_m: float) -> float:
    """P_tx(d) = P0 * (d/D0)^gamma — Eq. in Section III-A.2."""
    if distance_m <= 0:
        return 0.0
    return P0_W * (distance_m / D0_M) ** PATH_LOSS_GAMMA


# =======================================================================
# BATTERY TIME-TO-EMPTY FEATURES  (per tower, per tick)
# =======================================================================
class BatteryFeatureTracker:
    """
    Maintains a short rolling history per tower so we can compute
    trend/derivative features (recent drain rate) in addition to the
    instantaneous features the power model itself exposes.

    Usage:
        tracker = BatteryFeatureTracker()
        feats = tracker.update(tower_id, tower_telemetry, now_s)
    """

    def __init__(self, history_len: int = 30):
        self.history_len = history_len
        self._history = defaultdict(lambda: deque(maxlen=history_len))

    def update(self, tower_id, tw: dict, now_s: float) -> dict:
        """
        tw: the tower's telemetry dict for this tick, expected to carry
            at least: battery_pct, connected_trucks (list of {id,dist_m}),
            comm_radius_m, is_moving, active.
        Returns a flat feature dict suitable for the analytical predictors
        in battery_predictor.py.
        """
        hist = self._history[tower_id]
        hist.append((now_s, tw.get("battery_pct", 0.0)))

        # recent drain rate (%/s), from the oldest and newest samples we have
        if len(hist) >= 2:
            (t0, p0), (t1, p1) = hist[0], hist[-1]
            dt = max(1e-6, t1 - t0)
            drain_rate_pct_per_s = (p0 - p1) / dt   # positive = draining
        else:
            drain_rate_pct_per_s = 0.0

        connected = tw.get("connected_trucks", []) or []
        n_served = len(connected)
        truck_power = sum(path_loss_power(c.get("dist_m", 0.0)) for c in connected)

        return {
            "battery_pct": tw.get("battery_pct", 0.0),
            "drain_rate_pct_per_s": drain_rate_pct_per_s,
            "n_served_trucks": n_served,
            "truck_transmit_power_w": truck_power,
            "comm_radius_m": tw.get("comm_radius_m", 0.0),
            "is_moving": float(bool(tw.get("is_moving", False))),
            "idle_move_power_w": MOVE_POWER_W if tw.get("is_moving") else IDLE_POWER_W,
        }

    @staticmethod
    def naive_persistence_ttE(feats: dict) -> float:
        """Persistence baseline: extrapolate current drain rate linearly.
        Returns predicted seconds-to-empty, or +inf if not currently draining."""
        rate = feats["drain_rate_pct_per_s"]
        if rate <= 1e-9:
            return float("inf")
        return feats["battery_pct"] / rate


# =======================================================================
# DEMAND FORECAST FEATURES  (per truck, per tick)
# =======================================================================
def truck_demand_features(truck: dict) -> dict:
    """
    truck: telemetry dict for one truck, expected fields per Section IV-A:
        position [x,y,z], heading_deg, speed_kmh, loaded, op_state.
    These are exactly the fields a browser client already receives —
    no privileged access, consistent with Section IV-C.1.
    """
    x, y, z = truck.get("position", [0.0, 0.0, 0.0])
    heading_rad = math.radians(truck.get("heading_deg", 0.0))
    speed_ms = truck.get("speed_kmh", 0.0) / 3.6
    return {
        "x": x, "y": y,
        "vx": speed_ms * math.cos(heading_rad),
        "vy": speed_ms * math.sin(heading_rad),
        "speed_ms": speed_ms,
        "loaded": float(bool(truck.get("loaded", False))),
        "op_state_going": float(truck.get("op_state") == "GOING_TO_ENDPOINT"),
        "op_state_returning": float(truck.get("op_state") == "RETURNING_TO_START"),
    }


def declared_intent_node(truck: dict, dispatcher_assignments: dict):
    """
    The privileged upper-bound baseline (Section IV-C.1): reads the
    dispatcher's already-decided target node for this truck directly,
    rather than inferring it from telemetry. `dispatcher_assignments`
    should map truck_id -> target_node_name, read from the simulation
    core's internal state (NOT from the public telemetry stream) —
    this is the one place in the whole pipeline that intentionally
    breaks the "predictor sees only what a client sees" rule, and it
    must only ever be used for the model-swap ablation (Section VII-D.3),
    never for the proposed method itself.
    """
    return dispatcher_assignments.get(truck.get("id"))
