# Bybit executor API: executor switch, /autotrade/bybit settings & validation, /bybit/check errors, MT5 EA quiet in bybit mode
import os
import time
import pytest
import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
PROXY = "http://fvg:pass@127.0.0.1:9"


@pytest.fixture(scope="module", autouse=True)
def bb_snapshot(at_snapshot, mdb):
    """at_snapshot restores ea_* + autotrade; additionally restore/unset settings.bybit."""
    s = mdb.settings.find_one({"_id": "main"}) or {}
    had, val = "bybit" in s, s.get("bybit")
    yield
    if had:
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit": val}})
    else:
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})


def put_cfg(**kw):
    return requests.put(f"{API}/autotrade/config", json=kw, timeout=30)


def put_bb(**kw):
    return requests.put(f"{API}/autotrade/bybit", json=kw, timeout=30)


def state():
    r = requests.get(f"{API}/autotrade/state", timeout=30)
    assert r.status_code == 200
    return r.json()


@pytest.fixture(scope="module")
def token():
    return state()["config"]["token"]


# --- executor switch & state shape
class TestExecutor:
    def test_switch_bybit_persists_and_state_shape(self, mdb):
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
        r = put_cfg(executor="bybit")
        assert r.status_code == 200 and r.json()["executor"] == "bybit"
        d = state()
        assert d["config"]["executor"] == "bybit"
        b = d["bybit"]
        assert b["env"] == "demo" and b["margin"] == "cross" and b["leverage"] == 5
        assert b["key"] == "" and b["has_secret"] is False and b["proxy"] == ""
        assert "online" in b["state"] and b["state"]["online"] is False
        assert [s["key"] for s in d["checklist"]] == ["keys", "online", "demo", "placed", "removed", "semi"]
        assert "secret" not in b

    def test_bad_executor_422(self):
        assert put_cfg(executor="ib").status_code == 422

    def test_mt5_state_shape(self):
        assert put_cfg(executor="mt5").status_code == 200
        d = state()
        assert "bybit" not in d
        assert [s["key"] for s in d["checklist"]] == ["online", "demo", "placed", "removed", "semi"]
        assert put_cfg(executor="bybit").status_code == 200


# --- PUT /autotrade/bybit
class TestBybitSettings:
    def test_save_masks(self):
        r = put_bb(key="TESTKEY1234", secret="TESTSECRET", proxy=PROXY, margin="isolated", leverage=10)
        assert r.status_code == 200, r.text
        j = r.json()
        assert "TESTSECRET" not in r.text and "secret" not in j
        assert j["key"] == "…1234" and j["has_secret"] is True
        assert j["proxy"] == "http://fvg:***@127.0.0.1:9" and "pass" not in j["proxy"]
        assert j["margin"] == "isolated" and j["leverage"] == 10
        b = state()["bybit"]
        assert b["key"] == "…1234" and b["has_secret"] and b["proxy"] == "http://fvg:***@127.0.0.1:9"
        assert "TESTSECRET" not in requests.get(f"{API}/autotrade/state", timeout=30).text

    def test_empty_key_secret_and_masked_proxy_keep_saved(self, mdb):
        r = put_bb(key="", secret="", proxy="http://fvg:***@127.0.0.1:9", margin="cross", leverage=3)
        assert r.status_code == 200, r.text
        raw = mdb.settings.find_one({"_id": "main"})["bybit"]
        assert raw["keys"]["demo"] == {"key": "TESTKEY1234", "secret": "TESTSECRET"} and raw["proxy"] == PROXY and "key" not in raw
        assert raw["margin"] == "cross" and raw["leverage"] == 3

    @pytest.mark.parametrize("proxy", ["ftp://x:1", "127.0.0.1:8888", "fvg:pass@1.2.3.4:8888"])
    def test_bad_proxy_422(self, proxy):
        assert put_bb(proxy=proxy).status_code == 422

    @pytest.mark.parametrize("p", ["https://u:p@1.2.3.4:8888", "socks5://u:p@1.2.3.4:1080"])
    def test_good_proxy_schemes(self, p):
        r = put_bb(proxy=p)
        assert r.status_code == 200 and "***" in r.json()["proxy"]
        assert put_bb(proxy=PROXY).status_code == 200

    @pytest.mark.parametrize("body", [{"leverage": 0}, {"leverage": 101}, {"key_env": "testnet"}, {"key_env": "live"}, {"margin": "portfolio"}])
    def test_validation_422(self, body):
        assert put_bb(**body).status_code == 422


