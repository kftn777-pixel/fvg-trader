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
    run(at.save({"executor": "bybit", "enabled": False, "halted": False, "risk_pct": 0.5, "max_open": 5}))
    run(bx.save({"key": "k", "secret": "s", "proxy": "http://u:p@1.2.3.4:8888", "leverage": 5}))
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
