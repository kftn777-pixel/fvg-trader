"""Manual EA-bridge simulation (v2 protocol). Snapshots ea_* collections and autotrade config, restores them afterwards."""
import asyncio
import os
import httpx
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
B = "http://localhost:8001/api"


async def main():
    snap = {c: await db[c].find({}).to_list(None) for c in ("ea_orders", "ea_commands", "ea_state")}
    cfg = (await db.settings.find_one({"_id": "main"})).get("autotrade")
    try:
        async with httpx.AsyncClient(timeout=60) as h:
            st = (await h.get(f"{B}/autotrade/state")).json()
            tok = st["config"]["token"]
            await h.put(f"{B}/autotrade/config", json={"enabled": False, "halted": False})
            r = await h.post(f"{B}/autotrade/test", json={"symbol": "ZZZFAKE"})
            print("unknown symbol:", r.status_code, r.json())
            r = await h.post(f"{B}/autotrade/test", json={"symbol": "EURUSD"})
            print("test while disabled:", r.status_code)
            oid = r.json()["oid"]
            q = dict(token=tok, account="555", balance=10000, equity=10010, ver=2, mode="demo", algo=1, cur="USD", server="Bybit-Demo", open_oids="")
            r = await h.get(f"{B}/ea/poll", params=q)
            print("poll1:", r.text.strip().splitlines())
            await h.post(f"{B}/ea/report", content=f"token={tok}&oid={oid}&status=placed&ticket=777&price=1.05&lots=0.1&note=placed")
            r = await h.get(f"{B}/ea/poll", params={**q, "open_oids": oid + ","})
            await h.post(f"{B}/autotrade/cancel/{oid}")
            r = await h.get(f"{B}/ea/poll", params={**q, "open_oids": oid + ","})
            cmd = [x for x in r.text.splitlines() if x.startswith("CMD")]
            print("cmd:", cmd)
            await h.post(f"{B}/ea/report", content=f"token={tok}&oid={cmd[0].split('|')[1]}&status=cmd_done&note=close")
            st = (await h.get(f"{B}/autotrade/state")).json()
            print("checklist:", [(s["key"], s["ok"]) for s in st["checklist"]], "ready", st["ready"], "kind", st["ea"].get("mode"), "outdated", st["ea"]["outdated"])
            # main-like order: enable, enqueue via test then fill + close with profit
            await h.put(f"{B}/autotrade/config", json={"enabled": True})
            o2 = (await h.post(f"{B}/autotrade/test", json={"symbol": "XAUUSD"})).json()
            await h.get(f"{B}/ea/poll", params=q)
            await h.post(f"{B}/ea/report", content=f"token={tok}&oid={o2['oid']}&status=rejected&note=retcode_10019%20No%20money")
            o3 = (await h.post(f"{B}/autotrade/test", json={"symbol": "EURUSD"})).json()
            await h.get(f"{B}/ea/poll", params=q)
            await h.post(f"{B}/ea/report", content=f"token={tok}&oid={o3['oid']}&status=filled&ticket=999&price={o3['entry']}&lots=0.2&note=filled")
            ex = o3["entry"] + (o3["entry"] - o3["sl"]) * 2
            body = f"token={tok}&oid={o3['oid']}&status=closed&ticket=999&price={ex}&lots=0.2&note=closed&profit=123.45&open={o3['entry']}&reason=tp&deal=5001"
            await h.post(f"{B}/ea/report", content=body)
            await h.post(f"{B}/ea/report", content=body)
            st = (await h.get(f"{B}/autotrade/state")).json()
            byoid = {o["oid"]: o for o in st["orders"]}
            print("rejected:", byoid[o2["oid"]]["status"], byoid[o2["oid"]]["events"][-1]["note"])
            x = byoid[o3["oid"]]
            print("closed:", x["status"], x.get("profit"), x.get("r"), x.get("close_reason"), len(x["events"]), "digits", x.get("digits"), x["entry"])
            print("errors:", st["errors"])
            # skipped reasons for summary
            await h.put(f"{B}/autotrade/config", json={"enabled": False})
            print("daily:\n" + str((await h.get(f"{B}/autotrade/daily")).json()["text"]))
            r = await h.post(f"{B}/autotrade/halt", json={"on": True})
            r = await h.get(f"{B}/ea/poll", params=q)
            print("halt poll:", r.text.strip().splitlines())
    finally:
        for c, docs in snap.items():
            await db[c].delete_many({})
            if docs:
                await db[c].insert_many(docs)
        await db.settings.update_one({"_id": "main"}, {"$set": {"autotrade": cfg}})
        print("restored")


asyncio.run(main())
