"""Position cards in Telegram: one card per open position (MT5 / Bybit), sent when it opens and refreshed in place every hour —
self-analysis group with the odds to reach the take / the early exit (+ hit rate of these forecasts on history), the early exit
point with the expected income, the cancel point, a stop at −10 % of the profit and a link to the chart with the reasons of the
entry. Buttons: early exit grid / cancel order / profit stop (each with «Не принимать»), reversal by 180° (with confirmation). Emergency
messages (each type at most once per 15 min): high / medium impact news within the hour, a sharp move (hourly move above the 99th
percentile of the instrument's H1 history, a warning above the 95th against the position), an opposite H4 FVG ≥ 2× the entry
imbalance (forming → warning, closed → reversal button)."""
import asyncio
import html
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import posexec as px
import posodds
import tenant
from analysis import atr, nearest_w_fractals
from core import STRATEGY_NAMES, db, now_iso

log = logging.getLogger("poscard")
router = APIRouter(prefix="/api/poscard")
MSK = timezone(timedelta(hours=3))
H4 = 14400
EVERY_S, REFRESH_S, MOVE_ATR, WARN_ATR, NEWS_MIN, ALERT_GAP_S = 300, 3600, 1.0, 0.6, 60, 900
MOVE_Q, WARN_Q, MOVE_BARS, MOVE_TTL = 0.99, 0.95, 1500, 86400
NEWS_IMP = {"high": "важная", "medium": "средней важности"}
_thr = {}
BIG_K, BIG_MIN, BIG_NONE, REV_BARS = 2.0, 0.5, 1.0, 3
EARLY_F = (0.90, 0.94, 0.98, 1.02, 1.06, 1.10)
DIR_RU = {"long": "лонг", "short": "шорт"}
Q_OPEN = {"status": "filled", "source": {"$ne": "test"}, "foreign": {"$ne": True}}
STATE = ("early", "sl_mode", "lock_done", "rev_done", "rev_ask", "cancel_off")


def _e(x):
    return html.escape(str(x if x is not None else ""))


def _f(x, dg):
    return "—" if x is None else f"{x:.{dg}f}"


def _pct(p):
    return "—" if p is None else f"{round(100 * p)}%"


async def enabled():
    import advisor
    c = await advisor.config()
    return c.get("cards", True)


