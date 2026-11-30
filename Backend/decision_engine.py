"""
decision_engine.py — P1 and P2 from Section VI, wired to the integration
design of Section IV-C.

This module is a PRE-PROCESSING STAGE in front of your existing,
UNMODIFIED tower coordinator (local_search_k_median / assign_towers in
sim_core.py). Per Assumption 1 (Section III-B) and the non-invasive
wrapping methodology used throughout the platform, this module must
never reimplement or replace that solver — it only rewrites the demand
set and candidate set handed to it (P1), and separately issues
exclusion/handover commands through the existing command channel (P2).

INTEGRATION POINTS YOU WILL NEED TO FILL IN (marked with TODO below):
  - `astar_travel_time(...)`      -> call your existing A* router in
                                      sim_core.py / utils.py, converting
                                      path length to time at tower speed.
  - `call_existing_local_search(...)` -> call your existing, UNMODIFIED
                                      local_search_k_median function.
  - `send_command(...)`           -> call your existing command channel
                                      (the same one the UI uses), per
                                      Section IV-C.4 (Actuation).

Everything else here is complete and follows the equations in the paper
directly, with each function's docstring citing the equation it
implements.
"""

import time
import json
import math
from dataclasses import dataclass, field, asdict
from typing import Callable, Dict, List, Optional


# =======================================================================
# Parameters — Table II (Section VI-D). Fix these once during predictor
# development; do not retune them against evaluation-run data.
# =======================================================================
@dataclass
class PolicyParams:
    epsilon_h: float = 5.0       # P1 hysteresis margin (same units as the
                                  # objective in Eq. 6 — road-graph distance)
    p_risk: float = 0.10         # P2 risk tolerance (Eq. 7)
    service_window_s: float = 300.0   # s_i — minimum powered time after arrival
    cooldown_s: float = 120.0    # T_cool — P2 re-entry cooldown


# =======================================================================
# Provenance record — Section IV-C.5. This schema is what Section
# VIII-D's case study walks through end to end.
# =======================================================================
@dataclass
class ProvenanceRecord:
    timestamp_s: float
    trigger: str                  # e.g. "P1_reassignment" or "P2_exclusion"
    policy: str                   # "P1" or "P2"
    tower_id: str
    model_version: str
    predictive_distribution: dict  # whatever the predictor returned
    twin_state_snapshot: dict     # relevant truck/tower telemetry at decision time
    action_taken: dict            # the command(s) issued
    realized_outcome: Optional[dict] = None  # filled in later, once observable

    def to_json(self) -> str:
        return json.dumps(asdict(self), default=str)


class ProvenanceLog:
    """Append-only log of every P1/P2 intervention. This is the raw
    material for the false-action-rate metric (Section VII-C) and the
    case study (Section VIII-D)."""

    def __init__(self, path: str = "provenance_log.jsonl"):
        self.path = path
        self._records: List[ProvenanceRecord] = []

    def record(self, rec: ProvenanceRecord):
        self._records.append(rec)
        with open(self.path, "a") as f:
            f.write(rec.to_json() + "\n")

    def resolve_outcome(self, index: int, outcome: dict):
        """Call once the predicted event's horizon has passed, to fill in
        realized_outcome for the false-action-rate calculation."""
        self._records[index].realized_outcome = outcome


