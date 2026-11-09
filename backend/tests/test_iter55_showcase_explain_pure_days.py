# Iter55: showcase == statistics(as_auto) parity, showcase freshness, explain endpoints, pure mode, day history
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
KEYS = ["n", "total_r", "winrate", "pf", "avg_r", "expectancy"]


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip("admin login failed")
    return s


def _close(a, b, tol=0.01):
    return abs((a or 0) - (b or 0)) <= tol


# --- Showcase parity with /api/stats?as_auto=true and /api/atsim
@pytest.mark.parametrize("src", ["all", "backtest", "live"])
def test_showcase_parity(admin, src):
    sc = requests.get(f"{BASE_URL}/api/showcase", params={"source": src}, timeout=120).json()
    st = admin.get(f"{BASE_URL}/api/stats", params={"source": src, "as_auto": "true"}, timeout=120).json()
    assert not sc.get("empty"), sc
    for k in KEYS:
        assert _close(sc["total"][k], st["total"][k]), f"{src} {k}: showcase={sc['total'][k]} stats={st['total'][k]}"
    assert _close(sc["curve"][-1]["r"], st["equity_portfolio"][-1]["equity"]), (sc["curve"][-1], st["equity_portfolio"][-1])
    if src == "live":
        assert sc["balance"] is None
    else:
        sim = admin.get(f"{BASE_URL}/api/atsim", timeout=120).json()
        for k in ["final", "taken", "signals", "max_dd_pct", "return_pct"]:
            assert _close(sc["balance"][k], sim[k]), f"{src} balance {k}: {sc['balance'][k]} vs {sim[k]}"


def test_showcase_public_no_auth():
    r = requests.get(f"{BASE_URL}/api/showcase", params={"source": "backtest"}, timeout=120)
    assert r.status_code == 200
    assert "total" in r.json()


def test_showcase_bad_source():
    assert requests.get(f"{BASE_URL}/api/showcase", params={"source": "manual"}).status_code == 422


# --- Freshness: deposit change reflected immediately
def test_showcase_fresh_after_deposit_change(admin):
    sim0 = admin.get(f"{BASE_URL}/api/atsim", timeout=120).json()
    dep0 = sim0["deposit"]
    try:
        r = admin.put(f"{BASE_URL}/api/atsim", json={"deposit": dep0 * 2}, timeout=120)
        assert r.status_code == 200
        sc = requests.get(f"{BASE_URL}/api/showcase", params={"source": "all"}, timeout=120).json()
        sim = admin.get(f"{BASE_URL}/api/atsim", timeout=120).json()
        assert sc["balance"]["deposit"] == dep0 * 2
        assert _close(sc["balance"]["final"], sim["final"])
        assert not _close(sc["balance"]["final"], sim0["final"], 1)
    finally:
        admin.put(f"{BASE_URL}/api/atsim", json={"deposit": dep0}, timeout=120)
    sc = requests.get(f"{BASE_URL}/api/showcase", params={"source": "all"}, timeout=120).json()
    assert sc["balance"]["deposit"] == dep0
    assert _close(sc["balance"]["final"], sim0["final"])


def test_showcase_fresh_after_max_open_change(admin):
    cfg = admin.get(f"{BASE_URL}/api/autotrade/state").json()["config"]
    mo = cfg["max_open"]
    new = 3 if mo != 3 else 4
    try:
        assert admin.put(f"{BASE_URL}/api/autotrade/config", json={"max_open": new}).status_code == 200
        sc = requests.get(f"{BASE_URL}/api/showcase", params={"source": "backtest"}, timeout=180).json()
        st = admin.get(f"{BASE_URL}/api/stats", params={"source": "backtest", "as_auto": "true"}, timeout=180).json()
        sim = admin.get(f"{BASE_URL}/api/atsim", timeout=180).json()
        assert sc["balance"]["taken"] == sim["taken"]
        assert _close(sc["balance"]["final"], sim["final"])
        assert sc["total"]["n"] == st["total"]["n"]
        assert _close(sc["total"]["total_r"], st["total"]["total_r"])
    finally:
        admin.put(f"{BASE_URL}/api/autotrade/config", json={"max_open": mo})
    assert admin.get(f"{BASE_URL}/api/autotrade/state").json()["config"]["max_open"] == mo


# --- Explain endpoints
def test_explain_system(admin):
    r = admin.get(f"{BASE_URL}/api/explain/system", timeout=60)
    assert r.status_code == 200
    assert isinstance(r.json(), dict) and r.json()


def test_explain_trade_main(admin):
    t = admin.get(f"{BASE_URL}/api/trades", params={"limit": 5}).json()
    closed = [x for x in t if x.get("status") == "closed"] or t
    r = admin.get(f"{BASE_URL}/api/explain/trade/main/{closed[0]['id']}", timeout=60)
    assert r.status_code == 200, r.text
    assert r.json()


def test_explain_trade_unknown(admin):
    assert admin.get(f"{BASE_URL}/api/explain/trade/main/nope-xyz").status_code == 404
    assert admin.get(f"{BASE_URL}/api/explain/trade/bo/nope-xyz").status_code == 404
    assert admin.get(f"{BASE_URL}/api/explain/trade/zzz/nope").status_code == 422


# --- Day history
def test_settings_days_list_and_404(admin):
    d = admin.get(f"{BASE_URL}/api/settings-days", timeout=60).json()["items"]
    assert len(d) >= 1
    assert d[0]["current"] is True
    assert admin.post(f"{BASE_URL}/api/settings-days/1999-01-01/rollback").status_code == 404
    assert admin.post(f"{BASE_URL}/api/settings-days/_meta/rollback").status_code == 404


def test_settings_days_rollback_to_current_day_noop(admin):
    d = admin.get(f"{BASE_URL}/api/settings-days", timeout=60).json()["items"]
    top = d[0]
    assert top["n_vs_current"] == 0
    r = admin.post(f"{BASE_URL}/api/settings-days/{top['day']}/rollback", timeout=60)
    assert r.status_code == 200, r.text
    assert r.json()["changed"] == 0