async def _trade_of(o):
    if o["source"] == "main":
        t = await db.trades.find_one({"id": o["ref"]}, {"_id": 0, "strategy": 1, "setup_bar": 1, "sl": 1, "tp": 1, "origin": 1}) or {}
        return {"st": t.get("strategy") or o.get("kind") or "S3", "setup_t": int(t.get("setup_bar") or 0) // 1000 or None, "sl0": t.get("sl"), "tp0": t.get("tp")}
    e = await db.breakouts.find_one({"id": o["ref"]}, {"_id": 0, "trade": 1}) or {}
    tr = e.get("trade") or {}
    return {"st": "BO", "setup_t": None, "sl0": tr.get("sl"), "tp0": tr.get("tp")}


async def _per_r(o, risk, r_now):
    if o.get("bybit"):
        return (o.get("lots") or 0) * risk * (o.get("ratio") or 1.0) or None
    if o.get("float_pnl") is not None and abs(r_now) >= 0.15:
        return abs(o["float_pnl"] / r_now)
    d = await db.mt5_symbols.find_one({"_id": o.get("symbol")}, {"tick_value": 1, "tick_size": 1}) or {}
    return risk / d["tick_size"] * d["tick_value"] * o["lots"] if d.get("tick_size") and d.get("tick_value") and o.get("lots") else None


async def _bars(sym):
    from candles import get_candles
    h4 = sorted((await asyncio.wait_for(get_candles(sym, "H4", 300), 60))[0], key=lambda b: b["t"])
    now = time.time()
    return [b for b in h4 if b["t"] + H4 <= now], h4


_ib = {}
_rev = {}
REV_EVERY, REV_TG, REV_STEP = 600, 60, 5


async def reversal(key, closed, seq, setup_t, direction, kd, st, base, r_now):
    """Opposite imbalances after the entry, whether one is stronger than the entry imbalance and the reversal probability now (re-counted every 10 min)."""
    opps = [x[2] for x in seq if x[1] < 0]
    if not opps:
        return {"opp_now": False}
    ref = posodds.ref_imbalance(closed, setup_t, direction) if setup_t else None
    strong = bool(ref and max(opps) > ref)
    hit = _rev.get(key)
    if not hit or time.time() - hit[0] >= REV_EVERY or hit[2] != strong:
        hit = (time.time(), await posodds.rev_now(kd, st, base, strong, r_now), strong)
        _rev[key] = hit
    p = hit[1]
    return {"opp_now": True, "opp_max": round(max(opps), 2), "opp_n": len(opps), "ref_ib": ref, "strong": strong,
            "rev_now": {**p, "at": datetime.fromtimestamp(hit[0], timezone.utc).isoformat()} if p else None}


async def row_odds(r, price, o=None, usd_r=None):
    """Advisor numbers for one Terminal row (open or limit): chance of the take, of the early exit, the exit in R and $."""
    import autotrade as at
    from tagdrill import kind_of
    entry, sl0, tp0 = r.get("entry"), r.get("sl0") or r.get("sl"), r.get("tp")
    risk = abs((entry or 0) - (sl0 or 0))
    if not risk:
        return None
    sg = 1 if r["direction"] == "long" else -1
    r_now = round(sg * (price - entry) / risk, 2) if price is not None and r.get("status") != "pending" else 0.0
    rr = round(abs(tp0 - entry) / risk, 2) if tp0 else None
    st, setup_t = r["strategy"], int(r.get("setup_bar") or 0) // 1000
    try:
        closed = (await _bars(r["symbol"]))[0]
        if r["id"] not in _ib:
            _ib[r["id"]] = posodds.entry_imbalance(closed, setup_t, r["direction"]) if setup_t and st in ("S1", "S2", "S3") else None
    except Exception:  # noqa: BLE001
        return None
    od = await posodds.odds(kind_of(r["symbol"]), st, _ib[r["id"]], at._base(r["symbol"]), r_now, rr)
    if not od or not od.get("group"):
        return None
    t_in = r.get("fill_t") or (setup_t + posodds.H4 if setup_t else None)
    i = next((n for n, b in enumerate(closed) if b["t"] >= t_in), len(closed)) if t_in and r.get("status") != "pending" else len(closed)
    seq = [(k, sg_, sz) for k, sg_, sz in posodds.fvgs(closed, i - 1, r["direction"] == "long")] if i < len(closed) else []
    rv = await reversal(r["id"], closed, seq, setup_t, r["direction"], kind_of(r["symbol"]), st, at._base(r["symbol"]), r_now) if seq else {"opp_now": False}
    per_r = (await _per_r(o, risk, r_now) if o else None) or usd_r
    ex = od.get("exit_r")
    pct = lambda p: None if p is None else round(100 * p)  # noqa: E731
    return {"p_tp": pct(od.get("p_tp")), "p_ex": pct(od.get("p_ex")), "exit_r": ex, "exit_px": round(entry + sg * ex * risk, 10) if ex else None,
            "exit_usd": round(ex * per_r, 2) if ex and per_r else None, "group": posodds.group_ru(od), "n": od.get("n"),
            "early_on": bool(((o or {}).get("pc") or {}).get("early")), "rev": bool(((o or {}).get("pc") or {}).get("rev")),
            **rv, "_ctx": {"odds": od, "r_now": r_now, "rr": rr, "seq": seq, "ib": _ib[r["id"]], "rv": rv}}


async def build(o):
    """Card numbers of one open position (also stores the plan the buttons execute)."""
    import advisor_facts as facts
    import autotrade as at
    from tagdrill import kind_of
    sym, sg, dg = o["app_symbol"], (1 if o["direction"] == "long" else -1), o.get("digits") or 5
    pc = o.get("pc") or {}
    t = await _trade_of(o)
    closed, h4 = await _bars(sym)
    price = await facts.price_of(sym, h4[-1]["c"])
    entry = o.get("fill_price") or o["entry"]
    sl0 = t["sl0"] or o["sl"]
    risk = abs(entry - sl0) or abs(entry - o["sl"])
    tp0 = (pc.get("orig") or {}).get("tp") or o.get("tp0") or t["tp0"] or o["tp"]
    r_now = round(sg * (price - entry) / risk, 2) if risk else 0.0
    rr = round(abs(tp0 - entry) / risk, 2) if risk and tp0 else None
    ib = posodds.entry_imbalance(closed, t["setup_t"], o["direction"]) if t["setup_t"] and t["st"] in ("S1", "S2", "S3") else None
    od = await posodds.odds(kind_of(sym), t["st"], ib, at._base(sym), r_now, rr) or {}
    cur_sl = o.get("sl")
    ex = od.get("exit_r")
    early = [round(entry + sg * ex * k * risk, dg) for k in EARLY_F] if ex else []
    early = [x for x in early if (x - price) * sg > 0]
    cr = od.get("cancel_r")
    cancel = round(entry - sg * cr * risk, dg) if cr else None
    if cancel is not None and ((price - cancel) * sg <= 0 or (cur_sl and (cancel - cur_sl) * sg <= 0 and pc.get("sl_mode") != "cancel")):
        cancel = None
    lock = round(entry + 0.9 * (price - entry), dg) if r_now > 0.05 else None
    if lock is not None and cur_sl and (lock - cur_sl) * sg <= 0:
        lock = None
    per_r = await _per_r(o, risk, r_now)
    rev = pc.get("rev") if pc.get("rev") and (time.time() - pc["rev"]["bar"]) < (REV_BARS + 1) * H4 else None
    card = {"oid": o["oid"], "source": o["source"], "ref": o["ref"], "symbol": at._base(sym), "app_symbol": sym, "direction": o["direction"], "st": t["st"],
            "executor": "Bybit" if o.get("bybit") else "MT5", "dg": dg, "entry": entry, "price": price, "sl": cur_sl, "sl0": sl0, "tp": o.get("tp"), "tp0": tp0,
            "r_now": r_now, "rr": rr, "pnl": o.get("float_pnl"), "ib_val": ib, "odds": od, "exit_r": ex,
            "exit_px": round(entry + sg * ex * risk, dg) if ex else None, "early_px": early, "cancel_r": cr if cancel else None, "cancel_px": cancel,
            "lock_px": lock, "per_r": round(per_r, 2) if per_r else None, "inc_exit": round(ex * per_r, 2) if ex and per_r else None,
            "inc_tp": round(rr * per_r, 2) if rr and per_r else None, "rev": rev, "state": {k: pc.get(k) for k in STATE},
            "at": now_iso(), "atr": atr(closed[-15:]) if closed else None}
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.early_px": early, "pc.cancel_px": cancel, "pc.lock_px": lock, "pc.st": t["st"]}})
    return card


def _rr(x):
    return f" ({x:+g}R)" if x else ""


def _odds_lines(c):
    od, dg = c["odds"], c["dg"]
    if not od:
        return ["⏳ История групп самоанализа ещё считается — вероятности появятся при следующем обновлении."]
    if not od.get("group"):
        return [f"Группа самоанализа: {_e(posodds.group_ru({**od, 'group': 'k'}))} — мало закрытых сделок для оценки."]
    a = od["acc"]
    cond = f"из них прошли {c['r_now']:+g}R: {od['n_cond']}" if not od["whole"] and abs(c["r_now"]) >= 0.1 else "все сделки группы"
    ibs = f" ({c['ib_val']:.2f} ATR)" if od["group"] == "g" and c["ib_val"] else ""
    out = [f"<b>Группа самоанализа:</b> {_e(posodds.group_ru(od))}{ibs} · сделок в группе: {od['n']}, {cond}",
           f"🎯 До тейка {_f(c['tp0'], dg)}{_rr(c['rr'])}: <b>{_pct(od['p_tp'])}</b> · верность прогноза <b>{a['tp'] if a['tp'] is not None else '—'}%</b>"
           f" <i>({a['tp_n']} прогнозов{'' if a['src'] == 'group' else ', все группы'})</i>"]
    if c["exit_r"]:
        out.append(f"🚪 До раннего выхода {_f(c['exit_px'], dg)} ({c['exit_r']:+g}R): <b>{_pct(od['p_ex'])}</b> · верность <b>{a['ex'] if a['ex'] is not None else '—'}%</b>"
                   f" <i>({a['ex_n']} прогнозов)</i>")
        if c["inc_exit"] is not None:
            out.append(f"💰 Выход в точке ≈ <b>{c['inc_exit']:+,.2f} $</b>".replace(",", " ") + (f" · до тейка ≈ {c['inc_tp']:+,.2f} $".replace(",", " ") if c["inc_tp"] else ""))
    else:
        out.append("🚪 Ранний выход: по истории группы держать до тейка (цена прошла зону разворотов или её нет).")
    if od.get("inst_false") is not None:
        k = f" — вероятности ×{od['k_false']:g}" if od["k_false"] != 1 else ""
        out.append(f"⚠️ Ложные имбалансы {_e(c['symbol'])}: {od['inst_false_n']} из {od['inst_n']} сделок ({round(100 * od['inst_false'])}%) развернулись к стопу сразу после имбаланса{k}")
    if c["cancel_px"]:
        out.append(f"🛡 Точка отмены {_f(c['cancel_px'], dg)} (−{c['cancel_r']:g}R): 90% выигравших сделок группы глубже не уходили")
    return out


def text(c, final=None):
    dg, st = c["dg"], c["state"]
    pnl = f", {c['pnl']:+.2f} $" if c.get("pnl") is not None else ""
    head = [f"📌 <b>{_e(c['symbol'])}</b> · {DIR_RU[c['direction']]} · {_e(STRATEGY_NAMES.get(c['st'], c['st']))} · {c['executor']}",
            f"Вход {_f(c['entry'], dg)} · сейчас {_f(c['price'], dg)} (<b>{c['r_now']:+g}R</b>{pnl}) · стоп {_f(c['sl'], dg)} · тейк {_f(c['tp'], dg)}"]
    if final:
        return "\n".join(head + [final])
    body = _odds_lines(c)
    if c["lock_px"]:
        body.append(f"🔒 Стоп −10% прибыли: {_f(c['lock_px'], dg)}")
    now = [("ранний выход", {True: "✅ принят", False: "не принят"}.get(st.get("early"), "не выбран")),
           ("стоп", {"cancel": "✅ в точке отмены", "lock": f"✅ −10% прибыли ({_f(st.get('lock_done'), dg)})"}.get(st.get("sl_mode"), "исходный"))]
    body.append("Сейчас: " + " · ".join(f"{a} — {b}" for a, b in now))
    if c["rev"] and not st.get("rev_done"):
        r = c["rev"]
        body.append(f"🔄 <b>Сигнал разворота:</b> противоположный H4 FVG {r['k']:g}× имбаланса входа — {DIR_RU[r['dir']]} от {_f(r['entry'], dg)}, "
                    f"стоп {_f(r['sl'], dg)}, тейк {_f(r['tp'], dg)} ({r['rr']:g}R)")
    if st.get("rev_done"):
        body.append("🔄 Разворот выполнен")
    body.append(f"<i>Обновлено {datetime.now(MSK):%H:%M} МСК · следующее обновление через час</i>")
    return "\n".join(head + body)


def _mark(on, label):
    return f"✅ {label}" if on else label


def keyboard(c, url):
    oid, st = c["oid"], c["state"]
    cb = lambda a: f"p:{a}:{oid}"  # noqa: E731
    rows = [[{"text": _mark(st.get("early") is True, "Принять ранний выход"), "callback_data": cb("early_on")},
             {"text": _mark(st.get("early") is False, "Не принимать"), "callback_data": cb("early_off")}],
            [{"text": _mark(st.get("sl_mode") == "cancel", "🛡 Принять отмену"), "callback_data": cb("cancel_on")},
             {"text": _mark(st.get("sl_mode") != "cancel" and bool(st.get("cancel_off")), "Не принимать отмену"),
              "callback_data": cb("cancel_off")}]]
    if c["lock_px"] or st.get("sl_mode") == "lock":
        rows.append([{"text": _mark(st.get("sl_mode") == "lock", "🔒 Стоп −10% прибыли"), "callback_data": cb("lock")}])
    if c["rev"] and not st.get("rev_done"):
        rows.append([{"text": "✅ Да, развернуть", "callback_data": cb("rev")}, {"text": "Отмена", "callback_data": cb("rev_no")}] if st.get("rev_ask")
                    else [{"text": "🔄 Развернуть на 180°", "callback_data": cb("rev_ask")}])
    if url.startswith("https://"):
        q = f"trade={c['ref']}" if c["source"] == "main" else f"bo={c['ref']}"
        rows.append([{"text": "📈 График и причины входа", "url": f"{url}/journal?{q}"}])
    return {"inline_keyboard": rows}


async def _url():
    from close_review import app_url
    return await app_url()


async def publish(o, c=None, force=False):
    """Send the card (first time) or edit it in place."""
    import telegram_client as tg
    import twin
    from trades import _chat
    chat = await _chat()
    if not chat or twin.is_preview():
        return None
    c = c or await build(o)
    msg = (o.get("pc") or {}).get("msg")
    kb = keyboard(c, await _url())
    if msg:
        try:
            await tg.edit_text(msg["chat"], msg["id"], text(c), kb)
            await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.at": time.time()}})
            return c
        except Exception as e:  # noqa: BLE001
            if "not modified" in str(e):
                return c
            if not force and "not found" not in str(e) and "can't be edited" not in str(e):
                raise
    mid = await tg.send_text(chat, text(c), None, kb)
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.msg": {"chat": chat, "id": mid}, "pc.at": time.time()}})
    return c


async def _send_alert(o, text_, kb=None):
    import telegram_client as tg
    from trades import _chat
    chat = await _chat()
    if not chat:
        return
    reply = ((o.get("pc") or {}).get("msg") or {}).get("id")
    await tg.send_text(chat, text_, reply, kb)


async def _sent_once(o, key, gap=None):
    """True when the alert `key` was not sent yet (or longer than `gap` seconds ago); marks it sent."""
    last = ((o.get("pc") or {}).get("sent") or {}).get(key)
    if last and (gap is None or time.time() - last < gap):
        return False
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {f"pc.sent.{key}": time.time()}})
    return True


