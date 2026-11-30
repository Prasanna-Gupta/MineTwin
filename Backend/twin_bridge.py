"""
twin_bridge.py — operator-interaction layer for the Unreal client
==================================================================
Sits BETWEEN spatial_server.py and SimulationCore. It does not change the truck,
tower, routing or placement algorithms; it only adds:

  * a "terrain" message (heightfield sampled from the sim's own terrain function)
  * new operator commands (all prefixed "twin_", envelope {action, value, id}):
        twin_pause         value: bool                 freeze/unfreeze the whole world
        twin_set_param     id: PARAMS key, value: num  e.g. id="sim_speed", value=2
        twin_truck_hold    id: truck id, value: bool   stop / resume one truck
        twin_truck_goto    id: truck id, value: node   send a truck to a load/dump zone
        twin_tower_active  id: tower id, value: bool   take a tower out of / back into service
        twin_tower_goto    id: tower id, value: node   send a tower to a road node
  * an "ack" reply for every twin_ command, so the operator sees it was applied
  * extra telemetry fields: trucks[i]["held"], frame["twin"] = {paused, sim_speed}

Anything that is NOT a twin_ command still goes to WORLD.apply_command() unchanged,
so the existing web/React clients keep working.

>>> The ADAPTER functions at the bottom are the only code that touches
>>> SimulationCore. They reuse the sim's own mechanisms wherever one exists:
>>>   hold        -> the existing per-truck speed override (set_truck_speed 0)
>>>   tower on/off-> the existing set_tower_active command (K-Median re-plans)
>>>   truck goto  -> the existing local planner + waypoint stitching
>>>   tower goto  -> the tower's own SimPy navigation (target_node), pinned
"""
import time

import numpy as np

import sim_core
from utils import Path

PAUSED = False
HELD = set()          # truck ids frozen by the operator
HELD_PREV = {}        # truck id -> speed override (m/s) that was active before the hold
TRUCK_GOTO = {}       # truck id -> {"load": zone, "dump": zone} for its next matching leg
TOWER_PIN = {}        # tower id -> node the operator sent it to (K-Median can't move it)
_PATCHED = False

TWIN_ACTIONS = {
    "twin_pause", "twin_set_param",
    "twin_truck_hold", "twin_truck_goto",
    "twin_tower_active", "twin_tower_goto",
}


# ─────────────────────────────────────────────────────────────────────────────
#  Hooks called from spatial_server.py
# ─────────────────────────────────────────────────────────────────────────────
def is_twin_command(cmd):
    return isinstance(cmd, dict) and cmd.get("action") in TWIN_ACTIONS


def step(world, wall_dt):
    """Replaces WORLD.step(wall_dt) in the simulation loop."""
    _install_patches(world)
    if PAUSED:
        return
    world.step(wall_dt)
    # K-Median (tower "0") reassigns every active tower each cycle; put operator-
    # pinned towers back on the node they were sent to.
    for tid, node in list(TOWER_PIN.items()):
        tw = world.towers.get(tid)
        if tw is None:
            TOWER_PIN.pop(tid, None)
        elif tw.target_node != node:
            tw.target_node = node


def annotate(world, frame):
    """Adds the operator-visible state to a snapshot() frame before it is broadcast."""
    targets = {c.id: getattr(c, "target_node_name", None) for c in getattr(world, "cars", [])}
    for t in frame.get("trucks", []):
        t["held"] = t.get("id") in HELD
        t["target"] = targets.get(t.get("id"))          # zone the truck is driving to
    frame["twin"] = {"paused": PAUSED, "sim_speed": _params(world).get("sim_speed", 1.0)}
    return frame


def terrain_message(world, init, n=96):
    """Samples the simulation's own terrain height function on an n x n grid."""
    tz = getattr(sim_core, "terrain_z", None) or getattr(world, "terrain_z", None)
    if tz is None:
        print("[TWIN] no terrain_z() found - Unreal will use flat ground")
        return None
    data = init.get("data", init)
    b = data.get("bounds")
    if not b:
        return None
    x0, y0 = float(b["min"][0]), float(b["min"][1])
    x1, y1 = float(b["max"][0]), float(b["max"][1])
    pad = 0.05 * max(x1 - x0, y1 - y0)
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    dx, dy = (x1 - x0) / (n - 1), (y1 - y0) / (n - 1)
    try:
        h = [round(float(tz(x0 + i * dx, y0 + j * dy)), 2) for j in range(n) for i in range(n)]
    except Exception as e:      # TODO: adjust the call if terrain_z has a different signature
        print(f"[TWIN] terrain sampling failed ({type(e).__name__}: {e}) - flat ground")
        return None
    return {"type": "terrain", "data": {"nx": n, "ny": n, "x0": x0, "y0": y0, "dx": dx, "dy": dy, "h": h}}


