"""Breakout ENTRY self-analysis: what-if replays of entry params on all breakout events, walk-forward check, packages, restore by date."""
import asyncio
import json
import logging
from datetime import datetime, timezone
from core import db, new_id, now_iso, MIN_SAMPLE
from stats import metrics
import breakout as bo
import bo_analysis as boa
from tenant import PerUser

log = logging.getLogger("bo_entry")
PARAMS = {
    "entry_mode": ("Точка входа", ["market", "near", "mid", "far"]),
    "fvg_min_atr": ("Порог FVG, ATR", [0.2, 0.3, 0.5]),
    "fvg_index": ("Какой H4 FVG", [1, 2]),
    "sl_buffer_atr": ("Буфер стопа, ATR", [0.0, 0.1, 0.25, 0.5, 0.75, 1.0]),
    "sl_mult": ("Множитель стопа", [1.0, 1.25, 1.5, 2.0]),
    "tp_mode": ("Тейк при шире стопе", ["same", "rr"]),
    "trail_at": ("Трейлинг за H4 фракталом с", [None, 1.0, 1.5, 2.0]),
    "max_wait": ("Макс. ожидание входа, свечей H4", [10, 20, 30]),
}
BASE_FIELDS = ("id", "symbol", "name", "side", "bar_t", "bar", "level", "frac_t", "kind", "phase", "direction", "arrow", "count")
CLOSED = ("tp", "sl", "timeout")
_state = PerUser({"running": False, "done": 0, "total": 0, "reapplying": False, "stage": None, "evals": 0, "dirty": False})


def fmt(key, v):
    if key == "entry_mode":
        return bo.ENTRY_MODES[v]
    if key == "trail_at":
        return "выкл" if not v else f"+{v:g}R"
    if key == "tp_mode":
        return "на той же цене" if v == "same" else "R:R сохраняется"
    if key == "fvg_index":
        return "первый" if v == 1 else "второй"
    return v


def _key(E):
    return json.dumps(E, sort_keys=True)


def _replay_symbol(h4, d, w, evs, Es):
    out = {}
    for E in Es:
        rows = []
        for e in evs:
            ev = {k: e[k] for k in BASE_FIELDS if k in e}
            ev["status"] = "watching"
            bo.replay(ev, h4, d, w, E)
            rows.append(ev)
        out[_key(E)] = rows
    return out


async def _data():
    cfg = await bo.config()
    by = {}
    for e in await db.breakouts.find({}, {"_id": 0, **{k: 1 for k in BASE_FIELDS}}).to_list(100000):
        by.setdefault(e["symbol"], []).append(e)
    return cfg, by


async def _evaluate(candles, by, Es):
    res = {_key(E): [] for E in Es}
    for sym, evs in by.items():
        if sym not in candles:
            continue
        h4, d, w = candles[sym]
        part = await asyncio.to_thread(_replay_symbol, h4, d, w, evs, Es)
        for k, rows in part.items():
            res[k] += rows
    return res


def _closed(rows):
    return [e for e in bo.dedupe(rows) if (e.get("trade") or {}).get("status") in CLOSED]


def _score(rows, f, muted, split):
    act = [e for e in _closed(rows) if boa.passes(e, f, muted)]
    rs = lambda xs: metrics([e["trade"]["result_r"] for e in xs])  # noqa: E731
    return {"all": rs(act), "train": rs([e for e in act if e["bar_t"] < split]), "test": rs([e for e in act if e["bar_t"] >= split]),
            "no_fill": sum(1 for e in rows if (e.get("trade") or {}).get("status") == "no_fill")}


