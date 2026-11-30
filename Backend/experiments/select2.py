"""Round-2 selection, DEV seeds only (100-107 where available).
Pick the config with the highest mean coverage among those whose mean unplanned
depletions <= C0's + 0.25; ties -> C0. Seeds are compared on the common set."""
import json, glob, re, collections
import numpy as np
g = collections.defaultdict(dict)
for f in glob.glob("dev_runs/*/result.json"):
    n = f.replace("\\", "/").split("/")[1]; m = re.match(r"(.*)_s(\d+)$", n)
    g[m.group(1)][int(m.group(2))] = json.load(open(f))
E_ = {"C0": "", "C1_w200": "P2_WINDOW=200", "C2_w200_p70": "P2_WINDOW=200 P2_P=0.7",
      "C3_w150": "P2_WINDOW=150"}
mean = lambda n, k, ss: float(np.mean([g[n][s][k] for s in ss]))
common = sorted(set.intersection(*[set(g[n]) for n in ("C0", "C1_w200", "C2_w200_p70")]))
ok = [n for n in E_ if n in g and mean(n, "unplanned_depletions", sorted(g[n])) <=
      mean("C0", "unplanned_depletions", sorted(g["C0"])) + 0.25]
ok = [n for n in ok if set(g[n]) >= set(common)]
best = max(ok, key=lambda n: (mean(n, "coverage_pct", common), n == "C0"))
base = "P1_FORECASTER=road P1_EPS=200 P1_DCAP=300 P2_P=0.5"
env = (base + " " + E_[best]).split()
# a later duplicate key overrides an earlier one in `env`, so dedupe keeping the last
d = {}
for e in env: d[e.split("=")[0]] = e
env = list(d.values())
open("chosen2.env", "w").write("\n".join("export " + e for e in env) + "\n")
json.dump({"round2": best, "env": env, "common_seeds": common}, open("chosen2.json", "w"))
for n in g:
    if n in E_ or n == "A0_new":
        ss = sorted(g[n]); print(n, len(ss), {k: round(mean(n, k, ss), 2) for k in ("coverage_pct", "unplanned_depletions", "planned_swaps", "outage_truck_s")})
print("chosen", best, env)
