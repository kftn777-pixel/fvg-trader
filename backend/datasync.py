"""Data transfer between installs, by sections. File bundle (gzip json) or one-click pull by address + key.
Merge: new records are added, matching ones updated, nothing deleted. Before each import a backup of the touched sections is kept."""
import gzip
import hashlib
import hmac
import json
import math
import secrets
import httpx
from bson import json_util
from pymongo import ReplaceOne
from pymongo.errors import BulkWriteError
from core import db, get_settings, save_settings, now_iso, new_id, STRATEGIES

SETTINGS_KEYS = ["risk_limit_pct", "default_risk_pct", "limit_cancel_bars", "candle_source", "tv_exchange", "signal_source", "engine",
                 "pairs", "breakout", "disabled_pairs", "pruned_blocked", "groups", "bt_deposit", "bt_vision", "bt_margin", "exec_costs", "usd_compound"]
VISION_KEYS = ["vision_main", "vision_arch", "vision_thr"]
RULE_COLS = ["improvements", "bo_packages", "stop_packages", "bo_config_history", "bo_rollbacks", "prune_log", "bo_rules_runs",
             "stop_runs", "bo_entry_runs", "bo_thresholds", "backtest_runs", "self_analysis"]
AT_SKIP = {"token", "enabled", "full_auto", "halted", "demo_ok", "executor"}
ACTIVE = {"queued", "sent", "placed", "filled"}
TRADES_Q = {"source": {"$nin": ["live", "demo"]}}
BO_Q = {"backfill": True}
SECTIONS = {
    "settings": ("Настройки", [("@settings", None)]),
    "trades": ("Сделки бэктеста и CSV", [("trades", TRADES_Q)]),
    "breakouts": ("История пробоев", [("breakouts", BO_Q)]),
    "rules": ("Правила, фильтры и пакеты", [(c, {}) for c in RULE_COLS]),
    "vision": ("Vision-модели", [("@vision", None), ("vision_models", {})]),
    "autotrade": ("Автоторговля: настройки и журнал ордеров", [("@autotrade", None), ("ea_orders", {"foreign": {"$ne": True}})]),
    "prices": ("Цены H4 для бэктеста маржи", [("bt_prices", {})]),
}
LOCAL_Q = {"ea_orders": {"foreign": True}}
PAGE = {"vision_models": 4, "bt_prices": 20}
CHUNK = 12 * 1024 * 1024
VERSION = 2


def _r(x):
    return round(x, 2)


def fingerprint_of(trades, breakouts, settings):
    out = {"trades": len(trades), "total_r": _r(sum(t.get("result_r") or 0 for t in trades)), "strategies": {}}
    for st in STRATEGIES:
        xs = [t.get("result_r") or 0 for t in trades if t.get("strategy") == st]
        out["strategies"][st] = {"n": len(xs), "total_r": _r(sum(xs))}
    closed = [e for e in breakouts if (e.get("trade") or {}).get("status") in ("tp", "sl", "timeout", "rule_exit")]
    out["breakouts"] = {"events": len(breakouts), "closed": len(closed), "total_r": _r(sum(e["trade"].get("result_r") or 0 for e in closed))}
    keys = SETTINGS_KEYS + VISION_KEYS
    out["settings_hash"] = hashlib.sha1(json.dumps({k: settings.get(k) for k in keys}, sort_keys=True, default=str).encode()).hexdigest()[:10]
    return out


async def fingerprint():
    s = await get_settings()
    trades = await db.trades.find({**TRADES_Q, "status": "closed", "result_r": {"$ne": None}}, {"_id": 0, "result_r": 1, "strategy": 1}).to_list(None)
    bos = await db.breakouts.find(BO_Q, {"_id": 0, "trade.status": 1, "trade.result_r": 1}).to_list(None)
    out = fingerprint_of(trades, bos, s)
    try:
        import atsim
        out["bt"] = await atsim.summary()
    except Exception:  # noqa: BLE001
        out["bt"] = None
    return out


def _sel(sections):
    sel = [s for s in (sections or SECTIONS) if s in SECTIONS]
    if not sel:
        raise ValueError("не выбран ни один раздел")
    return sel


def _parts(sections):
    return [p for s in sections for p in SECTIONS[s][1]]


async def _raw_settings():
    return await db.settings.find_one({"_id": "main"}, {"_id": 0}) or {}


