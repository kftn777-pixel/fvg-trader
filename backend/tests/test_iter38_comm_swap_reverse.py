# Iteration 38: broker commission/swap in backtests, EA protocol v4 (ferr, P extra fields), autotrade one-per-pair «Разворот», atsim reverse
import asyncio
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE_URL = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
EMAIL, PWD = "trader.test1@example.com", "test12345"
TOK = "fjLcixx3HOuU2bug5s23YGWa"
PFX = "ta4d9300a2f71_"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PWD})
    if r.status_code != 200:
        pytest.skip("login failed")
    return ss


def _db():
    from motor.motor_asyncio import AsyncIOMotorClient
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


_LOOP = asyncio.new_event_loop()


def run(coro):
    return _LOOP.run_until_complete(coro)


def poll(**kw):
    p = {"token": TOK, "account": "5551", "balance": 2500, "equity": 2500, "ver": 4, "off": 10800, "mode": "demo", "algo": 1, "cur": "USD",
         "server": "TestBroker-Demo", "company": "TestBroker Ltd"}
    p.update(kw)
    return requests.get(f"{BASE_URL}/api/ea/poll", params=p, timeout=30)


# --- exec costs config
class TestExecCostsCfg:
    def test_put_get_commission_swap(self, s):
        r = s.put(f"{BASE_URL}/api/exec-costs", json={"commission": 5, "swap": False})
        assert r.status_code == 200
        assert r.json()["commission"] == 5 and r.json()["swap"] is False
        g = s.get(f"{BASE_URL}/api/exec-costs").json()
        assert g["commission"] == 5 and g["swap"] is False and "broker" in g
        s.put(f"{BASE_URL}/api/exec-costs", json={"commission": 0, "swap": True})

    def test_negative_commission_422(self, s):
        assert s.put(f"{BASE_URL}/api/exec-costs", json={"commission": -1}).status_code == 422


# --- EA protocol v4
class TestEaV4:
    def test_ferr_reported_and_cleared(self, s):
        assert poll(ferr="EURUSD.m|H4|copy_error_4401").status_code == 200
        d = s.get(f"{BASE_URL}/api/mt5/feed").json()
        assert d["feed_err"] == "EURUSD.m|H4|copy_error_4401"
        assert d["latest"] == 4 and d["ver"] == 4
        assert isinstance(d["series_errs"], list) and "ea_error" in d
        poll(ferr="")
        assert s.get(f"{BASE_URL}/api/mt5/feed").json()["feed_err"] == ""

    def test_p_line_extra_fields(self, s):
        # P|sym|tick_value|tick_size|vol_min|vol_step|vol_max|spread|point|digits|swap_mode|swap_long|swap_short|swap3|comm_lot|comm_vol
        body = "P|EURUSD.m|1.0|0.00001|0.01|0.01|100|14|0.00001|5|1|-7.5|3.3|3|6.5|12.0\n"
        r = requests.post(f"{BASE_URL}/api/ea/candles", params={"token": TOK, "off": 10800}, data=body)
        assert r.status_code == 200
        it = s.get(f"{BASE_URL}/api/mt5/symbols", params={"q": "EURUSD"}).json()["items"][0]
        assert it["comm_lot"] == 6.5 and it["swap_mode"] == 1 and it["swap_long"] == -7.5 and it["swap_short"] == 3.3

    def test_p_line_comm_none(self, s):
        g0 = next(i for i in s.get(f"{BASE_URL}/api/mt5/symbols", params={"q": "GOLD"}).json()["items"] if i["name"] == "GOLD")
        body = "P|GOLD|1.0|0.01|0.01|0.01|100|25|0.01|2|1|-20|5|3|-1|0\n"
        requests.post(f"{BASE_URL}/api/ea/candles", params={"token": TOK, "off": 10800}, data=body)
        g = next(i for i in s.get(f"{BASE_URL}/api/mt5/symbols", params={"q": "GOLD"}).json()["items"] if i["name"] == "GOLD")
        print("GOLD before", g0.get("comm_lot"), "after", g.get("comm_lot"))
        assert g["comm_lot"] is None and g["swap_long"] == -20

    def test_ea_mq5_v4(self, s):
        r = s.get(f"{BASE_URL}/api/autotrade/ea.mq5", params={"url": BASE_URL})
        assert r.status_code == 200
        t = r.text
        assert '#property version "4.00"' in t and "LoadCommissions" in t and "Swap(" in t and "&ferr=" in t


