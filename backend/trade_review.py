"""Per-trade review for engine strategies: list, chart view (setup/entry/exit), diagnostic tag and entry rationale."""
import time
from bisect import bisect_right
from datetime import datetime
from core import db, STRATEGY_NAMES, PHASE_NAMES
from candles import get_candles
from stats import metrics
from selfanalysis import TAGS, VARIANTS

LIST_FIELDS = {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "setup_time": 1, "closed_time": 1, "entry": 1, "sl": 1,
               "tp": 1, "rr": 1, "result_r": 1, "outcome": 1, "phase": 1, "source": 1, "order_type": 1, "be": 1, "analysis.tag": 1}
RESULT_Q = {"win": {"$gt": 0.05}, "loss": {"$lt": -0.05}, "be": {"$gte": -0.05, "$lte": 0.05}}


def _q(source, symbol, strategy, result):
    q = {"status": "closed", "result_r": {"$ne": None}}
    if source != "all":
        q["source"] = source
    if symbol:
        q["symbol"] = symbol
    if strategy:
        q["strategy"] = strategy
    if result in RESULT_Q:
        q["result_r"] = RESULT_Q[result]
    return q


async def page(source="all", symbol=None, strategy=None, result="all", pg=1, size=50, exclude=None, guard_r=None, grid_r=None):
    q = _q(source, symbol, strategy, result)
    if exclude:
        q["id"] = {"$nin": list(exclude)}
    total = await db.trades.count_documents(q)
    items = await db.trades.find(q, LIST_FIELDS).sort("setup_time", -1).skip((pg - 1) * size).limit(size).to_list(size)
    for t in items:
        t["tag_label"] = TAGS.get((t.get("analysis") or {}).get("tag"))
        if grid_r and t.get("id") in grid_r:
            t["grid_r0"], t["result_r"] = t.get("result_r"), grid_r[t["id"]]
        if guard_r and t.get("id") in guard_r:
            t["guard_r0"], t["result_r"] = t.get("result_r"), guard_r[t["id"]]
    return {"items": items, "total": total, "page": pg, "size": size}


def _ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()) if s else None


def _setup_t(t):
    return int(t["setup_bar"]) // 1000 if t.get("setup_bar") else _ts(t["setup_time"])


def chartable(t):
    return t.get("source") != "demo" and bool(t.get("setup_bar")) and t.get("entry") and t.get("sl") is not None and t.get("tp")


def view(t, h4):
    """Setup/entry/exit points on H4 candles."""
    st, xt = _setup_t(t), _ts(t.get("closed_time"))
    long_ = t["direction"] == "long"
    e = t["entry"]
    i0 = bisect_right(h4, st, key=lambda c: c["t"])
    i1 = bisect_right(h4, xt, key=lambda c: c["t"]) if xt else len(h4)
    et = h4[i0]["t"] if t.get("order_type") == "market" and i0 < len(h4) else None
    if et is None:
        et = next((h4[j]["t"] for j in range(i0, min(i1 + 1, len(h4))) if (h4[j]["l"] <= e if long_ else h4[j]["h"] >= e)), None)
    if et and xt and xt < et:
        xt = et
    sl0 = t.get("sl_initial") or t["sl"]
    r = t.get("result_r")
    ex = t.get("exit_price")
    if ex is None and r is not None:
        ex = e + r * abs(e - sl0) * (1 if long_ else -1)
    out = {"tp": "TP", "sl": "БУ" if t.get("be") and abs(r or 0) <= 0.05 else "SL"}.get(t.get("outcome"), (t.get("outcome") or "").upper())
    return {"setup_t": st, "entry_t": et, "exit_t": xt, "entry": e, "sl": sl0, "sl_final": t["sl"], "tp": t["tp"], "exit": ex, "r": r,
            "outcome": out, "direction": t["direction"], "strategy": t["strategy"], "order_type": t.get("order_type") or "limit"}


async def candles_for(t):
    need = min(5000, int((time.time() - _setup_t(t)) / 86400 * 30 / 7) + 150)
    h4, _ = await get_candles(t["symbol"], "H4", max(need, 300))
    d, _ = await get_candles(t["symbol"], "D", 1000)
    w, _ = await get_candles(t["symbol"], "W", 400)
    return h4, d, w


