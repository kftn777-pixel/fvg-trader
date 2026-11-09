"""Backtest «как в автоторговле»: historical signals (engine backtest + W-breakout history) replayed in time order through the
current autotrade rules — sources on/off, «Одна сделка на пару», «Макс. открытых», daily stop, risk % of a compounding deposit.
A signal occupies its slot from the close of the signal bar until the close of its exit bar (pending limits count as open orders)."""
import asyncio
import hashlib
import time
from bisect import bisect_right
from datetime import datetime, timezone
import autotrade as at
import breakout as bo
import bo_analysis as boa
from core import db, get_settings, save_settings, now_iso
from candles import get_candles
from engine import engine_params
from stats import metrics
from tenant import PerUser, UserLock

H4 = 4 * 3600
REASONS = {"margin": "не хватает маржи (уровень маржи упал бы до Margin Call)", "margin_guard": "защита маржи: запас до Margin Call упал бы ниже порога",
           "engine_off": "пара или стратегия отключена в движке", "vision": "фото-фильтр ИИ: прогноз тейка ниже порога", "bo_filtered": "пробой не проходит фильтры или инструмент без уведомлений",
           "source_off": "источник сигналов выключен", "pair_busy": "по паре уже есть сделка", "max_open": "лимит открытых сделок",
           "daily_stop": "дневной стоп"}
SRC_RU = {"main": "движок", "bo": "пробой W"}
DEFAULT_DEPOSIT = 10000.0
_cache = PerUser({"key": None, "at": 0, "res": None})
_lock = UserLock()
TTL = 600
_fill = PerUser({"task": None, "total": 0, "left": 0, "failed": 0})


def _ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


async def deposit():
    return float((await get_settings()).get("bt_deposit") or DEFAULT_DEPOSIT)


async def set_deposit(v):
    await save_settings({"bt_deposit": float(v)})
    _cache["key"] = None


def _gt(doc, gs):
    doc = doc or {}
    return (doc.get("t") if doc.get("v") == gs else None), doc.get("hit"), (doc.get("w") if doc.get("v") == gs else None)