def test_restore_sim():
    out = subprocess.run(["python3", "sim_mt5_ea.py", TOK, "2"], cwd="/app/backend/tests", capture_output=True, text=True, timeout=110)
    assert out.returncode == 0, out.stderr[-500:]


# --- autotrade config
class TestAtCfg:
    def test_pair_mode(self, s):
        r = s.put(f"{BASE_URL}/api/autotrade/config", json={"pair_mode": "reverse", "skip_alerts": False})
        assert r.status_code == 200 and r.json()["pair_mode"] == "reverse" and r.json()["skip_alerts"] is False
        c = s.get(f"{BASE_URL}/api/autotrade/state").json()["config"]
        assert c["pair_mode"] == "reverse"
        assert s.put(f"{BASE_URL}/api/autotrade/config", json={"pair_mode": "flip"}).status_code == 422
        r = s.put(f"{BASE_URL}/api/autotrade/config", json={"pair_mode": "block", "skip_alerts": True})
        assert r.json()["pair_mode"] == "block" and r.json()["skip_alerts"] is True


# --- reverse flow through the real HTTP EA endpoints
class TestReverseHttp:
    def test_reverse_cmd_then_order(self, s):
        async def setup():
            import tenant
            import autotrade as at
            from core import db, now_iso
            u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
            with tenant.as_user(u):
                await at.save({"enabled": True, "pair_mode": "reverse", "one_per_pair": True})
                await db.ea_orders.delete_many({"ref": {"$regex": "^TEST_rev"}})
                await db.ea_orders.insert_one({"id": "TEST_rev-old", "oid": "trv0001", "source": "bo", "ref": "TEST_rev-old", "app_symbol": "EURUSD",
                                               "symbol": "EURUSD.m", "direction": "long", "type": "market", "status": "filled", "created_at": now_iso(), "events": []})
                o = await at._enqueue("main", "TEST_rev-new", "EURUSD", "EURUSD", "short", "market", 1.1, 1.11, 1.08, 0, "auto")
                return o
        o = run(setup())
        try:
            assert o and o["after"] == ["trv0001"]
            t1 = poll(open_oids="trv0001").text
            print("poll1", t1)
            assert "CMD|" in t1 and "trv0001|close" in t1 and o["oid"] not in t1
            cid = [ln for ln in t1.splitlines() if ln.startswith("CMD|")][0].split("|")[1]
            t1b = poll(open_oids="trv0001").text
            assert o["oid"] not in t1b, "ORDER must be held until the old one is closed"
            r = requests.post(f"{BASE_URL}/api/ea/report", data={"token": TOK, "oid": cid, "status": "cmd_done"})
            assert r.status_code == 200
            t2 = poll().text
            print("poll2", t2)
            assert f"ORDER|{o['oid']}|EURUSD.m|short" in t2
            st = s.get(f"{BASE_URL}/api/autotrade/state").json()
            print({k: (type(v).__name__) for k, v in st.items()})
        finally:
            run(cleanup())

    def test_held_order_expires(self, s):
        async def setup():
            import tenant
            import autotrade as at
            from core import db
            u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
            with tenant.as_user(u):
                await at.save({"enabled": True, "pair_mode": "reverse"})
                old = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
                await db.ea_orders.insert_one({"id": "TEST_rev-old2", "oid": "trv0002", "source": "bo", "ref": "TEST_rev-old2", "app_symbol": "GBPUSD",
                                               "symbol": "GBPUSD.m", "direction": "long", "type": "market", "status": "filled", "created_at": old, "events": []})
                await db.ea_orders.insert_one({"id": "TEST_rev-new2", "oid": "trv0003", "source": "main", "ref": "TEST_rev-new2", "app_symbol": "GBPUSD",
                                               "symbol": "GBPUSD.m", "direction": "short", "type": "market", "status": "queued", "created_at": old,
                                               "after": ["trv0002"], "entry": 1.3, "sl": 1.31, "tp": 1.28, "digits": 5, "events": []})

        async def status():
            import tenant
            from core import db
            u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
            with tenant.as_user(u):
                return (await db.ea_orders.find_one({"oid": "trv0003"}))["status"]
        run(setup())
        try:
            t = poll(open_oids="trv0002").text
            assert "trv0003" not in t
            assert run(status()) == "cancelled"
        finally:
            run(cleanup())


