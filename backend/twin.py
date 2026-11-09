"""Twins: the preview and the site become one-to-one at every publication, then each lives on its own.
Tuning (settings, rules, backtests, presets, models, price store) goes preview -> site; life (users, payments, live trades, orders,
events, logs, market data) goes site -> preview. Cabinets that exist only on the site are taken whole from the site; cabinets that
exist only in the preview are dropped. The preview drives it as soon as the site runs the preview's build (build_id.txt) and has not
been twinned for that build yet. Each side backs up everything before it receives data (twinbak_*) and can roll it back."""
import asyncio
import gzip
import hashlib
import hmac
import logging
import os
import re
import time
import uuid
from pathlib import Path

import httpx
from bson import json_util
from pymongo.errors import BulkWriteError

import tenant
from core import db, now_iso

log = logging.getLogger("twin")
HERE = Path(__file__).resolve().parent
BUILD_FILE = HERE / "build_id.txt"
TENANT_RE = re.compile(r"^(t[0-9a-f]{12})_(.+)$")
TUNE = {"trades": {"source": {"$nin": ["live", "demo", "manual"]}}, "breakouts": {"backfill": True},
        **{c: {} for c in ("backtest_runs", "bo_config_history", "bo_entry_runs", "bo_packages", "bo_rollbacks", "bo_rules_runs", "bo_thresholds",
                           "improvements", "presets", "prune_log", "self_analysis", "settings_days", "stop_packages", "stop_runs", "tpcap_runs",
                           "tuner", "vstrat", "vision_models", "cgrid", "grid_auto", "etf_compare", "bt_prices")}}
LOCAL = ("twin_", "sync_blobs", "sync_log", "system.")
SET_LIFE = {"paused", "telegram_chat_id", "telegram_enabled", "ip_allowlist", "oanda_account", "oanda_env", "bybit"}
SET_LOCAL = {"_id", "sync_key", "install_id", "sync_remote"}
AT_LIFE = {"token", "enabled", "full_auto", "halted", "demo_ok", "executor"}
PAGE_BYTES = 1_500_000
ROLE = {"preview": None}
_state = {"running": False, "stage": "", "site": None, "checked": None, "error": None}
_fail = {}


def raw():
    return db.raw


def build():
    """Build id of this code. The preview hashes its sources and writes build_id.txt, so the published copy carries the same id."""
    fe = HERE.parent / "frontend" / "src"
    saved = BUILD_FILE.read_text().strip() if BUILD_FILE.exists() else None
    if not fe.is_dir():
        return saved
    h = hashlib.sha1()
    for p in sorted(HERE.glob("*.py")) + sorted(p for p in fe.rglob("*") if p.suffix in (".js", ".jsx", ".ts", ".tsx", ".css")):
        h.update(p.name.encode())
        h.update(p.read_bytes())
    cur = h.hexdigest()[:12]
    if cur != saved:
        try:
            BUILD_FILE.write_text(cur)
        except OSError:
            pass
    return cur


# ---------- what goes where ----------
def split(name):
    m = TENANT_RE.match(name)
    return (m.group(1), m.group(2)) if m else ("", name)


def local(name):
    return split(name)[1].startswith(LOCAL)


def tune_q(name):
    """Filter of the tuning docs of a collection; None when it holds only life (settings are merged key by key)."""
    return TUNE.get(split(name)[1])


def life_q(name):
    base = split(name)[1]
    if base == "settings":
        return None
    q = TUNE.get(base)
    return {} if q is None else (None if q == {} else {"$nor": [q]})


def prefix_of(slug):
    return f"t{slug}" if slug else ""


async def _names():
    return [n for n in await raw().list_collection_names() if not local(n)]


async def _slugs():
    return {u.get("slug") or "" async for u in raw().users.find({}, {"slug": 1})}


def _settings_part(doc, life):
    doc = doc or {}
    out = {k: v for k, v in doc.items() if k not in SET_LOCAL and k != "autotrade" and (k in SET_LIFE) == life}
    out["autotrade"] = {k: v for k, v in (doc.get("autotrade") or {}).items() if (k in AT_LIFE) == life}
    return out


