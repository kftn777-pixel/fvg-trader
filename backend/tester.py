"""Strategy tester: a strategy described in words → AI builds a spec from ready blocks (tester_dsl) → test on up to 5 years of history →
metrics, slices, strengths / weaknesses, equity, AI review; trades can be added to the common history as a separate strategy."""
import asyncio
import json
import logging
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

import tester_dsl as dsl
from core import db, get_settings, new_id, now_iso, pip_size
from stats import metrics
from tenant import PerUser

log = logging.getLogger("tester")
MODEL = ("anthropic", "claude-sonnet-5-5")
GRAN = {"H1": "H1", "H4": "H4", "D1": "D", "W1": "W"}
PER_YEAR = {"H1": 6300, "H4": 1600, "D1": 270, "W1": 53}
WARMUP = 300
CACHE_S = 6 * 3600
CRYPTO = {"BTCUSDT": "BINANCE:BTCUSDT", "ETHUSDT": "BINANCE:ETHUSDT", "SOLUSDT": "BINANCE:SOLUSDT", "XRPUSDT": "BINANCE:XRPUSDT",
          "BNBUSDT": "BINANCE:BNBUSDT", "DOGEUSDT": "BINANCE:DOGEUSDT"}
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
CHART_BARS = 6000
OUTCOME_RU = {"tp": "тейк", "sl": "стоп", "be": "безубыток", "exit": "выход по условию", "time": "выход по времени", "open": "открыта на конец истории"}
_jobs = PerUser({})


def tv_symbol(sym):
    import instruments
    return CRYPTO.get(sym) or instruments.tv(sym)


async def universe():
    import instruments
    s = await get_settings()
    out = [{"symbol": p, "group": instruments.group(p) if hasattr(instruments, "group") else "forex"} for p in s["base_pairs"]]
    out += [{"symbol": b, "group": k} for k, g in instruments.GROUPS.items() for b in g["items"]]
    out += [{"symbol": c, "group": "crypto"} for c in CRYPTO]
    return out


async def candles(sym, tf, years):
    """Closed bars for `years` (+ warm-up), TradingView; cached 6 h. Returns what the feed has (H4 ≈ 4 y, H1 ≈ 1 y)."""
    from tvfeed import fetch_tv
    need = int(years * PER_YEAR[tf] * (1.6 if sym in CRYPTO else 1)) + WARMUP
    k = f"{tv_symbol(sym)}:{tf}"
    c = await db.tester_candles.find_one({"_id": k})
    if c and c["fetched"] + CACHE_S > time.time() and (len(c["candles"]) >= need or c.get("maxed")):
        return c["candles"]
    data = await fetch_tv(tv_symbol(sym), GRAN[tf], min(need, 20000))
    await db.tester_candles.replace_one({"_id": k}, {"_id": k, "candles": data, "fetched": time.time(), "maxed": len(data) < min(need, 20000)}, upsert=True)
    return data


