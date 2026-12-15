import json
import heavy  # noqa: F401  first: caps numeric thread pools to the real CPU limit before numpy/torch load
import asyncio
import logging
import os
import random
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator
from starlette.middleware.cors import CORSMiddleware

from core import ROOT, PAIRS, STRATEGIES, STRATEGY_NAMES, TV_IPS, db, get_settings, save_settings, norm_symbol, oanda_creds, new_id, now_iso, lift_mongod_fd_limit
from candles import market_context, CandlesUnavailable
from charts import render_h4, render_w1
import hmac
from fastapi import BackgroundTasks, Header
from trades import pair_trades, notify, fmt, update_levels, process_event, exposure, housekeeping_loop, deliver_charts, handle_tg_update
from report import send_daily_report, build_daily_report
from cbrates import align
from engine import scan as engine_scan, DEFAULT_ENGINE, manage as engine_manage
from candles import get_candles
import backtest as bt
from tvfeed import live_bar
from bankrates import align_bank, collect as collect_bank_rates, coverage as bank_coverage
from stats import compute, parse_strategy_csv, metrics, heat_matrix
import telegram_client as tg
import selfanalysis as sa
import selfimprove as si
import watchdog
import breakout as bo
import bo_analysis as boa
import bo_entry as boe
import bo_rules as bor
import prune
import presets
import money as money_mod
import positions
import sysstats
import close_review
import stopopt
import tpcap
import atsim
import datasync
import trade_review as trv
import mt5report
import mt5feed
import mt5map
import execcost
import vstrat
import vision
import instruments
import autotrade
import bybit_exec
import etf_compare
import bybit_diag
import at_alerts
import assistant
import advisor
import poscard
import tester_routes
import mt5review
import help_kb
import tenant
import auth
import billing
import admin
import showcase
import twin
from urllib.parse import parse_qs, urlparse
from charts import render_breakout, render_trade

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
log = logging.getLogger("server")
logging.getLogger("httpx").setLevel(logging.WARNING)

app = FastAPI(title="FVG Trader")
api = APIRouter(prefix="/api")

EventType = Literal["setup", "fill", "breakeven", "tp", "sl", "cancel", "gap_skip"]


class WebhookEvent(BaseModel):
    secret: Optional[str] = None
    symbol: str
    strategy: Literal["S1", "S2", "S3", "R-C", "R-A"]
    event: EventType
    bar_time: int
    setup_bar: Optional[int] = None
    direction: Optional[Literal["long", "short"]] = None
    order_type: Optional[Literal["market", "limit"]] = "limit"
    entry: Optional[float] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    rr: Optional[float] = None
    risk_pct: Optional[float] = None
    phase: Optional[str] = "undefined"
    phase_bias: Optional[str] = None
    spread: float = 0.0
    target_type: Literal["fractal", "fixed"] = "fixed"
    tight: bool = False
    price: Optional[float] = None
    reason: Optional[str] = None
    checklist: Dict[str, bool] = Field(default_factory=dict)


class Decision(BaseModel):
    user_decision: Optional[Literal["took", "skipped"]] = None
    user_result_r: Optional[float] = None
    user_note: Optional[str] = None


class SettingsPatch(BaseModel):
    pairs: Optional[List[str]] = None
    risk_limit_pct: Optional[float] = None
    default_risk_pct: Optional[float] = None
    paused: Optional[bool] = None
    ip_allowlist: Optional[bool] = None
    telegram_chat_id: Optional[str] = None
    telegram_enabled: Optional[bool] = None
    oanda_token: Optional[str] = None
    openai_key: Optional[str] = None
    oanda_account: Optional[str] = None
    oanda_env: Optional[Literal["practice", "live"]] = None
    limit_cancel_bars: Optional[int] = None
    candle_source: Optional[Literal["tradingview", "oanda", "demo", "mt5"]] = None
    signal_source: Optional[Literal["backend", "pine"]] = None
    engine: Optional[Dict] = None
    tv_exchange: Optional[str] = None


def _client_ip(req: Request):
    fwd = req.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (req.client.host if req.client else "")


async def _me_doc():
    c = tenant.me()
    return await db.users.find_one({"user_id": c["user_id"]}, {"_id": 0, "password_hash": 0}) if c else None


async def _public_settings(s):
    token, acct, env = oanda_creds(s)
    out = {k: v for k, v in s.items() if k not in ("oanda_token", "sync_key", "sync_remote", "openai_key")}
    out["oanda_configured"] = bool(token)
    out["oanda_token_masked"] = (token[:4] + "…" + token[-4:]) if token else ""
    okey = s.get("openai_key") or os.environ.get("OPENAI_API_KEY")
    out["openai_configured"] = bool(okey)
    out["openai_key_masked"] = (okey[:7] + "…" + okey[-4:]) if okey else ""
    out["telegram_bot_configured"] = bool(tenant.tg_token())
    u = await _me_doc() or {}
    out["telegram_own_bot"] = bool(u.get("tg_token"))
    out["telegram_bot_username"] = u.get("tg_bot_username") or ""
    out["is_admin"] = tenant.is_admin()
    out["webhook_secret"] = os.environ["WEBHOOK_SECRET"] if tenant.is_admin() else u.get("webhook_secret", "")
    out["tv_ips"] = TV_IPS
    return out


async def _ingest(ev: dict):
    ev["symbol"] = norm_symbol(ev["symbol"])
    if ev["event"] == "setup" and None in (ev.get("direction"), ev.get("entry"), ev.get("sl"), ev.get("tp")):
        raise HTTPException(422, "setup требует direction, entry, sl, tp")
    return await process_event({k: v for k, v in ev.items() if k != "secret"})


@api.get("/")
async def root():
    return {"app": "FVG Trader", "status": "ok"}


@api.post("/webhook/tradingview")
async def webhook(ev: WebhookEvent, request: Request):
    if ev.secret != os.environ["WEBHOOK_SECRET"]:
        u = await tenant.user_by_token("webhook", ev.secret or "")
        if not u or not tenant.is_active(u):
            raise HTTPException(401, "invalid secret")
        tenant.current.set(tenant.ctx(u))
    s = await get_settings()
    if s["signal_source"] == "backend":
        raise HTTPException(409, "сигналы генерирует бэкенд — вебхук Pine отключён в настройках")
    ip = _client_ip(request)
    if s["ip_allowlist"] and ip not in TV_IPS:
        await db.rejected.insert_one({"ip": ip, "at": now_iso(), "symbol": ev.symbol})
        raise HTTPException(403, f"ip {ip} not allowed")
    if norm_symbol(ev.symbol) not in s["pairs"]:
        raise HTTPException(422, "символ не в списке пар")
    return await _ingest(ev.model_dump())


@api.get("/overview")
async def overview():
    s = await get_settings()
    counts = {}
    async for r in db.trades.aggregate([{"$match": {"source": {"$ne": "backtest"}}}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]):
        counts[r["_id"]] = r["n"]
    token, _, _ = oanda_creds(s)
    return {
        "paused": s["paused"], "counts": counts, "exposure": await exposure(), "risk_limit_pct": s["risk_limit_pct"],
        "pairs": len(s["pairs"]), "oanda": bool(token), "candle_source": s["candle_source"], "telegram_chat": bool(s["telegram_chat_id"]),
        "events_total": await db.events.count_documents({}),
        "pending_charts": await db.trades.count_documents({"charts_status": "pending"}),
    }


@api.get("/trades")
async def list_trades(symbol: Optional[str] = None, strategy: Optional[str] = None, status: Optional[str] = None,
                      source: Optional[str] = None, limit: int = Query(300, le=5000), money: bool = False):
    q = {}
    if symbol:
        q["symbol"] = symbol
    if strategy:
        q["strategy"] = strategy
    if status:
        q["status"] = status
    if source:
        q["source"] = source
    rows = [] if strategy == "BO" else await db.trades.find(q, {"_id": 0}).sort("setup_time", -1).to_list(limit)
    if strategy in (None, "", "BO") and source in (None, "", "live"):
        rows = sorted(rows + await positions.bo_rows(symbol, status, limit), key=lambda t: t.get("setup_time") or "", reverse=True)[:limit]
    return await money_mod.enrich(rows) if money else rows


@api.get("/positions/open")
async def positions_open():
    return await positions.open_positions(live)


@api.get("/positions/pending")
async def positions_pending():
    return await positions.pending_positions(live)


@api.post("/positions/{kind}/{tid}/close")
async def positions_close(kind: Literal["main", "bo"], tid: str):
    try:
        return await positions.manual_close(kind, tid, live)
    except ValueError as e:
        raise HTTPException(409, str(e))


class CGridPatch(BaseModel):
    on: Optional[bool] = None
    levels: Optional[int] = Field(None, ge=4, le=5)
    be: Optional[bool] = None
    only_gain: Optional[bool] = None


@api.get("/cgrid")
async def cgrid_state():
    """«Торговать по графику»: settings, walk-forward replay per pair × strategy and the effect in the «как в автоторговле» backtest."""
    import chartgrid as cgm
    c = await autotrade.config()
    await cgm.ensure(c)
    d = await cgm.last()
    g = cgm.params(c)
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "ver": 1}) or {}
    return {"on": bool(c.get("cgrid")), "cfg": g, "job": cgm.job(), "fresh": d.get("sig") == cgm.sig(g), "at": d.get("at"), "mid": d.get("mid"),
            "totals": d.get("totals"), "rows": d.get("rows") or [], "sim": (await atsim.run())["cgrid"], "executor": c["executor"],
            "ea_ver": int(ea.get("ver") or 0), "tp_ver": autotrade.TP_VER, "grid_on": bool(c.get("grid")),
            "rules": {"min_n": cgm.MIN_N, "floor": cgm.FLOOR, "cap": cgm.CAP}}


@api.put("/cgrid/config")
async def cgrid_config(body: CGridPatch):
    import chartgrid as cgm
    c = await autotrade.config()
    patch = {k: v for k, v in body.model_dump().items() if v is not None and k != "on"}
    upd = {"cgrid_cfg": {**cgm.params(c), **patch}}
    if body.on is not None:
        upd["cgrid"] = body.on
    c = await autotrade.save(upd)
    await cgm.ensure(c)
    return {"on": bool(c.get("cgrid")), "cfg": cgm.params(c)}


@api.post("/cgrid/run")
async def cgrid_run():
    import chartgrid as cgm
    return {"started": await cgm.ensure(await autotrade.config(), force=True)}


async def _order_price(oid):
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0, "app_symbol": 1, "status": 1})
    return await positions._price(live, o["app_symbol"]) if o and o.get("status") == "filled" and o.get("app_symbol") else None


@api.get("/cgrid/preview/{oid}")
async def cgrid_preview(oid: str):
    import chartgrid as cgm
    try:
        return await cgm.preview(oid, await _order_price(oid))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@api.post("/cgrid/apply/{oid}")
async def cgrid_apply(oid: str):
    import chartgrid as cgm
    try:
        return await cgm.apply_open(oid, await _order_price(oid))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


class PureBody(BaseModel):
    on: bool


@api.get("/explain/system")
async def explain_system():
    import explain
    return await explain.system()


@api.get("/explain/trade/{kind}/{tid}")
async def explain_trade(kind: Literal["main", "bo"], tid: str):
    import explain
    try:
        return await explain.trade(kind, tid)
    except LookupError as e:
        raise HTTPException(404, str(e))


@api.get("/pure")
async def pure_state():
    import puremode
    return await puremode.state()


@api.post("/pure")
async def pure_toggle(body: PureBody):
    import puremode
    try:
        return await puremode.toggle(body.on)
    except ValueError as e:
        raise HTTPException(409, str(e))


@api.get("/settings-days")
async def settings_days():
    import dayhist
    return await dayhist.listing()


@api.post("/settings-days/{day}/rollback")
async def settings_day_rollback(day: str):
    import dayhist
    try:
        return await dayhist.rollback(day)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@api.get("/server/stats")
async def server_stats():
    return await sysstats.stats()


@api.get("/trades/{tid}/close-review")
async def trade_review_get(tid: str):
    t = await db.trades.find_one({"id": tid}, {"_id": 0, "status": 1, "close_review": 1})
    if not t:
        raise HTTPException(404, "сделка не найдена")
    return {"status": t["status"], "review": t.get("close_review")}


@api.post("/trades/{tid}/close-review")
async def trade_review_build(tid: str):
    t = await db.trades.find_one({"id": tid, "status": "closed"}, {"_id": 0, "events": 0, "checklist": 0})
    if not t:
        raise HTTPException(404, "закрытая сделка не найдена")
    return {"status": "closed", "review": await close_review.build(t)}


@api.post("/trades/{tid}/advice/apply")
async def trade_advice_apply(tid: str):
    try:
        return await close_review.apply(tid)
    except LookupError as e:
        raise HTTPException(404, str(e))


class BtVision(BaseModel):
    on: bool


@api.get("/vision/bt")
async def vision_bt():
    return await vision.bt_status()


@api.put("/vision/bt")
async def vision_bt_set(body: BtVision, bg: BackgroundTasks):
    st = await vision.set_bt(body.on)
    if body.on and st["has_model"] and st["tagged"] < st["total"] and not st["running"]:
        bg.add_task(vision.tag_backtest)
        st["running"], st["stage"] = True, "запуск фото-анализа"
    return st


@api.get("/trades/{tid}")
async def get_trade(tid: str):
    t = await db.trades.find_one({"id": tid}, {"_id": 0})
    if not t:
        raise HTTPException(404, "not found")
    return t


@api.patch("/trades/{tid}/decision")
async def set_decision(tid: str, d: Decision):
    r = await db.trades.update_one({"id": tid}, {"$set": d.model_dump()})
    if not r.matched_count:
        raise HTTPException(404, "not found")
    if d.user_decision == "took":
        await autotrade.on_main(tid, "manual")
    return await get_trade(tid)


