# Iteration 43: AtSim cross-margin model + closed-trade review/advice (Telegram deep link)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"


def _login(email, pw):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {email}: {r.status_code}")
    return s


@pytest.fixture(scope="module")
def admin():
    return _login("kftn777@gmail.com", "Fvg-djAsnjlSIrtm")


@pytest.fixture(scope="module")
def user():
    return _login("trader.test1@example.com", "test12345")


# ---------- AtSim margin ----------
class TestAtSimMargin:
    def test_get_atsim_margin_shape(self, admin):
        r = admin.get(f"{API}/atsim", timeout=180)
        assert r.status_code == 200
        m = r.json()["margin"]
        for k in ("on", "lev", "mc", "lev_src", "mc_src", "so"):
            assert k in m["cfg"]
        if m["cfg"]["on"]:
            assert isinstance(m["series"], list) and m["min"] is not None and m["t"] and m["level"] is not None

    @pytest.mark.parametrize("body", [{"on": True, "lev": 0, "mc": 100}, {"on": True, "lev": 5001, "mc": 100},
                                      {"on": True, "lev": 100, "mc": 5}, {"on": True, "lev": 100, "mc": 501}])
    def test_margin_validation(self, user, body):
        assert user.put(f"{API}/atsim/margin", json=body, timeout=60).status_code == 422

    def test_margin_lev_change_and_off(self, admin):
        def margin_n(d):
            return sum(x.get("n", 0) for x in (d.get("reasons") or []) if x.get("reason") == "margin") if isinstance(d.get("reasons"), list) else None
        try:
            a = admin.put(f"{API}/atsim/margin", json={"on": True, "lev": 100, "mc": 100}, timeout=240).json()
            b = admin.put(f"{API}/atsim/margin", json={"on": True, "lev": 30, "mc": 100}, timeout=240).json()
            print("lev100 min", a["margin"]["min"], "lev30 min", b["margin"]["min"])
            print("reasons keys", type(b.get("reasons")), str(b.get("reasons"))[:400])
            assert b["margin"]["cfg"]["lev"] == 30
            assert b["margin"]["min"] < a["margin"]["min"]
            off = admin.put(f"{API}/atsim/margin", json={"on": False, "lev": 30, "mc": 100}, timeout=240).json()
            assert off["margin"]["min"] is None and off["margin"]["cfg"]["on"] is False
            print("off reasons", str(off.get("reasons"))[:400])
        finally:
            r = admin.put(f"{API}/atsim/margin", json={"on": True, "lev": 100, "mc": 100}, timeout=240)
            assert r.status_code == 200 and r.json()["margin"]["cfg"]["lev"] == 100


# ---------- Close review ----------
def _closed_live(s):
    r = s.get(f"{API}/trades", params={"status": "closed", "limit": 500}, timeout=60)
    assert r.status_code == 200
    return [t for t in r.json() if t.get("status") == "closed" and t.get("origin") != "engine_bt" and not str(t.get("origin", "")).endswith("_bt")]


class TestCloseReview:
    def test_review_get_unknown_404(self, user):
        assert user.get(f"{API}/trades/nonexistent-xyz/close-review").status_code == 404
        assert user.post(f"{API}/trades/nonexistent-xyz/close-review").status_code == 404

    def test_review_get_shape(self, user):
        ts = _closed_live(user)
        assert ts, "no closed live trades"
        r = user.get(f"{API}/trades/{ts[0]['id']}/close-review")
        assert r.status_code == 200
        d = r.json()
        print("GET review keys", list(d.keys())[:20])
        assert "status" in d and "review" in d

    def test_review_get_still_serves_trade_card(self, user):
        """Regression: Statistics TradeCard uses GET /trades/{id}/review expecting chartable/strategy_name."""
        bt = user.get(f"{API}/trades", params={"origin": "engine_bt", "limit": 5}, timeout=60).json()
        tid = (bt or _closed_live(user))[0]["id"]
        d = user.get(f"{API}/trades/{tid}/review").json()
        assert "chartable" in d and "strategy_name" in d, f"TradeCard payload missing; got keys {list(d.keys())}"

    def test_review_non_closed_404(self, user):
        r = user.get(f"{API}/trades", params={"limit": 500}, timeout=60).json()
        nc = [t for t in r if t.get("status") != "closed"]
        if not nc:
            pytest.skip("no non-closed trades")
        assert user.post(f"{API}/trades/{nc[0]['id']}/close-review").status_code == 404

    def test_build_review_and_apply(self, user):
        ts = _closed_live(user)
        tid = ts[0]["id"]
        r = user.post(f"{API}/trades/{tid}/close-review", timeout=120)
        assert r.status_code == 200
        rev = r.json()["review"]
        print("REVIEW", rev["text"], "\nADVICE", rev["advice"])
        assert rev["facts"] and rev["at"] and rev["applied"] is False
        assert rev["text"], "LLM text empty"
        g = user.get(f"{API}/trades/{tid}/close-review").json()
        assert g["review"]["at"] == rev["at"]
        before = user.get(f"{API}/settings").json().get("engine")
        ap = user.post(f"{API}/trades/{tid}/advice/apply")
        if rev["advice"] is None:
            assert ap.status_code == 404 and "совета нет" in ap.text
        else:
            assert rev["advice"]["gain_r"] > 0
            assert ap.status_code == 200
            assert user.get(f"{API}/trades/{tid}/close-review").json()["review"]["applied"] is True
            after = user.get(f"{API}/settings").json().get("engine")
            print("engine changed:", before != after)
            if before != after:
                rr = user.put(f"{API}/settings", json={"engine": before})
                print("restore engine", rr.status_code)
