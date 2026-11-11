import asyncio, sys
sys.path.insert(0, '.')
from dotenv import load_dotenv
load_dotenv('.env')
import tgbrain
from core import db

QS = ['прогноз на день', 'прогноз по золоту на неделю', 'запомни: тестовое указание для проверки', 'что ты выучил', 'что такое FVG',
      'какая погода в Москве', 'запомни', 'что будет с EURUSD', 'прогноз по NGAS', 'расскажи анекдот', 'кто президент США', 'чего ждать по биткоину на неделе']


async def main():
    for q in QS:
        try:
            t, specs = await tgbrain.answer(q)
            print(f"=== {q!r} intent={tgbrain.intent(q)} specs={len(specs)}\n{t[:700]}\n")
        except Exception as e:
            print(f"=== {q!r} EXC {type(e).__name__}: {e}\n")
    rows = await db.memory.find({"kind": "user", "text": {"$regex": "^тестовое указание для проверки"}}).to_list(10)
    print("MEM rows:", [(r["_id"], r["text"], r["via"]) for r in rows])
    for r in rows:
        await db.memory.delete_one({"_id": r["_id"]})
    print("deleted", len(rows))

asyncio.run(main())
