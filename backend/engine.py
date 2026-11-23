"""Backend strategy engine: S1/S2/S3/R-C/R-A on closed H4 bars from TradingView candles + trade lifecycle."""
import asyncio
import logging
from datetime import datetime, timezone
from core import db, get_settings, pip_size, now_iso
from candles import get_candles
from analysis import fractals, fvgs, market_phase, atr
from trades import process_event, ACTIVE
from tenant import UserLock

log = logging.getLogger("engine")
H4, D1, W1 = 14400, 86400, 604800
DEFAULT_ENGINE = {
    "frac_period": 2, "lookback_w": 52, "min_fvg_atr": 0.1, "dev_atr": 0.15, "sl_buf_atr": 0.1,
    "spread_pips": 1.2, "arm_bars": 30, "range_len": 30, "be_on": True, "be_at_r": 1.0,
    "enabled": {"S1": True, "S2": True, "S3": True, "R-C": True, "R-A": True}, "blocked": [],
}


RANGE = ("R-A", "R-C")
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def setup_dims(sym, st, direction, phase, t, tgt, checks):
    """Slices of a setup — the same ones self-analysis shows as weak sides (engine.skip switches them off)."""
    dt = datetime.fromtimestamp(t, timezone.utc)
    out = {("Стратегия", st), ("Пара", sym), ("Пара × стратегия", f"{sym} · {st}"), ("Фаза", phase), ("Направление", "long" if direction == 1 else "short"),
           ("Свеча H4 (UTC)", f"{dt.hour:02d}:00"), ("День недели", WEEKDAYS[dt.weekday()]), ("Тип цели", tgt)}
    return out | {("Не выполнен пункт", k) for k, v in (checks or {}).items() if not v}


def _retarget(mode, e, sl, tp, d, highs, lows, start):
    """engine.target[strategy]: fixed2 / fixed3 — take at 2R / 3R; fractal — nearest unswept W fractal beyond the entry (≥ 1R), else as is."""
    risk = abs(e - sl)
    if mode in ("fixed2", "fixed3"):
        return e + d * (2 if mode == "fixed2" else 3) * risk
    if mode == "fractal":
        c = [f["price"] for f in (highs if d == 1 else lows) if f["i"] >= start and not f["swept"] and (f["price"] - e) * d > 0]
        lv = (min(c) if d == 1 else max(c)) if c else None
        return lv if lv is not None and abs(lv - e) / risk >= 1 else tp
    return tp


def engine_params(s):
    P = {**DEFAULT_ENGINE, **s.get("engine", {})}
    P["enabled"] = {**DEFAULT_ENGINE["enabled"], **P.get("enabled", {})}
    return P
_lock = UserLock()


def _closed(c, sec, t_end):
    return [x for x in c if x["t"] + sec <= t_end]


def _since(history, strat, t):
    return any(h["strategy"] == strat and int(h.get("setup_bar") or 0) >= t * 1000 for h in history)


def _active(history, strat):
    return any(h["strategy"] == strat and h["status"] in ACTIVE for h in history)


def _memo(cache, key, fn):
    if key not in cache:
        cache[key] = fn()
    return cache[key]


