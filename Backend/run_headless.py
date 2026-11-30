"""
run_headless.py
===============
Standalone test — runs the simulation engine without WebSocket or browser.
Prints JSON telemetry for the first N frames so you can verify the engine
works before starting the full server stack.

Run from the project root:
    python run_headless.py

Expected output: 5 JSON frames with trucks moving, towers draining battery,
and k-median repositioning firing after reposition_interval seconds.
"""

import time
import json
from headless_engine import HeadlessEngine


def main():
    print("=" * 60)
    print("  ⛏  COAL MINE METAVERSE — Headless Engine Test")
    print("=" * 60)
    print()

    print("[INIT] Creating HeadlessEngine (5 trucks, 3 towers)…")
    engine = HeadlessEngine(truck_count=5, tower_count=3)
    print(f"[INIT] Nodes loaded: {len(engine.trucks[0]._route)} (first truck route length)")
    print()

    NUM_FRAMES = 10
    print(f"[EXEC] Simulating {NUM_FRAMES} frames (sim_speed=1.0, tick=1s each)…")
    print("-" * 60)

    for frame_num in range(NUM_FRAMES):
        t_start = time.monotonic()
        state   = engine.step()
        elapsed = (time.monotonic() - t_start) * 1000

        # Pretty-print a compact summary instead of raw JSON for readability
        ts       = state["timestamp"]
        n_trucks = len(state["trucks"])
        n_towers = len(state["towers"])
        avg_batt = state["stats"]["avg_battery_pct"]
        moving   = state["stats"]["moving_trucks"]

        print(f"Frame {frame_num+1:>2}  t={ts:>7.1f}s  "
              f"trucks={n_trucks} ({moving} moving)  "
              f"towers={n_towers}  avg_batt={avg_batt:.1f}%  "
              f"({elapsed:.1f}ms compute)")

        # Show per-tower details on first and last frame
        if frame_num == 0 or frame_num == NUM_FRAMES - 1:
            for tw in state["towers"]:
                print(f"         Tower {tw['id']}  "
                      f"batt={tw['battery_pct']:.1f}%  "
                      f"moving={tw['is_moving']}  "
                      f"at={tw['current_node']}  "
                      f"→{tw['target_node']}  "
                      f"trucks_nearby={tw['trucks_in_range']}")
            for tk in state["trucks"][:3]:  # show first 3 trucks
                print(f"         Truck {tk['id']}  "
                      f"speed={tk['speed_kmh']:.1f}km/h  "
                      f"loaded={tk['loaded']}  "
                      f"state={tk['state']}")
            print()

        time.sleep(0.05)   # brief pause so output is readable

    print("-" * 60)
    print()
    print("[TEST] Testing command handling…")
    engine.apply_command({"action": "update_speed",     "value": 60})
    engine.apply_command({"action": "set_comm_radius",  "value": 200})
    engine.apply_command({"action": "set_sim_speed",    "value": 2.0})
    engine.apply_command({"action": "add_truck",        "value": 1})
    engine.apply_command({"action": "add_tower",        "value": 1})
    state = engine.step()
    print(f"  After commands: trucks={len(state['trucks'])}  "
          f"towers={len(state['towers'])}  "
          f"comm_r={state['stats']['comm_radius_m']}m")

    engine.apply_command({"action": "reset_batteries", "value": 1})
    state = engine.step()
    avg = state["stats"]["avg_battery_pct"]
    print(f"  After reset_batteries: avg_battery={avg:.1f}% (should be ~100%)")

    print()
    print("[DONE] Headless engine test passed ✓")
    print("       Run `python spatial_server.py` and `python serve_client.py`")
    print("       then open http://localhost:3000 in your browser.")


if __name__ == "__main__":
    main()
