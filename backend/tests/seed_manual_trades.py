"""Seed / remove fake live journal trades (manual_test: true) for the manual-close flow. Usage: python seed_manual_trades.py [clean]"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/app/backend")
import tenant  # noqa: E402
from candles import get_candles  # noqa: E402
from core import db, new_id  # noqa: E402


async def main():
    adm = await tenant.admin_user()
    with tenant.as_user(adm):
        await db.trades.delete_many({"manual_test": True})
        await db.ea_orders.delete_many({"manual_test": True})
        if "clean" in sys.argv:
            return print("cleaned")
        h4, _ = await get_candles("EURUSD", "H4", 30)
        p = h4[-1]["c"]
        t0 = (datetime.now(timezone.utc) - timedelta(hours=8)).isoformat()
        for st, entry, oid in (("open", round(p - 0.002, 5), "mt0pen0001"), ("pending", round(p - 0.004, 5), None), ("open", round(p + 0.001, 5), None)):
            tid = new_id()
            sb = int(datetime.now(timezone.utc).timestamp() * 1000) - len(st) * 1000 - int(entry * 1e5)
            await db.trades.insert_one({"id": tid, "key": f"EURUSD|S1|{sb}", "symbol": "EURUSD", "strategy": "S1", "direction": "long", "phase": "trend_up",
                                        "entry": entry, "sl": round(entry - 0.004, 5), "tp": round(entry + 0.008, 5), "rr": 2.0, "status": st, "source": "live",
                                        "be": False, "result_r": None, "setup_time": t0, "setup_bar": sb, "events": [], "manual_test": True, "charts_status": "none"})
            if oid:
                await db.ea_orders.insert_one({"id": new_id(), "oid": oid, "source": "main", "ref": tid, "app_symbol": "EURUSD", "symbol": "EURUSD", "direction": "long",
                                               "entry": entry, "sl": round(entry - 0.004, 5), "tp": round(entry + 0.008, 5), "status": "filled", "digits": 5,
                                               "created_at": t0, "lots": 0.1, "float_pnl": 15.0, "manual_test": True, "events": []})
            print(st, tid, entry, oid)


asyncio.run(main())
