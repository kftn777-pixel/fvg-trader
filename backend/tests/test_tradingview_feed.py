"""TradingView candle feed integration tests."""
import os
import time
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://fvg-signal-desk.preview.emergentagent.com").rstrip("/")
API = f"{BASE}/api"

TF_SEC = {"H4": 14400, "D": 86400, "W": 604800}
PRICE_RANGE = {
    "EURUSD": (0.9, 1.4),
    "USDJPY": (100.0, 180.0),
    "XAUUSD": (1000.0, 5000.0),
}


@pytest.fixture(scope="module")
def restore():
    """Snapshot settings and restore at end."""
    r = requests.get(f"{API}/settings").json()
    orig = {"candle_source": r.get("candle_source", "tradingview"),
            "tv_exchange": r.get("tv_exchange", "OANDA")}
    yield
    requests.put(f"{API}/settings", json=orig)


# --- chart-data via TradingView ---
@pytest.mark.parametrize("sym,tf", [
    ("EURUSD", "H4"), ("EURUSD", "D"), ("EURUSD", "W"),
    ("USDJPY", "H4"), ("XAUUSD", "D"),
])
def test_chart_data_tradingview(restore, sym, tf):
    # Ensure clean (set tradingview + OANDA) once per test
    requests.put(f"{API}/settings", json={"candle_source": "tradingview", "tv_exchange": "OANDA"})
    r = requests.get(f"{API}/chart-data/{sym}", params={"tf": tf}, timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"] in ("tradingview", "cache"), j["source"]
    assert j["symbol"] == sym
    assert j["tf"] == tf
    assert len(j["candles"]) > 10
    last = j["candles"][-1]
    lo, hi = PRICE_RANGE[sym]
    assert lo <= last["close"] <= hi, f"{sym} close {last['close']} out of {lo}-{hi}"
    # Only closed bars: last_bar_time + tf_sec <= now
    assert last["time"] + TF_SEC[tf] <= time.time() + 60


def test_chart_data_cache_hit(restore):
    """Second call should return 'cache'."""
    requests.put(f"{API}/settings", json={"candle_source": "tradingview", "tv_exchange": "OANDA"})
    # Prime
    requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=30)
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=30)
    assert r.status_code == 200
    assert r.json()["source"] == "cache"


def test_candles_test_endpoint(restore):
    requests.put(f"{API}/settings", json={"candle_source": "tradingview", "tv_exchange": "OANDA"})
    r = requests.get(f"{API}/candles/test", params={"symbol": "XAUUSD"}, timeout=30)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"] in ("tradingview", "cache")
    assert j["last"] is not None
    assert j["last"]["c"] > 1000


# --- source switching ---
def test_source_switch_demo_and_back(restore):
    r = requests.put(f"{API}/settings", json={"candle_source": "demo"})
    assert r.status_code == 200
    assert r.json()["candle_source"] == "demo"
    cd = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=30).json()
    assert cd["source"] == "demo"

    r = requests.put(f"{API}/settings", json={"candle_source": "tradingview"})
    assert r.json()["candle_source"] == "tradingview"
    cd = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=30).json()
    assert cd["source"] in ("tradingview", "cache")


# --- tv_exchange uppercasing ---
def test_tv_exchange_uppercased(restore):
    r = requests.put(f"{API}/settings", json={"tv_exchange": "fx_idc", "candle_source": "tradingview"})
    assert r.status_code == 200
    assert r.json()["tv_exchange"] == "FX_IDC"
    # Data still loads with FX_IDC
    cd = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=30)
    assert cd.status_code == 200, cd.text
    j = cd.json()
    assert j["source"] in ("tradingview", "cache")
    lo, hi = PRICE_RANGE["EURUSD"]
    assert lo <= j["candles"][-1]["close"] <= hi


def test_tv_exchange_invalid_returns_503(restore):
    requests.put(f"{API}/settings", json={"tv_exchange": "NOPE", "candle_source": "tradingview"})
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=30)
    assert r.status_code == 503
    body = r.text
    assert "источник" in body or "недоступ" in body or "NOPE" in body or "не найден" in body


# --- trade chart with TV ---
def test_trade_chart_png_tradingview(restore):
    requests.put(f"{API}/settings", json={"candle_source": "tradingview", "tv_exchange": "OANDA"})
    sig = requests.post(f"{API}/demo/signal", json={"symbol": "USDJPY", "strategy": "S1"}, timeout=60).json()
    tid = sig.get("trade_id")
    assert tid, sig
    for tf in ("h4", "w1"):
        r = requests.get(f"{API}/trades/{tid}/chart/{tf}", timeout=60)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("image/png")
        assert len(r.content) > 1000


# --- final cleanup/restore to desired defaults ---
def test_zz_restore_defaults():
    r = requests.put(f"{API}/settings", json={"candle_source": "tradingview", "tv_exchange": "OANDA"})
    assert r.status_code == 200
    j = r.json()
    assert j["candle_source"] == "tradingview"
    assert j["tv_exchange"] == "OANDA"
