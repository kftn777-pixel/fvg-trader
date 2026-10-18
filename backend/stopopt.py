"""Stop-loss widening optimiser for engine strategies (per strategy): buffer ×ATR / distance multiplier, TP same price vs same R:R.
Walk-forward 70/30 on backtest simulation; per-strategy packages with apply / rollback."""
import asyncio
import logging
from concurrent.futures import ProcessPoolExecutor
from core import db, get_settings, save_settings, new_id, now_iso, MIN_SAMPLE, STRATEGIES, STRATEGY_NAMES
from candles import get_candles
from engine import engine_params
from backtest import _iso
from stats import metrics
import selfimprove as si

log = logging.getLogger("stopopt")
BUFS = [0.1, 0.25, 0.5, 0.75, 1.0]
MULTS = [1.25, 1.5, 2.0]
TPS = {"same": "тейк на той же цене", "rr": "R:R сохраняется"}
BASE = {"buf": 0.0, "mult": 1.0, "tp": "same"}
_state = {"running": False, "done": 0, "total": 0, "stage": ""}


def label(v):
    if not v["buf"] and v["mult"] == 1:
        return "без расширения"
    w = f"+{v['buf']:g} ATR" if v["buf"] else f"×{v['mult']:g}"
    return f"стоп {w} · {TPS[v['tp']]}"


def _variants():
    return [dict(BASE)] + [{"buf": b, "mult": 1.0, "tp": t} for b in BUFS for t in TPS] + [{"buf": 0.0, "mult": m, "tp": t} for m in MULTS for t in TPS]


def _run_all(data, P0, cancel, variants):
    out = []
    with ProcessPoolExecutor(max_workers=4, initializer=si._init, initargs=(data,)) as pool:
        for v in variants:
            P = {**P0, "blocked": [], "stop": {st: v for st in STRATEGIES}}
            out.append([t for part in pool.map(si._sim, [(s, P, cancel) for s in data]) for t in part])
            _state["done"] += 1
    return out


def _sc(trades, st, split, blocked):
    ok = [t for t in trades if t["strategy"] == st and f"{t['symbol']}|{t['strategy']}" not in blocked]
    return {"all": metrics([t["result_r"] for t in ok]), "train": metrics([t["result_r"] for t in ok if t["setup_bar"] < split]),
            "test": metrics([t["result_r"] for t in ok if t["setup_bar"] >= split])}


async def run(trigger="manual"):
    if _state["running"]:
        return None
    _state.update(running=True, done=0, total=0, stage="загрузка свечей")
    try:
        s = await get_settings()
        P0 = engine_params(s)
        cur = P0.get("stop") or {}
        data = {}
        for sym in [x for x in s["pairs"] if x not in (s.get("disabled_pairs") or [])]:
            try:
                data[sym] = ((await get_candles(sym, "H4", si.BARS))[0], (await get_candles(sym, "D", 1000))[0], (await get_candles(sym, "W", 600))[0])
            except Exception as e:  # noqa: BLE001
                log.warning("stopopt candles %s: %s", sym, e)
        variants = _variants()
        _state.update(total=len(variants), stage="прогон вариантов")
        res = await asyncio.to_thread(_run_all, data, P0, s["limit_cancel_bars"], variants)
        bars = sorted(t["setup_bar"] for t in res[0])
        split = bars[int(len(bars) * si.TRAIN)] if bars else 0
        bl = set(P0.get("blocked") or [])
        doc = {"id": new_id(), "at": now_iso(), "trigger": trigger, "split_time": _iso(split // 1000) if split else None, "strategies": {}}
        for st in STRATEGIES:
            rows = [{**v, "label": label(v), **_sc(r, st, split, bl)} for v, r in zip(variants, res)]
            base = rows[0]
            ok = [r for r in rows[1:] if r["train"]["n"] >= MIN_SAMPLE // 2]
            best = max(ok, key=lambda r: r["train"]["total_r"], default=None)
            win = best if best and best["train"]["total_r"] > base["train"]["total_r"] + 1 else None
            passed = bool(win) and win["test"]["total_r"] > base["test"]["total_r"] and win["test"]["n"] >= 10
            now = cur.get(st, BASE)
            to = {k: win[k] for k in BASE} if win else None
            pkg = {"id": new_id(), "kind": "stop", "strategy": st, "created_at": now_iso(), "trigger": trigger, "from": now, "to": to,
                   "from_label": label({**BASE, **now}), "to_label": label(to) if to else None,
                   "metrics": {"base": {k: base[k] for k in ("train", "test")}, "cand": {k: win[k] for k in ("train", "test")} if win else None},
                   "status": "proposed" if passed and to != now else "rejected_auto",
                   "reason": None if passed and to != now else ("улучшений не найдено" if not win else "не прошёл проверку на последних 30% истории")}
            if pkg["status"] == "proposed":
                await db.stop_packages.update_many({"strategy": st, "status": "proposed"}, {"$set": {"status": "expired", "reason": "заменён более новым"}})
            await db.stop_packages.insert_one(dict(pkg))
            pkg.pop("_id", None)
            doc["strategies"][st] = {"name": STRATEGY_NAMES.get(st, st), "rows": rows, "best": best and {k: best[k] for k in BASE}, "package": pkg}
        await db.stop_runs.insert_one(dict(doc))
        doc.pop("_id", None)
        return doc
    except Exception:  # noqa: BLE001
        log.exception("stop optimisation failed")
        return None
    finally:
        _state.update(running=False, stage="")


async def _set_stop(st, v):
    s = await get_settings()
    eng = dict(s.get("engine", {}))
    stop = dict(eng.get("stop") or {})
    if v is None or v == BASE:
        stop.pop(st, None)
    else:
        stop[st] = v
    eng["stop"] = stop
    await save_settings({"engine": eng})


async def action(pid, act):
    pkg = await db.stop_packages.find_one({"id": pid}, {"_id": 0})
    if not pkg:
        return None
    st = pkg["strategy"]
    if act == "apply" and pkg["status"] in ("proposed", "rolled_back") and pkg["to"]:
        await db.stop_packages.update_many({"strategy": st, "status": "applied"}, {"$set": {"status": "superseded"}})
        await _set_stop(st, pkg["to"])
        upd = {"status": "applied", "applied_at": now_iso()}
    elif act == "rollback" and pkg["status"] == "applied":
        await _set_stop(st, pkg["from"])
        upd = {"status": "rolled_back", "rolled_back_at": now_iso()}
    elif act == "reject" and pkg["status"] == "proposed":
        upd = {"status": "rejected"}
    else:
        return None
    await db.stop_packages.update_one({"id": pid}, {"$set": upd})
    return await db.stop_packages.find_one({"id": pid}, {"_id": 0})


async def overview():
    s = await get_settings()
    cur = engine_params(s).get("stop") or {}
    return {"status": dict(_state), "last": await db.stop_runs.find_one({}, {"_id": 0}, sort=[("at", -1)]),
            "current": {st: {**BASE, **cur.get(st, {}), "label": label({**BASE, **cur.get(st, {})})} for st in STRATEGIES},
            "packages": await db.stop_packages.find({}, {"_id": 0}).sort("created_at", -1).to_list(60)}
