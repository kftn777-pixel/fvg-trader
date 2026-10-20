"""MetaTrader 5 Strategy Tester report (HTML) parser + comparison with app breakout trades."""
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from core import db, new_id, now_iso
from stats import metrics
import breakout as bo

H4 = 4 * 3600
MATCH_WINDOW = 10 * 3600
GROUP = {"tp": "closed", "sl": "closed", "timeout": "closed", "rule_exit": "closed", "open": "open", "pending": "pending", "dfvg_wait": "pending",
         "no_fill": "cancelled"}


class _Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell = [], None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _decode(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1251", errors="replace")


def _num(s):
    s = (s or "").replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _ts(s):
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M"):
        try:
            return int(datetime.strptime(s.strip(), fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return None


def _table(rows, must):
    """Returns (header, data rows) for the first header row containing all `must` alternatives."""
    for i, r in enumerate(rows):
        low = [c.lower() for c in r]
        if all(any(m in c for c in low for m in alts) for alts in must):
            out = []
            for r2 in rows[i + 1:]:
                if len(r2) != len(r):
                    if out:
                        break
                    continue
                out.append(r2)
            return low, out
    return None, []


def _col(h, *names):
    return next((i for i, c in enumerate(h) if any(c == n or c.startswith(n) for n in names)), None)


def _period(rows):
    """Tester header 'Period: H4 (2024.01.01 - 2024.06.30)' -> (t0, t1 end of day) or None."""
    for r in rows[:60]:
        if r and r[0].lower().startswith(("period", "период")):
            ds = re.findall(r"\d{4}\.\d{2}\.\d{2}", " ".join(r))
            if len(ds) >= 2:
                return [_ts(ds[0] + " 00:00"), _ts(ds[1] + " 00:00") + 86400 - 1]
    return None


def parse(raw):
    rows = _Rows()
    rows.feed(_decode(raw))
    rows = [r for r in rows.rows if r]
    period = _period(rows)
    dh, deals = _table(rows, [("deal", "сделка"), ("direction", "направление"), ("profit", "прибыль")])
    if not dh:
        raise ValueError("в отчёте не найдена таблица сделок (Deals / Сделки) — сохраните отчёт тестера как HTML")
    oh, orders = _table(rows, [("order", "ордер"), ("s / l", "s/l"), ("state", "состояние")])
    c = {k: _col(dh, *v) for k, v in {"time": ("time", "время"), "symbol": ("symbol", "символ"), "type": ("type", "тип"),
                                         "dir": ("direction", "направление"), "price": ("price", "цена"), "order": ("order", "ордер"),
                                         "profit": ("profit", "прибыль"), "comment": ("comment", "коммент")}.items()}
    sl_by_order = {}
    if oh:
        oc, sc, tc = _col(oh, "order", "ордер"), _col(oh, "s / l", "s/l"), _col(oh, "t / p", "t/p")
        for r in orders:
            sl_by_order[r[oc]] = (_num(r[sc]), _num(r[tc]) if tc is not None else None)
    trades, open_ = [], {}
    for r in deals:
        d = r[c["dir"]].lower()
        sym = r[c["symbol"]]
        if not sym:
            continue
        if d in ("in", "вход"):
            sl, tp = sl_by_order.get(r[c["order"]], (None, None))
            open_.setdefault(sym, []).append({"symbol": sym, "direction": "long" if r[c["type"]].lower() in ("buy", "покупка") else "short",
                                               "entry_time": _ts(r[c["time"]]), "entry": _num(r[c["price"]]), "sl": sl, "tp": tp,
                                               "comment": r[c["comment"]] if c["comment"] is not None else ""})
        elif d in ("out", "выход", "in/out") and open_.get(sym):
            t = open_[sym].pop(0)
            t.update(exit_time=_ts(r[c["time"]]), exit=_num(r[c["price"]]), profit=_num(r[c["profit"]]))
            risk = abs(t["entry"] - t["sl"]) if t["sl"] else None
            t["r"] = round((t["exit"] - t["entry"]) / risk * (1 if t["direction"] == "long" else -1), 3) if risk else None
            trades.append(t)
    if not trades:
        raise ValueError("в отчёте нет закрытых сделок")
    return trades, period


def _base(s):
    return re.sub(r"[^A-Z0-9]", "", s.split(":")[-1].upper())


async def save(name, raw, app_symbol=None):
    trades, period = parse(raw)
    mt5_sym = trades[0]["symbol"]
    if not app_symbol:
        cfg = await bo.config()
        b = _base(mt5_sym)
        app_symbol = next((s for s in cfg["symbols"] if _base(s) == b or b.startswith(_base(s)) or _base(s).startswith(b)), None)
    doc = {"id": new_id(), "name": name, "uploaded_at": now_iso(), "mt5_symbol": mt5_sym, "app_symbol": app_symbol,
           "trades": trades, "period": period, "summary": metrics([t["r"] for t in trades if t["r"] is not None]),
           "profit": round(sum(t["profit"] or 0 for t in trades), 2)}
    await db.mt5_reports.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc


def _app(e):
    tr = e["trade"]
    g = GROUP.get(tr["status"]) or ("closed" if tr.get("result_r") is not None else "pending")
    return {"id": e["id"], "entry_t": tr["entry_t"], "entry": tr["entry"], "sl": tr["sl"], "tp": tr["tp"], "status": tr["status"],
            "r": tr["result_r"], "direction": tr["direction"], "group": g}


async def compare(rid):
    """MT5 report has closed trades only -> counts/R are compared on closed app trades of the report period; open, pending,
    cancelled and out-of-period app trades are reported separately."""
    rep = await db.mt5_reports.find_one({"id": rid}, {"_id": 0})
    if not rep:
        return None
    mt = rep["trades"]
    per = rep.get("period")
    t0, t1 = per or (min(t["entry_time"] for t in mt) - 86400, max(t["exit_time"] or t["entry_time"] for t in mt) + 86400)
    allev = [_app(e) for e in bo.dedupe(await db.breakouts.find({"symbol": rep["app_symbol"], "trade.rr": {"$ne": None}}, {"_id": 0}).to_list(5000))]
    app = [a for a in allev if t0 <= a["entry_t"] + H4 <= t1]
    used, rows = set(), []
    for t in mt:
        best = None
        for a in app:
            if a["id"] in used or a["group"] not in ("closed", "open") or a["direction"] != t["direction"]:
                continue
            dt = abs(t["entry_time"] - (a["entry_t"] + H4))
            if dt <= MATCH_WINDOW and (not best or dt < best[0]):
                best = (dt, a)
        if best:
            a = best[1]
            used.add(a["id"])
            rows.append({"match": "both", "mt5": t, "app": a, "offset_h": round((t["entry_time"] - a["entry_t"] - H4) / 3600, 1)})
        else:
            rows.append({"match": "mt5_only", "mt5": t, "app": None})
    rows += [{"match": "app_only", "mt5": None, "app": a} for a in app if a["id"] not in used]
    rows.sort(key=lambda r: (r["mt5"] or {}).get("entry_time") or (r["app"]["entry_t"] + H4))
    both = [r for r in rows if r["match"] == "both"]
    same = [r for r in both if r["app"]["r"] is not None and r["mt5"]["r"] is not None and (r["app"]["r"] > 0) == (r["mt5"]["r"] > 0)]
    closed = [a for a in app if a["group"] == "closed"]
    grp = {g: sum(1 for a in app if a["group"] == g) for g in ("open", "pending", "cancelled")}
    return {"report": {k: rep.get(k) for k in ("id", "name", "uploaded_at", "mt5_symbol", "app_symbol", "summary", "profit")},
            "period": [t0, t1], "period_from": "report" if per else "trades",
            "mt5": metrics([t["r"] for t in mt if t["r"] is not None]),
            "app": metrics([a["r"] for a in closed if a["r"] is not None]),
            "closed": {"mt5": len(mt), "app": len(closed), "matched": sum(1 for r in both if r["app"]["group"] == "closed")},
            "groups": grp, "outside": {"before": sum(1 for a in allev if a["entry_t"] + H4 < t0), "after": sum(1 for a in allev if a["entry_t"] + H4 > t1)},
            "matched": len(both), "mt5_only": sum(1 for r in rows if r["match"] == "mt5_only"),
            "app_only": sum(1 for r in rows if r["match"] == "app_only" and r["app"]["group"] == "closed"), "same_outcome": len(same),
            "match_rate": round(len(both) / max(len(mt), 1) * 100, 1), "rows": rows}


async def match_for(rid, ev_id):
    """MT5 trade matched to the given app breakout event, with times shifted to UTC by the report's median offset."""
    c = await compare(rid)
    if not c:
        return None
    offs = sorted(r["offset_h"] for r in c["rows"] if r["match"] == "both")
    off = offs[len(offs) // 2] if offs else 0
    row = next((r for r in c["rows"] if r["match"] == "both" and r["app"]["id"] == ev_id), None)
    if not row:
        return {"found": False, "offset_h": off}
    t = row["mt5"]
    sh = int(off * 3600)
    return {"found": True, "offset_h": off, "direction": t["direction"], "entry": t["entry"], "exit": t["exit"], "sl": t["sl"], "tp": t["tp"],
            "r": t["r"], "entry_t": t["entry_time"] - sh, "exit_t": (t["exit_time"] - sh) if t["exit_time"] else None, "report": c["report"]["name"]}
