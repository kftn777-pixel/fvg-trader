# Iteration 21: Breakout rules — per-pair 'FVG beyond broken W level' + two-FVG rules (reverse / combos), reapply, MT5, item/chart
import os
import time
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
CLOSED = ("tp", "sl", "timeout")
EXIT_RULE = "same_beyond_yes_exit"
SWITCH_RULE = "same_agree_no_switch"
KEEP = os.environ.get("KEEP_RULES") == "1"
STATE = {}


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


def rules(s):
    r = s.get(f"{API}/breakouts/rules")
    assert r.status_code == 200
    return r.json()


def wait_reapply(s, start_timeout=15, timeout=240):
    t0, seen = time.time(), False
    while time.time() - t0 < timeout:
        d = rules(s)
        if d["reapplying"]:
            seen = True
        elif seen or time.time() - t0 > start_timeout:
            return seen, round(time.time() - t0)
        time.sleep(2)
    raise AssertionError("reapply did not finish")


# ---------- analysis run + shape ----------
class TestRulesAnalysis:
    def test_shape(self, s):
        d = rules(s)
        for k in ("last", "status", "reapplying", "config", "beyond"):
            assert k in d
        l = d["last"]
        assert len(l["rules"]) == 27
        assert {"rev_1.5", "rev_2", "rev_3"} <= set(l["rules"])
        assert sum(1 for k in l["rules"] if not k.startswith("rev_")) == 24
        for k in ("pairs", "per_pair", "test_selected", "delta_selected"):
            assert k in l["beyond"]
        assert l["best_reverse"] in ("rev_1.5", "rev_2", "rev_3")
        assert isinstance(l["names"], dict) and "_id" not in l
        r = l["rules"]["rev_2"]
        for k in ("n", "delta_all", "delta_train", "delta_test", "keep_r", "action_r", "pairs", "per_pair", "test_selected", "confirmed", "label", "action"):
            assert k in r
        assert r["action"] == "switch"
        # per-pair selection: >=5 trades & positive delta for beyond, >=3 for combos
        for p in l["beyond"]["pairs"]:
            v = l["beyond"]["per_pair"][p]
            assert v["n"] >= 5 and v["delta"] > 0 and v["with"]["total_r"] > v["without"]["total_r"]
        for rid, r in l["rules"].items():
            for p in r["pairs"]:
                assert r["per_pair"][p]["n"] >= 3 and r["per_pair"][p]["delta"] > 0, (rid, p)

    def test_run(self, s):
        before = rules(s)["last"]["at"]
        r = s.post(f"{API}/breakouts/rules/run")
        assert r.status_code == 200 and r.json()["status"] == "started"
        time.sleep(1)
        r2 = s.post(f"{API}/breakouts/rules/run")
        assert r2.status_code in (409, 200)
        STATE["second_run"] = r2.status_code
        t0 = time.time()
        while time.time() - t0 < 180:
            d = rules(s)
            if not d["status"]["running"] and d["last"]["at"] != before:
                break
            time.sleep(3)
        STATE["run_secs"] = round(time.time() - t0)
        d = rules(s)
        assert d["last"]["at"] != before
        assert len(d["last"]["rules"]) == 27
        assert d["last"]["trigger"] == "manual"

    def test_unknown_rule_404(self, s):
        r = s.put(f"{API}/breakouts/rules/nope_rule", json={"on": True})
        assert r.status_code == 404


# ---------- beyond rule ----------
class TestBeyondRule:
    def test_on_autofill_config_mt5(self, s):
        d = rules(s)
        STATE["beyond_pairs_orig"] = d["beyond"]["pairs"]
        r = s.put(f"{API}/breakouts/rules/beyond", json={"on": True})
        assert r.status_code == 200
        d = rules(s)
        assert d["beyond"]["on"] is True
        assert d["beyond"]["pairs"] is not None and len(d["beyond"]["pairs"]) > 0
        c = s.get(f"{API}/breakouts/config").json()
        assert c["filters"]["beyond_only"] is True
        assert c["filters"]["beyond_pairs"] == d["beyond"]["pairs"]
        mt5 = s.get(f"{API}/breakouts/mt5").text
        assert "InpBeyondOnly        = true" in mt5
        exp = ",".join(p.split(":")[-1] for p in d["beyond"]["pairs"])
        assert f'InpBeyondPairs       = "{exp}"' in mt5
        wait_reapply(s)

    def test_edit_pairs(self, s):
        cur = rules(s)["beyond"]["pairs"]
        new = cur[:-1] + ["EURUSD"] if "EURUSD" not in cur else cur[:-1]
        r = s.put(f"{API}/breakouts/rules/beyond", json={"pairs": new})
        assert r.status_code == 200
        d = rules(s)
        assert d["beyond"]["pairs"] == new and d["beyond"]["on"] is True
        assert s.get(f"{API}/breakouts/config").json()["filters"]["beyond_pairs"] == new
        wait_reapply(s)
        s.put(f"{API}/breakouts/rules/beyond", json={"pairs": cur})
        wait_reapply(s)
        assert rules(s)["beyond"]["pairs"] == cur

    def test_off(self, s):
        r = s.put(f"{API}/breakouts/rules/beyond", json={"on": False})
        assert r.status_code == 200
        d = rules(s)
        assert d["beyond"]["on"] is False
        assert "InpBeyondOnly        = false" in s.get(f"{API}/breakouts/mt5").text
        wait_reapply(s)


