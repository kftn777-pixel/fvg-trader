# Breakouts iteration 19: trade list (filters/pagination), item card endpoint, per-trade analysis, analysis tags/cf. Read-only (no config changes).
import os
from urllib.parse import quote
import pytest
import requests
from pymongo import MongoClient
from dotenv import dotenv_values

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
API = f"{BASE_URL}/api"
S = requests.Session()
ENV = dotenv_values("/app/backend/.env")
DB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
CLOSED = ("tp", "sl", "timeout")


def L(**p):
    r = S.get(f"{API}/breakouts/list", params=p)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def cfg():
    return S.get(f"{API}/breakouts/config").json()


# list: shape + default excludes muted
def test_list_shape_and_muted_excluded(cfg):
    d = L()
    assert set(d) >= {"items", "total", "page", "size", "symbols"}
    assert d["page"] == 1 and d["size"] == 50 and len(d["items"]) == min(50, d["total"])
    assert all("_id" not in e for e in d["items"])
    muted = set(cfg["muted"])
    assert not any(e["symbol"] in muted for e in d["items"])
    # all symbols listed (incl muted)
    syms = {s["symbol"] for s in d["symbols"]}
    assert muted <= syms
    assert d["total"] < L(include_muted="true")["total"]


def test_list_include_muted_equals_db_total():
    assert L(include_muted="true", size=10)["total"] == DB.breakouts.count_documents({})


# pagination: no overlap and union == total
def test_pagination_consistent():
    d = L(include_muted="true", size=200)
    ids = []
    pages = -(-d["total"] // 200)
    for p in range(1, pages + 1):
        ids += [e["id"] for e in L(include_muted="true", size=200, page=p)["items"]]
    assert len(ids) == len(set(ids)) == d["total"]
    # sorted by bar_t desc
    p1 = L(size=50, page=1)["items"]
    p2 = L(size=50, page=2)["items"]
    assert not ({e["id"] for e in p1} & {e["id"] for e in p2})
    assert p1[-1]["bar_t"] >= p2[0]["bar_t"]


@pytest.mark.parametrize("res", ["tp", "sl", "open", "timeout"])
def test_result_filter(res):
    d = L(result=res, include_muted="true", size=200)
    assert d["total"] == DB.breakouts.count_documents({"trade.status": res})
    assert all(e["trade"]["status"] == res for e in d["items"])


def test_result_trades_and_no_trade():
    t = L(result="trades", include_muted="true", size=10)["total"]
    n = L(result="no_trade", include_muted="true", size=200)
    assert t + n["total"] == DB.breakouts.count_documents({})
    assert all(not e.get("trade") or not e["trade"].get("rr") for e in n["items"])


def test_kind_and_symbol_filter(cfg):
    for k in ("continuation", "false_break"):
        d = L(kind=k, include_muted="true", size=200)
        assert d["total"] == DB.breakouts.count_documents({"kind": k})
        assert all(e["kind"] == k for e in d["items"])
    sym = cfg["muted"][0] if cfg["muted"] else L()["items"][0]["symbol"]
    d = L(symbol=sym, size=200)
    assert d["total"] == DB.breakouts.count_documents({"symbol": sym}) and d["total"] > 0
    assert all(e["symbol"] == sym for e in d["items"])


def test_size_validation():
    assert S.get(f"{API}/breakouts/list", params={"size": 5}).status_code == 422
    assert S.get(f"{API}/breakouts/list", params={"page": 0}).status_code == 422
    assert S.get(f"{API}/breakouts/list", params={"result": "bad"}).status_code == 422


# item endpoint
def test_item_closed_trade_analysis():
    e = DB.breakouts.find_one({"trade.status": "sl", "analysis": {"$exists": True}}, {"_id": 0, "id": 1})
    r = S.get(f"{API}/breakouts/item/{quote(e['id'], safe='')}")
    assert r.status_code == 200
    d = r.json()
    assert d["id"] == e["id"] and isinstance(d["agree"], bool) and isinstance(d["excluded"], list)
    a = d["analysis"]
    assert set(a) >= {"mae", "mfe", "post", "tag", "cf", "bars", "next_zone"}
    assert set(a["cf"]) == {"actual", "wide_sl", "fixed2", "fixed3", "next_zone"}
    assert a["cf"]["actual"] == d["trade"]["result_r"]
    assert d["tag_label"] and set(d["cf_labels"]) == set(a["cf"])


def test_item_muted_has_excluded_reason(cfg):
    if not cfg["muted"]:
        pytest.skip("no muted")
    e = DB.breakouts.find_one({"symbol": cfg["muted"][0]}, {"_id": 0, "id": 1})
    d = S.get(f"{API}/breakouts/item/{quote(e['id'], safe='')}").json()
    assert "инструмент отключён" in d["excluded"]


def test_item_404():
    assert S.get(f"{API}/breakouts/item/{quote('NOPE|up|1', safe='')}").status_code == 404


def test_all_closed_have_analysis_cf_actual():
    bad = []
    for e in DB.breakouts.find({"trade.status": {"$in": list(CLOSED)}}, {"_id": 0, "id": 1, "trade": 1, "analysis": 1}):
        a = e.get("analysis")
        if not a or a["cf"]["actual"] != e["trade"]["result_r"] or a["mae"] < 0 or a["mfe"] < 0:
            bad.append(e["id"])
    assert not bad, bad[:5]
    assert DB.breakouts.count_documents({"trade.status": "open", "analysis": {"$exists": True}}) == 0


def test_tag_consistency():
    for e in DB.breakouts.find({"trade.status": {"$in": list(CLOSED)}}, {"_id": 0, "trade": 1, "analysis": 1}):
        t, r = e["analysis"]["tag"], e["trade"]["result_r"]
        if e["trade"]["status"] == "timeout":
            assert t == "timeout"
        elif r > 0:
            assert t in ("clean_win", "early_tp")
        else:
            assert t in ("stop_hunt", "near_miss", "instant_loss", "plain_loss")


# analysis: tags + cf + recommendations_cf
def test_analysis_tags_cf():
    d = S.get(f"{API}/breakouts/analysis").json()
    assert set(d["tags"]) == {"clean_win", "early_tp", "stop_hunt", "near_miss", "instant_loss", "plain_loss", "timeout"}
    assert sum(v["n"] for v in d["tags"].values()) == d["total"]["n"]
    assert set(d["cf"]) == {"actual", "wide_sl", "fixed2", "fixed3", "next_zone"}
    for v in d["cf"].values():
        assert {"label", "all", "test"} <= set(v)
    assert d["cf"]["actual"]["all"]["n"] == d["total"]["n"]
    assert abs(d["cf"]["actual"]["all"]["total_r"] - d["total"]["total_r"]) < 0.05
    assert isinstance(d["recommendations_cf"], list)
    for r in d["recommendations_cf"]:
        assert {"text", "delta", "oos_ok", "severity"} <= set(r)


# regression
def test_regression_endpoints():
    for p in ("/breakouts/stats", "/breakouts/packages", "/breakouts/config", "/breakouts", "/breakouts/status"):
        assert S.get(f"{API}{p}").status_code == 200, p
