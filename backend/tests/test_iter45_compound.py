# Iteration 45: «$ с ростом баланса» (compound money) toggle — basis, journal money, heatmap invariance
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    yield ss
    ss.put(f"{BASE_URL}/api/money/compound", json={"on": True}, timeout=60)  # leave ON


def _set(s, on):
    r = s.put(f"{BASE_URL}/api/money/compound", json={"on": on}, timeout=120)
    assert r.status_code == 200, r.text
    assert r.json()["on"] is on
    return r.json()


def _journal(s, extra=""):
    r = s.get(f"{BASE_URL}/api/trades?limit=50&money=true{extra}", timeout=180)
    assert r.status_code == 200, r.text
    return r.json()


# basis endpoint shape
def test_basis(s):
    r = s.get(f"{BASE_URL}/api/money/basis", timeout=60)
    assert r.status_code == 200
    d = r.json()
    for k in ("on", "risk_pct", "deposit", "live"):
        assert k in d
    assert d["live"]["src"] in ("paper", "mt5")
    for k in ("now", "start", "trades"):
        assert isinstance(d["live"][k], (int, float))
    print("basis", d)


# compound OFF -> fixed 100 $
def test_off_fixed(s):
    b = _set(s, False)
    fixed = b["deposit"] * b["risk_pct"] / 100
    rows = _journal(s)
    assert rows
    for t in rows:
        m = t["money"]
        assert m["basis"] == "fixed"
        assert abs(m["risk_usd"] - fixed) < 0.01
        if m["usd_src"] == "calc":
            assert abs(m["sl_usd"] + fixed) < 0.01
    print("fixed risk", fixed, "rows", len(rows))


# compound ON -> live paper basis, backtest bt basis growing
def test_on_growth(s):
    b = _set(s, True)
    rows = _journal(s)
    live = [t for t in rows if t.get("source") != "backtest"]
    for t in live:
        m = t["money"]
        assert m["basis"] == b["live"]["src"]
        if m["usd_src"] == "calc" and t.get("result_r") is not None and m["usd"] is not None:
            assert abs(m["usd"] - t["result_r"] * m["risk_usd"]) <= max(0.05, abs(t["result_r"]) * 0.01)
    print("live risks", sorted({t["money"]["risk_usd"] for t in live})[:10], "n", len(live))
    bt = _journal(s, "&source=backtest")
    assert bt, "no backtest rows"
    for t in bt:
        assert t["money"]["basis"] == "bt"
        m = t["money"]
        if m["usd_src"] == "calc" and t.get("result_r") is not None:
            assert abs(m["usd"] - t["result_r"] * m["risk_usd"]) <= max(0.05, abs(t["result_r"]) * 0.01)
    srt = sorted(bt, key=lambda t: t["setup_time"])
    risks = [t["money"]["risk_usd"] for t in srt]
    print("bt risks oldest->newest", risks[:3], risks[-3:])
    assert len(set(risks)) > 1 or risks[0] != 100, "bt risks look fixed"


# heatmap unaffected by toggle
def test_heatmap_fixed(s):
    out = {}
    for on in (False, True):
        _set(s, on)
        r = s.get(f"{BASE_URL}/api/stats?source=all&as_auto=true", timeout=180)
        assert r.status_code == 200
        out[on] = r.json()
    for on, d in out.items():
        ub = d.get("usd_basis") or (d.get("heatmap") or {}).get("usd_basis")
        print("usd_basis", on, ub)
        if ub:
            assert ub["risk_usd"] == 100
    import json
    hm = lambda d: json.dumps(d.get("heatmap"), sort_keys=True)
    assert hm(out[False]) == hm(out[True]), "heatmap changed with toggle"


# vstrat report compound flag
def test_vstrat_report(s):
    r = s.get(f"{BASE_URL}/api/vstrat/report/1", timeout=120)
    if r.status_code == 404:
        pytest.skip("no report")
    assert r.status_code == 200
    assert r.json()["compound"] is True
