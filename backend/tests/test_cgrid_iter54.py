# «Торговать по графику» (chart grid) + «Таблица настроек» релиза — iteration 54 (admin; user's DB: seed only tstcg*, restore cfg)
import os
import time
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
EMAIL, PWD = "kftn777@gmail.com", "Fvg-djAsnjlSIrtm"
RESTORE = {"on": False, "levels": 5, "be": True, "only_gain": True}
NEW_AT_KEYS = ("grid", "wtp", "cgrid")


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PWD})
    if r.status_code != 200:
        pytest.skip("admin login failed")
    yield ss
    ss.put(f"{BASE_URL}/api/cgrid/config", json=RESTORE)


@pytest.fixture(scope="module")
def mdb():
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def _seed(mdb, n, **kw):
    oid = f"tstcg000{n}"
    doc = {"oid": oid, "id": oid, "source": "main", "ref": f"TEST_{oid}", "app_symbol": "USDCAD", "symbol": "USDCAD", "kind": "R-A",
           "direction": "long", "type": "limit", "entry": 1.38, "sl": 1.375, "tp": 1.42, "digits": 5, "status": "queued",
           "created_at": "2026-01-01T00:00:00+00:00", "events": []}
    doc.update(kw)
    mdb.ea_orders.delete_many({"oid": oid})
    mdb.ea_orders.insert_one(doc)
    return oid


@pytest.fixture(scope="module")
def seeded(s, mdb):
    px = s.get(f"{BASE_URL}/api/live-bar/USDCAD").json()["bar"]["close"]
    e = round(px - 0.0003, 5)
    o = {"q": _seed(mdb, 1),
         "mt5": _seed(mdb, 2, status="filled", entry=e, fill_price=e, sl=round(e - 0.005, 5), tp=round(e + 0.04, 5), lots=0.05),
         "by": _seed(mdb, 3, status="filled", entry=e, fill_price=e, sl=round(e - 0.005, 5), tp=round(e + 0.04, 5), lots=0.05,
                     bybit=True, b_min=0.01, ratio=1, b_tick=0.00001, bybit_symbol="USDCADUSDT")}
    yield o
    mdb.ea_orders.delete_many({"oid": {"$regex": "^tstcg"}})
    mdb.ea_commands.delete_many({"oid": {"$regex": "^tstcg"}})


# --- GET /api/cgrid structure
class TestCGridState:
    def test_state(self, s):
        d = s.get(f"{BASE_URL}/api/cgrid", timeout=60).json()
        for k in ("on", "cfg", "job", "fresh", "totals", "rows", "sim", "rules"):
            assert k in d, k
        assert set(("levels", "be", "only_gain")) <= set(d["cfg"])
        assert d["rows"], "no rows"
        r = d["rows"][0]
        for k in ("key", "pair", "strategy", "n", "n_lv", "zone", "levels", "base_r", "cg_r", "gain_r", "gain1_r", "gain2_r", "rec"):
            assert k in r, k
        assert d["rules"] == {"min_n": 15, "floor": 0.3, "cap": 0.95}

    @pytest.mark.parametrize("lv", [3, 6])
    def test_levels_validation(self, s, lv):
        assert s.put(f"{BASE_URL}/api/cgrid/config", json={"levels": lv}).status_code == 422


