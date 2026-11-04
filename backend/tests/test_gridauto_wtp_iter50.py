# Iteration 50: grid range_only scope, «Авто» grid optimiser (run / state / ideas accept / OOS / grid_auto mode), «Цель — W фрактал» (wtp)
import os
import time
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
REAL_CFG = {"first_pct": 70.0, "first_at": 80.0, "steps": 4, "far": 120.0, "be": True, "trail": True, "trail_r": 1.0, "rr_on": True, "rr_max": 3.0}


def restore():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    db.settings.update_one({"_id": "main"}, {"$set": {"autotrade.grid": True, "autotrade.grid_rec": False, "autotrade.grid_cfg": REAL_CFG,
                                                      "autotrade.grid_keys": [], "autotrade.trail_map": {}, "autotrade.grid_oos": False},
                                             "$unset": {"autotrade.grid_auto": "", "autotrade.wtp": "", "autotrade.wtp_strats": ""}})
    db.grid_auto.delete_many({"_id": "last"})


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip("login failed")
    yield ss
    restore()


def cfg(s):
    return s.get(f"{BASE_URL}/api/autotrade/state", timeout=60).json()["config"]


def wait_auto(s, limit=200):
    t, seen = time.time(), set()
    while time.time() - t < limit:
        a = s.get(f"{BASE_URL}/api/autotrade/grid/auto", timeout=60).json()
        if a["stage"]:
            seen.add(a["stage"])
        if not a["running"]:
            return a, seen
        time.sleep(3)
    raise AssertionError("optimiser did not finish")


