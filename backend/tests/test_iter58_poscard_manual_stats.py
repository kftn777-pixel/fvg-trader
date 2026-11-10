# Iter58: manual-closed stats, datacheck report, position-card actions API (seeded MT5 position uitestpc01)
import os
import subprocess
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
EMAIL, PWD = "kftn777@gmail.com", "Fvg-djAsnjlSIrtm"
OID, TID = "uitestpc01", "uitest-poscard-trade"
SEED = "import sys; sys.path.insert(0,'/app/backend'); sys.argv=['x'{extra}]; exec(open('/app/backend/tests/seed_poscard_ui.py').read())"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PWD}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("access_token") or r.json().get("token")
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


# ---- stats manual_closed ----
class TestManualClosedStats:
    def test_stats_live_manual_closed(self, s):
        r = s.get(f"{BASE_URL}/api/stats", params={"source": "live"}, timeout=60)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        mc = d["manual_closed"]
        for k in ("total", "auto", "by_strategy", "by_symbol"):
            assert k in mc
        print("total n", d["total"]["n"], "manual", mc["total"]["n"], "auto", mc["auto"]["n"])
        assert d["total"]["n"] == mc["total"]["n"] + mc["auto"]["n"]
        assert mc["total"]["n"] == 12
        assert sum(v["n"] for v in mc["by_strategy"].values()) == mc["total"]["n"]
        assert sum(v["n"] for v in mc["by_symbol"].values()) == mc["total"]["n"]


# ---- datacheck ----
class TestDatacheck:
    def test_datacheck_report(self, s):
        r = s.get(f"{BASE_URL}/api/datacheck", timeout=110)
        assert r.status_code == 200, r.text[:300]
        assert r.json() == {"bad": []}

    def test_datacheck_guest_readonly(self):
        # guest mode: GETs are read-only on admin data (by design); POSTs need login
        r = requests.get(f"{BASE_URL}/api/datacheck", timeout=110)
        assert r.status_code == 200 and "bad" in r.json()
        r = requests.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "early_on"}, timeout=60)
        assert r.status_code == 401


# ---- position card actions ----
@pytest.fixture(scope="class")
def seeded(mdb):
    had_state = mdb.ea_state.find_one({"_id": "ea"})
    out = subprocess.run(["python", "-c", SEED.format(extra="")], cwd="/app/backend", capture_output=True, text=True, timeout=110)
    assert "seeded" in out.stdout, out.stdout + out.stderr
    if not had_state:
        mdb.ea_state.update_one({"_id": "ea"}, {"$set": {"ver": 10}}, upsert=True)
    yield mdb
    rev = [t["id"] for t in mdb.trades.find({"reverse_of": OID}, {"id": 1})]
    if rev:
        oids = [o["oid"] for o in mdb.ea_orders.find({"ref": {"$in": rev}}, {"oid": 1})]
        mdb.ea_commands.delete_many({"oid": {"$in": oids}})
        mdb.ea_orders.delete_many({"ref": {"$in": rev}})
        mdb.trades.delete_many({"id": {"$in": rev}})
    subprocess.run(["python", "-c", SEED.format(extra=",'--remove'")], cwd="/app/backend", capture_output=True, text=True, timeout=110)
    if not had_state:
        mdb.ea_state.delete_one({"_id": "ea"})


def _done(mdb):
    mdb.ea_commands.update_many({"oid": OID, "status": {"$in": ["new", "sent"]}}, {"$set": {"status": "done"}})


class TestPosCardActions:
    def test_get_poscard(self, s, seeded):
        r = s.get(f"{BASE_URL}/api/poscard", timeout=110)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        for k in ("enabled", "model", "job", "cards"):
            assert k in d
        c = next((c for c in d["cards"] if c.get("oid") == OID), None)
        assert c and not c.get("error"), c
        print("card keys", sorted(c.keys()))

    def test_early_on_and_busy(self, s, seeded):
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "early_on"}, timeout=110)
        assert r.status_code == 200, r.text[:300]
        print(r.json()["message"])
        cmd = seeded.ea_commands.find_one({"oid": OID, "status": "new"})
        o = seeded.ea_orders.find_one({"oid": OID})
        assert cmd and cmd["action"].startswith("tp:")
        assert len(o["grid_levels"]) == 5
        assert abs(float(cmd["action"][3:]) - o["tp"]) < 1e-9
        r2 = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "early_off"}, timeout=110)
        assert r2.status_code == 400 and "уже есть неотправленная команда" in r2.json().get("detail", ""), r2.text

    def test_early_off_restores(self, s, seeded):
        _done(seeded)
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "early_off"}, timeout=110)
        assert r.status_code == 200, r.text[:300]
        o = seeded.ea_orders.find_one({"oid": OID})
        t = seeded.trades.find_one({"id": TID})
        assert abs(o["tp"] - t["tp"]) < 1e-9
        assert (o.get("pc") or {}).get("early") is False

    def test_cancel_on_off(self, s, seeded):
        _done(seeded)
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "cancel_on"}, timeout=110)
        print("cancel_on", r.status_code, r.text[:200])
        assert r.status_code in (200, 400)
        _done(seeded)
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "cancel_off"}, timeout=110)
        assert r.status_code == 200, r.text[:300]

    def test_lock(self, s, seeded):
        _done(seeded)
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "lock"}, timeout=110)
        print("lock", r.status_code, r.text[:200])
        assert r.status_code in (200, 400)
        if r.status_code == 200:
            assert seeded.ea_commands.find_one({"oid": OID, "status": "new", "action": {"$regex": "^sl:"}})

    def test_rev_ask_no(self, s, seeded):
        _done(seeded)
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "rev_ask"}, timeout=110)
        assert r.status_code == 200 and r.json()["card"]["state"]["rev_ask"] is True, r.text[:300]
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "rev_no"}, timeout=110)
        assert r.status_code == 200 and r.json()["card"]["state"]["rev_ask"] is False

    def test_rev(self, s, seeded):
        _done(seeded)
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "rev"}, timeout=110)
        print("rev", r.status_code, r.text[:300])
        assert r.status_code in (200, 400)
        if r.status_code == 200:
            t = seeded.trades.find_one({"reverse_of": OID})
            assert t and t["direction"] == "short"
            o = seeded.ea_orders.find_one({"ref": t["id"]})
            assert o and o["status"] == "queued" and OID in (o.get("after") or [])
            assert seeded.ea_commands.find_one({"oid": OID, "action": "close"})

    def test_invalid_action(self, s, seeded):
        r = s.post(f"{BASE_URL}/api/poscard/{OID}/act", json={"action": "bogus"}, timeout=60)
        assert r.status_code == 422

    def test_unknown_oid(self, s):
        r = s.post(f"{BASE_URL}/api/poscard/nonexistent999/act", json={"action": "early_on"}, timeout=60)
        assert r.status_code == 400
