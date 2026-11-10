"""Candles and the broker symbol list pushed by the user's MT5 bridge EA (v3). TradingView fills what MT5 cannot give:
symbols the broker lacks, or bars after the last MT5 bar while the terminal is offline (those bars carry src='tv')."""
import asyncio
import logging
import statistics
import time
from datetime import datetime, timezone
from pymongo import UpdateOne
from core import db, get_settings, save_settings
from candles import CandlesUnavailable
import instruments
import mt5map

log = logging.getLogger("mt5feed")
SEC = {"H1": 3600, "H4": 14400, "D": 86400, "W": 604800}
KEEP = 6000
WANT_DAYS = 3
ONLINE_S = 90
MAX_DEEP, MAX_LINES, TRIES = 6, 30, 2
STALL_S = 75
EA_FEED_VER = 3
EA_LATEST = 4
SCALE_TTL = 6 * 3600


async def ea():
    return await db.ea_state.find_one({"_id": "ea"}, {"_id": 0}) or {}


def online(e):
    return bool(e.get("at")) and int(e.get("ver") or 0) >= EA_FEED_VER and \
        (datetime.now(timezone.utc) - datetime.fromisoformat(e["at"])).total_seconds() < ONLINE_S


def classify(path, name):
    p = (path or "").lower()
    if any(w in p for w in ("forex", "currenc", "fx")) or any(mt5map.is_fx(k) for k in mt5map.keys(name)):
        return "forex"
    for g, words in (("indices", ("indic", "index", "indices", "cash")), ("stocks", ("stock", "share", "equit", "nasdaq", "nyse")),
                     ("commodities", ("metal", "energ", "commod", "oil", "agri", "soft"))):
        if any(w in p for w in words):
            return g
    return "forex"


def pip_of(d):
    pt = d.get("point") or 0.0001
    return pt * 10 if d.get("digits") in (3, 5) else pt


async def refresh_extras():
    s = await get_settings()
    import breakout as bo
    ids = [x for x in s.get("mt5_extra") or [] if x.startswith("MT5:")] + [x for x in (await bo.config())["symbols"] if x.startswith("MT5:")]
    async for d in db.mt5_symbols.find({"_id": {"$in": [x[4:] for x in ids]}}, {"_id": 1, "path": 1, "point": 1, "digits": 1}):
        instruments.EXTRA[f"MT5:{d['_id']}"] = {"pip": pip_of(d), "group": classify(d.get("path"), d["_id"])}


async def want(bsym, tf, count, live=False):
    now = time.time()
    key = f"{bsym}|{tf}"
    cur = await db.mt5_series.find_one({"_id": key}, {"want": 1}) or {}
    upd = {"sym": bsym, "tf": tf, "req_at": now, **({"live_at": now} if live else {})}
    if count > (cur.get("want") or 0):
        upd.update(want=min(count, KEEP), tries=0)
    await db.mt5_series.update_one({"_id": key}, {"$set": upd}, upsert=True)


async def lines(off):
    """NEED|sym|tf|from_server_time|count lines for this poll (deep history first, live charts every poll, new closed bars)."""
    now = time.time()
    out = []
    meta = await db.mt5_feed.find_one({"_id": "meta"}) or {}
    if (not meta.get("at") or now - meta["at"] > 86400) and now - (meta.get("asked") or 0) > 600:
        out.append("SYMS|1")
        await db.mt5_feed.update_one({"_id": "meta"}, {"$set": {"asked": now}}, upsert=True)
    deep = 0
    async for s in db.mt5_series.find({"req_at": {"$gt": now - WANT_DAYS * 86400}}).sort("req_at", -1):
        if len(out) >= MAX_LINES:
            break
        asked, last, n = s.get("asked_at") or 0, s.get("last_t") or 0, s.get("n") or 0
        upd = {"$set": {"asked_at": now}}
        if n < (s.get("want") or 0) and (s.get("tries") or 0) < TRIES and deep < MAX_DEEP and now - (s.get("deep_at") or 0) >= 60:
            deep += 1
            line, upd = f"NEED|{s['sym']}|{s['tf']}|0|{s['want'] + 2}", {"$set": {"asked_at": now, "deep_at": now}, "$inc": {"tries": 1}}
        elif (s.get("live_at") or 0) > now - 120 and now - asked >= 4 and last:
            line = f"NEED|{s['sym']}|{s['tf']}|{int(last + off)}|0"
        elif last and now >= last + 2 * SEC[s["tf"]] and now - asked >= 60:
            line = f"NEED|{s['sym']}|{s['tf']}|{int(last + off)}|0"
        else:
            continue
        out.append(line)
        await db.mt5_series.update_one({"_id": s["_id"]}, upd)
    return out


