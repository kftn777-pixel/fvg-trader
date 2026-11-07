# Seed/remove one queued ea_order tstcg0001 for the /autotrade «По графику» UI check (usage: seed|clean)
import os
import sys
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
db.ea_orders.delete_many({"oid": {"$regex": "^tstcg"}})
db.ea_commands.delete_many({"oid": {"$regex": "^tstcg"}})
if sys.argv[1] == "seed":
    db.ea_orders.insert_one({"oid": "tstcg0001", "id": "tstcg0001", "source": "main", "ref": "TEST_tstcg0001", "app_symbol": "USDCAD",
                             "symbol": "USDCAD", "kind": "R-A", "direction": "long", "type": "limit", "entry": 1.38, "sl": 1.375, "tp": 1.42,
                             "digits": 5, "status": "queued", "created_at": "2026-11-07T10:00:00+00:00", "events": []})
print(sys.argv[1], db.ea_orders.count_documents({"oid": {"$regex": "^tstcg"}}))
