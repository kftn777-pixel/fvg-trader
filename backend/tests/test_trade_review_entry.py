# Iteration 20: Statistics trade explorer/review + breakout ENTRY self-analysis, packages, config timeline & restore
import os
import time
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
DEFAULT_E = {"entry_mode": "market", "fvg_min_atr": 0.3, "fvg_index": 1, "sl_buffer_atr": 0.0, "max_wait": 30}


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


@pytest.fixture(scope="module")
def db():
    return MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


@pytest.fixture(scope="module")
def s():
    return requests.Session()


# ---------- /api/stats/trades ----------
class TestStatsTrades:
    def test_shape(self, s, db):
        r = s.get(f"{API}/stats/trades", params={"source": "backtest", "page": 1, "size": 50})
        assert r.status_code == 200
        d = r.json()
        assert d["page"] == 1 and d["size"] == 50 and len(d["items"]) == 50
        assert d["total"] == db.trades.count_documents({"status": "closed", "result_r": {"$ne": None}, "source": "backtest"})
        t = d["items"][0]
        for k in ("id", "symbol", "strategy", "direction", "setup_time", "entry", "result_r", "tag_label"):
            assert k in t
        assert "_id" not in t
        st = [x["setup_time"] for x in d["items"]]
        assert st == sorted(st, reverse=True)

    @pytest.mark.parametrize("strategy", ["S1", "S2", "S3", "R-C", "R-A"])
    def test_strategy_filter(self, s, db, strategy):
        d = s.get(f"{API}/stats/trades", params={"source": "backtest", "strategy": strategy, "size": 200}).json()
        assert all(x["strategy"] == strategy for x in d["items"])
        assert d["total"] == db.trades.count_documents({"status": "closed", "result_r": {"$ne": None}, "source": "backtest", "strategy": strategy})

    def test_result_filters_sum(self, s):
        tot = s.get(f"{API}/stats/trades", params={"source": "backtest"}).json()["total"]
        parts = {}
        for res in ("win", "loss", "be"):
            d = s.get(f"{API}/stats/trades", params={"source": "backtest", "result": res, "size": 200}).json()
            parts[res] = d["total"]
            for x in d["items"]:
                assert (x["result_r"] > 0.05) if res == "win" else (x["result_r"] < -0.05) if res == "loss" else abs(x["result_r"]) <= 0.05
        assert sum(parts.values()) == tot

    def test_symbol_filter_and_pagination(self, s):
        sym = s.get(f"{API}/stats/trades", params={"source": "backtest"}).json()["items"][0]["symbol"]
        d1 = s.get(f"{API}/stats/trades", params={"source": "backtest", "symbol": sym, "size": 10, "page": 1}).json()
        d2 = s.get(f"{API}/stats/trades", params={"source": "backtest", "symbol": sym, "size": 10, "page": 2}).json()
        assert all(x["symbol"] == sym for x in d1["items"] + d2["items"])
        if d1["total"] > 10:
            assert not {x["id"] for x in d1["items"]} & {x["id"] for x in d2["items"]}

    def test_validation(self, s):
        assert s.get(f"{API}/stats/trades", params={"size": 5}).status_code == 422
        assert s.get(f"{API}/stats/trades", params={"result": "xx"}).status_code == 422
        assert s.get(f"{API}/stats/trades", params={"page": 0}).status_code == 422


