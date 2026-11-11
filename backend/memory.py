"""«Память системы»: what the platform has learned — only about trading and this system. Three kinds of facts:
auto — re-derived every day from the data (pair ratings, advisor accuracy, forecast record, strategies in the last 30 days), no AI;
ai — twice a day (08:00 and 20:00 MSK) one call to Claude condenses the auto facts, your notes, the forecast record and the recent trades
into ≤ 25 structured lessons; user — your notes («запомни: …» in Telegram or on the page), kept until you delete them.
The Telegram assistant and the forecast read these facts."""
import json
import logging
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from core import db, new_id, now_iso

log = logging.getLogger("memory")
TOPICS = {"pair": "Пары", "strategy": "Стратегии", "advisor": "Советник", "forecast": "Прогнозы", "risk": "Риск", "system": "Система"}
AI_MAX, NOTE_MAX = 25, 400
SLOTS = ((8, 0), (20, 0))


def _tok(s):
    return {w[:5] for w in re.findall(r"[a-zа-яё0-9]+", s.lower().replace("ё", "е")) if len(w) > 2}


async def _set_auto(facts):
    await db.memory.delete_many({"kind": "auto"})
    if facts:
        await db.memory.insert_many([{"_id": new_id(), "kind": "auto", "at": now_iso(), **f} for f in facts])


async def learn_auto():
    """Facts from the data — no AI."""
    import forecast
    import pairrank
    import posodds
    out = []
    pr = await pairrank.get()
    ranked = [p for p in pr["pairs"] if p.get("place")]
    for p in ranked[:3]:
        out.append({"topic": "pair", "symbol": p["symbol"], "conf": 0.8, "text": f"{p['symbol']} — одна из лучших пар: место {p['place']} из {p['of']}, {p['stars']:g}★, "
                    f"итог {p['total_r']:+.1f}R за {p['n']} сделок, в среднем {p['avg_r']:+.2f}R."})
    for p in ranked[-3:]:
        out.append({"topic": "pair", "symbol": p["symbol"], "conf": 0.8, "text": f"{p['symbol']} — слабая пара: место {p['place']} из {p['of']}, итог {p['total_r']:+.1f}R за {p['n']} сделок."})
    combos = [c for c in pr["combos"] if c.get("place")]
    for c in combos[:3]:
        out.append({"topic": "strategy", "symbol": c["symbol"], "conf": 0.7, "text": f"Лучшая связка: {c['symbol']} + {c['strategy']} — {c['total_r']:+.1f}R за {c['n']} сделок."})
    for c in combos[-3:]:
        out.append({"topic": "strategy", "symbol": c["symbol"], "conf": 0.7, "text": f"Худшая связка: {c['symbol']} + {c['strategy']} — {c['total_r']:+.1f}R за {c['n']} сделок."})
    stab = sorted([p for p in ranked if p.get("stab_place")], key=lambda x: x["stab_place"])[:3]
    if stab:
        out.append({"topic": "pair", "conf": 0.6, "text": "Самые стабильные пары: " + ", ".join(f"{p['symbol']} ({p['pos_months']:g}% прибыльных месяцев)" for p in stab) + "."})
    inst = await posodds.inst_stats()
    acc = sorted([(b, v) for b, v in inst.items() if v.get("acc_tp") is not None], key=lambda x: -x[1]["acc_tp"])
    if acc:
        out.append({"topic": "advisor", "conf": 0.7, "text": "Советник точнее всего по " + ", ".join(f"{b} ({v['acc_tp']}%)" for b, v in acc[:3])
                    + "; хуже всего по " + ", ".join(f"{b} ({v['acc_tp']}%)" for b, v in acc[-3:]) + "."})
    rep = await forecast.report()
    for h, r in rep.items():
        if r.get("dir_n"):
            best = [x for x in r["by_pair"] if x["dir_n"] >= 5][:2]
            out.append({"topic": "forecast", "conf": 0.6, "text": f"Прогноз на {'день' if h == 'day' else 'неделю'}: направление угадано в {r['dir']}% ({r['dir_n']}), "
                        f"диапазон — в {r['range']}%." + (" Лучше всего по " + ", ".join(f"{x['symbol']} ({x['dir']}%)" for x in best) + "." if best else "")})
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    by = defaultdict(list)
    async for t in db.trades.find({"source": "live", "status": "closed", "result_r": {"$ne": None}, "closed_time": {"$gte": since}}, {"strategy": 1, "result_r": 1}):
        by[t["strategy"]].append(t["result_r"])
    for st, rs in sorted(by.items(), key=lambda x: -abs(sum(x[1]))):
        if len(rs) >= 5:
            out.append({"topic": "strategy", "conf": 0.6, "text": f"{st} за 30 дней в живой торговле: {len(rs)} сделок, {sum(rs):+.1f}R, "
                        f"прибыльных {round(100 * sum(r > 0.05 for r in rs) / len(rs))}%."})
    await _set_auto(out)
    return out


async def remember(text, via="site"):
    text = re.sub(r"\s+", " ", text).strip()[:NOTE_MAX]
    if len(text) < 5:
        raise ValueError("слишком коротко")
    doc = {"_id": new_id(), "kind": "user", "topic": "system", "text": text, "conf": 1.0, "via": via, "at": now_iso()}
    await db.memory.insert_one(doc)
    return doc


