"""Range strategies (R-A, R-C): optional take-profit cap «не больше N R», separately per strategy (settings.engine.range_tp_cap).
«Подобрать» re-simulates history with every cap and applies, per strategy, the cap that beats «без ограничения» on both
the first 70% (train) and the last 30% (test) of trades; otherwise switches the cap off."""
import asyncio
import logging
from concurrent.futures import ProcessPoolExecutor
from core import db, get_settings, save_settings, now_iso, STRATEGIES, STRATEGY_NAMES
from candles import get_candles
from engine import engine_params, RANGE
from backtest import _iso
from stats import metrics
import selfimprove as si
from tenant import PerUser

log = logging.getLogger("tpcap")
CAPS = [1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
_state = PerUser({"running": False, "done": 0, "total": 0, "stage": ""})


def label(c):
    return f"тейк не больше {c:g}R" if c else "без ограничения (граница боковика)"


def risk(rs):
    """Max drawdown in R and the longest losing streak, trades in time order."""
    eq = pk = dd = 0.0
    cur = streak = 0
    for r in rs:
        eq += r
        pk = max(pk, eq)
        dd = max(dd, pk - eq)
        cur = cur + 1 if r < -0.05 else 0
        streak = max(streak, cur)
    return {"max_dd": round(dd, 2), "streak": streak}


def _sim_all(data, P0, cancel):
    out = []
    with ProcessPoolExecutor(max_workers=4, initializer=si._init, initargs=(data,)) as pool:
        for c in [None] + CAPS:
            P = {**P0, "enabled": {st: st in RANGE for st in STRATEGIES}, "range_tp_cap": {st: c for st in RANGE}}
            out.append([t for part in pool.map(si._sim, [(s, P, cancel) for s in data]) for t in part])
            _state["done"] += 1
    return out


def _row(cap, ts, split):
    ts = sorted(ts, key=lambda t: t["setup_bar"])
    rs = [t["result_r"] for t in ts]
    return {"cap": cap, "label": label(cap), "all": metrics(rs), **risk(rs),
            "train": metrics([t["result_r"] for t in ts if t["setup_bar"] < split]),
            "test": metrics([t["result_r"] for t in ts if t["setup_bar"] >= split])}


def pick(rows):
    """Best cap on train; applied only if it also beats no-cap on test (≥10 test trades)."""
    base, caps = rows[0], rows[1:]
    best = max(caps, key=lambda r: r["train"]["total_r"])
    ok = best["train"]["total_r"] > base["train"]["total_r"] + 1 and best["test"]["total_r"] > base["test"]["total_r"] and best["test"]["n"] >= 10
    why = (f"{best['label']} лучше без ограничения и на обучении, и на проверке" if ok else
           f"лучший вариант ({best['label']}) не обогнал «без ограничения» "
           + ("на обучении" if best["train"]["total_r"] <= base["train"]["total_r"] + 1 else "на проверке 30%")
           + " — ограничение выключено")
    return (best["cap"] if ok else None), why


async def current():
    P = engine_params(await get_settings())
    return {st: (P.get("range_tp_cap") or {}).get(st) for st in RANGE}


async def set_cap(st, cap):
    s = await get_settings()
    eng = dict(s.get("engine", {}))
    eng["range_tp_cap"] = {**(eng.get("range_tp_cap") or {}), st: cap}
    await save_settings({"engine": eng})
    return await current()


async def run():
    _state.update(running=True, done=0, total=len(CAPS) + 1, stage="загрузка свечей")
    try:
        s = await get_settings()
        P0 = engine_params(s)
        data = {}
        for sym in [x for x in s["pairs"] if x not in (s.get("disabled_pairs") or [])]:
            try:
                data[sym] = ((await get_candles(sym, "H4", si.BARS))[0], (await get_candles(sym, "D", 1000))[0], (await get_candles(sym, "W", 600))[0])
            except Exception as e:  # noqa: BLE001
                log.warning("tpcap candles %s: %s", sym, e)
        _state["stage"] = "прогон вариантов"
        res = await asyncio.to_thread(_sim_all, data, P0, s["limit_cancel_bars"])
        bars = sorted(t["setup_bar"] for t in res[0])
        split = bars[int(len(bars) * si.TRAIN)] if bars else 0
        bl = set(P0.get("blocked") or [])
        before = await current()
        doc = {"at": now_iso(), "split_time": _iso(split // 1000) if split else None, "pairs": len(data), "strategies": {}}
        for st in RANGE:
            rows = [_row(c, [t for t in r if t["strategy"] == st and f"{t['symbol']}|{st}" not in bl], split) for c, r in zip([None] + CAPS, res)]
            cap, why = pick(rows)
            await set_cap(st, cap)
            doc["strategies"][st] = {"name": STRATEGY_NAMES.get(st, st), "rows": rows, "chosen": cap, "before": before[st], "why": why}
        await db.tpcap_runs.insert_one(dict(doc))
        return doc
    except Exception:  # noqa: BLE001
        log.exception("tp cap selection failed")
        return None
    finally:
        _state.update(running=False, stage="")


async def overview():
    return {"status": dict(_state), "current": await current(), "caps": CAPS,
            "last": await db.tpcap_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])}
