"""Snapshot/restore helper for Bybit tests: `python bb_snap.py save|restore` - ea_* collections + settings.autotrade/settings.bybit."""
import os
import pickle
import sys
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
F = "/tmp/bb_snap.pkl"
COLS = ("ea_orders", "ea_commands", "ea_state")
if sys.argv[1] == "save":
    if os.path.exists(F) and "--force" not in sys.argv:
        sys.exit("snapshot exists; use --force")
    s = db.settings.find_one({"_id": "main"}) or {}
    pickle.dump({"cols": {c: list(db[c].find({})) for c in COLS}, "autotrade": s.get("autotrade"), "has_bybit": "bybit" in s,
                 "bybit": s.get("bybit")}, open(F, "wb"))
    print("saved", {c: db[c].count_documents({}) for c in COLS}, "bybit" in s, (s.get("autotrade") or {}).get("executor"))
else:
    s = pickle.load(open(F, "rb"))
    for c, docs in s["cols"].items():
        db[c].delete_many({})
        if docs:
            db[c].insert_many(docs)
    db.settings.update_one({"_id": "main"}, {"$set": {"autotrade": s["autotrade"]}})
    if s["has_bybit"]:
        db.settings.update_one({"_id": "main"}, {"$set": {"bybit": s["bybit"]}})
    else:
        db.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
    print("restored", {c: db[c].count_documents({}) for c in COLS}, (s["autotrade"] or {}).get("executor"))
