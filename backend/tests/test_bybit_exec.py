# Bybit executor (bybit_exec) logic in-process against a fake Bybit V5: place/cancel/market+ETF rescale/skip/dup/BE/close/halt/poll quiet
import asyncio
import pytest
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
import autotrade as at  # noqa: E402
import bybit_exec as bx  # noqa: E402
from core import db, new_id  # noqa: E402

SPEC = {"stock": [("AAPLUSDT", "0.01", "0.01")], "ETF": [("SPYUSDT", "0.01", "0.01")], "commodity": [("XAUUSDT", "0.1", "0.001")],
        "forex": [("EURUSDUSDT", "0.00001", "1")]}
LAST = {"SPYUSDT": 600.0, "XAUUSDT": 2400.0, "EURUSDUSDT": 1.1, "AAPLUSDT": 230.0}
F = {"orders": {}, "pos": {}, "pnl": [], "calls": [], "fail": {}}
LOOP = asyncio.new_event_loop()


def run(coro):
    return LOOP.run_until_complete(coro)


async def fake(cfg, method, path, params=None, body=None, signed=True):
    F["calls"].append((path, body))
    p = params or {}
    if path in F["fail"]:
        raise bx.BybitError(*F["fail"][path])
    if path == "/v5/market/instruments-info":
        return {"list": [{"symbol": s, "priceFilter": {"tickSize": t}, "lotSizeFilter": {"qtyStep": q, "minOrderQty": q}, "leverageFilter": {"maxLeverage": "20"}}
                         for s, t, q in SPEC[p["symbolType"]]], "nextPageCursor": ""}
    if path == "/v5/market/tickers":
        return {"list": [{"lastPrice": str(LAST[p["symbol"]])}]}
    if path == "/v5/account/wallet-balance":
        return {"list": [{"totalWalletBalance": "10000", "totalEquity": "10000", "totalAvailableBalance": "9000"}]}
    if path in ("/v5/position/set-leverage", "/v5/position/trading-stop", "/v5/account/set-margin-mode"):
        return {}
    if path == "/v5/order/create":
        if body.get("reduceOnly"):
            F["pos"].pop(body["symbol"], None)
            return {"orderId": "close"}
        if body["orderType"] == "Limit":
            F["orders"][body["orderLinkId"]] = body
        else:
            F["pos"][body["symbol"]] = {"symbol": body["symbol"], "size": body["qty"], "side": body["side"], "avgPrice": str(LAST[body["symbol"]]),
                                        "markPrice": str(LAST[body["symbol"]])}
        return {"orderId": "BY" + new_id()[:6], "orderLinkId": body["orderLinkId"]}
    if path == "/v5/order/history":
        return {"list": F.get("hist", [])}
    if path == "/v5/order/realtime":
        return {"list": [{"orderLinkId": k} for k in F["orders"]]}
    if path == "/v5/position/list":
        return {"list": list(F["pos"].values())}
    if path == "/v5/order/cancel":
        F["orders"].pop(body["orderLinkId"], None)
        return {}
    if path == "/v5/position/closed-pnl":
        return {"list": [x for x in F["pnl"] if x["symbol"] == p["symbol"]]}
    raise AssertionError(path)


async def order(oid):
    return await db.ea_orders.find_one({"oid": oid}, {"_id": 0})


@pytest.fixture(scope="module", autouse=True)
def sim(at_snapshot, mdb):
    s = mdb.settings.find_one({"_id": "main"}) or {}
    had, val = "bybit" in s, s.get("bybit")
    orig = bx.call
    bx.call = fake
    bx._spec.update(at=0, map={})
    for c in ("ea_orders", "ea_commands", "ea_state"):
        mdb[c].delete_many({})
    run(at.save({"executor": "bybit", "enabled": False, "halted": False, "risk_pct": 0.5, "max_open": 5, "alerts": False, "one_per_pair": False}))
    mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
    run(bx.save({"env": "demo", "key_env": "demo", "key": "k", "secret": "s", "proxy": "http://u:p@1.2.3.4:8888", "leverage": 5}))
    yield
    bx.call = orig
    if had:
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit": val}})
    else:
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})