class Levels(BaseModel):
    sl: Optional[float] = None
    tp: Optional[float] = None


@api.patch("/trades/{tid}/levels")
async def patch_levels(tid: str, p: Levels):
    t = await get_trade(tid)
    try:
        return await update_levels(t, p.sl, p.tp)
    except ValueError as e:
        raise HTTPException(422, str(e))


@api.delete("/trades/{tid}")
async def delete_trade(tid: str):
    t = await get_trade(tid)
    await db.trades.delete_one({"id": tid})
    await db.events.delete_many({"trade_key": t["key"]})
    return {"deleted": tid}


@api.post("/trades/{tid}/notify-levels")
async def notify_levels(tid: str):
    t = await get_trade(tid)
    s = t["symbol"]
    mid = await notify(f"🔔 <b>{s} · {STRATEGY_NAMES.get(t['strategy'], t['strategy'])} {t['direction'].upper()}</b>\nВход <code>{fmt(t['entry'], s)}</code> · Стоп <code>{fmt(t['sl'], s)}</code> · Тейк <code>{fmt(t['tp'], s)}</code>",
                       t.get("tg_message_id"))
    if not mid:
        raise HTTPException(400, "Telegram не настроен или выключен")
    return {"ok": True}


@api.post("/trades/{tid}/resend")
async def resend(tid: str):
    await get_trade(tid)
    await deliver_charts(tid)
    return await get_trade(tid)


@api.delete("/trades")
async def purge(source: Literal["demo", "backtest", "live"]):
    r = await db.trades.delete_many({"source": source})
    if source in ("demo", "live"):
        await db.events.delete_many({"payload.source": source} if source == "demo" else {"payload.source": {"$exists": False}})
    return {"deleted": r.deleted_count}


@api.get("/trades/{tid}/chart/{tf}")
async def trade_chart(tid: str, tf: Literal["h4", "w1"]):
    t = await get_trade(tid)
    try:
        ctx = await market_context(t["symbol"])
    except CandlesUnavailable as e:
        raise HTTPException(503, f"источник свечей недоступен: {e}")
    hist = await pair_trades(t["symbol"])
    png = await asyncio.to_thread(render_h4 if tf == "h4" else render_w1, *((ctx, t, hist) if tf == "h4" else (ctx, hist)))
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=600"})


def _zone(z):
    return {"t": z["t"], "top": z["top"], "bottom": z["bottom"], "dir": z["dir"], "partial": z.get("partial", False)}


def _cb_payload(ctx, candles):
    if not ctx.get("cb"):
        return None
    vals = align(ctx["cb"], [c["t"] for c in candles])
    pts = [{"time": c["t"], "value": v} for c, v in zip(candles, vals) if v is not None]
    return {"source": ctx["cb"]["source"], "label": ctx["cb"]["label"], "points": pts} if pts else None


def _bank_payload(ctx, candles):
    if not ctx.get("bank"):
        return None
    vals = align_bank(ctx["bank"], [c["t"] for c in candles])
    rows = [(c["t"], v) for c, v in zip(candles, vals) if v]
    if not rows:
        return None
    if len(rows) == 1:
        rows = [(c["t"], rows[0][1]) for c in candles[-6:]]
    return {"banks": ctx["bank"]["banks"],
            **{k: [{"time": t, "value": v[i]} for t, v in rows] for k, i in (("buy", 1), ("sell", 2), ("mid", 3))}}


@api.get("/chart-data/{symbol}")
async def chart_data(symbol: str, tf: Literal["H4", "D", "W"] = "H4"):
    try:
        ctx = await market_context(norm_symbol(symbol))
    except CandlesUnavailable as e:
        raise HTTPException(503, f"источник свечей недоступен: {e}")
    candles = {"H4": ctx["h4"][-300:], "D": ctx["d"][-200:], "W": ctx["w"][-80:]}[tf]
    t0 = candles[0]["t"]
    frac = [{"t": f["t"], "price": f["price"], "kind": k, "swept": f["swept"]}
            for k, arr in (("high", ctx["w_highs"]), ("low", ctx["w_lows"])) for f in arr if f["t"] >= t0] if tf == "W" else []
    return {
        "symbol": ctx["symbol"], "source": ctx["source"], "tf": tf,
        "candles": [{"time": c["t"], "open": c["o"], "high": c["h"], "low": c["l"], "close": c["c"], **({"tv": True} if c.get("src") == "tv" else {})} for c in candles],
        "fvg": {"w": [_zone(z) for z in ctx["fvg_w"]],
                "d": [_zone(z) for z in ctx["fvg_d"]] if tf in ("H4", "D") else [],
                "h4": [_zone(z) for z in ctx["fvg_h4"] if z["t"] >= t0] if tf == "H4" else []},
        "fractals": frac,
        "frac_up": ctx["frac_up"]["price"] if ctx["frac_up"] else None,
        "frac_down": ctx["frac_down"]["price"] if ctx["frac_down"] else None,
        "last_low": {"price": ctx["w_lows"][-1]["price"], "swept": ctx["w_lows"][-1]["swept"], "t": ctx["w_lows"][-1]["t"]} if ctx["w_lows"] else None,
        "frac_down_ext": {"price": ctx["frac_down_ext"]["price"], "t": ctx["frac_down_ext"]["t"]} if ctx.get("frac_down_ext") else None,
        "last_high": {"price": ctx["w_highs"][-1]["price"], "swept": ctx["w_highs"][-1]["swept"], "t": ctx["w_highs"][-1]["t"]} if ctx["w_highs"] else None,
        "phase": ctx["phase"],
        "cb": _cb_payload(ctx, candles),
        "bank": _bank_payload(ctx, candles),
    }


@api.get("/chart-trades/{symbol}")
async def chart_trades(symbol: str, strategy: Optional[str] = None):
    return await pair_trades(norm_symbol(symbol), strategy or None)


@api.get("/stats")
async def stats(source: Literal["all", "live", "backtest", "demo"] = "all", strategy: Optional[str] = None, symbol: Optional[str] = None,
                group: Optional[Literal["forex", "indices", "stocks", "commodities"]] = None, as_auto: bool = False):
    q = {} if source == "all" else {"source": source}
    if strategy:
        q["strategy"] = strategy
    if symbol:
        q["symbol"] = symbol
    every = await db.trades.find(q, {"_id": 0, "events": 0, "checklist": 0}).to_list(50000)
    trades = await atsim.as_view(every, source, as_auto)
    dep, risk_pct = await atsim.deposit(), (await autotrade.config())["risk_pct"]
    risk_usd = dep * risk_pct / 100
    by_group = {}
    for t in trades:
        if t.get("status") == "closed" and t.get("result_r") is not None and t.get("source") != "manual":
            by_group.setdefault(instruments.group(t["symbol"]), []).append(t["result_r"])
    if group:
        trades = [t for t in trades if instruments.group(t["symbol"]) == group]
        every = [t for t in every if instruments.group(t["symbol"]) == group]
    usd_of = lambda t: t["result_r"] * risk_usd  # noqa: E731
    res = await asyncio.to_thread(compute, trades, usd_of)
    blocked = (await get_settings()).get("engine", {}).get("blocked") or []
    off = await asyncio.to_thread(heat_matrix, [t for t in every if t.get("status") == "closed" and t.get("result_r") is not None and t.get("source") != "manual"
                                                and f"{t['symbol']}|{t['strategy']}" in blocked and t["strategy"] not in res["matrix"].get(t["symbol"], {})], usd_of)
    for sym, row in off.items():
        res["matrix"].setdefault(sym, {}).update(row)
    res["blocked"] = blocked
    res["usd_basis"] = {"deposit": dep, "risk_pct": risk_pct, "risk_usd": round(risk_usd, 2)}
    res["by_group"] = {g: metrics(v) for g, v in by_group.items()}
    res["pairs"] = list(instruments.GROUPS[group]["items"]) if group in instruments.GROUPS else [p for p in (await get_settings())["pairs"] if not group or instruments.group(p) == group]
    res["strategies"] = STRATEGIES
    return res


@api.post("/import/csv")
async def import_csv(file: UploadFile = File(...), symbol: str = Form(...), strategy: Optional[str] = Form(None),
                     risk_amount: Optional[float] = Form(None)):
    text = (await file.read()).decode("utf-8", errors="ignore")
    try:
        trades, risk = parse_strategy_csv(text, norm_symbol(symbol), strategy or None, risk_amount)
    except ValueError as e:
        raise HTTPException(422, str(e))
    inserted = 0
    for t in trades:
        r = await db.trades.update_one({"key": t["key"]}, {"$setOnInsert": t}, upsert=True)
        inserted += 1 if r.upserted_id else 0
    return {"parsed": len(trades), "inserted": inserted, "duplicates": len(trades) - inserted, "risk_amount": risk}


@api.get("/settings")
async def read_settings():
    return await _public_settings(await get_settings())


@api.put("/settings")
async def update_settings(p: SettingsPatch):
    patch = {k: v for k, v in p.model_dump().items() if v is not None}
    if "pairs" in patch:
        ids = [norm_symbol(x) for x in patch["pairs"] if norm_symbol(x)]
        patch["mt5_extra"] = list(dict.fromkeys(x for x in ids if x.startswith("MT5:")))
        patch["pairs"] = list(dict.fromkeys(x for x in ids if x not in instruments.TV and not x.startswith("MT5:")))
    if "tv_exchange" in patch:
        patch["tv_exchange"] = patch["tv_exchange"].strip().upper()
    if "engine" in patch:
        cur = (await get_settings()).get("engine") or {}
        patch["engine"] = {**cur, **patch["engine"], **({"enabled": {**(cur.get("enabled") or {}), **patch["engine"]["enabled"]}} if "enabled" in patch["engine"] else {})}
    if tenant.is_admin() and any(k in patch for k in ("oanda_token", "oanda_env", "candle_source", "tv_exchange")):
        await db.candle_cache.delete_many({})
    if "openai_key" in patch:
        patch["openai_key"] = patch["openai_key"].strip()
        if not patch["openai_key"]:
            patch.pop("openai_key")  # empty = keep the stored key
    return await _public_settings(await save_settings(patch))


@api.post("/settings/ai-test")
async def ai_test():
    from llm_local import CloudChat, UserMessage, settings_openai_key
    chat = CloudChat(system_message="Ответь ровно одним словом.", openai_key=await settings_openai_key())
    try:
        text = (await chat.send_message(UserMessage(text="Скажи: ок"))).strip()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"ИИ не ответил: {e}")
    if not text:
        raise HTTPException(502, "ИИ вернул пустой ответ")
    return {"ok": True, "reply": text[:100]}


@api.post("/settings/pause")
async def toggle_pause(paused: bool = Query(...)):
    s = await save_settings({"paused": paused})
    await db.audit.insert_one({"action": "pause" if paused else "resume", "at": now_iso()})
    return {"paused": s["paused"]}


@api.get("/telegram/detect-chat")
async def detect_chat():
    stored = await db.tg_chats.find({}, {"_id": 0}).to_list(50)
    try:
        live = await tg.get_updates()
    except Exception:  # noqa: BLE001  webhook active → getUpdates unavailable
        live = []
    merged = {c["id"]: c for c in stored + live}
    return {"chats": list(merged.values())}


class WebhookSetup(BaseModel):
    base_url: str


async def _hook_target(base_url):
    u = await _me_doc() or {}
    if u.get("tg_token"):
        return base_url.rstrip("/") + f"/api/telegram/update/{u['user_id']}", u["tg_secret"]
    if not tenant.is_admin():
        raise HTTPException(409, "сначала подключите своего бота (токен от @BotFather)")
    return base_url.rstrip("/") + "/api/telegram/update", os.environ["TELEGRAM_WEBHOOK_SECRET"]


@api.post("/telegram/set-webhook")
async def tg_set_webhook(p: WebhookSetup):
    url, secret = await _hook_target(p.base_url)
    if not url.startswith("https://"):
        raise HTTPException(422, "нужен https URL")
    try:
        await tg.set_webhook(url, secret)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, str(e))
    return {"ok": True, "url": url}


class BotToken(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    base_url: str


@api.post("/telegram/bot")
async def tg_bot_connect(p: BotToken):
    import secrets
    tok = p.token.strip()
    try:
        me = await tg._call("getMe", {}, token=tok)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(422, f"Telegram не принял токен: {e}")
    if tok == os.environ.get("TELEGRAM_BOT_TOKEN"):
        raise HTTPException(422, "это бот платформы — создайте своего бота у @BotFather")
    uid = tenant.me()["user_id"]
    await db.users.update_one({"user_id": uid}, {"$set": {"tg_token": tok, "tg_bot_username": me.get("username"), "tg_secret": secrets.token_urlsafe(24)}})
    auth.invalidate(uid)
    await save_settings({"telegram_chat_id": ""})
    await db.tg_chats.delete_many({})
    u = await _me_doc()
    tenant.current.set(tenant.ctx(u))
    hook = None
    if p.base_url.startswith("https://"):
        url, secret = await _hook_target(p.base_url)
        try:
            await tg.set_webhook(url, secret)
            hook = url
        except Exception as e:  # noqa: BLE001
            log.warning("set webhook: %s", e)
    return {"ok": True, "username": me.get("username"), "webhook": hook}


@api.delete("/telegram/bot")
async def tg_bot_disconnect():
    uid = tenant.me()["user_id"]
    try:
        await tg._call("deleteWebhook", {})
    except Exception:  # noqa: BLE001
        pass
    await db.users.update_one({"user_id": uid}, {"$unset": {"tg_token": "", "tg_bot_username": "", "tg_secret": ""}})
    auth.invalidate(uid)
    await save_settings({"telegram_chat_id": ""})
    return {"ok": True}


@api.get("/telegram/webhook-info")
async def tg_webhook_info():
    try:
        info = await tg.webhook_info()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, str(e))
    return {"url": info.get("url", ""), "pending": info.get("pending_update_count", 0), "last_error": info.get("last_error_message")}