async def cleanup():
    import tenant
    import autotrade as at
    from core import db
    u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
    with tenant.as_user(u):
        await db.ea_orders.delete_many({"ref": {"$regex": "^TEST_rev"}})
        await db.ea_commands.delete_many({"oid": {"$in": ["trv0001", "trv0002"]}})
        await at.save({"enabled": False, "pair_mode": "block"})


def test_check_reverse_script():
    out = subprocess.run(["python3", "tests/check_reverse.py"], cwd="/app/backend", env={**os.environ, "PYTHONPATH": "/app/backend"},
                         capture_output=True, text=True, timeout=110)
    print(out.stdout)
    assert out.returncode == 0, out.stderr[-800:]
    assert "pair_busy" in out.stdout and "разворот" in out.stdout and "close" in out.stdout and "ORDER|" in out.stdout.split("poll2:")[1]
    assert "ORDER|" not in out.stdout.split("poll1:")[1].split("old after")[0]


# --- atsim
class TestAtSim:
    def test_reverse_vs_block(self, s):
        s.put(f"{BASE_URL}/api/autotrade/config", json={"pair_mode": "reverse"})
        r = s.get(f"{BASE_URL}/api/atsim", timeout=120)
        assert r.status_code == 200
        d = r.json()
        print("reverse:", d["rules"], d.get("reversed"), {k: d[k] for k in d if k in ("taken", "skipped", "final")} if isinstance(d.get("taken"), int) else "")
        assert d["rules"]["pair_mode"] == "reverse" and d["reversed"] >= 0
        s.put(f"{BASE_URL}/api/autotrade/config", json={"pair_mode": "block"})
        b = s.get(f"{BASE_URL}/api/atsim", timeout=120).json()
        assert b["rules"]["pair_mode"] == "block" and b["reversed"] == 0
        print("block reversed", b["reversed"], "reverse reversed", d["reversed"])


# --- engine backtest with costs
def _wait_bt(s, tmo=280):
    t0 = time.time()
    while time.time() - t0 < tmo:
        d = s.get(f"{BASE_URL}/api/backtest/status").json()
        if not d["running"]:
            return d
        time.sleep(4)
    pytest.fail("backtest timeout")


