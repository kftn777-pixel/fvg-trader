"""Bybit V5 executor for TradFi USDT perpetuals, via the user's HTTP proxy (Bybit blocks the server's country).
Works the shared ea_orders / ea_commands queue instead of the MT5 EA when autotrade.executor == 'bybit'."""
import asyncio
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
import httpx
import autotrade as at
from core import db, now_iso, get_settings, save_settings

log = logging.getLogger(__name__)
URLS = {"demo": "https://api-demo.bybit.com", "real": "https://api.bybit.com"}
DEFAULT = {"env": "demo", "key": "", "secret": "", "proxy": "", "margin": "cross", "leverage": 5}
INDEX_ETF = {"US500": "SPYUSDT", "NAS100": "QQQUSDT", "US30": "DIAUSDT", "US2000": "IWMUSDT"}
COMMODITY = {"XAUUSD": "XAUUSDT", "XAGUSD": "XAGUSDT", "USOIL": "CLUSDT", "UKOIL": "BZUSDT", "NGAS": "NGUSDT", "COPPER": "HGUSDT",
             "XPTUSD": "XPTUSDT", "XPDUSD": "XPDUSDT"}
TYPES = ("stock", "ETF", "commodity", "forex")
RET = {10003: "API-ключ неверный или не для этого режима (демо-ключ создаётся в Demo Trading)", 10004: "неверная подпись — проверьте секрет",
       10005: "у ключа нет права на торговлю", 10006: "слишком частые запросы", 10002: "часы сервера расходятся с Bybit",
       33004: "срок действия ключа истёк", 110007: "недостаточно средств (маржи)", 110094: "объём меньше минимального",
       110017: "позиции уже нет", 110025: "режим позиции не совпадает", 110043: "плечо уже установлено", 110013: "плечо вне допустимого диапазона",
       170213: "ордер не найден", 110001: "ордер не найден", 10001: "неверные параметры запроса"}
_spec = {"at": 0, "map": {}}
_lev = {}
_lock = asyncio.Lock()


class BybitError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg

    def text(self):
        return f"{RET.get(self.code, self.msg)} (Bybit {self.code})" if self.code and self.code > 0 else self.msg


async def config():
    s = await get_settings()
    return {**DEFAULT, **(s.get("bybit") or {})}


def public(cfg):
    k = cfg["key"]
    return {**{x: cfg[x] for x in ("env", "margin", "leverage")}, "key": f"…{k[-4:]}" if k else "", "has_secret": bool(cfg["secret"]),
            "proxy": _mask_proxy(cfg["proxy"])}


def _mask_proxy(p):
    if "@" not in p:
        return p
    scheme, rest = p.split("://", 1) if "://" in p else ("http", p)
    cred, host = rest.rsplit("@", 1)
    return f"{scheme}://{cred.split(':')[0]}:***@{host}"


async def save(patch):
    cur = await config()
    patch = {k: v for k, v in patch.items() if v is not None and not (k in ("secret", "key") and v == "") and not (k == "proxy" and "***" in v)}
    c = {**cur, **patch}
    await save_settings({"bybit": c})
    warn = None
    if "margin" in patch and patch["margin"] != cur["margin"] and c["key"]:
        try:
            await call(c, "POST", "/v5/account/set-margin-mode", body={"setMarginMode": "REGULAR_MARGIN" if c["margin"] == "cross" else "ISOLATED_MARGIN"})
        except BybitError as e:
            warn = f"режим маржи не изменён на Bybit: {e.text()}"
    _lev.clear()
    return c, warn


async def call(cfg, method, path, params=None, body=None, signed=True):
    q = httpx.QueryParams(params or {})
    text = json.dumps(body, separators=(",", ":")) if body is not None else ""
    h = {"Content-Type": "application/json"}
    if signed:
        ts = str(int(time.time() * 1000))
        pre = ts + cfg["key"] + "5000" + (str(q) if method == "GET" else text)
        h.update({"X-BAPI-API-KEY": cfg["key"], "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": "5000",
                  "X-BAPI-SIGN": hmac.new(cfg["secret"].encode(), pre.encode(), hashlib.sha256).hexdigest()})
    try:
        async with httpx.AsyncClient(base_url=URLS[cfg["env"]], timeout=15, proxy=cfg["proxy"] or None) as cl:
            r = await cl.request(method, path, params=q if method == "GET" else None, content=text or None, headers=h)
    except httpx.ProxyError as e:
        raise BybitError(-1, f"прокси не отвечает или не принял логин/пароль: {e.__class__.__name__}") from e
    except httpx.HTTPError as e:
        raise BybitError(-1, f"нет связи с Bybit{' через прокси' if cfg['proxy'] else ''}: {e.__class__.__name__}") from e
    if r.status_code in (403, 451) and "country" in r.text.lower():
        raise BybitError(-2, "Bybit блокирует страну, откуда идёт запрос — укажите прокси в разрешённой стране" if not cfg["proxy"]
                         else "Bybit блокирует страну прокси — нужен VPS в другой стране")
    try:
        d = r.json()
    except ValueError as e:
        raise BybitError(-3, f"Bybit ответил кодом {r.status_code}") from e
    if d.get("retCode") != 0:
        raise BybitError(d.get("retCode"), d.get("retMsg") or "ошибка Bybit")
    return d["result"]