async def forget(fid):
    return (await db.memory.delete_one({"_id": fid})).deleted_count


async def listing():
    rows = await db.memory.find({}, {"_id": 1, "kind": 1, "topic": 1, "symbol": 1, "text": 1, "conf": 1, "at": 1, "via": 1}).sort("at", -1).to_list(500)
    st = await db.memory_state.find_one({"_id": "ai"}) or {}
    return {"items": [{**r, "id": r.pop("_id")} for r in rows], "topics": TOPICS, "ai_at": st.get("at"), "ai_error": st.get("error"), "slots": [f"{h:02d}:{m:02d}" for h, m in SLOTS]}


async def find(text, k=4, symbols=()):
    """Facts matching a question (token overlap, the pair's facts first) — for the Telegram assistant."""
    q = _tok(text)
    rows = await db.memory.find({}, {"_id": 0, "kind": 1, "text": 1, "symbol": 1, "conf": 1}).to_list(500)
    sc = []
    for r in rows:
        s = len(q & _tok(r["text"])) + (3 if r.get("symbol") in symbols else 0) + (1 if r["kind"] == "user" else 0)
        if s >= 2:
            sc.append((s * (r.get("conf") or 0.5), r))
    return [r for _, r in sorted(sc, key=lambda x: -x[0])[:k]]


PROMPT = """Ты — внутренняя память торговой платформы FVG Trader. Учишься ТОЛЬКО трейдингу и только этой системе (FVG-стратегии S1–S3, диапазонные R-A/R-B/R-C,
пробои BO, советник, прогнозы). Из входных данных составь до {n} коротких уроков (каждый ≤ 200 знаков, по-русски), которые помогут решать: брать ли сигнал,
держать ли позицию до цели, где осторожнее. Только то, что следует из данных — ничего не выдумывай, без общих советов вне данных.
Указания пользователя важнее всего — учитывай их и не противоречь им. Ответ — только JSON-массив объектов
{{"topic": один из {topics}, "symbol": тикер или null, "text": урок, "conf": 0..1}}."""


async def distill():
    """One Claude call: condense the data into ≤ 25 lessons (kind ai)."""
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    from assistant import MODEL
    auto = await learn_auto()
    notes = [r["text"] async for r in db.memory.find({"kind": "user"}, {"text": 1}).sort("at", -1).limit(40)]
    since = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    trades = [f"{t['symbol']} {t['strategy']} {t['direction']} {t['result_r']:+.2f}R {t.get('outcome') or ''}"
              async for t in db.trades.find({"source": "live", "status": "closed", "result_r": {"$ne": None}, "closed_time": {"$gte": since}},
                                            {"symbol": 1, "strategy": 1, "direction": 1, "result_r": 1, "outcome": 1}).sort("closed_time", -1).limit(80)]
    data = {"факты": [f["text"] for f in auto], "указания пользователя": notes, "сделки за 14 дней": trades}
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"mem-{new_id()}",
                   system_message=PROMPT.format(n=AI_MAX, topics=list(TOPICS))).with_model(*MODEL)
    raw = await chat.send_message(UserMessage(text=json.dumps(data, ensure_ascii=False)))
    m = re.search(r"\[.*\]", raw or "", re.S)
    items = json.loads(m.group(0)) if m else []
    facts = [{"topic": x.get("topic") if x.get("topic") in TOPICS else "system", "symbol": x.get("symbol") or None, "text": str(x.get("text") or "")[:240],
              "conf": max(0.0, min(1.0, float(x.get("conf") or 0.5)))} for x in items if isinstance(x, dict) and x.get("text")][:AI_MAX]
    if facts:
        await db.memory.delete_many({"kind": "ai"})
        await db.memory.insert_many([{"_id": new_id(), "kind": "ai", "at": now_iso(), **f} for f in facts])
    await db.memory_state.replace_one({"_id": "ai"}, {"_id": "ai", "at": now_iso(), "n": len(facts), "error": None if facts else "пустой ответ"}, upsert=True)
    return facts


async def on_tick():
    """From the 15-min engine cron: the AI lesson pass at 08:00 and 20:00 MSK (once per slot), the auto facts with it."""
    import autotrade as at
    tz = datetime.now(at.MSK)
    slot = next((f"{tz.date()}-{h}" for h, m in reversed(SLOTS) if (tz.hour, tz.minute) >= (h, m)), None)
    if not slot:
        return
    st = await db.memory_state.find_one({"_id": "slot"}) or {}
    if st.get("slot") == slot:
        return
    await db.memory_state.replace_one({"_id": "slot"}, {"_id": "slot", "slot": slot, "at": now_iso()}, upsert=True)
    import forecast
    if forecast.PREVIEW:
        return await learn_auto()
    try:
        await distill()
    except Exception as e:  # noqa: BLE001
        log.warning("memory distill: %s", e)
        await db.memory_state.update_one({"_id": "ai"}, {"$set": {"error": str(e)[:200], "at": now_iso()}}, upsert=True)
        await learn_auto()