# ---------- /api/trades/{id}/review(.png) ----------
class TestReview:
    def _first(self, s, src):
        return s.get(f"{API}/stats/trades", params={"source": src, "size": 10}).json()["items"][0]["id"]

    def test_review_backtest(self, s):
        tid = self._first(s, "backtest")
        r = s.get(f"{API}/trades/{tid}/review")
        assert r.status_code == 200
        d = r.json()
        assert d["id"] == tid and d["chartable"] is True and "events" not in d and "_id" not in d
        n = d["entry_note"]
        for k in ("lines", "pros", "cons", "verdict", "similar"):
            assert k in n
        assert n["verdict"] in ("сильный", "средний", "слабый")
        assert isinstance(n["lines"], list) and len(n["lines"]) >= 2
        assert d["analysis"] and "mae" in d["analysis"] and "mfe" in d["analysis"]
        assert d["tag_label"]

    def test_review_404(self, s):
        assert s.get(f"{API}/trades/nonexistent-xyz/review").status_code == 404

    def test_png_backtest(self, s):
        tid = self._first(s, "backtest")
        r = s.get(f"{API}/trades/{tid}/review.png", timeout=120)
        assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
        assert "content-disposition" not in {k.lower() for k in r.headers}
        hd = s.get(f"{API}/trades/{tid}/review.png", params={"hd": "true"}, timeout=120)
        assert hd.status_code == 200 and hd.content[:4] == b"\x89PNG"
        dl = s.get(f"{API}/trades/{tid}/review.png", params={"download": "true"}, timeout=120)
        assert dl.status_code == 200 and "attachment" in dl.headers.get("content-disposition", "")
        assert ".png" in dl.headers["content-disposition"]

    def test_png_live(self, s):
        tid = self._first(s, "live")
        r = s.get(f"{API}/trades/{tid}/review.png", timeout=120)
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"

    def test_png_old_trade(self, s, db):
        tid = db.trades.find_one({"status": "closed", "source": "backtest", "setup_bar": {"$gt": 0}}, sort=[("setup_time", 1)])["id"]
        t0 = time.time()
        r = s.get(f"{API}/trades/{tid}/review.png", timeout=180)
        print("old trade png secs", round(time.time() - t0, 1))
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"

    def test_demo_422(self, s):
        tid = self._first(s, "demo")
        assert s.get(f"{API}/trades/{tid}/review").json()["chartable"] is False
        assert s.get(f"{API}/trades/{tid}/review.png").status_code == 422


# ---------- packages kind separation, entry endpoint, config/history ----------
class TestEntryApi:
    def test_entry_get(self, s):
        d = s.get(f"{API}/breakouts/entry").json()
        assert d["current"] == DEFAULT_E
        assert set(d["params"]) == set(DEFAULT_E)
        assert sum(len(p["values"]) for p in d["params"].values()) == 15
        assert d["entry_auto"] is False

    def test_packages_kind(self, s):
        e = s.get(f"{API}/breakouts/packages", params={"kind": "entry"}).json()
        f = s.get(f"{API}/breakouts/packages", params={"kind": "filters"}).json()
        a = s.get(f"{API}/breakouts/packages").json()
        assert all(p.get("kind") == "entry" for p in e)
        assert all(p.get("kind") != "entry" for p in f)
        assert len(a) == len(e) + len(f)
        assert s.get(f"{API}/breakouts/packages", params={"kind": "x"}).status_code == 422

    def test_entry_auto_toggle(self, s):
        assert s.put(f"{API}/breakouts/config", json={"entry_auto": True}).status_code == 200
        assert s.get(f"{API}/breakouts/entry").json()["entry_auto"] is True
        assert s.put(f"{API}/breakouts/config", json={"entry_auto": False}).status_code == 200
        assert s.get(f"{API}/breakouts/entry").json()["entry_auto"] is False

    def test_restore_invalid(self, s):
        for d in ("2026/01/01", "abc", "26-1-1"):
            assert s.post(f"{API}/breakouts/restore", params={"date": d}).status_code == 422
        assert s.post(f"{API}/breakouts/restore").status_code == 422

    def test_package_action_invalid(self, s):
        assert s.post(f"{API}/breakouts/packages/nope/apply").status_code == 409
        assert s.post(f"{API}/breakouts/packages/nope/bogus").status_code == 422


