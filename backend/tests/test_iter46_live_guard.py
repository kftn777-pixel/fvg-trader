# Iteration 46: live Margin Call guard for MT5 autotrade — GET /api/autotrade/guard, shared settings with /api/atsim margin
import os
import asyncio
import pytest
import requests
from datetime import datetime, timezone
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import dotenv_values

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
RESTORE = {"on": True, "lev": 100, "mc": 100, "manual": False, "guard": False, "guard_pct": 30, "guard_mode": "close"}
ENV = dotenv_values("/app/backend/.env")


def mongo(fn):
    async def run():
        cl = AsyncIOMotorClient(ENV["MONGO_URL"])
        try:
            return await fn(cl[ENV["DB_NAME"]])
        finally:
            cl.close()
    return asyncio.run(run())


def set_ea():
    return mongo(lambda db: db.ea_state.update_one({"_id": "ea"}, {"$set": {
        "at": datetime.now(timezone.utc).isoformat(), "equity": 10000.0, "balance": 10000.0, "margin_used": 7000.0,
        "leverage": 100, "mc_level": 100.0, "so_mode": 0, "currency": "USD"}}, upsert=True))


def del_ea():
    return mongo(lambda db: db.ea_state.delete_one({"_id": "ea"}))


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    yield ss
    del_ea()
    ss.put(f"{BASE_URL}/api/atsim/margin", json=RESTORE, timeout=180)


def put(s, **kw):
    return s.put(f"{BASE_URL}/api/atsim/margin", json={**RESTORE, **kw}, timeout=180)


def guard(s):
    r = s.get(f"{BASE_URL}/api/autotrade/guard", timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def test_guest_readonly():
    # guest showcase mode: GET allowed (admin cabinet read-only), writes denied
    assert requests.get(f"{BASE_URL}/api/autotrade/guard", timeout=30).status_code == 200
    assert requests.put(f"{BASE_URL}/api/atsim/margin", json=RESTORE, timeout=30).status_code == 401


def test_structure_no_ea(s):
    del_ea()
    g = guard(s)
    for k in ("on", "pct", "mode", "mode_ru", "margin_on", "live", "log", "cfg"):
        assert k in g, k
    assert g["live"] is None
    assert isinstance(g["log"], list)
    assert set(g["cfg"]) >= {"on", "manual", "guard", "guard_pct", "guard_mode", "lev", "mc"}


def test_shared_settings(s):
    assert put(s, guard=True, guard_pct=40, guard_mode="skip").status_code == 200
    g = guard(s)
    assert g["on"] is True and g["pct"] == 40 and g["mode"] == "skip" and g["mode_ru"]
    m = s.get(f"{BASE_URL}/api/atsim", timeout=180).json()["margin"]["cfg"]
    assert m["guard"] is True and m["guard_pct"] == 40 and m["guard_mode"] == "skip"
    assert put(s, guard=True, guard_pct=25, guard_mode="replace").status_code == 200
    g = guard(s)
    assert g["pct"] == 25 and g["mode"] == "replace" and g["cfg"]["guard_mode"] == "replace"


def test_on_requires_margin_on(s):
    assert put(s, on=False, guard=True).status_code == 200
    g = guard(s)
    assert g["on"] is False and g["margin_on"] is False


def test_live_with_fresh_ea(s):
    put(s, guard=True, guard_pct=40, guard_mode="skip")
    set_ea()
    g = guard(s)
    l = g["live"]
    assert l is not None
    assert l["equity"] == 10000.0 and l["cur"] == "USD" and l["mc"] == 100
    assert l["used"] >= 7000
    assert isinstance(l["dist"], (int, float))
    assert l["level"] == round(10000 / l["used"] * 100)


def test_stale_ea_is_null(s):
    mongo(lambda db: db.ea_state.update_one({"_id": "ea"}, {"$set": {"at": "2020-01-01T00:00:00+00:00"}}))
    assert guard(s)["live"] is None
    del_ea()
