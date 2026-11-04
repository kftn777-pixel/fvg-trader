# Iteration 48: take-profit grid (сетка закрытия) — API, atsim determinism, stats overrides, grid math, EA source, EA partial report
import os
import time
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}


def _env(key):
    for line in open("/app/backend/.env"):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip("login failed")
    yield ss
    ss.put(f"{BASE_URL}/api/autotrade/config", json={"grid": False, "grid_rec": False}, timeout=60)


@pytest.fixture(scope="module")
def mdb():
    return MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


def _sim(s):
    r = s.get(f"{BASE_URL}/api/atsim", timeout=180)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _cfg(s, body):
    r = s.put(f"{BASE_URL}/api/autotrade/config", json=body, timeout=60)
    assert r.status_code == 200, r.text[:300]
    return r.json()


# --- GET /api/autotrade/grid shape
def test_grid_endpoint_shape(s):
    r = s.get(f"{BASE_URL}/api/autotrade/grid", timeout=180)
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    for k in ("on", "rec_only", "hit", "gain_r", "computed", "total", "rec", "all_gain_r", "job", "executor", "ea_ver", "ea_ok"):
        assert k in d, k
    assert set(d["job"]) >= {"running", "done", "total"}
    gains = [x["gain_r"] for x in d["rec"]]
    assert gains == sorted(gains, reverse=True)
    assert all(g > 0 for g in gains) and all(x["hit"] > 0 for x in d["rec"])
    print("grid:", {k: d[k] for k in d if k != "rec"}, "rec:", d["rec"][:5])


# --- atsim: off -> on -> rec -> off determinism
def test_atsim_grid_toggle_determinism(s):
    _cfg(s, {"grid": False, "grid_rec": False})
    a = _sim(s)
    assert a["grid"]["on"] is False and a["grid_r"] == {}
    _cfg(s, {"grid": True})
    b = _sim(s)
    assert b["grid"]["on"] is True
    assert b["grid"]["hit"] > 0
    assert (b["final"], b["metrics"]) != (a["final"], a["metrics"])
    _cfg(s, {"grid_rec": True})
    c = _sim(s)
    assert c["grid"]["rec_only"] is True
    assert (c["final"], c["metrics"]) != (b["final"], b["metrics"])
    print("final off/on/rec:", a["final"], b["final"], c["final"], "gain on/rec:", b["grid"]["gain_r"], c["grid"]["gain_r"])
    _cfg(s, {"grid": False, "grid_rec": False})
    d = _sim(s)
    assert d["final"] == a["final"] and d["metrics"] == a["metrics"] and d["max_dd_pct"] == a["max_dd_pct"]


# --- stats trades with grid on carry grid_r0
def test_stats_trades_grid_r0(s):
    _cfg(s, {"grid": True, "grid_rec": False})
    _sim(s)
    r = s.get(f"{BASE_URL}/api/stats/trades", params={"source": "backtest", "as_auto": "true", "symbol": "EURUSD", "size": 200}, timeout=180)
    assert r.status_code == 200
    items = r.json()["items"]
    g = [t for t in items if "grid_r0" in t]
    same = [t for t in g if t["grid_r0"] == t["result_r"]]
    print(f"items={len(items)} with grid_r0={len(g)} identical={len(same)}")
    assert g, "no grid_r0 items with grid on"
    r2 = s.get(f"{BASE_URL}/api/stats/trades", params={"source": "backtest", "as_auto": "false", "symbol": "EURUSD", "size": 200}, timeout=180)
    assert not any("grid_r0" in t for t in r2.json()["items"])
    pytest.xfail(f"{len(same)} items have grid_r0 == result_r") if same else None


