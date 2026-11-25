"""Bybit MT5 auto-trading bridge: signals -> order queue -> EA (polls /api/ea/poll, reports via /api/ea/report).
Semi-auto: order is queued when the user presses 'Вошёл'/'Взял'. Full auto: every new signal is queued."""
import logging
import math
import secrets
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from core import db, new_id, now_iso, get_settings, save_settings, pip_size
import tenant
import grid as grid_mod
import chartgrid
import wtarget

log = logging.getLogger(__name__)
DEFAULT = {"enabled": False, "full_auto": False, "risk_pct": 0.5, "max_open": 5, "daily_loss_pct": 3.0, "halted": False,
           "sources": {"main": True, "bo": True}, "suffix": "", "symbol_map": {}, "token": "", "demo_ok": False, "daily_summary": True,
           "executor": "mt5", "alerts": True, "one_per_pair": True, "broker_only": False,
           "pair_mode": "block", "skip_alerts": True, "grid": False, "grid_rec": False,
           "grid_cfg": dict(grid_mod.DEFAULT), "grid_keys": [], "trail_map": {}, "grid_oos": False, "grid_auto": False,
           "wtp": False, "wtp_strats": ["S1", "S2", "S3", "R-A", "R-C", "BO"], "cgrid": False, "cgrid_cfg": dict(chartgrid.DEFAULT)}
ACTIVE = ["queued", "confirm", "sent", "placed", "filled"]
MSK = ZoneInfo("Europe/Moscow")
EA_VERSION = 10
SL_VER = 10
TP_VER = 9
GRID_VER = 6
PARTIAL_VER = 8
GRID2_VER = 7
REVERSE_WAIT_S = 15 * 60
SKIP = {"disabled": "автоторговля выключена", "halted": "«Стоп всё»", "source_off": "источник сигналов выключен", "max_open": "лимит открытых сделок",
        "pair_busy": "по паре уже есть сделка", "not_at_broker": "символа нет у брокера MT5", "margin_guard": "защита маржи: мал запас до Margin Call"}
BUSY = {"queued": "в очереди", "confirm": "ждёт подтверждения", "sent": "отправлен", "placed": "лимитка", "filled": "в позиции"}
SRC_RU = {"main": "движок", "bo": "пробой W"}
DIR_RU = {"long": "лонг", "short": "шорт"}
RETCODE = {10004: "реквота", 10006: "брокер отклонил запрос", 10007: "запрос отменён", 10011: "ошибка обработки запроса",
           10012: "запрос отменён по таймауту", 10013: "неправильный запрос", 10014: "неправильный объём (лот)", 10015: "неправильная цена",
           10016: "неправильные стопы — SL/TP слишком близко к цене", 10017: "торговля по символу запрещена", 10018: "рынок закрыт",
           10019: "недостаточно средств (маржи)", 10020: "цены изменились", 10021: "нет котировок", 10022: "неверный срок действия ордера",
           10024: "слишком частые запросы", 10026: "автоторговля запрещена сервером брокера", 10027: "в терминале выключена «Алготорговля»",
           10029: "ордер или позиция заморожены", 10030: "неподдерживаемый тип исполнения", 10031: "нет связи с торговым сервером",
           10033: "достигнут лимит отложенных ордеров", 10034: "достигнут лимит объёма по символу", 10040: "достигнут лимит позиций"}
EXPLAIN = {"lot_too_small": "лот меньше минимального — увеличьте риск на сделку или депозит",
           "max_open": "в терминале уже максимум открытых сделок", "halted_or_daily_loss": "«Стоп всё» или достигнут дневной стоп",
           "algo_off": "в терминале выключена «Алготорговля» (кнопка на панели MT5)"}
NOTES = {"grid_breakeven": "сетка: первая часть закрыта — стоп в безубыток", "grid_trailing": "сетка: первая часть закрыта — включён трейлинг-стоп",
         "sl_to_breakeven": "стоп перенесён в безубыток"}
REASON = {"sl": "SL", "tp": "TP", "so": "стоп-аут", "expert": "команде", "manual": "вручную"}


def explain(note):
    note = (note or "").strip()
    head, _, rest = note.partition(" ")
    if head.startswith("retcode_"):
        code = head[8:]
        txt = RETCODE.get(int(code), f"код {code}") if code.isdigit() else note
        return f"{txt} (код {code}{', ' + rest if rest else ''})"
    if head.startswith("unknown_symbol_"):
        return f"символ {head[15:]} не найден в терминале — проверьте суффикс или «Свои названия символов»"
    return EXPLAIN.get(head, note)


async def config():
    s = await get_settings()
    c = {**DEFAULT, **(s.get("autotrade") or {})}
    if not c["token"]:
        c["token"] = secrets.token_urlsafe(18)
        await save_settings({"autotrade": c})
        await tenant.register_token("ea", c["token"])
    return c


async def save(patch):
    c = {**(await config()), **patch}
    await save_settings({"autotrade": c})
    if "token" in patch:
        await tenant.register_token("ea", c["token"])
    return c


async def drop_confirm(new):
    if new != (await config())["executor"]:
        async for o in db.ea_orders.find({"status": "confirm"}, {"_id": 0, "oid": 1}):
            await _set(o["oid"], "cancelled", "исполнитель переключён — ордер не отправлен")


async def switch_blocked(new):
    """Executor switch is refused while the current one still manages live orders (the other one cannot see them)."""
    c = await config()
    if not new or new == c["executor"]:
        return None
    mine = {"bybit": True} if c["executor"] == "bybit" else {"bybit": {"$ne": True}}
    n = await db.ea_orders.count_documents({"status": {"$in": ["sent", "placed", "filled"]}, "foreign": {"$ne": True}, **mine})
    if not n:
        return None
    who = "API Bybit" if c["executor"] == "bybit" else "советника MT5"
    return (f"Переключение запрещено: у {who} активных ордеров и позиций — {n}. Закройте их (крестик в таблице или «Стоп всё») "
            f"и дождитесь подтверждения; если связи нет — закройте вручную на {'Bybit' if c['executor'] == 'bybit' else 'терминале MT5'}, "
            "статус обновится при следующей связи.")