class TestBacktestCosts:
    def test_backtest_commission_manual_and_mt5(self, s):
        s.put(f"{BASE_URL}/api/exec-costs", json={"broker_only": True, "commission": 5, "swap": True, "enabled": True})
        _wait_bt(s)
        r = s.post(f"{BASE_URL}/api/backtest/run", params={"bars": 1500})
        assert r.status_code == 200, r.text
        time.sleep(3)
        d = _wait_bt(s)
        cs = d["last"].get("cost_summary") or {}
        print("cost_summary", cs)
        for k in ("avg_comm_r", "avg_swap_r", "comm_money", "swap_money", "comm_mt5", "skipped_lot"):
            assert k in cs, k

        async def trades():
            import tenant
            from core import db
            u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
            with tenant.as_user(u):
                return [t async for t in db.trades.find({"origin": "engine_bt"}, {"_id": 0, "symbol": 1, "cost": 1, "fill_t": 1, "close_t": 1, "result_r": 1})]
        ts = run(trades())
        print("n trades", len(ts), {t["symbol"] for t in ts})
        assert ts
        withc = [t for t in ts if t.get("cost") and "comm_src" in t["cost"]]
        assert withc
        for t in withc:
            k = t["cost"]
            exp = round(k["r_gross"] - k["cost_r"] - k["comm_r"] + k["swap_r"], 3)
            assert abs(exp - k["r"]) <= 0.002, (t["symbol"], k)
            assert "fill_t" in t and "close_t" in t
        man = [t for t in withc if t["symbol"] in ("XAUUSD", "GOLD")]
        mt5 = [t for t in withc if t["symbol"] in ("EURUSD", "GBPUSD")]
        print("manual", [(t["cost"]["comm_src"], t["cost"]["comm_lot"]) for t in man][:3], "mt5", [(t["cost"]["comm_src"], t["cost"]["comm_lot"]) for t in mt5][:3])
        assert all(t["cost"]["comm_src"] == "manual" and t["cost"]["comm_lot"] == 5 for t in man)
        assert all(t["cost"]["comm_src"] == "mt5" and t["cost"]["comm_lot"] == 7 for t in mt5)
        assert cs["comm_mt5"] == len([t for t in mt5 if "pnl" in t["cost"]])
        assert any(t["cost"]["nights"] > 0 for t in withc)

    def test_backtest_swap_off(self, s):
        s.put(f"{BASE_URL}/api/exec-costs", json={"swap": False})
        _wait_bt(s)
        assert s.post(f"{BASE_URL}/api/backtest/run", params={"bars": 1500}).status_code == 200
        time.sleep(3)
        d = _wait_bt(s)
        cs = d["last"]["cost_summary"]
        print("swap off", cs)
        assert cs["avg_swap_r"] == 0 and cs["swap_money"] == 0

        async def trades():
            import tenant
            from core import db
            u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
            with tenant.as_user(u):
                return [t async for t in db.trades.find({"origin": "engine_bt", "cost.nights": {"$exists": True}}, {"_id": 0, "cost": 1})]
        ts = run(trades())
        assert ts and all(t["cost"]["nights"] == 0 and t["cost"]["swap_r"] == 0 for t in ts)


# --- breakout history rebuild with costs
def test_breakout_rebuild_costs(s):
    s.put(f"{BASE_URL}/api/exec-costs", json={"swap": True})
    r = s.post(f"{BASE_URL}/api/breakouts/rebuild", params={"bars": 1000})
    assert r.status_code == 200, r.text
    t0 = time.time()
    while time.time() - t0 < 280:
        time.sleep(5)
        st = s.get(f"{BASE_URL}/api/breakouts/status").json()
        if not st.get("rebuilding"):
            break

    async def evs():
        import tenant
        from core import db
        u = next(x for x in await tenant.users(active_only=False) if x["email"] == EMAIL)
        with tenant.as_user(u):
            return [e async for e in db.breakouts.find({"backfill": True, "trade.cost": {"$exists": True}}, {"_id": 0, "symbol": 1, "trade": 1})]
    es = run(evs())
    print("bo with cost", len(es), [(e["symbol"], e["trade"]["status"], e["trade"]["cost"].get("comm_r"), e["trade"]["cost"].get("nights")) for e in es[:5]])
    assert es
    wc = [e for e in es if "comm_r" in e["trade"]["cost"]]
    assert wc and all("swap_r" in e["trade"]["cost"] and "nights" in e["trade"]["cost"] for e in wc)
    assert all(e["trade"]["result_r"] is None for e in es if e["trade"]["status"] == "no_lot")