S = {}


class TestFlow:
    def test_1_test_limit_placed(self):
        t = run(at._enqueue("test", new_id(), "EURUSD", "ТЕСТ", "long", "limit", 1.10, 1.09, 1.12, 0, "test"))
        S["t"] = t
        run(bx.tick())
        o = run(order(t["oid"]))
        assert o["status"] == "placed" and o["bybit"] is True and o["bybit_symbol"] == "EURUSDUSDT", o["events"]
        assert t["oid"] in F["orders"] and F["orders"][t["oid"]]["orderType"] == "Limit"
        assert o["lots"] > 0

    def test_2_cancel_via_app(self):
        t = S["t"]
        run(at.app_exit("test", t["ref"], "close", "снято вручную"))
        run(bx.tick())
        o = run(order(t["oid"]))
        assert o["status"] == "cancelled" and o.get("cmd_done") is True
        st = run(at.state())
        ck = {x["key"]: x["ok"] for x in st["checklist"]}
        assert ck["keys"] and ck["online"] and ck["demo"] and ck["placed"] and ck["removed"] and not ck["semi"]
        assert st["ready"] is True and st["bybit"]["state"]["online"] is True

    def test_3_market_us500_spy_and_ger40_skip(self):
        run(at.save({"enabled": True}))
        m = run(at._enqueue("main", new_id(), "US500", "US500", "long", "market", 6000, 5940, 6120, 6060, "auto"))
        g = run(at._enqueue("main", new_id(), "GER40", "GER40", "long", "market", 20000, 19900, 20200, 0, "auto"))
        S["m"] = m
        run(bx.tick())
        o, og = run(order(m["oid"])), run(order(g["oid"]))
        assert o["status"] == "filled" and o["bybit_symbol"] == "SPYUSDT"
        k = o["ratio"]
        assert abs(o["b_sl"] - round(5940 * k, 2)) < 0.02 and abs(o["b_tp"] - round(6120 * k, 2)) < 0.02
        assert abs(o["b_be"] - 6060 * k) < 0.01
        assert og["status"] == "rejected" and "нет фьючерса" in og["events"][-1]["note"]

    def test_4_same_symbol_rejected(self):
        dup = run(at._enqueue("main", new_id(), "US500", "US500", "long", "market", 6000, 5940, 6120, 0, "auto"))
        run(bx.tick())
        o = run(order(dup["oid"]))
        assert o["status"] == "rejected" and "SPYUSDT" in o["events"][-1]["note"]

    def test_5_be_moved(self):
        o = run(order(S["m"]["oid"]))
        F["pos"]["SPYUSDT"]["markPrice"] = str(o["b_be"] + 1)
        run(bx.tick())
        o = run(order(S["m"]["oid"]))
        assert o.get("be_done") is True and any(c[0] == "/v5/position/trading-stop" for c in F["calls"])

    def test_6_closed_profit(self):
        o = run(order(S["m"]["oid"]))
        F["pos"].pop("SPYUSDT")
        F["pnl"].append({"symbol": "SPYUSDT", "orderId": "P1", "closedPnl": "50.5", "avgExitPrice": str(o["b_tp"]), "avgEntryPrice": "600"})
        run(bx.tick())
        run(bx.tick())  # idempotent
        o = run(order(S["m"]["oid"]))
        assert o["status"] == "closed" and o["profit"] == 50.5

    def test_7_halt_closes_position(self):
        x = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "short", "market", 2400, 2420, 2360, 0, "auto"))
        run(bx.tick())
        assert run(order(x["oid"]))["status"] == "filled"
        run(at.halt(True))
        run(bx.tick())
        o = run(order(x["oid"]))
        assert o["status"] == "closed" and "(Bybit)" in o["events"][-1]["note"] and "XAUUSDT" not in F["pos"]

    def test_8_mt5_poll_quiet(self):
        c = run(at.config())
        txt = run(at.poll(c["token"])).strip()
        assert txt.startswith("CFG|") and txt.endswith("|1") and "\n" not in txt

    def test_9_daily_uses_bybit_state(self):
        txt = run(at.daily_text())
        assert "Bybit demo" in txt and "USDT" in txt


