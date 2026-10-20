"""Preview → published data transfer: export bundle, preview import, replace with automatic backup, restore."""
import gzip
import hashlib
import json
from bson import json_util
from core import db, get_settings, now_iso, new_id, STRATEGIES

SETTINGS_KEYS = ["risk_limit_pct", "default_risk_pct", "limit_cancel_bars", "candle_source", "tv_exchange", "signal_source", "engine",
                 "pairs", "breakout", "disabled_pairs", "pruned_blocked", "groups", "vision_main", "vision_arch", "vision_thr"]
COLLECTIONS = ["improvements", "bo_packages", "stop_packages", "bo_config_history", "bo_rollbacks", "prune_log", "bo_rules_runs",
               "stop_runs", "bo_entry_runs", "bo_thresholds", "backtest_runs", "self_analysis", "vision_models"]
TRADES_Q = {"source": {"$nin": ["live", "demo"]}}
BO_Q = {"backfill": True}
CHUNK = 12 * 1024 * 1024
VERSION = 1


def _r(x):
    return round(x, 2)


def fingerprint_of(trades, breakouts, settings):
    out = {"trades": len(trades), "total_r": _r(sum(t.get("result_r") or 0 for t in trades)), "strategies": {}}
    for st in STRATEGIES:
        xs = [t.get("result_r") or 0 for t in trades if t.get("strategy") == st]
        out["strategies"][st] = {"n": len(xs), "total_r": _r(sum(xs))}
    closed = [e for e in breakouts if (e.get("trade") or {}).get("status") in ("tp", "sl", "timeout", "rule_exit")]
    out["breakouts"] = {"events": len(breakouts), "closed": len(closed), "total_r": _r(sum(e["trade"].get("result_r") or 0 for e in closed))}
    out["settings_hash"] = hashlib.sha1(json.dumps({k: settings.get(k) for k in SETTINGS_KEYS}, sort_keys=True, default=str).encode()).hexdigest()[:10]
    return out


def _closed_trades(ts):
    return [t for t in ts if t.get("status") == "closed" and t.get("result_r") is not None]


async def _collect():
    s = await get_settings()
    trades = await db.trades.find(TRADES_Q).to_list(None)
    bos = await db.breakouts.find(BO_Q).to_list(None)
    cols = {c: await db[c].find({}).to_list(None) for c in COLLECTIONS}
    return {"version": VERSION, "at": now_iso(), "settings": {k: s.get(k) for k in SETTINGS_KEYS if k in s},
            "trades": trades, "breakouts": bos, "collections": cols}


def _fp(bundle):
    return fingerprint_of(_closed_trades(bundle["trades"]), bundle["breakouts"], bundle["settings"])


async def fingerprint():
    return _fp(await _collect())


async def export_bundle():
    b = await _collect()
    b["fingerprint"] = _fp(b)
    return gzip.compress(json_util.dumps(b).encode()), b["fingerprint"]


def parse(raw):
    try:
        data = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
        b = json_util.loads(data.decode())
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"файл не похож на пакет FVG Trader: {e}") from e
    if not isinstance(b, dict) or b.get("version") != VERSION or not {"settings", "trades", "breakouts", "collections"} <= b.keys():
        raise ValueError("неверный формат пакета")
    return b


async def _store(kind, raw):
    await db.sync_blobs.delete_many({"kind": kind})
    bid = new_id()
    for i in range(0, len(raw), CHUNK):
        await db.sync_blobs.insert_one({"kind": kind, "bid": bid, "i": i // CHUNK, "data": raw[i:i + CHUNK], "at": now_iso()})
    return bid


async def _load(kind):
    parts = await db.sync_blobs.find({"kind": kind}).sort("i", 1).to_list(None)
    return b"".join(p["data"] for p in parts) if parts else None


def _settings_diff(cur, new):
    out = []
    for k in SETTINGS_KEYS:
        a, b = cur.get(k), new.get(k)
        if json.dumps(a, sort_keys=True, default=str) != json.dumps(b, sort_keys=True, default=str):
            out.append(k)
    return out


async def preview(raw):
    b = parse(raw)
    await _store("pending", raw)
    cur = await _collect()
    return {"bundle_at": b["at"], "now": _fp(cur), "after": _fp(b), "settings_changed": _settings_diff(cur["settings"], b["settings"]),
            "collections": {c: {"now": len(cur["collections"][c]), "after": len(b["collections"].get(c, []))} for c in COLLECTIONS}}


async def _replace(b):
    await db.trades.delete_many(TRADES_Q)
    if b["trades"]:
        await db.trades.insert_many(b["trades"])
    await db.breakouts.delete_many(BO_Q)
    if b["breakouts"]:
        await db.breakouts.insert_many(b["breakouts"])
    for c in COLLECTIONS:
        await db[c].delete_many({})
        if b["collections"].get(c):
            await db[c].insert_many(b["collections"][c])
    await db.settings.update_one({"_id": "main"}, {"$set": b["settings"]}, upsert=True)


async def apply():
    raw = await _load("pending")
    if not raw:
        return None
    b = parse(raw)
    backup = await _collect()
    await _store("backup", gzip.compress(json_util.dumps(backup).encode()))
    await _replace(b)
    await db.sync_blobs.delete_many({"kind": "pending"})
    await db.sync_log.insert_one({"at": now_iso(), "action": "import", "bundle_at": b["at"], "fingerprint": _fp(b)})
    return await status()


async def restore():
    raw = await _load("backup")
    if not raw:
        return None
    b = parse(raw)
    await _replace(b)
    await db.sync_blobs.delete_many({"kind": "backup"})
    await db.sync_log.insert_one({"at": now_iso(), "action": "restore", "bundle_at": b["at"], "fingerprint": _fp(b)})
    return await status()


async def status():
    bk = await db.sync_blobs.find_one({"kind": "backup"}, {"at": 1})
    pend = await db.sync_blobs.find_one({"kind": "pending"}, {"at": 1})
    return {"fingerprint": await fingerprint(), "backup_at": bk and bk["at"], "pending": bool(pend),
            "log": await db.sync_log.find({}, {"_id": 0}).sort("at", -1).to_list(20)}
