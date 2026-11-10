"""Price sanity checks: history audit (report only), setup guard, broker symbol of another instrument (stock path / price scale)."""
import asyncio
import sys
import time

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")

import datacheck  # noqa: E402
import mt5feed  # noqa: E402
import mt5map  # noqa: E402
from core import db  # noqa: E402


async def main():
    bad = await datacheck.audit(fix=False)
    print("history audit (report only):", len(bad), [(b["symbol"], b["strategy"], b["status"], b["entry"], b["dev"]) for b in bad][:10])
    tv = await datacheck.tv_bars("NGAS", 300)
    t, px = tv[-5]["t"], tv[-5]["c"]
    print("NGAS entry at market", px, await datacheck.entry_ok("NGAS", t, px))
    print("NGAS entry 6.88", await datacheck.entry_ok("NGAS", t, 6.88))

    names = ["NG", "NATGAS.x"]
    await db.mt5_symbols.insert_many([{"_id": "NG", "path": "Stocks\\US\\NG", "trade_mode": 4}, {"_id": "NATGAS.x", "path": "Energies\\NATGAS", "trade_mode": 4}])
    try:
        mt5map.invalidate()
        print("resolve NGAS with stock NG + energy NATGAS.x ->", await mt5map.resolve("NGAS"))
        await db.mt5_symbols.delete_one({"_id": "NATGAS.x"})
        mt5map.invalidate()
        print("resolve NGAS with only stock NG ->", await mt5map.resolve("NGAS"))
        await db.mt5_symbols.update_one({"_id": "NG"}, {"$set": {"path": "Energies\\NG"}})
        mt5map.invalidate()
        print("resolve NGAS with energy NG ->", await mt5map.resolve("NGAS"))
        fake = [{**b, "c": b["c"] * 2.27} for b in tv]
        print("scale_ok x2.27 ->", await mt5feed.scale_ok("NGAS", "NG", fake), await db.mt5_scale.find_one({"_id": "NG"}))
        print("resolve after mismatch ->", await mt5map.resolve("NGAS"))
        await db.mt5_scale.delete_many({"_id": "NG"})
        print("scale_ok x1.01 ->", await mt5feed.scale_ok("NGAS", "NG", [{**b, "c": b["c"] * 1.01} for b in tv]))
    finally:
        await db.mt5_symbols.delete_many({"_id": {"$in": names}})
        await db.mt5_scale.delete_many({"_id": {"$in": names}})
        mt5map.invalidate()
    print("ok", round(time.time()))


asyncio.run(main())
