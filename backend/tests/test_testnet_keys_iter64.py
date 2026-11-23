# Iteration 64: Bybit testnet keys window (PUT/DELETE /api/testnet/keys), check error reporting, tester minor fixes, self toggles held changes
import os
import threading
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
EXISTING = "D1 EMA50 + H4 FVG"
OLD_RUN = "9ddbe1aa-96e8-4ff2-b2ed-0e30ab525d51"
STATE = {}


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip("login failed")
    STATE["tn0"] = ss.get(f"{BASE_URL}/api/testnet").json()["config"]
    yield ss
    # cleanup: fake keys removed, runs out of history and deleted, self toggles off, engine.target restored
    ss.delete(f"{BASE_URL}/api/testnet/keys")
    ss.put(f"{BASE_URL}/api/testnet/config", json={"mode": "off", "strategies": [], "env": "testnet", "leverage": 5})
    for rid in STATE.get("runs", []):
        ss.delete(f"{BASE_URL}/api/tester/runs/{rid}/history")
    for k in ("rec:tag:early_tp", "rec:target:S3"):
        ss.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": k, "on": False})
    if STATE.get("t0") is not None:  # undo a leftover target change (known held-change bug)
        ss.put(f"{BASE_URL}/api/settings", json={"engine": {"target": STATE["t0"]}})


# ---------- testnet check ----------
class TestTestnetCheck:
    def test_check_reports_real_error_twice(self, s):
        for _ in range(2):  # second call must not hit a cached empty instrument list
            d = s.post(f"{BASE_URL}/api/testnet/check").json()
            assert d["ok"] is False
            assert "рыночные данные доступны" not in (d.get("error") or "")
            assert d.get("error"), d
            assert d.get("instruments", 0) == 0 or "instruments" not in d

    def test_config_public_shape(self, s):
        c = s.get(f"{BASE_URL}/api/testnet").json()["config"]
        assert c["keys_source"] in ("vault", "app", "none")
        assert "secret" not in c and "keys_at" in c
        assert c["key"].startswith("…") or c["key"] == ""


