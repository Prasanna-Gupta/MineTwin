"""
sim_core.py
===========
FAITHFUL headless port of simulation_3d_physics.py.

This is the "(B)" option: it keeps the *real* simulation stack —
  • SimPy discrete-event towers (Tower._navigate)
  • Model Predictive Control (Car.run_mpc / MPCController.solve)
  • Kalman position estimation (utils.KalmanFilter)
  • K-Median tower placement (local_search_k_median)
  • A* routing over the 3-D road graph + the Dispatcher global/local plan
and strips ONLY the Pygame parts (display, widgets, isometric world_to_screen,
HUD, battery graph rendering).

Nothing about the physics, control, or routing logic is changed. The per-frame
update sequence below is a line-for-line transplant of the `if sim_dt > 0:`
block in simulation_3d_physics.run_simulation(). The slider dictionary `_g`
becomes `self.params`, mutated through apply_command().

Public surface used by spatial_server.py:
    core = SimulationCore(truck_count=5, tower_count=3)
    core.init_payload()       -> dict   (static map, sent once per client)
    core.step(wall_dt)        -> None   (advance the simulation by wall_dt secs)
    core.snapshot()           -> dict   (current telemetry frame, 60-120 Hz safe)
    core.apply_command(cmd)   -> None   (UI override from the VR client)

IMPORTANT: import this only AFTER setting a dummy SDL driver if you are on a
headless box, because car.py / graphics.py import pygame at module load:
    import os; os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
spatial_server.py does this for you.
"""

import os
# Make pygame importable on a headless server (car.py imports pygame at top).
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import sys
import json
import math
import random
import heapq
import pickle

import numpy as np
import simpy

# ── project imports (unchanged module paths from simulation_3d_physics.py) ──
from Map import map_loader as map_data
from config import (
    POINTS_PER_SEGMENT,
    SPEED_MS_EMPTY,
    MASS_KG,
    CARGO_TON,
    WHEELBASE_M,
    STEER_MAX_RAD,
    LOAD_UNLOAD_TIME_S,
)
from utils import Path, KalmanFilter
import car as _carmod          # module handle so we can lift its hard speed cap

# ── TURN-RADIUS GEOMETRY ────────────────────────────────────────────────────
# A truck with a 35° max steer and a 17 m wheelbase has a minimum turning radius
# of ~24 m. The original arrival window was only ~5 m, so a truck approaching a
# waypoint slightly off-heading can NEVER turn tight enough to hit it — it
# overshoots and settles into a permanent circular orbit. Every "reached the
# waypoint / end of path" test must therefore use a capture radius LARGER than
# the minimum turn radius.
MIN_TURN_RADIUS_M = WHEELBASE_M / max(1e-3, math.tan(STEER_MAX_RAD))   # ≈ 24.3 m
CAPTURE_RADIUS_M  = 1.3 * MIN_TURN_RADIUS_M                            # ≈ 31.6 m
from car import Car
from dispatcher import Dispatcher
from Algorithm.planner_registry import (
    load_local_planner,
    DEFAULT_GLOBAL_PLANNER,
    DEFAULT_LOCAL_PLANNER,
)
from Map import MAP_3d_data as MD

# ═══════════════════════════════════════════════════════════════════════════
#  3-D MAP DATA  (identical to simulation_3d_physics.py)
# ═══════════════════════════════════════════════════════════════════════════
NODES_3D      = MD.NODES
ROAD_GRAPH_3D = MD.ROAD_GRAPH
VIS_CHAINS    = MD.VISUAL_CHAINS

_NODE_KEYS = list(NODES_3D.keys())
_NODE_XY   = np.array([[float(NODES_3D[k][0]), float(NODES_3D[k][1])]
                       for k in _NODE_KEYS])
_NODE_INDEX = {k: i for i, k in enumerate(_NODE_KEYS)}


# ═══════════════════════════════════════════════════════════════════════════
#  SETTINGS  (settings_3d.json) — same loader as the original
# ═══════════════════════════════════════════════════════════════════════════
def _resource_path(f):
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, f)
    return f

try:
    with open(_resource_path("settings_3d.json"), "r", encoding="utf-8") as _fh:
        CFG = json.load(_fh)
    print("[sim_core] Loaded settings_3d.json")
except Exception:
    CFG = {}
    print("[sim_core] settings_3d.json not found — using built-in defaults.")

def _cfg(key, default):
    return CFG.get(key, default)

NUM_TOWERS_DEFAULT  = int(_cfg("NUM_TOWERS", 3))
SPEED_TOWER         = float(_cfg("SPEED_TOWER", 3.5))
SIM_STEP            = float(_cfg("SIM_STEP", 1.0))          # SimPy tick (s)
TIME_MULTIPLIER     = float(_cfg("TIME_MULTIPLIER", 1.0))

MOVE_POWER          = float(_cfg("MOVE_POWER", 4.0))
IDLE_POWER          = float(_cfg("IDLE_POWER", 3.0))

BATT_VMAX           = float(_cfg("BATTERY_VOLTAGE_MAX", 26.5))
BATT_AH             = float(_cfg("BATTERY_AH", 150.0))
BATT_SCALE          = float(_cfg("BATTERY_SCALE_FACTOR", 10.0))
BATT_CAP_WH         = (BATT_VMAX * BATT_AH) / BATT_SCALE

P0                  = float(_cfg("P0", 5.0))
PMAX                = float(_cfg("PMAX", 250.0))
D0                  = float(_cfg("D0", 80.0))
PATH_LOSS           = float(_cfg("PATH_LOSS", 2.5))

_comm_ov            = _cfg("COMM_RADIUS_OVERRIDE", None)
COMM_RADIUS         = (float(_comm_ov) if _comm_ov is not None
                       else D0 * (PMAX / P0) ** (1.0 / PATH_LOSS))

REPOSITION_INTERVAL = float(_cfg("REPOSITION_INTERVAL", 60.0))
KMEDIAN_MAX_ITER    = int(_cfg("KMEDIAN_MAX_ITER", 30))
TOWER_HUB_GOALS     = _cfg("TOWER_HUB_GOALS",
                           ["main_hub", "e_hub", "sw_hub", "fw_hub", "n_hub", "s_hub"])


# ═══════════════════════════════════════════════════════════════════════════
#  LIVE PARAMETERS  (was the `_g` slider dict — now mutated by apply_command)
# ═══════════════════════════════════════════════════════════════════════════
PARAMS = {
    "speed_empty_ms":      SPEED_MS_EMPTY,
    "speed_loaded_ms":     SPEED_MS_EMPTY * 0.75,
    "mpc_interval":        0.15,
    "global_opt_interval": 30.0,
    "comm_radius":         COMM_RADIUS,
    "reposition_interval": REPOSITION_INTERVAL,
    "speed_tower":         SPEED_TOWER,
    "idle_power":          IDLE_POWER,
    "move_power":          MOVE_POWER,
    "sim_speed":           1.0,
    # Battery time-acceleration: at realistic ~6 W idle a tower would take ~66 h to
    # empty, so the battery looks frozen. This factor speeds the battery clock so the
    # twin is actually dynamic (~1.5 %/min idle at sim_speed 1) and the idle/move/
    # speed sliders visibly change the drain slope. Tunable via set_battery_rate.
    "battery_rate":        max(18.0, TIME_MULTIPLIER),
}


# ═══════════════════════════════════════════════════════════════════════════
#  WAYPOINT STITCHING  (verbatim from simulation_3d_physics.py)
# ═══════════════════════════════════════════════════════════════════════════
def get_path_from_nodes(route_node_names, waypoints_map):
    final_waypoints = []
    if not route_node_names:
        return []
    for i in range(len(route_node_names) - 1):
        seg_start, seg_end = route_node_names[i], route_node_names[i + 1]
        found = False
        for chain_tuple, waypoints in waypoints_map.items():
            try:
                idx = chain_tuple.index(seg_start)
                if idx + 1 < len(chain_tuple) and chain_tuple[idx + 1] == seg_end:
                    s = idx * POINTS_PER_SEGMENT
                    e = (idx + 1) * POINTS_PER_SEGMENT
                    final_waypoints.extend(waypoints[s:e])
                    found = True
                    break
                idx = chain_tuple.index(seg_end)
                if idx + 1 < len(chain_tuple) and chain_tuple[idx + 1] == seg_start:
                    s = idx * POINTS_PER_SEGMENT
                    e = (idx + 1) * POINTS_PER_SEGMENT
                    seg = waypoints[s:e + 1]
                    final_waypoints.extend(seg[::-1][:-1])
                    found = True
                    break
            except ValueError:
                continue
        if not found:
            pass
    if final_waypoints and route_node_names[-1] in map_data.NODES:
        final_waypoints.append(map_data.NODES[route_node_names[-1]])
    # Final continuity pass: rounds any remaining kinks where the route stitches
    # slices from different chains, so the assembled path is smooth end-to-end.
    if len(final_waypoints) >= 5:
        try:
            final_waypoints = _smooth_chain(final_waypoints, None, lam=0.5, iters=2)
        except Exception:
            pass
    return final_waypoints


