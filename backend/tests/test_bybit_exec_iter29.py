# Iteration 29 regression: Bybit executor edge cases (sent-verification, per-order errors, leverage format, pnl filter,
# cross-executor command/MANAGE isolation, daily-stop rollover, switch block, real call() error mapping). Fake bx.call in-process.
import asyncio
from datetime import datetime
import pytest
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
import autotrade as at  # noqa: E402
import bybit_exec as bx  # noqa: E402
from core import db, new_id  # noqa: E402

SPEC = {"stock": [("AAPLUSDT", "0.01", "0.01")], "ETF": [("SPYUSDT", "0.01", "0.01")], "commodity": [("XAUUSDT", "0.1", "0.001")],
        "forex": [("EURUSDUSDT", "0.00001", "1"), ("GBPUSDUSDT", "0.00001", "1")]}
LAST = {"SPYUSDT": 600.0, "XAUUSDT": 2400.0, "EURUSDUSDT": 1.1, "GBPUSDUSDT": 1.3, "AAPLUSDT": 230.0}
F = {"orders": {}, "pos": {}, "pnl": [], "calls": [], "fail": {}, "hist": [], "wallet": ("10000", "10000"), "ghost": False}
LOOP = asyncio.new_event_loop()


def run(coro):
    return LOOP.run_until_complete(coro)


async def fake(cfg, method, path, params=None, body=None, signed=True):
    F["calls"].append((path, body))
    p = params or {}
    if path in F["fail"]:
        if path == "/v5/order/create" and F["ghost"] and not body.get("reduceOnly"):
            F["orders"][body["orderLinkId"]] = body  # request reached Bybit but answer lost
        raise bx.BybitError(*F["fail"][path])
    if path == "/v5/market/instruments-info":
        return {"list": [{"symbol": s, "priceFilter": {"tickSize": t}, "lotSizeFilter": {"qtyStep": q, "minOrderQty": q}, "leverageFilter": {"maxLeverage": "20"}}
                         for s, t, q in SPEC[p["symbolType"]]], "nextPageCursor": ""}
    if path == "/v5/market/tickers":
        return {"list": [{"lastPrice": str(LAST[p["symbol"]])}]}
    if path == "/v5/account/wallet-balance":
        b, e = F["wallet"]
        return {"list": [{"totalWalletBalance": b, "totalEquity": e, "totalAvailableBalance": e}]}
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
        return {"orderId": "BY" + new_id()[:6]}
    if path == "/v5/order/history":
        return {"list": [x for x in F["hist"] if x.get("orderLinkId") == p.get("orderLinkId")]}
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


def clear_live():
    run(db.ea_orders.update_many({"status": {"$in": ["queued", "sent", "placed", "filled"]}}, {"$set": {"status": "cancelled"}}))
    run(db.ea_commands.delete_many({}))
    F["pos"].clear(); F["orders"].clear(); F["fail"].clear(); F["hist"].clear(); F["ghost"] = False


def enq(sym, kind="market", d="long", e=None, sl=None, tp=None, be=0):
    px = {"XAUUSD": 2400, "EURUSD": 1.1, "GBPUSD": 1.3, "US500": 6000}[sym]
    e = e or px
    sl = sl or (px * 0.99 if d == "long" else px * 1.01)
    tp = tp or (px * 1.02 if d == "long" else px * 0.98)
    return run(at._enqueue("main", new_id(), sym, sym, d, kind, e, sl, tp, be, "auto"))


