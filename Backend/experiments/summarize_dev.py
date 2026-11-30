import json, glob, sys, re, collections
import numpy as np
keys = ("coverage_pct", "unplanned_depletions", "planned_swaps", "max_gap_s", "outage_truck_s", "tower_travel_km")
g = collections.defaultdict(list)
for f in sorted(glob.glob("dev_runs/*/result.json")):
    n = re.sub(r"_s\d+$", "", f.replace("\\","/").split("/")[1]); g[n].append(json.load(open(f)))
print(f"{'config':26s} n  " + "  ".join(f"{k[:9]:>9s}" for k in keys))
for n, R in sorted(g.items()):
    print(f"{n:26s} {len(R)}  " + "  ".join(f"{np.mean([r[k] for r in R]):9.2f}" for k in keys))
