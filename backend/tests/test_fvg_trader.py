"""Backend tests for FVG Trader (webhook, trades, stats, settings, demo, CSV import)."""
import io
import os
import time
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://fvg-signal-desk.preview.emergentagent.com").rstrip("/")
API = f"{BASE}/api"
SECRET = "br45BLQtO65Pu7MMfnziMd7H"


@pytest.fixture(scope="session")
def s():
    return requests.Session()


def _bar(offset=0):
    return int(time.time() * 1000) + offset


# --- health & overview ---
def test_root(s):
    r = s.get(f"{API}/")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_overview(s):
    r = s.get(f"{API}/overview")
    assert r.status_code == 200
    j = r.json()
    for k in ("paused", "counts", "exposure", "risk_limit_pct", "pairs"):
        assert k in j


# --- webhook security ---
def test_webhook_wrong_secret(s):
    r = s.post(f"{API}/webhook/tradingview", json={
        "secret": "wrong", "symbol": "EURUSD", "strategy": "S1", "event": "setup",
        "bar_time": _bar(), "direction": "long", "entry": 1.1, "sl": 1.09, "tp": 1.12,
    })
    assert r.status_code == 401


def test_webhook_symbol_not_in_pairs(s):
    r = s.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "BTCUSD", "strategy": "S1", "event": "setup",
        "bar_time": _bar(), "direction": "long", "entry": 1.1, "sl": 1.09, "tp": 1.12,
    })
    assert r.status_code == 422


def test_webhook_setup_missing_fields(s):
    r = s.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "EURUSD", "strategy": "S1", "event": "setup",
        "bar_time": _bar(),  # missing dir/entry/sl/tp
    })
    assert r.status_code == 422


# --- webhook setup & lifecycle ---
@pytest.fixture(scope="module")
def live_trade():
    bar = _bar(1)
    sess = requests.Session()
    r = sess.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "OANDA:CHFJPY", "strategy": "S2", "event": "setup",
        "bar_time": bar, "direction": "long", "order_type": "limit",
        "entry": 170.0, "sl": 169.5, "tp": 171.5, "rr": 3.0, "risk_pct": 1.0,
        "phase": "trend", "phase_bias": "up", "target_type": "fixed",
    })
    assert r.status_code == 200, r.text
    j = r.json()
    return {"bar": bar, "trade_id": j.get("trade_id"), "status": j.get("status")}


def test_setup_creates_pending(live_trade):
    assert live_trade["status"] == "pending"
    assert live_trade["trade_id"]


def test_setup_symbol_normalized(live_trade):
    r = requests.get(f"{API}/trades/{live_trade['trade_id']}")
    assert r.status_code == 200
    assert r.json()["symbol"] == "CHFJPY"


def test_setup_duplicate_idempotency(live_trade):
    r = requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "CHFJPY", "strategy": "S2", "event": "setup",
        "bar_time": live_trade["bar"], "direction": "long", "entry": 170.0, "sl": 169.5, "tp": 171.5,
    })
    assert r.status_code == 200
    assert r.json()["status"] == "duplicate"


def test_lifecycle_fill_tp(live_trade):
    bar = live_trade["bar"]
    # fill
    r = requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "CHFJPY", "strategy": "S2", "event": "fill",
        "bar_time": bar + 1, "setup_bar": bar,
    })
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    tr = requests.get(f"{API}/trades/{live_trade['trade_id']}").json()
    assert tr["status"] == "open"
    # tp
    r = requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "CHFJPY", "strategy": "S2", "event": "tp",
        "bar_time": bar + 2, "setup_bar": bar, "price": 171.5,
    })
    assert r.status_code == 200
    tr = requests.get(f"{API}/trades/{live_trade['trade_id']}").json()
    assert tr["status"] == "closed"
    assert tr["outcome"] == "tp"
    assert abs(tr["result_r"] - 3.0) < 0.1