def _base(app_sym):
    import instruments
    return instruments.BYBIT.get(app_sym) or app_sym.split(":")[-1]


async def mt5_symbol(c, app_sym):
    """«Свои названия» → symbol from the broker list sent by the EA → name + suffix."""
    import mt5map
    base = _base(app_sym)
    return c["symbol_map"].get(base) or await mt5map.resolve(app_sym) or (base + c["suffix"])


def digits(app_sym):
    return max(0, round(-math.log10(pip_size(_base(app_sym))))) + 1


def grid_key(app_sym, source, kind):
    return grid_mod.ckey(_base(app_sym), kind if source == "main" else "BO")


def grid_fields(c, app_sym, source, kind, entry, sl, tp, dg):
    """Order fields of the take-profit grid (all combos, or only the chosen pair × strategy): partial levels, cumulative shares,
    breakeven / trailing distance (price) after the first part; the order take becomes the far target."""
    key = grid_key(app_sym, source, kind)
    if not (c.get("grid") and tp and entry and sl and source != "test") or (c.get("grid_rec") and key not in (c.get("grid_keys") or [])):
        return {}
    g = grid_mod.params(c)
    if not (grid_mod.rr_ok(g, grid_mod.rr(entry, sl, tp)) and grid_mod.scope_ok(g, key)):
        return {}
    lv, cm = grid_mod.levels(entry, tp, g), grid_mod.cum(g)
    tr = float((c.get("trail_map") or {}).get(key, g["trail_r"])) if g["trail"] else 0.0
    return {"grid": True, "grid_levels": [round(x, dg) for x in lv[:-1]], "grid_cum": cm[:-1], "grid_be": bool(g["be"]),
            "trail": round(tr * abs(entry - sl), dg + 2), "trail_r": tr, "tp0": tp, "tp": round(lv[-1], dg), "grid_sig": grid_mod.sig(g)}


async def _enqueue(source, ref, app_sym, name, direction, kind, entry, sl, tp, be_at, via, force_rev=False):
    c = await config()
    test = source == "test"
    why = "halted" if c["halted"] else None
    if not why and not test:
        why = "disabled" if not c["enabled"] else None if c["sources"].get(source) else "source_off"
    if why:
        if via in ("manual", "auto"):
            dst = "Bybit" if c["executor"] == "bybit" else "MT5"
            pre = f"«Вошёл» не отправлено в {dst}" if via == "manual" else f"сигнал не отправлен в {dst}"
            await _log(source, ref, app_sym, why, f"{pre}: {SKIP[why]}")
        return None
    if await db.ea_orders.find_one({"source": source, "ref": ref, "status": {"$in": ACTIVE + ["closed"]}, "foreign": {"$ne": True}}, {"_id": 1}):
        return None
    if c.get("broker_only") and c["executor"] == "mt5" and not test:
        import mt5map
        if await mt5map.known() and not await mt5map.resolve(app_sym):
            if via in ("manual", "auto"):
                await _log(source, ref, app_sym, "not_at_broker", f"символа {_base(app_sym)} нет у брокера MT5 — включено «только символы брокера»")
            return None
    if not test:
        await drop_orphans()
        if c["executor"] == "mt5":
            bad = await db.mt5_scale.find_one({"_id": await mt5_symbol(c, app_sym), "ok": False}, {"ratio": 1})
            if bad:
                if via in ("manual", "auto"):
                    await _log(source, ref, app_sym, "not_at_broker", f"символ брокера {await mt5_symbol(c, app_sym)} — другой инструмент "
                               f"(цена ×{bad['ratio']:g} от рынка) — укажите верный в «Свои названия символов»")
                return None
    busy = await _pair_orders(app_sym) if c.get("one_per_pair", True) and not test else []
    if busy and ((c.get("pair_mode") != "reverse" and not force_rev) or any(o["direction"] == direction for o in busy)):
        if via in ("manual", "auto"):
            same = c.get("pair_mode") == "reverse"
            await _log(source, ref, app_sym, "pair_busy", f"по паре уже есть сделка: {_busy_text(busy[0])}" +
                       (" в ту же сторону — разворот только на противоположный сигнал" if same else ""))
        return None
    if await db.ea_orders.count_documents({"status": {"$in": ACTIVE}, "oid": {"$nin": [o["oid"] for o in busy]}}) >= c["max_open"]:
        if not test:
            await _log(source, ref, app_sym, "max_open", f"лимит открытых сделок {c['max_open']}" + (" — разворот не выполнен" if busy else ""))
        return None
    kind_key = name if source == "bo" else ((await db.trades.find_one({"id": ref}, {"strategy": 1})) or {}).get("strategy", "") if source == "main" else ""
    freed = []
    if not test and c["executor"] == "mt5":
        import live_guard
        ok, freed, note = await live_guard.entry(source, app_sym, kind_key, entry, sl, {o["oid"] for o in busy})
        if not ok:
            await _log(source, ref, app_sym, "margin_guard", note)
            return None
    after = (await _reverse(busy, source, app_sym, direction) if busy else []) + freed
    wnote = None
    if not test and tp and entry and sl and wtarget.on_for(c, kind_key if source == "main" else "BO"):
        w = await wtarget.live_level(app_sym, entry, sl, direction, time.time())
        if w:
            tp, wnote = w, f"цель — W фрактал {w:g} (вместо {tp:g})"
    dg = digits(app_sym)
    entry, sl, tp, be_at = (round(x, dg) if x else x for x in (entry, sl, tp, be_at))
    cg = await chartgrid.order_fields(c, app_sym, source, kind_key, ref, entry, sl, tp, direction, dg)
    cg_note = cg.pop("cg_note", None)
    o = {"id": new_id(), "oid": secrets.token_hex(5), "source": source, "ref": ref, "app_symbol": app_sym, "name": name, "symbol": await mt5_symbol(c, app_sym),
         "direction": direction, "type": kind, "entry": entry, "sl": sl, "tp": tp, "be_at": be_at, "digits": dg, "via": via, "status": "queued",
         "created_at": now_iso(), "after": after, "kind": kind_key,
         **(cg or grid_fields(c, app_sym, source, kind_key, entry, sl, tp, dg)),
         "events": [{"at": now_iso(), "status": "queued", "note": ("в очереди — ждёт закрытия прежних сделок (разворот / защита маржи)" if after else "в очереди") +
                     "".join(f" · {x}" for x in (wnote, cg_note) if x)}]}
    await db.ea_orders.insert_one(dict(o))
    return o


