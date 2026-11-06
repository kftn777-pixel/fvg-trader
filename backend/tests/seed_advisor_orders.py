"""Seed / remove fake open MT5 orders (advisor_test: true) for the admin tenant. Usage: python seed_advisor_orders.py [clean] [ver]"""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/app/backend")
import tenant  # noqa: E402
from candles import get_candles  # noqa: E402
from core import db, new_id, now_iso  # noqa: E402


async def main():
    adm = await tenant.admin_user()
    with tenant.as_user(adm):
        await db.ea_orders.delete_many({"advisor_test": True})
        await db.ea_commands.delete_many({"advisor_test": True})
        if "clean" in sys.argv:
            return print("cleaned")
        for sym, d, kind, dg in (("EURUSD", "long", "S1", 5), ("XAUUSD", "short", "S2", 2)):
            h4, _ = await get_candles(sym, "H4", 50)
            p = h4[-1]["c"]
            a = sum(x["h"] - x["l"] for x in h4[-14:]) / 14
            sgn = 1 if d == "long" else -1
            entry = round(p - sgn * 0.3 * a, dg)
            o = {"id": new_id(), "oid": os.urandom(5).hex(), "source": "main", "ref": new_id(), "app_symbol": sym, "name": sym, "symbol": sym,
                 "direction": d, "type": "market", "entry": entry, "sl": round(entry - sgn * 1.2 * a, dg), "tp": round(entry + sgn * 2.4 * a, dg),
                 "be_at": 0, "digits": dg, "via": "auto", "status": "filled", "kind": kind, "lots": 0.1, "float_pnl": 12.5 if d == "long" else -8.0,
                 "created_at": (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat(), "advisor_test": True,
                 "events": [{"at": now_iso(), "status": "filled", "note": "test"}]}
            await db.ea_orders.insert_one(o)
            print(sym, o["oid"], entry)


asyncio.run(main())
