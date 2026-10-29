"""Closed-trade review for Telegram + journal: facts of the close, short AI analysis, and one improvement only when a backtest check shows higher total profit."""
import asyncio
import logging
import os
from emergentintegrations.llm.chat import LlmChat, UserMessage, TextDelta
import atsim
import autotrade as at
import prune
import stopopt
import tpcap
import tenant
from core import db, get_settings, now_iso, STRATEGY_NAMES, PHASE_NAMES
from assistant import MODEL
from engine import engine_params
from stats import metrics

log = logging.getLogger("close_review")
OUTCOME = {"tp": "тейк-профит", "sl": "стоп-лосс", "be_close": "безубыток"}
VKEYS = ("buf", "mult", "tp", "trail")


async def app_url():
    c = tenant.current.get()
    u = await tenant._raw().users.find_one({"user_id": c["user_id"]}, {"_id": 0, "app_url": 1}) if c else None
    a = await tenant.admin_user() or {}
    return ((u or {}).get("app_url") or a.get("app_url") or "").rstrip("/")


async def _risk_usd():
    return await atsim.deposit() * (await at.config())["risk_pct"] / 100


async def _combo(tr):
    ts = await db.trades.find({"origin": "engine_bt", "status": "closed", "symbol": tr["symbol"], "strategy": tr["strategy"], "result_r": {"$ne": None}},
                              {"_id": 0, "result_r": 1}).to_list(20000)
    m = metrics([t["result_r"] for t in ts])
    if m["n"] >= 10 and m["total_r"] < 0:
        return {"kind": "block", "key": f"{tr['symbol']}|{tr['strategy']}", "gain_r": round(-m["total_r"], 2),
                "text": f"Отключить связку {tr['symbol']} × {tr['strategy']}: на бэктесте её сделки ({m['n']}) дали {m['total_r']:+.2f}R"}


async def _stop(tr, P):
    run = await db.stop_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])
    rows = ((run or {}).get("strategies") or {}).get(tr["strategy"], {}).get("rows") or []
    if not rows:
        return None
    cur = (P.get("stop") or {}).get(tr["strategy"]) or stopopt.BASE
    now = next((r for r in rows if all(r.get(k) == cur.get(k) for k in VKEYS)), rows[0])
    best = max(rows, key=lambda r: r["all"]["total_r"])
    gain = best["all"]["total_r"] - now["all"]["total_r"]
    if best is now or gain <= 1:
        return None
    return {"kind": "stop", "strategy": tr["strategy"], "variant": {k: best.get(k) for k in VKEYS}, "gain_r": round(gain, 2), "checked_at": run["at"],
            "text": f"Стоп/выход для {tr['strategy']}: «{best['label']}» вместо «{now['label']}» — на бэктесте {best['all']['total_r']:+.1f}R против {now['all']['total_r']:+.1f}R"}


async def _cap(tr):
    run = await db.tpcap_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])
    rows = ((run or {}).get("strategies") or {}).get(tr["strategy"], {}).get("rows") or []
    if not rows:
        return None
    cap = (await tpcap.current()).get(tr["strategy"])
    now = next((r for r in rows if r.get("cap") == cap), rows[0])
    best = max(rows, key=lambda r: r["all"]["total_r"])
    gain = best["all"]["total_r"] - now["all"]["total_r"]
    if best is now or gain <= 1:
        return None
    return {"kind": "cap", "strategy": tr["strategy"], "cap": best["cap"], "gain_r": round(gain, 2), "checked_at": run["at"],
            "text": f"Тейк {tr['strategy']}: «{best['label']}» вместо «{now['label']}» — на бэктесте {best['all']['total_r']:+.1f}R против {now['all']['total_r']:+.1f}R"}


async def advice(tr):
    """The single backtest-verified change with the largest gain in total R (None if nothing beats the current settings)."""
    P = engine_params(await get_settings())
    if f"{tr['symbol']}|{tr['strategy']}" in (P.get("blocked") or []):
        return None
    opts = [x for x in [await _combo(tr), await _stop(tr, P), await _cap(tr)] if x]
    if not opts:
        return None
    best = max(opts, key=lambda x: x["gain_r"])
    return {**best, "gain_usd": round(best["gain_r"] * await _risk_usd(), 2)}