def _opp_gap(bar, b2, direction):
    """Opposite FVG of bar vs b2 against the position: gap in price (> 0) or 0."""
    return (b2["l"] - bar["h"]) if direction == "long" else (bar["l"] - b2["h"])


async def _rev_plan(o, closed, price, size_atr, ib):
    """Engine (S3) stop and take for the opposite trade after a big opposite FVG on the last closed H4 bar."""
    from candles import get_candles
    from engine import engine_params
    from core import get_settings
    from instruments import pip_size
    import autotrade as at
    P = engine_params(await get_settings())
    a = atr(closed[-15:])
    bar, b2 = closed[-1], closed[-3]
    nd = "short" if o["direction"] == "long" else "long"
    buf = P["sl_buf_atr"] * a + P["spread_pips"] * pip_size(at._base(o["app_symbol"]))
    sl = b2["l"] + buf if nd == "short" else b2["h"] - buf
    sg = 1 if nd == "long" else -1
    risk = (price - sl) * sg
    if risk <= 0:
        return None
    w = (await get_candles(o["app_symbol"], "W", 160))[0]
    up, dn, _, _ = nearest_w_fractals(w, price)
    fr = up if nd == "long" else dn
    fr_r = (fr["price"] - price) * sg / risk if fr else None
    tp = price + sg * 3 * risk if fr is None else (price + sg * 2 * risk if fr_r < 2 else fr["price"])
    dg = o.get("digits") or 5
    return {"dir": nd, "entry": round(price, dg), "sl": round(sl, dg), "tp": round(tp, dg), "rr": round(abs(tp - price) / risk, 2), "bar": bar["t"],
            "k": round(size_atr / ib, 1) if ib else round(size_atr, 1), "at": now_iso()}