async def _merge_settings(col, part, life):
    """Writes one half (life or tuning) of a settings doc, keeping the other half and this install's own keys."""
    cur = await raw()[col].find_one({"_id": "main"}) or {"_id": "main"}
    other = _settings_part(cur, not life)
    doc = {**{k: cur[k] for k in SET_LOCAL if k in cur}, **other, **{k: v for k, v in part.items() if k != "autotrade"}}
    doc["autotrade"] = {**other["autotrade"], **(part.get("autotrade") or {})}
    if not doc["autotrade"]:
        doc.pop("autotrade")
    await raw()[col].replace_one({"_id": "main"}, doc, upsert=True)


# ---------- transport ----------
def pack(obj):
    return gzip.compress(json_util.dumps(obj).encode())


def unpack(b):
    return json_util.loads(gzip.decompress(b).decode())


def key_ok(k):
    want = os.environ.get("TWIN_KEY", "")
    return bool(want) and hmac.compare_digest(want, k or "")


async def _page_size(col):
    try:
        avg = (await raw().command("collStats", col)).get("avgObjSize") or 1000
    except Exception:  # noqa: BLE001
        avg = 1000
    return max(1, int(PAGE_BYTES // max(avg, 1)))


async def read_page(col, q, page, ps):
    return await raw()[col].find(q).sort("_id", 1).skip(page * ps).limit(ps).to_list(None)


async def _insert(col, docs):
    if not docs:
        return 0
    try:
        await raw()[col].insert_many(docs, ordered=False)
        return len(docs)
    except BulkWriteError as e:
        return e.details.get("nInserted", 0)


async def _chunks(cur, n=500):
    buf = []
    async for d in cur:
        buf.append(d)
        if len(buf) >= n:
            yield buf
            buf = []
    if buf:
        yield buf


# ---------- backup / restore (server-side copies into ONE collection, so the file count of the database does not double) ----------
async def backup():
    await raw().twin_backup.drop()
    await raw().twin_backup.create_index("c")
    names = await _names()
    for n in names:
        await raw()[n].aggregate([{"$project": {"_id": 0, "c": {"$literal": n}, "d": "$$ROOT"}}, {"$merge": {"into": "twin_backup"}}]).to_list(None)
    await raw().twin_local.update_one({"_id": "backup"}, {"$set": {"cols": names, "at": now_iso()}}, upsert=True)


async def restore():
    b = await raw().twin_local.find_one({"_id": "backup"})
    if not b:
        raise LookupError("резервной копии нет")
    for n in await _names():
        await raw()[n].delete_many({})
    for n in b["cols"]:
        await raw().twin_backup.aggregate([{"$match": {"c": n}}, {"$replaceRoot": {"newRoot": "$d"}},
                                           {"$merge": {"into": n, "on": "_id", "whenMatched": "replace", "whenNotMatched": "insert"}}]).to_list(None)
    await after_change()
    return {"at": b["at"], "cols": len(b["cols"])}


def reset_caches():
    """In-memory caches built from the data that has just been replaced."""
    import advisor_news
    import atsim
    import auth
    import bybit_exec
    import candles
    import mt5map
    import showcase
    import sysstats
    import vision
    for v in (atsim._cache, vision._models, bybit_exec._lev):
        v._by.clear()
    for v in (showcase._cache, auth._cache, mt5map._cache, advisor_news._cache, candles._demo_cache):
        v.clear()
    atsim._px.update(at=0.0, key=None, fn=None)
    auth._admin.update(u=None, at=0)
    sysstats._cache.update(at=0.0, res=None)


async def after_change():
    import auth
    import mt5feed
    reset_caches()
    await auth.seed_admin()
    for u in await tenant.users(active_only=False):
        with tenant.as_user(u):
            await auth.init_user(u)
            await mt5feed.refresh_extras()


# ---------- identity ----------
async def me():
    d = await raw().twin_local.find_one({"_id": "me"})
    if not d:
        d = {"_id": "me", "install": str(uuid.uuid4())}
        await raw().twin_local.insert_one(d)
    if ROLE["preview"] is None:
        ROLE["preview"] = d.get("role") == "preview"
    return d


async def hello():
    d = await me()
    return {"install": d["install"], "build": build(), "synced": d.get("synced"), "synced_at": d.get("synced_at")}


def is_preview():
    return bool(ROLE["preview"])


# ---------- site side ----------
async def manifest():
    cols = []
    for n in await _names():
        cnt = await raw()[n].estimated_document_count()
        if cnt:
            cols.append({"col": n, "ps": await _page_size(n), "n": cnt})
    sets = {n: _settings_part(await raw()[n].find_one({"_id": "main"}), True) for n in await _names() if split(n)[1] == "settings"}
    return {"cols": cols, "settings_life": sets, "slugs": sorted(await _slugs())}


async def life_page(col, page, ps, whole):
    q = {} if whole else life_q(col)
    return [] if q is None or local(col) else await read_page(col, q, page, ps)


async def begin():
    await raw().twin_in.drop()
    await raw().twin_in.create_index("c")
    sid = uuid.uuid4().hex
    await raw().twin_local.update_one({"_id": "session"}, {"$set": {"sid": sid, "at": now_iso()}}, upsert=True)
    return sid


async def _sid_ok(sid):
    s = await raw().twin_local.find_one({"_id": "session"})
    return bool(s) and hmac.compare_digest(s["sid"], sid or "")


async def put(sid, col, docs):
    if not await _sid_ok(sid) or local(col) or tune_q(col) is None:
        raise PermissionError("сессия или коллекция не подходят")
    return await _insert("twin_in", [{"c": col, "d": d} for d in docs])


async def finish(sid, slugs, settings, bld):
    """Tuning of the common cabinets from the preview: backup, replace the tuning part of every tuning collection, merge settings."""
    if not await _sid_ok(sid):
        raise PermissionError("сессия устарела")
    t0 = time.time()
    await backup()
    pre = {prefix_of(s) for s in slugs}
    n_in = 0
    for base, q in TUNE.items():
        for p in pre:
            col = f"{p}_{base}" if p else base
            await raw()[col].delete_many(q)
            async for chunk in _chunks(raw().twin_in.find({"c": col})):
                n_in += await _insert(col, [x["d"] for x in chunk])
    await raw().twin_in.drop()
    for col, part in settings.items():
        if split(col)[0] in pre and split(col)[1] == "settings":
            await _merge_settings(col, part, life=False)
    await raw().twin_local.update_one({"_id": "me"}, {"$set": {"synced": bld, "synced_at": now_iso(), "last_in": {"docs": n_in, "secs": round(time.time() - t0, 1)}}})
    await raw().twin_local.delete_one({"_id": "session"})
    await after_change()
    return {"docs": n_in}


# ---------- preview side ----------
def _site():
    return (os.environ.get("TWIN_SITE_URL") or "").rstrip("/"), os.environ.get("TWIN_KEY") or ""


async def _call(method, path, **kw):
    url, key = _site()
    async with httpx.AsyncClient(timeout=180) as c:
        r = await c.request(method, f"{url}/api/twin/remote/{path}", headers={"X-Twin-Key": key}, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"сайт ответил {r.status_code}: {r.text[:200]}")
    return r


async def _pull(man, common, whole, rep):
    """Life of the common cabinets and whole site-only cabinets into the preview; preview-only cabinets are dropped."""
    site_cols = {c["col"]: c for c in man["cols"]}
    for n in await _names():
        p = split(n)[0]
        if p and p not in whole and p not in {prefix_of(s) for s in common}:
            await raw().drop_collection(n)
            continue
        q = {} if p in whole else life_q(n)
        if q is not None and n not in site_cols:
            await raw()[n].delete_many(q)
    for n, c in site_cols.items():
        full = split(n)[0] in whole
        q = {} if full else life_q(n)
        if q is None:
            continue
        docs = []
        for page in range(-(-c["n"] // c["ps"]) + 1):
            part = unpack((await _call("GET", "life", params={"col": n, "page": page, "ps": c["ps"], "whole": int(full)})).content)
            if not part:
                break
            docs += part
        await raw()[n].delete_many(q)
        for i in range(0, len(docs), 500):
            rep["pulled"] += await _insert(n, docs[i:i + 500])
    for col, part in man["settings_life"].items():
        if split(col)[0] not in whole:
            await _merge_settings(col, part, life=True)


async def _push(common, bld, rep):
    sid = (await _call("POST", "begin")).json()["sid"]
    pre = {prefix_of(s) for s in common}
    settings = {}
    for n in await _names():
        p, base = split(n)
        if p not in pre:
            continue
        if base == "settings":
            settings[n] = _settings_part(await raw()[n].find_one({"_id": "main"}), False)
        q = tune_q(n)
        if q is None:
            continue
        ps, page = await _page_size(n), 0
        while docs := await read_page(n, q, page, ps):
            rep["pushed"] += (await _call("POST", "put", params={"sid": sid, "col": n}, content=pack(docs))).json()["n"]
            page += 1
    _state["stage"] = "сайт применяет"
    await _call("POST", "finish", content=pack({"sid": sid, "slugs": sorted(common), "settings": settings, "build": bld}))


async def sync(bld=None):
    """Preview: life from the site, tuning to the site."""
    if _state["running"]:
        raise RuntimeError("копирование уже идёт")
    _state.update(running=True, stage="проверка сайта", error=None)
    bld = bld or build()
    t0, rep = time.time(), {"pulled": 0, "pushed": 0, "build": bld}
    try:
        site = (await _call("GET", "hello")).json()
        if site["install"] == (await me())["install"]:
            raise RuntimeError("адрес сайта указывает на это же превью")
        _state["stage"] = "резервная копия превью"
        await backup()
        mine = await _slugs()
        _state["stage"] = "данные с сайта"
        man = (await _call("GET", "manifest")).json()
        common = set(man["slugs"]) & mine
        pre = {prefix_of(s) for s in common}
        whole = {split(c["col"])[0] for c in man["cols"]} - pre - {""}
        await _pull(man, common, whole, rep)
        _state["stage"] = "настройки на сайт"
        await _push(common, bld, rep)
        rep.update(ok=True, common=len(common), from_site=len(whole))
    except Exception as e:  # noqa: BLE001
        log.exception("twin sync failed")
        rep.update(ok=False, error=str(e)[:300])
        _state["error"] = rep["error"]
    finally:
        _state.update(running=False, stage="")
        await after_change()
    rep.update(at=now_iso(), secs=round(time.time() - t0, 1))
    await raw().twin_local.update_one({"_id": "me"}, {"$set": {"last": rep, **({"synced": bld, "synced_at": rep["at"]} if rep["ok"] else {})}})
    return rep


async def tick():
    url, key = _site()
    if not url or not key:
        return
    try:
        site = (await _call("GET", "hello")).json()
    except Exception as e:  # noqa: BLE001
        _state.update(site=None, checked=now_iso(), error=f"сайт недоступен: {str(e)[:150]}")
        return
    mine = await me()
    _state.update(site=site, checked=now_iso())
    ROLE["preview"] = site["install"] != mine["install"]
    await raw().twin_local.update_one({"_id": "me"}, {"$set": {"role": "preview" if ROLE["preview"] else "site"}})
    bld = build()
    if ROLE["preview"] and site["build"] == bld and site.get("synced") != bld and time.time() - _fail.get(bld, 0) > 600 and not _state["running"]:
        if not (await sync(bld)).get("ok"):
            _fail[bld] = time.time()


async def loop():
    build()
    await me()
    await asyncio.sleep(15)
    while True:
        try:
            await tick()
        except Exception:  # noqa: BLE001
            log.exception("twin tick")
        await asyncio.sleep(30)


async def status():
    d = await me()
    url, key = _site()
    return {"configured": bool(url and key), "site_url": url or None, "preview": is_preview(), "build": build(),
            "site": _state["site"], "checked": _state["checked"], "running": _state["running"], "stage": _state["stage"], "error": _state["error"],
            "last": d.get("last"), "synced": d.get("synced"), "synced_at": d.get("synced_at"), "last_in": d.get("last_in"),
            "backup_at": ((await raw().twin_local.find_one({"_id": "backup"})) or {}).get("at")}