def test_lifecycle_breakeven_then_sl():
    bar = _bar(100)
    r = requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "EURUSD", "strategy": "S3", "event": "setup",
        "bar_time": bar, "direction": "long", "order_type": "market",
        "entry": 1.10, "sl": 1.095, "tp": 1.115, "rr": 3.0, "risk_pct": 1.0, "phase": "trend",
    })
    tid = r.json().get("trade_id")
    assert tid
    requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "EURUSD", "strategy": "S3", "event": "breakeven",
        "bar_time": bar + 1, "setup_bar": bar,
    })
    requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "EURUSD", "strategy": "S3", "event": "sl",
        "bar_time": bar + 2, "setup_bar": bar,
    })
    tr = requests.get(f"{API}/trades/{tid}").json()
    assert tr["status"] == "closed"
    assert tr["outcome"] == "sl"
    assert tr["be"] is True
    assert tr["result_r"] == 0.0


def test_lifecycle_cancel():
    bar = _bar(200)
    r = requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "GBPUSD", "strategy": "S1", "event": "setup",
        "bar_time": bar, "direction": "short", "entry": 1.30, "sl": 1.305, "tp": 1.29,
        "rr": 2.0, "risk_pct": 1.0, "phase": "correction",
    })
    tid = r.json().get("trade_id")
    requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "GBPUSD", "strategy": "S1", "event": "cancel",
        "bar_time": bar + 1, "setup_bar": bar, "reason": "test",
    })
    tr = requests.get(f"{API}/trades/{tid}").json()
    assert tr["status"] == "cancelled"
    assert tr["cancel_reason"] == "test"


def test_rejected_phase_undefined():
    bar = _bar(300)
    r = requests.post(f"{API}/webhook/tradingview", json={
        "secret": SECRET, "symbol": "AUDUSD", "strategy": "S1", "event": "setup",
        "bar_time": bar, "direction": "long", "entry": 0.65, "sl": 0.645, "tp": 0.66,
        "rr": 2.0, "risk_pct": 1.0, "phase": "undefined",
    })
    assert r.status_code == 200
    assert r.json()["status"] == "rejected_phase"


# --- pause ---
def test_emergency_pause_cycle():
    try:
        r = requests.post(f"{API}/settings/pause", params={"paused": True})
        assert r.status_code == 200 and r.json()["paused"] is True
        bar = _bar(400)
        rr = requests.post(f"{API}/webhook/tradingview", json={
            "secret": SECRET, "symbol": "NZDUSD", "strategy": "S1", "event": "setup",
            "bar_time": bar, "direction": "long", "entry": 0.6, "sl": 0.595, "tp": 0.61,
            "rr": 2.0, "risk_pct": 1.0, "phase": "trend",
        })
        assert rr.json()["status"] == "paused"
    finally:
        requests.post(f"{API}/settings/pause", params={"paused": False})
    assert requests.get(f"{API}/overview").json()["paused"] is False


# --- risk limit ---
def test_skipped_risk():
    bar_base = _bar(500)
    # Create multiple setups on different USD pairs quickly to accumulate USD exposure
    pairs = [("EURUSD", "S2"), ("GBPUSD", "S2"), ("AUDUSD", "S2"), ("NZDUSD", "S2")]
    results = []
    for i, (sym, st) in enumerate(pairs):
        r = requests.post(f"{API}/webhook/tradingview", json={
            "secret": SECRET, "symbol": sym, "strategy": st, "event": "setup",
            "bar_time": bar_base + i, "direction": "long",
            "entry": 1.0, "sl": 0.99, "tp": 1.02, "rr": 2.0, "risk_pct": 1.0, "phase": "trend",
        })
        results.append(r.json().get("status"))
    assert "skipped_risk" in results


# --- stats ---
def test_stats_all():
    r = requests.get(f"{API}/stats", params={"source": "all"})
    assert r.status_code == 200
    j = r.json()
    for k in ("total", "matrix", "by_strategy", "by_symbol", "by_phase",
              "by_direction", "by_month", "target_compare",
              "equity_portfolio", "equity_by_pair", "bot_vs_me", "pairs", "strategies"):
        assert k in j


def test_stats_demo():
    r = requests.get(f"{API}/stats", params={"source": "demo"})
    assert r.status_code == 200
    assert "matrix" in r.json()