async def _pseudo(col, local=False):
    s = await _raw_settings()
    if col == "@settings":
        return {k: s[k] for k in SETTINGS_KEYS if k in s}
    if col == "@vision":
        return {k: s[k] for k in VISION_KEYS if k in s}
    at = s.get("autotrade") or {}
    return dict(at) if local else {k: v for k, v in at.items() if k not in AT_SKIP}


async def _docs(col, q, page=None):
    if col.startswith("@"):
        return [await _pseudo(col)]
    cur = db[col].find(q).sort("_id", 1)
    if page is not None:
        size = PAGE.get(col, 1000)
        cur = cur.skip(page * size).limit(size)
    return await cur.to_list(None)


def _pack(obj):
    return gzip.compress(json_util.dumps(obj).encode())


def _unpack(raw):
    data = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
    return json_util.loads(data.decode())


async def _size(col, n):
    if not n:
        return 0
    try:
        return int(n * ((await db.command("collStats", col)).get("avgObjSize") or 0))
    except Exception:  # noqa: BLE001
        return 0


async def manifest():
    out = []
    for key, (name, parts) in SECTIONS.items():
        ps, size = [], 0
        for col, q in parts:
            if col.startswith("@"):
                d = await _pseudo(col)
                n, b = len(d), len(json_util.dumps(d))
            else:
                n = await db[col].count_documents(q)
                b = await _size(col, n)
            size += b
            ps.append({"col": col, "n": n, "pages": (1 if col.startswith("@") else math.ceil(n / PAGE.get(col, 1000)))})
        real = [p for p in ps if not p["col"].startswith("@")]
        out.append({"key": key, "name": name, "n": sum(p["n"] for p in (real or ps)), "unit": "записей" if real else "параметров", "size": size, "parts": ps})
    return {"version": VERSION, "at": now_iso(), "install_id": await install_id(), "fingerprint": await fingerprint(), "sections": out}


def _foreign(d):
    d = {**d, "foreign": True}
    if d.get("status") in ACTIVE:
        d["synced_status"], d["status"] = d["status"], "synced"
    return d


async def install_id():
    s = await _raw_settings()
    if not s.get("install_id"):
        s["install_id"] = new_id()
        await save_settings({"install_id": s["install_id"]})
    return s["install_id"]


async def _put_pseudo(col, d):
    cur = await _pseudo(col)
    if all(cur.get(k) == v for k, v in d.items()):
        return {"added": 0, "updated": 0, "same": 1, "skipped": 0}
    if col == "@autotrade":
        import autotrade
        cur = await autotrade.config()
        await save_settings({"autotrade": {**cur, **{k: v for k, v in d.items() if k not in AT_SKIP}}})
    elif d:
        keys = SETTINGS_KEYS if col == "@settings" else VISION_KEYS
        await save_settings({k: v for k, v in d.items() if k in keys})
    return {"added": 0, "updated": 1 if d else 0, "same": 0, "skipped": 0}


async def _restore_pseudo(col, d):
    if col != "@autotrade":
        keys = SETTINGS_KEYS if col == "@settings" else VISION_KEYS
        gone = [k for k in keys if k not in d]
        if gone:
            await db.settings.update_one({"_id": "main"}, {"$unset": {k: "" for k in gone}})
    if d:
        await _put_pseudo(col, d)


async def merge(col, docs):
    if col.startswith("@"):
        return await _put_pseudo(col, docs[0] if docs else {})
    res = {"added": 0, "updated": 0, "same": 0, "skipped": 0}
    if col == "ea_orders":  # never overwrite this install's own orders
        own = {d["_id"] for d in await db.ea_orders.find({"_id": {"$in": [d["_id"] for d in docs]}, "foreign": {"$ne": True}}, {"_id": 1}).to_list(None)}
        res["skipped"] = sum(1 for d in docs if d["_id"] in own)
        docs = [_foreign(d) for d in docs if d["_id"] not in own]
    if not docs:
        return res
    dup = []
    try:
        r = await db[col].bulk_write([ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in docs], ordered=False)
        n_up, n_mod, n_match = r.upserted_count, r.modified_count, r.matched_count
    except BulkWriteError as e:
        det = e.details
        n_up, n_mod, n_match = det["nUpserted"], det["nModified"], det["nMatched"]
        dup = [docs[x["index"]] for x in det["writeErrors"] if x["code"] == 11000]
        res["skipped"] += len(det["writeErrors"]) - len(dup)
    res["added"] += n_up
    res["updated"] += n_mod
    res["same"] += n_match - n_mod
    for d in dup:  # same trade (unique key / id) created separately on both installs -> update the local one
        body = {k: v for k, v in d.items() if k not in ("_id", "id")}
        rr = None
        for f in ("key", "id"):
            if f in d and not (rr and rr.matched_count):
                try:
                    rr = await db[col].update_one({f: d[f]}, {"$set": body})
                except Exception:  # noqa: BLE001  update would clash with another unique key
                    rr = None
        res["updated" if rr and rr.modified_count else "same" if rr and rr.matched_count else "skipped"] += 1
    return res