# ---------- AI ----------
SCHEMA = """Ты переводишь описание торговой стратегии на русском в JSON-спецификацию тестера. Используй ТОЛЬКО эти блоки.
{
 "name": "короткое имя", "summary": "1–2 предложения: что делает стратегия",
 "timeframe": "H1" | "H4" | "D1",
 "sides": "long" | "short" | "both",
 "long": [условие, ...], "short": [условие, ...],          // все условия на закрытии бара должны выполниться
 "exit_long": [условие, ...], "exit_short": [условие, ...],  // необязательно: выход по закрытию бара
 "entry": {"type": "market"} | {"type": "limit", "offset_atr": 0.5, "expire_bars": 5} | {"type": "limit", "at": операнд, "expire_bars": 5},
 "stop": {"type": "atr", "mult": 1.5} | {"type": "swing", "lookback": 10, "buffer_atr": 0.1} | {"type": "fractal", "period": 2, "buffer_atr": 0.1} | {"type": "pct", "value": 1.0},
 "target": {"type": "rr", "value": 2} | {"type": "atr", "mult": 3} | {"type": "swing", "lookback": 20, "fallback_rr": 2} | {"type": "none"},
 "max_bars": 0, "breakeven_r": 0, "trail_atr": 0,          // 0 = выключено
 "hours_utc": [0, 24], "weekdays": [0,1,2,3,4]             // фильтры по времени открытия бара (0 = понедельник)
}
условие = {"a": операнд, "op": ">"|"<"|">="|"<="|"crosses_above"|"crosses_below", "b": операнд}
        или {"pattern": "bull_fvg"|"bear_fvg"|"bull_engulfing"|"bear_engulfing"|"pin_bull"|"pin_bear"|"inside_bar"|"outside_bar"|"candle_bull"|"candle_bear"|
             "fractal_break_up"|"fractal_break_down"|"breakout_up"|"breakout_down", "period": n, "min_atr": x, "tf": "D1"|"W1", "shift": k}
операнд = {"src": "close"|"open"|"high"|"low"|"ema"|"sma"|"rsi"|"atr"|"highest"|"lowest"|"bb_upper"|"bb_lower"|"bb_mid"|"macd"|"macd_signal"|"macd_hist"|
           "stoch_k"|"stoch_d"|"adx"|"body"|"range"|"value", "period": n, "shift": k (баров назад), "tf": "D1"|"W1" (старший таймфрейм, только закрытые бары),
           "mult": m, "plus_atr": x (прибавить x×ATR14), "dev": 2 (для bb), "fast": 12, "slow": 26, "signal": 9 (для macd), "value": число (для src=value)}
Паттерны: bull_fvg/bear_fvg — гэп между high[i-2] и low[i] (min_atr — мин. размер в ATR); fractal_break_* — закрытие за последним подтверждённым фракталом
(period); breakout_* — закрытие выше максимума / ниже минимума N баров (period); pin_* — пин-бар; candle_bull/bear — цвет свечи (можно с tf).
Если в описании есть то, чего нет в блоках, — подбери ближайшее и объясни в notes. Не выдумывай блоки.
Ответ — только JSON: {"spec": {...}, "notes": "что упрощено или не удалось выразить, по-русски"}"""

REVIEW = """Ты — аналитик торговых стратегий. По цифрам бэктеста дай полную картину по-русски, без воды и без выдумок — только из данных.
Разделы: «Итог» (2–3 предложения), «Сильные стороны» (3–5 пунктов с цифрами), «Слабые стороны» (3–5 пунктов с цифрами), «Что улучшить» (3 конкретных
изменения правил, которые можно проверить в тестере). Пиши кратко, обычным текстом с пунктами «• »."""


async def _llm(system, text, sid):
    from emergentintegrations.llm.chat import LlmChat, StreamDone, TextDelta, UserMessage
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=sid, system_message=system).with_model(*MODEL).with_params(max_tokens=4000)
    out = []
    async for ev in chat.stream_message(UserMessage(text=text)):
        if isinstance(ev, TextDelta):
            out.append(ev.content)
        elif isinstance(ev, StreamDone):
            break
    return "".join(out)


def _json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise dsl.SpecError("ИИ не вернул JSON")
    return json.loads(m.group(0))


async def build_spec(prompt, base=None):
    """Words → validated spec. With `base` — refine the current spec by the new words. One retry with the validation error."""
    text = prompt if not base else f"Текущая спецификация:\n{json.dumps(base, ensure_ascii=False)}\n\nИзмени её по просьбе: {prompt}"
    err = None
    for _ in range(2):
        raw = await _llm(SCHEMA, text if not err else f"{text}\n\nПрошлый ответ не прошёл проверку: {err}. Исправь.", f"tester-{new_id()}")
        try:
            d = _json(raw)
            return dsl.validate(d.get("spec") or d), str(d.get("notes") or "")[:800]
        except (dsl.SpecError, ValueError, json.JSONDecodeError) as e:
            err = str(e)
    raise dsl.SpecError(f"не удалось собрать стратегию: {err}")


