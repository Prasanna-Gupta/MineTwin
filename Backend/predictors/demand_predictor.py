"""
demand_predictor.py — Fleet demand forecaster for Section V and the
forecaster-swap ablation (Section VII-D).

SCOPE (updated): no learned classifier. All three forecasters are
computable directly from telemetry, with no training data, no neural
network, and no fitting step beyond simple arithmetic — consistent with
the paper's "Analytical, not learned, predictors" assumption
(Section III-C).

  1. CurrentPositionForecaster       — the h=0 / reactive baseline (Assumption 1).
  2. DeclaredIntentForecaster        — the privileged upper bound (Section IV-C.1).
  3. KinematicExtrapolationForecaster — the proposed analytical method:
                                        project current position forward
                                        by current velocity times horizon,
                                        snap to nearest road node.

All three implement the same interface used by decision_engine.py:

    forecaster.predict_node(truck_telemetry, horizon_s) -> node_name (str)

which is exactly n_hat_t(h) from Eq. (5) in Section III-B.
"""

import math


def nearest_node(x, y, node_coords: dict) -> str:
    """node_coords: {node_name: (x, y)}. Straight nearest-neighbor lookup —
    replace with a spatial index if your road graph has many thousands
    of nodes and this becomes a hot path."""
    best, best_d2 = None, float("inf")
    for name, (nx, ny) in node_coords.items():
        d2 = (x - nx) ** 2 + (y - ny) ** 2
        if d2 < best_d2:
            best, best_d2 = name, d2
    return best


# ---------------------------------------------------------------------
# Baseline 1: current position (h=0 case, Assumption 1)
# ---------------------------------------------------------------------
class CurrentPositionForecaster:
    """Ignores horizon entirely and returns the truck's current nearest
    node — this is deliberately what the reactive coordinator already
    does, so that setting h_i(f)=0 in decision_engine.py reproduces this
    forecaster's output exactly (the reduction Assumption 1 asserts)."""

    def __init__(self, node_coords: dict):
        self.node_coords = node_coords

    def predict_node(self, truck_telemetry: dict, horizon_s: float) -> str:
        x, y, _z = truck_telemetry.get("position", [0.0, 0.0, 0.0])
        return nearest_node(x, y, self.node_coords)


# ---------------------------------------------------------------------
# Baseline 2: declared intent (privileged upper bound, Section IV-C.1)
# ---------------------------------------------------------------------
class DeclaredIntentForecaster:
    """Reads the dispatcher's already-decided target node directly. This
    is privileged information a real client never sees, and per Section
    IV-C.1 must be labeled as such everywhere it appears in Section VIII;
    it exists only to bound how much an analytical, telemetry-only
    method could ever recover, not as the proposed method."""

    def __init__(self, dispatcher_assignments: dict):
        # dispatcher_assignments: {truck_id: target_node_name}, read from
        # sim_core's internal state, NOT the public telemetry stream.
        self.assignments = dispatcher_assignments

    def predict_node(self, truck_telemetry: dict, horizon_s: float) -> str:
        return self.assignments.get(truck_telemetry.get("id"))


# ---------------------------------------------------------------------
# Model 3: kinematic extrapolation — the proposed analytical method
# ---------------------------------------------------------------------
class KinematicExtrapolationForecaster:
    """
    Projects the truck's current position forward using its current
    speed and heading, for `horizon_s` seconds, then snaps to the
    nearest road node. This is the entire model — no fitting step, no
    training data, and no parameters beyond the node coordinates
    already available from the `init` payload (Section IV-A).

    This will systematically under- or over-shoot at corners and near
    load/dump endpoints, where a truck's real path curves or stops
    rather than continuing in a straight line — worth checking directly
    against the current-position and declared-intent baselines in the
    forecaster-swap ablation (Section VII-D) once real telemetry is
    available, since that is exactly the failure mode a purely
    kinematic method is expected to have.
    """

    def __init__(self, node_coords: dict):
        self.node_coords = node_coords

    def predict_node(self, truck_telemetry: dict, horizon_s: float) -> str:
        x, y, _z = truck_telemetry.get("position", [0.0, 0.0, 0.0])
        heading_rad = math.radians(truck_telemetry.get("heading_deg", 0.0))
        speed_ms = truck_telemetry.get("speed_kmh", 0.0) / 3.6
        vx = speed_ms * math.cos(heading_rad)
        vy = speed_ms * math.sin(heading_rad)
        x_future = x + vx * horizon_s
        y_future = y + vy * horizon_s
        return nearest_node(x_future, y_future, self.node_coords)


# ---------------------------------------------------------------------
# Model 4: road-following kinematic extrapolation
# ---------------------------------------------------------------------
class RoadFollowingForecaster:
    """
    Telemetry-only like KinematicExtrapolationForecaster (position, heading,
    speed), but the projected distance is walked ALONG THE ROAD GRAPH instead
    of in a straight line: from the nearest node, repeatedly take the outgoing
    edge whose direction best matches the current heading, until
    speed * horizon metres have been consumed (optionally capped at
    `max_dist_m`). Straight-line projection leaves the road network at
    corners and at multi-minute horizons, so it snaps to arbitrary far nodes;
    this one stays on roads. Still no fitting, no training data.
    """

    def __init__(self, node_coords: dict, graph: dict, max_dist_m: float = None):
        self.node_coords = node_coords
        self.graph = graph
        self.max_dist_m = max_dist_m

    def predict_node(self, truck_telemetry: dict, horizon_s: float) -> str:
        x, y, _z = truck_telemetry.get("position", [0.0, 0.0, 0.0])
        node = nearest_node(x, y, self.node_coords)
        speed_ms = truck_telemetry.get("speed_kmh", 0.0) / 3.6
        remaining = speed_ms * max(0.0, horizon_s)
        if self.max_dist_m is not None:
            remaining = min(remaining, self.max_dist_m)
        if remaining <= 0.0:
            return node
        h = math.radians(truck_telemetry.get("heading_deg", 0.0))
        hx, hy = math.cos(h), math.sin(h)
        prev = None
        for _ in range(500):
            cx, cy = self.node_coords[node]
            best, best_cos, best_w = None, -2.0, 0.0
            for nb, w in self.graph.get(node, []):
                if nb == prev or nb not in self.node_coords:
                    continue
                nx, ny = self.node_coords[nb]
                dx, dy = nx - cx, ny - cy
                n = math.hypot(dx, dy)
                if n < 1e-9:
                    continue
                c = (dx * hx + dy * hy) / n
                if c > best_cos:
                    best, best_cos, best_w = nb, c, w
            if best is None or best_cos < -0.3 or best_w <= 0:
                break
            if best_w > remaining:
                if remaining > 0.5 * best_w:
                    node = best
                break
            remaining -= best_w
            prev, node = node, best
            nx, ny = self.node_coords[node]
            dx, dy = nx - cx, ny - cy
            n = math.hypot(dx, dy)
            hx, hy = dx / n, dy / n
        return node
