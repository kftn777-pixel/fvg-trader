"""Independent Bybit testnet (or demo) account for scoring signals: the main engine and / or tester strategies open and close trades there
(market / limit with exchange stop and take). One trade per Bybit symbol at a time; size = the same risk % of the testnet equity."""
import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from decimal import ROUND_DOWN

import bybit_exec as bx
from core import db, get_settings, new_id, now_iso, save_settings
from tenant import UserLock, slug

log = logging.getLogger("testnet")
bx.URLS.setdefault("testnet", "https://api-testnet.bybit.com")
DEFAULT = {"env": "testnet", "key": "", "secret": "", "proxy": "", "mode": "off", "strategies": [], "leverage": 5}
ENVS = ("testnet", "demo")
MODES = ("off", "main", "tester", "both")
ACTIVE = ["queued", "placed", "filled"]
_spec = {}
_lock = UserLock()


async def config():
    raw = (await get_settings()).get("testnet") or {}
    c = {**DEFAULT, **raw, "from_env": False}
    if not c["key"] and not slug() and os.environ.get("BYBIT_TESTNET_API_KEY"):
        c.update(key=os.environ["BYBIT_TESTNET_API_KEY"].strip(), secret=os.environ.get("BYBIT_TESTNET_API_SECRET", "").strip(), from_env=True)
    if not c["proxy"]:
        c["proxy"] = (await bx.config())["proxy"]
    return c


def public(c):
    return {"env": c["env"], "mode": c["mode"], "strategies": c["strategies"], "leverage": c["leverage"], "key": bx._mask(c["key"]),
            "has_secret": bool(c["secret"]), "from_env": c["from_env"], "proxy": bx._mask_proxy(c["proxy"]),
            "keys_source": "vault" if c["from_env"] else "app" if c["key"] else "none", "keys_at": c.get("keys_at")}


async def save(patch):
    raw = dict((await get_settings()).get("testnet") or {})
    for k in ("env", "mode", "strategies", "leverage"):
        if k in patch and patch[k] is not None:
            raw[k] = patch[k]
    if patch.get("proxy"):
        raw["proxy"] = patch["proxy"].strip()
    await save_settings({"testnet": raw})
    return public(await config())


async def set_keys(key, secret):
    """New / replaced API keys entered in the app (they take priority over the vault keys); verified right away."""
    raw = dict((await get_settings()).get("testnet") or {})
    if key is None:
        raw.pop("key", None), raw.pop("secret", None), raw.pop("keys_at", None)
    else:
        raw.update(key=key.strip(), secret=secret.strip(), keys_at=now_iso())
    await save_settings({"testnet": raw})
    await _state(error="", equity=None)
    return {"config": public(await config()), "check": await check() if key is not None or (await config())["key"] else None}


def _on(c, source):
    return c["key"] and c["secret"] and (c["mode"] == "both" or c["mode"] == source)


async def specs(c):
    hit = _spec.get(c["env"])
    if hit and time.time() - hit[0] < 6 * 3600:
        return hit[1]
    out, err = {}, None
    for t in (None, *bx.TYPES):
        cur = ""
        while True:
            try:
                res = await bx.call(c, "GET", "/v5/market/instruments-info",
                                    {"category": "linear", "limit": 1000, **({"symbolType": t} if t else {}), **({"cursor": cur} if cur else {})}, signed=False)
            except bx.BybitError as e:
                err = err or e
                break
            for x in res.get("list", []):
                if x.get("quoteCoin") == "USDT" or t:
                    out[x["symbol"]] = {"tick": x["priceFilter"]["tickSize"], "step": x["lotSizeFilter"]["qtyStep"], "min": x["lotSizeFilter"]["minOrderQty"],
                                        "max_lev": x["leverageFilter"]["maxLeverage"]}
            cur = res.get("nextPageCursor") or ""
            if not cur:
                break
    if not out:
        raise err or bx.BybitError(-1, "Bybit не вернул список инструментов")
    _spec[c["env"]] = (time.time(), out)
    return out


def symbol_of(app_sym, sp):
    return app_sym if app_sym in sp else bx.bybit_symbol(app_sym, sp)


async def _state(**kw):
    await db.ea_state.update_one({"_id": "testnet"}, {"$set": kw}, upsert=True)


async def _ev(o, status, note, **extra):
    await db.tn_orders.update_one({"id": o["id"]}, {"$set": {"status": status, **extra}, "$push": {"events": {"at": now_iso(), "status": status, "note": note}}})


# ---------- signals in ----------
async def enqueue(source, ref, strategy, app_sym, direction, kind, entry, sl, tp, be_at=0, meta=None):
    c = await config()
    if not _on(c, source) or not (entry and sl) or await db.tn_orders.find_one({"source": source, "ref": ref}, {"_id": 1}):
        return None
    o = {"id": new_id(), "link": f"tn{new_id()[:20]}", "source": source, "ref": ref, "strategy": strategy, "app_symbol": app_sym, "symbol": None,
         "direction": direction, "type": kind, "entry": entry, "sl": sl, "tp": tp, "be_at": be_at or 0, "status": "queued", "created_at": now_iso(),
         "env": c["env"], **(meta or {}), "events": [{"at": now_iso(), "status": "queued", "note": "сигнал получен"}]}
    await db.tn_orders.insert_one(dict(o))
    return o


