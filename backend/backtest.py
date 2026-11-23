"""Walk-forward backtest of the backend engine over TradingView history (no lookahead, no Telegram)."""
import asyncio
import logging
from bisect import bisect_right
from datetime import datetime, timezone
from core import db, get_settings, new_id, now_iso
from candles import get_candles
from engine import engine_params, evaluate, walk, H4
from tenant import PerUser
import execcost
import mt5feed

log = logging.getLogger("backtest")
WARMUP = 300
_task = PerUser({"running": False})


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def resolve(tr, h4, P, cancel_bars):
    """Runs a trade forward to its outcome; returns final status, close time, exit, R, outcome, BE flag, fill time."""
    start = bisect_right(h4, tr.get("last_bar") or int(tr["setup_bar"]) // 1000, key=lambda c: c["t"])
    res = {"final": "pending", "end": None, "exit_price": None, "result_r": None, "outcome": None, "be": False,
           "fill_t": int(tr["setup_bar"]) // 1000 if tr["status"] == "open" else None}
    for bt, ev, price, reason in walk(tr, h4[start:], P, cancel_bars):
        if ev == "fill":
            res["final"], res["fill_t"] = "open", bt
        elif ev == "breakeven":
            res["be"] = True
        elif ev == "trail":
            res["trailed"] = True
        elif ev in ("tp", "sl"):
            risk = abs(tr["entry"] - tr["sl"])
            exit_p = price
            r = round((exit_p - tr["entry"]) / risk * (1 if tr["direction"] == "long" else -1), 3)
            res.update(final="closed", end=bt, exit_price=exit_p, result_r=r, outcome=ev)
        elif ev in ("cancel", "gap_skip"):
            res.update(final="cancelled", end=bt, outcome=reason)
    return res


def simulate(sym, h4, d, w, P, cancel_bars):
    trades, cache = [], {}
    for i in range(WARMUP, len(h4)):
        t = h4[i]["t"]
        for tr in trades:
            if tr["status"] in ("pending", "open") and tr["_end"] is not None and tr["_end"] <= t:
                tr["status"] = tr["_final"]
        for p in evaluate(sym, h4[: i + 1], d, w, P, trades, cache):
            tr = {**p, "setup_bar": p["bar_time"], "status": "open" if p["order_type"] == "market" else "pending", "be": False}
            r = resolve(tr, h4, P, cancel_bars)
            tr.update({"_final": r["final"] if r["end"] else tr["status"], "_end": r["end"], "exit_price": r["exit_price"],
                       "result_r": r["result_r"], "outcome": r["outcome"], "be": r["be"], "_fill": r["fill_t"]})
            trades.append(tr)
    docs = []
    for tr in trades:
        st = tr["_final"] if tr["_end"] else tr["status"]
        if st != "closed":
            continue
        docs.append({
            "id": new_id(), "key": f"bt|{sym}|{tr['strategy']}|{tr['bar_time']}", "symbol": sym, "strategy": tr["strategy"],
            "direction": tr["direction"], "order_type": tr["order_type"], "entry": tr["entry"], "sl": tr["sl"], "tp": tr["tp"],
            "rr": tr["rr"], "risk_pct": 1.0, "phase": tr["phase"], "phase_bias": tr["phase_bias"], "spread": tr["spread"],
            "target_type": tr["target_type"], "tight": tr["tight"], "checklist": tr["checklist"], "source": "backtest",
            "origin": "engine_bt", "setup_bar": tr["bar_time"], "setup_time": _iso(tr["bar_time"] // 1000),
            "closed_time": _iso(tr["_end"]), "status": "closed", "be": tr["be"], "result_r": tr["result_r"],
            "exit_price": tr["exit_price"], "outcome": tr["outcome"], "events": [], "user_decision": None,
            "user_result_r": None, "charts_status": "none", "tg_message_id": None, "created_at": now_iso(),
            "range_key": tr.get("range_key"), "fill_t": tr.get("_fill"), "close_t": tr["_end"], "hold_tp0": tr.get("hold_tp0"), "hold_x": tr.get("hold_x"),
        })
    return docs


async def run(bars=3000, syms=None):
    _task["running"] = True
    rid = new_id()
    try:
        s = await get_settings()
        P = engine_params(s)
        import presets
        snap = await presets.snapshot()
        pairs = await execcost.filter_broker(syms or s["pairs"])
        cfg = await execcost.config()
        await db.backtest_runs.insert_one({"run_id": rid, "status": "running", "started": now_iso(), "total": len(pairs),
                                           "done": 0, "bars": bars, "per_pair": {}, "errors": {}, "stage": "", "snap": snap})
        if s.get("candle_source") == "mt5":
            async def prog(a, b):
                await db.backtest_runs.update_one({"run_id": rid}, {"$set": {"stage": f"загрузка истории из MT5 {a}/{b}"}})
            pf = await mt5feed.prefetch(pairs, {"H4": bars, "D": 1000, "W": 600}, progress=prog)
            await db.backtest_runs.update_one({"run_id": rid}, {"$set": {"stage": "", "prefetch": pf}})
        ctx = {**await execcost.context(pairs), "cfg": cfg}
        await db.backtest_runs.update_one({"run_id": rid}, {"$set": {"costs": ctx["cfg"]}})
        await db.trades.delete_many({"origin": "engine_bt", **({"symbol": {"$in": pairs}} if syms or ctx["cfg"]["broker_only"] else {})})
        costs, skipped, no_spec, srcs = [], 0, [], {}
        for sym in pairs:
            k = sym.replace(".", "_")
            try:
                h4, src = await get_candles(sym, "H4", bars, fresh=True)
                d, _ = await get_candles(sym, "D", 1000, fresh=True)
                w, _ = await get_candles(sym, "W", 600, fresh=True)
                docs = await asyncio.to_thread(simulate, sym, h4, d, w, P, s["limit_cancel_bars"])
                n_skip = 0
                if ctx["cfg"]["enabled"]:
                    docs, n_skip = execcost.engine_docs(docs, h4, ctx)
                    costs += [x.get("cost") for x in docs]
                    skipped += n_skip
                    if not ctx["specs"].get(sym):
                        no_spec.append(sym)
                if docs:
                    await db.trades.insert_many(docs)
                srcs[src] = srcs.get(src, 0) + 1
                upd = {f"per_pair.{k}": {"trades": len(docs), "skipped_lot": n_skip, "source": src,
                                         "from": _iso(h4[WARMUP]["t"]) if len(h4) > WARMUP else None}}
            except Exception as e:  # noqa: BLE001
                log.warning("backtest %s: %s", sym, e)
                upd = {f"errors.{k}": str(e)}
            await db.backtest_runs.update_one({"run_id": rid}, {"$set": upd, "$inc": {"done": 1}})
        if (await get_settings()).get("bt_vision"):
            import vision
            await db.backtest_runs.update_one({"run_id": rid}, {"$set": {"stage": "фото-анализ ИИ по сделкам"}})
            await vision.tag_backtest()
        await db.backtest_runs.update_one({"run_id": rid}, {"$set": {"status": "done", "finished": now_iso(), "sources": srcs, "stage": "",
                                                                     "cost_summary": {**execcost.summary(costs), "skipped_lot": skipped, "no_spec": no_spec}}})
        import autotrade
        import gridopt
        await gridopt.maybe_auto(await autotrade.config())
    except Exception as e:  # noqa: BLE001
        await db.backtest_runs.update_one({"run_id": rid}, {"$set": {"status": "failed", "error": str(e)}}, upsert=True)
    finally:
        _task["running"] = False


def running():
    return _task["running"]