async def _store(sym, tf, rows):
    now = time.time()
    sec = SEC.get(tf)
    if not sec:
        return
    key = f"{sym}|{tf}"
    closed = [r for r in rows if r["t"] + sec <= now]
    live = next((r for r in reversed(rows) if r["t"] + sec > now), None)
    doc = await db.mt5_candles.find_one({"_id": key}, {"c": 1}) or {}
    merged = {c["t"]: c for c in doc.get("c") or []}
    merged.update({c["t"]: c for c in closed})
    bars = [merged[t] for t in sorted(merged)][-KEEP:]
    await db.mt5_candles.replace_one({"_id": key}, {"_id": key, "c": bars, "live": live and {**live, "at": now}, "at": now}, upsert=True)
    await db.mt5_series.update_one({"_id": key}, {"$set": {"sym": sym, "tf": tf, "n": len(bars), "last_t": bars[-1]["t"] if bars else 0,
                                                           "synced_at": now, "err": None}}, upsert=True)


def _swap(f):
    return {"swap_mode": int(_num(f[0])), "swap_long": _num(f[1]), "swap_short": _num(f[2]), "swap3": int(_num(f[3]))} if len(f) >= 4 else {}


def _num(x):
    try:
        return float(x)
    except ValueError:
        return 0.0


async def ingest_candles(body, off):
    """S|sym|tf|n + rows t,o,h,l,c (broker server time) · P|sym|spec… · E|sym|tf|error."""
    cur, rows, n = None, [], 0
    for line in body.splitlines():
        if line.startswith(("S|", "E|", "P|")):
            if cur:
                await _store(*cur, rows)
                n += 1
            cur, rows = None, []
            f = line.split("|")
            if f[0] == "S" and len(f) >= 3:
                cur = (f[1], f[2])
            elif f[0] == "E" and len(f) >= 4:
                await db.mt5_series.update_one({"_id": f"{f[1]}|{f[2]}"}, {"$set": {"err": f[3][:120], "synced_at": time.time()}})
            elif f[0] == "P" and len(f) >= 10:
                spec = {"tick_value": _num(f[2]), "tick_size": _num(f[3]), "vol_min": _num(f[4]), "vol_step": _num(f[5]), "vol_max": _num(f[6]),
                        "point": _num(f[8]), "digits": int(_num(f[9])), "spec_at": time.time(), **_swap(f[10:14]),
                        **(({"comm_lot": _num(f[14]), "comm_vol": _num(f[15])} if _num(f[14]) >= 0 else {"comm_lot": None, "comm_vol": 0}) if len(f) >= 16 else {})}
                sp = int(_num(f[7]))
                await db.mt5_symbols.update_one({"_id": f[1]}, {"$set": spec, **({"$push": {"spreads": {"$each": [sp], "$slice": -50}}} if sp > 0 else {})})
        elif cur and line:
            p = line.split(",")
            if len(p) >= 5:
                rows.append({"t": int(_num(p[0])) - off, "o": _num(p[1]), "h": _num(p[2]), "l": _num(p[3]), "c": _num(p[4])})
    if cur:
        await _store(*cur, rows)
        n += 1
    return n


