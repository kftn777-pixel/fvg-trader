import csv
import io
import statistics
from collections import defaultdict
from datetime import datetime
from core import MIN_SAMPLE, STRATEGIES, new_id, now_iso

PHASE_TOKENS = {"trend": "trend", "corr": "correction", "correction": "correction", "range": "range"}


BE_EPS = 0.05


def metrics(rs):
    n = len(rs)
    if not n:
        return {"n": 0, "wins": 0, "losses": 0, "be": 0, "winrate": 0, "avg_r": 0, "expectancy": 0, "pf": 0, "total_r": 0, "low_sample": True}
    w = [r for r in rs if r > BE_EPS]
    lo = [r for r in rs if r < -BE_EPS]
    pos, neg = sum(w), -sum(lo)
    decided = len(w) + len(lo)
    return {
        "n": n, "wins": len(w), "losses": len(lo), "be": n - decided,
        "winrate": round(len(w) / decided * 100, 1) if decided else 0, "avg_r": round(sum(rs) / n, 3),
        "expectancy": round((len(w) / n) * (pos / len(w) if w else 0) - (len(lo) / n) * (neg / len(lo) if lo else 0), 3),
        "pf": round(pos / neg, 2) if neg else (99.0 if pos else 0), "total_r": round(sum(rs), 2),
        "low_sample": n < MIN_SAMPLE,
    }


def _group(trades, keyf):
    g = defaultdict(list)
    for t in trades:
        g[keyf(t)].append(t["result_r"])
    return {k: metrics(v) for k, v in sorted(g.items())}


def _equity(trades):
    eq, out = 0.0, []
    for t in trades:
        eq += t["result_r"]
        out.append({"t": (t.get("closed_time") or t["setup_time"])[:10], "equity": round(eq, 2)})
    return out


def heat_matrix(closed, usd_of=None):
    cells = defaultdict(list)
    for t in closed:
        cells[(t["symbol"], t["strategy"])].append(t)
    matrix = defaultdict(dict)
    for (sym, st), ts in cells.items():
        matrix[sym][st] = metrics([t["result_r"] for t in ts]) | ({"usd": round(sum(usd_of(t) for t in ts), 2)} if usd_of else {})
    return matrix


def compute(trades, usd_of=None):
    all_closed = sorted([t for t in trades if t.get("status") == "closed" and t.get("result_r") is not None],
                        key=lambda t: t.get("closed_time") or t["setup_time"])
    manual = [t for t in all_closed if t.get("source") == "manual"]
    closed = [t for t in all_closed if t.get("source") != "manual"]
    matrix = heat_matrix(closed, usd_of)
    per_pair = defaultdict(list)
    for t in closed:
        per_pair[t["symbol"]].append(t)
    decided = [t for t in closed if t.get("user_decision")]
    bot = [t["result_r"] for t in decided]
    me = [(t["user_result_r"] if t.get("user_result_r") is not None else t["result_r"]) if t["user_decision"] == "took" else 0.0
          for t in decided] + [t["result_r"] for t in manual]
    hand = [t for t in closed if t.get("outcome") == "manual"]
    return {
        "total": metrics([t["result_r"] for t in closed]),
        "manual_closed": {"total": metrics([t["result_r"] for t in hand]), "auto": metrics([t["result_r"] for t in closed if t.get("outcome") != "manual"]),
                          "by_strategy": _group(hand, lambda t: t["strategy"]), "by_symbol": _group(hand, lambda t: t["symbol"])},
        "matrix": matrix,
        "by_strategy": _group(closed, lambda t: t["strategy"]),
        "by_symbol": _group(closed, lambda t: t["symbol"]),
        "by_phase": _group(closed, lambda t: t.get("phase") or "undefined"),
        "by_direction": _group(closed, lambda t: t["direction"]),
        "by_month": _group(closed, lambda t: (t.get("closed_time") or t["setup_time"])[:7]),
        "target_compare": _group(closed, lambda t: t.get("target_type") or "fixed"),
        "equity_portfolio": _equity(closed),
        "equity_by_pair": {k: _equity(v) for k, v in per_pair.items()},
        "bot_vs_me": {"n": len(decided), "bot": metrics(bot), "me": metrics(me), "manual": metrics([t["result_r"] for t in manual]),
                      "manual_n": len(manual),
                      "took": sum(1 for t in decided if t["user_decision"] == "took")},
        "skipped_risk": sum(1 for t in trades if t.get("status") == "skipped_risk"),
        "min_sample": MIN_SAMPLE,
    }


