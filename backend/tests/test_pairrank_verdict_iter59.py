# Iter59: pair rating (GET /api/pairrank), Terminal ranks + verdict (open/pending positions)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}


@pytest.fixture(scope="module")
def s():
    ses = requests.Session()
    r = ses.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip("login failed")
    return ses


@pytest.fixture(scope="module")
def pr(s):
    r = s.get(f"{BASE_URL}/api/pairrank", timeout=180)
    assert r.status_code == 200, r.text[:300]
    return r.json()


@pytest.fixture(scope="module")
def openp(s):
    r = s.get(f"{BASE_URL}/api/positions/open", timeout=180)
    assert r.status_code == 200, r.text[:300]
    return r.json()


@pytest.fixture(scope="module")
def pend(s):
    r = s.get(f"{BASE_URL}/api/positions/pending", timeout=180)
    assert r.status_code == 200, r.text[:300]
    return r.json()


PAIR_KEYS = ["symbol", "n", "total_r", "avg_r", "total_usd", "avg_usd", "wr", "months", "pos_months", "std_r", "max_ls"]


# --- pairrank structure
class TestPairRank:
    def test_shape(self, pr):
        assert isinstance(pr["pairs"], list) and len(pr["pairs"]) > 0
        assert isinstance(pr["combos"], list) and len(pr["combos"]) > 0
        assert pr["min_n"] == 10
        for p in pr["pairs"]:
            for k in PAIR_KEYS:
                assert k in p, (k, p["symbol"])
        for c in pr["combos"]:
            assert "strategy" in c
            for k in PAIR_KEYS:
                assert k in c

    def test_no_colon_symbols(self, pr):
        bad = [p["symbol"] for p in pr["pairs"] if ":" in p["symbol"]] + [c["symbol"] for c in pr["combos"] if ":" in c["symbol"]]
        assert not bad, bad

    def test_unique_symbols(self, pr):
        syms = [p["symbol"] for p in pr["pairs"]]
        assert len(syms) == len(set(syms))
        keys = [(c["symbol"], c["strategy"]) for c in pr["combos"]]
        assert len(keys) == len(set(keys))

    @pytest.mark.parametrize("which", ["pairs", "combos"])
    def test_stars_and_places(self, pr, which):
        rows = pr[which]
        ranked = [x for x in rows if x["n"] >= 10]
        for x in rows:
            if x["n"] < 10:
                assert x.get("place") is None and x.get("stars") is None, x
        for x in ranked:
            assert x["place"] >= 1 and x["of"] == len(ranked)
            assert 1 <= x["stars"] <= 5 and (x["stars"] * 2) == int(x["stars"] * 2)
            assert 0 <= x["score"] <= 100
            if x["total_r"] <= 0:
                assert x["stars"] <= 2, x
        places = sorted(x["place"] for x in ranked)
        assert places == list(range(1, len(ranked) + 1)), "places not unique 1..N"
        # higher score => better (lower) place
        srt = sorted(ranked, key=lambda x: x["place"])
        for a, b in zip(srt, srt[1:]):
            assert a["score"] >= b["score"]

    def test_stab_fields(self, pr):
        ranked = [x for x in pr["pairs"] if x["n"] >= 10]
        assert all("stab_place" in x and "stab" in x for x in ranked)
        assert sorted(x["stab_place"] for x in ranked) == list(range(1, len(ranked) + 1))
        for x in pr["pairs"]:
            assert 0 <= x["pos_months"] <= 100 and x["months"] >= 1
        has_inst = [x for x in pr["pairs"] if "rev_pct" in x]
        print("pairs with inst stats:", len(has_inst), "of", len(pr["pairs"]))
        if pr.get("advisor_model"):
            assert has_inst
            for x in has_inst:
                assert "acc_tp" in x and "loss_pct" in x

    def test_combo_sum_matches_pair(self, pr):
        # sum of combo n per symbol == pair n
        from collections import Counter
        cn = Counter()
        for c in pr["combos"]:
            cn[c["symbol"]] += c["n"]
        for p in pr["pairs"]:
            assert cn[p["symbol"]] == p["n"], p["symbol"]


# --- open positions: rank + verdict
class TestOpen:
    def test_rows_rank(self, openp):
        assert openp["n"] >= 1, "seed missing"
        for r in openp["rows"]:
            assert "rank" in r and r["rank"] is not None
            k = r["rank"]
            for f in ("pair", "combo", "rev_pct", "rev_n", "acc_tp", "opp_now", "verdict"):
                assert f in k, f
            if r["odds"]:
                assert "_ctx" not in r["odds"]

    def test_verdict(self, openp):
        found = 0
        for r in openp["rows"]:
            v = r["rank"]["verdict"]
            if not v:
                print("no verdict:", r["symbol"], r["strategy"])
                continue
            found += 1
            assert v["label"] in ("hold", "close", "plan")
            assert v["score"] == sum(f["pts"] for f in v["factors"])
            pts = [abs(f["pts"]) for f in v["factors"]]
            assert pts == sorted(pts, reverse=True)
            for f in v["factors"]:
                assert set(["key", "name", "w", "pts", "note"]) <= set(f)
                assert abs(f["pts"]) <= f["w"]
            lab = "hold" if v["score"] >= 10 else "close" if v["score"] <= -10 else "plan"
            assert v["label"] == lab
            print(r["symbol"], r["strategy"], v["score"], v["label"], [(f["key"], f["pts"]) for f in v["factors"]])
        assert found >= 1

    def test_seed_rank_matches_pairrank(self, openp, pr):
        pairs = {p["symbol"]: p for p in pr["pairs"]}
        combos = {(c["symbol"], c["strategy"]): c for c in pr["combos"]}
        for r in openp["rows"]:
            k = r["rank"]
            p = pairs.get(r["symbol"])
            if k["pair"]:
                assert p and k["pair"]["place"] == p.get("place") and k["pair"]["stars"] == p.get("stars")
            c = combos.get((r["symbol"], r["strategy"]))
            if k["combo"]:
                assert c and k["combo"]["place"] == c.get("place")
            print(r["symbol"], r["strategy"], k["pair"] and k["pair"]["place"], k["combo"] and k["combo"]["place"], k["rev_pct"], k["opp_now"])

    def test_size_tp(self, openp):
        for r in openp["rows"]:
            if r.get("size") and r.get("tp"):
                assert r["size"]["tp_r"] is not None and r["size"]["tp_r"] > 0


class TestPending:
    def test_rows(self, pend):
        for r in pend["rows"]:
            assert "rank" in r
            assert r["rank"]["verdict"] is None
            if r["odds"]:
                assert "_ctx" not in r["odds"]
        print("pending n", pend["n"])
