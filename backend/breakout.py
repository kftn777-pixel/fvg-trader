"""Weekly fractal breakout scanner: wick through an unswept W fractal (Williams p2) -> Telegram chart; then first confirmed H4 FVG."""
import asyncio
import logging
import time
from datetime import datetime, timezone
from core import db, get_settings, save_settings, now_iso, PAIRS, PHASE_NAMES
from candles import get_candles
from analysis import fractals, fvgs, atr, market_phase
from engine import engine_params, H4, W1
from tvfeed import fetch_tv
import telegram_client as tg

log = logging.getLogger("breakout")
EXTRA = {
    "OANDA:XAGUSD": "Серебро", "OANDA:WTICOUSD": "Нефть WTI", "OANDA:BCOUSD": "Нефть Brent", "OANDA:NATGASUSD": "Природный газ",
    "OANDA:XCUUSD": "Медь", "OANDA:XPTUSD": "Платина", "OANDA:XPDUSD": "Палладий", "OANDA:SPX500USD": "S&P 500",
    "OANDA:NAS100USD": "Nasdaq 100", "OANDA:US30USD": "Dow Jones 30", "OANDA:US2000USD": "Russell 2000", "OANDA:DE30EUR": "DAX 40",
    "OANDA:UK100GBP": "FTSE 100", "OANDA:JP225USD": "Nikkei 225", "OANDA:HK33HKD": "Hang Seng", "OANDA:FR40EUR": "CAC 40",
    "OANDA:EU50EUR": "Euro Stoxx 50", "OANDA:AU200AUD": "ASX 200", "OANDA:CN50USD": "China A50",
}
DEFAULT_WATCH = PAIRS + list(EXTRA)
FOLLOW_BARS = 30
_lock = asyncio.Lock()
_state = {"running": False, "done": 0, "total": 0}


def label(sym):
    return EXTRA.get(sym) or sym.split(":")[-1]


def fp(p):
    return f"{p:.6g}"


