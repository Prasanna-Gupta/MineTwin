"""
twin_test_client.py — checks the server WITHOUT Unreal (run it while spatial_server.py is running).

    python twin_test_client.py                  # summary of init / terrain / telemetry
    python twin_test_client.py pause            # sends twin_pause true, prints the ack
    python twin_test_client.py speed 2          # sim_speed = 2
    python twin_test_client.py hold 1           # hold truck 1
    python twin_test_client.py goto 1 load_zone_3   # send truck 1 to a load or dump zone
    python twin_test_client.py tower 1 off      # take tower 1 out of service (ids are 0,1,2...)
"""
import asyncio
import json
import sys

import websockets

URL = "ws://127.0.0.1:8765"


def build_command(argv):
    if not argv:
        return None
    c = argv[0]
    if c == "pause":  return {"action": "twin_pause", "id": "", "value": True}
    if c == "resume": return {"action": "twin_pause", "id": "", "value": False}
    if c == "speed":  return {"action": "twin_set_param", "id": "sim_speed", "value": float(argv[1])}
    if c == "hold":   return {"action": "twin_truck_hold", "id": argv[1], "value": True}
    if c == "unhold": return {"action": "twin_truck_hold", "id": argv[1], "value": False}
    if c == "goto":   return {"action": "twin_truck_goto", "id": argv[1], "value": argv[2]}
    if c == "tower":  return {"action": "twin_tower_active", "id": argv[1], "value": argv[2] == "on"}
    raise SystemExit(__doc__)


async def main():
    cmd = build_command(sys.argv[1:])
    async with websockets.connect(URL, max_size=16 * 1024 * 1024) as ws:
        got_telemetry = 0
        sent = False
        while True:
            raw = await ws.recv()
            msg = json.loads(raw)
            t = msg.get("type")
            data = msg.get("data", msg)
            if t == "init" or "nodes" in data:
                print(f"INIT     {len(raw):>8} bytes  nodes={len(data.get('nodes', {}))} roads={len(data.get('roads', []))}"
                      f" load={data.get('load_zones')} dump={data.get('dump_zones')} bounds={data.get('bounds')}")
            elif t == "terrain":
                h = data["h"]
                print(f"TERRAIN  {len(raw):>8} bytes  {data['nx']}x{data['ny']}  height {min(h):.1f}..{max(h):.1f} m")
            elif t == "ack":
                print(f"ACK      {data}")
                return
            elif t == "telemetry":
                got_telemetry += 1
                if got_telemetry == 1:
                    tr = data["trucks"][0] if data.get("trucks") else {}
                    to = data["towers"][0] if data.get("towers") else {}
                    print(f"TELEMETRY {len(raw):>7} bytes  trucks={len(data.get('trucks', []))} towers={len(data.get('towers', []))}")
                    print("  truck[0] =", json.dumps(tr)[:400])
                    print("  tower[0] =", json.dumps(to)[:400])
                    print("  twin     =", data.get("twin"))
                if cmd and not sent and got_telemetry >= 3:
                    await ws.send(json.dumps(cmd))
                    print("SENT    ", cmd)
                    sent = True
                if not cmd and got_telemetry >= 30:
                    print("OK: 30 telemetry frames received")
                    return


if __name__ == "__main__":
    asyncio.run(main())
