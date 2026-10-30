import asyncio, sys
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from core import db, now_iso, get_settings, save_settings
import live_guard, autotrade as at

T = "_lg3"


async def order(oid, status, sym="EURUSD", kind="R-A", src="main", **kw):
    await db.ea_orders.insert_one({"id": oid, "oid": oid, "source": src, "ref": f"ref-{oid}", "app_symbol": sym, "name": sym, "kind": kind, "symbol": sym,
                                   "direction": "long", "type": "market", "entry": 1.1, "sl": 1.09, "tp": 1.2, "status": status, "created_at": now_iso(),
                                   "events": [], T: True, **kw})


async def poll(c, used, equity=10000.0, pm=None, open_pos=""):
    info = {"ver": 5, "margin_used": used, "mc_level": 100.0, "so_mode": 0, "leverage": 100, "pm": pm or {}}
    return await at.poll(c["token"], "1", equity, equity, "", 0, info, open_pos, "")


async def main():
    old = (await get_settings()).get("bt_margin")
    c = await at.config()
    ea0 = await db.ea_state.find_one({"_id": "ea"})
    bb0 = await db.ea_state.find_one({"_id": "bybit"})
    held = [o["oid"] async for o in db.ea_orders.find({"status": "queued", T: {"$ne": True}}, {"oid": 1})]
    await db.ea_orders.update_many({"oid": {"$in": held}}, {"$set": {"status": "queued_hold"}})
    en0 = c["enabled"]
    t0 = now_iso()
    try:
        await at.save({"enabled": True, "executor": "mt5"})
        c = await at.config()
        await save_settings({"bt_margin": {**(old or {}), "on": True, "guard": True, "guard_pct": 30.0, "guard_mode": "close"}})
        await order("p1", "filled")
        r = await poll(c, 2000, pm={"p1": 2000.0}, open_pos="p1")
        print("1 no queued:", [l for l in r.splitlines() if l.startswith(("ORDER", "CHECK"))])
        await order("q1", "queued")
        r = await poll(c, 2000, pm={"p1": 2000.0}, open_pos="p1")
        print("2 CHECK sent:", [l for l in r.splitlines() if l.startswith(("ORDER", "CHECK"))])
        await at.report(c["token"], "q1", "margin", price=1.1, lots=0.5, note="500.00")
        print("  margin_exact:", (await db.ea_orders.find_one({"oid": "q1"}, {"margin_exact": 1, "lots_plan": 1, "_id": 0})))
        r = await poll(c, 2000, pm={"p1": 2000.0}, open_pos="p1")
        print("3 ORDER sent:", [l for l in r.splitlines() if l.startswith(("ORDER", "CHECK"))], (await db.ea_orders.find_one({"oid": "q1"}))["status"])
        await at.report(c["token"], "q1", "filled", ticket="1", price=1.1, lots=0.5, note="filled")
        await order("q2", "queued", sym="GBPUSD")
        await poll(c, 2000, pm={"p1": 2000.0}, open_pos="p1,q1")
        await at.report(c["token"], "q2", "margin", price=1.3, lots=5, note="6000.00")
        r = await poll(c, 2500, pm={"p1": 2000.0, "q1": 500.0}, open_pos="p1,q1")
        q2 = await db.ea_orders.find_one({"oid": "q2"})
        print("4 big order skipped:", q2["status"], q2.get("reason"), q2["events"][-1]["note"])
        st = await db.ea_state.find_one({"_id": "ea"}, {"guard_warn": 1})
        print("5 warn state at dist 75%:", st.get("guard_warn"))
        await poll(c, 6500, pm={"p1": 6000.0, "q1": 500.0}, open_pos="p1,q1")
        print("6 warn at dist 35%:", (await db.ea_state.find_one({"_id": "ea"}))["guard_warn"], "cmds:", await db.ea_commands.count_documents({"oid": {"$in": ["p1", "q1"]}}))
        await poll(c, 7500, pm={"p1": 7000.0, "q1": 500.0}, open_pos="p1,q1")
        cm = await db.ea_commands.find({"oid": {"$in": ["p1", "q1"]}}, {"_id": 0, "oid": 1, "action": 1}).to_list(5)
        print("7 dist 25% -> close worst:", cm)
        await db.ea_commands.delete_many({"oid": {"$in": ["p1", "q1"]}})
        await poll(c, 2000, pm={"p1": 2000.0}, open_pos="p1,q1")
        print("8 recovered -> warn reset:", (await db.ea_state.find_one({"_id": "ea"}))["guard_warn"])
        # Bybit
        await at.save({"executor": "bybit"})
        await db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": now_iso(), "equity": 10000.0, "balance": 10000.0, "im": 2000.0, "pm": {"b1": 2000.0}, "currency": "USDT"}}, upsert=True)
        await order("b1", "filled", sym="BTCUSD", bybit=True)
        await order("b2", "queued", sym="ETHUSD")
        o = await db.ea_orders.find_one({"oid": "b2"}, {"_id": 0})
        print("9 bybit small need:", await live_guard.check_order("bybit", o, 1000.0))
        await db.ea_orders.update_one({"oid": "b2"}, {"$unset": {"guard_ok": 1}})
        o = await db.ea_orders.find_one({"oid": "b2"}, {"_id": 0})
        print("10 bybit big need:", await live_guard.check_order("bybit", o, 6000.0), (await db.ea_orders.find_one({"oid": "b2"}))["status"])
        await db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": now_iso(), "im": 7500.0, "pm": {"b1": 7500.0}}})
        print("11 bybit sweep:", [(x["oid"], x["status"]) for x in await live_guard.sweep("bybit") or []],
              await db.ea_commands.find({"oid": "b1"}, {"_id": 0, "action": 1}).to_list(2))
        s = await live_guard.status()
        print("12 status:", s["executor"], s["warn_at"], s["live"])
    finally:
        await db.ea_orders.delete_many({T: True})
        await db.ea_commands.delete_many({"oid": {"$in": ["p1", "q1", "q2", "b1", "b2"]}})
        await db.guard_log.delete_many({"at": {"$gte": t0}})
        await db.ea_orders.update_many({"oid": {"$in": held}}, {"$set": {"status": "queued"}})
        await at.save({"enabled": en0, "executor": "mt5"})
        await save_settings({"bt_margin": old})
        for k, d in (("ea", ea0), ("bybit", bb0)):
            await db.ea_state.delete_one({"_id": k})
            if d:
                await db.ea_state.insert_one(d)

asyncio.run(main())
