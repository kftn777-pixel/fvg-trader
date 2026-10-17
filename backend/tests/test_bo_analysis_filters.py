# Breakouts iteration 18: muted exclusion in stats/equity/list, filters, self-analysis, filter packages apply/rollback/reject
import os
import pytest
import requests
from pymongo import MongoClient
from dotenv import dotenv_values

BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
API = f"{BASE_URL}/api"
S = requests.Session()
ENV = dotenv_values("/app/backend/.env")
DB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
DEF = {"kinds": ["continuation", "false_break"], "agree_only": False, "min_rr": 1.5, "phases_off": []}
CLOSED = ("tp", "sl", "timeout")
CREATED = []


@pytest.fixture(scope="module", autouse=True)
def restore_settings():
    orig = DB.settings.find_one({"_id": "main"})["breakout"]
    pk_before = {p["id"] for p in DB.bo_packages.find({}, {"id": 1})}
    yield
    DB.settings.update_one({"_id": "main"}, {"$set": {"breakout": orig}})
    DB.bo_packages.delete_many({"id": {"$nin": list(pk_before)}})


def cfg():
    return S.get(f"{API}/breakouts/config").json()


def insert_pkg(params_after, status="proposed"):
    import uuid
    pid = "TEST_" + uuid.uuid4().hex[:8]
    DB.bo_packages.insert_one({"id": pid, "created_at": "2099-01-01T00:00:00+00:00", "trigger": "manual", "changes": [], "steps": [],
                               "blocked_added": [], "blocked_removed": [], "params_after": params_after, "status": status, "reason": None})
    CREATED.append(pid)
    return pid


# stats: muted excluded from totals/equity, kept in by_symbol
def test_stats_excludes_muted():
    c = cfg()
    muted = c["muted"]
    assert len(muted) > 0
    d = S.get(f"{API}/breakouts/stats").json()
    assert d["muted"] == muted
    assert d["filters"] == DEF
    evs = list(DB.breakouts.find({}, {"_id": 0, "symbol": 1, "trade": 1, "user": 1, "kind": 1}))
    act = [e for e in evs if e["symbol"] not in muted]
    assert d["total"]["n"] == len(act)
    closed = [e for e in act if (e.get("trade") or {}).get("status") in CLOSED]
    assert d["total"]["trades"] == len(closed)
    assert len(d["equity"]) == len(closed)
    assert abs(d["equity"][-1]["equity"] - round(sum(e["trade"]["result_r"] for e in closed), 2)) < 0.05
    assert d["by_kind"]["continuation"]["n"] + d["by_kind"]["false_break"]["n"] == d["total"]["n"]
    ent = [e for e in act if e.get("user") == "entered"]
    assert d["entered"]["n"] == len(ent)
    assert len(d["equity_entered"]) == len([e for e in ent if (e.get("trade") or {}).get("status") in CLOSED])


def test_stats_by_symbol_muted_flag_sorted_last():
    muted = cfg()["muted"]
    rows = S.get(f"{API}/breakouts/stats").json()["by_symbol"]
    flags = [r["muted"] for r in rows]
    assert flags == sorted(flags)  # False first then True
    for r in rows:
        assert r["muted"] == (r["symbol"] in muted)
    assert sum(flags) == len({r["symbol"] for r in rows} & set(muted))


def test_list_excludes_muted():
    muted = cfg()["muted"]
    lst = S.get(f"{API}/breakouts", params={"limit": 500}).json()
    assert lst and not any(e["symbol"] in muted for e in lst)
    one = S.get(f"{API}/breakouts", params={"symbol": muted[0], "limit": 10}).json()
    exp = DB.breakouts.count_documents({"symbol": muted[0]})
    assert len(one) == min(10, exp)


# analysis endpoint
def test_analysis_structure():
    c = cfg()
    a = S.get(f"{API}/breakouts/analysis").json()
    for k in ("filters", "muted", "total", "all", "leaks", "edges", "recommendations"):
        assert k in a
    assert a["filters"] == DEF and a["muted"] == c["muted"]
    st = S.get(f"{API}/breakouts/stats").json()
    assert a["total"]["n"] == st["total"]["trades"]
    assert a["all"]["n"] == DB.breakouts.count_documents({"trade.status": {"$in": list(CLOSED)}})
    for r in a["recommendations"]:
        assert isinstance(r["text"], str) and r["delta"] > 0 and r["severity"] in ("high", "mid")
    for r in a["leaks"]:
        assert r["expectancy"] < 0 and r["n"] >= a["leak_min"]
    for r in a["edges"]:
        assert r["expectancy"] > 0