def _dt(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d.%m.%y %H:%M")


async def config():
    s = await get_settings()
    return {"enabled": True, "symbols": DEFAULT_WATCH, **s.get("breakout", {})}


async def save_config(patch):
    cfg = {**(await config()), **patch}
    await save_settings({"breakout": cfg})
    return cfg


async def check_symbol(ticker):
    bars = await fetch_tv(ticker, "W", 3)
    return {"ok": bool(bars), "last": bars[-1]["c"] if bars else None}


def _targets(side_up, price, w, d, highs, lows, exclude_t):
    """Nearest unswept W fractal / W-D FVG in the given direction."""
    cands = []
    if side_up:
        cands += [(f["price"], "W фрактал ↑") for f in highs if not f["swept"] and f["t"] != exclude_t and f["price"] > price]
        cands += [(z["bottom"], f"{tf} FVG") for tf, c in (("W", w), ("D", d)) for z in fvgs(c) if z["bottom"] > price]
        return min(cands) if cands else None
    cands += [(f["price"], "W фрактал ↓") for f in lows if not f["swept"] and f["t"] != exclude_t and f["price"] < price]
    cands += [(z["top"], f"{tf} FVG") for tf, c in (("W", w), ("D", d)) for z in fvgs(c) if z["top"] < price]
    return max(cands) if cands else None


def scenario(side, phase, price, w, d, highs, lows, frac_t):
    up = side == "up"
    cont = phase["phase"] in ("trend", "correction") and phase["bias"] == side
    direction = side if cont else ("down" if up else "up")
    tgt = _targets(direction == "up", price, w, d, highs, lows, frac_t)
    arrow = "вверх ↑" if direction == "up" else "вниз ↓"
    if cont:
        why = f"пробой по направлению {'восходящего' if up else 'нисходящего'} {'тренда' if phase['phase'] == 'trend' else 'движения после коррекции'} — вероятно продолжение"
    elif phase["phase"] == "range":
        why = "пробой границы боковика — вероятен ложный пробой и возврат к противоположной границе"
    elif phase["bias"]:
        why = "пробой против основного направления — вероятен ложный пробой и возврат"
    else:
        why = "фаза не определена — базовый сценарий: ложный пробой и возврат"
    return {"kind": "continuation" if cont else "false_break", "direction": direction, "why": why, "arrow": arrow,
            "target": {"price": tgt[0], "label": tgt[1]} if tgt else None}


def detect(sym, h4, d, w, last_t):
    """Breakouts on closed H4 bars newer than last_t (one per bar & side, the farthest fractal)."""
    highs, lows = fractals(w, 2)
    wk = w[-1]["t"] + W1
    cur = [b for b in h4 if b["t"] >= wk]
    out = []
    for side, frs, hit in (("up", highs, lambda b, p: b["h"] > p), ("down", lows, lambda b, p: b["l"] < p)):
        by_bar = {}
        for f in frs:
            if f["swept"]:
                continue
            b = next((x for x in cur if hit(x, f["price"])), None)
            if b and b["t"] > last_t:
                by_bar.setdefault(b["t"], (b, []))[1].append(f)
        for bt, (b, fs) in by_bar.items():
            f = max(fs, key=lambda x: x["price"]) if side == "up" else min(fs, key=lambda x: x["price"])
            phase = market_phase(w)
            sc = scenario(side, phase, b["c"], w, d, highs, lows, f["t"])
            out.append({"_id": f"{sym}|{side}|{bt}", "symbol": sym, "name": label(sym), "side": side, "bar_t": bt,
                        "bar": b, "level": f["price"], "frac_t": f["t"], "count": len(fs), "phase": phase, **sc})
    return out


def first_fvg(h4, ev, min_size):
    idx = next((i for i, b in enumerate(h4) if b["t"] >= ev["bar_t"]), None)
    if idx is None:
        return None, 0
    for i in range(max(idx, 1) + 1, len(h4)):
        a, m, b = h4[i - 2], h4[i - 1], h4[i]
        if m["t"] < ev["bar_t"]:
            continue
        if b["l"] > a["h"] and b["l"] - a["h"] > min_size:
            return {"dir": "bull", "top": b["l"], "bottom": a["h"], "t": a["t"], "confirmed_t": b["t"]}, len(h4) - idx
        if b["h"] < a["l"] and a["l"] - b["h"] > min_size:
            return {"dir": "bear", "top": a["l"], "bottom": b["h"], "t": a["t"], "confirmed_t": b["t"]}, len(h4) - idx
    return None, len(h4) - idx


def caption(ev):
    up = ev["side"] == "up"
    ph = ev["phase"]
    bias = {"up": " ↑", "down": " ↓"}.get(ph.get("bias"), "")
    t = ev.get("target")
    more = f", +{ev['count'] - 1} ещё" if ev["count"] > 1 else ""
    lines = [f"{'🚀' if up else '🔻'} <b>{ev['name']} · пробой W фрактала {'↑' if up else '↓'}</b>",
             f"Уровень <code>{fp(ev['level'])}</code> (нед. {_dt(ev['frac_t'])[:8]}, p2{more})",
             f"Свеча H4 {_dt(ev['bar_t'])} UTC · {'high' if up else 'low'} <code>{fp(ev['bar']['h'] if up else ev['bar']['l'])}</code> · close <code>{fp(ev['bar']['c'])}</code>",
             f"Фаза: <b>{PHASE_NAMES.get(ph['phase'], ph['phase'])}{bias}</b>",
             f"Направление: <b>{ev['arrow']}</b> — {ev['why']}"]
    if t:
        lines.append(f"Цель: {t['label']} <code>{fp(t['price'])}</code>")
    else:
        lines.append(f"Цель: {'новые максимумы' if ev['direction'] == 'up' else 'новые минимумы'} — неснятых уровней дальше нет")
    lines.append("Жду первый подтверждённый H4 FVG после пробоя.")
    return "\n".join(lines)


def fvg_caption(ev, z):
    agree = (z["dir"] == "bull") == (ev["direction"] == "up")
    return "\n".join([
        f"🧱 <b>{ev['name']} · первый H4 FVG после пробоя</b>",
        f"{'Бычий' if z['dir'] == 'bull' else 'Медвежий'} имбаланс <code>{fp(z['bottom'])}–{fp(z['top'])}</code> · подтверждён {_dt(z['confirmed_t'])} UTC",
        f"{'✅ Подтверждает' if agree else '⚠ Против'} сценарий: {ev['arrow']}",
    ])


async def _send(img, text):
    s = await get_settings()
    chat = s["telegram_chat_id"] if s.get("telegram_enabled") else None
    if not chat:
        return None
    try:
        return await tg.send_photo(chat, img, text)
    except Exception as e:  # noqa: BLE001
        log.warning("breakout telegram: %s", e)
        return None


async def _candles(sym, n_h4=300):
    h4, _ = await get_candles(sym, "H4", n_h4)
    d, _ = await get_candles(sym, "D", 300)
    w, _ = await get_candles(sym, "W", 160)
    return h4, d, w


async def backfill(sym, h4, d, w, P, bars=84):
    """Silent history of the last ~2 weeks of breakouts (no Telegram)."""
    min_size = P["min_fvg_atr"] * atr(h4)
    for i in range(max(len(h4) - bars, 1), len(h4)):
        t = h4[i]["t"]
        wc = [x for x in w if x["t"] + W1 <= t][-160:]
        dc = [x for x in d if x["t"] + 86400 <= t + H4]
        for ev in detect(sym, h4[: i + 1], dc, wc, h4[i - 1]["t"]):
            z, n = first_fvg(h4, ev, min_size)
            ev.update(id=ev["_id"], created_at=now_iso(), backfill=True,
                      status="confirmed" if z else ("expired" if n > FOLLOW_BARS else "watching"), fvg=z)
            await db.breakouts.update_one({"_id": ev["_id"]}, {"$setOnInsert": ev}, upsert=True)


async def scan_symbol(sym, P):
    from charts import render_breakout
    st = await db.breakout_state.find_one({"_id": sym}) or {}
    now = time.time()
    if st.get("last_t") and now < st["last_t"] + 2 * H4:
        return 0
    if st.get("idle_until", 0) > now:
        return 0
    h4, d, w = await _candles(sym)
    if not h4 or len(w) < 20:
        return 0
    if st.get("last_t") == h4[-1]["t"]:
        await db.breakout_state.update_one({"_id": sym}, {"$set": {"idle_until": now + 1800}}, upsert=True)
        return 0
    sent = 0
    if not st.get("last_t"):
        await backfill(sym, h4, d, w, P)
    else:
        for ev in detect(sym, h4, d, w, st["last_t"]):
            if await db.breakouts.find_one({"_id": ev["_id"]}):
                continue
            ev.update(status="watching", created_at=now_iso(), id=ev["_id"])
            await db.breakouts.insert_one(ev)
            img = await asyncio.to_thread(render_breakout, sym, ev["name"], h4, d, w, ev)
            ev["tg_message_id"] = await _send(img, caption(ev))
            await db.breakouts.update_one({"_id": ev["_id"]}, {"$set": {"tg_message_id": ev["tg_message_id"]}})
            sent += 1
    min_size = P["min_fvg_atr"] * atr(h4)
    async for ev in db.breakouts.find({"symbol": sym, "status": "watching"}):
        z, bars = first_fvg(h4, ev, min_size)
        if z:
            img = await asyncio.to_thread(render_breakout, sym, ev["name"], h4, d, w, ev, z)
            mid = await _send(img, fvg_caption(ev, z))
            await db.breakouts.update_one({"_id": ev["_id"]}, {"$set": {"status": "confirmed", "fvg": z, "fvg_at": now_iso(), "fvg_message_id": mid}})
            sent += 1
        elif bars > FOLLOW_BARS:
            await db.breakouts.update_one({"_id": ev["_id"]}, {"$set": {"status": "expired"}})
    await db.breakout_state.update_one({"_id": sym}, {"$set": {"last_t": h4[-1]["t"], "checked_at": now_iso(), "idle_until": 0}}, upsert=True)
    return sent


async def scan(run_id=None):
    cfg = await config()
    if not cfg["enabled"]:
        _state["running"] = False
        return {"status": "disabled"}
    if _lock.locked():
        return {"status": "skipped"}
    async with _lock:
        P = engine_params(await get_settings())
        _state.update(running=True, done=0, total=len(cfg["symbols"]))
        sem, sent, errors = asyncio.Semaphore(3), 0, {}

        async def one(sym):
            nonlocal sent
            async with sem:
                try:
                    sent += await scan_symbol(sym, P)
                except Exception as e:  # noqa: BLE001
                    errors[sym] = str(e)[:200]
                    log.warning("breakout %s: %s", sym, e)
                _state["done"] += 1
        try:
            await asyncio.gather(*(one(x) for x in cfg["symbols"]))
        finally:
            _state["running"] = False
        doc = {"run_id": run_id, "at": now_iso(), "symbols": len(cfg["symbols"]), "sent": sent, "errors": errors}
        await db.breakout_runs.insert_one(dict(doc))
        doc.pop("_id", None)
        return doc


def status():
    return dict(_state)
