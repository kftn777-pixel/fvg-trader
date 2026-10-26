"""Checklist step 4 reproduction for the test user: placed test order -> manual removal in MT5 (hint) -> removal via app command (green)."""
import httpx

API = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
TOK = "fjLcixx3HOuU2bug5s23YGWa"


def step4(c):
    st = c.get(f"{API}/api/autotrade/state").json()
    return next(s for s in st["checklist"] if s["key"] == "removed")


def poll(c, ord_=""):
    return c.get(f"{API}/api/ea/poll", params={"token": TOK, "account": "5551", "balance": 1000, "equity": 1000, "ver": 4, "mode": "demo", "algo": 1,
                                               "open_pos": "", "open_ord": ord_}).text


def place(c):
    oid = c.post(f"{API}/api/autotrade/test", json={"symbol": "EURUSD"}).json()["oid"]
    txt = poll(c)
    assert f"ORDER|{oid}" in txt, txt
    c.post(f"{API}/api/ea/report", data={"token": TOK, "oid": oid, "status": "placed", "ticket": "1", "price": 1.05, "lots": 0.01})
    return oid


with httpx.Client(timeout=30) as c:
    c.post(f"{API}/api/auth/login", json={"email": "trader.test1@example.com", "password": "test12345"})
    oid = place(c)
    poll(c, oid)
    print("1 placed:", step4(c))
    poll(c, "")
    print("2 removed by hand in MT5:", step4(c))
    oid = place(c)
    poll(c, oid)
    c.post(f"{API}/api/autotrade/cancel/{oid}")
    txt = poll(c, oid)
    cmd = next(x for x in txt.splitlines() if x.startswith("CMD|"))
    c.post(f"{API}/api/ea/report", data={"token": TOK, "oid": cmd.split("|")[1], "status": "cmd_done", "note": "cancel"})
    poll(c, "")
    print("3 removed via app:", step4(c))
