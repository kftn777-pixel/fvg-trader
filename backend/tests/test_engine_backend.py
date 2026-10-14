"""Iteration 12: backend engine, cron, live-bar, webhook gating by signal_source."""
import os
import time
import uuid
import pytest
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
WEBHOOK_SECRET = "br45BLQtO65Pu7MMfnziMd7H"
CRON_SECRET = "99DSXOV140jvxhei6NiSKFhXT4QOb5aY1AntPO8_PUE"


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


def _settings(sess):
    return sess.get(f"{BASE}/api/settings", timeout=20).json()


# --- /api/engine/status
def test_engine_status_shape(s):
    r = s.get(f"{BASE}/api/engine/status", timeout=20)
    assert r.status_code == 200
    j = r.json()
    assert j["signal_source"] in ("backend", "pine")
    p = j["params"]
    for k in ("frac_period", "lookback_w", "min_fvg_atr", "dev_atr", "sl_buf_atr",
              "spread_pips", "arm_bars", "range_len", "be_at_r", "enabled"):
        assert k in p, f"missing param {k}"
    assert set(p["enabled"]) >= {"S1", "S2", "S3", "R-C", "R-A"}
    # last_run should exist (manual scan ran per request)
    assert j["last_run"] is not None
    assert j["last_run"].get("pairs", 0) >= 1


# --- Webhook 409 under backend, works under pine
def test_webhook_409_backend_then_pine_cycle(s):
    # confirm backend
    cur = _settings(s)
    assert cur["signal_source"] == "backend"

    # 409 while backend
    payload = {
        "secret": WEBHOOK_SECRET, "symbol": "CHFJPY", "strategy": "S3", "event": "setup",
        "direction": "long", "order_type": "limit", "entry": 170.0, "sl": 169.0, "tp": 173.0,
        "bar_time": int(time.time() * 1000), "phase": "trend",
    }
    r = s.post(f"{BASE}/api/webhook/tradingview", json=payload, timeout=20)
    assert r.status_code == 409, r.text

    # switch to pine
    r2 = s.put(f"{BASE}/api/settings", json={"signal_source": "pine"}, timeout=20)
    assert r2.status_code == 200
    assert _settings(s)["signal_source"] == "pine"

    # unique bar_time to avoid dedupe
    payload["bar_time"] = int(time.time() * 1000)
    r3 = s.post(f"{BASE}/api/webhook/tradingview", json=payload, timeout=30)
    assert r3.status_code == 200, r3.text
    tr = r3.json()
    tid = tr.get("id") or tr.get("trade_id") or (tr.get("trade") or {}).get("id")
    assert tid, f"no trade id in {tr}"

    # cleanup trade
    d = s.delete(f"{BASE}/api/trades/{tid}", timeout=20)
    assert d.status_code in (200, 204)

    # switch back to backend
    r4 = s.put(f"{BASE}/api/settings", json={"signal_source": "backend"}, timeout=20)
    assert r4.status_code == 200
    assert _settings(s)["signal_source"] == "backend"


# --- Engine params persistence
def test_engine_param_persist_and_restore(s):
    r = s.put(f"{BASE}/api/settings", json={"engine": {"arm_bars": 25}}, timeout=20)
    assert r.status_code == 200
    st = s.get(f"{BASE}/api/engine/status", timeout=20).json()
    assert st["params"]["arm_bars"] == 25
    # restore
    r2 = s.put(f"{BASE}/api/settings", json={"engine": {"arm_bars": 30}}, timeout=20)
    assert r2.status_code == 200
    st2 = s.get(f"{BASE}/api/engine/status", timeout=20).json()
    assert st2["params"]["arm_bars"] == 30


# --- /api/cron/engine-scan auth + duplicate
def test_cron_engine_scan_auth_and_duplicate(s):
    # no bearer -> 401
    r = s.post(f"{BASE}/api/cron/engine-scan", json={}, timeout=20)
    assert r.status_code == 401

    rid = f"test-{uuid.uuid4()}"
    headers = {"Authorization": f"Bearer {CRON_SECRET}", "X-Webhook-Id": rid}
    r2 = s.post(f"{BASE}/api/cron/engine-scan", json={}, headers=headers, timeout=20)
    assert r2.status_code == 200, r2.text
    assert r2.json().get("status") == "accepted"
    # duplicate
    r3 = s.post(f"{BASE}/api/cron/engine-scan", json={}, headers=headers, timeout=20)
    assert r3.status_code == 200
    assert r3.json().get("status") == "duplicate"


# --- /api/live-bar/{sym}
def test_live_bar_eurusd(s):
    r = s.get(f"{BASE}/api/live-bar/EURUSD?tf=H4", timeout=30)
    assert r.status_code == 200, r.text
    bar = r.json().get("bar")
    assert bar is not None
    assert {"time", "open", "high", "low", "close"} <= set(bar)
    # time >= last closed time from chart-data
    cd = s.get(f"{BASE}/api/chart-data/EURUSD?tf=H4", timeout=30).json()
    closed = cd.get("candles") or cd.get("h4") or []
    if closed:
        last_t = closed[-1].get("time") or closed[-1].get("t")
        assert bar["time"] >= int(last_t)


# --- Regression: chart-data / trades / stats
def test_regression_endpoints(s):
    assert s.get(f"{BASE}/api/chart-data/EURUSD?tf=H4", timeout=30).status_code == 200
    assert s.get(f"{BASE}/api/trades?limit=10", timeout=20).status_code == 200
    assert s.get(f"{BASE}/api/stats", timeout=20).status_code in (200, 404)


# --- engine.evaluate importable & runs without exception on real candles
def test_engine_evaluate_no_exception():
    import asyncio
    import sys
    sys.path.insert(0, "/app/backend")
    from engine import evaluate, DEFAULT_ENGINE  # noqa
    from candles import get_candles  # noqa
    from core import db  # noqa

    async def go():
        for sym in ("EURUSD", "GBPUSD", "USDJPY"):
            h4, _ = await get_candles(sym, "H4", 500, fresh=True)
            d, _ = await get_candles(sym, "D", 300, fresh=True)
            w, _ = await get_candles(sym, "W", 120, fresh=True)
            hist = await db.trades.find({"symbol": sym, "source": "live"}, {"_id": 0}).to_list(500)
            evaluate(sym, h4, d, w, {**DEFAULT_ENGINE}, hist)  # just must not throw

    asyncio.get_event_loop().run_until_complete(go())
