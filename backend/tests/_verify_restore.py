import json, os, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
s = requests.Session()
s.post(f"{B}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"})
bk = json.load(open("/app/memory/blocked_backup_heatmap.json"))
st = s.get(f"{B}/api/prune/state").json()
print("blocked equal:", sorted(st["blocked"]) == sorted(bk["blocked"]), len(st["blocked"]))
print("keys:", list(st.keys()))
for k in ("pruned", "pruned_blocked", "mine"):
    if k in st: print(k, sorted(st[k]) == sorted(bk["pruned"]), len(st[k]))
print(json.dumps(st.get("log", [])[:3], ensure_ascii=False)[:600])
