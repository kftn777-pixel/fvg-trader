"""Public results showcase: the platform's strategy backtest (admin data), aggregated for guests. Fixed 1% risk per trade, no compounding."""
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter

import instruments
import tenant
from core import db
from stats import metrics

router = APIRouter(prefix="/api")
RISK_PCT = 1.0
TTL = 600
_cache = {"at": 0, "res": None}
GROUP_RU = {"forex": "Форекс", "indices": "Индексы", "stocks": "Акции США", "commodities": "Товары"}


def _day(t):
    return (t.get("closed_time") or t["setup_time"])[:10]


def _curve(rows, n=320):
    eq, peak, mdd, pts = 0.0, 0.0, 0.0, []
    for t in rows:
        eq += t["result_r"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
        d = _day(t)
        pts.append({"t": d, "ts": int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000), "r": round(eq, 2), "dd": round(eq - peak, 2)})
    step = max(1, len(pts) // n)
    return (pts[::step] + pts[-1:]) if pts else [], round(mdd, 2)


def _by(rows, keyf):
    g = defaultdict(list)
    for t in rows:
        g[keyf(t)].append(t["result_r"])
    return {k: metrics(v) for k, v in sorted(g.items())}


async def build():
    with tenant.as_user(await tenant.admin_user()):
        rows = await db.trades.find({"source": "backtest", "status": "closed", "result_r": {"$ne": None}},
                                    {"_id": 0, "symbol": 1, "strategy": 1, "direction": 1, "setup_time": 1, "closed_time": 1, "result_r": 1,
                                     "entry": 1, "sl": 1}).to_list(200000)
    rows = sorted((t for t in rows if t.get("entry") != t.get("sl")), key=_day)
    if not rows:
        return {"empty": True}
    curve, mdd = _curve(rows)
    first, last = _day(rows[0]), _day(rows[-1])
    years = max((int(last[:4]) - int(first[:4])) + (int(last[5:7]) - int(first[5:7])) / 12, 1 / 12)
    total = metrics([t["result_r"] for t in rows])
    months = _by(rows, lambda t: _day(t)[:7])
    by_year = [{"year": y, **m, "pct": round(m["total_r"] * RISK_PCT, 1)} for y, m in _by(rows, lambda t: _day(t)[:4]).items()]
    best = sorted(rows, key=lambda t: t["result_r"], reverse=True)[:12]
    wins = [t["result_r"] for t in rows if t["result_r"] > 0.05]
    return {
        "risk_pct": RISK_PCT, "period": [first, last], "years": round(years, 1),
        "total": total, "return_pct": round(total["total_r"] * RISK_PCT, 1), "yearly_pct": round(total["total_r"] * RISK_PCT / years, 1),
        "median_year_pct": round(statistics.median(y["pct"] for y in by_year), 1),
        "max_dd_r": mdd, "max_dd_pct": round(mdd * RISK_PCT, 1),
        "profitable_months": round(sum(1 for m in months.values() if m["total_r"] > 0) / len(months) * 100, 1), "months": len(months),
        "avg_win_r": round(sum(wins) / len(wins), 2) if wins else 0,
        "curve": curve, "by_year": by_year,
        "by_strategy": _by(rows, lambda t: t["strategy"]),
        "by_group": {GROUP_RU[k]: v for k, v in _by(rows, lambda t: instruments.group(t["symbol"])).items()},
        "best": [{"symbol": t["symbol"], "name": instruments.NAMES.get(t["symbol"], t["symbol"]), "strategy": t["strategy"],
                  "direction": t["direction"], "date": _day(t), "r": round(t["result_r"], 2)} for t in best],
        "pairs": len({t["symbol"] for t in rows}),
    }


@router.get("/showcase")
async def showcase():
    if not _cache["res"] or time.time() - _cache["at"] > TTL:
        _cache.update(res=await build(), at=time.time())
    return _cache["res"]
