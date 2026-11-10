"""MT5 trade advisor: every hour (while MT5 positions are open) a summary per instrument — advice and the most likely 4 h scenarios.
Two independent advisors: free (rules, no AI) and paid (AI model of the user's choice, with calendar and headlines; token cost is
tracked and capped per forecast). Each main scenario is checked against real prices 4 h later; at 21:00 MSK the two are compared."""
import asyncio
import html
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from emergentintegrations.llm.chat import LlmChat, StreamDone, TextDelta, UserMessage
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import advisor_facts as facts
import advisor_free as free
import tenant
from core import db, get_settings, new_id, now_iso, save_settings

log = logging.getLogger("advisor")
router = APIRouter(prefix="/api/advisor")
MSK = timezone(timedelta(hours=3))
H = facts.H
MODELS = {  # id: (provider, name, $ per 1M input, $ per 1M output, extra output tokens for reasoning)
    "claude-sonnet-5-5": ("anthropic", "Claude Sonnet 5.5", 3.0, 15.0, 0),
    "gpt-5.6-terra": ("openai", "GPT-5.6 Terra", 1.75, 14.0, 1500),
    "gemini-3.1-pro-preview": ("gemini", "Gemini 3.1 Pro", 2.0, 12.0, 3000),
    "claude-haiku-5-5": ("anthropic", "Claude Haiku 5.5 · быстрый", 1.0, 5.0, 0),
    "gpt-5.4-mini": ("openai", "GPT-5.4 mini · быстрый", 0.25, 2.0, 1000),
    "gemini-3-flash-preview": ("gemini", "Gemini 3 Flash · быстрый", 0.5, 3.0, 1000),
}
DEFAULT = {"free_on": False, "paid_on": False, "model": "claude-sonnet-5-5", "every_h": 1, "max_cost": 0.10, "tg": True, "calendar": True, "headlines": True, "cards": True}
ADV_RU = {"hold": "Держать", "be": "Стоп в безубыток", "partial": "Зафиксировать часть", "tighten": "Ужать стоп", "close": "Закрыть"}
ARROW = {"up": "↑", "down": "↓", "flat": "↔"}
DIR_RU = {"long": "лонг", "short": "шорт"}
_state = tenant.PerUser({"running": False})
SYSTEM = """Ты — торговый советник платформы FVG Trader (методика FVG + фракталы Вильямса, таймфреймы W/D/H4). Раз в час ты разбираешь открытые сделки трейдера в MetaTrader 5.
Отвечай по-русски. Опирайся ТОЛЬКО на входной JSON: позиции, рыночную структуру (ATR, фаза недели, импульс, уровни фракталов и FVG), историю инструмента и стратегии, экономический календарь (actual против forecast) и заголовки новостей. Ничего не выдумывай — ни новостей, ни уровней, ни чисел.
Для каждого инструмента дай:
1) рекомендацию по позиции: hold (держать), be (стоп в безубыток), partial (зафиксировать часть), tighten (ужать стоп — назови уровень), close (закрыть);
2) 2–3 сценария на ближайшие 4 часа: dir up/down/flat, prob — целые проценты, сумма 100; target и invalid — реальные уровни из данных (фракталы, границы FVG, TP/SL) или null для flat;
3) как недавние и ближайшие новости по валютам инструмента могут сдвинуть цену.
Вероятности ставь честно: если перевеса нет — близкие значения. continuation_4h_pct — как часто импульс 24 ч продолжался следующие 4 ч; avg_4h_move_atr — обычный ход за 4 ч в ATR H4.
Верни ТОЛЬКО JSON без markdown:
{"overview":"1–2 предложения про общий фон","pairs":[{"symbol":"как во входе","advice":"hold","advice_text":"что сделать, с уровнями","why":"почему, со ссылкой на данные","news_note":"новости по инструменту или пусто","scenarios":[{"name":"до 5 слов","dir":"up","prob":55,"target":1.087,"invalid":1.0815,"text":"1 предложение"}]}]}
Строгие лимиты длины: overview ≤ 30 слов; advice_text ≤ 20 слов; why ≤ 30 слов; news_note ≤ 25 слов; name ≤ 5 слов; text ≤ 12 слов. Это не инвестиционная рекомендация — решение за трейдером."""


