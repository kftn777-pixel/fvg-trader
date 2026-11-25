# MT5 review («Результаты → MT5 и ручные») API + replay unit tests
import os
import re
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _base():
    u = os.environ.get("REACT_APP_BACKEND_URL")
    if not u:
        for line in open("/app/frontend/.env"):
            if line.startswith("REACT_APP_BACKEND_URL="):
                u = line.split("=", 1)[1].strip()
    return u.rstrip("/")


BASE_URL = _base()
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("access_token") or r.json().get("token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def data(admin):
    r = admin.get(f"{BASE_URL}/api/results/mt5", params={"fresh": "true"}, timeout=120)
    assert r.status_code == 200, r.text[:300]
    return r.json()


# guest gets 403 in Russian
def test_guest_403():
    r = requests.get(f"{BASE_URL}/api/results/mt5", timeout=30)
    assert r.status_code in (401, 403), r.status_code
    print(r.status_code, r.text)
    if r.status_code == 403:
        assert re.search("[а-яА-Я]", r.json().get("detail", ""))


def test_shape(data):
    for k in ("account", "total", "by_reason", "by", "execution", "manual", "skipped", "r_usd", "advice"):
        assert k in data
    for k in ("balance", "equity", "account", "server", "currency", "start", "growth_pct"):
        assert k in data["account"]
    for k in ("n", "profit", "r", "winrate", "avg_r", "pf"):
        assert k in data["total"]
    assert set(data["by"]) == {"symbol", "strategy", "hour", "weekday", "direction"}
    for k in ("slip_avg", "div_n", "div_avg", "worst", "rejects"):
        assert k in data["execution"]
    for k in ("n", "resolved", "manual_r", "auto_r", "delta", "early_tp", "saved_sl", "in_mt5", "rows"):
        assert k in data["manual"]
    for k in ("n", "closed", "r", "by"):
        assert k in data["skipped"]


def test_account_consistency(data):
    a, t = data["account"], data["total"]
    assert a["balance"] is not None
    assert abs(a["start"] - (a["balance"] - t["profit"])) < 0.02
    assert abs(a["growth_pct"] - round(100 * t["profit"] / a["start"], 2)) < 0.02


def test_reasons_and_slices_sum(data):
    t = data["total"]
    allowed = {"тейк", "стоп", "вручную", "командой приложения", "стоп-аут", "без отчёта"}
    assert {r["key"] for r in data["by_reason"]} <= allowed
    assert sum(r["n"] for r in data["by_reason"]) == t["n"]
    for sl, rows in data["by"].items():
        assert sum(r["n"] for r in rows) == t["n"], sl
        assert abs(sum(r["profit"] for r in rows) - t["profit"]) < 0.1, sl
    assert [r["key"] for r in data["by"]["direction"]] == sorted([r["key"] for r in data["by"]["direction"]], key=["long", "short"].index)


def test_manual_consistency(data):
    m = data["manual"]
    res = [x for x in m["rows"] if x["auto"] in ("tp", "sl", "be")]
    for x in m["rows"]:
        assert x["auto"] in ("tp", "sl", "be", "open", None)
        if x["auto_r"] is not None:
            assert abs(x["delta"] - round(x["manual_r"] - x["auto_r"], 2)) < 0.02
    if m["n"] <= 200:
        assert len(m["rows"]) == m["n"]
        assert m["resolved"] == len(res)
        assert abs(m["manual_r"] - sum(x["manual_r"] for x in res)) < 0.05
        assert abs(m["auto_r"] - sum(x["auto_r"] for x in res)) < 0.05
        assert abs(m["delta"] - (m["manual_r"] - m["auto_r"])) < 0.05
        assert m["in_mt5"] == sum(1 for x in m["rows"] if x["where"] == "MT5")


def test_advice_sorted_russian(data):
    adv = data["advice"]
    assert adv, "no advice"
    gains = [a["gain_r"] for a in adv]
    assert gains == sorted(gains, reverse=True)
    for a in adv:
        assert re.search("[а-яА-Я]", a["text"])
        if data["r_usd"] and a["gain_r"]:
            assert abs(a["gain_usd"] - round(a["gain_r"] * data["r_usd"], 2)) < 0.02
        # bad plurals
        assert not re.search(r"\b1 сделок\b|\b1 сигналов\b|\b(2|3|4) сделок\b|\b(5|6|7|8|9) сделки\b", a["text"]), a["text"]


def test_skipped(data):
    s = data["skipped"]
    assert sum(b["n"] for b in s["by"]) == s["n"]
    assert abs(sum(b["r"] for b in s["by"]) - s["r"]) < 0.05


def test_cached_vs_fresh(admin, data):
    r = admin.get(f"{BASE_URL}/api/results/mt5", timeout=60)
    assert r.status_code == 200
    assert r.json()["total"] == data["total"]


# _replay unit: SL hit before TP for long; short symmetric; be move
def test_replay_unit():
    from mt5review import _replay
    t = {"direction": "long", "entry": 1.0, "sl": 0.99, "tp": 1.02, "closed_time": "2025-01-01T00:00:00+00:00"}
    base = 1735689600
    bars = [{"t": base - 100, "h": 1.5, "l": 0.5, "c": 1}, {"t": base + 100, "h": 1.01, "l": 0.989, "c": 1}, {"t": base + 200, "h": 1.03, "l": 1.0, "c": 1}]
    r = _replay(t, bars, [b["t"] for b in bars], None)
    assert r["outcome"] == "sl" and r["r"] == -1.0
    bars2 = [{"t": base + 100, "h": 1.021, "l": 0.995, "c": 1}]
    assert _replay(t, bars2, [base + 100], None)["outcome"] == "tp"
    both = [{"t": base + 100, "h": 1.03, "l": 0.98, "c": 1}]
    assert _replay(t, both, [base + 100], None)["outcome"] == "sl"
    be = [{"t": base + 100, "h": 1.011, "l": 0.995, "c": 1}, {"t": base + 200, "h": 1.005, "l": 0.999, "c": 1}]
    assert _replay(t, be, [base + 100, base + 200], 1.0)["outcome"] == "be"
    ts = {"direction": "short", "entry": 1.0, "sl": 1.01, "tp": 0.98, "closed_time": t["closed_time"]}
    assert _replay(ts, [{"t": base + 100, "h": 1.011, "l": 0.99, "c": 1}], [base + 100], None)["outcome"] == "sl"
    assert _replay(ts, [{"t": base + 100, "h": 1.005, "l": 0.979, "c": 1}], [base + 100], None)["outcome"] == "tp"
    op = _replay(t, [{"t": base + 100, "h": 1.01, "l": 0.995, "c": 1.005}], [base + 100], None)
    assert op["outcome"] == "open" and op["r"] == 0.5


def test_plural():
    from mt5review import _pl
    assert _pl(1, "сделка", "сделки", "сделок") == "1 сделка"
    assert _pl(3, "сделка", "сделки", "сделок") == "3 сделки"
    assert _pl(11, "сделка", "сделки", "сделок") == "11 сделок"
    assert _pl(21, "сделка", "сделки", "сделок") == "21 сделка"
    assert _pl(25, "сделка", "сделки", "сделок") == "25 сделок"


def test_open_positions_excludes_manual(admin, data):
    r = admin.get(f"{BASE_URL}/api/positions/open", timeout=60)
    assert r.status_code == 200
    body = r.text
    ids = [x["id"] for x in data["manual"]["rows"] if x["where"] == "MT5"]
    leaked = [i for i in ids if i in body]
    assert not leaked, leaked
