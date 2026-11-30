"""
experiments/closed_loop.py
==========================
Closed-loop integration of the predictive layer (predictors/ +
decision_engine.py) with the REAL SimulationCore (sim_core.py), for the
Section VII experimental protocol:

    A0  reactive baseline      — the platform exactly as shipped: K-Median on
                                 current truck positions, no predictor.
    A1  observe-only           — predictors + P2 run every cycle and every
                                 decision is written to the provenance log,
                                 but NOTHING is actuated. Because no predictor
                                 touches an RNG, an A1 run is bit-for-bit the
                                 same trajectory as the paired A0 run.
    A2  closed loop            — P1 (predictive placement) + P2 (battery-risk
                                 service management) actuate.

Integration follows Section IV-C / Assumption 1:
  * P1 never replaces the coordinator. `sim_core.local_search_k_median` is
    wrapped: the wrapper rewrites the DEMAND set (horizon-shifted forecast,
    Eq. 5) and the CANDIDATE set (P2 exclusions), calls the ORIGINAL solver
    unmodified, and applies the Eq. 8 hysteresis test to its output.
  * P2 is decision_engine.BatteryRiskP2 itself, with its three callbacks wired
    to the twin. Its commands go through the same channel the UI uses
    (SimulationCore.apply_command) wherever an equivalent command exists.

Battery-swap service model (NOT in the shipped code, which never recharges a
tower; needed so a multi-cycle run is meaningful). Identical in every arm:
  * A tower that hits 0 % while powered is an UNPLANNED DEPLETION. It stays
    dead (no service) for SWAP_S seconds, then its battery is swapped
    (reset_tower_battery) and it rejoins placement (set_tower_active True).
  * In A2, a P2 exclusion starts a make-before-break HANDOVER: the tower is
    removed from placement candidacy (the other towers are re-placed at once)
    but keeps serving until every truck in its range is also covered by
    another tower (or HANDOVER_CAP_S elapses). It then goes offline
    (set_tower_active False) for the same SWAP_S and rejoins exactly as above.

Usage (one run):
    python -m experiments.closed_loop --arm A2 --seed 3 --duration 2400
PYTHONHASHSEED must be 0 (sim_core iterates string sets); the batch runner
sets it for you.
"""

import os
import sys
import math
import json
import csv
import random
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)              # sim_core opens Map/*.pkl relative to the project root

import numpy as np

import sim_core
from sim_core import (SimulationCore, BATT_CAP_WH, NODES_3D, ROAD_GRAPH_3D,
                      _NODE_KEYS, compute_kmedian_cost, a_star_3d)
from decision_engine import (PolicyParams, ProvenanceRecord, ProvenanceLog,
                             BatteryRiskP2)
from predictors.features import BatteryFeatureTracker
from predictors.battery_predictor import (BiasCorrectedBucketedModel, RelativeRateModel,
                                          featdict_to_vector,
                                          prob_depletes_before, FEATURE_ORDER)
from predictors.demand_predictor import (KinematicExtrapolationForecaster,
                                         RoadFollowingForecaster)


# ─────────────────────────────────────────────────────────────────────────────
#  EXPERIMENT CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────
# Operating point = the configuration battery_dataset.csv was logged at
# (comm_radius_m column is 250 throughout; up to 5 served trucks; 3 towers).
TRUCKS, TOWERS = 5, 3
COMM_RADIUS_M  = 250.0
BATTERY_RATE   = 18.0         # PARAMS default
REPOSITION_S   = 60.0         # PARAMS default

DT             = 0.1          # harness tick = telemetry rate of collect_telemetry.py
DECIDE_EVERY_S = 1.0          # P2 decision period
WARMUP_S       = 120.0        # excluded from coverage metrics (spawn transient)
SWAP_S         = 120.0        # battery-swap service time, every arm
HANDOVER_CAP_S = 180.0        # max make-before-break window (A2)
SOC0_RANGE     = (55.0, 100.0)  # initial state of charge per tower, drawn per seed