def evaluate(sym, h4, d, w, P, history, cache=None):
    """Setups on the last closed H4 bar. Uses only data closed at that bar (no lookahead)."""
    cache = {} if cache is None else cache
    i = len(h4) - 1
    if i < P["range_len"] + 5:
        return []
    bar, b2 = h4[i], h4[i - 2]
    t_end = bar["t"] + H4
    wc, dc = _closed(w, W1, t_end)[-150:], _closed(d, D1, t_end)[-400:]
    wk, dk = ("w", wc[-1]["t"] if wc else 0), ("d", dc[-1]["t"] if dc else 0)
    ph = _memo(cache, ("phase", wk), lambda: market_phase(wc))
    phase, bias = ph["phase"], ph["bias"]
    if phase == "undefined":
        return []
    a = atr(h4[: i + 1])
    spread = P["spread_pips"] * pip_size(sym)
    buf = P["sl_buf_atr"] * a + spread
    bull = bar["l"] > b2["h"] and bar["l"] - b2["h"] >= P["min_fvg_atr"] * a
    bear = bar["h"] < b2["l"] and b2["l"] - bar["h"] >= P["min_fvg_atr"] * a
    _, h4_lows = fractals(h4[max(0, i - 80): i + 1], P["frac_period"])
    h4_highs, _ = fractals(h4[max(0, i - 80): i + 1], P["frac_period"])
    w_highs, w_lows = _memo(cache, ("wfr", wk, P["frac_period"]), lambda: fractals(wc, P["frac_period"]))
    start = len(wc) - P["lookback_w"]
    ups = [f for f in w_highs if f["i"] >= start and not f["swept"] and f["price"] > bar["c"]]
    dns = [f for f in w_lows if f["i"] >= start and not f["swept"] and f["price"] < bar["c"]]
    up = min(ups, key=lambda f: f["price"]) if ups else None
    dn = max(dns, key=lambda f: f["price"]) if dns else None
    w_fvg = _memo(cache, ("wfvg", wk), lambda: fvgs(wc))
    d_fvg = _memo(cache, ("dfvg", dk), lambda: fvgs(dc))
    out = []

    def setup(st, direction, e, sl, tp, market, checks, tgt="fixed", tight=False, **extra):
        if not P["enabled"].get(st) or f"{sym}|{st}" in P["blocked"] or _active(history, st) or abs(e - sl) <= 0:
            return
        if P.get("skip") and {(r["dim"], r["value"]) for r in P["skip"]} & setup_dims(sym, st, direction, phase, bar["t"], tgt, checks):
            return
        sp = (P.get("stop_pair") or {}).get(f"{sym}|{st}") or (P.get("stop") or {}).get(st)
        if sp and (sp.get("buf") or sp.get("mult", 1) != 1):
            r0, rr0 = abs(e - sl), abs(tp - e) / abs(e - sl)
            r1 = r0 * sp.get("mult", 1) + sp.get("buf", 0) * a
            sl = e - direction * r1
            if sp.get("tp") == "rr":
                tp = e + direction * rr0 * r1
        mode = (P.get("target") or {}).get(st)
        if mode:
            tp = _retarget(mode, e, sl, tp, direction, w_highs, w_lows, start)
        cap = (P.get("range_tp_cap") or {}).get(st) if st in RANGE else None
        if cap and abs(tp - e) > cap * abs(e - sl):
            tp = e + direction * cap * abs(e - sl)
            extra = {**extra, "tp_capped": cap}
        hx = (P.get("hold_tp") or {}).get(f"{sym}|{st}")
        if hx:
            extra = {**extra, "hold_tp0": tp, "hold_x": hx}
            tp = tp + direction * hx * abs(e - sl)
        out.append({"symbol": sym, "strategy": st, "event": "setup", "bar_time": bar["t"] * 1000,
                    "direction": "long" if direction == 1 else "short", "order_type": "market" if market else "limit",
                    "entry": e, "sl": sl, "tp": tp, "rr": round(abs(tp - e) / abs(e - sl), 3),
                    "phase": phase, "phase_bias": bias, "spread": spread, "target_type": tgt, "tight": tight,
                    "checklist": checks, "origin": "engine", **extra})

    # S1: W fractal swept against trend → H4 FVG → market, stop beyond H4 fractal, 1:2
    if phase == "correction" and bias in ("up", "down"):
        long_ = bias == "up"
        fr = (w_lows if long_ else w_highs)
        if fr:
            f = fr[-1]
            confirm = f["t"] + (P["frac_period"] + 1) * W1
            k = next((j for j, c in enumerate(h4) if c["t"] >= confirm and (c["l"] < f["price"] if long_ else c["h"] > f["price"])), None)
            if k is not None and i - P["arm_bars"] <= k <= i and not _since(history, "S1", h4[k]["t"]):
                piv = (h4_lows if long_ else h4_highs)
                if long_ and bull and piv and piv[-1]["price"] < bar["c"]:
                    sl = piv[-1]["price"] - buf
                    setup("S1", 1, bar["c"], sl, bar["c"] + 2 * (bar["c"] - sl), True,
                          {"Снят W фрактал": True, "H4 FVG сформирован": True, "Стоп за H4 фракталом": True, "Фаза = коррекция": True})
                if not long_ and bear and piv and piv[-1]["price"] > bar["c"]:
                    sl = piv[-1]["price"] + buf
                    setup("S1", -1, bar["c"], sl, bar["c"] - 2 * (sl - bar["c"]), True,
                          {"Снят W фрактал": True, "H4 FVG сформирован": True, "Стоп за H4 фракталом": True, "Фаза = коррекция": True})

    # S2: D closed with body beyond opposite D FVG → H4 FVG → limit, target W FVG (min 1:2)
    s2_dir, s2_t = 0, None
    for j in range(len(dc) - 1, 0, -1):
        if dc[j]["t"] + D1 < t_end - P["arm_bars"] * H4:
            break
        for z in _memo(cache, ("dfvg_at", dc[j]["t"]), lambda: fvgs(dc[:j])):
            if z["dir"] == "bear" and dc[j]["c"] > z["top"] >= dc[j]["o"]:
                s2_dir, s2_t = 1, dc[j]["t"]
            if z["dir"] == "bull" and dc[j]["c"] < z["bottom"] <= dc[j]["o"]:
                s2_dir, s2_t = -1, dc[j]["t"]
        if s2_dir:
            break
    if s2_dir and not _since(history, "S2", s2_t) and ((s2_dir == 1 and bull) or (s2_dir == -1 and bear)):
        e = bar["l"] if s2_dir == 1 else bar["h"]
        sl = b2["h"] - buf if s2_dir == 1 else b2["l"] + buf
        risk = abs(e - sl)
        wz = w_fvg
        cands = [z["bottom"] for z in wz if z["dir"] == "bear" and z["bottom"] > e] if s2_dir == 1 else \
            [z["top"] for z in wz if z["dir"] == "bull" and z["top"] < e]
        tgt = (min(cands) if s2_dir == 1 else max(cands)) if cands else None
        ok = tgt is not None and abs(tgt - e) / risk >= 2
        setup("S2", s2_dir, e, sl, tgt if ok else e + s2_dir * 2 * risk, False,
              {"D закрылась телом за D FVG": True, "H4 FVG в сторону тренда": True, "Тейк до W FVG ≥ 2R": ok, "Спред в норме": True})

    # S3: W trend, H4 FVG, no opposite D FVG at 0.8–1.2R → limit; target W fractal (none → 1:3, <2R → 1:2 tight)
    if phase == "trend" and ((bias == "up" and bull) or (bias == "down" and bear)):
        dr = 1 if bias == "up" else -1
        e = bar["l"] if dr == 1 else bar["h"]
        sl = b2["h"] - buf if dr == 1 else b2["l"] + buf
        risk = abs(e - sl)
        near = any(z["dir"] == ("bear" if dr == 1 else "bull") and
                   0.8 <= ((z["bottom"] if dr == 1 else z["top"]) - e) * dr / risk <= 1.2 for z in d_fvg)
        if not near:
            fr = (up if dr == 1 else dn)
            fr_r = (fr["price"] - e) * dr / risk if fr else None
            tight = fr_r is not None and fr_r < 2
            tp = e + dr * 3 * risk if fr is None else (e + dr * 2 * risk if tight else fr["price"])
            setup("S3", dr, e, sl, tp, False,
                  {"Тренд W": True, "H4 FVG": True, "Нет D FVG в 0.8–1.2R": True, "Цель W фрактал ≥ 2R": bool(fr_r and fr_r >= 2)},
                  tgt="fractal" if fr and not tight else "fixed", tight=tight)

    # Range: H4 boundary deviation. R-A market at deviation, R-C limit at boundary retest. One re-entry.
    if phase == "range":
        rng = h4[i - P["range_len"]: i]
        r_hi, r_lo = max(c["h"] for c in rng), min(c["l"] for c in rng)
        key = f"{r_hi:.6g}|{r_lo:.6g}"
        dev_s = bar["h"] > r_hi + P["dev_atr"] * a and bar["c"] < r_hi
        dev_l = bar["l"] < r_lo - P["dev_atr"] * a and bar["c"] > r_lo
        if dev_s or dev_l:
            dr = -1 if dev_s else 1
            sl = bar["h"] + buf if dev_s else bar["l"] - buf
            tp = r_lo if dev_s else r_hi
            for st, e, market in (("R-A", bar["c"], True), ("R-C", r_hi if dev_s else r_lo, False)):
                used = sum(1 for h in history if h["strategy"] == st and h.get("range_key") == key)
                if used < 2:
                    setup(st, dr, e, sl, tp, market,
                          {"Боковик подтверждён": True, "Девиация границы H4": True, "Перезаход не использован": used == 0,
                           ("Вход на девиации" if market else "Возврат телом в диапазон"): True}, range_key=key)
    return out


