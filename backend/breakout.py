"""Weekly fractal breakout scanner: wick through an unswept W fractal (Williams p2) -> Telegram chart; then first confirmed H4 FVG."""
import asyncio
import hashlib
import logging
import time
from bisect import bisect_left, bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from core import db, get_settings, save_settings, now_iso, PAIRS, PHASE_NAMES
from candles import get_candles
from analysis import fractals, fvgs, atr, market_phase
from engine import engine_params, H4, W1
from tvfeed import fetch_tv
import telegram_client as tg
from stats import metrics
from tenant import PerUser, UserLock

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
TRADE_BARS = 180
SCEN_BARS = 120
MIN_RR = 2.0
FVG_MIN_ATR = 0.3
HIST_MIN = 10
CLOSED = ("tp", "sl", "timeout", "rule_exit")
DEFAULT_ENTRY = {"entry_mode": "market", "fvg_min_atr": FVG_MIN_ATR, "fvg_index": 1, "sl_buffer_atr": 0.0, "max_wait": FOLLOW_BARS,
                 "sl_mult": 1.0, "tp_mode": "same", "trail_at": None}
_lock = UserLock()
_state = PerUser({"running": False, "done": 0, "total": 0})


def label(sym):
    import instruments
    if sym in instruments.BYBIT:
        b = instruments.BYBIT[sym]
        return f"{b} · {instruments.NAMES[b]}"
    return EXTRA.get(sym) or sym.split(":")[-1]


def fp(p):
    return f"{p:.6g}"