async def on_main(tr):
    """Main-engine setup → the same order on the testnet (independent of the main executor)."""
    from engine import engine_params
    P = engine_params(await get_settings())
    sg = 1 if tr["direction"] == "long" else -1
    be = tr.get("hold_tp0") or (tr["entry"] + sg * P["be_at_r"] * abs(tr["entry"] - tr["sl"]) if P.get("be_on", True) and P.get("be_at_r")
                                and tr["strategy"] not in (P.get("be_skip") or []) else 0)
    await enqueue("main", tr["id"], tr["strategy"], tr["symbol"], tr["direction"], "limit" if tr["status"] == "pending" else "market",
                  tr["entry"], tr["sl"], tr["tp"], be)


async def exit_ref(source, ref, note):
    o = await db.tn_orders.find_one({"source": source, "ref": ref, "status": {"$in": ACTIVE}}, {"_id": 0})
    if o:
        await db.tn_orders.update_one({"id": o["id"]}, {"$set": {"close_req": note}})


# ---------- executor ----------
def _qty(x, step):
    return bx._q(x, step, ROUND_DOWN)


async def _place(c, o, sp, equity, busy):
    sym = symbol_of(o["app_symbol"], sp)
    if not sym:
        return await _ev(o, "skipped", f"{o['app_symbol']}: такого инструмента нет на Bybit {c['env']}")
    if sym in busy:
        return await _ev(o, "skipped", f"по {sym} в тестнете уже есть сделка", symbol=sym)
    s = sp[sym]
    from autotrade import config as at_config
    risk_pct = (await at_config())["risk_pct"]
    risk_usd = equity * risk_pct / 100
    dist = abs(o["entry"] - o["sl"])
    qty = float(_qty(risk_usd / dist, s["step"])) if dist else 0
    lev = min(float(c["leverage"]), float(s["max_lev"]))
    cap = float(_qty(equity * lev * 0.9 / o["entry"], s["step"]))
    qty = min(qty, cap)
    if qty < float(s["min"]):
        return await _ev(o, "skipped", f"объём {qty:g} меньше минимального {s['min']} (риск {risk_usd:.2f}$)", symbol=sym)
    try:
        await bx.call(c, "POST", "/v5/position/set-leverage", body={"category": "linear", "symbol": sym, "buyLeverage": str(lev), "sellLeverage": str(lev)})
    except bx.BybitError as e:
        if e.code not in (110043,):
            log.info("testnet leverage %s: %s", sym, e.text())
    body = {"category": "linear", "symbol": sym, "side": "Buy" if o["direction"] == "long" else "Sell", "orderType": "Market" if o["type"] == "market" else "Limit",
            "qty": bx._num(qty), "orderLinkId": o["link"], "positionIdx": 0, "tpslMode": "Full", "stopLoss": bx._px(o["sl"], s["tick"])}
    if o["tp"]:
        body["takeProfit"] = bx._px(o["tp"], s["tick"])
    if o["type"] == "limit":
        body.update(price=bx._px(o["entry"], s["tick"]), timeInForce="GTC")
    try:
        await bx.call(c, "POST", "/v5/order/create", body=body)
    except bx.BybitError as e:
        return await _ev(o, "rejected", e.text(), symbol=sym)
    busy.add(sym)
    await _ev(o, "placed", f"{body['orderType']} {body['side']} {body['qty']} {sym}", symbol=sym, qty=qty, risk_usd=round(risk_usd, 2), placed_at=now_iso())


async def _order(c, o):
    for path in ("/v5/order/realtime", "/v5/order/history"):
        res = await bx.call(c, "GET", path, {"category": "linear", "symbol": o["symbol"], "orderLinkId": o["link"]})
        if res.get("list"):
            return res["list"][0]
    return None


async def _closed_pnl(c, o):
    since = int(datetime.fromisoformat(o.get("filled_at") or o["placed_at"]).timestamp() * 1000)
    res = await bx.call(c, "GET", "/v5/position/closed-pnl", {"category": "linear", "symbol": o["symbol"], "limit": 20})
    xs = [x for x in res.get("list", []) if int(x["createdTime"]) >= since]
    if not xs:
        return None
    return {"pnl": round(sum(float(x["closedPnl"]) for x in xs), 2), "exit": float(xs[0]["avgExitPrice"])}


async def _close(c, o, pos, note):
    if o["status"] == "placed":
        try:
            await bx.call(c, "POST", "/v5/order/cancel", body={"category": "linear", "symbol": o["symbol"], "orderLinkId": o["link"]})
        except bx.BybitError as e:
            if e.code not in (110001, 170213):
                return log.info("testnet cancel: %s", e.text())
        return await _ev(o, "cancelled", note)
    p = pos.get(o["symbol"])
    if p:
        await bx.call(c, "POST", "/v5/order/create", body={"category": "linear", "symbol": o["symbol"], "side": "Sell" if p["side"] == "Buy" else "Buy",
                                                           "orderType": "Market", "qty": p["size"], "reduceOnly": True, "positionIdx": 0})
    await db.tn_orders.update_one({"id": o["id"]}, {"$set": {"close_note": note}, "$unset": {"close_req": ""}})


