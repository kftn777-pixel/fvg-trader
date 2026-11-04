"""Live W-breakout trades as journal rows (they live in `breakouts`, not `trades`) and open positions with floating profit."""
import asyncio
import re
from datetime import datetime, timezone
from core import db

BO_STATUS = {"open": "open", "pending": "pending", "tp": "closed", "sl": "closed", "timeout": "closed", "no_fill": "cancelled", "cancelled": "cancelled"}


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat() if t else None


def bo_row(e):
    tr = e["trade"]
    import autotrade
    return {"id": e["id"], "kind": "bo", "symbol": autotrade._base(e["symbol"]), "feed_symbol": e["symbol"], "name": e.get("name"), "strategy": "BO", "direction": tr["direction"],
            "phase": (e.get("phase") or {}).get("phase"), "entry": tr.get("entry"), "sl": tr.get("sl"), "tp": tr.get("tp"), "rr": tr.get("rr"),
            "target_type": None, "tp_label": tr.get("tp_label"), "status": BO_STATUS.get(tr.get("status"), tr.get("status")),
            "outcome": tr.get("status") if tr.get("status") in ("tp", "sl", "timeout") else None, "result_r": tr.get("result_r"),
            "setup_time": _iso(tr.get("order_t") or e.get("bar_t")), "closed_time": _iso(tr.get("exit_t")), "source": "live", "user_decision": {"entered": "took", "skipped": "skipped"}.get(e.get("user"))}


async def bo_rows(symbol=None, status=None, limit=500):
    q = {"backfill": {"$ne": True}, "trade.status": {"$in": [k for k, v in BO_STATUS.items() if not status or v == status]}}
    if symbol:
        q["symbol"] = {"$regex": f"(^|:){re.escape(symbol)}$"}
    docs = await db.breakouts.find(q, {"_id": 0, "charts": 0, "base": 0, "analysis": 0, "why": 0}).sort("trade.order_t", -1).to_list(limit)
    rows, seen = [], set()
    for e in docs:
        tr = e["trade"]
        k = (e["symbol"], tr.get("direction"), tr.get("entry"), tr.get("sl"), tr.get("tp"))
        if k not in seen:
            seen.add(k)
            rows.append(bo_row(e))
    return rows


async def _price(live, sym):
    """Forming bar close; else the last cached H4 close."""
    try:
        b = (await asyncio.wait_for(live(sym), 20)).get("bar")
        if b:
            return b["close"]
    except Exception:  # noqa: BLE001
        pass
    doc = await db.candle_cache.find_one({"_id": {"$regex": f"^[a-z0-9]+:(?:[A-Z]+:)?{re.escape(sym)}:H4$"}}, {"candles": {"$slice": -1}})
    return ((doc or {}).get("candles") or [{}])[-1].get("c")


async def open_positions(live):
    """Open live trades (engine + W breakouts): current price, floating R, floating $ (broker when the EA / Bybit reports it, else R × risk)."""
    import money
    main = await db.trades.find({"source": "live", "status": "open"}, {"_id": 0, "events": 0, "checklist": 0, "analysis": 0}).to_list(200)
    rows = [{**t, "kind": "main"} for t in main] + await bo_rows(status="open", limit=200)
    refs = [r["id"] for r in rows]
    orders = {o["ref"]: o async for o in db.ea_orders.find({"ref": {"$in": refs}, "status": "filled", "foreign": {"$ne": True}},
                                                             {"_id": 0, "ref": 1, "float_pnl": 1, "float_at": 1, "bybit": 1, "lots": 1, "partial": 1, "profit": 1})}
    syms = list({r.get("feed_symbol", r["symbol"]) for r in rows})
    px = dict(zip(syms, await asyncio.gather(*(_price(live, s) for s in syms))))
    risk_usd = await money.current_risk()
    out = []
    for r in rows:
        p, risk = px.get(r.get("feed_symbol", r["symbol"])), abs((r.get("entry") or 0) - (r.get("sl") or 0))
        fr = round((p - r["entry"]) / risk * (1 if r["direction"] == "long" else -1), 2) if p is not None and risk else None
        o = orders.get(r["id"])
        broker = o is not None and o.get("float_pnl") is not None
        usd = round(o["float_pnl"], 2) if broker else (round(fr * risk_usd, 2) if fr is not None else None)
        out.append({"id": r["id"], "kind": r["kind"], "symbol": r["symbol"], "strategy": r["strategy"], "direction": r["direction"], "entry": r["entry"],
                    "sl": r.get("sl"), "tp": r.get("tp"), "price": p, "float_r": fr, "float_usd": usd,
                    "usd_src": ("bybit" if o.get("bybit") else "mt5") if broker else "calc", "in_broker": o is not None,
                    "realized_usd": o.get("profit") if o and o.get("partial") else None, "setup_time": r.get("setup_time")})
    out.sort(key=lambda x: x["setup_time"] or "", reverse=True)
    rs, us = [x["float_r"] for x in out if x["float_r"] is not None], [x["float_usd"] for x in out if x["float_usd"] is not None]
    return {"rows": out, "n": len(out), "total_r": round(sum(rs), 2), "total_usd": round(sum(us), 2), "risk_usd": round(risk_usd, 2)}