def _dt(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%d.%m.%y %H:%M")


async def config():
    import instruments
    s = await get_settings()
    cfg = {"enabled": True, "symbols": DEFAULT_WATCH, "muted": [], "fvg_min_atr": FVG_MIN_ATR, **s.get("breakout", {})}
    cfg["groups"] = {**instruments.BO_DEFAULT, **(cfg.get("groups") or {})}
    cfg["symbols"] = [x for x in cfg["symbols"] if x not in instruments.BYBIT] + instruments.bo_syms(cfg["groups"])
    return cfg


def entry_params(cfg):
    return {**DEFAULT_ENTRY, "fvg_min_atr": cfg["fvg_min_atr"], **cfg.get("entry", {})}


def snapshot(cfg):
    from bo_analysis import filters
    return {"filters": filters(cfg), "muted": list(cfg["muted"]), "entry": entry_params(cfg), "rules": cfg.get("rules") or {}}


async def save_config(patch, reason="ручное изменение"):
    if "entry" in patch:
        patch = {**patch, "fvg_min_atr": patch["entry"]["fvg_min_atr"]}
    elif "fvg_min_atr" in patch:
        patch = {**patch, "entry": {**entry_params(await config()), "fvg_min_atr": patch["fvg_min_atr"]}}
    old = await config()
    cfg = {**old, **patch}
    await save_settings({"breakout": cfg})
    if snapshot(cfg) != snapshot(old):
        await db.bo_config_history.insert_one({"at": now_iso(), "reason": reason, "params": snapshot(cfg)})
    return cfg


async def check_symbol(ticker):
    bars = (await get_candles(ticker, "W", 3))[0] if ticker.startswith("MT5:") else await fetch_tv(ticker, "W", 3)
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


def _i(h4, t):
    return bisect_left(h4, t, key=lambda c: c["t"])


def first_fvg(h4, ev, mult=None, nth=1, wait=FOLLOW_BARS):
    mult = FVG_MIN_ATR if mult is None else mult
    idx = _i(h4, ev["bar_t"])
    if idx >= len(h4):
        return None, 0
    seen = 0
    for i in range(max(idx, 1) + 1, min(len(h4), idx + wait + 1)):
        a, m, b = h4[i - 2], h4[i - 1], h4[i]
        if a["t"] < ev["bar_t"]:
            continue
        min_size = mult * atr(h4[max(0, i - 15): i + 1])
        z = None
        if b["l"] > a["h"] and b["l"] - a["h"] >= min_size:
            z = {"dir": "bull", "top": b["l"], "bottom": a["h"], "t": a["t"], "confirmed_t": b["t"]}
        elif b["h"] < a["l"] and a["l"] - b["h"] >= min_size:
            z = {"dir": "bear", "top": a["l"], "bottom": b["h"], "t": a["t"], "confirmed_t": b["t"]}
        if z:
            seen += 1
            if seen >= nth:
                return z, i - idx
    return None, len(h4) - idx


def _closed(c, t_end, sec):
    return c[: bisect_right(c, t_end - sec, key=lambda x: x["t"])]


ENTRY_MODES = {"market": "по рынку", "near": "лимит · ближний край FVG", "mid": "лимит · середина FVG", "far": "лимит · дальний край FVG"}


def _entry_price(h4, k, z, mode):
    long_ = z["dir"] == "bull"
    if mode == "near":
        return z["top"] if long_ else z["bottom"]
    if mode == "mid":
        return (z["top"] + z["bottom"]) / 2
    if mode == "far":
        return z["bottom"] if long_ else z["top"]
    return h4[k]["c"]


def stop_level(h4, ev, k, entry, long_):
    highs, lows = fractals(h4[max(0, k - 150): k + 1], 2)
    if long_:
        c = [f["price"] for f in lows if not f["swept"] and f["price"] < entry]
        return (max(c) if c else min(b["l"] for b in h4[_i(h4, ev["bar_t"]): k + 1])), bool(c)
    c = [f["price"] for f in highs if not f["swept"] and f["price"] > entry]
    return (min(c) if c else max(b["h"] for b in h4[_i(h4, ev["bar_t"]): k + 1])), bool(c)


def build_trade(h4, d, w, ev, z, E=None):
    """Entry (market at FVG-confirm close or limit inside the FVG); SL beyond nearest H4 fractal (+buffer); TP at nearest D/W FVG >= MIN_RR."""
    E = E or DEFAULT_ENTRY
    k = _i(h4, z["confirmed_t"])
    long_ = z["dir"] == "bull"
    mode = E["entry_mode"]
    entry = _entry_price(h4, k, z, mode)
    buf = E["sl_buffer_atr"] * atr(h4[max(0, k - 15): k + 1]) if E["sl_buffer_atr"] else 0
    sl, c = stop_level(h4, ev, k, entry, long_)
    t_end = h4[k]["t"] + H4
    zones = [(tf, zz) for tf, cc in (("W", _closed(w, t_end, W1)), ("D", _closed(d, t_end, 86400))) for zz in fvgs(cc)]
    risk = abs(entry - sl)
    if long_:
        tz = sorted((zz["bottom"], tf) for tf, zz in zones if zz["bottom"] - entry >= MIN_RR * risk)
    else:
        tz = sorted(((zz["top"], tf) for tf, zz in zones if entry - zz["top"] >= MIN_RR * risk), reverse=True)
    tp = tz[0] if tz and risk > 0 else None
    mult = E.get("sl_mult", 1.0)
    wide = mult != 1 or buf
    tr = {"direction": "long" if long_ else "short", "entry": entry, "sl": sl, "entry_t": h4[k]["t"] if mode == "market" else None,
          "order_t": h4[k]["t"], "mode": mode, "break_t": ev["bar_t"], "max_wait": E["max_wait"], "trail_at": E.get("trail_at"),
          "sl_label": ("H4 фрактал" if c else "экстремум после пробоя") + (f" ×{mult:g}" if mult != 1 else "") + (f" + {E['sl_buffer_atr']} ATR" if buf else ""),
          "status": "open" if mode == "market" else "pending", "result_r": None, "exit_t": None}
    if not tp or risk <= 0 or (entry - sl) * (1 if long_ else -1) <= 0:
        return {**tr, "tp": tp[0] if tp else None, "status": "no_target" if not tp else "no_stop", "rr": None}
    tpx = tp[0]
    if wide:
        risk1 = risk * mult + buf
        tr["sl"] = entry - risk1 if long_ else entry + risk1
        if E.get("tp_mode") == "rr":
            tpx = entry + (tpx - entry) * risk1 / risk
        risk = risk1
    return {**tr, "tp": tpx, "tp_label": f"{tp[1]} FVG" + (" (R:R сохранён)" if wide and E.get("tp_mode") == "rr" else ""),
            "rr": round(abs(tpx - entry) / risk, 2)}


def _fill(h4, tr):
    long_ = tr["direction"] == "long"
    k = _i(h4, tr["order_t"])
    last = _i(h4, tr["break_t"]) + tr["max_wait"]
    for j in range(k + 1, len(h4)):
        b = h4[j]
        if j > last:
            return {**tr, "status": "no_fill"}
        if (b["l"] <= tr["entry"]) if long_ else (b["h"] >= tr["entry"]):
            if (b["l"] <= tr["sl"]) if long_ else (b["h"] >= tr["sl"]):
                return {**tr, "entry_t": b["t"], "status": "sl", "result_r": -1.0, "exit_t": b["t"]}
            return {**tr, "entry_t": b["t"], "status": "open"}
    return tr


def walk_trade(h4, tr):
    if tr["status"] == "pending":
        tr = _fill(h4, tr)
    if tr["status"] != "open":
        return tr
    k = _i(h4, tr["entry_t"])
    long_ = tr["direction"] == "long"
    sg = 1 if long_ else -1
    risk, sl, at = abs(tr["entry"] - tr["sl"]), tr["sl"], tr.get("trail_at")
    on, frac = False, None
    for j in range(k + 1, min(len(h4), k + 1 + TRADE_BARS)):
        b = h4[j]
        if (b["l"] <= sl) if long_ else (b["h"] >= sl):
            r = round((sl - tr["entry"]) / risk * sg, 2) if sl != tr["sl"] else -1.0
            return {**tr, "status": "sl", "result_r": r, "exit_t": b["t"], **({"sl_final": sl} if sl != tr["sl"] else {})}
        if (b["h"] >= tr["tp"]) if long_ else (b["l"] <= tr["tp"]):
            return {**tr, "status": "tp", "result_r": tr["rr"], "exit_t": b["t"], **({"sl_final": sl} if sl != tr["sl"] else {})}
        if at and j >= 4:
            m = h4[j - 2]
            if long_ and m["l"] < min(h4[j - 4]["l"], h4[j - 3]["l"], h4[j - 1]["l"], b["l"]):
                frac = m["l"]
            if not long_ and m["h"] > max(h4[j - 4]["h"], h4[j - 3]["h"], h4[j - 1]["h"], b["h"]):
                frac = m["h"]
            on = on or ((b["h"] if long_ else b["l"]) - tr["entry"]) * sg >= at * risk
            if on and frac is not None:
                new = frac - 0.1 * atr(h4[max(0, j - 15): j + 1]) * sg
                if (new - sl) * sg > 0 and (b["c"] - new) * sg > 0:
                    sl = new
    if len(h4) - k - 1 >= TRADE_BARS:
        last = h4[k + TRADE_BARS]
        r = (last["c"] - tr["entry"]) / risk * sg
        return {**tr, "status": "timeout", "result_r": round(r, 2), "exit_t": last["t"]}
    return tr


def _alt(h4, tr, sl=None, tp=None):
    sl, tp = sl if sl is not None else tr["sl"], tp if tp is not None else tr["tp"]
    rr = abs(tp - tr["entry"]) / abs(tr["entry"] - sl)
    return walk_trade(h4, {**tr, "sl": sl, "tp": tp, "rr": round(rr, 2), "status": "open"})["result_r"]


def trade_analysis(h4, d, w, ev):
    """MAE/MFE, post-exit move, diagnostic tag and what-if results (in R of each variant's own risk)."""
    tr = ev["trade"]
    long_, sg = tr["direction"] == "long", 1 if tr["direction"] == "long" else -1
    e, risk = tr["entry"], abs(tr["entry"] - tr["sl"])
    k, j = _i(h4, tr["entry_t"]), _i(h4, tr["exit_t"])
    win = h4[k + 1: j + 1] or h4[k: k + 1]
    mfe = max(((c["h"] - e) if long_ else (e - c["l"])) for c in win) / risk
    mae = max(((e - c["l"]) if long_ else (c["h"] - e)) for c in win) / risk
    post = h4[j + 1: j + 31]
    beyond = max((((c["h"] - tr["tp"]) if long_ else (tr["tp"] - c["l"])) for c in post), default=-1e9) / risk
    t_end = h4[k]["t"] + H4
    zones = sorted((z["bottom"] if long_ else -z["top"]) for cc, sec in ((w, W1), (d, 86400)) for z in fvgs(_closed(cc, t_end, sec)))
    nxt = next((abs(x) for x in zones if (abs(x) - tr["tp"]) * sg > 0), None)
    cf = {"actual": tr["result_r"], "wide_sl": _alt(h4, tr, sl=e - sg * risk * 1.5), "fixed2": _alt(h4, tr, tp=e + sg * 2 * risk),
          "fixed3": _alt(h4, tr, tp=e + sg * 3 * risk), "next_zone": _alt(h4, tr, tp=nxt) if nxt else None}
    r = tr["result_r"]
    if tr["status"] == "timeout":
        tag = "timeout"
    elif r > 0:
        tag = "early_tp" if beyond >= 1 else "clean_win"
    elif post and beyond >= 0:
        tag = "stop_hunt"
    elif mfe >= 0.8 * tr["rr"]:
        tag = "near_miss"
    elif mfe < 0.3:
        tag = "instant_loss"
    else:
        tag = "plain_loss"
    return {"mae": round(max(mae, 0), 2), "mfe": round(max(mfe, 0), 2), "post": round(max(beyond, 0), 2) if post else None, "tag": tag, "cf": cf,
            "bars": j - k, "next_zone": nxt}


def walk_scenario(h4, ev):
    sc = ev.get("scen") or {}
    if sc.get("result"):
        return sc
    k = _i(h4, ev["bar_t"])
    R = sc.get("r") or atr(h4[: k + 1])
    base, up = ev["bar"]["c"], ev["direction"] == "up"
    for j in range(k + 1, min(len(h4), k + 1 + SCEN_BARS)):
        b = h4[j]
        fav = (b["h"] - base) if up else (base - b["l"])
        adv = (base - b["l"]) if up else (b["h"] - base)
        if adv >= R:
            return {"r": R, "result": "fail", "t": b["t"]}
        if fav >= R:
            return {"r": R, "result": "hit", "t": b["t"]}
    if len(h4) - k - 1 >= SCEN_BARS:
        return {"r": R, "result": "none", "t": h4[k + SCEN_BARS]["t"]}
    return {"r": R, "result": None}


def replay(ev, h4, d, w, E):
    """Entry + trade for an event with entry params E (no scenario/analysis) — used by evolve and what-if."""
    notes = []
    if ev["status"] == "watching":
        z, n = first_fvg(h4, ev, E["fvg_min_atr"], E["fvg_index"], E["max_wait"])
        if z:
            ev.update(status="confirmed", fvg=z, trade=build_trade(h4, d, w, ev, z, E))
            notes.append("fvg")
        elif n > E["max_wait"]:
            ev["status"] = "expired"
    tr = ev.get("trade")
    if tr and tr["status"] in ("open", "pending") and tr.get("rr"):
        was = tr["status"]
        ev["trade"] = walk_trade(h4, tr)
        st = ev["trade"]["status"]
        if was == "pending" and st != "pending":
            notes.append("fill" if ev["trade"].get("entry_t") else "no_fill")
        if st in ("tp", "sl", "timeout"):
            notes.append(st)
    return notes


def evolve(ev, h4, d, w, E=None, rules=None):
    """Advances an event on new candles (base 1st-FVG trade, then two-FVG rules); returns notifications."""
    import bo_rules
    import bo_dfvg
    E = E or DEFAULT_ENTRY
    rules = list(rules or [])
    dfvg_on = bo_dfvg.RID in rules
    rules = [r for r in rules if r != bo_dfvg.RID]
    prev = ev.get("trade")
    if "base" in ev:
        ev["trade"] = ev.pop("base")
    notes = replay(ev, h4, d, w, E)
    if any(n in ("tp", "sl", "timeout") for n in notes):
        ev["analysis"] = trade_analysis(h4, d, w, ev)
    dv = bo_dfvg.effective(ev, h4, d, w, E) if dfvg_on else None
    if dv:
        ev["base"], ev["trade"] = ev["trade"], dv
        was = (prev or {}).get("status") if (prev or {}).get("dfvg") else None
        notes = [n for n in notes if n == "fvg"]
        if dv["status"] != was:
            if dv.get("entry_t") and was in (None, "dfvg_wait"):
                notes.append("dfvg_entry")
            if dv["status"] in bo_dfvg.STATUS and dv["status"] != "dfvg_wait":
                notes.append("dfvg_cancel")
            if dv["status"] in ("tp", "sl", "timeout"):
                notes.append(dv["status"])
        ev["scen"] = walk_scenario(h4, ev)
        return notes
    eff = bo_rules.effective(ev, h4, d, w, E, rules)
    if eff:
        ev["base"], ev["trade"] = ev["trade"], eff
        notes = [n for n in notes if n in ("fvg", "fill", "no_fill")]
        if not (prev or {}).get("rule"):
            notes.append("rule")
        if eff["status"] in ("tp", "sl", "timeout") and (prev or {}).get("status") != eff["status"]:
            notes.append(eff["status"])
    ev["scen"] = walk_scenario(h4, ev)
    return notes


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
    lines = [
        f"🧱 <b>{ev['name']} · первый H4 FVG после пробоя</b>",
        f"{'Бычий' if z['dir'] == 'bull' else 'Медвежий'} имбаланс <code>{fp(z['bottom'])}–{fp(z['top'])}</code> · подтверждён {_dt(z['confirmed_t'])} UTC",
        f"{'✅ Подтверждает сценарий' if agree else '⚠ Против сценария'}: {ev['arrow']}",
    ]
    tr = ev.get("trade")
    if tr and tr.get("rr"):
        lines += ["", f"<b>{'LONG' if tr['direction'] == 'long' else 'SHORT'}</b> {ENTRY_MODES.get(tr.get('mode', 'market'))} <code>{fp(tr['entry'])}</code>",
                  f"Стоп <code>{fp(tr['sl'])}</code> ({tr['sl_label']}) · Тейк <code>{fp(tr['tp'])}</code> ({tr['tp_label']})",
                  f"R:R 1:{tr['rr']}"]
        if tr.get("dfvg"):
            zz = tr["dfvg"]["zone"]
            lines += ["", f"⏳ <b>Правило D FVG:</b> на пути к цели дневной имбаланс <code>{fp(zz['bottom'])}–{fp(zz['top'])}</code> (ближе 1/3 пути).",
                      "Вход НЕ сейчас: жду захода в зону и закрепления телом H4 за дальним краем (в сторону цели). Закрепление обратно за ближним краем — отмена."]
    elif tr:
        lines.append("Сделка не построена: " + (f"нет D/W имбаланса дальше {MIN_RR}R по направлению" if tr["status"] == "no_target" else "нет стопа"))
    return "\n".join(lines)


async def history_note(sym, exclude=None):
    evs = await db.breakouts.find({"symbol": sym, "_id": {"$ne": exclude}, "trade.status": {"$in": list(CLOSED)}},
                                  {"_id": 0, "trade": 1, "scen": 1, "kind": 1}).to_list(5000)
    a = _agg(evs)
    if a["trades"] < HIST_MIN:
        return f"📊 История пробоев: мало данных ({a['trades']} сделок) — входить осторожно"
    bad = a["r"]["expectancy"] < 0
    return (f"📊 История пробоев: {a['trades']} сделок · тейк {a['tp_rate']}% · {a['r']['total_r']:+.1f}R · PF {a['r']['pf']}"
            + ("\n⚠️ <b>ПЛОХАЯ ИСТОРИЯ</b> — по этому инструменту пробои в минусе" if bad else " ✅"))


def keyboard(ev, chosen=None):
    cb = ev["cb"]
    return {"inline_keyboard": [[
        {"text": ("✓ " if chosen == "entered" else "") + "Вошёл", "callback_data": f"b:entered:{cb}"},
        {"text": ("✓ " if chosen == "skipped" else "") + "Пропустил", "callback_data": f"b:skipped:{cb}"},
    ]]}


async def _chat():
    s = await get_settings()
    return s["telegram_chat_id"] if s.get("telegram_enabled") else None


async def _send(img, text, markup=None, reply_to=None):
    chat = await _chat()
    if not chat:
        return None
    try:
        return await tg.send_photo(chat, img, text, markup, reply_to)
    except Exception as e:  # noqa: BLE001
        log.warning("breakout telegram: %s", e)
        return None


async def _send_text(text, reply_to=None):
    chat = await _chat()
    if not chat:
        return None
    try:
        return await tg.send_text(chat, text, reply_to)
    except Exception as e:  # noqa: BLE001
        log.warning("breakout telegram: %s", e)
        return None


async def on_callback(cb):
    _, decision, key = cb["data"].split(":", 2)
    ev = await db.breakouts.find_one({"cb": key}, {"_id": 0})
    if ev:
        await db.breakouts.update_one({"cb": key}, {"$set": {"user": decision, "user_at": now_iso()}})
        if decision == "entered":
            import autotrade
            await autotrade.on_bo(ev, "manual")
    try:
        await tg.answer_callback(cb["id"], ("Записано: " + ("вошёл" if decision == "entered" else "пропустил")) if ev else "Пробой не найден")
        msg = cb.get("message") or {}
        if ev and msg:
            await tg.edit_markup(msg["chat"]["id"], msg["message_id"], keyboard(ev, decision))
    except Exception as e:  # noqa: BLE001
        log.warning("breakout callback: %s", e)


async def _candles(sym, n_h4=300, n_d=1000, n_w=400):
    h4, _ = await get_candles(sym, "H4", n_h4)
    d, _ = await get_candles(sym, "D", n_d)
    w, _ = await get_candles(sym, "W", n_w)
    return h4, d, w


def _history(sym, h4, d, w, E, bars, rules=None):
    out = []
    for i in range(max(len(h4) - bars, 1), len(h4)):
        t = h4[i]["t"]
        wc = _closed(w, t, W1)[-160:]
        dc = _closed(d, t + H4, 86400)
        for ev in detect(sym, h4[: i + 1], dc, wc, h4[i - 1]["t"]):
            ev.update(id=ev["_id"], cb=_cb(ev["_id"]), created_at=now_iso(), backfill=True, status="watching")
            evolve(ev, h4, d, w, E, rules)
            out.append(ev)
    return out


def _cb(i):
    return hashlib.sha1(i.encode()).hexdigest()[:12]


async def backfill(sym, h4, d, w, P, bars=84):
    """Silent history (no Telegram). Live events are never overwritten."""
    import bo_rules
    cfg = await config()
    E = entry_params(cfg)
    with ProcessPoolExecutor(max_workers=1) as pool:
        evs = await asyncio.get_running_loop().run_in_executor(pool, _history, sym, h4, d, w, E, bars, bo_rules.active(cfg, sym))
    import execcost
    ctx = await execcost.context([sym])
    for ev in evs:
        execcost.bo_event(ev, h4, ctx)
        await db.breakouts.update_one({"_id": ev["_id"], "backfill": True}, {"$set": ev}, upsert=False)
        await db.breakouts.update_one({"_id": ev["_id"]}, {"$setOnInsert": ev}, upsert=True)
    return len(evs)


async def rebuild(bars=3000, syms=None):
    """Recomputes the statistical history for all (or given) instruments (backfill events only)."""
    _state.update(rebuilding=True, rb_done=0, rb_total=0)
    try:
        import execcost
        import mt5feed
        s = await get_settings()
        cfg, P = await config(), engine_params(s)
        syms = await execcost.filter_broker(syms or cfg["symbols"])
        _state["rb_total"] = len(syms)
        if s.get("candle_source") == "mt5":
            async def prog(a, b):
                _state["rb_stage"] = f"история MT5 {a}/{b}"
            await mt5feed.prefetch(syms, {"H4": bars + 100, "D": 1000, "W": 400}, progress=prog)
            _state["rb_stage"] = ""
        n = 0
        for sym in syms:
            try:
                h4, d, w = await _candles(sym, bars + 100)
                await db.breakouts.delete_many({"symbol": sym, "backfill": True})
                n += await backfill(sym, h4, d, w, P, bars)
            except Exception as e:  # noqa: BLE001
                log.warning("rebuild %s: %s", sym, e)
            _state["rb_done"] += 1
        return n
    finally:
        _state["rebuilding"] = False


async def bo_totals(sym):
    from stats import metrics
    evs = dedupe(await db.breakouts.find({"backfill": {"$ne": True}, "trade.status": {"$in": list(CLOSED)}}, {"_id": 0, "symbol": 1, "trade": 1, "bar_t": 1}).to_list(20000))
    line = lambda t, xs: (lambda m: f"{t}: {m['n']} сд · WR {m['winrate']}% · <b>{m['total_r']:+.2f}R</b>")(metrics([e["trade"]["result_r"] for e in xs]))  # noqa: E731
    return "📊 <b>Итог форварда</b>\n" + line("• Все пробои", evs) + "\n" + line(f"• Пробои {label(sym)}", [e for e in evs if e["symbol"] == sym])


async def _notify(ev, notes, h4, d, w):
    from charts import render_breakout
    from bo_analysis import passes, filters
    cfg = await config()
    if not passes(ev, filters(cfg), cfg["muted"]) or ev.get("backfill"):
        return
    tr = ev.get("trade") or {}
    ref = "" if ev.get("fvg_message_id") or not tr.get("entry_t") else \
        f"\nВход: {tr['direction'].upper()} <code>{fp(tr['entry'])}</code> · {datetime.fromtimestamp(tr['entry_t'], timezone.utc).strftime('%d.%m %H:%M')} UTC"
    for nt in notes:
        if nt == "fvg":
            img = await asyncio.to_thread(render_breakout, ev["symbol"], ev["name"], h4, d, w, ev, ev["fvg"])
            from bo_analysis import entry_note_for, note_text
            note = await history_note(ev["symbol"], ev["_id"])
            en = note_text(await entry_note_for(ev)) if tr.get("rr") else ""
            import vision
            vt = vision.text(ev.get("vision"))
            ev["fvg_message_id"] = await _send(img, fvg_caption(ev, ev["fvg"]) + (f"\n{vt}" if vt else "") + "\n\n" + note, keyboard(ev) if tr.get("rr") else None, ev.get("tg_message_id"))
            if vt:
                snap = await asyncio.to_thread(vision.snap_png, h4, w, ev["vision"]["t"], {**tr, "sl": (tr.get("dfvg") or {}).get("signal_sl") or tr["sl"]}, await vision.arch() == "resnet")
                if snap:
                    await _send(snap, f"🧠 Что видела сеть (сделка развёрнута как лонг): H4 с FVG, фракталами, TP/SL и неделя W\n{vt}", None, ev["fvg_message_id"])
            if en:
                await _send_text(en, ev["fvg_message_id"])
            import autotrade
            await autotrade.auto("bo", ev)
        elif nt == "rule":
            ru = tr["rule"]
            t2 = ru.get("trade2")
            txt = (f"🔁 <b>{ev['name']}</b> · правило «{ru['label']}»\nЗакрыть {tr['direction'].upper()} по рынку ≈ <code>{fp(ru['exit_price'])}</code> ({ru['exit_r']:+.2f}R)")
            if t2:
                txt += (f"\nОткрыть <b>{t2['direction'].upper()}</b> по 2-му FVG {'по рынку' if t2.get('mode', 'market') == 'market' else 'лимит'} <code>{fp(t2['entry'])}</code>"
                        f" · SL <code>{fp(t2['sl'])}</code> · TP <code>{fp(t2['tp'])}</code> (1:{t2['rr']})")
            if tr["status"] == "rule_exit":
                txt += "\n\n" + await bo_totals(ev["symbol"])
                import autotrade
                await autotrade.app_exit("bo", ev["id"], "close", "закрыто правилом")
            await _send_text(txt + ref, ev.get("fvg_message_id"))
        elif nt == "dfvg_entry":
            await _send_text(f"✅ <b>{ev['name']}</b> · выход из D FVG подтверждён — вход <b>{tr['direction'].upper()}</b> по рынку <code>{fp(tr['entry'])}</code>"
                             f"\nSL <code>{fp(tr['sl'])}</code> ({tr['sl_label']}) · TP <code>{fp(tr['tp'])}</code> · R:R 1:{tr['rr']}", ev.get("fvg_message_id"))
            import autotrade
            await (autotrade.on_bo(ev, "manual") if ev.get("user") == "entered" else autotrade.auto("bo", ev))
        elif nt == "dfvg_cancel":
            import bo_dfvg
            if tr["status"] in bo_dfvg.STATUS:
                why = (tr.get("dfvg") or {}).get("why") or ""
                await _send_text(f"🚫 <b>{ev['name']}</b> · сделка отменена по правилу D FVG: {bo_dfvg.STATUS[tr['status']]}{' — ' + why if why else ''}", ev.get("fvg_message_id"))
        elif nt in ("fill", "no_fill"):
            if nt == "no_fill":
                import autotrade
                await autotrade.app_exit("bo", ev["id"], "cancel", "лимитка не исполнена в приложении")
            await _send_text(f"{'✅ Лимитка исполнена' if nt == 'fill' else '⌛ Лимитка не исполнена — сделки нет'} · <b>{ev['name']}</b> "
                             f"{tr['direction'].upper()} <code>{fp(tr['entry'])}</code>", ev.get("fvg_message_id"))
        else:
            head = {"tp": "🎯 Тейк", "sl": "⛔ Стоп", "timeout": "⌛ Закрыто по времени"}[nt]
            if nt == "timeout":
                import autotrade
                await autotrade.app_exit("bo", ev["id"], "close", "закрыто приложением по времени")
            mark = " (вы вошли)" if ev.get("user") == "entered" else ""
            if nt == "sl" and abs(tr["result_r"]) < 0.05:
                head = "🛡 Безубыток"
            await _send_text(f"{head} · <b>{ev['name']}</b> {tr['direction'].upper()} после пробоя W фрактала: <b>{tr['result_r']:+.2f}R</b>{mark}{ref}"
                             f"\n\n{await bo_totals(ev['symbol'])}", ev.get("fvg_message_id"))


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
    import bo_rules
    sent = 0
    E = entry_params(await config())
    rules = bo_rules.active(await config(), sym)
    if not st.get("last_t"):
        await backfill(sym, h4, d, w, P)
    else:
        for ev in detect(sym, h4, d, w, st["last_t"]):
            if await db.breakouts.find_one({"_id": ev["_id"]}):
                continue
            ev.update(status="watching", created_at=now_iso(), id=ev["_id"], cb=_cb(ev["_id"]))
            await db.breakouts.insert_one(dict(ev))
            from bo_analysis import passes, filters
            cfg = await config()
            if not passes(ev, filters(cfg), cfg["muted"], "break"):
                continue
            img = await asyncio.to_thread(render_breakout, sym, ev["name"], h4, d, w, ev)
            mid = await _send(img, caption(ev) + "\n\n" + await history_note(sym, ev["_id"]))
            await db.breakouts.update_one({"_id": ev["_id"]}, {"$set": {"tg_message_id": mid}})
            sent += 1
    q = {"symbol": sym, "$or": [{"status": "watching"}, {"trade.status": {"$in": ["open", "pending", "dfvg_wait"]}}, {"scen.result": None}]}
    evs = await db.breakouts.find(q).to_list(5000)
    all_notes = await asyncio.to_thread(lambda: [evolve(ev, h4, d, w, E, rules) for ev in evs])
    import vision
    import execcost
    ctx = await execcost.context([sym])
    for ev, notes in zip(evs, all_notes):
        execcost.bo_event(ev, h4, ctx)
        await vision.tag_event(ev, h4, w)
        tr = ev.get("trade") or {}
        if notes and tr.get("entry_t") and await db.breakouts.find_one(
                {"symbol": sym, "_id": {"$ne": ev["_id"]}, "trade.entry_t": tr["entry_t"], "trade.direction": tr["direction"], "bar_t": {"$lt": ev["bar_t"]}}):
            notes = []
        if notes and not ev.get("backfill"):
            await _notify(ev, notes, h4, d, w)
            sent += len(notes)
        await db.breakouts.replace_one({"_id": ev["_id"]}, ev)
    await db.breakout_state.update_one({"_id": sym}, {"$set": {"last_t": h4[-1]["t"], "checked_at": now_iso(), "idle_until": 0}}, upsert=True)
    return sent


def dedupe(evs):
    """Two breakouts can lead to the same first H4 FVG -> one trade; keep the earliest breakout."""
    seen, out = set(), []
    for e in sorted(evs, key=lambda x: x["bar_t"]):
        tr = e.get("trade") or {}
        key = (e["symbol"], tr.get("entry_t"), tr.get("direction")) if tr.get("entry_t") else None
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(e)
    return out


def _rate(a, b):
    return round(a / b * 100, 1) if b else 0


def _agg(evs):
    sc = [e["scen"]["result"] for e in evs if (e.get("scen") or {}).get("result")]
    trs = [e["trade"] for e in evs if (e.get("trade") or {}).get("status") in CLOSED]
    tp = sum(1 for t in trs if t["status"] == "tp")
    return {
        "n": len(evs), "fvg": sum(1 for e in evs if e.get("fvg")),
        "scen_n": len(sc), "scen_hit": sc.count("hit"), "scen_fail": sc.count("fail"), "scen_none": sc.count("none"),
        "scen_rate": _rate(sc.count("hit"), sc.count("hit") + sc.count("fail")),
        "trades": len(trs), "tp": tp, "sl": sum(1 for t in trs if t["status"] == "sl"), "tp_rate": _rate(tp, len(trs)),
        "open": sum(1 for e in evs if (e.get("trade") or {}).get("status") == "open"),
        "r": metrics([t["result_r"] for t in trs]),
    }


async def stats(source="all", raw=False):
    from bo_analysis import passes, filters, DEFAULT_FILTERS
    q = {} if source == "all" else {"backfill": {"$ne": True}} if source == "live" else {"backfill": True}
    evs = await db.breakouts.find(q, {"_id": 0, "symbol": 1, "name": 1, "kind": 1, "scen": 1, "trade": 1, "fvg": 1, "user": 1, "bar_t": 1,
                                      "phase": 1, "direction": 1, "side": 1, "level": 1, "vision": 1}).to_list(100000)
    cfg = await config()
    f, muted = (DEFAULT_FILTERS, []) if raw else (filters(cfg), cfg["muted"])
    evs = [e for e in dedupe(evs) if passes(e, f)]
    by = {}
    for e in evs:
        by.setdefault(e["symbol"], []).append(e)
    rows = sorted(({"symbol": k, "name": v[0]["name"], **_agg(v), "muted": k in muted} for k, v in by.items()), key=lambda r: (r["muted"], -r["n"]))
    for r in rows:
        r["quality"] = "few" if r["trades"] < HIST_MIN else ("bad" if r["r"]["expectancy"] < 0 else "good")
    evs = [e for e in evs if e["symbol"] not in muted]
    import instruments
    grp = {}
    for e in evs:
        grp.setdefault(instruments.group(e["symbol"]), []).append(e)
    return {"filters": f, "muted": muted, "by_group": {g: _agg(v) for g, v in grp.items()},
        "total": _agg(evs), "by_kind": {k: _agg([e for e in evs if e["kind"] == k]) for k in ("continuation", "false_break")},
        "entered": _agg([e for e in evs if e.get("user") == "entered"]), "by_symbol": rows,
        "since": min((e["bar_t"] for e in evs), default=None),
        "equity": _equity(evs), "equity_entered": _equity([e for e in evs if e.get("user") == "entered"]),
    }


def _equity(evs):
    trs = sorted((e["trade"] for e in evs if (e.get("trade") or {}).get("status") in CLOSED), key=lambda t: t["exit_t"])
    eq, out = 0.0, []
    for t in trs:
        eq += t["result_r"]
        out.append({"t": t["exit_t"], "equity": round(eq, 2)})
    return out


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


async def bad_symbols(source="all"):
    return [r["symbol"] for r in (await stats(source))["by_symbol"] if r["quality"] == "bad"]


async def weekly_text():
    since = time.time() - 7 * 86400
    evs = await db.breakouts.find({"$or": [{"bar_t": {"$gte": since}}, {"trade.exit_t": {"$gte": since}}]}, {"_id": 0}).to_list(5000)
    new = [e for e in evs if e["bar_t"] >= since]
    closed = [e for e in evs if (e.get("trade") or {}).get("exit_t") and e["trade"]["exit_t"] >= since and e["trade"]["status"] in CLOSED]
    a, me = _agg(closed), _agg([e for e in closed if e.get("user") == "entered"])
    open_ = await db.breakouts.count_documents({"trade.status": "open"})
    per = {}
    for e in closed:
        per[e["name"]] = per.get(e["name"], 0) + e["trade"]["result_r"]
    best = sorted(per.items(), key=lambda x: -x[1])
    cfg = await config()
    lines = ["<b>📅 Пробои W фракталов · итог недели</b>", "",
             f"Новых пробоев: {len(new)} (продолжение {sum(1 for e in new if e['kind'] == 'continuation')}, ложный {sum(1 for e in new if e['kind'] == 'false_break')})",
             f"С первым H4 FVG: {sum(1 for e in new if e.get('fvg'))}",
             f"Закрыто сделок: {a['trades']} · тейк {a['tp']} ({a['tp_rate']}%) · стоп {a['sl']} · итог <b>{a['r']['total_r']:+.2f}R</b>",
             f"Вы вошли: {me['trades']} · тейк {me['tp']} · стоп {me['sl']} · итог <b>{me['r']['total_r']:+.2f}R</b>",
             f"Открыто сейчас: {open_}"]
    if best:
        top = ", ".join(f"{n} {r:+.1f}R" for n, r in best[:3] if r > 0) or "—"
        low = ", ".join(f"{n} {r:+.1f}R" for n, r in best[::-1][:3] if r < 0) or "—"
        lines += ["", f"Лучшие: {top}", f"Худшие: {low}"]
    pkg = await db.bo_packages.find_one({}, {"_id": 0}, sort=[("created_at", -1)])
    if pkg and pkg["status"] == "proposed":
        m = pkg["metrics"]
        lines += ["", f"<b>🧠 Самоанализ пробоев предлагает:</b> {'; '.join(pkg['steps'])}",
                  f"Проверка на последних 30%: {m['base']['test']['total_r']:+.1f}R → {m['cand']['test']['total_r']:+.1f}R · применить в разделе «Пробои»"]
    if cfg["muted"]:
        lines += ["", f"🔇 Без сигналов (плохая история): {', '.join(label(x) for x in cfg['muted'])}"]
    return "\n".join(lines)


async def send_weekly():
    text = await weekly_text()
    await _send_text(text)
    return text


def _variant(args):
    sym, h4, d, w, E, bars = args
    return [{"symbol": e["symbol"], "kind": e["kind"], "phase": e["phase"], "direction": e["direction"], "fvg": e.get("fvg"),
             "trade": e.get("trade"), "bar_t": e["bar_t"], "id": e["id"]} for e in _history(sym, h4, d, w, E, bars)]


async def compare_thresholds(values=(0.0, 0.1, 0.2, 0.3, 0.5), bars=3000):
    """Re-runs breakout history for several H4 FVG size thresholds (nothing is saved to events)."""
    from bo_analysis import passes, filters, _split
    _state.update(thr_running=True, thr_done=0, thr_total=0)
    try:
        cfg = await config()
        f, muted, E0 = filters(cfg), cfg["muted"], entry_params(cfg)
        _state["thr_total"] = len(cfg["symbols"])
        res = {v: [] for v in values}
        loop = asyncio.get_running_loop()
        with ProcessPoolExecutor(max_workers=2) as pool:
            for sym in cfg["symbols"]:
                try:
                    h4, d, w = await _candles(sym, bars + 100)
                    outs = await asyncio.gather(*(loop.run_in_executor(pool, _variant, (sym, h4, d, w, {**E0, "fvg_min_atr": v}, bars)) for v in values))
                    for v, evs in zip(values, outs):
                        res[v] += evs
                except Exception as e:  # noqa: BLE001
                    log.warning("thresholds %s: %s", sym, e)
                _state["thr_done"] += 1
        rows = []
        for v, evs in res.items():
            closed = sorted([e for e in evs if (e.get("trade") or {}).get("status") in CLOSED], key=lambda e: e["bar_t"])
            act = [e for e in closed if passes(e, f, muted)]
            _, test = _split(closed)
            rows.append({"mult": v, "events": len(evs), "fvg": sum(1 for e in evs if e.get("fvg")),
                         "all": metrics([e["trade"]["result_r"] for e in closed]),
                         "active": metrics([e["trade"]["result_r"] for e in act]),
                         "active_test": metrics([e["trade"]["result_r"] for e in test if passes(e, f, muted)])})
        doc = {"at": now_iso(), "rows": rows, "current": cfg["fvg_min_atr"], "muted": len(muted), "bars": bars}
        await db.bo_thresholds.insert_one(dict(doc))
        doc.pop("_id", None)
        return doc
    finally:
        _state["thr_running"] = False


def status():
    return dict(_state)
