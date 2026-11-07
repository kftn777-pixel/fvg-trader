"""«Торговать по графику»: a trade is closed in equal parts inside the zone where trades of the same instrument × strategy historically
turned back, before the take. Zone = the narrowest MFE interval (in R) holding half of the past trades that went ≥ 0.3R in profit;
levels = its 10/30/50/70/90 % quantiles × a small correction (current ATR to stop distance vs history, market phase), all below 95 % of
the planned take. Fewer than 15 such trades of the pair × strategy → asset type × strategy. Min lot: fewer parts.
Backtest: every closed trade gets levels only from trades closed before its setup (walk-forward) and is replayed on H4 (grid.sim)."""
import asyncio
import math
from bisect import bisect_left, insort
from collections import defaultdict
import numpy as np
from pymongo import UpdateOne
from analysis import atr
from core import db, now_iso
import grid
from tenant import PerUser

V = 1
DEFAULT = {"levels": 5, "be": True, "only_gain": True}
FLOOR, CAP, GAP, MIN_N, MIN_PH = 0.3, 0.95, 0.05, 15, 10
H4 = grid.H4
SRC_RU = {"pair": "история пары и стратегии", "kind": "история типа актива и стратегии"}
Q_MAIN = {"source": "backtest", "origin": "engine_bt", "status": "closed", "result_r": {"$ne": None}}
Q_BO = {"backfill": True, "trade.result_r": {"$ne": None}}
PROJ = {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "fill_t": 1, "close_t": 1, "outcome": 1,
        "exit_price": 1, "result_r": 1, "cost": 1, "setup_bar": 1, "be": 1, "phase": 1}
_job = PerUser({"task": None, "done": 0, "total": 0, "stage": "", "sig": None, "error": None})


def params(c):
    return {**DEFAULT, **((c or {}).get("cgrid_cfg") or {})}


def sig(g):
    return f"{V}:{int(g['levels'])}:{int(bool(g['be']))}"


