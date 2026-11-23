# Iteration 64 probe: snapshot state (testnet config, strategies, runs, self toggles)
import json
import os
import sys

import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
s = requests.Session()
assert s.post(f"{BASE}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}).status_code == 200
tn = s.get(f"{BASE}/api/testnet").json()
print("TESTNET CONFIG", json.dumps(tn["config"], ensure_ascii=False))
print("TN STATE", json.dumps(tn.get("state"), ensure_ascii=False)[:400])
print("orders", len(tn["orders"]))
for st in s.get(f"{BASE}/api/tester/strategies").json():
    print("STRAT", st["id"], st["name"], st.get("status"), bool(st.get("spec")))
    for r in s.get(f"{BASE}/api/tester/runs", params={"strategy_id": st["id"]}).json():
        print("   RUN", r["id"], r["status"], r.get("symbols"), r.get("years"), r.get("in_history"), r.get("history_n"))
t = s.get(f"{BASE}/api/self/toggles").json()
print("TOGGLES", json.dumps({k: t[k] for k in ("skip", "target", "all_on")}, ensure_ascii=False))
for i in t["recs"]:
    print("  REC", i["key"], i["on"], i["applicable"], i["changes"])
if len(sys.argv) > 1:
    print("CHECK", s.post(f"{BASE}/api/testnet/check").json())
