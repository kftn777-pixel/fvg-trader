"""Self-improvement: walk-forward optimisation of engine params + pair×strategy blocking; versioned packages with rollback."""
import asyncio
import logging
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from core import db, get_settings, save_settings, new_id, now_iso, MIN_SAMPLE
from candles import get_candles
from engine import engine_params
from backtest import simulate, _iso
from stats import metrics
from tenant import PerUser

log = logging.getLogger("selfimprove")
BARS = 3000
TRAIN = 0.7
GRID = {
    "min_fvg_atr": [0.05, 0.1, 0.2, 0.3], "sl_buf_atr": [0.05, 0.1, 0.2, 0.3], "be_at_r": [0.75, 1.0, 1.5, 99.0],
    "dev_atr": [0.1, 0.15, 0.25], "arm_bars": [20, 30, 45],
}
LABELS = {
    "min_fvg_atr": "Мин. размер FVG, ×ATR", "sl_buf_atr": "Буфер стопа, ×ATR", "be_at_r": "Безубыток при, R (99 = выкл)",
    "dev_atr": "Фитиль девиации, ×ATR", "arm_bars": "Окно ожидания H4 FVG, свечей",
}
BLOCK_MIN, BLOCK_EXP = 10, -0.15
_state = PerUser({"running": False, "stage": "", "done": 0, "total": 0})
_DATA = {}


def _init(data):
    global _DATA
    _DATA = data


def _sim(args):
    sym, P, cancel = args
    h4, d, w = _DATA[sym]
    return [{"symbol": x["symbol"], "strategy": x["strategy"], "setup_bar": x["setup_bar"], "result_r": x["result_r"]}
            for x in simulate(sym, h4, d, w, P, cancel)]


def _score(trades, split, blocked):
    bl = set(blocked)
    ok = [t for t in trades if f"{t['symbol']}|{t['strategy']}" not in bl]
    return {"train": metrics([t["result_r"] for t in ok if t["setup_bar"] < split]),
            "test": metrics([t["result_r"] for t in ok if t["setup_bar"] >= split])}


def _blocking(trades, split, current):
    cells = defaultdict(list)
    for t in trades:
        if t["setup_bar"] < split:
            cells[f"{t['symbol']}|{t['strategy']}"].append(t["result_r"])
    out = set(current)
    for k, rs in cells.items():
        m = metrics(rs)
        if m["n"] >= BLOCK_MIN and m["expectancy"] < BLOCK_EXP:
            out.add(k)
        elif k in out and m["n"] >= BLOCK_MIN and m["expectancy"] > 0.1:
            out.discard(k)
    return sorted(out)


def _optimize(data, P0, cancel):
    with ProcessPoolExecutor(max_workers=3, initializer=_init, initargs=(data,)) as pool:
        def run(P):
            res = [t for part in pool.map(_sim, [(s, {**P, "blocked": []}, cancel) for s in data]) for t in part]
            _state["done"] += 1
            return res
        base_trades = run(P0)
        bars = sorted(t["setup_bar"] for t in base_trades)
        if len(bars) < 2 * MIN_SAMPLE:
            return None
        split = bars[int(len(bars) * TRAIN)]
        cur_bl = list(P0.get("blocked", []))
        best, best_trades = dict(P0), base_trades
        best_sc = _score(best_trades, split, cur_bl)
        for key, values in GRID.items():
            _state["stage"] = f"подбор {key}"
            for v in values:
                if v == best[key]:
                    continue
                cand = {**best, key: v}
                tr = run(cand)
                sc = _score(tr, split, cur_bl)
                if sc["train"]["n"] >= MIN_SAMPLE and sc["train"]["total_r"] > best_sc["train"]["total_r"] + 0.5:
                    best, best_trades, best_sc = cand, tr, sc
        _state["stage"] = "фильтр пара × стратегия"
        new_bl = _blocking(best_trades, split, cur_bl)
        return {"split": split, "base": _score(base_trades, split, cur_bl), "cand": _score(best_trades, split, new_bl),
                "params": best, "blocked": new_bl, "evals": _state["done"]}


