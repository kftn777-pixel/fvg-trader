"""Self-analysis switches. Weak sides (leaks) → engine.skip rules {dim, value}; recommendations → concrete parameter changes remembered with the
previous values (switching off restores exactly what was there, unless the value was changed by hand since). The engine reads engine.skip and
engine.target on every setup, so a switch acts on live trading and on the backtest (replays use the same engine) at once."""
from core import db, get_settings, now_iso, save_settings
from engine import DEFAULT_ENGINE, engine_params

PARAM_RU = {"sl_buf_atr": "буфер стопа, ×ATR", "be_at_r": "безубыток при, R", "min_fvg_atr": "мин. размер H4 FVG, ×ATR", "be_on": "безубыток"}
TARGET_RU = {"fixed2": "фикс 2R", "fixed3": "фикс 3R", "fractal": "W фрактал"}


def leak_key(dim, value):
    return f"skip:{dim}:{value}"


def rec_key(r):
    return f"rec:{r['kind']}:{r.get('tag') or r.get('strategy') or r.get('value') or r['text'][:40]}"


async def latest():
    return await db.self_analysis.find_one({}, {"_id": 0}, sort=[("at", -1)])


def _fill(r, doc):
    """Older analyses: leak / target recommendations without dim, value, variant."""
    if r["kind"] == "leak" and not r.get("value"):
        lk = next((x for x in doc.get("leaks") or [] if x["value"] in r["text"]), None)
        r = {**r, **({"dim": lk["dim"], "value": lk["value"]} if lk else {})}
    if r["kind"] == "target" and not r.get("variant"):
        r = {**r, "variant": ((doc.get("target_compare") or {}).get(r["strategy"]) or {}).get("best")}
    return r


def _num(path, old, new):
    return {"path": f"engine.{path}", "old": old, "new": new, "label": f"{PARAM_RU[path]}: {old:g} → {new:g}"}


def plan(r, P, tc=None):
    """Changes a recommendation applies (empty — advice only). Target advice changes only strategies whose own replay favours the new target."""
    tag, kind, tc = r.get("tag"), r["kind"], tc or {}
    sts = [s for s, on in P["enabled"].items() if on]
    better = lambda s, vs: max((v for v in vs if (tc.get(s) or {}).get(v, {}).get("n")), key=lambda v: tc[s][v]["total_r"], default=None)  # noqa: E731
    gain = lambda s, v: v and tc[s][v]["total_r"] > tc[s]["actual"]["total_r"]  # noqa: E731
    tgt = lambda mode, ss: [{"path": f"engine.target.{s}", "old": (P.get("target") or {}).get(s), "new": mode,  # noqa: E731
                             "label": f"{s}: цель {TARGET_RU[mode]}"} for s in ss]
    if kind == "tag":
        if tag == "stop_hunt":
            return [_num("sl_buf_atr", P["sl_buf_atr"], round(P["sl_buf_atr"] * 1.5, 3) or 0.1)]
        if tag == "be_cut":
            return [_num("be_at_r", P["be_at_r"], round(P["be_at_r"] + 0.5, 2))]
        if tag == "instant_loss":
            return [_num("min_fvg_atr", P["min_fvg_atr"], round(P["min_fvg_atr"] * 1.25, 3) or 0.1)]
        if tag in ("near_miss", "early_tp"):
            vs = ("fixed2",) if tag == "near_miss" else ("fixed3", "fractal")
            return [c for s in sts if gain(s, better(s, vs)) for c in tgt(better(s, vs), [s])]
    if kind == "target" and r.get("variant") in TARGET_RU:
        return tgt(r["variant"], [r["strategy"]])
    if kind == "target" and r.get("variant") == "no_be":
        st = r["strategy"]
        return [{"path": "engine.be_skip", "add": st, "label": f"{st}: без безубытка"}]
    if kind == "leak" and r.get("value"):
        return [{"path": "engine.skip", "add": {"dim": r.get("dim") or "Пара × стратегия", "value": r["value"]},
                 "label": f"не торговать: {r.get('dim') or 'Пара × стратегия'} = {r['value']}"}]
    return []


