# Iter30 HTTP: per-env Bybit keys (key_env), /bybit/env word gate, /autotrade/confirm 404/ok/no, alerts config, ETF compare API shape
import os
import time
import pytest
import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
PROXY = "http://fvg:pass@127.0.0.1:9"


@pytest.fixture(scope="module", autouse=True)
def bb_snapshot(at_snapshot, mdb):
    s = mdb.settings.find_one({"_id": "main"}) or {}
    had, val = "bybit" in s, s.get("bybit")
    yield
    if had:
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit": val}})
    else:
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})


def put_bb(**kw):
    return requests.put(f"{API}/autotrade/bybit", json=kw, timeout=30)


def env(**kw):
    return requests.post(f"{API}/autotrade/bybit/env", json=kw, timeout=30)


def state():
    return requests.get(f"{API}/autotrade/state", timeout=30).json()


class TestKeysEnv:
    def test_setup_bybit_executor(self, mdb):
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
        r = requests.put(f"{API}/autotrade/config", json={"executor": "bybit", "alerts": False}, timeout=30)
        assert r.status_code == 200 and r.json()["executor"] == "bybit" and r.json()["alerts"] is False

    def test_save_demo_and_real_keys_masked(self, mdb):
        r = put_bb(key="DEMOKEY1111", secret="DEMOSECRET", proxy=PROXY)
        assert r.status_code == 200
        r = put_bb(key_env="real", key="REALKEY2222", secret="REALSECRET")
        d = r.json()
        assert r.status_code == 200 and "REALSECRET" not in r.text and "DEMOSECRET" not in r.text
        assert d["keys"]["demo"] == {"key": "…1111", "has_secret": True} and d["keys"]["real"] == {"key": "…2222", "has_secret": True}
        assert d["env"] == "demo" and d["key"] == "…1111" and d["real_ok"] is False
        raw = mdb.settings.find_one({"_id": "main"})["bybit"]
        assert raw["keys"]["real"] == {"key": "REALKEY2222", "secret": "REALSECRET"} and raw["proxy"] == PROXY
        s = requests.get(f"{API}/autotrade/state", timeout=30).text
        assert "REALSECRET" not in s and "DEMOSECRET" not in s and "REALKEY2222" not in s

    def test_invalid_key_env_422(self):
        assert put_bb(key_env="live", key="x").status_code == 422

    def test_real_key_change_resets_real_ok(self, mdb):
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit.real_ok": True}})
        assert put_bb(key_env="demo", key="DEMOKEY3333").json()["real_ok"] is True
        assert put_bb(key_env="real", key="REALKEY4444").json()["real_ok"] is False


class TestEnvSwitch:
    @pytest.mark.parametrize("body", [{"env": "real"}, {"env": "real", "confirm": "реал"}, {"env": "real", "confirm": "REAL"}])
    def test_wrong_word_409(self, body):
        r = env(**body)
        assert r.status_code == 409 and r.json()["detail"] == "для реального счёта введите слово РЕАЛЬНЫЙ"

    def test_bad_env_422(self):
        assert env(env="testnet").status_code == 422

    def test_live_order_blocks(self, mdb):
        mdb.ea_orders.insert_one({"oid": "TESTlive01", "status": "placed", "bybit": True, "source": "test", "ref": "TESTlive01", "symbol": "SPYUSDT",
                                  "created_at": "2026-01-01T00:00:00+00:00", "events": []})
        r = env(env="real", confirm="РЕАЛЬНЫЙ")
        mdb.ea_orders.delete_one({"oid": "TESTlive01"})
        assert r.status_code == 409 and r.json()["detail"].startswith("Переключение запрещено")

    def test_switch_real_case_insensitive_and_cleanup(self, mdb):
        mdb.ea_orders.insert_one({"oid": "TESTconf01", "status": "confirm", "source": "main", "ref": "TESTconf01", "symbol": "XAUUSD",
                                  "created_at": "2026-01-01T00:00:00+00:00", "events": []})
        mdb.ea_state.update_one({"_id": "bybit"}, {"$set": {"balance": 5, "equity": 5, "dd_halt": True, "margin_set": "cross"}})
        r = env(env="real", confirm="реальный")
        assert r.status_code == 200 and r.json()["env"] == "real" and r.json()["key"] == "…4444" and r.json()["real_ok"] is False
        assert mdb.ea_orders.find_one({"oid": "TESTconf01"})["status"] == "cancelled"
        st = mdb.ea_state.find_one({"_id": "bybit"})
        assert not any(k in st for k in ("balance", "equity", "dd_halt", "margin_set", "at"))
        s = state()
        step = next(x for x in s["checklist"] if x["key"] == "demo")
        assert step["label"] == "Реальный счёт: первый ордер подтверждён" and step["ok"] is False
        mdb.ea_orders.delete_one({"oid": "TESTconf01"})


