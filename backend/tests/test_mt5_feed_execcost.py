# MT5 candle feed (EA v3 protocol, mapping, per-user candle source, fallback to TradingView), exec costs, autotrade broker mapping
import os
import subprocess
import time
import pytest
import requests

BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
EMAIL, PWD = "trader.test1@example.com", "test12345"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PWD})
    if r.status_code != 200:
        pytest.skip("login failed")
    return ss


@pytest.fixture(scope="module")
def tok(s):
    return s.get(f"{BASE_URL}/api/autotrade/state").json()["config"]["token"]


# --- EA protocol auth
def test_ea_wrong_token_403():
    assert requests.get(f"{BASE_URL}/api/ea/poll", params={"token": "nope_bad", "ver": 3}).status_code == 403
    assert requests.post(f"{BASE_URL}/api/ea/candles", params={"token": "nope_bad"}, data="S|X|H4|0\n").status_code == 403
    assert requests.post(f"{BASE_URL}/api/ea/symbols", params={"token": "nope_bad"}, data="").status_code == 403


# --- candle source per user
def test_candle_source_mt5_accepted(s):
    r = s.put(f"{BASE_URL}/api/settings", json={"candle_source": "mt5"})
    assert r.status_code == 200 and r.json()["candle_source"] == "mt5"


# --- mapping
def test_symbols_mapping(s):
    d = s.get(f"{BASE_URL}/api/mt5/symbols").json()
    m = {i["name"]: i for i in d["items"]}
    assert d["total"] >= 8
    exp = {"EURUSD.m": "EURUSD", "GBPUSD.m": "GBPUSD", "GOLD": "XAUUSD", "US500.cash": "US500", "GER40Cash": "GER40", "#AAPL": "AAPL",
           "BTCUSD": "MT5:BTCUSD", "USDTRY.m": "USDTRY"}
    got = {k: m[k]["id"] for k in exp if k in m}
    print(got, {k: m[k]["group"] for k in m})
    assert got == exp
    for k in ("US500.cash", "GER40Cash", "#AAPL"):  # GOLD maps to XAUUSD, a main pair (not group)
        assert m[k]["group"], f"{k} should be a group instrument"


def test_feed_rows_mapping(s):
    d = s.get(f"{BASE_URL}/api/mt5/feed").json()
    br = {}
    for r in d["rows"]:
        for i in r["ids"]:
            br[i] = r["broker"]
    print({k: v for k, v in br.items() if v})
    assert br.get("EURUSD") == "EURUSD.m"
    assert br.get("USDJPY") is None


def test_group_instrument_409(s):
    r = s.post(f"{BASE_URL}/api/mt5/instruments", json={"id": "US500", "scope": "main", "on": True})
    assert r.status_code == 409
    assert s.post(f"{BASE_URL}/api/mt5/instruments", json={"id": "AAPL", "scope": "bo", "on": True}).status_code == 409


def test_add_btc_main_and_settings_roundtrip(s):
    r = s.post(f"{BASE_URL}/api/mt5/instruments", json={"id": "MT5:BTCUSD", "scope": "main", "on": True})
    assert r.status_code == 200, r.text
    pairs = s.get(f"{BASE_URL}/api/settings").json()["pairs"]
    assert "MT5:BTCUSD" in pairs
    # PUT settings keeping it
    r = s.put(f"{BASE_URL}/api/settings", json={"pairs": pairs})
    assert "MT5:BTCUSD" in r.json()["pairs"]
    # remove via PUT
    r = s.put(f"{BASE_URL}/api/settings", json={"pairs": [p for p in pairs if p != "MT5:BTCUSD"]})
    assert "MT5:BTCUSD" not in r.json()["pairs"]
    # bo scope add/remove
    r = s.post(f"{BASE_URL}/api/mt5/instruments", json={"id": "MT5:BTCUSD", "scope": "bo", "on": True})
    assert r.status_code == 200
    assert "MT5:BTCUSD" in s.get(f"{BASE_URL}/api/breakouts/config").json()["symbols"]
    s.post(f"{BASE_URL}/api/mt5/instruments", json={"id": "MT5:BTCUSD", "scope": "bo", "on": False})
    assert "MT5:BTCUSD" not in s.get(f"{BASE_URL}/api/breakouts/config").json()["symbols"]


