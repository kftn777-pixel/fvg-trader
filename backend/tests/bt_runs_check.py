import asyncio, json, os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    runs = await db.backtest_runs.find({}, {"_id": 0}).sort("started", -1).to_list(4)
    for r in runs:
        print({k: (v if not isinstance(v, (dict, list)) else f"<{type(v).__name__} {len(v)}>") for k, v in r.items()})
    if len(runs) >= 3:
        a, b = runs[2].get("snap") or {}, runs[0].get("snap") or {}
        for k in sorted(set(a) | set(b)):
            if a.get(k) != b.get(k):
                print("SNAPDIFF", k, json.dumps(a.get(k), default=str)[:300], "->", json.dumps(b.get(k), default=str)[:300])

asyncio.run(main())
