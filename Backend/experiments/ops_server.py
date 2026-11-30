"""
experiments/ops_server.py
=========================
Deterministic replay server for the ops-center screenshots (Section VIII-D
case study). It runs ONE ClosedLoopRun (same arm / seed / horizon as the batch
experiment, therefore the identical trajectory), fast-forwards it to each
requested simulated time, freezes there, and serves that frame to the ops
client (client/app23_ops.html?ws=<port>&replay=1) over the normal WebSocket
protocol: an `init` payload, a `history` payload (so the battery / speed
charts show the run up to the freeze point), then the frozen `telemetry`
frame repeated at 10 Hz.

UI commands from the client are ignored (the replay must not be perturbed).
The only command honoured is {"action": "__advance"}, which steps the run on
to the next freeze time; capture_ops.py sends it between screenshots.

    python -m experiments.ops_server --arm A2 --seed 4 --freeze 905.3,1180 --port 8766
"""

import os
import sys
import json
import asyncio
import argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import websockets

from experiments.closed_loop import ClosedLoopRun, DT

HIST_LEN, HIST_STRIDE_S = 180, 5      # chart shows the last 15 simulated minutes


class Replay:
    def __init__(self, arm, seed, horizon, freezes):
        self.run = ClosedLoopRun(arm, seed, horizon)
        self.freezes = list(freezes)
        self.frame = None
        self.ready = asyncio.Event()
        self.batt = {tid: [] for tid in self.run.core.towers}
        self.speed = {c.id: [] for c in self.run.core.cars}
        self.avg_speed = []
        self._next_hist = 0.0

    def _advance_to(self, t_target):
        while self.run.t + 1e-9 < t_target:
            self.run.step()
            if self.run.t + 1e-9 >= self._next_hist:
                self._next_hist += HIST_STRIDE_S
                for tid, tw in self.run.core.towers.items():
                    self.batt.setdefault(tid, []).append(round(tw.pct, 2))
                sp = [c.speed_ms * 3.6 for c in self.run.core.cars]
                for c in self.run.core.cars:
                    self.speed.setdefault(c.id, []).append(round(c.speed_ms * 3.6, 2))
                self.avg_speed.append(round(sum(sp) / max(1, len(sp)), 2))
            if int(self.run.t / DT) % int(60 / DT) == 0:
                print(f"[ops_server] {self.run.arm} seed={self.run.seed} t={self.run.t:.0f}/{t_target:.0f}s",
                      flush=True)
        self.frame = self.run.ops_frame()
        self.frame["ops"]["frozen"] = True
        self._verify_against_batch()
        print(f"[ops_server] FROZEN at t={self.run.t:.1f}s  ops={json.dumps(self.frame['ops'])}",
              flush=True)

    def _verify_against_batch(self):
        """The replay must be the logged batch trajectory: compare the tower
        battery levels with that run's 1 Hz series at the nearest second."""
        h = "native" if self.run.horizon is None else self.run.horizon
        p = os.path.join(os.environ.get("RESULTS_DIR", os.path.join(ROOT, "experiments", "runs")),
                         f"{self.run.arm}_h{h}_s{self.run.seed}", "series.json")
        if not os.path.exists(p):
            print("[ops_server] VERIFY skipped (no batch series)", flush=True)
            return
        series = json.load(open(p))
        row = min(series, key=lambda r: abs(r[0] - self.run.t))
        mine = self.run.series[-1] if self.run.series else None
        ok = mine is not None and abs(mine[0] - row[0]) < 1e-6 and all(
            abs(a - b) < 0.02 for a, b in zip(mine[1:], row[1:]))
        print(f"[ops_server] VERIFY {'MATCH' if ok else 'MISMATCH'} t={row[0]} "
              f"batch={row[1:]} replay={mine[1:] if mine else None}", flush=True)

    async def next_freeze(self):
        if not self.freezes:
            return False
        t = self.freezes.pop(0)
        self.ready.clear()
        await asyncio.to_thread(self._advance_to, t)
        self.ready.set()
        return True

    def history_msg(self):
        cols = {tid: list(tw.graph_color) for tid, tw in self.run.core.towers.items()}
        return {"type": "history",
                "towers": {k: v[-HIST_LEN:] for k, v in self.batt.items()},
                "colors": cols,
                "trucks": {str(k): v[-HIST_LEN:] for k, v in self.speed.items()},
                "avg_speed": self.avg_speed[-HIST_LEN:]}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--horizon", default="native")
    ap.add_argument("--freeze", required=True, help="comma-separated simulated times (s)")
    ap.add_argument("--port", type=int, default=8766)
    a = ap.parse_args()
    h = None if a.horizon == "native" else float(a.horizon)
    rp = Replay(a.arm, a.seed, h, [float(x) for x in a.freeze.split(",")])
    clients = set()

    async def handler(ws, *args):
        await rp.ready.wait()
        await ws.send(json.dumps(rp.run.core.init_payload()))
        await ws.send(json.dumps(rp.history_msg()))
        clients.add(ws)
        try:
            async for raw in ws:
                try:
                    cmd = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if cmd.get("action") == "__advance":
                    more = await rp.next_freeze()
                    msg = json.dumps(rp.history_msg())
                    for c in list(clients):
                        try:
                            await c.send(msg)
                        except Exception:
                            pass
                    await ws.send(json.dumps({"type": "advanced", "more": more,
                                              "t": rp.run.t}))
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            clients.discard(ws)

    async def broadcaster():
        while True:
            if rp.ready.is_set() and rp.frame is not None and clients:
                msg = json.dumps({"type": "telemetry", "data": rp.frame})
                for c in list(clients):
                    try:
                        await c.send(msg)
                    except Exception:
                        clients.discard(c)
            await asyncio.sleep(0.1)

    # ping_interval=None: websockets draws random.getrandbits() for every
    # keep-alive ping, which would advance the simulation's global RNG and make
    # the replay drift from the logged batch run.
    async with websockets.serve(handler, "127.0.0.1", a.port, max_size=8 * 1024 * 1024,
                                origins=None, ping_interval=None):
        print(f"[ops_server] listening on ws://127.0.0.1:{a.port}", flush=True)
        asyncio.create_task(broadcaster())
        await rp.next_freeze()
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
