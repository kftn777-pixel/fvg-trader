# Iteration 31: «Одна сделка на пару» (autotrade._enqueue/_pair_busy, in-process + HTTP config) and Bybit diag endpoint (real requests, secrets masking)
import asyncio
import json
import os
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
import autotrade as at  # noqa: E402
from core import db, new_id  # noqa: E402

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
LOOP = asyncio.new_event_loop()
asyncio.set_event_loop(LOOP)
ACTIVE = ["queued", "confirm", "sent", "placed", "filled"]


def run(c):
    return LOOP.run_until_complete(c)


def enq(src, sym, via="auto", ref=None, d="long"):
    return run(at._enqueue(src, ref or new_id(), sym, sym, d, "market", 1.1, 1.09, 1.12, 0, via))


def note_of(ref):
    o = run(db.ea_orders.find_one({"ref": ref, "status": "skipped"}, {"_id": 0}))
    return o and (o["reason"], o["events"][-1]["note"])


@pytest.fixture(autouse=True)
def clean(at_snapshot):
    run(db.ea_orders.delete_many({}))
    run(at.save({"one_per_pair": True, "enabled": True, "halted": False, "max_open": 5, "sources": {"main": True, "bo": True}, "alerts": False}))
    yield
    run(db.ea_orders.delete_many({}))


# --- enqueue rule ---
class TestPairRule:
    def test_stock_aapl_vs_nasdaq(self):
        a = enq("main", "AAPL")
        assert a
        ref = new_id()
        assert enq("bo", "NASDAQ:AAPL", "manual", ref) is None
        r, n = note_of(ref)
        assert r == "pair_busy" and n.startswith("по паре уже есть сделка: ") and "AAPL" in n and n.endswith("в очереди · движок"), n

    def test_placed_label_limitka_and_reverse_source(self):
        b = enq("bo", "OANDA:SPX500USD")
        assert b
        run(db.ea_orders.update_one({"oid": b["oid"]}, {"$set": {"status": "placed"}}))
        ref = new_id()
        assert enq("main", "US500", "manual", ref, "short") is None
        assert note_of(ref) == ("pair_busy", "по паре уже есть сделка: US500: лимитка · пробой W")

    def test_sent_label(self):
        m = enq("main", "EURUSD")
        run(db.ea_orders.update_one({"oid": m["oid"]}, {"$set": {"status": "sent"}}))
        ref = new_id()
        assert enq("main", "EURUSD", "auto", ref) is None
        assert note_of(ref) == ("pair_busy", "по паре уже есть сделка: EURUSD: отправлен · движок")

    def test_closed_rejected_free_pair(self):
        for st in ("closed", "rejected", "cancelled", "skipped"):
            m = enq("main", "GBPUSD")
            assert m, st
            run(db.ea_orders.update_one({"oid": m["oid"]}, {"$set": {"status": st}}))
        assert enq("bo", "GBPUSD")

    def test_rule_off_both_queued(self):
        run(at.save({"one_per_pair": False}))
        assert enq("main", "EURUSD") and enq("bo", "EURUSD")
        assert run(db.ea_orders.count_documents({"status": "queued", "app_symbol": "EURUSD"})) == 2

    def test_absent_means_true(self):
        run(db.settings.update_one({"_id": "main"}, {"$unset": {"autotrade.one_per_pair": ""}}))
        assert enq("main", "EURUSD") and enq("bo", "EURUSD") is None

    def test_skips_do_not_consume_max_open(self):
        run(at.save({"max_open": 2}))
        assert enq("main", "EURUSD")
        for _ in range(4):
            assert enq("bo", "EURUSD") is None
        assert run(db.ea_orders.count_documents({"status": "skipped", "reason": "pair_busy"})) == 4
        assert enq("main", "GBPUSD"), "2nd slot must still be free"
        ref = new_id()
        assert enq("main", "USDJPY", "auto", ref) is None
        assert note_of(ref)[0] == "max_open"

    def test_same_ref_silently_deduped(self):
        ref = new_id()
        assert enq("main", "EURUSD", "manual", ref)
        assert enq("main", "EURUSD", "manual", ref) is None
        assert run(db.ea_orders.count_documents({"ref": ref})) == 1, "dedupe must not log a skip row"

    def test_test_orders_neither_blocked_nor_occupy(self):
        t = run(at._enqueue("test", new_id(), "EURUSD", "T", "long", "limit", 1.1, 1.09, 1.12, 0, "test"))
        assert t and enq("main", "EURUSD")
        assert run(at._enqueue("test", new_id(), "EURUSD", "T", "long", "limit", 1.1, 1.09, 1.12, 0, "test"))

    def test_daily_group(self):
        m = enq("main", "EURUSD")
        enq("bo", "EURUSD")
        enq("bo", "EURUSD")
        # NOTE: with only queued/confirm busy orders daily_text takes the 'Сделок не было' branch and omits skip groups (minor, reported)
        run(db.ea_orders.update_one({"oid": m["oid"]}, {"$set": {"status": "filled"}, "$push": {"events": {"status": "sent", "at": m["created_at"], "note": "x"}}}))
        txt = run(at.daily_text())
        assert "по паре уже есть сделка — 2" in txt, txt