async def drop_orphans():
    """Queued / unconfirmed orders whose app trade is already over never go out (else they block the pair and the open limit forever)."""
    async for o in db.ea_orders.find({"status": {"$in": ["queued", "confirm"]}, "source": {"$in": ["main", "bo"]}}, {"_id": 0, "oid": 1, "source": 1, "ref": 1}):
        if o["source"] == "main":
            st = ((await db.trades.find_one({"id": o["ref"]}, {"status": 1})) or {}).get("status")
        else:
            st = (((await db.breakouts.find_one({"id": o["ref"]}, {"trade.status": 1})) or {}).get("trade") or {}).get("status")
        if st not in ("pending", "open"):
            await _set(o["oid"], "cancelled", f"сделка в приложении уже завершена ({st or 'удалена'}) — ордер не отправлен")


async def _pair_orders(app_sym):
    """Engine and breakout ids of one instrument share a pair (US500 == OANDA:SPX500USD); test orders never occupy it."""
    base = _base(app_sym)
    q = {"status": {"$in": ACTIVE}, "source": {"$ne": "test"}, "foreign": {"$ne": True}}
    return [o async for o in db.ea_orders.find(q, {"_id": 0, "oid": 1, "app_symbol": 1, "status": 1, "source": 1, "direction": 1}).sort("created_at", 1)
            if o.get("app_symbol") and _base(o["app_symbol"]) == base]


def _busy_text(o):
    return f"{_base(o['app_symbol'])}: {BUSY[o['status']]} · {SRC_RU.get(o['source'], o['source'])} · {DIR_RU.get(o.get('direction'), '')}"


async def _reverse(orders, source, app_sym, direction):
    """Opposite signal: cancel queued orders, close/cancel the live ones at the executor; the new order waits for them (netting-safe)."""
    note = f"разворот: противоположный сигнал ({SRC_RU.get(source, source)} · {DIR_RU[direction]})"
    after = []
    for o in orders:
        if o["status"] in ("queued", "confirm"):
            await _set(o["oid"], "cancelled", note)
            continue
        await db.ea_commands.insert_one({"id": new_id(), "oid": o["oid"], "action": "close" if o["status"] == "filled" else "cancel",
                                         "status": "new", "note": note, "at": now_iso()})
        await db.ea_orders.update_one({"oid": o["oid"]}, {"$push": {"events": {"at": now_iso(), "status": o["status"], "note": note}}})
        after.append(o["oid"])
    old = " + ".join(f"{DIR_RU.get(o.get('direction'), '')} ({SRC_RU.get(o['source'], o['source'])})" for o in orders)
    await _tell(source, None, f"🔄 <b>Разворот {_base(app_sym)}</b>\nЗакрываю {old}, затем открываю {DIR_RU[direction]} ({SRC_RU.get(source, source)}).")
    return after


async def waiting(o):
    """Reversal: the new order is held until the old ones are closed; gives up after REVERSE_WAIT_S."""
    if not o.get("after") or not await db.ea_orders.count_documents({"oid": {"$in": o["after"]}, "status": {"$in": ACTIVE}}):
        return False
    age = datetime.now(timezone.utc).timestamp() - datetime.fromisoformat(o["created_at"]).timestamp()
    if age > REVERSE_WAIT_S:
        await _set(o["oid"], "cancelled", f"разворот не завершён: прежняя сделка не закрылась за {REVERSE_WAIT_S // 60} мин")
    return True


async def _tell(source, ref, text):
    """Telegram notice about a signal that did not go to the executor (as a reply to the signal message when known)."""
    if not (await config()).get("skip_alerts", True):
        return
    from trades import notify
    reply = None
    if ref and source == "main":
        reply = ((await db.trades.find_one({"id": ref}, {"tg_message_id": 1})) or {}).get("tg_message_id")
    elif ref and source == "bo":
        ev = await db.breakouts.find_one({"id": ref}, {"fvg_message_id": 1, "tg_message_id": 1}) or {}
        reply = ev.get("fvg_message_id") or ev.get("tg_message_id")
    await notify(text, reply)


async def _log(source, ref, app_sym, reason, note):
    if await db.ea_orders.find_one({"source": source, "ref": ref, "status": "skipped", "reason": reason}, {"_id": 1}):
        return
    await db.ea_orders.insert_one({"id": new_id(), "oid": "", "source": source, "ref": ref, "app_symbol": app_sym, "symbol": app_sym, "status": "skipped",
                                   "reason": reason, "created_at": now_iso(), "events": [{"at": now_iso(), "status": "skipped", "note": note}]})
    tip = "\nЧтобы противоположный сигнал закрывал текущую сделку, включите режим «Разворот» в «Автоторговле»." if reason == "pair_busy" and "разворот" not in note else ""
    await _tell(source, ref, f"⛔ <b>Ордер не отправлен · {_base(app_sym)}</b> ({SRC_RU.get(source, source)})\n{note}{tip}")


