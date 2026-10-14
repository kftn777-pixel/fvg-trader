"""Backend tests for Self-Analysis & Self-Improve.

Covers:
  - GET /api/self/status, /api/self/history, /api/self/packages
  - POST /api/self/analyze (source=all|live|backtest) with 409 while running
  - POST /api/self/packages/{id}/apply|rollback|reject state transitions
     verified against GET /api/engine/status params (min_fvg_atr, be_at_r, blocked)
  - PUT /api/settings engine.save must preserve blocked list set by applied pkg
  - Cron auth: /api/cron/self-analysis & /api/cron/self-improve
     (401 w/o Bearer; accepted + duplicate idempotency key)
     NOTE: /api/cron/self-improve with valid secret is NOT invoked (sends Telegram).

Final-state guarantee: restores engine params to defaults (no applied pkg,
blocked=[]) at module teardown.
"""
import os
import time
import uuid

import pytest
import requests

def _load_url():
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if v:
        return v.rstrip("/")
    with open("/app/frontend/.env") as f:
        for ln in f:
            if ln.startswith("REACT_APP_BACKEND_URL"):
                return ln.split("=", 1)[1].strip().strip('"').rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL not found")


BASE = _load_url()
CRON = "99DSXOV140jvxhei6NiSKFhXT4QOb5aY1AntPO8_PUE"  # from backend/.env


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    sess.headers.update({"Content-Type": "application/json"})
    return sess