async def ingest_symbols(body, reset, last):
    now = time.time()
    meta = await db.mt5_feed.find_one({"_id": "meta"}) or {}
    batch = now if reset or not meta.get("batch") else meta["batch"]
    if reset:
        await db.mt5_feed.update_one({"_id": "meta"}, {"$set": {"batch": batch}}, upsert=True)
    ops = []
    for line in body.splitlines():
        f = line.split("|")
        if len(f) < 15 or not f[0]:
            continue
        doc = {"desc": f[1], "path": f[2], "digits": int(_num(f[3])), "point": _num(f[4]), "vol_min": _num(f[5]), "vol_step": _num(f[6]),
               "vol_max": _num(f[7]), "contract": _num(f[8]), "tick_value": _num(f[9]), "tick_size": _num(f[10]), "trade_mode": int(_num(f[12])),
               "cur_profit": f[13], "cur_base": f[14], "batch": batch, **_swap(f[15:19])}
        sp = int(_num(f[11]))
        ops.append(UpdateOne({"_id": f[0]}, {"$set": doc, **({"$push": {"spreads": {"$each": [sp], "$slice": -50}}} if sp > 0 else {})}, upsert=True))
    if ops:
        await db.mt5_symbols.bulk_write(ops, ordered=False)
    if last:
        await db.mt5_symbols.delete_many({"batch": {"$ne": batch}})
        e = await ea()
        await db.mt5_feed.update_one({"_id": "meta"}, {"$set": {"at": now, "count": await db.mt5_symbols.count_documents({}),
                                                                "server": e.get("server"), "company": e.get("company")}}, upsert=True)
        mt5map.invalidate()
        await refresh_extras()
    return len(ops)


async def _fresh(key, gran):
    s = await db.mt5_series.find_one({"_id": key}, {"last_t": 1, "synced_at": 1}) or {}
    now = time.time()
    return now < (s.get("last_t") or 0) + 2 * SEC[gran] or ((s.get("synced_at") or 0) > now - 600 and online(await ea()))


async def scale_ok(sym, bsym, bars):
    """The broker symbol must be the same instrument as on TradingView: median close ratio on common bars within 0.8…1.25
    (re-checked every 6 h). A mismatch drops the symbol from the automatic mapping (no candles, no orders)."""
    s = await db.mt5_scale.find_one({"_id": bsym})
    if s and s.get("app") == sym and time.time() - s["at"] < SCALE_TTL:
        return s["ok"]
    import datacheck
    tv = await datacheck.tv_bars(sym, 300)
    if not tv or not bars:
        return True
    tvm = {b["t"]: b["c"] for b in tv}
    rs = [b["c"] / tvm[b["t"]] for b in bars[-300:] if tvm.get(b["t"])] or ([bars[-1]["c"] / tv[-1]["c"]] if tv[-1]["c"] else [])
    if not rs:
        return True
    r = statistics.median(rs)
    ok = 0.8 <= r <= 1.25
    await db.mt5_scale.replace_one({"_id": bsym}, {"_id": bsym, "app": sym, "ratio": round(r, 4), "ok": ok, "n": len(rs), "at": time.time()}, upsert=True)
    if not ok:
        log.warning("MT5 %s is not %s: price ratio %.3f — mapping dropped", bsym, sym, r)
        mt5map.invalidate()
    return ok


