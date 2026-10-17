# Breakouts: muted config, mute-bad, weekly preview, 3000-bar history (iteration 17)
import os
import datetime as dt
import pytest
import requests

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
S = requests.Session()


@pytest.fixture(scope="module", autouse=True)
def restore_muted():
    orig = S.get(f"{BASE_URL}/api/breakouts/config").json().get("muted", [])
    yield
    S.put(f"{BASE_URL}/api/breakouts/config", json={"muted": orig})


# config muted field
def test_config_has_muted():
    r = S.get(f"{BASE_URL}/api/breakouts/config")
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d["muted"], list)
    assert isinstance(d["symbols"], list) and d["symbols"]


def test_put_muted_upper_dedup_persist():
    sym = S.get(f"{BASE_URL}/api/breakouts/config").json()["symbols"][0]
    before_syms = S.get(f"{BASE_URL}/api/breakouts/config").json()["symbols"]
    r = S.put(f"{BASE_URL}/api/breakouts/config", json={"muted": [sym.lower(), sym, " " + sym.lower() + " ", ""]})
    assert r.status_code == 200
    assert r.json()["muted"] == [sym.upper()]
    g = S.get(f"{BASE_URL}/api/breakouts/config").json()
    assert g["muted"] == [sym.upper()]
    assert g["symbols"] == before_syms  # symbols untouched
    S.put(f"{BASE_URL}/api/breakouts/config", json={"muted": []})
    assert S.get(f"{BASE_URL}/api/breakouts/config").json()["muted"] == []


# mute-bad
def test_mute_bad_union():
    stats = S.get(f"{BASE_URL}/api/breakouts/stats").json()
    bad = {x["symbol"] for x in stats["by_symbol"] if x["quality"] == "bad"}
    extra = next(x["symbol"] for x in stats["by_symbol"] if x["quality"] != "bad")
    S.put(f"{BASE_URL}/api/breakouts/config", json={"muted": [extra]})
    r = S.post(f"{BASE_URL}/api/breakouts/mute-bad")
    assert r.status_code == 200
    m = r.json()["muted"]
    assert set(m) == bad | {extra}
    assert len(m) == len(set(m))
    # idempotent
    m2 = S.post(f"{BASE_URL}/api/breakouts/mute-bad").json()["muted"]
    assert sorted(m2) == sorted(m)
    assert sorted(S.get(f"{BASE_URL}/api/breakouts/config").json()["muted"]) == sorted(m)


def test_muted_still_in_stats():
    m = S.get(f"{BASE_URL}/api/breakouts/config").json()["muted"]
    stats = S.get(f"{BASE_URL}/api/breakouts/stats").json()
    syms = {x["symbol"] for x in stats["by_symbol"]}
    assert set(m) <= syms


# weekly preview (GET only — never POST)
def test_weekly_preview():
    r = S.get(f"{BASE_URL}/api/breakouts/weekly")
    assert r.status_code == 200
    t = r.json()["text"]
    for s in ["итог недели", "Новых пробоев", "С первым H4 FVG", "Закрыто сделок", "Вы вошли", "Открыто сейчас"]:
        assert s in t, s
    print(t)


def test_weekly_shows_muted():
    m = S.get(f"{BASE_URL}/api/breakouts/config").json()["muted"]
    t = S.get(f"{BASE_URL}/api/breakouts/weekly").json()["text"]
    if m:
        assert "Без сигналов" in t
    S.put(f"{BASE_URL}/api/breakouts/config", json={"muted": []})
    t = S.get(f"{BASE_URL}/api/breakouts/weekly").json()["text"]
    assert "Без сигналов" not in t


# history rebuilt on 3000 H4 bars
def test_history_3000():
    d = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "history"}).json()
    print({k: d[k] for k in d if k not in ("by_symbol", "equity", "by_kind")})
    since = d.get("since")
    assert since
    if isinstance(since, (int, float)):
        y = dt.datetime.utcfromtimestamp(since).year
    else:
        y = int(str(since)[:4]) if str(since)[:4].isdigit() else int("20" + str(since).split(".")[2][:2])
    assert y <= 2024


def test_rebuild_bars_validation():
    r = S.post(f"{BASE_URL}/api/breakouts/rebuild", params={"bars": 100})
    assert r.status_code == 422
