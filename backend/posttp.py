"""«После тейка»: what the price did in the 5 trading days after a take was hit — per pair, entry strategy and pair × strategy, from the
whole history (backtest + live engine trades and W-breakout backfill). Group «после тейка цена прошла ещё ≥1R»: its share, the average /
median extra move, the share that came back below the take (≥ 0.1R) and how deep, the share back to the entry, the price 5 days later,
and a replay of holding on: target = take + the group's average extra move, stop at the entry (breakeven) — reached / stopped / gain vs
closing at the take. Advice: hold when that replay adds ≥ 0.1R on average over ≥ 8 trades, else close at the take."""
import asyncio
import logging
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

import grid
from core import db, get_settings, now_iso, save_settings
from tenant import PerUser

log = logging.getLogger("posttp")
V, DAYS, GROUP_R, BACK_MIN, MIN_N, HOLD_GAIN, MIN_X = 1, 5, 1.0, 0.1, 8, 0.1, 0.3
LEVELS = (("combo", "пара × стратегия"), ("pair", "пара"), ("kind_st", "тип инструмента × стратегия"), ("kind", "тип инструмента"), ("all", "все сделки"))
_job = PerUser({"task": None, "stage": "", "error": None})
_mem = PerUser({"at": None, "m": None})


def _ts(iso):
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp())


async def _items():
    import autotrade as at
    from tagdrill import kind_of
    out = []
    q = {"status": "closed", "result_r": {"$ne": None}, "source": {"$in": ["backtest", "live"]}, "entry": {"$ne": None}, "tp": {"$ne": None}}
    async for x in db.trades.find(q, {"_id": 0, "symbol": 1, "strategy": 1, "direction": 1, "entry": 1, "sl": 1, "sl_initial": 1, "tp": 1, "close_t": 1,
                                      "outcome": 1, "result_r": 1, "closed_time": 1}):
        risk = abs(x["entry"] - (x.get("sl_initial") or x.get("sl") or x["entry"]))
        end = x.get("close_t") or (_ts(x["closed_time"]) if x.get("closed_time") else None)
        if not risk or not end:
            continue
        rr = abs(x["tp"] - x["entry"]) / risk
        if (x["outcome"] == "tp") if x.get("outcome") else x["result_r"] >= 0.9 * rr > 0:
            out.append({"sym": x["symbol"], "base": at._base(x["symbol"]), "kd": kind_of(x["symbol"]), "st": x["strategy"], "dir": x["direction"],
                        "entry": x["entry"], "risk": risk, "tp": x["tp"], "rr": rr, "end": end})
    async for e in db.breakouts.find({"backfill": True, "trade.status": "tp"}, {"_id": 0, "symbol": 1, "trade": 1}):
        tr = e["trade"]
        risk = abs((tr.get("entry") or 0) - (tr.get("sl") or 0))
        if risk and tr.get("tp") and tr.get("exit_t"):
            out.append({"sym": e["symbol"], "base": at._base(e["symbol"]), "kd": kind_of(e["symbol"]), "st": "BO", "dir": tr["direction"],
                        "entry": tr["entry"], "risk": risk, "tp": tr["tp"], "rr": abs(tr["tp"] - tr["entry"]) / risk, "end": tr["exit_t"]})
    return out


def _path(it, bars, ts):
    """After the take bar: (beyond the take, back below the take, close vs the take) in R per H4 bar — rest of that day + 5 trading days.
    None when the window is not complete yet or the take bar is missing."""
    j = bisect_right(ts, it["end"]) - 1
    if j < 0 or it["end"] - ts[j] > 4 * 86400:
        return None
    lg, tp, risk = it["dir"] == "long", it["tp"], it["risk"]
    d0 = datetime.fromtimestamp(ts[j], timezone.utc).date()
    days, out = set(), []
    for b in bars[j + 1:]:
        d = datetime.fromtimestamp(b["t"], timezone.utc).date()
        if d != d0:
            days.add(d)
        if len(days) > DAYS:
            return out or None
        out.append((((b["h"] - tp) if lg else (tp - b["l"])) / risk, ((tp - b["l"]) if lg else (b["h"] - tp)) / risk,
                    ((b["c"] - tp) if lg else (tp - b["c"])) / risk))
    return None


