"""Self-analysis of closed trades: MAE/MFE, counterfactual targets, diagnostic tags, leaks/edges, recommendations."""
import asyncio
import logging
import time
from concurrent.futures import ProcessPoolExecutor
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from pymongo import UpdateOne
from core import db, get_settings, new_id, now_iso, MIN_SAMPLE
from candles import get_candles
from analysis import fractals
from engine import engine_params, H4, W1
from backtest import resolve
from stats import metrics
from tenant import PerUser

log = logging.getLogger("selfanalysis")
POST_BARS = 30
LEAK_MIN = 15
SOURCES = {"all": ["live", "backtest", "manual"], "live": ["live", "manual"], "backtest": ["backtest"]}
TAGS = {
    "stop_hunt": "Стоп сняли — затем цена дошла до тейка", "be_cut": "Выбило в БУ — без БУ был бы плюс",
    "near_miss": "Почти дошла до тейка (≥80%), потом стоп", "early_tp": "После тейка цена прошла ещё ≥1R",
    "instant_loss": "Сразу против (MFE < 0.3R)", "plain_loss": "Обычный стоп (прошла 0.3–0.8 пути)",
    "be_saved": "БУ спас от убытка", "clean_win": "Чистая прибыль", "other": "Прочее",
}
VARIANTS = {"actual": "Факт", "fixed2": "Фикс 2R", "fixed3": "Фикс 3R", "fractal": "W фрактал", "no_be": "Без БУ"}
WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
_state = PerUser({"running": False})


