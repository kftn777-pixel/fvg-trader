"""Backend tests for /api/chart-trades and trade chart PNG endpoints (iteration 9)."""
import os
import pytest
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")


@pytest.fixture
def api():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


class TestChartTrades:
    def test_usdjpy_returns_three_seeds(self, api):
        r = api.get(f"{BASE}/api/chart-trades/USDJPY")
        assert r.status_code == 200
        trades = r.json()
        ids = {t["id"] for t in trades}
        assert {"seed-1", "seed-2", "seed-3"}.issubset(ids), f"missing seeds, got {ids}"

    def test_seed_1_shape(self, api):
        r = api.get(f"{BASE}/api/chart-trades/USDJPY")
        t = next(x for x in r.json() if x["id"] == "seed-1")
        assert t["strategy"] == "S1"
        assert t["direction"] == "long"
        assert t["status"] == "closed"
        assert t["result_r"] == 2.0

    def test_seed_2_short_loss(self, api):
        r = api.get(f"{BASE}/api/chart-trades/USDJPY")
        t = next(x for x in r.json() if x["id"] == "seed-2")
        assert t["strategy"] == "S3"
        assert t["direction"] == "short"
        assert t["result_r"] == -1.0

    def test_seed_3_open(self, api):
        r = api.get(f"{BASE}/api/chart-trades/USDJPY")
        t = next(x for x in r.json() if x["id"] == "seed-3")
        assert t["strategy"] == "R-A"
        assert t["status"] == "open"

    def test_strategy_filter_s1(self, api):
        r = api.get(f"{BASE}/api/chart-trades/USDJPY", params={"strategy": "S1"})
        assert r.status_code == 200
        trades = r.json()
        assert all(t["strategy"] == "S1" for t in trades)
        assert any(t["id"] == "seed-1" for t in trades)
        assert len(trades) == 1

    def test_demo_history_setup_bar_0_excluded(self, api):
        r = api.get(f"{BASE}/api/chart-trades/USDJPY")
        # Each returned trade must NOT be a demo-history trade (setup_bar 0, source=demo).
        # chart-trades does not expose setup_bar, so we assert via known seeds + no other demo bulk trades.
        trades = r.json()
        # Should be only the three real seeds (plus any live/backtest). Not thousands of demo-history.
        assert len(trades) < 50, f"demo-history leak suspected: {len(trades)} trades"


class TestTradeChartPng:
    def test_h4_png(self, api):
        r = api.get(f"{BASE}/api/trades/seed-3/chart/h4")
        assert r.status_code == 200, r.text[:300]
        assert r.headers.get("content-type", "").startswith("image/png")
        assert len(r.content) > 1000

    def test_w1_png(self, api):
        r = api.get(f"{BASE}/api/trades/seed-3/chart/w1")
        assert r.status_code == 200, r.text[:300]
        assert r.headers.get("content-type", "").startswith("image/png")
        assert len(r.content) > 1000