def _p(tr, k):
    from trades import fmt
    return fmt(tr[k], tr["symbol"]) if tr.get(k) is not None else "—"


def _facts(tr, adv):
    oc = OUTCOME.get(tr.get("outcome"), tr.get("outcome"))
    lines = [f"Сделка {tr['symbol']} {STRATEGY_NAMES.get(tr['strategy'], tr['strategy'])} {tr['direction'].upper()}, фаза {PHASE_NAMES.get(tr.get('phase'), tr.get('phase'))}",
             f"Вход {_p(tr, 'entry')} · стоп {_p(tr, 'sl')} · тейк {_p(tr, 'tp')} · R:R 1:{round(tr.get('rr') or 0, 2)}",
             f"Закрыта: {oc} по {_p(tr, 'exit_price')} · итог {round(tr.get('result_r') or 0, 2)}R · безубыток {'был' if tr.get('be') else 'не ставился'}",
             f"Открыта {str(tr.get('setup_time'))[:16]} · закрыта {str(tr.get('closed_time'))[:16]} UTC"]
    lines.append(f"Проверенное на бэктесте улучшение: {adv['text']} (+{adv['gain_r']}R ≈ +{adv['gain_usd']} $)" if adv else "Проверенного улучшения нет: текущие настройки на бэктесте лучше вариантов.")
    return "\n".join(lines)


async def _llm(facts):
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"close-{os.urandom(4).hex()}",
                   system_message="Ты разбираешь закрытые сделки FVG-стратегии. Пиши по-русски, 2–4 коротких предложения, без markdown и списков. "
                                  "Объясни, почему сделка закрылась так. Улучшение упоминай только то, что дано во входных данных, ничего не придумывай.").with_model(*MODEL)
    out = []
    async for ev in chat.stream_message(UserMessage(text=facts)):
        if isinstance(ev, TextDelta):
            out.append(ev.content)
    return "".join(out).strip()


async def build(tr):
    adv = await advice(tr)
    facts = _facts(tr, adv)
    try:
        text = await asyncio.wait_for(_llm(facts), 45)
    except Exception as e:  # noqa: BLE001
        log.warning("close review llm failed: %s", e)
        text = None
    rev = {"text": text, "facts": facts, "advice": adv, "at": now_iso(), "applied": False}
    await db.trades.update_one({"id": tr["id"]}, {"$set": {"close_review": rev}})
    return rev


async def apply(tid):
    tr = await db.trades.find_one({"id": tid}, {"_id": 0, "close_review": 1})
    adv = ((tr or {}).get("close_review") or {}).get("advice")
    if not adv:
        raise LookupError("совета нет")
    if adv["kind"] == "block":
        await prune.heat_set([adv["key"]], True)
    elif adv["kind"] == "stop":
        await stopopt._set_stop(adv["strategy"], adv["variant"])
    else:
        await tpcap.set_cap(adv["strategy"], adv["cap"])
    await db.trades.update_one({"id": tid}, {"$set": {"close_review.applied": True, "close_review.applied_at": now_iso()}})
    return {"ok": True, "advice": adv}


async def telegram_part(tr):
    """Text block + button for the close message."""
    rev = await build(tr)
    a = rev["advice"]
    txt = (f"\n\n🧠 {rev['text']}" if rev["text"] else "") + (f"\n💡 <b>Совет</b> (+{a['gain_r']}R ≈ +{a['gain_usd']} $ на бэктесте): {a['text']}" if a else ("" if rev["text"] else "\n✔ Улучшений, повышающих прибыль на бэктесте, нет"))
    url = await app_url()
    kb = {"inline_keyboard": [[{"text": "📈 Открыть график и разбор", "url": f"{url}/journal?trade={tr['id']}"}]]} if url.startswith("https://") else None
    return txt, kb

