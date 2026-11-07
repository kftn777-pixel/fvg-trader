"""Public results showcase, built from the admin cabinet exactly like «Статистика» with «Как в автоторговле»: backtest engine trades the
autotrade would take with the current rules (limits, disabled combos, take-profit grid, W target, «По графику», margin guard), then from
the first live signal the forward trades. R curve = the «Статистика» portfolio curve; $ balance = the «как в автоторговле» compounding
balance (deposit × risk %, incl. W breakouts), continued by the forward trades."""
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
PROJ = {"_id": 0, "id": 1, "source": 1, "symbol": 1, "strategy": 1, "direction": 1, "setup_time": 1, "closed_time": 1, "result_r": 1}


def _day(t):
    return (t.get("closed_time") or t["setup_time"])[:10]


def _ms(iso):
    return int(datetime.fromisoformat(iso[:10]).replace(tzinfo=timezone.utc).timestamp() * 1000)


def _thin(pts, n=320):
    step = max(1, len(pts) // n)
    return (pts[::step] + pts[-1:]) if pts else []


def _curve(rows, fwd):
    """Cumulative R by close date; the forward part goes to its own key so the chart can colour it."""
    eq, peak, mdd, pts = 0.0, 0.0, 0.0, []
    for t in rows:
        eq += t["result_r"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
        d = _day(t)
        live = t["source"] == "live"
        pts.append({"t": d, "ts": _ms(d), "r": round(eq, 2), "dd": round(eq - peak, 2), "fwd": live})
    out = _thin(pts)
    for i, p in enumerate(out):
        p["r_bt"] = p["r"] if not p["fwd"] or (i + 1 < len(out) and not out[i + 1]["fwd"]) else None
        p["r_fwd"] = p["r"] if p["fwd"] or (i + 1 < len(out) and out[i + 1]["fwd"]) else None
    return out, round(mdd, 2)


def _balance(sim, live, fwd, risk):
    """«Как в автоторговле» balance up to the forward start, then compounding forward trades at the same risk %."""
    pts = [{"t": p["t"][:10], "ts": _ms(p["t"]), "bal": p["bal"], "fwd": False} for p in sim["curve"] if not fwd or p["t"] < fwd]
    bal = pts[-1]["bal"] if pts else sim["deposit"]
    for t in sorted(live, key=_day):
        bal *= 1 + t["result_r"] * risk / 100
        pts.append({"t": _day(t), "ts": _ms(_day(t)), "bal": round(bal, 2), "fwd": True})
    peak, dd = sim["deposit"], 0.0
    for p in pts:
        peak = max(peak, p["bal"])
        dd = max(dd, 1 - p["bal"] / peak)
    for i, p in enumerate(pts):
        p["bal_bt"] = p["bal"] if not p["fwd"] or (i + 1 < len(pts) and not pts[i + 1]["fwd"]) else None
        p["bal_fwd"] = p["bal"] if p["fwd"] or (i + 1 < len(pts) and pts[i + 1]["fwd"]) else None
    final = pts[-1]["bal"] if pts else sim["deposit"]
    return {"curve": pts, "deposit": sim["deposit"], "final": round(final, 2), "return_pct": round((final / sim["deposit"] - 1) * 100, 1),
            "max_dd_pct": round(max(dd * 100, sim["max_dd_pct"]), 1), "risk_pct": risk, "taken": sim["taken"],
            "with_bo": bool(sim["rules"]["sources"].get("bo"))}


def _by(rows, keyf):
    g = defaultdict(list)
    for t in rows:
        g[keyf(t)].append(t["result_r"])
    return {k: metrics(v) for k, v in sorted(g.items())}


async def _load():
    import atsim
    import autotrade
    with tenant.as_user(await tenant.admin_user()):
        sim = await atsim.run()
        rows = await db.trades.find({"source": {"$in": ["backtest", "live"]}, "status": "closed", "result_r": {"$ne": None}}, PROJ).to_list(200000)
        risk = (await autotrade.config())["risk_pct"]
    excl, over = set(sim["excluded_main"]), {**sim["grid_r"], **sim["guard_r"]}
    live = [t for t in rows if t["source"] == "live"]
    fwd = min((t["setup_time"] for t in live), default=None)
    bt = [{**t, "result_r": over.get(t["id"], t["result_r"])} for t in rows
          if t["source"] == "backtest" and t["id"] not in excl and (not fwd or t["setup_time"] < fwd)]
    return sim, sorted(bt + live, key=_day), live, fwd, risk


async def build():
    sim, rows, live, fwd, risk = await _load()
    if not rows:
        return {"empty": True}
    curve, mdd = _curve(rows, fwd)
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
        "curve": curve, "by_year": by_year, "balance": _balance(sim, live, fwd, risk),
        "basis": {"fwd_start": fwd[:10] if fwd else None, "n_fwd": len(live), "n_bt": len(rows) - len(live), "fwd_r": round(sum(t["result_r"] for t in live), 2)},
        "by_strategy": _by(rows, lambda t: t["strategy"]),
        "by_group": {GROUP_RU.get(k, k): v for k, v in _by(rows, lambda t: instruments.group(t["symbol"])).items()},
        "best": [{"symbol": t["symbol"], "name": instruments.NAMES.get(t["symbol"], t["symbol"]), "strategy": t["strategy"],
                  "direction": t["direction"], "date": _day(t), "r": round(t["result_r"], 2), "fwd": t["source"] == "live"} for t in best],
        "pairs": len({t["symbol"] for t in rows}),
    }


@router.get("/showcase")
async def showcase():
    if not _cache["res"] or time.time() - _cache["at"] > TTL:
        _cache.update(res=await build(), at=time.time())
    return _cache["res"]