async def be_on(kind=None):
    """Main-engine breakeven switch (Settings → engine) and per-strategy off list (self-analysis advice): off — no new BE triggers and
    open positions are not moved to BE."""
    from engine import engine_params
    P = engine_params(await get_settings())
    return bool(P.get("be_on", True)) and kind not in (P.get("be_skip") or [])


async def on_main(tid, via, force_rev=False):
    """Main-engine trade (pending -> limit order, open -> market). BE trigger = entry ± be_at_r × risk."""
    from engine import engine_params
    t = await db.trades.find_one({"id": tid}, {"_id": 0})
    if not t or t.get("status") not in ("pending", "open") or not t.get("sl") or not t.get("tp"):
        return None
    P = engine_params(await get_settings())
    sg = 1 if t["direction"] == "long" else -1
    cands = [t["entry"] + sg * P["be_at_r"] * abs(t["entry"] - t["sl"])] if await be_on(t["strategy"]) and P.get("be_at_r") else []
    cands += [t["hold_tp0"]] if t.get("hold_tp0") else []
    be = min(cands, key=lambda x: abs(x - t["entry"])) if cands else 0
    o = await _enqueue("main", tid, t["symbol"], t["symbol"], t["direction"], "limit" if t["status"] == "pending" else "market",
                       t["entry"], t["sl"], t["tp"], be, via, force_rev)
    if o and t.get("hold_tp0"):
        await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"hold": True}})
    return o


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
    """App cancelled / closed the trade (limit expired, timeout, rule exit) -> command to the EA (and the testnet mirror)."""
    try:
        import testnet
        await testnet.exit_ref(source, ref, note)
    except Exception as e:  # noqa: BLE001
        log.warning("testnet exit: %s", e)
    o = await db.ea_orders.find_one({"source": source, "ref": ref, "status": {"$in": ACTIVE}}, {"_id": 0})
    if not o:
        return
    if o["status"] in ("queued", "confirm"):
        await _set(o["oid"], "cancelled", note)
        return
    await db.ea_commands.insert_one({"id": new_id(), "oid": o["oid"], "action": action, "status": "new", "note": note, "at": now_iso()})


async def manual_close(oid, share):
    """Close the whole position / cancel the order (share 100) or close a part of an open MT5 position (EA v8+)."""
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0, "events": 0})
    if not o or o["status"] not in ACTIVE:
        return "позиция не найдена или уже закрыта"
    if await db.ea_commands.find_one({"oid": oid, "status": {"$in": ["new", "sent"]}}, {"_id": 1}):
        return "команда по этой позиции уже отправлена — ждём ответа советника"
    if share == 100:
        if o["status"] in ("queued", "confirm"):
            await _set(oid, "cancelled", "снято вручную из приложения")
        else:
            await db.ea_commands.insert_one({"id": new_id(), "oid": oid, "action": "close", "status": "new", "note": "закрыто вручную из приложения", "at": now_iso()})
        return None
    if o["status"] != "filled":
        return "частично можно закрыть только открытую позицию"
    if o.get("bybit"):
        return "частичное закрытие пока доступно только для MT5"
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "ver": 1}) or {}
    if int(ea.get("ver") or 0) < PARTIAL_VER:
        return f"для частичного закрытия обновите советник MT5 до v{PARTIAL_VER} (страница «Автоторговля» → скачать советник)"
    await db.ea_commands.insert_one({"id": new_id(), "oid": oid, "action": f"partial{share}", "status": "new", "note": f"закрыть {share}% вручную", "at": now_iso()})
    await db.ea_orders.update_one({"oid": oid}, {"$push": {"events": {"at": now_iso(), "status": "cmd", "note": f"команда: закрыть {share}% позиции вручную"}}})
    return None


async def _set(oid, status, note, **extra):
    await db.ea_orders.update_one({"oid": oid}, {"$set": {"status": status, **extra}, "$push": {"events": {"at": now_iso(), "status": status, "note": note}}})


def _f(x):
    return f"{x:.10g}" if x else "0"


async def cancel_stale_tests(who):
    old = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - 15 * 60, timezone.utc).isoformat()
    async for o in db.ea_orders.find({"status": "queued", "source": "test", "created_at": {"$lt": old}}, {"_id": 0, "oid": 1}):
        await _set(o["oid"], "cancelled", f"тестовый ордер устарел (15 мин без {who})")


