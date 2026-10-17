# Weekly fractal breakout scanner API tests (config, check, list, chart, scan/status, regression)
import os
import time
import urllib.parse
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
S = requests.Session()


@pytest.fixture(scope="module")
def defaults():
    r = S.get(f"{BASE_URL}/api/breakouts/config", timeout=30)
    assert r.status_code == 200
    d = r.json()
    yield d["defaults"]
    S.put(f"{BASE_URL}/api/breakouts/config", json={"enabled": True, "symbols": d["defaults"]}, timeout=30)


# Config
class TestConfig:
    def test_get_config(self, defaults):
        d = S.get(f"{BASE_URL}/api/breakouts/config", timeout=30).json()
        assert isinstance(d["enabled"], bool)
        assert len(d["defaults"]) == 48
        fx = [s for s in d["defaults"] if ":" not in s]
        oa = [s for s in d["defaults"] if s.startswith("OANDA:")]
        assert len(fx) == 29 and len(oa) == 19
        assert d["names"]["OANDA:XAGUSD"] == "Серебро"
        assert "XAUUSD" in fx

    def test_toggle_enabled(self, defaults):
        r = S.put(f"{BASE_URL}/api/breakouts/config", json={"enabled": False}, timeout=30)
        assert r.status_code == 200 and r.json()["enabled"] is False
        assert S.get(f"{BASE_URL}/api/breakouts/config").json()["enabled"] is False
        r = S.put(f"{BASE_URL}/api/breakouts/config", json={"enabled": True}, timeout=30)
        assert r.json()["enabled"] is True
        assert S.get(f"{BASE_URL}/api/breakouts/config").json()["enabled"] is True

    def test_symbols_dedup_upper(self, defaults):
        r = S.put(f"{BASE_URL}/api/breakouts/config", json={"symbols": ["eurusd", "EURUSD", " oanda:xagusd ", "", "binance:btcusdt"]}, timeout=30)
        assert r.status_code == 200
        assert r.json()["symbols"] == ["EURUSD", "OANDA:XAGUSD", "BINANCE:BTCUSDT"]
        g = S.get(f"{BASE_URL}/api/breakouts/config").json()
        assert g["symbols"] == ["EURUSD", "OANDA:XAGUSD", "BINANCE:BTCUSDT"]
        assert g["names"]["BINANCE:BTCUSDT"] == "BTCUSDT"
        S.put(f"{BASE_URL}/api/breakouts/config", json={"symbols": defaults}, timeout=30)
        assert len(S.get(f"{BASE_URL}/api/breakouts/config").json()["symbols"]) == 48


# Ticker check
class TestCheck:
    def test_valid(self):
        r = S.post(f"{BASE_URL}/api/breakouts/check", params={"ticker": "OANDA:XAGUSD"}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True and isinstance(d["last"], (int, float)) and d["last"] > 0

    def test_invalid(self):
        r = S.post(f"{BASE_URL}/api/breakouts/check", params={"ticker": "OANDA:NOTREAL123"}, timeout=60)
        assert r.status_code == 400, r.text

    def test_missing(self):
        r = S.post(f"{BASE_URL}/api/breakouts/check", timeout=30)
        assert r.status_code == 422


# Events list + chart
class TestEvents:
    def test_list_and_chart(self):
        r = S.get(f"{BASE_URL}/api/breakouts", timeout=30)
        assert r.status_code == 200
        items = r.json()
        assert len(items) > 0
        e = items[0]
        for k in ("id", "symbol", "name", "side", "bar_t", "level", "phase", "kind", "arrow", "status", "why"):
            assert k in e, k
        assert "_id" not in e
        assert e["side"] in ("up", "down")
        assert e["status"] in ("watching", "confirmed", "expired")
        bts = [x["bar_t"] for x in items]
        assert bts == sorted(bts, reverse=True)
        c = S.get(f"{BASE_URL}/api/breakouts/{urllib.parse.quote(e['id'], safe='')}/chart.png", params={"stage": "break"}, timeout=90)
        assert c.status_code == 200 and c.headers["content-type"] == "image/png" and c.content[:4] == b"\x89PNG"
        f = next((x for x in items if x.get("fvg")), None)
        if f:
            c = S.get(f"{BASE_URL}/api/breakouts/{urllib.parse.quote(f['id'], safe='')}/chart.png", params={"stage": "fvg"}, timeout=90)
            assert c.status_code == 200 and c.content[:4] == b"\x89PNG"

    def test_symbol_filter(self):
        items = S.get(f"{BASE_URL}/api/breakouts", timeout=30).json()
        sym = items[0]["symbol"]
        f = S.get(f"{BASE_URL}/api/breakouts", params={"symbol": sym}, timeout=30).json()
        assert f and all(x["symbol"] == sym for x in f)

    def test_chart_404(self):
        r = S.get(f"{BASE_URL}/api/breakouts/{urllib.parse.quote('X|up|1', safe='')}/chart.png", timeout=30)
        assert r.status_code == 404

    def test_chart_bad_stage(self):
        items = S.get(f"{BASE_URL}/api/breakouts", timeout=30).json()
        r = S.get(f"{BASE_URL}/api/breakouts/{urllib.parse.quote(items[0]['id'], safe='')}/chart.png", params={"stage": "zzz"}, timeout=30)
        assert r.status_code == 422


# Scan + status
class TestScan:
    def test_scan_409_and_status(self):
        r1 = S.post(f"{BASE_URL}/api/breakouts/scan", timeout=30)
        assert r1.status_code in (200, 409)
        time.sleep(1.5)
        r2 = S.post(f"{BASE_URL}/api/breakouts/scan", timeout=30)
        st = S.get(f"{BASE_URL}/api/breakouts/status", timeout=30).json()
        print("second:", r2.status_code, "status:", st)
        if st["running"]:
            assert r2.status_code == 409
        for k in ("running", "done", "total"):
            assert k in st
        for _ in range(60):
            st = S.get(f"{BASE_URL}/api/breakouts/status", timeout=30).json()
            if not st["running"]:
                break
            time.sleep(3)
        assert st["running"] is False
        assert st["last"] and "symbols" in st["last"] and "sent" in st["last"] and "errors" in st["last"]
        print("last run:", st["last"])


# Regression
def test_engine_cron_requires_auth():
    r = S.post(f"{BASE_URL}/api/cron/engine-scan", timeout=30)
    assert r.status_code == 401