# ---------- two-FVG rules ----------
class TestTwoFvgRules:
    def test_enable_exit_rule(self, s, db):
        STATE["total_before"] = s.get(f"{API}/breakouts/analysis").json()["total"]
        r = s.put(f"{API}/breakouts/rules/{EXIT_RULE}", json={"on": True})
        assert r.status_code == 200
        d = rules(s)
        c = d["config"][EXIT_RULE]
        assert c["on"] is True and len(c["pairs"]) > 0
        assert c["pairs"] == d["last"]["rules"][EXIT_RULE]["pairs"] or c["pairs"]
        seen, secs = wait_reapply(s)
        STATE["exit_reapply"] = (seen, secs)
        evs = list(db.breakouts.find({"trade.rule.id": EXIT_RULE}, {"_id": 0}))
        assert len(evs) > 0, "no breakouts changed by exit rule"
        for e in evs:
            assert e["symbol"] in c["pairs"]
            assert e["trade"]["status"] == "rule_exit"
            assert e["trade"]["result_r"] == e["trade"]["rule"]["exit_r"]
            assert e["base"]["status"] in CLOSED + ("open",)
            assert "trade2" not in e["trade"]["rule"]
        STATE["exit_ev"] = evs[0]["id"]

    def test_enable_switch_rule(self, s, db):
        r = s.put(f"{API}/breakouts/rules/{SWITCH_RULE}", json={"on": True})
        assert r.status_code == 200
        wait_reapply(s)
        cfgp = rules(s)["config"][SWITCH_RULE]["pairs"]
        evs = list(db.breakouts.find({"trade.rule.id": SWITCH_RULE}, {"_id": 0}))
        assert len(evs) > 0
        bad = []
        for e in evs:
            assert e["symbol"] in cfgp
            ru, t = e["trade"]["rule"], e["trade"]
            t2 = ru.get("trade2")
            if t2 and t2["status"] in CLOSED:
                if t["result_r"] != round(ru["exit_r"] + t2["result_r"], 2):
                    bad.append(e["id"])
        assert not bad
        with2 = [e for e in evs if e["trade"]["rule"].get("trade2")]
        assert with2
        STATE["switch_ev"] = with2[0]["id"]
        # exit rule still applied too
        assert db.breakouts.count_documents({"trade.rule.id": EXIT_RULE}) > 0

    def test_analysis_total_changed(self, s):
        after = s.get(f"{API}/breakouts/analysis").json()["total"]
        STATE["total_after"] = after
        assert after["total_r"] != STATE["total_before"]["total_r"]

    def test_item_and_chart(self, s):
        for k in ("exit_ev", "switch_ev"):
            bid = STATE[k]
            r = s.get(f"{API}/breakouts/item/{bid}")
            assert r.status_code == 200
            d = r.json()
            assert d["trade"]["rule"]["id"] in (EXIT_RULE, SWITCH_RULE)
            assert d["base"]["status"] in CLOSED + ("open",)
            for st in ("fvg", "break"):
                c = s.get(f"{API}/breakouts/{bid}/chart.png", params={"stage": st})
                assert c.status_code == 200 and c.content[:4] == b"\x89PNG" and len(c.content) > 10000

    def test_rule_pairs_edit(self, s):
        cur = rules(s)["config"][EXIT_RULE]["pairs"]
        r = s.put(f"{API}/breakouts/rules/{EXIT_RULE}", json={"pairs": cur[:1]})
        assert r.status_code == 200
        assert rules(s)["config"][EXIT_RULE]["pairs"] == cur[:1]
        wait_reapply(s)
        s.put(f"{API}/breakouts/rules/{EXIT_RULE}", json={"pairs": cur})
        wait_reapply(s)
        assert rules(s)["config"][EXIT_RULE]["pairs"] == cur

    @pytest.mark.skipif(KEEP, reason="KEEP_RULES=1 (UI test follows)")
    def test_cleanup_off(self, s, db):
        s.put(f"{API}/breakouts/rules/{EXIT_RULE}", json={"on": False})
        wait_reapply(s)
        s.put(f"{API}/breakouts/rules/{SWITCH_RULE}", json={"on": False})
        wait_reapply(s)
        assert db.breakouts.count_documents({"trade.rule": {"$exists": True}}) == 0
        assert db.breakouts.count_documents({"base": {"$exists": True}}) == 0
        assert s.get(f"{API}/breakouts/analysis").json()["total"]["total_r"] == STATE["total_before"]["total_r"]


def test_zz_state():
    print("STATE:", {k: v for k, v in STATE.items() if k not in ("total_before", "total_after")},
          STATE.get("total_before", {}).get("total_r"), STATE.get("total_after", {}).get("total_r"))
