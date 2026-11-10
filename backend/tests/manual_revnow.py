"""Reversal now: model levels, Terminal row fields, the Telegram alert ≥ 60% (mocked Telegram) and its 15-min / +5 points rule."""
import asyncio
import sys
import time

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402
load_dotenv("/app/backend/.env")

import poscard  # noqa: E402
import posodds  # noqa: E402
import telegram_client as tg  # noqa: E402
from core import db  # noqa: E402

sent = []


def seed(*args):
    import subprocess
    code = "import sys; sys.path.insert(0, '/app/backend'); sys.argv = ['x'] + sys.argv[1:]; exec(open('/app/backend/tests/seed_poscard_ui.py').read())"
    subprocess.run([sys.executable, "-c", code, *args], check=True, cwd="/app/backend")


async def rec(*a, **k):
    sent.append(a)
    return 1


tg.send_text = rec


async def main():
    for strong in (False, True):
        for r in (-0.5, 0.0, 0.5, 1.0):
            print("rev_now FX S2 strong", strong, "r", r, await posodds.rev_now("fx", "S2", "EURUSD", strong, r))
    import trades
    trades._chat = lambda: asyncio.sleep(0, result=1)
    seed()
    o = await db.ea_orders.find_one({"oid": "uitestpc01"}, {"_id": 0})
    c = await poscard.build(o)
    real = poscard.reversal

    async def fake(*a, **k):
        return {"opp_now": True, "opp_max": 1.4, "opp_n": 2, "ref_ib": 0.9, "strong": True, "rev_now": {"p": fake.p, "n": 120, "level": "по паре", "strong": True, "at": "x"}}
    poscard.reversal = fake
    try:
        closed, _ = await poscard._bars("EURUSD")
        for p, note in ((55, "below 60 → no"), (66, "≥60 → send"), (68, "+2 within 15 min → no")):
            fake.p = p
            o = await db.ea_orders.find_one({"oid": "uitestpc01"}, {"_id": 0})
            n0 = len(sent)
            await poscard._rev_alert(o, c, closed, "HEAD")
            print(note, "sent" if len(sent) > n0 else "not sent", sent[-1][1][:160].replace("\n", " | ") if len(sent) > n0 else "")
        await db.ea_orders.update_one({"oid": "uitestpc01"}, {"$set": {"pc.sent.revp": time.time() - 1000}})
        for p, note in ((68, "+2 after 16 min → no"), (72, "+6 after 16 min → send")):
            fake.p = p
            o = await db.ea_orders.find_one({"oid": "uitestpc01"}, {"_id": 0})
            n0 = len(sent)
            await poscard._rev_alert(o, c, closed, "HEAD")
            print(note, "sent" if len(sent) > n0 else "not sent", (sent[-1][3] if len(sent) > n0 else ""))
    finally:
        poscard.reversal = real
        seed("--remove")


asyncio.run(main())
