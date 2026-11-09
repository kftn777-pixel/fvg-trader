"""Built-in Telegram assistant: paid-only access, 30 questions/day for users, admin unlimited; Telegram calls are stubbed (nothing is sent)."""
import asyncio
from datetime import datetime, timedelta, timezone

import assistant
import telegram_client as tg
import tenant
from core import db

SENT = []


async def _text(chat, text, **kw):
    SENT.append(("text", text))


async def _photo(chat, img, caption="", **kw):
    assert img[:4] == b"\x89PNG"
    SENT.append(("photo", caption))


async def main():
    tg.send_text, tg.send_photo = _text, _photo
    u = await db.raw.users.find_one({"email": "trader.test1@example.com"}, {"_id": 0, "password_hash": 0})
    old = u.get("paid_until")
    try:
        await assistant.telegram_reply(1, "статистика")
        assert any(k == "photo" for k, _ in SENT), SENT
        print("admin ok:", [k for k, _ in SENT])
        SENT.clear()
        with tenant.as_user({**u, "paid_until": None}):
            await db.raw.users.update_one({"email": u["email"]}, {"$unset": {"paid_until": ""}})
            await assistant.telegram_reply(2, "статистика")
            assert "платной подписке" in SENT[-1][1], SENT
            print("trial refused ok")
            await db.raw.users.update_one({"email": u["email"]}, {"$set": {"paid_until": (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()}})
            await db.assistant_usage.delete_many({})
            for i in range(assistant.DAILY):
                SENT.clear()
                await assistant.telegram_reply(2, "что такое FVG")
                assert "Лимит" not in SENT[0][1], (i, SENT)
            assert "Осталось вопросов сегодня: 0" in SENT[0][1], SENT
            SENT.clear()
            await assistant.telegram_reply(2, "что такое FVG")
            assert "Лимит 30" in SENT[0][1], SENT
            print("paid user limit ok")
            await db.assistant_usage.delete_many({})
            await db.assistant_sessions.delete_many({"id": "tg-2"})
            await db.assistant_messages.delete_many({"session_id": "tg-2"})
    finally:
        await db.raw.users.update_one({"email": u["email"]}, {"$set": {"paid_until": old}} if old else {"$unset": {"paid_until": ""}})
        await db.assistant_sessions.delete_many({"id": "tg-1"})
        await db.assistant_messages.delete_many({"session_id": "tg-1"})


asyncio.run(main())