def handle(world, cmd):
    """Executes one twin_ command and returns the ack message to send back."""
    global PAUSED
    a, v, i = cmd.get("action"), cmd.get("value"), cmd.get("id")
    ok, msg = True, ""
    try:
        if a == "twin_pause":
            PAUSED = _as_bool(v)
            msg = "paused" if PAUSED else "running"
        elif a == "twin_set_param":
            params = _params(world)
            key = str(i)
            if key not in params:
                raise KeyError(f"unknown param '{key}' (known: {', '.join(sorted(params))})")
            if key == "sim_speed":                       # same clamp as the sim's own command
                world.apply_command({"action": "set_sim_speed", "value": float(v)})
            else:
                params[key] = float(v)
            msg = f"{key} = {params[key]}"
        elif a == "twin_truck_hold":
            tid = int(float(i))
            if _as_bool(v):
                msg = adapter_truck_hold(world, tid)
            else:
                msg = adapter_truck_resume(world, tid)
        elif a == "twin_truck_goto":
            msg = adapter_truck_goto(world, int(float(i)), str(v))
        elif a == "twin_tower_active":
            msg = adapter_tower_set_active(world, str(i), _as_bool(v))
        elif a == "twin_tower_goto":
            msg = adapter_tower_goto(world, str(i), str(v))
    except NotImplementedError as e:
        ok, msg = False, f"not wired yet: {e}"
    except Exception as e:
        ok, msg = False, f"{type(e).__name__}: {e}"
    print(f"[CMD] {a} id={i} value={v} -> {'OK' if ok else 'FAILED'} {msg}")
    return {"type": "ack", "data": {"ok": ok, "action": a, "id": i, "value": v, "msg": msg, "t": time.time()}}


# ─────────────────────────────────────────────────────────────────────────────
#  Helpers
# ─────────────────────────────────────────────────────────────────────────────
def _params(world):
    p = getattr(world, "params", None)
    return p if isinstance(p, dict) else sim_core.PARAMS


def _as_bool(v):
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on")
    return bool(v)


# ─────────────────────────────────────────────────────────────────────────────
#  ADAPTERS — the only code that reaches into SimulationCore internals.
# ─────────────────────────────────────────────────────────────────────────────
def _car(world, truck_id):
    for c in world.cars:
        if c.id == truck_id:
            return c
    raise KeyError(f"no truck {truck_id}")


def adapter_truck_hold(world, truck_id):
    """Stop one truck using the sim's own per-truck speed override (0 km/h).
    The MPC keeps steering, the stall watchdog stays quiet (desired speed 0),
    and a truck already crawling into a load/dump zone still finishes there."""
    _car(world, truck_id)
    if truck_id not in HELD:
        HELD_PREV[truck_id] = world.truck_overrides.get(truck_id)
    world.apply_command({"action": "set_truck_speed", "id": truck_id, "value": 0})
    HELD.add(truck_id)
    return f"truck {truck_id} held"


def adapter_truck_resume(world, truck_id):
    """Undo a hold: restore the operator's earlier speed override, or hand the
    speed back to the planner/MPC if there was none."""
    _car(world, truck_id)
    HELD.discard(truck_id)
    prev = HELD_PREV.pop(truck_id, None)
    if prev is not None:
        world.apply_command({"action": "set_truck_speed", "id": truck_id, "value": prev * 3.6})
    else:
        world.apply_command({"action": "clear_truck_speed", "id": truck_id})
    return f"truck {truck_id} resumed"