async def poll(token, account="", balance=0.0, equity=0.0, open_oids="", dd=0, info=None, open_pos=None, open_ord=None):
    """Plain-text protocol for MQL5: CFG|risk|max_open|daily_loss|halted, ORDER|..., MANAGE|oid|be_at, CMD|id|oid|action."""
    c = await config()
    if token != c["token"]:
        return None
    now = datetime.now(timezone.utc).isoformat()
    await db.ea_state.update_one({"_id": "ea"}, {"$set": {"at": now, "account": account, "balance": balance, "equity": equity,
                                                         "dd_halt": bool(dd), **(info or {})}}, upsert=True)
    if c["executor"] != "mt5":
        return f"CFG|{c['risk_pct']}|{c['max_open']}|{c['daily_loss_pct']}|1\n"
    split = lambda v: {x for x in (v or "").split(",") if x}  # noqa: E731
    v2 = open_pos is not None or open_ord is not None
    pos = split(open_pos) if v2 else split(open_oids)
    live = pos | split(open_ord)
    stale = (datetime.now(timezone.utc).timestamp() - 90)
    await cancel_stale_tests("советника")
    await drop_orphans()
    async for o in db.ea_orders.find({"status": "sent", "bybit": {"$ne": True}}, {"_id": 0, "oid": 1, "sent_at": 1}):
        if o["oid"] not in live and (o.get("sent_at") or 0) < stale:
            await _set(o["oid"], "rejected", "нет подтверждения от EA за 90 с")
    async for o in db.ea_orders.find({"status": {"$in": ["placed", "filled"]}, "bybit": {"$ne": True}}, {"_id": 0, "oid": 1, "status": 1}):
        if o["oid"] not in live:
            if o["status"] == "placed":
                await _set(o["oid"], "cancelled", "лимитки больше нет в терминале (снята или истекла)")
            else:
                await _set(o["oid"], "closed", "позиции больше нет в терминале", closed_at=now_iso())
    for x in pos:
        await db.ea_orders.update_one({"oid": x, "status": "placed"}, {"$set": {"status": "filled"}, "$push": {"events": {"at": now_iso(), "status": "filled", "note": "лимитка исполнена — в позиции"}}})
    try:
        import live_guard
        await live_guard.sweep("mt5")
        exact = (await live_guard.cfg()) is not None and int((info or {}).get("ver") or 0) >= live_guard.EXACT_VER
    except Exception as e:  # noqa: BLE001
        log.warning("margin guard: %s", e)
        exact = False
    lines = [f"CFG|{c['risk_pct']}|{c['max_open']}|{c['daily_loss_pct']}|{1 if c['halted'] else 0}"]
    me = tenant.me()
    if not c["halted"] and (not me or me["active"]):
        approved, now_ts = 0.0, datetime.now(timezone.utc).timestamp()
        async for o in db.ea_orders.find({"status": "queued"}, {"_id": 0}).sort("created_at", 1):
            if (not c["enabled"] and o["source"] != "test") or await waiting(o):
                continue
            if exact and o["source"] != "test" and not o.get("guard_ok"):
                if o.get("margin_exact") is None:
                    if now_ts - (o.get("check_at") or 0) > 60:
                        lines.append("|".join(["CHECK", o["oid"], o["symbol"], o["direction"], o["type"], _f(o["entry"]), _f(o["sl"])]))
                        await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"check_at": now_ts}})
                    continue
                need = o["margin_exact"] if o["margin_exact"] >= 0 else None
                verdict = await live_guard.check_order("mt5", o, need, approved)
                if verdict != "send":
                    continue
                approved += need or 0
            lines.append("|".join(["ORDER", o["oid"], o["symbol"], o["direction"], o["type"], _f(o["entry"]), _f(o["sl"]), _f(o["tp"])]))
            await _set(o["oid"], "sent", "отправлено в EA", sent_at=datetime.now(timezone.utc).timestamp())
    async for o in db.ea_orders.find({"status": "filled", "be_at": {"$gt": 0}, "bybit": {"$ne": True}}, {"_id": 0, "oid": 1, "be_at": 1, "kind": 1, "hold": 1}):
        if o.get("hold") or await be_on(o.get("kind")):
            lines.append(f"MANAGE|{o['oid']}|{_f(o['be_at'])}")
    ver = int((info or {}).get("ver") or 0)
    for oid, v in ((info or {}).get("pp") or {}).items():
        await db.ea_orders.update_one({"oid": oid, "bybit": {"$ne": True}}, {"$set": {"float_pnl": v, "float_at": now_iso()}})
    if ver >= GRID_VER:
        async for o in db.ea_orders.find({"status": "filled", "grid": True, "lots": {"$gt": 0}, "bybit": {"$ne": True}}, {"_id": 0}):
            line = grid_line(o, ver)
            if line:
                lines.append(line)
    async for cmd in db.ea_commands.find({"status": "new"}, {"_id": 0}):
        if cmd["oid"] != "*" and await db.ea_orders.find_one({"oid": cmd["oid"], "bybit": True}, {"_id": 1}):
            continue
        if cmd["action"].startswith("partial") and ver < PARTIAL_VER:
            await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "error", "note": f"советник MT5 v{ver} не умеет частичное закрытие — обновите до v{PARTIAL_VER}"}})
            continue
        if cmd["action"].startswith("sl:") and ver < SL_VER:
            await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "error", "note": f"советник MT5 v{ver} не умеет переносить стоп — обновите до v{SL_VER}"}})
            continue
        if cmd["action"].startswith("tp:") and ver < TP_VER:
            await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "error", "note": f"советник MT5 v{ver} не умеет переносить тейк — обновите до v{TP_VER}"}})
            continue
        lines.append(f"CMD|{cmd['id']}|{cmd['oid']}|{cmd['action']}")
        await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "sent"}})
    return "\n".join(lines) + "\n"


def grid_line(o, ver):
    """v7: GRID2|oid|lots|be|trail|L1,C1;L2,C2… (any grid). v6 understands only the default 70% / 4 steps grid with breakeven."""
    if ver >= GRID2_VER:
        parts = ";".join(f"{_f(x)},{c:g}" for x, c in zip(o["grid_levels"], o.get("grid_cum") or [0.70, 0.775, 0.85, 0.925]))
        return "|".join(["GRID2", o["oid"], _f(o["lots"]), "1" if o.get("grid_be", True) else "0", _f(o.get("trail") or 0), parts or "-"])
    if o.get("grid_cum", [0.70, 0.775, 0.85, 0.925]) == [0.70, 0.775, 0.85, 0.925] and o.get("grid_be", True) and not o.get("trail") and len(o["grid_levels"]) == 4:
        return "|".join(["GRID", o["oid"], *(_f(x) for x in o["grid_levels"]), _f(o["lots"])])
    return None


