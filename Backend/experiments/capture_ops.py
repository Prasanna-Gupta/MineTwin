"""
experiments/capture_ops.py
==========================
Takes a genuine screenshot of the running ops-center client (WebGL, rendered
by a real Chrome) connected to a live ops_server.py. Uses the Chrome DevTools
Protocol directly over the `websockets` package, so no Selenium/Playwright.

    python -m experiments.capture_ops --ws-port 8766 --tower 1 --out fig5.png
    python -m experiments.capture_ops --ws-port 8766 --advance --tower 1 --out fig5b.png

--advance first asks the ops server to step its run on to the next freeze time.
"""

import os
import sys
import json
import time
import base64
import shutil
import argparse
import tempfile
import subprocess
import urllib.request

from websockets.sync.client import connect

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]


class CDP:
    def __init__(self, ws_url):
        self.ws = connect(ws_url, max_size=None, open_timeout=30)
        self.i = 0

    def call(self, method, **params):
        self.i += 1
        my = self.i
        self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv(timeout=120))
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True,
                      awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(f"JS error: {r['exceptionDetails']}")
        return r.get("result", {}).get("value")


def advance(ws_port):
    with connect(f"ws://127.0.0.1:{ws_port}", max_size=None, open_timeout=60) as ws:
        ws.send(json.dumps({"action": "__advance"}))
        while True:
            m = json.loads(ws.recv(timeout=3600))
            if m.get("type") == "advanced":
                print(f"[capture] server advanced to t={m['t']:.1f}s")
                return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws-port", type=int, required=True)
    ap.add_argument("--http", default="http://127.0.0.1:8090/app23_ops.html")
    ap.add_argument("--tower", default=None, help="open this tower's dashboard")
    ap.add_argument("--view", default="auto",
                    help="'auto' (frame the opened tower) or 'px,py,pz,tx,ty,tz'")
    ap.add_argument("--advance", action="store_true")
    ap.add_argument("--out", required=True)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--debug-port", type=int, default=9333)
    a = ap.parse_args()

    if a.advance:
        advance(a.ws_port)

    chrome = next(p for p in CHROME_CANDIDATES if os.path.exists(p))
    prof = tempfile.mkdtemp(prefix="cdp_")
    proc = subprocess.Popen([
        chrome, "--headless=new", f"--remote-debugging-port={a.debug_port}",
        f"--user-data-dir={prof}", f"--window-size={a.width},{a.height}",
        "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
        "--ignore-gpu-blocklist", "--hide-scrollbars", "--no-first-run",
        "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                tabs = json.load(urllib.request.urlopen(
                    f"http://127.0.0.1:{a.debug_port}/json", timeout=2))
                page = next(t for t in tabs if t.get("type") == "page")
                break
            except Exception:
                time.sleep(0.3)
        cdp = CDP(page["webSocketDebuggerUrl"])
        cdp.call("Emulation.setDeviceMetricsOverride", width=a.width, height=a.height,
                 deviceScaleFactor=a.scale, mobile=False)
        cdp.call("Page.navigate", url=f"{a.http}?ws={a.ws_port}&replay=1")
        t0 = time.time()
        while not cdp.js("!!(window.__ops && window.__ops.ready())"):
            if time.time() - t0 > 120:
                raise RuntimeError("client never became ready (no telemetry?)")
            time.sleep(0.5)
        time.sleep(2.0)
        if a.tower is not None:
            cdp.js(f"window.__ops.openTower('{a.tower}')")
            if a.view == "auto":
                p = cdp.js(f"window.__ops.worldOf('tower','{a.tower}')")
                cdp.js(f"window.__ops.view({p[0]*0.55},{p[1]+2.35},{p[2]*0.55+3.3},"
                       f"{p[0]*0.55},{p[1]-0.15},{p[2]*0.55})")
        if a.view not in ("auto", "default"):
            v = [float(x) for x in a.view.split(",")]
            cdp.js("window.__ops.view(%s)" % ",".join(map(str, v)))
        time.sleep(3.0)                      # let interpolation, panels and charts settle
        shot = cdp.call("Page.captureScreenshot", format="png", captureBeyondViewport=False)
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "wb") as f:
            f.write(base64.b64decode(shot["data"]))
        print(f"[capture] wrote {a.out}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        shutil.rmtree(prof, ignore_errors=True)


if __name__ == "__main__":
    main()