async def specs(cfg, force=False):
    if not force and _spec["map"] and time.time() - _spec["at"] < 6 * 3600:
        return _spec["map"]
    out = {}
    for t in TYPES:
        cur = ""
        while True:
            res = await call(cfg, "GET", "/v5/market/instruments-info", {"category": "linear", "symbolType": t, "limit": 1000, **({"cursor": cur} if cur else {})}, signed=False)
            for x in res.get("list", []):
                out[x["symbol"]] = {"type": t, "tick": x["priceFilter"]["tickSize"], "step": x["lotSizeFilter"]["qtyStep"],
                                    "min": x["lotSizeFilter"]["minOrderQty"], "max_lev": x["leverageFilter"]["maxLeverage"], "status": x.get("status")}
            cur = res.get("nextPageCursor") or ""
            if not cur:
                break
    _spec.update(at=time.time(), map=out)
    return out


def bybit_symbol(app_sym, sp):
    base = at._base(app_sym)
    for cand in (INDEX_ETF.get(base), COMMODITY.get(base), base + "USDT"):
        if cand and cand in sp:
            return cand
    return None


def _q(x, step, rounding=ROUND_DOWN):
    s = Decimal(str(step))
    return format((Decimal(str(x)) / s).to_integral_value(rounding=rounding) * s, "f")


def _px(x, tick):
    return _q(x, tick, rounding="ROUND_HALF_UP")


async def _app_price(app_sym):
    from candles import get_candles
    try:
        h4, _ = await get_candles(app_sym, "H4", 3)
        return h4[-1]["c"]
    except Exception:  # noqa: BLE001
        import breakout as bo
        try:
            h4, _, _ = await bo._candles(app_sym, 3)
            return h4[-1]["c"]
        except Exception:  # noqa: BLE001
            return None


async def _last(cfg, sym):
    res = await call(cfg, "GET", "/v5/market/tickers", {"category": "linear", "symbol": sym}, signed=False)
    return float(res["list"][0]["lastPrice"])


async def _wallet(cfg):
    res = await call(cfg, "GET", "/v5/account/wallet-balance", {"accountType": "UNIFIED"})
    a = (res.get("list") or [{}])[0]
    return {"balance": float(a.get("totalWalletBalance") or 0), "equity": float(a.get("totalEquity") or 0),
            "available": float(a.get("totalAvailableBalance") or 0)}


async def _state(**kw):
    await db.ea_state.update_one({"_id": "bybit"}, {"$set": kw}, upsert=True)


async def _reject(o, text):
    await at._set(o["oid"], "rejected", text, raw_error=text)
    await _state(last_error={"at": now_iso(), "text": text, "symbol": o["symbol"]})


async def _leverage(cfg, sym, sp):
    lev = str(min(float(cfg["leverage"]), float(sp["max_lev"])))
    if _lev.get(sym) == lev:
        return
    try:
        await call(cfg, "POST", "/v5/position/set-leverage", body={"category": "linear", "symbol": sym, "buyLeverage": lev, "sellLeverage": lev})
    except BybitError as e:
        if e.code != 110043:
            raise
    _lev[sym] = lev