def _get(P, path):
    cur = {"engine": P}
    for k in path.split("."):
        cur = (cur or {}).get(k) if isinstance(cur, dict) else None
    return cur


async def _skip_rules():
    return list(engine_params(await get_settings()).get("skip") or [])


async def _apply(changes):
    P = engine_params(await get_settings())
    patch = {}
    for c in changes:
        if "add" in c:
            cur = patch.get(c["path"], list(_get(P, c["path"]) or []))
            patch[c["path"]] = cur + ([c["add"]] if c["add"] not in cur else [])
        else:
            patch[c["path"]] = c["new"]
    if patch:
        await save_settings(patch)


async def _revert(changes):
    P = engine_params(await get_settings())
    patch = {}
    for c in changes:
        if "add" in c:
            patch[c["path"]] = [x for x in patch.get(c["path"], list(_get(P, c["path"]) or [])) if x != c["add"]]
        elif _get(P, c["path"]) == c["new"]:
            patch[c["path"]] = c["old"] if c["old"] is not None else (DEFAULT_ENGINE.get(c["path"].split(".", 1)[1]) if c["path"].count(".") == 1 else None)
    if patch:
        await save_settings(patch)


async def state():
    s = await get_settings()
    P, doc = engine_params(s), await latest()
    tg = s.get("self_toggles") or {}
    recs = [_fill(r, doc) for r in (doc or {}).get("recommendations") or []]
    items = []
    for r in recs:
        k = rec_key(r)
        on = bool((tg.get(k) or {}).get("on"))
        ch = (tg.get(k) or {}).get("changes") if on else plan(r, P, (doc or {}).get("target_compare"))
        items.append({"key": k, "on": on, "changes": [c["label"] for c in ch or []], "applicable": bool(ch)})
    skip = P.get("skip") or []
    return {"recs": items, "skip": skip, "skip_keys": [leak_key(x["dim"], x["value"]) for x in skip], "target": P.get("target") or {},
            "all_on": bool(items) and all(i["on"] for i in items if i["applicable"]) and any(i["applicable"] for i in items)}


async def toggle_rec(key, on):
    s = await get_settings()
    tg = dict(s.get("self_toggles") or {})
    doc = await latest()
    r = next((_fill(x, doc) for x in (doc or {}).get("recommendations") or [] if rec_key(_fill(x, doc)) == key), None)
    cur = tg.get(key) or {}
    if on and not cur.get("on"):
        if not r:
            raise ValueError("совет не найден — обновите самоанализ")
        ch = plan(r, engine_params(s), (doc or {}).get("target_compare"))
        if not ch:
            raise ValueError("этот совет нельзя применить автоматически")
        held = {c["path"]: c for k2, v in tg.items() if k2 != key and v.get("on") for c in v.get("changes") or [] if "add" not in c}
        ch = [{**c, "old": held[c["path"]]["old"]} if "add" not in c and c["path"] in held else c for c in ch]
        await _apply(ch)
        tg[key] = {"on": True, "changes": ch, "text": r["text"], "at": now_iso()}
    elif not on and cur.get("on"):
        val = lambda c: (c["path"], repr(c.get("new", c.get("add"))))  # noqa: E731
        held = {val(c) for k2, v in tg.items() if k2 != key and v.get("on") for c in v.get("changes") or []}
        await _revert([c for c in cur.get("changes") or [] if val(c) not in held])
        tg[key] = {**cur, "on": False, "off_at": now_iso()}
    await save_settings({"self_toggles": tg})
    return await state()


async def toggle_all(on):
    st = await state()
    for i in st["recs"]:
        if i["applicable"] and i["on"] != on:
            await toggle_rec(i["key"], on)
    return await state()


async def toggle_leak(dim, value, on):
    """on = trade this slice (rule removed); off = engine.skip rule."""
    skip = await _skip_rules()
    rule = {"dim": dim, "value": value}
    skip = [x for x in skip if x != rule] + ([] if on else [rule])
    await save_settings({"engine.skip": skip})
    return await state()