# --- preview / apply for seeded ea_orders
class TestCGridOrders:
    def test_preview_queued(self, s, seeded):
        r = s.get(f"{BASE_URL}/api/cgrid/preview/{seeded['q']}", timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["n"] == 5 and len(d["parts"]) == 5 and d["oid"] == seeded["q"]

    def test_apply_queued(self, s, mdb, seeded):
        r = s.post(f"{BASE_URL}/api/cgrid/apply/{seeded['q']}", timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        o = mdb.ea_orders.find_one({"oid": seeded["q"]})
        assert o["tp"] == d["tp"] == round(1.38 + 0.005 * d["levels"][-1], 5)
        assert len(o["grid_levels"]) == 4 and o["grid_cum"] == [0.2, 0.4, 0.6, 0.8]
        assert o["cgrid"]["lv"] == d["levels"] and o["tp0"] == 1.42
        assert o["events"] and "по графику" in o["events"][-1]["note"]
        assert not mdb.ea_commands.find_one({"oid": seeded["q"]})

    def test_apply_queued_again_idempotent_tp0(self, s, mdb, seeded):
        r = s.post(f"{BASE_URL}/api/cgrid/apply/{seeded['q']}", timeout=60)
        assert r.status_code == 200, r.text
        assert mdb.ea_orders.find_one({"oid": seeded["q"]})["tp0"] == 1.42

    def test_apply_filled_mt5_old_ea(self, s, seeded):
        r = s.post(f"{BASE_URL}/api/cgrid/apply/{seeded['mt5']}", timeout=60)
        assert r.status_code == 409, r.text
        assert "нужен советник MT5 v9" in r.json()["detail"]

    def test_apply_filled_bybit(self, s, mdb, seeded):
        r = s.post(f"{BASE_URL}/api/cgrid/apply/{seeded['by']}", timeout=60)
        assert r.status_code == 200, r.text
        o = mdb.ea_orders.find_one({"oid": seeded["by"]})
        assert o.get("tp_move") == o["tp"] == r.json()["tp"]

    def test_unknown(self, s):
        assert s.get(f"{BASE_URL}/api/cgrid/preview/tstcg_nope").status_code == 404
        assert s.post(f"{BASE_URL}/api/cgrid/apply/tstcg_nope").status_code == 404


# --- presets table
class TestPresetTable:
    def test_table(self, s):
        items = s.get(f"{BASE_URL}/api/presets").json()["items"]
        assert items
        for p in items:
            t = s.get(f"{BASE_URL}/api/presets/{p['id']}/table", timeout=60)
            assert t.status_code == 200
            d = t.json()
            assert d["id"] == p["id"] and d["sections"] and d["n"] > 0
            rows = [r for sec in d["sections"] for r in sec["rows"]]
            for r in rows[:5]:
                for k in ("key", "label", "saved", "hint", "rel", "cur", "diff"):
                    assert k in r
            assert sum(sec["n_diff"] for sec in d["sections"]) == d["n_diff"]
            new = [r for r in rows if r["key"].split(".")[0] == "autotrade" and r["key"].split(".")[1] in NEW_AT_KEYS and not r["saved"]]
            assert all(not r["diff"] for r in new)
            # unsaved keys must not count in n_vs_current
            nd = sum(1 for r in rows if r["diff"])
            print(p["name"], "n_vs_current", p["n_vs_current"], "table n_diff", nd, "unsaved new", len(new))

    def test_table_404(self, s):
        assert s.get(f"{BASE_URL}/api/presets/nope-xyz/table").status_code == 404

    def test_regressions(self, s):
        assert s.get(f"{BASE_URL}/api/autotrade/grid", timeout=60).status_code == 200
        items = s.get(f"{BASE_URL}/api/presets").json()["items"]
        r = s.get(f"{BASE_URL}/api/presets/compare", params={"a": items[0]["id"], "b": "current"}, timeout=60)
        assert r.status_code == 200 and "diff" in r.json()


# --- recompute + sim (slow): levels change -> job; on=true -> applied; only_gain toggle keeps final_off
class TestCGridRecompute:
    def _wait(self, s, tmax=420):
        t0 = time.time()
        while time.time() - t0 < tmax:
            d = s.get(f"{BASE_URL}/api/cgrid", timeout=90).json()
            if not d["job"]["running"] and d["fresh"]:
                return d
            time.sleep(10)
        pytest.fail("recompute did not finish")

    def test_levels_change_starts_job(self, s):
        r = s.put(f"{BASE_URL}/api/cgrid/config", json={"levels": 4})
        assert r.status_code == 200 and r.json()["cfg"]["levels"] == 4
        d = s.get(f"{BASE_URL}/api/cgrid", timeout=60).json()
        assert d["job"]["running"] is True and d["fresh"] is False
        d = self._wait(s)
        assert d["cfg"]["levels"] == 4 and d["job"]["error"] is None
        assert all(len(r["levels"]) == 4 for r in d["rows"] if r["levels"])

    def test_on_sim(self, s):
        s.put(f"{BASE_URL}/api/cgrid/config", json={"on": True, "only_gain": True})
        a = s.get(f"{BASE_URL}/api/cgrid", timeout=120).json()["sim"]
        print("sim only_gain", a)
        assert a["on"] and a["applied"] > 0
        for k in ("final", "final_off", "taken_r", "taken_r_off"):
            assert k in a, k
        s.put(f"{BASE_URL}/api/cgrid/config", json={"only_gain": False})
        b = s.get(f"{BASE_URL}/api/cgrid", timeout=120).json()["sim"]
        print("sim all", b)
        assert b["applied"] >= a["applied"]
        assert b["final_off"] == a["final_off"] and b["taken_r_off"] == a["taken_r_off"]

    def test_run_forces(self, s):
        r = s.post(f"{BASE_URL}/api/cgrid/run")
        assert r.status_code == 200 and r.json()["started"] is True
        assert s.get(f"{BASE_URL}/api/cgrid", timeout=60).json()["job"]["running"] is True

    def test_restore(self, s):
        r = s.put(f"{BASE_URL}/api/cgrid/config", json=RESTORE)
        assert r.json() == {"on": False, "cfg": {"levels": 5, "be": True, "only_gain": True}}