async def _platform_update(upd):
    if await billing.on_tg_update(upd):
        return
    await handle_tg_update(upd)


@api.post("/telegram/update")
async def tg_update(request: Request, bg: BackgroundTasks, x_telegram_bot_api_secret_token: Optional[str] = Header(None)):
    if not hmac.compare_digest(x_telegram_bot_api_secret_token or "", os.environ["TELEGRAM_WEBHOOK_SECRET"]):
        raise HTTPException(401, "bad secret")
    tenant.current.set(tenant.ctx(await tenant.admin_user()))
    bg.add_task(_platform_update, await request.json())
    return {"ok": True}


@api.post("/telegram/update/{uid}")
async def tg_update_user(uid: str, request: Request, bg: BackgroundTasks, x_telegram_bot_api_secret_token: Optional[str] = Header(None)):
    u = await db.users.find_one({"user_id": uid}, {"_id": 0, "password_hash": 0})
    if not u or not u.get("tg_secret") or not hmac.compare_digest(x_telegram_bot_api_secret_token or "", u["tg_secret"]):
        raise HTTPException(401, "bad secret")
    tenant.current.set(tenant.ctx(u))
    bg.add_task(handle_tg_update, await request.json())
    return {"ok": True}


@api.post("/cron/daily-report")
async def cron_daily_report(request: Request, bg: BackgroundTasks, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not hmac.compare_digest(token, os.environ["WEBHOOK_CRON_SECRET"]):
        raise HTTPException(401, "unauthorized")
    try:
        env = await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid body")
    run_id = request.headers.get("x-webhook-id") or (env or {}).get("run_id")
    if run_id and await db.reports.find_one({"run_id": run_id}):
        return {"status": "duplicate"}
    rid = run_id or new_id()
    await db.reports.insert_one({"run_id": rid, "queued_at": now_iso()})
    _spawn(tenant.each(_daily_user, rid))
    return {"status": "accepted"}


async def _daily_user(rid):
    await send_daily_report(rid)
    try:
        await advisor.daily()
    except Exception:  # noqa: BLE001
        log.exception("advisor daily comparison")


@api.post("/cron/bank-rates")
async def cron_bank_rates(request: Request, bg: BackgroundTasks, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not hmac.compare_digest(token, os.environ["WEBHOOK_CRON_SECRET"]):
        raise HTTPException(401, "unauthorized")
    try:
        await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid body")
    rid = request.headers.get("x-webhook-id")
    if rid and await db.cron_runs.find_one({"run_id": rid}):
        return {"status": "duplicate"}
    await db.cron_runs.insert_one({"run_id": rid or new_id(), "job": "bank-rates", "at": now_iso()})
    bg.add_task(collect_bank_rates)
    _spawn(tenant.each(advisor.hourly, rid))
    return {"status": "accepted"}


@api.get("/bank-rates/coverage")
async def bank_rates_coverage():
    return bank_coverage()


@api.post("/cron/engine-scan")
async def cron_engine_scan(request: Request, bg: BackgroundTasks, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not hmac.compare_digest(token, os.environ["WEBHOOK_CRON_SECRET"]):
        raise HTTPException(401, "unauthorized")
    try:
        await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid body")
    rid = request.headers.get("x-webhook-id")
    if rid and await db.cron_runs.find_one({"run_id": rid}):
        return {"status": "duplicate"}
    await db.cron_runs.insert_one({"run_id": rid or new_id(), "job": "engine-scan", "at": now_iso()})
    _spawn(_scan_all(rid))
    return {"status": "accepted"}


async def _scan_user(rid):
    if (await get_settings())["signal_source"] == "backend":
        await engine_scan(rid)
    await bo.scan(rid)
    try:
        import autotrade
        await autotrade.sync_broker_closes()
    except Exception as e:  # noqa: BLE001
        log.warning("broker closes sync: %s", e)
    try:
        import tester
        await tester.live_tick()
    except Exception as e:  # noqa: BLE001
        log.warning("tester live: %s", e)


async def _scan_all(rid):
    await tenant.each(_scan_user, rid)
    _spawn(tenant.each(_morning))
    await billing.check_all_usdt()
    await billing.remind_all()
    await billing.award_top()


async def _morning():
    import forecast
    import memory
    await forecast.on_tick()
    await memory.on_tick()


def _cron_auth(authorization):
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if not hmac.compare_digest(token, os.environ["WEBHOOK_CRON_SECRET"]):
        raise HTTPException(401, "unauthorized")


async def _cron_accept(request: Request, job: str):
    try:
        await request.json()
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "invalid body")
    rid = request.headers.get("x-webhook-id")
    if rid and await db.cron_runs.find_one({"run_id": rid}):
        return None
    rid = rid or new_id()
    await db.cron_runs.insert_one({"run_id": rid, "job": job, "at": now_iso()})
    return rid


async def _weekly_self(rid):
    try:
        await boa.propose("cron")
        await boe.run("cron")
        await bor.run("cron")
        await _refresh_rule_pairs()
        await vision.train(trigger="cron")
        await notify(await vision.forward_text())
        await bo.send_weekly()
    except Exception as e:  # noqa: BLE001
        log.warning("weekly breakout summary: %s", e)
    pkg = await si.propose("cron")
    doc = await sa.analyze("all", rid)
    if doc:
        await notify(sa.report_text(doc, pkg))


@api.post("/cron/self-analysis")
async def cron_self_analysis(request: Request, bg: BackgroundTasks, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    _cron_auth(authorization)
    rid = await _cron_accept(request, "self-analysis")
    if not rid:
        return {"status": "duplicate"}
    _spawn(tenant.each(sa.analyze, "all", rid))
    return {"status": "accepted"}


@api.post("/cron/self-improve")
async def cron_self_improve(request: Request, bg: BackgroundTasks, authorization: Optional[str] = Header(None)):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    _cron_auth(authorization)
    rid = await _cron_accept(request, "self-improve")
    if not rid:
        return {"status": "duplicate"}
    _spawn(tenant.each(_weekly_self, rid))
    return {"status": "accepted"}


@api.get("/self/status")
async def self_status():
    last = await db.self_analysis.find_one({}, {"_id": 0}, sort=[("at", -1)])
    return {"analysis_running": sa.running(), "optimizer": si.status(), "last": last}


@api.get("/self/tag/{tag}")
async def self_tag(tag: str, source: Literal["all", "live", "backtest"] = "all"):
    import tagdrill
    if tag not in sa.TAGS:
        raise HTTPException(404, "нет такого диагноза")
    return await tagdrill.drill(tag, source)


class SelfToggle(BaseModel):
    on: bool
    key: Optional[str] = None
    dim: Optional[str] = Field(None, max_length=60)
    value: Optional[str] = Field(None, max_length=120)


@api.get("/self/toggles")
async def self_toggles():
    import selftoggles
    return await selftoggles.state()


@api.post("/self/toggles/rec")
async def self_toggle_rec(body: SelfToggle):
    import selftoggles
    try:
        return await selftoggles.toggle_rec(body.key or "", body.on)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@api.post("/self/toggles/all")
async def self_toggle_all(body: SelfToggle):
    import selftoggles
    return await selftoggles.toggle_all(body.on)


@api.post("/self/toggles/leak")
async def self_toggle_leak(body: SelfToggle):
    import selftoggles
    if not body.dim or not body.value:
        raise HTTPException(400, "нужны dim и value")
    return await selftoggles.toggle_leak(body.dim, body.value, body.on)


@api.get("/self/post-tp")
async def self_post_tp():
    import posttp
    return await posttp.report()


@api.post("/self/post-tp/apply")
async def self_post_tp_apply(body: SelfToggle):
    import posttp
    return await posttp.apply(body.on)


@api.post("/self/post-tp/refresh")
async def self_post_tp_refresh():
    import posttp
    return {"started": await posttp.ensure(force=True), "job": posttp.job()}


@api.get("/self/history")
async def self_history(limit: int = Query(30, le=200)):
    return await db.self_analysis.find({}, {"_id": 0, "id": 1, "at": 1, "source": 1, "total": 1, "avg_mae": 1, "avg_mfe": 1}) \
        .sort("at", -1).to_list(limit)


@api.post("/self/analyze")
async def self_analyze(bg: BackgroundTasks, source: Literal["all", "live", "backtest"] = "all"):
    if sa.running():
        raise HTTPException(409, "анализ уже идёт")
    bg.add_task(sa.analyze, source, "manual")
    return {"status": "started"}


@api.post("/self/optimize")
async def self_optimize(bg: BackgroundTasks):
    if si.status()["running"] or bt.running():
        raise HTTPException(409, "оптимизатор или бэктест уже идёт")
    bg.add_task(si.propose, "manual")
    return {"status": "started"}


@api.post("/self/weekly-now")
async def self_weekly_now(bg: BackgroundTasks):
    if si.status()["running"]:
        raise HTTPException(409, "оптимизатор уже идёт")
    bg.add_task(_weekly_self, "manual")
    return {"status": "started"}


@api.get("/self/packages")
async def self_packages():
    return await db.improvements.find({}, {"_id": 0}).sort("created_at", -1).to_list(100)


@api.post("/self/packages/{pid}/{action}")
async def self_package_action(pid: str, action: Literal["apply", "rollback", "reject"]):
    res = await (si.apply(pid) if action == "apply" else si.rollback(pid) if action == "rollback" else si.reject(pid))
    if not res:
        raise HTTPException(409, "действие недоступно для пакета в текущем статусе")
    return {"status": "ok", "package": res if isinstance(res, dict) else None}


class BreakoutConfig(BaseModel):
    enabled: Optional[bool] = None
    fvg_min_atr: Optional[float] = Field(None, ge=0, le=2)
    symbols: Optional[List[str]] = None
    muted: Optional[List[str]] = None
    entry_auto: Optional[bool] = None
    beyond_only: Optional[bool] = None


@api.get("/breakouts/config")
async def breakout_config():
    return {**(await bo.config()), "names": {s: bo.label(s) for s in (await bo.config())["symbols"]}, "defaults": bo.DEFAULT_WATCH,
            "group_symbols": list(instruments.BYBIT)}


@api.put("/breakouts/config")
async def breakout_config_save(body: BreakoutConfig):
    patch = body.model_dump(exclude_none=True)
    for k in ("symbols", "muted"):
        if k in patch:
            patch[k] = list(dict.fromkeys(norm_symbol(x) if x.strip().upper().startswith("MT5:") else x.strip().upper() for x in patch[k] if x.strip()))
    if "beyond_only" in patch:
        await bor.set_rule("beyond", on=patch.pop("beyond_only"))
        asyncio.create_task(boe.reapply())
    return await bo.save_config(patch) if patch else await bo.config()


class RulePatch(BaseModel):
    on: Optional[bool] = None
    pairs: Optional[List[str]] = None


async def _refresh_rule_pairs():
    """Weekly: enabled rules get their pair lists from the newest analysis."""
    lr, cfg = await bor.last(), await bo.config()
    if not lr:
        return
    f = boa.filters(cfg)
    if f.get("beyond_only"):
        await bor.set_rule("beyond", pairs=lr["beyond"]["pairs"])
    for rid, r in (cfg.get("rules") or {}).items():
        if r.get("on") and rid in lr["rules"]:
            await bor.set_rule(rid, pairs=lr["rules"][rid]["pairs"])
        elif r.get("on") and rid == "dfvg" and lr.get("dfvg"):
            await bor.set_rule(rid, pairs=lr["dfvg"]["pairs"])
    await boe.reapply()


@api.get("/breakouts/rules")
async def breakout_rules():
    cfg = await bo.config()
    f = boa.filters(cfg)
    return {"last": await bor.last(), "status": bor.status(), "reapplying": boe.status()["reapplying"], "config": cfg.get("rules") or {},
            "beyond": {"on": bool(f.get("beyond_only")), "pairs": f.get("beyond_pairs")}}


@api.post("/breakouts/rules/run")
async def breakout_rules_run(bg: BackgroundTasks):
    if bor.status()["running"]:
        raise HTTPException(409, "анализ правил уже идёт")
    bg.add_task(bor.run, "manual")
    return {"status": "started"}


@api.put("/breakouts/rules/{rid}")
async def breakout_rule_set(rid: str, body: RulePatch, bg: BackgroundTasks):
    res = await bor.set_rule(rid, body.on, [p.strip().upper() for p in body.pairs] if body.pairs is not None else None)
    if res is None:
        raise HTTPException(404, "нет такого правила")
    bg.add_task(boe.reapply)
    return {"ok": True}


@api.get("/breakouts/beyond-rule")
async def breakout_beyond_rule():
    cfg = await bo.config()
    f = boa.filters(cfg)
    base = {**f, "beyond_only": False}
    raw = await db.breakouts.find({"$or": [{"trade.status": {"$in": list(bo.CLOSED)}}, {"base.status": {"$in": ["tp", "sl", "timeout"]}}]}, {"_id": 0}).to_list(100000)
    evs = [e for e in boa._closed([{**e, "trade": e.get("base") or e["trade"]} for e in raw]) if boa.passes(e, base, cfg["muted"])]
    rs = lambda xs: metrics([e["trade"]["result_r"] for e in xs])  # noqa: E731
    keep = [e for e in evs if boa.beyond(e)]
    drop = [e for e in evs if not boa.beyond(e)]
    tr, te = boa._split(evs)
    return {"enabled": bool(f.get("beyond_only")), "without_rule": rs(evs), "kept": rs(keep), "dropped": rs(drop),
            "test_without": rs(te), "test_kept": rs([e for e in te if boa.beyond(e)]),
            "dropped_reasons": {"against": sum(1 for e in drop if (e["fvg"]["dir"] == "bear") != (e["side"] == "down")),
                                "overlap": sum(1 for e in drop if (e["fvg"]["dir"] == "bear") == (e["side"] == "down"))}}


@api.post("/breakouts/check")
async def breakout_check(ticker: str = Query(..., min_length=2)):
    try:
        return await bo.check_symbol(norm_symbol(ticker) if ticker.strip().upper().startswith("MT5:") else ticker.strip().upper())
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))


@api.get("/breakouts")
async def breakout_list(limit: int = Query(100, le=500), symbol: Optional[str] = None):
    cfg = await bo.config()
    q = {"symbol": symbol} if symbol else {"symbol": {"$nin": cfg["muted"]}}
    f = boa.filters(cfg)
    return [e for e in await db.breakouts.find(q, {"_id": 0}).sort("bar_t", -1).to_list(limit * 3) if boa.passes(e, f)][:limit]


@api.get("/breakouts/list")
async def breakout_page(symbol: Optional[str] = None, result: Literal["all", "trades", "tp", "sl", "open", "timeout", "rule_exit", "rule", "no_trade"] = "all",
                        kind: Literal["all", "continuation", "false_break"] = "all", include_muted: bool = False,
                        page: int = Query(1, ge=1), size: int = Query(50, ge=10, le=200)):
    cfg = await bo.config()
    f = boa.filters(cfg)
    q = {}
    if symbol:
        q["symbol"] = symbol
    elif not include_muted:
        q["symbol"] = {"$nin": cfg["muted"]}
    if kind != "all":
        q["kind"] = kind
    if result in ("tp", "sl", "open", "timeout", "rule_exit"):
        q["trade.status"] = result
    elif result == "rule":
        q["trade.rule"] = {"$exists": True}
    elif result == "trades":
        q["trade.rr"] = {"$ne": None}
    elif result == "no_trade":
        q["$or"] = [{"trade": None}, {"trade.rr": None}]
    evs = await db.breakouts.find(q, {"_id": 0}).sort("bar_t", -1).to_list(5000)
    if not include_muted:
        evs = [e for e in evs if boa.passes(e, f)]
    syms = sorted(((s, bo.label(s)) for s in await db.breakouts.distinct("symbol")), key=lambda x: x[1])
    return {"items": evs[(page - 1) * size: page * size], "total": len(evs), "page": page, "size": size,
            "symbols": [{"symbol": s, "name": n} for s, n in syms]}


@api.get("/breakouts/item/{bid}")
async def breakout_item(bid: str):
    ev = await db.breakouts.find_one({"id": bid}, {"_id": 0})
    if not ev:
        raise HTTPException(404, "нет такого пробоя")
    cfg = await bo.config()
    f = boa.filters(cfg)
    why = []
    if ev["symbol"] in cfg["muted"]:
        why.append("инструмент отключён")
    if ev["kind"] not in f["kinds"]:
        why.append("тип пробоя исключён фильтром")
    if (ev.get("phase") or {}).get("phase") in f["phases_off"]:
        why.append("фаза исключена фильтром")
    if f["agree_only"] and not boa.agree(ev):
        why.append("H4 FVG против сценария")
    if f.get("beyond_only") and ev.get("fvg") and not boa.beyond(ev) and (f.get("beyond_pairs") is None or ev["symbol"] in f["beyond_pairs"]):
        why.append("FVG не целиком за уровнем пробоя")
    if (ev.get("trade") or {}).get("rr") and ev["trade"]["rr"] < f["min_rr"]:
        why.append(f"R:R ниже {f['min_rr']}")
    return {**ev, "agree": boa.agree(ev), "beyond": boa.beyond(ev), "excluded": why, "entry_note": await boa.entry_note_for(ev), "tag_label": boa.TAGS.get((ev.get("analysis") or {}).get("tag")), "cf_labels": boa.CF}


@api.get("/breakouts/mt5")
async def breakout_mt5():
    cfg = await bo.config()
    f = boa.filters(cfg)
    b = lambda v: "true" if v else "false"  # noqa: E731
    src = (ROOT / "mql5" / "FVG_WFractal_Breakout.mq5").read_text(encoding="utf-8")
    for k, v in {"GENERATED": now_iso()[:16], "MIN_RR": f"{max(f['min_rr'], bo.MIN_RR):.1f}", "FVG_ATR": f"{cfg['fvg_min_atr']:.2f}",
                 "CONT": b("continuation" in f["kinds"]), "FALSE": b("false_break" in f["kinds"]), "AGREE": b(f["agree_only"]), "BEYOND": b(f.get("beyond_only") and f.get("beyond_pairs") != []), "BEYOND_PAIRS": ",".join(s.split(":")[-1] for s in (f.get("beyond_pairs") or [])),
                 "SKIP_TREND": b("trend" in f["phases_off"]), "SKIP_CORR": b("correction" in f["phases_off"]),
                 "SKIP_RANGE": b("range" in f["phases_off"]), "SKIP_UNDEF": b("undefined" in f["phases_off"])}.items():
        src = src.replace("{{" + k + "}}", v)
    return Response(src.encode("utf-8"), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="FVG_WFractal_Breakout.mq5"'})


@api.get("/breakouts/status")
async def breakout_status():
    last = await db.breakout_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])
    return {**bo.status(), "last": last}


