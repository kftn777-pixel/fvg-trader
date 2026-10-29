# Iteration 44: margin guard (skip/close/replace), price store, stats as_auto guard overrides, datasync fingerprint/export
import gzip
import json
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
RESTORE = {"on": True, "lev": 100, "mc": 100, "manual": False, "guard": False, "guard_pct": 30, "guard_mode": "close"}


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("access_token") or r.json().get("token")
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    yield ss
    ss.put(f"{BASE_URL}/api/atsim/margin", json=RESTORE, timeout=120)


def put(s, **kw):
    r = s.put(f"{BASE_URL}/api/atsim/margin", json={**RESTORE, **kw}, timeout=120)
    return r


# GET /api/atsim structure
def test_get_atsim_structure(s):
    r = s.get(f"{BASE_URL}/api/atsim", timeout=120)
    assert r.status_code == 200
    m = r.json()["margin"]
    for k in ("manual", "guard", "guard_pct", "guard_mode", "mt5_lev", "mt5_mc"):
        assert k in m["cfg"], k
    for k in ("on", "mode", "mode_ru", "pct", "skipped", "skipped_r", "closed", "replaced", "r_closed", "r_held", "pnl_closed", "rows"):
        assert k in m["guard"], k
    p = m["prices"]
    assert p is not None
    for k in ("symbols", "covered", "loading", "left", "failed"):
        assert k in p
    print("prices", p)


# Validation
@pytest.mark.parametrize("body", [{"guard_pct": 0}, {"guard_pct": 96}, {"guard_mode": "foo"}])
def test_validation(s, body):
    assert put(s, **body).status_code == 422


# Guard off
def test_guard_off(s):
    r = put(s, guard=False)
    assert r.status_code == 200
    d = r.json()
    assert d["margin"]["guard"]["on"] is False
    assert d["reasons"]["margin_guard"]["n"] == 0
    assert d["margin"]["guard"]["closed"] == 0 and d["margin"]["guard"]["replaced"] == 0


# Skip mode
def test_skip(s):
    d = put(s, guard=True, guard_mode="skip", guard_pct=30).json()
    g = d["margin"]["guard"]
    print("skip", {k: g[k] for k in g if k != "rows"}, "min", d["margin"]["min"])
    assert g["on"] is True and g["mode"] == "skip"
    assert g["skipped"] > 0
    assert d["reasons"]["margin_guard"]["n"] == g["skipped"]
    assert g["closed"] == 0 and g["replaced"] == 0
    assert any(x["reason"] == "margin_guard" for x in d["skipped"])


# Close mode
def test_close(s):
    d = put(s, guard=True, guard_mode="close", guard_pct=30).json()
    g = d["margin"]["guard"]
    print("close", {k: g[k] for k in g if k != "rows"}, "min", d["margin"]["min"], g["rows"][:3])
    assert g["closed"] >= 0 and g["replaced"] == 0
    for x in g["rows"]:
        assert x["by"] == "close"
        for k in ("r", "r0", "score", "dist"):
            assert k in x


# Replace mode
def test_replace(s):
    d = put(s, guard=True, guard_mode="replace", guard_pct=30).json()
    g = d["margin"]["guard"]
    print("replace", {k: g[k] for k in g if k != "rows"}, "min", d["margin"]["min"])
    assert g["replaced"] > 0
    assert any(x["by"] == "replace" for x in g["rows"])


# Determinism
def test_determinism(s):
    a = put(s, guard=True, guard_mode="replace", guard_pct=25).json()
    b = put(s, guard=True, guard_mode="replace", guard_pct=25).json()
    for k in ("final", "max_dd_pct", "taken"):
        assert a[k] == b[k], k
    assert a["margin"]["min"] == b["margin"]["min"]


# Stats as_auto + trades guard_r0
def test_stats_trades_guard(s):
    put(s, guard=True, guard_mode="close", guard_pct=30)
    r = s.get(f"{BASE_URL}/api/stats", params={"source": "all", "as_auto": "true"}, timeout=120)
    assert r.status_code == 200
    at = s.get(f"{BASE_URL}/api/atsim", timeout=120).json()
    rows = at["margin"]["guard"]["rows"]
    print("close rows", rows)
    r = s.get(f"{BASE_URL}/api/stats/trades", params={"source": "all", "as_auto": "true", "symbol": "EURUSD", "strategy": "R-A", "size": 200}, timeout=120)
    assert r.status_code == 200
    items = r.json().get("items") or r.json().get("trades") or []
    g = [t for t in items if "guard_r0" in t]
    print("guarded trades", [(t["setup_time"], t["guard_r0"], t["result_r"]) for t in g])
    eur = [x for x in rows if x["symbol"] == "EURUSD" and x["kind"] == "R-A"]
    if eur:
        assert len(g) >= 1
        assert any(abs(t["result_r"] - eur[0]["r"]) < 1e-6 for t in g)


# Sync status / export
def test_sync_status(s):
    put(s)
    r = s.get(f"{BASE_URL}/api/sync/status", timeout=120)
    assert r.status_code == 200
    d = r.json()
    txt = json.dumps(d, ensure_ascii=False)
    bt = d["fingerprint"]["bt"]
    for k in ("final", "max_dd_pct", "taken", "signals", "margin_min", "lev", "mc", "guard"):
        assert k in bt
    assert "prices" in txt and "Цены H4 для бэктеста маржи" in txt
    print("bt", bt)


def test_sync_export(s):
    r = s.get(f"{BASE_URL}/api/sync/export", timeout=300)
    assert r.status_code == 200
    raw = r.content
    try:
        raw = gzip.decompress(raw)
    except OSError:
        pass
    d = json.loads(raw)
    parts = d.get("parts", d)
    assert "bt_prices" in parts and len(parts["bt_prices"]) > 0
    st = parts["@settings"][0]
    print("settings keys", [k for k in ("bt_margin", "bt_deposit", "bt_vision", "exec_costs") if k in st])
    assert "bt_margin" in st