# --- grid math on db trades
def test_grid_math_tp_trades(mdb):
    import sys
    sys.path.insert(0, "/app/backend")
    docs = list(mdb.trades.find({"source": "backtest", "origin": "engine_bt", "outcome": "tp", "grid.hit": True, "grid.nodata": False},
                                {"_id": 0, "id": 1, "entry": 1, "sl": 1, "tp": 1, "result_r": 1, "cost": 1, "grid": 1}).limit(400))
    assert docs, "no grid-hit tp trades"
    k = 0.49 + 0.075 * (0.775 + 0.85 + 0.925 + 1.0)
    full = 0
    for t in docs:
        X = abs(t["tp"] - t["entry"]) / abs(t["entry"] - t["sl"])
        rg = (t.get("cost") or {}).get("r_gross", t["result_r"])
        exp = round(k * X - (rg - t["result_r"]), 3)
        if abs(exp - t["grid"]["r"]) < 0.01:
            full += 1
    print(f"tp trades {len(docs)}, matching full-grid formula {full}")
    assert full / len(docs) > 0.6
    # other TP trades must be breakeven-ish exits (>= 0.49X net of cost) — never above the full-grid value
    for t in docs:
        X = abs(t["tp"] - t["entry"]) / abs(t["entry"] - t["sl"])
        rg = (t.get("cost") or {}).get("r_gross", t["result_r"])
        assert t["grid"]["r"] <= round(k * X - (rg - t["result_r"]), 3) + 0.01


# --- EA source v6
def test_ea_source(s):
    r = s.get(f"{BASE_URL}/api/autotrade/ea.mq5", params={"url": BASE_URL + "/api/ea"}, timeout=60)
    assert r.status_code == 200
    src = r.text
    for needle in ('#property version "6.00"', "void Grid(", "GRID", "PositionClosePartial", "partial"):
        assert needle in src, needle


# --- EA partial report
def test_ea_partial_then_closed(s, mdb):
    st = s.get(f"{BASE_URL}/api/autotrade/state", timeout=60).json()
    token = st["config"]["token"]
    oid = "TEST_" + uuid.uuid4().hex[:10]
    mdb.ea_orders.insert_one({"oid": oid, "symbol": "EURUSD", "direction": "long", "type": "limit", "entry": 1.1, "sl": 1.09, "tp": 1.12,
                              "status": "filled", "lots": 0.1, "grid": True, "grid_levels": [1.114, 1.1155, 1.117, 1.1185], "fill_price": 1.1,
                              "events": [], "source": "test", "created_at": "2026-01-01T00:00:00+00:00", "bybit": True})
    try:
        u = f"{BASE_URL}/api/ea/report"
        r = s.post(u, data={"token": token, "oid": oid, "status": "partial", "price": 1.114, "lots": 0.07, "profit": 98.0, "deal": "D1"})
        assert r.status_code == 200, r.text
        o = mdb.ea_orders.find_one({"oid": oid})
        assert o["status"] == "filled" and o["profit"] == 98.0 and o["partial"] is True
        # duplicate deal ignored
        s.post(u, data={"token": token, "oid": oid, "status": "partial", "price": 1.114, "lots": 0.07, "profit": 98.0, "deal": "D1"})
        assert mdb.ea_orders.find_one({"oid": oid})["profit"] == 98.0
        s.post(u, data={"token": token, "oid": oid, "status": "partial", "price": 1.1155, "lots": 0.0075, "profit": 11.6, "deal": "D2"})
        assert mdb.ea_orders.find_one({"oid": oid})["profit"] == 109.6
        r = s.post(u, data={"token": token, "oid": oid, "status": "closed", "price": 1.1, "lots": 0.0225, "profit": 0.0, "deal": "D3"})
        assert r.status_code == 200
        o = mdb.ea_orders.find_one({"oid": oid})
        assert o["status"] == "closed" and o["profit"] == 109.6, (o["status"], o["profit"])
        # bad token
        r = s.post(u, data={"token": "bad", "oid": oid, "status": "partial", "price": 1, "lots": 1, "profit": 5, "deal": "X"})
        print("bad token:", r.status_code, r.text[:100])
        assert mdb.ea_orders.find_one({"oid": oid})["profit"] == 109.6
    finally:
        mdb.ea_orders.delete_one({"oid": oid})