async def place(cfg, o, equity, active_syms):
    sp_all = await specs(cfg)
    sym = bybit_symbol(o["app_symbol"], sp_all)
    if not sym:
        return await _reject(o, f"на Bybit нет фьючерса для {at._base(o['app_symbol'])} — пропущено")
    if sym in active_syms:
        return await _reject(o, f"по {sym} уже есть позиция или ордер (на Bybit одна позиция на инструмент)")
    sp = sp_all[sym]
    last = await _last(cfg, sym)
    app_px = await _app_price(o["app_symbol"])
    if not app_px and sp["type"] == "ETF":
        return await _reject(o, "нет цены инструмента в приложении для пересчёта уровней в ETF")
    k = last / app_px if app_px else 1.0
    long_ = o["direction"] == "long"
    entry = last if o["type"] == "market" else o["entry"] * k
    sl, tp = o["sl"] * k, o["tp"] * k
    risk = abs(entry - sl)
    if risk <= 0:
        return await _reject(o, "стоп совпадает с входом")
    qty = _q(equity * (await at.config())["risk_pct"] / 100 / risk, sp["step"])
    if Decimal(qty) < Decimal(sp["min"]):
        return await _reject(o, f"объём {qty} меньше минимального {sp['min']} — увеличьте риск или депозит")
    await _leverage(cfg, sym, sp)
    body = {"category": "linear", "symbol": sym, "side": "Buy" if long_ else "Sell", "orderType": "Market" if o["type"] == "market" else "Limit",
            "qty": qty, "positionIdx": 0, "orderLinkId": o["oid"], "tpslMode": "Full", "takeProfit": _px(tp, sp["tick"]),
            "stopLoss": _px(sl, sp["tick"]), "tpOrderType": "Market", "slOrderType": "Market"}
    if o["type"] != "market":
        body.update(price=_px(entry, sp["tick"]), timeInForce="GTC")
    await at._set(o["oid"], "sent", f"отправлено в Bybit: {sym}", sent_at=datetime.now(timezone.utc).timestamp(), bybit=True)
    try:
        res = await call(cfg, "POST", "/v5/order/create", body=body)
    except BybitError as e:
        return await _reject(o, e.text())
    st = "filled" if o["type"] == "market" else "placed"
    extra = {"ticket": res.get("orderId", ""), "lots": float(qty), "bybit_symbol": sym, "ratio": round(k, 6), "b_entry": float(body.get("price") or entry),
             "b_sl": float(body["stopLoss"]), "b_tp": float(body["takeProfit"]), "b_be": (o.get("be_at") or 0) * k}
    await at._set(o["oid"], st, f"{'позиция открыта' if st == 'filled' else 'лимитка поставлена'} на Bybit: {sym} {qty}", **extra)


async def _open(cfg):
    orders = (await call(cfg, "GET", "/v5/order/realtime", {"category": "linear", "settleCoin": "USDT", "limit": 50})).get("list", [])
    pos = (await call(cfg, "GET", "/v5/position/list", {"category": "linear", "settleCoin": "USDT", "limit": 200})).get("list", [])
    return {x.get("orderLinkId") for x in orders}, {p["symbol"]: p for p in pos if float(p.get("size") or 0) > 0}


async def _pnl(cfg, o):
    t0 = int(datetime.fromisoformat(o["created_at"]).timestamp() * 1000)
    res = await call(cfg, "GET", "/v5/position/closed-pnl", {"category": "linear", "symbol": o["bybit_symbol"], "startTime": t0, "limit": 50})
    rows = [x for x in res.get("list", []) if x.get("orderId") not in (o.get("close_deals") or [])]
    if not rows:
        return False
    for x in rows:
        await at._closed(o["oid"], "", float(x["avgExitPrice"]), float(x["closedPnl"]), float(x["avgEntryPrice"]), "", x["orderId"], sl=o.get("b_sl"))
    return True


async def reconcile(cfg):
    open_ids, pos = await _open(cfg)
    async for o in db.ea_orders.find({"bybit": True, "status": {"$in": ["placed", "filled"]}}, {"_id": 0}):
        p = pos.get(o["bybit_symbol"])
        if o["status"] == "placed" and o["oid"] not in open_ids:
            if p:
                await at._set(o["oid"], "filled", "лимитка исполнена — в позиции", fill_price=float(p["avgPrice"]))
            elif not await _pnl(cfg, o):
                await at._set(o["oid"], "cancelled", "лимитки больше нет на Bybit (снята или истекла)")
        elif o["status"] == "filled" and not p:
            await at._set(o["oid"], "closed", "позиции больше нет на Bybit", closed_at=now_iso())
            await _pnl(cfg, o)
        elif o["status"] == "filled":
            if not o.get("fill_price"):
                await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"fill_price": float(p["avgPrice"])}})
            if not o.get("b_be") or o.get("be_done"):
                continue
            last = float(p.get("markPrice") or 0)
            if last and ((o["direction"] == "long" and last >= o["b_be"]) or (o["direction"] == "short" and last <= o["b_be"])):
                await call(cfg, "POST", "/v5/position/trading-stop", body={"category": "linear", "symbol": o["bybit_symbol"], "tpslMode": "Full",
                                                                            "stopLoss": p["avgPrice"], "positionIdx": 0})
                await at._set(o["oid"], "filled", "стоп перенесён в безубыток на Bybit", be_done=True)
    day = datetime.fromtimestamp(time.time() - 86400, timezone.utc).isoformat()
    async for o in db.ea_orders.find({"bybit": True, "status": "closed", "profit": None, "closed_at": {"$gte": day}}, {"_id": 0}):
        await _pnl(cfg, o)
    return pos