def walk(tr, h4, P, cancel_bars):
    """Yields (bar_t, event, price, reason) over closed H4 bars after last processed one; pure."""
    long_ = tr["direction"] == "long"
    sign = 1 if long_ else -1
    setup_t = int(tr["setup_bar"]) // 1000
    last = tr.get("last_bar") or setup_t
    st, e, tp, be = tr["status"], tr["entry"], tr["tp"], tr.get("be", False)
    sl0 = tr.get("sl_initial", tr["sl"])
    sl = tr["sl"] if not be or (tr["sl"] - e) * sign > 0 else e
    sp = (P.get("stop_pair") or {}).get(f"{tr['symbol']}|{tr['strategy']}") or (P.get("stop") or {}).get(tr["strategy"]) or {}
    trail_at, t_on, frac, rng = sp.get("trail"), tr.get("trail_on", False), None, []
    for i, c in enumerate(h4):
        if trail_at:
            rng = (rng + [c["h"] - c["l"]])[-14:]
            if i >= 4:
                m = h4[i - 2]
                if long_ and m["l"] < min(h4[i - 4]["l"], h4[i - 3]["l"], h4[i - 1]["l"], c["l"]):
                    frac = m["l"]
                if not long_ and m["h"] > max(h4[i - 4]["h"], h4[i - 3]["h"], h4[i - 1]["h"], c["h"]):
                    frac = m["h"]
        if c["t"] <= last:
            continue
        ev = None
        if st == "pending":
            gap = (c["o"] <= sl or c["o"] >= tp) if long_ else (c["o"] >= sl or c["o"] <= tp)
            if gap:
                ev = ("gap_skip", c["o"], "гэп за стоп или тейк")
            elif (c["l"] <= e) if long_ else (c["h"] >= e):
                ev, st = ("fill", e, None), "open"
            elif (c["h"] >= tp) if long_ else (c["l"] <= tp):
                ev = ("cancel", c["c"], "цена дошла до тейка без исполнения")
            elif (c["t"] - setup_t) // H4 >= cancel_bars:
                ev = ("cancel", c["c"], f"не исполнен за {cancel_bars} свечей H4")
        elif st == "open":
            if (c["l"] <= sl) if long_ else (c["h"] >= sl):
                ev = ("sl", sl, None)
            elif (c["h"] >= tp) if long_ else (c["l"] <= tp):
                ev = ("tp", tp, None)
            elif trail_at and not t_on and ((c["h"] if long_ else c["l"]) - e) * sign >= trail_at * abs(e - sl0):
                ev, t_on = ("trail_on", None, None), True
            elif t_on and frac is not None and (frac - 0.1 * sum(rng) / len(rng) * sign - sl) * sign > 0 \
                    and (c["c"] - (frac - 0.1 * sum(rng) / len(rng) * sign)) * sign > 0:
                sl = frac - 0.1 * sum(rng) / len(rng) * sign
                ev = ("trail", sl, None)
            elif not be and (((P.get("be_on", True) and tr["strategy"] not in (P.get("be_skip") or [])) and ((c["h"] if long_ else c["l"]) - e) * sign >= P["be_at_r"] * abs(e - sl0))
                             or (tr.get("hold_tp0") and ((c["h"] if long_ else c["l"]) - e) * sign >= abs(tr["hold_tp0"] - e))):
                ev, be = ("breakeven", e, None), True
                sl = e if (e - sl) * sign > 0 else sl
        if ev:
            yield c["t"], ev[0], ev[1], ev[2]
            if ev[0] not in ("fill", "breakeven", "trail", "trail_on"):
                return
        else:
            yield c["t"], None, None, None


