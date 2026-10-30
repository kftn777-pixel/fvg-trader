"""Live Margin Call guard — the same switch, threshold and mode as the backtest (bt_margin.guard*), for MT5 and Bybit.
Reserve to Margin Call = (equity − used margin × MC level) ÷ equity.
MT5: equity and ACCOUNT_MARGIN from the EA poll; EA v5 reports the exact margin of every position / limit (pm) and of every new order
before it is sent (CHECK → report status «margin»); older EAs — new orders estimated by risk and stop.
Bybit: initial margin of the unified account (totalInitialMargin, includes open limits); a new order = qty × price ÷ leverage.
Worst position = lowest total R of pair+strategy over the whole backtest. Telegram warns once when the reserve falls under threshold + 10."""
from datetime import datetime, timezone
import atsim
from core import db, get_settings, new_id, now_iso

STALE_S = 120
WARN_PTS = 10.0
EXACT_VER = 5
DOC = {"mt5": "ea", "bybit": "bybit"}
IN_BASE = {"mt5": {"filled"}, "bybit": {"filled", "placed"}}
LIVE = ["queued", "confirm", "sent", "placed", "filled"]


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


async def executor():
    from autotrade import config
    return (await config())["executor"]


async def exact_mt5():
    return int(((await db.ea_state.find_one({"_id": "ea"}, {"ver": 1})) or {}).get("ver") or 0) >= EXACT_VER


async def _params(ex, mg):
    """(leverage, MC level %) of the executor account."""
    if ex == "bybit":
        import bybit_exec
        raw = {**atsim.MARGIN_DEFAULT, **((await get_settings()).get("bt_margin") or {})}
        return float((await bybit_exec.config()).get("leverage") or 1), float(raw["mc"])
    return mg["lev"], mg["mc"]


def _own(ex, o):
    return o["status"] in ("queued", "confirm") or bool(o.get("bybit")) == (ex == "bybit")


async def snapshot(mg, ex, freeing=(), queued=True):
    """Account state with per-order margin shares; None without a fresh account report.
    freeing: oids about to be closed (reversal); queued=False leaves not yet checked orders out (exact per-order decisions)."""
    st = await db.ea_state.find_one({"_id": DOC[ex]}, {"_id": 0}) or {}
    base = st.get("margin_used") if ex == "mt5" else st.get("im")
    if not st.get("at") or not st.get("equity") or base is None:
        return None
    if (datetime.now(timezone.utc) - datetime.fromisoformat(st["at"])).total_seconds() > STALE_S:
        return None
    from autotrade import config
    lev, mc = await _params(ex, mg)
    risk = (st.get("balance") or st["equity"]) * (await config())["risk_pct"] / 100
    orders = [o for o in await db.ea_orders.find({"status": {"$in": LIVE}, "foreign": {"$ne": True}, "source": {"$ne": "test"}}, {"_id": 0, "events": 0})
              .sort("created_at", 1).to_list(None) if _own(ex, o)]
    closing = {c["oid"] async for c in db.ea_commands.find({"status": {"$in": ["new", "sent"]}, "action": {"$in": ["close", "cancel"]}}, {"oid": 1})}
    pm = st.get("pm") or {}
    for o in orders:
        if o["oid"] in pm:
            o["share"] = pm[o["oid"]]
        elif o.get("margin_exact") is not None and o["margin_exact"] >= 0:
            o["share"] = o["margin_exact"]
        elif ex == "bybit" and o.get("lots") and o.get("b_entry"):
            o["share"] = o["lots"] * o["b_entry"] / lev
        else:
            o["share"] = _est(o, risk, lev)
        o["closing"] = o["oid"] in closing or o["oid"] in freeing
    filled = [o for o in orders if o["status"] == "filled" and o["oid"] not in pm]
    tot = sum(o["share"] for o in filled)
    known = sum(pm.get(o["oid"], 0) for o in orders if o["status"] == "filled")
    for o in filled:
        o["share"] = max(0.0, base - known) * o["share"] / tot if tot else 0.0
    add = [o for o in orders if o["status"] not in IN_BASE[ex] and (queued or o["status"] not in ("queued", "confirm"))]
    used = base + sum(o["share"] for o in add) - sum(o["share"] for o in orders if o["closing"] and (o["status"] in IN_BASE[ex] or o in add))
    return {"eq": st["equity"], "used": max(0.0, used), "risk": risk, "mc": mc, "lev": lev, "orders": orders, "cur": st.get("currency", ""),
            "warned": bool(st.get("guard_warn")), "exact": ex == "bybit" or int(st.get("ver") or 0) >= EXACT_VER}


async def _ranked(orders, below=None, skip=None):
    score = await atsim.scores()
    out = []
    for o in orders:
        if o["closing"] or o["status"] == "sent" or o["oid"] == skip:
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


