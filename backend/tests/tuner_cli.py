# Tuner API helper: login + state/run/stop/apply via public URL (used by test_tuner_api.py and manual polling)
import os, sys, json, time, requests
BASE = os.environ.get('REACT_APP_BACKEND_URL') or open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
BASE = BASE.rstrip('/')


def sess():
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}, timeout=30)
    r.raise_for_status()
    return s


def summary(d):
    out = {k: d.get(k) for k in ("running", "stage", "tested", "secs", "finished", "error", "engine", "started", "mid")}
    if d.get("base"):
        out["base"] = {h: d["base"][h] for h in ("h1", "h2")}
    out["variants"] = [{"id": v["id"], "h1": v["m"]["h1"], "h2": v["m"]["h2"], "changes": [c["k"] for c in v["changes"]], "off": len(v["off"]), "engine": v["engine"]} for v in d.get("variants") or []]
    out["log_n"] = len(d.get("log") or [])
    out["log_tail"] = (d.get("log") or [])[-3:]
    return out


if __name__ == "__main__":
    s = sess()
    cmd = sys.argv[1]
    if cmd == "state":
        print(json.dumps(summary(s.get(f"{BASE}/api/tuner").json()), ensure_ascii=False, indent=1, default=str))
    elif cmd == "run":
        print(s.post(f"{BASE}/api/tuner/run", json={"engine": sys.argv[2] == "1"}).json())
    elif cmd == "stop":
        print(s.post(f"{BASE}/api/tuner/stop").json())
    elif cmd == "poll":
        # poll every N s for M iterations
        n, every = int(sys.argv[2]), int(sys.argv[3])
        for _ in range(n):
            d = s.get(f"{BASE}/api/tuner").json()
            print(time.strftime("%H:%M:%S"), d.get("running"), d.get("tested"), d.get("stage"), flush=True)
            if not d.get("running"):
                break
            time.sleep(every)
