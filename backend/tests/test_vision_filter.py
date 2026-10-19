# Vision (CNN photo-filter) + health endpoint regression tests
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
S = requests.Session()


def state():
    r = S.get(f"{BASE_URL}/api/vision/state", timeout=60)
    assert r.status_code == 200
    return r.json()


def bo_total():
    r = S.get(f"{BASE_URL}/api/breakouts/stats", timeout=120)
    assert r.status_code == 200
    return r.json()


# Health
def test_health_api():
    r = S.get(f"{BASE_URL}/api/health", timeout=30)
    assert r.status_code == 200 and r.json() == {"status": "ok"}


# State structure
@pytest.mark.parametrize("kind", ["main", "bo"])
def test_state_structure(kind):
    d = state()
    assert "status" in d and "running" in d["status"]
    assert set(d["kinds"].keys()) == {"main", "bo"}
    cfg, m = d[kind]["config"], d[kind]["model"]
    assert isinstance(cfg["on"], bool) and isinstance(cfg["pairs"], list)
    assert m is not None, "model not trained"
    for k in ["acc_test", "base_test", "without", "with", "delta_all", "delta_selected", "confirm", "pairs", "per_pair", "examples", "hist"]:
        assert k in m, k
    assert "params" not in m and "_id" not in m
    assert all("img" not in e for e in m["examples"])
    assert 0 <= m["acc_test"] <= 100 and 0 <= m["base_test"] <= 100
    assert set(m["pairs"]) <= set(m["per_pair"].keys())
    for s in m["pairs"]:
        assert m["per_pair"][s]["n"] >= 5 and m["per_pair"][s]["delta"] > 0
    print(kind, "acc", m["acc_test"], "base", m["base_test"], "delta_all", m["delta_all"], "pairs", len(m["pairs"]), "examples", len(m["examples"]))


# Example PNGs
@pytest.mark.parametrize("kind", ["main", "bo"])
def test_example_png(kind):
    r = S.get(f"{BASE_URL}/api/vision/example/{kind}/0", timeout=30)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    r = S.get(f"{BASE_URL}/api/vision/example/{kind}/99", timeout=30)
    assert r.status_code == 404


def test_example_bad_kind():
    assert S.get(f"{BASE_URL}/api/vision/example/xxx/0", timeout=30).status_code == 422


def test_example_negative_index():
    r = S.get(f"{BASE_URL}/api/vision/example/bo/-1", timeout=30)
    print("negative index status", r.status_code)
    assert r.status_code == 404, "negative index returns last example instead of 404"


# Main config persists
def test_main_config_persist():
    m = state()["main"]["model"]
    pairs = m["pairs"][:2] or list(m["per_pair"].keys())[:2]
    try:
        r = S.put(f"{BASE_URL}/api/vision/main", json={"on": True, "pairs": [p.lower() for p in pairs]}, timeout=60)
        assert r.status_code == 200
        assert r.json()["on"] is True and r.json()["pairs"] == [p.upper() for p in pairs]
        c = state()["main"]["config"]
        assert c["on"] is True and c["pairs"] == [p.upper() for p in pairs]
    finally:
        r = S.put(f"{BASE_URL}/api/vision/main", json={"on": False, "pairs": []}, timeout=60)
        assert r.status_code == 200
    c = state()["main"]["config"]
    assert c == {"on": False, "pairs": []}


# BO config changes stats
def test_bo_config_changes_stats():
    m = state()["bo"]["model"]
    pairs = list(m["per_pair"].keys())
    before = bo_total()
    try:
        r = S.put(f"{BASE_URL}/api/vision/bo", json={"on": True, "pairs": pairs}, timeout=60)
        assert r.status_code == 200 and r.json()["on"] is True
        assert state()["bo"]["config"]["on"] is True
        after = None
        for _ in range(12):
            after = bo_total()
            if str(after.get("total")) != str(before.get("total")):
                break
            time.sleep(10)
        print("before total", before.get("total"), "after total", after.get("total"))
        assert str(after.get("total")) != str(before.get("total"))
    finally:
        r = S.put(f"{BASE_URL}/api/vision/bo", json={"on": False, "pairs": []}, timeout=60)
        assert r.status_code == 200
    assert state()["bo"]["config"] == {"on": False, "pairs": []}


def test_bad_kind_put():
    assert S.put(f"{BASE_URL}/api/vision/xxx", json={"on": True}, timeout=30).status_code == 422