async def get(sym, gran, count, tv_fetch):
    """(candles, source): mt5 · mt5+tv (TradingView bars after the last MT5 bar) · tv (symbol not at the broker yet)."""
    bsym = await mt5map.resolve(sym)
    own = sym.startswith("MT5:")
    if bsym:
        key = f"{bsym}|{gran}"
        await want(bsym, gran, count)
        bars = ((await db.mt5_candles.find_one({"_id": key}, {"c": 1})) or {}).get("c") or []
        if bars and not own and not await scale_ok(sym, bsym, bars if gran == "H4" else ((await db.mt5_candles.find_one({"_id": f"{bsym}|H4"}, {"c": 1})) or {}).get("c") or []):
            bars = []
        if bars:
            if own or await _fresh(key, gran):
                return bars[-count:], "mt5"
            try:
                tv, _ = await tv_fetch(sym, gran, count)
            except Exception:  # noqa: BLE001
                tv = []
            tail = [{**b, "src": "tv"} for b in tv if b["t"] >= bars[-1]["t"] + 0.75 * SEC[gran]]
            return (bars + tail)[-count:], "mt5+tv" if tail else "mt5"
    if own:
        raise CandlesUnavailable(f"нет свечей MT5 по {sym[4:]} — советник ещё не прислал историю")
    data, _ = await tv_fetch(sym, gran, count)
    return [{**b, "src": "tv"} for b in data], "tv"


async def live(sym, gran):
    bsym = await mt5map.resolve(sym)
    if not bsym:
        return None
    await want(bsym, gran, 300, live=True)
    lv = ((await db.mt5_candles.find_one({"_id": f"{bsym}|{gran}"}, {"live": 1})) or {}).get("live")
    return lv if lv and lv["at"] > time.time() - 60 else None


async def prefetch(syms, need, timeout=300, progress=None):
    """Asks the EA for deep history of these instruments and waits until it arrives (only when the EA is online)."""
    if not online(await ea()):
        return {"ok": False, "reason": "советник MT5 не на связи — история из того, что уже загружено, и TradingView"}
    keys = []
    for s in syms:
        b = await mt5map.resolve(s)
        for tf, n in (need.items() if b else ()):
            await want(b, tf, n)
            keys.append(f"{b}|{tf}")
    start = moved = time.time()
    seen = None
    while keys and time.time() - start < timeout:
        now = time.time()
        docs = await db.mt5_series.find({"_id": {"$in": keys}}, {"n": 1, "want": 1, "tries": 1, "synced_at": 1, "deep_at": 1, "err": 1}).to_list(None)
        pending = [d for d in docs if _pending(d, now)]
        if progress:
            await progress(len(keys) - len(pending), len(keys))
        if not pending:
            return {"ok": True, "series": len(keys)}
        mark = (len(pending), max((d.get("synced_at") or 0) for d in docs))
        if mark != seen:
            seen, moved = mark, now
        elif now - moved > STALL_S:
            return {"ok": False, "series": len(keys), "stalled": len(pending)}
        await asyncio.sleep(5)
    return {"ok": not keys, "series": len(keys), "timeout": bool(keys)}


def _pending(d, now):
    """Deep history still expected: fewer bars than wanted, no EA error, and a try left or the last deep ask (<90 s) unanswered."""
    if (d.get("n") or 0) >= d.get("want", 0) or d.get("err"):
        return False
    if (d.get("tries") or 0) < TRIES:
        return True
    deep_at = d.get("deep_at") or 0
    return (d.get("synced_at") or 0) < deep_at and now - deep_at < 90


def _spread(d):
    sp = d.get("spreads") or []
    return statistics.median(sp) * (d.get("point") or 0) if sp else 0