@pytest.fixture(scope="module", autouse=True)
def sim(at_snapshot, mdb):
    s = mdb.settings.find_one({"_id": "main"}) or {}
    had, val = "bybit" in s, s.get("bybit")
    orig = bx.call
    bx.call = fake
    bx._spec.update(at=0, map={})
    bx._lev.clear()
    for c in ("ea_orders", "ea_commands", "ea_state"):
        mdb[c].delete_many({})
    run(at.save({"executor": "bybit", "enabled": True, "full_auto": False, "halted": False, "risk_pct": 0.5, "max_open": 10, "daily_loss_pct": 3.0, "alerts": False, "one_per_pair": False}))
    mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
    run(bx.save({"env": "demo", "key_env": "demo", "key": "k", "secret": "s", "proxy": "http://u:p@1.2.3.4:8888", "leverage": 5.0, "margin": "cross"}))
    yield
    bx.call = orig
    bx._spec.update(at=0, map={})
    if had:
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit": val}})
    else:
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})


class TestPlaceAndVerify:
    def test_leverage_string_and_ratio(self):
        clear_live()
        o = enq("XAUUSD")
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "filled" and x["ratio"] == 1.0 and x["b_digits"] == 1 and x["bybit_symbol"] == "XAUUSDT"
        lev = [c[1] for c in F["calls"] if c[0] == "/v5/position/set-leverage"][-1]
        assert lev["buyLeverage"] == "5" and lev["sellLeverage"] == "5", lev

    def test_network_error_before_create_keeps_queued(self):
        clear_live()
        F["fail"]["/v5/market/tickers"] = (-1, "нет связи")
        o = enq("EURUSD", "limit", e=1.09, sl=1.08, tp=1.12)
        run(bx.tick())
        x = run(order(o["oid"]))
        st = run(db.ea_state.find_one({"_id": "bybit"}))
        F["fail"].clear()
        assert x["status"] == "queued" and "нет связи" in st["error"]

    def test_network_error_at_create_then_verified_placed(self):
        clear_live()
        F["fail"]["/v5/order/create"] = (-1, "таймаут")
        F["ghost"] = True
        o = enq("EURUSD", "limit", e=1.09, sl=1.08, tp=1.12)
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "sent" and x["bybit"] is True and x["bybit_symbol"] == "EURUSDUSDT" and x["b_entry"] > 0
        F["fail"].clear(); F["ghost"] = False
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "placed", x["events"]

    def test_sent_verified_by_history_filled(self):
        clear_live()
        F["fail"]["/v5/order/create"] = (-1, "таймаут")
        o = enq("XAUUSD")
        run(bx.tick())
        F["fail"].clear()
        F["hist"].append({"orderLinkId": o["oid"], "orderStatus": "Filled", "orderId": "H1"})
        F["pos"]["XAUUSDT"] = {"symbol": "XAUUSDT", "size": "0.1", "side": "Buy", "avgPrice": "2401", "markPrice": "2401"}
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "filled" and x["ticket"] == "H1" and x["fill_price"] == 2401.0

    def test_sent_not_found_rejected(self):
        clear_live()
        F["fail"]["/v5/order/create"] = (-1, "таймаут")
        o = enq("XAUUSD")
        run(bx.tick())
        F["fail"].clear()
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "rejected" and "Bybit не подтвердил ордер" in x["events"][-1]["note"]

    def test_sent_history_cancelled_with_reason(self):
        clear_live()
        F["fail"]["/v5/order/create"] = (-1, "таймаут")
        o = enq("XAUUSD")
        run(bx.tick())
        F["fail"].clear()
        F["hist"].append({"orderLinkId": o["oid"], "orderStatus": "Rejected", "rejectReason": "EC_InsufficientMargin"})
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "rejected" and "EC_InsufficientMargin" in x["events"][-1]["note"]

    def test_sent_without_symbol_rejected(self):
        clear_live()
        oid = "TESTns" + new_id()[:4]
        run(db.ea_orders.insert_one({"id": new_id(), "oid": oid, "source": "main", "ref": new_id(), "app_symbol": "XAUUSD", "symbol": "XAUUSD",
                                     "direction": "long", "type": "market", "entry": 1, "sl": 0.9, "tp": 1.2, "status": "sent", "bybit": True,
                                     "created_at": datetime.utcnow().isoformat() + "+00:00", "events": []}))
        run(bx.tick())
        assert run(order(oid))["status"] == "rejected"

    def test_positive_create_error_rejects_and_frees_symbol(self):
        clear_live()
        F["fail"]["/v5/order/create"] = (110007, "insufficient")
        a = enq("XAUUSD")
        run(bx.tick())
        F["fail"].clear()
        b = enq("XAUUSD")
        run(bx.tick())
        xa, xb = run(order(a["oid"])), run(order(b["oid"]))
        assert xa["status"] == "rejected" and "недостаточно средств" in xa["events"][-1]["note"] and xa["bybit"] is True
        assert xb["status"] == "filled", xb["events"]

    def test_rejected_does_not_block_same_tick(self):
        clear_live()
        F["fail"]["/v5/position/set-leverage"] = (110013, "bad lev")
        bx._lev.clear()
        a = enq("EURUSD")
        b = enq("XAUUSD")
        run(bx.tick())
        F["fail"].clear()
        assert run(order(a["oid"]))["status"] == "rejected" and run(order(b["oid"]))["status"] == "rejected"
        c = enq("EURUSD")
        bx._lev.clear()
        run(bx.tick())
        assert run(order(c["oid"]))["status"] == "filled"

    def test_closed_pnl_filtered_by_size(self):
        clear_live()
        o = enq("GBPUSD")
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "filled"
        F["pos"].clear()
        F["pnl"] += [{"symbol": "GBPUSDUSDT", "orderId": "OTHER", "closedSize": str(x["lots"] + 7), "closedPnl": "999", "avgExitPrice": "1.31", "avgEntryPrice": "1.3"},
                     {"symbol": "GBPUSDUSDT", "orderId": "MINE", "closedSize": str(x["lots"]), "closedPnl": "12.5", "avgExitPrice": "1.31", "avgEntryPrice": "1.3"}]
        run(bx.tick())
        run(bx.tick())
        x = run(order(o["oid"]))
        assert x["status"] == "closed" and x["profit"] == 12.5 and x["close_deals"] == ["MINE"], x.get("close_deals")