# --- chart-data (synthetic OANDA fallback) ---
def test_chart_data_h4():
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["tf"] == "H4"
    assert j["symbol"] == "EURUSD"
    assert len(j["candles"]) > 0
    assert "fvg" in j and "phase" in j


def test_chart_data_w():
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "W"})
    assert r.status_code == 200
    j = r.json()
    assert j["tf"] == "W"
    assert "fractals" in j


def test_chart_data_d():
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "D"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["tf"] == "D"
    assert j["symbol"] == "EURUSD"
    # ~200 daily candles max
    assert 50 < len(j["candles"]) <= 200
    # fvg: w and d populated, h4 empty on D timeframe
    assert isinstance(j["fvg"]["w"], list)
    assert isinstance(j["fvg"]["d"], list)
    assert j["fvg"]["h4"] == []


def test_chart_data_invalid_tf():
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "M15"})
    assert r.status_code == 422


def test_chart_data_h4_has_h4_fvg_keys():
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"})
    j = r.json()
    assert isinstance(j["fvg"]["h4"], list)
    assert isinstance(j["fvg"]["d"], list)
    assert isinstance(j["fvg"]["w"], list)


def test_chart_data_w_has_only_w_fvg():
    r = requests.get(f"{API}/chart-data/EURUSD", params={"tf": "W"})
    j = r.json()
    assert j["fvg"]["d"] == []
    assert j["fvg"]["h4"] == []


# --- trade chart PNG ---
def test_trade_chart_png(live_trade):
    r = requests.get(f"{API}/trades/{live_trade['trade_id']}/chart/h4")
    assert r.status_code == 200
    assert r.headers.get("content-type", "").startswith("image/png")
    assert len(r.content) > 1000
    r2 = requests.get(f"{API}/trades/{live_trade['trade_id']}/chart/w1")
    assert r2.status_code == 200


# --- demo ---
def test_demo_signal():
    r = requests.post(f"{API}/demo/signal", json={"symbol": "EURUSD", "strategy": "S1"})
    assert r.status_code == 200
    j = r.json()
    assert "trade_id" in j


# --- decision ---
def test_decision_patch(live_trade):
    r = requests.patch(f"{API}/trades/{live_trade['trade_id']}/decision", json={
        "user_decision": "took", "user_result_r": 2.5, "user_note": "test"
    })
    assert r.status_code == 200
    assert r.json()["user_decision"] == "took"


# --- settings ---
def test_settings_get():
    r = requests.get(f"{API}/settings")
    assert r.status_code == 200
    j = r.json()
    assert j["webhook_secret"] == SECRET
    assert "pairs" in j
    assert "tv_ips" in j


def test_settings_put_risk():
    r = requests.put(f"{API}/settings", json={"risk_limit_pct": 3.0})
    assert r.status_code == 200
    assert r.json()["risk_limit_pct"] == 3.0


# --- telegram ---
def test_telegram_test_no_chat():
    # chat_id is empty so expect 400
    r = requests.post(f"{API}/telegram/test")
    assert r.status_code == 400


# --- CSV import ---
CSV = """Trade #,Type,Signal,Date/Time,Price USD,Profit USD
1,Entry long,S1_L_corr,2024-01-01 10:00,1.1000,
1,Exit long,S1_L_corr,2024-01-01 14:00,1.1100,100
2,Entry long,S1_L_corr,2024-01-02 10:00,1.1200,
2,Exit long,S1_L_corr,2024-01-02 14:00,1.1150,-50
"""


def test_csv_import_and_duplicates():
    files = {"file": ("t.csv", CSV, "text/csv")}
    data = {"symbol": "EURUSD", "strategy": "S1", "risk_amount": "50"}
    r = requests.post(f"{API}/import/csv", files=files, data=data)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["parsed"] == 2
    # reimport => duplicates
    files = {"file": ("t.csv", CSV, "text/csv")}
    r2 = requests.post(f"{API}/import/csv", files=files, data=data)
    assert r2.status_code == 200
    assert r2.json()["duplicates"] == 2


# --- pine ---
def test_pine():
    r = requests.get(f"{API}/pine")
    assert r.status_code == 200
    assert len(r.text) > 100
