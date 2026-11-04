"""Take-profit grid: at `first_at` % of the way to TP close `first_pct` % of the position; the rest closes in `steps` equal parts spread
evenly from the first level to the far target `far` % (the last part is the new take). Optional: stop to breakeven and / or a trailing stop
(distance in R behind the price) after the first part. Backtest: every closed engine / breakout trade is replayed on its H4 bars
(conservative inside a bar: stop before targets, the moved stop is checked from the next bar) for every trailing distance."""
import asyncio
import time
from bisect import bisect_left
from core import db
from candles import get_candles
from tenant import PerUser

V = 3
DEFAULT = {"first_pct": 70.0, "first_at": 70.0, "steps": 4, "far": 100.0, "be": True, "trail": False, "trail_r": 1.0, "rr_on": False, "rr_max": 2.1,
           "range_only": False}
RANGE = ("R-A", "R-C")
TRAILS = [0.5, 0.75, 1.0, 1.5, 2.0, 3.0]
HORIZON = 300
H4 = 4 * 3600
_job = PerUser({"task": None, "done": 0, "total": 0, "sig": None})


def params(c):
    return {**DEFAULT, **((c or {}).get("grid_cfg") or {})}


def sig(g):
    return f"{V}:{g['first_pct']:g}:{g['first_at']:g}:{int(g['steps'])}:{g['far']:g}:{int(bool(g['be']))}"


def plan(g):
    """[(fraction of the way to TP, share of the position)]; the last item is the final take."""
    w1, f1 = g["first_pct"] / 100, g["first_at"] / 100
    n = int(g["steps"]) if w1 < 1 else 0
    return [(f1, w1)] + [(f1 + (g["far"] / 100 - f1) * k / n, (1 - w1) / n) for k in range(1, n + 1)]


def levels(entry, tp, g):
    return [entry + (tp - entry) * f for f, _ in plan(g)]


def cum(g):
    out, s = [], 0.0
    for _, w in plan(g):
        s += w
        out.append(round(s, 6))
    return out


def rr(entry, sl, tp):
    risk = abs((entry or 0) - (sl or 0))
    return round(abs(tp - entry) / risk, 3) if risk and tp and entry else None


def rr_ok(g, v):
    """«Только сделки с R:R меньше порога»: the grid applies when the planned R:R at entry is below rr_max."""
    return not g.get("rr_on") or (v is not None and v < g["rr_max"])


def scope_ok(g, key):
    """«Сетка только для боковых стратегий»: R-A / R-C."""
    return not g.get("range_only") or key.split("|")[1] in RANGE


def ckey(base, strategy):
    return f"{base}|{strategy}"


def tkey(v):
    return "off" if not v else f"{float(v):g}"


def sim(tr, bars, st, be, trail):
    """(gross R with the grid, grid hit) or (None, False) without bars. tr: entry, sl, tp, dir, fill, end, outcome, exit_price, r_gross."""
    e, sl, tp, lg = tr["entry"], tr["sl"], tr["tp"], tr["dir"] == "long"
    risk = abs((e or 0) - (sl or 0))
    if not (risk and tp and tr.get("fill") and tr.get("end")):
        return None, False
    ts = [b["t"] for b in bars]
    i, j = bisect_left(ts, tr["fill"]), bisect_left(ts, tr["end"])
    if i >= len(bars) or j >= len(bars) or ts[i] > tr["fill"] + H4:
        return None, False
    sg = 1 if lg else -1
    R = lambda px: (px - e) / risk * sg  # noqa: E731
    up = (lambda b, x: b["h"] >= x) if lg else (lambda b, x: b["l"] <= x)
    dn = (lambda b, x: b["l"] <= x) if lg else (lambda b, x: b["h"] >= x)
    better = (lambda a, b: max(a, b)) if lg else (lambda a, b: min(a, b))  # noqa: E731
    lv = [e + (tp - e) * f for f, _ in st]
    k, real, left, stop, hit = 0, 0.0, 1.0, sl, False
    end = min(len(bars) - 1, j + HORIZON) if tr["outcome"] == "tp" else j
    for n in range(i, end + 1):
        b = bars[n]
        if not hit:
            if n > j:
                break
            if dn(b, sl) or not up(b, lv[0]) or (n == j and tr["outcome"] != "tp" and dn(b, tr["exit_price"])):
                continue
            hit = True
        elif dn(b, stop):
            return round(real + left * R(stop), 3), True
        while k < len(st) and up(b, lv[k]):
            real += st[k][1] * R(lv[k])
            left -= st[k][1]
            k += 1
        if k == len(st) or left <= 1e-9:
            return round(real, 3), True
        if n == j and tr["outcome"] != "tp":
            px = tr["exit_price"] if tr["exit_price"] is not None else e
            return round(real + left * R(px), 3), True
        if be:
            stop = better(stop, e)
        if trail:
            stop = better(stop, (b["h"] if lg else b["l"]) - sg * trail * risk)
    if not hit:
        return tr["r_gross"], False
    return round(real + left * R(bars[end]["c"]), 3), True


