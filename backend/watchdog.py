"""24/7 AI watchdog: watches the trading system around the clock (executor connection, order flow, signal flow, data quality),
applies safe fixes (drops orphan orders, cancels stale test orders), sends Telegram alerts on incidents and recovery,
and every few hours asks the AI for concrete tuning advice to get maximum profit from the system."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import autotrade as at
from core import db, get_settings, new_id, now_iso

log = logging.getLogger(__name__)
MSK = at.MSK
SLEEP = 60
ADVICE_EVERY_H = 6
DEFAULT = {"on": True, "advice": True}
NAME = {"mt5": "советник MT5", "bybit": "API Bybit"}


def _msk(iso):
    return datetime.fromisoformat(iso).astimezone(MSK).strftime("%d.%m %H:%M МСК")


async def config():
    s = await get_settings()
    return {**DEFAULT, **(s.get("watchdog") or {})}


async def save(patch):
    from core import save_settings
    c = {**(await config()), **patch}
    await save_settings({"watchdog": c})
    return c


async def _notify(text):
    try:
        from trades import notify
        await notify(text)
    except Exception as e:  # noqa: BLE001
        log.warning("watchdog notify: %s", e)


async def _llm(text):
    """ChatGPT when an OpenAI key is configured (falls back to the local model otherwise), same as the strategy builder."""
    from llm_local import CloudChat, UserMessage, settings_openai_key
    chat = CloudChat(system_message="Ты — ИИ-наблюдатель торговой системы FVG Trader. Отвечай по-русски, коротко, списком, без гарантий прибыли.",
                     openai_key=await settings_openai_key())
    return await chat.with_params(max_tokens=1200).send_message(UserMessage(text=text))


async def _state_doc():
    return await db.ea_state.find_one({"_id": "watchdog"}, {"_id": 0}) or {}


async def _state(upd):
    await db.ea_state.update_one({"_id": "watchdog"}, {"$set": upd}, upsert=True)


async def _fixes():
    """Safe fixes only: nothing that trades or touches live orders."""
    fixed = []
    try:
        await at.drop_orphans()
        fixed.append("очищены зависшие ордера по завершённым сделкам")
    except Exception as e:  # noqa: BLE001
        log.warning("watchdog drop_orphans: %s", e)
    try:
        await at.cancel_stale_tests("watchdog")
    except Exception as e:  # noqa: BLE001
        log.warning("watchdog cancel_stale_tests: %s", e)
    return fixed


async def _incidents(c):
    """One message per incident while it lasts; state in ea_state._id='watchdog'. Returns (texts, state patch)."""
    st = await _state_doc()
    ex = c["executor"]
    est = await db.ea_state.find_one({"_id": "bybit" if ex == "bybit" else "ea"}, {"_id": 0}) or {}
    out, upd = [], {}
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(est["at"])).total_seconds() if est.get("at") else None

    # New-order rejections spiked (executor answers, but orders are refused).
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    recent = await db.ea_orders.find({"status": {"$in": ["rejected", "skipped"]}, "created_at": {"$gte": hour_ago}},
                                     {"_id": 0, "reason": 1, "app_symbol": 1}).to_list(50)
    rkey = f"rejects_{ex}"
    if len(recent) >= 5:
        reasons = {}
        for r in recent:
            reasons[r.get("reason") or "—"] = reasons.get(r.get("reason") or "—", 0) + 1
        top = ", ".join(f"{k}: {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])[:3])
        if not st.get(rkey):
            out.append(f"⚠️ <b>Watchdog: ордера отклоняются — {NAME[ex]}</b>\nЗа последний час отклонений/пропусков: {len(recent)}.\n"
                       f"Причины: {top}\nСмотрите таблицу «Ордера» на странице «Автоторговля».")
        upd[rkey] = now_iso()
    elif st.get(rkey):
        out.append(f"✅ <b>Watchdog: отклонения прекратились — {NAME[ex]}</b>\nЗа последний час новых отклонений нет.")
        upd[rkey] = None

    # No new signals at all for 24h while autotrading is on and connected.
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    n_signals = await db.trades.count_documents({"source": "live", "created_at": {"$gte": day_ago}}) + \
        await db.breakouts.count_documents({"created_at": {"$gte": day_ago}})
    if c.get("enabled") and age is not None and age < at_alerts_offline() and n_signals == 0 and not st.get("no_signals"):
        out.append("📉 <b>Watchdog: сигналов нет больше суток</b>\nАвтоторговля включена и связь есть, но за 24 часа не появилось ни одной сделки — "
                   "возможно, слишком строгие фильтры, отключено слишком много пар или рынок вне фаз входа. Проверьте «Настройки» и «Самоанализ».")
        upd["no_signals"] = now_iso()
    elif n_signals > 0 and st.get("no_signals"):
        upd["no_signals"] = None

    # Executor reported its own last order error (e.g. Bybit agreement, invalid stops).
    lerr = est.get("last_error") or {}
    if lerr.get("at") and lerr.get("text") and not st.get("last_err_at"):
        out.append(f"⚠️ <b>Watchdog: ошибка последнего ордера — {NAME[ex]}</b>\n{lerr['text']}\n"
                   f"(символ {lerr.get('symbol') or '—'}, {_msk(lerr['at'])})")
        upd["last_err_at"] = lerr["at"]
    return out, upd


def at_alerts_offline():
    import at_alerts
    return at_alerts.OFFLINE


async def advice(force=False):
    """AI tuning advice from a read-only snapshot of the whole system; stored and sent to Telegram."""
    cfg = await config()
    if not cfg["advice"] and not force:
        return None
    import assistant
    snap = await assistant.snapshot()
    prompt = ("Ты — ИИ-наблюдатель торговой системы FVG Trader, работаешь 24/7. Ниже снимок состояния системы (только чтение).\n"
              "Проанализируй его и дай 3-5 конкретных советов, как настроить систему для максимальной прибыли: что включить/выключить, "
              "какие параметры (риск, стопы, пары, стратегии, фильтры) подкрутить и почему, на что смотреть в ближайшие дни. "
              "Опирайся ТОЛЬКО на цифры из снимка; если данных мало — скажи, чего не хватает. Без гарантий прибыли, коротко, по-русски, списком.\n\n"
              f"{snap}")
    text = await _llm(prompt)
    doc = {"id": new_id(), "at": now_iso(), "text": text}
    await db.watchdog_advice.insert_one(dict(doc))
    await _state(last_advice=doc["at"])
    await _notify(_fmt_advice(text))
    doc.pop("_id", None)
    return doc


def _fmt_advice(text):
    return ("🤖 <b>Watchdog: советы ИИ по настройке</b>\n" + text.strip())[:3900]


async def _advice_due():
    st = await _state_doc()
    if not st.get("last_advice"):
        return True
    return (datetime.now(timezone.utc) - datetime.fromisoformat(st["last_advice"])).total_seconds() > ADVICE_EVERY_H * 3600


async def check():
    """One watchdog pass: safe fixes, incident alerts, periodic AI advice."""
    c = await at.config()
    cfg = await config()
    out, upd = [], {}
    if cfg["on"]:
        fixed = await _fixes()
        if fixed and not (await _state_doc()).get("fixed_note"):
            out.append("🔧 <b>Watchdog: автоматические исправления</b>\n" + "\n".join(fixed))
            upd["fixed_note"] = now_iso()
        elif not fixed and (await _state_doc()).get("fixed_note"):
            upd["fixed_note"] = None
        texts, iupd = await _incidents(c)
        out += texts
        upd.update(iupd)
        if upd:
            await _state(upd)
        for t in out if c.get("alerts", True) else []:
            await _notify(t)
        if cfg["advice"] and await _advice_due():
            try:
                await advice()
            except Exception as e:  # noqa: BLE001
                log.warning("watchdog advice: %s", e)


async def status():
    st = await _state_doc()
    c = await at.config()
    cfg = await config()
    est = await db.ea_state.find_one({"_id": "bybit" if c["executor"] == "bybit" else "ea"}, {"_id": 0, "at": 1, "error": 1, "balance": 1, "equity": 1, "currency": 1}) or {}
    last = await db.watchdog_advice.find({}, {"_id": 0}).sort("at", -1).limit(5).to_list(5)
    active = await db.ea_orders.count_documents({"status": {"$in": ["queued", "confirm"]}, "source": {"$ne": "test"}})
    return {"cfg": cfg, "executor": c["executor"], "enabled": c["enabled"], "halted": c["halted"],
            "connection": {"at": est.get("at"), "error": est.get("error"), "balance": est.get("balance"),
                           "equity": est.get("equity"), "currency": est.get("currency")},
            "active_orders": active, "state": st, "advice": last}


async def loop():
    import tenant
    await asyncio.sleep(180)  # let the executors settle after start
    while True:
        try:
            await tenant.each(check)
        except Exception:  # noqa: BLE001
            log.exception("watchdog failed")
        await asyncio.sleep(SLEEP)
