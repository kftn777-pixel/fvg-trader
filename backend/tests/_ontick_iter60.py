import asyncio, os, sys
sys.path.insert(0, '.')
os.environ.setdefault("APP_URL", "https://x.preview.emergentagent.com")
from dotenv import load_dotenv
load_dotenv('.env')
import forecast, memory, trades
from core import db


async def boom(*a, **k):
    raise RuntimeError("notify must not be called in preview")
trades.notify = boom


async def main():
    print("PREVIEW", forecast.PREVIEW, "msk", forecast._msk())
    print("before", await db.forecast_state.find_one({"_id": "sent"}), await db.memory_state.find_one({"_id": "slot"}))
    f0 = await db.forecasts.find_one({"_id": f"day:{forecast._msk().date()}"}, {"at": 1})
    for _ in range(2):
        await forecast.on_tick()
        r = await memory.on_tick()
        print("memory.on_tick ->", None if r is None else f"{len(r)} auto facts")
    f1 = await db.forecasts.find_one({"_id": f"day:{forecast._msk().date()}"}, {"at": 1})
    print("after", await db.forecast_state.find_one({"_id": "sent"}), await db.memory_state.find_one({"_id": "slot"}))
    print("day doc at before/after", f0, f1)

asyncio.run(main())