async def _be(c, o, last):
    sg = 1 if o["direction"] == "long" else -1
    if o.get("be_done") or not o.get("be_at") or (last - o["be_at"]) * sg < 0:
        return
    try:
        await bx.call(c, "POST", "/v5/position/trading-stop", body={"category": "linear", "symbol": o["symbol"], "positionIdx": 0, "tpslMode": "Full",
                                                                   "stopLoss": bx._px(o.get("fill") or o["entry"], (_spec.get(c["env"])[1].get(o["symbol"]) or {}).get("tick", "0.0001"))})
        await db.tn_orders.update_one({"id": o["id"]}, {"$set": {"be_done": True}, "$push": {"events": {"at": now_iso(), "status": "filled", "note": "стоп в безубыток"}}})
    except bx.BybitError as e:
        log.info("testnet be: %s", e.text())


async def _reconcile(c, pos):
    async for o in db.tn_orders.find({"status": {"$in": ["placed", "filled"]}, "env": c["env"]}, {"_id": 0}):
        if o.get("close_req"):
            await _close(c, o, pos, o["close_req"])
            continue
        if o["status"] == "placed":
            x = await _order(c, o)
            st = (x or {}).get("orderStatus")
            if st == "Filled":
                await _ev(o, "filled", f"исполнен по {x.get('avgPrice')}", fill=float(x.get("avgPrice") or o["entry"]), filled_at=now_iso())
            elif st in ("Cancelled", "Rejected", "Deactivated"):
                await _ev(o, "cancelled" if st != "Rejected" else "rejected", f"Bybit: {st} {x.get('rejectReason') or ''}".strip())
            continue
        p = pos.get(o["symbol"])
        if p:
            await _be(c, o, float(p.get("markPrice") or 0))
            continue
        cp = await _closed_pnl(c, o)
        if cp:
            r = round(cp["pnl"] / o["risk_usd"], 2) if o.get("risk_usd") else None
            await _ev(o, "closed", o.get("close_note") or f"закрыта на Bybit по {cp['exit']}", closed_at=now_iso(), pnl=cp["pnl"], exit=cp["exit"], r=r)


async def tick():
    c = await config()
    if not c["key"] or not c["secret"] or c["mode"] == "off" and not await db.tn_orders.count_documents({"status": {"$in": ["placed", "filled"]}}):
        return
    async with _lock:
        try:
            w = await bx._wallet(c)
            await _state(at=now_iso(), error="", env=c["env"], **w)
            sp = await specs(c)
            res = await bx.call(c, "GET", "/v5/position/list", {"category": "linear", "settleCoin": "USDT"})
            pos = {p["symbol"]: p for p in res.get("list", []) if float(p.get("size") or 0) > 0}
            await _reconcile(c, pos)
            busy = {o["symbol"] async for o in db.tn_orders.find({"status": {"$in": ["placed", "filled"]}}, {"symbol": 1}) if o.get("symbol")} | set(pos)
            async for o in db.tn_orders.find({"status": "queued"}, {"_id": 0}).sort("created_at", 1):
                if o.get("close_req"):
                    await _ev(o, "cancelled", o["close_req"])
                    continue
                if (datetime.now(timezone.utc) - datetime.fromisoformat(o["created_at"])).total_seconds() > 3600:
                    await _ev(o, "cancelled", "сигнал устарел (не отправлен за час)")
                    continue
                await _place(c, o, sp, w["equity"], busy)
        except bx.BybitError as e:
            await _state(error=e.text(), at_try=now_iso())


async def loop():
    import tenant
    while True:
        try:
            await tenant.each(tick)
        except Exception:  # noqa: BLE001
            log.exception("testnet tick failed")
        await asyncio.sleep(20)


async def check():
    c = await config()
    try:
        sp = await specs(c)
        out = {"ok": False, "instruments": len(sp)}
        if c["key"] and c["secret"]:
            out.update(await bx._wallet(c), ok=True)
        else:
            out["error"] = "рыночные данные доступны; для торговли укажите API-ключ и секрет тестнета"
        return out
    except bx.BybitError as e:
        return {"ok": False, "error": e.text()}


async def summary():
    st = await db.ea_state.find_one({"_id": "testnet"}, {"_id": 0}) or {}
    out = {}
    async for o in db.tn_orders.find({"status": "closed"}, {"source": 1, "strategy": 1, "pnl": 1, "r": 1}):
        for k in (o["source"], f"{o['source']}:{o['strategy']}"):
            g = out.setdefault(k, {"n": 0, "wins": 0, "pnl": 0.0, "r": 0.0})
            g["n"] += 1
            g["wins"] += (o.get("pnl") or 0) > 0
            g["pnl"] = round(g["pnl"] + (o.get("pnl") or 0), 2)
            g["r"] = round(g["r"] + (o.get("r") or 0), 2)
    return {"state": st, "by": out}
