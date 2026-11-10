# Dump of /api/pairrank + open/pending ranks for manual inspection
import os
import json
import requests

B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
s = requests.Session()
s.post(f"{B}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"})
pr = s.get(f"{B}/api/pairrank", timeout=180).json()
print("advisor_model", pr.get("advisor_model"), "pairs", len(pr["pairs"]), "combos", len(pr["combos"]), pr.get("model_job"))
for p in pr["pairs"][:60]:
    print({k: p.get(k) for k in ("symbol", "place", "of", "stars", "score", "n", "total_r", "avg_r", "total_usd", "avg_usd", "wr", "stab_place", "pos_months", "acc_tp", "acc_n", "rev_pct", "rev_n", "loss_pct")})
print("--- combos (first 15)")
for c in pr["combos"][:15]:
    print({k: c.get(k) for k in ("symbol", "strategy", "place", "of", "stars", "n", "total_r", "total_usd")})
for ep in ("open", "pending"):
    d = s.get(f"{B}/api/positions/{ep}", timeout=180).json()
    print("===", ep, d["n"])
    for r in d["rows"]:
        print(r["symbol"], r["strategy"], r["kind"], "size:", r.get("size"), "odds keys:", list((r.get("odds") or {}).keys()))
        print(json.dumps(r["rank"], ensure_ascii=False, indent=1))
