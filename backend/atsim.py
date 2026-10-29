"""Backtest «как в автоторговле»: historical signals (engine backtest + W-breakout history) replayed in time order through the
current autotrade rules — sources on/off, «Одна сделка на пару», «Макс. открытых», daily stop, risk % of a compounding deposit.
A signal occupies its slot from the close of the signal bar until the close of its exit bar (pending limits count as open orders)."""
import time
from bisect import bisect_right
from datetime import datetime, timezone
import autotrade as at
import breakout as bo
import bo_analysis as boa
from core import db, get_settings, save_settings
from candles import get_candles
from engine import engine_params
from stats import metrics
from tenant import PerUser

H4 = 4 * 3600
REASONS = {"margin": "не хватает маржи (уровень маржи упал бы до Margin Call)", "engine_off": "пара или стратегия отключена в движке", "vision": "фото-фильтр ИИ: прогноз тейка ниже порога", "bo_filtered": "пробой не проходит фильтры или инструмент без уведомлений",
           "source_off": "источник сигналов выключен", "pair_busy": "по паре уже есть сделка", "max_open": "лимит открытых сделок",
           "daily_stop": "дневной стоп"}
SRC_RU = {"main": "движок", "bo": "пробой W"}
DEFAULT_DEPOSIT = 10000.0
_cache = PerUser({"key": None, "at": 0, "res": None})


def _ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


async def deposit():
    return float((await get_settings()).get("bt_deposit") or DEFAULT_DEPOSIT)


async def set_deposit(v):
    await save_settings({"bt_deposit": float(v)})
    _cache["key"] = None


async def signals(cut=None):
    import vision
    cut = await vision.bt_cut_ids() if cut is None else cut
    s = await get_settings()
    P = engine_params(s)
    off_pairs, blocked = set(s.get("disabled_pairs") or []), set(P.get("blocked") or [])
    out = []
    q = {"source": "backtest", "origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}}
    async for t in db.trades.find(q, {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "setup_time": 1, "closed_time": 1, "result_r": 1,
                                      "entry": 1, "sl": 1, "fill_t": 1, "phase": 1}):
        t0 = _ts(t["setup_time"]) + H4
        off = t["symbol"] in off_pairs or not P["enabled"].get(t["strategy"], True) or f"{t['symbol']}|{t['strategy']}" in blocked
        out.append({"src": "main", "id": t["id"], "symbol": t["symbol"], "kind": t["strategy"], "dir": t["direction"], "t0": t0,
                    "t1": max(_ts(t["closed_time"]) + H4, t0), "r": t["result_r"], "pre": "engine_off" if off else ("vision" if t["id"] in cut else None),
                    "entry": t.get("entry"), "sl": t.get("sl"), "fill": t.get("fill_t"), "phase": t.get("phase")})
    cfg = await bo.config()
    f, muted = boa.filters(cfg), cfg.get("muted") or []
    evs = await db.breakouts.find({"backfill": True, "trade.status": {"$in": list(bo.CLOSED)}, "trade.result_r": {"$ne": None}},
                                  {"_id": 0, "charts": 0, "base": 0, "analysis": 0, "why": 0}).to_list(50000)
    for e in bo.dedupe(evs):
        tr = e["trade"]
        t0 = tr["order_t"] + H4
        out.append({"src": "bo", "id": e["id"], "symbol": e["symbol"], "kind": e.get("name") or e["symbol"], "dir": tr["direction"], "t0": t0,
                    "t1": max((tr.get("exit_t") or tr["order_t"]) + H4, t0), "r": tr["result_r"], "pre": None if boa.passes(e, f, muted) else "bo_filtered",
                    "entry": tr.get("entry"), "sl": tr.get("sl"), "fill": tr.get("entry_t")})
    for x in out:
        x["base"] = at._base(x["symbol"])
    return out


def _midnight(t):
    d = datetime.fromtimestamp(t, at.MSK)
    return datetime(d.year, d.month, d.day, tzinfo=at.MSK).timestamp()


def _r_at(o, px):
    """R of an open trade closed by a reversal at price px (0 if the limit was not filled yet)."""
    if o.get("fill") and o["fill"] + H4 > o["rev_t"]:
        return 0.0
    risk = abs((o.get("entry") or 0) - (o.get("sl") or 0))
    return round((px - o["entry"]) / risk * (1 if o["dir"] == "long" else -1), 3) if risk else None


MARGIN_DEFAULT = {"on": True, "lev": 100.0, "mc": 100.0}
_px = {"at": 0.0, "key": None, "fn": None}


async def margin_cfg():
    """Cross-margin model: leverage and Margin Call level (% margin level) from the MT5 account when the EA reported them, else manual."""
    m = {**MARGIN_DEFAULT, **((await get_settings()).get("bt_margin") or {})}
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "leverage": 1, "mc_level": 1, "so_level": 1, "so_mode": 1}) or {}
    src = {"lev_src": "manual", "mc_src": "manual"}
    if ea.get("leverage"):
        m["lev"], src["lev_src"] = float(ea["leverage"]), "mt5"
    if ea.get("mc_level") and ea.get("so_mode", 0) == 0:
        m["mc"], src["mc_src"] = float(ea["mc_level"]), "mt5"
    return {**m, **src, "so": ea.get("so_level") if ea.get("so_mode", 0) == 0 else None}


