"""Bybit MT5 auto-trading bridge: signals -> order queue -> EA (polls /api/ea/poll, reports via /api/ea/report).
Semi-auto: order is queued when the user presses 'Вошёл'/'Взял'. Full auto: every new signal is queued."""
import secrets
from datetime import datetime, timezone
from core import db, new_id, now_iso, get_settings, save_settings

DEFAULT = {"enabled": False, "full_auto": False, "risk_pct": 0.5, "max_open": 5, "daily_loss_pct": 3.0, "halted": False,
           "sources": {"main": True, "bo": True}, "suffix": "", "symbol_map": {}, "token": "", "demo_ok": False}
ACTIVE = ["queued", "sent", "placed", "filled"]


async def config():
    s = await get_settings()
    c = {**DEFAULT, **(s.get("autotrade") or {})}
    if not c["token"]:
        c["token"] = secrets.token_urlsafe(18)
        await save_settings({"autotrade": c})
    return c


async def save(patch):
    c = {**(await config()), **patch}
    await save_settings({"autotrade": c})
    return c


def mt5_symbol(c, app_sym):
    import instruments
    base = instruments.BYBIT.get(app_sym) or app_sym.split(":")[-1]
    return c["symbol_map"].get(base) or (base + c["suffix"])


async def _enqueue(source, ref, app_sym, name, direction, kind, entry, sl, tp, be_at, via):
    c = await config()
    if not c["enabled"] or c["halted"] or (source != "test" and not c["sources"].get(source)):
        if via == "manual":
            why = "автоторговля выключена" if not c["enabled"] else "стоп всё" if c["halted"] else "источник сигналов выключен"
            await _log(source, ref, app_sym, "skipped", f"«Вошёл» не отправлено в MT5: {why}")
        return None
    if await db.ea_orders.find_one({"source": source, "ref": ref, "status": {"$in": ACTIVE + ["closed"]}}, {"_id": 1}):
        return None
    if await db.ea_orders.count_documents({"status": {"$in": ACTIVE}}) >= c["max_open"]:
        await _log(source, ref, app_sym, "skipped", f"лимит открытых сделок {c['max_open']}")
        return None
    entry, sl, tp, be_at = (float(f"{x:.7g}") if x else x for x in (entry, sl, tp, be_at))
    o = {"id": new_id(), "oid": secrets.token_hex(5), "source": source, "ref": ref, "app_symbol": app_sym, "name": name, "symbol": mt5_symbol(c, app_sym),
         "direction": direction, "type": kind, "entry": entry, "sl": sl, "tp": tp, "be_at": be_at, "via": via, "status": "queued",
         "created_at": now_iso(), "events": [{"at": now_iso(), "status": "queued", "note": "в очереди для EA"}]}
    await db.ea_orders.insert_one(dict(o))
    return o


async def _log(source, ref, app_sym, status, note):
    await db.ea_orders.insert_one({"id": new_id(), "oid": "", "source": source, "ref": ref, "app_symbol": app_sym, "symbol": app_sym, "status": status,
                                   "created_at": now_iso(), "events": [{"at": now_iso(), "status": status, "note": note}]})


async def on_main(tid, via):
    """Main-engine trade (pending -> limit order, open -> market). BE trigger = entry ± be_at_r × risk."""
    from engine import engine_params
    t = await db.trades.find_one({"id": tid}, {"_id": 0})
    if not t or t.get("status") not in ("pending", "open") or not t.get("sl") or not t.get("tp"):
        return None
    P = engine_params(await get_settings())
    sg = 1 if t["direction"] == "long" else -1
    be = t["entry"] + sg * P["be_at_r"] * abs(t["entry"] - t["sl"]) if P.get("be_at_r") else 0
    return await _enqueue("main", tid, t["symbol"], t["symbol"], t["direction"], "limit" if t["status"] == "pending" else "market",
                          t["entry"], t["sl"], t["tp"], be, via)


async def on_bo(ev, via):
    tr = ev.get("trade") or {}
    if not tr.get("rr") or tr.get("status") not in ("open", "pending"):
        return None
    return await _enqueue("bo", ev["id"], ev["symbol"], ev.get("name") or ev["symbol"], tr["direction"],
                          "limit" if tr.get("status") == "pending" else "market", tr["entry"], tr["sl"], tr["tp"], 0, via)


async def auto(source, obj):
    c = await config()
    if c["enabled"] and c["full_auto"]:
        return await (on_main(obj, "auto") if source == "main" else on_bo(obj, "auto"))
    return None


async def app_exit(source, ref, action, note):
    """App cancelled / closed the trade (limit expired, timeout, rule exit) -> command to the EA."""
    o = await db.ea_orders.find_one({"source": source, "ref": ref, "status": {"$in": ACTIVE}}, {"_id": 0})
    if not o:
        return
    if o["status"] == "queued":
        await _set(o["oid"], "cancelled", note)
        return
    await db.ea_commands.insert_one({"id": new_id(), "oid": o["oid"], "action": action, "status": "new", "note": note, "at": now_iso()})