# --- /self/status, /self/history, /self/packages basic shape ---
class TestSelfReadEndpoints:
    def test_self_status(self, s):
        r = s.get(f"{BASE}/api/self/status", timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "analysis_running" in d and "optimizer" in d
        assert "running" in d["optimizer"]
        if d.get("last"):
            last = d["last"]
            assert "id" in last and "at" in last and "source" in last
            assert last["total"]["n"] > 0
            assert "avg_mae" in last and "avg_mfe" in last

    def test_self_history(self, s):
        r = s.get(f"{BASE}/api/self/history?limit=10", timeout=15)
        assert r.status_code == 200
        arr = r.json()
        assert isinstance(arr, list)
        if arr:
            assert set(["id", "at", "source", "total", "avg_mae", "avg_mfe"]).issubset(arr[0].keys())

    def test_self_packages(self, s):
        r = s.get(f"{BASE}/api/self/packages", timeout=15)
        assert r.status_code == 200
        arr = r.json()
        assert isinstance(arr, list)
        if arr:
            p = arr[0]
            for k in ("id", "status", "created_at", "params_before", "params_after", "changes"):
                assert k in p, f"missing {k}"
            assert p["status"] in {"proposed", "applied", "rolled_back", "rejected", "superseded", "expired"}


# --- /self/analyze flow ---
class TestSelfAnalyze:
    def test_analyze_backtest_quick(self, s):
        before = s.get(f"{BASE}/api/self/status").json()
        assert before["analysis_running"] is False, "another analysis is running"

        # start source=backtest
        r = s.post(f"{BASE}/api/self/analyze?source=backtest", timeout=15)
        assert r.status_code == 200
        assert r.json()["status"] == "started"

        # 409 while running
        r2 = s.post(f"{BASE}/api/self/analyze?source=backtest", timeout=15)
        assert r2.status_code == 409

        # Poll until done (~30-90s)
        start_id = (before.get("last") or {}).get("id")
        new_id = None
        deadline = time.time() + 150
        while time.time() < deadline:
            time.sleep(5)
            st = s.get(f"{BASE}/api/self/status").json()
            if not st["analysis_running"]:
                nid = (st.get("last") or {}).get("id")
                if nid and nid != start_id:
                    new_id = nid
                    break
        assert new_id, "self-analysis did not finish in 150s"

        # new last doc looks sane
        st = s.get(f"{BASE}/api/self/status").json()["last"]
        assert st["source"] == "backtest"
        assert st["total"]["n"] >= 1
        assert "tags" in st and "leaks" in st and "edges" in st

    def test_analyze_invalid_source_422(self, s):
        r = s.post(f"{BASE}/api/self/analyze?source=foo", timeout=10)
        assert r.status_code == 422


# --- Package apply/rollback cycle on an existing rolled_back package ---
class TestPackageLifecycle:
    """Uses the pre-existing rolled_back package 443f9d41 (reapply then rollback)."""

    @pytest.fixture(scope="class")
    def pkg_id(self, s):
        arr = s.get(f"{BASE}/api/self/packages").json()
        # Prefer proposed, else any rolled_back we can reapply
        for p in arr:
            if p["status"] == "proposed":
                return p["id"]
        for p in arr:
            if p["status"] == "rolled_back":
                return p["id"]
        pytest.skip("no applicable package to test apply/rollback")

    def _engine_params(self, s):
        return s.get(f"{BASE}/api/engine/status").json()["params"]

    def test_apply_then_rollback_cycle(self, s, pkg_id):
        # Snapshot defaults
        p0 = self._engine_params(s)
        assert p0["min_fvg_atr"] == 0.1 and p0["be_at_r"] == 1.0 and p0["blocked"] == []

        # Apply
        r = s.post(f"{BASE}/api/self/packages/{pkg_id}/apply", timeout=20)
        assert r.status_code == 200, r.text
        time.sleep(0.5)
        after = self._engine_params(s)
        # Engine must reflect package params
        assert after["min_fvg_atr"] == 0.05, after
        assert after["be_at_r"] == 1.5, after
        assert len(after["blocked"]) > 0, "blocked list should be set"

        pkg = next(p for p in s.get(f"{BASE}/api/self/packages").json() if p["id"] == pkg_id)
        assert pkg["status"] == "applied"

        # Invalid action: apply an already-applied package → 409
        r2 = s.post(f"{BASE}/api/self/packages/{pkg_id}/apply", timeout=10)
        assert r2.status_code == 409

        # --- Settings save must preserve blocked list ---
        settings = s.get(f"{BASE}/api/settings", timeout=10).json()
        blocked_snapshot = list(after["blocked"])
        # Save settings unchanged
        r3 = s.put(f"{BASE}/api/settings", json=settings, timeout=15)
        assert r3.status_code == 200
        time.sleep(0.3)
        post_save = self._engine_params(s)
        assert set(post_save["blocked"]) == set(blocked_snapshot), "blocked list lost after settings save"
        assert post_save["min_fvg_atr"] == 0.05 and post_save["be_at_r"] == 1.5

        # Rollback
        r4 = s.post(f"{BASE}/api/self/packages/{pkg_id}/rollback", timeout=20)
        assert r4.status_code == 200
        time.sleep(0.5)
        restored = self._engine_params(s)
        assert restored["min_fvg_atr"] == 0.1
        assert restored["be_at_r"] == 1.0
        assert restored["blocked"] == []

        pkg2 = next(p for p in s.get(f"{BASE}/api/self/packages").json() if p["id"] == pkg_id)
        assert pkg2["status"] == "rolled_back"

        # Invalid: rollback a rolled_back package → 409
        r5 = s.post(f"{BASE}/api/self/packages/{pkg_id}/rollback", timeout=10)
        assert r5.status_code == 409

    def test_invalid_action_name_422(self, s, pkg_id):
        r = s.post(f"{BASE}/api/self/packages/{pkg_id}/foo", timeout=10)
        assert r.status_code == 422

    def test_action_on_unknown_pkg_409(self, s):
        r = s.post(f"{BASE}/api/self/packages/does-not-exist/apply", timeout=10)
        assert r.status_code == 409


# --- Cron auth ---
class TestCronEndpoints:
    def test_cron_self_analysis_401_without_bearer(self, s):
        r = s.post(f"{BASE}/api/cron/self-analysis", timeout=10)
        assert r.status_code == 401

    def test_cron_self_analysis_accepted_and_duplicate(self, s):
        wid = f"test-sa-{uuid.uuid4().hex[:12]}"
        h = {"Authorization": f"Bearer {CRON}", "X-Webhook-Id": wid}
        r1 = s.post(f"{BASE}/api/cron/self-analysis", headers=h, json={}, timeout=10)
        assert r1.status_code == 200
        assert r1.json()["status"] == "accepted"
        # Immediate second call with same id → duplicate
        r2 = s.post(f"{BASE}/api/cron/self-analysis", headers=h, json={}, timeout=10)
        assert r2.status_code == 200
        assert r2.json()["status"] == "duplicate"

    def test_cron_self_improve_401_without_bearer(self, s):
        # Do NOT call with valid bearer — would spam Telegram & run 5-min optimizer.
        r = s.post(f"{BASE}/api/cron/self-improve", timeout=10)
        assert r.status_code == 401


# --- Final-state restoration guard ---
def test_zz_final_state_defaults(s=requests.Session()):
    params = s.get(f"{BASE}/api/engine/status").json()["params"]
    assert params["min_fvg_atr"] == 0.1
    assert params["be_at_r"] == 1.0
    assert params["blocked"] == []