def _margin(x, risk, mg):
    d = abs((x.get("entry") or 0) - (x.get("sl") or 0))
    return risk * x["entry"] / d / mg["lev"] if d and x.get("entry") else 0.0


def replay(sigs, c, dep, price=None, mg=None):
    """Pure function: chronological portfolio replay. Returns taken/skipped signals, balance curve, drawdown.
    pair_mode=reverse: an opposite signal closes the open trade of the pair at the H4 close (price(symbol, t)) and is taken."""
    sigs = sorted([dict(x) for x in sigs], key=lambda x: (x["t0"], x["src"], x["id"]))
    st = {"bal": dep, "peak": dep, "dd": 0.0}
    open_, curve, taken, skipped = [], [], [], []
    mm = {"min": None, "t": None, "level": None, "series": []}

    def floating(t):
        if not price:
            return 0.0
        out = 0.0
        for o in open_:
            px, d = price(o["symbol"], t), abs((o.get("entry") or 0) - (o.get("sl") or 0))
            if px is not None and d:
                out += o["risk"] * (px - o["entry"]) * (1 if o["dir"] == "long" else -1) / d
        return out

    def point(t):
        used = sum(o.get("margin", 0) for o in open_)
        if not mg or used <= 0:
            return
        eq = st["bal"] + floating(t)
        dist = (eq - used * mg["mc"] / 100) / eq * 100 if eq > 0 else -100.0
        mm["series"].append({"t": _iso(t), "dist": round(dist, 1), "level": round(eq / used * 100)})
        if mm["min"] is None or dist < mm["min"]:
            mm.update(min=round(dist, 1), t=_iso(t), level=round(eq / used * 100))

    def close_until(t):
        for x in sorted([o for o in open_ if o["t1"] <= t], key=lambda o: o["t1"]):
            open_.remove(x)
            x["pnl"] = x["r"] * x["risk"]
            st["bal"] += x["pnl"]
            st["peak"] = max(st["peak"], st["bal"])
            st["dd"] = max(st["dd"], (st["peak"] - st["bal"]) / st["peak"] if st["peak"] > 0 else 0)
            curve.append({"t": _iso(x["t1"]), "bal": round(st["bal"], 2)})
            point(x["t1"])

    day, day_start = None, dep
    for x in sigs:
        m = _midnight(x["t0"])
        if m != day:
            close_until(m)
            day, day_start = m, st["bal"]
        close_until(x["t0"])
        why = x["pre"] or (None if c["sources"].get(x["src"], True) else "source_off")
        same = [o for o in open_ if o["base"] == x["base"]]
        if not why and c.get("one_per_pair", True) and same:
            why = "pair_busy"
            if c.get("pair_mode") == "reverse" and price and all(o["dir"] != x["dir"] for o in same):
                rs = []
                for o in same:
                    o["rev_t"] = x["t0"]
                    px = price(o["symbol"], x["t0"])
                    rs.append(px is not None and _r_at(o, px))
                if all(r is not None and r is not False for r in rs):
                    for o, r in zip(same, rs):
                        o.update(r=r, t1=x["t0"], reversed=True)
                    close_until(x["t0"])
                    why = None
        if not why and len(open_) >= c["max_open"]:
            why = "max_open"
        if not why and st["bal"] - day_start <= -c["daily_loss_pct"] / 100 * day_start:
            why = "daily_stop"
        risk = st["bal"] * c["risk_pct"] / 100
        need = _margin(x, risk, mg) if mg and mg.get("on") else 0.0
        if not why and need and st["bal"] + floating(x["t0"]) < (sum(o.get("margin", 0) for o in open_) + need) * max(mg["mc"], 100) / 100:
            why = "margin"
        if why:
            x["reason"] = why
            skipped.append(x)
            continue
        x["risk"], x["margin"] = risk, need
        open_.append(x)
        taken.append(x)
        point(x["t0"])
    close_until(float("inf"))
    return {"taken": taken, "skipped": skipped, "final": st["bal"], "max_dd": st["dd"], "curve": curve, "reversed": sum(1 for x in taken if x.get("reversed")),
            "margin": {k: mm[k] for k in ("min", "t", "level")} | {"series": _thin_keep(mm["series"])} if mg and mg.get("on") else None}


