"""Take-profit grid: at 70% of the way to TP close 70% of the position and move the stop to breakeven; the other 30% close in 4 equal
parts at 77.5 / 85 / 92.5 / 100% (the last one is the TP itself). Backtest: every closed engine / breakout trade is replayed on its H4 bars
(conservative inside a bar: stop before targets on the entry bar of a level, breakeven checked from the next bar)."""
import asyncio
import time
from bisect import bisect_left
from core import db
from candles import get_candles
from tenant import PerUser

V = 1
STEPS = [(0.70, 0.70), (0.775, 0.075), (0.85, 0.075), (0.925, 0.075), (1.0, 0.075)]
H4 = 4 * 3600
_job = PerUser({"task": None, "done": 0, "total": 0})


def levels(entry, tp):
    return [entry + (tp - entry) * f for f, _ in STEPS]


def sim(tr, bars):
    """Gross R of the trade with the grid; None without bars covering it. tr: entry, sl, tp, dir, fill, end, outcome, exit_price, r_gross."""
    e, sl, tp, lg = tr["entry"], tr["sl"], tr["tp"], tr["dir"] == "long"
    risk = abs(e - sl)
    if not (risk and tp and tr.get("fill") and tr.get("end")):
        return None, False
    ts = [b["t"] for b in bars]
    i, j = bisect_left(ts, tr["fill"]), bisect_left(ts, tr["end"])
    if i >= len(bars) or j >= len(bars) or ts[i] > tr["fill"] + H4:
        return None, False
    R = lambda px: (px - e) / risk * (1 if lg else -1)  # noqa: E731
    up = (lambda b, x: b["h"] >= x) if lg else (lambda b, x: b["l"] <= x)
    dn = (lambda b, x: b["l"] <= x) if lg else (lambda b, x: b["h"] >= x)
    lv = levels(e, tp)
    k, hit_bar, real = 0, None, 0.0
    for n in range(i, j + 1):
        b = bars[n]
        if hit_bar is None:
            if dn(b, sl) or not up(b, lv[0]) or (n == j and tr["outcome"] != "tp" and dn(b, tr["exit_price"])):
                continue
            hit_bar = n
        elif dn(b, e):
            return round(real, 3), True
        while k < len(STEPS) and up(b, lv[k]):
            real += STEPS[k][1] * R(lv[k])
            k += 1
        if k == len(STEPS):
            return round(real, 3), True
    if hit_bar is None:
        return tr["r_gross"], False
    left = sum(w for _, w in STEPS[k:])
    px = tr["exit_price"] if tr["exit_price"] is not None else e
    return round(real + left * max(0.0, R(px)), 3), True


async def _bars(sym, t0):
    n = int(min(5000, max(500, (time.time() - t0) / H4 * 0.75 + 100)))
    try:
        return sorted((await asyncio.wait_for(get_candles(sym, "H4", n), 90))[0], key=lambda b: b["t"])
    except Exception:  # noqa: BLE001
        return []


def _net(gross, r, cost):
    return round(gross - ((cost or {}).get("r_gross", r) - r), 3)


async def _run():
    q_main = {"source": "backtest", "origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}, "grid.v": {"$ne": V}}
    q_bo = {"backfill": True, "trade.result_r": {"$ne": None}, "trade.grid.v": {"$ne": V}}
    main = await db.trades.find(q_main, {"_id": 0, "id": 1, "symbol": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "fill_t": 1, "close_t": 1,
                                         "outcome": 1, "exit_price": 1, "result_r": 1, "cost": 1}).to_list(None)
    bos = await db.breakouts.find(q_bo, {"_id": 0, "id": 1, "symbol": 1, "trade": 1}).to_list(None)
    by = {}
    for t in main:
        by.setdefault(t["symbol"], []).append(("m", t))
    for e in bos:
        by.setdefault(e["symbol"], []).append(("b", e))
    _job.update(done=0, total=len(main) + len(bos))
    for sym, items in by.items():
        t0 = min((x.get("fill_t") or 0) if k == "m" else (x["trade"].get("entry_t") or 0) for k, x in items) or time.time()
        bars = await _bars(sym, t0)
        for k, x in items:
            if k == "m":
                tr = {"entry": x["entry"], "sl": x["sl"], "tp": x["tp"], "dir": x["direction"], "fill": x.get("fill_t"), "end": x.get("close_t"),
                      "outcome": x.get("outcome"), "exit_price": x.get("exit_price"), "r_gross": (x.get("cost") or {}).get("r_gross", x["result_r"])}
                g, hit = sim(tr, bars)
                doc = {"v": V, "hit": hit, "r": _net(g, x["result_r"], x.get("cost")) if g is not None else x["result_r"], "nodata": g is None}
                await db.trades.update_one({"id": x["id"]}, {"$set": {"grid": doc}})
            else:
                t = x["trade"]
                risk = abs((t.get("entry") or 0) - (t.get("sl") or 0))
                px = t["entry"] + t["result_r"] * risk * (1 if t["direction"] == "long" else -1) if risk else None
                tr = {"entry": t.get("entry"), "sl": t.get("sl"), "tp": t.get("tp"), "dir": t["direction"], "fill": t.get("entry_t"), "end": t.get("exit_t"),
                      "outcome": "tp" if t.get("status") == "tp" else t.get("status"), "exit_price": px, "r_gross": t["result_r"]}
                g, hit = sim(tr, bars)
                await db.breakouts.update_one({"id": x["id"]}, {"$set": {"trade.grid": {"v": V, "hit": hit, "r": g if g is not None else t["result_r"], "nodata": g is None}}})
            _job["done"] += 1
    import atsim
    atsim._cache["key"] = None


async def ensure():
    """Starts the background replay of trades that have no grid result yet."""
    if _job["task"] and not _job["task"].done():
        return
    left = await db.trades.count_documents({"source": "backtest", "origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}, "grid.v": {"$ne": V}}) + \
        await db.breakouts.count_documents({"backfill": True, "trade.result_r": {"$ne": None}, "trade.grid.v": {"$ne": V}})
    if left:
        _job["task"] = asyncio.create_task(_run())


def job():
    busy = bool(_job["task"] and not _job["task"].done())
    return {"running": busy, "done": _job["done"] if busy else 0, "total": _job["total"] if busy else 0}


def recommend(sigs, base):
    """Pairs where the grid added R over the whole backtest, best first: [(pair, gain R, trades hit)]."""
    agg = {}
    for x in sigs:
        if x.get("rg") is None:
            continue
        a = agg.setdefault(base(x["symbol"]), [0.0, 0])
        a[0] += x["rg"] - x["r"]
        a[1] += 1 if x.get("ghit") else 0
    return sorted(((p, round(g, 2), n) for p, (g, n) in agg.items() if g > 0 and n), key=lambda z: -z[1])