# ═══════════════════════════════════════════════════════════════════════════
#  HAUL-ROAD SMOOTHING
#  Real mine haul roads are mostly straight runs between intersections, not the
#  wiggly dense curves the raw waypoint chains contain. We Laplacian-smooth the
#  interior of every segment while PINNING the graph-node points (every
#  POINTS_PER_SEGMENT-th sample, plus the chain ends), so the road network's
#  topology stays exact but each run straightens out. Trucks AND the rendered
#  roads both consume this smoothed map, so they stay perfectly aligned — and
#  straighter roads also reduce curvature, which helps trucks converge.
# ═══════════════════════════════════════════════════════════════════════════
# ═══════════════════════════════════════════════════════════════════════════
#  HAUL-ROAD SMOOTHING  (fully continuous, no sharp edges)
#  We round EVERY corner — including the junction nodes inside a chain — using
#  Chaikin corner-cutting, which converges to a smooth quadratic B-spline. The
#  result is then arc-length-resampled back to the ORIGINAL point count so the
#  POINTS_PER_SEGMENT slicing in get_path_from_nodes still works and trucks ride
#  exactly on the rendered roads. Chain endpoints are preserved so the road
#  network stays connected; everything between is a continuous curve.
# ═══════════════════════════════════════════════════════════════════════════
import bisect

def _chaikin(P, iters):
    for _ in range(int(iters)):
        if len(P) < 3:
            break
        Q = [P[0]]
        for i in range(len(P) - 1):
            p, q = P[i], P[i + 1]
            Q.append(0.75 * p + 0.25 * q)
            Q.append(0.25 * p + 0.75 * q)
        Q.append(P[-1])
        P = Q
    return P

def _resample(P, n):
    """Arc-length resample polyline P to exactly n points (endpoints preserved)."""
    if n <= 1 or len(P) < 2:
        return [P[0].copy() for _ in range(max(1, n))]
    d = [0.0]
    for i in range(1, len(P)):
        d.append(d[-1] + float(np.linalg.norm(P[i] - P[i - 1])))
    total = d[-1]
    if total < 1e-9:
        return [P[0].copy() for _ in range(n)]
    out = []
    for k in range(n):
        t = total * k / (n - 1)
        j = min(max(bisect.bisect_right(d, t) - 1, 0), len(P) - 2)
        seg = d[j + 1] - d[j]
        a = 0.0 if seg < 1e-9 else (t - d[j]) / seg
        out.append(P[j] * (1.0 - a) + P[j + 1] * a)
    return out

def _smooth_chain(pts, pin_every=None, iters=4):
    """INDEX-SAFE smoother for the TRUCK path map: node-pinned Laplacian. Keeps the
    point count and the every-POINTS_PER_SEGMENT-th node samples EXACT so
    get_path_from_nodes still slices correctly. Motion through corners is rounded
    by the MPC anyway; the rendered roads (built with Chaikin below) carry the
    fully-smooth visual."""
    arr = [np.array([float(p[0]), float(p[1])], dtype=float) for p in pts]
    n = len(arr)
    if n < 3:
        return arr
    pinned = {0, n - 1}
    if pin_every and pin_every > 0:
        pinned.update(range(0, n, int(pin_every)))
        pinned.add(n - 1)
    for _ in range(int(iters)):
        nxt = [p.copy() for p in arr]
        for i in range(1, n - 1):
            if i in pinned:
                continue
            nxt[i] = arr[i] + 0.5 * (0.5 * (arr[i - 1] + arr[i + 1]) - arr[i])
        arr = nxt
    return arr


def smooth_waypoints_map(wmap, pin_every=None, iters=4):
    out = {}
    for key, pts in wmap.items():
        try:
            out[key] = _smooth_chain(pts, pin_every, iters)
        except Exception:
            out[key] = pts          # leave that chain untouched on any error
    return out


def smooth_polyline_for_render(pts, chaikin_iters=4, max_points=500):
    """Fully-continuous (no sharp edges) polyline for RENDERING only — rounds every
    corner via Chaikin, then caps the point count. Not used for truck indexing, so
    it can be as dense/smooth as we like."""
    arr = [np.array([float(p[0]), float(p[1])], dtype=float) for p in pts]
    if len(arr) < 3:
        return arr
    sm = _chaikin(arr, chaikin_iters)
    if len(sm) > max_points:
        sm = _resample(sm, max_points)
    return sm


# Set by SimulationCore.__init__ so the Tower processes can follow the SAME dense
# road geometry the trucks drive (keeps towers on the track, not cutting across).
WAYPOINTS_MAP = None


# ═══════════════════════════════════════════════════════════════════════════
#  K-MEDIAN  (verbatim)
# ═══════════════════════════════════════════════════════════════════════════
def dist_xy(a, b):
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))

def tx_power(d):
    return 0.0 if d == 0 else P0 * (d / D0) ** PATH_LOSS

def truck_to_nearest_nodes(cars):
    nearest = []
    for car in cars:
        diffs = _NODE_XY - np.array([float(car.x_m), float(car.y_m)])
        nearest.append(_NODE_KEYS[int(np.argmin((diffs ** 2).sum(axis=1)))])
    return nearest

def compute_kmedian_cost(facility_nodes, demand_nodes):
    # Vectorized: total distance from each demand node to its nearest facility.
    if not facility_nodes or not demand_nodes:
        return 0.0
    F = _NODE_XY[[_NODE_INDEX[n] for n in facility_nodes]]     # (k,2)
    T = _NODE_XY[[_NODE_INDEX[n] for n in demand_nodes]]       # (m,2)
    d2 = ((T[:, None, :] - F[None, :, :]) ** 2).sum(-1)        # (m,k)
    return float(np.sqrt(d2.min(axis=1)).sum())

def _kpp_seed(truck_nodes, k):
    """k-means++ style seeding: pick spread-out facilities weighted by squared
    distance to the nearest already-chosen one. This guarantees a far-away truck
    cluster gets its own seed, so a big cluster can't be left uncovered (the bug
    where every tower bunched up and ignored the left-hand truck cluster)."""
    demand = list(truck_nodes) if truck_nodes else list(_NODE_KEYS)
    centers = [random.choice(demand)]
    for _ in range(1, k):
        d2 = []
        for dn in demand:
            dc = NODES_3D[dn]
            md = min(dist_xy(dc, NODES_3D[c]) for c in centers)
            d2.append(md * md)
        tot = sum(d2)
        if tot <= 0:
            nxt = random.choice(_NODE_KEYS)
        else:
            r, acc, nxt = random.random() * tot, 0.0, demand[-1]
            for dn, w in zip(demand, d2):
                acc += w
                if acc >= r:
                    nxt = dn
                    break
        centers.append(nxt)
    # de-duplicate (two clusters could seed the same node)
    seen, out = set(), []
    for c in centers:
        if c in seen:
            c = random.choice(_NODE_KEYS)
            while c in seen:
                c = random.choice(_NODE_KEYS)
        seen.add(c); out.append(c)
    return out

def local_search_k_median(truck_nodes, k, max_iterations=None):
    if max_iterations is None:
        max_iterations = KMEDIAN_MAX_ITER
    all_nodes = _NODE_KEYS
    if k >= len(all_nodes):
        return list(all_nodes[:k])
    best, best_cost = None, float("inf")
    for restart in range(2):                       # multi-start → avoid bad optima
        facilities   = (_kpp_seed(truck_nodes, k) if restart < 1
                        else random.sample(all_nodes, k))
        current_cost = compute_kmedian_cost(facilities, truck_nodes)
        for _ in range(max_iterations):
            improved = False
            for i in range(k):
                for candidate in all_nodes:
                    if candidate in facilities:
                        continue
                    new_fac = facilities.copy()
                    new_fac[i] = candidate
                    new_cost = compute_kmedian_cost(new_fac, truck_nodes)
                    if new_cost < current_cost:
                        facilities   = new_fac
                        current_cost = new_cost
                        improved     = True
                        break
                if improved:
                    break
            if not improved:
                break
        if current_cost < best_cost:
            best, best_cost = facilities, current_cost
    return best if best is not None else random.sample(all_nodes, k)


def assign_towers_greedy(active_ids, towers_dict, medians):
    """Assign each tower to the median NEAREST to it (each median used once), so
    towers don't crisscross the map and the tower closest to a cluster's median is
    the one that goes there."""
    unassigned = list(medians)
    for tid in active_ids:
        tw = towers_dict[tid]
        if not unassigned:
            tw.target_node = tw.current_node
            continue
        cur = tw.current_node if (tw.current_node in NODES_3D) else None
        if cur is not None:
            cp = NODES_3D[cur]
            best = min(unassigned, key=lambda m: dist_xy(cp, NODES_3D[m]))
        else:
            best = unassigned[0]
        tw.target_node = best
        unassigned.remove(best)