# ---------- testnet keys ----------
class TestTestnetKeys:
    def test_short_keys_422(self, s):
        assert s.put(f"{BASE_URL}/api/testnet/keys", json={"key": "short", "secret": "TEST_secret123"}).status_code == 422
        assert s.put(f"{BASE_URL}/api/testnet/keys", json={"key": "TEST_key12345", "secret": "1234567"}).status_code == 422
        assert s.put(f"{BASE_URL}/api/testnet/keys", json={"key": "TEST_key12345"}).status_code == 422

    def test_put_fake_keys_then_delete(self, s):
        r = s.put(f"{BASE_URL}/api/testnet/keys", json={"key": "TEST_fakekeyABCD", "secret": "TEST_fakesecretXYZ9"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["config"]["keys_source"] == "app"
        assert d["config"]["from_env"] is False
        assert d["config"]["keys_at"]
        assert d["config"]["key"].endswith("ABCD") and "TEST_fake" not in d["config"]["key"]
        assert "TEST_fakesecretXYZ9" not in r.text
        assert d["check"]["ok"] is False and d["check"]["error"]
        g = s.get(f"{BASE_URL}/api/testnet")
        assert "TEST_fakesecretXYZ9" not in g.text and "TEST_fakekeyABCD" not in g.text
        assert g.json()["config"]["keys_source"] == "app"
        # delete → back to vault
        dl = s.delete(f"{BASE_URL}/api/testnet/keys")
        assert dl.status_code == 200
        dd = dl.json()
        assert dd["config"]["keys_source"] == STATE["tn0"]["keys_source"]
        assert dd["config"]["keys_at"] is None
        assert dd["config"]["key"] == STATE["tn0"]["key"]
        print("DELETE response check:", dd.get("check"))

    def test_guest_russian_error(self):
        for m, p in (("put", "/api/testnet/keys"), ("delete", "/api/testnet/keys"), ("post", "/api/testnet/check"), ("put", "/api/testnet/config")):
            r = getattr(requests, m)(f"{BASE_URL}{p}", json={"key": "TEST_aaaaaaaa", "secret": "TEST_bbbbbbbb"})
            assert r.status_code == 401, (p, r.status_code)
            assert any("\u0400" <= ch <= "\u04FF" for ch in r.json().get("detail", "")), r.text
        # guests get a read-only showcase (by design); proxy must be redacted
        g = requests.get(f"{BASE_URL}/api/testnet").json()["config"]
        assert not g.get("proxy") and "secret" not in g


# ---------- tester ----------
def _sid(s):
    return next(x["id"] for x in s.get(f"{BASE_URL}/api/tester/strategies").json() if x["name"] == EXISTING)


class TestTester:
    def test_chart_capped(self, s):
        d = s.get(f"{BASE_URL}/api/tester/runs/{OLD_RUN}/chart", params={"symbol": "EURUSD"}).json()
        assert len(d["candles"]) <= 6000
        assert "cut" in d and isinstance(d["cut"], bool)
        print("chart", len(d["candles"]), "cut", d["cut"])

    def test_new_run_coverage_open(self, s):
        sid = _sid(s)
        for _ in range(30):
            r = s.post(f"{BASE_URL}/api/tester/strategies/{sid}/run", json={"symbols": ["EURUSD", "XAUUSD"], "years": 1})
            if r.status_code != 409:
                break
            time.sleep(4)
        assert r.status_code == 200, r.text
        rid = r.json()["run_id"]
        STATE.setdefault("runs", []).append(rid)
        end = time.time() + 240
        while time.time() < end:
            run = s.get(f"{BASE_URL}/api/tester/runs/{rid}").json()
            if run["status"] != "running":
                break
            time.sleep(4)
        assert run["status"] == "done", run
        STATE["rid"] = rid
        cov = run["result"]["coverage"]
        tot = 0
        for sym, c in cov.items():
            assert "open" in c and isinstance(c["open"], int), c
            tot += c["trades"]
        n = run["result"]["metrics"]["n"]
        print("coverage", cov, "metrics.n", n)
        assert tot == n

    def test_history_atomic(self, s):
        rid = STATE.get("rid")
        if not rid:
            pytest.skip("no run")
        before = s.get(f"{BASE_URL}/api/tester/runs/{rid}").json()
        res = []

        def post():
            res.append(s.post(f"{BASE_URL}/api/tester/runs/{rid}/history"))
        th = [threading.Thread(target=post) for _ in range(2)]
        [t.start() for t in th]
        [t.join() for t in th]
        codes = sorted(r.status_code for r in res)
        print("parallel", [(r.status_code, r.text) for r in res])
        ok = [r for r in res if r.status_code == 200]
        assert ok
        added = ok[0].json()["added"]
        for r in res:
            if r.status_code == 409:
                assert "уже добавляются" in r.json()["detail"]
            else:
                assert r.json()["added"] == added
        after = s.get(f"{BASE_URL}/api/tester/runs/{rid}").json()
        assert after["history_n"] == added
        rm = s.delete(f"{BASE_URL}/api/tester/runs/{rid}/history").json()
        assert rm["removed"] == added, (rm, added, codes, before.get("in_history"))


# ---------- self toggles ----------
class TestSelfToggles:
    def _t(self, s):
        return s.get(f"{BASE_URL}/api/self/toggles").json()

    def test_early_tp_then_target_s3(self, s):
        st = self._t(s)
        keys = {i["key"]: i for i in st["recs"]}
        if "rec:tag:early_tp" not in keys or "rec:target:S3" not in keys:
            pytest.skip("recs missing")
        t0 = st["target"].get("S3")
        STATE["t0"] = st["target"]
        # A: early_tp first, then target:S3 — turning off early_tp keeps S3 fractal
        s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:tag:early_tp", "on": True})
        a = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:target:S3", "on": True}).json()
        assert a["target"]["S3"] == "fractal"
        b = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:tag:early_tp", "on": False}).json()
        assert b["target"]["S3"] == "fractal", b["target"]
        assert b["target"].get("S1") == STATE["t0"].get("S1")
        c = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:target:S3", "on": False}).json()
        print("after both off", c["target"])
        assert c["target"]["S3"] == t0, f"S3 not restored after all recs off: {c['target']}"

    def test_target_s3_then_early_tp(self, s):
        t0 = self._t(s)["target"].get("S3")
        s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:target:S3", "on": True})
        s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:tag:early_tp", "on": True})
        b = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:tag:early_tp", "on": False}).json()
        assert b["target"]["S3"] == "fractal"
        c = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:target:S3", "on": False}).json()
        assert c["target"]["S3"] == t0, c["target"]
