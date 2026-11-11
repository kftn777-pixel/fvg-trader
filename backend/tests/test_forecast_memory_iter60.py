# Iteration 60: «Прогноз» (forecast) and «Память системы» (memory) API regression
import os
import time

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
    return ss


@pytest.fixture(scope="module")
def created_ids():
    return []


@pytest.fixture(scope="module", autouse=True)
def cleanup(s, created_ids):
    yield
    for i in created_ids:
        s.delete(f"{BASE_URL}/api/memory/{i}", timeout=30)


def _wait_idle(s, h, limit=240):
    t0 = time.time()
    while time.time() - t0 < limit:
        d = s.get(f"{BASE_URL}/api/forecast", params={"horizon": h}, timeout=60).json()
        if not d["busy"]:
            return d
        time.sleep(4)
    raise AssertionError("forecast still busy")


# Forecast: refresh flow (busy → 409 → doc.at updated)
@pytest.mark.parametrize("h", ["day", "week"])
def test_forecast_refresh(s, h):
    d0 = _wait_idle(s, h)
    at0 = (d0.get("doc") or {}).get("at")
    r = s.post(f"{BASE_URL}/api/forecast/refresh", json={"horizon": h}, timeout=30)
    assert r.status_code == 200 and r.json() == {"started": True}
    r2 = s.post(f"{BASE_URL}/api/forecast/refresh", json={"horizon": h}, timeout=30)
    busy = s.get(f"{BASE_URL}/api/forecast", params={"horizon": h}, timeout=60).json()["busy"]
    if busy:
        assert r2.status_code == 409, r2.text
    d = _wait_idle(s, h)
    assert d["doc"] and d["doc"]["at"] != at0
    assert d["doc"]["horizon"] == h


# Forecast: GET structure of items
@pytest.mark.parametrize("h", ["day", "week"])
def test_forecast_items(s, h):
    d = s.get(f"{BASE_URL}/api/forecast", params={"horizon": h}, timeout=60).json()
    assert set(d) >= {"doc", "report", "busy"}
    doc = d["doc"]
    assert doc and doc["items"], "no items"
    assert len(doc["items"]) >= 1  # iter61: scope = open positions + limits only (3 pairs now)
    opened = doc["open"]
    for it in doc["items"]:
        for k in ("symbol", "bias", "p", "predictor", "pred_acc", "learned", "range", "vol", "levels", "news", "positions", "bright", "strict", "open"):
            assert k in it, (it["symbol"], k)
        assert it["bias"] in ("up", "down", "flat")
        assert 0 <= it["p"] <= 100
        lo, hi = it["range"]
        assert lo < it["price"] < hi, (it["symbol"], lo, it["price"], hi)
        assert set(it["levels"]) >= {"prev_h", "prev_l", "fvg_up", "fvg_dn"}
        assert isinstance(it["strict"], list) and it["strict"] and isinstance(it["bright"], str)
        assert it["open"] == (it["symbol"] in opened)
        if it["open"]:
            assert it["positions"], it["symbol"]
        for name, v in it["learned"].items():
            assert len(v) == 2
        if it["bias"] != "flat":
            assert it["predictor"] in it["learned"]
        else:
            assert it["predictor"] is None and it["p"] == 50
    assert [i["symbol"] for i in doc["items"][:len(opened)]] == opened[:len(doc["items"])] or set(opened) <= {i["symbol"] for i in doc["items"]}


def test_forecast_report(s):
    rep = s.get(f"{BASE_URL}/api/forecast", timeout=60).json()["report"]
    for h in ("day", "week"):
        r = rep[h]
        for k in ("dir", "dir_n", "range", "range_n", "with_r", "against_r", "by_pair", "by_predictor", "calibration", "last"):
            assert k in r
        assert [c["bucket"] for c in r["calibration"]] == ["50–55%", "55–60%", "60%+"]


def test_forecast_bad_horizon(s):
    assert s.get(f"{BASE_URL}/api/forecast", params={"horizon": "month"}, timeout=30).status_code == 422
    assert s.post(f"{BASE_URL}/api/forecast/refresh", json={"horizon": "x"}, timeout=30).status_code == 422


# Memory CRUD
def test_memory_crud(s, created_ids):
    r = s.post(f"{BASE_URL}/api/memory", json={"text": "TEST_ не держать NGAS через выходные"}, timeout=30)
    assert r.status_code == 200, r.text
    it = r.json()["item"]
    created_ids.append(it["id"])
    assert it["kind"] == "user" and it["text"].startswith("TEST_")
    lst = s.get(f"{BASE_URL}/api/memory", timeout=30).json()
    assert any(x["id"] == it["id"] and x["kind"] == "user" for x in lst["items"])
    assert set(lst) >= {"items", "topics", "ai_at", "slots"}
    assert s.delete(f"{BASE_URL}/api/memory/{it['id']}", timeout=30).status_code == 200
    created_ids.remove(it["id"])
    assert not any(x["id"] == it["id"] for x in s.get(f"{BASE_URL}/api/memory", timeout=30).json()["items"])
    assert s.delete(f"{BASE_URL}/api/memory/{it['id']}", timeout=30).status_code == 404


def test_memory_validation(s):
    assert s.post(f"{BASE_URL}/api/memory", json={"text": "abc"}, timeout=30).status_code == 422
    assert s.post(f"{BASE_URL}/api/memory", json={"text": "     "}, timeout=30).status_code in (400, 422)
    assert s.post(f"{BASE_URL}/api/memory", json={"text": "x" * 401}, timeout=30).status_code == 422


def test_memory_ai_lessons(s):
    lst = s.get(f"{BASE_URL}/api/memory", timeout=30).json()
    ai = [x for x in lst["items"] if x["kind"] == "ai"]
    assert len(ai) >= 20
    assert lst["ai_at"]


def test_memory_learn(s):
    r = s.post(f"{BASE_URL}/api/memory/learn", timeout=120)
    assert r.status_code == 200
    n = r.json()["n"]
    assert isinstance(n, int) and n > 0
    auto = [x for x in s.get(f"{BASE_URL}/api/memory", timeout=30).json()["items"] if x["kind"] == "auto"]
    assert len(auto) == n


# Guests: read-only
def test_guest_cannot_write():
    g = requests.Session()
    assert g.post(f"{BASE_URL}/api/memory", json={"text": "TEST_ guest note"}, timeout=30).status_code == 401
    assert g.delete(f"{BASE_URL}/api/memory/whatever", timeout=30).status_code == 401
    assert g.post(f"{BASE_URL}/api/memory/learn", timeout=30).status_code == 401
    assert g.post(f"{BASE_URL}/api/forecast/refresh", json={"horizon": "day"}, timeout=30).status_code == 401
