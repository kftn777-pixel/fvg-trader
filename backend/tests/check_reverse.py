"""Reversal flow check for the test user: filled long EURUSD (bo) + opposite main signal -> close command, new order held until closed."""
import asyncio
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")


async def main():
    import tenant
    import autotrade as at
    from core import db, now_iso
    u = next(x for x in await tenant.users(active_only=False) if x["email"] == "trader.test1@example.com")
    with tenant.as_user(u):
        await at.save({"enabled": True, "pair_mode": "reverse", "one_per_pair": True, "sources": {"main": True, "bo": True}, "skip_alerts": True})
        await db.ea_orders.delete_many({"ref": {"$in": ["revtest-old", "revtest-new", "revtest-same"]}})
        await db.ea_orders.insert_one({"id": "revtest-old", "oid": "rev0001", "source": "bo", "ref": "revtest-old", "app_symbol": "EURUSD", "symbol": "EURUSD.m",
                                       "direction": "long", "type": "market", "status": "filled", "created_at": now_iso(), "events": []})
        same = await at._enqueue("main", "revtest-same", "EURUSD", "EURUSD", "long", "market", 1.1, 1.09, 1.12, 0, "auto")
        print("same direction ->", same, await db.ea_orders.find_one({"ref": "revtest-same"}, {"_id": 0, "status": 1, "reason": 1, "events": 1}))
        o = await at._enqueue("main", "revtest-new", "EURUSD", "EURUSD", "short", "market", 1.1, 1.11, 1.08, 0, "auto")
        print("opposite ->", o and (o["status"], o["after"], o["symbol"]))
        print("cmd", await db.ea_commands.find_one({"oid": "rev0001"}, {"_id": 0, "action": 1, "status": 1, "note": 1}))
        print("waiting before close:", await at.waiting(o))
        txt = await at.poll((await at.config())["token"], "5551", 1000, 1000, "", 0, {"ver": 4}, "rev0001", "")
        print("poll1:", txt.replace("\n", " ¶ "))
        cid = (await db.ea_commands.find_one({"oid": "rev0001"}))["id"]
        await at._cmd_done(cid, "close")
        print("old after cmd_done:", (await db.ea_orders.find_one({"oid": "rev0001"}))["status"])
        txt = await at.poll((await at.config())["token"], "5551", 1000, 1000, "", 0, {"ver": 4}, "", "")
        print("poll2:", txt.replace("\n", " ¶ "))
        await db.ea_orders.delete_many({"ref": {"$in": ["revtest-old", "revtest-new", "revtest-same"]}})
        await db.ea_commands.delete_many({"oid": "rev0001"})
        await at.save({"enabled": False, "pair_mode": "block"})


asyncio.run(main())
