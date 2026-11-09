"""Manual end-to-end check of twin.py without HTTP: two copies of the DB play «preview» and «site»; _call is routed to the site functions.
Run: cd /app/backend && python tests/manual_twin_sim.py"""
import asyncio
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
from bson import json_util  # noqa: E402
import twin  # noqa: E402
from core import client  # noqa: E402

SRC = os.environ["DB_NAME"]
P, S = client["twin_sim_preview"], client["twin_sim_site"]
CUR = {"db": P}
twin.raw = lambda: CUR["db"]


async def _noop():
    twin.reset_caches()

twin.after_change = _noop


class R:
    def __init__(self, data=None, content=None):
        self._d, self.content, self.status_code = data, content, 200

    def json(self):
        return self._d


async def fake_call(method, path, **kw):
    CUR["db"] = S
    try:
        p = kw.get("params") or {}
        if path == "hello":
            return R(await twin.hello())
        if path == "manifest":
            return R(json_util.loads(json_util.dumps(await twin.manifest())))
        if path == "life":
            return R(content=twin.pack(await twin.life_page(p["col"], int(p["page"]), int(p["ps"]), bool(p["whole"]))))
        if path == "begin":
            return R({"sid": await twin.begin()})
        if path == "put":
            return R({"n": await twin.put(p["sid"], p["col"], twin.unpack(kw["content"]))})
        if path == "finish":
            b = twin.unpack(kw["content"])
            return R(await twin.finish(b["sid"], b["slugs"], b["settings"], b["build"]))
        if path == "restore":
            return R(await twin.restore())
    finally:
        CUR["db"] = P

twin._call = fake_call
twin._site = lambda: ("https://site.example", "k")


async def clone(dst):
    await client.drop_database(dst.name)
    src = client[SRC]
    keep = {twin.prefix_of(u.get("slug") or "") for u in await src.users.find({}, {"slug": 1}).to_list(None)}
    orphans = sorted({twin.split(n)[0] for n in await src.list_collection_names()} - keep)[:1]
    for n in await src.list_collection_names():
        if not twin.local(n) and not n.startswith("system.") and twin.split(n)[0] in keep | set(orphans):
            await src[n].aggregate([{"$match": {}}, {"$out": {"db": dst.name, "coll": n}}]).to_list(None)


async def digest(d):
    out = {}
    for n in sorted(await d.list_collection_names()):
        if twin.local(n):
            continue
        docs = await d[n].find({}).sort("_id", 1).to_list(None)
        if n.endswith("settings"):
            docs = [{k: v for k, v in x.items() if k not in twin.SET_LOCAL} for x in docs]
        if n == "users":
            docs = [{k: v for k, v in x.items() if k != "password_hash"} for x in docs]
        out[n] = hashlib.sha1(json_util.dumps(docs, sort_keys=True).encode()).hexdigest()[:10] if docs else None
    return {k: v for k, v in out.items() if v}


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    return ok