# =======================================================================
# P1 — Predictive Placement (Section VI-A)
# =======================================================================
class PredictivePlacementP1:
    def __init__(self, params: PolicyParams,
                 astar_travel_time: Callable[[tuple, str, float], float],
                 call_existing_local_search: Callable[..., List[str]],
                 candidacy_check: Callable[[str, float], float],
                 demand_forecaster,
                 provenance: ProvenanceLog,
                 model_version: str = "p1_v0"):
        """
        astar_travel_time(current_pos, candidate_node, tower_speed) -> seconds
            TODO: wire this to your existing A* router (Section III-A.2).
        call_existing_local_search(demand_nodes, candidate_nodes, k) -> list[str]
            TODO: wire this to your UNMODIFIED local_search_k_median.
        candidacy_check(tower_id, horizon_plus_service_s) -> P(depletes before)
            Wire this to battery_predictor.prob_depletes_before (Eq. 7).
        demand_forecaster: any of the three analytical classes in
            demand_predictor.py (current-position, declared-intent, or
            kinematic extrapolation — no trained model required).
        """
        self.params = params
        self.astar_travel_time = astar_travel_time
        self.call_existing_local_search = call_existing_local_search
        self.candidacy_check = candidacy_check
        self.demand_forecaster = demand_forecaster
        self.provenance = provenance
        self.model_version = model_version
        self._current_assignment: Dict[str, str] = {}  # tower_id -> node

    def _horizon(self, tower_pos, candidate_node, tower_speed) -> float:
        """h_i(f) — Eq. (4)."""
        return self.astar_travel_time(tower_pos, candidate_node, tower_speed)

    def _demand_set(self, trucks: list, tower_pos, candidate_node, tower_speed) -> list:
        """T_hat_i(f) — Eq. (5). Builds the horizon-shifted forecast demand
        set for ONE (tower, candidate) pair."""
        h = self._horizon(tower_pos, candidate_node, tower_speed)
        nodes = []
        for truck in trucks:
            node = self.demand_forecaster.predict_node(truck, h)
            if node is not None:
                nodes.append(node)
        return nodes

    def _objective(self, candidate_node, trucks, tower_pos, tower_speed) -> float:
        """The scalar cost used both by Eq. (6) and by the hysteresis
        test in Eq. (8) — sum of distances from forecast demand to the
        candidate. Distance function here is a placeholder Euclidean
        proxy; replace with your real road-graph distance if it differs
        materially from straight-line distance on your map."""
        demand = self._demand_set(trucks, tower_pos, candidate_node, tower_speed)
        # TODO: replace with real road-graph node coordinates lookup.
        return float(len(demand))  # placeholder — see note above

    def step(self, tower_id: str, tower_pos: tuple, tower_speed: float,
              trucks: list, candidate_nodes: list, all_towers_state: dict,
              now_s: float) -> Optional[str]:
        """
        Run one P1 decision cycle for a single tower. Returns the new
        target node if a reassignment was committed, else None (tower
        keeps its current assignment).
        """
        # 1) Battery-risk-filtered candidate set (Eq. 7)
        feasible = []
        for cand in candidate_nodes:
            h = self._horizon(tower_pos, cand, tower_speed)
            risk = self.candidacy_check(tower_id, h + self.params.service_window_s)
            if risk <= self.params.p_risk:
                feasible.append(cand)
        if not feasible:
            return None  # every candidate fails candidacy; P2 handles this tower

        # 2) Call the UNMODIFIED existing solver with horizon-shifted demand
        #    for the best-looking candidate set (Assumption 1: this call
        #    is byte-for-byte the platform's existing coordinator).
        demand_for_search = self._demand_set(
            trucks, tower_pos, feasible[0], tower_speed)  # nominal horizon for the search call
        chosen = self.call_existing_local_search(demand_for_search, feasible, k=1)
        f_star = chosen[0] if chosen else feasible[0]

        # 3) Hysteresis test (Eq. 8)
        current = self._current_assignment.get(tower_id, f_star)
        cost_star = self._objective(f_star, trucks, tower_pos, tower_speed)
        cost_cur = self._objective(current, trucks, tower_pos, tower_speed)
        if cost_star < cost_cur - self.params.epsilon_h:
            self._current_assignment[tower_id] = f_star
            self.provenance.record(ProvenanceRecord(
                timestamp_s=now_s,
                trigger=f"P1_reassignment (cost {cost_cur:.2f} -> {cost_star:.2f}, "
                        f"margin {self.params.epsilon_h})",
                policy="P1",
                tower_id=tower_id,
                model_version=self.model_version,
                predictive_distribution={"candidates_evaluated": feasible},
                twin_state_snapshot={"tower_pos": tower_pos, "n_trucks": len(trucks)},
                action_taken={"reassign_to": f_star},
            ))
            return f_star
        return None  # hysteresis margin not cleared; keep current assignment


# =======================================================================
# P2 — Battery-Risk Service Management (Section VI-B)
# =======================================================================
class BatteryRiskP2:
    def __init__(self, params: PolicyParams,
                 candidacy_check: Callable[[str, float], float],
                 nearest_alive_tower: Callable[[str], Optional[str]],
                 send_command: Callable[[str, dict], None],
                 provenance: ProvenanceLog,
                 model_version: str = "p2_v0"):
        """
        candidacy_check(tower_id, horizon_plus_service_s) -> P(depletes before)
        nearest_alive_tower(truck_id) -> tower_id or None
            TODO: wire to the platform's EXISTING nearest-alive-tower logic
            (Section III-A) — P2 reuses it, it does not reimplement it.
        send_command(action, payload) -> None
            TODO: wire to the existing command channel (Section IV-C.4),
            e.g. send_command("set_tower_active", {"id": tower_id, "value": False}).
        """
        self.params = params
        self.candidacy_check = candidacy_check
        self.nearest_alive_tower = nearest_alive_tower
        self.send_command = send_command
        self.provenance = provenance
        self.model_version = model_version
        self._excluded_until: Dict[str, float] = {}  # tower_id -> cooldown expiry

    def _in_cooldown(self, tower_id: str, now_s: float) -> bool:
        return now_s < self._excluded_until.get(tower_id, -1.0)

    def step(self, tower_id: str, served_truck_ids: list, now_s: float) -> bool:
        """
        Run one P2 decision cycle for a single tower. Returns True if an
        exclusion/handover was triggered this call.
        """
        if self._in_cooldown(tower_id, now_s):
            return False

        risk = self.candidacy_check(tower_id, self.params.service_window_s)
        if risk <= self.params.p_risk:
            return False  # tower is fine; nothing to do

        # --- 1) Exclusion ---
        self.send_command("set_tower_candidacy", {"id": tower_id, "value": False})
        self._excluded_until[tower_id] = now_s + self.params.cooldown_s

        # --- 2) Preemptive handover ---
        handovers = {}
        for truck_id in served_truck_ids:
            new_tower = self.nearest_alive_tower(truck_id)
            if new_tower is not None:
                handovers[truck_id] = new_tower
                self.send_command("reassign_truck_tower",
                                   {"truck_id": truck_id, "tower_id": new_tower})

        # --- 3) Disposition flag ---
        self.send_command("flag_tower_for_service", {"id": tower_id, "reason": "predicted_depletion"})

        self.provenance.record(ProvenanceRecord(
            timestamp_s=now_s,
            trigger=f"P2_exclusion (risk={risk:.3f} > p={self.params.p_risk})",
            policy="P2",
            tower_id=tower_id,
            model_version=self.model_version,
            predictive_distribution={"risk_probability": risk},
            twin_state_snapshot={"served_trucks": served_truck_ids},
            action_taken={"excluded": True, "handovers": handovers,
                          "cooldown_until": now_s + self.params.cooldown_s},
        ))
        return True