def _add(acc, r):
    for k, v in r.items():
        acc[k] = acc.get(k, 0) + v
    return acc


async def _store(kind, raw, **meta):
    await db.sync_blobs.delete_many({"kind": kind})
    bid = new_id()
    for i in range(0, len(raw), CHUNK):
        await db.sync_blobs.insert_one({"kind": kind, "bid": bid, "i": i // CHUNK, "data": raw[i:i + CHUNK], "at": now_iso(), **meta})
    return bid


async def _load(kind):
    parts = await db.sync_blobs.find({"kind": kind}).sort("i", 1).to_list(None)
    return b"".join(p["data"] for p in parts) if parts else None


async def backup(sections):
    parts = {}
    for col, q in _parts(sections):
        parts[col] = [await _pseudo(col, local=True)] if col.startswith("@") else await db[col].find(LOCAL_Q.get(col, q)).to_list(None)
    await _store("backup", _pack({"version": VERSION, "at": now_iso(), "sections": sections, "parts": parts}), sections=sections)


async def export_bundle(sections=None):
    sel = _sel(sections)
    b = {"version": VERSION, "at": now_iso(), "sections": sel, "parts": {col: await _docs(col, q) for col, q in _parts(sel)},
         "fingerprint": await fingerprint()}
    return _pack(b), b["fingerprint"]


def _legacy(b):
    st = b.get("settings") or {}
    parts = {"@settings": [{k: v for k, v in st.items() if k in SETTINGS_KEYS}], "@vision": [{k: v for k, v in st.items() if k in VISION_KEYS}],
             "trades": b["trades"], "breakouts": b["breakouts"], **{c: v for c, v in b["collections"].items() if c in RULE_COLS + ["vision_models"]}}
    return {"version": VERSION, "at": b.get("at"), "sections": ["settings", "trades", "breakouts", "rules", "vision"], "parts": parts}


def parse(raw):
    try:
        b = _unpack(raw)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"файл не похож на пакет FVG Trader: {e}") from e
    if isinstance(b, dict) and b.get("version") == 1 and {"settings", "trades", "breakouts", "collections"} <= b.keys():
        return _legacy(b)
    if not isinstance(b, dict) or b.get("version") != VERSION or not isinstance(b.get("parts"), dict):
        raise ValueError("неверный формат пакета")
    b["sections"] = [s for s in b.get("sections") or [] if s in SECTIONS]
    return b


async def _existing(col, docs):
    """How many bundle docs already exist locally (by _id; trades also by unique key)."""
    if col.startswith("@") or not docs:
        return 0
    ids = {d["_id"] for d in await db[col].find({"_id": {"$in": [d["_id"] for d in docs]}}, {"_id": 1}).to_list(None)}
    keys = set()
    if col == "trades":
        keys = {d["key"] for d in await db.trades.find({"key": {"$in": [d["key"] for d in docs if "key" in d]}}, {"_id": 0, "key": 1}).to_list(None)}
    return sum(1 for d in docs if d["_id"] in ids or d.get("key") in keys)


async def preview(raw):
    b = parse(raw)
    await _store("pending", raw)
    out = []
    for s in b["sections"]:
        n = ex = keys = 0
        for col, _ in SECTIONS[s][1]:
            docs = b["parts"].get(col) or []
            if col.startswith("@"):
                keys += len(docs[0]) if docs else 0
                continue
            n += len(docs)
            ex += await _existing(col, docs)
        real = any(not c.startswith("@") for c, _ in SECTIONS[s][1])
        out.append({"key": s, "name": SECTIONS[s][0], "n": n if real else keys, "unit": "записей" if real else "параметров",
                    "existing": ex, "new": max(n - ex, 0)})
    return {"bundle_at": b["at"], "now": await fingerprint(), "after": b.get("fingerprint"), "sections": out}


async def _log(action, sections, totals, at, source=""):
    await db.sync_log.insert_one({"at": now_iso(), "action": action, "bundle_at": at, "sections": sections, "totals": totals,
                                  "source": source, "fingerprint": await fingerprint()})


async def apply(sections=None):
    raw = await _load("pending")
    if not raw:
        return None
    b = parse(raw)
    sel = [s for s in _sel(sections) if s in b["sections"]]
    if not sel:
        raise ValueError("в файле нет выбранных разделов")
    await backup(sel)
    totals = {}
    for s in sel:
        acc = {}
        for col, _ in SECTIONS[s][1]:
            if col in b["parts"]:
                _add(acc, await merge(col, b["parts"][col]))
        totals[s] = acc
    await db.sync_blobs.delete_many({"kind": "pending"})
    await _log("import", sel, totals, b["at"])
    return {**(await status()), "totals": totals}


async def restore():
    raw = await _load("backup")
    if not raw:
        return None
    b = _unpack(raw)
    for col, docs in b["parts"].items():
        if col.startswith("@"):
            await _restore_pseudo(col, docs[0] if docs else {})
            continue
        q = next(q for s in b["sections"] for c, q in SECTIONS[s][1] if c == col)
        await db[col].delete_many(LOCAL_Q.get(col, q))
        if docs:
            await db[col].insert_many(docs)
    await db.sync_blobs.delete_many({"kind": "backup"})
    await _log("restore", b["sections"], {}, b["at"])
    return await status()


async def status():
    import tenant
    s = await _raw_settings()
    bk = await db.sync_blobs.find_one({"kind": "backup"}, {"at": 1, "sections": 1})
    pend = await db.sync_blobs.find_one({"kind": "pending"}, {"at": 1})
    return {"fingerprint": await fingerprint(), "backup_at": bk and bk["at"], "backup_sections": (bk or {}).get("sections") or [],
            "pending": bool(pend), "key": "" if (tenant.me() or {}).get("guest") else s.get("sync_key") or "", "sections": [{"key": k, "name": v[0]} for k, v in SECTIONS.items()],
            "log": await db.sync_log.find({}, {"_id": 0}).sort("at", -1).to_list(20)}


async def set_key(on):
    import tenant
    key = secrets.token_urlsafe(24) if on else ""
    await save_settings({"sync_key": key})
    await tenant.register_token("sync", key)
    return await status()


async def key_ok(key):
    k = (await _raw_settings()).get("sync_key") or ""
    return bool(k) and hmac.compare_digest(k, key or "")


async def page(col, n):
    allowed = {c: q for c, q in _parts(list(SECTIONS))}
    if col not in allowed:
        raise ValueError("неизвестный раздел")
    return _pack(await _docs(col, allowed[col], n))


async def _remote(url, key, path, params=None):
    url = (url or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("адрес должен начинаться с https://")
    try:
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as cl:
            r = await cl.get(f"{url}/api/sync/remote/{path}", params=params, headers={"X-Sync-Key": key.strip()})
    except httpx.HTTPError as e:
        raise ValueError(f"не удалось подключиться к {url}: {e.__class__.__name__}") from e
    if r.status_code == 403:
        raise ValueError("ключ не подходит или доступ по ключу выключен на источнике")
    if r.status_code in (404, 405):
        raise ValueError("по этому адресу нет FVG Trader с синхронизацией по ключу (обновите источник)")
    if r.status_code != 200:
        raise ValueError(f"источник ответил кодом {r.status_code} — проверьте адрес (preview мог уснуть)")
    return r


async def remote_manifest(url, key):
    m = (await _remote(url, key, "manifest")).json()
    if m.get("install_id") == await install_id():
        raise ValueError("это адрес этой же установки — укажите адрес другой копии приложения")
    return {**m, "local": await fingerprint()}


async def pull(url, key, col, n):
    r = await _remote(url, key, "data", {"col": col, "page": n})
    if r.headers.get("x-install-id") == await install_id():
        raise ValueError("это адрес этой же установки")
    return await merge(col, _unpack(r.content))


async def pull_finish(url, sections, totals):
    await _log("pull", sections, totals, now_iso(), url)
    return await status()
