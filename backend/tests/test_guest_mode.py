# Guest mode (iteration 35): unauthenticated read-only showcase of admin cabinet, secret redaction, write/deny 401s + iteration_34 fixes
import json
import os
import subprocess
import time
import uuid
import concurrent.futures as cf

import pytest
import requests

BASE_URL = ""
for line in open("/app/frontend/.env"):
    if line.startswith("REACT_APP_BACKEND_URL"):
        BASE_URL = line.split("=", 1)[1].strip().strip('"').rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = ("kftn777@gmail.com", "Fvg-djAsnjlSIrtm")
RUN = uuid.uuid4().hex[:6]
CREATED = []
WALLET = "TQn9Y2khEsLJW1ChVWFMSMeRDow5KcbLSE"


def mongo(js):
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    url, dbn = env["MONGO_URL"].strip('"'), env["DB_NAME"].strip('"')
    return subprocess.run(["mongosh", "--quiet", f"{url}/{dbn}", "--eval", js], capture_output=True, text=True, timeout=30).stdout


def login(email, pw):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    s.me = r.json()
    return s


def register(tag):
    s = requests.Session()
    email = f"qa.{tag}.{RUN}@example.com"
    r = s.post(f"{API}/auth/register", json={"email": email, "password": "qapass123", "name": f"QA {tag}"}, timeout=30)
    assert r.status_code == 200, r.text
    CREATED.append(email)
    s.me = r.json()
    return s


@pytest.fixture(scope="module")
def admin():
    return login(*ADMIN)


@pytest.fixture(scope="module")
def guest():
    return requests.Session()


# ---- Guest reads showcase
class TestGuestRead:
    def test_me_401(self, guest):
        assert guest.get(f"{API}/auth/me", timeout=20).status_code == 401

    @pytest.mark.parametrize("ep", ["/overview", "/trades?limit=5", "/stats", "/settings", "/breakouts/config", "/autotrade/state",
                                    "/sync/status", "/engine/status", "/self/status", "/assistant/faq", "/instruments", "/events?limit=5"])
    def test_guest_get_200(self, guest, ep):
        r = guest.get(f"{API}{ep}", timeout=60)
        assert r.status_code == 200, f"{ep}: {r.status_code} {r.text[:200]}"

    def test_guest_sees_admin_data(self, guest, admin):
        g = guest.get(f"{API}/settings", timeout=30).json()
        a = admin.get(f"{API}/settings", timeout=30).json()
        assert len(g["pairs"]) == len(a["pairs"]) and len(g["pairs"]) > 29
        st = guest.get(f"{API}/stats", timeout=60).json()
        print("guest stats keys", list(st)[:15], st.get("closed"), st.get("total"))

    def test_settings_redacted(self, guest):
        g = guest.get(f"{API}/settings", timeout=30).json()
        assert g.get("webhook_secret", "") == "" and g.get("telegram_chat_id", "") == ""

    def test_autotrade_redacted(self, guest):
        g = guest.get(f"{API}/autotrade/state", timeout=30).json()
        assert g["config"].get("token", "") == ""
        blob = json.dumps(g)
        for k, v in _walk(g):
            if any(x in k.lower() for x in ("api_key", "apikey", "secret", "proxy")) and isinstance(v, str):
                assert v == "", f"{k}={v}"

    def test_sync_key_blank(self, guest):
        assert guest.get(f"{API}/sync/status", timeout=30).json().get("key") == ""

    def test_no_admin_email_or_tokens_anywhere(self, guest, admin):
        a = admin.get(f"{API}/autotrade/state", timeout=30).json()
        tok = a["config"].get("token") or ""
        aset = admin.get(f"{API}/settings", timeout=30).json()
        secrets_ = [x for x in (ADMIN[0], tok, aset.get("webhook_secret"), aset.get("telegram_chat_id")) if x and len(str(x)) > 4]
        for ep in ["/settings", "/autotrade/state", "/sync/status", "/pine", "/overview", "/events?limit=50", "/engine/status",
                   "/breakouts/config", "/self/status", "/autotrade/daily", "/telegram/webhook-info"]:
            r = guest.get(f"{API}{ep}", timeout=60)
            for s in secrets_:
                assert str(s) not in r.text, f"{ep} leaks {str(s)[:6]}..."