# propose
def test_propose_creates_package_no_config_change():
    before = cfg()
    p = S.post(f"{API}/breakouts/analysis/propose")
    assert p.status_code == 200
    pkg = p.json()
    CREATED.append(pkg["id"])
    assert pkg["status"] in ("proposed", "rejected_auto")
    if pkg["status"] == "rejected_auto":
        assert pkg["reason"]
    for k in ("changes", "steps", "blocked_added", "metrics", "params_after"):
        assert k in pkg
    assert set(pkg["metrics"]["base"]) == {"train", "test"} and set(pkg["metrics"]["cand"]) == {"train", "test"}
    assert set(pkg["params_after"]) == {"filters", "muted"}
    lst = S.get(f"{API}/breakouts/packages").json()
    assert any(x["id"] == pkg["id"] for x in lst)
    after = cfg()
    assert after["muted"] == before["muted"] and after.get("filters") == before.get("filters")


# apply / rollback with filter change
def test_apply_rollback_filters_exact():
    c0 = cfg()
    m0 = list(c0["muted"])
    st0 = S.get(f"{API}/breakouts/stats").json()
    pid = insert_pkg({"filters": {"kinds": ["continuation"], "agree_only": False, "min_rr": 1.5, "phases_off": []}, "muted": m0})
    r = S.post(f"{API}/breakouts/packages/{pid}/apply")
    assert r.status_code == 200 and r.json()["package"]["status"] == "applied"
    assert r.json()["package"]["params_before"] == {"filters": DEF, "muted": m0}
    c1 = cfg()
    assert c1["filters"]["kinds"] == ["continuation"] and c1["muted"] == m0
    st1 = S.get(f"{API}/breakouts/stats").json()
    assert st1["filters"]["kinds"] == ["continuation"]
    assert st1["by_kind"]["false_break"]["n"] == 0
    assert st1["total"]["n"] == st0["by_kind"]["continuation"]["n"]
    a1 = S.get(f"{API}/breakouts/analysis").json()
    assert a1["filters"]["kinds"] == ["continuation"]
    assert a1["total"]["n"] == st1["total"]["trades"]
    # apply again -> 409
    assert S.post(f"{API}/breakouts/packages/{pid}/apply").status_code == 409
    rb = S.post(f"{API}/breakouts/packages/{pid}/rollback")
    assert rb.status_code == 200 and rb.json()["package"]["status"] == "rolled_back"
    c2 = cfg()
    assert c2["muted"] == m0 and c2["filters"] == DEF
    st2 = S.get(f"{API}/breakouts/stats").json()
    assert st2["total"]["n"] == st0["total"]["n"]
    assert S.post(f"{API}/breakouts/packages/{pid}/rollback").status_code == 409
    assert S.post(f"{API}/breakouts/packages/{pid}/reject").status_code == 409


# apply / rollback with muted change (+1 instrument)
def test_apply_rollback_muted_exact():
    m0 = list(cfg()["muted"])
    extra = next(s for s in cfg()["symbols"] if s not in m0)
    st0 = S.get(f"{API}/breakouts/stats").json()
    pid = insert_pkg({"filters": DEF, "muted": sorted(m0 + [extra])})
    assert S.post(f"{API}/breakouts/packages/{pid}/apply").status_code == 200
    assert extra in cfg()["muted"]
    st1 = S.get(f"{API}/breakouts/stats").json()
    n_extra = DB.breakouts.count_documents({"symbol": extra})
    assert st1["total"]["n"] == st0["total"]["n"] - n_extra
    row = next((r for r in st1["by_symbol"] if r["symbol"] == extra), None)
    if row:
        assert row["muted"] is True
    assert S.post(f"{API}/breakouts/packages/{pid}/rollback").status_code == 200
    assert cfg()["muted"] == m0


def test_reject_and_invalid():
    pid = insert_pkg({"filters": DEF, "muted": cfg()["muted"]})
    r = S.post(f"{API}/breakouts/packages/{pid}/reject")
    assert r.status_code == 200
    assert DB.bo_packages.find_one({"id": pid})["status"] == "rejected"
    assert S.post(f"{API}/breakouts/packages/{pid}/reject").status_code == 409
    assert S.post(f"{API}/breakouts/packages/{pid}/apply").status_code == 409
    assert S.post(f"{API}/breakouts/packages/nope/apply").status_code == 409
    assert S.post(f"{API}/breakouts/packages/{pid}/bogus").status_code == 422


# regression: self packages
def test_self_packages_regression():
    r = S.get(f"{API}/self/packages")
    assert r.status_code == 200 and isinstance(r.json(), list)
    assert S.post(f"{API}/self/packages/nope/apply").status_code == 409
    assert S.post(f"{API}/self/packages/nope/bogus").status_code == 422
