# CFD groups (indices/stocks/commodities) toggles for main engine & W-breakout scanner, per-group stats
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
KEYS = ["indices", "stocks", "commodities"]
SAMPLE = {"indices": ("US500", "OANDA:SPX500USD"), "stocks": ("AAPL", "NASDAQ:AAPL"), "commodities": ("USOIL", "OANDA:WTICOUSD")}
FINAL_BO = {"indices": True, "stocks": False, "commodities": True}


@pytest.fixture(scope="module")
def s():
    ses = requests.Session()
    yield ses
    # restore required final state
    for k in KEYS:
        ses.put(f"{API}/instruments/main/{k}", json={"on": False}, timeout=30)
        ses.put(f"{API}/instruments/bo/{k}", json={"on": FINAL_BO[k]}, timeout=30)


# health
def test_health(s):
    assert s.get(f"{BASE_URL}/api/health", timeout=15).json()["status"] == "ok"


# instruments state shape
def test_instruments_state(s):
    d = s.get(f"{API}/instruments", timeout=30).json()
    assert set(d["groups"]) == set(KEYS)
    assert len(d["groups"]["indices"]["items"]) == 12
    assert len(d["groups"]["stocks"]["items"]) == 20
    assert len(d["groups"]["commodities"]["items"]) == 7
    for k in KEYS:
        assert isinstance(d["main"][k], bool) and isinstance(d["bo"][k], bool)
    assert isinstance(d["backtest_running"], bool) and isinstance(d["bo_rebuilding"], bool)


# main toggles affect settings pairs, no backtest triggered
@pytest.mark.parametrize("k", KEYS)
def test_main_toggle(s, k):
    sym = SAMPLE[k][0]
    r = s.put(f"{API}/instruments/main/{k}", json={"on": True}, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["main"][k] is True
    assert d["backtest_running"] is False, "backtest should not start (history exists)"
    pairs = s.get(f"{API}/settings", timeout=30).json()["pairs"]
    assert sym in pairs
    r = s.put(f"{API}/instruments/main/{k}", json={"on": False}, timeout=30)
    assert r.json()["main"][k] is False
    assert sym not in s.get(f"{API}/settings", timeout=30).json()["pairs"]


# bo toggles affect breakout config symbols
@pytest.mark.parametrize("k", KEYS)
def test_bo_toggle(s, k):
    tvsym = SAMPLE[k][1]
    d = s.put(f"{API}/instruments/bo/{k}", json={"on": True}, timeout=30).json()
    assert d["bo"][k] is True
    assert d["bo_rebuilding"] is False, "rebuild should not start (history exists)"
    assert tvsym in s.get(f"{API}/breakouts/config", timeout=30).json()["symbols"]
    d = s.put(f"{API}/instruments/bo/{k}", json={"on": False}, timeout=30).json()
    assert d["bo"][k] is False
    assert tvsym not in s.get(f"{API}/breakouts/config", timeout=30).json()["symbols"]


def test_invalid_group(s):
    assert s.put(f"{API}/instruments/main/crypto", json={"on": True}, timeout=30).status_code == 422
    assert s.put(f"{API}/instruments/xx/indices", json={"on": True}, timeout=30).status_code == 422


# stats by_group & group filter
def test_stats_by_group(s):
    d = s.get(f"{API}/stats", params={"source": "backtest"}, timeout=60).json()
    for g in ["forex"] + KEYS:
        assert g in d["by_group"], g
        assert "total_r" in d["by_group"][g] and "n" in d["by_group"][g]


def test_stats_group_filter(s):
    s.put(f"{API}/instruments/main/indices", json={"on": True}, timeout=30)
    try:
        all_ = s.get(f"{API}/stats", params={"source": "backtest"}, timeout=60).json()
        d = s.get(f"{API}/stats", params={"source": "backtest", "group": "indices"}, timeout=60).json()
        assert d["pairs"] and all(p in [i["symbol"] for i in s.get(f"{API}/instruments").json()["groups"]["indices"]["items"]] for p in d["pairs"])
        bg = all_["by_group"]["indices"]
        tot = d.get("totals") or d.get("summary") or d
        print("group totals keys:", list(d.keys())[:20])
        n = tot.get("n", tot.get("trades"))
        if n is not None:
            assert n == bg["n"], (n, bg["n"])
    finally:
        s.put(f"{API}/instruments/main/indices", json={"on": False}, timeout=30)


def test_bo_stats_by_group(s):
    d = s.get(f"{API}/breakouts/stats", timeout=60).json()
    assert "by_group" in d
    for g in ["indices", "commodities"]:
        assert g in d["by_group"], d["by_group"].keys()


# charts for CFD
def test_chart_data_us500(s):
    r = s.get(f"{API}/chart-data/US500", params={"tf": "H4"}, timeout=90)
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    c = d.get("candles") if isinstance(d, dict) else d
    assert c and len(c) > 10


def test_live_bar_aapl(s):
    r = s.get(f"{API}/live-bar/AAPL", params={"tf": "H4"}, timeout=90)
    assert r.status_code == 200, r.text[:300]
    assert r.json()


# PUT /settings with CFD symbols must not persist them in base pairs
def test_settings_pairs_strip_cfd(s):
    cur = s.get(f"{API}/settings", timeout=30).json()
    base = cur.get("base_pairs") or cur["pairs"]
    try:
        r = s.put(f"{API}/settings", json={"pairs": base + ["US500"]}, timeout=30)
        assert r.status_code == 200
        assert "US500" not in r.json()["pairs"]
        assert "US500" not in s.get(f"{API}/settings", timeout=30).json()["pairs"]
    finally:
        s.put(f"{API}/settings", json={"pairs": base}, timeout=30)
