"""
spatial_server.py  (real-physics edition)  +  Unreal twin bridge
=================================================================
This is your friend's spatial_server.py with FOUR small additions, each marked
"# TWIN:". Nothing else changed. The simulation algorithms live in sim_core.py
and are untouched; operator commands for the Unreal client are handled in
twin_bridge.py.

  1. the sim loop calls twin_bridge.step()       (adds pause + truck hold)
  2. each frame passes through twin_bridge.annotate()  (adds "held", "twin")
  3. after "init", a "terrain" message is sent    (heightfield for Unreal)
  4. "twin_*" commands go to twin_bridge.handle() and get an "ack" reply;
     every other command still goes to WORLD.apply_command() as before.

Reminder: keep max_points=100 in sim_core.init_payload() (smooth_polyline_for_render)
or the init message is too big for Unreal (close code 1009).

Run:
    python spatial_server.py
"""
import asyncio
import json
import time
import contextlib
import websockets
# IMPORTANT: sim_core sets SDL_VIDEODRIVER=dummy on import so pygame (pulled in
# transitively by car.py) loads on a headless box.
from sim_core import SimulationCore
import twin_bridge                                   # TWIN:
HOST            = "0.0.0.0"          # bind all interfaces so a Quest on the LAN can reach it
PORT            = 8765
SIM_HZ          = 60                 # physics / control tick
BROADCAST_HZ    = 30                 # telemetry frames pushed to clients
BROADCAST_EVERY = SIM_HZ // BROADCAST_HZ
CLIENTS: set = set()                 # connected websockets
WORLD: SimulationCore = None         # the single shared simulation
# ─────────────────────────────────────────────────────────────────────────────
#  SIMULATION + BROADCAST LOOP  (one background task for the whole server)
# ─────────────────────────────────────────────────────────────────────────────
async def simulation_loop():
    global WORLD
    WORLD = SimulationCore(truck_count=5, tower_count=3)
    target_dt = 1.0 / SIM_HZ
    tick = 0
    last = time.monotonic()
    print(f"[NET] Simulation loop running at {SIM_HZ} Hz, broadcasting at {BROADCAST_HZ} Hz")
    while True:
        now = time.monotonic()
        wall_dt = min(0.25, now - last)     # clamp huge dt after a stall/breakpoint
        last = now
        try:
            # Advance the shared world by real elapsed time (scaled by sim_speed)
            twin_bridge.step(WORLD, wall_dt)                                   # TWIN: was WORLD.step(wall_dt)
            # Broadcast a snapshot every BROADCAST_EVERY ticks
            if tick % BROADCAST_EVERY == 0 and CLIENTS:
                frame = twin_bridge.annotate(WORLD, WORLD.snapshot())          # TWIN: was WORLD.snapshot()
                msg = json.dumps({"type": "telemetry", "data": frame})
                dead = []
                await asyncio.gather(*[
                    _safe_send(ws, msg, dead) for ws in list(CLIENTS)
                ])
                for ws in dead:
                    CLIENTS.discard(ws)
        except Exception as e:
            # The loop must NEVER die — that is what caused the freeze + reconnect.
            print(f"[NET] loop error (continuing): {type(e).__name__}: {e}")
        tick += 1
        elapsed = time.monotonic() - now
        await asyncio.sleep(max(0.0, target_dt - elapsed))
async def _safe_send(ws, msg, dead):
    try:
        await ws.send(msg)
    except Exception:
        dead.append(ws)
# ─────────────────────────────────────────────────────────────────────────────
#  PER-CLIENT HANDLER  — sends init, registers for broadcast, listens for commands
# ─────────────────────────────────────────────────────────────────────────────
async def handle_client(websocket, *args):
    ip = "unknown"
    with contextlib.suppress(Exception):
        ip = websocket.remote_address[0]
    print(f"[NET] client connected: {ip}")
    # Wait until the world exists (simulation_loop builds it on startup)
    while WORLD is None:
        await asyncio.sleep(0.05)
    # 1) static map first
    try:
        init = WORLD.init_payload()                                            # TWIN: keep a reference
        init_msg = json.dumps(init)
        await websocket.send(init_msg)
        print(f"[NET] init sent to {ip}: {len(init_msg)} bytes")
        terrain = twin_bridge.terrain_message(WORLD, init)                     # TWIN: heightfield
        if terrain:
            terrain_msg = json.dumps(terrain)
            await websocket.send(terrain_msg)
            print(f"[NET] terrain sent to {ip}: {len(terrain_msg)} bytes")
    except Exception as e:
        print(f"[ERR] init send to {ip} failed: {e}")
        return
    # 2) register for telemetry broadcast
    CLIENTS.add(websocket)
    # 3) receive UI commands until the client leaves
    try:
        async for raw in websocket:
            try:
                cmd = json.loads(raw)
                if twin_bridge.is_twin_command(cmd):                           # TWIN: operator commands
                    ack = twin_bridge.handle(WORLD, cmd)
                    await websocket.send(json.dumps(ack))
                else:
                    WORLD.apply_command(cmd)
            except json.JSONDecodeError:
                print(f"[ERR] bad JSON from {ip}")
            except Exception as e:
                print(f"[ERR] command from {ip}: {e}")
    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        CLIENTS.discard(websocket)
        print(f"[NET] client disconnected: {ip}")
# ─────────────────────────────────────────────────────────────────────────────
#  ENTRY POINT  (websockets 10/11/12+)
# ─────────────────────────────────────────────────────────────────────────────
async def main():
    import websockets as _ws
    try:
        ws_major = int(_ws.__version__.split(".")[0])
    except ValueError:
        ws_major = 0
    serve_kwargs = dict(max_size=4 * 1024 * 1024, ping_interval=20, ping_timeout=60)
    if ws_major >= 10:
        serve_kwargs["origins"] = None        # allow file:// and localhost origins
    # Kick off the shared simulation loop
    sim_task = asyncio.create_task(simulation_loop())
    async with _ws.serve(handle_client, HOST, PORT, **serve_kwargs):
        print("\n" + "=" * 56)
        print("   COAL-MINE METAVERSE  —  SPATIAL SERVER (real physics)")
        print(f"   WebSocket : ws://{HOST}:{PORT}")
        print(f"   Sim/Net   : {SIM_HZ} Hz / {BROADCAST_HZ} Hz")
        print("   Unreal    : twin_bridge enabled (terrain + operator commands)")
        print("=" * 56 + "\n")
        try:
            await sim_task
        except asyncio.CancelledError:
            pass
if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n[NET] server stopped by user.")