def _walk(o, k=""):
    if isinstance(o, dict):
        for kk, v in o.items():
            yield from _walk(v, kk)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, k)
    else:
        yield k, o


# ---- Guest denied
class TestGuestDeny:
    @pytest.mark.parametrize("m,ep", [("post", "/settings"), ("put", "/settings"), ("post", "/autotrade/pause"), ("delete", "/trades/x"),
                                      ("post", "/assistant/chat"), ("post", "/billing/usdt/invoice"), ("put", "/breakouts/config")])
    def test_write_401(self, guest, m, ep):
        r = getattr(guest, m)(f"{API}{ep}", json={}, timeout=20)
        assert r.status_code == 401 and r.json()["detail"].startswith("Войдите или зарегистрируйтесь"), r.text

    @pytest.mark.parametrize("ep", ["/assistant/sessions", "/admin/users", "/admin/billing", "/billing/plan", "/sync/export",
                                    "/autotrade/ea.mq5", "/telegram/detect-chat"])
    def test_denied_get_401(self, guest, ep):
        r = guest.get(f"{API}{ep}", timeout=20)
        assert r.status_code == 401, f"{ep}: {r.status_code}"


# ---- iteration_34 fixes
class TestFixes:
    def test_usdt_single_invoice_concurrent(self, admin):
        r = admin.put(f"{API}/admin/billing", json={"usdt_wallet": WALLET}, timeout=20)
        assert r.status_code == 200, r.text
        try:
            u = register("usdt")
            with cf.ThreadPoolExecutor(5) as ex:
                res = list(ex.map(lambda _: u.post(f"{API}/billing/usdt/invoice", timeout=30), range(5)))
            assert all(x.status_code == 200 for x in res), [x.text for x in res]
            ids = {x.json()["id"] for x in res}
            assert len(ids) == 1, ids
            n = mongo(f'print(db.payments.countDocuments({{user_id:"{u.me["user_id"]}",method:"usdt",status:"pending"}}))')
            assert n.strip() == "1"
        finally:
            r = admin.put(f"{API}/admin/billing", json={"usdt_wallet": ""}, timeout=20)
            assert r.status_code == 200
            assert admin.get(f"{API}/admin/billing", timeout=20).json().get("usdt_wallet", "") == ""

    def test_lockout_resets_after_window(self):
        u = register("lock")
        email = u.me["email"]
        for _ in range(5):
            requests.post(f"{API}/auth/login", json={"email": email, "password": "bad"}, timeout=20)
        assert requests.post(f"{API}/auth/login", json={"email": email, "password": "bad"}, timeout=20).status_code == 429
        past = time.time() - 16 * 60
        mongo('db.login_attempts.updateMany({identifier:{$regex:":' + email + '$"}},{$set:{at:' + str(past) + '}})')
        r = requests.post(f"{API}/auth/login", json={"email": email, "password": "bad"}, timeout=20)
        assert r.status_code == 401
        r = requests.post(f"{API}/auth/login", json={"email": email, "password": "bad"}, timeout=20)
        assert r.status_code == 401, "re-locked after single fail post-window"
        assert requests.post(f"{API}/auth/login", json={"email": email, "password": "qapass123"}, timeout=20).status_code == 200

    def test_admin_set_password_pw_changed(self, admin):
        u = register("pwc")
        r = admin.post(f"{API}/admin/users/{u.me['user_id']}/password", json={"password": "newpass999"}, timeout=20)
        assert r.status_code == 200, r.text
        assert mongo(f'print(db.users.findOne({{user_id:"{u.me["user_id"]}"}}).pw_changed)').strip() == "true"

    def test_ea_poll_inactive_no_orders(self):
        u = register("eainact")
        st = u.get(f"{API}/autotrade/state", timeout=30).json()
        tok = st["config"].get("token")
        assert tok
        mongo(f'db.users.updateOne({{user_id:"{u.me["user_id"]}"}},{{$set:{{trial_until:"2020-01-01T00:00:00+00:00"}}}})')
        time.sleep(11)
        r = requests.get(f"{API}/ea/poll", params={"token": tok, "account": "1"}, timeout=30)
        print("poll", r.status_code, r.text[:200])
        assert r.status_code in (200, 403)
        assert "ORDER" not in r.text


def teardown_module(_):
    print("CREATED_USERS", CREATED)