@api.get("/breakouts/stats")
async def breakout_stats(source: Literal["all", "live", "history"] = "all"):
    return await bo.stats(source)


@api.post("/breakouts/mute-bad")
async def breakout_mute_bad(source: Literal["all", "live", "history"] = "all"):
    bad = await bo.bad_symbols(source)
    cfg = await bo.config()
    return await bo.save_config({"muted": sorted(set(cfg["muted"]) | set(bad))})


@api.get("/breakouts/weekly")
async def breakout_weekly_preview():
    return {"text": await bo.weekly_text()}


@api.post("/breakouts/weekly")
async def breakout_weekly_send():
    return {"text": await bo.send_weekly()}


@api.get("/breakouts/analysis")
async def breakout_analysis():
    return await boa.analysis()


@api.post("/breakouts/analysis/propose")
async def breakout_propose():
    return await boa.propose("manual")


@api.get("/breakouts/packages")
async def breakout_packages(kind: Literal["all", "filters", "entry"] = "all"):
    q = {} if kind == "all" else {"kind": "entry"} if kind == "entry" else {"kind": {"$ne": "entry"}}
    return await db.bo_packages.find(q, {"_id": 0}).sort("created_at", -1).to_list(100)


@api.post("/breakouts/packages/{pid}/{action}")
async def breakout_package_action(pid: str, action: Literal["apply", "rollback", "reject"], bg: BackgroundTasks):
    res = await (boa.apply(pid) if action == "apply" else boa.rollback(pid) if action == "rollback" else boa.reject(pid))
    if not res:
        raise HTTPException(409, "действие недоступно для пакета в текущем статусе")
    if isinstance(res, dict) and res.get("kind") == "entry" and action != "reject":
        bg.add_task(boe.reapply)
    return {"status": "ok", "package": res if isinstance(res, dict) else None}


@api.get("/breakouts/entry")
async def breakout_entry():
    cfg = await bo.config()
    return {"last": await db.bo_entry_runs.find_one({}, {"_id": 0}, sort=[("at", -1)]), "status": boe.status(),
            "current": bo.entry_params(cfg), "entry_auto": bool(cfg.get("entry_auto")),
            "params": {k: {"label": lbl, "values": [{"value": v, "label": boe.fmt(k, v)} for v in vals]} for k, (lbl, vals) in boe.PARAMS.items()}}


@api.post("/breakouts/entry/run")
async def breakout_entry_run(bg: BackgroundTasks):
    if boe.status()["running"]:
        raise HTTPException(409, "самоанализ входа уже идёт")
    boe._state["running"] = True
    boe._state.update(done=0, total=0)

    async def go():
        boe._state["running"] = False
        await boe.run("manual")
    bg.add_task(go)
    return {"status": "started"}


@api.get("/breakouts/config-history")
async def breakout_config_history():
    return await boe.history()


@api.post("/breakouts/restore")
async def breakout_restore(bg: BackgroundTasks, date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$")):
    res = await boe.restore(date)
    if not res:
        raise HTTPException(404, "нет сохранённых состояний настроек")
    if res["entry_changed"]:
        bg.add_task(boe.reapply)
    return res


class PruneEnable(BaseModel):
    kind: Literal["pair", "strategy", "combo"]
    item: Optional[str] = None


@api.get("/sync/status")
async def sync_status():
    return await datasync.status()


def _secs(sections: Optional[str]):
    return [x for x in (sections or "").split(",") if x] or None


@api.get("/sync/export")
async def sync_export(sections: Optional[str] = None):
    try:
        raw, fp = await datasync.export_bundle(_secs(sections))
    except ValueError as e:
        raise HTTPException(400, str(e))
    fn = f"fvg_trader_data_{now_iso()[:16].replace(':', '').replace('-', '')}.json.gz"
    return Response(raw, media_type="application/gzip", headers={"Content-Disposition": f'attachment; filename="{fn}"',
                                                                  "X-Fingerprint": json.dumps(fp)})


@api.post("/sync/preview")
async def sync_preview(file: UploadFile = File(...)):
    try:
        return await datasync.preview(await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))


class SyncSections(BaseModel):
    sections: List[str] = Field(default_factory=list)


