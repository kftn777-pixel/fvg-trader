"""Settings by day for «Наборы»: one version per day (the last one) from automatic snapshots (housekeeping, every 5 min when something
changed), releases and the settings each backtest run used; W-breakout parameters from their change history. Roll back to any day."""
import hashlib
import json
from bisect import bisect_right
from datetime import datetime

from core import db, now_iso, save_settings

SRC_RU = {"auto": "автоснимок", "release": "релиз", "backtest": "бэктест", "rollback": "откат"}


def _day(iso):
    import autotrade as at
    return datetime.fromisoformat(iso).astimezone(at.MSK).date().isoformat()


def _hash(x):
    return hashlib.sha1(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()[:16]


async def _snap():
    import breakout as bo
    import presets
    return {**await presets.snapshot(), "breakout": bo.snapshot(await bo.config())}


async def capture(src="auto"):
    day = _day(now_iso())
    snap = await _snap()
    h = _hash(snap)
    d = await db.settings_days.find_one({"_id": day}, {"hash": 1})
    if d and d.get("hash") == h:
        return False
    await db.settings_days.replace_one({"_id": day}, {"day": day, "at": now_iso(), "src": src, "snap": snap, "hash": h}, upsert=True)
    return True


async def _backfill():
    """Past days from the journals: settings each backtest run used and releases; breakout params at that moment from their history."""
    if await db.settings_days.find_one({"_id": "_meta"}):
        return
    items = []
    async for r in db.backtest_runs.find({"snap": {"$ne": None}}, {"_id": 0, "started": 1, "snap": 1}):
        items.append((r["started"], "backtest", r["snap"]))
    async for p in db.presets.find({}, {"_id": 0, "created_at": 1, "updated_at": 1, "settings": 1}):
        items.append((p.get("updated_at") or p["created_at"], "release", p["settings"]))
    hist = [(h["at"], h["params"]) async for h in db.bo_config_history.find({}, {"_id": 0, "at": 1, "params": 1}).sort("at", 1)]
    hts = [h[0] for h in hist]
    best = {}
    for at_, src, snap in sorted(items, key=lambda x: x[0]):
        k = bisect_right(hts, at_) - 1
        best[_day(at_)] = (at_, src, {**snap, **({"breakout": hist[k][1]} if k >= 0 else {})})
    for day, (at_, src, snap) in best.items():
        if not await db.settings_days.find_one({"_id": day}, {"_id": 1}):
            await db.settings_days.insert_one({"_id": day, "day": day, "at": at_, "src": src, "snap": snap, "hash": _hash(snap)})
    await db.settings_days.insert_one({"_id": "_meta", "at": now_iso()})


def _brief(rows):
    if not rows:
        return "без изменений"
    parts = []
    for r in rows[:3]:
        if r.get("list"):
            parts.append(f"{r['label']}: " + " ".join(x for x in (f"+{len(r['added'])}" if r["added"] else "", f"−{len(r['removed'])}" if r["removed"] else "") if x))
        else:
            parts.append(f"{r['label']}: {_v(r.get('from'))} → {_v(r.get('to'))}")
    more = f" и ещё {len(rows) - 3}" if len(rows) > 3 else ""
    return f"{len(rows)} изм.: " + "; ".join(parts) + more


def _v(x):
    return "вкл" if x is True else "выкл" if x is False else "—" if x is None else f"{x:g}" if isinstance(x, float) else str(x)


def _pair(a, b):
    """Only what both versions recorded is compared (early journal snapshots lack some sections)."""
    import presets
    a, b = presets._common(a, b)
    keep = set(a) & set(b)
    return {k: v for k, v in a.items() if k in keep}, {k: v for k, v in b.items() if k in keep}


async def listing():
    import presets
    await _backfill()
    await capture()
    docs = await db.settings_days.find({"_id": {"$ne": "_meta"}}, {"_id": 0}).sort("day", 1).to_list(400)
    cur = await _snap()
    out, prev = [], None
    for d in docs:
        rows = presets.diff(*_pair(prev["snap"], d["snap"])) if prev else []
        now = presets.diff(*_pair(d["snap"], cur))
        out.append({"day": d["day"], "at": d["at"], "src": d["src"], "src_ru": SRC_RU.get(d["src"], d["src"]), "has_bo": "breakout" in d["snap"],
                    "brief": _brief(rows) if prev else "первая сохранённая версия", "n_changes": len(rows), "changes": rows[:12],
                    "n_vs_current": len(now), "current": not now})
        prev = d
    return {"items": out[::-1]}


async def rollback(day):
    import breakout as bo
    import presets
    import puremode
    if (await puremode.state())["on"]:
        raise ValueError("сначала выключите «Чистый движок» — он вернёт прежние настройки сам")
    d = await db.settings_days.find_one({"_id": day}, {"_id": 0})
    if not d or day == "_meta":
        raise LookupError("версии за этот день нет")
    snap = d["snap"]
    backup = None
    try:
        backup = (await presets.create(f"Перед откатом на {datetime.fromisoformat(day).strftime('%d.%m.%Y')} · {datetime.now(presets.at.MSK).strftime('%d.%m %H:%M')}"))["id"]
    except ValueError:
        backup = None
    before = await _snap()
    raw = await db.settings.find_one({"_id": "main"}, {"_id": 0, "autotrade": 1}) or {}
    await save_settings({**{k: snap[k] for k in presets.KEYS if k in snap}, "autotrade": {**(raw.get("autotrade") or {}), **(snap.get("autotrade") or {})}})
    if snap.get("breakout"):
        b = snap["breakout"]
        await bo.save_config({k: b[k] for k in ("filters", "muted", "entry", "rules") if k in b}, reason=f"откат настроек на {day}")
    after = await _snap()
    await capture("rollback")
    ch = presets.diff(*_pair(before, after))
    stale = presets.stale(before, after) or []
    if ch:
        await puremode._rerun(before.get("breakout") != after.get("breakout"))
    return {"day": day, "changed": len(ch), "backup": bool(backup), "rerun": bool(ch), "stale": stale}