def _parse_dt(s):
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%m/%d/%Y %H:%M", "%d.%m.%Y %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), f).isoformat() + "+00:00"
        except ValueError:
            continue
    return now_iso()


def _col(headers, *names, exclude="%"):
    for h in headers:
        hl = h.lower()
        if any(hl.startswith(n) for n in names) and exclude not in hl:
            return h
    return None


def parse_strategy_csv(text, symbol, strategy=None, risk_amount=None):
    text = text.lstrip("\ufeff")
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";" if text.count(";") > text.count(",") else ","))
    if not rows:
        raise ValueError("CSV пустой")
    hd = list(rows[0].keys())
    c_num, c_type, c_sig = _col(hd, "trade #", "trade"), _col(hd, "type"), _col(hd, "signal")
    c_dt, c_price = _col(hd, "date"), _col(hd, "price")
    c_profit = _col(hd, "net p&l", "profit", "p&l")
    if not all([c_num, c_type, c_dt, c_price, c_profit]):
        raise ValueError(f"Не найдены колонки Strategy Tester. Заголовки: {hd}")
    groups = defaultdict(dict)
    for r in rows:
        kind = "entry" if "entry" in r[c_type].lower() else "exit"
        groups[r[c_num]][kind] = r
    profits = []
    raw = []
    for num, g in groups.items():
        if "entry" not in g or "exit" not in g:
            continue
        e, x = g["entry"], g["exit"]
        profit = float(str(x[c_profit]).replace(" ", "").replace(",", "") or 0)
        sig = (e.get(c_sig) or "") if c_sig else ""
        tok = sig.replace("-", "_").split("_")
        st = strategy
        if not st:
            st = next((s for s in STRATEGIES if sig.upper().startswith(s)), "S1")
        phase = next((PHASE_TOKENS[t.lower()] for t in tok if t.lower() in PHASE_TOKENS), "undefined")
        tgt = "fractal" if "frac" in sig.lower() else "fixed"
        raw.append((num, e, x, profit, st, phase, tgt))
        profits.append(profit)
    losses = [-p for p in profits if p < 0]
    risk = risk_amount or (statistics.median(losses) if losses else 1.0)
    trades = []
    for num, e, x, profit, st, phase, tgt in raw:
        direction = "long" if "long" in e[c_type].lower() else "short"
        entry = float(str(e[c_price]).replace(",", ""))
        st_time = _parse_dt(e[c_dt])
        trades.append({
            "id": new_id(), "key": f"{symbol}|{st}|{st_time}|bt", "symbol": symbol, "strategy": st,
            "direction": direction, "order_type": "limit", "entry": entry, "sl": entry, "tp": float(str(x[c_price]).replace(",", "")),
            "rr": 0, "risk_pct": 0, "phase": phase, "phase_bias": None, "spread": 0, "target_type": tgt, "tight": False,
            "checklist": {}, "source": "backtest", "setup_bar": 0, "setup_time": st_time, "closed_time": _parse_dt(x[c_dt]),
            "status": "closed", "be": False, "result_r": round(profit / risk, 3), "events": [], "created_at": now_iso(),
            "user_decision": None, "user_result_r": None, "charts_status": "none", "tg_message_id": None, "trade_no": num,
        })
    return trades, risk
