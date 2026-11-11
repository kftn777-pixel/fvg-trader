"""Live W-breakout trades as journal rows (they live in `breakouts`, not `trades`) and open positions with floating profit."""
import asyncio
import logging
import re
from datetime import datetime, timezone
from core import db

log = logging.getLogger("positions")

BO_STATUS = {"open": "open", "pending": "pending", "tp": "closed", "sl": "closed", "timeout": "closed", "manual": "closed", "no_fill": "cancelled", "cancelled": "cancelled"}


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat() if t else None


def bo_row(e):
    tr = e["trade"]
    import autotrade
    return {"id": e["id"], "kind": "bo", "symbol": autotrade._base(e["symbol"]), "feed_symbol": e["symbol"], "name": e.get("name"), "strategy": "BO", "direction": tr["direction"],
            "phase": (e.get("phase") or {}).get("phase"), "entry": tr.get("entry"), "sl": tr.get("sl"), "tp": tr.get("tp"), "rr": tr.get("rr"),
            "target_type": None, "tp_label": tr.get("tp_label"), "status": BO_STATUS.get(tr.get("status"), tr.get("status")),
            "outcome": tr.get("status") if tr.get("status") in ("tp", "sl", "timeout", "manual") else None, "result_r": tr.get("result_r"),
            "manual": bool(tr.get("manual")), "manual_r": tr.get("manual_r"),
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


async def _odds(rows, px, orders, usd_r):
    """Advisor odds per row (missing ones — model not built / no group — are simply absent)."""
    import poscard

    async def one(r):
        try:
            return await poscard.row_odds({**r, "symbol": r.get("feed_symbol", r["symbol"])}, px.get(r.get("feed_symbol", r["symbol"])), orders.get(r["id"]), usd_r)
        except Exception:  # noqa: BLE001
            return None
    return dict(zip([r["id"] for r in rows], await asyncio.gather(*(one(r) for r in rows))))


async def pending_positions(live):
    """Live limit orders (engine + W breakouts) with current price and whether the broker holds the order."""
    import money
    main = await db.trades.find({"source": "live", "status": "pending"}, {"_id": 0, "events": 0, "checklist": 0, "analysis": 0}).to_list(200)
    rows = [{**t, "kind": "main"} for t in main] + await bo_rows(status="pending", limit=200)
    import autotrade
    held = {o["ref"] async for o in db.ea_orders.find({"ref": {"$in": [r["id"] for r in rows]}, "status": {"$in": autotrade.ACTIVE}, "foreign": {"$ne": True}}, {"_id": 0, "ref": 1})}
    syms = list({r.get("feed_symbol", r["symbol"]) for r in rows})
    px = dict(zip(syms, await asyncio.gather(*(_price(live, s) for s in syms))))
    odds = await _odds([{**r, "status": "pending"} for r in rows], px, {}, await money.current_risk())
    ranks = await _ranks(rows, odds)
    out = [{"id": r["id"], "kind": r["kind"], "symbol": r["symbol"], "strategy": r["strategy"], "direction": r["direction"], "entry": r["entry"],
            "sl": r.get("sl"), "tp": r.get("tp"), "price": px.get(r.get("feed_symbol", r["symbol"])), "in_broker": r["id"] in held, "setup_time": r.get("setup_time"),
            "odds": odds.get(r["id"]), "rank": ranks.get(r["id"])}
           for r in rows]
    out.sort(key=lambda x: x["setup_time"] or "", reverse=True)
    return {"rows": out, "n": len(out)}


async def manual_close(kind, tid, live):
    """User closed a live trade from the terminal: broker position/order (if any) gets a close command, the journal trade is closed
    at the current price (limit → cancelled). The manual result counts in result_r (whole history) and is marked outcome=manual."""
    import autotrade
    from core import now_iso
    from trades import notify, result_r
    if kind == "bo":
        e = await db.breakouts.find_one({"id": tid}, {"_id": 0, "id": 1, "symbol": 1, "trade": 1})
        tr = e and {**e["trade"], "symbol": e["symbol"], "status": BO_STATUS.get(e["trade"].get("status"))}
    else:
        tr = await db.trades.find_one({"id": tid}, {"_id": 0, "events": 0, "checklist": 0, "analysis": 0})
    if not tr or tr["status"] not in ("open", "pending"):
        raise ValueError("сделка уже закрыта или не найдена")
    now, pending = now_iso(), tr["status"] == "pending"
    price = None if pending else await _price(live, tr["symbol"])
    if not pending and price is None:
        raise ValueError("нет текущей цены инструмента — сделка не закрыта, попробуйте через минуту")
    o = await db.ea_orders.find_one({"ref": tid, "status": {"$in": autotrade.ACTIVE}, "foreign": {"$ne": True}}, {"_id": 0, "oid": 1})
    broker = (await autotrade.manual_close(o["oid"], 100) or "команда закрытия отправлена брокеру") if o else None
    r = result_r(tr, price) if price is not None else None
    if kind == "bo":
        upd = {"trade.status": "cancelled" if pending else "manual", "trade.manual": True, "trade.exit_t": int(datetime.now(timezone.utc).timestamp())}
        if not pending:
            upd.update({"trade.manual_r": r, "trade.exit_price": price})
        await db.breakouts.update_one({"id": tid}, {"$set": upd})
    else:
        upd = ({"status": "cancelled", "cancel_reason": "снято вручную", "closed_time": now, "manual": True} if pending else
               {"status": "closed", "outcome": "manual", "manual": True, "manual_r": r, "result_r": r, "exit_price": price, "closed_time": now})
        await db.trades.update_one({"id": tid}, {"$set": upd, "$push": {"events": {"event": "manual_cancel" if pending else "manual_close", "time": now, "price": price}}})
    sym = tr["symbol"].split(":")[-1]
    head = f"✋ <b>{'Лимит снят' if pending else 'Закрыто вручную'}</b> · <b>{sym}</b> {tr.get('strategy') or 'Пробой W'}"
    body = "" if pending or r is None else f"\nРезультат: <b>{r:+.2f}R</b> по {price} " + (" — входит в общую статистику, отдельно виден в «Ручные закрытия»" if kind != "bo" else "")
    try:
        await notify(head + body + (f"\nMT5/Bybit: {broker}" if broker else ""), tr.get("tg_message_id"))
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "status": "cancelled" if pending else "closed", "manual_r": r, "price": price, "broker": broker}