async def manage(tr, h4, P, cancel_bars):
    last = tr.get("last_bar") or int(tr["setup_bar"]) // 1000
    for t, ev, price, reason in walk(tr, h4, P, cancel_bars):
        last = t
        if ev:
            await process_event({"symbol": tr["symbol"], "strategy": tr["strategy"], "event": ev, "bar_time": t * 1000,
                                 "setup_bar": tr["setup_bar"], "price": price, "reason": reason})
    await db.trades.update_one({"id": tr["id"]}, {"$set": {"last_bar": last}})


async def scan_symbol(sym, s, P):
    h4, _ = await get_candles(sym, "H4", 500, fresh=True)
    d, _ = await get_candles(sym, "D", 300, fresh=True)
    w, _ = await get_candles(sym, "W", 120, fresh=True)
    history = await db.trades.find({"symbol": sym, "source": "live"}, {"_id": 0}).to_list(2000)
    manual = await db.trades.find({"symbol": sym, "source": "manual", "status": {"$in": ACTIVE}}, {"_id": 0}).to_list(200)
    for tr in [h for h in history if h["status"] in ACTIVE] + manual:
        await manage(tr, h4, P, s["limit_cancel_bars"])
    state = await db.engine_state.find_one({"_id": sym}) or {}
    res = {"symbol": sym, "bar": h4[-1]["t"], "setups": []}
    if state.get("last_bar") != h4[-1]["t"] and sym not in (s.get("disabled_pairs") or []):
        history = await db.trades.find({"symbol": sym, "source": "live"}, {"_id": 0}).to_list(2000)
        for p in evaluate(sym, h4, d, w, P, history):
            r = await process_event(p)
            res["setups"].append({"strategy": p["strategy"], "status": r.get("status")})
        await db.engine_state.replace_one({"_id": sym}, {"_id": sym, "last_bar": h4[-1]["t"], "at": now_iso()}, upsert=True)
    return res


async def scan(run_id=None):
    if _lock.locked():
        return {"status": "busy"}
    async with _lock:
        s = await get_settings()
        P = engine_params(s)
        sem = asyncio.Semaphore(4)

        async def one(sym):
            async with sem:
                try:
                    return await scan_symbol(sym, s, P)
                except Exception as e:  # noqa: BLE001
                    log.warning("scan %s failed: %s", sym, e)
                    return {"symbol": sym, "error": str(e)}

        results = await asyncio.gather(*(one(x) for x in s["pairs"]))
        doc = {"run_id": run_id, "at": now_iso(), "pairs": len(results),
               "errors": [r for r in results if "error" in r],
               "setups": [{"symbol": r["symbol"], **x} for r in results for x in r.get("setups", [])]}
        await db.engine_runs.insert_one(dict(doc))
        return doc