class TestEdge:
    def test_leverage_error_blocks_queue(self):
        """A per-symbol leverage failure must not stall other queued orders forever (head-of-line)."""
        run(at.halt(False))
        bx._lev.clear()
        F["fail"]["/v5/position/set-leverage"] = (110013, "leverage invalid")
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        run(bx.tick())
        F["fail"].clear()
        o = run(order(a["oid"]))
        st = run(db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}))
        print("leverage fail -> order", o["status"], "| state error:", st.get("error"))
        assert o["status"] != "queued", "order stays queued forever and blocks the whole queue on every tick (no reject)"

    def test_unexpected_exception_leaves_sent(self):
        """Non-BybitError from order/create (e.g. KeyError on odd response) leaves order stuck in 'sent'."""
        run(db.ea_orders.update_many({"status": {"$in": ["queued", "sent", "placed", "filled"]}}, {"$set": {"status": "cancelled"}}))
        F["pos"].clear()

        async def boom(cfg, method, path, params=None, body=None, signed=True):
            if path == "/v5/order/create":
                raise RuntimeError("boom")
            return await fake(cfg, method, path, params, body, signed)
        bx.call = boom
        try:
            a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
            try:
                run(bx.tick())
            except RuntimeError:
                pass
        finally:
            bx.call = fake
        for _ in range(2):
            run(bx.tick())
        o = run(order(a["oid"]))
        print("unexpected exception -> order", o["status"])
        assert o["status"] != "sent", "order stuck in 'sent' (bybit) forever: no reconcile path for sent bybit orders"

    def test_margin_applied_once_and_on_change(self):
        n = sum(1 for c in F["calls"] if c[0] == "/v5/account/set-margin-mode")
        assert n == 1, n
        run(bx.save({"margin": "isolated"}))
        run(bx.tick())
        run(bx.tick())
        calls = [c[1] for c in F["calls"] if c[0] == "/v5/account/set-margin-mode"]
        assert len(calls) == 2 and calls[-1] == {"setMarginMode": "ISOLATED_MARGIN"}
        run(bx.save({"margin": "cross"}))

    def test_daily_stop_blocks_entries(self):
        from datetime import datetime
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"day": datetime.now(at.MSK).strftime("%Y-%m-%d"), "day_start": 20000.0}}))
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        o = run(order(a["oid"]))
        st = run(db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}))
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"day_start": 10000.0}}))
        assert st["dd_halt"] is True and o["status"] == "rejected" and "дневной стоп" in o["events"][-1]["note"]

    def test_switch_blocked_and_poll_filters(self):
        run(db.ea_orders.update_many({"status": {"$in": ["queued", "sent", "placed", "filled"]}}, {"$set": {"status": "cancelled"}}))
        F["pos"].clear()
        assert run(at.switch_blocked("mt5")) is None
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 2420, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "filled"
        msg = run(at.switch_blocked("mt5"))
        assert msg and "Bybit" in msg
        run(db.ea_commands.insert_one({"id": "TESTcmdBB", "oid": a["oid"], "action": "close", "status": "new", "at": "x"}))
        run(at.save({"executor": "mt5"}))
        c = run(at.config())
        txt = run(at.poll(c["token"], open_pos="", open_ord=""))
        run(at.save({"executor": "bybit"}))
        assert a["oid"] not in txt and "TESTcmdBB" not in txt, txt
        assert run(order(a["oid"]))["status"] == "filled"
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "closed"