async def config():
    return {**DEFAULT, **((await get_settings()).get("advisor") or {})}


async def platform_cap():
    import billing
    return float((await billing.cfg())["advisor_max_cost"])


async def access():
    me = tenant.me()
    if not me or me["role"] == "admin":
        return {"paid": True, "admin": True, "until": None}
    u = await db.users.find_one({"user_id": me["user_id"]}, {"_id": 0, "advisor_until": 1}) or {}
    until = u.get("advisor_until")
    return {"paid": bool(until and until > now_iso()) and me["active"], "admin": False, "until": until}


async def cap_for(c, acc):
    return c["max_cost"] if acc["admin"] else min(c["max_cost"], await platform_cap())


def market_closed(n=None):
    n = n or datetime.now(timezone.utc)
    return n.weekday() == 5 or (n.weekday() == 4 and n.hour >= 21) or (n.weekday() == 6 and n.hour < 21)


def _msk(iso):
    return datetime.fromisoformat(iso).astimezone(MSK).strftime("%d.%m %H:%M")


def _day_start():
    d = datetime.now(MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    return d.astimezone(timezone.utc).isoformat(), d.strftime("%Y-%m-%d")


async def spent(since):
    rows = await db.advisor_runs.find({"kind": "paid", "at": {"$gte": since}}, {"_id": 0, "cost": 1}).to_list(20000)
    return round(sum(r.get("cost") or 0 for r in rows), 4)


def _compact(f, c):
    out = {k: v for k, v in f.items() if k not in ("app_symbol", "at", "digits", "headlines", "calendar")}
    out["positions"] = [{k: v for k, v in p.items() if k not in ("oid", "digits")} for p in f["positions"]]
    if c["calendar"]:
        out["calendar"] = f["calendar"]
    if c["headlines"] and f.get("headlines"):
        out["headlines"] = [f"{h['at'][:16]} {h['title']}" for h in f["headlines"]]
    return out


def _budget(chars, n, mid, cap):
    _, _, pin, pout, extra = MODELS[mid]
    est_in = int(chars / 2.5) + 50
    left = cap - est_in * pin / 1e6
    max_out = int(left / pout * 1e6) if left > 0 else 0
    need_min, want = 700 * n + 300 + extra, 1200 * n + 600 + extra
    return (min(max_out, want) if max_out >= need_min else None), round(est_in * pin / 1e6 + need_min * pout / 1e6, 4)


async def _llm(mid, prompt, max_tokens):
    prov = MODELS[mid][0]
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"adv-{new_id()}", system_message=SYSTEM).with_model(prov, mid).with_params(max_tokens=max_tokens)
    out, usage = [], None
    async for ev in chat.stream_message(UserMessage(text=prompt)):
        if isinstance(ev, TextDelta):
            out.append(ev.content)
        elif isinstance(ev, StreamDone):
            usage = ev.usage
    return "".join(out), usage


def _num(x):
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


def _norm(it, f):
    sc = [s for s in it.get("scenarios") or [] if isinstance(s, dict) and s.get("dir") in ARROW][:3]
    if not sc:
        return None
    tot = sum(max(0.0, _num(s.get("prob")) or 0) for s in sc) or 1
    sc = [{"name": str(s.get("name") or "")[:60], "dir": s["dir"], "prob": round(max(0.0, _num(s.get("prob")) or 0) * 100 / tot),
           "target": _num(s.get("target")) if s["dir"] != "flat" else None, "invalid": _num(s.get("invalid")) if s["dir"] != "flat" else None,
           "text": str(s.get("text") or "")[:300]} for s in sc]
    for s in sc:
        if s["dir"] != "flat" and s["target"] is None:
            a = f["market"]["atr_h4"] or 0
            s["target"] = round(f["price"] + (a if s["dir"] == "up" else -a), f["digits"])
    return {"symbol": f["symbol"], "advice": it.get("advice") if it.get("advice") in ADV_RU else "hold", "advice_text": str(it.get("advice_text") or "")[:400],
            "why": str(it.get("why") or "")[:500], "news_note": str(it.get("news_note") or "")[:400], "scenarios": sorted(sc, key=lambda x: -x["prob"])}