def _med(xs):
    return xs[len(xs) // 2] if xs else None


class Hist:
    __slots__ = ("xs", "vr", "ph")

    def __init__(self):
        self.xs, self.vr, self.ph = [], [], defaultdict(list)

    def add(self, mfe, vr, phase):
        if mfe is not None and mfe >= FLOOR:
            insort(self.xs, mfe)
            if phase:
                insort(self.ph[phase], mfe)
        if vr:
            insort(self.vr, vr)


def _pick(hp, hk):
    for h, src in ((hp, "pair"), (hk, "kind")):
        if h and len(h.xs) >= MIN_N:
            return h, src
    return None, None


def zone(xs):
    """Narrowest interval holding half of the trades (sorted MFE ≥ FLOOR)."""
    a = np.asarray(xs, dtype=float)
    m = len(a)
    k = max(2, math.ceil(m / 2))
    i = int(np.argmin(a[k - 1:] - a[:m - k + 1]))
    return a[i:i + k]


def raw(h, n, vr=None, phase=None):
    """Levels in R before the cap and the correction k = volatility × phase (0.8…1.2)."""
    z = zone(h.xs)
    lv = [float(np.quantile(z, (j + 0.5) / n)) for j in range(n)]
    mv = _med(h.vr)
    kv = min(1.15, max(0.85, math.sqrt(vr / mv))) if vr and mv else 1.0
    ph = h.ph.get(phase) or []
    kp = min(1.1, max(0.9, _med(ph) / _med(h.xs))) if len(ph) >= MIN_PH else 1.0
    return {"zone": [round(float(z[0]), 2), round(float(z[-1]), 2)], "raw": [round(x, 3) for x in lv], "k": round(min(1.2, max(0.8, kv * kp)), 3),
            "kv": round(kv, 3), "kp": round(kp, 3), "n_hist": len(h.xs)}


def final(rw, rr):
    """Corrected levels below CAP × planned R:R, from FLOOR, at least GAP apart (capped ones merge)."""
    out = []
    for x in rw["raw"] if rw and rr else []:
        v = round(min(x * rw["k"], CAP * rr), 2)
        if v >= FLOOR and (not out or v - out[-1] >= GAP):
            out.append(v)
    return out


def _items(main, bos):
    import autotrade as at
    from tagdrill import kind_of
    out = []
    for x in main:
        tr = grid._main_tr(x)
        out.append({"k": "m", "id": x["id"], "sym": x["symbol"], "st": x["strategy"], "ph": x.get("phase"), "tr": tr, "r0": x["result_r"], "cost": x.get("cost")})
    for e in bos:
        tr = grid._bo_tr(e["trade"])
        out.append({"k": "b", "id": e["id"], "sym": e["symbol"], "st": "BO", "ph": (e.get("phase") or {}).get("phase"), "tr": tr,
                    "r0": e["trade"]["result_r"], "cost": e["trade"].get("cost")})
    for it in out:
        it["ck"], it["kd"], it["t_in"] = grid.ckey(at._base(it["sym"]), it["st"]), kind_of(it["sym"]), it["tr"].get("t_setup") or 0
        c = it["cost"] or {}
        it["cap"] = max(1, int(c["lots"] / c["vol_min"] + 1e-9)) if c.get("lots") and c.get("vol_min") else None
        it["mfe"] = it["vr"] = None
    return out


def _feat(xs, bars):
    """MFE in R from the fill to the exit bar and ATR(14) H4 before the fill ÷ stop distance."""
    ts = [b["t"] for b in bars]
    for it in xs:
        tr = it["tr"]
        e, risk = tr["entry"], abs((tr["entry"] or 0) - (tr["sl"] or 0))
        if not (risk and tr.get("fill") and tr.get("end") and bars):
            continue
        i, j = bisect_left(ts, tr["fill"]), min(bisect_left(ts, tr["end"]), len(bars) - 1)
        if i >= len(bars) or ts[i] > tr["fill"] + H4 or j < i:
            continue
        lg = tr["dir"] == "long"
        m = max(((b["h"] - e) if lg else (e - b["l"])) for b in bars[i:j + 1]) / risk
        a = atr(bars[max(0, i - 15):i]) if i >= 2 else 0
        it["mfe"], it["vr"] = round(max(m, 0.0), 3), (round(a / risk, 4) if a else None)


def _walk(items, n_max):
    """Levels of every trade from trades closed before its setup; returns the full histories (for the current levels)."""
    hp, hk = defaultdict(Hist), defaultdict(Hist)
    closes = sorted((it for it in items if it["mfe"] is not None), key=lambda it: it["tr"]["end"])
    p = 0
    for it in sorted(items, key=lambda it: it["t_in"]):
        while p < len(closes) and closes[p]["tr"]["end"] < it["t_in"]:
            c = closes[p]
            hp[c["ck"]].add(c["mfe"], c["vr"], c["ph"])
            hk[(c["kd"], c["st"])].add(c["mfe"], c["vr"], c["ph"])
            p += 1
        h, src = _pick(hp.get(it["ck"]), hk.get((it["kd"], it["st"])))
        it["rw"], it["src"] = (raw(h, min(n_max, it["cap"] or n_max), it["vr"], it["ph"]), src) if h else (None, None)
    for c in closes[p:]:
        hp[c["ck"]].add(c["mfe"], c["vr"], c["ph"])
        hk[(c["kd"], c["st"])].add(c["mfe"], c["vr"], c["ph"])
    return hp, hk


def _one(it, tr, bars, ts, be, r_plain):
    rr = grid.rr(tr["entry"], tr["sl"], tr["tp"])
    lv = final(it["rw"], rr)
    if not lv:
        return {"lv": None, "r": r_plain, "hit": False}
    i, j = bisect_left(ts, tr["fill"]), bisect_left(ts, tr["end"])
    gross, hit = grid.sim(tr, bars[i:j + 1], [(x / rr, 1 / len(lv)) for x in lv], be, None)
    if gross is None:
        return {"lv": None, "r": r_plain, "hit": False, "nodata": True}
    return {"lv": lv, "r": grid._net(gross, it["r0"], it["cost"]) if it["k"] == "m" else gross, "hit": hit}


def _sim(xs, bars, be, lvw):
    ts = [b["t"] for b in bars]
    for it in xs:
        it["res"] = _one(it, it["tr"], bars, ts, be, it["r0"]) if bars else {"lv": None, "r": it["r0"], "hit": False, "nodata": True}
        t2 = grid.wt_of(it["tr"], bars, lvw) if bars and lvw else None
        if t2:
            plain = grid._net(t2["r_gross"], it["r0"], it["cost"]) if it["k"] == "m" else t2["r_gross"]
            w = _one(it, t2, bars, ts, be, plain)
            it["w"] = {"r": w["r"], "hit": w["hit"], "lv": w["lv"]}
        else:
            it["w"] = None


def _doc(it, s):
    rw = it.get("rw") or {}
    return {"v": s, "ck": it["ck"], "kd": it["kd"], "st": it["st"], "mfe": it["mfe"], "vr": it["vr"], "ph": it["ph"], "src": it.get("src"),
            "zone": rw.get("zone"), "k": rw.get("k"), "lv": it["res"]["lv"], "r": it["res"]["r"], "hit": it["res"]["hit"], "w": it["w"]}


def _rows(items, hp, hk, n_lv):
    t_all = sorted(it["t_in"] for it in items)
    mid = t_all[len(t_all) // 2] if t_all else 0
    by = defaultdict(list)
    for it in items:
        by[it["ck"]].append(it)
    rows = []
    for ck, xs in by.items():
        h, src = _pick(hp.get(ck), hk.get((xs[0]["kd"], xs[0]["st"])))
        now = raw(h, n_lv) if h else None
        g1 = sum(x["res"]["r"] - x["r0"] for x in xs if x["t_in"] < mid)
        g2 = sum(x["res"]["r"] - x["r0"] for x in xs if x["t_in"] >= mid)
        base, cg = sum(x["r0"] for x in xs), sum(x["res"]["r"] for x in xs)
        n_with = sum(1 for x in xs if x["res"]["lv"])
        rrs = sorted(r for r in (grid.rr(x["tr"]["entry"], x["tr"]["sl"], x["tr"]["tp"]) for x in xs) if r)
        rows.append({"key": ck, "pair": ck.split("|")[0], "strategy": ck.split("|")[1], "kind": xs[0]["kd"], "n": len(xs), "n_lv": n_with,
                     "hit": sum(1 for x in xs if x["res"]["hit"]), "base_r": round(base, 2), "cg_r": round(cg, 2), "gain_r": round(cg - base, 2),
                     "gain1_r": round(g1, 2), "gain2_r": round(g2, 2), "rec": g1 > 0 and g2 > 0 and n_with >= 5,
                     "zone": now and now["zone"], "levels": now and [round(x, 2) for x in now["raw"]], "src": src, "n_hist": now and now["n_hist"],
                     "rr": _med(rrs)})
    rows.sort(key=lambda r: -r["gain_r"])
    return rows, mid


def _totals(rows):
    rec = [r for r in rows if r["rec"]]
    sm = lambda xs, k: round(sum(r[k] for r in xs), 2)  # noqa: E731
    return {"n": sum(r["n"] for r in rows), "n_lv": sum(r["n_lv"] for r in rows), "hit": sum(r["hit"] for r in rows), "base_r": sm(rows, "base_r"),
            "cg_r": sm(rows, "cg_r"), "gain_r": sm(rows, "gain_r"), "gain2_r": sm(rows, "gain2_r"), "combos": len(rows), "rec": len(rec),
            "rec_gain_r": sm(rec, "gain_r"), "rec_gain2_r": sm(rec, "gain2_r")}


async def _write(items, s):
    ops_m = [UpdateOne({"id": it["id"]}, {"$set": {"cgrid": _doc(it, s)}}) for it in items if it["k"] == "m"]
    ops_b = [UpdateOne({"id": it["id"]}, {"$set": {"trade.cgrid": _doc(it, s)}}) for it in items if it["k"] == "b"]
    for coll, ops in ((db.trades, ops_m), (db.breakouts, ops_b)):
        for k in range(0, len(ops), 1000):
            await coll.bulk_write(ops[k:k + 1000], ordered=False)


async def _run(g):
    s = sig(g)
    try:
        _job.update(done=0, total=0, stage="загрузка сделок бэктеста", error=None)
        main = await db.trades.find(Q_MAIN, PROJ).to_list(None)
        bos = await db.breakouts.find(Q_BO, {"_id": 0, "id": 1, "symbol": 1, "trade": 1, "phase": 1}).to_list(None)
        items = _items(main, bos)
        by = defaultdict(list)
        for it in items:
            by[it["sym"]].append(it)
        _job["total"] = len(by) * 2
        for sym, xs in by.items():
            _job["stage"] = f"ход сделок в плюс · {sym.split(':')[-1]}"
            bars = await grid._bars(sym, min((x["tr"].get("fill") or 0) for x in xs) or 1)
            await asyncio.to_thread(_feat, xs, bars)
            _job["done"] += 1
        _job["stage"] = "зоны разворота по истории (без заглядывания вперёд)"
        hp, hk = await asyncio.to_thread(_walk, items, int(g["levels"]))
        P = await grid._engine_p()
        for sym, xs in by.items():
            _job["stage"] = f"проверка сетки на истории · {sym.split(':')[-1]}"
            bars = await grid._bars(sym, min((x["tr"].get("fill") or 0) for x in xs) or 1)
            lvw = await grid.levels_for(sym, P)
            await asyncio.to_thread(_sim, xs, bars, bool(g["be"]), lvw)
            _job["done"] += 1
        _job["stage"] = "сохранение"
        await _write(items, s)
        rows, mid = _rows(items, hp, hk, int(g["levels"]))
        from datetime import datetime, timezone
        await db.cgrid.replace_one({"_id": "last"}, {"sig": s, "at": now_iso(), "rows": rows, "totals": _totals(rows),
                                                     "mid": datetime.fromtimestamp(mid, timezone.utc).isoformat() if mid else None}, upsert=True)
        import atsim
        atsim._cache["key"] = None
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        _job["error"] = str(e)
        raise


async def _missing(s):
    last = await db.cgrid.find_one({"_id": "last"}, {"sig": 1})
    if not last or last.get("sig") != s:
        return True
    return bool(await db.trades.count_documents({**Q_MAIN, "cgrid.v": {"$ne": s}}, limit=1) or
                await db.breakouts.count_documents({**Q_BO, "trade.cgrid.v": {"$ne": s}}, limit=1))


async def ensure(c=None, force=False):
    """Background recompute (all trades: walk-forward histories change with every new trade) when settings or data changed."""
    if c is None:
        import autotrade
        c = await autotrade.config()
    s = sig(params(c))
    busy = _job["task"] and not _job["task"].done()
    if busy and _job["sig"] == s and not force:
        return False
    if busy:
        _job["task"].cancel()
    if not force and not await _missing(s):
        return False
    _job["sig"] = s
    _job["task"] = asyncio.create_task(_run(params(c)))
    return True


def job():
    busy = bool(_job["task"] and not _job["task"].done())
    return {"running": busy, "done": _job["done"] if busy else 0, "total": _job["total"] if busy else 0, "stage": _job["stage"] if busy else "",
            "error": _job["error"]}


async def last():
    return await db.cgrid.find_one({"_id": "last"}, {"_id": 0}) or {}


async def rec_keys():
    return {r["key"] for r in (await last()).get("rows") or [] if r.get("rec")}


async def _hist_live(ck, kd, st, s):
    hp, hk = Hist(), Hist()
    coll, pre = (db.breakouts, "trade.cgrid") if st == "BO" else (db.trades, "cgrid")
    async for d in coll.find({f"{pre}.mfe": {"$ne": None}, f"{pre}.kd": kd, f"{pre}.st": st}, {"_id": 0, pre: 1}):
        x = d["trade"]["cgrid"] if st == "BO" else d["cgrid"]
        hk.add(x.get("mfe"), x.get("vr"), x.get("ph"))
        if x.get("ck") == ck:
            hp.add(x.get("mfe"), x.get("vr"), x.get("ph"))
    return _pick(hp, hk)


async def _vr_now(app_sym, risk):
    from candles import get_candles
    try:
        bars = (await asyncio.wait_for(get_candles(app_sym, "H4", 40), 30))[0]
    except Exception:  # noqa: BLE001
        return None
    a = atr(sorted(bars, key=lambda b: b["t"])[-15:]) if bars else 0
    return a / risk if a and risk else None


async def _phase(source, ref):
    if source == "main":
        return ((await db.trades.find_one({"id": ref}, {"phase": 1})) or {}).get("phase")
    return (((await db.breakouts.find_one({"id": ref}, {"phase": 1})) or {}).get("phase") or {}).get("phase")


async def _cap_est(c, app_sym, entry, sl):
    """Parts the MT5 risk lot allows (balance × risk % → lot ÷ broker min lot); None when unknown."""
    if c.get("executor") != "mt5":
        return None
    import mt5map
    b = await mt5map.resolve(app_sym)
    d = b and await db.mt5_symbols.find_one({"_id": b}, {"tick_value": 1, "tick_size": 1, "vol_min": 1, "vol_step": 1})
    ea = await db.ea_state.find_one({"_id": "ea"}, {"balance": 1}) or {}
    if not (d and d.get("tick_value") and d.get("tick_size") and d.get("vol_min") and ea.get("balance")):
        return None
    step = d.get("vol_step") or d["vol_min"]
    per_lot = abs(entry - sl) / d["tick_size"] * d["tick_value"]
    lots = math.floor(ea["balance"] * c["risk_pct"] / 100 / per_lot / step + 1e-9) * step if per_lot else 0
    return max(1, int(lots / d["vol_min"] + 1e-9))


async def plan_now(c, app_sym, st, entry, sl, tp, direction, phase, cap=None, price=None):
    """Levels for a trade now: (plan, None) or (None, reason)."""
    import autotrade as at
    from tagdrill import kind_of
    g = params(c)
    risk = abs((entry or 0) - (sl or 0))
    rr = grid.rr(entry, sl, tp)
    if not (risk and rr):
        return None, "у сделки нет стопа или тейка"
    h, src = await _hist_live(grid.ckey(at._base(app_sym), st), kind_of(app_sym), st, sig(g))
    if not h:
        return None, f"мало истории: нужно от {MIN_N} сделок пары или типа актива с этой стратегией, прошедших ≥{FLOOR}R в плюс (пересчитайте «По графику» в «Самоанализе»)"
    n = min(int(g["levels"]), cap) if cap else int(g["levels"])
    rw = raw(h, n, await _vr_now(app_sym, risk), phase)
    lv = final(rw, rr)
    sg = 1 if direction == "long" else -1
    if price is not None:
        lv = [x for x in lv if (entry + sg * x * risk - price) * sg > 0]
    if not lv:
        return None, "цена уже прошла зону закрытия по истории" if price is not None else "зона закрытия по истории дальше тейка — оставляем обычный тейк"
    return {"lv": lv, "prices": [entry + sg * x * risk for x in lv], "zone": rw["zone"], "k": rw["k"], "kv": rw["kv"], "kp": rw["kp"], "src": src,
            "src_ru": SRC_RU[src], "n_hist": rw["n_hist"], "rr": rr, "n": len(lv), "cut": n < int(g["levels"]), "be": bool(g["be"])}, None


def fields(p, tp0, dg):
    px = [round(x, dg) for x in p["prices"]]
    n = len(px)
    return {"grid": n > 1, "grid_levels": px[:-1], "grid_cum": [round((j + 1) / n, 6) for j in range(n - 1)], "grid_be": p["be"], "trail": 0.0, "trail_r": 0.0,
            "tp0": tp0, "tp": px[-1], "grid_sig": "cg", "cgrid": {k: p[k] for k in ("lv", "zone", "k", "src", "n_hist")}}


def note(p):
    return f"по графику: {p['n']} частей {', '.join(f'+{x:g}R' for x in p['lv'])} (зона {p['zone'][0]:g}–{p['zone'][1]:g}R, поправка ×{p['k']:g})"


async def order_fields(c, app_sym, source, kind_key, ref, entry, sl, tp, direction, dg):
    """Order fields of the chart grid for a new order, or {} (then the usual take-profit grid decides)."""
    if not (c.get("cgrid") and tp and entry and sl) or source == "test":
        return {}
    import autotrade as at
    st = kind_key if source == "main" else "BO"
    if params(c)["only_gain"] and grid.ckey(at._base(app_sym), st) not in await rec_keys():
        return {}
    p, _ = await plan_now(c, app_sym, st, entry, sl, tp, direction, await _phase(source, ref), await _cap_est(c, app_sym, entry, sl))
    return {**fields(p, tp, dg), "cg_note": note(p)} if p else {}


async def _order_plan(o, price):
    import autotrade as at
    if not o or o["status"] not in ("queued", "confirm", "placed", "filled") or o.get("source") == "test" or o.get("foreign"):
        raise LookupError("позиция или ордер не найдены (или уже закрыты)")
    c = await at.config()
    st = (o.get("kind") or ((await db.trades.find_one({"id": o["ref"]}, {"strategy": 1})) or {}).get("strategy")) if o["source"] == "main" else "BO"
    entry = (o.get("fill_price") or o["entry"]) if o["status"] == "filled" else o["entry"]
    cap = None
    if o.get("lots"):
        vmin = o.get("b_min") if o.get("bybit") else ((await db.mt5_symbols.find_one({"_id": o.get("symbol")}, {"vol_min": 1})) or {}).get("vol_min")
        cap = max(1, int(o["lots"] / vmin + 1e-9)) if vmin else None
    elif o["status"] in ("queued", "confirm"):
        cap = await _cap_est(c, o["app_symbol"], entry, o["sl"])
    p, why = await plan_now(c, o["app_symbol"], st, entry, o["sl"], o.get("tp0") or o["tp"], o["direction"], await _phase(o["source"], o["ref"]),
                            cap, price if o["status"] == "filled" else None)
    if not p:
        raise ValueError(why)
    return p, entry


async def preview(oid, price):
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0, "events": 0})
    p, entry = await _order_plan(o, price)
    risk = abs(entry - o["sl"])
    return {**p, "oid": oid, "entry": entry, "sl": o["sl"], "tp": o.get("tp0") or o["tp"], "price": price, "risk": risk,
            "parts": [{"r": x, "price": y, "pct": round(100 / p["n"], 1)} for x, y in zip(p["lv"], p["prices"])]}