def adapter_truck_goto(world, truck_id, node_id):
    """Send a truck to a specific load or dump zone.
    * If the truck is already on a leg of that kind (empty -> load zone, loaded ->
      dump zone) and the new A* route shares the road it is on, it is rerouted NOW.
    * Otherwise the order is kept and used for its next leg of that kind, in place
      of the balanced assignment."""
    car = _car(world, truck_id)
    md = sim_core.map_data
    if node_id in md.LOAD_ZONES:
        kind = "load"
    elif node_id in md.DUMP_ZONES:
        kind = "dump"
    else:
        raise ValueError(f"{node_id} is not a load or dump zone")
    if HELD and truck_id in HELD:
        adapter_truck_resume(world, truck_id)        # a goto implies "drive"
    if _try_reroute_now(world, car, node_id, kind):
        TRUCK_GOTO.get(truck_id, {}).pop(kind, None)
        return f"truck {truck_id} rerouted to {kind} zone {node_id}"
    TRUCK_GOTO.setdefault(truck_id, {})[kind] = node_id
    return (f"truck {truck_id} will take {kind} zone {node_id} on its next {kind} trip "
            f"(now {car.op_state.lower()} -> {car.target_node_name})")


def _try_reroute_now(world, car, node_id, kind):
    leg = {"load": "GOING_TO_ENDPOINT", "dump": "RETURNING_TO_START"}[kind]
    if car.op_state != leg or not car.path:
        return False
    if node_id == car.target_node_name:
        return True
    route = world.local_planner.compute_route(
        world.dispatcher.get_graph(), car.current_node_name, node_id, cache=world.route_cache)
    if not route:
        return False
    wp = sim_core.get_path_from_nodes(route, world.waypoints_map)
    if not wp or len(wp) < 2:
        return False
    new_path = Path(wp)
    pos = np.array([float(car.x_m), float(car.y_m)])
    s = new_path.project(pos, car.s_path_m)
    off = float(np.linalg.norm(new_path.point_at(s) - pos))
    if off > 12.0 or s >= new_path.length - sim_core.CAPTURE_RADIUS_M:
        return False                   # truck is not on the new route (yet)
    old = car.target_node_name
    try:
        world.dispatcher.release_reservation(old)
        if node_id in world.dispatcher.site_states:
            world.dispatcher.site_states[node_id]["en_route"] += 1
    except Exception:
        pass
    car.path = new_path
    car.s_path_m = s
    car.target_node_name = node_id
    try:
        car.run_mpc([], other_cars=world.cars)
    except Exception:
        pass
    return True


def _install_patches(world):
    """Wrap SimulationCore._assign_balanced on this instance so a pending operator
    order wins when the truck picks its next zone. Nothing else changes."""
    global _PATCHED
    if _PATCHED:
        return
    original = world._assign_balanced

    def assign_with_operator_orders(car):
        loaded = car.current_mass_kg > sim_core.MASS_KG + 100
        node = TRUCK_GOTO.get(car.id, {}).pop("dump" if loaded else "load", None)
        if node is not None:
            try:
                if node in world.dispatcher.site_states:
                    world.dispatcher.site_states[node]["en_route"] += 1
            except Exception:
                pass
            print(f"[TWIN] truck {car.id} -> {node} (operator order)")
            return node
        return original(car)

    world._assign_balanced = assign_with_operator_orders
    _PATCHED = True


def adapter_tower_set_active(world, tower_id, active):
    """Take a tower out of service (or back in) through the sim's own command;
    K-Median re-plans the remaining towers."""
    if tower_id not in world.towers:
        raise KeyError(f"no tower {tower_id}")
    TOWER_PIN.pop(tower_id, None)            # back under automatic placement
    world.apply_command({"action": "set_tower_active", "id": tower_id, "value": bool(active)})
    return f"tower {tower_id} {'ON' if active else 'OFF'}"


def adapter_tower_goto(world, tower_id, node_id):
    """Send a tower to a road node using its own SimPy navigation (A* along the
    haul roads). The tower stays pinned there until it is switched off/on again
    or sent to "auto"."""
    tw = world.towers.get(tower_id)
    if tw is None:
        raise KeyError(f"no tower {tower_id}")
    if node_id.lower() == "auto":
        TOWER_PIN.pop(tower_id, None)
        world._reassign_tower_targets()
        return f"tower {tower_id} back on automatic placement"
    if node_id not in sim_core.NODES_3D:
        raise ValueError(f"{node_id} is not a road node")
    if not tw.active:
        raise ValueError(f"tower {tower_id} is OFF - switch it on first")
    TOWER_PIN[tower_id] = node_id
    tw.target_node = node_id
    wait = sim_core.PARAMS["reposition_interval"] / max(0.1, sim_core.PARAMS["sim_speed"])
    return (f"tower {tower_id} -> {node_id} (pinned; it leaves at its next move check, "
            f"within ~{wait:.0f} s)")