async def main():
    await clone(P)
    await clone(S)
    await P.twin_local.delete_many({})
    await S.twin_local.delete_many({})
    # site-only life + cabinet, site tuning that must be overwritten, life settings that must win
    await S.trades.delete_many({"source": "demo"})
    await S.trades.insert_one({"id": "site-live-1", "key": "site-live-1", "source": "live", "status": "closed", "result_r": 2.0, "symbol": "EURUSD", "strategy": "S1", "setup_time": "2026-11-09T00:00:00+00:00"})
    await S.users.insert_one({"user_id": "u_site_only", "slug": "aaaaaaaaaaaa", "email": "siteonly@x.io", "role": "user"})
    await S["taaaaaaaaaaaa_settings"].insert_one({"_id": "main", "bt_deposit": 777.0, "paused": False})
    await S["taaaaaaaaaaaa_presets"].insert_one({"id": "p-site-only", "name": "site only preset"})
    await S.settings.update_one({"_id": "main"}, {"$set": {"bt_deposit": 5000.0, "paused": True, "telegram_chat_id": "site-chat", "autotrade.enabled": True, "autotrade.max_open": 99}})
    await S.presets.insert_one({"id": "p-site-junk", "name": "site tuning junk"})
    # preview-only cabinet and preview life that must be replaced
    await P.users.insert_one({"user_id": "u_prev_only", "slug": "bbbbbbbbbbbb", "email": "prevonly@x.io", "role": "user"})
    await P["tbbbbbbbbbbbb_settings"].insert_one({"_id": "main", "bt_deposit": 1.0})
    await P.settings.update_one({"_id": "main"}, {"$set": {"bt_deposit": 12345.0, "paused": False, "telegram_chat_id": "preview-chat", "autotrade.enabled": False, "autotrade.max_open": 7}})
    p_bt = await P.trades.count_documents({"source": "backtest"})
    before_p, before_s = await digest(P), await digest(S)

    rep = await twin.sync("testbuild")
    print("report:", {k: v for k, v in rep.items()})
    ok = check("sync ok", rep.get("ok"))
    dp, ds = await digest(P), await digest(S)
    diff = sorted(k for k in set(dp) | set(ds) if dp.get(k) != ds.get(k))
    ok &= check(f"preview == site (differs: {diff})", not diff)
    sp = await P.settings.find_one({"_id": "main"})
    ss = await S.settings.find_one({"_id": "main"})
    ok &= check("tuning from preview: bt_deposit 12345 on both", sp["bt_deposit"] == ss["bt_deposit"] == 12345.0)
    ok &= check("autotrade tuning from preview: max_open 7", sp["autotrade"]["max_open"] == ss["autotrade"]["max_open"] == 7)
    ok &= check("life from site: paused, chat, autotrade.enabled", sp["paused"] is True and sp["telegram_chat_id"] == "site-chat" and sp["autotrade"]["enabled"] is True)
    ok &= check("local keys kept: install_id/sync_key differ? kept on each", "install_id" not in sp or sp.get("install_id") == (await client[SRC].settings.find_one({"_id": "main"})).get("install_id"))
    ok &= check("site live trade copied to preview", bool(await P.trades.find_one({"id": "site-live-1"})))
    ok &= check("demo trades removed from preview", await P.trades.count_documents({"source": "demo"}) == 0)
    ok &= check("backtest trades from preview on site", await S.trades.count_documents({"source": "backtest"}) == p_bt)
    ok &= check("site junk preset removed", not await S.presets.find_one({"id": "p-site-junk"}))
    ok &= check("site-only cabinet copied whole to preview", bool(await P["taaaaaaaaaaaa_presets"].find_one({"id": "p-site-only"})) and (await P["taaaaaaaaaaaa_settings"].find_one({}))["bt_deposit"] == 777.0)
    ok &= check("site-only cabinet untouched on site", bool(await S["taaaaaaaaaaaa_presets"].find_one({"id": "p-site-only"})))
    ok &= check("preview-only cabinet dropped", "tbbbbbbbbbbbb_settings" not in await P.list_collection_names() and not await P.users.find_one({"user_id": "u_prev_only"}))
    ok &= check("site marked synced", (await S.twin_local.find_one({"_id": "me"}))["synced"] == "testbuild")

    CUR["db"] = P
    await twin.restore()
    CUR["db"] = S
    await twin.restore()
    CUR["db"] = P
    rp, rs = await digest(P), await digest(S)
    ok &= check(f"restore preview: {sorted(k for k in set(rp) | set(before_p) if rp.get(k) != before_p.get(k))}", rp == before_p)
    ok &= check(f"restore site: {sorted(k for k in set(rs) | set(before_s) if rs.get(k) != before_s.get(k))}", rs == before_s)
    await client.drop_database(P.name)
    await client.drop_database(S.name)
    print("ALL OK" if ok else "SOME FAILED")


asyncio.run(main())