def _h1_atr(bars, i, n=56):
    xs = bars[max(1, i - n + 1):i + 1]
    return sum(max(b["h"], p["c"]) - min(b["l"], p["c"]) for b, p in zip(xs, bars[max(0, i - n):i])) / len(xs) if xs else 0


def move_levels(bars):
    """From the instrument's H1 history: hourly close-to-close moves in units of the H1 ATR(56) at that time →
    (sharp = 99th percentile, warning = 95th percentile, hours used)."""
    import numpy as np
    xs = [abs(bars[i]["c"] - bars[i - 1]["c"]) / a for i in range(57, len(bars)) if (a := _h1_atr(bars, i - 1))]
    if len(xs) < 200:
        return None
    return float(np.quantile(xs, MOVE_Q)), float(np.quantile(xs, WARN_Q)), len(xs)


async def move_thr(sym):
    """Cached per instrument for a day: (sharp, warning, hours, H1 bars) or None when the H1 history is unavailable."""
    import advisor_facts as facts
    hit = _thr.get(sym)
    if hit and time.time() - hit[0] < MOVE_TTL:
        return hit[1]
    bars, sec = await facts.h1_bars(sym, MOVE_BARS)
    lv = move_levels(bars) if sec == 3600 else None
    _thr[sym] = (time.time(), lv)
    return lv