async def _close(cfg, o, pos):
    if o["status"] in ("sent", "placed"):
        try:
            await call(cfg, "POST", "/v5/order/cancel", body={"category": "linear", "symbol": o["bybit_symbol"], "orderLinkId": o["oid"]})
        except BybitError as e:
            if e.code not in (110001, 170213):
                raise
    p = pos.get(o.get("bybit_symbol"))
    if o["status"] == "filled" and p:
        await call(cfg, "POST", "/v5/order/create", body={"category": "linear", "symbol": p["symbol"], "side": "Sell" if p["side"] == "Buy" else "Buy",
                                                         "orderType": "Market", "qty": p["size"], "reduceOnly": True, "positionIdx": 0})


async def commands(cfg, pos):
    async for cmd in db.ea_commands.find({"status": "new"}, {"_id": 0}):
        q = {"bybit": True, "status": {"$in": ["sent", "placed", "filled"]}}
        q.update({} if cmd["oid"] == "*" else {"oid": cmd["oid"]})
        async for o in db.ea_orders.find(q, {"_id": 0}):
            await _close(cfg, o, pos)
        await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "sent"}})
        await at._cmd_done(cmd["id"], cmd["action"], who="Bybit")


async def tick():
    c = await at.config()
    if c.get("executor") != "bybit":
        return
    cfg = await config()
    if not cfg["key"] or not cfg["secret"]:
        return await _state(error="укажите API-ключ и секрет Bybit", at_try=now_iso())
    async with _lock:
        try:
            w = await _wallet(cfg)
            await _state(at=now_iso(), error="", account=f"Bybit {cfg['env']}", mode="demo" if cfg["env"] == "demo" else "real", currency="USDT", **w)
            pos = await reconcile(cfg)
            await commands(cfg, pos)
            await at.cancel_stale_tests("связи с Bybit")
            if not c["halted"]:
                active = {o["bybit_symbol"] async for o in db.ea_orders.find({"bybit": True, "status": {"$in": ["sent", "placed", "filled"]}}, {"bybit_symbol": 1})}
                async for o in db.ea_orders.find({"status": "queued"}, {"_id": 0}):
                    if c["enabled"] or o["source"] == "test":
                        await place(cfg, o, w["equity"], active)
                        active.add(bybit_symbol(o["app_symbol"], _spec["map"]))
        except BybitError as e:
            await _state(error=e.text(), at_try=now_iso())


async def check():
    """Connection test + mapping of the app instruments to Bybit perpetuals."""
    cfg = await config()
    out = {"ok": False}
    try:
        sp = await specs(cfg, force=True)
        out["instruments"] = len(sp)
        if cfg["key"]:
            out.update(await _wallet(cfg))
            await _state(at=now_iso(), error="", mode="demo" if cfg["env"] == "demo" else "real", currency="USDT", account=f"Bybit {cfg['env']}",
                         **{k: out[k] for k in ("balance", "equity", "available")})
            out["ok"] = True
        else:
            out["error"] = "рыночные данные доступны; для торговли укажите API-ключ и секрет"
    except BybitError as e:
        out["error"] = e.text()
        await _state(error=e.text(), at_try=now_iso())
        return out
    import breakout as bo
    syms = {at._base(s): s for s in (await get_settings())["pairs"] + (await bo.config())["symbols"]}
    out["mapping"] = [{"base": b, "bybit": bybit_symbol(s, sp), "type": (sp.get(bybit_symbol(s, sp) or "") or {}).get("type")} for b, s in syms.items()]
    return out


async def loop():
    while True:
        try:
            await tick()
        except Exception:  # noqa: BLE001
            log.exception("bybit tick failed")
        await asyncio.sleep(15)