async def _ranks(rows, odds, sizes=None):
    """Per row: places/stars of the pair and of pair+strategy, the instrument's reversal after an opposite FVG, and (open) the verdict."""
    import autotrade as at
    import pairrank
    import posodds
    import verdict
    try:
        pairs, combos = await pairrank.lookup()
    except Exception as e:  # noqa: BLE001
        log.warning("pairrank: %s", e)
        pairs, combos = {}, {}
    inst = await posodds.inst_stats()
    cut = lambda v: v and {k: v.get(k) for k in ("place", "of", "stars", "n", "total_r", "avg_r", "total_usd", "avg_usd", "wr")}  # noqa: E731
    out = {}
    for r in rows:
        sym = r.get("feed_symbol", r["symbol"])
        p, c, ins = pairs.get(r["symbol"]) or pairs.get(sym), combos.get(f"{r['symbol']}|{r['strategy']}"), inst.get(at._base(sym)) or {}
        od = odds.get(r["id"]) or {}
        ctx = od.pop("_ctx", None)
        v = verdict.build({**ctx, "pair": p, "combo": c, "inst": ins, "rr": (sizes or {}).get(r["id"], {}).get("tp_r") or ctx["rr"]}) if ctx and sizes is not None else None
        out[r["id"]] = {"pair": cut(p), "combo": cut(c), "rev_pct": ins.get("rev_pct"), "rev_n": ins.get("rev_n"), "acc_tp": ins.get("acc_tp"),
                        "loss_pct": ins.get("loss_pct"), "verdict": v, **{k: od.get(k) for k in ("opp_now", "strong", "opp_max", "opp_n", "ref_ib", "rev_now")}}
    return out


