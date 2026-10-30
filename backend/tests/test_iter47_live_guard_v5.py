# Iteration 47: live margin guard v5 — /api/autotrade/guard new fields, EA v5 download, /api/ea/report status=margin
import os
import uuid
import pytest
import requests
from datetime import datetime, timezone
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
RESTORE = {"on": True, "lev": 100, "mc": 100, "manual": False, "guard": False, "guard_pct": 30, "guard_mode": "close"}


def _db():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("access_token") or r.json().get("token")
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    yield ss
    ss.put(f"{BASE_URL}/api/atsim/margin", json=RESTORE, timeout=120)


# Guard status — guard OFF
def test_guard_status_off(s):
    assert s.put(f"{BASE_URL}/api/atsim/margin", json=RESTORE, timeout=120).status_code == 200
    d = s.get(f"{BASE_URL}/api/autotrade/guard", timeout=30).json()
    print(d)
    assert d["on"] is False
    assert d["executor"] == "mt5"
    assert d["warn_at"] == 40.0
    assert isinstance(d["exact_mt5"], bool)


# Guard status — guard ON, warn_at follows guard_pct
@pytest.mark.parametrize("pct,warn", [(30, 40.0), (25, 35.0)])
def test_guard_status_on(s, pct, warn):
    r = s.put(f"{BASE_URL}/api/atsim/margin", json={**RESTORE, "guard": True, "guard_pct": pct}, timeout=120)
    assert r.status_code == 200
    d = s.get(f"{BASE_URL}/api/autotrade/guard", timeout=30).json()
    assert d["on"] is True and d["pct"] == pct and d["warn_at"] == warn
    assert d["executor"] == "mt5"
    if d["live"] is not None:
        assert "exact" in d["live"] and "warned" in d["live"]
    s.put(f"{BASE_URL}/api/atsim/margin", json=RESTORE, timeout=120)


# EA download v5
def test_ea_download_v5(s):
    r = s.get(f"{BASE_URL}/api/autotrade/ea.mq5", params={"url": BASE_URL}, timeout=30)
    assert r.status_code == 200
    t = r.content.decode("utf-8-sig")
    assert '#property version "5.00"' in t
    assert "string PosMargins()" in t and "void DoCheck(" in t
    assert "&ver=5" in t and "&pm=" in t
    assert 'f[0] == "CHECK"' in t
    assert "{{URL}}" not in t and "{{TOKEN}}" not in t and BASE_URL in t


# EA report status=margin stores margin_exact, status unchanged
def test_report_margin(s):
    tok = s.get(f"{BASE_URL}/api/autotrade/state", timeout=30).json()["config"]["token"]
    db = _db()
    oid = "TEST_" + uuid.uuid4().hex[:8]
    db.ea_orders.insert_one({"id": oid, "oid": oid, "source": "main", "ref": "TEST_ref", "app_symbol": "EURUSD", "symbol": "EURUSD",
                             "direction": "long", "type": "limit", "entry": 1.1, "sl": 1.09, "tp": 1.2, "status": "hold_test",
                             "created_at": datetime.now(timezone.utc).isoformat(), "events": []})
    try:
        # status not queued yet (so poll never picks it) -> flip to queued only for the report
        db.ea_orders.update_one({"oid": oid}, {"$set": {"status": "queued"}})
        r = requests.post(f"{BASE_URL}/api/ea/report", data={"token": tok, "oid": oid, "status": "margin", "lots": "0.25", "note": "123.45"}, timeout=30)
        db.ea_orders.update_one({"oid": oid}, {"$set": {"status": "hold_test"}})
        assert r.status_code == 200, r.text
        o = db.ea_orders.find_one({"oid": oid})
        assert o["margin_exact"] == 123.45 and o["lots_plan"] == 0.25
        assert "123.45" in o["events"][-1]["note"]
        # unparseable -> -1
        db.ea_orders.update_one({"oid": oid}, {"$set": {"status": "queued"}})
        requests.post(f"{BASE_URL}/api/ea/report", data={"token": tok, "oid": oid, "status": "margin", "lots": "0", "note": "abc"}, timeout=30)
        db.ea_orders.update_one({"oid": oid}, {"$set": {"status": "hold_test"}})
        assert db.ea_orders.find_one({"oid": oid})["margin_exact"] == -1.0
        # bad token
        r = requests.post(f"{BASE_URL}/api/ea/report", data={"token": "bad", "oid": oid, "status": "margin", "note": "1"}, timeout=30)
        assert r.status_code in (401, 403)
    finally:
        db.ea_orders.delete_one({"oid": oid})
