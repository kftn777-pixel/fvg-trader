# Virtual mirror strategies (vstrat) API tests — iteration 39
import os
import time
import pytest
import requests
from pymongo import MongoClient
from dotenv import dotenv_values

BASE_URL = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
BENV = dotenv_values("/app/backend/.env")
EMAIL, PWD = "trader.test1@example.com", "test12345"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PWD})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    yield ss
    ss.put(f"{BASE_URL}/api/vstrat/config", json={"buf_pct": 20, "tp_mult": 2})
    ss.put(f"{BASE_URL}/api/settings", json={"engine": {"sl_buf_atr": 0.1}})


def orders_count():
    db = MongoClient(BENV["MONGO_URL"])[BENV["DB_NAME"]]
    return {c: db[c].count_documents({}) for c in db.list_collection_names() if c.endswith("ea_orders")}


def wait_done(s, timeout=240):
    t0, stages = time.time(), set()
    while time.time() - t0 < timeout:
        d = s.get(f"{BASE_URL}/api/vstrat").json()
        if not d["running"]:
            return d, stages
        stages.add(d["stage"])
        time.sleep(3)
    pytest.fail("vstrat run timeout")


def run(s):
    r = s.post(f"{BASE_URL}/api/vstrat/run")
    assert r.status_code == 200, r.text
    # run completes in <1 s when candles are cached, so 2nd POST may legitimately be 200
    r2 = s.post(f"{BASE_URL}/api/vstrat/run")
    assert r2.status_code in (200, 409)
    print("second POST:", r2.status_code)
    return wait_done(s)


# status shape
def test_status_shape(s):
    d = s.get(f"{BASE_URL}/api/vstrat").json()
    for k in ("running", "stage", "cfg", "base_buf_pct", "result"):
        assert k in d
    assert set(d["cfg"]) >= {"buf_pct", "tp_mult"}


# config validation
@pytest.mark.parametrize("body", [{"buf_pct": -1}, {"buf_pct": 301}, {"tp_mult": 0}, {"tp_mult": 11}, {"buf_pct": "x"}])
def test_config_validation(s, body):
    assert s.put(f"{BASE_URL}/api/vstrat/config", json=body).status_code == 422


def check_result(d, buf, tp):
    r = d["result"]
    assert r and not r.get("error"), r.get("error") if r else None
    for k in ("at", "deposit", "risk_pct", "costs", "strategies", "per_symbol"):
        assert k in r
    st = r["strategies"]
    assert len(st) == 3
    assert st[0]["name"] == "Основная"
    assert st[1]["name"] == f"Зеркальная · стоп за фракталом +{buf:g}% ATR · тейк {tp:g}× стоп"
    assert st[2]["name"].startswith("Зеркальная · лучший стоп по инструментам")
    for x in st:
        assert set(x["metrics"]) >= {"n", "winrate", "pf", "total_r"}
        for k in ("final", "return_pct", "max_dd_pct", "curve", "taken", "signals"):
            assert k in x
        if x["curve"]:
            assert set(x["curve"][0]) >= {"t", "bal"}
    assert r["per_symbol"]
    for p in r["per_symbol"]:
        assert p["best_buf"] in [0, 10, 20, 30, 40, 50, 60, 80, 100]
        if str(int(buf)) in p["grid"]:
            assert p["best_money"] >= p["fixed_money"] - 0.01, p
            assert abs(p["grid"][str(int(buf))] - p["fixed_money"]) < 0.02
    return r


# default run + no orders
def test_run_default_no_orders(s):
    assert s.put(f"{BASE_URL}/api/vstrat/config", json={"buf_pct": 20, "tp_mult": 2}).status_code == 200
    before = orders_count()
    d, stages = run(s)
    print("stages", stages)
    assert orders_count() == before
    r = check_result(d, 20, 2)
    for x in r["strategies"]:
        print(x["name"], x["return_pct"], x["max_dd_pct"], x["taken"], x["signals"], x["metrics"])
    pytest.r20 = {p["symbol"]: p["fixed_money"] for p in r["per_symbol"]}


# buf 40 changes name + fixed column
def test_run_buf40(s):
    c = s.put(f"{BASE_URL}/api/vstrat/config", json={"buf_pct": 40, "tp_mult": 2}).json()
    assert c["buf_pct"] == 40
    d, _ = run(s)
    r = check_result(d, 40, 2)
    f40 = {p["symbol"]: p["fixed_money"] for p in r["per_symbol"]}
    assert f40 != getattr(pytest, "r20", {})


# off-grid buffer (25) — fixed strategy should still have signals
def test_run_offgrid_buf25(s):
    s.put(f"{BASE_URL}/api/vstrat/config", json={"buf_pct": 25, "tp_mult": 2})
    d, _ = run(s)
    r = d["result"]
    fixed = r["strategies"][1]
    print("buf25 fixed:", fixed["signals"], fixed["taken"], [p["fixed_money"] for p in r["per_symbol"]][:5])
    assert fixed["signals"] > 0, "off-grid buf_pct yields 0 mirror signals (only GRID buffers computed)"


# engine buffer reflected in base_buf_pct
def test_base_buf(s):
    assert s.put(f"{BASE_URL}/api/settings", json={"engine": {"sl_buf_atr": 0.2}}).status_code == 200
    assert s.get(f"{BASE_URL}/api/vstrat").json()["base_buf_pct"] == 20
    s.put(f"{BASE_URL}/api/settings", json={"engine": {"sl_buf_atr": 0.1}})
    assert s.get(f"{BASE_URL}/api/vstrat").json()["base_buf_pct"] == 10