class TestReal:
    def test_env_switch_requires_word_and_no_live_orders(self):
        run(db.ea_orders.update_many({"status": {"$in": ["queued", "confirm", "sent", "placed", "filled"]}}, {"$set": {"status": "cancelled"}}))
        with pytest.raises(ValueError):
            run(bx.set_env("real", "нет"))
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "filled"
        with pytest.raises(ValueError, match="Переключение запрещено"):
            run(bx.set_env("real", "РЕАЛЬНЫЙ"))
        run(db.ea_orders.update_one({"oid": a["oid"]}, {"$set": {"status": "closed"}}))
        F["pos"].clear()
        c = run(bx.set_env("real", "реальный"))
        assert c["env"] == "real" and c["real_ok"] is False and c["key"] == "" and c["keys"]["demo"]["key"] == "k"
        st = run(db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}))
        assert "at" not in st and "day_start" not in st

    def test_real_keys_separate_and_first_order_waits(self, monkeypatch):
        sent = []

        async def fake_notify(text, reply_to=None, markup=None):
            sent.append((text, markup))
            return 777
        import trades
        monkeypatch.setattr(trades, "notify", fake_notify)
        run(bx.save({"key": "RK", "secret": "RS", "key_env": "real"}))
        c = run(bx.config())
        assert c["key"] == "RK" and c["keys"]["demo"]["key"] == "k" and bx.public(c)["keys"]["real"]["key"] == "…RK"
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        b = run(at._enqueue("main", new_id(), "EURUSD", "EURUSD", "long", "market", 1.1, 1.09, 1.12, 0, "auto"))
        n_create = sum(1 for x in F["calls"] if x[0] == "/v5/order/create")
        run(bx.tick())
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "confirm" and run(order(b["oid"]))["status"] == "queued"
        assert sum(1 for x in F["calls"] if x[0] == "/v5/order/create") == n_create
        assert len(sent) == 1 and "РЕАЛЬНОМ" in sent[0][0] and sent[0][1]["inline_keyboard"][0][0]["callback_data"] == f"x:ok:{a['oid']}"
        assert run(order(a["oid"]))["confirm_msg"] == 777

    def test_confirm_via_telegram_then_auto(self, monkeypatch):
        import telegram_client as tg

        async def noop(*a, **k):
            return None
        monkeypatch.setattr(tg, "answer_callback", noop)
        monkeypatch.setattr(tg, "edit_markup", noop)
        o = run(db.ea_orders.find_one({"status": "confirm"}, {"_id": 0}))
        run(bx.on_callback({"id": "1", "data": f"x:ok:{o['oid']}", "message": {"chat": {"id": 1}, "message_id": 777}}))
        assert run(bx.config())["real_ok"] is True
        run(bx.tick())
        assert run(order(o["oid"]))["status"] == "filled"
        assert run(db.ea_orders.count_documents({"status": "queued", "source": "main"})) == 0

    def test_reject_and_back_to_demo(self):
        run(bx.save({"real_ok": False}))
        a = run(at._enqueue("main", new_id(), "US500", "US500", "long", "market", 6000, 5940, 6120, 0, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "confirm"
        assert run(bx.confirm(a["oid"], False)) and run(order(a["oid"]))["status"] == "cancelled"
        assert run(bx.config())["real_ok"] is False
        run(db.ea_orders.update_many({"bybit": True, "status": {"$in": ["sent", "placed", "filled"]}}, {"$set": {"status": "closed"}}))
        F["pos"].clear()
        c = run(bx.set_env("demo"))
        assert c["env"] == "demo" and c["key"] == "k"


class TestAlerts:
    def test_offline_restore_and_daily_stop_once(self):
        import at_alerts
        from datetime import datetime, timedelta, timezone
        run(at.save({"executor": "bybit", "enabled": True, "alerts": False}))
        run(db.ea_state.delete_one({"_id": "alerts"}))
        old = (datetime.now(timezone.utc) - timedelta(minutes=7)).isoformat()
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": old, "error": "нет связи с Bybit через прокси: ConnectError", "dd_halt": False}}, upsert=True))
        out, upd, on = run(at_alerts.messages())
        assert on is False and len(out) == 1 and "нет связи — API Bybit" in out[0] and "ConnectError" in out[0]
        run(db.ea_state.update_one({"_id": "alerts"}, {"$set": upd}, upsert=True))
        assert run(at_alerts.messages())[0] == []
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": datetime.now(timezone.utc).isoformat(), "error": "", "dd_halt": True, "day_start": 10000, "equity": 9600}}))
        out, upd, _ = run(at_alerts.messages())
        assert len(out) == 2 and "связь восстановлена" in out[0] and "Дневной стоп" in out[1]
        run(db.ea_state.update_one({"_id": "alerts"}, {"$set": upd}, upsert=True))
        assert run(at_alerts.messages())[0] == []
        run(db.ea_state.delete_one({"_id": "alerts"}))


class TestOnePerPair:
    def test_pair_busy_rule(self):
        run(db.ea_orders.update_many({"status": {"$in": ["queued", "confirm", "sent", "placed", "filled"]}}, {"$set": {"status": "cancelled"}}))
        run(at.save({"one_per_pair": True, "enabled": True, "halted": False, "max_open": 5}))
        try:
            t = run(at._enqueue("test", new_id(), "EURUSD", "ТЕСТ", "long", "limit", 1.1, 1.09, 1.12, 0, "test"))
            m = run(at._enqueue("main", new_id(), "EURUSD", "EURUSD", "long", "market", 1.1, 1.09, 1.12, 0, "auto"))
            assert t and m, "test orders neither blocked nor occupy the pair"
            t2 = run(at._enqueue("test", new_id(), "EURUSD", "ТЕСТ", "long", "limit", 1.1, 1.09, 1.12, 0, "test"))
            assert t2, "test order is not blocked by a busy pair"
            run(db.ea_orders.update_one({"oid": m["oid"]}, {"$set": {"status": "filled"}}))
            ref = new_id()
            assert run(at._enqueue("bo", ref, "EURUSD", "EURUSD", "short", "market", 1.1, 1.11, 1.08, 0, "manual")) is None
            sk = run(db.ea_orders.find_one({"ref": ref, "status": "skipped"}, {"_id": 0}))
            assert sk["reason"] == "pair_busy" and sk["events"][-1]["note"] == "по паре уже есть сделка: EURUSD: в позиции · движок"
            u = run(at._enqueue("main", new_id(), "US500", "US500", "long", "limit", 6000, 5940, 6120, 0, "auto"))
            ref2 = new_id()
            assert u and run(at._enqueue("bo", ref2, "OANDA:SPX500USD", "S&P 500", "long", "market", 6000, 5940, 6120, 0, "auto")) is None
            note = run(db.ea_orders.find_one({"ref": ref2}, {"_id": 0}))["events"][-1]["note"]
            assert note == "по паре уже есть сделка: US500: в очереди · движок", note
            run(db.ea_orders.update_one({"oid": u["oid"]}, {"$set": {"status": "confirm"}}))
            assert run(at._enqueue("bo", new_id(), "OANDA:SPX500USD", "S&P 500", "long", "market", 6000, 5940, 6120, 0, "auto")) is None
            run(db.ea_orders.update_one({"oid": u["oid"]}, {"$set": {"status": "cancelled"}}))
            assert run(at._enqueue("bo", new_id(), "OANDA:SPX500USD", "S&P 500", "long", "market", 6000, 5940, 6120, 0, "auto"))
            assert "по паре уже есть сделка — 3" in run(at.daily_text())
            run(at.save({"one_per_pair": False}))
            assert run(at._enqueue("bo", new_id(), "EURUSD", "EURUSD", "short", "market", 1.1, 1.11, 1.08, 0, "auto"))
        finally:
            run(at.save({"one_per_pair": False}))
            run(db.ea_orders.update_many({"status": {"$in": ["queued", "confirm", "sent", "placed", "filled"]}}, {"$set": {"status": "cancelled"}}))
