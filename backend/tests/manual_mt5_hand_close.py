"""Hand close in MT5 → journal trade closes as manual (and catch-up sync for older ones). Cleans up after itself."""
import asyncio

import autotrade as at
from core import db, now_iso


async def main():
    ids = ["mclose-t1", "mclose-t2"]
    await db.trades.delete_many({"id": {"$in": ids}})
    await db.ea_orders.delete_many({"ref": {"$in": ids}})
    try:
        for i in ids:
            await db.trades.insert_one({"id": i, "source": "live", "status": "open", "symbol": "OANDA:EURUSD", "strategy": "S1", "direction": "long",
                                        "entry": 1.1, "sl": 1.09, "tp": 1.12, "setup_time": now_iso(), "events": [], "key": f"mclose|{i}"})
        await db.ea_orders.insert_one({"id": "x1", "oid": "mclose-o1", "source": "main", "ref": ids[0], "app_symbol": "OANDA:EURUSD", "symbol": "EURUSD",
                                       "direction": "long", "entry": 1.1, "sl": 1.09, "tp": 1.12, "status": "filled", "fill_price": 1.1, "events": []})
        await at._closed("mclose-o1", "123", 1.105, 50.0, 1.1, "manual", "d1")
        t = await db.trades.find_one({"id": ids[0]}, {"_id": 0, "status": 1, "outcome": 1, "result_r": 1, "manual": 1})
        print("live report:", t)
        assert t["status"] == "closed" and t["outcome"] == "manual" and t["result_r"] == 0.5
        await db.ea_orders.insert_one({"id": "x2", "oid": "mclose-o2", "source": "main", "ref": ids[1], "app_symbol": "OANDA:EURUSD", "symbol": "EURUSD",
                                       "direction": "long", "status": "closed", "close_reason": "manual", "r": -0.4, "exit_price": 1.096, "events": []})
        print("catch-up synced:", await at.sync_broker_closes())
        t2 = await db.trades.find_one({"id": ids[1]}, {"_id": 0, "status": 1, "outcome": 1, "result_r": 1})
        print("catch-up:", t2)
        assert t2["status"] == "closed" and t2["result_r"] == -0.4
        print("second run synced:", await at.sync_broker_closes())
        await db.ea_orders.update_one({"oid": "mclose-o1"}, {"$unset": {"journal_synced": 1}})
        await db.trades.update_one({"id": ids[0]}, {"$set": {"status": "open"}})
        await at._closed("mclose-o1", "123", 1.11, 80.0, 1.1, "tp", "d2")
        print("tp at broker keeps journal:", (await db.trades.find_one({"id": ids[0]}, {"_id": 0, "status": 1}))["status"])
        print("OK")
    finally:
        await db.trades.delete_many({"id": {"$in": ids}})
        await db.ea_orders.delete_many({"ref": {"$in": ids}})

asyncio.run(main())
