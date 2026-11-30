"""
experiments/make_screenshots.py
===============================
Fig. 5 / Fig. 6 (Section VIII-D provenance case study), as genuine screenshots
of the running ops-center client.

Case selection (deterministic, from the logged batch runs):
  NOTE: the actuating arm is A2_P2 (P2 only), NOT A2. A2 also actuates P1 placement from the
  first placement cycle, so A2 and A1 diverge long before P2's first action (6-219 s into the
  runs here) and an A1 screenshot would not be a counterfactual of the A2 one. A2_P2 and A1
  share a trajectory until P2's first actuation.
  candidates are the FIRST P2 actuation of each A2_P2 (native) run — the only
  moment at which the A2 and the paired A1 run (same seed) are still the same
  world state — on a tower serving >= 1 truck, where in the A1 run that same
  tower really does hit 0 % later (its counterfactual gap is observable).
  Pick the one serving the most trucks; tie-break on the smallest error
  between predicted and realised time-to-empty.

Frames (both arms replayed from the same seed by ops_server.py):
  fig5_A2_intervention.png   A2 at t_fire + LAG_S  (handover under way)
  fig6_A1_counterfactual.png A1 at the same t
  fig5b_A2_at_depletion.png  A2 at t_dep + LAG_S   (supplementary pair: the
  fig6b_A1_at_depletion.png  A1 at the same t       moment the gap is realised)

Requires the client HTTP server:  python -m http.server 8090 --directory client
"""

import os
import sys
import json
import glob
import time
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.environ.get("RESULTS_DIR", os.path.join(ROOT, "experiments", "runs"))
OUT = os.environ.get("FIGURES_DIR", os.path.join(ROOT, "experiments", "figures"))
LAG_S = 8.0
FIRE_LAG_S = 20.0           # handover visibly under way
PY = sys.executable


def pick_case():
    best = None
    for p in glob.glob(os.path.join(RUNS, "A2_P2_hnative_s*", "result.json")):
        a2 = json.load(open(p))
        s = a2["seed"]
        p1 = os.path.join(RUNS, f"A1_hnative_s{s}", "result.json")
        if not os.path.exists(p1):
            continue
        a1 = json.load(open(p1))
        fires = [e for e in a2["events"] if e["type"] == "p2_fire"]
        if not fires:
            continue
        for e in fires:
            # only the run's FIRST actuation: before it, A1 and A2 are the same
            # trajectory, so the two screenshots show the same world state
            if e["t"] != fires[0]["t"] or not e["served"]:
                continue
            deps = [d["t"] for d in a1["events"] if d["type"] == "unplanned_depletion"
                    and d["tower"] == e["tower"] and d["t"] > e["t"]]
            if not deps:
                continue
            lead = deps[0] - e["t"]
            score = (len(e["served"]), -abs(lead - e["tte_mean"]))
            if best is None or score > best[0]:
                best = (score, dict(seed=s, tower=e["tower"], t_fire=e["t"],
                                    t_dep=deps[0], lead_s=lead, fire=e))
    return best[1] if best else None


def main():
    os.makedirs(OUT, exist_ok=True)
    case = pick_case()
    if case is None:
        sys.exit("no qualifying case found")
    print("case:", json.dumps(case))
    json.dump(case, open(os.path.join(OUT, "case_study.json"), "w"), indent=1)
    t5 = round(case["t_fire"] + FIRE_LAG_S, 1)
    tb = round(case["t_dep"] + LAG_S, 1)
    env = dict(os.environ, PYTHONHASHSEED="0", PYTHONIOENCODING="utf-8")
    servers, logs = {}, {}
    for arm, port in (("A2_P2", 8766), ("A1", 8767)):
        logs[arm] = os.path.join(OUT, f"ops_server_{arm}.log")
        servers[arm] = (subprocess.Popen(
            [PY, "-m", "experiments.ops_server", "--arm", arm, "--seed", str(case["seed"]),
             "--freeze", f"{t5},{tb}", "--port", str(port)],
            cwd=ROOT, env=env, stdout=open(logs[arm], "w"), stderr=subprocess.STDOUT), port)
    try:
        def wait_frozen(arm, n):
            while open(logs[arm]).read().count("VERIFY") < n:
                if servers[arm][0].poll() is not None:
                    sys.exit(f"ops_server {arm} died; see {logs[arm]}")
                time.sleep(3)
            if "MISMATCH" in open(logs[arm]).read():
                sys.exit(f"replay of {arm} diverged from the batch run; see {logs[arm]}")
        shots = [("A2_P2", "fig5_A2_intervention.png", False),
                 ("A1", "fig6_A1_counterfactual.png", False),
                 ("A2_P2", "fig5b_A2_at_depletion.png", True),
                 ("A1", "fig6b_A1_at_depletion.png", True)]
        from experiments.capture_ops import advance
        for arm, name, adv in shots:
            if adv:
                advance(servers[arm][1])
            wait_frozen(arm, 2 if adv else 1)       # verified against the batch run
            subprocess.check_call(
                [PY, "-m", "experiments.capture_ops", "--ws-port", str(servers[arm][1]),
                 "--tower", case["tower"], "--out", os.path.join(OUT, name)], cwd=ROOT)
    finally:
        for proc, _ in servers.values():
            proc.terminate()


if __name__ == "__main__":
    main()