async def signals(cut=None):
    import vision
    import grid
    import chartgrid
    cut = await vision.bt_cut_ids() if cut is None else cut
    ac = await at.config()
    gs, cs = grid.sig(grid.params(ac)), chartgrid.sig(chartgrid.params(ac))
    cg = lambda d: d if d and d.get("v") == cs else None  # noqa: E731
    s = await get_settings()
    P = engine_params(s)
    off_pairs, blocked = set(s.get("disabled_pairs") or []), set(P.get("blocked") or [])
    out = []
    q = {"source": "backtest", "origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}}
    async for t in db.trades.find(q, {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "setup_time": 1, "closed_time": 1, "result_r": 1,
                                      "entry": 1, "sl": 1, "tp": 1, "fill_t": 1, "phase": 1, "grid": 1, "cgrid": 1}):
        t0 = _ts(t["setup_time"]) + H4
        off = t["symbol"] in off_pairs or not P["enabled"].get(t["strategy"], True) or f"{t['symbol']}|{t['strategy']}" in blocked
        out.append({"src": "main", "id": t["id"], "symbol": t["symbol"], "kind": t["strategy"], "dir": t["direction"], "t0": t0,
                    "t1": max(_ts(t["closed_time"]) + H4, t0), "r": t["result_r"], "pre": "engine_off" if off else ("vision" if t["id"] in cut else None),
                    "entry": t.get("entry"), "sl": t.get("sl"), "tp": t.get("tp"), "fill": t.get("fill_t"), "phase": t.get("phase"),
                    "gt": _gt(t.get("grid"), gs)[0], "ghit": _gt(t.get("grid"), gs)[1], "wt": _gt(t.get("grid"), gs)[2], "cg": cg(t.get("cgrid"))})
    cfg = await bo.config()
    f, muted = boa.filters(cfg), cfg.get("muted") or []
    evs = await db.breakouts.find({"backfill": True, "trade.status": {"$in": list(bo.CLOSED)}, "trade.result_r": {"$ne": None}},
                                  {"_id": 0, "charts": 0, "base": 0, "analysis": 0, "why": 0}).to_list(50000)
    for e in bo.dedupe(evs):
        tr = e["trade"]
        t0 = tr["order_t"] + H4
        out.append({"src": "bo", "id": e["id"], "symbol": e["symbol"], "kind": e.get("name") or e["symbol"], "dir": tr["direction"], "t0": t0,
                    "t1": max((tr.get("exit_t") or tr["order_t"]) + H4, t0), "r": tr["result_r"], "pre": None if boa.passes(e, f, muted) else "bo_filtered",
                    "entry": tr.get("entry"), "sl": tr.get("sl"), "tp": tr.get("tp"), "fill": tr.get("entry_t"),
                    "gt": _gt(tr.get("grid"), gs)[0], "ghit": _gt(tr.get("grid"), gs)[1], "wt": _gt(tr.get("grid"), gs)[2], "cg": cg(tr.get("cgrid"))})
    for x in out:
        x["base"] = at._base(x["symbol"])
        x["ckey"] = grid.ckey(x["base"], x["kind"] if x["src"] == "main" else "BO")
        x["rr"] = grid.rr(x["entry"], x["sl"], x["tp"])
    return out


def _apply_wtp(sigs, c):
    """«Цель — W фрактал» for the chosen strategies: R / grid replays / take of every signal with a valid W fractal become the W ones."""
    import wtarget
    import grid
    n, gain = 0, 0.0
    for x in sigs:
        st = x["kind"] if x["src"] == "main" else "BO"
        if x.get("wt") and wtarget.on_for(c, st):
            gain += x["wt"]["r"] - x["r"]
            n += 1
            x["r_tp0"], x["r"], x["gt"], x["ghit"], x["tp"] = x["r"], x["wt"]["r"], x["wt"]["t"], x["wt"].get("hit"), x["wt"]["tp"]
            x["rr"] = grid.rr(x["entry"], x["sl"], x["tp"])
            x["t1"] = max(x["t0"], x["wt"]["end"] + H4) if x["wt"].get("end") else x["t1"]
    have = sum(1 for x in sigs if x.get("wt"))
    return {"on": bool(c.get("wtp")), "strats": c.get("wtp_strats") or wtarget.STRATS, "changed": n, "gain_r": round(gain, 2), "with_w": have}


def _apply_cgrid(sigs, c, rec):
    """«Торговать по графику» on: R of every signal with chart levels (all combos, or only those with a gain on both halves) becomes its
    walk-forward chart-grid replay (the W-target one when the W target moved its take); such signals skip the usual grid."""
    import chartgrid
    g = chartgrid.params(c)
    on = bool(c.get("cgrid"))
    n = hit = 0
    gain = 0.0
    for x in sigs:
        d = x.get("cg")
        if not (on and d) or (g["only_gain"] and x["ckey"] not in rec):
            continue
        v = d.get("w") if "r_tp0" in x else d
        if not (v and v.get("lv")):
            continue
        x["cg_pre"], x["cgd"] = x["r"], True
        x["r0"], x["r"] = x.get("r0", x["r"]), v["r"]
        gain += v["r"] - x["cg_pre"]
        n += 1
        hit += 1 if v.get("hit") else 0
    return {"on": on, "only_gain": g["only_gain"], "applied": n, "hit": hit, "gain_r": round(gain, 2),
            "computed": sum(1 for x in sigs if x.get("cg")), "total": len(sigs)}


def _apply_grid(sigs, c):
    """With «Сетка закрытия» on: R of every signal (all combos or only the chosen pair × strategy) becomes its grid replay result
    (trailing distance: the one applied to the combo, else the default)."""
    import grid
    g = grid.params(c)
    on, only = bool(c.get("grid")), bool(c.get("grid_rec"))
    keys, tmap = set(c.get("grid_keys") or []), c.get("trail_map") or {}
    n, gain = 0, 0.0
    for x in sigs:
        if x.get("gt") and not (grid.rr_ok(g, x["rr"]) and grid.scope_ok(g, x["ckey"])):
            x["gt"], x["ghit"] = {k: x["r"] for k in x["gt"]}, False
        if on and x.get("gt") and not x.get("cgd") and (not only or x["ckey"] in keys):
            v = grid.tkey(tmap.get(x["ckey"], g["trail_r"])) if g["trail"] else "off"
            rg = x["gt"].get(v, x["gt"]["off"])
            gain += rg - x["r"]
            n += 1 if x.get("ghit") else 0
            x["r0"], x["r"] = x["r"], rg
    have = sum(1 for x in sigs if x.get("gt"))
    tb = grid.table(sigs, g, bool(c.get("grid_oos")))
    return {"on": on, "rec_only": only, "hit": n, "gain_r": round(gain, 2), "computed": have, "total": len(sigs), "rows": tb["rows"],
            "mid": _iso(tb["mid"]) if tb["mid"] else None, "oos": bool(c.get("grid_oos")),
            "rec": [r for r in tb["rows"] if r["rec"]], "all_gain_r": round(sum(x["gt"]["off"] - x.get("r0", x["r"]) for x in sigs if x.get("gt")), 2)}


def _midnight(t):
    d = datetime.fromtimestamp(t, at.MSK)
    return datetime(d.year, d.month, d.day, tzinfo=at.MSK).timestamp()


def _fr(o, t, px):
    """R of an open trade valued at price px at time t (0 while its limit is not filled yet)."""
    if o.get("fill") and o["fill"] + H4 > t:
        return 0.0
    risk = abs((o.get("entry") or 0) - (o.get("sl") or 0))
    return round((px - o["entry"]) / risk * (1 if o["dir"] == "long" else -1), 3) if risk else None


def _r_at(o, px):
    """R of an open trade closed by a reversal at price px."""
    return _fr(o, o["rev_t"], px)


def _key(x):
    return f"{x['src']}|{x['symbol']}|{x['kind']}"


MARGIN_DEFAULT = {"on": True, "lev": 100.0, "mc": 100.0, "manual": False, "guard": False, "guard_pct": 30.0, "guard_mode": "close"}
GUARD_MODES = {"skip": "не брать новые сделки", "close": "не брать новые и закрывать худшие", "replace": "заменять худшие лучшими"}
_px = {"at": 0.0, "key": None, "fn": None}


async def margin_cfg():
    """Cross-margin model: leverage and Margin Call level (% margin level) from the MT5 account when the EA reported them, else manual."""
    m = {**MARGIN_DEFAULT, **((await get_settings()).get("bt_margin") or {})}
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "leverage": 1, "mc_level": 1, "so_level": 1, "so_mode": 1}) or {}
    pct = ea.get("so_mode", 0) == 0
    src = {"lev_src": "manual", "mc_src": "manual", "mt5_lev": ea.get("leverage"), "mt5_mc": ea.get("mc_level") if pct else None}
    if not m["manual"] and src["mt5_lev"]:
        m["lev"], src["lev_src"] = float(src["mt5_lev"]), "mt5"
    if not m["manual"] and src["mt5_mc"]:
        m["mc"], src["mc_src"] = float(src["mt5_mc"]), "mt5"
    return {**m, **src, "so": ea.get("so_level") if pct else None}


