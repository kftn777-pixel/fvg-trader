"""Helper for UI tests: `python ui_snap.py save|restore|sim <step>` - snapshot/restore ea_* + settings doc; simulate EA via HTTP."""
import os
import pickle
import sys
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
F = "/tmp/ui_snap.pkl"
COLS = ("ea_orders", "ea_commands", "ea_state")
cmd = sys.argv[1]
if cmd == "save":
    pickle.dump({"cols": {c: list(db[c].find({})) for c in COLS}, "settings": db.settings.find_one({"_id": "main"}),
                 "logs": [d["_id"] for d in db.sync_log.find({}, {"_id": 1})]}, open(F, "wb"))
    db.ea_orders.delete_many({})
    db.ea_state.delete_many({})
    print("saved")
elif cmd == "restore":
    s = pickle.load(open(F, "rb"))
    for c, docs in s["cols"].items():
        db[c].delete_many({})
        if docs:
            db[c].insert_many(docs)
    db.settings.replace_one({"_id": "main"}, {**s["settings"], "sync_key": ""})
    db.sync_log.delete_many({"_id": {"$nin": s["logs"]}})
    db.sync_blobs.delete_many({})
    print("restored", {c: db[c].count_documents({}) for c in COLS})
else:  # sim: poll as EA v2; args: mode ver algo
    tok = requests.get(f"{API}/autotrade/state").json()["config"]["token"]
    mode, ver, algo = (sys.argv[2:5] + ["demo", "2", "1"][len(sys.argv[2:5]):])
    live = ""
    if cmd == "sim_place":  # mark sent test orders as placed, then report closed for one with profit
        st = requests.get(f"{API}/autotrade/state").json()
        for o in st["orders"]:
            if o["status"] == "sent":
                requests.post(f"{API}/ea/report", data={"token": tok, "oid": o["oid"], "status": "placed", "ticket": "77", "price": o["entry"], "lots": "0.1"})
                live += o["oid"] + ","
    if cmd == "sim_reject":
        st = requests.get(f"{API}/autotrade/state").json()
        for o in st["orders"]:
            if o["status"] == "sent":
                requests.post(f"{API}/ea/report", data={"token": tok, "oid": o["oid"], "status": "rejected", "note": "retcode_10019 No money"})
    if cmd == "sim_close":  # filled + closed with profit
        st = requests.get(f"{API}/autotrade/state").json()
        for o in st["orders"]:
            if o["status"] == "sent":
                requests.post(f"{API}/ea/report", data={"token": tok, "oid": o["oid"], "status": "filled", "ticket": "88", "price": o["entry"]})
                ex = o["entry"] + (o["entry"] - o["sl"]) * 2
                requests.post(f"{API}/ea/report", data={"token": tok, "oid": o["oid"], "status": "closed", "ticket": "88", "price": ex, "profit": "55.5",
                                                        "open": o["entry"], "reason": "tp", "deal": "9001"})
    if cmd == "sim_cmd":  # ack all sent commands
        r = requests.get(f"{API}/ea/poll", params={"token": tok, "account": "555", "balance": 10000, "equity": 10010, "ver": ver, "mode": mode,
                                                   "algo": algo, "cur": "USD", "server": "Bybit-Demo", "open_ord": sys.argv[5] if len(sys.argv) > 5 else "", "open_pos": ""})
        for l in r.text.splitlines():
            if l.startswith("CMD|"):
                requests.post(f"{API}/ea/report", data={"token": tok, "oid": l.split("|")[1], "status": "cmd_done", "note": "close"})
        print(r.text)
        sys.exit()
    r = requests.get(f"{API}/ea/poll", params={"token": tok, "account": "555", "balance": 10000, "equity": 10010, "ver": ver, "mode": mode,
                                               "algo": algo, "cur": "USD", "server": "Bybit-Demo", "open_ord": live, "open_pos": ""})
    print(r.text)
