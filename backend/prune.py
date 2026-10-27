"""Disable losing pairs / strategies / pair+strategy combos of the engine strategies, with preview, re-enable and history."""
from collections import defaultdict
from core import db, get_settings, save_settings, now_iso, new_id, STRATEGY_NAMES
from engine import engine_params
import instruments

MIN_N = 10


async def _trades(source):
    q = {"status": "closed", "result_r": {"$ne": None}}
    q["source"] = source if source != "all" else {"$ne": "demo"}
    return await db.trades.find(q, {"_id": 0, "symbol": 1, "strategy": 1, "result_r": 1}).to_list(200000)


def _agg(ts, key):
    by = defaultdict(list)
    for t in ts:
        by[key(t)].append(t["result_r"])
    return {k: {"n": len(v), "total_r": round(sum(v), 2)} for k, v in by.items()}


async def state():
    s = await get_settings()
    P = engine_params(s)
    return {"disabled_pairs": s.get("disabled_pairs") or [], "disabled_strategies": [k for k, v in P["enabled"].items() if not v],
            "blocked": P.get("blocked") or [], "pruned_blocked": [x for x in (s.get("pruned_blocked") or []) if x in (P.get("blocked") or [])],
            "names": STRATEGY_NAMES,
            "log": await db.prune_log.find({}, {"_id": 0}).sort("at", -1).to_list(50)}


async def preview(source):
    ts = await _trades(source)
    st = await state()
    total = round(sum(t["result_r"] for t in ts), 2)
    pairs = sorted(([k, v] for k, v in _agg(ts, lambda t: t["symbol"]).items() if v["n"] >= MIN_N and v["total_r"] < 0 and k not in st["disabled_pairs"]),
                   key=lambda x: x[1]["total_r"])
    strat = _agg(ts, lambda t: t["strategy"])
    off = sorted(([k, v] for k, v in strat.items() if v["n"] >= MIN_N and v["total_r"] < 0 and k not in st["disabled_strategies"]), key=lambda x: x[1]["total_r"])
    offs = {k for k, _ in off} | set(st["disabled_strategies"])
    combos = sorted(([k, v] for k, v in _agg(ts, lambda t: f"{t['symbol']}|{t['strategy']}").items()
                     if v["n"] >= MIN_N and v["total_r"] < 0 and k.split("|")[1] not in offs and k not in st["blocked"]), key=lambda x: x[1]["total_r"])
    gain_p = round(-sum(v["total_r"] for _, v in pairs), 2)
    gain_s = round(-sum(v["total_r"] for _, v in off) - sum(v["total_r"] for _, v in combos), 2)
    row = lambda k, v, **x: {"key": k, **v, **x}  # noqa: E731
    return {"source": source, "min_n": MIN_N, "trades": len(ts), "total_r": total,
            "pairs": {"items": [row(k, v) for k, v in pairs], "gain_r": gain_p, "after_r": round(total + gain_p, 2)},
            "strategies": {"disable": [row(k, v, name=STRATEGY_NAMES.get(k, k)) for k, v in off],
                           "block": [row(k, v, name=STRATEGY_NAMES.get(k.split("|")[1], k)) for k, v in combos],
                           "gain_r": gain_s, "after_r": round(total + gain_s, 2)}}


async def _log(action, kind, items, source=None, gain=None):
    await db.prune_log.insert_one({"id": new_id(), "at": now_iso(), "action": action, "kind": kind, "items": items, "source": source, "gain_r": gain})


async def _save_engine(s, enabled=None, blocked=None):
    eng = dict(s.get("engine", {}))
    if enabled is not None:
        eng["enabled"] = enabled
    if blocked is not None:
        eng["blocked"] = blocked
    await save_settings({"engine": eng})


async def apply(kind, source):
    pv = await preview(source)
    s = await get_settings()
    P = engine_params(s)
    if kind == "pairs":
        items = [x["key"] for x in pv["pairs"]["items"]]
        if items:
            await save_settings({"disabled_pairs": sorted(set(s.get("disabled_pairs") or []) | set(items))})
            await _log("disable", "pairs", items, source, pv["pairs"]["gain_r"])
        return {"disabled": items}
    off = [x["key"] for x in pv["strategies"]["disable"]]
    blk = [x["key"] for x in pv["strategies"]["block"]]
    if off or blk:
        await _save_engine(s, {**P["enabled"], **{k: False for k in off}}, sorted(set(P.get("blocked") or []) | set(blk)))
        await save_settings({"pruned_blocked": sorted(set(s.get("pruned_blocked") or []) | set(blk))})
        await _log("disable", "strategies", off + blk, source, pv["strategies"]["gain_r"])
    return {"disabled": off, "blocked": blk}


async def heat_set(keys, off):
    """Heatmap: switch pair|strategy cells off (engine `blocked`) or back on."""
    s = await get_settings()
    cur = engine_params(s).get("blocked") or []
    known = set(s.get("pairs") or []) | {p for g in instruments.GROUPS.values() for p in g["items"]}
    keys = [k for k in dict.fromkeys(keys) if k.count("|") == 1 and k.split("|")[0] in known and k.split("|")[1] in STRATEGY_NAMES]
    items = [k for k in keys if (k not in cur) == off]
    new = sorted(set(cur) | set(items)) if off else [x for x in cur if x not in items]
    await _save_engine(s, blocked=new)
    if not off:
        await save_settings({"pruned_blocked": [x for x in (s.get("pruned_blocked") or []) if x not in items]})
    if items:
        await _log("disable" if off else "enable", "heatmap", items)
    return {"blocked": new, "changed": items}


async def enable(kind, item=None):
    """kind: pair | strategy | combo; item None = all of that kind."""
    s = await get_settings()
    P = engine_params(s)
    if kind == "pair":
        cur = s.get("disabled_pairs") or []
        items = cur if item is None else [item]
        await save_settings({"disabled_pairs": [x for x in cur if x not in items]})
    elif kind == "strategy":
        cur = [k for k, v in P["enabled"].items() if not v]
        items = cur if item is None else [item]
        await _save_engine(s, enabled={**P["enabled"], **{k: True for k in items}})
    else:
        cur = P.get("blocked") or []
        mine = s.get("pruned_blocked") or []
        items = [x for x in cur if x in mine] if item is None else [item]
        await _save_engine(s, blocked=[x for x in cur if x not in items])
        await save_settings({"pruned_blocked": [x for x in mine if x not in items]})
    if items:
        await _log("enable", kind, items)
    return await state()