ARMS = {
    #          P1     P2     actuate
    "A0":    (False, False, False),
    "A1":    (True,  True,  False),
    "A2":    (True,  True,  True),
    "A2_P1": (True,  False, True),     # decomposition: placement only
    "A2_P2": (False, True,  True),     # decomposition: battery-risk only
}

_ORIG_SOLVER = sim_core.local_search_k_median
_NODE_COORDS = {k: (float(NODES_3D[k][0]), float(NODES_3D[k][1])) for k in _NODE_KEYS}


# ─────────────────────────────────────────────────────────────────────────────
#  BATTERY PREDICTOR — fit exactly as fit_and_plot_calibration_v3.py does
# ─────────────────────────────────────────────────────────────────────────────
_MODEL = None

def battery_model():
    global _MODEL
    if _MODEL is None:
        rows = []
        with open(os.path.join(ROOT, "battery_dataset.csv"), newline="") as f:
            for row in csv.reader(f):
                if len(row) != 2 + len(FEATURE_ORDER) + 1:
                    continue
                y = float(row[-1])
                if y < 1e8:
                    rows.append(([float(v) for v in row[2:2 + len(FEATURE_ORDER)]], y))
        X = np.array([r[0] for r in rows])
        y = np.array([r[1] for r in rows])
        idx = np.random.default_rng(0).permutation(len(rows))
        train = idx[:int(0.8 * len(rows))]
        _MODEL = (BiasCorrectedBucketedModel(n_buckets=5) if os.environ.get("BATT_MODEL") == "legacy"
                  else RelativeRateModel()).fit(X[train], y[train])
    return _MODEL


def _path_len(route):
    total = 0.0
    for a, b in zip(route, route[1:]):
        for nb, w in ROAD_GRAPH_3D.get(a, []):
            if nb == b:
                total += w
                break
    return total