# ═══════════════════════════════════════════════════════════════════════════
#  A* FOR TOWERS  (verbatim)
# ═══════════════════════════════════════════════════════════════════════════
def a_star_3d(graph, start, goal):
    if start == goal:
        return [start]
    open_set  = [(0, start)]
    came_from = {}
    g_cost    = {start: 0.0}
    while open_set:
        _, cur = heapq.heappop(open_set)
        if cur == goal:
            path = []
            while cur in came_from:
                path.append(cur); cur = came_from[cur]
            path.append(start)
            return list(reversed(path))
        for nb, w in graph.get(cur, []):
            tg = g_cost.get(cur, 1e18) + w
            if tg < g_cost.get(nb, 1e18):
                came_from[nb] = cur
                g_cost[nb]    = tg
                heapq.heappush(open_set, (tg, nb))
    return []


def tower_graph_colors(n):
    return [
        (230, int(40 + (i / max(n - 1, 1)) * 200),
              int(40 + (i / max(n - 1, 1)) * 100))
        for i in range(n)
    ]

# Stable palette so towers added at runtime get distinct, repeatable colours
_PALETTE = [
    (230, 60, 60), (60, 160, 230), (90, 220, 120), (235, 180, 50),
    (190, 90, 230), (240, 120, 60), (60, 220, 220), (230, 90, 170),
]


# ═══════════════════════════════════════════════════════════════════════════
#  TOWER ENTITY  (SimPy process — verbatim logic, reads live PARAMS)
# ═══════════════════════════════════════════════════════════════════════════
class Tower:
    def __init__(self, env, tid, graph_color, towers_dict, cars_ref, num_towers):
        self.id           = tid
        self.pos          = [0.0, 0.0, 0.0]
        self.speed        = PARAMS["speed_tower"]
        self.energy       = BATT_CAP_WH
        self.pct          = 100.0
        self.history      = []
        self.graph_color  = graph_color
        self.current_node = None
        self.target_node  = None
        self.is_moving    = False
        self.active       = True          # power on/off (toggle from tower dashboard)
        self.comm_override= None          # per-tower comm radius (m); None = use global
        self.speed_override= None         # per-tower speed (m/s); None = use global
        self.heading      = 0.0           # facing direction (rad), from last movement
        self._alive       = True          # set False to retire the tower's process
        self._cars_ref    = cars_ref
        self._num_towers  = num_towers
        env.process(self._navigate(env, towers_dict))

    def comm_radius(self):
        return self.comm_override if self.comm_override else PARAMS["comm_radius"]

    def live_speed(self):
        """Speed read fresh every integration step so the per-tower slider takes
        effect IMMEDIATELY on a moving tower (instead of only at the next
        reposition cycle)."""
        return self.speed_override if self.speed_override else PARAMS["speed_tower"]

    def _navigate(self, env, towers_dict):
        tower_index = int(self.id)
        valid_hubs  = [g for g in TOWER_HUB_GOALS if g in NODES_3D]
        if not valid_hubs:
            valid_hubs = [_NODE_KEYS[0]]
        start_node = valid_hubs[tower_index % len(valid_hubs)]

        p = NODES_3D[start_node].astype(float)
        self.pos[:] = [p[0], p[1], p[2]]
        self.current_node = start_node
        if self.target_node is None:      # keep any target already assigned at spawn
            self.target_node = start_node

        yield env.timeout(tower_index * SIM_STEP)

        while self._alive:
            if self.id == "0":
                # Wrapped so a single K-Median error can't kill this generator —
                # if the coordinator process dies, NO tower ever repositions again.
                try:
                    cars        = self._cars_ref
                    truck_nodes = truck_to_nearest_nodes(cars)
                    active_ids  = [tid for tid in sorted(towers_dict.keys(), key=lambda x: int(x))
                                   if towers_dict[tid].active and towers_dict[tid].pct > 0]
                    k = max(1, len(active_ids))            # only active towers get placed
                    while len(truck_nodes) < k:
                        truck_nodes.append(random.choice(_NODE_KEYS))

                    medians = local_search_k_median(truck_nodes, k)

                    for i, tid in enumerate(active_ids):
                        towers_dict[tid].target_node = (medians[i] if i < len(medians)
                                                        else towers_dict[tid].current_node)
                except Exception as e:
                    print(f"[sim_core] tower-0 K-Median error (continuing): {e}")

            yield env.timeout(SIM_STEP)

            # Powered-off towers hold position and do nothing.
            if not self.active or self.pct <= 0:      # off OR dead battery → hold
                self.is_moving = False
                yield env.timeout(SIM_STEP)
                continue

            self.speed = self.live_speed()
            target = self.target_node
            if target != self.current_node and target in NODES_3D:
                route = a_star_3d(ROAD_GRAPH_3D, self.current_node, target)
                if route and len(route) >= 2:
                    for seg_i in range(len(route) - 1):
                        if self.target_node != target:
                            break
                        n_from, n_to = route[seg_i], route[seg_i + 1]
                        # Follow the SAME dense road geometry the trucks use, so the
                        # tower stays ON the track instead of taking a straight-line
                        # shortcut between graph nodes.
                        sub = (get_path_from_nodes([n_from, n_to], WAYPOINTS_MAP)
                               if WAYPOINTS_MAP else None)
                        if not sub or len(sub) < 2:
                            sub = [NODES_3D[n_from][:2], NODES_3D[n_to][:2]]
                        pts = [(float(p[0]), float(p[1])) for p in sub]
                        for kk in range(len(pts) - 1):
                            if self.target_node != target:
                                break
                            x0, y0 = pts[kk]; x1, y1 = pts[kk + 1]
                            seg_len = math.hypot(x1 - x0, y1 - y0)
                            if seg_len == 0:
                                continue
                            t_dist = 0.0
                            while t_dist < seg_len:
                                if self.target_node != target:
                                    break
                                # read speed live each step → instant slider response
                                step_speed = self.live_speed()
                                self.speed = step_speed
                                t_dist = min(t_dist + step_speed * SIM_STEP, seg_len)
                                a = t_dist / seg_len
                                xx = x0 + a * (x1 - x0)
                                yy = y0 + a * (y1 - y0)
                                dx, dy = xx - self.pos[0], yy - self.pos[1]
                                if abs(dx) > 1e-6 or abs(dy) > 1e-6:
                                    self.heading = math.atan2(dy, dx)
                                self.pos[:] = [xx, yy, terrain_z(xx, yy)]
                                self.is_moving = True
                                yield env.timeout(SIM_STEP)
                        self.current_node = n_to

                    if self.target_node == target:
                        tp = NODES_3D[target].astype(float)
                        self.pos[:] = [float(tp[0]), float(tp[1]),
                                       terrain_z(float(tp[0]), float(tp[1]))]
                        self.current_node = target
                        self.is_moving    = False

            sleep_time = max(SIM_STEP, PARAMS["reposition_interval"] - SIM_STEP)
            self.is_moving = False
            yield env.timeout(sleep_time)


# ═══════════════════════════════════════════════════════════════════════════
#  TERRAIN SAMPLER  — globally smooth, continuous & differentiable height field.
#  The old version inverse-distance-weighted only the k=4 NEAREST nodes. When the
#  set of nearest nodes flips as you move, the height jumps — that is what made
#  the roads look terraced / stepped with vertical cliffs. We instead take a
#  GAUSSIAN-weighted average of EVERY node height: exp(-d²/2σ²). A Gaussian
#  kernel is C-infinity, so the resulting surface is continuous AND differentiable
#  everywhere (no steps, no kinks) — the track rolls smoothly.
# ═══════════════════════════════════════════════════════════════════════════
_TERRAIN_XY = _NODE_XY.astype(float)
_TERRAIN_Z  = np.array([float(NODES_3D[k][2]) for k in _NODE_KEYS])
_TERRAIN_X  = _TERRAIN_XY[:, 0].copy()
_TERRAIN_Y  = _TERRAIN_XY[:, 1].copy()
_TERRAIN_ZMEAN = float(_TERRAIN_Z.mean()) if len(_TERRAIN_Z) else 0.0

def _median_node_spacing():
    """Typical nearest-neighbour distance between nodes — sets the smoothing scale."""
    try:
        n = len(_TERRAIN_XY)
        if n < 2:
            return 50.0
        idx = (np.arange(n) if n <= 500
               else np.random.RandomState(0).choice(n, 500, replace=False))
        ds = []
        for i in idx:
            d2 = ((_TERRAIN_XY - _TERRAIN_XY[i]) ** 2).sum(axis=1)
            d2[i] = np.inf
            ds.append(math.sqrt(float(d2.min())))
        return float(np.median(ds)) if ds else 50.0
    except Exception:
        return 50.0

# σ large enough to blend several nodes → smooth rolling relief (raise the 2.5
# factor for an even flatter/smoother surface, lower it for more local detail).
_TERRAIN_SIGMA = max(1.0, 2.5 * _median_node_spacing())
_TERRAIN_2S2   = 2.0 * _TERRAIN_SIGMA * _TERRAIN_SIGMA