async def _cmd_done(cid, note, who="EA"):
    await db.ea_commands.update_one({"id": cid}, {"$set": {"status": "done", "note": note}})
    cmd = await db.ea_commands.find_one({"id": cid}, {"_id": 0, "oid": 1, "action": 1})
    if not cmd:
        return
    if (cmd.get("action") or "").startswith("tp:"):
        ok = (note or "").startswith("tp ok")
        await db.ea_orders.update_one({"oid": cmd["oid"]}, {"$push": {"events": {"at": now_iso(), "status": "cmd" if ok else "error",
                                                                                 "note": f"тейк по графику перенесён на {cmd['action'][3:]}" if ok else f"тейк не перенесён: {(note or '').removeprefix('tp fail: ')}"}}})
        return
    if (cmd.get("action") or "").startswith("sl:"):
        ok = (note or "").startswith("sl ok")
        px = float(cmd["action"][3:])
        await db.ea_orders.update_one({"oid": cmd["oid"]}, {**({"$set": {"sl": px}} if ok else {}), "$push": {"events": {
            "at": now_iso(), "status": "cmd" if ok else "error", "note": f"стоп перенесён на {px:g}" if ok else f"стоп не перенесён: {(note or '').removeprefix('sl fail: ')}"}}})
        return
    if (cmd.get("action") or "").startswith("partial"):
        ok = (note or "").startswith("partial ok")
        await db.ea_orders.update_one({"oid": cmd["oid"]}, {"$push": {"events": {"at": now_iso(), "status": "partial" if ok else "error",
                                                                                 "note": f"ручное частичное закрытие {cmd['action'][7:]}%: {(note or '').removeprefix('partial ').removeprefix('ok ').removeprefix('fail: ')}"}}})
        return
    if cmd["oid"] == "*":
        own = {"bybit": True} if who == "Bybit" else {"bybit": {"$ne": True}}
        async for o in db.ea_orders.find({"status": {"$in": ["sent", "placed", "filled"]}, **own}, {"_id": 0, "oid": 1, "status": 1}):
            filled = o["status"] == "filled"
            await _set(o["oid"], "closed" if filled else "cancelled", f"Стоп всё: {'позиция закрыта' if filled else 'ордер снят'} ({who})",
                       cmd_done=True, **({"closed_at": now_iso()} if filled else {}))
        return
    o = await db.ea_orders.find_one({"oid": cmd["oid"]}, {"_id": 0, "status": 1})
    if o and o["status"] in ("sent", "placed", "filled"):
        filled = o["status"] == "filled"
        await _set(cmd["oid"], "closed" if filled else "cancelled", f"выполнено {who}: {note}", cmd_done=True, **({"closed_at": now_iso()} if filled else {}))


async def _closed(oid, ticket, price, profit, open_price, reason, deal, sl=None):
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0}) or (ticket and await db.ea_orders.find_one({"ticket": ticket}, {"_id": 0}))
    if not o or (deal and deal in (o.get("close_deals") or [])):
        return
    entry = open_price or o.get("fill_price") or o.get("entry")
    sl = sl or o.get("sl")
    risk = abs(entry - sl) if entry and sl else 0
    r = round((price - entry) / risk * (1 if o["direction"] == "long" else -1), 2) if risk and price else None
    total = round((o.get("profit") or 0) + profit, 2) if o.get("close_deals") else round(profit, 2)
    why = f" по {REASON.get(reason, reason)}" if reason else ""
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"status": "closed", "profit": total, "exit_price": price, "r": r, "fill_price": entry,
                                                               "closed_at": now_iso(), "close_reason": reason},
                                                      "$push": {"close_deals": deal or new_id(), "events": {"at": now_iso(), "status": "closed", "note": f"закрыта{why}: {total:+.2f}"}}})
    await journal_manual({**o, "close_reason": reason, "r": r, "exit_price": price})


async def journal_manual(o):
    """Position closed by hand (or stop-out) in the terminal → the journal trade closes as manual too, else the app keeps showing it open."""
    if o.get("close_reason") not in ("manual", "so") or o.get("foreign") or o.get("source") not in ("main", "bo") or o.get("journal_synced"):
        return False
    from trades import notify
    now, r, px = now_iso(), o.get("r"), o.get("exit_price")
    tr = None
    if o["source"] == "bo":
        res = await db.breakouts.update_one({"id": o["ref"], "trade.status": "open"}, {"$set": {
            "trade.status": "manual", "trade.manual": True, "trade.manual_r": r, "trade.exit_price": px, "trade.exit_t": int(time.time()),
            "trade.broker_close": o["close_reason"]}})
        done = bool(res.modified_count)
    else:
        tr = await db.trades.find_one_and_update({"id": o["ref"], "status": "open"}, {
            "$set": {"status": "closed", "outcome": "manual", "manual": True, "manual_r": r, "result_r": r, "exit_price": px, "closed_time": now,
                     "broker_close": o["close_reason"]},
            "$push": {"events": {"event": "broker_manual_close", "time": now, "price": px}}}, projection={"_id": 0, "tg_message_id": 1, "strategy": 1})
        done = bool(tr)
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"journal_synced": True}})
    if done:
        dst = "Bybit" if o.get("bybit") else "MT5"
        how = f"закрыто вручную в {dst}" if o["close_reason"] == "manual" else f"стоп-аут у брокера {dst}"
        res_txt = f"\nРезультат: <b>{r:+.2f}R</b> по {px:g}" if r is not None and px else ""
        try:
            await notify(f"✋ <b>{_base(o['app_symbol']).upper()}</b> {o.get('strategy') or (tr or {}).get('strategy') or ''} — {how}, в журнале закрыта как ручная"
                         f"{res_txt} (видно в «Ручные закрытия»)", (tr or {}).get("tg_message_id"))
        except Exception:  # noqa: BLE001
            pass
    return done


async def sync_broker_closes():
    """Catch-up: hand-closed broker positions whose journal trade is still open (closed before this sync existed or while the app was down)."""
    n = 0
    async for o in db.ea_orders.find({"status": "closed", "close_reason": {"$in": ["manual", "so"]}, "journal_synced": {"$ne": True},
                                      "foreign": {"$ne": True}}, {"_id": 0}):
        n += await journal_manual(o)
    return n


