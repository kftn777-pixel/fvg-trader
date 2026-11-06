# Iteration 53: tuner 7 variants (unit), self tag drill, dashboard trade-groups, manual close / partial close (EA v8 protocol)
import os
import sys
import time

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TAGS = ["plain_loss", "near_miss", "stop_hunt", "clean_win", "early_tp", "be_cut", "be_saved", "instant_loss", "other"]


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return x


# Tuner variants (unit only, never start the tuner)
def test_tuner_variants_and_blend():
    import tuner
    assert list(tuner.VARIANTS) == ["r", "r80", "r60", "r40", "r20", "bal", "usd"]
    ref = {"r": 100.0, "lp": 50.0}
    m = {"r": 120.0, "lp": 30.0}  # rn=1.2, lp ratio=0.6 -> bal=0.6
    vals = [tuner._obj(k, m, ref) for k in ("bal", "r20", "r40", "r60", "r80")]
    assert vals == sorted(vals) and len(set(vals)) == 5
    assert tuner._obj("r60", m, ref) == pytest.approx(0.6 * 1.2 + 0.4 * 0.6)


# Self-analysis tag drill
class TestTagDrill:
    @pytest.mark.parametrize("tag", TAGS)
    def test_drill_structure(self, s, tag):
        r = s.get(f"{API}/self/tag/{tag}", params={"source": "all"}, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("n", "n_all", "total", "kinds", "strategies", "chart", "chart_keys", "insights", "close_earlier", "raise_stake"):
            assert k in d, k
        assert d["tag"] == tag and d["n"] <= d["n_all"]
        if d["n"]:
            assert abs(sum(k["pct"] for k in d["kinds"]) - 100) < 1.0
            assert abs(sum(k["pct"] for k in d["strategies"]) - 100) < 1.0
            assert sum(k["n"] for k in d["kinds"]) == d["n"]
            for k in d["kinds"]:
                assert {"key", "name", "n", "pct", "pct_all", "lift", "total_r"} <= set(k)
            keys = {c["key"] for c in d["chart_keys"]}
            for c in d["chart"]:
                assert {"kind", "name", "n"} <= set(c)
                for sk in keys:
                    if sk in c:
                        assert f"n_{sk}" in c
                assert sum(c.get(f"n_{sk}", 0) for sk in keys) == c["n"]
        for e in d["close_earlier"]:
            assert {"kind_name", "strategy", "level", "part", "gain_r", "gain_oos", "n", "n_in_tag"} <= set(e)
            assert e["gain_oos"] > 0 and e["gain_r"] > 0
        for e in d["raise_stake"]:
            assert {"mult", "expectancy", "exp_first", "exp_oos", "exp_all"} <= set(e)
            assert e["exp_first"] > 0 and e["exp_oos"] > 0 and e["mult"] in (1.25, 1.5, 2.0)

    def test_unknown_tag_404(self, s):
        assert s.get(f"{API}/self/tag/zzz_nope", timeout=30).status_code == 404

    def test_bad_source_422(self, s):
        assert s.get(f"{API}/self/tag/be", params={"source": "xx"}, timeout=30).status_code == 422


# Dashboard counter groups
class TestTradeGroups:
    @pytest.mark.parametrize("st", ["open", "pending", "closed", "cancelled", "skipped_risk", "charts"])
    def test_groups_match_overview(self, s, st):
        ov = s.get(f"{API}/overview", timeout=60).json()
        r = s.get(f"{API}/trade-groups", params={"status": st}, timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        exp = ov["pending_charts"] if st == "charts" else ov["counts"].get(st, 0)
        assert d["total"] == exp, (d["total"], exp)
        assert sum(g["n"] for g in d["groups"]) == d["shown"]
        assert d["shown"] == min(d["total"], 1500)
        for g in d["groups"]:
            assert {"key", "name", "n", "pct", "total_r", "strategies", "trades"} <= set(g)
            assert len(g["trades"]) == g["n"] and sum(x["n"] for x in g["strategies"]) == g["n"]

    def test_bad_status_422(self, s):
        assert s.get(f"{API}/trade-groups", params={"status": "zzz"}, timeout=30).status_code == 422


def _seeded():
    return [o["oid"] for o in mdb.ea_orders.find({"advisor_test": True, "status": "filled"}, {"_id": 0, "oid": 1})]


def _clear_cmds(oids):
    mdb.ea_commands.delete_many({"oid": {"$in": oids}})


def _poll(token, ver, oids):
    # autotrade 'enabled' is switched off around the poll so real queued orders are not dispatched/marked sent
    prev = mdb.settings.find_one({"_id": "main"}, {"autotrade.enabled": 1})["autotrade"]["enabled"]
    mdb.settings.update_one({"_id": "main"}, {"$set": {"autotrade.enabled": False}})
    try:
        return requests.get(f"{API}/ea/poll", params={"token": token, "ver": ver, "open_oids": ",".join(oids)}, timeout=60)
    finally:
        mdb.settings.update_one({"_id": "main"}, {"$set": {"autotrade.enabled": prev}})


# Manual close / partial close
class TestManualClose:
    @pytest.fixture(scope="class")
    def ctx(self, s):
        oids = _seeded()
        if len(oids) < 2:
            pytest.skip("no seeded advisor_test orders")
        token = s.get(f"{API}/autotrade/state", timeout=30).json()["config"]["token"]
        _clear_cmds(oids)
        yield {"oids": oids, "token": token}
        _clear_cmds(oids)
        _poll(token, 8, oids)  # restore ea ver=8

    def test_positions(self, s, ctx):
        _poll(ctx["token"], 8, ctx["oids"])
        d = s.get(f"{API}/advisor/positions", timeout=30).json()
        assert d["ea_ver"] == 8 and d["partial_ok"] is True
        got = {p["oid"]: p for p in d["positions"]}
        for o in ctx["oids"]:
            assert o in got and got[o]["cmd_pending"] is False

    def test_bad_share_422(self, s, ctx):
        assert s.post(f"{API}/autotrade/close/{ctx['oids'][0]}", json={"share": 33}, timeout=30).status_code == 422

    def test_unknown_oid_409(self, s):
        assert s.post(f"{API}/autotrade/close/nope123", json={"share": 100}, timeout=30).status_code == 409

    def test_partial_flow_v8(self, s, ctx):
        oid = ctx["oids"][0]
        r = s.post(f"{API}/autotrade/close/{oid}", json={"share": 50}, timeout=30)
        assert r.status_code == 200 and r.json()["share"] == 50
        assert s.post(f"{API}/autotrade/close/{oid}", json={"share": 100}, timeout=30).status_code == 409
        pos = {p["oid"]: p for p in s.get(f"{API}/advisor/positions", timeout=30).json()["positions"]}
        assert pos[oid]["cmd_pending"] is True
        txt = _poll(ctx["token"], 8, ctx["oids"]).text
        line = [x for x in txt.splitlines() if x.startswith("CMD|") and f"|{oid}|" in x]
        assert line and line[0].endswith("|partial50"), txt
        cid = line[0].split("|")[1]
        r = requests.post(f"{API}/ea/report", data={"token": ctx["token"], "oid": cid, "status": "cmd_done", "note": "partial ok 0.05 из 0.10"}, timeout=30)
        assert r.status_code == 200
        o = mdb.ea_orders.find_one({"oid": oid}, {"_id": 0})
        assert o["status"] == "filled"
        assert any("ручное частичное закрытие 50%" in e["note"] for e in o["events"]), o["events"][-3:]

    def test_partial_v7_guard(self, s, ctx):
        oid = ctx["oids"][1]
        _clear_cmds(ctx["oids"])
        assert s.post(f"{API}/autotrade/close/{oid}", json={"share": 25}, timeout=30).status_code == 200
        txt = _poll(ctx["token"], 7, ctx["oids"]).text
        assert f"|{oid}|partial25" not in txt
        cmd = mdb.ea_commands.find_one({"oid": oid, "action": "partial25"}, {"_id": 0})
        assert cmd["status"] == "error"
        # now ver=7 stored → new partial requests are refused
        r = s.post(f"{API}/autotrade/close/{oid}", json={"share": 75}, timeout=30)
        assert r.status_code == 409 and "v8" in r.json()["detail"]
        assert s.get(f"{API}/advisor/positions", timeout=30).json()["partial_ok"] is False

    def test_full_close_queues_command(self, s, ctx):
        oid = ctx["oids"][1]
        _clear_cmds(ctx["oids"])
        assert s.post(f"{API}/autotrade/close/{oid}", json={"share": 100}, timeout=30).status_code == 200
        cmd = mdb.ea_commands.find_one({"oid": oid, "status": "new"}, {"_id": 0})
        assert cmd and cmd["action"] == "close"
        assert s.post(f"{API}/autotrade/close/{oid}", json={"share": 100}, timeout=30).status_code == 409
        _clear_cmds(ctx["oids"])  # never deliver the close to keep seeded order filled
