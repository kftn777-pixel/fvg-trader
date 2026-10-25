# Multi-tenant: auth, isolation, admin endpoints, subscription gating, billing (Stripe/USDT/Stars) — iteration 34
import os
import subprocess
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("REACT_APP_BACKEND_URL"):
            BASE_URL = line.split("=", 1)[1].strip().strip('"').rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = ("kftn777@gmail.com", "Fvg-djAsnjlSIrtm")
RUN = uuid.uuid4().hex[:6]
CREATED = []


def mongo(js):
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    url, dbn = env["MONGO_URL"].strip('"'), env["DB_NAME"].strip('"')
    return subprocess.run(["mongosh", "--quiet", f"{url}/{dbn}", "--eval", js], capture_output=True, text=True, timeout=30).stdout


def login(email, pw):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return s


def register(tag):
    s = requests.Session()
    email = f"qa.{tag}.{RUN}@example.com"
    r = s.post(f"{API}/auth/register", json={"email": email, "password": "qapass123", "name": f"QA {tag}"}, timeout=30)
    assert r.status_code == 200, r.text
    CREATED.append(email)
    return s, r


@pytest.fixture(scope="module")
def admin():
    return login(*ADMIN)


@pytest.fixture(scope="module", autouse=True)
def usdt_wallet():
    s = login(*ADMIN)
    s.put(f"{API}/admin/billing", json={"usdt_wallet": "TQn9Y2khEsLJW1ChVWFMSMeRDow5KcbLSE"})
    yield
    s.put(f"{API}/admin/billing", json={"usdt_wallet": ""})



@pytest.fixture(scope="module")
def user():
    s, r = register("u1")
    s.me = r.json()
    s.cookies_hdr = r.headers.get("set-cookie", "")
    return s


# ---- Auth
class TestAuth:
    def test_unauth_settings_401(self):
        # guest mode (iter35): read-only showcase GET 200, writes 401
        assert requests.get(f"{API}/settings", timeout=20).status_code == 200
        assert requests.put(f"{API}/settings", json={}, timeout=20).status_code == 401

    def test_register_trial_and_cookies(self, user):
        me = user.me
        assert me["email"].startswith("qa.u1.") and me["role"] == "user" and me["active"] is True
        tu = datetime.fromisoformat(me["trial_until"])
        delta = tu - datetime.now(timezone.utc)
        assert timedelta(days=6, hours=23) < delta < timedelta(days=7, hours=1)
        assert "access_token" in user.cookies_hdr and "HttpOnly" in user.cookies_hdr and "refresh_token" in user.cookies_hdr

    def test_bcrypt_hash(self, user):
        out = mongo(f'print(db.users.findOne({{email:"{user.me["email"]}"}}).password_hash.slice(0,4))')
        assert out.strip() == "$2b$"

    def test_duplicate_register_400(self, user):
        r = requests.post(f"{API}/auth/register", json={"email": user.me["email"], "password": "qapass123"}, timeout=20)
        assert r.status_code == 400

    def test_me_refresh_logout(self):
        s, _ = register("me")
        assert s.get(f"{API}/auth/me").json()["email"].startswith("qa.me.")
        r = s.post(f"{API}/auth/refresh")
        assert r.status_code == 200 and "access_token" in r.headers.get("set-cookie", "")
        assert s.post(f"{API}/auth/logout").status_code == 204
        assert s.get(f"{API}/auth/me").status_code == 401

    def test_bruteforce_lockout(self):
        s, r = register("bf")
        email = r.json()["email"]
        codes = [requests.post(f"{API}/auth/login", json={"email": email, "password": "wrong!!"}, timeout=20).status_code for _ in range(6)]
        assert codes[:5] == [401] * 5, codes
        assert codes[5] == 429, codes
        # correct pw also blocked while locked
        assert requests.post(f"{API}/auth/login", json={"email": email, "password": "qapass123"}, timeout=20).status_code == 429


# ---- Isolation
class TestIsolation:
    def test_new_user_empty_trades_and_default_settings(self, user):
        assert user.get(f"{API}/trades").json() == []
        s = user.get(f"{API}/settings").json()
        assert len(s["pairs"]) == 29 and s["is_admin"] is False
        assert s["webhook_secret"] and s["webhook_secret"] != ""

    def test_settings_change_isolated(self, user, admin):
        before = admin.get(f"{API}/settings").json()
        r = user.put(f"{API}/settings", json={"risk_limit_pct": 3.3})
        assert r.status_code == 200 and r.json()["risk_limit_pct"] == 3.3
        after = admin.get(f"{API}/settings").json()
        assert after["risk_limit_pct"] == before["risk_limit_pct"]
        assert before["webhook_secret"] != user.get(f"{API}/settings").json()["webhook_secret"]

    def test_admin_overview_has_data(self, admin, user):
        c = admin.get(f"{API}/overview").json()["counts"]
        assert c.get("closed", 0) > 600, c
        assert user.get(f"{API}/overview").json()["counts"] == {}