async def apply_open(oid, price):
    """«По графику» for a queued / pending / open order: grid parts + the take moved to the last level (MT5 EA v9 / Bybit)."""
    import autotrade as at
    o = await db.ea_orders.find_one({"oid": oid}, {"_id": 0, "events": 0})
    p, _ = await _order_plan(o, price)
    if await db.ea_commands.find_one({"oid": oid, "status": {"$in": ["new", "sent"]}}, {"_id": 1}):
        raise ValueError("по этой позиции уже есть неотправленная команда — дождитесь ответа советника")
    f = fields(p, o.get("tp0") or o["tp"], o.get("digits") or 5)
    live = o["status"] in ("placed", "filled")
    if live and o.get("bybit"):
        if o["status"] != "filled":
            raise ValueError("на Bybit «По графику» для лимитки — после её исполнения")
        if o.get("grid_set") or o.get("tp_move"):
            raise ValueError("на Bybit по этой позиции уже выставлена сетка закрытия")
        f["tp_move"] = f["tp"]
    elif live:
        ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "ver": 1}) or {}
        if int(ea.get("ver") or 0) < at.TP_VER:
            raise ValueError(f"нужен советник MT5 v{at.TP_VER} — скачайте обновлённый на странице «Автоторговля» и перекомпилируйте")
        await db.ea_commands.insert_one({"id": at.new_id(), "oid": oid, "action": f"tp:{f['tp']:.10g}", "status": "new", "note": "тейк по графику", "at": now_iso()})
    await db.ea_orders.update_one({"oid": oid}, {"$set": f, "$push": {"events": {"at": now_iso(), "status": "cmd" if live else o["status"], "note": note(p)}}})
    return {"ok": True, "levels": p["lv"], "tp": f["tp"], "note": note(p)}