def _margin(x, risk, mg):
    d = abs((x.get("entry") or 0) - (x.get("sl") or 0))
    return risk * x["entry"] / d / mg["lev"] if d and x.get("entry") else 0.0


def replay(sigs, c, dep, price=None, mg=None):
    """Pure function: chronological portfolio replay. Returns taken/skipped signals, balance curve, drawdown.
    pair_mode=reverse: an opposite signal closes the open trade of the pair at the H4 close (price(symbol, t)) and is taken.
    Margin guard (mg.guard): keeps «до Margin Call» ≥ guard_pct — skip new trades / close the worst (lowest total R of pair+strategy) / replace them."""
    sigs = sorted([dict(x) for x in sigs], key=lambda x: (x["t0"], x["src"], x["id"]))
    st = {"bal": dep, "peak": dep, "dd": 0.0, "g": (sigs[0]["t0"] // H4) * H4 if sigs else 0}
    open_, curve, taken, skipped, cuts = [], [], [], [], []
    mm = {"min": None, "t": None, "level": None, "series": []}
    on = bool(mg and mg.get("on"))
    gd = bool(on and price and mg.get("guard"))
    gmode, gpct = (mg.get("guard_mode") or "close", float(mg.get("guard_pct") or 0)) if gd else (None, 0.0)
    score = {}
    for x in sigs if gd else []:
        score[_key(x)] = score.get(_key(x), 0) + (x["r"] or 0)

    def fr(o, t):
        px = price(o["symbol"], t) if price else None
        return None if px is None else _fr(o, t, px)

    def floating(t):
        if not price:
            return 0.0
        return sum(o["risk"] * r for o in open_ if (r := fr(o, t)) is not None)

    def used():
        return sum(o.get("margin", 0) for o in open_)

    def dist(eq, u):
        return (eq - u * mg["mc"] / 100) / eq * 100 if eq > 0 else -100.0

    def ok(eq, u):
        return u <= 0 or (eq >= u * max(mg["mc"], 100) / 100 and (not gd or dist(eq, u) >= gpct))

    def point(t, eq=None):
        u = used()
        if not on or u <= 0:
            return
        eq = st["bal"] + floating(t) if eq is None else eq
        d = dist(eq, u)
        mm["series"].append({"t": _iso(t), "dist": round(d, 1), "level": round(eq / u * 100)})
        if mm["min"] is None or d < mm["min"]:
            mm.update(min=round(d, 1), t=_iso(t), level=round(eq / u * 100))

    def close_until(t):
        for x in sorted([o for o in open_ if o["t1"] <= t], key=lambda o: o["t1"]):
            open_.remove(x)
            x["pnl"] = x["r"] * x["risk"]
            st["bal"] += x["pnl"]
            st["peak"] = max(st["peak"], st["bal"])
            st["dd"] = max(st["dd"], (st["peak"] - st["bal"]) / st["peak"] if st["peak"] > 0 else 0)
            curve.append({"t": _iso(x["t1"]), "bal": round(st["bal"], 2)})
            point(x["t1"])

    def worst(t, below=None):
        """Open positions with a price at t, worst first: lowest total R of pair+strategy, then lowest current R."""
        xs = [(o, r) for o in open_ if (r := fr(o, t)) is not None and (below is None or score.get(_key(o), 0) < below)]
        return [o for o, r in sorted(xs, key=lambda p: (score.get(_key(p[0]), 0), p[1], p[0]["id"]))], {o["id"]: r for o, r in xs}

    def cut(plan, rs, t, why, d):
        for o in plan:
            o.update(r0=o["r"], r=rs[o["id"]], t1=t, guard=why, guard_dist=round(d, 1))
            cuts.append(o)
        close_until(t)

    def sweep(t):
        """Every H4 close up to t: natural exits, margin series and (close/replace) forced closing of the worst positions."""
        if not on or not price:
            return
        while True:
            if not open_:
                st["g"] = max(st["g"], (t // H4) * H4)
                return
            g = st["g"] + H4
            if g > t:
                return
            st["g"] = g
            close_until(g)
            if not open_:
                continue
            eq, u = st["bal"] + floating(g), used()
            point(g, eq)
            if gmode in ("close", "replace") and u > 0 and dist(eq, u) < gpct:
                xs, rs = worst(g)
                plan, left = [], u
                for o in xs:
                    if dist(eq, left) >= gpct:
                        break
                    plan.append(o)
                    left -= o.get("margin", 0)
                cut(plan, rs, g, "close", dist(eq, u))

    day, day_start = None, dep
    for x in sigs:
        m = _midnight(x["t0"])
        if m != day:
            sweep(m)
            close_until(m)
            day, day_start = m, st["bal"]
        sweep(x["t0"])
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
        need = _margin(x, risk, mg) if on else 0.0
        if not why and need:
            eq, u = st["bal"] + floating(x["t0"]), used() + need
            if eq < u * max(mg["mc"], 100) / 100:
                why = "margin"
            elif gd and dist(eq, u) < gpct:
                why = "margin_guard"
            if why and gmode == "replace":
                xs, rs = worst(x["t0"], score.get(_key(x), 0))
                plan, left = [], u
                for o in xs:
                    if ok(eq, left):
                        break
                    plan.append(o)
                    left -= o.get("margin", 0)
                if plan and ok(eq, left):
                    cut(plan, rs, x["t0"], "replace", dist(eq, u))
                    why = None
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
            "cuts": cuts, "score": score,
            "margin": {k: mm[k] for k in ("min", "t", "level")} | {"series": _thin_keep(mm["series"])} if on else None}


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


def _guard(r, mg, sk):
    cuts = r["cuts"]
    g = [x for x in sk if x["reason"] == "margin_guard"]
    rows = [{"t": _iso(x["t1"]), "src_ru": SRC_RU[x["src"]], "symbol": x["symbol"], "kind": x["kind"], "dir": x["dir"], "by": x["guard"],
             "score": round(r["score"].get(_key(x), 0), 2), "r": x["r"], "r0": x["r0"], "pnl": round(x["pnl"], 2), "dist": x["guard_dist"]}
            for x in sorted(cuts, key=lambda x: -x["t1"])[:300]]
    return {"on": bool(mg.get("on") and mg.get("guard")), "mode": mg.get("guard_mode"), "mode_ru": GUARD_MODES.get(mg.get("guard_mode"), ""),
            "pct": mg.get("guard_pct"), "skipped": len(g), "skipped_r": round(sum(x["r"] for x in g), 2),
            "closed": sum(1 for x in cuts if x["guard"] == "close"), "replaced": sum(1 for x in cuts if x["guard"] == "replace"),
            "r_closed": round(sum(x["r"] for x in cuts), 2), "r_held": round(sum(x["r0"] for x in cuts), 2),
            "pnl_closed": round(sum(x["pnl"] for x in cuts), 2), "rows": rows}


async def run():
    import vision
    c, dep, cut = await at.config(), await deposit(), await vision.bt_cut_ids()
    key = (dep, *(str(c.get(k)) for k in ("risk_pct", "max_open", "daily_loss_pct", "one_per_pair", "sources", "pair_mode")),
           await db.trades.count_documents({"source": "backtest"}), await db.breakouts.count_documents({"backfill": True}),
           str((await get_settings()).get("engine", {}).get("blocked")), str((await get_settings()).get("disabled_pairs")), hash(frozenset(cut)))
    mg = await margin_cfg()
    import grid
    gs = grid.sig(grid.params(c))
    gcount = await db.trades.count_documents({"source": "backtest", "grid.v": gs}) + await db.breakouts.count_documents({"backfill": True, "trade.grid.v": gs})
    import chartgrid
    cs = chartgrid.sig(chartgrid.params(c))
    ccount = await db.trades.count_documents({"source": "backtest", "cgrid.v": cs}) + await db.breakouts.count_documents({"backfill": True, "trade.cgrid.v": cs})
    rec = await chartgrid.rec_keys()
    key = (*key, str(mg), await _price_ver(), *(str(c.get(k)) for k in ("grid", "grid_rec", "grid_cfg", "grid_keys", "trail_map", "grid_oos", "wtp", "wtp_strats",
                                                                        "cgrid", "cgrid_cfg")), gcount, ccount, hash(frozenset(rec)))
    key = (*key, await _last_id(db.trades, {"source": "backtest"}), await _last_id(db.breakouts, {"backfill": True}))
    if _cache["key"] == key and time.time() - _cache["at"] < TTL:
        return _cache["res"]
    async with _lock:
        if _cache["key"] == key and time.time() - _cache["at"] < TTL:
            return _cache["res"]
        sigs = await signals(cut)
        plain, no_cg, wres, cres, gres = await asyncio.to_thread(_prepare, sigs, c, rec)
        if gres["computed"] < gres["total"]:
            await grid.ensure(c)
        if c.get("cgrid") and cres["computed"] < cres["total"]:
            await chartgrid.ensure(c)
        rev = c.get("one_per_pair", True) and c.get("pair_mode") == "reverse"
        price = await _prices(sigs) if rev or mg["on"] else None
        res, aux = await asyncio.to_thread(_finish, sigs, plain, no_cg, wres, cres, gres, c, dep, price, mg, rec)
        res["margin"]["prices"] = await prices_status(sigs) if price else None
        _cache.update(key=key, at=time.time(), res=res, aux=aux)
        return res


async def _last_id(col, q):
    d = await col.find_one(q, {"_id": 1}, sort=[("_id", -1)])
    return str(d["_id"]) if d else None


def _prepare(sigs, c, rec):
    plain = [dict(x) for x in sigs] if c.get("wtp") else None
    wres = _apply_wtp(sigs, c)
    no_cg = [dict(x) for x in sigs] if c.get("cgrid") else None
    cres = _apply_cgrid(sigs, c, rec)
    gres = _apply_grid(sigs, c)
    return plain, no_cg, wres, cres, gres


def _finish(sigs, plain, no_cg, wres, cres, gres, c, dep, price, mg, rec):
    """CPU part of run() — kept off the event loop so the site stays responsive while it is computed."""
    r = replay(sigs, c, dep, price, mg)
    gres["final"], gres["taken_r"] = round(r["final"], 2), metrics([x["r"] for x in r["taken"]])["total_r"]
    if gres["on"]:
        off = replay([{**x, "r": x["r"] if x.get("cgd") else x.get("r0", x["r"])} for x in sigs], c, dep, price, mg)
        gres["final_off"], gres["taken_r_off"] = round(off["final"], 2), metrics([x["r"] for x in off["taken"]])["total_r"]
    if no_cg is not None:
        _apply_grid(no_cg, c)
        off = replay(no_cg, c, dep, price, mg)
        cres.update(final=round(r["final"], 2), final_off=round(off["final"], 2), taken_r=gres["taken_r"], taken_r_off=metrics([x["r"] for x in off["taken"]])["total_r"])
    if plain is not None:
        _apply_cgrid(plain, c, rec)
        _apply_grid(plain, c)
        off = replay(plain, c, dep, price, mg)
        wres.update(final=round(r["final"], 2), final_off=round(off["final"], 2), taken_r=gres["taken_r"], taken_r_off=metrics([x["r"] for x in off["taken"]])["total_r"])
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
           "excluded_main": [x["id"] for x in sk if x["src"] == "main"], "guard_r": {x["id"]: x["r"] for x in r["cuts"] if x["src"] == "main"},
           "grid": gres, "wtp": wres, "cgrid": cres,
           "grid_r": {x["id"]: x["r"] for x in sigs if x["src"] == "main" and (("r0" in x and x["r0"] != x["r"]) or ("r_tp0" in x and x["r_tp0"] != x["r"]))},
           "margin": {**(r["margin"] or {"min": None}), "cfg": mg, "guard": _guard(r, mg, sk), "prices": None}}
    score = {}
    for x in sigs:
        score[_key(x)] = score.get(_key(x), 0) + (x["r"] or 0)
    return res, {"risk": {x["id"]: x["risk"] for x in tk if x["src"] == "main"}, "dep": dep, "pct": c["risk_pct"], "score": score,
                 "ct": [_ts(p["t"]) for p in r["curve"]], "cb": [p["bal"] for p in r["curve"]]}


async def scores():
    """Total R of every pair+strategy (src|symbol|kind) over the whole backtest — the margin guard closes the lowest first."""
    await run()
    return _cache["aux"]["score"]


async def risk_at():
    """Risk $ of a backtest engine trade as in «Как в автоторговле»: taken → its risk at entry, else balance at the signal × risk %."""
    await run()
    a = _cache["aux"]

    def f(t):
        if t.get("id") in a["risk"]:
            return a["risk"][t["id"]]
        i = bisect_right(a["ct"], _ts(t["setup_time"]) + H4)
        return (a["cb"][i - 1] if i else a["dep"]) * a["pct"] / 100
    return f


async def summary():
    """Short result for comparing installs (data transfer fingerprint)."""
    r = await run()
    m, g = r["margin"], r["margin"]["guard"]
    return {"final": r["final"], "max_dd_pct": r["max_dd_pct"], "taken": r["taken"], "signals": r["signals"], "margin_min": m.get("min"),
            "lev": m["cfg"]["lev"], "mc": m["cfg"]["mc"], "guard": f"{g['pct']:g}% · {g['mode_ru']}" if g["on"] else None}


async def _price_ver():
    docs = await db.bt_prices.find({}, {"_id": 1, "at": 1}).sort("_id", 1).to_list(None)
    return hashlib.sha1(str([(d["_id"], d.get("at")) for d in docs]).encode()).hexdigest()[:12]


def _spans(sigs):
    out = {}
    for x in sigs:
        a, b = out.get(x["symbol"], (x["t0"], x["t1"]))
        out[x["symbol"]] = (min(a, x["t0"]), max(b, x["t1"]))
    return out


def _gap(doc, a, b, now):
    """Stored H4 closes do not cover the signals of the symbol (weekend slack) and were not refetched in the last 12 h."""
    if doc and doc.get("tried", 0) + 43200 > now:
        return False
    return not doc or not doc.get("t0") or doc["t0"] > a - H4 + 3 * 86400 or doc["t1"] + H4 < min(b, now - H4) - 4 * 86400


async def _merge(sym, bars, tried=False):
    """Adds bars to the persistent store; stored closes never change, so every install with the same store replays the same."""
    doc = await db.bt_prices.find_one({"_id": sym}) or {"t": [], "c": []}
    now = time.time()
    m = {int(b["t"]): b["c"] for b in bars if b.get("c") is not None and b["t"] + H4 <= now}
    m.update(zip(doc["t"], doc["c"]))
    ts = sorted(m)
    new = {"_id": sym, "t": ts, "c": [m[t] for t in ts], "t0": ts[0] if ts else None, "t1": ts[-1] if ts else None,
           "at": now_iso() if len(ts) != len(doc["t"]) else doc.get("at"), "tried": now if tried else doc.get("tried", 0)}
    await db.bt_prices.replace_one({"_id": sym}, new, upsert=True)


async def _fill_run(todo):
    sem = asyncio.Semaphore(3)

    async def one(sym, n):
        async with sem:
            try:
                bars = (await asyncio.wait_for(get_candles(sym, "H4", n), 90))[0]
            except Exception:  # noqa: BLE001
                bars, _fill["failed"] = [], _fill["failed"] + 1
            await _merge(sym, bars, tried=True)
            _fill["left"] -= 1
    try:
        await asyncio.gather(*(one(s, n) for s, n in todo))
    finally:
        _px["key"], _cache["key"] = None, None


async def _prices(sigs):
    """H4 closes per symbol for reversal exits and floating P&L (closed bar at or before t) from the persistent store bt_prices.
    Missing history is seeded from the candle cache and fetched in the background."""
    spans, now = _spans(sigs), time.time()
    meta = {d["_id"]: d for d in await db.bt_prices.find({"_id": {"$in": list(spans)}}, {"t": 0, "c": 0}).to_list(None)}
    gaps = [s for s, (a, b) in spans.items() if _gap(meta.get(s), a, b, now)]
    for s in gaps:
        if s not in meta:
            doc = await db.candle_cache.find_one({"_id": f"tradingview:{s}:H4"}, {"candles": 1})
            await _merge(s, (doc or {}).get("candles") or [])
    if gaps and not (_fill["task"] and not _fill["task"].done()):
        todo = [(s, int(min(5000, max(500, (now - spans[s][0]) / H4 * 0.75 + 100)))) for s in gaps]
        _fill.update(total=len(todo), left=len(todo), failed=0)
        _fill["task"] = asyncio.create_task(_fill_run(todo))
    key = (frozenset(spans), await _price_ver())
    if _px["key"] == key and time.time() - _px["at"] < 1800:
        return _px["fn"]
    bars = {d["_id"]: (d["t"], d["c"]) for d in await db.bt_prices.find({"_id": {"$in": list(spans)}}, {"t": 1, "c": 1}).to_list(None)}

    def price(sym, t):
        ts, cs = bars.get(sym) or ((), ())
        i = bisect_right(ts, t - H4)
        return cs[i - 1] if i else None
    _px.update(at=time.time(), key=key, fn=price)
    return price


async def prices_status(sigs):
    spans = _spans(sigs)
    meta = {d["_id"]: d for d in await db.bt_prices.find({"_id": {"$in": list(spans)}}, {"t": 0, "c": 0}).to_list(None)}
    ok = sum(1 for s, (a, b) in spans.items() if meta.get(s, {}).get("t0") and not _gap({**meta[s], "tried": 0}, a, b, time.time()))
    busy = bool(_fill["task"] and not _fill["task"].done())
    return {"symbols": len(spans), "covered": ok, "loading": busy, "left": _fill["left"] if busy else 0, "failed": _fill["failed"]}


async def excluded_ids():
    return set((await run())["excluded_main"])


async def overrides():
    """Final R of engine trades changed by the take-profit grid or the margin guard ({trade id: R})."""
    r = await run()
    return {**r["grid_r"], **r["guard_r"]}


async def as_view(trades, source, as_auto):
    """Trades exactly as «Статистика» counts them for a source tab (shared with the public showcase)."""
    if source not in ("all", "backtest"):
        return trades
    import vision
    excl = await excluded_ids() if as_auto else await vision.bt_cut_ids()
    trades = [t for t in trades if t["id"] not in excl]
    if not as_auto:
        return trades
    gr = await overrides()
    return [{**t, "result_r": gr[t["id"]]} if t["id"] in gr else t for t in trades]


async def guard_overrides():
    """R of engine trades closed early by the margin guard ({trade id: R at close})."""
    return (await run())["guard_r"]