async def _sizes(rows, px, orders, usd_r):
    """Per row: lots, position value in $, margin in $ (exact from the EA / Bybit, else value ÷ leverage) and the take in R and $."""
    import atsim
    import bybit_exec
    import poscard
    pm = ((await db.ea_state.find_one({"_id": "ea"}, {"pm": 1})) or {}).get("pm") or {}
    lev_mt5 = float((await atsim.margin_cfg()).get("lev") or 0)
    lev_by = float((await bybit_exec.config()).get("leverage") or 0)
    out = {}
    for r in rows:
        o, p = orders.get(r["id"]), px.get(r.get("feed_symbol", r["symbol"]))
        risk = abs((r.get("entry") or 0) - (r.get("sl") or 0))
        if not risk:
            continue
        sg = 1 if r["direction"] == "long" else -1
        r_now = sg * (p - r["entry"]) / risk if p is not None else 0.0
        per_r = (await poscard._per_r(o, risk, r_now) if o else None) or usd_r
        d = await db.mt5_symbols.find_one({"_id": o.get("symbol")}, {"tick_value": 1, "tick_size": 1}) if o and not o.get("bybit") and o.get("lots") else None
        if d and d.get("tick_size") and d.get("tick_value"):
            per_r = o["lots"] * d["tick_value"] / d["tick_size"] * risk
        value = per_r * (p or r["entry"]) / risk if per_r else None
        lev = lev_by if o and o.get("bybit") else lev_mt5
        exact = bool(o and (o["oid"] in pm or (o.get("bybit") and o.get("b_entry") and lev)))
        margin = (pm[o["oid"]] if o and o["oid"] in pm else o["lots"] * o["b_entry"] / lev if exact else (value / lev if value and lev else None))
        tp_r = round(abs(r["tp"] - r["entry"]) / risk, 2) if r.get("tp") else None
        out[r["id"]] = {"lots": o.get("lots") if o else None, "value_usd": round(value, 2) if value else None, "margin_usd": round(margin, 2) if margin else None,
                        "margin_exact": exact, "tp_r": tp_r, "tp_usd": round(tp_r * per_r, 2) if tp_r and per_r else None}
    return out


async def open_positions(live):
    """Open live trades (engine + W breakouts): current price, floating R, floating $ (broker when the EA / Bybit reports it, else R × risk)."""
    import money
    main = await db.trades.find({"source": "live", "status": "open"}, {"_id": 0, "events": 0, "checklist": 0, "analysis": 0}).to_list(200)
    rows = [{**t, "kind": "main"} for t in main] + await bo_rows(status="open", limit=200)
    refs = [r["id"] for r in rows]
    orders = {o["ref"]: o async for o in db.ea_orders.find({"ref": {"$in": refs}, "status": "filled", "foreign": {"$ne": True}},
                                                             {"_id": 0, "ref": 1, "oid": 1, "float_pnl": 1, "float_at": 1, "bybit": 1, "lots": 1, "partial": 1, "profit": 1,
                                                              "cgrid": 1, "symbol": 1, "ratio": 1, "b_entry": 1, "pc.early": 1, "pc.rev": 1})}
    syms = list({r.get("feed_symbol", r["symbol"]) for r in rows})
    px = dict(zip(syms, await asyncio.gather(*(_price(live, s) for s in syms))))
    risk_usd = await money.current_risk()
    odds = await _odds(rows, px, orders, risk_usd)
    sizes = await _sizes(rows, px, orders, risk_usd)
    ranks = await _ranks(rows, odds, sizes)
    try:
        import posttp
        post = await posttp.for_rows(rows)
    except Exception as e:  # noqa: BLE001
        log.warning("posttp: %s", e)
        post = {}
    out = []
    for r in rows:
        p, risk = px.get(r.get("feed_symbol", r["symbol"])), abs((r.get("entry") or 0) - (r.get("sl") or 0))
        fr = round((p - r["entry"]) / risk * (1 if r["direction"] == "long" else -1), 2) if p is not None and risk else None
        o = orders.get(r["id"])
        broker = o is not None and o.get("float_pnl") is not None
        usd = round(o["float_pnl"], 2) if broker else (round(fr * risk_usd, 2) if fr is not None else None)
        out.append({"id": r["id"], "kind": r["kind"], "symbol": r["symbol"], "strategy": r["strategy"], "direction": r["direction"], "entry": r["entry"],
                    "sl": r.get("sl"), "tp": r.get("tp"), "price": p, "float_r": fr, "float_usd": usd,
                    "usd_src": ("bybit" if o.get("bybit") else "mt5") if broker else "calc", "in_broker": o is not None, "oid": o and o["oid"],
                    "cgrid": bool(o and o.get("cgrid")), "odds": odds.get(r["id"]), "size": sizes.get(r["id"]), "rank": ranks.get(r["id"]), "post": post.get(r["id"]),
                    "realized_usd": o.get("profit") if o and o.get("partial") else None, "setup_time": r.get("setup_time")})
    out.sort(key=lambda x: x["setup_time"] or "", reverse=True)
    rs, us = [x["float_r"] for x in out if x["float_r"] is not None], [x["float_usd"] for x in out if x["float_usd"] is not None]
    return {"rows": out, "n": len(out), "total_r": round(sum(rs), 2), "total_usd": round(sum(us), 2), "risk_usd": round(risk_usd, 2)}
