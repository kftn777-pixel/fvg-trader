"""Facts for the advisor: open MT5 positions grouped by instrument, with market structure now, the instrument's history and news."""
import asyncio
import logging
import time
from datetime import datetime, timezone

import advisor_news as news
import instruments
from analysis import atr, fractals, fvgs, market_phase, nearest_w_fractals
from candles import get_candles
from core import STRATEGY_NAMES, db, get_settings
from stats import metrics
from tvfeed import fetch_tv, live_bar

log = logging.getLogger("advisor_facts")
H = 4


async def positions():
    q = {"status": "filled", "bybit": {"$ne": True}, "source": {"$ne": "test"}, "foreign": {"$ne": True}}
    return await db.ea_orders.find(q, {"_id": 0, "events": {"$slice": -10}}).sort("created_at", 1).to_list(50)


def _rd(x, dg):
    return round(x, dg) if x is not None else None


async def price_of(sym, fallback):
    s = await get_settings()
    try:
        b = await asyncio.wait_for(live_bar(instruments.tv(sym), "H1", s.get("tv_exchange", "OANDA")), 20)
        if b:
            return b["c"]
    except Exception:  # noqa: BLE001
        pass
    return fallback


async def h1_bars(sym, n=60):
    s = await get_settings()
    try:
        return await asyncio.wait_for(fetch_tv(instruments.tv(sym), "H1", n, s.get("tv_exchange", "OANDA")), 45), 3600
    except Exception as e:  # noqa: BLE001
        log.info("H1 %s: %s — using H4", sym, e)
        h4, _ = await get_candles(sym, "H4", max(n // 4, 10))
        return h4, 14400


def _frac_levels(c, price):
    highs, lows = fractals(c)
    up = min((f["price"] for f in highs if not f["swept"] and f["price"] > price), default=None)
    dn = max((f["price"] for f in lows if not f["swept"] and f["price"] < price), default=None)
    return up, dn


def _zones(c, tf, price):
    z = fvgs(c)
    above = sorted((x for x in z if x["bottom"] > price), key=lambda x: x["bottom"])[:2]
    below = sorted((x for x in z if x["top"] < price), key=lambda x: -x["top"])[:2]
    inside = [x for x in z if x["bottom"] <= price <= x["top"]]
    f = lambda x: {"tf": tf, "dir": x["dir"], "bottom": x["bottom"], "top": x["top"]}  # noqa: E731
    return [f(x) for x in above], [f(x) for x in below], [f(x) for x in inside]


def _continuation(h4):
    """How often the next 4 h kept the direction of the previous 24 h, and the average 4 h move in ATR."""
    same, n, moves = 0, 0, []
    for i in range(20, len(h4) - 1):
        a = atr(h4[i - 14:i + 1])
        if not a:
            continue
        mom = h4[i]["c"] - h4[i - 6]["c"]
        nxt = h4[i + 1]["c"] - h4[i]["c"]
        moves.append(abs(nxt) / a)
        if abs(mom) > 0.5 * a and nxt:
            n += 1
            same += (mom > 0) == (nxt > 0)
    return {"continuation_4h_pct": round(same / n * 100) if n else None, "avg_4h_move_atr": round(sum(moves) / len(moves), 2) if moves else None, "samples": n}


async def _history(sym, kinds):
    rows = await db.trades.find({"symbol": sym, "status": "closed", "result_r": {"$ne": None}}, {"_id": 0, "result_r": 1, "strategy": 1, "analysis": 1}).to_list(5000)
    bo = await db.breakouts.find({"symbol": sym, "trade.result_r": {"$ne": None}}, {"_id": 0, "trade.result_r": 1}).to_list(5000)
    m = lambda xs: {k: v for k, v in metrics(xs).items() if k in ("n", "winrate", "expectancy", "total_r")}  # noqa: E731
    out = {"pair_all": m([x["result_r"] for x in rows])}
    for k in kinds:
        xs = [x for x in rows if x.get("strategy") == k] if k != "BO" else []
        out[f"strategy_{k}"] = m([x["result_r"] for x in xs] if k != "BO" else [b["trade"]["result_r"] for b in bo])
        mfe = [x["analysis"]["mfe"] for x in xs if (x.get("analysis") or {}).get("mfe") is not None]
        if mfe:
            out[f"strategy_{k}"]["avg_mfe_r"] = round(sum(mfe) / len(mfe), 2)
    return out


def _pos(o, price):
    risk = abs(o["entry"] - o["sl"]) if o.get("sl") else 0
    sgn = 1 if o["direction"] == "long" else -1
    r_now = round(sgn * (price - o["entry"]) / risk, 2) if risk else None
    since = datetime.fromisoformat(o["created_at"])
    be = bool(o.get("sl") and abs(o["sl"] - o["entry"]) < 1e-9) or any("безубыт" in (e.get("note") or "") for e in o.get("events") or [])
    dg = o.get("digits") or 5
    return {"oid": o["oid"], "direction": o["direction"], "strategy": STRATEGY_NAMES.get(o.get("kind"), o.get("kind") or o.get("name") or o["source"]),
            "entry": o["entry"], "sl": o.get("sl"), "tp": o.get("tp"), "lots": o.get("lots"), "r_now": r_now,
            "tp_r": round(abs(o["tp"] - o["entry"]) / risk, 2) if risk and o.get("tp") else None, "pnl": o.get("float_pnl"),
            "hours_in_trade": round((datetime.now(timezone.utc) - since).total_seconds() / 3600, 1), "be_moved": be,
            "grid": bool(o.get("grid")), "partial_closed": bool(o.get("partial")), "digits": dg}


async def instrument(sym, orders, with_headlines=True):
    h4, _ = await get_candles(sym, "H4", 500)
    d, _ = await get_candles(sym, "D", 250)
    w, _ = await get_candles(sym, "W", 160)
    price = await price_of(sym, h4[-1]["c"])
    a4, ad = atr(h4), atr(d)
    dg = max(o.get("digits") or 5 for o in orders)
    up4, dn4 = _frac_levels(h4[-300:], price)
    wu, wd, _, _ = nearest_w_fractals(w, price)
    za4, zb4, zi4 = _zones(h4[-300:], "H4", price)
    zad, zbd, zid = _zones(d, "D", price)
    ph = market_phase(w)
    last6 = h4[-6:]
    cal, heads = await asyncio.gather(news.calendar(sym), news.headlines(sym) if with_headlines else asyncio.sleep(0, []))
    now = datetime.now(timezone.utc).isoformat()
    return {
        "symbol": instruments.BYBIT.get(sym) or sym.split(":")[-1], "app_symbol": sym, "name": instruments.NAMES.get(sym.split(":")[-1], ""), "price": price, "digits": dg,
        "positions": [_pos(o, price) for o in orders],
        "market": {"atr_h4": _rd(a4, dg), "atr_d": _rd(ad, dg), "vol_ratio": round(atr(h4, 5) / atr(h4, 50), 2) if atr(h4, 50) else None,
                   "phase_w": ph.get("phase"), "bias_w": ph.get("bias"),
                   "mom_24h_atr": round((price - h4[-7]["c"]) / a4, 2) if a4 else 0, "d_slope_10d_atr": round((d[-1]["c"] - d[-11]["c"]) / ad, 2) if ad and len(d) > 11 else 0,
                   "range_24h": [min(x["l"] for x in last6), max(x["h"] for x in last6)]},
        "levels": {"h4_fractal_up": up4, "h4_fractal_down": dn4, "w_fractal_up": wu and wu["price"], "w_fractal_down": wd and wd["price"],
                   "fvg_above": za4 + zad, "fvg_below": zb4 + zbd, "inside_fvg": zi4 + zid},
        "history": {**await _history(sym, {o.get("kind") or ("BO" if o["source"] == "bo" else "") for o in orders} - {""}), **_continuation(h4[-500:])},
        "calendar": {"recent": [e for e in cal if e["at"] <= now][-6:], "upcoming": [e for e in cal if e["at"] > now][:8]},
        "headlines": heads or [],
        "at": time.time(),
    }


async def build(orders, with_headlines=True):
    by = {}
    for o in orders:
        by.setdefault(o.get("app_symbol") or o["symbol"], []).append(o)
    res = await asyncio.gather(*(instrument(s, os_, with_headlines) for s, os_ in by.items()), return_exceptions=True)
    out = []
    for s, r in zip(by, res):
        if isinstance(r, Exception):
            log.warning("advisor facts %s: %s", s, r)
        else:
            out.append(r)
    return out
