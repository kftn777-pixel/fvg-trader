"""In-app AI assistant (Claude Opus 5.5 via Emergent LLM key): explains the platform, every page/button/label, and the user's own
current settings & recent orders (read-only snapshot, secrets never included). Chat history per session in db.assistant_messages."""
import html
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from emergentintegrations.llm.chat import LlmChat, UserMessage, TextDelta, StreamDone
import autotrade as at
import bybit_exec as bx
import help_kb
from core import db, get_settings, new_id, now_iso
from engine import engine_params
from stats import metrics

log = logging.getLogger("assistant")
MODEL = ("anthropic", "claude-opus-5-5")
HISTORY = 20
UI = json.load(open(os.path.join(os.path.dirname(__file__), "help_ui.json"), encoding="utf-8"))
PAGES = {"/": "Терминал", "/journal": "Журнал", "/stats": "Статистика", "/breakouts": "Пробои", "/autotrade": "Автоторговля", "/self": "Самоанализ",
         "/import": "Импорт CSV", "/pine": "Pine Script", "/settings": "Настройки", "/help": "Помощь",
         "/billing": "Подписка", "/admin": "Админ-панель"}

RULES = """Ты — встроенный помощник платформы FVG Trader. Отвечай по-русски, ясно и по делу, простыми словами; термины поясняй.
Опирайся ТОЛЬКО на базу знаний, тексты интерфейса и снимок данных пользователя ниже. Если чего-то там нет — честно скажи, что не знаешь, и подскажи, где посмотреть в приложении. Ничего не выдумывай: ни кнопок, ни чисел, ни функций.
Когда объясняешь кнопку или надпись — назови страницу и блок, где она находится, что она делает и когда её нажимать.
Когда спрашивают про их ситуацию (почему ордер пропущен, что сейчас включено, почему нет сигналов) — используй снимок данных и ссылайся на конкретные значения.
Ты только читаешь данные: не можешь ничего включать, менять или отправлять — подскажи, где пользователь сделает это сам. Не давай инвестиционных советов и гарантий прибыли; прошлые результаты не гарантируют будущих.
Форматируй ответ коротко: абзацы и списки, без таблиц длиннее 6 строк."""


def _ui_text():
    return "\n".join(f"[{page}] " + " | ".join(labels) for page, labels in UI.items())


def _faq_text():
    return "\n".join(f"В: {q}\nО: {a}" for _, q, a in help_kb.FAQ)