def _ts(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def _frac_target(t, w, P, memo):
    setup_t = int(t["setup_bar"]) // 1000
    wc = [c for c in w if c["t"] + W1 <= setup_t + H4][-150:]
    if not wc:
        return None
    key = wc[-1]["t"]
    if key not in memo:
        memo[key] = fractals(wc, P["frac_period"])
    highs, lows = memo[key]
    start, long_ = len(wc) - P["lookback_w"], t["direction"] == "long"
    e = t["entry"]
    c = [f["price"] for f in (highs if long_ else lows) if f["i"] >= start and not f["swept"] and (f["price"] > e if long_ else f["price"] < e)]
    return (min(c) if long_ else max(c)) if c else None


def _cf(t, h4, P, cancel, tp, no_be=False):
    tr = {"symbol": t["symbol"], "strategy": t["strategy"], "direction": t["direction"], "entry": t["entry"], "sl": t["_sl"], "tp": tp, "setup_bar": t["setup_bar"],
          "status": "open" if t.get("order_type") == "market" else "pending", "be": False}
    r = resolve(tr, h4, {**P, "be_at_r": 1e9} if no_be else P, cancel)
    return r["result_r"]


def _trade(t, h4, w, P, cancel, memo):
    long_, sign = t["direction"] == "long", 1 if t["direction"] == "long" else -1
    e, sl = t["entry"], t["_sl"]
    risk = abs(e - sl)
    rr = abs(t["tp"] - e) / risk
    setup_t = int(t["setup_bar"]) // 1000
    end_t = _ts(t["closed_time"]) if t.get("closed_time") else None
    i0 = bisect_right(h4, setup_t, key=lambda c: c["t"])
    i1 = bisect_right(h4, end_t, key=lambda c: c["t"]) if end_t else len(h4)
    if t.get("order_type") != "market":
        i0 = next((j for j in range(i0, i1) if (h4[j]["l"] <= e if long_ else h4[j]["h"] >= e)), i0)
    win = h4[i0:i1] or h4[i0:i0 + 1]
    if not win:
        return None
    mfe = max(((c["h"] - e) if long_ else (e - c["l"])) for c in win) / risk
    mae = max(((e - c["l"]) if long_ else (c["h"] - e)) for c in win) / risk
    post = h4[i1:i1 + POST_BARS]
    post_best = max((((c["h"] if long_ else -c["l"]) - (t["tp"] if long_ else -t["tp"])) for c in post), default=-1e9) / risk
    reached_tp_after = bool(post) and post_best >= 0
    ftp = _frac_target(t, w, P, memo)
    cf = {
        "actual": t["result_r"],
        "fixed2": _cf(t, h4, P, cancel, e + sign * 2 * risk),
        "fixed3": _cf(t, h4, P, cancel, e + sign * 3 * risk),
        "fractal": _cf(t, h4, P, cancel, ftp) if ftp and abs(ftp - e) / risk >= 1 else None,
        "no_be": _cf(t, h4, P, cancel, t["tp"], no_be=True),
    }
    r = t["result_r"]
    if r > 0.05:
        tag = "early_tp" if post_best >= 1 else "clean_win"
    elif abs(r) <= 0.05 and t.get("be"):
        tag = "be_cut" if (cf["no_be"] or 0) > 0 else "be_saved"
    elif r < 0 and reached_tp_after:
        tag = "stop_hunt"
    elif r < 0 and mfe >= 0.8 * rr:
        tag = "near_miss"
    elif r < 0 and mfe < 0.3:
        tag = "instant_loss"
    elif r < 0:
        tag = "plain_loss"
    else:
        tag = "other"
    return {"mae": round(mae, 2), "mfe": round(mfe, 2), "post_mfe": round(max(post_best, 0), 2) if post else None,
            "tag": tag, "cf": cf, "frac_tp": ftp, "at": now_iso()}


def _analyze_symbol(ts, h4, w, P, cancel):
    memo, out = {}, []
    for t in ts:
        a = _trade(t, h4, w, P, cancel, memo)
        if a:
            out.append((t, a))
    return out


def _dims(t):
    ts = int(t["setup_bar"]) // 1000
    dt = datetime.fromtimestamp(ts, timezone.utc)
    out = [("Стратегия", t["strategy"]), ("Пара", t["symbol"]), ("Пара × стратегия", f"{t['symbol']} · {t['strategy']}"),
           ("Фаза", t.get("phase") or "undefined"), ("Направление", t["direction"]), ("Свеча H4 (UTC)", f"{dt.hour:02d}:00"),
           ("День недели", WEEKDAYS[dt.weekday()]), ("Тип цели", t.get("target_type") or "fixed")]
    out += [("Не выполнен пункт", k) for k, v in (t.get("checklist") or {}).items() if not v]
    return out


def _leaks_edges(trades):
    g = defaultdict(list)
    for t in trades:
        for d in _dims(t):
            g[d].append(t["result_r"])
    rows = [{"dim": k[0], "value": k[1], **metrics(v)} for k, v in g.items() if len(v) >= LEAK_MIN]
    leaks = sorted([r for r in rows if r["expectancy"] < 0], key=lambda r: r["total_r"])[:12]
    edges = sorted([r for r in rows if r["expectancy"] > 0], key=lambda r: -r["total_r"])[:12]
    return leaks, edges


def _target_compare(rows):
    by = defaultdict(list)
    for t, a in rows:
        by["Все"].append(a)
        by[t["strategy"]].append(a)
    out = {}
    for k, items in by.items():
        out[k] = {v: metrics([a["cf"][v] for a in items if a["cf"].get(v) is not None]) for v in VARIANTS}
        best = max(VARIANTS, key=lambda v: out[k][v]["total_r"] if out[k][v]["n"] >= len(items) * 0.6 else -1e9)
        out[k]["best"] = best
    return out


def _recommend(rows, tags, tc, leaks):
    rec = []
    losses = [a for t, a in rows if t["result_r"] < -0.05]
    wins = [a for t, a in rows if t["result_r"] > 0.05]
    be = [a for t, a in rows if abs(t["result_r"]) <= 0.05 and t.get("be")]
    share = lambda tag, base: (sum(1 for a in base if a["tag"] == tag) / len(base)) if base else 0  # noqa: E731
    checks = [
        ("stop_hunt", losses, 0.25, "sl_buf_atr", "Стопы слишком близко: {p}% убыточных сделок выбило, после чего цена дошла до тейка. Увеличьте буфер стопа (×ATR)."),
        ("be_cut", be, 0.4, "be_at_r", "Ранний безубыток: {p}% сделок в БУ без него закрылись бы в плюс. Переводите в БУ позже."),
        ("near_miss", losses, 0.2, None, "Цели далековаты: {p}% убыточных сделок проходили ≥80% пути до тейка. Рассмотрите более близкую цель."),
        ("early_tp", wins, 0.35, None, "Тейк закрывается рано: после {p}% прибыльных сделок цена прошла ещё ≥1R. Рассмотрите цель W фрактал / 3R."),
        ("instant_loss", losses, 0.4, "min_fvg_atr", "Слабые входы: {p}% убытков сразу шли против. Ужесточите фильтр размера H4 FVG."),
    ]
    for tag, base, thr, param, txt in checks:
        p = share(tag, base)
        if p >= thr and len(base) >= 10:
            rec.append({"kind": "tag", "tag": tag, "param": param, "severity": "high" if p >= thr * 1.5 else "mid",
                        "text": txt.format(p=round(p * 100))})
    for st, v in tc.items():
        if st == "Все":
            continue
        best, act = v["best"], v["actual"]
        if best != "actual" and act["n"] >= MIN_SAMPLE and v[best]["total_r"] - act["total_r"] >= 3:
            rec.append({"kind": "target", "strategy": st, "severity": "mid",
                        "text": f"{st}: вариант «{VARIANTS[best]}» дал бы {v[best]['total_r']:+.1f}R против факта {act['total_r']:+.1f}R на {act['n']} сделках."})
    for lk in leaks[:3]:
        if lk["dim"] == "Пара × стратегия" and lk["n"] >= MIN_SAMPLE:
            rec.append({"kind": "leak", "severity": "high",
                        "text": f"Утечка: {lk['value']} — {lk['total_r']:+.1f}R за {lk['n']} сделок. Кандидат на отключение (оптимизатор проверит на out-of-sample)."})
    return rec


async def analyze(source="all", run_id=None):
    if _state["running"]:
        return None
    _state["running"] = True
    try:
        s = await get_settings()
        P, cancel = engine_params(s), s["limit_cancel_bars"]
        q = {"status": "closed", "result_r": {"$ne": None}, "source": {"$in": SOURCES[source]},
             "setup_bar": {"$ne": None}, "entry": {"$ne": None}, "sl": {"$ne": None}, "tp": {"$ne": None}}
        trades = await db.trades.find(q, {"_id": 0, "events": 0}).to_list(50000)
        by_sym = defaultdict(list)
        for t in trades:
            t["_sl"] = t.get("sl_initial") or t["sl"]
            if abs(t["entry"] - t["_sl"]) > 0:
                by_sym[t["symbol"]].append(t)
        rows, ops, loop = [], [], asyncio.get_running_loop()
        with ProcessPoolExecutor(max_workers=2) as pool:
            for sym, ts in by_sym.items():
                oldest = min(int(t["setup_bar"]) // 1000 for t in ts)
                need = min(5000, max(500, int((time.time() - oldest) / H4) + POST_BARS + 50))
                try:
                    h4, _ = await get_candles(sym, "H4", need)
                    w, _ = await get_candles(sym, "W", 600)
                except Exception as e:  # noqa: BLE001
                    log.warning("self-analysis candles %s: %s", sym, e)
                    continue
                res = await loop.run_in_executor(pool, _analyze_symbol, ts, h4, w, P, cancel)
                rows += res
                ops += [UpdateOne({"id": t["id"]}, {"$set": {"analysis": a}}) for t, a in res]
        if ops:
            await db.trades.bulk_write(ops, ordered=False)
        closed = [t for t, _ in rows]
        tags = {k: {"label": TAGS[k], **metrics([t["result_r"] for t, a in rows if a["tag"] == k])} for k in TAGS}
        leaks, edges = _leaks_edges([t for t in closed if t.get("source") != "manual"])
        tc = _target_compare(rows)
        doc = {
            "id": new_id(), "run_id": run_id, "at": now_iso(), "source": source, "total": metrics([t["result_r"] for t in closed]),
            "avg_mae": round(sum(a["mae"] for _, a in rows) / len(rows), 2) if rows else 0,
            "avg_mfe": round(sum(a["mfe"] for _, a in rows) / len(rows), 2) if rows else 0,
            "tags": tags, "leaks": leaks, "edges": edges, "target_compare": tc, "variants": VARIANTS,
            "recommendations": _recommend(rows, tags, tc, leaks), "min_sample": MIN_SAMPLE, "leak_min": LEAK_MIN,
        }
        await db.self_analysis.insert_one(dict(doc))
        return doc
    finally:
        _state["running"] = False


def running():
    return _state["running"]


def report_text(doc, pkg):
    tot = doc["total"]
    lines = ["<b>🧠 Самоанализ · неделя</b>", "",
             f"Сделок: {tot['n']} (БУ {tot['be']}) · винрейт {tot['winrate']}% без БУ · матожидание {tot['expectancy']:+.2f}R · итог {tot['total_r']:+.1f}R",
             f"Средние MAE {doc['avg_mae']}R / MFE {doc['avg_mfe']}R"]
    tc = doc["target_compare"].get("Все")
    if tc:
        lines += ["", "<b>Цели (итог R):</b>"] + [f"  {VARIANTS[v]}: {tc[v]['total_r']:+.1f}R ({tc[v]['n']})" for v in VARIANTS]
    if doc["leaks"]:
        lines += ["", "<b>Утечки:</b>"] + [f"  ✗ {x['dim']}: {x['value']} {x['total_r']:+.1f}R / {x['n']}" for x in doc["leaks"][:3]]
    if doc["recommendations"]:
        lines += ["", "<b>Выводы:</b>"] + [f"  • {r['text']}" for r in doc["recommendations"][:4]]
    lines.append("")
    if not pkg:
        lines.append("Оптимизатор уже запущен — пакет не сформирован.")
    elif pkg["status"] == "proposed":
        m = pkg["metrics"]
        lines.append(f"<b>📦 Пакет улучшений готов</b> · out-of-sample {m['base']['test']['total_r']:+.1f}R → {m['cand']['test']['total_r']:+.1f}R")
        lines += [f"  {c['label']}: {c['from']} → {c['to']}" for c in pkg["changes"]]
        if pkg["blocked_added"]:
            lines.append(f"  Отключить: {', '.join(x.replace('|', ' ') for x in pkg['blocked_added'])}")
        lines.append("Подтвердите в разделе «Самоанализ».")
    else:
        lines.append(f"📦 Пакет не предложен: {pkg.get('reason')}")
    return "\n".join(lines)