# ---------- describe ----------
SRC_RU = {"close": "закрытие", "open": "открытие", "high": "максимум", "low": "минимум", "ema": "EMA", "sma": "SMA", "rsi": "RSI", "atr": "ATR",
          "highest": "макс. за", "lowest": "мин. за", "bb_upper": "верх Боллинджера", "bb_lower": "низ Боллинджера", "bb_mid": "середина Боллинджера",
          "macd": "MACD", "macd_signal": "сигнальная MACD", "macd_hist": "гистограмма MACD", "stoch_k": "Stoch %K", "stoch_d": "Stoch %D", "adx": "ADX",
          "body": "тело свечи", "range": "размер свечи"}
OP_RU = {">": ">", "<": "<", ">=": "≥", "<=": "≤", "crosses_above": "пересекает снизу вверх", "crosses_below": "пересекает сверху вниз"}
PAT_RU = {"bull_fvg": "бычий FVG", "bear_fvg": "медвежий FVG", "bull_engulfing": "бычье поглощение", "bear_engulfing": "медвежье поглощение",
          "pin_bull": "бычий пин-бар", "pin_bear": "медвежий пин-бар", "inside_bar": "внутренний бар", "outside_bar": "внешний бар",
          "candle_bull": "бычья свеча", "candle_bear": "медвежья свеча", "fractal_break_up": "пробой фрактала вверх",
          "fractal_break_down": "пробой фрактала вниз", "breakout_up": "пробой максимума", "breakout_down": "пробой минимума"}


def _op(o):
    if o["src"] == "value":
        return f"{o['value']:g}"
    per = f"({o.get('period') or 14})" if o["src"] in ("ema", "sma", "rsi", "atr", "highest", "lowest", "bb_upper", "bb_lower", "bb_mid", "stoch_k", "stoch_d", "adx") else ""
    s = f"{SRC_RU[o['src']]}{per}" + (f" {o['tf']}" if o.get("tf") else "") + (f" [{o['shift']} бар. назад]" if o.get("shift") else "")
    s = f"{s}×{o['mult']:g}" if o.get("mult") not in (None, 1) else s
    return f"{s} {'+' if o['plus_atr'] > 0 else '−'} {abs(o['plus_atr']):g}×ATR" if o.get("plus_atr") else s


def _cond(c):
    if "pattern" in c:
        return PAT_RU[c["pattern"]] + (f" ({c['period']})" if c.get("period") else "") + (f" на {c['tf']}" if c.get("tf") else "") + \
            (f", {c['shift']} бар. назад" if c.get("shift") else "")
    return f"{_op(c['a'])} {OP_RU[c['op']]} {_op(c['b'])}"


def describe(s):
    st, tg, en = s["stop"], s["target"], s["entry"]
    out = [f"Таймфрейм {s['timeframe']}, направление: {dict(long='только лонг', short='только шорт', both='лонг и шорт')[s['sides']]}"]
    if s["sides"] != "short":
        out.append("Лонг, когда: " + "; ".join(_cond(c) for c in s["long"]))
    if s["sides"] != "long":
        out.append("Шорт, когда: " + "; ".join(_cond(c) for c in s["short"]))
    out.append("Вход: " + ("по рынку на закрытии бара" if en["type"] == "market" else
                           (f"лимит по {_op(en['at'])}" if en.get("at") else f"лимит на {en.get('offset_atr', 0.5):g}×ATR от закрытия") + f", ждёт {en.get('expire_bars', 5)} бар."))
    out.append("Стоп: " + {"atr": f"{st.get('mult', 1.5):g}×ATR", "pct": f"{st.get('value', 1):g}% от входа",
                           "swing": f"за экстремумом {st.get('lookback', 10)} баров + {st.get('buffer_atr', 0):g}×ATR",
                           "fractal": f"за последним фракталом ({st.get('period', 2)}) + {st.get('buffer_atr', 0):g}×ATR"}[st["type"]])
    out.append("Цель: " + {"rr": f"{tg.get('value', 2):g}R", "atr": f"{tg.get('mult', 3):g}×ATR", "none": "без тейка (выход по условиям / времени / стопу)",
                           "swing": f"экстремум {tg.get('lookback', 20)} баров (иначе {tg.get('fallback_rr', 2):g}R)"}[tg["type"]])
    if s["exit_long"] or s["exit_short"]:
        out.append("Выход: " + "; ".join([f"лонг — {_cond(c)}" for c in s["exit_long"]] + [f"шорт — {_cond(c)}" for c in s["exit_short"]]))
    extra = [f"выход через {s['max_bars']} бар." if s["max_bars"] else "", f"безубыток при {s['breakeven_r']:g}R" if s["breakeven_r"] else "",
             f"трейлинг {s['trail_atr']:g}×ATR" if s["trail_atr"] else "",
             f"часы {s['hours_utc'][0]}–{s['hours_utc'][1]} UTC" if s["hours_utc"] != [0, 24] else "",
             "дни: " + ", ".join(WEEKDAYS[d] for d in s["weekdays"]) if len(s["weekdays"]) < 7 else ""]
    if any(extra):
        out.append("Также: " + ", ".join(x for x in extra if x))
    return out


