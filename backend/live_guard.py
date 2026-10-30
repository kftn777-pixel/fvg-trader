"""Live Margin Call guard for the MT5 executor — the same switch, threshold and mode as the backtest (bt_margin.guard*).
Reserve to Margin Call = (equity − used margin × MC level) ÷ equity, from the EA poll (equity, ACCOUNT_MARGIN) plus the estimated margin
of our orders not yet in the account (queued / sent / limit). Worst position = lowest total R of pair+strategy over the whole backtest."""
from datetime import datetime, timezone
import atsim
from core import db, get_settings, new_id, now_iso

STALE_S = 120
PENDING = ["queued", "confirm", "sent", "placed"]
LIVE = PENDING + ["filled"]


async def cfg():
    m = await atsim.margin_cfg()
    return m if m.get("on") and m.get("guard") else None


def _dist(eq, u, mc):
    return 100.0 if u <= 0 else ((eq - u * mc / 100) / eq * 100 if eq > 0 else -100.0)


def _est(o, risk, lev):
    d = abs((o.get("entry") or 0) - (o.get("sl") or 0))
    return risk * o["entry"] / d / lev if d and o.get("entry") and lev else 0.0


async def _kind(o):
    if o.get("kind"):
        return o["kind"]
    if o["source"] == "main":
        return ((await db.trades.find_one({"id": o["ref"]}, {"strategy": 1})) or {}).get("strategy", "")
    return o.get("name") or o.get("app_symbol")


async def snapshot(mg, freeing=()):
    """Account state with per-order margin shares; None without a fresh EA report. freeing: oids about to be closed (reversal)."""
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0}) or {}
    if not ea.get("at") or not ea.get("equity") or ea.get("margin_used") is None:
        return None
    if (datetime.now(timezone.utc) - datetime.fromisoformat(ea["at"])).total_seconds() > STALE_S:
        return None
    from autotrade import config
    risk = (ea.get("balance") or ea["equity"]) * (await config())["risk_pct"] / 100
    orders = await db.ea_orders.find({"status": {"$in": LIVE}, "bybit": {"$ne": True}, "foreign": {"$ne": True}, "source": {"$ne": "test"}},
                                     {"_id": 0, "events": 0}).sort("created_at", 1).to_list(None)
    closing = {c["oid"] async for c in db.ea_commands.find({"status": {"$in": ["new", "sent"]}, "action": {"$in": ["close", "cancel"]}}, {"oid": 1})}
    for o in orders:
        o["est"] = _est(o, risk, mg["lev"])
    filled = sum(o["est"] for o in orders if o["status"] == "filled")
    for o in orders:
        o["share"] = ea["margin_used"] * o["est"] / filled if o["status"] == "filled" and filled else (0.0 if o["status"] == "filled" else o["est"])
        o["closing"] = o["oid"] in closing or o["oid"] in freeing
    used = ea["margin_used"] + sum(o["share"] for o in orders if o["status"] != "filled") - sum(o["share"] for o in orders if o["closing"])
    return {"eq": ea["equity"], "used": max(0.0, used), "risk": risk, "mc": mg["mc"], "lev": mg["lev"], "orders": orders, "cur": ea.get("currency", "")}


async def _ranked(orders, below=None):
    score = await atsim.scores()
    out = []
    for o in orders:
        if o["closing"] or o["status"] == "sent":
            continue
        o["score"] = round(score.get(f"{o['source']}|{o['app_symbol']}|{await _kind(o)}", 0), 2)
        if below is None or o["score"] < below:
            out.append(o)
    return sorted(out, key=lambda o: (o["score"], o["created_at"]))


def _plan(xs, eq, u, mc, pct):
    plan, left = [], u
    for o in xs:
        if _dist(eq, left, mc) >= pct:
            break
        plan.append(o)
        left -= o["share"]
    return plan, left


async def _close(plan, why, d, pct):
    from autotrade import _base, _set
    for o in plan:
        note = f"защита маржи: запас до Margin Call {d:.1f}% ниже порога {pct:g}% — {why} (сумма R связки {o['score']:+g}R)"
        if o["status"] in ("queued", "confirm"):
            await _set(o["oid"], "cancelled", note)
        else:
            await db.ea_commands.insert_one({"id": new_id(), "oid": o["oid"], "action": "close" if o["status"] == "filled" else "cancel",
                                             "status": "new", "note": note, "at": now_iso()})
            await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"guard": why}, "$push": {"events": {"at": now_iso(), "status": o["status"], "note": note}}})
        await db.guard_log.insert_one({"at": now_iso(), "kind": "replace" if "замена" in why else "close", "symbol": _base(o["app_symbol"]),
                                       "source": o["source"], "dir": o["direction"], "score": o["score"], "dist": round(d, 1), "note": note})


