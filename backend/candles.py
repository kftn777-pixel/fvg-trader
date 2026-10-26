import logging
import random
import time
import httpx
from core import db, get_settings, oanda_creds
from analysis import fvgs, nearest_w_fractals, market_phase, atr
from cbrates import cb_series
from bankrates import bank_series
from tvfeed import fetch_tv

log = logging.getLogger("candles")
GRAN_SEC = {"H4": 14400, "D": 86400, "W": 604800}
TTL = {"H4": 600, "D": 1800, "W": 3600}
HOSTS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}
BASE_PRICE = {"XAU": 2350.0}
_demo_cache = {}


class CandlesUnavailable(Exception):
    pass


def _base(sym):
    if sym in ("XAUUSD",):
        return 2350.0
    ref = {"EUR": 1.08, "GBP": 1.27, "AUD": 0.66, "NZD": 0.61, "USD": 1.0, "CAD": 0.73, "CHF": 1.1, "JPY": 0.0066}
    return round(ref.get(sym[:3], 1) / ref.get(sym[3:], 1), 4)


def _aggregate(h4, sec, offset=0):
    out = {}
    for c in h4:
        k = (c["t"] - offset) // sec * sec + offset
        if k not in out:
            out[k] = {"t": k, "o": c["o"], "h": c["h"], "l": c["l"], "c": c["c"]}
        else:
            o = out[k]
            o["h"], o["l"], o["c"] = max(o["h"], c["h"]), min(o["l"], c["l"]), c["c"]
    return [out[k] for k in sorted(out)]


def demo_candles(sym):
    hour = int(time.time() // 14400)
    key = (sym, hour)
    if key in _demo_cache:
        return _demo_cache[key]
    rnd = random.Random(sym)
    n = 2600
    end = hour * 14400
    p = _base(sym)
    vol = p * 0.0018
    drift = 0.0
    h4 = []
    for i in range(n):
        if i % 120 == 0:
            drift = rnd.uniform(-0.35, 0.35) * vol
        o = p
        move = drift + rnd.gauss(0, vol) + (rnd.gauss(0, vol * 3) if rnd.random() < 0.03 else 0)
        c = o + move
        h = max(o, c) + abs(rnd.gauss(0, vol * 0.5))
        lo = min(o, c) - abs(rnd.gauss(0, vol * 0.5))
        h4.append({"t": end - (n - i) * 14400, "o": o, "h": h, "l": lo, "c": c})
        p = c
    res = {"H4": h4, "D": _aggregate(h4, 86400), "W": _aggregate(h4, 604800, 4 * 86400)}
    _demo_cache.clear()
    _demo_cache[key] = res
    return res


async def _fetch_oanda(sym, gran, count, token, env):
    instr = f"{sym[:3]}_{sym[3:]}"
    params = {"granularity": gran, "count": count, "price": "M", "dailyAlignment": 17,
              "alignmentTimezone": "America/New_York", "weeklyAlignment": "Monday"}
    async with httpx.AsyncClient(timeout=10) as cl:
        r = await cl.get(f"{HOSTS.get(env, HOSTS['practice'])}/v3/instruments/{instr}/candles",
                         params=params, headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
    out = []
    for x in r.json().get("candles", []):
        if not x.get("complete"):
            continue
        m = x["mid"]
        out.append({"t": int(float(x["time"])) if x["time"].replace(".", "").isdigit() else _ts(x["time"]),
                    "o": float(m["o"]), "h": float(m["h"]), "l": float(m["l"]), "c": float(m["c"])})
    return out


def _ts(s):
    from datetime import datetime
    return int(datetime.fromisoformat(s[:19] + "+00:00").timestamp())


async def get_candles(sym, gran, count=500, fresh=False):
    """Returns (candles, source). source: oanda|tradingview|cache|stale|demo|mt5|mt5+tv|tv (TradingView in place of MT5)."""
    s = await get_settings()
    token, acct, env = oanda_creds(s)
    src = s.get("candle_source", "tradingview")
    if src == "mt5":
        import mt5feed
        return await mt5feed.get(sym, gran, count, lambda a, g, n: _remote(s, "tradingview", a, g, n, False))
    if src == "demo" or (src == "oanda" and not token):
        return demo_candles(sym)[gran][-count:], "demo"
    return await _remote(s, src, sym, gran, count, fresh)


async def _remote(s, src, sym, gran, count, fresh):
    token, acct, env = oanda_creds(s)
    ex = (s.get("tv_exchange") or "OANDA").upper()
    key = f"{src}:{sym}:{gran}" if src != "tradingview" or ex == "OANDA" else f"{src}:{ex}:{sym}:{gran}"
    cached = await db.candle_cache.find_one({"_id": key})
    now = time.time()
    if not fresh and cached and cached["fetched"] + TTL[gran] > now and len(cached["candles"]) >= count:
        return cached["candles"][-count:], "cache"
    try:
        if src == "tradingview":
            import instruments
            data = await fetch_tv(instruments.tv(sym), gran, count, s.get("tv_exchange", "OANDA"))
        else:
            data = await _fetch_oanda(sym, gran, count, token, env)
        if not data:
            raise ValueError("empty")
        await db.candle_cache.replace_one({"_id": key}, {"_id": key, "candles": data, "fetched": now}, upsert=True)
        return data, src
    except Exception as e:  # noqa: BLE001
        log.warning("%s %s %s failed: %s", src, sym, gran, e)
        if cached:
            return cached["candles"][-count:], "stale"
        raise CandlesUnavailable(str(e))


async def _safe_bank(sym):
    try:
        return await bank_series(sym)
    except Exception as e:  # noqa: BLE001
        log.warning("bank series %s: %s", sym, e)
        return None


async def market_context(sym):
    h4, src = await get_candles(sym, "H4", 500)
    d, _ = await get_candles(sym, "D", 300)
    w_long, _ = await get_candles(sym, "W", 600)
    w = w_long[-120:]
    price = h4[-1]["c"]
    up, down, w_highs, w_lows = nearest_w_fractals(w, price)
    return {
        "symbol": sym, "source": src, "price": price,
        "h4": h4, "d": d, "w": w,
        "fvg_w": fvgs(w), "fvg_d": fvgs(d), "fvg_h4": fvgs(h4[-200:]),
        "w_highs": w_highs, "w_lows": w_lows,
        "frac_up": up, "frac_down": down,
        "frac_down_ext": None if down else nearest_w_fractals(w_long, price, lookback=len(w_long))[1],
        "phase": market_phase(w), "atr_h4": atr(h4),
        "cb": await cb_series(sym),
        "bank": await _safe_bank(sym),
    }