class TestConfirm:
    def test_unknown_404(self):
        r = requests.post(f"{API}/autotrade/confirm/nope000000", json={"ok": True}, timeout=30)
        assert r.status_code == 404 and r.json()["detail"] == "ордер не ждёт подтверждения"

    def test_no_then_ok(self, mdb):
        for oid in ("TESTconf02", "TESTconf03"):
            mdb.ea_orders.insert_one({"oid": oid, "status": "confirm", "source": "main", "ref": oid, "symbol": "XAUUSD",
                                      "created_at": "2026-01-01T00:00:00+00:00", "events": []})
        r = requests.post(f"{API}/autotrade/confirm/TESTconf02", json={"ok": False}, timeout=30)
        assert r.status_code == 200 and mdb.ea_orders.find_one({"oid": "TESTconf02"})["status"] == "cancelled"
        assert state()["bybit"]["real_ok"] is False
        # disable the live executor first so the 'queued' order is never picked up by the live tick
        requests.put(f"{API}/autotrade/config", json={"enabled": False}, timeout=30)
        mdb.ea_orders.update_one({"oid": "TESTconf03"}, {"$set": {"source": "main"}})
        r = requests.post(f"{API}/autotrade/confirm/TESTconf03", json={"ok": True}, timeout=30)
        o = mdb.ea_orders.find_one({"oid": "TESTconf03"})
        mdb.ea_orders.delete_many({"oid": {"$in": ["TESTconf02", "TESTconf03"]}})
        assert r.status_code == 200 and o["status"] == "queued" and state()["bybit"]["real_ok"] is True
        assert requests.post(f"{API}/autotrade/confirm/TESTconf03", json={"ok": True}, timeout=30).status_code == 404

    def test_back_to_demo_no_word(self):
        r = env(env="demo")
        assert r.status_code == 200 and r.json()["env"] == "demo" and r.json()["real_ok"] is False
        step = next(x for x in state()["checklist"] if x["key"] == "demo")
        assert step["label"] == "Демо-счёт Bybit" and step["ok"] is True

    def test_back_to_mt5_and_alerts_toggle(self, mdb):
        r = requests.put(f"{API}/autotrade/config", json={"executor": "mt5", "alerts": False}, timeout=30)
        assert r.status_code == 200 and r.json()["executor"] == "mt5"
        assert mdb.settings.find_one({"_id": "main"})["autotrade"]["alerts"] is False


class TestEtf:
    def test_shape_and_sanity(self):
        d = None
        for _ in range(30):
            d = requests.get(f"{API}/backtest/etf", timeout=30).json()
            if not d["running"]:
                break
            time.sleep(5)
        assert d["running"] is False and d["last"], d
        last = d["last"]
        rows, sm = last["rows"], last["summary"]
        assert len(rows) > 50
        assert isinstance(last["errors"], dict)
        for k in ("total", "etf", "src", "session"):
            assert k in sm
        assert set(sm["etf"]) == {"SPY", "QQQ", "DIA", "IWM"} and set(sm["session"]) == {"в сессии", "вне сессии"}
        for k in ("n", "compared", "out_session", "not_traded", "missed_r", "r_index", "r_etf", "delta_avg", "win_index", "win_etf", "flips"):
            assert k in sm["total"], k
        need = {"src", "base", "etf", "kind", "direction", "type", "t", "ref", "r_index", "out_index", "r_etf", "out_etf", "in_session", "k", "note"}
        assert need <= set(rows[0])
        assert sm["total"]["n"] == len(rows)
        for r in rows:
            if r["etf"] in ("SPY", "IWM") and r["k"]:
                assert 0.05 < r["k"] < 0.2, r
        insess = [r for r in rows if r["in_session"] and r["r_etf"] is not None and r["r_index"] is not None and r["out_etf"] != "gap"]
        close = [r for r in insess if abs(r["r_etf"] - r["r_index"]) < 0.5]
        assert len(close) >= 0.5 * len(insess), (len(close), len(insess))