async def decide(ex, source, app_sym, kind, need=None, entry_px=None, sl=None, freeing=(), extra=0.0, queued=True, self_oid=None):
    """Margin check of a new order: (allowed, oids it must wait for, skip note). need — exact margin, else estimated from entry/stop."""
    mg = await cfg()
    st = await snapshot(mg, ex, freeing, queued) if mg else None
    if not st:
        return True, [], ""
    eq, mc, pct = st["eq"], st["mc"], float(mg["guard_pct"])
    need = _est({"entry": entry_px, "sl": sl}, st["risk"], st["lev"]) if need is None else need
    u = st["used"] + extra + need
    d = _dist(eq, u, mc)
    if d >= pct and eq >= u * max(mc, 100) / 100:
        return True, [], ""
    note = f"защита маржи: после входа запас до Margin Call был бы {d:.1f}% (порог {pct:g}%; маржа ордера {need:,.2f}{' — точно' if st['exact'] and need else ''})"
    if mg["guard_mode"] != "replace":
        return False, [], note
    me = (await atsim.scores()).get(f"{source}|{app_sym}|{kind}", 0)
    plan, left = _plan(await _ranked(st["orders"], me, self_oid), eq, u, mc, pct)
    if not plan or _dist(eq, left, mc) < pct:
        return False, [], note + " · заменить нечем: у открытых позиций статистика не хуже"
    await _close(plan, f"замена на {app_sym} (сумма R {me:+.2f}R)", d, pct)
    await _say(f"🛡 <b>Защита маржи · замена</b>\nЗакрываю {', '.join(o['app_symbol'] for o in plan)} ради {app_sym} с лучшей статистикой "
               f"({me:+.2f}R за бэктест): запас до Margin Call был бы {d:.1f}% — ниже порога {pct:g}%.")
    return True, [o["oid"] for o in plan], ""


async def entry(source, app_sym, kind, entry_px, sl, freeing=()):
    """Check when a signal is queued — only where no exact check follows (MT5 with an EA older than v5)."""
    if await executor() != "mt5" or await exact_mt5():
        return True, [], ""
    return await decide("mt5", source, app_sym, kind, entry_px=entry_px, sl=sl, freeing=freeing)


async def check_order(ex, o, need, extra=0.0):
    """Exact check right before sending (MT5 v5 after CHECK, Bybit with the computed qty). Returns 'send' | 'skip' | 'wait'."""
    from autotrade import SRC_RU, _base, _set, _tell
    if o.get("guard_ok") or o["source"] == "test":
        return "send"
    ok, freed, note = await decide(ex, o["source"], o["app_symbol"], o.get("kind") or await _kind(o), need=need, extra=extra, queued=False, self_oid=o["oid"])
    if not ok:
        await _set(o["oid"], "skipped", note, reason="margin_guard")
        await _tell(o["source"], o["ref"], f"⛔ <b>Ордер не отправлен · {_base(o['app_symbol'])}</b> ({SRC_RU.get(o['source'], o['source'])})\n{note}")
        return "skip"
    if freed:
        await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"guard_ok": True}, "$push": {"after": {"$each": freed}, "events": {
            "at": now_iso(), "status": "queued", "note": "защита маржи: ждёт закрытия худших позиций"}}})
        return "wait"
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"guard_ok": True}})
    return "send"


async def _warn(ex, d, pct, warned):
    lvl = pct + WARN_PTS
    if d < lvl and not warned:
        await db.ea_state.update_one({"_id": DOC[ex]}, {"$set": {"guard_warn": True}})
        where = "MT5" if ex == "mt5" else "Bybit"
        text = (f"🚨 <b>Запас до Margin Call {d:.1f}%</b> ({where}) — уже ниже порога защиты {pct:g}%." if d < pct
                else f"⚠️ <b>Запас до Margin Call {d:.1f}%</b> ({where}) — до порога защиты {pct:g}% осталось {d - pct:.1f} п.")
        await _say(text + "\nПредупреждение повторится, только когда запас восстановится выше " + f"{lvl + 2:g}%.")
    elif d >= lvl + 2 and warned:
        await db.ea_state.update_one({"_id": DOC[ex]}, {"$set": {"guard_warn": False}})


async def sweep(ex="mt5"):
    """Every account poll: early warning; close / replace modes — reserve below the threshold → close the worst positions until restored."""
    mg = await cfg()
    st = await snapshot(mg, ex, queued=False) if mg else None
    if not st:
        return None
    eq, mc, pct = st["eq"], st["mc"], float(mg["guard_pct"])
    d = _dist(eq, st["used"], mc)
    await _warn(ex, d, pct, st["warned"])
    if mg["guard_mode"] not in ("close", "replace") or d >= pct:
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
    ex = await executor()
    st = await snapshot(mg, ex, queued=False)
    live = None
    if st:
        u = st["used"]
        live = {"dist": round(_dist(st["eq"], u, st["mc"]), 1), "equity": st["eq"], "used": round(u, 2), "level": round(st["eq"] / u * 100) if u > 0 else None,
                "mc": st["mc"], "lev": st["lev"], "cur": st["cur"], "orders": len(st["orders"]), "exact": st["exact"], "warned": st["warned"]}
    log = await db.guard_log.find({}, {"_id": 0}).sort("at", -1).to_list(20)
    skips = await db.ea_orders.find({"status": "skipped", "reason": "margin_guard"}, {"_id": 0, "created_at": 1, "app_symbol": 1, "source": 1, "events": 1}).sort("created_at", -1).to_list(20)
    log += [{"at": s["events"][-1]["at"], "kind": "skip", "symbol": s["app_symbol"], "source": s["source"], "note": s["events"][-1]["note"]} for s in skips]
    return {"on": bool(mg.get("on") and mg.get("guard")), "pct": mg.get("guard_pct"), "mode": mg.get("guard_mode"), "mode_ru": atsim.GUARD_MODES.get(mg.get("guard_mode"), ""),
            "margin_on": bool(mg.get("on")), "executor": ex, "warn_at": float(mg.get("guard_pct") or 0) + WARN_PTS, "exact_mt5": await exact_mt5(),
            "ea_seen": bool(await db.ea_state.find_one({"_id": "ea", "at": {"$exists": True}}, {"_id": 1})),
            "live": live, "log": sorted(log, key=lambda x: x["at"], reverse=True)[:20],
            "cfg": {k: mg[k] for k in ("on", "manual", "guard", "guard_pct", "guard_mode")} | {"lev": raw.get("lev", 100.0), "mc": raw.get("mc", 100.0)}}
