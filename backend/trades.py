import asyncio
import logging
from datetime import datetime, timezone
from core import db, get_settings, new_id, now_iso, currencies, pip_size, STRATEGY_NAMES, PHASE_NAMES
from candles import market_context, CandlesUnavailable
from charts import render_h4, render_w1
import telegram_client as tg

log = logging.getLogger("trades")
ACTIVE = ["pending", "open"]
EVENT_TITLES = {
    "fill": "✅ Лимит исполнен", "breakeven": "🛡 Стоп в безубыток", "tp": "🎯 Тейк-профит",
    "sl": "⛔ Стоп-лосс", "cancel": "✖ Ордер отменён", "gap_skip": "⚠ Gap-skip: отмена",
    "trail": "🔒 Стоп подтянут за H4 фрактал", "be_close": "🛡 Закрыта в безубыток",
}
STATUS_RU = {"skipped_risk": "пропущено по риску", "skipped_vision": "отсеяно фото-фильтром", "paused": "аварийная пауза", "rejected_phase": "фаза не определена"}


def _t(ms):
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat() if ms else now_iso()


def fmt(p, sym):
    return f"{p:.{3 if sym.endswith('JPY') else (2 if sym.startswith('XAU') else 5)}f}"


def result_r(tr, exit_price):
    risk = abs(tr["entry"] - tr.get("sl_initial", tr["sl"])) or 1e-9
    sign = 1 if tr["direction"] == "long" else -1
    return round((exit_price - tr["entry"]) / risk * sign, 3)


async def exposure(exclude_backtest=True):
    q = {"status": {"$in": ACTIVE}}
    if exclude_backtest:
        q["source"] = {"$ne": "backtest"}
    exp = {}
    async for t in db.trades.find(q, {"_id": 0, "symbol": 1, "risk_pct": 1}):
        for cur in currencies(t["symbol"]):
            exp[cur] = round(exp.get(cur, 0) + t.get("risk_pct", 0), 3)
    return exp


def setup_text(tr):
    s = tr["symbol"]
    arrow = "🟢 LONG" if tr["direction"] == "long" else "🔴 SHORT"
    bias = {"up": " ↑", "down": " ↓"}.get(tr.get("phase_bias"), "")
    lines = [
        f"<b>{s} · {STRATEGY_NAMES.get(tr['strategy'], tr['strategy'])}</b>",
        f"{arrow} · {'по рынку' if tr['order_type'] == 'market' else 'лимит'}",
        f"Фаза: {PHASE_NAMES.get(tr['phase'], tr['phase'])}{bias}",
        "",
        f"Вход: <code>{fmt(tr['entry'], s)}</code>",
        f"Стоп: <code>{fmt(tr['sl'], s)}</code>",
        f"Тейк: <code>{fmt(tr['tp'], s)}</code>",
        f"R:R 1:{tr['rr']:.2f} · риск {tr['risk_pct']}% · спред {tr['spread'] / pip_size(s):.1f} п.",
        f"Цель: {'W фрактал' if tr['target_type'] == 'fractal' else 'фикс. R'}" + (" · <b>цель близко</b>" if tr.get("tight") else "")
        + (f" · тейк ограничен {tr['tp_capped']:g}R (боковик)" if tr.get("tp_capped") else ""),
    ]
    if tr.get("checklist"):
        lines += ["", "<b>Почему вход:</b>"] + [f"{'✓' if v else '✗'} {k}" for k, v in tr["checklist"].items()]
    if tr.get("source") == "demo":
        lines += ["", "<i>DEMO-сигнал</i>"]
    return "\n".join(lines)


async def _chat():
    s = await get_settings()
    return s["telegram_chat_id"] if s.get("telegram_enabled") else None


CHART_FIELDS = {"_id": 0, "id": 1, "strategy": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "exit_price": 1, "result_r": 1,
                "status": 1, "source": 1, "setup_time": 1, "closed_time": 1, "outcome": 1, "rr": 1, "risk_pct": 1}


