"""Buttons of the position card: early-exit grid (6 parts within ±10 % of the exit point), cancel point (one order closing the whole
position = the stop moved there), stop at −10 % of the current profit, reversal by 180° — on MT5 (EA grid / tp: / sl: commands)
and on Bybit (reduce-only limits, trading-stop). Every action can be taken back with its «Не принимать» button."""
from core import db, new_id, now_iso

DIR_RU = {"long": "лонг", "short": "шорт"}


class ActError(Exception):
    pass


def _sg(o):
    return 1 if o["direction"] == "long" else -1


async def _ea_ver():
    import autotrade as at
    return int(((await db.ea_state.find_one({"_id": "ea"}, {"ver": 1})) or {}).get("ver") or 0), at


async def _cmd(oid, action, note):
    if await db.ea_commands.find_one({"oid": oid, "status": {"$in": ["new", "sent"]}}, {"_id": 1}):
        raise ActError("по позиции уже есть неотправленная команда — подождите ответа советника MT5 (до минуты)")
    await db.ea_commands.insert_one({"id": new_id(), "oid": oid, "action": action, "status": "new", "note": note, "at": now_iso()})


async def _event(oid, note, **sets):
    await db.ea_orders.update_one({"oid": oid}, {"$set": sets, "$push": {"events": {"at": now_iso(), "status": "cmd", "note": note}}} if sets else
                                  {"$push": {"events": {"at": now_iso(), "status": "cmd", "note": note}}})


def _valid_sl(o, px, price):
    sg = _sg(o)
    if (price - px) * sg <= 0:
        raise ActError("цена уже за этим уровнем — стоп туда поставить нельзя")


# ---- Bybit ----
async def _bybit():
    import bybit_exec as bx
    import twin
    cfg = await bx.config()
    if cfg["env"] == "real" and twin.is_preview():
        raise ActError("реальный счёт Bybit исполняет только сайт — в превью кнопки по нему не работают")
    return bx, cfg


async def _by_cancel(bx, cfg, o, tag):
    ids, _ = await bx._open(cfg)
    for lid in [x for x in ids if x and x.startswith(f"{o['oid']}{tag}")]:
        try:
            await bx.call(cfg, "POST", "/v5/order/cancel", body={"category": "linear", "symbol": o["bybit_symbol"], "orderLinkId": lid})
        except bx.BybitError as e:
            if e.code not in (110001, 170213):
                raise


async def _by_sl(o, px):
    bx, cfg = await _bybit()
    v = bx._px(px * (o.get("ratio") or 1.0), o["b_tick"])
    await bx.call(cfg, "POST", "/v5/position/trading-stop", body={"category": "linear", "symbol": o["bybit_symbol"], "tpslMode": "Full", "stopLoss": v, "positionIdx": 0})
    return float(v)


async def _by_early(o, levels):
    from decimal import Decimal
    bx, cfg = await _bybit()
    _, pos = await bx._open(cfg)
    p = pos.get(o["bybit_symbol"])
    if not p:
        raise ActError("позиция на Bybit не найдена")
    await _by_cancel(bx, cfg, o, "g")
    await _by_cancel(bx, cfg, o, "x")
    size, k, side = Decimal(p["size"]), o.get("ratio") or 1.0, "Sell" if o["direction"] == "long" else "Buy"
    part, placed, left = bx._q(float(size) / len(levels), o["b_step"]), [], size
    for j, lv in enumerate(levels):
        q = str(left) if j == len(levels) - 1 else part
        if Decimal(q) < Decimal(str(o.get("b_min") or 0)) or Decimal(q) <= 0:
            continue
        await bx.call(cfg, "POST", "/v5/order/create", body={"category": "linear", "symbol": o["bybit_symbol"], "side": side, "orderType": "Limit", "qty": q,
                                                          "reduceOnly": True, "price": bx._px(lv * k, o["b_tick"]), "timeInForce": "GTC", "positionIdx": 0,
                                                          "orderLinkId": f"{o['oid']}x{j}"})
        placed.append(q)
        left -= Decimal(q)
    if not placed:
        raise ActError("объём позиции слишком мал, чтобы разделить его на части")
    return len(placed)


async def _by_early_off(o):
    bx, cfg = await _bybit()
    await _by_cancel(bx, cfg, o, "x")
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"grid_set": False}})


# ---- actions ----
async def early(o, pc, on):
    """On: the grid of the early exit (5 parts + the take moved to the 6th level); off: the previous grid and take come back."""
    oid = o["oid"]
    if on:
        lv = pc.get("early_px") or []
        if not lv:
            raise ActError("точки раннего выхода нет — история группы не даёт её (или цена её уже прошла)")
        if o.get("bybit"):
            n = await _by_early(o, lv)
        else:
            ver, at = await _ea_ver()
            if ver < at.TP_VER:
                raise ActError(f"нужен советник MT5 v{at.TP_VER}+ — скачайте его на странице «Автоторговля»")
            if not o.get("lots"):
                raise ActError("советник ещё не сообщил объём позиции — попробуйте через минуту")
            orig = pc.get("orig") or {k: o.get(k) for k in ("grid", "grid_levels", "grid_cum", "grid_be", "trail", "tp")}
            n = len(lv)
            await _cmd(oid, f"tp:{lv[-1]:.10g}", "ранний выход: тейк на последний уровень сетки")
            await db.ea_orders.update_one({"oid": oid}, {"$set": {"grid": n > 1, "grid_levels": lv[:-1], "grid_cum": [round((j + 1) / n, 6) for j in range(n - 1)],
                                                                 "grid_be": False, "trail": 0.0, "tp": lv[-1], "pc.orig": orig}})
        await _event(oid, f"ранний выход принят: {n} ордеров на закрытие {', '.join(f'{x:g}' for x in lv)}")
        return f"Сетка раннего выхода выставлена: {n} ордеров"
    if o.get("bybit"):
        await _by_early_off(o)
    else:
        orig = pc.get("orig")
        if orig:
            await _cmd(oid, f"tp:{orig['tp']:.10g}", "ранний выход отменён: прежний тейк")
            await db.ea_orders.update_one({"oid": oid}, {"$set": {k: v for k, v in orig.items() if v is not None},
                                                         "$unset": {**{k: "" for k, v in orig.items() if v is None}, "pc.orig": ""}})
    await _event(oid, "ранний выход не принят — лимитки сетки сняты, прежний тейк")
    return "Лимитки раннего выхода сняты"