class TestIsolation:
    def test_commands_skip_non_bybit_order(self):
        clear_live()
        oid = "TESTmt" + new_id()[:4]
        run(db.ea_orders.insert_one({"id": new_id(), "oid": oid, "source": "main", "ref": new_id(), "app_symbol": "EURUSD", "symbol": "EURUSD",
                                     "direction": "long", "type": "limit", "entry": 1, "sl": 0.9, "tp": 1.2, "status": "placed",
                                     "created_at": datetime.utcnow().isoformat() + "+00:00", "events": []}))
        run(db.ea_commands.insert_one({"id": "TESTcmdMT", "oid": oid, "action": "close", "status": "new", "at": "x"}))
        run(bx.tick())
        assert run(db.ea_commands.find_one({"id": "TESTcmdMT"}))["status"] == "new"
        assert run(order(oid))["status"] == "placed"
        # switch to mt5 blocked? current executor bybit has no live bybit orders -> allowed
        assert run(at.switch_blocked("mt5")) is None

    def test_cmd_done_star_only_own_executor(self):
        clear_live()
        b = enq("XAUUSD")
        run(bx.tick())
        assert run(order(b["oid"]))["status"] == "filled"
        mt = "TESTm2" + new_id()[:4]
        run(db.ea_orders.insert_one({"id": new_id(), "oid": mt, "source": "main", "ref": new_id(), "app_symbol": "EURUSD", "symbol": "EURUSD",
                                     "direction": "long", "type": "limit", "entry": 1, "sl": 0.9, "tp": 1.2, "be_at": 1.05, "status": "filled",
                                     "created_at": datetime.utcnow().isoformat() + "+00:00", "events": []}))
        run(db.ea_commands.insert_one({"id": "TESTstar", "oid": "*", "action": "closeall", "status": "sent", "at": "x"}))
        run(at._cmd_done("TESTstar", "ok", who="EA"))
        assert run(order(b["oid"]))["status"] == "filled"
        assert run(order(mt))["status"] == "closed"

    def test_poll_no_manage_for_bybit(self):
        clear_live()
        b = enq("XAUUSD", be=2410)
        run(bx.tick())
        assert run(order(b["oid"]))["status"] == "filled"
        run(at.save({"executor": "mt5", "halted": True}))  # halted -> no ORDER lines for the user's queue
        try:
            c = run(at.config())
            txt = run(at.poll(c["token"], open_pos="", open_ord=""))
        finally:
            run(at.save({"executor": "bybit", "halted": False}))
        assert "MANAGE" not in txt and b["oid"] not in txt, txt
        assert run(order(b["oid"]))["status"] == "filled"

    def test_switch_blocked_from_mt5_counts_mt5_only(self):
        clear_live()
        run(at.save({"executor": "mt5"}))
        try:
            assert run(at.switch_blocked("bybit")) is None
            run(db.ea_orders.insert_one({"id": new_id(), "oid": "TESTfor", "source": "main", "ref": new_id(), "status": "filled", "foreign": True,
                                         "symbol": "X", "created_at": "2026-01-01T00:00:00+00:00", "events": []}))
            assert run(at.switch_blocked("bybit")) is None
            run(db.ea_orders.insert_one({"id": new_id(), "oid": "TESTmt3", "source": "main", "ref": new_id(), "status": "sent",
                                         "symbol": "X", "created_at": "2026-01-01T00:00:00+00:00", "events": []}))
            msg = run(at.switch_blocked("bybit"))
            assert msg and "советника MT5" in msg and "— 1" in msg
            assert run(at.switch_blocked("mt5")) is None
        finally:
            run(at.save({"executor": "bybit"}))