# ---------- apply / rollback / restore of an entry package (Mongo-seeded proposed) ----------
class TestApplyRollbackRestore:
    def _wait_reapply(self, s, limit=300):
        t0 = time.time()
        while time.time() - t0 < limit:
            st = s.get(f"{API}/breakouts/entry").json()["status"]
            if not st["reapplying"]:
                return time.time() - t0
            time.sleep(5)
        return None

    def test_flow(self, s, db):
        pkg = db.bo_packages.find_one({"kind": "entry"}, sort=[("created_at", -1)])
        assert pkg, "no entry package in DB"
        pid, orig_status = pkg["id"], pkg["status"]
        db.bo_packages.update_one({"id": pid}, {"$set": {"status": "proposed"}})
        n0 = len(s.get(f"{API}/breakouts/config-history").json()["snapshots"])
        try:
            r = s.post(f"{API}/breakouts/packages/{pid}/apply")
            assert r.status_code == 200, r.text
            assert r.json()["package"]["status"] == "applied"
            cur = s.get(f"{API}/breakouts/entry").json()["current"]
            assert cur == pkg["params_after"]["entry"] and cur != DEFAULT_E
            h = s.get(f"{API}/breakouts/config-history").json()["snapshots"]
            assert len(h) == n0 + 1 and "применён пакет входа" in h[0]["reason"] and h[0]["params"]["entry"] == cur
            time.sleep(2)
            print("reapply after apply secs", self._wait_reapply(s))
            # applying again not allowed
            assert s.post(f"{API}/breakouts/packages/{pid}/apply").status_code == 409
            r = s.post(f"{API}/breakouts/packages/{pid}/rollback")
            assert r.status_code == 200 and r.json()["package"]["status"] == "rolled_back"
            assert s.get(f"{API}/breakouts/entry").json()["current"] == DEFAULT_E
            h = s.get(f"{API}/breakouts/config-history").json()["snapshots"]
            assert len(h) == n0 + 2 and "откат пакета входа" in h[0]["reason"]
            time.sleep(2)
            print("reapply after rollback secs", self._wait_reapply(s))
            # re-apply a rolled_back package, then restore by date (past date -> earliest snapshot)
            assert s.post(f"{API}/breakouts/packages/{pid}/apply").status_code == 200
            time.sleep(2)
            self._wait_reapply(s)
            rb0 = len(s.get(f"{API}/breakouts/config-history").json()["rollbacks"])
            r = s.post(f"{API}/breakouts/restore", params={"date": "2020-01-01"})
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["earliest"] is True and d["entry_changed"] is True and d["packages_rolled_back"] >= 1
            assert d["to"]["entry"] == DEFAULT_E
            assert s.get(f"{API}/breakouts/entry").json()["current"] == DEFAULT_E
            hist = s.get(f"{API}/breakouts/config-history").json()
            assert len(hist["rollbacks"]) == rb0 + 1 and hist["rollbacks"][0]["id"] == d["id"]
            assert db.bo_packages.find_one({"id": pid})["status"] == "rolled_back"
            time.sleep(2)
            print("reapply after restore secs", self._wait_reapply(s))
        finally:
            db.bo_packages.update_one({"id": pid}, {"$set": {"status": orig_status}})
            cur = s.get(f"{API}/breakouts/entry").json()["current"]
            if cur != DEFAULT_E:
                s.put(f"{API}/breakouts/config", json={"fvg_min_atr": 0.3})
                db.settings.update_one({}, {"$set": {"breakout.entry": DEFAULT_E}})


# ---------- breakout chart regression ----------
class TestRegression:
    def test_breakout_chart_fvg(self, s):
        items = s.get(f"{API}/breakouts/list", params={"result": "trades", "size": 10}).json()["items"]
        bid = items[0]["id"]
        r = s.get(f"{API}/breakouts/{requests.utils.quote(bid, safe='')}/chart.png", params={"stage": "fvg"}, timeout=120)
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"

    def test_filter_packages_analysis(self, s):
        assert s.get(f"{API}/breakouts/analysis").status_code == 200