async def set_sl(o, px, note):
    if o.get("bybit"):
        v = await _by_sl(o, px)
        await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"b_sl": v, "sl": px}})
    else:
        ver, at = await _ea_ver()
        if ver < at.SL_VER:
            raise ActError(f"нужен советник MT5 v{at.SL_VER} (умеет переносить стоп) — скачайте его на странице «Автоторговля» и перекомпилируйте")
        await _cmd(o["oid"], f"sl:{px:.10g}", note)
    await _event(o["oid"], f"{note}: стоп {px:g}")


async def cancel_point(o, pc, price, on):
    if on:
        px = pc.get("cancel_px")
        if not px:
            raise ActError("точки отмены нет — по истории группы обычный стоп уже ближе")
        _valid_sl(o, px, price)
        await set_sl(o, px, "отмена принята (выход всей позицией в точке отмены)")
        return f"Ордер в точке отмены: {px:g}", {"pc.sl_orig": pc.get("sl_orig") or o["sl"], "pc.sl_mode": "cancel"}
    orig = pc.get("sl_orig")
    if pc.get("sl_mode") == "cancel" and orig:
        await set_sl(o, orig, "отмена не принята — прежний стоп")
    return "Ордер отмены снят — прежний стоп", {"pc.sl_mode": None}


async def lock(o, pc, price):
    px = pc.get("lock_px")
    if not px:
        raise ActError("сделка сейчас не в плюсе — фиксировать нечего")
    _valid_sl(o, px, price)
    if o.get("sl") and (px - o["sl"]) * _sg(o) <= 0:
        raise ActError("текущий стоп уже не хуже — переносить не нужно")
    await set_sl(o, px, "стоп на −10% прибыли")
    return f"Стоп перенесён на {px:g} (−10% от прибыли)", {"pc.sl_orig": pc.get("sl_orig") or o["sl"], "pc.sl_mode": "lock", "pc.lock_done": px}


def _mirror(o, c):
    """Reversal without the opposite-imbalance signal: at the market, stop 1R away (the risk of the original trade), take at the same R:R."""
    import time
    if not c or not c.get("price") or not c.get("sl0"):
        raise ActError("нет текущей цены или исходного стопа — разворот не рассчитать")
    nd = "short" if o["direction"] == "long" else "long"
    sg, dg = (1 if nd == "long" else -1), c.get("dg") or 5
    risk, rr, p = abs(c["entry"] - c["sl0"]), c.get("rr") or 2.0, c["price"]
    return {"dir": nd, "entry": round(p, dg), "sl": round(p - sg * risk, dg), "tp": round(p + sg * rr * risk, dg), "rr": rr, "bar": int(time.time()), "manual": True}


async def reverse(o, pc, c=None):
    """Close the position and open the opposite one at the market: by the opposite-imbalance signal (S3 rules) or, without it, mirrored."""
    import autotrade as at
    rv = pc.get("rev") or _mirror(o, c)
    tid = new_id()
    nd = rv["dir"]
    why = ({"Ручной разворот из терминала": True, "Стоп 1R от цены": True, "Тейк на тот же R:R": True} if rv.get("manual") else
           {"Противоположный H4 FVG ≥ 2× имбаланса входа": True, "Стоп за FVG": True, "Цель по правилам S3": True})
    tr = {"id": tid, "key": f"rev|{o['app_symbol']}|{o['oid']}", "symbol": o["app_symbol"], "strategy": pc.get("st") or "S3", "direction": nd,
          "order_type": "market", "entry": rv["entry"], "sl": rv["sl"], "tp": rv["tp"], "rr": rv["rr"], "source": "live", "origin": "reverse",
          "reverse_of": o["oid"], "setup_bar": rv["bar"] * 1000, "setup_time": now_iso(), "status": "open", "created_at": now_iso(),
          "checklist": why,
          "events": [{"at": now_iso(), "status": "open", "note": f"разворот на 180°{' (ручной)' if rv.get('manual') else ''}: {DIR_RU[o['direction']]} → {DIR_RU[nd]}"}]}
    await db.trades.insert_one(dict(tr))
    new = await at.on_main(tid, "manual", force_rev=True)
    if not new:
        await db.trades.delete_one({"id": tid})
        raise ActError("новая сделка не отправлена — проверьте «Автоторговлю» (включена ли, лимит сделок)")
    return f"Разворот: закрываю {DIR_RU[o['direction']]}, открываю {DIR_RU[nd]} · стоп {rv['sl']:g} · тейк {rv['tp']:g}", {"pc.rev_done": new["oid"]}