async def _rev_alert(o, c, closed, head):
    """Telegram: reversal probability now ≥ 60% after an opposite imbalance (each 15 min at most, again only when it grew by 5 points)."""
    import autotrade as at
    from tagdrill import kind_of
    t = await _trade_of(o)
    t_in = datetime.fromisoformat(next((e["at"] for e in o.get("events") or [] if e.get("status") == "filled"), o["created_at"])).timestamp()
    i = next((n for n, b in enumerate(closed) if b["t"] >= t_in - H4), len(closed))
    seq = posodds.fvgs(closed, i - 1, o["direction"] == "long") if i < len(closed) else []
    rv = await reversal(o["oid"], closed, seq, t["setup_t"], o["direction"], kind_of(o["app_symbol"]), t["st"], at._base(o["app_symbol"]), c["r_now"])
    p = (rv.get("rev_now") or {}).get("p")
    last = (o.get("pc") or {}).get("revp") or 0
    if p is None or p < REV_TG or (last and p < last + REV_STEP and time.time() - ((o.get("pc") or {}).get("sent") or {}).get("revp", 0) < 3600):
        return
    if not await _sent_once(o, "revp", ALERT_GAP_S):
        return
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.revp": p}})
    n = rv["rev_now"]
    why = (f"встречный H4-имбаланс {rv['opp_max']:.2f} ATR сильнее входного {rv['ref_ib']:.2f} ATR" if rv["strong"] else
           f"встречных H4-имбалансов после входа: {rv['opp_n']} (до {rv['opp_max']:.2f} ATR)")
    kb = [[{"text": "🎯 Ранний выход", "callback_data": f"p:early_on:{o['oid']}"}, {"text": "🔄 Развернуть на 180°", "callback_data": f"p:rev_ask:{o['oid']}"}]]
    await _send_alert(o, f"{head}\n🔻 Вероятность разворота сейчас <b>{p}%</b> — {why}.\nТак закрывались в минус {p}% из {n['n']} похожих сделок ({n['level']}), "
                         f"дошедших до {c['r_now']:+g}R.", {"inline_keyboard": kb})