# ---- Admin endpoints
class TestAdmin:
    @pytest.mark.parametrize("ep", ["users", "orders", "payments", "billing"])
    def test_admin_only(self, ep, user, admin):
        assert user.get(f"{API}/admin/{ep}").status_code == 403
        assert admin.get(f"{API}/admin/{ep}").status_code == 200

    def test_users_rows(self, admin, user):
        rows = admin.get(f"{API}/admin/users").json()
        row = next(r for r in rows if r["email"] == user.me["email"])
        for k in ("autotrade", "mt5", "bybit", "open_orders", "active", "until"):
            assert k in row
        adm = next(r for r in rows if r["email"] == ADMIN[0])
        assert adm["role"] == "admin"

    def test_extend_block_password(self, admin):
        s, r = register("adm")
        me = r.json()
        uid = me["user_id"]
        r = admin.post(f"{API}/admin/users/{uid}/extend", json={"days": 10})
        assert r.status_code == 200
        until = datetime.fromisoformat(r.json()["until"])
        assert until > datetime.fromisoformat(me["trial_until"]) + timedelta(days=9)
        assert admin.post(f"{API}/admin/users/nope/extend", json={"days": 1}).status_code == 404
        assert admin.post(f"{API}/admin/users/{uid}/block", json={"on": True}).status_code == 200
        assert s.get(f"{API}/settings").status_code == 403
        assert admin.post(f"{API}/admin/users/{uid}/block", json={"on": False}).status_code == 200
        assert s.get(f"{API}/settings").status_code == 200
        assert admin.post(f"{API}/admin/users/user_admin/block", json={"on": True}).status_code == 404
        assert admin.post(f"{API}/admin/users/{uid}/password", json={"password": "newpass777"}).status_code == 200
        assert requests.post(f"{API}/auth/login", json={"email": me["email"], "password": "newpass777"}, timeout=20).status_code == 200
        assert requests.post(f"{API}/auth/login", json={"email": me["email"], "password": "qapass123"}, timeout=20).status_code == 401
        m = s.get(f"{API}/auth/me").json()
        assert m["sub_method"] == "manual"

    def test_invalid_wallet_422(self, admin):
        assert admin.put(f"{API}/admin/billing", json={"usdt_wallet": "XYZ123"}).status_code == 422
        cfg = admin.get(f"{API}/admin/billing").json()
        assert cfg["usdt_wallet"].startswith("T") and cfg["price_usd"] == 29


# ---- Billing & gating
class TestBilling:
    def test_plan(self, user):
        p = user.get(f"{API}/billing/plan").json()
        assert p["price_usd"] == 29 and p["methods"] == {"stripe": True, "stars": True, "usdt": True}

    def test_stripe_checkout(self, user):
        r = user.post(f"{API}/billing/stripe/checkout", json={"origin_url": BASE_URL})
        assert r.status_code == 200, r.text
        d = r.json()
        assert "checkout.stripe.com" in d["checkout_url"]
        st = requests.get(f"{API}/billing/status/{d['session_id']}", timeout=30).json()
        assert st["status"] == "pending"

    def test_stars_link(self, user):
        r = user.post(f"{API}/billing/stars/link")
        assert r.status_code == 200, r.text
        assert r.json()["link"].startswith("https://t.me/$")

    def test_usdt_invoice(self, user):
        r = user.post(f"{API}/billing/usdt/invoice")
        assert r.status_code == 200
        d = r.json()
        assert 29 < d["amount"] < 30 and d["address"].startswith("T") and d["status"] == "pending"
        assert user.post(f"{API}/billing/usdt/invoice").json()["id"] == d["id"]  # reused
        g = user.get(f"{API}/billing/usdt/{d['id']}")
        assert g.status_code == 200 and g.json()["status"] == "pending"

    def test_expired_gating(self):
        s, r = register("exp")
        email = r.json()["email"]
        mongo(f'db.users.updateOne({{email:"{email}"}},{{$set:{{trial_until:"2020-01-01T00:00:00+00:00",paid_until:null}}}})')
        time.sleep(11)
        assert s.get(f"{API}/auth/me").json()["active"] is False
        r = s.put(f"{API}/settings", json={"risk_limit_pct": 2})
        assert r.status_code == 402 and "Подписка" in r.json()["detail"]
        assert s.get(f"{API}/settings").status_code == 200
        assert s.post(f"{API}/billing/usdt/invoice").status_code == 200

    def test_own_bot_invalid_token(self, user):
        r = user.post(f"{API}/telegram/bot", json={"token": "123456:ABCDEFabcdefABCDEFabcdef12345", "base_url": BASE_URL})
        assert r.status_code == 422 and "Telegram не принял токен" in r.json()["detail"]

    def test_assistant_sessions_isolated(self, user, admin):
        assert user.get(f"{API}/assistant/sessions").status_code == 200
        ids_u = {x.get("id") or x.get("session_id") for x in user.get(f"{API}/assistant/sessions").json()}
        ids_a = {x.get("id") or x.get("session_id") for x in admin.get(f"{API}/assistant/sessions").json()}
        assert not (ids_u & ids_a - {None})


def teardown_module(module):
    print("\nCREATED USERS:", CREATED)
    open("/tmp/qa_created_users.txt", "a").write("\n".join(CREATED) + "\n")
