"""Picks final policy settings from DEV-seed (100-103) results only, by a fixed rule:
 P1: highest mean coverage among placement variants.
 P2: lowest mean outage among risk variants whose mean unplanned depletions
     do not exceed the default's by more than 0.25 (ties -> default)."""
import json, glob, re, collections
import numpy as np
g = collections.defaultdict(list)
for f in glob.glob("dev_runs/*/result.json"):
    g[re.sub(r"_s\d+$", "", f.replace("\\", "/").split("/")[1])].append(json.load(open(f)))
m = lambda n, k: float(np.mean([r[k] for r in g[n]]))
P1 = {"P1_base": "", "P1_eps200": "P1_EPS=200", "P1_road": "P1_FORECASTER=road",
      "P1_road_eps200": "P1_FORECASTER=road P1_EPS=200",
      "P1_road_cap300_eps200": "P1_FORECASTER=road P1_EPS=200 P1_DCAP=300"}
P2 = {"P2_base": "", "P2_p30": "P2_P=0.3", "P2_p50": "P2_P=0.5"}
b1 = max(P1, key=lambda n: (m(n, "coverage_pct"), n == "P1_base"))
base_dep = m("P2_base", "unplanned_depletions")
ok = [n for n in P2 if m(n, "unplanned_depletions") <= base_dep + 0.25]
b2 = min(ok, key=lambda n: (m(n, "outage_truck_s"), n != "P2_base"))
env = (P1[b1] + " " + P2[b2]).split()
open("chosen.env", "w").write("\n".join("export " + e for e in env) + "\n")
json.dump({"P1": b1, "P2": b2, "env": env}, open("chosen.json", "w"))
print("chosen", b1, b2, env)
