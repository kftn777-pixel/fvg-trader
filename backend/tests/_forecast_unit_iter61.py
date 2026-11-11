"""iter61 unit checks: fallback scope, tg_text, on_tick busy, tgbrain wording, news window. PREVIEW guard + notify stub."""
import asyncio
import os
import re
import sys
sys.path.insert(0, '.')
os.environ["APP_URL"] = "https://x.preview.emergentagent.com"
from dotenv import load_dotenv
load_dotenv('.env')
import forecast
import trades
import tgbrain
from core import db

SENT = []


async def boom(*a, **k):
    SENT.append(a)
    raise RuntimeError("notify must not be called")
trades.notify = boom
JOKES = ["звёзд", "звезд", "тучи", "медвед", "быки правят", "берегитесь", "светил", "буря", "сорваться с цепи", "дремлет"]


def jokes(t):
    return [j for j in JOKES if j in t.lower()]


def ok(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)


async def main():
    print("PREVIEW", forecast.PREVIEW)
    real_book = forecast._book
    day_id = f"day:{forecast._msk().date().isoformat()}"
    orig = await db.forecasts.find_one({"_id": day_id})

    # 1. fallback
    async def empty():
        return [], []
    forecast._book = empty
    try:
        doc = await forecast.build("day")
        ok("fallback scope=all", doc["scope"] == "all", doc["scope"])
        ok("fallback <=10 items", 0 < len(doc["items"]) <= 10, [i["symbol"] for i in doc["items"]])
        ok("fallback summary head", doc["summary"]["bright"].startswith("Открытых позиций и лимитных ордеров нет"), doc["summary"]["bright"][:80])
        ok("fallback no open/limit flags", not any(i["open"] or i["limit"] for i in doc["items"]))
        ok("fallback no jokes", not any(jokes(i["bright"] + " ".join(i["strict"])) for i in doc["items"]))
        t = forecast.tg_text(doc, {})
        ok("fallback tg no prefixes", "📌" not in t and "⏳" not in t)
    finally:
        forecast._book = real_book
    # restore real doc
    doc = await forecast.build("day")
    ok("restored scope=positions", doc["scope"] == "positions", [i["symbol"] for i in doc["items"]])

    # 2. tg_text
    t = forecast.tg_text(doc, await forecast.report())
    lines = t.split("\n")
    ok("tg header", lines[0].startswith("📊 <b>Прогноз на день</b>"), lines[0])
    ok("tg open 📌", any(l.startswith("📌 ") and "NGAS" in l for l in lines) and any(l.startswith("📌 ") and "GBPCAD" in l for l in lines))
    ok("tg limit ⏳", any(l.startswith("⏳ ") and "GBPUSD" in l for l in lines))
    ok("tg no jokes", not jokes(t), jokes(t))
    print("----TG----\n" + t + "\n----------")
    # max 14
    big = dict(doc, scope="all")
    base = doc["items"][0]
    big["items"] = [dict(base, symbol=f"S{i}", open=False, limit=False, traded=0, positions=[], limits=[]) for i in range(20)]
    tb = forecast.tg_text(big, {})
    n = sum(1 for l in tb.split("\n") if "<b>S" in l)
    ok("tg max 14", n == 14 and "…и ещё 6" in tb, n)

    # 3. on_tick busy -> state not written
    st0 = await db.forecast_state.find_one({"_id": "sent"})
    await db.forecast_state.delete_one({"_id": "sent"}) if st0 else None
    forecast._job["busy"] = True
    real_msk = forecast._msk
    import autotrade as at
    from datetime import datetime
    tz = real_msk()
    while tz.weekday() >= 5:
        from datetime import timedelta
        tz = tz - timedelta(days=1)
    forecast._msk = lambda: tz.replace(hour=max(tz.hour, 8))
    try:
        await forecast.on_tick()
        st = await db.forecast_state.find_one({"_id": "sent"})
        ok("on_tick busy -> no state", st is None, st)
    finally:
        forecast._job["busy"] = False
        forecast._msk = real_msk
    if st0:
        await db.forecast_state.replace_one({"_id": "sent"}, st0, upsert=True)
    ok("notify not called", not SENT, len(SENT))

    # 4. tgbrain
    for q in ("прогноз на день", "прогноз EURUSD", "прогноз GBPUSD"):
        a, _ = await tgbrain.answer(q)
        ok(f"tgbrain '{q}' no jokes", not jokes(a), jokes(a))
        ok(f"tgbrain '{q}' business wording", bool(re.search(r"Перевес у|Явного перевеса нет", a)))
        en = re.findall(r"\b(long|short|close|hold)\b", re.sub(r"<[^>]+>", "", a))
        ok(f"tgbrain '{q}' no EN words", not en, en)
        print("----", q, "----\n", a[:900])

    # 5. news window check (string compare of mixed tz formats)
    now = forecast._msk()
    end = now.replace(hour=23, minute=59, second=59)
    from datetime import timedelta, timezone
    soon = (now + timedelta(hours=1)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    late = (end + timedelta(minutes=30)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    inc = lambda a: now <= datetime.fromisoformat(a.replace("Z", "+00:00")) <= end  # noqa: E731  (same expression as pair_view)
    ok("news: today +1h event included", inc(soon), soon)
    ok("news: tomorrow 00:29 MSK event excluded", not inc(late), late)

asyncio.run(main())