async def alerts(o, c):
    """Emergency messages of one position; returns True when the card must be refreshed (reversal signal)."""
    import advisor_facts as facts
    import advisor_news as news
    import instruments
    from tvfeed import live_bar
    sym, sg, dg, a4 = o["app_symbol"], (1 if o["direction"] == "long" else -1), c["dg"], c["atr"]
    head = f"🚨 <b>{_e(c['symbol'])}</b> {DIR_RU[o['direction']]} ({c['r_now']:+g}R)"
    now = datetime.now(timezone.utc)
    soon = []
    for ev in await news.calendar(sym):
        at_ = datetime.fromisoformat(ev["at"])
        if ev["imp"] in NEWS_IMP and now < at_ <= now + timedelta(minutes=NEWS_MIN) and not ((o.get("pc") or {}).get("sent") or {}).get(f"news{int(at_.timestamp())}"):
            soon.append((at_, ev))
    if soon and await _sent_once(o, "news", ALERT_GAP_S):
        await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {f"pc.sent.news{int(a.timestamp())}": time.time() for a, _ in soon}})
        lines = [f"📅 Через {int((a - now).total_seconds() // 60)} мин {NEWS_IMP[ev['imp']]} новость: <b>{_e(ev['title'])}</b> ({ev['ccy']})" for a, ev in sorted(soon, key=lambda x: x[0])]
        await _send_alert(o, f"{head}\n" + "\n".join(lines) + "\nВозможен резкий ход. Подумайте о стопе −10% прибыли или о точке отмены.")
    lv = await move_thr(sym)
    bars, sec = await facts.h1_bars(sym, 80 if lv else 4)
    if lv and sec == 3600 and len(bars) >= 59:
        a1 = _h1_atr(bars, len(bars) - 2)
        mv = c["price"] - bars[-2]["c"]
        k = abs(mv) / a1 if a1 else 0
        if k >= lv[0] and await _sent_once(o, "move", ALERT_GAP_S):
            await _send_alert(o, f"{head}\n⚡ Резкое движение: за час {mv:+.{dg}f} {'по сделке' if mv * sg > 0 else 'против сделки'} — "
                                 f"сильнее, чем {round(100 * MOVE_Q)}% часов за историю {_e(c['symbol'])} ({lv[2]} ч).")
        elif -mv * sg > 0 and k >= lv[1] and await _sent_once(o, "warn", ALERT_GAP_S):
            await _send_alert(o, f"{head}\n⚠️ Намечается резкое движение против сделки: за час {mv:+.{dg}f} — сильнее, чем {round(100 * WARN_Q)}% часов "
                                 f"за историю {_e(c['symbol'])}. Точка отмены: {_f(c['cancel_px'], dg)}.")
    elif a4 and len(bars) >= 2:
        mv = c["price"] - bars[-2]["c"]
        if abs(mv) >= MOVE_ATR * a4 and await _sent_once(o, "move", ALERT_GAP_S):
            await _send_alert(o, f"{head}\n⚡ Резкое движение: за час {mv:+.{dg}f} ({abs(mv) / a4:.1f} ATR H4) {'по сделке' if mv * sg > 0 else 'против сделки'}.")
        elif -mv * sg >= WARN_ATR * a4 and await _sent_once(o, "warn", ALERT_GAP_S):
            await _send_alert(o, f"{head}\n⚠️ Намечается резкое движение против сделки: за час {abs(mv) / a4:.1f} ATR H4. Точка отмены: {_f(c['cancel_px'], dg)}.")
    closed, _ = await _bars(sym)
    if len(closed) < 3 or not a4:
        return False
    await _rev_alert(o, c, closed, head)
    ib = c["ib_val"]
    thr = max(BIG_K * ib, BIG_MIN) if ib else BIG_NONE
    fill_t = datetime.fromisoformat(next((e["at"] for e in o.get("events") or [] if e.get("status") == "filled"), o["created_at"])).timestamp()
    refresh = False
    bar, b2 = closed[-1], closed[-3]
    gap = _opp_gap(bar, b2, o["direction"])
    if bar["t"] >= fill_t - H4 and gap > 0 and gap / a4 >= thr and await _sent_once(o, f"fvg{bar['t']}"):
        rv = await _rev_plan(o, closed, c["price"], gap / a4, ib)
        if rv:
            await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.rev": rv, "pc.rev_ask": False}})
            c["rev"] = rv
            refresh = True
        await _send_alert(o, f"{head}\n🔄 Против позиции закрылся H4 FVG {gap / a4:.2f} ATR" + (f" — в {gap / a4 / ib:.1f}× больше имбаланса входа" if ib else "") +
                          (f".\nРазворот по правилам движка: {DIR_RU[rv['dir']]} от {_f(rv['entry'], dg)}, стоп {_f(rv['sl'], dg)}, тейк {_f(rv['tp'], dg)} ({rv['rr']:g}R)."
                           if rv else ". Разворот невозможен — цена уже за уровнем стопа."),
                          {"inline_keyboard": [[{"text": "🔄 Развернуть на 180°", "callback_data": f"p:rev_ask:{o['oid']}"}]]} if rv else None)
    try:
        lb = await asyncio.wait_for(live_bar(instruments.tv(sym), "H4", "OANDA"), 20)
    except Exception:  # noqa: BLE001
        lb = None
    if lb and lb["t"] > bar["t"]:
        g2 = _opp_gap(lb, closed[-2], o["direction"])
        if g2 > 0 and g2 / a4 >= thr and await _sent_once(o, f"fvgw{lb['t']}"):
            await _send_alert(o, f"{head}\n⏳ Формируется H4 FVG против позиции ({g2 / a4:.2f} ATR). Если свеча так закроется — появится кнопка разворота.")
    return refresh


