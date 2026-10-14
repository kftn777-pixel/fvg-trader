"""Tests for CB + commercial bank overlays on chart-data, cron endpoint, coverage, and PNG regression."""
import os
import uuid
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://fvg-signal-desk.preview.emergentagent.com").rstrip("/")
API = f"{BASE}/api"
CRON_SECRET = "99DSXOV140jvxhei6NiSKFhXT4QOb5aY1AntPO8_PUE"
WEBHOOK_SECRET = "br45BLQtO65Pu7MMfnziMd7H"


@pytest.fixture(scope="module")
def s():
    return requests.Session()


# ---------------- CB payload ----------------
@pytest.mark.parametrize("sym,expected_label", [
    ("USDCAD", "Банк Канады"),
    ("EURGBP", "Банк Англии"),
    ("GBPAUD", "РБА"),
    ("USDJPY", "фиксинг ЕЦБ"),
    ("EURCHF", "фиксинг ЕЦБ"),
    ("EURUSD", "фиксинг ЕЦБ"),
])
def test_cb_label(s, sym, expected_label):
    r = s.get(f"{API}/chart-data/{sym}", params={"tf": "H4"}, timeout=60)
    assert r.status_code == 200, r.text
    j = r.json()
    cb = j.get("cb")
    assert cb is not None, f"cb payload missing for {sym}"
    assert "source" in cb and "label" in cb and "points" in cb
    assert cb["label"] == expected_label, f"expected {expected_label}, got {cb['label']}"
    assert isinstance(cb["points"], list) and len(cb["points"]) > 0
    p0 = cb["points"][0]
    assert "time" in p0 and "value" in p0
    assert isinstance(p0["value"], (int, float))


def test_cb_xauusd_null(s):
    r = s.get(f"{API}/chart-data/XAUUSD", params={"tf": "H4"}, timeout=60)
    assert r.status_code == 200
    assert r.json().get("cb") is None


def test_cb_tf_w(s):
    r = s.get(f"{API}/chart-data/USDCAD", params={"tf": "W"}, timeout=60)
    assert r.status_code == 200
    cb = r.json().get("cb")
    assert cb is not None
    assert cb["label"] == "Банк Канады"


# ---------------- Bank payload ----------------
@pytest.mark.parametrize("sym,expected_banks", [
    ("USDJPY", {"MUFG", "SMBC"}),
    ("GBPJPY", {"MUFG", "SMBC"}),
    ("EURAUD", {"Westpac"}),
])
def test_bank_present(s, sym, expected_banks):
    r = s.get(f"{API}/chart-data/{sym}", params={"tf": "H4"}, timeout=60)
    assert r.status_code == 200, r.text
    bank = r.json().get("bank")
    assert bank is not None, f"bank payload missing for {sym}"
    for key in ("banks", "buy", "sell", "mid"):
        assert key in bank
    banks = set(bank["banks"])
    assert expected_banks.issubset(banks), f"expected {expected_banks} ⊂ {banks}"
    # buy < mid < sell on last point
    buy_v = bank["buy"][-1]["value"]
    mid_v = bank["mid"][-1]["value"]
    sell_v = bank["sell"][-1]["value"]
    assert buy_v < mid_v < sell_v, f"spread order wrong: {buy_v}/{mid_v}/{sell_v}"


def test_bank_eurusd_null(s):
    r = s.get(f"{API}/chart-data/EURUSD", params={"tf": "H4"}, timeout=60)
    assert r.status_code == 200
    assert r.json().get("bank") is None


# ---------------- cron/bank-rates ----------------
def test_cron_no_auth(s):
    r = s.post(f"{API}/cron/bank-rates", json={})
    assert r.status_code == 401


def test_cron_bad_token(s):
    r = s.post(f"{API}/cron/bank-rates", json={}, headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_cron_invalid_json(s):
    r = s.post(f"{API}/cron/bank-rates", data="not-json",
               headers={"Authorization": f"Bearer {CRON_SECRET}", "Content-Type": "application/json"})
    assert r.status_code == 400


def test_cron_accept_and_duplicate(s):
    wid = f"test-{uuid.uuid4()}"
    headers = {"Authorization": f"Bearer {CRON_SECRET}", "X-Webhook-Id": wid}
    r = s.post(f"{API}/cron/bank-rates", json={}, headers=headers)
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"
    r2 = s.post(f"{API}/cron/bank-rates", json={}, headers=headers)
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate"


# ---------------- coverage ----------------
def test_coverage(s):
    r = s.get(f"{API}/bank-rates/coverage", timeout=30)
    assert r.status_code == 200
    j = r.json()
    assert isinstance(j, (dict, list))


# ---------------- Trade PNG regression ----------------
@pytest.mark.parametrize("sym", ["USDJPY", "EURAUD", "XAUUSD"])
def test_trade_chart_png(s, sym):
    r = s.post(f"{API}/demo/signal", json={"symbol": sym, "strategy": "S1"}, timeout=60)
    assert r.status_code == 200, r.text
    tid = r.json().get("trade_id")
    assert tid
    for tf in ("h4", "w1"):
        rr = s.get(f"{API}/trades/{tid}/chart/{tf}", timeout=90)
        assert rr.status_code == 200, f"{sym} {tf}: {rr.status_code} {rr.text[:200]}"
        assert rr.headers.get("content-type", "").startswith("image/png")
        assert len(rr.content) > 1000


# ---------------- Regression: webhook still works ----------------
def test_webhook_secret_regression(s):
    r = s.post(f"{API}/webhook/tradingview", json={"secret": "wrong", "symbol": "EURUSD",
               "strategy": "S1", "event": "setup", "bar_time": 1, "direction": "long",
               "entry": 1.1, "sl": 1.09, "tp": 1.12})
    assert r.status_code == 401