def _with_bias(t):
    b = t.get("phase_bias")
    return None if not b else (b == "up") == (t["direction"] == "long")


async def entry_note(t):
    fields = {"_id": 0, "id": 1, "strategy": 1, "phase": 1, "phase_bias": 1, "direction": 1, "symbol": 1, "result_r": 1, "source": 1}
    peers = await db.trades.find({"status": "closed", "result_r": {"$ne": None}, "strategy": t["strategy"], "id": {"$ne": t["id"]},
                                  "source": {"$ne": "demo"}}, fields).to_list(50000)
    wb = _with_bias(t)
    sim = metrics([p["result_r"] for p in peers if p.get("phase") == t.get("phase") and _with_bias(p) == wb])
    pair = metrics([p["result_r"] for p in peers if p["symbol"] == t["symbol"]])
    ph = PHASE_NAMES.get(t.get("phase") or "undefined", t.get("phase"))
    lg = t["direction"] == "long"
    pros, cons = [], []
    lines = [f"{STRATEGY_NAMES.get(t['strategy'], t['strategy'])} · {'LONG' if lg else 'SHORT'} · "
             f"{'по рынку' if t.get('order_type') == 'market' else 'лимитный ордер'} {t['entry']:.6g}",
             f"Стоп {(t.get('sl_initial') or t['sl']):.6g} · тейк {t['tp']:.6g} ({'W фрактал' if t.get('target_type') == 'fractal' else 'фиксированный R'}) · R:R 1:{round(t.get('rr') or 0, 2)}"]
    if wb is None:
        cons.append(f"фаза «{ph}» без направления")
    else:
        (pros if wb else cons).append(f"{'по направлению' if wb else 'против направления'} фазы «{ph} {'↑' if t['phase_bias'] == 'up' else '↓'}»")
    (pros if (t.get("rr") or 0) >= 2 else cons).append(f"R:R 1:{round(t.get('rr') or 0, 2)} {'≥' if (t.get('rr') or 0) >= 2 else '<'} 2")
    ck = t.get("checklist") or {}
    miss = [k for k, v in ck.items() if not v]
    if miss:
        cons.append("не выполнено: " + ", ".join(miss))
    elif ck:
        pros.append("чек-лист выполнен полностью")
    if t.get("tight"):
        cons.append("узкий стоп")
    if sim["n"]:
        lines.append(f"Похожие сделки ({t['strategy']}, фаза «{ph}», {'по фазе' if wb else 'против фазы' if wb is not None else 'без направления'}): "
                     f"{sim['n']} шт · винрейт {sim['winrate']}% · {sim['total_r']:+.1f}R · PF {sim['pf']}")
        if sim["n"] >= 10:
            if sim["pf"] >= 1.1 or sim["pf"] <= 0.9:
                (pros if sim["pf"] >= 1.1 else cons).append(f"похожие сделки {'в плюсе' if sim['pf'] >= 1.1 else 'в минусе'} (PF {sim['pf']})")
    if pair["n"]:
        lines.append(f"{t['symbol']} по этой стратегии: {pair['n']} сделок · {pair['total_r']:+.1f}R · PF {pair['pf']}")
        if pair["n"] >= 10:
            if pair["pf"] >= 1.1 or pair["pf"] <= 0.9:
                (pros if pair["pf"] >= 1.1 else cons).append(f"{t['symbol']} · {t['strategy']} {'прибыльна' if pair['pf'] >= 1.1 else 'убыточна'} по истории (PF {pair['pf']})")
    score = len(pros) - len(cons)
    return {"direction": "LONG" if lg else "SHORT", "lines": lines, "pros": pros, "cons": cons, "similar": sim, "pair": pair,
            "verdict": "сильный" if score >= 2 else "средний" if score >= 0 else "слабый"}


async def review(t):
    a = t.get("analysis")
    return {**{k: v for k, v in t.items() if k != "events"}, "tag_label": TAGS.get((a or {}).get("tag")), "cf_labels": VARIANTS,
            "strategy_name": STRATEGY_NAMES.get(t["strategy"], t["strategy"]), "chartable": bool(chartable(t)),
            "entry_note": await entry_note(t)}
