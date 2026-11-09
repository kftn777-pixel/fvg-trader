"""Iter57: assistant._quota atomic under concurrency + refund on failure; tgbrain 'статистика' lists counts by source. Nothing is sent to Telegram."""
import asyncio

import assistant
import telegram_client as tg
import tenant
import tgbrain
from core import db

SENT = []


async def _text(chat, text, **kw):
    SENT.append(text)


async def _photo(chat, img, caption="", **kw):
    SENT.append("photo")


async def main():
    tg.send_text, tg.send_photo = _text, _photo
    u = await db.raw.users.find_one({"email": "trader.test1@example.com"}, {"_id": 0, "password_hash": 0})
    with tenant.as_user({**u, "role": "user"}):
        day = (__import__("datetime").datetime.now(__import__("datetime").timezone.utc) + __import__("datetime").timedelta(hours=3)).strftime("%Y-%m-%d")
        before = await db.assistant_usage.find_one({"_id": day})
        await db.assistant_usage.delete_one({"_id": day})
        try:
            res = await asyncio.gather(*[assistant._quota() for _ in range(60)])
            ok = [r for r in res if r != -1]
            doc = await db.assistant_usage.find_one({"_id": day})
            print("concurrent quota: granted", len(ok), "refused", res.count(-1), "n", doc["n"], "unique-left", len(set(ok)) == len(ok))
            assert len(ok) == assistant.DAILY and doc["n"] == assistant.DAILY
            await assistant._refund()
            doc = await db.assistant_usage.find_one({"_id": day})
            assert doc["n"] == assistant.DAILY - 1
            print("refund ok n", doc["n"])
            # refund on a failed answer
            orig = tgbrain.answer

            async def boom(t):
                raise RuntimeError("TEST_fail")
            tgbrain.answer = boom
            await assistant._answer(9, "tg-TEST9", "x", 5)
            tgbrain.answer = orig
            doc = await db.assistant_usage.find_one({"_id": day})
            assert doc["n"] == assistant.DAILY - 2, doc
            print("refund on failure ok:", SENT[-1][:60])
        finally:
            await db.assistant_usage.delete_one({"_id": day})
            if before:
                await db.assistant_usage.insert_one(before)
            await db.assistant_messages.delete_many({"session_id": "tg-TEST9"})
    body, specs = await tgbrain.answer("статистика")
    import re
    line = [l for l in body.split("\n") if "Из них" in l]
    print("stats line:", line, "specs", len(specs))
    assert line and "бэктест" in line[0] and "форвард" in line[0]
    b2, _ = await tgbrain.answer("статистика форварда")
    print("live has 'Из них':", "Из них" in b2)
    print(re.sub(r"<[^>]+>", "", body)[:700])


asyncio.run(main())