# --- HTTP config ---
class TestConfigHTTP:
    def test_put_get_persist(self):
        for v in (False, True):
            r = requests.put(f"{BASE}/api/autotrade/config", json={"one_per_pair": v}, timeout=20)
            assert r.status_code == 200, r.text
            s = requests.get(f"{BASE}/api/autotrade/state", timeout=20).json()
            assert s["config"]["one_per_pair"] is v
            assert run(db.settings.find_one({"_id": "main"}))["autotrade"]["one_per_pair"] is v

    def test_absent_default_true_http(self):
        run(db.settings.update_one({"_id": "main"}, {"$unset": {"autotrade.one_per_pair": ""}}))
        assert requests.get(f"{BASE}/api/autotrade/state", timeout=20).json()["config"]["one_per_pair"] is True

    def test_bad_type(self):
        assert requests.put(f"{BASE}/api/autotrade/config", json={"one_per_pair": "maybe"}, timeout=20).status_code == 422


# --- diag (real network) ---
def _secret_vals():
    b = run(db.settings.find_one({"_id": "main"})).get("bybit") or {}
    return [v for e in (b.get("keys") or {}).values() for v in (e or {}).values() if isinstance(v, str) and len(v) >= 3]


class TestDiag:
    def _check(self, d, secrets):
        txt = json.dumps(d, ensure_ascii=False)
        for s in secrets:
            assert s not in txt, "secret leaked"
        assert set(("at", "ok", "verdict", "env", "proxy", "routes", "report")) <= set(d)
        return txt

    def test_direct_only(self):
        r = requests.post(f"{BASE}/api/autotrade/bybit/diag", timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        self._check(d, _secret_vals())
        assert d["ok"] is False and list(d["routes"]) == ["direct"]
        dr = d["routes"]["direct"]
        print("IP", dr["ip"].get("country"))
        probes = {(p["env"], p["signed"]): p for p in dr["probes"]}
        assert ("demo", False) in probes and ("real", False) in probes
        assert ("demo", True) in probes and ("real", True) in probes  # both keys saved
        for p in dr["probes"]:
            assert p["path"] == ("/v5/account/wallet-balance" if p["signed"] else "/v5/market/time")
            print(p["env"], p["signed"], p.get("status"), p.get("headers", {}).get("server"), (p.get("body") or p.get("error", ""))[:80])
            assert len(p.get("body") or "") <= 300
        pub = probes[(d["env"], False)]
        if pub.get("status") == 403:
            assert any(v.startswith("Напрямую Bybit отвечает 403: страна сервера приложения (IP ") and "заблокирована — нужен прокси." in v for v in d["verdict"]), d["verdict"]
            assert "cloudfront" in (pub.get("body") or "").lower() or "cloudfront" in pub["headers"].get("server", "").lower()
        assert any(v.startswith("Прокси не указан") for v in d["verdict"])

    def test_bogus_proxy(self):
        orig = run(db.settings.find_one({"_id": "main"})).get("bybit")
        try:
            run(db.settings.update_one({"_id": "main"}, {"$set": {"bybit.proxy": "http://fvg:secretpass@127.0.0.1:9"}}))
            d = requests.post(f"{BASE}/api/autotrade/bybit/diag", timeout=90).json()
            txt = self._check(d, _secret_vals() + ["secretpass"])
            assert "proxy" in d["routes"] and d["proxy"] == "http://fvg:***@127.0.0.1:9"
            assert any("Через прокси: к прокси не подключиться" in v for v in d["verdict"]), d["verdict"]
            assert all(p.get("error") for p in d["routes"]["proxy"]["probes"])
            assert "secretpass" not in txt
        finally:
            run(db.settings.update_one({"_id": "main"}, {"$set": {"bybit": orig}}))
        assert run(db.settings.find_one({"_id": "main"})).get("bybit") == orig