def _loads(text):
    """Full JSON, or — if the answer was cut off — everything up to the last complete instrument."""
    i = text.find("{")
    if i < 0:
        return {}
    body = text[i:text.rfind("}") + 1]
    try:
        return json.loads(body)
    except ValueError:
        pass
    for m in list(re.finditer(r"\]\s*\}", body))[::-1][:40]:
        try:
            return json.loads(body[:m.end()] + "]}")
        except ValueError:
            continue
    return {}


def _parse(text, F):
    data = _loads(text)
    pairs = data.get("pairs") or []
    by = {str(p.get("symbol", "")).upper().replace("/", ""): p for p in pairs if isinstance(p, dict)}
    items = []
    for i, f in enumerate(F):
        it = by.get(f["symbol"].upper()) or (pairs[i] if i < len(pairs) and isinstance(pairs[i], dict) else None)
        n = _norm(it, f) if it else None
        if n:
            items.append(n)
    return str(data.get("overview") or "")[:600], items


def _item_view(f, fc):
    return {**fc, "app_symbol": f["app_symbol"], "name": f["name"], "price": f["price"], "atr": f["market"]["atr_h4"], "digits": f["digits"],
            "positions": [{k: p[k] for k in ("oid", "direction", "strategy", "entry", "sl", "tp", "r_now", "pnl", "be_moved")} for p in f["positions"]],
            "headlines": [h["title"] for h in f.get("headlines") or []][:3]}


async def _store(kind, F, items, trigger, **extra):
    run = {"id": new_id(), "at": now_iso(), "kind": kind, "trigger": trigger, "items": items, **extra}
    await db.advisor_runs.insert_one(dict(run))
    ts = time.time()
    for it in items:
        main = it["scenarios"][0]
        await db.advisor_fc.insert_one({"id": new_id(), "run_id": run["id"], "kind": kind, "at": run["at"], "ts": ts, "symbol": it["symbol"], "app_symbol": it["app_symbol"],
                                        "price": it["price"], "atr": it["atr"], "dir": main["dir"], "prob": main["prob"], "target": main["target"],
                                        "invalid": main["invalid"], "due_ts": ts + H * 3600 + 300, "status": "pending"})
    return run


async def run_free(F, trigger):
    items = [_item_view(f, free.forecast(f)) for f in F]
    return await _store("free", F, items, trigger)


