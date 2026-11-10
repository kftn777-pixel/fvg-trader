"""«Наборы»: preview ↔ site in one click, in the chosen direction. Compare first; on copy the receiving side saves its current settings as the set
«До синхронизации …», takes all settings of the other side (+ optionally backtest trades, breakout history and rule packages — replaced, not
merged) and saves the result as a set. Keys, tokens, autotrade on/off and the executor never travel. Pull = read the other install by its
transfer key; push = ask the other install (by its key) to pull from here (by this install's key)."""
import asyncio
from datetime import datetime

import httpx

import datasync as ds
import presets
import sitecompare as sc
from core import db, now_iso
from tenant import PerUser

EXTRA = ("trades", "breakouts", "rules")
BASE = ["settings", "vision", "autotrade"]
_job = PerUser({"task": None, "stage": "", "error": None, "result": None, "at": None})


def _stamp():
    return datetime.now(presets.at.MSK).strftime("%d.%m.%Y %H:%M")


async def _backup(extra):
    """One restorable copy (Настройки → Перенос данных → «Вернуть как было») of everything the copy replaces."""
    parts = {c: [await ds._pseudo(c, local=True)] for c in sc.COLS}
    for s in EXTRA if extra else ():
        for col, q in ds.SECTIONS[s][1]:
            parts[col] = await db[col].find(q).to_list(None)
    secs = BASE + (list(EXTRA) if extra else [])
    await ds._store("backup", ds._pack({"version": ds.VERSION, "at": now_iso(), "sections": secs, "parts": parts}), sections=secs)


async def _replace(url, key, col, q, stage):
    """All pages of one collection from the other side; local docs the other side does not have are removed."""
    ids, keys, page, tot = [], [], 0, {}
    while True:
        docs = ds._unpack((await ds._remote(url, key, "data", {"col": col, "page": page})).content)
        if docs:
            ds._add(tot, await ds.merge(col, docs))
            ids += [d["_id"] for d in docs]
            keys += [d["key"] for d in docs if d.get("key")]
            _job["stage"] = f"{stage}: {len(ids)}"
        if len(docs) < ds.PAGE.get(col, 1000):
            break
        page += 1
    gone = {"key": {"$nin": keys}} if col == "trades" else {}
    tot["removed"] = (await db[col].delete_many({**q, "_id": {"$nin": ids}, **gone})).deleted_count
    return tot


async def receive(url, key, extra, label):
    import twin
    _job["stage"] = "проверка другой стороны"
    await ds.remote_manifest(url, key)
    _job["stage"] = "набор «До синхронизации»"
    before = await presets.create(f"До синхронизации · {_stamp()}", busy_ok=True)
    _job["stage"] = "резервная копия"
    await _backup(extra)
    _job["stage"] = "настройки"
    totals = {"settings": await sc.copy_settings(url, key)}
    if extra:
        for s in EXTRA:
            acc = {}
            for col, q in ds.SECTIONS[s][1]:
                ds._add(acc, await _replace(url, key, col, q, ds.SECTIONS[s][0]))
            totals[s] = acc
    await ds._log("pull", BASE + (list(EXTRA) if extra else []), totals, now_iso(), url)
    twin.reset_caches()
    _job["stage"] = "сохранение набора"
    after = await presets.create(f"{(label or 'Синхронизация').strip()[:30]} · {_stamp()}", busy_ok=True)
    return {"before": before["name"], "after": after["name"], "totals": totals, "extra": bool(extra)}


def start(url, key, extra, label):
    if _job["task"] and not _job["task"].done():
        raise ValueError("синхронизация уже идёт — дождитесь окончания")
    _job.update(stage="подключение", error=None, result=None, at=now_iso())

    async def run():
        try:
            _job["result"] = await receive(url, key, extra, label)
        except Exception as e:  # noqa: BLE001
            _job["error"] = str(e)[:300]
        finally:
            _job["stage"] = ""
    _job["task"] = asyncio.create_task(run())
    return status()


def status():
    busy = bool(_job["task"] and not _job["task"].done())
    return {"running": busy, "stage": _job["stage"] if busy else "", "error": _job["error"], "result": None if busy else _job["result"], "at": _job["at"]}


async def _call(method, url, key, path, body=None):
    try:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as cl:
            r = await cl.request(method, f"{url}/api/sync/remote/{path}", json=body, headers={"X-Sync-Key": key})
    except httpx.HTTPError as e:
        raise ValueError(f"не удалось подключиться к {url}: {e.__class__.__name__}") from e
    if r.status_code == 403:
        raise ValueError("ключ другой стороны не подходит или доступ по ключу там выключен")
    if r.status_code in (404, 405):
        raise ValueError("на другой стороне старая версия — опубликуйте приложение, чтобы копировать туда")
    if r.status_code >= 400:
        raise ValueError((r.json() if "json" in r.headers.get("content-type", "") else {}).get("detail") or f"другая сторона ответила кодом {r.status_code}")
    return r.json()


async def push(url, key, extra, label, self_url):
    """Ask the other install to pull everything from this one."""
    s = await ds._raw_settings()
    own = s.get("sync_key") or (await ds.set_key(True))["key"]
    self_url = (self_url or "").strip().rstrip("/")
    if not self_url.startswith("https://"):
        raise ValueError("не удалось определить адрес этой копии")
    return await _call("POST", url, key, "receive", {"url": self_url, "key": own, "extra": extra, "label": label})


async def push_status(url, key):
    return await _call("GET", url, key, "receive-status")
