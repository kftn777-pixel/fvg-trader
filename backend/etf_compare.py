"""What-if for the Bybit executor: index signals (engine trades + W-breakouts) replayed on the ETF Bybit trades instead
(US500→SPY, NAS100→QQQ, US30→DIA, US2000→IWM). Levels are scaled by ETF/index price at the signal; ETF prices exist only in the
regular US session, so a signal outside it enters at the next session open (or is skipped if that open gapped past SL/TP)."""
import asyncio
import logging
from bisect import bisect_right
from datetime import datetime, timezone
import backtest as bt
import breakout as bo
import instruments
from candles import get_candles
from core import db, get_settings, now_iso
from engine import engine_params
from tvfeed import fetch_tv
from tenant import PerUser

log = logging.getLogger(__name__)
ETF = {"US500": ("AMEX:SPY", "SPY"), "NAS100": ("NASDAQ:QQQ", "QQQ"), "US30": ("AMEX:DIA", "DIA"), "US2000": ("AMEX:IWM", "IWM")}
DONE_BO = ("tp", "sl", "timeout")
_task = PerUser({"running": False})


def running():
    return _task["running"]


def align(idx, etf_h1):
    """ETF H1 bars aggregated into the index H4 buckets; outside the session a flat bar at the last ETF close (x=False).
    k = ETF/index close ratio of the last bucket where both traded."""
    ts = [c["t"] for c in idx]
    bk = {}
    for b in etf_h1:
        i = bisect_right(ts, b["t"]) - 1
        if i < 0:
            continue
        cur = bk.get(i)
        bk[i] = dict(b) if not cur else {**cur, "h": max(cur["h"], b["h"]), "l": min(cur["l"], b["l"]), "c": b["c"]}
    out, last, k = [], None, None
    for i, c in enumerate(idx):
        b = bk.get(i)
        if b:
            last, k = b["c"], b["c"] / c["c"]
            out.append({"t": c["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "x": True, "k": k})
        elif last is not None:
            out.append({"t": c["t"], "o": last, "h": last, "l": last, "c": last, "x": False, "k": k})
    return out


def _at(e, t):
    i = bisect_right(e, t, key=lambda c: c["t"]) - 1
    return i if i >= 0 else None


def _session_open(e, i):
    return next((j for j in range(i + 1, len(e)) if e[j]["x"]), None)


def _gapped(long_, o, sl, tp):
    return (o <= sl or o >= tp) if long_ else (o >= sl or o <= tp)


def _row(src, base, kind, direction, mode, t, r_index, out_index, ref):
    return {"src": src, "base": base, "etf": ETF[base][1], "kind": kind, "direction": direction, "type": mode, "t": t, "ref": ref,
            "r_index": r_index, "out_index": out_index, "r_etf": None, "out_etf": None, "in_session": None, "k": None, "note": ""}


def _start(e, t, long_, entry, sl, tp, market, row):
    """Scaled levels at signal time t; for a market order outside the session — entry at the next session open."""
    i = _at(e, t)
    if i is None:
        row["note"] = "нет истории ETF на дату сигнала"
        return None
    k = e[i]["k"]
    lv = {"entry": entry * k, "sl": sl * k, "tp": tp * k, "i": i}
    row.update(in_session=e[i]["x"], k=round(k, 6))
    if e[i]["x"]:
        return lv
    j = _session_open(e, i)
    if j is None:
        row["note"] = "нет данных ETF после сигнала"
        return None
    lv["i"] = j - 1
    if not market:
        row["note"] = "вне сессии ETF: лимитка ждёт открытия сессии"
        return lv
    o = e[j]["o"]
    if _gapped(long_, o, lv["sl"], lv["tp"]):
        row.update(out_etf="gap", note="к открытию сессии цена ушла за SL/TP — вход не состоялся")
        return None
    lv["entry"] = o
    row["note"] = "вне сессии ETF: вход по открытию сессии"
    return lv


def engine_row(tr, e, P, cancel_bars):
    long_ = tr["direction"] == "long"
    t = int(tr["setup_bar"]) // 1000
    row = _row("engine", tr["symbol"], tr["strategy"], tr["direction"], tr["order_type"], datetime.fromtimestamp(t, timezone.utc).isoformat(),
               tr["result_r"], tr.get("outcome") or "closed", tr["id"])
    lv = _start(e, t, long_, tr["entry"], tr["sl"], tr["tp"], tr["order_type"] == "market", row)
    if not lv:
        return row
    t2 = {"symbol": tr["symbol"], "strategy": tr["strategy"], "direction": tr["direction"], "setup_bar": tr["setup_bar"], "be": False,
          "entry": lv["entry"], "sl": lv["sl"], "tp": lv["tp"], "status": "open" if tr["order_type"] == "market" else "pending",
          **({"last_bar": e[lv["i"]]["t"]} if lv["i"] != _at(e, t) else {})}
    res = bt.resolve(t2, e, P, cancel_bars)
    row.update(r_etf=res["result_r"], out_etf=res["outcome"] or ("не закрыта" if res["final"] in ("open", "pending") else res["final"]))
    if res["final"] == "cancelled" and not row["note"]:
        row["note"] = "лимитка на ETF не исполнилась"
    return row


def bo_row(ev, base, e):
    tr = ev["trade"]
    long_ = tr["direction"] == "long"
    market = tr.get("mode") == "market" or bool(tr.get("entry_t") and tr.get("entry_t") == tr.get("order_t"))
    t0 = tr["order_t"]
    row = _row("bo", base, ev.get("kind") or "пробой W", tr["direction"], "market" if market else "limit",
               datetime.fromtimestamp(t0, timezone.utc).isoformat(), tr["result_r"], tr["status"], ev["id"])
    lv = _start(e, t0, long_, tr["entry"], tr["sl"], tr["tp"], market, row)
    if not lv:
        return row
    base_tr = {k: v for k, v in tr.items() if k not in ("result_r", "exit_t", "sl_final")}
    t2 = {**base_tr, "entry": lv["entry"], "sl": lv["sl"], "tp": lv["tp"], "rr": round(abs(lv["tp"] - lv["entry"]) / abs(lv["entry"] - lv["sl"]), 2),
          "status": "open" if market else "pending", **({"entry_t": e[lv["i"]]["t"]} if market else {"order_t": max(t0, e[lv["i"]]["t"])})}
    res = bo.walk_trade(e, t2)
    done = res["status"] in DONE_BO
    row.update(r_etf=res.get("result_r") if done else None, out_etf=res["status"] if done else {"no_fill": "не исполнен"}.get(res["status"], "не закрыта"))
    if res["status"] == "no_fill" and not row["note"]:
        row["note"] = "лимитка на ETF не исполнилась"
    return row


def summary(rows):
    both = [r for r in rows if r["r_index"] is not None and r["r_etf"] is not None]
    missed = [r for r in rows if r["r_index"] is not None and r["r_etf"] is None]
    win = (lambda xs, k: round(100 * sum(1 for r in xs if r[k] > 0) / len(xs), 1) if xs else None)
    return {"n": len(rows), "compared": len(both), "out_session": sum(1 for r in rows if r["in_session"] is False),
            "not_traded": len(missed), "missed_r": round(sum(r["r_index"] for r in missed), 2),
            "r_index": round(sum(r["r_index"] for r in both), 2), "r_etf": round(sum(r["r_etf"] for r in both), 2),
            "delta_avg": round(sum(r["r_etf"] - r["r_index"] for r in both) / len(both), 3) if both else None,
            "win_index": win(both, "r_index"), "win_etf": win(both, "r_etf"),
            "flips": sum(1 for r in both if (r["r_index"] > 0) != (r["r_etf"] > 0))}


def summaries(rows):
    grp = lambda f: {k: summary([r for r in rows if f(r) == k]) for k in dict.fromkeys(f(r) for r in rows)}  # noqa: E731
    return {"total": summary(rows), "etf": grp(lambda r: r["etf"]), "src": grp(lambda r: r["src"]),
            "session": grp(lambda r: "в сессии" if r["in_session"] else "вне сессии" if r["in_session"] is False else "нет данных")}


async def _symbol(base, P, cancel_bars):
    tv, _ = ETF[base]
    idx, _ = await get_candles(base, "H4", 5000)
    e = align(idx, await fetch_tv(tv, "H1", 8000))
    trades = await db.trades.find({"symbol": base, "status": "closed", "result_r": {"$ne": None}, "source": {"$ne": "demo"}, "strategy": {"$ne": "MAN"}},
                                  {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "order_type": 1, "entry": 1, "sl": 1, "tp": 1,
                                   "setup_bar": 1, "result_r": 1, "outcome": 1}).to_list(20000)
    evs = bo.dedupe(await db.breakouts.find({"symbol": instruments.tv(base), "trade.status": {"$in": list(DONE_BO)}, "trade.result_r": {"$ne": None}},
                                            {"_id": 0, "id": 1, "kind": 1, "bar_t": 1, "symbol": 1, "trade": 1}).to_list(20000))

    def work():
        return [engine_row(t, e, P, cancel_bars) for t in trades] + [bo_row(ev, base, e) for ev in evs]
    return await asyncio.to_thread(work)


async def run():
    _task["running"] = True
    try:
        s = await get_settings()
        P, cb = engine_params(s), s["limit_cancel_bars"]
        rows, errors = [], {}
        for base in ETF:
            try:
                rows += await _symbol(base, P, cb)
            except Exception as ex:  # noqa: BLE001
                log.warning("etf compare %s: %s", base, ex)
                errors[base] = str(ex)
        rows.sort(key=lambda r: r["t"], reverse=True)
        await db.etf_compare.replace_one({"_id": "last"}, {"_id": "last", "at": now_iso(), "rows": rows, "summary": summaries(rows), "errors": errors},
                                         upsert=True)
    finally:
        _task["running"] = False