async def report(token, oid, status, ticket="", price=0.0, lots=0.0, note="", profit=0.0, open_price=0.0, reason="", deal=""):
    c = await config()
    if token != c["token"]:
        return False
    if status == "cmd_done":
        await _cmd_done(oid, note)
        return True
    if status == "closed":
        await _closed(oid, ticket, price, profit, open_price, reason, deal)
        return True
    if status == "partial":
        o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0, "close_deals": 1, "profit": 1})
        if o is None or (deal and deal in (o.get("close_deals") or [])):
            return True
        await db.ea_orders.update_one({"oid": oid}, {"$set": {"profit": round((o.get("profit") or 0) + profit, 2), "partial": True},
                                                     "$push": {"close_deals": deal or new_id(), "events": {"at": now_iso(), "status": "filled",
                                                               "note": f"сетка: закрыто {lots:g} лот по {price:g} ({profit:+.2f})"}}})
        return True
    if status == "margin":
        m = float(note) if note.replace(".", "", 1).replace("-", "", 1).isdigit() else -1.0
        await db.ea_orders.update_one({"oid": oid, "status": "queued"}, {"$set": {"margin_exact": m, "lots_plan": lots}, "$push": {"events": {
            "at": now_iso(), "status": "queued", "note": f"советник посчитал маржу: {m:,.2f} на {lots:g} лот" if m >= 0 else "советник не смог посчитать маржу — оценка"}}})
        return True
    extra = {k: v for k, v in (("ticket", ticket), ("fill_price", price), ("lots", lots)) if v}
    if status == "rejected":
        txt = explain(note)
        o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0, "symbol": 1})
        await db.ea_state.update_one({"_id": "ea"}, {"$set": {"last_error": {"at": now_iso(), "text": txt, "symbol": (o or {}).get("symbol", "")}}}, upsert=True)
        await _set(oid, status, txt, raw_error=note, **extra)
        return True
    await _set(oid, status, NOTES.get(note, note) or status, **extra)
    return True


async def halt(on):
    c = await save({"halted": on})
    if not on:
        await db.ea_commands.delete_many({"action": "closeall", "status": "new"})
    if on:
        async for o in db.ea_orders.find({"status": {"$in": ["queued", "confirm"]}}, {"_id": 0, "oid": 1}):
            await _set(o["oid"], "cancelled", "Стоп всё: снято из очереди")
        await db.ea_commands.insert_one({"id": new_id(), "oid": "*", "action": "closeall", "status": "new", "note": "Стоп всё", "at": now_iso()})
    return c


def _was(o, *st):
    return any(e["status"] in st for e in o.get("events") or [])


def _remove_step(tests, where):
    """Step «снят по команде из приложения»: in-app remove action for a live test order; hint when it was removed by hand instead."""
    ok = any(t.get("cmd_done") and _was(t, "placed", "filled") for t in tests)
    step = {"key": "removed", "label": "Тестовый ордер снят по команде из приложения", "ok": ok}
    if ok:
        return step
    live = next((t for t in tests if t["status"] in ("placed", "filled")), None)
    if live:
        step.update(action=live["oid"], hint="Снимите его кнопкой справа или крестиком ✕ в таблице «Ордера» внизу этой страницы — не в " + where + ".")
    elif tests and tests[0]["status"] == "cancelled" and _was(tests[0], "placed", "filled"):
        step["hint"] = (f"Ордер сняли вручную в {where} — так команда из приложения не проверяется. Нажмите «Тестовый ордер» ещё раз и, когда он появится, "
                        "снимите его кнопкой «Снять из приложения» здесь или крестиком ✕ в таблице «Ордера» внизу страницы.")
    return step


def _checklist(c, ea, online, tests):
    placed = any(_was(t, "placed", "filled") for t in tests)
    rm = _remove_step(tests, "MT5")
    steps = [{"key": k, "label": lb, "ok": ok} for k, lb, ok in (("online", "Советник вышел на связь", online), ("demo", "Счёт демо", ea.get("mode") == "demo"),
                                                                  ("placed", "Тестовый ордер поставлен в терминале", placed))] + [rm]
    ready = all(s["ok"] for s in steps)
    return steps + [{"key": "semi", "label": "Можно включать полуавтомат", "ok": ready and c["enabled"]}], ready


def _checklist_bybit(c, cfg, st, online, tests):
    bt = [t for t in tests if t.get("bybit")]
    placed = any(_was(t, "placed", "filled") for t in bt)
    acc = ("demo", "Демо-счёт Bybit", True) if cfg["env"] == "demo" else ("demo", "Реальный счёт: первый ордер подтверждён", cfg["real_ok"])
    steps = [{"key": k, "label": lb, "ok": ok} for k, lb, ok in (("keys", "API-ключ, секрет и прокси указаны", bool(cfg["key"] and cfg["secret"] and cfg["proxy"])),
                                                                  ("online", "Связь с Bybit есть, баланс читается", online), acc,
                                                                  ("placed", "Тестовый ордер поставлен на Bybit", placed))] + [_remove_step(bt, "Bybit")]
    ready = all(s["ok"] for s in steps[1:])
    return steps + [{"key": "semi", "label": "Можно включать полуавтомат", "ok": ready and c["enabled"]}], ready


