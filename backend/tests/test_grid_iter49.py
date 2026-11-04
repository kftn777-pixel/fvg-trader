# Iteration 49: custom TP grid cfg, BE/trailing, grid recommendations (apply / OOS / oos-drop), open positions, BO trades in journal
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
DEFAULT_CFG = {"first_pct": 70, "first_at": 70, "steps": 4, "far": 100, "be": True, "trail": False, "trail_r": 1}
RESTORE = {"grid": False, "grid_rec": False, "grid_oos": False, "grid_keys": [], "trail_map": {}, "grid_cfg": DEFAULT_CFG}


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip("login failed")
    yield ss
    # restore real admin config flags; grid_keys are not accepted by PUT /autotrade/config -> clear via apply off
    ss.put(f"{BASE_URL}/api/autotrade/config", json={"grid": False, "grid_rec": False, "grid_oos": False})
    _clear_keys(ss)


def _clear_keys(ss):
    keys = ss.get(f"{BASE_URL}/api/autotrade/state").json()["config"].get("grid_keys") or []
    if keys:
        ss.post(f"{BASE_URL}/api/autotrade/grid/apply", json={"keys": keys, "on": False})


def put(s, body):
    return s.put(f"{BASE_URL}/api/autotrade/config", json=body)


def grid(s):
    r = s.get(f"{BASE_URL}/api/autotrade/grid", timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


def cfg(s):
    return s.get(f"{BASE_URL}/api/autotrade/state").json()["config"]


# Grid GET shape (default cfg)
def test_grid_shape_default(s):
    g = grid(s)
    for k in ("cfg", "plan", "trails", "keys", "trail_map", "rows", "rec", "job", "ea_need"):
        assert k in g, k
    assert g["ea_need"] == 6
    assert [p["at"] for p in g["plan"]] == [70, 77.5, 85, 92.5, 100]
    assert g["plan"][0]["pct"] == 70
    row = g["rows"][0]
    for k in ("base_r", "grid_r", "trail", "best_r", "gain_r", "rec", "key"):
        assert k in row


# grid_cfg validation
@pytest.mark.parametrize("bad", [
    {"first_pct": 70, "first_at": 80, "steps": 4, "far": 70},
    {"first_pct": 70, "first_at": 70, "steps": 0, "far": 100},
    {"first_pct": 70, "first_at": 70, "steps": 11, "far": 100},
    {"first_pct": 4, "first_at": 70, "steps": 4, "far": 100},
    {"first_pct": 101, "first_at": 70, "steps": 4, "far": 100},
    {"first_pct": 70, "first_at": 9, "steps": 4, "far": 100},
    {"first_pct": 70, "first_at": 101, "steps": 4, "far": 300},
    {"first_pct": 70, "first_at": 70, "steps": 4, "far": 301},
])
def test_grid_cfg_validation(s, bad):
    assert put(s, {"grid_cfg": bad}).status_code == 422


# trailing on (sig unchanged -> no recompute) gives rows a trail; apply on/off; unknown keys ignored
def test_apply_with_trail(s):
    assert put(s, {"grid_cfg": {**DEFAULT_CFG, "trail": True}}).status_code == 200
    g = grid(s)
    assert not g["job"]["running"], "trail toggle must not trigger recompute"
    with_trail = [r for r in g["rows"] if r["trail"]]
    print("rows with trail:", len(with_trail), "of", len(g["rows"]))
    keys = [g["rows"][0]["key"], g["rows"][1]["key"], "ZZZ|NOPE"]
    if with_trail:
        keys.append(with_trail[0]["key"])
    r = s.post(f"{BASE_URL}/api/autotrade/grid/apply", json={"keys": keys, "on": True})
    assert r.status_code == 200
    assert "ZZZ|NOPE" not in r.json()["keys"]
    c = cfg(s)
    rows = {x["key"]: x for x in g["rows"]}
    for k in keys[:2] + keys[3:]:
        assert k in c["grid_keys"]
        if rows[k]["trail"]:
            assert c["trail_map"][k] == rows[k]["trail"]
        else:
            assert k not in c["trail_map"]
    r = s.post(f"{BASE_URL}/api/autotrade/grid/apply", json={"keys": keys[:1], "on": False})
    assert r.status_code == 200
    c = cfg(s)
    assert keys[0] not in c["grid_keys"] and keys[1] in c["grid_keys"]
    put(s, {"grid_cfg": DEFAULT_CFG})
    _clear_keys(s)
    # NOTE: trail_map entries are NOT removed by apply on:false and there is no API to clear trail_map (reported)


# OOS mode + oos-drop
def test_oos(s):
    put(s, {"grid_oos": False})
    assert s.post(f"{BASE_URL}/api/autotrade/grid/oos-drop").status_code == 409
    put(s, {"grid_oos": True, "grid_rec": False})
    g = grid(s)
    assert g["oos"] is True and g["mid"]
    row = g["rows"][0]
    for k in ("n1", "n2", "gain2_r", "income2_r", "base2_r"):
        assert k in row, k
    bad = {r["key"] for r in g["rows"] if r.get("gain2_r") is not None and r["gain2_r"] < 0}
    r = s.post(f"{BASE_URL}/api/autotrade/grid/oos-drop")
    assert r.status_code == 200
    d = r.json()
    assert set(d["removed"]) == bad
    c = cfg(s)
    assert c["grid_rec"] is True
    assert not (set(c["grid_keys"]) & bad)
    print("oos removed", len(bad), "kept", len(c["grid_keys"]))
    put(s, {"grid_oos": False, "grid_rec": False})
    _clear_keys(s)


# Journal includes live breakouts
def test_trades_bo(s):
    a = s.get(f"{BASE_URL}/api/trades", params={"money": "true", "limit": 1000}).json()
    bo = [t for t in a if t.get("kind") == "bo"]
    print("bo rows:", len(bo), "total", len(a))
    assert all(t["strategy"] == "BO" for t in bo)
    only = s.get(f"{BASE_URL}/api/trades", params={"strategy": "BO"}).json()
    assert only and all(t.get("kind") == "bo" for t in only)
    bt = s.get(f"{BASE_URL}/api/trades", params={"source": "backtest", "limit": 200}).json()
    assert not any(t.get("kind") == "bo" for t in bt)
    op = s.get(f"{BASE_URL}/api/trades", params={"strategy": "BO", "status": "open"}).json()
    assert all(t["status"] == "open" for t in op)


# open positions
def test_positions_open(s):
    r = s.get(f"{BASE_URL}/api/positions/open", timeout=120)
    assert r.status_code == 200
    d = r.json()
    for k in ("rows", "total_r", "total_usd"):
        assert k in d
    for x in d["rows"]:
        for k in ("price", "float_r", "float_usd", "usd_src"):
            assert k in x
    exp = round(sum(x["float_r"] for x in d["rows"] if x["float_r"] is not None), 2)
    assert abs(exp - d["total_r"]) < 0.02
    print("open positions:", d["n"], d["total_r"], d["total_usd"], [(x["symbol"], x["kind"], x["float_r"], x["usd_src"]) for x in d["rows"]])


def _wait(s, limit=420):
    t0 = time.time()
    while time.time() - t0 < limit:
        g = grid(s)
        if not g["job"]["running"] and g["computed"] == g["total"]:
            return g
        time.sleep(10)
    pytest.fail(f"recompute not finished: {g['job']} {g['computed']}/{g['total']}")


# custom cfg -> plan + background recompute; then restore default (also recomputes)
def test_custom_cfg_and_restore(s):
    r = put(s, {"grid_cfg": {"first_pct": 50, "first_at": 60, "steps": 3, "far": 150, "be": True, "trail": False, "trail_r": 1}})
    assert r.status_code == 200
    g = grid(s)
    assert [p["at"] for p in g["plan"]] == [60, 90, 120, 150]
    assert g["plan"][0]["pct"] == 50 and all(abs(p["pct"] - 16.67) < 0.01 for p in g["plan"][1:])
    assert g["ea_need"] == 7
    assert g["job"]["running"], g["job"]
    g = _wait(s)
    print("custom computed", g["computed"], g["total"], "gain", g.get("gain_r"))
    assert put(s, {"grid_cfg": DEFAULT_CFG}).status_code == 200
    g = _wait(s)
    assert g["ea_need"] == 6
