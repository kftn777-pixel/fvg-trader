"""Bybit V5 executor for TradFi USDT perpetuals, via the user's HTTP/SOCKS5 proxy (Bybit blocks the server's country).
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
from tenant import PerUser, UserLock

log = logging.getLogger(__name__)
URLS = {"demo": "https://api-demo.bybit.com", "real": "https://api.bybit.com"}
DEFAULT = {"env": "demo", "proxy": "", "margin": "cross", "leverage": 5, "real_ok": False}
ENVS = ("demo", "real")
REAL_WORD = "РЕАЛЬНЫЙ"
MARGIN = {"cross": "REGULAR_MARGIN", "isolated": "ISOLATED_MARGIN"}
INDEX_ETF = {"US500": "SPYUSDT", "NAS100": "QQQUSDT", "US30": "DIAUSDT", "US2000": "IWMUSDT"}
COMMODITY = {"XAUUSD": "XAUUSDT", "XAGUSD": "XAGUSDT", "USOIL": "CLUSDT", "UKOIL": "BZUSDT", "NGAS": "NGUSDT", "COPPER": "HGUSDT",
             "XPTUSD": "XPTUSDT", "XPDUSD": "XPDUSDT"}
TYPES = ("stock", "ETF", "commodity", "forex")
LIVE = ["sent", "placed", "filled"]
RET = {10003: "API-ключ неверный или не для этого режима (демо-ключ создаётся в Demo Trading)", 10004: "неверная подпись — проверьте секрет",
       10005: "у ключа нет права на торговлю", 10006: "слишком частые запросы", 10002: "часы сервера расходятся с Bybit",
       33004: "срок действия ключа истёк", 110007: "недостаточно средств (маржи)", 110094: "объём меньше минимального",
       110017: "позиции уже нет", 110025: "режим позиции не совпадает", 110043: "плечо уже установлено", 110013: "плечо вне допустимого диапазона",
       170213: "ордер не найден", 110001: "ордер не найден", 10001: "неверные параметры запроса"}
_spec = {"at": 0, "map": {}}
_lev = PerUser({})
_lock = UserLock()


class BybitError(Exception):
    """code > 0: Bybit refused this request; code < 0: no answer (network, proxy, geo-block) — outcome unknown."""
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg

    def text(self):
        return f"{RET.get(self.code, self.msg)} (Bybit {self.code})" if self.code > 0 else self.msg


async def config():
    """Separate key pairs per account type; key/secret of the active env are exposed as cfg['key'] / cfg['secret']."""
    raw = (await get_settings()).get("bybit") or {}
    c = {**DEFAULT, **{k: v for k, v in raw.items() if k not in ("key", "secret", "keys")}}
    keys = {e: {"key": "", "secret": "", **((raw.get("keys") or {}).get(e) or {})} for e in ENVS}
    if raw.get("key") and not keys["demo"]["key"]:
        keys["demo"] = {"key": raw["key"], "secret": raw.get("secret", "")}
    return {**c, "keys": keys, **keys[c["env"]]}


def _mask(k):
    return f"…{k[-4:]}" if k else ""


def public(cfg):
    return {**{x: cfg[x] for x in ("env", "margin", "leverage", "real_ok")}, "key": _mask(cfg["key"]), "has_secret": bool(cfg["secret"]),
            "keys": {e: {"key": _mask(v["key"]), "has_secret": bool(v["secret"])} for e, v in cfg["keys"].items()},
            "proxy": _mask_proxy(cfg["proxy"])}


def _mask_proxy(p):
    if "@" not in p:
        return p
    scheme, rest = p.split("://", 1) if "://" in p else ("http", p)
    cred, host = rest.rsplit("@", 1)
    return f"{scheme}://{cred.split(':')[0]}:***@{host}"


async def save(patch):
    cur = await config()
    ke = patch.pop("key_env", None) or cur["env"]
    keys = {e: dict(v) for e, v in cur["keys"].items()}
    for k in ("key", "secret"):
        if patch.get(k):
            keys[ke][k] = patch[k]
        patch.pop(k, None)
    patch = {k: v for k, v in patch.items() if v is not None and not (k == "proxy" and "***" in v)}
    c = {**cur, **patch, "keys": keys}
    if keys["real"] != cur["keys"]["real"]:
        c["real_ok"] = False
        async for o in db.ea_orders.find({"status": "confirm"}, {"_id": 0, "oid": 1}):
            await at._set(o["oid"], "cancelled", "ключ реального счёта изменён — ордер не отправлен")
    await save_settings({"bybit": {**{k: c[k] for k in DEFAULT}, "keys": keys}})
    if c["margin"] != cur["margin"] or c["env"] != cur["env"] or keys[c["env"]] != cur["keys"][c["env"]]:
        await db.ea_state.update_one({"_id": "bybit"}, {"$unset": {"margin_set": "", "margin_error": ""}})
    _lev.clear()
    return await config()


async def set_env(env, word=""):
    """Demo <-> real. Real needs the typed word; refused while the current account still has live orders."""
    cur = await config()
    if env == cur["env"]:
        return cur
    if env == "real" and word.strip().upper() != REAL_WORD:
        raise ValueError(f"для реального счёта введите слово {REAL_WORD}")
    n = await db.ea_orders.count_documents({"bybit": True, "status": {"$in": LIVE}, "foreign": {"$ne": True}})
    if n:
        raise ValueError(f"Переключение запрещено: на {'демо' if cur['env'] == 'demo' else 'реальном'} счёте Bybit активных ордеров и позиций — {n}. "
                         "Закройте их (крестик в таблице или «Стоп всё») и дождитесь подтверждения.")
    async for o in db.ea_orders.find({"status": "confirm"}, {"_id": 0, "oid": 1}):
        await at._set(o["oid"], "cancelled", "счёт Bybit переключён — ордер не отправлен")
    c = await save({"env": env, "real_ok": False})
    await db.ea_state.update_one({"_id": "bybit"}, {"$unset": {k: "" for k in ("at", "balance", "equity", "available", "account", "mode", "day",
                                                                               "day_start", "dd_halt", "margin_set", "margin_error")}}, upsert=True)
    return c


async def _ask(o):
    """First order on the real account waits for an explicit confirmation (app or Telegram)."""
    from trades import notify
    await at._set(o["oid"], "confirm", "первый ордер на РЕАЛЬНОМ счёте — ждёт подтверждения")
    kind = "лимит" if o["type"] == "limit" else "рынок"
    txt = (f"⚠️ <b>Первый ордер на РЕАЛЬНОМ счёте Bybit</b>\n{o['symbol']} {o['direction'].upper()} · {kind} · вход {o['entry']} · SL {o['sl']} · TP {o['tp']}\n"
           "Подтвердите кнопкой ниже или в приложении (Автоторговля). После подтверждения следующие ордера пойдут автоматически.")
    kb = {"inline_keyboard": [[{"text": "✅ Подтвердить", "callback_data": f"x:ok:{o['oid']}"}, {"text": "✖ Отклонить", "callback_data": f"x:no:{o['oid']}"}]]}
    await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"confirm_msg": await notify(txt, markup=kb)}})


async def confirm(oid, ok, via="приложение"):
    o = await db.ea_orders.find_one({"oid": oid, "status": "confirm"}, {"_id": 0})
    if not o:
        return None
    if ok:
        await save({"real_ok": True})
        await at._set(oid, "queued", f"подтверждено ({via}) — уходит на реальный счёт Bybit")
    else:
        await at._set(oid, "cancelled", f"отклонено ({via}) — на реальный счёт не отправлено")
    return o


async def on_callback(cb):
    from telegram_client import answer_callback, edit_markup
    _, act, oid = cb["data"].split(":", 2)
    o = await confirm(oid, act == "ok", "Telegram")
    try:
        await answer_callback(cb["id"], ("Подтверждено — ордер уходит на Bybit" if act == "ok" else "Отклонено") if o else "Ордер уже обработан")
        msg = cb.get("message") or {}
        if msg:
            await edit_markup(msg["chat"]["id"], msg["message_id"], {"inline_keyboard": []})
    except Exception as e:  # noqa: BLE001
        log.warning("confirm callback reply failed: %s", e)


def sign(key, secret, payload):
    ts = str(int(time.time() * 1000))
    return {"X-BAPI-API-KEY": key, "X-BAPI-TIMESTAMP": ts, "X-BAPI-RECV-WINDOW": "5000",
            "X-BAPI-SIGN": hmac.new(secret.encode(), (ts + key + "5000" + payload).encode(), hashlib.sha256).hexdigest()}


async def call(cfg, method, path, params=None, body=None, signed=True):
    q = httpx.QueryParams(params or {})
    text = json.dumps(body, separators=(",", ":")) if body is not None else ""
    h = {"Content-Type": "application/json", **(sign(cfg["key"], cfg["secret"], str(q) if method == "GET" else text) if signed else {})}
    via = " через прокси" if cfg["proxy"] else ""
    try:
        async with httpx.AsyncClient(base_url=URLS[cfg["env"]], timeout=15, proxy=cfg["proxy"] or None) as cl:
            r = await cl.request(method, path, params=q if method == "GET" else None, content=text or None, headers=h)
    except httpx.ProxyError as e:
        raise BybitError(-1, f"прокси не отвечает или не принял логин/пароль: {e.__class__.__name__}") from e
    except httpx.ConnectError as e:
        if cfg["proxy"]:
            hp = cfg["proxy"].rsplit("@", 1)[-1].split("://")[-1].rstrip("/")
            raise BybitError(-1, f"прокси {hp} не принимает подключения (ConnectError) — сервер прокси выключен, истёк срок аренды "
                                 "или доступ открыт только с разрешённых IP; проверьте у продавца прокси") from e
        raise BybitError(-1, f"нет связи с Bybit: {e.__class__.__name__}") from e
    except httpx.HTTPError as e:
        raise BybitError(-1, f"нет связи с Bybit{via}: {e.__class__.__name__}") from e
    except Exception as e:  # noqa: BLE001 - bad proxy URL, unsupported scheme, etc.
        raise BybitError(-1, f"не удалось подключиться к Bybit{via}: {e.__class__.__name__}: {e}") from e
    if r.status_code in (403, 451) and "country" in r.text.lower():
        raise BybitError(-2, "Прокси не указан: Bybit блокирует страну сервера приложения — вставьте адрес прокси (VPS в Германии или Нидерландах) и нажмите «Сохранить»" if not cfg["proxy"]
                         else "Bybit блокирует страну прокси — нужен VPS в другой стране")
    try:
        d = r.json()
    except ValueError as e:
        raise BybitError(-3, f"Bybit ответил кодом {r.status_code}") from e
    code = d.get("retCode") if isinstance(d, dict) else None
    if code != 0:
        raise BybitError(code if isinstance(code, int) and code > 0 else -3, (d.get("retMsg") if isinstance(d, dict) else "") or "ошибка Bybit")
    return d.get("result") or {}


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


def _num(x):
    return format(Decimal(str(x)).normalize(), "f")


def _decimals(tick):
    return max(0, -Decimal(str(tick)).normalize().as_tuple().exponent)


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
            "available": float(a.get("totalAvailableBalance") or 0), "im": float(a.get("totalInitialMargin") or 0),
            "mm": float(a.get("totalMaintenanceMargin") or 0)}


async def _state(**kw):
    await db.ea_state.update_one({"_id": "bybit"}, {"$set": kw}, upsert=True)


async def _reject(o, text):
    await at._set(o["oid"], "rejected", text, raw_error=text, bybit=True)
    await _state(last_error={"at": now_iso(), "text": text, "symbol": o.get("bybit_symbol") or o["symbol"]})


async def _leverage(cfg, sym, sp):
    lev = _num(min(Decimal(str(cfg["leverage"])), Decimal(str(sp["max_lev"]))))
    if _lev.get(sym) == lev:
        return
    try:
        await call(cfg, "POST", "/v5/position/set-leverage", body={"category": "linear", "symbol": sym, "buyLeverage": lev, "sellLeverage": lev})
    except BybitError as e:
        if e.code != 110043:
            raise
    _lev[sym] = lev


async def _margin(cfg, st):
    """Account margin mode is applied once per key/mode, on the first tick that reaches Bybit."""
    if st.get("margin_set") == cfg["margin"]:
        return
    err = ""
    try:
        await call(cfg, "POST", "/v5/account/set-margin-mode", body={"setMarginMode": MARGIN[cfg["margin"]]})
    except BybitError as e:
        if e.code < 0:
            raise
        err = f"режим маржи не применён на Bybit: {e.text()}"
    await _state(margin_set=cfg["margin"], margin_error=err)


async def _day(c, w):
    """Daily stop shared with the EA: equity below the MSK start-of-day balance by daily_loss_pct blocks new entries."""
    st = await db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}) or {}
    today = datetime.now(at.MSK).strftime("%Y-%m-%d")
    if st.get("day") != today or "day_start" not in st:
        st.update(day=today, day_start=w["balance"])
    start = st["day_start"]
    st["dd_halt"] = bool(start) and w["equity"] < start * (1 - c["daily_loss_pct"] / 100)
    await _state(day=today, day_start=start, dd_halt=st["dd_halt"])
    return st


async def place(cfg, o, equity, active_syms):
    """Returns the Bybit symbol the order now occupies, or None when it was rejected."""
    sp_all = await specs(cfg)
    sym = bybit_symbol(o["app_symbol"], sp_all)
    if not sym:
        return await _reject(o, f"на Bybit нет фьючерса для {at._base(o['app_symbol'])} — пропущено")
    if sym in active_syms:
        return await _reject(o, f"по {sym} уже есть позиция или ордер (на Bybit одна позиция на инструмент)")
    sp = sp_all[sym]
    last = await _last(cfg, sym)
    k = 1.0
    if sp["type"] == "ETF":
        app_px = await _app_price(o["app_symbol"])
        if not app_px:
            return await _reject(o, "нет цены инструмента в приложении для пересчёта уровней в ETF")
        k = last / app_px
    long_ = o["direction"] == "long"
    entry = last if o["type"] == "market" else o["entry"] * k
    sl, tp = o["sl"] * k, o["tp"] * k
    risk = abs(entry - sl)
    if risk <= 0:
        return await _reject(o, "стоп совпадает с входом")
    qty = _q(equity * (await at.config())["risk_pct"] / 100 / risk, sp["step"])
    if Decimal(qty) < Decimal(sp["min"]):
        return await _reject(o, f"объём {qty} меньше минимального {sp['min']} — увеличьте риск или депозит")
    import live_guard
    if await live_guard.check_order("bybit", o, float(qty) * entry / float(cfg.get("leverage") or 1)) != "send":
        return None
    await _leverage(cfg, sym, sp)
    body = {"category": "linear", "symbol": sym, "side": "Buy" if long_ else "Sell", "orderType": "Market" if o["type"] == "market" else "Limit",
            "qty": qty, "positionIdx": 0, "orderLinkId": o["oid"], "tpslMode": "Full", "takeProfit": _px(tp, sp["tick"]),
            "stopLoss": _px(sl, sp["tick"]), "tpOrderType": "Market", "slOrderType": "Market"}
    if o["type"] != "market":
        body.update(price=_px(entry, sp["tick"]), timeInForce="GTC")
    lv = {"bybit_symbol": sym, "ratio": round(k, 6), "lots": float(qty), "b_entry": float(body.get("price") or entry), "b_sl": float(body["stopLoss"]),
          "b_tp": float(body["takeProfit"]), "b_be": (o.get("be_at") or 0) * k, "b_digits": _decimals(sp["tick"]),
          "b_step": sp["step"], "b_min": sp["min"], "b_tick": sp["tick"]}
    await at._set(o["oid"], "sent", f"отправлено в Bybit: {sym}", sent_at=datetime.now(timezone.utc).timestamp(), bybit=True, **lv)
    try:
        res = await call(cfg, "POST", "/v5/order/create", body=body)
    except BybitError as e:
        if e.code < 0:
            raise
        return await _reject(o, e.text())
    st = "filled" if o["type"] == "market" else "placed"
    await at._set(o["oid"], st, f"{'позиция открыта' if st == 'filled' else 'лимитка поставлена'} на Bybit: {sym} {qty}", ticket=res.get("orderId", ""))
    return sym


async def _open(cfg):
    orders, cur = [], ""
    while True:
        res = await call(cfg, "GET", "/v5/order/realtime", {"category": "linear", "settleCoin": "USDT", "limit": 50, **({"cursor": cur} if cur else {})})
        orders += res.get("list", [])
        cur = res.get("nextPageCursor") or ""
        if not cur:
            break
    pos = (await call(cfg, "GET", "/v5/position/list", {"category": "linear", "settleCoin": "USDT", "limit": 200})).get("list", [])
    return {x.get("orderLinkId") for x in orders}, {p["symbol"]: p for p in pos if float(p.get("size") or 0) > 0}


def _mine(o, x):
    size, lots = float(x.get("closedSize") or 0), float(o.get("lots") or 0)
    return not size or not lots or abs(size - lots) <= 1e-9 * max(size, lots)


async def _pnl(cfg, o):
    t0 = int(datetime.fromisoformat(o["created_at"]).timestamp() * 1000)
    res = await call(cfg, "GET", "/v5/position/closed-pnl", {"category": "linear", "symbol": o["bybit_symbol"], "startTime": t0, "limit": 50})
    rows = [x for x in res.get("list", []) if x.get("orderId") not in (o.get("close_deals") or []) and _mine(o, x)]
    if not rows:
        return False
    for x in rows:
        await at._closed(o["oid"], "", float(x["avgExitPrice"]), float(x["closedPnl"]), float(x["avgEntryPrice"]), "", x["orderId"], sl=o.get("b_sl"))
    return True


async def _verify_sent(cfg, o, open_ids, pos):
    """Order whose create call was interrupted (restart, timeout): look it up on Bybit by orderLinkId."""
    if not o.get("bybit_symbol"):
        return await at._set(o["oid"], "rejected", "ордер не дошёл до Bybit")
    if o["oid"] in open_ids:
        return await at._set(o["oid"], "placed", f"лимитка поставлена на Bybit: {o['bybit_symbol']}")
    h = (await call(cfg, "GET", "/v5/order/history", {"category": "linear", "orderLinkId": o["oid"], "limit": 1})).get("list") or []
    x = h[0] if h else {}
    s = x.get("orderStatus", "")
    if s in ("New", "Untriggered"):
        return await at._set(o["oid"], "placed", f"лимитка поставлена на Bybit: {o['bybit_symbol']}", ticket=x.get("orderId", ""))
    if s in ("Filled", "PartiallyFilled", "PartiallyFilledCanceled"):
        p = pos.get(o["bybit_symbol"])
        return await at._set(o["oid"], "filled", f"позиция открыта на Bybit: {o['bybit_symbol']}", ticket=x.get("orderId", ""),
                             **({"fill_price": float(p["avgPrice"])} if p else {}))
    p = pos.get(o["bybit_symbol"])
    if not x and o["type"] == "market" and p:
        return await at._set(o["oid"], "filled", f"позиция открыта на Bybit: {o['bybit_symbol']}", fill_price=float(p["avgPrice"]))
    why = x.get("rejectReason") or s
    await _reject(o, f"Bybit не подтвердил ордер{f' ({why})' if why and why != 'EC_NoError' else ''}")


async def reconcile(cfg):
    open_ids, pos = await _open(cfg)
    async for o in db.ea_orders.find({"bybit": True, "status": "sent"}, {"_id": 0}):
        await _verify_sent(cfg, o, open_ids, pos)
    async for o in db.ea_orders.find({"bybit": True, "status": {"$in": ["placed", "filled"]}}, {"_id": 0}):
        p = pos.get(o.get("bybit_symbol"))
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
            await db.ea_orders.update_one({"oid": o["oid"]}, {"$set": {"float_pnl": float(p.get("unrealisedPnl") or 0), "float_at": now_iso()}})
            if o.get("tp_move"):
                await _tp_move(cfg, o)
            if o.get("grid"):
                await _grid(cfg, o, p)
            if not o.get("b_be") or o.get("be_done") or not (o.get("hold") or await at.be_on(o.get("kind"))):
                continue
            last = float(p.get("markPrice") or 0)
            if last and ((o["direction"] == "long" and last >= o["b_be"]) or (o["direction"] == "short" and last <= o["b_be"])):
                await call(cfg, "POST", "/v5/position/trading-stop", body={"category": "linear", "symbol": o["bybit_symbol"], "tpslMode": "Full",
                                                                            "stopLoss": p["avgPrice"], "positionIdx": 0})
                await at._set(o["oid"], "filled", "стоп перенесён в безубыток на Bybit", be_done=True)
    day = datetime.fromtimestamp(time.time() - 86400, timezone.utc).isoformat()
    async for o in db.ea_orders.find({"bybit": True, "status": "closed", "profit": None, "closed_at": {"$gte": day}, "bybit_symbol": {"$exists": True}}, {"_id": 0}):
        await _pnl(cfg, o)
    return pos


async def _close(cfg, o, pos):
    sym = o.get("bybit_symbol")
    if not sym:
        return
    if o["status"] in ("sent", "placed"):
        try:
            await call(cfg, "POST", "/v5/order/cancel", body={"category": "linear", "symbol": sym, "orderLinkId": o["oid"]})
        except BybitError as e:
            if e.code not in (110001, 170213):
                raise
    p = pos.get(sym)
    if o["status"] == "filled" and p:
        try:
            await call(cfg, "POST", "/v5/order/create", body={"category": "linear", "symbol": sym, "side": "Sell" if p["side"] == "Buy" else "Buy",
                                                             "orderType": "Market", "qty": p["size"], "reduceOnly": True, "positionIdx": 0})
        except BybitError as e:
            if e.code != 110017:
                raise


async def commands(cfg, pos):
    async for cmd in db.ea_commands.find({"status": "new"}, {"_id": 0}):
        if cmd["oid"] != "*" and not await db.ea_orders.find_one({"oid": cmd["oid"], "bybit": True}, {"_id": 1}):
            continue
        q = {"bybit": True, "status": {"$in": LIVE}, **({} if cmd["oid"] == "*" else {"oid": cmd["oid"]})}
        try:
            async for o in db.ea_orders.find(q, {"_id": 0}):
                await _close(cfg, o, pos)
        except BybitError as e:
            if e.code < 0:
                raise
            await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "error", "note": e.text()}})
            await _state(last_error={"at": now_iso(), "text": f"команда «закрыть» не выполнена: {e.text()}", "symbol": ""})
            continue
        await db.ea_commands.update_one({"id": cmd["id"]}, {"$set": {"status": "sent"}})
        await at._cmd_done(cmd["id"], cmd["action"], who="Bybit")


async def _tp_move(cfg, o):
    """«По графику» for an open position: the take moves to the last level of the chart grid."""
    px = _px(o["tp_move"] * (o.get("ratio") or 1.0), o["b_tick"])
    try:
        await call(cfg, "POST", "/v5/position/trading-stop", body={"category": "linear", "symbol": o["bybit_symbol"], "tpslMode": "Full", "takeProfit": px, "positionIdx": 0})
        txt, st = f"тейк по графику перенесён на {px} на Bybit", "filled"
    except Exception as ex:  # noqa: BLE001
        txt, st = f"тейк по графику не перенесён на Bybit: {ex}", "error"
    upd = {"$unset": {"tp_move": ""}, "$push": {"events": {"at": now_iso(), "status": st, "note": txt}}}
    if st == "filled":
        upd["$set"] = {"b_tp": float(px)}
    await db.ea_orders.update_one({"oid": o["oid"]}, upd)


async def _grid(cfg, o, p):
    """Take-profit grid on Bybit: reduce-only limits for every part before the take (the rest closes at the TP = far target);
    after the first part: stop to breakeven and / or a trailing stop (activates at once, distance = trail × ratio)."""
    k = o.get("ratio") or 1.0
    if not o.get("grid_set") and o.get("b_step"):
        lots, side = o["lots"], "Sell" if o["direction"] == "long" else "Buy"
        cm = o.get("grid_cum") or [0.70, 0.775, 0.85, 0.925]
        placed, prev = [], 0.0
        for lv, c in zip(o["grid_levels"], cm):
            q = _q(lots * (c - prev), o["b_step"])
            prev = c
            if Decimal(q) < Decimal(str(o.get("b_min") or 0)) or Decimal(q) <= 0:
                continue
            body = {"category": "linear", "symbol": o["bybit_symbol"], "side": side, "orderType": "Limit", "qty": q, "reduceOnly": True,
                    "price": _px(lv * k, o["b_tick"]), "timeInForce": "GTC", "positionIdx": 0, "orderLinkId": f"{o['oid']}g{len(placed)}"}
            try:
                await call(cfg, "POST", "/v5/order/create", body=body)
                placed.append(f"{body['price']}×{q}")
            except Exception as ex:  # noqa: BLE001
                log.warning("bybit grid %s: %s", o["oid"], ex)
        await at._set(o["oid"], "filled", f"сетка закрытия выставлена: {', '.join(placed) or 'объём слишком мал для частей'}", grid_set=True)
    if o.get("be_done") or float(p.get("size") or 0) >= o["lots"] - 1e-12:
        return
    body = {"category": "linear", "symbol": o["bybit_symbol"], "tpslMode": "Full", "positionIdx": 0}
    if o.get("grid_be", True):
        body["stopLoss"] = p["avgPrice"]
    if o.get("trail"):
        body["trailingStop"] = _px(o["trail"] * k, o["b_tick"])
    what = " и ".join(x for x, on in (("стоп в безубыток", "stopLoss" in body), ("трейлинг-стоп", "trailingStop" in body)) if on)
    if what:
        await call(cfg, "POST", "/v5/position/trading-stop", body=body)
    await at._set(o["oid"], "filled", f"сетка: первая часть закрыта{' — ' + what + ' на Bybit' if what else ''}", be_done=True)


async def _guard(cfg, pos):
    """Initial margin of every Bybit order (pm) for the Margin Call guard, then its sweep (warning / closing the worst)."""
    import live_guard
    lev, pm = float(cfg.get("leverage") or 1), {}
    async for o in db.ea_orders.find({"bybit": True, "status": {"$in": ["placed", "filled"]}}, {"_id": 0, "oid": 1, "status": 1, "bybit_symbol": 1, "lots": 1, "b_entry": 1}):
        p = pos.get(o.get("bybit_symbol")) or {}
        if o["status"] == "filled" and p.get("positionIM"):
            pm[o["oid"]] = float(p["positionIM"])
        elif o.get("lots") and o.get("b_entry"):
            pm[o["oid"]] = o["lots"] * o["b_entry"] / lev
    await _state(pm=pm)
    try:
        await live_guard.sweep("bybit")
    except Exception as e:  # noqa: BLE001
        log.warning("bybit margin guard: %s", e)


async def _queue(cfg, c, equity, dd):
    active = {o.get("bybit_symbol") async for o in db.ea_orders.find({"bybit": True, "status": {"$in": LIVE}}, {"bybit_symbol": 1})}
    await at.drop_orphans()
    async for o in db.ea_orders.find({"status": "queued"}, {"_id": 0}).sort("created_at", 1):
        if (not c["enabled"] and o["source"] != "test") or await at.waiting(o):
            continue
        if dd:
            await _reject(o, f"достигнут дневной стоп {c['daily_loss_pct']}% — новые входы заблокированы до завтра (МСК)")
            continue
        if cfg["env"] == "real" and not cfg["real_ok"]:
            if not await db.ea_orders.find_one({"status": "confirm"}, {"_id": 1}):
                await _ask(o)
            break
        try:
            sym = await place(cfg, o, equity, active)
        except BybitError as e:
            if e.code < 0:
                raise
            sym = await _reject(o, e.text())
        except Exception as e:  # noqa: BLE001 - one bad order must not stall the queue
            log.exception("bybit place %s failed", o["oid"])
            cur = await db.ea_orders.find_one({"oid": o["oid"]}, {"_id": 0, "status": 1, "bybit_symbol": 1}) or {}
            if cur.get("status") == "queued":
                await _reject(o, f"внутренняя ошибка при постановке: {e.__class__.__name__}")
            sym = cur.get("bybit_symbol") if cur.get("status") == "sent" else None
        if sym:
            active.add(sym)


async def tick():
    c = await at.config()
    if c.get("executor") != "bybit":
        return
    cfg = await config()
    if not cfg["key"] or not cfg["secret"]:
        return await _state(error="укажите API-ключ и секрет Bybit", at_try=now_iso())
    import twin
    if cfg["env"] == "real" and twin.is_preview():
        return await _state(error="реальный счёт Bybit торгует только сайт — превью-близнец ордера на него не отправляет", at_try=now_iso())
    async with _lock:
        try:
            w = await _wallet(cfg)
            await _state(at=now_iso(), error="", account=f"Bybit {cfg['env']}", mode="demo" if cfg["env"] == "demo" else "real", currency="USDT", **w)
            st = await _day(c, w)
            await _margin(cfg, st)
            pos = await reconcile(cfg)
            await commands(cfg, pos)
            await _guard(cfg, pos)
            await at.cancel_stale_tests("связи с Bybit")
            if not c["halted"]:
                await _queue(cfg, c, w["equity"], st["dd_halt"])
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
            await _margin(cfg, await db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}) or {})
            out["margin_error"] = ((await db.ea_state.find_one({"_id": "bybit"}, {"_id": 0, "margin_error": 1})) or {}).get("margin_error", "")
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
    import tenant
    while True:
        try:
            await tenant.each(tick)
        except Exception:  # noqa: BLE001
            log.exception("bybit tick failed")
        await asyncio.sleep(15)