def _hold(xs, x):
    """Replay: from the take, target take + x R, stop at the entry (−rr from the take); both in one bar → the stop. → (hit, be, rest, gain)."""
    hit = be = 0
    gain = []
    for rr, p in xs:
        v = p[-1][2]
        for f, a, _ in p:
            if a >= rr:
                v, be = -rr, be + 1
                break
            if f >= x:
                v, hit = x, hit + 1
                break
        gain.append(v)
    n = len(xs)
    return {"x": x, "hit": round(100 * hit / n), "be": round(100 * be / n), "rest": round(100 * (n - hit - be) / n), "gain": round(float(np.mean(gain)), 2)}


def _stats(xs):
    post = np.array([max(0.0, max(f for f, _, _ in p)) for _, p in xs])
    back = np.array([max(0.0, max(a for _, a, _ in p)) for _, p in xs])
    rr = np.array([r for r, _ in xs])
    ret = back >= BACK_MIN
    grp = post >= GROUP_R
    x = round(float(post.mean()), 1)
    h = _hold(xs, x) if x >= MIN_X else None
    n = len(xs)
    s = {"n": n, "p_grp": round(100 * float(grp.mean())), "avg_post": round(float(post.mean()), 2), "med_post": round(float(np.median(post)), 2),
         "avg_post_grp": round(float(post[grp].mean()), 2) if grp.any() else None, "ret_pct": round(100 * float(ret.mean())),
         "ret_depth": round(float(back[ret].mean()), 2) if ret.any() else None, "entry_pct": round(100 * float((back >= rr).mean())),
         "c5": round(float(np.mean([p[-1][2] for _, p in xs])), 2), "rr": round(float(rr.mean()), 2), "hold": h, "low": n < MIN_N}
    s["advice"] = "hold" if not s["low"] and h and h["gain"] >= HOLD_GAIN else "close"
    s["text"] = _text(s)
    return s


def _text(s):
    t = (f"После тейка цена в среднем проходила ещё {s['avg_post']:+.2f}R (медиана {s['med_post']:+.2f}R), ≥1R — в {s['p_grp']}% сделок. "
         f"Ниже тейка возвращались {s['ret_pct']}%" + (f" — в среднем на {s['ret_depth']}R" if s["ret_depth"] else "")
         + f", до входа — {s['entry_pct']}%. Через 5 дней цена была в среднем на {s['c5']:+.2f}R от тейка.")
    h = s["hold"]
    if h:
        t += (f" Удержание с целью тейк +{h['x']}R и стопом в БУ: до цели {h['hit']}%, выбило в БУ {h['be']}% — в среднем {h['gain']:+.2f}R к тейку.")
    t += " Вывод: " + ("держать дальше тейка" if s["advice"] == "hold" else "закрывать на тейке") + (" (мало сделок — ориентир)" if s["low"] else "") + "."
    return t


def _aggregate(rows):
    g = defaultdict(lambda: defaultdict(list))
    for it, p in rows:
        x = (it["rr"], p)
        for lvl, k in (("combo", f"{it['base']}|{it['st']}"), ("pair", it["base"]), ("kind_st", f"{it['kd']}|{it['st']}"), ("kind", it["kd"]),
                       ("strategy", it["st"]), ("all", "all")):
            g[lvl][k].append(x)
    return {lvl: {k: _stats(v) for k, v in d.items()} for lvl, d in g.items()}


async def _run():
    try:
        _job.update(stage="загрузка сделок с тейком", error=None)
        items = await _items()
        by = defaultdict(list)
        for it in items:
            by[it["sym"]].append(it)
        rows = []
        for n, (sym, xs) in enumerate(by.items()):
            _job["stage"] = f"ход цены после тейка · {sym.split(':')[-1]} ({n + 1}/{len(by)})"
            bars = await grid._bars(sym, min(x["end"] for x in xs) - 86400)
            ts = [b["t"] for b in bars]
            rows += [(it, p) for it in xs if bars for p in [_path(it, bars, ts)] if p]
        agg = await asyncio.to_thread(_aggregate, rows)
        await db.posttp.replace_one({"_id": "model"}, {"v": V, "at": now_iso(), "n": len(rows), "n_items": len(items), **agg}, upsert=True)
        _mem.update(at=None, m=None)
        if (await applied())["on"]:
            await apply(True)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        _job["error"] = str(e)
        log.exception("posttp")
    finally:
        _job["stage"] = ""


