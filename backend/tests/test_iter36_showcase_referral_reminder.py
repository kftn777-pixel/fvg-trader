# Iteration 36: showcase (public), referral program, Telegram reminder (remind_all), admin Stripe status, Pine admin-only
import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = ("kftn777@gmail.com", "Fvg-djAsnjlSIrtm")
TRADER = ("trader.test1@example.com", "test12345")
RUN = uuid.uuid4().hex[:6]
CREATED = []
LOOP = asyncio.new_event_loop()


def run(coro):
    return LOOP.run_until_complete(coro)


def login(email, pw):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return s


def register(tag, ref=""):
    s = requests.Session()
    email = f"qa.{tag}.{RUN}@example.com"
    r = s.post(f"{API}/auth/register", json={"email": email, "password": "qapass123", "name": f"QA {tag}", "ref": ref}, timeout=30)
    assert r.status_code == 200, r.text
    CREATED.append(email)
    return s, r.json()


def hours_from_now(iso):
    return (datetime.fromisoformat(iso) - datetime.now(timezone.utc)).total_seconds() / 3600


@pytest.fixture(scope="module")
def admin_s():
    return login(*ADMIN)


@pytest.fixture(scope="module")
def mdb():
    from pymongo import MongoClient
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


# ---------- Showcase ----------
class TestShowcase:
    def test_public_no_cookie(self):
        r = requests.get(f"{API}/showcase", timeout=120)
        assert r.status_code == 200, r.text
        d = r.json()
        assert not d.get("empty")
        for k in ("total", "return_pct", "yearly_pct", "max_dd_pct", "profitable_months", "curve", "by_year", "by_strategy", "by_group", "best", "period", "pairs"):
            assert k in d, k
        assert d["total"]["n"] > 5000
        assert len(d["best"]) == 12
        assert 0 < d["total"]["winrate"] <= 100 if "winrate" in d["total"] else True
        assert len(d["curve"]) > 50
        assert all(g in ("Форекс", "Индексы", "Акции США", "Товары") for g in d["by_group"])
        best_r = [b["r"] for b in d["best"]]
        assert best_r == sorted(best_r, reverse=True)
        print("showcase total:", d["total"], d["return_pct"], d["max_dd_pct"], d["period"])


# ---------- Pine admin-only / EA ----------
class TestPineAccess:
    def test_guest_401(self):
        assert requests.get(f"{API}/pine", timeout=30).status_code == 401

    def test_user_403(self):
        s = login(*TRADER)
        assert s.get(f"{API}/pine", timeout=30).status_code == 403

    def test_admin_200(self, admin_s):
        assert admin_s.get(f"{API}/pine", timeout=60).status_code == 200

    def test_user_ea_download_ok(self):
        s = login(*TRADER)
        r = s.get(f"{API}/autotrade/ea.mq5", params={"url": API}, timeout=60)
        assert r.status_code == 200 and len(r.content) > 1000

    def test_guest_ea_401(self):
        assert requests.get(f"{API}/autotrade/ea.mq5", timeout=30).status_code == 401


# ---------- Admin Stripe ----------
class TestAdminStripe:
    def test_admin_stripe(self, admin_s):
        d = admin_s.get(f"{API}/admin/stripe", timeout=30).json()
        assert d["mode"] == "test"
        assert d["onboarding_url"].startswith("https://dashboard.stripe.com/")

    def test_user_forbidden(self):
        assert login(*TRADER).get(f"{API}/admin/stripe", timeout=30).status_code == 403