async def _set(oid, status, note, **extra):
    await db.ea_orders.update_one({"oid": oid}, {"$set": {"status": status, **extra}, "$push": {"events": {"at": now_iso(), "status": status, "note": note}}})


def _f(x):
    return f"{x:.10g}" if x else "0"


async def poll(token, account="", balance=0.0, equity=0.0, open_oids="", dd=0):
    """Plain-text protocol for MQL5: CFG|risk|max_open|daily_loss|halted, ORDER|..., MANAGE|oid|be_at, CMD|id|oid|action."""
    c = await config()
    if token != c["token"]:
        return None
    now = datetime.now(timezone.utc).isoformat()
    await db.ea_state.update_one({"_id": "ea"}, {"$set": {"at": now, "account": account, "balance": balance, "equity": equity, "dd_halt": bool(dd)}}, upsert=True)
    live = {x for x in open_oids.split(",") if x}
    stale = (datetime.now(timezone.utc).timestamp() - 90)
    async for o in db.ea_orders.find({"status": "sent"}, {"_id": 0, "oid": 1, "sent_at": 1}):
        if o["oid"] not in live and (o.get("sent_at") or 0) < stale:
            await _set(o["oid"], "rejected", "нет подтверждения от EA за 90 с")
    async for o in db.ea_orders.find({"status": {"$in": ["placed", "filled"]}}, {"_id": 0, "oid": 1, "status": 1}):
        if o["oid"] not in live:
            await _set(o["oid"], "closed", "позиции/ордера больше нет в терминале")
    for x in live:
        await db.ea_orders.update_one({"oid": x, "status": "placed"}, {"$set": {"status": "filled"}, "$push": {"events": {"at": now_iso(), "status": "filled", "note": "в терминале"}}})
    lines = [f"CFG|{c['risk_pct']}|{c['max_open']}|{c['daily_loss_pct']}|{1 if c['halted'] else 0}"]
    if c["enabled"] and not c["halted"]:
        async for o in db.ea_orders.find({"status": "queued"}, {"_id": 0}):
            lines.append("|".join(["ORDER", o["oid"], o["symbol"], o["direction"], o["type"], _f(o["entry"]), _f(o["sl"]), _f(o["tp"])]))
            await _set(o["oid"], "sent", "отправлено в EA", sent_at=datetime.now(timezone.utc).timestamp())
    async for o in db.ea_orders.find({"status": {"$in": ["placed", "filled"]}, "be_at": {"$gt": 0}}, {"_id": 0, "oid": 1, "be_at": 1}):
        lines.append(f"MANAGE|{o['oid']}|{_f(o['be_at'])}")
    async for cmd in db.ea_commands.find({"status": "new"}, {"_id": 0}):
        lines.append(f"CMD|{cmd['id']}|{cmd['oid']}|{cmd['action']}")
        await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "sent"}})
    return "\n".join(lines) + "\n"


async def report(token, oid, status, ticket="", price=0.0, lots=0.0, note=""):
    c = await config()
    if token != c["token"]:
        return False
    if status == "cmd_done":
        await db.ea_commands.update_one({"id": oid}, {"$set": {"status": "done", "note": note}})
        cmd = await db.ea_commands.find_one({"id": oid}, {"_id": 0, "oid": 1})
        if cmd and cmd["oid"] != "*":
            o = await db.ea_orders.find_one({"oid": cmd["oid"]}, {"_id": 0, "status": 1})
            if o and o["status"] in ("sent", "placed", "filled"):
                await _set(cmd["oid"], "cancelled" if o["status"] != "filled" else "closed", f"выполнено EA: {note}")
        return True
    extra = {k: v for k, v in (("ticket", ticket), ("fill_price", price), ("lots", lots)) if v}
    await _set(oid, status, note or status, **extra)
    return True


async def halt(on):
    c = await save({"halted": on})
    if not on:
        await db.ea_commands.delete_many({"action": "closeall", "status": "new"})
    if on:
        async for o in db.ea_orders.find({"status": "queued"}, {"_id": 0, "oid": 1}):
            await _set(o["oid"], "cancelled", "Стоп всё")
        await db.ea_commands.insert_one({"id": new_id(), "oid": "*", "action": "closeall", "status": "new", "note": "Стоп всё", "at": now_iso()})
    return c


async def state():
    c = await config()
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0}) or {}
    online = bool(ea.get("at")) and (datetime.now(timezone.utc) - datetime.fromisoformat(ea["at"])).total_seconds() < 60
    orders = await db.ea_orders.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return {"config": c, "ea": {**ea, "online": online}, "orders": orders,
            "open": await db.ea_orders.count_documents({"status": {"$in": ACTIVE}})}