# ---------- strategies ----------
async def create(prompt, name=None):
    sid = new_id()
    doc = {"id": sid, "name": name or "Новая стратегия", "prompt": prompt, "spec": None, "rules": [], "notes": "", "status": "building",
           "error": None, "created_at": now_iso(), "updated_at": now_iso(), "history": [{"at": now_iso(), "prompt": prompt}]}
    await db.tester_strategies.insert_one(dict(doc))
    asyncio.create_task(_build(sid, prompt, None))
    return doc


async def refine(sid, prompt):
    s = await db.tester_strategies.find_one({"id": sid}, {"_id": 0})
    if not s:
        raise ValueError("стратегия не найдена")
    await db.tester_strategies.update_one({"id": sid}, {"$set": {"status": "building", "error": None}, "$push": {"history": {"at": now_iso(), "prompt": prompt}}})
    asyncio.create_task(_build(sid, prompt, s.get("spec")))


async def _build(sid, prompt, base):
    try:
        spec, notes = await build_spec(prompt, base)
        await db.tester_strategies.update_one({"id": sid}, {"$set": {"spec": spec, "rules": describe(spec), "notes": notes, "status": "ready",
                                                                    "name": spec["name"], "updated_at": now_iso()}})
    except Exception as e:  # noqa: BLE001
        log.warning("tester build: %s", e)
        await db.tester_strategies.update_one({"id": sid}, {"$set": {"status": "error", "error": str(e)[:300]}})


async def set_spec(sid, spec):
    spec = dsl.validate(spec)
    await db.tester_strategies.update_one({"id": sid}, {"$set": {"spec": spec, "rules": describe(spec), "status": "ready", "error": None,
                                                                "name": spec["name"], "updated_at": now_iso()}})


# ---------- runs ----------
def _start_t(years):
    return int(time.time() - years * 365.25 * 86400)


async def run(sid, symbols, years, tf=None):
    s = await db.tester_strategies.find_one({"id": sid}, {"_id": 0})
    if not s or not s.get("spec"):
        raise ValueError("стратегия ещё не собрана")
    if _jobs.get(sid) and not _jobs[sid].done():
        raise ValueError("тест этой стратегии уже идёт")
    spec = {**s["spec"], **({"timeframe": tf} if tf else {})}
    rid = new_id()
    await db.tester_runs.insert_one({"id": rid, "strategy_id": sid, "name": s["name"], "spec": spec, "symbols": symbols, "years": years,
                                     "status": "running", "progress": 0, "stage": "загрузка истории", "created_at": now_iso(), "in_history": False})
    _jobs[sid] = asyncio.create_task(_run(rid, spec, symbols, years))
    return rid


async def _ctx(sym, spec, years):
    tf = spec["timeframe"]
    base = dsl.Series(await candles(sym, tf, years), tf)
    htf = {t: dsl.Series(await candles(sym, t, years), t) for t in dsl.htf_needed(spec)}
    return dsl.Ctx(base, htf)


