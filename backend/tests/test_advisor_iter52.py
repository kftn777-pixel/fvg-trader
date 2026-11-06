# Iteration 52: MT5 Advisor (free + paid AI), advisor add-on billing, admin advisor spend, tuner 5 variants
import os
import time
import uuid

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def login(creds):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=creds, timeout=30)
    assert r.status_code == 200, r.text
    return s


def wait_idle(s, limit=150):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = s.get(f"{API}/advisor", timeout=30).json()
        if not st["running"]:
            return st
        time.sleep(4)
    raise AssertionError("advisor still running after %ss" % limit)


@pytest.fixture(scope="module")
def admin():
    s = login(ADMIN)
    orig = s.get(f"{API}/advisor", timeout=30).json()["config"]
    r = s.put(f"{API}/advisor/config", json={"tg": False}, timeout=30)
    assert r.status_code == 200 and r.json()["config"]["tg"] is False
    yield s
    s.put(f"{API}/advisor/config", json={**orig, "tg": False} if orig.get("tg") else orig, timeout=30)


# Guest access
def test_guest_401():
    r = requests.get(f"{API}/advisor", timeout=30)
    assert r.status_code == 401


# Admin: state, config, free/paid runs, accuracy, daily, news
class TestAdvisorAdmin:
    def test_state(self, admin):
        d = admin.get(f"{API}/advisor", timeout=60).json()
        assert d["access"]["paid"] is True and d["access"]["admin"] is True
        assert len(d["models"]) == 6
        assert isinstance(d["price_usd"], (int, float)) and isinstance(d["stars"], int)
        assert d["positions"] >= 2
        assert d["running"] is False
        assert isinstance(d["cost_today"], (int, float)) and isinstance(d["cost_30d"], (int, float))
        assert d["platform_cap"] is None

    def test_config_validation(self, admin):
        assert admin.put(f"{API}/advisor/config", json={"model": "nope"}, timeout=30).status_code == 422
        assert admin.put(f"{API}/advisor/config", json={"every_h": 5}, timeout=30).status_code == 422
        assert admin.put(f"{API}/advisor/config", json={"max_cost": 0}, timeout=30).status_code == 422

    def test_config_patch_persist(self, admin):
        patch = {"free_on": True, "model": "gemini-3-flash-preview", "every_h": 2, "max_cost": 0.05, "calendar": True, "headlines": True, "tg": False}
        r = admin.put(f"{API}/advisor/config", json=patch, timeout=30)
        assert r.status_code == 200
        c = admin.get(f"{API}/advisor", timeout=30).json()["config"]
        for k, v in patch.items():
            assert c[k] == v, k

    def test_free_run(self, admin):
        r = admin.post(f"{API}/advisor/run", json={"kind": "free"}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "started", r.text
        r2 = admin.post(f"{API}/advisor/run", json={"kind": "free"}, timeout=30)
        assert r2.status_code == 409  # already running
        wait_idle(admin)
        runs = admin.get(f"{API}/advisor/runs?kind=free&limit=1", timeout=30).json()
        run = runs[0]
        assert run["kind"] == "free" and run["trigger"] == "manual"
        syms = {it["symbol"] for it in run["items"]}
        assert {"EURUSD", "XAUUSD"} <= syms, syms
        for it in run["items"]:
            assert it["advice"] in ("hold", "be", "partial", "tighten", "close")
            assert it["advice_text"]
            assert len(it["scenarios"]) == 3
            assert 98 <= sum(s["prob"] for s in it["scenarios"]) <= 102
            assert it["check"]["status"] == "pending"

    def test_paid_skipped_by_cap(self, admin):
        admin.put(f"{API}/advisor/config", json={"max_cost": 0.001, "model": "gemini-3-flash-preview"}, timeout=30)
        r = admin.post(f"{API}/advisor/run", json={"kind": "paid"}, timeout=30)
        assert r.status_code == 200
        wait_idle(admin)
        run = admin.get(f"{API}/advisor/runs?kind=paid&limit=1", timeout=30).json()[0]
        assert run.get("skipped"), run
        assert run["cost"] == 0 and run["items"] == []

    def test_paid_run(self, admin):
        admin.put(f"{API}/advisor/config", json={"max_cost": 0.10, "model": "gemini-3-flash-preview"}, timeout=30)
        r = admin.post(f"{API}/advisor/run", json={"kind": "paid"}, timeout=30)
        assert r.status_code == 200
        wait_idle(admin, 240)
        run = admin.get(f"{API}/advisor/runs?kind=paid&limit=1", timeout=30).json()[0]
        print("PAID RUN", {k: run.get(k) for k in ("model", "cost", "tokens", "overview", "error", "skipped")})
        assert not run.get("skipped"), run.get("skipped")
        assert run["cost"] > 0 and run["tokens"]["in"] > 0
        assert run["overview"]
        assert len(run["items"]) >= 2, run.get("error")
        for it in run["items"]:
            assert 98 <= sum(s["prob"] for s in it["scenarios"]) <= 102
        st = admin.get(f"{API}/advisor", timeout=30).json()
        assert st["cost_today"] > 0

    def test_runs_filter(self, admin):
        rows = admin.get(f"{API}/advisor/runs?kind=free", timeout=30).json()
        assert rows and all(r["kind"] == "free" for r in rows)

    def test_accuracy(self, admin):
        d = admin.get(f"{API}/advisor/accuracy", timeout=60).json()
        for k in ("today", "week"):
            assert {"free", "paid", "same"} <= set(d[k])
        assert isinstance(d["days"], list)
        assert d["today"]["free"]["pending"] >= 2

    def test_daily(self, admin):
        r = admin.post(f"{API}/advisor/daily", timeout=60)
        assert r.status_code == 200
        d = r.json()
        for k in ("day", "free", "paid", "week", "cost"):
            assert k in d, k

    def test_news(self, admin):
        r = admin.get(f"{API}/advisor/news", timeout=90)
        assert r.status_code == 200
        d = r.json()
        syms = {x["symbol"] for x in d}
        assert {"EURUSD", "XAUUSD"} <= syms
        for x in d:
            assert isinstance(x["calendar"], list) and isinstance(x["headlines"], list)
        print("NEWS", [(x["symbol"], len(x["calendar"]), len(x["headlines"])) for x in d])


# Non-admin TEST_ user: no add-on → 409s, free run, cost hidden, admin grants advisor add-on
class TestAdvisorUser:
    @pytest.fixture(scope="class")
    def user(self):
        email = f"test_adv_{uuid.uuid4().hex[:8]}@example.com"
        s = requests.Session()
        r = s.post(f"{API}/auth/register", json={"email": email, "password": "test12345", "name": "TEST_adv"}, timeout=30)
        assert r.status_code == 200, r.text
        me = s.get(f"{API}/auth/me", timeout=30).json()
        uid = me["user_id"]
        slug = uid.replace("user_", "")
        yield s, uid, slug, me
        for c in mdb.list_collection_names():
            if c.startswith(f"t{slug}_"):
                mdb[c].drop()
        mdb.users.delete_one({"user_id": uid})
        mdb.payments.delete_many({"user_id": uid})

    def test_flow(self, user, admin):
        s, uid, slug, me = user
        s.put(f"{API}/advisor/config", json={"tg": False}, timeout=30)
        d = s.get(f"{API}/advisor", timeout=30).json()
        assert d["access"]["paid"] is False and d["access"]["admin"] is False
        assert d["cost_today"] is None and d["platform_cap"] is not None
        assert d["positions"] == 0
        assert s.put(f"{API}/advisor/config", json={"paid_on": True}, timeout=30).status_code == 409
        assert s.post(f"{API}/advisor/run", json={"kind": "paid"}, timeout=30).status_code == 409
        r = s.post(f"{API}/advisor/run", json={"kind": "free"}, timeout=30)
        assert r.status_code == 409 and "Нет открытых сделок" in r.json()["detail"]
        # seed a filled order into this user's tenant
        o = mdb.ea_orders.find_one({"advisor_test": True, "symbol": "EURUSD"}, {"_id": 0})
        mdb[f"t{slug}_ea_orders"].insert_one({**o, "id": str(uuid.uuid4()), "oid": uuid.uuid4().hex[:10], "advisor_test": True})
        r = s.post(f"{API}/advisor/run", json={"kind": "free"}, timeout=30)
        assert r.status_code == 200, r.text
        wait_idle(s)
        runs = s.get(f"{API}/advisor/runs", timeout=30).json()
        assert runs and runs[0]["kind"] == "free"
        assert all("cost" not in x and "tokens" not in x for x in runs)
        assert [it["symbol"] for it in runs[0]["items"]] == ["EURUSD"]
        # admin isolation: admin's runs not visible for user and vice versa
        admin_ids = {x["id"] for x in admin.get(f"{API}/advisor/runs?limit=100", timeout=30).json()}
        assert runs[0]["id"] not in admin_ids
        # admin grants add-on
        paid_before = mdb.users.find_one({"user_id": uid}).get("paid_until")
        r = admin.post(f"{API}/admin/users/{uid}/extend", json={"days": 30, "product": "advisor"}, timeout=30)
        assert r.status_code == 200, r.text
        me2 = s.get(f"{API}/auth/me", timeout=30).json()
        assert me2.get("advisor_until"), me2
        assert mdb.users.find_one({"user_id": uid}).get("paid_until") == paid_before
        d = s.get(f"{API}/advisor", timeout=30).json()
        assert d["access"]["paid"] is True
        r = s.put(f"{API}/advisor/config", json={"paid_on": True}, timeout=30)
        assert r.status_code == 200 and r.json()["config"]["paid_on"] is True
        # user cap limited by platform cap — max_cost above platform cap still saved; check value
        r = s.put(f"{API}/advisor/config", json={"paid_on": False}, timeout=30)
        assert r.status_code == 200
        # admin spend table contains this user
        sp = admin.get(f"{API}/admin/advisor-spend", timeout=60)
        assert sp.status_code == 200
        assert any(x["user_id"] == uid for x in sp.json())


# Billing for advisor add-on
class TestAdvisorBilling:
    def test_plan(self, admin):
        d = admin.get(f"{API}/billing/plan", timeout=30).json()
        assert {"price_usd", "stars", "until"} <= set(d["advisor"])

    def test_stripe_checkout(self, admin):
        r = admin.post(f"{API}/billing/advisor/stripe/checkout", json={"origin_url": BASE_URL}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json()["checkout_url"].startswith("https://checkout.stripe.com")
        mdb.payments.delete_one({"session_id": r.json().get("session_id")}) if r.json().get("session_id") else None

    def test_admin_billing_fields(self, admin):
        cur = admin.get(f"{API}/admin/billing", timeout=30).json()
        r = admin.put(f"{API}/admin/billing", json={"advisor_price_usd": 16, "advisor_stars": 800, "advisor_max_cost": 0.2}, timeout=30)
        assert r.status_code == 200, r.text
        now = admin.get(f"{API}/admin/billing", timeout=30).json()
        assert now["advisor_price_usd"] == 16 and now["advisor_stars"] == 800 and now["advisor_max_cost"] == 0.2
        st = admin.get(f"{API}/advisor", timeout=30).json()
        assert st["price_usd"] == 16 and st["stars"] == 800
        admin.put(f"{API}/admin/billing", json={k: cur[k] for k in ("advisor_price_usd", "advisor_stars", "advisor_max_cost")}, timeout=30)
        assert admin.put(f"{API}/admin/billing", json={"advisor_max_cost": 0}, timeout=30).status_code == 422

    def test_usdt_invoice(self, admin):
        r = admin.post(f"{API}/billing/usdt/invoice?product=advisor", timeout=30)
        print("USDT", r.status_code, r.text[:200])
        assert r.status_code in (200, 409)
        if r.status_code == 200:
            price = admin.get(f"{API}/billing/plan", timeout=30).json()["advisor"]["price_usd"]
            assert int(float(r.json()["amount"])) == int(price)


# Tuner: 5 variants and blended objective
def test_tuner_variants():
    import sys
    sys.path.insert(0, "/app/backend")
    import tuner
    assert list(tuner.VARIANTS) == ["r", "r80", "r60", "r40", "r20", "bal", "usd"]
    ref = {"r": 10.0, "lp": 1.0}
    m = {"r": 20.0, "lp": 0.5}
    rn, bal = 2.0, min(2.0, 0.5)
    assert tuner._obj("r", m, ref) == 20.0
    assert tuner._obj("usd", m, ref) == 0.5
    assert tuner._obj("bal", m, ref) == pytest.approx(bal)
    assert tuner._obj("r80", m, ref) == pytest.approx(0.8 * rn + 0.2 * bal)
    assert tuner._obj("r20", m, ref) == pytest.approx(0.2 * rn + 0.8 * bal)
    assert tuner._obj("bal", m, ref) < tuner._obj("r20", m, ref) < tuner._obj("r40", m, ref) < tuner._obj("r60", m, ref) < tuner._obj("r80", m, ref)


def test_tuner_state(admin):
    r = admin.get(f"{API}/tuner", timeout=30)
    assert r.status_code == 200