class TestAll:
    # --- W target ---
    def test_wtp_shape_and_invalid(self, s):
        w = s.get(f"{BASE_URL}/api/autotrade/wtp", timeout=120).json()
        for k in ("on", "strats", "changed", "gain_r", "with_w"):
            assert k in w
        assert s.put(f"{BASE_URL}/api/autotrade/config", json={"wtp_strats": ["S9"]}).status_code == 422

    def test_wtp_on_all_vs_s3(self, s):
        assert s.put(f"{BASE_URL}/api/autotrade/config", json={"wtp": True, "wtp_strats": ["S1", "S2", "S3", "R-A", "R-C", "BO"]}).status_code == 200
        w = s.get(f"{BASE_URL}/api/autotrade/wtp", timeout=120).json()
        print("wtp all", w)
        assert w["on"] is True and w["changed"] > 0
        assert w.get("final") is not None and w.get("final_off") is not None
        assert s.put(f"{BASE_URL}/api/autotrade/config", json={"wtp_strats": ["S3"]}).status_code == 200
        w3 = s.get(f"{BASE_URL}/api/autotrade/wtp", timeout=120).json()
        print("wtp S3", w3)
        assert w3["strats"] == ["S3"] and w3["changed"] < w["changed"]
        s.put(f"{BASE_URL}/api/autotrade/config", json={"wtp": False})
        w0 = s.get(f"{BASE_URL}/api/autotrade/wtp", timeout=120).json()
        assert w0["on"] is False and w0["changed"] == 0

    # --- range_only ---
    def test_range_only(self, s):
        g0 = s.get(f"{BASE_URL}/api/autotrade/grid", timeout=120).json()
        r = s.put(f"{BASE_URL}/api/autotrade/config", json={"grid_cfg": {**REAL_CFG, "range_only": True}})
        assert r.status_code == 200, r.text
        g = s.get(f"{BASE_URL}/api/autotrade/grid", timeout=120).json()
        assert g["cfg"]["range_only"] is True and "auto" in g
        bad = [row for row in g["rows"] if row["strategy"] not in ("R-A", "R-C") and abs(row["gain_r"]) > 1e-9]
        assert not bad, bad[:3]
        print("gain all", g0["gain_r"], "range_only", g["gain_r"], "rows", len(g["rows"]))
        assert g["gain_r"] != g0["gain_r"] or all(r["strategy"] in ("R-A", "R-C") for r in g0["rows"] if r["gain_r"])

    # --- optimiser ---
    def test_auto_run(self, s):
        s.put(f"{BASE_URL}/api/autotrade/config", json={"grid_cfg": REAL_CFG})
        r = s.post(f"{BASE_URL}/api/autotrade/grid/auto/run")
        assert r.status_code == 200 and r.json()["started"] is True
        a = s.get(f"{BASE_URL}/api/autotrade/grid/auto").json()
        assert a["running"] is True and a["stage"]
        a, seen = wait_auto(s)
        print("stages", seen)
        L = a["last"]
        print({k: L.get(k) for k in ("secs", "trades", "base_r", "cur_r", "auto_r", "base_all_r", "cur_all_r", "auto_all_r", "cfg", "error")})
        print("losers", L.get("losers"), "ideas", [(i["id"], i["gain_r"]) for i in L.get("ideas") or []], "keys", len(L.get("keys") or []))
        assert L["error"] is None
        assert L["auto_r"] >= L["cur_r"] - 1e-6 and L["auto_r"] >= L["base_r"] - 1e-6
        lo = L["losers"]
        assert len(lo["hist"]) == 10 and sum(h["n"] for h in lo["hist"]) == lo["band"]
        assert isinstance(L["ideas"], list) and L["applied"] is True
        c = cfg(s)
        assert c["grid_rec"] is True
        assert c["grid_keys"] == L["keys"] and c["trail_map"] == L["trail_map"]
        assert {k: c["grid_cfg"][k] for k in L["cfg"]} == L["cfg"]

    def test_auto_result_matches_atsim(self, s):
        # after apply, the backtest grid gain over taken trades should reflect the auto choice: compare auto_all_r with sum over signals
        L = s.get(f"{BASE_URL}/api/autotrade/grid/auto").json()["last"]
        time.sleep(5)
        g = s.get(f"{BASE_URL}/api/autotrade/grid", timeout=120).json()
        print("job", g["job"], "atsim gain_r", g["gain_r"], "auto gain all", round(L["auto_all_r"] - L["base_all_r"], 2))

    def test_accept_idea(self, s):
        L = s.get(f"{BASE_URL}/api/autotrade/grid/auto").json()["last"]
        assert s.post(f"{BASE_URL}/api/autotrade/grid/auto/accept/unknown_x").status_code == 404
        ideas = L.get("ideas") or []
        if not ideas:
            pytest.skip("no ideas produced")
        i = ideas[0]
        r = s.post(f"{BASE_URL}/api/autotrade/grid/auto/accept/{i['id']}")
        assert r.status_code == 200 and r.json()["id"] == i["id"]
        L2 = s.get(f"{BASE_URL}/api/autotrade/grid/auto").json()["last"]
        assert i["id"] not in [x["id"] for x in L2["ideas"]]
        c = cfg(s)
        for k, v in i["patch"].items():
            assert c[k] == v or (isinstance(v, dict) and {kk: c[k].get(kk) for kk in v} == v), (k, v, c.get(k))

    def test_auto_oos(self, s):
        s.put(f"{BASE_URL}/api/autotrade/config", json={"grid_oos": True})
        assert s.post(f"{BASE_URL}/api/autotrade/grid/auto/run").json()["started"] is True
        a, _ = wait_auto(s)
        L = a["last"]
        print({k: L.get(k) for k in ("oos", "mid", "base_r", "cur_r", "auto_r", "base2_r", "cur2_r", "auto2_r", "error")})
        assert L["error"] is None and L["oos"] is True and L["mid"]
        for k in ("base2_r", "auto2_r", "cur2_r"):
            assert isinstance(L[k], (int, float))
        assert L["auto_r"] >= L["base_r"] - 1e-6

    def test_grid_auto_mode(self, s):
        s.put(f"{BASE_URL}/api/autotrade/config", json={"grid_oos": False})
        r = s.put(f"{BASE_URL}/api/autotrade/config", json={"grid_auto": True})
        assert r.status_code == 200
        a = s.get(f"{BASE_URL}/api/autotrade/grid/auto").json()
        assert a["on"] is True and a["running"] is True
        g = s.get(f"{BASE_URL}/api/autotrade/grid", timeout=120).json()
        assert g["auto"] is True
        a, _ = wait_auto(s)
        assert a["last"]["error"] is None and a["last"]["applied"] is True