async def _run(rid, spec, symbols, years):
    start, trades, cover = _start_t(years), [], {}
    try:
        P = (await get_settings()).get("engine") or {}
        for n, sym in enumerate(symbols):
            await db.tester_runs.update_one({"id": rid}, {"$set": {"progress": round(100 * n / len(symbols)), "stage": f"{sym} ({n + 1}/{len(symbols)})"}})
            try:
                ctx = await _ctx(sym, spec, years)
            except Exception as e:  # noqa: BLE001
                cover[sym] = {"error": str(e)[:120]}
                continue
            if ctx.b.n < 60:
                cover[sym] = {"error": "мало истории"}
                continue
            spread = float(P.get("spread_pips", 1.2)) * pip_size(sym)
            tr = await asyncio.to_thread(dsl.simulate, spec, ctx, start, spread)
            first = int(ctx.b.t[np.searchsorted(ctx.b.t, start)]) if ctx.b.t[-1] >= start else None
            n_open = sum(t["outcome"] == "open" for t in tr)
            cover[sym] = {"from": first, "to": int(ctx.b.t[-1]), "bars": int((ctx.b.t >= start).sum()), "trades": len(tr) - n_open, "open": n_open}
            trades += [{**t, "symbol": sym} for t in tr]
        res = analyze(trades, spec)
        res["coverage"] = cover
        compact = [{k: t[k] for k in ("symbol", "direction", "signal_t", "entry_t", "exit_t", "entry", "sl", "tp", "exit", "r", "outcome", "bars", "rr")}
                   for t in sorted(trades, key=lambda x: x["entry_t"])]
        await db.tester_runs.update_one({"id": rid}, {"$set": {"status": "done", "progress": 100, "stage": "", "result": res, "trades": compact,
                                                              "finished_at": now_iso()}})
        asyncio.create_task(_review(rid, spec, res))
    except Exception as e:  # noqa: BLE001
        log.exception("tester run")
        await db.tester_runs.update_one({"id": rid}, {"$set": {"status": "error", "error": str(e)[:300], "stage": ""}})


def _dd(rs):
    eq = np.cumsum(rs)
    return round(float((np.maximum.accumulate(np.concatenate([[0], eq]))[1:] - eq).max()), 2) if len(rs) else 0


def _streak(rs):
    best = cur = 0
    for r in rs:
        cur = cur + 1 if r < -0.05 else 0
        best = max(best, cur)
    return best


def _slices(trades, keyf):
    g = defaultdict(list)
    for t in trades:
        g[keyf(t)].append(t["r"])
    return [{"key": k, **metrics(v)} for k, v in sorted(g.items(), key=lambda x: str(x[0]))]