async def _say(text):
    from autotrade import config
    from trades import notify
    if (await config()).get("alerts", True):
        await notify(text)


async def entry(source, app_sym, kind, entry_px, sl, freeing=()):
    """Check before queueing a new order: (allowed, oids to wait for, skip note)."""
    mg = await cfg()
    st = await snapshot(mg, freeing) if mg else None
    if not st:
        return True, [], ""
    eq, mc, pct = st["eq"], st["mc"], float(mg["guard_pct"])
    u = st["used"] + _est({"entry": entry_px, "sl": sl}, st["risk"], st["lev"])
    d = _dist(eq, u, mc)
    if d >= pct and eq >= u * max(mc, 100) / 100:
        return True, [], ""
    note = f"защита маржи: после входа запас до Margin Call был бы {d:.1f}% (порог {pct:g}%)"
    if mg["guard_mode"] != "replace":
        return False, [], note
    me = (await atsim.scores()).get(f"{source}|{app_sym}|{kind}", 0)
    plan, left = _plan(await _ranked(st["orders"], me), eq, u, mc, pct)
    if not plan or _dist(eq, left, mc) < pct:
        return False, [], note + " · заменить нечем: у открытых позиций статистика не хуже"
    await _close(plan, f"замена на {app_sym} (сумма R {me:+.2f}R)", d, pct)
    await _say(f"🛡 <b>Защита маржи · замена</b>\nЗакрываю {', '.join(o['app_symbol'] for o in plan)} ради {app_sym} с лучшей статистикой "
               f"({me:+.2f}R за бэктест): запас до Margin Call был бы {d:.1f}% — ниже порога {pct:g}%.")
    return True, [o["oid"] for o in plan], ""


async def sweep():
    """Every EA poll (close / replace modes): reserve below the threshold → close the worst positions until it is restored."""
    mg = await cfg()
    if not mg or mg["guard_mode"] not in ("close", "replace"):
        return None
    st = await snapshot(mg)
    if not st:
        return None
    eq, mc, pct = st["eq"], st["mc"], float(mg["guard_pct"])
    d = _dist(eq, st["used"], mc)
    if d >= pct:
        return None
    plan, _ = _plan(await _ranked(st["orders"]), eq, st["used"], mc, pct)
    if plan:
        await _close(plan, "закрыта худшая позиция", d, pct)
        await _say(f"🛡 <b>Защита маржи</b>\nЗапас до Margin Call {d:.1f}% — ниже порога {pct:g}%, закрываю худшие по статистике: "
                   + ", ".join(f"{o['app_symbol']} ({o['score']:+g}R)" for o in plan))
    return plan


async def status():
    mg = await atsim.margin_cfg()
    raw = {**atsim.MARGIN_DEFAULT, **((await get_settings()).get("bt_margin") or {})}
    on = bool(mg.get("on") and mg.get("guard"))
    st = await snapshot(mg)
    live = None
    if st:
        u = st["used"]
        live = {"dist": round(_dist(st["eq"], u, st["mc"]), 1), "equity": st["eq"], "used": round(u, 2), "level": round(st["eq"] / u * 100) if u > 0 else None,
                "mc": st["mc"], "lev": st["lev"], "cur": st["cur"], "orders": len(st["orders"])}
    log = await db.guard_log.find({}, {"_id": 0}).sort("at", -1).to_list(20)
    skips = await db.ea_orders.find({"status": "skipped", "reason": "margin_guard"}, {"_id": 0, "created_at": 1, "app_symbol": 1, "source": 1, "events": 1}).sort("created_at", -1).to_list(20)
    log += [{"at": s["created_at"], "kind": "skip", "symbol": s["app_symbol"], "source": s["source"], "note": s["events"][-1]["note"]} for s in skips]
    return {"on": on, "pct": mg.get("guard_pct"), "mode": mg.get("guard_mode"), "mode_ru": atsim.GUARD_MODES.get(mg.get("guard_mode"), ""),
            "margin_on": bool(mg.get("on")), "live": live, "log": sorted(log, key=lambda x: x["at"], reverse=True)[:20],
            "cfg": {k: mg[k] for k in ("on", "manual", "guard", "guard_pct", "guard_mode")} | {"lev": raw.get("lev", 100.0), "mc": raw.get("mc", 100.0)}}
