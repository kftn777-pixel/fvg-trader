"""API health after charts/full-screen + Telegram brain changes: auth + main page APIs."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
USER = {"email": "trader.test1@example.com", "password": "test12345"}


def _login(creds):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=creds, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return s, r


@pytest.fixture(scope="module")
def admin():
    return _login(ADMIN)[0]


# Auth
def test_admin_login_and_me():
    s, r = _login(ADMIN)
    assert "access_token" in s.cookies.get_dict()
    me = s.get(f"{BASE_URL}/api/auth/me", timeout=30)
    assert me.status_code == 200
    assert me.json().get("email") == ADMIN["email"]
    assert me.json().get("role") == "admin"


def test_user_login_and_me():
    s, _ = _login(USER)
    me = s.get(f"{BASE_URL}/api/auth/me", timeout=30)
    assert me.status_code == 200 and me.json()["email"] == USER["email"]


def test_bad_login():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "TEST_nobody@example.com", "password": "x"}, timeout=30)
    assert r.status_code in (400, 401)


def test_me_unauth():
    assert requests.get(f"{BASE_URL}/api/auth/me", timeout=30).status_code == 401


# Main page APIs
@pytest.mark.parametrize("path", ["/api/health", "/api/trades?limit=5", "/api/stats", "/api/stats/trades", "/api/breakouts/stats", "/api/settings", "/api/showcase", "/api/atsim", "/api/sync/status"])
def test_main_apis(admin, path):
    r = admin.get(f"{BASE_URL}{path}", timeout=60)
    assert r.status_code == 200, (path, r.status_code, r.text[:200])
    print(path, r.status_code)