# ---------- Referral ----------
class TestReferral:
    def test_trader_ref_code(self):
        d = login(*TRADER).get(f"{API}/billing/referrals", timeout=30).json()
        assert d["code"] == "00yPyd4" and d["days"] == 7

    def test_referral_flow(self, admin_s, mdb):
        import billing
        inv_s, inv = register("inviter")
        code = inv_s.get(f"{API}/billing/referrals", timeout=30).json()["code"]
        r0 = inv_s.get(f"{API}/billing/referrals", timeout=30).json()
        assert r0["invited"] == 0 and r0["paid"] == 0
        # friend registers with ref -> 14 days trial
        fr_s, fr = register("friend", ref=code)
        assert 13.9 * 24 < hours_from_now(fr["trial_until"]) < 14.1 * 24
        doc = mdb.users.find_one({"email": fr["email"]})
        assert doc["referred_by"] == inv["user_id"]
        # no-ref registration -> 7 days; bogus ref -> 7 days
        _, plain = register("plain")
        assert 6.9 * 24 < hours_from_now(plain["trial_until"]) < 7.1 * 24
        _, bogus = register("bogus", ref="nope_zz")
        assert 6.9 * 24 < hours_from_now(bogus["trial_until"]) < 7.1 * 24
        r1 = inv_s.get(f"{API}/billing/referrals", timeout=30).json()
        assert r1["invited"] == 1 and r1["paid"] == 0 and r1["friends"][0]["paid"] is False
        assert "•" in r1["friends"][0]["email"]
        inv_until0 = mdb.users.find_one({"user_id": inv["user_id"]}).get("paid_until") or inv["trial_until"]
        # admin manual extension of friend -> no bonus
        assert admin_s.post(f"{API}/admin/users/{fr['user_id']}/extend", json={"days": 3}, timeout=30).status_code == 200
        assert mdb.users.find_one({"user_id": inv["user_id"]}).get("paid_until") is None
        assert not mdb.users.find_one({"user_id": fr["user_id"]}).get("ref_rewarded")
        # friend pays (simulated stripe payment via billing.extend in-process)
        run(billing.extend(fr["user_id"], 30, "stripe", f"TEST_pay1_{RUN}", 29, "USD"))
        invd = mdb.users.find_one({"user_id": inv["user_id"]})
        assert invd.get("paid_until"), "inviter not rewarded"
        assert abs(hours_from_now(invd["paid_until"]) - (hours_from_now(inv_until0) + 7 * 24)) < 1
        assert invd.get("sub_method") in (None, "trial")
        pay = mdb.payments.find_one({"user_id": inv["user_id"], "method": "referral"})
        assert pay and pay["days"] == 7 and pay["ref"] == f"ref-{fr['user_id']}"
        # second payment -> no extra bonus
        run(billing.extend(fr["user_id"], 30, "stripe", f"TEST_pay2_{RUN}", 29, "USD"))
        assert mdb.payments.count_documents({"user_id": inv["user_id"], "method": "referral"}) == 1
        assert mdb.users.find_one({"user_id": inv["user_id"]})["paid_until"] == invd["paid_until"]
        r2 = inv_s.get(f"{API}/billing/referrals", timeout=30).json()
        assert r2["paid"] == 1 and r2["days_earned"] == 7 and r2["friends"][0]["paid"] is True

    def test_referrals_guest_401(self):
        assert requests.get(f"{API}/billing/referrals", timeout=30).status_code == 401


# ---------- Reminder ----------
class TestReminder:
    def _mk(self, mdb, tag, hours, auto=False, chat=True):
        _, u = register(f"rem{tag}")
        until = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
        mdb.users.update_one({"user_id": u["user_id"]}, {"$set": {"trial_until": until, "auto_renew": auto, "app_url": BASE_URL}})
        if chat:
            mdb[f"t{u['user_id'][5:]}_settings"].update_one({"_id": "main"}, {"$set": {"telegram_chat_id": "-100TEST"}}, upsert=True)
        return mdb.users.find_one({"user_id": u["user_id"]}, {"_id": 0, "password_hash": 0})

    def test_remind_all(self, mdb, monkeypatch):
        import billing
        import tenant
        import trades
        due = self._mk(mdb, "due", 30)
        auto = self._mk(mdb, "auto", 30, auto=True)
        far = self._mk(mdb, "far", 24 * 5)
        nochat = self._mk(mdb, "nochat", 30, chat=False)
        mine = {u["user_id"] for u in (due, auto, far, nochat)}
        sent = []

        async def fake_notify(text, reply_to=None, markup=None):
            sent.append({"slug": tenant.slug(), "text": text, "markup": markup})
            return 123

        async def fake_invoice(uid, stars):
            return f"https://t.me/$TEST_{uid}"
        real_users = tenant.users

        async def only_mine(active_only=True):
            return [u for u in await real_users(active_only) if u["user_id"] in mine]
        monkeypatch.setattr(trades, "notify", fake_notify)
        monkeypatch.setattr(billing, "_stars_invoice", fake_invoice)
        monkeypatch.setattr(tenant, "users", only_mine)
        run(billing.remind_all())
        assert len(sent) == 1, sent
        m = sent[0]
        assert m["slug"] == due["slug"]
        btns = [b for row in m["markup"]["inline_keyboard"] for b in row]
        assert btns[0]["text"] == "Продлить доступ" and btns[0]["url"] == f"{BASE_URL}/billing"
        if billing._platform_bot():
            assert "⭐" in btns[1]["text"] and btns[1]["url"].startswith("https://t.me/$")
        assert mdb.users.find_one({"user_id": due["user_id"]})["reminded_for"] == due["trial_until"]
        # not repeated
        run(billing.remind_all())
        assert len(sent) == 1
        # new period -> reminded again
        new_until = (datetime.now(timezone.utc) + timedelta(hours=20)).isoformat()
        mdb.users.update_one({"user_id": due["user_id"]}, {"$set": {"trial_until": new_until}})
        run(billing.remind_all())
        assert len(sent) == 2

    def test_scan_all_calls_remind(self):
        src = open("/app/backend/server.py").read()
        i = src.index("async def _scan_all")
        assert "billing.remind_all()" in src[i:i + 300]


@pytest.fixture(scope="module", autouse=True)
def _report(mdb):
    yield
    # cleanup: fake Telegram chat ids of reminder users so the real cron does not try to message them
    for u in mdb.users.find({"email": {"$in": CREATED}}, {"slug": 1}):
        mdb[f"t{u['slug']}_settings"].update_one({"_id": "main"}, {"$set": {"telegram_chat_id": ""}})
    print("\nQA users created:", CREATED)
    with open("/app/test_reports/pytest/iter36_users.txt", "a") as f:
        f.write("\n".join(CREATED) + "\n")