def variants(tr, bars, g):
    st = plan(g)
    out, hit = {}, False
    for v in [None, *TRAILS]:
        r, h = sim(tr, bars, st, g["be"], v)
        if r is None:
            return None, False
        out[tkey(v)], hit = r, hit or h
    return out, hit


async def _bars(sym, t0):
    n = int(min(5000, max(500, (time.time() - t0) / H4 * 0.75 + 100)))
    try:
        return sorted((await asyncio.wait_for(get_candles(sym, "H4", n), 90))[0], key=lambda b: b["t"])
    except Exception:  # noqa: BLE001
        return []


async def _engine_p():
    from core import get_settings
    from engine import engine_params
    return engine_params(await get_settings())


async def levels_for(sym, P):
    import wtarget
    try:
        wb = (await asyncio.wait_for(get_candles(sym, "W", 400), 90))[0]
    except Exception:  # noqa: BLE001
        return None
    return wtarget.Levels(wb, P) if wb else None


def _net(gross, r, cost):
    return round(gross - ((cost or {}).get("r_gross", r) - r), 3)


def _main_tr(x):
    return {"entry": x["entry"], "sl": x["sl"], "tp": x["tp"], "dir": x["direction"], "fill": x.get("fill_t"), "end": x.get("close_t"),
            "outcome": x.get("outcome"), "exit_price": x.get("exit_price"), "r_gross": (x.get("cost") or {}).get("r_gross", x["result_r"]),
            "t_setup": int(x.get("setup_bar") or 0) // 1000 + H4, "be": bool(x.get("be"))}


def _bo_tr(t):
    risk = abs((t.get("entry") or 0) - (t.get("sl") or 0))
    px = t["entry"] + t["result_r"] * risk * (1 if t["direction"] == "long" else -1) if risk else None
    return {"entry": t.get("entry"), "sl": t.get("sl"), "tp": t.get("tp"), "dir": t["direction"], "fill": t.get("entry_t"), "end": t.get("exit_t"),
            "outcome": "tp" if t.get("status") == "tp" else t.get("status"), "exit_price": px, "r_gross": t["result_r"],
            "t_setup": t.get("order_t") or 0, "be": bool(t.get("be"))}


def wt_of(tr, bars, lv):
    """The trade with its take moved to the W fractal (None: no valid fractal) — transformed trade for replays."""
    import wtarget
    w = lv.at(tr["t_setup"], tr["entry"], tr["dir"]) if lv and tr.get("t_setup") else None
    if not wtarget.valid(w, tr["entry"], tr["sl"], tr["dir"]):
        return None
    return wtarget.transform(tr, bars, w, tr["entry"] if tr.get("be") else tr["sl"])


def _calc(items, bars, g, lv):
    out = []
    for k, x in items:
        tr = _main_tr(x) if k == "m" else _bo_tr(x["trade"])
        r0, cost = (x["result_r"], x.get("cost")) if k == "m" else (x["trade"]["result_r"], None)
        net = (lambda vs: {a: _net(b, r0, cost) for a, b in vs.items()} if vs else None) if k == "m" else (lambda vs: vs)  # noqa: E731
        vs, hit = variants(tr, bars, g)
        w = None
        t2 = wt_of(tr, bars, lv)
        if t2:
            v2, h2 = variants(t2, bars, g)
            w = {"tp": t2["tp"], "end": t2["end"], "r": _net(t2["r_gross"], r0, cost) if k == "m" else t2["r_gross"], "t": net(v2), "hit": h2} if v2 else None
        out.append((k, x["id"], net(vs), hit, w))
    return out


def _queries(s):
    return ({"source": "backtest", "origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}, "grid.v": {"$ne": s}},
            {"backfill": True, "trade.result_r": {"$ne": None}, "trade.grid.v": {"$ne": s}})


async def _run(g):
    s = sig(g)
    q_main, q_bo = _queries(s)
    main = await db.trades.find(q_main, {"_id": 0, "id": 1, "symbol": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "fill_t": 1, "close_t": 1,
                                         "outcome": 1, "exit_price": 1, "result_r": 1, "cost": 1, "setup_bar": 1, "be": 1}).to_list(None)
    bos = await db.breakouts.find(q_bo, {"_id": 0, "id": 1, "symbol": 1, "trade": 1}).to_list(None)
    by = {}
    for t in main:
        by.setdefault(t["symbol"], []).append(("m", t))
    for e in bos:
        by.setdefault(e["symbol"], []).append(("b", e))
    _job.update(done=0, total=len(main) + len(bos))
    P = await _engine_p()
    for sym, items in by.items():
        t0 = min((x.get("fill_t") or 0) if k == "m" else (x["trade"].get("entry_t") or 0) for k, x in items) or time.time()
        bars = await _bars(sym, t0)
        lv = await levels_for(sym, P)
        for k, tid, vs, hit, w in await asyncio.to_thread(_calc, items, bars, g, lv):
            doc = {"v": s, "hit": hit, "t": vs, "nodata": vs is None, "w": w}
            if k == "m":
                await db.trades.update_one({"id": tid}, {"$set": {"grid": doc}})
            else:
                await db.breakouts.update_one({"id": tid}, {"$set": {"trade.grid": doc}})
            _job["done"] += 1
    import atsim
    atsim._cache["key"] = None


async def ensure(c=None):
    """Starts the background replay of trades without a result for the current grid settings (restarts when they changed)."""
    if c is None:
        import autotrade
        c = await autotrade.config()
    g = params(c)
    s = sig(g)
    if _job["task"] and not _job["task"].done():
        if _job["sig"] == s:
            return
        _job["task"].cancel()
    q_main, q_bo = _queries(s)
    if await db.trades.count_documents(q_main) + await db.breakouts.count_documents(q_bo):
        _job["sig"] = s
        _job["task"] = asyncio.create_task(_run(g))


def job():
    busy = bool(_job["task"] and not _job["task"].done())
    return {"running": busy, "done": _job["done"] if busy else 0, "total": _job["total"] if busy else 0}


def _pick(xs, allow_trail):
    """Best variant over these signals: (variant key, R sum)."""
    opts = ["off", *(tkey(v) for v in TRAILS)] if allow_trail else ["off"]
    sums = {o: sum(x["gt"].get(o, x["gt"]["off"]) for x in xs) for o in opts}
    best = max(opts, key=lambda o: (round(sums[o], 6), o == "off"))
    return best, sums[best]


def table(sigs, g, oos):
    """Per pair × strategy: R without grid, with grid (trailing off) and with the best trailing distance; the gain decides the recommendation.
    oos: choice made on the first half of the backtest (by time), result shown on the second half."""
    xs = [x for x in sigs if x.get("gt")]
    mid = sorted(x["t0"] for x in xs)[len(xs) // 2] if xs else 0
    by = {}
    for x in xs:
        by.setdefault(x["ckey"], []).append(x)
    rows = []
    for key, items in by.items():
        h1 = [x for x in items if x["t0"] < mid] if oos else items
        h2 = [x for x in items if x["t0"] >= mid] if oos else []
        best, best_r = _pick(h1, g["trail"]) if h1 else ("off", 0.0)
        base = sum(x.get("r0", x["r"]) for x in h1)
        grid_off = sum(x["gt"]["off"] for x in h1)
        row = {"key": key, "pair": key.split("|")[0], "strategy": key.split("|")[1], "n": len(items), "hit": sum(1 for x in items if x.get("ghit")),
               "base_r": round(base, 2), "grid_r": round(grid_off, 2), "trail": None if best == "off" else float(best), "best_r": round(best_r, 2),
               "gain_r": round(best_r - base, 2)}
        if oos:
            b2 = sum(x.get("r0", x["r"]) for x in h2)
            g2 = sum(x["gt"].get(best, x["gt"]["off"]) for x in h2)
            row.update(n1=len(h1), n2=len(h2), base2_r=round(b2, 2), best2_r=round(g2, 2), gain2_r=round(g2 - b2, 2) if h2 else None,
                       income2_r=round(sum(x["r"] for x in h2), 2) if h2 else None)
        row["rec"] = row["gain_r"] > 0 and row["hit"] > 0
        rows.append(row)
    rows.sort(key=lambda r: -r["gain_r"])
    return {"rows": rows, "mid": mid}
