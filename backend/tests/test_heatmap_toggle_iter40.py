# Heatmap "Прибыль $" + toggle (disable red / enable) API tests — iteration 40
import json
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
BACKUP = json.load(open("/app/memory/blocked_backup_heatmap.json"))
FAKE = "TESTFAKE|S2"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"})
    if r.status_code != 200:
        pytest.skip("login failed")
    yield ss
    # restore: remove anything we added (never re-enable backup keys)
    cur = ss.get(f"{BASE_URL}/api/prune/state").json()["blocked"]
    extra = [k for k in cur if k not in BACKUP["blocked"]]
    if extra:
        ss.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": extra, "off": False})
    missing = [k for k in BACKUP["blocked"] if k not in cur]
    if missing:
        ss.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": missing, "off": True})


def blocked(s):
    return s.get(f"{BASE_URL}/api/prune/state").json()["blocked"]


# auth
def test_guest_401():
    r = requests.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": [FAKE], "off": True})
    assert r.status_code == 401


def test_baseline_equals_backup(s):
    assert sorted(blocked(s)) == sorted(BACKUP["blocked"])


# stats shape
def test_stats_usd_fields(s):
    r = s.get(f"{BASE_URL}/api/stats", params={"source": "all"})
    assert r.status_code == 200
    d = r.json()
    for k in ("blocked", "usd_basis", "matrix", "total", "by_group", "pairs", "strategies", "equity_portfolio"):
        assert k in d
    b = d["usd_basis"]
    assert abs(b["risk_usd"] - round(b["deposit"] * b["risk_pct"] / 100, 2)) < 0.01
    cells = [c for row in d["matrix"].values() for c in row.values()]
    assert cells and all("usd" in c for c in cells)
    # usd == sum(R) * risk_usd approx -> sign of usd matches sign of avg_r
    for c in cells:
        if c["avg_r"] > 0.01:
            assert c["usd"] > 0
        if c["avg_r"] < -0.01:
            assert c["usd"] < 0
    assert sorted(d["blocked"]) == sorted(blocked(s))


def test_stats_group_filter(s):
    from_all = s.get(f"{BASE_URL}/api/stats").json()
    d = s.get(f"{BASE_URL}/api/stats", params={"group": "indices"}).json()
    assert set(d["matrix"]).issubset(set(d["pairs"]) | set(from_all["matrix"]))
    assert len(d["matrix"]) < len(from_all["matrix"])


def test_stats_as_auto_includes_blocked(s):
    d = s.get(f"{BASE_URL}/api/stats", params={"as_auto": True}, timeout=120).json()
    blk = d["blocked"]
    present = [k for k in blk if k.split("|")[1] in d["matrix"].get(k.split("|")[0], {})]
    # blocked combos with history should still be visible
    assert len(present) > 0


# toggle
def test_invalid_keys_ignored(s):
    r = s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": ["NOPIPE", "EURUSD|ZZZ", "A|B|S2"], "off": True})
    assert r.status_code == 200
    assert r.json()["changed"] == []
    assert sorted(blocked(s)) == sorted(BACKUP["blocked"])


def test_toggle_off_on_fake(s):
    r = s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": [FAKE, FAKE], "off": True})
    assert r.status_code == 200
    assert r.json()["changed"] == [FAKE]
    assert FAKE in r.json()["blocked"]
    assert FAKE in blocked(s)
    # idempotent
    assert s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": [FAKE], "off": True}).json()["changed"] == []
    st = s.get(f"{BASE_URL}/api/prune/state").json()
    log = json.dumps(st.get("log", st))
    assert "heatmap" in log
    r = s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": [FAKE], "off": False})
    assert r.json()["changed"] == [FAKE]
    assert FAKE not in blocked(s)


def test_toggle_real_red_cell_reflected_in_stats(s):
    d = s.get(f"{BASE_URL}/api/stats", params={"group": "indices"}).json()
    red = [f"{p}|{st}" for p, row in d["matrix"].items() for st, c in row.items()
           if c["usd"] < 0 and f"{p}|{st}" not in d["blocked"] and f"{p}|{st}" not in BACKUP["pruned"]]
    if not red:
        pytest.skip("no red enabled cells in indices")
    k = red[0]
    assert s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": [k], "off": True}).json()["changed"] == [k]
    d2 = s.get(f"{BASE_URL}/api/stats", params={"group": "indices"}).json()
    assert k in d2["blocked"]
    assert s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": [k], "off": False}).json()["changed"] == [k]
    assert k not in blocked(s)


def test_bad_body_422(s):
    assert s.post(f"{BASE_URL}/api/heatmap/toggle", json={"keys": "x"}).status_code == 422