def _thin_keep(series, n=300):
    """Thinned margin series that always keeps the lowest point."""
    out = _thin(series, n)
    if series:
        low = min(series, key=lambda p: p["dist"])
        if low not in out:
            out = sorted(out + [low], key=lambda p: p["t"])
    return out


def _thin(curve, n=400):
    step = max(1, len(curve) // n)
    return curve[::step] + (curve[-1:] if curve and (len(curve) - 1) % step else [])


def _row(x):
    return {"src": x["src"], "src_ru": SRC_RU[x["src"]], "id": x["id"], "symbol": x["symbol"], "kind": x["kind"], "dir": x["dir"], "t": _iso(x["t0"]),
            "r": x["r"], "reason": x.get("reason"), "reason_ru": REASONS.get(x.get("reason"), ""), "pnl": round(x["pnl"], 2) if "pnl" in x else None}


async def run():
    import vision
    c, dep, cut = await at.config(), await deposit(), await vision.bt_cut_ids()
    key = (dep, *(str(c.get(k)) for k in ("risk_pct", "max_open", "daily_loss_pct", "one_per_pair", "sources", "pair_mode")),
           await db.trades.count_documents({"source": "backtest"}), await db.breakouts.count_documents({"backfill": True}),
           str((await get_settings()).get("engine", {}).get("blocked")), str((await get_settings()).get("disabled_pairs")), hash(frozenset(cut)))
    mg = await margin_cfg()
    key = (*key, str(mg))
    if _cache["key"] == key and time.time() - _cache["at"] < 120:
        return _cache["res"]
    sigs = await signals(cut)
    rev = c.get("one_per_pair", True) and c.get("pair_mode") == "reverse"
    r = replay(sigs, c, dep, await _prices(sigs) if rev or mg["on"] else None, mg)
    tk, sk = r["taken"], r["skipped"]
    by_reason = {k: {"label": v, "n": sum(1 for x in sk if x["reason"] == k), "r": round(sum(x["r"] for x in sk if x["reason"] == k), 2)} for k, v in REASONS.items()}
    days = {}
    for x in tk:
        d = datetime.fromtimestamp(x["t1"], at.MSK).strftime("%Y-%m-%d")
        days[d] = days.get(d, 0) + x["pnl"]
    res = {"deposit": dep, "final": round(r["final"], 2), "return_pct": round((r["final"] / dep - 1) * 100, 2), "max_dd_pct": round(r["max_dd"] * 100, 2),
           "worst_day": round(min(days.values()), 2) if days else 0,
           "period": [_iso(min(x["t0"] for x in sigs)), _iso(max(x["t1"] for x in sigs))] if sigs else None,
           "signals": len(sigs), "taken": len(tk), "skipped_n": len(sk), "reasons": by_reason,
           "metrics": metrics([x["r"] for x in tk]), "all_metrics": metrics([x["r"] for x in sigs]),
           "by_src": {s: {"taken": metrics([x["r"] for x in tk if x["src"] == s]), "all": metrics([x["r"] for x in sigs if x["src"] == s])} for s in SRC_RU},
           "rules": {k: c.get(k) for k in ("risk_pct", "max_open", "daily_loss_pct", "one_per_pair", "sources", "pair_mode")}, "reversed": r["reversed"],
           "curve": _thin(r["curve"]), "skipped": [_row(x) for x in sorted(sk, key=lambda x: -x["t0"])[:300]],
           "excluded_main": [x["id"] for x in sk if x["src"] == "main"], "margin": {**(r["margin"] or {"min": None}), "cfg": mg}}
    _cache.update(key=key, at=time.time(), res=res)
    return res


async def _prices(sigs):
    """H4 closes per symbol for reversal exits and floating P&L (closed bar at or before t); cached 30 min."""
    key = frozenset(x["symbol"] for x in sigs)
    if _px["key"] == key and time.time() - _px["at"] < 1800:
        return _px["fn"]
    bars = {}
    for sym in {x["symbol"] for x in sigs}:
        doc = await db.candle_cache.find_one({"_id": f"tradingview:{sym}:H4"}, {"candles": 1})
        if doc and doc.get("candles"):
            bars[sym] = doc["candles"]
            continue
        try:
            bars[sym] = (await get_candles(sym, "H4", 3000))[0]
        except Exception:  # noqa: BLE001
            bars[sym] = []

    def price(sym, t):
        b = bars.get(sym) or []
        i = bisect_right(b, t - H4, key=lambda c: c["t"])
        return b[i - 1]["c"] if i else None
    _px.update(at=time.time(), key=key, fn=price)
    return price


async def excluded_ids():
    return set((await run())["excluded_main"])