async def snapshot():
    """Read-only, secret-free summary of the user's current state."""
    s = await get_settings()
    P = engine_params(s)
    c = await at.config()
    bb = bx.public(await bx.config())
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "at": 1, "mode": 1, "account": 1, "balance": 1, "equity": 1, "currency": 1, "dd_halt": 1, "version": 1}) or {}
    bst = await db.ea_state.find_one({"_id": "bybit"}, {"_id": 0, "at": 1, "error": 1, "balance": 1, "equity": 1, "dd_halt": 1, "margin_error": 1, "last_error": 1}) or {}
    orders = []
    async for o in db.ea_orders.find({}, {"_id": 0, "oid": 1, "source": 1, "symbol": 1, "bybit_symbol": 1, "status": 1, "type": 1, "direction": 1, "created_at": 1,
                                         "reason": 1, "events": {"$slice": -1}}).sort("created_at", -1).limit(15):
        o["note"] = (o.pop("events", None) or [{}])[-1].get("note")
        orders.append(o)
    live = await db.trades.find({"source": "live", "status": "closed", "result_r": {"$ne": None}}, {"_id": 0, "result_r": 1}).to_list(5000)
    open_n = await db.trades.count_documents({"source": "live", "status": {"$in": ["open", "pending"]}})
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    recent = await db.trades.find({"source": "live", "created_at": {"$gte": since}}, {"_id": 0, "symbol": 1, "strategy": 1, "status": 1, "result_r": 1, "setup_time": 1}
                                  ).sort("created_at", -1).limit(10).to_list(10)
    boc = s.get("breakout") or {}
    try:
        import atsim
        a = await atsim.run()
        sim = {k: a[k] for k in ("deposit", "final", "return_pct", "max_dd_pct", "signals", "taken", "skipped_n")}
        sim["reasons"] = {v["label"]: v["n"] for v in a["reasons"].values() if v["n"]}
    except Exception as e:  # noqa: BLE001
        sim = {"error": str(e)[:100]}
    return {
        "время_сервера": now_iso(),
        "общие": {"аварийная_пауза": s.get("paused"), "источник_сигналов": s.get("signal_source"), "источник_свечей": s.get("candle_source"),
                  "биржа_TradingView": s.get("tv_exchange"), "telegram_подключён": bool(s.get("telegram_chat_id")) and s.get("telegram_enabled", True),
                  "лимит_риска_на_валюту_%": s.get("risk_limit_pct"), "риск_по_умолчанию_%": s.get("default_risk_pct"),
                  "отмена_лимита_через_свечей_H4": s.get("limit_cancel_bars"), "пар_всего": len(s["pairs"]), "пар_отключено": len(s.get("disabled_pairs") or []),
                  "группы_инструментов": s.get("groups")},
        "движок": {k: P.get(k) for k in ("min_fvg_atr", "sl_buf_atr", "be_at_r", "dev_atr", "arm_bars", "range_len", "enabled", "range_tp_cap")}
        | {"заблокировано_связок_пара_стратегия": len(P.get("blocked") or [])},
        "пробои": {"сканер_включён": boc.get("enabled", True), "инструментов": len(boc.get("symbols") or []), "без_уведомлений": len(boc.get("muted") or []),
                   "фильтры": boc.get("filters")},
        "автоторговля": {k: c.get(k) for k in ("enabled", "full_auto", "executor", "risk_pct", "max_open", "daily_loss_pct", "halted", "sources", "one_per_pair",
                                               "alerts", "daily_summary", "suffix")},
        "советник_MT5": {"последняя_связь": ea.get("at"), "счёт": ea.get("mode"), "баланс": ea.get("balance"), "средства": ea.get("equity"),
                         "валюта": ea.get("currency"), "дневной_стоп_сработал": ea.get("dd_halt"), "версия": ea.get("version")},
        "bybit": {"счёт": bb["env"], "ключ_демо_есть": bool(bb["keys"]["demo"]["key"]), "ключ_реальный_есть": bool(bb["keys"]["real"]["key"]),
                  "прокси_указан": bool(bb["proxy"]), "первый_реальный_подтверждён": bb["real_ok"], "маржа": bb["margin"], "плечо": bb["leverage"],
                  "последняя_связь": bst.get("at"), "ошибка": bst.get("error"), "баланс": bst.get("balance"), "дневной_стоп_сработал": bst.get("dd_halt"),
                  "ошибка_маржи": bst.get("margin_error"), "последняя_ошибка_ордера": bst.get("last_error")},
        "последние_ордера_автоторговли": orders,
        "форвард": {"закрыто": metrics([t["result_r"] for t in live]), "открыто_и_лимитов": open_n, "сигналы_за_7_дней": recent},
        "бэктест_как_в_автоторговле": sim,
    }


async def system_prompt(page):
    snap = await snapshot()
    where = PAGES.get(page or "", page or "неизвестно")
    return (f"{RULES}\n\nПользователь сейчас на странице: {where}.\n\n=== БАЗА ЗНАНИЙ ===\n{help_kb.PRINCIPLES}\n\n=== ВОПРОС-ОТВЕТ ===\n{_faq_text()}\n\n"
            f"=== ТЕКСТЫ ИНТЕРФЕЙСА ПО СТРАНИЦАМ (все кнопки и надписи; … — подставляемое значение) ===\n{_ui_text()}\n\n"
            f"=== СНИМОК ДАННЫХ ПОЛЬЗОВАТЕЛЯ (только чтение, секреты скрыты) ===\n{json.dumps(snap, ensure_ascii=False, default=str)}")


async def history(sid):
    return await db.assistant_messages.find({"session_id": sid}, {"_id": 0}).sort("at", 1).to_list(500)


async def sessions():
    return await db.assistant_sessions.find({}, {"_id": 0}).sort("updated_at", -1).to_list(200)


async def ensure_session(sid, text):
    if sid and await db.assistant_sessions.find_one({"id": sid}):
        await db.assistant_sessions.update_one({"id": sid}, {"$set": {"updated_at": now_iso()}})
        return sid
    sid = new_id()
    t = " ".join(text.split())
    await db.assistant_sessions.insert_one({"id": sid, "title": t[:60] + ("…" if len(t) > 60 else ""), "created_at": now_iso(), "updated_at": now_iso()})
    return sid


async def delete_session(sid):
    await db.assistant_sessions.delete_one({"id": sid})
    await db.assistant_messages.delete_many({"session_id": sid})