async def _finals():
    """Closed positions: the card gets the result and loses its buttons."""
    import telegram_client as tg
    q = {"pc.msg": {"$exists": True}, "pc.final": {"$ne": True}, "status": {"$in": ["closed", "cancelled", "rejected"]}}
    async for o in db.ea_orders.find(q, {"_id": 0, "events": 0}):
        c = (o.get("pc") or {}).get("last")
        res = "✔ Позиция закрыта" + (f": {o['r']:+.2f}R" if o.get("r") is not None else "") + (f", {o['profit']:+.2f} $" if o.get("profit") is not None else "")
        try:
            if c:
                await tg.edit_text(o["pc"]["msg"]["chat"], o["pc"]["msg"]["id"], text(c, res), {"inline_keyboard": []})
        except Exception as e:  # noqa: BLE001
            log.info("final card %s: %s", o["oid"], e)
        await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.final": True}})


async def tick_user(force=False):
    if not await enabled():
        return
    await posodds.ensure()
    for o in await db.ea_orders.find(Q_OPEN, {"_id": 0}).to_list(50):
        try:
            pc = o.get("pc") or {}
            c = await build(o)
            due = force or not pc.get("msg") or time.time() - (pc.get("at") or 0) >= REFRESH_S
            if await alerts(o, c):
                due = True
            if due:
                o = await db.ea_orders.find_one({"oid": o["oid"]}, {"_id": 0}) or o
                await publish(o, c)
            await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"pc.last": c}})
        except Exception as e:  # noqa: BLE001
            log.warning("position card %s: %s", o.get("oid"), e)
    await _finals()


async def loop():
    """Every 5 minutes for every cabinet; the preview twin stays silent (the site sends the cards of the same positions)."""
    import twin
    while True:
        await asyncio.sleep(EVERY_S)
        if twin.is_preview():
            continue
        try:
            await tenant.each(tick_user)
        except Exception as e:  # noqa: BLE001
            log.warning("position cards: %s", e)


ACTIONS = ("early_on", "early_off", "cancel_on", "cancel_off", "lock", "rev_ask", "rev_no", "rev")