def analyze(trades, spec):
    trades = [t for t in trades if t["outcome"] != "open"]
    ts = sorted(trades, key=lambda t: t["exit_t"])
    rs = [t["r"] for t in ts]
    m = {**metrics(rs), "max_dd": _dd(rs), "loss_streak": _streak(rs), "avg_bars": round(float(np.mean([t["bars"] for t in ts])), 1) if ts else 0}
    dt = lambda x: datetime.fromtimestamp(x, timezone.utc)  # noqa: E731
    eq, step = np.cumsum(rs), max(1, len(ts) // 400)
    equity = [{"t": ts[i]["exit_t"], "r": round(float(eq[i]), 2)} for i in range(0, len(ts), step)] + ([{"t": ts[-1]["exit_t"], "r": round(float(eq[-1]), 2)}] if ts else [])
    sl = {"symbol": _slices(ts, lambda t: t["symbol"]), "direction": _slices(ts, lambda t: "лонг" if t["direction"] == "long" else "шорт"),
          "year": _slices(ts, lambda t: str(dt(t["entry_t"]).year)), "weekday": _slices(ts, lambda t: WEEKDAYS[dt(t["signal_t"]).weekday()]),
          "outcome": _slices(ts, lambda t: OUTCOME_RU[t["outcome"]])}
    if spec["timeframe"] != "D1":
        sl["hour"] = _slices(ts, lambda t: f"{dt(t['signal_t']).hour:02d}:00")
    hist = np.histogram(np.clip(rs, -3, 6), bins=np.arange(-3, 6.5, 0.5))[0].tolist() if rs else []
    return {"metrics": m, "equity": equity, "slices": sl, "hist": {"from": -3, "step": 0.5, "counts": hist}, **_sides(sl, len(ts))}


SLICE_RU = {"symbol": "пара", "direction": "направление", "year": "год", "weekday": "день", "hour": "час", "outcome": "исход"}


def _sides(sl, n):
    """Strengths / weaknesses: slices with a meaningful sample, by expectancy."""
    mn = max(8, int(n * 0.03))
    rows = [{"slice": SLICE_RU[k], **r} for k, v in sl.items() if k != "outcome" for r in v if r["n"] >= mn]
    good = sorted([r for r in rows if r["expectancy"] > 0], key=lambda r: -r["total_r"])[:6]
    bad = sorted([r for r in rows if r["expectancy"] < 0], key=lambda r: r["total_r"])[:6]
    return {"strengths": good, "weaknesses": bad}


async def _review(rid, spec, res):
    try:
        m = res["metrics"]
        brief = {"rules": describe(spec), "metrics": m, "strengths": res["strengths"], "weaknesses": res["weaknesses"],
                 "by_year": res["slices"]["year"], "by_direction": res["slices"]["direction"], "outcomes": res["slices"]["outcome"]}
        text = await _llm(REVIEW, json.dumps(brief, ensure_ascii=False, default=str), f"tester-review-{rid}") if m["n"] else "Сделок нет — условия ни разу не совпали."
        await db.tester_runs.update_one({"id": rid}, {"$set": {"review": text.strip()}})
    except Exception as e:  # noqa: BLE001
        log.warning("tester review: %s", e)
        await db.tester_runs.update_one({"id": rid}, {"$set": {"review_error": str(e)[:200]}})


async def chart(rid, sym):
    r = await db.tester_runs.find_one({"id": rid}, {"_id": 0, "spec": 1, "years": 1, "trades": 1})
    if not r:
        return None
    bars = await candles(sym, r["spec"]["timeframe"], r["years"])
    start = _start_t(r["years"])
    bars = [b for b in bars if b["t"] >= start][-CHART_BARS:]
    return {"candles": bars, "trades": [t for t in r["trades"] if t["symbol"] == sym], "cut": bool(bars) and bars[0]["t"] > start + 86400 * 7}


# ---------- live signals → Bybit testnet ----------
async def live_ctx(sym, spec):
    from tvfeed import fetch_tv
    tf = spec["timeframe"]
    base = dsl.Series(await fetch_tv(tv_symbol(sym), GRAN[tf], 600), tf)
    htf = {t: dsl.Series(await fetch_tv(tv_symbol(sym), GRAN[t], 400), t) for t in dsl.htf_needed(spec)}
    return dsl.Ctx(base, htf)


async def _live_one(s, sym, testnet):
    spec, sid = s["spec"], s["id"]
    ctx = await live_ctx(sym, spec)
    if ctx.b.n < 60:
        return
    i = ctx.b.n - 1
    lg, sh, xl, xs = dsl.signals(spec, ctx, 0)
    o = await db.tn_orders.find_one({"source": "tester", "strategy_id": sid, "app_symbol": sym, "status": {"$in": testnet.ACTIVE}}, {"_id": 0})
    if o:
        since = int((ctx.b.t > o["signal_t"]).sum())
        if o["status"] == "filled" and ((xl if o["direction"] == "long" else xs)[i] or (spec["max_bars"] and since >= spec["max_bars"])):
            await testnet.exit_ref("tester", o["ref"], "выход по правилу стратегии")
        elif o["status"] in ("queued", "placed") and o["type"] == "limit" and since >= int(spec["entry"].get("expire_bars") or 5):
            await testnet.exit_ref("tester", o["ref"], "лимитка не исполнена вовремя")
        return
    if not (lg[i] or sh[i]):
        return
    d, ent = (1 if lg[i] else -1), spec["entry"]
    e = float(ctx.b.c[i])
    if ent["type"] == "limit":
        e = float(ctx.operand(ent["at"])[i]) if ent.get("at") else e - d * float(ent.get("offset_atr") or 0.5) * float(ctx.b.atr()[i])
    sl = dsl._stop(spec, ctx, i, d, e)
    if sl is None or (e - sl) * d <= 0:
        return
    tp = dsl._target(spec, ctx, i, d, e, abs(e - sl))
    be = e + d * spec["breakeven_r"] * abs(e - sl) if spec["breakeven_r"] else 0
    await testnet.enqueue("tester", f"{sid}|{sym}|{int(ctx.b.t[i])}", s["name"], sym, "long" if d == 1 else "short", ent["type"], e, float(sl),
                          None if tp is None else float(tp), be, {"strategy_id": sid, "signal_t": int(ctx.b.t[i])})


async def live_tick():
    """From the 15-min engine cron: strategies switched on for the testnet are evaluated on the last closed bar of their symbols."""
    import testnet
    c = await testnet.config()
    if not testnet._on(c, "tester"):
        return
    for sid in c["strategies"]:
        s = await db.tester_strategies.find_one({"id": sid}, {"_id": 0})
        if not s or not s.get("spec"):
            continue
        run = await db.tester_runs.find_one({"strategy_id": sid, "status": "done"}, {"symbols": 1}, sort=[("created_at", -1)])
        for sym in s.get("live_symbols") or (run or {}).get("symbols") or []:
            try:
                await _live_one(s, sym, testnet)
            except Exception as e:  # noqa: BLE001
                log.info("tester live %s %s: %s", s["name"], sym, e)


# ---------- common history ----------
def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def strategy_key(name, rid):
    return "T:" + (re.sub(r"[^\wА-Яа-я]+", "", name)[:10] or rid[:6])


async def to_history(rid):
    r = await db.tester_runs.find_one_and_update({"id": rid, "status": "done", "in_history": {"$ne": True}, "adding": {"$ne": True}},
                                                 {"$set": {"adding": True}}, projection={"_id": 0})
    if not r:
        cur = await db.tester_runs.find_one({"id": rid}, {"_id": 0, "status": 1, "in_history": 1, "history_n": 1})
        if not cur or cur["status"] != "done":
            raise ValueError("тест не завершён")
        if cur.get("in_history"):
            return cur["history_n"]
        raise ValueError("сделки уже добавляются — подождите секунду")
    st = strategy_key(r["name"], rid)
    docs = []
    for t in r["trades"]:
        if t["outcome"] == "open":
            continue
        docs.append({"id": new_id(), "key": f"tester|{rid}|{t['symbol']}|{t['signal_t']}|{t['direction']}", "symbol": t["symbol"], "strategy": st,
                     "direction": t["direction"], "order_type": "market", "entry": t["entry"], "sl": t["sl"], "sl_initial": t["sl"], "tp": t["tp"] or t["exit"],
                     "rr": t["rr"] or 0, "risk_pct": 1.0, "phase": "undefined", "phase_bias": None, "spread": 0, "target_type": "fixed", "tight": False,
                     "checklist": {}, "source": "tester", "origin": "tester", "setup_bar": t["signal_t"] * 1000, "setup_time": _iso(t["signal_t"]),
                     "created_at": now_iso(), "closed_time": _iso(t["exit_t"]), "close_t": t["exit_t"], "fill_t": t["entry_t"], "status": "closed",
                     "be": t["outcome"] == "be", "result_r": t["r"], "exit_price": t["exit"], "outcome": "tp" if t["outcome"] == "tp" else "sl" if t["outcome"] in ("sl", "be") else "exit",
                     "events": [], "user_decision": None, "user_result_r": None, "charts_status": "none", "tg_message_id": None,
                     "tester_run_id": rid, "tester_strategy_id": r["strategy_id"], "strategy_name": r["name"]})
    try:
        if docs:
            await db.trades.insert_many(docs)
    finally:
        await db.tester_runs.update_one({"id": rid}, {"$set": {"in_history": bool(docs), "history_n": len(docs), "history_strategy": st, "adding": False}})
    return len(docs)


async def from_history(rid):
    n = (await db.trades.delete_many({"tester_run_id": rid})).deleted_count
    await db.tester_runs.update_one({"id": rid}, {"$set": {"in_history": False, "history_n": 0}})
    return n