async def pair_trades(symbol, strategy=None):
    q = {"symbol": symbol, "status": {"$in": ["pending", "open", "closed"]}, "$nor": [{"source": "demo", "setup_bar": 0}]}
    if strategy:
        q["strategy"] = strategy
    return await db.trades.find(q, CHART_FIELDS).sort("setup_time", 1).to_list(3000)


async def deliver_charts(trade_id):
    tr = await db.trades.find_one({"id": trade_id}, {"_id": 0})
    chat = await _chat()
    try:
        ctx = await market_context(tr["symbol"])
    except CandlesUnavailable:
        await db.trades.update_one({"id": trade_id}, {"$set": {"charts_status": "pending"}})
        return
    hist = await pair_trades(tr["symbol"])
    h4 = await asyncio.to_thread(render_h4, ctx, tr, hist)
    w1 = await asyncio.to_thread(render_w1, ctx, hist)
    if not chat:
        await db.trades.update_one({"id": trade_id}, {"$set": {"charts_status": "no_chat"}})
        return
    try:
        await tg.send_album(chat, [("h4", h4), ("w1", w1)], f"{tr['symbol']} · H4 + W1", tr.get("tg_message_id"))
        await db.trades.update_one({"id": trade_id}, {"$set": {"charts_status": "sent"}})
    except Exception as e:  # noqa: BLE001
        log.warning("album failed: %s", e)
        await db.trades.update_one({"id": trade_id}, {"$set": {"charts_status": "failed", "tg_error": str(e)}})


async def totals_text(tr):
    from stats import metrics
    ts = await db.trades.find({"source": "live", "status": "closed", "result_r": {"$ne": None}}, {"_id": 0, "symbol": 1, "strategy": 1, "result_r": 1}).to_list(50000)
    line = lambda t, xs: (lambda m: f"{t}: {m['n']} сд · WR {m['winrate']}% · <b>{m['total_r']:+.2f}R</b>")(metrics([x["result_r"] for x in xs]))  # noqa: E731
    return ("📊 <b>Итог форварда</b>\n" + line("• Все сделки", ts) + "\n" + line(f"• {tr['symbol']}", [x for x in ts if x["symbol"] == tr["symbol"]])
            + "\n" + line(f"• {STRATEGY_NAMES.get(tr['strategy'], tr['strategy'])}", [x for x in ts if x["strategy"] == tr["strategy"]]))


async def notify(text, reply_to=None, markup=None):
    chat = await _chat()
    if not chat:
        return None
    try:
        return await tg.send_text(chat, text, reply_to, markup)
    except Exception as e:  # noqa: BLE001
        log.warning("telegram send failed: %s", e)
        return None


