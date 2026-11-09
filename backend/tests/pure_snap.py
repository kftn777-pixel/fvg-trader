import asyncio, json, sys, os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")

TOP = ["engine", "disabled_pairs", "pruned_blocked", "pairs", "groups", "breakout", "limit_cancel_bars", "risk_limit_pct", "default_risk_pct", "bt_vision", "vision_main"]


async def main(out):
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    s = await db.settings.find_one({"_id": "main"}, {"_id": 0}) or {}
    s.pop("pure", None)
    json.dump(s, open(out, "w"), sort_keys=True, default=str)
    bo = await db.bo_config.find_one({}, {"_id": 0}) if "bo_config" in await db.list_collection_names() else None
    print("keys", len(s), "bo_config", bool(bo))

asyncio.run(main(sys.argv[1]))