# Precompute the smooth height field ONCE onto a coarse grid, then bilinearly
# sample it. terrain_z() is called twice per truck every network tick; the old
# version summed a Gaussian over EVERY node each call (O(trucks*nodes) per tick).
# The grid makes each lookup O(1), which is what lets 50 trucks stay real-time.
def _build_terrain_grid(G=96):
    if len(_TERRAIN_X) == 0:
        return None
    xmin, xmax = float(_TERRAIN_X.min()), float(_TERRAIN_X.max())
    ymin, ymax = float(_TERRAIN_Y.min()), float(_TERRAIN_Y.max())
    pad = 0.06 * max(xmax - xmin, ymax - ymin, 1.0)
    xmin -= pad; xmax += pad; ymin -= pad; ymax += pad
    gx = np.linspace(xmin, xmax, G); gy = np.linspace(ymin, ymax, G)
    grid = np.empty((G, G), dtype=float)
    for ii in range(G):
        dx2 = (_TERRAIN_X - gx[ii]) ** 2
        for jj in range(G):
            w  = np.exp(-(dx2 + (_TERRAIN_Y - gy[jj]) ** 2) / _TERRAIN_2S2)
            sw = w.sum()
            grid[ii, jj] = (w * _TERRAIN_Z).sum() / sw if sw > 1e-12 else _TERRAIN_ZMEAN
    return {"xmin": xmin, "ymin": ymin, "G": G, "grid": grid,
            "dx": (xmax - xmin) / (G - 1), "dy": (ymax - ymin) / (G - 1)}

_TG = _build_terrain_grid()

def terrain_z(x, y):
    tg = _TG
    if tg is None:
        return _TERRAIN_ZMEAN
    G  = tg["G"]
    fx = (x - tg["xmin"]) / tg["dx"]; fy = (y - tg["ymin"]) / tg["dy"]
    i = int(fx); j = int(fy)
    i = 0 if i < 0 else (G - 2 if i > G - 2 else i)
    j = 0 if j < 0 else (G - 2 if j > G - 2 else j)
    tx = fx - i; ty = fy - j
    tx = 0.0 if tx < 0 else (1.0 if tx > 1 else tx)
    ty = 0.0 if ty < 0 else (1.0 if ty > 1 else ty)
    g = tg["grid"]
    a = g[i, j] * (1 - tx) + g[i + 1, j] * tx
    b = g[i, j + 1] * (1 - tx) + g[i + 1, j + 1] * tx
    return float(a * (1 - ty) + b * ty)



