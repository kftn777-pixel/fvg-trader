"""«Чистый движок»: one toggle switches off everything built over the engine and the W breakouts (disabled combos and pairs, own stops,
take caps, the take-profit grid, W target, «По графику», margin guard, the AI photo filter, breakout filters and rules) — the engine and
breakouts trade as on the very first launch, with their original parameters. Switching it back restores exactly what was there."""
import asyncio
import copy
from datetime import datetime

from core import db, now_iso
from engine import DEFAULT_ENGINE

TOP = ["engine", "disabled_pairs", "pruned_blocked", "pairs", "groups", "breakout", "limit_cancel_bars", "risk_limit_pct", "default_risk_pct",
       "bt_vision", "vision_main"]
AT = ["grid", "grid_auto", "wtp", "cgrid"]
MISSING = "__missing__"


async def _raw():
    return await db.settings.find_one({"_id": "main"}, {"_id": 0}) or {}


async def state():
    import backtest as bt
    p = (await _raw()).get("pure") or {}
    return {"on": bool(p.get("on")), "at": p.get("at"), "release": p.get("release"), "changes": p.get("changes") or [], "n_changes": p.get("n_changes", 0),
            "bt_running": bt.running()}


def _pristine(raw):
    vm = raw.get("vision_main") or {}
    upd = {"engine": copy.deepcopy(DEFAULT_ENGINE), "disabled_pairs": [], "pruned_blocked": [], "breakout": {}, "bt_vision": False,
           "vision_main": {**vm, "on": False}, "autotrade.grid": False, "autotrade.grid_auto": False, "autotrade.wtp": False, "autotrade.cgrid": False,
           "bt_margin.guard": False}
    return upd, ["pairs", "groups", "limit_cancel_bars", "risk_limit_pct", "default_risk_pct"]


def _saved(raw):
    a, m = raw.get("autotrade") or {}, raw.get("bt_margin") or {}
    return {"top": {k: raw.get(k, MISSING) for k in TOP}, "at": {k: a.get(k, MISSING) for k in AT}, "guard": m.get("guard", MISSING)}


def _restore(sv):
    st, un = {}, []
    for k, v in sv["top"].items():
        (un.append(k) if v == MISSING else st.__setitem__(k, v))
    for k, v in sv["at"].items():
        (un.append(f"autotrade.{k}") if v == MISSING else st.__setitem__(f"autotrade.{k}", v))
    (un.append("bt_margin.guard") if sv["guard"] == MISSING else st.__setitem__("bt_margin.guard", sv["guard"]))
    return st, un


async def _write(st, un, pure):
    upd = {"$set": {**st, "pure": pure}}
    if un:
        upd["$unset"] = {k: "" for k in un}
    await db.settings.update_one({"_id": "main"}, upd, upsert=True)


async def _rerun(bo_changed):
    import backtest as bt
    last = await db.backtest_runs.find_one({"status": "done"}, {"_id": 0, "bars": 1}, sort=[("started", -1)]) or {}
    asyncio.create_task(bt.run(int(last.get("bars") or 3000)))
    if bo_changed:
        import breakout as bo
        asyncio.create_task(bo.rebuild())


async def toggle(on):
    """Switch on: back up (release in «Наборы» + exact copy), write the original settings; off: put the copy back. Both re-run the backtest."""
    import backtest as bt
    import breakout as bo
    import presets
    raw = await _raw()
    cur = raw.get("pure") or {}
    if bool(cur.get("on")) == on:
        raise ValueError("«Чистый движок» уже " + ("включён" if on else "выключен"))
    if bt.running():
        raise ValueError("идёт бэктест — дождитесь окончания")
    before, e0 = await presets.snapshot(), bo.entry_params(await bo.config())
    rel = None
    if on:
        try:
            rel = (await presets.create(f"Перед «Чистым движком» {datetime.now(presets.at.MSK).strftime('%d.%m.%Y %H:%M')}"))["id"]
        except ValueError:
            rel = None
        st, un = _pristine(raw)
        await _write(st, un, {"on": True, "at": now_iso(), "release": rel, "saved": _saved(raw)})
    else:
        st, un = _restore(cur["saved"])
        await _write(st, un, {"on": False, "at": now_iso(), "release": cur.get("release")})
    ch = presets.diff(*presets._common(before, await presets.snapshot()))
    await db.settings.update_one({"_id": "main"}, {"$set": {"pure.changes": [r["label"] for r in ch][:40], "pure.n_changes": len(ch)}})
    await _rerun(bo.entry_params(await bo.config()) != e0)
    return {**await state(), "release_saved": bool(rel) if on else None}
