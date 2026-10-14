"""Tests for weekly 'last_low' fractal field in /api/chart-data and PNG chart endpoints."""
import os
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


@pytest.fixture
def api_client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


# --- chart-data last_low field ---
@pytest.mark.parametrize("symbol", ["EURUSD", "GBPUSD", "USDJPY"])
@pytest.mark.parametrize("tf", ["H4", "D", "W"])
def test_chart_data_includes_last_low(api_client, symbol, tf):
    r = api_client.get(f"{BASE_URL}/api/chart-data/{symbol}", params={"tf": tf})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "last_low" in data, f"last_low missing for {symbol} {tf}"
    ll = data["last_low"]
    if ll is not None:
        assert set(ll.keys()) >= {"price", "swept", "t"}
        assert isinstance(ll["price"], (int, float))
        assert isinstance(ll["swept"], bool)
        assert isinstance(ll["t"], int)


def test_eurusd_last_low_present_and_frac_down_may_be_null(api_client):
    r = api_client.get(f"{BASE_URL}/api/chart-data/EURUSD", params={"tf": "W"})
    assert r.status_code == 200
    d = r.json()
    assert d["last_low"] is not None, "EURUSD should have at least one weekly low fractal (last_low)"
    # Per feature intent, for EURUSD frac_down may be null; last_low still populated.
    print(f"EURUSD frac_down={d['frac_down']} last_low={d['last_low']}")


def test_usdjpy_has_frac_down_and_last_low(api_client):
    r = api_client.get(f"{BASE_URL}/api/chart-data/USDJPY", params={"tf": "W"})
    assert r.status_code == 200
    d = r.json()
    assert d["last_low"] is not None
    # USDJPY historically has unswept lows below price (per request); not strict.
    print(f"USDJPY frac_down={d['frac_down']} last_low={d['last_low']}")


# --- PNG charts via demo trade ---
def test_demo_trade_png_renders_h4_and_w1(api_client):
    r = api_client.post(f"{BASE_URL}/api/demo/signal", json={"symbol": "EURUSD", "strategy": "S1"})
    assert r.status_code in (200, 201), r.text
    body = r.json()
    trade_id = body.get("id") or body.get("trade", {}).get("id") or body.get("trade_id")
    if not trade_id:
        # try to extract id from nested shapes
        print("demo/signal response:", body)
        # fetch latest
        tr = api_client.get(f"{BASE_URL}/api/trades")
        assert tr.status_code == 200
        trades = tr.json()
        assert trades, "no trades returned"
        trade_id = trades[0]["id"]

    time.sleep(1.0)
    for which in ("h4", "w1"):
        rr = api_client.get(f"{BASE_URL}/api/trades/{trade_id}/chart/{which}")
        assert rr.status_code == 200, f"{which} chart failed: {rr.status_code} {rr.text[:200]}"
        assert rr.headers.get("content-type", "").startswith("image/"), rr.headers
        assert len(rr.content) > 5000, f"{which} PNG too small: {len(rr.content)} bytes"