async def stream(sid, text, page):
    """Yields text chunks; persists the user message first and the full answer after StreamDone."""
    past = (await history(sid))[-HISTORY:]
    await db.assistant_messages.insert_one({"session_id": sid, "role": "user", "text": text, "page": page, "at": now_iso()})
    msgs = [{"role": "system", "content": await system_prompt(page)}] + [{"role": m["role"], "content": m["text"]} for m in past]
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=sid, system_message="", initial_messages=msgs).with_model(*MODEL).with_params(
        max_tokens=8000, extra_body={"thinking": {"type": "adaptive"}})
    out = []
    try:
        async for ev in chat.stream_message(UserMessage(text=text)):
            if isinstance(ev, TextDelta):
                out.append(ev.content)
                yield ev.content
            elif isinstance(ev, StreamDone):
                break
    finally:
        if out:
            await db.assistant_messages.insert_one({"session_id": sid, "role": "assistant", "text": "".join(out), "page": page, "at": now_iso()})


def _parts(text, size=3800):
    out, cur = [], ""
    for p in text.split("\n\n"):
        if cur and len(cur) + len(p) + 2 > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{p}" if cur else p
    return [x[i:i + size] for x in out + [cur] for i in range(0, len(x), size)] or ["…"]


DAILY = 30


async def _paid():
    """Admin always; a user only while a paid subscription runs (trial does not count)."""
    import tenant
    c = tenant.me()
    if tenant.is_admin():
        return True
    u = await db.raw.users.find_one({"user_id": c["user_id"]}, {"paid_until": 1, "blocked": 1}) or {}
    return not u.get("blocked") and (u.get("paid_until") or "") > now_iso()


async def _quota():
    """Takes one question of today's (MSK day) quota atomically: questions left after it, -1 when none left, None = unlimited (admin)."""
    import tenant
    from pymongo import ReturnDocument
    from pymongo.errors import DuplicateKeyError
    if tenant.is_admin():
        return None
    day = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%d")
    try:
        d = await db.assistant_usage.find_one_and_update({"_id": day, "n": {"$lt": DAILY}}, {"$inc": {"n": 1}}, upsert=True, return_document=ReturnDocument.AFTER)
    except DuplicateKeyError:
        return -1
    return DAILY - d["n"]


async def _refund():
    day = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%d")
    await db.assistant_usage.update_one({"_id": day, "n": {"$gt": 0}}, {"$inc": {"n": -1}})


async def telegram_reply(chat_id, text):
    """Built-in assistant (no external AI): answers from the platform's data with charts; history lives in the session tg-<chat_id>."""
    import telegram_client as tg
    if not await _paid():
        return await tg.send_text(chat_id, "Помощник в Telegram доступен по платной подписке FVG Trader. Оформите её на странице «Подписка».")
    left = await _quota()
    if left == -1:
        return await tg.send_text(chat_id, f"Лимит {DAILY} вопросов на сегодня исчерпан. Счётчик обнулится в полночь по Москве.")
    sid = f"tg-{chat_id}"
    if await db.assistant_sessions.find_one({"id": sid}):
        await db.assistant_sessions.update_one({"id": sid}, {"$set": {"updated_at": now_iso()}})
    else:
        await db.assistant_sessions.insert_one({"id": sid, "title": "Telegram-чат", "channel": "telegram", "created_at": now_iso(), "updated_at": now_iso()})
    await _answer(chat_id, sid, text, left)


async def _answer(chat_id, sid, text, left):
    import aicharts
    import telegram_client as tg
    import tgbrain
    await db.assistant_messages.insert_one({"session_id": sid, "role": "user", "text": text, "page": "telegram", "at": now_iso()})
    try:
        body, specs = await tgbrain.answer(text)
    except Exception as e:  # noqa: BLE001
        log.exception("telegram assistant")
        if left is not None:
            await _refund()
        return await tg.send_text(chat_id, f"Не получилось собрать ответ: {html.escape(str(e)[:150])}")
    await db.assistant_messages.insert_one({"session_id": sid, "role": "assistant", "text": re.sub(r"<[^>]+>", "", body), "page": "telegram", "at": now_iso()})
    if left is not None and left <= 5:
        body += f"\n\n<i>Осталось вопросов сегодня: {left}</i>"
    for part in _parts(body):
        await tg.send_text(chat_id, part)
    for s in specs:
        try:
            await tg.send_photo(chat_id, await aicharts.render(s), caption=html.escape(str(s.get("title") or s.get("symbol") or "")[:200]))
        except Exception as e:  # noqa: BLE001
            log.warning("assistant chart %s: %s", s.get("type"), e)
            await tg.send_text(chat_id, f"Не получилось построить график «{html.escape(str(s.get('title') or s.get('symbol') or s.get('type'))[:60])}»: {html.escape(str(e)[:150])}")