async def run_paid(F, c, trigger):
    acc = await access()
    cap, mid = await cap_for(c, acc), c["model"]
    base = {"model": mid, "model_name": MODELS[mid][1], "cap": cap}
    prompt, mt = None, None
    for heads in ([True, False] if c["headlines"] else [False]):
        cc = {**c, "headlines": heads}
        prompt = json.dumps({"время_utc": now_iso()[:16], "инструменты": [_compact(f, cc) for f in F]}, ensure_ascii=False, default=str)
        mt, est = _budget(len(SYSTEM) + len(prompt), len(F), mid, cap)
        if mt:
            base["no_headlines"] = c["headlines"] and not heads
            break
    if not mt:
        return await _store("paid", F, [], trigger, **base, cost=0, skipped=f"прогноз дороже лимита: оценка ≈ ${est} при лимите ${cap} — поднимите лимит или выберите быструю модель")
    try:
        text, usage = await asyncio.wait_for(_llm(mid, prompt, mt), 180)
    except Exception as e:  # noqa: BLE001
        log.warning("advisor llm: %s", e)
        return await _store("paid", F, [], trigger, **base, cost=0, error=f"ИИ не ответил: {str(e)[:160]}")
    tin, tout = (usage.input_tokens, usage.output_tokens) if usage else (int((len(SYSTEM) + len(prompt)) / 2.5), len(text) // 2)
    cost = round(tin * MODELS[mid][2] / 1e6 + tout * MODELS[mid][3] / 1e6, 5)
    try:
        overview, items = _parse(text, F)
    except (ValueError, json.JSONDecodeError):
        overview, items = "", []
    byf = {f["symbol"]: f for f in F}
    items = [_item_view(byf[i["symbol"]], i) for i in items]
    err = None if len(items) == len(F) else ("часть инструментов не вошла — ответ ИИ обрезан лимитом стоимости" if items else None)
    err = err if items else ("ответ ИИ обрезан лимитом стоимости — поднимите лимит или выберите быструю модель" if tout >= mt - 5 else "ответ ИИ не разобран — попробуйте другую модель")
    return await _store("paid", F, items, trigger, **base, cost=cost, tokens={"in": tin, "out": tout}, overview=overview, **({"error": err, "raw": text[:4000]} if err else {}))


def _e(x):
    return html.escape(str(x or ""))


def _fmt(x, dg):
    return "—" if x is None else f"{x:.{dg}f}"


def _item_text(it):
    dg = it["digits"]
    out = []
    for p in it["positions"]:
        pnl = f", {p['pnl']:+.2f}" if p.get("pnl") is not None else ""
        r = f"{p['r_now']:+}R" if p.get("r_now") is not None else "—"
        out.append(f"\n<b>{_e(it['symbol'])}</b> {DIR_RU.get(p['direction'], p['direction'])} · {_e(p['strategy'])} · вход {_fmt(p['entry'], dg)} · сейчас {_fmt(it['price'], dg)} ({r}{pnl})")
    out.append(f"➤ <b>{ADV_RU[it['advice']]}</b> — {_e(it['advice_text'])}")
    out.append("Сценарии на 4 ч:")
    for s in it["scenarios"]:
        inv = f" (отмена {_fmt(s['invalid'], dg)})" if s.get("invalid") is not None else ""
        out.append(f"• {s['prob']}% {ARROW[s['dir']]} {_e(s['name'])}{inv}" + (f" — {_e(s['text'])}" if s.get("text") else ""))
    if it.get("why"):
        out.append(f"<i>Почему:</i> {_e(it['why'])}")
    if it.get("news_note"):
        out.append(f"📅 {_e(it['news_note'])}")
    return "\n".join(out)


def run_texts(run, admin, today=None):
    head = f"🧠 <b>ИИ-советник</b> · {_e(run.get('model_name'))}" if run["kind"] == "paid" else "📐 <b>Советник (бесплатный)</b>"
    parts = [f"{head} · {_msk(run['at'])} МСК"]
    if run.get("overview"):
        parts[0] += f"\n<i>{_e(run['overview'])}</i>"
    if run.get("skipped") or run.get("error"):
        parts[0] += f"\n⚠️ {_e(run.get('skipped') or run.get('error'))}"
    parts += [_item_text(it) for it in run["items"]]
    if run["kind"] == "paid" and admin:
        parts.append(f"\n💵 Стоимость сводки ≈ ${run.get('cost') or 0:.4f}" + (f" · сегодня ${today:.3f}" if today is not None else ""))
    msgs, cur = [], ""
    for p in parts:
        if len(cur) + len(p) > 3800:
            msgs.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + p
    return msgs + [cur]


async def _send(run):
    from trades import notify
    acc = await access()
    today = await spent(_day_start()[0]) if run["kind"] == "paid" and acc["admin"] else None
    mid = None
    for t in run_texts(run, acc["admin"], today):
        mid = await notify(t) or mid
    await db.advisor_runs.update_one({"id": run["id"]}, {"$set": {"tg_mid": mid}})


async def _paid_due(c):
    last = await db.advisor_runs.find_one({"kind": "paid", "trigger": "cron", "skipped": {"$exists": False}}, {"_id": 0, "at": 1}, sort=[("at", -1)])
    return not last or datetime.fromisoformat(last["at"]) <= datetime.now(timezone.utc) - timedelta(hours=c["every_h"], minutes=-10)


async def run(trigger="cron", kinds=("free", "paid")):
    c = await config()
    orders = await facts.positions()
    if not orders:
        return {"skipped": "нет открытых сделок MT5"}
    want_free = "free" in kinds and (c["free_on"] or trigger == "manual")
    want_paid = "paid" in kinds and (c["paid_on"] or trigger == "manual") and (await access())["paid"] and (trigger != "cron" or await _paid_due(c))
    if not (want_free or want_paid):
        return {"skipped": "советник выключен или не подключён"}
    F = await facts.build(orders, with_headlines=want_paid and c["headlines"])
    if not F:
        return {"skipped": "нет данных по инструментам (свечи недоступны)"}
    out = {}
    for kind, on in (("free", want_free), ("paid", want_paid)):
        if not on:
            continue
        r = await (run_free(F, trigger) if kind == "free" else run_paid(F, c, trigger))
        if c["tg"]:
            try:
                await _send(r)
            except Exception as e:  # noqa: BLE001
                log.warning("advisor telegram: %s", e)
        out[kind] = r["id"]
    return out


def judge(fc, win):
    p, a = fc["price"], fc["atr"] or fc["price"] * 0.002
    close = win[-1]["c"]
    move = close - p
    hit = inv = False
    if fc["dir"] == "flat":
        hi, lo = max(b["h"] for b in win), min(b["l"] for b in win)
        ok = abs(move) < 0.5 * a and hi - p < a and p - lo < a
        hit = ok
    else:
        up = fc["dir"] == "up"
        for b in win:
            if fc.get("invalid") is not None and ((b["l"] <= fc["invalid"]) if up else (b["h"] >= fc["invalid"])):
                inv = True
                break
            if (b["h"] >= fc["target"]) if up else (b["l"] <= fc["target"]):
                hit = True
                break
        ok = move > 0 if up else move < 0
    return {"dir_ok": bool(ok), "hit": bool(hit), "inv": bool(inv), "close": close, "move_atr": round(move / a, 2)}


async def evaluate_due():
    now = time.time()
    due = await db.advisor_fc.find({"status": "pending", "due_ts": {"$lte": now}}, {"_id": 0}).to_list(1000)
    by = {}
    for x in due:
        by.setdefault(x["app_symbol"], []).append(x)
    n = 0
    for sym, xs in by.items():
        try:
            bars, sec = await facts.h1_bars(sym, 120)
        except Exception as e:  # noqa: BLE001
            log.warning("advisor eval %s: %s", sym, e)
            continue
        end = bars[-1]["t"] + sec if bars else 0
        for fc in xs:
            win = [b for b in bars if b["t"] >= fc["ts"] - sec * 0.25 and b["t"] < fc["ts"] + H * 3600]
            if not win or end < fc["ts"] + H * 3600:
                if now - fc["due_ts"] > 3 * 86400:
                    await db.advisor_fc.update_one({"id": fc["id"]}, {"$set": {"status": "void"}})
                continue
            await db.advisor_fc.update_one({"id": fc["id"]}, {"$set": {"status": "done", "res": judge(fc, win), "checked_at": now_iso()}})
            n += 1
    return n


def _agg(xs):
    done = [x for x in xs if x["status"] == "done"]
    n = len(done)
    pct = lambda k: round(sum(1 for x in done if x["res"][k]) / n * 100) if n else None  # noqa: E731
    return {"n": n, "dir_pct": pct("dir_ok"), "hit_pct": pct("hit"), "pending": sum(1 for x in xs if x["status"] == "pending")}


async def accuracy(since, until=None):
    q = {"at": {"$gte": since, **({"$lt": until} if until else {})}}
    xs = await db.advisor_fc.find(q, {"_id": 0}).to_list(50000)
    fr, pd = [x for x in xs if x["kind"] == "free"], [x for x in xs if x["kind"] == "paid"]
    key = lambda x: (x["symbol"], x["at"][:13])  # noqa: E731
    both = {key(x) for x in fr if x["status"] == "done"} & {key(x) for x in pd if x["status"] == "done"}
    return {"free": _agg(fr), "paid": _agg(pd), "same": {"free": _agg([x for x in fr if key(x) in both]), "paid": _agg([x for x in pd if key(x) in both])}}


def _lead(a):
    f, p = a["same"]["free"], a["same"]["paid"]
    if not f["n"]:
        f, p = a["free"], a["paid"]
    if f["dir_pct"] is None or p["dir_pct"] is None:
        return None
    d = p["dir_pct"] - f["dir_pct"]
    return "ничья" if d == 0 else (f"ИИ-советник (+{d} п.п.)" if d > 0 else f"бесплатный (+{-d} п.п.)")


def daily_text(doc, admin):
    a, w = doc, doc["week"]
    v = lambda m, k: "—" if m[k] is None else f"{m[k]}%"  # noqa: E731
    lines = [f"📊 <b>Советники: точность прогнозов за {doc['day'][8:10]}.{doc['day'][5:7]}</b>",
             f"Проверено прогнозов: ИИ {a['paid']['n']} · бесплатный {a['free']['n']}" + (f" (ещё ждут проверки: {a['paid']['pending'] + a['free']['pending']})" if a['paid']['pending'] + a['free']['pending'] else ""),
             f"Направление за 4 ч: ИИ {v(a['paid'], 'dir_pct')} · бесплатный {v(a['free'], 'dir_pct')}",
             f"Цель раньше отмены: ИИ {v(a['paid'], 'hit_pct')} · бесплатный {v(a['free'], 'hit_pct')}"]
    s = a["same"]
    if s["free"]["n"]:
        lines.append(f"На одних и тех же часах (n={s['free']['n']}): ИИ {v(s['paid'], 'dir_pct')} · бесплатный {v(s['free'], 'dir_pct')}")
    if _lead(a):
        lines.append(f"🏁 Лидер дня: <b>{_lead(a)}</b>")
    lines.append(f"За 7 дней: ИИ {v(w['paid'], 'dir_pct')} (n={w['paid']['n']}) · бесплатный {v(w['free'], 'dir_pct')} (n={w['free']['n']})")
    if admin and doc.get("cost") is not None:
        lines.append(f"💵 ИИ за день ≈ ${doc['cost']:.3f}")
    return "\n".join(lines)


async def daily(force=False):
    from trades import notify
    c = await config()
    await evaluate_due()
    since, day = _day_start()
    a = await accuracy(since)
    if not force and not (a["free"]["n"] + a["paid"]["n"] + a["free"]["pending"] + a["paid"]["pending"]):
        return None
    week = await accuracy((datetime.now(timezone.utc) - timedelta(days=7)).isoformat())
    acc = await access()
    doc = {"day": day, **a, "week": week, "cost": await spent(since), "at": now_iso()}
    if c["tg"]:
        doc["tg_mid"] = await notify(daily_text(doc, acc["admin"]))
    await db.advisor_daily.update_one({"_id": day}, {"$set": doc}, upsert=True)
    return doc


async def hourly(rid=None):
    try:
        await evaluate_due()
    except Exception:  # noqa: BLE001
        log.exception("advisor eval")
    c = await config()
    if (c["free_on"] or c["paid_on"]) and not market_closed():
        await run("cron")


class Cfg(BaseModel):
    free_on: Optional[bool] = None
    paid_on: Optional[bool] = None
    model: Optional[str] = None
    every_h: Optional[Literal[1, 2, 3, 4, 6, 8, 12, 24]] = None
    max_cost: Optional[float] = None
    tg: Optional[bool] = None
    calendar: Optional[bool] = None
    headlines: Optional[bool] = None
    cards: Optional[bool] = None


class RunBody(BaseModel):
    kind: Literal["free", "paid", "both"] = "both"


async def _public():
    import billing
    c, acc, b = await config(), await access(), await billing.cfg()
    since = _day_start()[0]
    return {"config": c, "access": acc, "price_usd": b["advisor_price_usd"], "stars": b["advisor_stars"], "platform_cap": None if acc["admin"] else b["advisor_max_cost"],
            "models": [{"id": k, "name": v[1], "in": v[2], "out": v[3]} for k, v in MODELS.items()], "running": _state["running"],
            "positions": len(await facts.positions()), "market_closed": market_closed(),
            "cost_today": await spent(since) if acc["admin"] else None,
            "cost_30d": await spent((datetime.now(timezone.utc) - timedelta(days=30)).isoformat()) if acc["admin"] else None}


@router.get("")
async def get_state():
    return await _public()


@router.put("/config")
async def put_config(body: Cfg):
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if "model" in patch and patch["model"] not in MODELS:
        raise HTTPException(422, "Неизвестная модель")
    if "max_cost" in patch and not 0.001 <= patch["max_cost"] <= 5:
        raise HTTPException(422, "Лимит стоимости прогноза — от $0.001 до $5")
    if patch.get("paid_on") and not (await access())["paid"]:
        raise HTTPException(409, "ИИ-советник не подключён — оформите его на странице «Подписка»")
    await save_settings({"advisor": {**await config(), **patch}})
    return await _public()


async def _bg(kinds):
    try:
        await run("manual", kinds)
    except Exception:  # noqa: BLE001
        log.exception("advisor manual run")
    finally:
        _state["running"] = False


@router.post("/run")
async def run_now(body: RunBody):
    if _state["running"]:
        raise HTTPException(409, "Сводка уже готовится")
    _state["running"] = True
    kinds = ("free", "paid") if body.kind == "both" else (body.kind,)
    try:
        if "paid" in kinds and not (await access())["paid"]:
            raise HTTPException(409, "ИИ-советник не подключён — оформите его на странице «Подписка»")
        if not await facts.positions():
            raise HTTPException(409, "Нет открытых сделок MT5 — сводка строится по открытым позициям")
    except HTTPException:
        _state["running"] = False
        raise
    ctx = tenant.current.get()

    async def go():
        tenant.current.set(ctx)
        await _bg(kinds)
    asyncio.create_task(go())
    return {"status": "started"}


@router.get("/runs")
async def runs(kind: Optional[Literal["free", "paid"]] = None, limit: int = 20, before: Optional[str] = None):
    q = {**({"kind": kind} if kind else {}), **({"at": {"$lt": before}} if before else {})}
    rows = await db.advisor_runs.find(q, {"_id": 0}).sort("at", -1).limit(min(limit, 100)).to_list(100)
    fcs = {(x["run_id"], x["symbol"]): x for x in await db.advisor_fc.find({"run_id": {"$in": [r["id"] for r in rows]}}, {"_id": 0}).to_list(2000)}
    admin = (await access())["admin"]
    for r in rows:
        if not admin:
            r.pop("cost", None)
            r.pop("tokens", None)
        for it in r["items"]:
            fc = fcs.get((r["id"], it["symbol"]))
            it["check"] = {"status": fc["status"], "res": fc.get("res"), "due_ts": fc["due_ts"]} if fc else None
    return rows


@router.get("/accuracy")
async def get_accuracy():
    await evaluate_due()
    since = _day_start()[0]
    days = await db.advisor_daily.find({}, {"_id": 0}).sort("day", -1).limit(14).to_list(14)
    return {"today": await accuracy(since), "week": await accuracy((datetime.now(timezone.utc) - timedelta(days=7)).isoformat()), "days": days}


@router.post("/daily")
async def daily_now():
    return await daily(force=True)


@router.get("/positions")
async def open_positions():
    """Open MT5 positions / limits for manual closing on the advisor page."""
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "ver": 1}) or {}
    q = {"status": {"$in": ["sent", "placed", "filled"]}, "bybit": {"$ne": True}, "foreign": {"$ne": True}}
    rows = await db.ea_orders.find(q, {"_id": 0, "events": {"$slice": -3}}).sort("created_at", -1).to_list(100)
    busy = {c["oid"] for c in await db.ea_commands.find({"status": {"$in": ["new", "sent"]}}, {"_id": 0, "oid": 1}).to_list(500)}
    for o in rows:
        o["cmd_pending"] = o["oid"] in busy
    return {"ea_ver": int(ea.get("ver") or 0), "partial_ok": int(ea.get("ver") or 0) >= 8, "positions": rows}


@router.get("/news")
async def news_view():
    import advisor_news as news
    syms = list(dict.fromkeys(o.get("app_symbol") or o["symbol"] for o in await facts.positions()))
    cal, heads = await asyncio.gather(asyncio.gather(*(news.calendar(s) for s in syms)), asyncio.gather(*(news.headlines(s) for s in syms)))
    return [{"symbol": s.split(":")[-1], "calendar": c, "headlines": h} for s, c, h in zip(syms, cal, heads)]