async def process_event(p: dict):
    s = await get_settings()
    sym, strat, ev = p["symbol"], p["strategy"], p["event"]
    setup_bar = p.get("setup_bar") or p["bar_time"]
    tkey = f"{sym}|{strat}|{setup_bar}"
    ekey = f"{sym}|{strat}|{p['bar_time']}|{ev}"
    try:
        await db.events.insert_one({"key": ekey, "trade_key": tkey, "payload": p, "received_at": now_iso()})
    except Exception:  # noqa: BLE001  duplicate key
        return {"status": "duplicate", "key": ekey}

    if ev == "setup":
        tr = {
            "id": new_id(), "key": tkey, "symbol": sym, "strategy": strat, "direction": p["direction"],
            "order_type": p.get("order_type", "limit"), "entry": p["entry"], "sl": p["sl"], "tp": p["tp"],
            "rr": p.get("rr") or abs(p["tp"] - p["entry"]) / (abs(p["entry"] - p["sl"]) or 1e-9),
            "risk_pct": p.get("risk_pct") or s["default_risk_pct"], "phase": p.get("phase", "undefined"),
            "phase_bias": p.get("phase_bias"), "spread": p.get("spread", 0.0),
            "target_type": p.get("target_type", "fixed"), "tight": bool(p.get("tight")),
            "checklist": p.get("checklist") or {}, "source": p.get("source", "live"),
            "setup_bar": setup_bar, "setup_time": _t(setup_bar), "created_at": now_iso(),
            "status": "open" if p.get("order_type") == "market" else "pending",
            "be": False, "result_r": None, "events": [{"event": "setup", "time": _t(p["bar_time"])}],
            "user_decision": None, "user_result_r": None, "charts_status": "none", "tg_message_id": None,
            "origin": p.get("origin", "pine"), "range_key": p.get("range_key"), "tp_capped": p.get("tp_capped"),
            "hold_tp0": p.get("hold_tp0"), "hold_x": p.get("hold_x"),
        }
        exp = await exposure()
        over = [c for c in currencies(sym) if exp.get(c, 0) + tr["risk_pct"] > s["risk_limit_pct"]]
        import datacheck
        price_ok, price_note = await datacheck.entry_ok(sym, int(setup_bar) // 1000, tr["entry"]) if tr["source"] == "live" else (True, None)
        if not price_ok:
            tr["status"] = "data_error"
            tr["skip_reason"] = price_note
            log.warning("%s %s refused: %s", sym, strat, price_note)
        elif s["paused"]:
            tr["status"] = "paused"
        elif tr["phase"] == "undefined":
            tr["status"] = "rejected_phase"
        elif over:
            tr["status"] = "skipped_risk"
            tr["skip_reason"] = f"лимит риска {s['risk_limit_pct']}% по {', '.join(over)}"
        if tr["status"] in ACTIVE:
            import vision
            ok, vi = await vision.check_main(sym, setup_bar, tr)
            if vi:
                tr["vision"] = vi
            if not ok:
                tr["status"] = "skipped_vision"
                tr["skip_reason"] = f"фото-фильтр: вероятность тейка раньше стопа {round(vi['p'] * 100)}%"
        await db.trades.insert_one(dict(tr))
        if tr["status"] in ACTIVE and tr["source"] == "live":
            try:
                import testnet
                await testnet.on_main(tr)
            except Exception as e:  # noqa: BLE001
                log.warning("testnet: %s", e)
        if tr["status"] in ACTIVE:
            import vision
            vt = vision.text(tr.get("vision"))
            mid = await notify(setup_text(tr) + (f"\n{vt}" if vt else ""), markup=tg.decision_keyboard(tr["id"]))
            if mid:
                await db.trades.update_one({"id": tr["id"]}, {"$set": {"tg_message_id": mid, "tg_chat_id": await _chat()}})
                import autotrade
                await autotrade.auto("main", tr["id"])
                if vt:
                    img = await vision.snap_for(sym, tr["vision"]["t"], tr)
                    if img:
                        try:
                            await tg.send_photo(await _chat(), img, f"🧠 Что видела сеть (сделка развёрнута как лонг): H4 с FVG, фракталами, TP/SL и неделя W\n{vt}", None, mid)
                        except Exception as e:  # noqa: BLE001
                            log.warning("vision photo: %s", e)
            asyncio.create_task(deliver_charts(tr["id"]))
        return {"status": tr["status"], "trade_id": tr["id"]}

    tr = await db.trades.find_one({"key": tkey}, {"_id": 0})
    if not tr:
        return {"status": "orphan", "key": tkey}
    if tr.get("manual"):
        return {"status": "manual", "trade_id": tr["id"], "event": ev}
    upd = {}
    price = p.get("price")
    if ev == "fill" and tr["status"] == "pending":
        upd["status"] = "open"
    elif ev == "breakeven":
        upd["be"] = True
    elif ev == "trail_on":
        await db.trades.update_one({"id": tr["id"]}, {"$set": {"trail_on": True}})
        return {"status": "ok", "trade_id": tr["id"], "event": ev}
    elif ev == "trail":
        upd.update({"sl": price, "sl_initial": tr.get("sl_initial", tr["sl"])})
    elif ev in ("tp", "sl"):
        exit_price = price or (tr["tp"] if ev == "tp" else (tr["entry"] if tr["be"] else tr["sl"]))
        upd.update({"status": "closed", "exit_price": exit_price, "result_r": result_r(tr, exit_price),
                    "outcome": ev, "closed_time": _t(p["bar_time"])})
    elif ev in ("cancel", "gap_skip"):
        upd.update({"status": "cancelled", "cancel_reason": p.get("reason") or ev, "closed_time": _t(p["bar_time"])})
        import autotrade
        await autotrade.app_exit("main", tr["id"], "cancel", f"отменено приложением: {p.get('reason') or ev}")
    await db.trades.update_one({"id": tr["id"]}, {"$set": upd, "$push": {"events": {"event": ev, "time": _t(p["bar_time"]), "price": price}}})
    if tr["status"] in ACTIVE and not s["paused"]:
        extra = f"\nРезультат: <b>{upd['result_r']:+.2f}R</b>" if "result_r" in upd else (f"\nНовый стоп: <b>{fmt(price, tr['symbol'])}</b>" if ev == "trail" else "")
        if ev in ("cancel", "gap_skip"):
            extra = f"\nПричина: {upd['cancel_reason']}"
        if ev in ("tp", "sl"):
            if not tr.get("tg_message_id"):
                extra += f"\nВход: {tr['direction'].upper()} {fmt(tr['entry'], tr['symbol'])} · {tr['setup_time'][:16].replace('T', ' ')} UTC"
            extra += "\n\n" + await totals_text(tr)
            if ev == "sl" and abs(upd["result_r"]) < 0.05:
                ev = "be_close"
        msg = f"{EVENT_TITLES.get(ev, ev)} · <b>{tr['symbol']}</b> {STRATEGY_NAMES.get(tr['strategy'], tr['strategy'])}{extra}"
        if upd.get("status") == "closed":
            asyncio.create_task(_close_notify(msg, {**tr, **upd}))
        else:
            await notify(msg, tr.get("tg_message_id"))
    return {"status": "ok", "trade_id": tr["id"], "event": ev}


async def _close_notify(msg, tr):
    """Close message with the AI review, backtest-verified advice and a button to the trade chart in the app."""
    import close_review
    try:
        part, kb = await close_review.telegram_part(tr)
    except Exception as e:  # noqa: BLE001
        log.warning("close review failed: %s", e)
        part, kb = "", None
    await notify(msg + part, tr.get("tg_message_id"), kb)


async def update_levels(tr, sl=None, tp=None):
    if tr["status"] not in ACTIVE:
        raise ValueError("уровни можно менять только у открытой позиции или лимита")
    sign = 1 if tr["direction"] == "long" else -1
    new_sl, new_tp = sl if sl is not None else tr["sl"], tp if tp is not None else tr["tp"]
    if (tr["entry"] - new_sl) * sign <= 0:
        raise ValueError("стоп должен быть по другую сторону от входа")
    if (new_tp - tr["entry"]) * sign <= 0:
        raise ValueError("тейк должен быть по направлению сделки")
    upd = {"sl": new_sl, "tp": new_tp, "rr": round(abs(new_tp - tr["entry"]) / abs(tr["entry"] - new_sl), 3)}
    if "sl_initial" not in tr:
        upd["sl_initial"] = tr["sl"]
    ev = {"event": "levels_changed", "time": now_iso(), "price": None, "sl": new_sl, "tp": new_tp}
    await db.trades.update_one({"id": tr["id"]}, {"$set": upd, "$push": {"events": ev}})
    s = tr["symbol"]
    parts = []
    if new_sl != tr["sl"]:
        parts.append(f"Стоп {fmt(tr['sl'], s)} → <b>{fmt(new_sl, s)}</b>")
    if new_tp != tr["tp"]:
        parts.append(f"Тейк {fmt(tr['tp'], s)} → <b>{fmt(new_tp, s)}</b>")
    if parts:
        await notify(f"✏️ Уровни изменены · <b>{s}</b> {STRATEGY_NAMES.get(tr['strategy'], tr['strategy'])}\n" + "\n".join(parts) + f"\nR:R 1:{upd['rr']:.2f}", tr.get("tg_message_id"))
    return await db.trades.find_one({"id": tr["id"]}, {"_id": 0})


WELCOME = ("<b>FVG Trader</b>\nЧтобы сигналы приходили сюда, откройте в приложении «Настройки → Отправка в Telegram» и нажмите «Найти чат».\n"
           "Когда чат подключён, просто напишите вопрос — ответит встроенный помощник платформы: статистика, позиции, ордера, цены и уровни инструментов, вопросы о системе — с графиками. Доступно по платной подписке, до 30 вопросов в день.")


async def _on_text(msg):
    chat, text = msg["chat"]["id"], (msg.get("text") or "").strip()
    if text.startswith(("/start", "/help")):
        return await tg.send_text(chat, WELCOME)
    text = text[4:].strip() if text.startswith("/ask") else text
    s = await get_settings()
    if not text or text.startswith("/") or str(chat) != str(s.get("telegram_chat_id") or ""):
        return
    import assistant
    await assistant.telegram_reply(chat, text)


async def handle_tg_update(u):
    ch = tg.chat_of(u)
    if ch:
        await db.tg_chats.update_one({"id": ch["id"]}, {"$set": ch}, upsert=True)
    if (u.get("message") or {}).get("text"):
        try:
            return await _on_text(u["message"])
        except Exception as e:  # noqa: BLE001
            log.warning("telegram text: %s", e)
            return
    cb = u.get("callback_query")
    if cb and (cb.get("data") or "").startswith("b:"):
        import breakout
        return await breakout.on_callback(cb)
    if cb and (cb.get("data") or "").startswith("p:"):
        import poscard
        return await poscard.on_callback(cb)
    if cb and (cb.get("data") or "").startswith("x:"):
        import bybit_exec
        return await bybit_exec.on_callback(cb)
    if not cb or not (cb.get("data") or "").startswith("d:"):
        return
    _, decision, tid = cb["data"].split(":", 2)
    r = await db.trades.update_one({"id": tid}, {"$set": {"user_decision": decision, "decided_via": "telegram", "decided_at": now_iso()}})
    if r.matched_count and decision == "took":
        import autotrade
        await autotrade.on_main(tid, "manual")
    text = "Записано: " + ("взял" if decision == "took" else "пропустил") if r.matched_count else "Сделка не найдена"
    try:
        await tg.answer_callback(cb["id"], text)
        msg = cb.get("message") or {}
        if r.matched_count and msg:
            await tg.edit_markup(msg["chat"]["id"], msg["message_id"], tg.decision_keyboard(tid, decision))
    except Exception as e:  # noqa: BLE001
        log.warning("callback reply failed: %s", e)


async def _housekeep():
    try:
        import dayhist
        await dayhist.capture()
    except Exception as e:  # noqa: BLE001
        log.warning("settings day snapshot: %s", e)
    async for t in db.trades.find({"charts_status": "pending"}, {"_id": 0, "id": 1}):
        await deliver_charts(t["id"])
    s = await get_settings()
    cutoff = datetime.now(timezone.utc).timestamp() - s["limit_cancel_bars"] * 14400
    async for t in db.trades.find({"status": "pending", "source": "live"}, {"_id": 0}):
        if int(t["setup_bar"]) / 1000 < cutoff:
            await process_event({"symbol": t["symbol"], "strategy": t["strategy"], "event": "cancel",
                                 "bar_time": int(datetime.now(timezone.utc).timestamp() * 1000),
                                 "setup_bar": t["setup_bar"], "reason": f"не исполнен за {s['limit_cancel_bars']} свечей H4"})


async def housekeeping_loop():
    import tenant
    from core import lift_mongod_fd_limit
    while True:
        lift_mongod_fd_limit()
        try:
            await tenant.each(_housekeep)
        except Exception as e:  # noqa: BLE001
            log.warning("housekeeping: %s", e)
        await asyncio.sleep(300)
