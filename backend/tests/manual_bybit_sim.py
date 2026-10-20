"""In-process test of bybit_exec against a fake Bybit V5 (real Bybit is geo-blocked from this server).
Run: python tests/manual_bybit_sim.py  — snapshots and restores ea_* collections and settings.autotrade / settings.bybit."""
import asyncio
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
import autotrade as at  # noqa: E402
import bybit_exec as bx  # noqa: E402
from core import db, new_id  # noqa: E402

SPEC = {"stock": [("AAPLUSDT", "0.01", "0.01")], "ETF": [("SPYUSDT", "0.01", "0.01")], "commodity": [("XAUUSDT", "0.1", "0.001")],
        "forex": [("EURUSDUSDT", "0.00001", "1")]}
LAST = {"SPYUSDT": 600.0, "XAUUSDT": 2400.0, "EURUSDUSDT": 1.1, "AAPLUSDT": 230.0}
F = {"orders": {}, "pos": {}, "pnl": [], "calls": []}


async def fake(cfg, method, path, params=None, body=None, signed=True):
    F["calls"].append((path, body))
    p = params or {}
    if path == "/v5/market/instruments-info":
        return {"list": [{"symbol": s, "priceFilter": {"tickSize": t}, "lotSizeFilter": {"qtyStep": q, "minOrderQty": q}, "leverageFilter": {"maxLeverage": "20"}}
                         for s, t, q in SPEC[p["symbolType"]]], "nextPageCursor": ""}
    if path == "/v5/market/tickers":
        return {"list": [{"lastPrice": str(LAST[p["symbol"]])}]}
    if path == "/v5/account/wallet-balance":
        return {"list": [{"totalWalletBalance": "10000", "totalEquity": "10000", "totalAvailableBalance": "9000"}]}
    if path == "/v5/position/set-leverage":
        return {}
    if path == "/v5/order/create":
        if body.get("reduceOnly"):
            F["pos"].pop(body["symbol"], None)
            return {"orderId": "close"}
        oid = "BY" + new_id()[:6]
        if body["orderType"] == "Limit":
            F["orders"][body["orderLinkId"]] = body
        else:
            F["pos"][body["symbol"]] = {"symbol": body["symbol"], "size": body["qty"], "side": body["side"], "avgPrice": str(LAST[body["symbol"]]),
                                        "markPrice": str(LAST[body["symbol"]])}
        return {"orderId": oid, "orderLinkId": body["orderLinkId"]}
    if path == "/v5/order/realtime":
        return {"list": [{"orderLinkId": k} for k in F["orders"]]}
    if path == "/v5/position/list":
        return {"list": list(F["pos"].values())}
    if path == "/v5/order/cancel":
        F["orders"].pop(body["orderLinkId"], None)
        return {}
    if path == "/v5/position/closed-pnl":
        return {"list": [x for x in F["pnl"] if x["symbol"] == p["symbol"]]}
    if path == "/v5/position/trading-stop":
        return {}
    raise AssertionError(path)


async def order(oid):
    return await db.ea_orders.find_one({"oid": oid}, {"_id": 0})


async def main():
    snap = {c: await db[c].find({}).to_list(None) for c in ("ea_orders", "ea_commands", "ea_state")}
    s0 = await db.settings.find_one({"_id": "main"})
    bx.call = fake
    try:
        for c in ("ea_orders", "ea_commands", "ea_state"):
            await db[c].delete_many({})
        await at.save({"executor": "bybit", "enabled": False, "halted": False, "risk_pct": 0.5, "max_open": 5})
        await bx.save({"key": "k", "secret": "s", "proxy": "http://u:p@1.2.3.4:8888", "leverage": 5})
        t = await at._enqueue("test", new_id(), "EURUSD", "ТЕСТ", "long", "limit", 1.10, 1.09, 1.12, 0, "test")
        await bx.tick()
        o = await order(t["oid"])
        print("1 test limit:", o["status"], o.get("bybit_symbol"), o.get("lots"), o.get("b_entry"), o.get("ratio"), F["orders"][t["oid"]]["price"])
        await at.app_exit("test", t["ref"], "close", "снято вручную")
        await bx.tick()
        o = await order(t["oid"])
        st = await at.state()
        print("2 cancelled:", o["status"], o.get("cmd_done"), [(x["key"], x["ok"]) for x in st["checklist"]], "ready", st["ready"])
        await at.save({"enabled": True})
        m = await at._enqueue("main", new_id(), "US500", "US500", "long", "market", 6000, 5940, 6120, 6060, "auto")
        g = await at._enqueue("main", new_id(), "GER40", "GER40", "long", "market", 20000, 19900, 20200, 0, "auto")
        await bx.tick()
        o, og = await order(m["oid"]), await order(g["oid"])
        print("3 market:", o["status"], o["bybit_symbol"], o["lots"], "b_sl", o["b_sl"], "b_be", round(o["b_be"], 2), "| GER40:", og["status"], og["events"][-1]["note"])
        dup = await at._enqueue("main", new_id(), "US500", "US500", "long", "market", 6000, 5940, 6120, 0, "auto")
        await bx.tick()
        print("4 same symbol:", (await order(dup["oid"]))["events"][-1]["note"])
        F["pos"]["SPYUSDT"]["markPrice"] = str(o["b_be"] + 1)
        await bx.tick()
        o = await order(m["oid"])
        print("5 BE:", o.get("be_done"), o.get("fill_price"), any(c[0] == "/v5/position/trading-stop" for c in F["calls"]))
        F["pos"].pop("SPYUSDT")
        F["pnl"].append({"symbol": "SPYUSDT", "orderId": "P1", "closedPnl": "50.5", "avgExitPrice": str(o["b_tp"]), "avgEntryPrice": "600"})
        await bx.tick()
        o = await order(m["oid"])
        print("6 closed:", o["status"], o.get("profit"), o.get("r"))
        x = await at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "short", "market", 2400, 2420, 2360, 0, "auto")
        await bx.tick()
        await at.halt(True)
        await bx.tick()
        print("7 halt:", (await order(x["oid"]))["status"], (await order(x["oid"]))["events"][-1]["note"], "pos left", list(F["pos"]))
        print("8 daily:\n" + (await at.daily_text() or "None"))
        print("9 MT5 poll in bybit mode:", (await at.poll((await at.config())["token"])).strip())
    finally:
        for c, docs in snap.items():
            await db[c].delete_many({})
            if docs:
                await db[c].insert_many(docs)
        await db.settings.update_one({"_id": "main"}, {"$set": {"autotrade": s0.get("autotrade")}})
        if "bybit" in s0:
            await db.settings.update_one({"_id": "main"}, {"$set": {"bybit": s0["bybit"]}})
        else:
            await db.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
        print("restored")


asyncio.run(main())