def test_btc_chart_503_without_bars(s):
    r = s.get(f"{BASE_URL}/api/chart-data/MT5:BTCUSD", params={"tf": "H4"})
    print(r.status_code, r.text[:200])
    # 503 (Russian message) until the EA delivered BTCUSD history; afterwards pure mt5 candles
    if r.status_code == 503:
        assert "нет свечей MT5" in r.json()["detail"]
    else:
        assert r.status_code == 200 and r.json()["source"] == "mt5"


def test_chart_tv_for_missing_symbol(s):
    d = s.get(f"{BASE_URL}/api/chart-data/USDJPY", params={"tf": "H4"}).json()
    assert d["source"] == "tv"
    assert all(c.get("tv") for c in d["candles"])


def test_chart_offline_mt5_plus_tv(s):
    d = s.get(f"{BASE_URL}/api/chart-data/EURUSD", params={"tf": "H4"}).json()
    ntv = sum(1 for c in d["candles"] if c.get("tv"))
    print("offline source", d["source"], "tv bars", ntv)
    assert d["source"] in ("mt5", "mt5+tv")
    if d["source"] == "mt5+tv":
        assert ntv > 0 and all(c.get("tv") for c in d["candles"][-ntv:])


def test_live_bar_offline(s):
    d = s.get(f"{BASE_URL}/api/live-bar/EURUSD").json()
    print(d)
    assert d["bar"] is None or "open" in d["bar"]


# --- exec costs
def test_exec_costs_get_put(s):
    d = s.get(f"{BASE_URL}/api/exec-costs").json()
    for k in ("enabled", "deposit", "risk_pct", "delay_s", "broker_only"):
        assert k in d
    assert s.put(f"{BASE_URL}/api/exec-costs", json={"deposit": 0}).status_code == 422
    assert s.put(f"{BASE_URL}/api/exec-costs", json={"risk_pct": 50}).status_code == 422
    r = s.put(f"{BASE_URL}/api/exec-costs", json={"delay_s": 10})
    assert r.status_code == 200 and r.json()["delay_s"] == 10


# --- autotrade
def test_autotrade_broker_only_and_test_order(s):
    r = s.put(f"{BASE_URL}/api/autotrade/config", json={"broker_only": True})
    assert r.status_code == 200, r.text
    st = s.get(f"{BASE_URL}/api/autotrade/state").json()
    assert st["config"]["broker_only"] is True and st["broker_symbols"] >= 8
    r = s.post(f"{BASE_URL}/api/autotrade/test", json={"symbol": "EURUSD"})
    print(r.status_code, r.text[:300])
    assert r.status_code == 200
    j = r.json()
    sym = j.get("symbol") or (j.get("order") or {}).get("symbol")
    assert sym == "EURUSD.m"
    s.put(f"{BASE_URL}/api/autotrade/config", json={"broker_only": False})


def test_ea_download(s, tok):
    r = s.get(f"{BASE_URL}/api/autotrade/ea.mq5", params={"url": BASE_URL})
    assert r.status_code == 200
    assert "FVG_MT5_Bridge.mq5" in r.headers.get("content-disposition", "")
    assert '#property version "4.00"' in r.text and tok in r.text and BASE_URL in r.text


# --- simulator brings terminal online; chart becomes pure mt5
def test_simulator_online_then_mt5_source(s, tok):
    p = subprocess.run(["python3", "sim_mt5_ea.py", tok, "3"], cwd="/app/backend/tests", capture_output=True, text=True, timeout=110)
    print(p.stdout[-1500:], p.stderr[-500:])
    assert "poll 200" in p.stdout
    f = s.get(f"{BASE_URL}/api/mt5/feed").json()
    assert f["online"] is True
    d = s.get(f"{BASE_URL}/api/chart-data/EURUSD", params={"tf": "H4"}).json()
    assert d["source"] == "mt5"
    assert not any(c.get("tv") for c in d["candles"])