async def propose(trigger="manual"):
    if _state["running"]:
        return None
    _state.update(running=True, stage="загрузка свечей", done=0, total=0)
    try:
        s = await get_settings()
        P0, raw = engine_params(s), dict(s.get("engine", {}))
        _state["total"] = 1 + sum(len(v) - (P0[k] in v) for k, v in GRID.items())
        data = {}
        for sym in s["pairs"]:
            try:
                data[sym] = ((await get_candles(sym, "H4", BARS))[0], (await get_candles(sym, "D", 1000))[0],
                             (await get_candles(sym, "W", 600))[0])
            except Exception as e:  # noqa: BLE001
                log.warning("optimizer candles %s: %s", sym, e)
        _state["stage"] = "базовый прогон"
        res = await asyncio.to_thread(_optimize, data, P0, s["limit_cancel_bars"])
        pkg = {"id": new_id(), "created_at": now_iso(), "trigger": trigger, "params_before": raw, "pairs": len(data)}
        if not res:
            pkg.update(status="rejected_auto", reason="мало сделок для walk-forward проверки", changes=[], metrics=None)
        else:
            changes = [{"key": k, "label": LABELS[k], "from": P0[k], "to": res["params"][k]} for k in GRID if res["params"][k] != P0[k]]
            added = [b for b in res["blocked"] if b not in P0["blocked"]]
            removed = [b for b in P0["blocked"] if b not in res["blocked"]]
            b, c = res["base"]["test"], res["cand"]["test"]
            passed = c["n"] >= MIN_SAMPLE and c["total_r"] > b["total_r"] and c["expectancy"] >= b["expectancy"]
            empty = not changes and not added and not removed
            pkg.update(
                params_after={**raw, **{x["key"]: x["to"] for x in changes}, "blocked": res["blocked"]},
                changes=changes, blocked_added=added, blocked_removed=removed,
                metrics={"base": res["base"], "cand": res["cand"]}, split_time=_iso(res["split"] // 1000), evals=res["evals"],
                status="rejected_auto" if empty or not passed else "proposed",
                reason="изменений не найдено" if empty else (None if passed else "не прошёл out-of-sample проверку (последние 30% истории)"),
            )
        if pkg["status"] == "proposed":
            await db.improvements.update_many({"status": "proposed"}, {"$set": {"status": "expired", "reason": "заменён более новым предложением"}})
        await db.improvements.insert_one(dict(pkg))
        pkg.pop("_id", None)
        return pkg
    finally:
        _state.update(running=False, stage="")


async def apply(pid):
    pkg = await db.improvements.find_one({"id": pid}, {"_id": 0})
    if not pkg or pkg["status"] not in ("proposed", "rolled_back"):
        return None
    s = await get_settings()
    before = dict(s.get("engine", {}))
    after = dict(pkg["params_after"])
    if "enabled" in before:
        after["enabled"] = before["enabled"]
    after["blocked"] = sorted(set(after.get("blocked") or []) | set(before.get("blocked") or []))
    await save_settings({"engine": after})
    await db.improvements.update_many({"status": "applied"}, {"$set": {"status": "superseded"}})
    await db.improvements.update_one({"id": pid}, {"$set": {"status": "applied", "applied_at": now_iso(), "params_before": before},
                                                   "$push": {"log": {"at": now_iso(), "action": "applied"}}})
    return await db.improvements.find_one({"id": pid}, {"_id": 0})


async def rollback(pid):
    pkg = await db.improvements.find_one({"id": pid}, {"_id": 0})
    if not pkg or pkg["status"] not in ("applied", "superseded") or not pkg.get("applied_at"):
        return None
    await save_settings({"engine": pkg["params_before"]})
    at = now_iso()
    await db.improvements.update_many(
        {"status": {"$in": ["applied", "superseded"]}, "applied_at": {"$gte": pkg["applied_at"]}},
        {"$set": {"status": "rolled_back", "rolled_back_at": at}, "$push": {"log": {"at": at, "action": "rolled_back", "by": pid}}})
    prev = await db.improvements.find_one({"status": "superseded", "applied_at": {"$lt": pkg["applied_at"]}}, sort=[("applied_at", -1)])
    if prev:
        await db.improvements.update_one({"id": prev["id"]}, {"$set": {"status": "applied"}})
    return await db.improvements.find_one({"id": pid}, {"_id": 0})


async def reject(pid):
    r = await db.improvements.update_one({"id": pid, "status": "proposed"},
                                         {"$set": {"status": "rejected"}, "$push": {"log": {"at": now_iso(), "action": "rejected"}}})
    return r.modified_count == 1


def status():
    return dict(_state)