# ─────────────────────────────────────────────────────────────────────────────
#  ONE RUN
# ─────────────────────────────────────────────────────────────────────────────
class ClosedLoopRun:
    """
    arm      : key of ARMS
    horizon  : None  -> native horizons (P1: Eq. 4 travel-time horizon h_i(f);
                        P2: Table II service window s_i)
               float -> one scalar look-ahead h used by BOTH policies (P1 demand
                        shift and P2 risk window); h = 0 reduces A2 to A0.
    """

    def __init__(self, arm="A0", seed=0, horizon=None, out_dir=None, soc0=None,
                 trucks=TRUCKS, towers=TOWERS):
        if os.environ.get("PYTHONHASHSEED") != "0":
            raise RuntimeError("Set PYTHONHASHSEED=0 before starting Python "
                               "(sim_core iterates string sets; pairing needs it).")
        self.arm, self.seed, self.horizon = arm, seed, horizon
        self.use_p1, self.use_p2, self.actuate = ARMS[arm]
        self.params = PolicyParams()        # Table II defaults
        # tuning overrides (dev seeds only; unset = Table II defaults)
        for env, attr in (("P1_EPS", "epsilon_h"), ("P2_P", "p_risk"),
                          ("P2_WINDOW", "service_window_s"), ("P2_COOL", "cooldown_s")):
            if os.environ.get(env):
                setattr(self.params, attr, float(os.environ[env]))
        if horizon is not None:
            self.params.service_window_s = float(horizon)

        random.seed(seed)
        np.random.seed(seed)
        sim_core.local_search_k_median = _ORIG_SOLVER      # never inherit a patch
        self.core = SimulationCore(truck_count=trucks, tower_count=towers)
        self.core.apply_command({"action": "set_comm_radius", "value": COMM_RADIUS_M})
        self.core.apply_command({"action": "set_battery_rate", "value": BATTERY_RATE})
        self.core.apply_command({"action": "set_reposition_interval", "value": REPOSITION_S})

        # per-seed initial state of charge (own RNG -> sim RNG stream untouched)
        soc_rng = random.Random(10_000 + seed)
        for tid, tw in sorted(self.core.towers.items(), key=lambda kv: int(kv[0])):
            pct = soc0 if soc0 is not None else soc_rng.uniform(*SOC0_RANGE)
            tw.energy = BATT_CAP_WH * pct / 100.0
            tw.pct = pct

        self.out_dir = out_dir
        prov_path = os.path.join(out_dir, "provenance.jsonl") if out_dir else os.devnull
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            open(prov_path, "w").close()
        self.prov = ProvenanceLog(prov_path)

        # predictive layer
        self.model = battery_model() if self.use_p2 else None
        self.tracker = BatteryFeatureTracker()
        if os.environ.get("P1_FORECASTER", "kin") == "road":
            cap = os.environ.get("P1_DCAP")
            self.forecaster = RoadFollowingForecaster(
                _NODE_COORDS, ROAD_GRAPH_3D, float(cap) if cap else None)
        else:
            self.forecaster = KinematicExtrapolationForecaster(_NODE_COORDS)
        self.pred = {}                      # tid -> {tte_mean, tte_std, risk}
        self.p2 = None
        if self.use_p2:
            self.p2 = BatteryRiskP2(self.params,
                                    candidacy_check=self._candidacy_check,
                                    nearest_alive_tower=self._nearest_alive_tower,
                                    send_command=self._send_command,
                                    provenance=self.prov,
                                    model_version=f"p2_bias_bucketed/{arm}")
        if self.actuate and (self.use_p1 or self.use_p2):
            sim_core.local_search_k_median = self._solver_wrapper

        # service / handover state
        self.excluded = set()               # P2-excluded from placement candidacy
        self.service = {}                   # tid -> {"state","t0","reason"}
        self.handover = {}                  # truck_id -> new tower id (A2)
        self.last_p2 = None                 # last P2 provenance (for ops UI)
        self.last_p1_h = None

        # metrics
        self.t = 0.0
        self._next_decide = 0.0
        self._next_metric = 0.0
        self._snap = None
        self.cov_samples = 0
        self.cov_hits = 0
        self.gap_runs = {c.id: 0.0 for c in self.core.cars}
        self.gaps = []
        self.tower_dist_m = 0.0
        self._last_pos = {tid: tw.pos[:2] for tid, tw in self.core.towers.items()}
        self.events = []                    # depletions, swaps, P2 fires
        self.series = []                    # 1 Hz: t, battery pcts, covered count

    # ── telemetry helpers ────────────────────────────────────────────────────
    def _truck_telemetry(self):
        return [{"id": c.id, "position": [float(c.x_m), float(c.y_m), 0.0],
                 "heading_deg": math.degrees(float(c.angle)),
                 "speed_kmh": float(c.speed_ms) * 3.6} for c in self.core.cars]

    @staticmethod
    def _alive(tw):
        return tw.active and tw.pct > 0

    def _covering(self, car, exclude=()):
        best, bestd = None, 1e18
        for tid, tw in self.core.towers.items():
            if tid in exclude or not self._alive(tw):
                continue
            d = math.hypot(car.x_m - tw.pos[0], car.y_m - tw.pos[1])
            if d <= tw.comm_radius() and d < bestd:
                best, bestd = tid, d
        return best

    # ── P2 callbacks (decision_engine.BatteryRiskP2) ─────────────────────────
    def _candidacy_check(self, tower_id, window_s):
        """Eq. 7 LHS, Pr[T_e < window]. T_e is non-negative, so a zero window
        has zero probability (keeps h = 0 an exact no-look-ahead case)."""
        p = self.pred.get(tower_id)
        if p is None or window_s <= 0:
            return 0.0
        return prob_depletes_before(p["tte_mean"], p["tte_std"], window_s)

    def _nearest_alive_tower(self, truck_id):
        car = next(c for c in self.core.cars if c.id == truck_id)
        best, bestd = None, 1e18
        for tid, tw in self.core.towers.items():
            if tid in self.excluded or not self._alive(tw):
                continue
            d = math.hypot(car.x_m - tw.pos[0], car.y_m - tw.pos[1])
            if d < bestd:
                best, bestd = tid, d
        return best

    def _send_command(self, action, payload):
        if not self.actuate:
            return                          # A1: logged by P2's provenance only
        if action == "set_tower_candidacy":
            tid = str(payload["id"])
            if not payload["value"]:
                self.excluded.add(tid)
                self.service[tid] = {"state": "handover", "t0": self.t,
                                     "reason": "P2"}
                # re-place the remaining candidates NOW through the existing path
                self.core._reassign_tower_targets()
        elif action == "reassign_truck_tower":
            self.handover[int(payload["truck_id"])] = str(payload["tower_id"])
        elif action == "flag_tower_for_service":
            pass                            # disposition = the service state above

    # ── P1: wrapper around the UNMODIFIED coordinator ────────────────────────
    def _solver_wrapper(self, truck_nodes, k, max_iterations=None):
        towers = self.core.towers
        active_ids = [tid for tid in sorted(towers, key=lambda x: int(x))
                      if towers[tid].active and towers[tid].pct > 0]
        if len(active_ids) != k:
            return _ORIG_SOLVER(truck_nodes, k, max_iterations)
        cands = [tid for tid in active_ids if tid not in self.excluded]
        if not cands:
            return [towers[tid].current_node for tid in active_ids]

        demand = list(truck_nodes)
        if self.use_p1:
            h = self._p1_horizon(truck_nodes, cands, max_iterations)
            self.last_p1_h = h
            if h > 0:
                tele = self._truck_telemetry()
                demand = [self.forecaster.predict_node(t, h) for t in tele]
                while len(demand) < len(cands):
                    demand.append(truck_nodes[len(demand) % len(truck_nodes)])

        med = list(_ORIG_SOLVER(demand, len(cands), max_iterations))

        if self.use_p1:                     # Eq. 8 hysteresis
            cur = [towers[tid].target_node or towers[tid].current_node for tid in cands]
            if all(n in NODES_3D for n in cur):
                c_new = compute_kmedian_cost(med, demand)
                c_cur = compute_kmedian_cost(cur, demand)
                if not (c_new < c_cur - self.params.epsilon_h):
                    med = cur
                elif med != cur:
                    self.prov.record(ProvenanceRecord(
                        timestamp_s=round(self.t, 2),
                        trigger=f"P1_reassignment (cost {c_cur:.1f} -> {c_new:.1f}, "
                                f"margin {self.params.epsilon_h})",
                        policy="P1", tower_id=",".join(cands),
                        model_version=f"p1_kinematic/{self.arm}",
                        predictive_distribution={"horizon_s": round(self.last_p1_h, 1),
                                                 "forecast_demand": demand},
                        twin_state_snapshot={"current_targets": cur},
                        action_taken={"reassign_to": med}))

        it = iter(med)
        return [towers[tid].current_node if tid in self.excluded else next(it)
                for tid in active_ids]

    def _p1_horizon(self, truck_nodes, cands, max_iterations):
        if self.horizon is not None:
            return float(self.horizon)
        # native Eq. 4: h_i(f) = A* travel time to the candidate at tower speed;
        # candidates = the reactive solution, nominal horizon = their mean.
        f0 = _ORIG_SOLVER(list(truck_nodes), len(cands), max_iterations)
        hs = []
        for tid, f in zip(cands, f0):
            tw = self.core.towers[tid]
            route = a_star_3d(ROAD_GRAPH_3D, tw.current_node, f) if tw.current_node else []
            hs.append(_path_len(route) / max(0.1, tw.live_speed()))
        return float(np.mean(hs)) if hs else 0.0

    # ── battery-swap service model ───────────────────────────────────────────
    def _service_tick(self):
        t = self.t
        for tid, tw in sorted(self.core.towers.items(), key=lambda kv: int(kv[0])):
            st = self.service.get(tid)
            if tw.active and tw.pct <= 0 and (st is None or st["state"] == "handover"):
                self.events.append({"t": round(t, 1), "type": "unplanned_depletion",
                                    "tower": tid,
                                    "during_handover": st is not None})
                self.service[tid] = {"state": "dead", "t0": t, "reason": "depleted"}
                continue
            if st is None:
                continue
            if st["state"] == "handover":
                served = [c for c in self.core.cars
                          if math.hypot(c.x_m - tw.pos[0], c.y_m - tw.pos[1]) <= tw.comm_radius()]
                covered = all(self._covering(c, exclude=self.excluded | {tid}) for c in served)
                if covered or t - st["t0"] >= HANDOVER_CAP_S:
                    self.core.apply_command({"action": "set_tower_active", "id": tid, "value": False})
                    self.events.append({"t": round(t, 1), "type": "planned_swap_start",
                                        "tower": tid, "pct": round(tw.pct, 1),
                                        "handover_s": round(t - st["t0"], 1)})
                    self.service[tid] = {"state": "swap", "t0": t, "reason": "P2"}
            elif t - st["t0"] >= SWAP_S:      # "dead" or "swap" finished
                self.core.apply_command({"action": "reset_tower_battery", "id": tid})
                self.excluded.discard(tid)
                self.handover = {k: v for k, v in self.handover.items()
                                 if v in self.core.towers and v not in self.excluded}
                self.core.apply_command({"action": "set_tower_active", "id": tid, "value": True})
                self.events.append({"t": round(t, 1), "type": "swap_done", "tower": tid,
                                    "reason": st["reason"]})
                del self.service[tid]

    # ── predictor + P2 decision cycle ────────────────────────────────────────
    def _predict(self, snap):
        for tw in snap["towers"]:
            feats = self.tracker.update(tw["id"], tw, self.t)
            if self.model is not None:
                mean, std = self.model.predict(featdict_to_vector(feats)[None, :])
                self.pred[tw["id"]] = {"tte_mean": float(mean[0]),
                                       "tte_std": float(std[0])}

    def _decide(self, snap):
        n_before = len(self.prov._records)
        for tw in snap["towers"]:
            tid = tw["id"]
            p = self.pred.get(tid)
            if p is not None:
                p["risk"] = self._candidacy_check(tid, self.params.service_window_s)
            if not tw["alive"] or tid in self.excluded or tid in self.service:
                continue
            served = [c["id"] for c in tw["connected_trucks"]]
            if self.p2.step(tid, served, self.t):
                self.events.append({"t": round(self.t, 1), "type": "p2_fire",
                                    "tower": tid, "pct": tw["battery_pct"],
                                    "risk": round(p["risk"], 4),
                                    "tte_mean": round(p["tte_mean"], 1),
                                    "tte_std": round(p["tte_std"], 1),
                                    "served": served})
        if len(self.prov._records) > n_before:
            rec = self.prov._records[-1]
            if rec.policy == "P2":
                self.last_p2 = {"t": rec.timestamp_s, "tower": rec.tower_id,
                                "trigger": rec.trigger,
                                "risk": rec.predictive_distribution["risk_probability"],
                                "handovers": rec.action_taken["handovers"],
                                "served": rec.twin_state_snapshot["served_trucks"]}

    # ── metrics ──────────────────────────────────────────────────────────────
    def _metric_tick(self):
        covered = 0
        for c in self.core.cars:
            ok = self._covering(c) is not None
            covered += ok
            if self.t >= WARMUP_S:
                self.cov_samples += 1
                self.cov_hits += ok
                if ok:
                    if self.gap_runs[c.id] > 0:
                        self.gaps.append(self.gap_runs[c.id])
                    self.gap_runs[c.id] = 0.0
                else:
                    self.gap_runs[c.id] += 1.0
        self.series.append([round(self.t, 1)] +
                           [round(tw.pct, 2) for _, tw in
                            sorted(self.core.towers.items(), key=lambda kv: int(kv[0]))] +
                           [covered])

    # ── one harness tick ─────────────────────────────────────────────────────
    def step(self):
        self.core.step(DT)
        self.t = round(self.t + DT, 6)
        for tid, tw in self.core.towers.items():
            lp = self._last_pos.get(tid)
            if lp is not None:
                self.tower_dist_m += math.hypot(tw.pos[0] - lp[0], tw.pos[1] - lp[1])
            self._last_pos[tid] = tw.pos[:2]

        self._snap = self.core.snapshot()
        self._predict(self._snap)
        if self.p2 is not None and self.t + 1e-9 >= self._next_decide:
            self._next_decide += DECIDE_EVERY_S
            self._decide(self._snap)
        self._service_tick()
        if self.t + 1e-9 >= self._next_metric:
            self._next_metric += 1.0
            self._metric_tick()

    def run(self, duration_s, progress=False):
        n = int(round(duration_s / DT))
        for i in range(n):
            self.step()
            if progress and i % int(300 / DT) == 0:
                print(f"[closed_loop] {self.arm} seed={self.seed} t={self.t:.0f}s", flush=True)
        return self.summary()

    def summary(self):
        gaps = self.gaps + [g for g in self.gap_runs.values() if g > 0]
        unplanned = [e for e in self.events if e["type"] == "unplanned_depletion"]
        return {
            "arm": self.arm, "seed": self.seed,
            "horizon": "native" if self.horizon is None else self.horizon,
            "duration_s": round(self.t, 1),
            "coverage_pct": 100.0 * self.cov_hits / max(1, self.cov_samples),
            "outage_truck_s": float(self.cov_samples - self.cov_hits),
            "unplanned_depletions": len(unplanned),
            "planned_swaps": sum(e["type"] == "planned_swap_start" for e in self.events),
            "p2_fires": sum(e["type"] == "p2_fire" for e in self.events),
            "max_gap_s": float(max(gaps)) if gaps else 0.0,
            "mean_gap_s": float(np.mean(gaps)) if gaps else 0.0,
            "n_gaps": len(gaps),
            "tower_travel_km": self.tower_dist_m / 1000.0,
            "events": self.events,
        }

    # ── ops-center decorated frame (used by ops_server.py) ───────────────────
    def ops_frame(self):
        snap = self.core.snapshot()
        uncovered = [c["id"] for c in snap["trucks"] if c["connected_tower"] is None]
        for c in snap["trucks"]:
            c["handover_to"] = self.handover.get(c["id"])
        for tw in snap["towers"]:
            tid = tw["id"]
            p = self.pred.get(tid, {})
            st = self.service.get(tid)
            fired = [e for e in self.events if e["type"] == "p2_fire" and e["tower"] == tid]
            if st and st["state"] == "handover":
                status = "EXCLUDED - handover in progress"
            elif st and st["state"] == "swap":
                status = "OFFLINE - battery swap"
            elif st and st["state"] == "dead":
                status = "DEPLETED - awaiting swap"
            elif self.use_p2 and p.get("risk", 0) > self.params.p_risk:
                status = ("AT RISK - logged only (no actuation)" if not self.actuate
                          else "AT RISK")
            else:
                status = "nominal"
            tw["p2"] = {
                "tte_mean": p.get("tte_mean"), "tte_std": p.get("tte_std"),
                "risk": p.get("risk"), "window_s": self.params.service_window_s,
                "p_risk": self.params.p_risk, "status": status,
                "fired_at": fired[-1]["t"] if fired else None,
                "handover": [{"truck": k, "to": v} for k, v in self.handover.items()
                             if st and st["state"] == "handover"
                             and k in (fired[-1]["served"] if fired else [])],
            }
        snap["ops"] = {"arm": self.arm, "seed": self.seed,
                       "actuate": self.actuate,
                       "horizon": "native" if self.horizon is None else self.horizon,
                       "last_p2": self.last_p2, "uncovered": uncovered,
                       "covered": len(snap["trucks"]) - len(uncovered)}
        return snap


# ─────────────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="A0", choices=list(ARMS))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--horizon", default="native",
                    help="'native' or a number of seconds (shared P1/P2 look-ahead)")
    ap.add_argument("--duration", type=float, default=2400.0)
    ap.add_argument("--soc0", type=float, default=None, help="debug: force initial SoC %%")
    ap.add_argument("--out", required=True, help="output directory for this run")
    a = ap.parse_args()
    h = None if a.horizon == "native" else float(a.horizon)
    run = ClosedLoopRun(a.arm, a.seed, h, out_dir=a.out, soc0=a.soc0)
    res = run.run(a.duration, progress=True)
    with open(os.path.join(a.out, "series.json"), "w") as f:
        json.dump(run.series, f)
    with open(os.path.join(a.out, "result.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "events"}))


if __name__ == "__main__":
    main()
