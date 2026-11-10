"""E2E (preview DB, Telegram mocked): orphan queued orders, H1 sharp-move levels, card buttons via the Telegram callback path → EA commands."""
import asyncio
import subprocess
import sys

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")

import autotrade as at  # noqa: E402
import poscard  # noqa: E402
import telegram_client as tg  # noqa: E402
from core import db  # noqa: E402
from trades import handle_tg_update  # noqa: E402

OID, TID = "uitestpc01", "uitest-poscard-trade"
calls = []


async def rec(name, *a, **k):
    calls.append((name, a))
    return 777


tg.answer_callback = lambda *a, **k: rec("answer", *a)
tg.edit_markup = lambda *a, **k: rec("markup", *a)
tg.edit_text = lambda *a, **k: rec("edit", *a)
tg.send_text = lambda *a, **k: rec("send", *a)


async def press(action, mid=1):
    calls.clear()
    await handle_tg_update({"callback_query": {"id": "cb1", "data": f"p:{action}:{OID}", "message": {"message_id": mid, "chat": {"id": 1}}}})
    ans = next((a[1] for n, a in calls if n == "answer"), None)
    cmds = await db.ea_commands.find({"oid": {"$in": [OID, "*"]}}, {"_id": 0, "action": 1, "status": 1}).to_list(20)
    print(f"[{action}] answer={ans!r} markup={[a[2] for n, a in calls if n == 'markup']} cmds={cmds}")
    await db.ea_commands.update_many({"oid": OID, "status": "new"}, {"$set": {"status": "done"}})
    return ans


async def main():
    n0 = await db.ea_orders.count_documents({"status": "queued"})
    await at.drop_orphans()
    print("queued before/after orphan sweep:", n0, await db.ea_orders.count_documents({"status": "queued"}))

    print("EURUSD sharp/warn levels (H1 ATR units, hours):", await poscard.move_thr("EURUSD"))

    subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, \"/app/backend\"); sys.argv = [\"x\"] + sys.argv[1:]; exec(open(\"/app/backend/tests/seed_poscard_ui.py\").read())"], check=True, cwd="/app/backend")
    had_ea = await db.ea_state.find_one({"_id": "ea"})
    await db.ea_state.update_one({"_id": "ea"}, {"$set": {"ver": 10}}, upsert=True)
    try:
        c = await poscard.build(await db.ea_orders.find_one({"oid": OID}, {"_id": 0}))
        print("card: r_now", c["r_now"], "exit_r", c["exit_r"], "early", c["early_px"], "cancel", c["cancel_px"], "lock", c["lock_px"])
        await press("early_on")
        o = await db.ea_orders.find_one({"oid": OID}, {"_id": 0, "grid_levels": 1, "tp": 1, "grid_cum": 1})
        print("  grid levels", o.get("grid_levels"), "tp", o.get("tp"), "cum", o.get("grid_cum"))
        await press("early_off")
        await press("cancel_on")
        await press("cancel_off")
        await press("lock")
        await press("rev_ask", mid=99)
        await press("rev_no", mid=99)
        await press("rev_ask", mid=99)
        await press("rev", mid=99)
        new = await db.ea_orders.find_one({"ref": {"$regex": ""}, "source": "main", "via": "manual", "status": "queued", "direction": "short", "app_symbol": "EURUSD"},
                                          {"_id": 0, "oid": 1, "after": 1, "sl": 1, "tp": 1})
        print("  reverse order:", new)
        out = await at.poll((await at.config())["token"], info={"ver": 10}, open_pos=OID, open_ord="")
        print("  EA poll lines:", [x for x in out.splitlines() if OID in x or (new and new["oid"] in x)])
    finally:
        rv = await db.trades.find({"reverse_of": OID}, {"id": 1}).to_list(5)
        await db.ea_orders.delete_many({"source": "main", "ref": {"$in": [t["id"] for t in rv]}})
        await db.trades.delete_many({"reverse_of": OID})
        subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, \"/app/backend\"); sys.argv = [\"x\"] + sys.argv[1:]; exec(open(\"/app/backend/tests/seed_poscard_ui.py\").read())", "--remove"], check=True, cwd="/app/backend")
        if not had_ea:
            await db.ea_state.delete_one({"_id": "ea"})


asyncio.run(main())
