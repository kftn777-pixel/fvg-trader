# Tuner API regression tests (auth, guards, result structure, overfitting rules). Requires a finished tuner result in db.tuner 'last'.
# Run-guard tests (409 while running) are in test_while_running and only run when TUNER_EXPECT_RUNNING=1.
import os
import pytest
import requests

BASE = (os.environ.get('REACT_APP_BACKEND_URL') or open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]).rstrip('/')
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip("login failed")
    return x


# Auth guard
def test_tuner_requires_auth():
    # guests get read-only GET by design (admin demo mode); writes are denied
    assert requests.post(f"{BASE}/api/tuner/run", json={"engine": False}, timeout=30).status_code in (401, 403)
    assert requests.post(f"{BASE}/api/tuner/stop", timeout=30).status_code in (401, 403)
    assert requests.post(f"{BASE}/api/tuner/apply/bal", timeout=30).status_code in (401, 403)


# Stale-state guard: a finished/dead job must not report running from the DB doc
def test_state_running_matches_job(s):
    d = s.get(f"{BASE}/api/tuner", timeout=30).json()
    if d.get("running"):
        assert d.get("stage"), "running=true but empty stage — stale DB 'running' flag after backend restart"


# Unknown variant id → 422 (Literal path param)
def test_apply_unknown_vid(s):
    assert s.post(f"{BASE}/api/tuner/apply/zzz", timeout=30).status_code == 422


@pytest.mark.skipif(os.environ.get("TUNER_EXPECT_RUNNING") != "1", reason="only while a run is active")
def test_while_running(s):
    d = s.get(f"{BASE}/api/tuner", timeout=30).json()
    assert d["running"] is True and d["stage"]
    assert s.post(f"{BASE}/api/tuner/apply/bal", timeout=30).status_code == 409
    # second run request does not start a parallel job
    assert s.post(f"{BASE}/api/tuner/run", json={"engine": False}, timeout=30).json()["started"] is True


def _state(s):
    d = s.get(f"{BASE}/api/tuner", timeout=30).json()
    if d.get("running") or not d.get("variants"):
        pytest.skip("no finished result")
    return d


# Result structure
def test_result_structure(s):
    d = _state(s)
    assert "_id" not in d and "cmap" not in d
    for h in ("h1", "h2"):
        assert set(("r", "final", "dd", "n")) <= set(d["base"][h])
    ids = [v["id"] for v in d["variants"]]
    assert ids == ["r", "r80", "r60", "r40", "r20", "bal", "usd"]
    for v in d["variants"]:
        assert isinstance(v["changes"], list) and isinstance(v["off"], list) and isinstance(v["cfg"], dict) and isinstance(v["engine"], dict)
        for h in ("h1", "h2"):
            assert set(("r", "final", "dd")) <= set(v["m"][h])
    assert d["log"] and set(("v", "h", "r1", "r2", "ok")) <= set(d["log"][0])
    assert d["tested"] >= len(d["log"])
    assert d["finished"]


# Overfitting rules per variant
def test_variant_rules(s):
    d = _state(s)
    b = d["base"]
    v = {x["id"]: x for x in d["variants"]}
    r, u, bal = v["r"]["m"], v["usd"]["m"], v["bal"]["m"]
    assert r["h1"]["r"] >= b["h1"]["r"]
    assert r["h2"]["r"] >= 0.95 * b["h2"]["r"] - 1e-6 or b["h2"]["r"] < 0
    assert u["h1"]["final"] >= b["h1"]["final"]
    if v["bal"]["changes"]:
        assert bal["h1"]["r"] >= b["h1"]["r"] and bal["h1"]["final"] >= b["h1"]["final"]