async def run(trigger="manual"):
    if _state["running"]:
        return None
    _state.update(running=True, done=0, total=0, stage="candles", evals=0)
    try:
        cfg, by = await _data()
        f, muted, E0 = boa.filters(cfg), cfg["muted"], bo.entry_params(cfg)
        _state["total"] = len(by)
        candles = {}
        for sym in by:
            try:
                candles[sym] = await bo._candles(sym, 3100)
            except Exception as e:  # noqa: BLE001
                log.warning("entry analysis candles %s: %s", sym, e)
            _state["done"] += 1
        cache = {}
        _state["stage"] = "replay"

        async def ev_many(Es):
            todo = [E for E in Es if _key(E) not in cache]
            if todo:
                cache.update(await _evaluate(candles, by, todo))
                _state["evals"] = len(cache)
            return [cache[_key(E)] for E in Es]

        base_rows = (await ev_many([E0]))[0]
        closed = sorted((e for e in _closed(base_rows) if boa.passes(e, f, muted)), key=lambda e: e["bar_t"])
        if len(closed) < 10:
            doc = {"id": new_id(), "at": now_iso(), "trigger": trigger, "error": "мало закрытых сделок для анализа"}
            await db.bo_entry_runs.insert_one(dict(doc))
            doc.pop("_id", None)
            return doc
        split = closed[int(len(closed) * boa.TRAIN)]["bar_t"]
        sc = lambda rows: _score(rows, f, muted, split)  # noqa: E731
        singles = [(k, v) for k, (_, vals) in PARAMS.items() for v in vals]
        single_rows = await ev_many([{**E0, k: v} for k, v in singles])
        table = [{"param": k, "label": PARAMS[k][0], "value": v, "value_label": fmt(k, v), "current": E0[k] == v, **sc(rows)}
                 for (k, v), rows in zip(singles, single_rows)]
        stop_grid = [(b, 1.0, t) for b in PARAMS["sl_buffer_atr"][1] for t in ("same", "rr")] + \
                    [(0.0, m, t) for m in PARAMS["sl_mult"][1][1:] for t in ("same", "rr")]
        stop_E = [{**E0, "sl_buffer_atr": b, "sl_mult": m, "tp_mode": t} for b, m, t in stop_grid]
        stop_table = [{"buf": E["sl_buffer_atr"], "mult": E["sl_mult"], "tp_mode": E["tp_mode"], "tp_label": fmt("tp_mode", E["tp_mode"]),
                       "current": all(E[k] == E0[k] for k in ("sl_buffer_atr", "sl_mult", "tp_mode")), **sc(rows)}
                      for E, rows in zip(stop_E, await ev_many(stop_E))]
        E, best, steps = dict(E0), sc(base_rows), []
        for _ in range(3):
            cands = [{**E, k: v} for k, (_, vals) in PARAMS.items() for v in vals if E[k] != v]
            cands += [c for c in ({**E, "sl_buffer_atr": b, "sl_mult": m, "tp_mode": t} for b, m, t in stop_grid) if c != E and c not in cands]
            scored = [(c, sc(r)) for c, r in zip(cands, await ev_many(cands))]
            ok = [(c, s) for c, s in scored if s["train"]["n"] >= MIN_SAMPLE and s["train"]["total_r"] > best["train"]["total_r"] + 1]
            if not ok:
                break
            c, s = max(ok, key=lambda x: x[1]["train"]["total_r"])
            steps.append("; ".join(f"{PARAMS[k][0]}: {fmt(k, E[k])} → {fmt(k, c[k])}" for k in PARAMS if c[k] != E[k]))
            E, best = c, s
        base = sc(base_rows)
        doc = {"id": new_id(), "at": now_iso(), "trigger": trigger, "current": E0, "split_time": _iso(split), "base": base,
               "table": table, "stop_table": stop_table, "best": E, "best_score": best, "steps": steps, "evals": len(cache)}
        await db.bo_entry_runs.insert_one(dict(doc))
        doc.pop("_id", None)
        passed = E != E0 and best["test"]["n"] >= MIN_SAMPLE // 3 and best["test"]["total_r"] > base["test"]["total_r"]
        reason = "улучшений входа не найдено" if E == E0 else (None if passed else "не прошёл проверку на последних 30% истории")
        doc["package"] = await _save_pkg(trigger, E0, E, steps, {"base": base, "cand": best}, split, len(cache), reason, cfg)
        await db.bo_entry_runs.update_one({"id": doc["id"]}, {"$set": {"package": doc["package"]}})
        return doc
    except Exception as e:  # noqa: BLE001
        log.exception("entry analysis failed")
        await db.bo_entry_runs.insert_one({"id": new_id(), "at": now_iso(), "trigger": trigger, "error": f"ошибка анализа: {e}"})
        return None
    finally:
        _state.update(running=False, stage=None)


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat() if t else None