async def state():
    c = await config()
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0}) or {}
    online = bool(ea.get("at")) and (datetime.now(timezone.utc) - datetime.fromisoformat(ea["at"])).total_seconds() < 60
    orders = await db.ea_orders.find({}, {"_id": 0}).sort("created_at", -1).to_list(300)
    busy = {x["oid"] for x in await db.ea_commands.find({"status": {"$in": ["new", "sent"]}}, {"_id": 0, "oid": 1}).to_list(500)}
    for o in orders:
        o["cmd_pending"] = o.get("oid") in busy
        if "digits" not in o and o.get("app_symbol"):
            o["digits"] = digits(o["app_symbol"])
    own = [o for o in orders if not o.get("foreign")]
    tests = [o for o in own if o["source"] == "test"]
    if c["executor"] == "bybit":
        import bybit_exec as bx
        bcfg = await bx.config()
        bst = await db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}) or {}
        b_on = bool(bst.get("at")) and not bst.get("error") and (datetime.now(timezone.utc) - datetime.fromisoformat(bst["at"])).total_seconds() < 120
        steps, ready = _checklist_bybit(c, bcfg, bst, b_on, tests)
        errors = [{"at": o["events"][-1]["at"], "symbol": o["symbol"], "text": o["events"][-1]["note"]} for o in own if o["status"] == "rejected"][:5]
        return {"config": c, "ea": {**ea, "online": online}, "bybit": {**bx.public(bcfg), "state": {**bst, "online": b_on}}, "orders": orders,
                "checklist": steps, "ready": ready, "errors": errors, "open": await db.ea_orders.count_documents({"status": {"$in": ACTIVE}})}
    steps, ready = _checklist(c, ea, online, tests)
    meta = await db.mt5_feed.find_one({"_id": "meta"}, {"_id": 0, "count": 1, "at": 1}) or {}
    errors = [{"at": o["events"][-1]["at"], "symbol": o["symbol"], "text": o["events"][-1]["note"]} for o in own if o["status"] == "rejected"][:5]
    return {"config": c, "ea": {**ea, "online": online, "outdated": bool(ea.get("at")) and int(ea.get("ver") or 0) < EA_VERSION},
            "orders": orders, "checklist": steps, "ready": ready, "errors": errors, "broker_symbols": meta.get("count") or 0,
            "open": await db.ea_orders.count_documents({"status": {"$in": ACTIVE}})}


def _money(x, cur=""):
    return f"{x:+,.2f}".replace(",", " ") + (f" {cur}" if cur else "")


def _by_src(xs):
    m = sum(1 for o in xs if o["source"] == "main")
    return f"{len(xs)} (движок {m} · пробои {len(xs) - m})"


def _skip_groups(skipped):
    groups = {}
    for o in skipped:
        k = SKIP.get(o.get("reason")) or o["events"][-1]["note"]
        groups[k] = groups.get(k, 0) + 1
    return [f"  · {k} — {n}" for k, n in sorted(groups.items(), key=lambda x: -x[1])]


async def daily_text():
    c = await config()
    now = datetime.now(MSK)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    base = {"foreign": {"$ne": True}, "source": {"$ne": "test"}}
    day = await db.ea_orders.find({**base, "created_at": {"$gte": start}}, {"_id": 0}).to_list(3000)
    closed = await db.ea_orders.find({**base, "status": "closed", "closed_at": {"$gte": start}}, {"_id": 0}).to_list(500)
    opened = await db.ea_orders.find({**base, "status": {"$in": ["placed", "filled"]}}, {"_id": 0}).to_list(100)
    if not c["enabled"] and not day and not closed:
        return None
    ea = await db.ea_state.find_one({"_id": "bybit" if c["executor"] == "bybit" else "ea"}, {"_id": 0}) or {}
    cur = ea.get("currency", "")
    sent = [o for o in day if _was(o, "sent")]
    filled = [o for o in sent if _was(o, "filled") or o.get("fill_price")]
    skipped = [o for o in day if o["status"] == "skipped"]
    rejected = [o for o in day if o["status"] == "rejected"]
    lines = [f"<b>🤖 Автоторговля · {now:%d.%m.%Y}</b>"]
    if ea.get("at"):
        kind = {"demo": "ДЕМО", "real": "РЕАЛЬНЫЙ", "contest": "конкурс"}.get(ea.get("mode"), "тип неизвестен")
        lines.append(f"Счёт {ea.get('account') or '—'} ({kind}) · баланс {ea.get('balance', 0):,.2f} · средства {ea.get('equity', 0):,.2f} {cur}".replace(",", " "))
    if not sent and not closed and not opened:
        lines.append(f"Сделок не было · пропущено сигналов: {len(skipped)}")
        return "\n".join(lines + _skip_groups(skipped))
    lines.append(f"Отправлено ордеров: {_by_src(sent)} · исполнено: {_by_src(filled)}")
    money = [o["profit"] for o in closed if o.get("profit") is not None]
    rs = [o["r"] for o in closed if o.get("r") is not None]
    lines.append(f"<b>Итог дня: {_money(sum(money), cur) if money else 'н/д'} · {sum(rs):+.2f}R</b> · закрыто {len(closed)}")
    for o in closed:
        p = o.get("profit")
        mark = "✓" if (p or 0) > 0 else "✗" if (p or 0) < 0 else "•"
        why = f" ({REASON.get(o.get('close_reason'), o.get('close_reason'))})" if o.get("close_reason") else ""
        r = f" · {o['r']:+.2f}R" if o.get("r") is not None else ""
        lines.append(f"  {mark} {o['symbol']} {o['direction'].upper()} {_money(p, cur) if p is not None else 'прибыль н/д'}{r}{why}")
    lines += ["", f"<b>Открытые позиции ({len(opened)}):</b>"]
    lines += [f"  {o['symbol']} {o['direction'].upper()} @ {o.get('fill_price') or o['entry']} · {'в позиции' if o['status'] == 'filled' else 'лимитка'}"
              for o in opened] or ["  нет"]
    if skipped:
        lines += ["", f"<b>Пропущено сигналов: {len(skipped)}</b>"] + _skip_groups(skipped)
    if rejected:
        lines += ["", f"<b>Отклонено ({len(rejected)}):</b>"] + [f"  · {o['symbol']}: {o['events'][-1]['note']}" for o in rejected]
    return "\n".join(lines)


async def send_daily(force=False):
    from trades import notify
    c = await config()
    if not c["daily_summary"] and not force:
        return None
    text = await daily_text()
    if not text:
        return None
    return {"text": text, "message_id": await notify(text)}
