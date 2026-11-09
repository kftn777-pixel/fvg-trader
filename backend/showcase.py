"""Public results showcase = the admin's «Статистика» with «Как в автоторговле», tab for tab (Все / Бэктест / Форвард): the same trades
(atsim.as_view), the same totals and portfolio R curve; the $ balance is the same «Бэктест как в автоторговле» block (atsim.run)."""
import asyncio
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter

import instruments
import tenant
from core import db
from stats import metrics

router = APIRouter(prefix="/api")
RISK_PCT = 1.0
TTL = 15
_cache = {}
_lock = asyncio.Lock()
GROUP_RU = {"forex": "Форекс", "indices": "Индексы", "stocks": "Акции США", "commodities": "Товары"}
PROJ = {"_id": 0, "id": 1, "source": 1, "symbol": 1, "strategy": 1, "direction": 1, "setup_time": 1, "closed_time": 1, "result_r": 1}


def _day(t):
    return (t.get("closed_time") or t["setup_time"])[:10]


def _ms(iso):
    return int(datetime.fromisoformat(iso[:10]).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _thin(pts, n=320):
    step = max(1, len(pts) // n)
    return (pts[::step] + pts[-1:]) if pts else []


def _split(pts, key):
    """Two series so the chart can colour the forward period; neighbours share the joint point."""
    for i, p in enumerate(pts):
        nxt = pts[i + 1]["fwd"] if i + 1 < len(pts) else p["fwd"]
        p[f"{key}_bt"] = p[key] if not p["fwd"] or not nxt else None
        p[f"{key}_fwd"] = p[key] if p["fwd"] or nxt else None
    return pts


def _curve(rows, fwd):
    """«Кривая капитала · портфель» of Статистика: cumulative R in close order."""
    eq, peak, mdd, pts = 0.0, 0.0, 0.0, []
    for t in rows:
        eq += t["result_r"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
        d = _day(t)
        pts.append({"t": d, "ts": _ms(d), "r": round(eq, 2), "dd": round(eq - peak, 2), "fwd": bool(fwd) and d >= fwd[:10]})
    return _split(_thin(pts), "r"), round(mdd, 2)


def _balance(sim):
    """Exactly the «Бэктест как в автоторговле» panel of Статистика."""
    pts = [{"t": p["t"][:10], "ts": _ms(p["t"]), "bal": p["bal"]} for p in sim["curve"]]
    return {"curve": pts, "deposit": sim["deposit"], "final": sim["final"], "return_pct": sim["return_pct"], "max_dd_pct": sim["max_dd_pct"],
            "risk_pct": sim["rules"]["risk_pct"], "taken": sim["taken"], "signals": sim["signals"], "with_bo": bool(sim["rules"]["sources"].get("bo", True))}


def _by(rows, keyf):
    g = defaultdict(list)
    for t in rows:
        g[keyf(t)].append(t["result_r"])
    return {k: metrics(v) for k, v in sorted(g.items())}


async def _load(source):
    import atsim
    q = {"status": "closed", "result_r": {"$ne": None}, "source": source if source != "all" else {"$ne": "manual"}}
    with tenant.as_user(await tenant.admin_user()):
        rows = await atsim.as_view(await db.trades.find(q, PROJ).to_list(200000), source, True)
        sim = await atsim.run() if source != "live" else None
        fwd = (await db.trades.find_one({"source": "live", "status": "closed", "result_r": {"$ne": None}}, {"_id": 0, "setup_time": 1},
                                        sort=[("setup_time", 1)]) or {}).get("setup_time") if source != "backtest" else None
    return sim, sorted(rows, key=lambda t: t.get("closed_time") or t["setup_time"]), fwd


async def build(source="all"):
    sim, rows, fwd = await _load(source)
    if not rows:
        return {"empty": True, "source": source}
    curve, mdd = _curve(rows, fwd)
    first, last = _day(rows[0]), _day(rows[-1])
    years = max((int(last[:4]) - int(first[:4])) + (int(last[5:7]) - int(first[5:7])) / 12, 1 / 12)
    total = metrics([t["result_r"] for t in rows])
    months = _by(rows, lambda t: _day(t)[:7])
    by_year = [{"year": y, **m, "pct": round(m["total_r"] * RISK_PCT, 1)} for y, m in _by(rows, lambda t: _day(t)[:4]).items()]
    best = sorted(rows, key=lambda t: t["result_r"], reverse=True)[:12]
    wins = [t["result_r"] for t in rows if t["result_r"] > 0.05]
    n_src = defaultdict(int)
    for t in rows:
        n_src[t["source"]] += 1
    return {
        "source": source, "risk_pct": RISK_PCT, "period": [first, last], "years": round(years, 1),
        "total": total, "return_pct": round(total["total_r"] * RISK_PCT, 1), "yearly_pct": round(total["total_r"] * RISK_PCT / years, 1),
        "median_year_pct": round(statistics.median(y["pct"] for y in by_year), 1),
        "max_dd_r": mdd, "max_dd_pct": round(mdd * RISK_PCT, 1),
        "profitable_months": round(sum(1 for m in months.values() if m["total_r"] > 0) / len(months) * 100, 1), "months": len(months),
        "avg_win_r": round(sum(wins) / len(wins), 2) if wins else 0,
        "curve": curve, "by_year": by_year, "balance": _balance(sim) if sim else None,
        "basis": {"fwd_start": fwd[:10] if fwd else None, "n_fwd": n_src["live"], "n_bt": n_src["backtest"], "n_demo": n_src["demo"]},
        "by_strategy": _by(rows, lambda t: t["strategy"]),
        "by_group": {GROUP_RU.get(k, k): v for k, v in _by(rows, lambda t: instruments.group(t["symbol"])).items()},
        "best": [{"symbol": t["symbol"], "name": instruments.NAMES.get(t["symbol"], t["symbol"]), "strategy": t["strategy"],
                  "direction": t["direction"], "date": _day(t), "r": round(t["result_r"], 2), "fwd": t["source"] == "live"} for t in best],
        "pairs": len({t["symbol"] for t in rows}),
    }


@router.get("/showcase")
async def showcase(source: Literal["all", "backtest", "live"] = "all"):
    import atsim
    async with _lock:
        with tenant.as_user(await tenant.admin_user()):
            key = id(await atsim.run()) if source != "live" else None
        c = _cache.get(source)
        if not c or c["key"] != key or time.time() - c["at"] > TTL:
            c = _cache[source] = {"res": await build(source), "at": time.time(), "key": key}
    return c["res"]