async def ensure(force=False, max_age_h=24):
    if _job["task"] and not _job["task"].done():
        return False
    m = await db.posttp.find_one({"_id": "model"}, {"v": 1, "at": 1})
    fresh = m and m.get("v") == V and (datetime.now(timezone.utc) - datetime.fromisoformat(m["at"])).total_seconds() < max_age_h * 3600
    if fresh and not force:
        return False
    _job["task"] = asyncio.create_task(_run())
    return True


def job():
    busy = bool(_job["task"] and not _job["task"].done())
    return {"running": busy, "stage": _job["stage"] if busy else "", "error": _job["error"]}


async def model():
    m = await db.posttp.find_one({"_id": "model"}, {"at": 1})
    if not m:
        return None
    if _mem["at"] != m["at"]:
        _mem.update(at=m["at"], m=await db.posttp.find_one({"_id": "model"}, {"_id": 0}))
    return _mem["m"]


async def report():
    """Tables for «Самоанализ»: pairs, strategies, pair × strategy (sorted by the group share), the whole history."""
    await ensure()
    m = await model()
    if not m:
        return {"model": None, "job": job()}
    rows = lambda lvl, f: sorted([{**f(k), **v} for k, v in m.get(lvl, {}).items()], key=lambda r: (r["low"], -r["p_grp"], -r["n"]))  # noqa: E731
    return {"model": {"at": m["at"], "n": m["n"], "all": m["all"].get("all"), "pairs": rows("pair", lambda k: {"symbol": k}),
                      "strategies": rows("strategy", lambda k: {"strategy": k}),
                      "combos": rows("combo", lambda k: {"symbol": k.split("|")[0], "strategy": k.split("|")[1]})}, "job": job(),
            "applied": await applied(), "positive": len(await hold_map(m))}


def _pick(m, base, kd, st):
    keys = {"combo": f"{base}|{st}", "pair": base, "kind_st": f"{kd}|{st}", "kind": kd, "all": "all"}
    return next(((lvl, ru, m.get(lvl, {}).get(keys[lvl])) for lvl, ru in LEVELS if (m.get(lvl, {}).get(keys[lvl]) or {}).get("n", 0) >= MIN_N), None)


async def hold_map(m):
    """Engine pairs × strategies whose most specific level (≥ 8 trades) says «hold» → extra R beyond the take."""
    import autotrade as at
    from engine import engine_params
    from tagdrill import kind_of
    s = await get_settings()
    sts = [k for k, on in engine_params(s)["enabled"].items() if on]
    out = {}
    for sym in s["pairs"]:
        for st in sts:
            pk = _pick(m, at._base(sym), kind_of(sym), st)
            if pk and pk[2]["advice"] == "hold" and pk[2]["hold"]:
                out[f"{sym}|{st}"] = pk[2]["hold"]["x"]
    return out


async def apply(on):
    """«Применять все положительные»: engine.hold_tp — take = take + X R from the start, stop to the entry once the old take is reached.
    While on, the list is rebuilt after every recount of the model."""
    m = await model()
    hm = await hold_map(m) if on and m else {}
    await save_settings({"engine.hold_tp": hm, "posttp_auto": {"on": bool(on), "at": now_iso(), "n": len(hm)}})
    return await applied()


async def applied():
    s = await get_settings()
    a = s.get("posttp_auto") or {}
    return {"on": bool(a.get("on")), "at": a.get("at"), "keys": sorted(((s.get("engine") or {}).get("hold_tp") or {}).keys())}


async def for_rows(rows):
    """Per open position: the most specific level with ≥ 8 trades (pair × strategy → pair → type × strategy → type → all) and the new target price."""
    import autotrade as at
    from tagdrill import kind_of
    await ensure()
    m = await model()
    if not m:
        return {}
    out = {}
    for r in rows:
        sym = r.get("feed_symbol", r["symbol"])
        base, kd, st = at._base(sym), kind_of(sym), r["strategy"]
        pick = _pick(m, base, kd, st)
        if not pick:
            continue
        lvl, ru, s = pick
        risk = abs((r.get("entry") or 0) - (r.get("sl_initial") or r.get("sl") or r.get("entry") or 0))
        sg = 1 if r["direction"] == "long" else -1
        tgt = r["tp"] + sg * s["hold"]["x"] * risk if s["hold"] and r.get("tp") and risk else None
        out[r["id"]] = {**s, "level": lvl, "level_ru": ru, "target": tgt, "be_stop": r.get("entry"), "model_at": m["at"],
                        "pair_n": (m.get("pair", {}).get(base) or {}).get("n", 0)}
    return out