async def act(oid, action):
    """Run one button (Telegram or the app): (text, fresh card)."""
    o = await db.ea_orders.find_one({"oid": oid, **Q_OPEN}, {"_id": 0})
    if not o:
        raise px.ActError("позиция не найдена или уже закрыта")
    c = await build(o)
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0})
    pc, sets = o.get("pc") or {}, {}
    if action in ("early_on", "early_off"):
        msg = await px.early(o, pc, action == "early_on")
        sets["pc.early"] = action == "early_on"
    elif action in ("cancel_on", "cancel_off"):
        msg, sets = await px.cancel_point(o, pc, c["price"], action == "cancel_on")
        sets["pc.cancel_off"] = action == "cancel_off"
    elif action == "lock":
        msg, sets = await px.lock(o, pc, c["price"])
    elif action in ("rev_ask", "rev_no"):
        if action == "rev_ask" and not pc.get("rev"):
            raise px.ActError("сигнала на разворот нет")
        msg, sets = ("Подтвердите разворот" if action == "rev_ask" else "Разворот отменён"), {"pc.rev_ask": action == "rev_ask"}
    else:
        msg, sets = await px.reverse(o, pc, c)
        sets["pc.rev_ask"] = False
    await db.ea_orders.update_one({"oid": oid}, {"$set": {k: v for k, v in sets.items()}})
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0})
    c["state"] = {k: (o.get("pc") or {}).get(k) for k in STATE}
    try:
        await publish(o, c)
    except Exception as e:  # noqa: BLE001
        log.info("card refresh after %s: %s", action, e)
    return msg, c


async def _alert_markup(cb, action, oid, ok):
    """Reversal pressed under an emergency message (not the card): the confirmation appears right there."""
    import telegram_client as tg
    m = cb.get("message") or {}
    card = ((await db.ea_orders.find_one({"oid": oid}, {"pc.msg": 1})) or {}).get("pc", {}).get("msg") or {}
    if not m or action not in ("rev_ask", "rev_no", "rev") or m.get("message_id") == card.get("id"):
        return
    cbd = lambda a: f"p:{a}:{oid}"  # noqa: E731
    if action == "rev_ask" and ok:
        kb = [[{"text": "✅ Да, развернуть", "callback_data": cbd("rev")}, {"text": "Отмена", "callback_data": cbd("rev_no")}]]
    elif action == "rev" and ok:
        kb = []
    else:
        kb = [[{"text": "🔄 Развернуть на 180°", "callback_data": cbd("rev_ask")}]]
    try:
        await tg.edit_markup(m["chat"]["id"], m["message_id"], {"inline_keyboard": kb})
    except Exception as e:  # noqa: BLE001
        log.info("alert markup: %s", e)


async def on_callback(cb):
    import telegram_client as tg
    _, action, oid = (cb.get("data") or "").split(":", 2)
    ok = False
    try:
        msg, _ = await act(oid, action) if action in ACTIONS else ("неизвестная кнопка", None)
        ok = action in ACTIONS
    except px.ActError as e:
        msg = f"⛔ {e}"
    except Exception as e:  # noqa: BLE001
        log.warning("card button %s %s: %s", action, oid, e)
        msg = f"⛔ не выполнено: {str(e)[:150]}"
    await _alert_markup(cb, action, oid, ok)
    try:
        await tg.answer_callback(cb["id"], msg[:190])
    except Exception as e:  # noqa: BLE001
        log.info("callback answer: %s", e)


# ---- API ----
class ActBody(BaseModel):
    action: Literal["early_on", "early_off", "cancel_on", "cancel_off", "lock", "rev_ask", "rev_no", "rev"]


@router.get("")
async def cards():
    out = []
    for o in await db.ea_orders.find(Q_OPEN, {"_id": 0}).to_list(50):
        try:
            out.append(await build(o))
        except Exception as e:  # noqa: BLE001
            out.append({"oid": o["oid"], "symbol": o.get("symbol"), "error": str(e)[:200]})
    m = await db.posodds.find_one({"_id": "model"}, {"_id": 0, "at": 1, "n": 1})
    return {"enabled": await enabled(), "model": m, "job": posodds.job(), "cards": out}


@router.get("/ref/{source}/{ref}")
async def card_of(source: Literal["main", "bo"], ref: str):
    o = await db.ea_orders.find_one({"source": source, "ref": ref, **Q_OPEN}, {"_id": 0})
    return await build(o) if o else None


@router.post("/{oid}/act")
async def act_api(oid: str, body: ActBody):
    try:
        msg, c = await act(oid, body.action)
    except px.ActError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "message": msg, "card": c}


@router.post("/rebuild")
async def rebuild():
    return {"started": await posodds.ensure(force=True), "job": posodds.job()}


@router.post("/send")
async def send_now():
    await tick_user(force=True)
    return {"ok": True}
