"""Pair rating and places. History = closed backtest + live trades of the engine and W-breakout backfill; $ as in «Как в автоторговле»
(risk at the moment of each trade with the deposit growth), live trades held by the broker — their real profit. Score of a pair
(or pair+strategy) with ≥ 10 trades: half — percentile of the average trade (R and $), half — percentile of the total (R and $);
stars 1–5 by half a star, a pair losing in total gets at most 2. Stability: profitable months share, spread of the trade result,
longest losing streak. Plus per instrument: hit rate of the advisor's take forecasts and the reversal after the first opposite H4 FVG."""
import time
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

from core import db
from tenant import PerUser

MIN_N, TTL = 10, 600
_c = PerUser({"at": 0, "v": None})


def _norm(sym):
    """TradingView names of history trades (OANDA:FR40EUR, NASDAQ:NFLX) → the app symbol, so one pair is one row."""
    import instruments as ins
    if ":" not in sym:
        return sym
    rev = {v: k for k, v in ins.TV.items()}
    tail = sym.split(":", 1)[1]
    return rev.get(sym) or (tail if ins.tv(tail) == sym else sym)


async def _rows():
    import atsim
    import grid
    risk_at = await atsim.risk_at()
    prof = {o["ref"]: o["profit"] async for o in db.ea_orders.find({"source": "main", "status": "closed", "profit": {"$ne": None}, "foreign": {"$ne": True}},
                                                                     {"_id": 0, "ref": 1, "profit": 1})}
    out = []
    async for t in db.trades.find({"status": "closed", "result_r": {"$ne": None}, "source": {"$in": ["backtest", "live"]}},
                                  {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "result_r": 1, "setup_time": 1, "closed_time": 1, "source": 1}):
        t["setup_time"] = t.get("setup_time") or t.get("closed_time")
        if not t["setup_time"]:
            continue
        usd = prof.get(t["id"]) if t["source"] == "live" else None
        out.append((t["symbol"], t["strategy"], t["result_r"], usd if usd is not None else t["result_r"] * risk_at(t), t.get("closed_time") or t["setup_time"]))
    async for e in db.breakouts.find({"backfill": True, "trade.result_r": {"$ne": None}}, {"_id": 0, "symbol": 1, "trade": 1}):
        tr = grid._bo_tr(e["trade"])
        iso = datetime.fromtimestamp(tr["end"] or tr["fill"] or 0, timezone.utc).isoformat()
        out.append((e["symbol"], "BO", tr["r_gross"], tr["r_gross"] * risk_at({"setup_time": iso}), iso))
    return out


def _agg(xs):
    xs = sorted(xs, key=lambda x: x[2])
    rs, us = np.array([x[0] for x in xs]), np.array([x[1] for x in xs])
    months = defaultdict(float)
    streak = worst = 0
    for r, _, iso in xs:
        months[iso[:7]] += r
        streak = streak + 1 if r < -0.05 else 0
        worst = max(worst, streak)
    mv = np.array(list(months.values()))
    return {"n": len(xs), "total_r": round(float(rs.sum()), 2), "avg_r": round(float(rs.mean()), 3), "total_usd": round(float(us.sum()), 2),
            "avg_usd": round(float(us.mean()), 2), "wr": round(100 * float((rs > 0.05).mean()), 1), "months": len(mv),
            "pos_months": round(100 * float((mv > 0).mean()), 1), "std_r": round(float(rs.std()), 3), "max_ls": worst}


def _pct(vals):
    """Percentile rank 0…1 (ties share the rank)."""
    v = np.array(vals, float)
    if len(v) == 1:
        return np.ones(1)
    order = v.argsort().argsort().astype(float)
    for x in set(v.tolist()):
        m = v == x
        order[m] = order[m].mean()
    return order / (len(v) - 1)


def _rank(table, stab=False):
    ok = [k for k, v in table.items() if v["n"] >= MIN_N]
    if not ok:
        return
    col = lambda f: _pct([table[k][f] for k in ok])  # noqa: E731
    score = 0.5 * (col("avg_r") + col("avg_usd")) / 2 + 0.5 * (col("total_r") + col("total_usd")) / 2
    for k, sc, pl in zip(ok, score, (-score).argsort().argsort() + 1):
        v = table[k]
        stars = round((1 + 4 * sc) * 2) / 2
        v.update(score=round(100 * float(sc)), stars=min(stars, 2.0) if v["total_r"] <= 0 or v["total_usd"] <= 0 else stars, place=int(pl), of=len(ok))
    if stab:
        sc = 0.5 * col("pos_months") + 0.25 * (1 - col("std_r")) + 0.25 * (1 - col("max_ls"))
        for k, s, pl in zip(ok, sc, (-sc).argsort().argsort() + 1):
            table[k].update(stab=round(100 * float(s)), stab_place=int(pl))


async def compute():
    import autotrade as at
    import posodds
    rows = await _rows()
    by_p, by_c = defaultdict(list), defaultdict(list)
    for sym, st, r, u, iso in rows:
        sym = _norm(sym)
        by_p[sym].append((r, u, iso))
        by_c[f"{sym}|{st}"].append((r, u, iso))
    pairs = {k: {"symbol": k, **_agg(v)} for k, v in by_p.items()}
    combos = {k: {"symbol": k.split("|")[0], "strategy": k.split("|")[1], **_agg(v)} for k, v in by_c.items()}
    _rank(pairs, stab=True)
    _rank(combos)
    inst = await posodds.inst_stats()
    for p in pairs.values():
        p.update({k: v for k, v in (inst.get(at._base(p["symbol"])) or {}).items()})
    key = lambda v: (v.get("place") or 10 ** 6, -v["total_r"])  # noqa: E731
    return {"at": datetime.now(timezone.utc).isoformat(), "min_n": MIN_N, "pairs": sorted(pairs.values(), key=key),
            "combos": sorted(combos.values(), key=key), "advisor_model": bool(inst)}


async def get(force=False):
    if force or not _c["v"] or time.time() - _c["at"] > TTL:
        _c.update(v=await compute(), at=time.time())
    return _c["v"]


async def lookup():
    """(pair → row, pair|strategy → row) for the Terminal."""
    v = await get()
    return {p["symbol"]: p for p in v["pairs"]}, {f"{c['symbol']}|{c['strategy']}": c for c in v["combos"]}