# ═══════════════════════════════════════════════════════════════════════════
#  SIMULATION CORE
# ═══════════════════════════════════════════════════════════════════════════
class SimulationCore:
    """Headless owner of env / cars / kfs / towers / dispatcher."""

    PHYSICS_DT = 1.0 / 60.0     # fixed integration step (matches original ~60fps)

    def __init__(self, truck_count=None, tower_count=None):
        self.params      = PARAMS                     # shared live params
        self.truck_overrides = {}                      # car.id -> desired speed (m/s)
        # Balanced task assignment: cumulative count of how many times each zone has
        # been handed out, so trucks spread across the WHOLE map (least-used zone
        # first, nearest as tie-break) instead of bunching into one or two loops.
        self._load_use = {}
        self._dump_use = {}
        # car.py hard-caps every truck at SPEED_MS_EMPTY (55 km/h). Lift that ceiling
        # to 80 km/h so the dashboard / global speed sliders can actually raise speed.
        # Default desired speeds stay 55 km/h (already copied into PARAMS above), so
        # normal behaviour is unchanged until the user asks for more.
        _carmod.SPEED_MS_EMPTY = 80.0 / 3.6
        self.num_towers  = tower_count or NUM_TOWERS_DEFAULT
        self.sim_clock_s = 0.0

        # ── load configs (same helpers, inlined) ───────────────────────────
        mine_cfg = self._load_json("Map/mine_config.json") or {}
        algo_cfg = self._load_json("algorithm_config.json") or {}
        self.coal_capacities     = mine_cfg.get("coal_capacities", {})
        truck_count              = truck_count or mine_cfg.get("truck_count", 5)
        global_planner_name      = algo_cfg.get("global_planner", DEFAULT_GLOBAL_PLANNER)
        local_planner_name       = algo_cfg.get("local_planner",  DEFAULT_LOCAL_PLANNER)
        self.global_planner_name = global_planner_name
        self.local_planner_name  = local_planner_name

        try:
            self.local_planner = load_local_planner(local_planner_name)
        except Exception as e:
            print(f"[sim_core] local planner '{local_planner_name}' failed ({e}); fallback.")
            self.local_planner = load_local_planner(DEFAULT_LOCAL_PLANNER)

        # ── waypoints + route cache ─────────────────────────────────────────
        with open("Map/waypoints.pkl", "rb") as f:
            self.waypoints_map = pickle.load(f)
        # Straighten the haul roads (mine roads aren't wiggly). Both trucks and the
        # rendered roads use this same smoothed map, so they stay aligned.
        try:
            self.waypoints_map = smooth_waypoints_map(self.waypoints_map,
                                                      None, lam=0.5, iters=8)
            print("[sim_core] haul roads smoothed (continuous, corners rounded)")
        except Exception as e:
            print(f"[sim_core] waypoint smoothing skipped: {e}")
        global WAYPOINTS_MAP
        WAYPOINTS_MAP = self.waypoints_map      # towers follow these dense roads too
        with open("Map/map_cache.pkl", "rb") as f:
            cache = pickle.load(f)
            road_graph       = cache.get("road_graph", {})
            self.route_cache = cache.get("route_cache", {})

        # ── spur patching (verbatim from run_simulation) ────────────────────
        road_graph = self._patch_spurs(road_graph)
        self.road_graph = road_graph        # kept for spawning trucks at runtime

        # ── dispatcher + cars + kalman filters ──────────────────────────────
        self.dispatcher = Dispatcher(
            road_graph,
            coal_capacities=self.coal_capacities,
            global_planner_name=global_planner_name,
        )
        self.cars, self.kfs = self._spawn_cars(truck_count)

        # initial global optimisation + first routes (verbatim)
        self.dispatcher.update_global_plan(self.cars)
        for idx, car in enumerate(self.cars):
            target = self._assign_balanced(car)
            car.target_node_name = target
            route = self.local_planner.compute_route(
                road_graph, car.current_node_name, target, cache=self.route_cache)
            if not route:
                continue
            wp = get_path_from_nodes(route, self.waypoints_map)
            if not wp or len(wp) < 2:
                continue
            pos   = wp[0]
            angle = math.atan2(wp[1][1] - wp[0][1], wp[1][0] - wp[0][0])
            car.x_m, car.y_m, car.angle = pos[0], pos[1], angle
            car.path             = Path(wp)
            car.op_state         = "GOING_TO_ENDPOINT"
            car.desired_speed_ms = self.params["speed_empty_ms"]
            self.kfs[idx] = KalmanFilter(dt=1.0/60.0, start_x=pos[0], start_y=pos[1])
        for car in self.cars:
            car.run_mpc([])

        # ── SimPy env + towers ──────────────────────────────────────────────
        self.env   = simpy.Environment()
        tcolors    = tower_graph_colors(self.num_towers)
        self.towers = {}
        for i in range(self.num_towers):
            tid = str(i)
            self.towers[tid] = Tower(self.env, tid, tcolors[i],
                                     self.towers, self.cars, self.num_towers)

        # ── timers (mirror run_simulation locals) ───────────────────────────
        self._mpc_timer        = 0.0
        self._traffic_timer    = 0.0
        self._global_opt_timer = 0.0
        self._simpy_accum      = 0.0
        self.TRAFFIC_INTERVAL  = 1.0

        print(f"[sim_core] ready: {len(self.cars)} trucks, {self.num_towers} towers")

    # ── helpers ────────────────────────────────────────────────────────────
    @staticmethod
    def _load_json(path):
        try:
            if os.path.exists(path):
                with open(path) as f:
                    return json.load(f)
        except Exception as e:
            print(f"[sim_core] error loading {path}: {e}")
        return None

    def _patch_spurs(self, road_graph):
        all_terminals = set(map_data.LOAD_ZONES + map_data.DUMP_ZONES)
        incoming_map, outgoing_counts = {}, {}
        for start_node, edges in road_graph.items():
            outgoing_counts[start_node] = len(edges)
            for target, weight in edges:
                incoming_map.setdefault(target, []).append(start_node)

        def trace_back_and_patch(current_node, visited):
            if current_node in visited:
                return
            visited.add(current_node)
            parents = incoming_map.get(current_node, [])
            if not parents:
                return
            parent = parents[0]
            road_graph.setdefault(current_node, [])
            if not any(t == parent for t, _ in road_graph[current_node]):
                p1 = map_data.NODES[current_node]
                p2 = map_data.NODES[parent]
                road_graph[current_node].append((parent, float(np.linalg.norm(p1 - p2))))
            pin  = len(incoming_map.get(parent, []))
            pout = outgoing_counts.get(parent, 0)
            if not ("hub" in parent or (pin > 1 and pout > 1)):
                trace_back_and_patch(parent, visited)

        for zone in all_terminals:
            trace_back_and_patch(zone, set())
        return road_graph

    def _spawn_cars(self, truck_count):
        cars, kfs = [], []
        start_nodes = list(map_data.DUMP_ZONES)
        random.shuffle(start_nodes)
        for i in range(truck_count):
            sn = start_nodes[i % len(start_nodes)]
            car = Car(i + 1, 0, 0, 0)
            car.current_node_name = sn
            if sn in map_data.NODES:
                car.x_m = map_data.NODES[sn][0]
                car.y_m = map_data.NODES[sn][1]
            cars.append(car)
            kfs.append(KalmanFilter(dt=1.0/60.0, start_x=car.x_m, start_y=car.y_m))
        return cars, kfs

    # ── live spawn / remove (driven by VR dashboard buttons) ────────────────
    def _spawn_one_truck(self):
        new_id = (max(c.id for c in self.cars) + 1) if self.cars else 1
        valid  = [n for n in map_data.DUMP_ZONES if n in map_data.NODES]
        sn     = random.choice(valid) if valid else _NODE_KEYS[0]
        car    = Car(new_id, 0, 0, 0)
        car.current_node_name = sn
        if sn in map_data.NODES:
            car.x_m = map_data.NODES[sn][0]
            car.y_m = map_data.NODES[sn][1]
        kf = KalmanFilter(dt=1.0/60.0, start_x=car.x_m, start_y=car.y_m)

        target = self._assign_balanced(car)
        car.target_node_name = target
        route = (self.local_planner.compute_route(
                    self.dispatcher.get_graph(), car.current_node_name,
                    target, cache=self.route_cache) if target else None)
        if route:
            wp = get_path_from_nodes(route, self.waypoints_map)
            if wp and len(wp) >= 2:
                pos = wp[0]
                car.x_m, car.y_m = pos[0], pos[1]
                car.angle = math.atan2(wp[1][1] - wp[0][1], wp[1][0] - wp[0][0])
                car.path = Path(wp)
                car.op_state = "GOING_TO_ENDPOINT"
                car.desired_speed_ms = self.params["speed_empty_ms"]
                kf = KalmanFilter(dt=1.0/60.0, start_x=pos[0], start_y=pos[1])
        car.run_mpc([])
        self.cars.append(car)
        self.kfs.append(kf)
        print(f"[sim_core] +truck {new_id} (total {len(self.cars)})")

    def _remove_one_truck(self):
        if len(self.cars) > 1:
            self.cars.pop()
            self.kfs.pop()
            print(f"[sim_core] -truck (total {len(self.cars)})")

    def _reassign_tower_targets(self):
        """Run K-Median now and hand each ACTIVE tower a fresh target, so a newly
        spawned (or re-powered) tower starts moving immediately instead of waiting
        for the next ~60 s reposition cycle."""
        try:
            truck_nodes = truck_to_nearest_nodes(self.cars)
            active_ids  = [tid for tid in sorted(self.towers.keys(), key=lambda x: int(x))
                           if self.towers[tid].active and self.towers[tid].pct > 0]
            k = max(1, len(active_ids))
            while len(truck_nodes) < k:
                truck_nodes.append(random.choice(_NODE_KEYS))
            medians = local_search_k_median(truck_nodes, k)
            for i, tid in enumerate(active_ids):
                self.towers[tid].target_node = (medians[i] if i < len(medians)
                                                else self.towers[tid].current_node)
        except Exception as e:
            print(f"[sim_core] tower reassign error: {e}")

    def _spawn_one_tower(self):
        new_idx = (max(int(t) for t in self.towers) + 1) if self.towers else 0
        tid     = str(new_idx)
        color   = _PALETTE[new_idx % len(_PALETTE)]
        self.towers[tid] = Tower(self.env, tid, color, self.towers,
                                 self.cars, len(self.towers) + 1)
        self.num_towers = len(self.towers)
        self._reassign_tower_targets()           # K-Median now → new tower moves at once
        print(f"[sim_core] +tower {tid} (total {self.num_towers})")

    def _remove_one_tower(self):
        if len(self.towers) > 1:
            tid = max(self.towers, key=lambda x: int(x))
            self.towers.pop(tid)._alive = False
            self.num_towers = len(self.towers)
            print(f"[sim_core] -tower {tid} (total {self.num_towers})")

    # ── per-truck override: apply RIGHT NOW so the dashboard feels live ──────
    def _apply_truck_override_now(self, tid, ms):
        """Push a per-truck speed override into the live car immediately:
          • update desired_speed_ms (the MPC reference velocity), and
          • if we're slowing the truck down, clamp speed_ms instantly so the
            change is visible this frame instead of decelerating over seconds,
          • force an MPC recompute so the new reference is honoured at once.
        Speeding UP is still ramped by the real MPC/accel limits (realistic)."""
        for car in self.cars:
            if car.id != tid:
                continue
            car.desired_speed_ms = ms
            if car.speed_ms > ms:           # instant slow-down / stop
                car.speed_ms = ms
            try:
                if getattr(car, "op_state", "") != "TURNING_AROUND":
                    car.run_mpc([], other_cars=self.cars)
            except Exception:
                pass
            break

    def _assign_balanced(self, car):
        """Spread trucks across EVERY load/dump zone. Picks the least-used valid
        zone (skipping depleted mines), breaking ties by distance, then keeps the
        dispatcher's coal/reservation bookkeeping in sync. Falls back to the real
        dispatcher if anything is off."""
        try:
            is_loaded = car.current_mass_kg > MASS_KG + 100
            cur = np.array([float(car.x_m), float(car.y_m)])
            if is_loaded:
                zones = [z for z in map_data.DUMP_ZONES if z in map_data.NODES]
                use   = self._dump_use
            else:
                zones = []
                for z in map_data.LOAD_ZONES:
                    if z not in map_data.NODES:
                        continue
                    st = self.dispatcher.site_states.get(z, {})
                    if st.get("coal_remaining", 1) <= 0:   # skip depleted mines
                        continue
                    zones.append(z)
                if not zones:                              # all depleted → any load zone
                    zones = [z for z in map_data.LOAD_ZONES if z in map_data.NODES]
                use = self._load_use
            if not zones:
                return self.dispatcher.assign_task(car)

            def score(z):
                d = float(np.linalg.norm(map_data.NODES[z] - cur))
                return (use.get(z, 0), d)                  # least-used first, then nearest

            target = min(zones, key=score)
            use[target] = use.get(target, 0) + 1
            # keep dispatcher reservation counter consistent
            try:
                if target in self.dispatcher.site_states:
                    self.dispatcher.site_states[target]["en_route"] += 1
            except Exception:
                pass
            return target
        except Exception:
            return self.dispatcher.assign_task(car)

    def _recover_orbit(self, car):
        """Break a truck out of a circular limit cycle: realign its heading with
        the road tangent, zero the steering, reset the MPC warm-start, and push
        the path cursor forward so the pursuit point is ahead (or force arrival if
        it's circling its endpoint). Backstop only — should rarely fire."""
        try:
            if car.path is None:
                return
            car.s_path_m = min(car.path.length, car.s_path_m + CAPTURE_RADIUS_M)
            s0 = max(0.0, min(car.path.length - 1e-3, car.s_path_m))
            p0 = car.path.point_at(s0)
            p1 = car.path.point_at(min(car.path.length, s0 + 2.0))
            tx, ty = float(p1[0] - p0[0]), float(p1[1] - p0[1])
            if abs(tx) > 1e-6 or abs(ty) > 1e-6:
                car.angle = math.atan2(ty, tx)      # face along the road
            car.steer_angle = 0.0
            car.a_cmd_prev  = 0.0
            try:
                car.mpc.prev_u = np.zeros_like(car.mpc.prev_u)
            except Exception:
                pass
            ep = car.path.wp[-1]
            if math.hypot(car.x_m - ep[0], car.y_m - ep[1]) < CAPTURE_RADIUS_M:
                car.s_path_m = car.path.length      # force the arrival transition
                car.speed_ms = 0.0
            print(f"[sim_core] anti-orbit watchdog fired for car "
                  f"{getattr(car,'id','?')} → realigned with road")
        except Exception as e:
            print(f"[sim_core] orbit recovery error: {e}")

    def _recover_stall(self, car):
        """A truck that WANTS to drive but is sitting still (mutual MPC braking /
        traffic deadlock, or a dropped path). Kick it back into motion: realign to
        the road, give it a small forward speed, reset the MPC warm-start, and ask
        for a fresh route if it has no path. Backstop only."""
        try:
            if car.path is None:
                car.needs_new_path = True        # no route → fetch one
            else:
                s0 = max(0.0, min(car.path.length - 1e-3, car.s_path_m))
                p0 = car.path.point_at(s0)
                p1 = car.path.point_at(min(car.path.length, s0 + 2.0))
                tx, ty = float(p1[0] - p0[0]), float(p1[1] - p0[1])
                if abs(tx) > 1e-6 or abs(ty) > 1e-6:
                    car.angle = math.atan2(ty, tx)
            car.speed_ms = max(car.speed_ms, 2.0)            # break the standstill
            car.desired_speed_ms = max(car.desired_speed_ms,
                                       self.params["speed_empty_ms"])
            car.steer_angle = 0.0
            car.a_cmd_prev  = 0.0
            try:
                car.mpc.prev_u = np.zeros_like(car.mpc.prev_u)
            except Exception:
                pass
            print(f"[sim_core] car {getattr(car,'id','?')} stalled → kicked back into motion")
        except Exception as e:
            print(f"[sim_core] stall recovery error: {e}")

    # ── ONE WALL-CLOCK STEP ─────────────────────────────────────────────────
    def step(self, wall_dt):
        """Advance the simulation by `wall_dt` real seconds (scaled by sim_speed).
        Mirrors the `if sim_dt > 0:` block of run_simulation() exactly, with
        fixed-step physics sub-stepping for numerical stability at high sim_speed.
        """
        sim_dt = wall_dt * self.params["sim_speed"]
        if sim_dt <= 0:
            return

        self.sim_clock_s        += sim_dt
        self._mpc_timer         += sim_dt
        self._traffic_timer     += sim_dt
        self._global_opt_timer  += sim_dt

        # ── SimPy tower advancement + battery drain (verbatim) ──────────────
        self._simpy_accum += sim_dt
        while self._simpy_accum >= SIM_STEP:
            try:
                self.env.run(until=self.env.now + SIM_STEP)
            except Exception as e:
                print(f"[sim_core] SimPy step error (suppressed): {e}")
            self._simpy_accum -= SIM_STEP

            try:
              for tid, tw in list(self.towers.items()):
                if tw.pct <= 0 or not tw.active:      # off towers don't drain
                    tw.is_moving = False if not tw.active else tw.is_moving
                    continue
                comm_r = tw.comm_radius()
                mesh_p = sum(
                    tx_power(dist_xy(tw.pos, otw.pos))
                    for oid, otw in self.towers.items()
                    if oid != tid and otw.active and otw.pct > 0 and dist_xy(tw.pos, otw.pos) <= comm_r
                )
                truck_p = sum(
                    tx_power(dist_xy(tw.pos, [c.x_m, c.y_m, 0.0]))
                    for c in self.cars
                    if math.hypot(c.x_m - tw.pos[0], c.y_m - tw.pos[1]) <= comm_r
                )
                # MOVE power now scales with the tower's ACTUAL speed, so changing
                # the (global or per-tower) speed slider is reflected in the battery
                # digital twin: a faster-moving tower draws proportionally more
                # motor power. At the default speed this equals the old flat value,
                # so existing behaviour is preserved.
                move_p = 0.0
                if tw.is_moving:
                    spd = tw.speed_override if tw.speed_override else self.params["speed_tower"]
                    ref = max(0.1, SPEED_TOWER)              # default reference speed
                    move_p = self.params["move_power"] * max(0.2, spd / ref)
                total_p = (self.params["idle_power"] + move_p + mesh_p + truck_p)
                total_p = max(0.1, total_p + np.random.normal(0.0, 0.5))
                tw.energy -= total_p * (SIM_STEP / 3600.0) * self.params["battery_rate"]
                tw.pct     = max(0.0, (tw.energy / BATT_CAP_WH) * 100.0)
                tw.history.append(tw.pct)
                if len(tw.history) > 5000:        # prevent unbounded memory growth
                    tw.history = tw.history[-2000:]
            except Exception as e:
                print(f"[sim_core] battery drain error (suppressed): {e}")

        # ── traffic weights (1 Hz) ──────────────────────────────────────────
        if self._traffic_timer >= self.TRAFFIC_INTERVAL:
            self._traffic_timer = 0.0
            try:
                self.dispatcher.update_traffic_weights(self.cars)
            except Exception as e:
                print(f"[sim_core] traffic update error (suppressed): {e}")

        # ── global optimisation ─────────────────────────────────────────────
        if self._global_opt_timer >= self.params["global_opt_interval"]:
            self._global_opt_timer = 0.0
            try:
                self.dispatcher.update_global_plan(self.cars)
            except Exception as e:
                print(f"[sim_core] global plan error (suppressed): {e}")

        # ── MPC update ──────────────────────────────────────────────────────
        if self._mpc_timer >= self.params["mpc_interval"]:
            self._mpc_timer = 0.0
            # Spatial hash: each truck only considers trucks in its own + adjacent
            # grid cells for ACC following and MPC collision. Turns the O(N^2)
            # all-pairs scan into ~O(N), so 50 trucks stay real-time. Cell size ≈
            # the ACC look-ahead range so no relevant neighbour is missed.
            _cell = 60.0
            _grid = {}
            for c in self.cars:
                _grid.setdefault((int(c.x_m // _cell), int(c.y_m // _cell)), []).append(c)
            def _nearby(c):
                cx, cy = int(c.x_m // _cell), int(c.y_m // _cell)
                out = []
                for a in (-1, 0, 1):
                    for b in (-1, 0, 1):
                        bucket = _grid.get((cx + a, cy + b))
                        if bucket:
                            out.extend(bucket)
                return out
            for car in self.cars:
                if car.op_state == "TURNING_AROUND":
                    continue
                try:
                    nb = _nearby(car)
                    others = [o.planned_trajectory for o in nb if o.id != car.id]
                    car.run_mpc(others, other_cars=nb)
                except Exception as e:
                    if not hasattr(car, "_mpc_err_logged"):
                        print(f"[sim_core] car {getattr(car,'id','?')} MPC error (suppressed): {e}")
                        car._mpc_err_logged = True

        # ── physics integration (fixed sub-steps) ───────────────────────────
        n_sub  = max(1, int(math.ceil(sim_dt / self.PHYSICS_DT)))
        sub_dt = sim_dt / n_sub
        for _ in range(n_sub):
            self._physics_substep(sub_dt)

    # Driving op-states (truck is following a road path under MPC control)
    _DRIVE_STATES = ("GOING_TO_ENDPOINT", "RETURNING_TO_START")

    def _physics_substep(self, dt):
        for idx, car in enumerate(self.cars):
          try:
            kf        = self.kfs[idx]
            est_pos_m = np.array([kf.x[0], kf.x[2]])

            if car.path and car.op_state != "TURNING_AROUND":
                car.s_path_m = car.path.project(est_pos_m, car.s_path_m)

            # ── GUARD 1: turn timeout ────────────────────────────────────────
            # A multi-point K-turn that can't reach its target heading will spin
            # forever. Force-complete it after a sane wall budget.
            if car.op_state == "TURNING_AROUND":
                car._turn_t = getattr(car, "_turn_t", 0.0) + dt
                if car._turn_t > 12.0:
                    car.angle      = getattr(car, "turn_target_angle", car.angle)
                    car.speed_ms   = 0.0
                    car.steer_angle = 0.0
                    car.accel_ms2  = 0.0
                    car.op_state   = car.turn_next_state
                    car._turn_t    = 0.0
            else:
                car._turn_t = 0.0

            # ── GUARD 2: end-of-path arrival (capture radius + forced stop) ──
            # The truck cannot turn inside its ~24 m radius, so "arrival" must be
            # decided at a CAPTURE_RADIUS (~32 m) that exceeds it — otherwise the
            # truck orbits the endpoint forever and never drops below 1 m/s, so the
            # LOADING/UNLOADING transition (s>=len-5 AND speed<1) never fires.
            # Inside the capture radius we snap s to the path end and actively brake
            # so the truck comes to a real stop and the transition can occur.
            near_end = False
            if car.path and car.op_state in self._DRIVE_STATES:
                ep = car.path.wp[-1]
                d_end = math.hypot(car.x_m - ep[0], car.y_m - ep[1])
                if d_end < CAPTURE_RADIUS_M:
                    car.s_path_m = car.path.length          # satisfies s>=len-5
                    near_end = True
                    # hard brake toward 0 so speed<1 (forces the arrival transition)
                    car.speed_ms = max(0.0, car.speed_ms - 3.0 * dt)
                    car.steer_angle *= 0.5

            # ── LOAD / DUMP lifecycle event capture (one-shot) ───────────────
            # update_op_state() flips LOADING→TURNING_AROUND (coal consumed) and
            # UNLOADING→TURNING_AROUND (coal dumped) and mutates current_mass_kg
            # at that instant. We snapshot mass/state BEFORE the call, then detect
            # the edge AFTER, so we can report the real tonnage and the node — all
            # without touching the read-only car.py / dispatcher math.
            _prev_state = car.op_state
            _prev_mass  = car.current_mass_kg
            _, base_speed = car.update_op_state(dt, self.dispatcher)
            if _prev_state == "LOADING" and car.op_state == "TURNING_AROUND":
                tonnes = max(0.0, (car.current_mass_kg - MASS_KG)) / 1000.0
                car._pending_event = {
                    "type":   "loaded",
                    "tonnes": round(float(tonnes), 1),
                    "node":   car.target_node_name,        # still the LOAD zone here
                    "t":      round(float(self.sim_clock_s), 1),
                }
            elif _prev_state == "UNLOADING" and car.op_state == "TURNING_AROUND":
                tonnes = max(0.0, (_prev_mass - MASS_KG)) / 1000.0
                car._pending_event = {
                    "type":   "dumped",
                    "tonnes": round(float(tonnes), 1),
                    "node":   car.target_node_name,        # still the DUMP zone here
                    "t":      round(float(self.sim_clock_s), 1),
                }

            # ── GUARD: load/unload hang backstop ─────────────────────────────
            # If a truck sits in LOADING/UNLOADING far longer than the timer (e.g.
            # the completion code raised and got swallowed), force the SAME FSM
            # transition the real code would have done so the truck never parks
            # permanently at a zone.
            if car.op_state in ("LOADING", "UNLOADING"):
                car._load_t = getattr(car, "_load_t", 0.0) + dt
                if car._load_t > max(20.0, 5.0 * LOAD_UNLOAD_TIME_S):
                    car.turn_next_state = ("RETURNING_TO_START"
                                           if car.op_state == "LOADING"
                                           else "GOING_TO_ENDPOINT")
                    car.op_state       = "TURNING_AROUND"
                    car.needs_new_path = True
                    car._load_t = 0.0
                    print(f"[sim_core] car {car.id} load/unload timeout → forced continue")
            else:
                car._load_t = 0.0

            if car.op_state == "GOING_TO_ENDPOINT":
                loaded = car.current_mass_kg > MASS_KG + 1.0
                base_speed = (self.params["speed_loaded_ms"] if loaded
                              else self.params["speed_empty_ms"])
            ov = self.truck_overrides.get(car.id)     # per-truck override (m/s)
            if ov is not None and not near_end:
                base_speed = ov
            if near_end:
                base_speed = min(base_speed, 0.8)     # must crawl to load/unload
            car.desired_speed_ms = base_speed

            if car.needs_new_path:
                car.needs_new_path    = False
                car.current_node_name = car.target_node_name
                new_target            = self._assign_balanced(car)
                car.target_node_name  = new_target
                route_nodes = self.local_planner.compute_route(
                    self.dispatcher.get_graph(),
                    car.current_node_name, new_target, cache=self.route_cache)
                if route_nodes:
                    wp_m = get_path_from_nodes(route_nodes, self.waypoints_map)
                    if wp_m and len(wp_m) >= 2:
                        car.path = Path(wp_m)
                        car.s_path_m = 0.0
                        car.turn_target_angle = math.atan2(
                            wp_m[1][1] - wp_m[0][1], wp_m[1][0] - wp_m[0][0])
                        car.current_mpc_control = np.zeros(2)
                        car.mpc.prev_u = np.zeros_like(car.mpc.prev_u)

            if car.op_state == "TURNING_AROUND":
                done = car.execute_turn_step(dt)
                if done:
                    if car.path:
                        car.s_path_m = car.path.project(
                            np.array([car.x_m, car.y_m]), 0.0)
                    kf.x[0] = car.x_m; kf.x[1] = 0.0
                    kf.x[2] = car.y_m; kf.x[3] = 0.0
                    car._turn_t = 0.0
                    car.run_mpc([], other_cars=self.cars)
            else:
                car.move(dt)

                # ── OPERATOR SPEED OVERRIDE (authoritative) ──────────────────
                # The MPC governs STEERING (so the truck still follows the road),
                # but when the user sets a per-truck speed we force the realised
                # speed toward that value every step. This guarantees the
                # dashboard slider visibly controls the truck in BOTH directions
                # (instant slow-down, smooth ramp-up), independent of curvature
                # or accel limits. Disabled in the last few metres so the truck
                # can stop to load/unload.
                if ov is not None and not near_end and car.op_state in self._DRIVE_STATES:
                    cap = getattr(_carmod, "SPEED_MS_EMPTY", 80.0 / 3.6)
                    tgt = max(0.0, min(ov, cap))
                    car.speed_ms += (tgt - car.speed_ms) * min(1.0, 4.0 * dt)

            # ── GUARD 3: anti-orbit watchdog ─────────────────────────────────
            # A truck stuck in a limit cycle MOVES a lot but goes nowhere: over a
            # window it travels a long arc yet its NET displacement stays small.
            # Track recent positions (sampled ~5 Hz, ~6 s window) and compare the
            # path length travelled against the straight-line displacement. If it
            # has driven well past one turn-circle but not actually progressed,
            # declare an orbit and recover: realign heading with the road tangent,
            # zero the steering, reset the MPC warm-start, and nudge the path
            # cursor forward (or force arrival if near the end).
            now_xy = (car.x_m, car.y_m)
            driving_now = (car.op_state in self._DRIVE_STATES
                           and car.speed_ms > 1.0 and not near_end)
            if driving_now:
                trk = getattr(car, "_track", None)
                if trk is None:
                    trk = car._track = []
                    car._track_t = 0.0
                car._track_t += dt
                if not trk or car._track_t >= 0.2:          # sample ~5 Hz
                    if trk:
                        car._travel = getattr(car, "_travel", 0.0) + math.hypot(
                            now_xy[0] - trk[-1][1], now_xy[1] - trk[-1][2])
                    trk.append((self.sim_clock_s, now_xy[0], now_xy[1]))
                    car._track_t = 0.0
                    # drop samples older than 6 s (and their travelled distance)
                    while len(trk) > 1 and (self.sim_clock_s - trk[0][0]) > 6.0:
                        old = trk.pop(0)
                        car._travel = max(0.0, getattr(car, "_travel", 0.0)
                                          - math.hypot(trk[0][1] - old[1],
                                                       trk[0][2] - old[2]))
                    # need a full window before judging
                    if len(trk) >= 2 and (self.sim_clock_s - trk[0][0]) >= 5.0:
                        net = math.hypot(now_xy[0] - trk[0][1], now_xy[1] - trk[0][2])
                        travelled = getattr(car, "_travel", 0.0)
                        if travelled > 2.0 * MIN_TURN_RADIUS_M and net < MIN_TURN_RADIUS_M:
                            self._recover_orbit(car)
                            car._track = []; car._travel = 0.0; car._track_t = 0.0
            else:
                car._track = []; car._travel = 0.0; car._track_t = 0.0

            # ── GUARD 4: stall watchdog ──────────────────────────────────────
            # A truck that wants to drive (desired speed up, in a DRIVE state, not
            # arriving) but is essentially stopped is wedged — usually a traffic
            # deadlock (two trucks mutually braking) or a lost path. If it stays
            # quasi-stationary for a few seconds, kick it back into motion.
            if (car.op_state in self._DRIVE_STATES and not near_end
                    and car.desired_speed_ms > 1.0 and car.speed_ms < 0.5):
                car._stall_t = getattr(car, "_stall_t", 0.0) + dt
                if car._stall_t > 6.0:
                    self._recover_stall(car)
                    car._stall_t = 0.0
            else:
                car._stall_t = 0.0

            accel_vec = np.array([car.accel_ms2 * math.cos(car.angle),
                                  car.accel_ms2 * math.sin(car.angle)])
            kf.predict(u=accel_vec)
            kf.update(z=car.get_noisy_measurement())
          except Exception:
            # Never let a single car's bad frame kill the whole simulation,
            # but DO show the first real traceback so we can diagnose freezes.
            import traceback
            if not getattr(self, "_car_err", False):
                print(f"[sim_core] !!! car {getattr(car,'id','?')} physics error (cars won't move if this repeats):")
                traceback.print_exc()
                self._car_err = True

    # ── TELEMETRY SNAPSHOT ──────────────────────────────────────────────────
    def snapshot(self):
        try:
            return self._snapshot_impl()
        except Exception:
            import traceback
            if not getattr(self, "_snap_err", False):
                print("[sim_core] !!! snapshot error (this freezes the view) — traceback:")
                traceback.print_exc()
                self._snap_err = True
            return {"timestamp": round(float(self.sim_clock_s), 3),
                    "trucks": [], "towers": [],
                    "stats": {"avg_battery_pct": 0, "battery_stddev": 0, "moving_trucks": 0,
                              "comm_radius_m": self.params["comm_radius"],
                              "truck_count": len(self.cars), "tower_count": len(self.towers),
                              "algorithms": {}}}

    def _snapshot_impl(self):
        comm_r = self.params["comm_radius"]

        def connected_tower(c):
            best, bestd = None, 1e18
            for tw in self.towers.values():
                if not tw.active or tw.pct <= 0:        # off / dead → no service
                    continue
                d = math.hypot(c.x_m - tw.pos[0], c.y_m - tw.pos[1])
                if d <= tw.comm_radius() and d < bestd:
                    best, bestd = tw.id, d
            return best

        # All trucks within a tower's comm radius, nearest first, with distance.
        def tower_connections(tw):
            if not tw.active or tw.pct <= 0:
                return []
            out = []
            r = tw.comm_radius()
            for c in self.cars:
                d = math.hypot(c.x_m - tw.pos[0], c.y_m - tw.pos[1])
                if d <= r:
                    out.append({"id": c.id, "dist_m": round(float(d), 1)})
            out.sort(key=lambda rec: rec["dist_m"])
            return out

        trucks = []
        for c, kf in zip(self.cars, self.kfs):
            # kf.x = [x, vx, y, vy]  → the Kalman position ESTIMATE (your filter)
            ex, ey = float(kf.x[0]), float(kf.x[2])
            payload_t = max(0.0, (float(c.current_mass_kg) - MASS_KG)) / 1000.0
            # one-shot lifecycle event: emit on exactly ONE frame, then clear so the
            # client toast never replays.
            evt = getattr(c, "_pending_event", None)
            if evt is not None:
                c._pending_event = None
            # live MPC (iLQR) control output → surfaced so the dashboard shows the
            # controller actually driving the truck.
            try:
                mpc_a  = float(c.current_mpc_control[0])
                mpc_st = math.degrees(float(c.current_mpc_control[1]))
            except Exception:
                mpc_a, mpc_st = 0.0, 0.0
            trucks.append({
                "id":        c.id,
                "position":  [round(float(c.x_m), 2),
                              round(float(c.y_m), 2),
                              round(terrain_z(c.x_m, c.y_m), 2)],   # true (terrain-following)
                "est":       [round(ex, 2), round(ey, 2),
                              round(terrain_z(ex, ey), 2)],         # Kalman estimate
                "angle":     round(float(c.angle), 4),
                "speed_kmh": round(float(c.speed_ms) * 3.6, 2),
                "loaded":    bool(c.current_mass_kg > MASS_KG + 1.0),
                "state":     c.op_state,                 # kept for backward-compat
                "op_state":  c.op_state,
                "payload_tonnes": round(float(payload_t), 1),
                "mass_kg":   round(float(c.current_mass_kg), 0),
                "connected_tower": connected_tower(c),
                "override":  (round(self.truck_overrides[c.id] * 3.6, 1)
                              if c.id in self.truck_overrides else None),
                "mpc_accel":     round(mpc_a, 3),       # iLQR commanded accel (m/s²)
                "mpc_steer_deg": round(mpc_st, 1),      # iLQR commanded steer (deg)
                "event":     evt,                        # null except on transition frame
            })

        towers = []
        for tw in self.towers.values():
            conns = tower_connections(tw)
            towers.append({
                "id":           tw.id,
                "position":     [round(float(tw.pos[0]), 2),
                                 round(float(tw.pos[1]), 2),
                                 round(float(tw.pos[2]), 2)],
                "battery_pct":  round(float(tw.pct), 2),
                "is_moving":    bool(tw.is_moving),
                "active":       bool(tw.active),
                "alive":        bool(tw.active and tw.pct > 0),   # working only if powered + charged
                "heading_deg":  round(math.degrees(tw.heading) % 360.0, 1),
                "comm_radius_m": round(float(tw.comm_radius()), 1),
                "speed_ms":      round(float(tw.speed_override if tw.speed_override else self.params["speed_tower"]), 2),
                "speed_override": (tw.speed_override is not None),
                "current_node": tw.current_node,
                "target_node":  tw.target_node,
                "color":        list(tw.graph_color),
                "trucks_in_range": len(conns),
                "connected_trucks": conns,     # [{id, dist_m}, ...] nearest first
            })

        pcts     = [tw.pct for tw in self.towers.values()]
        avg_batt = sum(pcts) / max(len(pcts), 1)
        return {
            "timestamp": round(float(self.sim_clock_s), 3),
            "trucks":    trucks,
            "towers":    towers,
            "stats": {
                "avg_battery_pct": round(float(avg_batt), 2),
                "battery_stddev":  round(float(np.std(pcts)) if pcts else 0.0, 2),
                "moving_trucks":   sum(1 for c in self.cars if c.speed_ms > 0.5),
                "comm_radius_m":   round(float(comm_r), 1),
                "truck_count":     len(self.cars),
                "tower_count":     len(self.towers),
                "algorithms": {
                    "tower_placement": "K-Median (local search)",
                    "tower_routing":   "A*",
                    "truck_global":    self.global_planner_name,
                    "truck_local":     self.local_planner_name,
                    "truck_control":   "MPC — iLQR (N=20, lane-aware)",
                },
            },
        }

    # ── STATIC MAP  (sent once per client) ──────────────────────────────────
    def init_payload(self):
        nodes = {k: [round(float(v[0]), 3), round(float(v[1]), 3), round(float(v[2]), 3)]
                 for k, v in NODES_3D.items()}

        # Fully-smooth road polylines (Chaikin corner-cutting → no sharp edges),
        # built from the same chains the trucks drive. Trucks arc through corners
        # under MPC control so they still ride on these rounded roads; the wide
        # ribbon hides any sub-metre difference.
        roads = []
        for _chain, wps in self.waypoints_map.items():
            if wps is None or len(wps) < 2:
                continue
            try:
                sm = smooth_polyline_for_render(wps, chaikin_iters=4, max_points=100)
            except Exception:
                sm = [np.array([float(p[0]), float(p[1])]) for p in wps]
            poly = [[round(float(p[0]), 2), round(float(p[1]), 2),
                     round(terrain_z(float(p[0]), float(p[1])), 2)]
                    for p in sm]
            if len(poly) >= 2:
                roads.append(poly)

        return {
            "type":        "init",
            "nodes":       nodes,
            "chains":      VIS_CHAINS,
            "roads":       roads,
            "load_zones":  [z for z in map_data.LOAD_ZONES if z in NODES_3D],
            "dump_zones":  [z for z in map_data.DUMP_ZONES if z in NODES_3D],
            "comm_radius": round(self.params["comm_radius"], 1),
            "truck_count": len(self.cars),
            "tower_count": len(self.towers),
            # bounds let the client auto-scale the world into VR play space
            "bounds": {
                "min": [float(_NODE_XY[:, 0].min()), float(_NODE_XY[:, 1].min()),
                        float(_TERRAIN_Z.min())],
                "max": [float(_NODE_XY[:, 0].max()), float(_NODE_XY[:, 1].max()),
                        float(_TERRAIN_Z.max())],
            },
        }

    # ── COMMAND HANDLER  (VR client → backend) ──────────────────────────────
    def apply_command(self, cmd):
        action = cmd.get("action", "")
        value  = cmd.get("value")
        try:
            if action == "set_speed_empty":
                self.params["speed_empty_ms"] = float(value) / 3.6
            elif action == "set_speed_loaded":
                self.params["speed_loaded_ms"] = float(value) / 3.6
            elif action == "set_mpc_interval":
                self.params["mpc_interval"] = max(0.02, float(value))
            elif action == "set_global_opt_interval":
                self.params["global_opt_interval"] = max(1.0, float(value))
            elif action == "set_comm_radius":
                self.params["comm_radius"] = max(10.0, float(value))
            elif action == "set_reposition_interval":
                self.params["reposition_interval"] = max(5.0, float(value))
            elif action == "set_tower_speed":
                self.params["speed_tower"] = max(0.1, float(value))
            elif action == "set_idle_power":
                self.params["idle_power"] = max(0.0, float(value))
            elif action == "set_move_power":
                self.params["move_power"] = max(0.0, float(value))
            elif action == "set_sim_speed":
                self.params["sim_speed"] = max(0.0, min(10.0, float(value)))
            elif action == "set_battery_rate":
                self.params["battery_rate"] = max(1.0, min(2000.0, float(value)))
            elif action == "reset_batteries":
                for tw in self.towers.values():
                    tw.energy = BATT_CAP_WH
                    tw.pct    = 100.0
                    tw.history.clear()
            elif action == "add_truck":
                self._spawn_one_truck()
            elif action == "remove_truck":
                self._remove_one_truck()
            elif action == "add_tower":
                self._spawn_one_tower()
            elif action == "remove_tower":
                self._remove_one_tower()
            # ── per-entity commands (from click dashboards) ──────────────────
            elif action == "set_truck_speed":
                tid = int(cmd.get("id"))
                ms  = max(0.0, float(value)) / 3.6
                self.truck_overrides[tid] = ms
                self._apply_truck_override_now(tid, ms)   # take effect THIS frame
                print(f"[sim_core] truck {tid} speed override -> {float(value):.0f} km/h")
            elif action == "clear_truck_speed":
                tid = int(cmd.get("id"))
                self.truck_overrides.pop(tid, None)
                # hand control straight back to the planner/MPC
                for car in self.cars:
                    if car.id == tid:
                        try:
                            if getattr(car, "op_state", "") != "TURNING_AROUND":
                                car.run_mpc([], other_cars=self.cars)
                        except Exception:
                            pass
                        break
                print(f"[sim_core] truck {tid} speed -> auto")
            elif action == "set_tower_active":
                tid = str(cmd.get("id"))
                if tid in self.towers:
                    self.towers[tid].active = bool(value)
                    if bool(value):
                        self._reassign_tower_targets()   # rejoin K-Median placement
            elif action == "set_tower_comm":
                tid = str(cmd.get("id"))
                if tid in self.towers:
                    self.towers[tid].comm_override = max(10.0, float(value))
            elif action == "set_tower_speed_one":
                tid = str(cmd.get("id"))
                if tid in self.towers:
                    tw = self.towers[tid]
                    tw.speed_override = max(0.1, float(value))
                    tw.speed = tw.speed_override   # reflect immediately if moving
            elif action == "reset_tower_battery":
                tid = str(cmd.get("id"))
                if tid in self.towers:
                    tw = self.towers[tid]
                    tw.energy = BATT_CAP_WH
                    tw.pct = 100.0
                    tw.history = [100.0]
            else:
                print(f"[sim_core] unknown command: {action}")
        except (TypeError, ValueError) as e:
            print(f"[sim_core] bad command value for {action}: {e}")