@api.post("/sync/apply")
async def sync_apply(body: Optional[SyncSections] = None):
    try:
        res = await datasync.apply((body.sections if body else None) or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not res:
        raise HTTPException(409, "сначала загрузите файл-пакет")
    return res


@api.post("/sync/restore")
async def sync_restore():
    res = await datasync.restore()
    if not res:
        raise HTTPException(409, "резервной копии нет")
    return res


@api.post("/sync/key")
async def sync_key_new():
    return await datasync.set_key(True)


@api.delete("/sync/key")
async def sync_key_off():
    return await datasync.set_key(False)


async def _sync_auth(x_sync_key: Optional[str]):
    await _token_user("sync", x_sync_key or "")
    if not await datasync.key_ok(x_sync_key or ""):
        raise HTTPException(403, "неверный ключ или доступ по ключу выключен")


@api.get("/sync/remote/manifest")
async def sync_remote_manifest(x_sync_key: Optional[str] = Header(None)):
    await _sync_auth(x_sync_key)
    return await datasync.manifest()


@api.get("/sync/remote/data")
async def sync_remote_data(col: str, page: int = Query(0, ge=0), x_sync_key: Optional[str] = Header(None)):
    await _sync_auth(x_sync_key)
    try:
        return Response(await datasync.page(col, page), media_type="application/gzip", headers={"X-Install-Id": await datasync.install_id()})
    except ValueError as e:
        raise HTTPException(400, str(e))


class RemoteSrc(BaseModel):
    url: str
    key: str


def _twin_auth(k):
    if not twin.key_ok(k):
        raise HTTPException(404, "Not Found")


@api.get("/twin/remote/hello")
async def twin_hello(x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    return await twin.hello()


@api.get("/twin/remote/manifest")
async def twin_manifest(x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    return await twin.manifest()


@api.get("/twin/remote/life")
async def twin_life(col: str, page: int = Query(0, ge=0), ps: int = Query(500, ge=1, le=100000), whole: int = 0, x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    return Response(twin.pack(await twin.life_page(col, page, ps, bool(whole))), media_type="application/gzip")


@api.post("/twin/remote/begin")
async def twin_begin(x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    return {"sid": await twin.begin()}


@api.post("/twin/remote/put")
async def twin_put(request: Request, sid: str, col: str, x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    try:
        return {"n": await twin.put(sid, col, twin.unpack(await request.body()))}
    except PermissionError as e:
        raise HTTPException(409, str(e))


@api.post("/twin/remote/finish")
async def twin_finish(request: Request, x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    b = twin.unpack(await request.body())
    try:
        return await twin.finish(b["sid"], b["slugs"], b["settings"], b["build"])
    except PermissionError as e:
        raise HTTPException(409, str(e))


@api.post("/twin/remote/restore")
async def twin_remote_restore(x_twin_key: Optional[str] = Header(None)):
    _twin_auth(x_twin_key)
    try:
        return await twin.restore()
    except LookupError as e:
        raise HTTPException(404, str(e))


@api.get("/admin/twin/status")
async def twin_status():
    return await twin.status()


@api.post("/admin/twin/run")
async def twin_run():
    if not twin._site()[0] or not twin._site()[1]:
        raise HTTPException(409, "близнецы не настроены: нужен адрес сайта и общий ключ")
    _spawn(twin.sync())
    return {"started": True}


@api.post("/admin/twin/restore")
async def twin_restore():
    try:
        here = await twin.restore()
    except LookupError as e:
        raise HTTPException(404, str(e))
    site = None
    if twin.is_preview():
        try:
            site = (await twin._call("POST", "restore")).json()
        except Exception as e:  # noqa: BLE001
            site = {"error": str(e)[:200]}
    return {"here": here, "site": site}


class PullPage(RemoteSrc):
    col: str
    page: int = Field(0, ge=0)


class PullFinish(BaseModel):
    url: str
    sections: List[str]
    totals: dict = Field(default_factory=dict)


@api.post("/sync/remote-check")
async def sync_remote_check(body: RemoteSrc):
    try:
        return await datasync.remote_manifest(body.url, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/sync/pull/begin")
async def sync_pull_begin(body: SyncSections):
    try:
        await datasync.backup(datasync._sel(body.sections))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@api.post("/sync/pull")
async def sync_pull(body: PullPage):
    try:
        return await datasync.pull(body.url, body.key, body.col, body.page)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/sync/pull/finish")
async def sync_pull_finish(body: PullFinish):
    return await datasync.pull_finish(body.url, body.sections, body.totals)


class SiteSrc(BaseModel):
    url: Optional[str] = None
    key: Optional[str] = None


@api.get("/sync/site")
async def sync_site():
    import sitecompare
    url, key = await sitecompare.saved()
    return {"url": url, "has_key": bool(key)}


@api.post("/sync/site/compare")
async def sync_site_compare(body: SiteSrc):
    import sitecompare
    try:
        return await sitecompare.compare(body.url, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/sync/site/copy")
async def sync_site_copy(body: SiteSrc):
    import sitecompare
    try:
        return await sitecompare.copy_from_site(body.url, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PresetSync(SiteSrc):
    direction: Literal["pull", "push"]
    extra: bool = False
    label: str = Field("Синхронизация", max_length=40)
    self_url: Optional[str] = None


class RemoteReceive(BaseModel):
    url: str
    key: str
    extra: bool = False
    label: str = Field("Синхронизация", max_length=40)


@api.post("/presets/sync/compare")
async def preset_sync_compare(body: SiteSrc):
    import sitecompare
    try:
        return await sitecompare.compare(body.url, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/presets/sync/run")
async def preset_sync_run(body: PresetSync):
    import presetsync
    import sitecompare
    try:
        url, key = await sitecompare.remember(body.url, body.key)
        if body.direction == "pull":
            return presetsync.start(url, key, body.extra, body.label)
        return await presetsync.push(url, key, body.extra, body.label, body.self_url)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.get("/presets/sync/status")
async def preset_sync_status(direction: Literal["pull", "push"] = "pull"):
    import presetsync
    import sitecompare
    if direction == "pull":
        return presetsync.status()
    url, key = await sitecompare.saved()
    try:
        return await presetsync.push_status(url, key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@api.post("/sync/remote/receive")
async def sync_remote_receive(body: RemoteReceive, x_sync_key: Optional[str] = Header(None)):
    import presetsync
    await _sync_auth(x_sync_key)
    try:
        return presetsync.start(body.url.strip().rstrip("/"), body.key.strip(), body.extra, body.label)
    except ValueError as e:
        raise HTTPException(409, str(e))


@api.get("/sync/remote/receive-status")
async def sync_remote_receive_status(x_sync_key: Optional[str] = Header(None)):
    import presetsync
    await _sync_auth(x_sync_key)
    return presetsync.status()


@api.get("/tpcap")
async def tpcap_overview():
    return await tpcap.overview()


class TpCap(BaseModel):
    strategy: Literal["R-A", "R-C"]
    cap: Optional[float] = Field(None, ge=1.0, le=10.0)


@api.put("/tpcap")
async def tpcap_set(body: TpCap):
    if tpcap._state["running"]:
        raise HTTPException(409, "идёт подбор — дождитесь окончания, он сам выставит ограничения")
    return {"current": await tpcap.set_cap(body.strategy, body.cap)}


@api.post("/tpcap/run")
async def tpcap_run():
    if tpcap._state["running"]:
        raise HTTPException(409, "подбор уже идёт")
    tpcap._state["running"] = True
    asyncio.create_task(tpcap.run())
    return {"ok": True}


@api.get("/stopopt")
async def stopopt_overview():
    return await stopopt.overview()


@api.post("/stopopt/run")
async def stopopt_run(bg: BackgroundTasks):
    if stopopt._state["running"]:
        raise HTTPException(409, "подбор стопа уже идёт")
    stopopt._state["running"] = True

    async def go():
        stopopt._state["running"] = False
        await stopopt.run("manual")
    bg.add_task(go)
    return {"status": "started"}


@api.post("/stopopt/packages/{pid}/{act}")
async def stopopt_action(pid: str, act: Literal["apply", "rollback", "reject"]):
    res = await stopopt.action(pid, act)
    if not res:
        raise HTTPException(409, "действие недоступно для пакета в текущем статусе")
    return res


@api.get("/prune/state")
async def prune_state():
    return await prune.state()


@api.get("/prune/preview")
async def prune_preview(source: Literal["all", "live", "backtest"] = "all"):
    return await prune.preview(source)


@api.post("/prune/apply")
async def prune_apply(kind: Literal["pairs", "strategies"], source: Literal["all", "live", "backtest"] = "all"):
    return await prune.apply(kind, source)


@api.post("/prune/enable")
async def prune_enable(body: PruneEnable):
    return await prune.enable(body.kind, body.item)


class HeatToggle(BaseModel):
    keys: List[str] = Field(max_length=2000)
    off: bool


class PresetName(BaseModel):
    name: str = Field("", max_length=200)


def _preset_err(e):
    return HTTPException(404 if isinstance(e, LookupError) else 409, str(e))


@api.get("/presets")
async def presets_list():
    return await presets.listing()


@api.post("/presets")
async def presets_create(body: PresetName):
    try:
        return await presets.create(body.name)
    except ValueError as e:
        raise _preset_err(e)


@api.get("/presets/compare")
async def presets_compare(a: str, b: str):
    try:
        return await presets.compare(a, b)
    except LookupError as e:
        raise _preset_err(e)


@api.get("/presets/{pid}/table")
async def presets_table(pid: str):
    try:
        return await presets.table(pid)
    except LookupError as e:
        raise _preset_err(e)


@api.patch("/presets/{pid}")
async def presets_rename(pid: str, body: PresetName):
    try:
        return await presets.rename(pid, body.name)
    except LookupError as e:
        raise _preset_err(e)


@api.post("/presets/{pid}/{action}")
async def presets_action(pid: str, action: Literal["apply", "overwrite"]):
    try:
        return await (presets.apply if action == "apply" else presets.overwrite)(pid)
    except (LookupError, ValueError) as e:
        raise _preset_err(e)


@api.delete("/presets/{pid}")
async def presets_delete(pid: str):
    try:
        return await presets.remove(pid)
    except LookupError as e:
        raise _preset_err(e)


@api.post("/heatmap/toggle")
async def heatmap_toggle(body: HeatToggle):
    return await prune.heat_set(body.keys, body.off)


@api.get("/stats/trades")
async def stats_trades(source: Literal["all", "live", "backtest", "demo"] = "all", symbol: Optional[str] = None, strategy: Optional[str] = None,
                       result: Literal["all", "win", "loss", "be"] = "all", page: int = Query(1, ge=1), size: int = Query(50, ge=10, le=200),
                       as_auto: bool = False):
    auto = as_auto and source in ("all", "backtest")
    excl = await atsim.excluded_ids() if auto else (await vision.bt_cut_ids() if source in ("all", "backtest") else None)
    return await trv.page(source, symbol or None, strategy or None, result, page, size, excl or None, await atsim.guard_overrides() if auto else None,
                          (await atsim.run())["grid_r"] if auto else None)


@api.get("/atsim")
async def atsim_get():
    return await atsim.run()


class AtSimDeposit(BaseModel):
    deposit: float = Field(..., ge=100, le=100_000_000)


class AtSimMargin(BaseModel):
    on: bool = True
    lev: float = Field(100, ge=1, le=5000)
    mc: float = Field(100, ge=10, le=500)
    manual: bool = False
    guard: bool = False
    guard_pct: float = Field(30, ge=1, le=95)
    guard_mode: Literal["skip", "close", "replace"] = "close"


@api.put("/atsim/margin")
async def atsim_margin(body: AtSimMargin):
    await save_settings({"bt_margin": body.model_dump()})
    return await atsim.run()


@api.put("/atsim")
async def atsim_put(body: AtSimDeposit):
    await atsim.set_deposit(body.deposit)
    return await atsim.run()


@api.get("/trades/{tid}/review")
async def trade_review(tid: str):
    return await trv.review(await get_trade(tid))


@api.get("/trades/{tid}/review.png")
async def trade_review_png(tid: str, hd: bool = False, download: bool = False):
    t = await get_trade(tid)
    if not trv.chartable(t):
        raise HTTPException(422, "для этой сделки нет данных для графика (демо или импорт CSV)")
    try:
        h4, d, w = await trv.candles_for(t)
    except CandlesUnavailable as e:
        raise HTTPException(503, str(e))
    img = await asyncio.to_thread(render_trade, t["symbol"], h4, d, w, trv.view(t, h4), hd)
    fn = f"{t['symbol']}_{t['strategy']}_{t['setup_time'][:16].replace(':', '').replace('-', '')}.png"
    hdr = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}"} if download else {}
    return Response(img, media_type="image/png", headers=hdr)


@api.post("/mt5/reports")
async def mt5_upload(file: UploadFile = File(...), app_symbol: Optional[str] = Form(None)):
    raw = await file.read()
    if len(raw) > 30 * 1024 * 1024:
        raise HTTPException(413, "файл больше 30 МБ")
    try:
        doc = await mt5report.save(file.filename, raw, app_symbol or None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {k: v for k, v in doc.items() if k != "trades"} | {"trades": len(doc["trades"])}


@api.get("/mt5/reports")
async def mt5_reports():
    return await db.mt5_reports.find({}, {"_id": 0, "trades": 0}).sort("uploaded_at", -1).to_list(100)


@api.get("/mt5/reports/{rid}/compare")
async def mt5_compare(rid: str):
    res = await mt5report.compare(rid)
    if not res:
        raise HTTPException(404, "отчёт не найден")
    return res


@api.patch("/mt5/reports/{rid}")
async def mt5_set_symbol(rid: str, app_symbol: str = Query(...)):
    r = await db.mt5_reports.update_one({"id": rid}, {"$set": {"app_symbol": app_symbol}})
    if not r.matched_count:
        raise HTTPException(404, "отчёт не найден")
    return {"status": "ok"}


@api.delete("/mt5/reports/{rid}")
async def mt5_delete(rid: str):
    if not (await db.mt5_reports.delete_one({"id": rid})).deleted_count:
        raise HTTPException(404, "отчёт не найден")
    return {"status": "ok"}


@api.get("/breakouts/thresholds")
async def breakout_thresholds():
    return await db.bo_thresholds.find_one({}, {"_id": 0}, sort=[("at", -1)])


@api.post("/breakouts/thresholds/run")
async def breakout_thresholds_run(bg: BackgroundTasks):
    if bo.status().get("thr_running") or bo.status().get("rebuilding"):
        raise HTTPException(409, "сравнение или пересчёт уже идёт")
    bo._state["thr_running"] = True
    bg.add_task(bo.compare_thresholds)
    return {"status": "started"}


@api.post("/breakouts/rebuild")
async def breakout_rebuild(bg: BackgroundTasks, bars: int = Query(3000, ge=200, le=5000)):
    if bo.status().get("rebuilding") or bo.status().get("thr_running"):
        raise HTTPException(409, "пересчёт истории или сравнение порогов уже идёт")
    try:
        await execcost.filter_broker((await bo.config())["symbols"])
    except ValueError as e:
        raise HTTPException(409, str(e))
    bo._state["rebuilding"] = True
    bo._state.update(rb_done=0, rb_total=0)
    bg.add_task(bo.rebuild, bars)
    return {"status": "started"}


@api.post("/breakouts/scan")
async def breakout_scan(bg: BackgroundTasks):
    if bo.status().get("running") or bo._lock.locked():
        raise HTTPException(409, "сканирование уже идёт")
    bo._state["running"] = True
    bg.add_task(bo.scan, "manual")
    return {"status": "started"}


@api.get("/breakouts/{bid}/chart.png")
async def breakout_chart(bid: str, stage: Literal["break", "fvg"] = "break", hd: bool = False, mt5: Optional[str] = None, download: bool = False):
    ev = await db.breakouts.find_one({"id": bid}, {"_id": 0})
    if not ev:
        raise HTTPException(404, "нет такого пробоя")
    try:
        h4, d, w = await bo._candles(ev["symbol"], int((time.time() - ev["bar_t"]) / 86400 * 30 / 7) + 150)
    except CandlesUnavailable as e:
        raise HTTPException(503, str(e))
    img = await asyncio.to_thread(render_breakout, ev["symbol"], ev["name"], h4, d, w, ev, ev.get("fvg") if stage == "fvg" else None, hd,
                                    await mt5report.match_for(mt5, bid) if mt5 else None)
    fn = f"{ev['name']}_{datetime.fromtimestamp(ev['bar_t'], timezone.utc):%Y%m%d_%H%M}{'_mt5' if mt5 else ''}.png".replace(" ", "_")
    hdr = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fn)}"} if download else {}
    return Response(img, media_type="image/png", headers=hdr)


@api.get("/breakouts/item/{bid}/mt5")
async def breakout_item_mt5(bid: str, rid: str = Query(...)):
    m = await mt5report.match_for(rid, bid)
    if m is None:
        raise HTTPException(404, "отчёт не найден")
    return m


@api.post("/engine/scan")
async def engine_scan_now(bg: BackgroundTasks):
    bg.add_task(engine_scan, "manual")
    return {"status": "started"}


@api.post("/backtest/run")
async def backtest_run(bg: BackgroundTasks, bars: int = Query(3000, ge=500, le=5000)):
    if bt.running():
        raise HTTPException(409, "бэктест уже идёт")
    try:
        await execcost.filter_broker((await get_settings())["pairs"])
    except ValueError as e:
        raise HTTPException(409, str(e))
    bg.add_task(bt.run, bars)
    return {"status": "started"}


@api.get("/backtest/status")
async def backtest_status():
    last = await db.backtest_runs.find_one({}, {"_id": 0}, sort=[("started", -1)])
    if last and last["status"] == "running" and not bt.running():
        last |= {"status": "failed", "error": "прерван — сервер перезапускался, запустите бэктест заново"}
        await db.backtest_runs.update_one({"run_id": last["run_id"]}, {"$set": {"status": "failed", "error": last["error"]}})
    return {"running": bt.running(), "last": last, "trades": await db.trades.count_documents({"origin": "engine_bt"})}


class ManualTrade(BaseModel):
    symbol: str
    direction: Literal["long", "short"]
    entry: float
    sl: float
    tp: float
    bar_time: int
    risk_pct: Optional[float] = None
    note: Optional[str] = None


@api.post("/trades/manual")
async def manual_trade(m: ManualTrade):
    sign = 1 if m.direction == "long" else -1
    if (m.entry - m.sl) * sign <= 0 or (m.tp - m.entry) * sign <= 0:
        raise HTTPException(422, "стоп и тейк должны быть по разные стороны от входа")
    s = await get_settings()
    sym = norm_symbol(m.symbol)
    ctx = await market_context(sym)
    t = {
        "id": new_id(), "key": f"manual|{sym}|{m.bar_time}|{new_id()[:8]}", "symbol": sym, "strategy": "MAN",
        "direction": m.direction, "order_type": "market", "entry": m.entry, "sl": m.sl, "tp": m.tp,
        "rr": round(abs(m.tp - m.entry) / abs(m.entry - m.sl), 3), "risk_pct": m.risk_pct or s["default_risk_pct"],
        "phase": ctx["phase"]["phase"], "phase_bias": ctx["phase"]["bias"], "spread": 0, "target_type": "fixed", "tight": False,
        "checklist": {}, "source": "manual", "origin": "manual", "setup_bar": m.bar_time * 1000,
        "setup_time": datetime.fromtimestamp(m.bar_time, timezone.utc).isoformat(), "created_at": now_iso(),
        "status": "open", "be": False, "result_r": None, "events": [{"event": "manual_open", "time": now_iso()}],
        "user_decision": "took", "user_result_r": None, "user_note": m.note, "charts_status": "none", "tg_message_id": None,
    }
    await db.trades.insert_one(dict(t))
    h4, _ = await get_candles(sym, "H4", 500)
    P = {**DEFAULT_ENGINE, **s.get("engine", {})}
    await engine_manage(t, h4, P, s["limit_cancel_bars"])
    return await get_trade(t["id"])


@api.get("/engine/status")
async def engine_status():
    s = await get_settings()
    last = await db.engine_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])
    return {"signal_source": s["signal_source"], "params": {**DEFAULT_ENGINE, **s.get("engine", {}),
            "enabled": {**DEFAULT_ENGINE["enabled"], **s.get("engine", {}).get("enabled", {})}}, "last_run": last}


@api.get("/live-bar/{symbol}")
async def live(symbol: str, tf: Literal["H4", "D", "W"] = "H4"):
    s = await get_settings()
    tv = False
    if s["candle_source"] == "mt5":
        b = await mt5feed.live(norm_symbol(symbol), tf)
        if not b and symbol.upper().startswith("MT5:"):
            return {"bar": None}
        tv = not b
    elif s["candle_source"] != "tradingview":
        return {"bar": None}
    if s["candle_source"] != "mt5" or tv:
        try:
            b = await live_bar(instruments.tv(symbol.upper()) if ":" in symbol or symbol.upper() in instruments.TV else norm_symbol(symbol), tf, s["tv_exchange"])
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, str(e))
    return {"bar": b and {"time": b["t"], "open": b["o"], "high": b["h"], "low": b["l"], "close": b["c"], **({"tv": True} if tv and s["candle_source"] == "mt5" else {})}}


@api.get("/report/daily/preview")
async def report_preview():
    text, data = await build_daily_report()
    return {"text": text, **data}


@api.post("/report/daily/send")
async def report_send():
    text, mid = await send_daily_report()
    return {"sent": bool(mid), "message_id": mid, "text": text}


@api.post("/telegram/test")
async def telegram_test():
    s = await get_settings()
    if not s["telegram_chat_id"]:
        raise HTTPException(400, "Не задан chat_id")
    try:
        mid = await tg.send_text(s["telegram_chat_id"], "<b>FVG Trader</b>\nТестовое сообщение ✓")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, str(e))
    return {"ok": True, "message_id": mid}


@api.get("/candles/test")
async def candles_test(symbol: str = "EURUSD"):
    from candles import get_candles
    try:
        c, src = await get_candles(norm_symbol(symbol), "H4", 10)
    except CandlesUnavailable as e:
        raise HTTPException(502, str(e))
    return {"source": src, "last": c[-1] if c else None}


class DemoSignal(BaseModel):
    symbol: str = "EURUSD"
    strategy: Literal["S1", "S2", "S3", "R-C", "R-A"] = "S1"


CHECKS = {
    "S1": ["Снят W фрактал", "H4 FVG сформирован", "Стоп за H4 фракталом", "Фаза = коррекция"],
    "S2": ["D закрылась телом за D FVG", "H4 FVG в сторону тренда", "Тейк до W FVG ≥ 2R", "Спред в норме"],
    "S3": ["Тренд W", "H4 FVG", "Нет D FVG в 0.8–1.2R", "Цель W фрактал ≥ 2R"],
    "R-C": ["Боковик подтверждён", "Девиация границы H4", "Возврат телом в диапазон", "Перезаход не использован"],
    "R-A": ["Боковик подтверждён", "Девиация границы H4", "Вход на девиации", "Перезаход не использован"],
}


@api.post("/demo/signal")
async def demo_signal(d: DemoSignal):
    sym = norm_symbol(d.symbol)
    try:
        ctx = await market_context(sym)
    except CandlesUnavailable as e:
        raise HTTPException(503, str(e))
    ph = ctx["phase"]
    direction = "short" if ph["bias"] == "down" else ("long" if ph["bias"] == "up" else random.choice(["long", "short"]))
    sign = 1 if direction == "long" else -1
    entry = ctx["price"]
    risk = ctx["atr_h4"] * 1.2
    sl = entry - sign * risk
    frac = ctx["frac_up"] if direction == "long" else ctx["frac_down"]
    frac_r = abs(frac["price"] - entry) / risk if frac else None
    tight = bool(frac_r and frac_r < 2)
    rr = 2.0 if d.strategy in ("S1", "S2") else (2.0 if tight else 3.0)
    tp = entry + sign * risk * rr
    bar = int(datetime.now(timezone.utc).timestamp() // 14400 * 14400 * 1000) + random.randint(1, 9999)
    checks = {k: random.random() > 0.15 for k in CHECKS[d.strategy]}
    return await process_event({
        "symbol": sym, "strategy": d.strategy, "event": "setup", "bar_time": bar, "direction": direction,
        "order_type": "market" if d.strategy in ("S1", "R-A") else "limit", "entry": entry, "sl": sl, "tp": tp, "rr": rr,
        "phase": ph["phase"] if ph["phase"] != "undefined" else "range", "phase_bias": ph["bias"],
        "spread": 1.2 * (0.01 if sym.endswith("JPY") else 0.0001), "target_type": "fractal" if d.strategy == "S3" and frac else "fixed",
        "tight": tight, "checklist": checks, "source": "demo",
    })


@api.post("/demo/history")
async def demo_history(n: int = Query(400, le=3000)):
    rnd = random.Random()
    now = datetime.now(timezone.utc)
    docs = []
    wr = {"S1": 0.42, "S2": 0.38, "S3": 0.33, "R-C": 0.5, "R-A": 0.44}
    for _ in range(n):
        st = rnd.choice(STRATEGIES)
        sym = rnd.choice(PAIRS)
        tgt = "fractal" if st == "S3" and rnd.random() < 0.7 else "fixed"
        rr = 3.0 if st == "S3" and rnd.random() < 0.6 else 2.0
        win = rnd.random() < wr[st]
        res = rr if win else (0.0 if rnd.random() < 0.12 else -1.0)
        t = now - timedelta(hours=rnd.randint(4, 24 * 365))
        docs.append({
            "id": new_id(), "key": f"{sym}|{st}|demo-{new_id()}", "symbol": sym, "strategy": st,
            "direction": rnd.choice(["long", "short"]), "order_type": "limit", "entry": 1.0, "sl": 0.99, "tp": 1.0 + 0.01 * rr,
            "rr": rr, "risk_pct": 1.0, "phase": "range" if st.startswith("R") else rnd.choice(["trend", "correction"]),
            "phase_bias": None, "spread": 0, "target_type": tgt, "tight": rr == 2.0 and st == "S3", "checklist": {},
            "source": "demo", "setup_bar": 0, "setup_time": t.isoformat(), "closed_time": (t + timedelta(hours=rnd.randint(8, 96))).isoformat(),
            "status": "closed", "be": res == 0.0, "result_r": res, "outcome": "tp" if win else "sl", "events": [],
            "user_decision": rnd.choice([None, None, "took", "skipped"]), "user_result_r": None,
            "charts_status": "none", "tg_message_id": None, "created_at": now_iso(),
        })
    await db.trades.insert_many(docs)
    return {"inserted": len(docs)}


@api.get("/events")
async def events(limit: int = Query(50, le=500)):
    return await db.events.find({}, {"_id": 0}).sort("received_at", -1).to_list(limit)


@api.get("/pine", response_class=PlainTextResponse)
async def pine():
    return (ROOT / "pine" / "fvg_trader.pine").read_text(encoding="utf-8")


class VisionPatch(BaseModel):
    on: Optional[bool] = None
    pairs: Optional[List[str]] = None
    mode: Optional[Literal["block", "mark"]] = None


class ThrBody(BaseModel):
    thr: float


@api.get("/vision/state")
async def vision_state():
    return await vision.state()


@api.post("/vision/train/{kind}")
async def vision_train(kind: Literal["main", "bo"], bg: BackgroundTasks):
    if vision._state["running"]:
        raise HTTPException(409, "обучение уже идёт")
    vision._state.update(running=True, kind=kind, stage="запуск")
    async def go():
        vision._state["running"] = False
        await vision.train()
        await boe.reapply()
    asyncio.create_task(go())
    return {"status": "started"}


class ArchBody(BaseModel):
    arch: Literal["cnn", "resnet"]


@api.post("/vision/train-resnet")
async def vision_train_resnet(bg: BackgroundTasks):
    import vision_resnet as vr
    if not vr.trainable():
        raise HTTPException(422, "обучение ResNet доступно только в предпросмотре — обученная модель переносится на сервер при публикации")
    if vision._state["running"]:
        raise HTTPException(409, "обучение уже идёт")
    vision._state.update(running=True, kind="resnet", stage="запуск")

    async def go():
        vision._state["running"] = False
        await vision.train_resnet()
        await boe.reapply()
    asyncio.create_task(go())
    return {"status": "started"}


@api.put("/vision/arch")
async def vision_arch(body: ArchBody):
    import vision_resnet as vr
    if body.arch == "resnet" and not vr.OUT.exists():
        raise HTTPException(422, "ResNet-18 ещё не обучена")
    return {"arch": await vision.set_arch(body.arch)}


@api.put("/vision/mode/{kind}")
async def vision_mode(kind: Literal["main", "bo"], body: VisionPatch):
    return await vision.set_config(kind, mode=body.mode)


@api.put("/vision/{kind}")
async def vision_set(kind: Literal["main", "bo"], body: VisionPatch):
    return await vision.set_config(kind, body.on, [p.strip().upper() for p in body.pairs] if body.pairs is not None else None, body.mode)


@api.put("/vision/thr/{kind}")
async def vision_thr(kind: Literal["main", "bo"], body: ThrBody):
    return await vision.set_thr(kind, body.thr)


@api.post("/vision/rescore-resnet")
async def vision_rescore():
    import vision_resnet as vr
    if vision._state["running"]:
        raise HTTPException(409, "обучение уже идёт")
    if not vr.OUT.exists():
        raise HTTPException(422, "ResNet-18 ещё не обучена")
    vision._state.update(running=True, kind="resnet", stage="запуск")

    async def go():
        vision._state["running"] = False
        await vision.train_resnet(retrain=False)
    asyncio.create_task(go())
    return {"status": "started"}


@api.get("/vision/example/{kind}/{i}")
async def vision_example(kind: Literal["main", "bo"], i: int, arch: Optional[Literal["cnn", "resnet"]] = None):
    png = await vision.example_png(kind, i, arch)
    if not png:
        raise HTTPException(404, "нет примера")
    return Response(png, media_type="image/png")


class GroupToggle(BaseModel):
    on: bool


@api.get("/instruments")
async def instruments_state():
    s, cfg = await get_settings(), await bo.config()
    return {"groups": instruments.public(), "main": s["groups"], "bo": cfg["groups"], "backtest_running": bt.running(), "bo_rebuilding": bo._state.get("rebuilding", False)}


@api.put("/instruments/{scope}/{group}")
async def instruments_toggle(scope: Literal["main", "bo"], group: Literal["indices", "stocks", "commodities"], body: GroupToggle, bg: BackgroundTasks):
    if scope == "main":
        s = await get_settings()
        await save_settings({"groups": {**s["groups"], group: body.on}})
        syms = list(instruments.GROUPS[group]["items"])
        if body.on and not bt.running() and not await db.trades.find_one({"origin": "engine_bt", "symbol": {"$in": syms}}, {"_id": 1}):
            bg.add_task(bt.run, 3000, syms)
    else:
        cfg = await bo.config()
        await bo.save_config({"groups": {**cfg["groups"], group: body.on}}, reason=f"группа {instruments.GROUPS[group]['name']}: {'вкл' if body.on else 'выкл'}")
        syms = [v[0] for v in instruments.GROUPS[group]["items"].values()]
        if body.on and not await db.breakouts.find_one({"symbol": {"$in": syms}, "backfill": True}, {"_id": 1}):
            bg.add_task(bo.rebuild, 3000, syms)
    return await instruments_state()


async def _token_user(kind, token):
    """External callers (MT5 EA, sync peers) are identified by their per-user token; unknown tokens fall back to the admin data."""
    u = await tenant.user_by_token(kind, token)
    if u:
        tenant.current.set(tenant.ctx(u))


@api.get("/ea/poll")
async def ea_poll(token: str, account: str = "", balance: float = 0, equity: float = 0, open_oids: str = "", dd: int = 0,
                  ver: int = 0, mode: str = "", algo: int = -1, cur: str = "", server: str = "", company: str = "", lev: int = 0, err: str = "",
                  open_pos: Optional[str] = None, open_ord: Optional[str] = None, off: int = 0, ferr: str = "",
                  mc: Optional[float] = None, so: Optional[float] = None, somode: int = -1, margin: Optional[float] = None, pm: str = "", pp: str = ""):
    info = {"ver": ver, "mode": mode, "algo": algo, "currency": cur, "server": server, "company": company, "leverage": lev, "ea_error": err[:300], "off": off,
            "feed_err": ferr[:300], **({"mc_level": mc, "so_level": so, "so_mode": somode, "margin_used": margin} if mc is not None else {})}
    if ver >= 5:
        info["pm"] = {a: float(b) for a, _, b in (x.partition(":") for x in pm.split(",") if ":" in x) if b.replace(".", "", 1).isdigit()}
    if ver >= 7:
        info["pp"] = {a: float(b) for a, _, b in (x.partition(":") for x in pp.split(",") if ":" in x) if b.lstrip("-").replace(".", "", 1).isdigit()}
    await _token_user("ea", token)
    txt = await autotrade.poll(token, account, balance, equity, open_oids, dd, info, open_pos, open_ord)
    if txt is None:
        raise HTTPException(403, "bad token")
    if ver >= mt5feed.EA_FEED_VER:
        txt += "".join(x + "\n" for x in await mt5feed.lines(off))
    return PlainTextResponse(txt)


async def _ea_auth(token):
    await _token_user("ea", token)
    if not token or token != (await autotrade.config())["token"]:
        raise HTTPException(403, "bad token")


@api.post("/ea/candles")
async def ea_candles(request: Request, token: str, off: int = 0):
    await _ea_auth(token)
    n = await mt5feed.ingest_candles((await request.body()).decode("utf-8", "ignore"), off)
    return PlainTextResponse(f"OK {n}\n")


@api.post("/ea/symbols")
async def ea_symbols(request: Request, token: str, reset: int = 0, last: int = 0):
    await _ea_auth(token)
    n = await mt5feed.ingest_symbols((await request.body()).decode("utf-8", "ignore"), bool(reset), bool(last))
    return PlainTextResponse(f"OK {n}\n")


@api.get("/mt5/feed")
async def mt5_feed_status():
    return await mt5feed.status()


@api.get("/mt5/symbols")
async def mt5_symbols(q: str = "", cat: str = "", offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=300)):
    return await mt5feed.symbols(q, cat, offset, limit)


class Mt5Instrument(BaseModel):
    id: str = Field(min_length=2, max_length=60)
    scope: Literal["main", "bo"]
    on: bool


@api.post("/mt5/instruments")
async def mt5_instrument(body: Mt5Instrument):
    try:
        return await mt5feed.set_instrument(norm_symbol(body.id), body.scope, body.on)
    except ValueError as e:
        raise HTTPException(409, str(e))


class ExecCosts(BaseModel):
    enabled: Optional[bool] = None
    commission: Optional[float] = Field(None, ge=0, le=10000)
    swap: Optional[bool] = None
    deposit: Optional[float] = Field(None, gt=0, le=1e9)
    risk_pct: Optional[float] = Field(None, gt=0, le=10)
    delay_s: Optional[float] = Field(None, ge=0, le=3600)
    broker_only: Optional[bool] = None


class VStratCfg(BaseModel):
    buf_pct: Optional[float] = Field(None, ge=0, le=300)
    tp_mult: Optional[float] = Field(None, gt=0, le=10)


@api.get("/vstrat")
async def vstrat_status():
    return await vstrat.status()


@api.get("/vstrat/report/{i}")
async def vstrat_report(i: int):
    rep = await vstrat.report(i) if i in (1, 2) else None
    if not rep:
        raise HTTPException(404, "отчёта ещё нет — нажмите «Пересчитать»")
    return {**rep, "compound": await money_mod.compound_on()}


class CompoundBody(BaseModel):
    on: bool


@api.get("/money/basis")
async def money_basis():
    return await money_mod.basis()


@api.put("/money/compound")
async def money_compound(body: CompoundBody):
    await money_mod.set_compound(body.on)
    return await money_mod.basis()


@api.put("/vstrat/config")
async def vstrat_config(body: VStratCfg):
    return await vstrat.save(body.model_dump(exclude_none=True))


@api.post("/vstrat/run")
async def vstrat_run(bg: BackgroundTasks):
    if vstrat._task["running"]:
        raise HTTPException(409, "расчёт уже идёт")
    vstrat._task.update(running=True, stage="запуск")
    bg.add_task(vstrat.run)
    return {"status": "started"}


@api.get("/exec-costs")
async def exec_costs():
    meta = await db.mt5_feed.find_one({"_id": "meta"}, {"_id": 0, "count": 1, "server": 1, "company": 1}) or {}
    return {**(await execcost.config()), "broker": meta}


@api.put("/exec-costs")
async def exec_costs_save(body: ExecCosts):
    return await execcost.save(body.model_dump(exclude_none=True))


@api.post("/ea/report")
async def ea_report(request: Request):
    f = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "ignore")).items()}
    await _token_user("ea", f.get("token", ""))
    num = lambda k: float(f.get(k) or 0)  # noqa: E731
    ok = await autotrade.report(f.get("token", ""), f.get("oid", ""), f.get("status", ""), f.get("ticket", ""),
                                num("price"), num("lots"), f.get("note", ""), num("profit"), num("open"), f.get("reason", ""), f.get("deal", ""))
    if not ok:
        raise HTTPException(403, "bad token")
    return PlainTextResponse("OK")


class GridCfg(BaseModel):
    first_pct: float = Field(..., ge=5, le=100)
    first_at: float = Field(..., ge=10, le=100)
    steps: int = Field(..., ge=1, le=10)
    far: float = Field(..., ge=10, le=300)
    be: bool = True
    trail: bool = False
    trail_r: float = Field(1.0, ge=0.25, le=5)
    rr_on: bool = False
    rr_max: float = Field(2.1, ge=0.3, le=50)
    range_only: bool = False

    @model_validator(mode="after")
    def _far(self):
        if self.far < self.first_at:
            raise ValueError("дальняя цель должна быть не ближе первого уровня")
        return self


class AutoCfg(BaseModel):
    enabled: Optional[bool] = None
    grid: Optional[bool] = None
    grid_rec: Optional[bool] = None
    grid_cfg: Optional[GridCfg] = None
    grid_oos: Optional[bool] = None
    grid_auto: Optional[bool] = None
    wtp: Optional[bool] = None
    wtp_strats: Optional[list[Literal["S1", "S2", "S3", "R-A", "R-C", "BO"]]] = None
    full_auto: Optional[bool] = None
    risk_pct: Optional[float] = Field(None, gt=0, le=5)
    max_open: Optional[int] = Field(None, ge=1, le=50)
    daily_loss_pct: Optional[float] = Field(None, gt=0, le=50)
    sources: Optional[dict] = None
    suffix: Optional[str] = None
    symbol_map: Optional[dict] = None
    demo_ok: Optional[bool] = None
    daily_summary: Optional[bool] = None
    executor: Optional[Literal["mt5", "bybit"]] = None
    alerts: Optional[bool] = None
    one_per_pair: Optional[bool] = None
    broker_only: Optional[bool] = None
    pair_mode: Optional[Literal["block", "reverse"]] = None
    skip_alerts: Optional[bool] = None


class BybitCfg(BaseModel):
    key_env: Optional[Literal["demo", "real"]] = None
    key: Optional[str] = None
    secret: Optional[str] = None
    proxy: Optional[str] = None
    margin: Optional[Literal["cross", "isolated"]] = None
    leverage: Optional[float] = Field(None, ge=1, le=100)


@api.get("/autotrade/state")
async def autotrade_state():
    return await autotrade.state()


@api.get("/autotrade/guard")
async def autotrade_guard():
    import live_guard
    return await live_guard.status()


@api.get("/autotrade/grid")
async def autotrade_grid():
    import grid
    import gridopt
    c = await autotrade.config()
    await grid.ensure(c)
    await gridopt.maybe_auto(c)
    g = (await atsim.run())["grid"]
    gc = grid.params(c)
    ver = int(((await db.ea_state.find_one({"_id": "ea"}, {"ver": 1})) or {}).get("ver") or 0)
    default = grid.plan(gc) == grid.plan(grid.DEFAULT) and gc["be"] and not gc["trail"]
    return {**g, "on": bool(c.get("grid")), "rec_only": bool(c.get("grid_rec")), "job": grid.job(), "executor": c["executor"],
            "cfg": gc, "plan": [{"at": round(f * 100, 2), "pct": round(w * 100, 2)} for f, w in grid.plan(gc)], "trails": grid.TRAILS,
            "keys": c.get("grid_keys") or [], "trail_map": c.get("trail_map") or {}, "auto": bool(c.get("grid_auto")),
            "ea_ver": ver, "ea_ok": ver >= (autotrade.GRID_VER if default else autotrade.GRID2_VER), "ea_need": autotrade.GRID_VER if default else autotrade.GRID2_VER}


@api.get("/tuner")
async def tuner_state():
    import tuner
    return await tuner.state()


class TunerRun(BaseModel):
    engine: bool = False


@api.post("/tuner/run")
async def tuner_run(body: TunerRun):
    """Автонастройщик: hypotheses checked on the backtest (first half chosen, second half must hold)."""
    import tuner
    return {"started": tuner.start(body.engine)}


@api.post("/tuner/stop")
async def tuner_stop():
    import tuner
    tuner.stop()
    return {"ok": True}


@api.post("/tuner/apply/{vid}")
async def tuner_apply(vid: str):
    import tuner
    if vid not in tuner.VARIANTS:
        raise HTTPException(422, "неизвестный вариант — запустите подбор заново")
    if tuner.running():
        raise HTTPException(409, "дождитесь окончания подбора")
    r = await tuner.apply(vid)
    if not r:
        raise HTTPException(404, "результата подбора нет")
    return r


@api.get("/autotrade/grid/auto")
async def autotrade_grid_auto():
    import gridopt
    return {**await gridopt.state(), "on": bool((await autotrade.config()).get("grid_auto"))}


@api.post("/autotrade/grid/auto/run")
async def autotrade_grid_auto_run():
    """«Подобрать сейчас»: picks and applies the grid settings for the maximum total R."""
    import gridopt
    return {"started": gridopt.start(True)}


@api.post("/autotrade/grid/auto/accept/{idea_id}")
async def autotrade_grid_auto_accept(idea_id: str):
    import gridopt
    idea = await gridopt.accept(idea_id)
    if not idea:
        raise HTTPException(404, "предложение не найдено")
    return idea


@api.get("/autotrade/wtp")
async def autotrade_wtp():
    c = await autotrade.config()
    return {**(await atsim.run())["wtp"], "on": bool(c.get("wtp")), "strats": c.get("wtp_strats")}


class GridApply(BaseModel):
    keys: list[str] = Field(..., max_length=2000)
    on: bool = True


@api.post("/autotrade/grid/apply")
async def autotrade_grid_apply(body: GridApply):
    """Chosen pair × strategy combos for «Только выбранные связки»; switching one on also applies its best trailing distance."""
    c = await autotrade.config()
    if c.get("grid_auto"):
        raise HTTPException(409, "включён режим «Авто» — связки он подбирает сам")
    rows = {r["key"]: r for r in (await atsim.run())["grid"]["rows"]}
    keys = [k for k in dict.fromkeys(body.keys) if k in rows or not body.on]
    cur, tmap = list(c.get("grid_keys") or []), dict(c.get("trail_map") or {})
    if body.on:
        cur += [k for k in keys if k not in cur]
        for k in keys:
            if rows[k]["trail"]:
                tmap[k] = rows[k]["trail"]
            else:
                tmap.pop(k, None)
    else:
        cur = [k for k in cur if k not in keys]
        for k in keys:
            tmap.pop(k, None)
    await autotrade.save({"grid_keys": cur, "trail_map": tmap})
    return {"changed": len(keys), "keys": cur}


@api.post("/autotrade/grid/oos-drop")
async def autotrade_grid_oos_drop():
    """Removes the grid from chosen combos where it lost R on the second half of the backtest."""
    if (await autotrade.config()).get("grid_auto"):
        raise HTTPException(409, "включён режим «Авто» — связки он подбирает сам")
    g = (await atsim.run())["grid"]
    if not g.get("oos"):
        raise HTTPException(409, "включите «Проверка на новых данных»")
    bad = {r["key"] for r in g["rows"] if r.get("gain2_r") is not None and r["gain2_r"] < 0}
    c = await autotrade.config()
    cur = (c.get("grid_keys") or []) if c.get("grid_rec") else [r["key"] for r in g["rows"]]
    keep = [k for k in cur if k not in bad]
    await autotrade.save({"grid_keys": keep, "grid_rec": True})
    return {"removed": [k for k in cur if k in bad], "keys": keep}


@api.put("/autotrade/config")
async def autotrade_cfg(body: AutoCfg):
    from grid import params as grid_params
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    blocked = await autotrade.switch_blocked(patch.get("executor"))
    if blocked:
        raise HTTPException(409, blocked)
    if patch.get("executor"):
        await autotrade.drop_confirm(patch["executor"])
    cur = await autotrade.config()
    rerun = False
    if cur.get("grid_auto") and patch.get("grid_auto") is not False:
        if "grid_rec" in patch:
            raise HTTPException(409, "включён режим «Авто» — связки и уровни сетки он подбирает сам")
        if "grid_cfg" in patch:
            old = {k: v for k, v in grid_params(cur).items() if k != "range_only"}
            new = {k: v for k, v in patch["grid_cfg"].items() if k != "range_only"}
            if any(old.get(k) != v and not (isinstance(v, float) and isinstance(old.get(k), (int, float)) and abs(old[k] - v) < 1e-9) for k, v in new.items()):
                raise HTTPException(409, "включён режим «Авто» — уровни сетки он подбирает сам")
            rerun = True
    c = await autotrade.save(patch)
    if patch.get("grid_auto") or rerun or (cur.get("grid_auto") and "wtp" in patch or cur.get("grid_auto") and "wtp_strats" in patch):
        import gridopt
        gridopt.start(True)
    return c


@api.post("/autotrade/halt")
async def autotrade_halt(body: GroupToggle):
    return await autotrade.halt(body.on)


@api.post("/autotrade/token")
async def autotrade_token():
    import secrets
    return await autotrade.save({"token": secrets.token_urlsafe(18)})


@api.post("/autotrade/cancel/{oid}")
async def autotrade_cancel(oid: str):
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0})
    if not o:
        raise HTTPException(404, "нет ордера")
    await autotrade.app_exit(o["source"], o["ref"], "close", "закрыто вручную из приложения")
    return {"ok": True}


class CloseBody(BaseModel):
    share: Literal[25, 50, 75, 100] = 100


@api.post("/autotrade/close/{oid}")
async def autotrade_close(oid: str, body: CloseBody):
    err = await autotrade.manual_close(oid, body.share)
    if err:
        raise HTTPException(409, err)
    return {"ok": True, "share": body.share}


TRADE_GROUP_Q = {"open": {"status": "open"}, "pending": {"status": "pending"}, "closed": {"status": "closed"}, "cancelled": {"status": "cancelled"},
                 "skipped_risk": {"status": "skipped_risk"}}


@api.get("/trade-groups")
async def trades_groups(status: Literal["open", "pending", "closed", "cancelled", "skipped_risk", "charts"], limit: int = Query(1500, le=5000)):
    """Live trades of one dashboard counter grouped by instrument type, with strategies inside each group."""
    import tagdrill
    q = {"charts_status": "pending"} if status == "charts" else {**TRADE_GROUP_Q[status], "source": {"$ne": "backtest"}}
    total = await db.trades.count_documents(q)
    rows = await db.trades.find(q, {"_id": 0, "events": 0, "checklist": 0, "analysis": 0, "charts": 0, "close_review": 0}).sort("setup_time", -1).to_list(limit)
    by = {}
    for t in rows:
        by.setdefault(tagdrill.kind_of(t["symbol"]), []).append(t)
    out = []
    for k, ts in sorted(by.items(), key=lambda x: -len(x[1])):
        st = {}
        for t in ts:
            st.setdefault(t["strategy"], []).append(t.get("result_r"))
        rs = [t["result_r"] for t in ts if t.get("result_r") is not None]
        out.append({"key": k, "name": tagdrill.KIND[k], "n": len(ts), "pct": round(len(ts) / len(rows) * 100, 1), "total_r": round(sum(rs), 2) if rs else None,
                    "strategies": [{"key": s, "name": tagdrill.STRATEGY_NAMES.get(s, s), "n": len(v), "total_r": round(sum(x for x in v if x is not None), 2)}
                                   for s, v in sorted(st.items(), key=lambda x: -len(x[1]))], "trades": ts})
    return {"status": status, "total": total, "shown": len(rows), "groups": out}


class TestOrder(BaseModel):
    symbol: str = "EURUSD"


@api.post("/autotrade/test")
async def autotrade_test(body: TestOrder):
    """Safe pending BUY LIMIT 3% below price to verify the bridge on a demo account (works before autotrading is enabled)."""
    c = await autotrade.config()
    if c["halted"]:
        raise HTTPException(422, "включён «Стоп всё» — сначала нажмите «Возобновить»")
    sym = norm_symbol(body.symbol.strip())
    if not sym:
        raise HTTPException(422, "укажите инструмент, например EURUSD")
    try:
        h4, _ = await get_candles(sym, "H4", 50)
        px = h4[-1]["c"]
    except Exception:  # noqa: BLE001
        raise HTTPException(422, f"инструмент «{sym}» не найден в котировках приложения — укажите его как в приложении (EURUSD, XAUUSD, US500)")
    if c.get("broker_only") and c["executor"] == "mt5" and await mt5map.known() and not await mt5map.resolve(sym):
        raise HTTPException(409, f"символа {sym} нет у брокера MT5 (включено «Только символы брокера») — выберите другой")
    o = await autotrade._enqueue("test", new_id(), sym, f"ТЕСТ {sym}", "long", "limit", px * 0.97, px * 0.96, px * 0.99, 0, "test")
    if not o:
        raise HTTPException(422, f"не поставлено: уже {c['max_open']} активных ордеров (лимит «Макс. открытых»)")
    return o


@api.put("/autotrade/bybit")
async def autotrade_bybit_cfg(body: BybitCfg):
    d = body.model_dump()
    if d.get("proxy") and not d["proxy"].startswith(("http://", "https://", "socks5://")) and "***" not in d["proxy"]:
        raise HTTPException(422, "адрес прокси вида http://логин:пароль@IP:порт")
    c = await bybit_exec.save({k: (v.strip() if isinstance(v, str) else v) for k, v in d.items()})
    return bybit_exec.public(c)


@api.post("/autotrade/bybit/check")
async def autotrade_bybit_check():
    return await bybit_exec.check()


@api.post("/autotrade/bybit/diag")
async def autotrade_bybit_diag():
    return await bybit_diag.run()


class BybitEnv(BaseModel):
    env: Literal["demo", "real"]
    confirm: str = ""


@api.post("/autotrade/bybit/env")
async def autotrade_bybit_env(body: BybitEnv):
    try:
        return bybit_exec.public(await bybit_exec.set_env(body.env, body.confirm))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


class ConfirmOrder(BaseModel):
    ok: bool


@api.post("/autotrade/confirm/{oid}")
async def autotrade_confirm(oid: str, body: ConfirmOrder):
    if not await bybit_exec.confirm(oid, body.ok):
        raise HTTPException(404, "ордер не ждёт подтверждения")
    return {"ok": True}


@api.post("/backtest/etf/run")
async def etf_run():
    if etf_compare.running():
        raise HTTPException(409, "сравнение уже идёт")
    asyncio.create_task(etf_compare.run())
    return {"ok": True}


@api.get("/backtest/etf")
async def etf_last():
    return {"running": etf_compare.running(), "last": await db.etf_compare.find_one({"_id": "last"}, {"_id": 0})}


@api.get("/autotrade/daily")
async def autotrade_daily():
    return {"text": await autotrade.daily_text()}


@api.post("/autotrade/daily/send")
async def autotrade_daily_send():
    res = await autotrade.send_daily(force=True)
    if not res:
        raise HTTPException(422, "сводки нет: автоторговля выключена и за сегодня нет ордеров")
    if not res["message_id"]:
        raise HTTPException(502, "Telegram не принял сообщение — проверьте настройки Telegram")
    return res


@api.get("/autotrade/ea.mq5")
async def autotrade_ea(url: str):
    c = await autotrade.config()
    src = (ROOT / "mql5" / "FVG_MT5_Bridge.mq5").read_text(encoding="utf-8")
    u = urlparse(url)
    src = src.replace("{{URL}}", url.rstrip("/")).replace("{{TOKEN}}", c["token"]).replace("{{HOST}}", f"{u.scheme}://{u.netloc}")
    return Response(b"\xef\xbb\xbf" + src.encode("utf-8"), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="FVG_MT5_Bridge.mq5"'})


class AskBody(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    session_id: Optional[str] = None
    page: Optional[str] = None


@api.get("/assistant/faq")
async def assistant_faq():
    return help_kb.faq_payload()


@api.get("/assistant/sessions")
async def assistant_sessions():
    return await assistant.sessions()


@api.get("/assistant/sessions/{sid}")
async def assistant_session(sid: str):
    return await assistant.history(sid)


@api.delete("/assistant/sessions/{sid}")
async def assistant_session_delete(sid: str):
    await assistant.delete_session(sid)
    return {"ok": True}


@api.post("/assistant/chat")
async def assistant_chat(body: AskBody):
    sid = await assistant.ensure_session(body.session_id, body.text)

    async def gen():
        yield f"event: session\ndata: {json.dumps({'session_id': sid})}\n\n"
        try:
            async for chunk in assistant.stream(sid, body.text, body.page):
                yield f"data: {json.dumps({'t': chunk}, ensure_ascii=False)}\n\n"
        except Exception as e:  # noqa: BLE001
            log.exception("assistant")
            yield f"event: error\ndata: {json.dumps({'error': 'Ассистент временно недоступен: ' + str(e)[:150]}, ensure_ascii=False)}\n\n"
        yield "event: done\ndata: {}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/health")
@api.get("/health")
async def health():
    return {"status": "ok"}


@api.get("/forecast")
async def forecast_get(horizon: Literal["day", "week"] = "day"):
    import forecast
    doc = await db.forecasts.find_one({"horizon": horizon}, {"_id": 0}, sort=[("date", -1)])
    return {"doc": forecast.render(doc), "report": await forecast.report(), "busy": forecast._job["busy"]}


class ForecastRun(BaseModel):
    horizon: Literal["day", "week"] = "day"


@api.post("/forecast/refresh")
async def forecast_refresh(body: ForecastRun):
    import forecast
    if forecast._job["busy"]:
        raise HTTPException(409, "прогноз уже составляется")
    _spawn(forecast.run((body.horizon,), send=False))
    return {"started": True}


class MemoryNote(BaseModel):
    text: str = Field(..., min_length=5, max_length=400)


@api.get("/memory")
async def memory_get():
    import memory
    return await memory.listing()


@api.post("/memory")
async def memory_add(body: MemoryNote):
    import memory
    try:
        d = await memory.remember(body.text, "site")
    except ValueError as e:
        raise HTTPException(400, str(e))
    d["id"] = d.pop("_id")
    return {"item": d}


@api.delete("/memory/{fid}")
async def memory_del(fid: str):
    import memory
    if not await memory.forget(fid):
        raise HTTPException(404, "нет такой записи")
    return {"ok": True}


@api.post("/memory/learn")
async def memory_learn():
    import memory
    return {"n": len(await memory.learn_auto())}


@api.get("/pairrank")
async def pairrank_get():
    import pairrank
    import posodds
    await posodds.ensure()
    return {**await pairrank.get(), "model_job": posodds.job()}


class WatchdogPatch(BaseModel):
    on: Optional[bool] = None
    advice: Optional[bool] = None


@api.get("/watchdog")
async def watchdog_get():
    return await watchdog.status()


@api.put("/watchdog")
async def watchdog_put(body: WatchdogPatch):
    patch = {k: v for k, v in body.dict().items() if v is not None}
    await watchdog.save(patch)
    return await watchdog.status()


@api.post("/watchdog/advice")
async def watchdog_advice():
    doc = await watchdog.advice(force=True)
    if not doc:
        raise HTTPException(409, "советы ИИ выключены в настройках watchdog")
    return doc


@api.get("/datacheck")
async def datacheck_report():
    import datacheck
    return {"bad": await datacheck.audit(fix=False)}


app.include_router(api)
app.include_router(auth.router)
app.include_router(billing.router)
app.include_router(admin.router)
app.include_router(showcase.router)
app.include_router(advisor.router)
app.include_router(poscard.router)
app.include_router(tester_routes.router)
app.include_router(tester_routes.tn)
app.include_router(mt5review.router)
app.add_middleware(auth.AuthMiddleware)
app.add_middleware(CORSMiddleware, allow_credentials=True, allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])


_jobs = set()


def _spawn(coro):
    """Detached job (not tied to the request, so restarts are not held up by long cron work)."""
    t = asyncio.create_task(coro)
    _jobs.add(t)
    t.add_done_callback(_jobs.discard)


async def _init_tenant():
    await boe.seed()
    await tenant.register_token("ea", (await autotrade.config())["token"])
    key = (await get_settings()).get("sync_key")
    if key:
        await tenant.register_token("sync", key)


auth.ON_NEW_USER.append(_init_tenant)


async def _platform_hook():
    """Re-registers the platform bot webhook so Telegram also delivers Stars payment updates (pre_checkout_query)."""
    try:
        info = await tg.webhook_info()
        if info.get("url") and "pre_checkout_query" not in (info.get("allowed_updates") or []):
            await tg.set_webhook(info["url"], os.environ["TELEGRAM_WEBHOOK_SECRET"])
    except Exception as e:  # noqa: BLE001
        log.warning("platform webhook refresh: %s", e)


@app.on_event("startup")
async def startup():
    lift_mongod_fd_limit()
    await auth.seed_admin()
    for u in await tenant.users(active_only=False):
        with tenant.as_user(u):
            await auth.init_user(u)
            await mt5feed.refresh_extras()
    asyncio.create_task(_platform_hook())
    for t in instruments.BYBIT:
        await db.breakouts.update_many({"symbol": t}, {"$set": {"name": bo.label(t)}})
    asyncio.create_task(housekeeping_loop())
    asyncio.create_task(bybit_exec.loop())
    import testnet
    asyncio.create_task(testnet.loop())
    asyncio.create_task(at_alerts.loop())
    asyncio.create_task(twin.loop())
    asyncio.create_task(poscard.loop())
    asyncio.create_task(_datacheck_loop())
    asyncio.create_task(watchdog.loop())


async def _datacheck_loop():
    import datacheck
    await asyncio.sleep(120)
    while True:
        try:
            await datacheck.run_all()
        except Exception as e:  # noqa: BLE001
            log.warning("datacheck: %s", e)
        await asyncio.sleep(3600)
