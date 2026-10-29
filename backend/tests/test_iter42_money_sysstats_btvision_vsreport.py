# Iteration 42: journal money, server stats, backtest vision toggle, vstrat reports
import time
import pytest
import requests
from dotenv import dotenv_values

BASE_URL = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
USER = {"email": "trader.test1@example.com", "password": "test12345"}


def _login(cred):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json=cred)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return s


@pytest.fixture(scope="module")
def admin():
    s = _login(ADMIN)
    yield s
    # restore owner settings no matter what
    s.put(f"{BASE_URL}/api/vision/bt", json={"on": False})
    s.put(f"{BASE_URL}/api/vision/thr/main", json={"thr": -1})


@pytest.fixture(scope="module")
def user():
    return _login(USER)


# --- Server stats (public) ---
class TestServerStats:
    def test_no_auth(self):
        r = requests.get(f"{BASE_URL}/api/server/stats")
        assert r.status_code == 200
        d = r.json()
        for k in ("db_bytes", "db_data_bytes", "db_objects", "disk_total", "disk_free_pct", "mem_total", "mem_free_pct", "cpu_pct", "cores"):
            assert k in d, k
        assert isinstance(d["cpu_pct"], (int, float))
        assert 0 <= d["disk_free_pct"] <= 100 and 0 <= d["mem_free_pct"] <= 100 and 0 <= d["cpu_pct"] <= 100
        assert d["db_bytes"] > 0 and d["cores"] > 0


# --- Journal money ---
class TestTradesMoney:
    def test_without_money_unchanged(self, admin):
        d = admin.get(f"{BASE_URL}/api/trades?limit=50").json()
        assert d and all("money" not in t for t in d)

    def test_with_money(self, admin):
        risk = admin.get(f"{BASE_URL}/api/stats?source=backtest").json()["usd_basis"]["risk_usd"]
        d = admin.get(f"{BASE_URL}/api/trades?money=true&limit=500").json()
        assert d
        for t in d:
            m = t["money"]
            assert set(m) >= {"usd", "usd_src", "lots", "sl_usd", "tp_usd", "comm_usd", "lev"}
            assert m["usd_src"] in ("mt5", "bybit", "sim", "calc", "open")
            if m["sl_usd"] is not None:
                assert m["sl_usd"] <= 0
            if m["tp_usd"] is not None:
                assert m["tp_usd"] >= 0
            if m["usd_src"] == "calc":
                assert m["sl_usd"] == -round(risk, 2)
                if t.get("result_r") is not None:
                    assert abs(m["usd"] - t["result_r"] * risk) < 0.02

    def test_user_money(self, user):
        r = user.get(f"{BASE_URL}/api/trades?money=true&limit=50")
        assert r.status_code == 200


# --- Backtest vision toggle ---
class TestBtVision:
    def test_user_no_model(self, user):
        d = user.get(f"{BASE_URL}/api/vision/bt").json()
        assert d["has_model"] is False

    def test_admin_status(self, admin):
        d = admin.get(f"{BASE_URL}/api/vision/bt").json()
        assert d["has_model"] is True and d["on"] is False and d["total"] > 0

    def test_filter_cuts_and_restores(self, admin):
        base = admin.get(f"{BASE_URL}/api/stats?source=backtest").json()["total"]["n"]
        base_all = admin.get(f"{BASE_URL}/api/stats").json()["total"]["n"]
        assert admin.put(f"{BASE_URL}/api/vision/thr/main", json={"thr": 0.2}).status_code == 200
        st = admin.put(f"{BASE_URL}/api/vision/bt", json={"on": True}).json()
        assert st["on"] is True and st["thr"] == pytest.approx(0.2)
        cut = st["cut"]
        assert cut > 0
        n = admin.get(f"{BASE_URL}/api/stats?source=backtest").json()["total"]["n"]
        n_all = admin.get(f"{BASE_URL}/api/stats").json()["total"]["n"]
        print("base", base, "cut", cut, "n", n, "all", base_all, n_all)
        assert n < base and base - n <= cut
        assert n_all < base_all
        a = admin.get(f"{BASE_URL}/api/atsim").json()
        assert a["reasons"]["vision"]["n"] > 0
        assert any(x["reason"] == "vision" and "фото-фильтр" in x["reason_ru"] for x in a["skipped"])
        # off restores
        admin.put(f"{BASE_URL}/api/vision/bt", json={"on": False})
        admin.put(f"{BASE_URL}/api/vision/thr/main", json={"thr": -1})
        assert admin.get(f"{BASE_URL}/api/stats?source=backtest").json()["total"]["n"] == base
        assert admin.get(f"{BASE_URL}/api/atsim").json()["reasons"]["vision"]["n"] == 0
        d = admin.get(f"{BASE_URL}/api/vision/bt").json()
        assert d["on"] is False and d["thr"] == -1


# --- vstrat reports ---
class TestVstratReport:
    def test_status_no_base_buf(self, user):
        d = user.get(f"{BASE_URL}/api/vstrat").json()
        assert "base_buf_pct" not in d

    def test_report_404(self, user):
        assert user.get(f"{BASE_URL}/api/vstrat/report/3").status_code == 404

    def test_run_and_reports_isolated(self, user):
        s0 = user.get(f"{BASE_URL}/api/stats").json()["total"]
        buf0 = user.get(f"{BASE_URL}/api/settings").json()["engine"]["sl_buf_atr"]
        assert user.post(f"{BASE_URL}/api/vstrat/run").status_code in (200, 202)
        t0 = time.time()
        while time.time() - t0 < 240:
            time.sleep(4)
            if not user.get(f"{BASE_URL}/api/vstrat").json()["running"]:
                break
        for i in (1, 2):
            r = user.get(f"{BASE_URL}/api/vstrat/report/{i}")
            assert r.status_code == 200, r.text
            rep = r.json()
            for k in ("total", "matrix", "by_strategy", "by_phase", "by_direction", "by_month", "equity_portfolio", "equity_by_pair", "pairs", "name"):
                assert k in rep, (i, k)
        assert user.get(f"{BASE_URL}/api/stats").json()["total"] == s0
        assert user.get(f"{BASE_URL}/api/settings").json()["engine"]["sl_buf_atr"] == buf0

    def test_admin_reports(self, admin):
        for i in (1, 2):
            r = admin.get(f"{BASE_URL}/api/vstrat/report/{i}")
            print("admin report", i, r.status_code)
            assert r.status_code in (200, 404)