# --- POST /autotrade/bybit/check
class TestCheck:
    def test_bogus_proxy_error(self):
        assert put_bb(proxy=PROXY).status_code == 200
        r = requests.post(f"{API}/autotrade/bybit/check", timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["ok"] is False and ("прокси" in j["error"] or "нет связи" in j["error"]), j
        b = state()["bybit"]["state"]
        assert b["error"] and b["online"] is False

    def test_no_proxy_geoblock(self, mdb):
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit.proxy": ""}})
        r = requests.post(f"{API}/autotrade/bybit/check", timeout=60)
        assert r.status_code == 200, r.text
        j = r.json()
        assert j["ok"] is False and "Bybit блокирует страну" in j["error"], j
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit.proxy": PROXY}})

    def test_socks5_proxy_no_500(self, mdb):
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit.proxy": "socks5://u:p@127.0.0.1:9"}})
        try:
            r = requests.post(f"{API}/autotrade/bybit/check", timeout=60)
            assert r.status_code == 200, f"socks5 proxy -> {r.status_code} {r.text[:200]}"
            assert r.json()["ok"] is False
        finally:
            mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit.proxy": PROXY}})


# --- MT5 EA quiet while executor=bybit
class TestEaQuiet:
    def test_poll_cfg_only_and_bybit_orders_untouched(self, token, mdb):
        assert put_cfg(executor="bybit", halted=False).status_code in (200, 422)
        mdb.ea_orders.insert_many([
            {"id": "TEST_bq", "oid": "TESTbq0001", "source": "test", "ref": "TEST_bq", "app_symbol": "EURUSD", "symbol": "EURUSD", "direction": "long",
             "type": "limit", "entry": 1.0, "sl": 0.99, "tp": 1.02, "be_at": 0, "status": "queued", "created_at": "2099-01-01T00:00:00+00:00", "events": []},
            {"id": "TEST_bp", "oid": "TESTbp0001", "source": "test", "ref": "TEST_bp", "app_symbol": "EURUSD", "symbol": "EURUSD", "direction": "long",
             "type": "limit", "entry": 1.0, "sl": 0.99, "tp": 1.02, "be_at": 1.01, "status": "placed", "bybit": True, "bybit_symbol": "EURUSDUSDT",
             "created_at": "2099-01-01T00:00:00+00:00", "events": []},
            {"id": "TEST_bf", "oid": "TESTbf0001", "source": "test", "ref": "TEST_bf", "app_symbol": "XAUUSD", "symbol": "XAUUSD", "direction": "long",
             "type": "market", "entry": 1.0, "sl": 0.99, "tp": 1.02, "be_at": 1.01, "status": "filled", "bybit": True, "bybit_symbol": "XAUUSDT",
             "created_at": "2099-01-01T00:00:00+00:00", "events": []}])
        mdb.ea_commands.insert_one({"id": "TEST_cmd", "oid": "TESTbp0001", "action": "close", "status": "new", "at": "2099-01-01T00:00:00+00:00"})
        r = requests.get(f"{API}/ea/poll", params={"token": token, "ver": 2, "open_pos": "", "open_ord": ""}, timeout=30)
        assert r.status_code == 200
        lines = [x for x in r.text.strip().split("\n") if x]
        assert len(lines) == 1 and lines[0].startswith("CFG|") and lines[0].endswith("|1"), r.text
        assert mdb.ea_orders.find_one({"oid": "TESTbq0001"})["status"] == "queued"
        assert mdb.ea_orders.find_one({"oid": "TESTbp0001"})["status"] == "placed"
        assert mdb.ea_orders.find_one({"oid": "TESTbf0001"})["status"] == "filled"

    def test_back_to_mt5_restores_and_ignores_bybit_orders(self, token, mdb):
        r = put_cfg(executor="mt5")
        assert r.status_code == 409 and "Переключение запрещено" in r.json()["detail"], r.text
        mdb.settings.update_one({"_id": "main"}, {"$set": {"autotrade.executor": "mt5"}})
        r = requests.get(f"{API}/ea/poll", params={"token": token, "ver": 2, "open_pos": "", "open_ord": ""}, timeout=30)
        assert r.status_code == 200
        txt = r.text
        assert txt.split("\n")[0].startswith("CFG|")
        if not state()["config"]["halted"]:
            assert "ORDER|TESTbq0001|" in txt, txt
        assert "TESTbf0001" not in txt and "TEST_cmd" not in txt, txt
        # bybit:true orders are not reconciled by the MT5 poll
        assert mdb.ea_orders.find_one({"oid": "TESTbp0001"})["status"] == "placed"
        assert mdb.ea_orders.find_one({"oid": "TESTbf0001"})["status"] == "filled"
        print("MT5 poll after switch back:\n" + txt)