class TestDailyStop:
    def test_rollover_resets_day_start(self):
        clear_live()
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"day": "2000-01-01", "day_start": 50000.0, "dd_halt": True}}))
        F["wallet"] = ("9000", "9000")
        run(bx.tick())
        st = run(db.ea_state.find_one({"_id": "bybit"}))
        assert st["day"] == datetime.now(at.MSK).strftime("%Y-%m-%d") and st["day_start"] == 9000.0 and st["dd_halt"] is False

    def test_dd_halt_and_recovery_in_state(self):
        clear_live()
        F["wallet"] = ("9000", "8700")  # -3.33% of 9000 start
        o = enq("XAUUSD")
        run(bx.tick())
        st = run(db.ea_state.find_one({"_id": "bybit"}))
        x = run(order(o["oid"]))
        F["wallet"] = ("10000", "10000")
        assert st["dd_halt"] is True and x["status"] == "rejected" and "дневной стоп" in x["events"][-1]["note"]
        s = run(at.state())
        assert s["bybit"]["state"]["dd_halt"] is True


class TestRealCall:
    """Real bybit_exec.call (no fake) with unreachable proxies must map to BybitError(-1)."""

    @pytest.mark.parametrize("proxy", ["socks5://u:p@127.0.0.1:1", "http://u:p@127.0.0.1:1", "ftp://x@127.0.0.1:1", "socks5://bad host:xx"])
    def test_proxy_errors_mapped(self, proxy):
        cfg = {**bx.DEFAULT, "key": "k", "secret": "s", "proxy": proxy}
        real = bx.call if bx.call is not fake else None
        import importlib  # noqa: F401
        fn = real or _orig_call()
        with pytest.raises(bx.BybitError) as ei:
            run(fn(cfg, "GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED"}))
        assert ei.value.code < 0 and ei.value.text()


def _orig_call():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bx_fresh", "/app/backend/bybit_exec.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    BE = m.BybitError

    async def wrap(*a, **k):
        try:
            return await m.call(*a, **k)
        except BE as e:
            raise bx.BybitError(e.code, e.msg) from e
    return wrap