async def status():
    import breakout as bo
    e, s = await ea(), await get_settings()
    meta = await db.mt5_feed.find_one({"_id": "meta"}, {"_id": 0, "batch": 0}) or {}
    cfg = await bo.config()
    series = {d["sym"]: d async for d in db.mt5_series.find({"tf": "H4"}, {"_id": 0, "sym": 1, "n": 1, "last_t": 1, "err": 1})}
    rows, seen = [], {}
    for a in list(dict.fromkeys(s["pairs"] + cfg["symbols"])):
        b = mt5map.base(a)
        if b in seen:
            seen[b]["ids"].append(a)
            continue
        bs = await mt5map.resolve(a)
        sr = series.get(bs) or {}
        seen[b] = {"base": b, "ids": [a], "name": instruments.NAMES.get(b) or b.replace("MT5:", ""), "broker": bs,
                   "bars": sr.get("n") or 0, "last": sr.get("last_t"), "err": sr.get("err")}
        rows.append(seen[b])
    errs = [{"series": d["_id"], "err": d["err"]} async for d in db.mt5_series.find({"err": {"$nin": [None, ""]}}, {"err": 1}).limit(8)]
    return {"online": online(e), "at": e.get("at"), "ver": int(e.get("ver") or 0), "need_ver": EA_FEED_VER, "latest": EA_LATEST, "account": e.get("account"),
            "feed_err": e.get("feed_err") or "", "ea_error": e.get("ea_error") or "", "series_errs": errs,
            "server": e.get("server"), "company": e.get("company"), "off": e.get("off"), "symbols": meta.get("count") or 0,
            "symbols_at": meta.get("at"), "candle_source": s["candle_source"], "rows": rows}


async def symbols(q="", cat="", offset=0, limit=100):
    import breakout as bo
    s, cfg = await get_settings(), await bo.config()
    allp = await db.mt5_symbols.find({}, {"_id": 1, "path": 1, "desc": 1}).to_list(None)
    cats = {}
    for d in allp:
        c = (d.get("path") or "").split("\\")[0] or "—"
        cats[c] = cats.get(c, 0) + 1
    ql = q.strip().lower()
    hit = [d["_id"] for d in allp if (not cat or ((d.get("path") or "").split("\\")[0] or "—") == cat)
           and (not ql or ql in d["_id"].lower() or ql in (d.get("desc") or "").lower())]
    hit.sort(key=lambda x: x.lower())
    docs = {d["_id"]: d async for d in db.mt5_symbols.find({"_id": {"$in": hit[offset: offset + limit]}})}
    items = []
    for name in hit[offset: offset + limit]:
        d = docs.get(name) or {}
        aid = await mt5map.app_id(name)
        grp = instruments.GROUP_OF.get(aid) if aid in instruments.TV else None
        items.append({"name": name, "desc": d.get("desc"), "path": d.get("path"), "digits": d.get("digits"), "vol_min": d.get("vol_min"),
                      "comm_lot": d.get("comm_lot") if (d.get("comm_vol") or 0) > 0 else None, "swap_mode": d.get("swap_mode"),
                      "swap_long": d.get("swap_long"), "swap_short": d.get("swap_short"),
                      "vol_step": d.get("vol_step"), "spread": round(_spread(d), 8), "trade_mode": d.get("trade_mode"), "id": aid,
                      "group": grp and instruments.GROUPS[grp]["name"],
                      "main": (s["groups"].get(grp) if grp else aid in s["pairs"]),
                      "bo": (cfg["groups"].get(grp) if grp else (aid in cfg["symbols"]))})
    return {"total": len(hit), "items": items, "categories": sorted(cats.items(), key=lambda x: -x[1])}


async def set_instrument(aid, scope, on):
    import breakout as bo
    if aid in instruments.TV:
        raise ValueError("инструмент группы — включается переключателем группы (Индексы / Акции / Товары)")
    if scope == "main":
        s = await get_settings()
        if aid.startswith("MT5:"):
            cur = [x for x in s.get("mt5_extra") or [] if x != aid]
            await save_settings({"mt5_extra": cur + [aid] if on else cur})
        else:
            cur = [x for x in s["base_pairs"] if x != aid]
            await save_settings({"pairs": cur + [aid] if on else cur})
    else:
        cfg = await bo.config()
        cur = [x for x in cfg["symbols"] if x != aid]
        await bo.save_config({"symbols": cur + [aid] if on else cur}, reason=f"{aid}: {'добавлен' if on else 'убран'} из списка брокера MT5")
    await refresh_extras()
    return {"id": aid, "scope": scope, "on": on}