async def _save_pkg(trigger, E0, E, steps, m, split, evals, reason, cfg):
    changes = [{"key": k, "label": PARAMS[k][0], "from": fmt(k, E0[k]), "to": fmt(k, E[k])} for k in PARAMS if E0[k] != E[k]]
    pkg = {"id": new_id(), "kind": "entry", "created_at": now_iso(), "trigger": trigger, "changes": changes, "steps": steps,
           "metrics": {k: {"train": v["train"], "test": v["test"]} for k, v in m.items()} if m else None,
           "split_time": _iso(split), "evals": evals or 0, "params_after": {"entry": E},
           "status": "rejected_auto" if reason else "proposed", "reason": reason}
    if not reason:
        await db.bo_packages.update_many({"status": "proposed", "kind": "entry"}, {"$set": {"status": "expired", "reason": "заменён более новым предложением"}})
    await db.bo_packages.insert_one(dict(pkg))
    pkg.pop("_id", None)
    if not reason and cfg.get("entry_auto"):
        pkg = await boa.apply(pkg["id"], auto=True)
        asyncio.create_task(reapply())
    return pkg


async def reapply():
    """Recomputes entries/trades of history (backfill) events with the current entry params."""
    if _state["reapplying"]:
        _state["dirty"] = True
        return
    _state.update(reapplying=True, dirty=False)
    try:
        import bo_rules
        cfg = await bo.config()
        E = bo.entry_params(cfg)
        for sym in await db.breakouts.distinct("symbol"):
            rules = bo_rules.active(cfg, sym)
            try:
                h4, d, w = await bo._candles(sym, 3100)
            except Exception as e:  # noqa: BLE001
                log.warning("reapply %s: %s", sym, e)
                continue
            evs = await db.breakouts.find({"symbol": sym}).to_list(10000)

            def work():
                for ev in evs:
                    if ev.get("backfill"):
                        for k in ("fvg", "trade", "analysis", "base"):
                            ev.pop(k, None)
                        ev["status"] = "watching"
                    bo.evolve(ev, h4, d, w, E, rules)
                return evs
            import vision
            import execcost
            ctx = await execcost.context([sym])
            for ev in await asyncio.to_thread(work):
                execcost.bo_event(ev, h4, ctx)
                await vision.tag_event(ev, h4, w)
                await db.breakouts.replace_one({"_id": ev["_id"]}, ev)
    finally:
        _state["reapplying"] = False
    if _state["dirty"]:
        await reapply()


async def history():
    snaps = await db.bo_config_history.find({}, {"_id": 0}).sort("at", -1).to_list(300)
    rbs = await db.bo_rollbacks.find({}, {"_id": 0}).sort("at", -1).to_list(100)
    return {"snapshots": snaps, "rollbacks": rbs}


async def seed():
    if not await db.bo_config_history.count_documents({}):
        await db.bo_config_history.insert_one({"at": now_iso(), "reason": "начальное состояние", "params": bo.snapshot(await bo.config())})


async def restore(date):
    cutoff = f"{date}T23:59:59.999999+00:00"
    snap = await db.bo_config_history.find_one({"at": {"$lte": cutoff}}, {"_id": 0}, sort=[("at", -1)])
    earliest = False
    if not snap:
        snap = await db.bo_config_history.find_one({}, {"_id": 0}, sort=[("at", 1)])
        earliest = True
    if not snap:
        return None
    cur = bo.snapshot(await bo.config())
    await bo.save_config(snap["params"], reason=f"возврат настроек на {date}")
    at = now_iso()
    r = await db.bo_packages.update_many({"status": {"$in": ["applied", "superseded"]}, "applied_at": {"$gt": cutoff}},
                                         {"$set": {"status": "rolled_back", "rolled_back_at": at}})
    doc = {"id": new_id(), "at": at, "date": date, "snapshot_at": snap["at"], "earliest": earliest, "from": cur, "to": snap["params"],
           "packages_rolled_back": r.modified_count, "entry_changed": cur["entry"] != snap["params"]["entry"]}
    await db.bo_rollbacks.insert_one(dict(doc))
    doc.pop("_id", None)
    return doc


def status():
    return dict(_state)
