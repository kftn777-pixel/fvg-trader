# «После тейка» (post-take move) — /api/self/post-tp, refresh, /api/positions/open post field
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ROW_KEYS = {"n", "p_grp", "avg_post", "med_post", "avg_post_grp", "ret_pct", "ret_depth", "entry_pct", "c5", "rr", "hold", "low", "advice", "text"}


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"})
    if r.status_code != 200:
        pytest.skip("login failed")
    return ss


@pytest.fixture(scope="module")
def rep(s):
    for _ in range(30):
        r = s.get(f"{BASE_URL}/api/self/post-tp", timeout=60)
        assert r.status_code == 200
        d = r.json()
        if d["model"]:
            return d
        time.sleep(5)
    pytest.fail("model never built")


def _check_row(r):
    assert ROW_KEYS <= set(r), ROW_KEYS - set(r)
    assert 0 <= r["p_grp"] <= 100 and 0 <= r["ret_pct"] <= 100 and 0 <= r["entry_pct"] <= 100
    assert r["low"] == (r["n"] < 8)
    assert r["advice"] in ("hold", "close")
    if r["advice"] == "hold":
        assert not r["low"] and r["hold"] and r["hold"]["gain"] >= 0.1
    if r["hold"]:
        h = r["hold"]
        assert abs(h["hit"] + h["be"] + h["rest"] - 100) <= 2
        # x = round(mean,1), avg_post = round(mean,2) → may differ by ≤0.05 (3.0549 → 3.1 / 3.05)
        assert abs(h["x"] - r["avg_post"]) <= 0.0501, (h["x"], r["avg_post"])
    else:
        assert round(r["avg_post"], 1) < 0.3
    assert r["med_post"] >= 0 and r["avg_post"] >= 0
    if r["avg_post_grp"] is not None:
        assert r["avg_post_grp"] >= 1.0
    assert isinstance(r["text"], str) and "Вывод:" in r["text"]
    assert ("держать" in r["text"].split("Вывод:")[1]) == (r["advice"] == "hold")


class TestReport:
    def test_shape(self, rep):
        m = rep["model"]
        for k in ("at", "n", "all", "pairs", "strategies", "combos"):
            assert k in m
        assert "running" in rep["job"]
        assert m["n"] > 0 and m["all"]["n"] == m["n"]

    def test_rows_consistency(self, rep):
        m = rep["model"]
        _check_row(m["all"])
        for lvl in ("pairs", "strategies", "combos"):
            assert m[lvl], lvl
            for r in m[lvl]:
                _check_row(r)

    def test_sorted(self, rep):
        for lvl in ("pairs", "strategies", "combos"):
            keys = [(r["low"], -r["p_grp"], -r["n"]) for r in rep["model"][lvl]]
            assert keys == sorted(keys), lvl

    def test_pair_n_sums(self, rep):
        m = rep["model"]
        assert sum(r["n"] for r in m["pairs"]) == m["n"]
        assert sum(r["n"] for r in m["strategies"]) == m["n"]
        assert sum(r["n"] for r in m["combos"]) == m["n"]


class TestOpenPositions:
    def test_post_field(self, s, rep):
        r = s.get(f"{BASE_URL}/api/positions/open", timeout=90)
        assert r.status_code == 200
        rows = r.json()["rows"]
        withp = [x for x in rows if x.get("post")]
        print("open rows", len(rows), "with post", len(withp))
        for x in rows:
            p = x.get("post")
            print(x["symbol"], x["strategy"], x["direction"], p and (p["level"], p["n"], p["p_grp"], p["advice"], p["target"]))
            if not p:
                continue
            assert p["level"] in ("combo", "pair", "kind_st", "kind", "all")
            assert p["n"] >= 8 and p["level_ru"]
            assert p["be_stop"] == x["entry"]
            if p["hold"] and x["tp"]:
                assert p["target"] is not None
                sg = 1 if x["direction"] == "long" else -1
                # target is further than tp in trade direction
                assert (p["target"] - x["tp"]) * sg > 0


class TestRefresh:
    def test_refresh(self, s, rep):
        at0 = rep["model"]["at"]
        r1 = s.post(f"{BASE_URL}/api/self/post-tp/refresh").json()
        r2 = s.post(f"{BASE_URL}/api/self/post-tp/refresh").json()
        print(r1, r2)
        assert r1["started"] is True and r1["job"]["running"] is True
        assert r2["started"] is False
        for _ in range(40):
            time.sleep(5)
            d = s.get(f"{BASE_URL}/api/self/post-tp", timeout=60).json()
            if not d["job"]["running"]:
                break
        assert d["job"]["error"] is None
        assert d["model"]["at"] != at0
