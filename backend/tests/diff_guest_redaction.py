# Manual helper: list fields blanked for guest vs admin (over-redaction check)
import requests
from test_guest_mode import API, ADMIN

a = requests.Session()
a.post(f"{API}/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]})
g = requests.Session()


def diff(x, y, p=""):
    if isinstance(x, dict) and isinstance(y, dict):
        for k in x:
            if k in y:
                diff(x[k], y[k], f"{p}.{k}")
    elif isinstance(x, list) and isinstance(y, list):
        for i, (xi, yi) in enumerate(zip(x[:3], y[:3])):
            diff(xi, yi, f"{p}[{i}]")
    elif x != y and y == "":
        print(f"  {p}: admin={str(x)[:40]!r} -> guest=''")


for ep in ["/settings", "/autotrade/state", "/sync/status", "/overview", "/engine/status", "/autotrade/daily", "/stats", "/trades?limit=3",
           "/breakouts/config", "/self/status", "/vision/state", "/instruments"]:
    ra, rg = a.get(f"{API}{ep}", timeout=60), g.get(f"{API}{ep}", timeout=60)
    print(ep, ra.status_code, rg.status_code)
    try:
        diff(ra.json(), rg.json())
    except Exception as e:  # noqa: BLE001
        print("  err", e)
