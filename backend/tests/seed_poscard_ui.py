"""Seeds (or removes with --remove) a fake open MT5 position EURUSD long for the admin, to test the position card UI.
Trade id / oid: uitest-poscard-trade / uitestpc01. Telegram is not touched (cards are sent only by the 5-minute loop when a bot is set)."""
import asyncio
import sys
from datetime import datetime, timedelta, timezone

from candles import get_candles
from core import db, new_id, now_iso

TID, OID = "uitest-poscard-trade", "uitestpc01"


async def main():
    await db.ea_orders.delete_many({"oid": OID})
    await db.trades.delete_many({"id": TID})
    await db.ea_commands.delete_many({"oid": OID})
    if "--remove" in sys.argv:
        print("removed")
        return
    h4 = sorted((await get_candles("EURUSD", "H4", 300))[0], key=lambda b: b["t"])
    a = sum(b["h"] - b["l"] for b in h4[-15:]) / 15
    price = h4[-1]["c"]
    entry, sl, tp = round(price - 0.4 * a, 5), round(price - 1.4 * a, 5), round(price + 1.6 * a, 5)
    await db.trades.insert_one({"id": TID, "symbol": "EURUSD", "strategy": "S2", "direction": "long", "entry": entry, "sl": sl, "tp": tp, "source": "live",
                                "status": "open", "setup_bar": h4[-6]["t"] * 1000, "setup_time": now_iso(), "created_at": now_iso(), "rr": 2.0, "events": [],
                                "checklist": {"UI test": True}})
    filled = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    await db.ea_orders.insert_one({"id": new_id(), "oid": OID, "source": "main", "ref": TID, "app_symbol": "EURUSD", "symbol": "EURUSD", "name": "EURUSD",
                                   "direction": "long", "type": "limit", "entry": entry, "sl": sl, "tp": tp, "digits": 5, "status": "filled", "lots": 0.6,
                                   "fill_price": entry, "float_pnl": 24.0, "kind": "S2", "created_at": filled,
                                   "events": [{"at": filled, "status": "filled", "note": "UI test"}],
                                   "pc": {"rev": {"dir": "short", "entry": price, "sl": round(price + a, 5), "tp": round(price - 2 * a, 5), "rr": 2.0,
                                                  "bar": int(datetime.now(timezone.utc).timestamp()) - 3600, "k": 2.4, "at": now_iso()}}})
    print("seeded", TID, OID, entry, sl, tp)


asyncio.run(main())
