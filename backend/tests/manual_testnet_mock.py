"""Offline walk of the testnet executor with a fake Bybit: signal → order → fill → BE → close → PnL/R. Restores settings and removes its orders."""
import asyncio

import bybit_exec as bx
import testnet
from core import db, get_settings, save_settings

calls = []
STATE = {"order": "New", "pos": None}


async def fake_call(c, method, path, params=None, body=None, signed=True):
    calls.append((method, path, body or params))
    if path == "/v5/market/instruments-info":
        if params.get("symbolType"):
            return {"list": []}
        return {"list": [{"symbol": "BTCUSDT", "quoteCoin": "USDT", "priceFilter": {"tickSize": "0.1"},
                          "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001"}, "leverageFilter": {"maxLeverage": "100"}}]}
    if path == "/v5/position/list":
        return {"list": [STATE["pos"]] if STATE["pos"] else []}
    if path in ("/v5/order/realtime", "/v5/order/history"):
        return {"list": [{"orderStatus": STATE["order"], "avgPrice": "60010"}]}
    if path == "/v5/position/closed-pnl":
        return {"list": [{"createdTime": "9999999999999", "closedPnl": "-0.5", "avgExitPrice": "60010"}]}
    return {}


async def fake_wallet(c):
    return {"equity": 10000.0}


async def main():
    bx.call, bx._wallet = fake_call, fake_wallet
    testnet._spec.clear()
    before = (await get_settings()).get("testnet")
    await save_settings({"testnet": {**(before or {}), "mode": "main"}})
    try:
        c = await testnet.config()
        assert c["key"] and c["secret"], "no testnet keys"
        tr = {"id": "mocktn1", "symbol": "BTCUSDT", "strategy": "S1", "direction": "long", "status": "active", "entry": 60000.0, "sl": 59000.0, "tp": 63000.0}
        await db.tn_orders.delete_many({"ref": "mocktn1"})
        await testnet.on_main(tr)
        o = await db.tn_orders.find_one({"ref": "mocktn1"}, {"_id": 0})
        print("queued", o["status"], "be_at", o["be_at"])
        await testnet.tick()
        o = await db.tn_orders.find_one({"ref": "mocktn1"}, {"_id": 0})
        create = next(b for m, p, b in calls if p == "/v5/order/create")
        print("placed", o["status"], o["qty"], o["risk_usd"], create["side"], create["orderType"], create["stopLoss"], create["takeProfit"])
        STATE["order"] = "Filled"
        await testnet.tick()
        o = await db.tn_orders.find_one({"ref": "mocktn1"}, {"_id": 0})
        print("filled", o["status"], o.get("fill"))
        STATE["pos"] = {"symbol": "BTCUSDT", "size": "0.1", "side": "Buy", "markPrice": "61200"}
        await testnet.tick()
        o = await db.tn_orders.find_one({"ref": "mocktn1"}, {"_id": 0})
        print("be", o.get("be_done"), [b for m, p, b in calls if p == "/v5/position/trading-stop"][-1:])
        await testnet.exit_ref("main", "mocktn1", "закрыто приложением")
        await testnet.tick()
        print("close order", [b for m, p, b in calls if p == "/v5/order/create"][-1])
        STATE["pos"] = None
        await testnet.tick()
        o = await db.tn_orders.find_one({"ref": "mocktn1"}, {"_id": 0})
        print("closed", o["status"], o.get("pnl"), o.get("r"), o["events"][-1]["note"])
        print("summary", (await testnet.summary())["by"].get("main"))
    finally:
        await db.tn_orders.delete_many({"ref": "mocktn1"})
        await save_settings({"testnet": before or {}})
        await db.ea_state.delete_one({"_id": "testnet"})

asyncio.run(main())
