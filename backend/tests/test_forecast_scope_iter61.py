"""Iteration 61: forecast scope = open positions + limit orders, business wording (no jokes), localisation, limits[]."""
import os
import re

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
JOKES = ["звёзд", "звезд", "тучи", "медвед", "быки правят", "берегитесь", "светил", "буря", "сорваться с цепи", "дремлет"]
EN = re.compile(r"\b(long|short|close|hold)\b", re.I)


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"})
    if r.status_code != 200:
        pytest.skip("login failed")
    return ss


def _all_text(doc):
    out = [doc["summary"]["bright"], doc["summary"]["strict"]]
    for it in doc["items"]:
        out.append(it["bright"])
        out += it["strict"]
    return out


@pytest.mark.parametrize("h", ["day", "week"])
def test_scope_positions_only(s, h):
    r = s.get(f"{BASE_URL}/api/forecast", params={"horizon": h})
    assert r.status_code == 200
    doc = r.json()["doc"]
    assert doc, "no doc"
    print(h, doc["scope"], doc.get("open"), doc.get("limits"), [(i["symbol"], i.get("open"), i.get("limit")) for i in doc["items"]])
    assert doc["scope"] == "positions"
    assert set(doc["open"]) >= {"NGAS", "GBPCAD"}
    assert "GBPUSD" in doc["limits"]
    allowed = set(doc["open"]) | set(doc["limits"])
    syms = {i["symbol"] for i in doc["items"]}
    assert syms <= allowed
    for it in doc["items"]:
        assert it.get("open") or it.get("limit")
        assert it["open"] == (it["symbol"] in doc["open"])
        assert it["limit"] == (it["symbol"] in doc["limits"])
    assert doc["summary"]["bright"].startswith("Пар в прогнозе:")


@pytest.mark.parametrize("h", ["day", "week"])
def test_no_jokes_and_localised(s, h):
    doc = s.get(f"{BASE_URL}/api/forecast", params={"horizon": h}).json()["doc"]
    for t in _all_text(doc):
        low = t.lower()
        for j in JOKES:
            assert j not in low, f"joke '{j}' in: {t}"
    for it in doc["items"]:
        assert re.search(r"Перевес у (покупателей|продавцов)|Явного перевеса нет", it["bright"]), it["bright"]
        assert "волатильность" in it["bright"]
        for t in [it["bright"]] + it["strict"]:
            if t.startswith("Позиция") or t.startswith("Лимит") or "Позиция" in t or "Лимит" in t:
                assert not EN.search(re.sub(r"<[^>]+>", "", t)), f"english word in: {t}"


@pytest.mark.parametrize("h", ["day", "week"])
def test_limit_items(s, h):
    doc = s.get(f"{BASE_URL}/api/forecast", params={"horizon": h}).json()["doc"]
    g = [i for i in doc["items"] if i["symbol"] == "GBPUSD"]
    assert g, "GBPUSD missing"
    it = g[0]
    assert it["limit"] is True and it["limits"]
    for lm in it["limits"]:
        for k in ("strategy", "direction", "entry", "sl", "tp", "in_range", "dist_atr", "p_tp"):
            assert k in lm, k
        assert isinstance(lm["in_range"], bool)
    assert re.search(r"Лимит \S+ (лонг|шорт) по [\d.]+:", it["bright"]), it["bright"]
    assert any(x.startswith("Лимит") and "вход" in x for x in it["strict"])


def test_day_news_today_only(s):
    doc = s.get(f"{BASE_URL}/api/forecast", params={"horizon": "day"}).json()["doc"]
    from datetime import datetime, timedelta, timezone
    msk = timezone(timedelta(hours=3))
    for it in doc["items"]:
        for e in it["news"]:
            d = datetime.fromisoformat(e["at"].replace("Z", "+00:00")).astimezone(msk).date().isoformat()
            assert d == doc["date"], f"{it['symbol']} news {e} not on {doc['date']}"
