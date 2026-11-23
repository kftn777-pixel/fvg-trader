# Iteration 63: strategy tester (words → strategy → backtest → review → common history), Bybit testnet config, self-analysis toggles regression
import os
import time

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN = {"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"}
EXISTING = "D1 EMA50 + H4 FVG"
PROMPT = "Покупаю на H1 когда RSI 14 ниже 30 и цена выше EMA 200, стоп 1.5 ATR, тейк 2R. Продаю зеркально."
STATE = {}


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip("login failed")
    yield ss
    # cleanup: remove tester trades from history for every run we created, restore testnet mode
    for rid in STATE.get("runs", []):
        ss.delete(f"{BASE_URL}/api/tester/runs/{rid}/history")
    ss.put(f"{BASE_URL}/api/testnet/config", json={"mode": "off", "strategies": STATE.get("tn_strats", []), "env": "testnet", "leverage": 5})


def poll_run(s, rid, timeout=240):
    end = time.time() + timeout
    while time.time() < end:
        r = s.get(f"{BASE_URL}/api/tester/runs/{rid}").json()
        if r["status"] != "running":
            return r
        time.sleep(4)
    pytest.fail(f"run {rid} still running after {timeout}s")


def start_run(s, sid, symbols, years, tf=None):
    body = {"symbols": symbols, "years": years, **({"timeframe": tf} if tf else {})}
    for _ in range(30):
        r = s.post(f"{BASE_URL}/api/tester/strategies/{sid}/run", json=body)
        if r.status_code != 409:
            break
        time.sleep(4)
    assert r.status_code == 200, r.text
    rid = r.json()["run_id"]
    STATE.setdefault("runs", []).append(rid)
    return rid


class TestTester:
    # universe + list
    def test_universe(self, s):
        d = s.get(f"{BASE_URL}/api/tester/universe").json()
        syms = {x["symbol"] for x in d}
        assert "EURUSD" in syms and "BTCUSDT" in syms and len(d) > 20

    def test_strategies_list(self, s):
        d = s.get(f"{BASE_URL}/api/tester/strategies").json()
        ex = next((x for x in d if x["name"] == EXISTING), None)
        assert ex and ex["status"] == "ready" and ex["spec"] and ex["rules"]
        STATE["sid"] = ex["id"]
        STATE["spec"] = ex["spec"]

    def test_guest_cannot_post(self):
        r = requests.post(f"{BASE_URL}/api/tester/strategies", json={"prompt": PROMPT})
        assert r.status_code in (401, 403), r.status_code
        r2 = requests.put(f"{BASE_URL}/api/testnet/config", json={"mode": "both"})
        assert r2.status_code in (401, 403)

    def test_validation(self, s):
        assert s.post(f"{BASE_URL}/api/tester/strategies", json={"prompt": "short"}).status_code == 422
        assert s.post(f"{BASE_URL}/api/tester/strategies/{STATE['sid']}/run", json={"symbols": ["EURUSD"], "years": 6}).status_code == 422
        assert s.post(f"{BASE_URL}/api/tester/strategies/{STATE['sid']}/run", json={"symbols": [], "years": 1}).status_code == 422
        assert s.get(f"{BASE_URL}/api/tester/strategies/nope").status_code == 404
        assert s.get(f"{BASE_URL}/api/tester/runs/nope").status_code == 404
        assert s.post(f"{BASE_URL}/api/tester/strategies/nope/run", json={"symbols": ["EURUSD"], "years": 1}).status_code == 409

    # LLM build (one strategy only)
    def test_create_strategy(self, s):
        r = s.post(f"{BASE_URL}/api/tester/strategies", json={"prompt": PROMPT})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "building"
        STATE["new_sid"] = d["id"]
        end = time.time() + 180
        while time.time() < end:
            g = s.get(f"{BASE_URL}/api/tester/strategies/{d['id']}").json()
            if g["status"] != "building":
                break
            time.sleep(5)
        print("built:", g["status"], g.get("name"), g.get("error"), g.get("rules"), g.get("notes"))
        assert g["status"] == "ready", g
        assert g["name"] and g["name"] != "Новая стратегия"
        assert isinstance(g["rules"], list) and g["rules"]
        assert g["spec"]["timeframe"] == "H1"
        STATE["new_spec"] = g["spec"]

    # run existing strategy: 1y vs 5y coverage
    def test_run_years_coverage(self, s):
        r1 = poll_run(s, start_run(s, STATE["sid"], ["EURUSD", "GBPUSD"], 1))
        assert r1["status"] == "done", r1
        r5 = poll_run(s, start_run(s, STATE["sid"], ["EURUSD", "GBPUSD"], 5))
        assert r5["status"] == "done", r5
        STATE["rid"] = r5["id"]
        c1, c5 = r1["result"]["coverage"]["EURUSD"], r5["result"]["coverage"]["EURUSD"]
        print("cov1", c1, "cov5", c5, "years5", (c5["to"] - c5["from"]) / 31557600)
        assert c5["from"] < c1["from"] - 300 * 86400
        assert c5["trades"] > c1["trades"]
        res = r5["result"]
        for k in ("n", "winrate", "total_r", "expectancy", "pf", "max_dd"):
            assert k in res["metrics"], k
        assert res["metrics"]["n"] > 0
        assert isinstance(res["equity"], list) and res["equity"]
        assert res["hist"]["counts"]
        assert "strengths" in res and "weaknesses" in res
        assert {"symbol", "direction", "year", "weekday", "outcome", "hour"} <= set(res["slices"])

    def test_run_d1_full_5y(self, s):
        r = poll_run(s, start_run(s, STATE["sid"], ["EURUSD"], 5, "D1"))
        assert r["status"] == "done", r
        c = r["result"]["coverage"]["EURUSD"]
        yrs = (c["to"] - c["from"]) / 31557600
        print("D1 5y coverage years:", yrs, c)
        assert yrs > 4.7

    def test_review_appears(self, s):
        end = time.time() + 150
        while time.time() < end:
            r = s.get(f"{BASE_URL}/api/tester/runs/{STATE['rid']}").json()
            if r.get("review") or r.get("review_error"):
                break
            time.sleep(5)
        print("review:", (r.get("review") or r.get("review_error") or "")[:300])
        assert r.get("review"), r.get("review_error")

    def test_runs_list_and_chart(self, s):
        lst = s.get(f"{BASE_URL}/api/tester/runs", params={"strategy_id": STATE["sid"]}).json()
        assert any(x["id"] == STATE["rid"] for x in lst)
        assert all("trades" not in x and "result" not in x for x in lst)
        ch = s.get(f"{BASE_URL}/api/tester/runs/{STATE['rid']}/chart", params={"symbol": "EURUSD"}).json()
        assert ch["candles"] and ch["trades"]
        assert all(t["symbol"] == "EURUSD" for t in ch["trades"])
        tr = s.get(f"{BASE_URL}/api/tester/runs/{STATE['rid']}/trades", params={"symbol": "GBPUSD"}).json()
        assert tr["n"] > 0

    def test_history_add_remove(self, s):
        rid = STATE["rid"]
        a = s.post(f"{BASE_URL}/api/tester/runs/{rid}/history")
        assert a.status_code == 200, a.text
        added = a.json()["added"]
        assert added > 0
        r = s.get(f"{BASE_URL}/api/tester/runs/{rid}").json()
        assert r["in_history"] is True and r["history_n"] == added
        again = s.post(f"{BASE_URL}/api/tester/runs/{rid}/history").json()
        assert again["added"] == added  # idempotent
        rm = s.delete(f"{BASE_URL}/api/tester/runs/{rid}/history").json()
        assert rm["removed"] == added
        r = s.get(f"{BASE_URL}/api/tester/runs/{rid}").json()
        assert r["in_history"] is False

    def test_spec_put(self, s):
        sid = STATE["new_sid"]
        bad = s.put(f"{BASE_URL}/api/tester/strategies/{sid}/spec", json={"spec": {"timeframe": "M5", "long": "x"}})
        assert bad.status_code == 400, bad.text
        print("bad spec err:", bad.text[:200])
        spec = {**STATE["new_spec"], "target": {"type": "rr", "value": 3}}
        ok = s.put(f"{BASE_URL}/api/tester/strategies/{sid}/spec", json={"spec": spec})
        assert ok.status_code == 200, ok.text
        assert ok.json()["spec"]["target"]["value"] == 3
        assert any("3R" in x for x in ok.json()["rules"])

    def test_new_strategy_run(self, s):
        r = poll_run(s, start_run(s, STATE["new_sid"], ["EURUSD", "BTCUSDT"], 1))
        print("new run:", r["status"], r.get("error"), r.get("result", {}).get("metrics"), r.get("result", {}).get("coverage"))
        assert r["status"] == "done"

    def test_refine_once(self, s):
        sid = STATE["new_sid"]
        r = s.post(f"{BASE_URL}/api/tester/strategies/{sid}/refine", json={"prompt": "Добавь безубыток при 1R и торгуй только с 7 до 17 UTC"})
        assert r.status_code == 200 and r.json()["status"] == "building"
        end = time.time() + 180
        while time.time() < end:
            g = s.get(f"{BASE_URL}/api/tester/strategies/{sid}").json()
            if g["status"] != "building":
                break
            time.sleep(5)
        print("refined:", g["status"], g.get("rules"), g.get("error"))
        assert g["status"] == "ready"
        assert g["spec"]["breakeven_r"] == 1
        assert g["spec"]["hours_utc"] == [7, 17]


class TestTestnet:
    def test_get(self, s):
        d = s.get(f"{BASE_URL}/api/testnet").json()
        c = d["config"]
        for k in ("env", "mode", "strategies", "leverage", "key", "has_secret", "proxy"):
            assert k in c
        assert "state" in d and "by" in d and isinstance(d["orders"], list)
        STATE["tn_before"] = c
        STATE["tn_strats"] = c["strategies"]

    def test_save_and_keep_secrets(self, s):
        before = STATE["tn_before"]
        sid = STATE.get("sid") or s.get(f"{BASE_URL}/api/tester/strategies").json()[0]["id"]
        r = s.put(f"{BASE_URL}/api/testnet/config", json={"mode": "both", "env": "demo", "leverage": 10, "strategies": [sid], "key": "", "secret": "", "proxy": ""})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["mode"] == "both" and d["env"] == "demo" and d["leverage"] == 10 and d["strategies"] == [sid]
        assert d["proxy"] == before["proxy"] and d["key"] == before["key"] and d["has_secret"] == before["has_secret"]
        g = s.get(f"{BASE_URL}/api/testnet").json()["config"]
        assert g["mode"] == "both" and g["env"] == "demo"
        for m in ("off", "main", "tester"):
            assert s.put(f"{BASE_URL}/api/testnet/config", json={"mode": m}).json()["mode"] == m
        assert s.put(f"{BASE_URL}/api/testnet/config", json={"mode": "bad"}).status_code == 422
        assert s.put(f"{BASE_URL}/api/testnet/config", json={"leverage": 100}).status_code == 422

    def test_check_without_keys(self, s):
        r = s.post(f"{BASE_URL}/api/testnet/check")
        assert r.status_code == 200, r.text
        d = r.json()
        print("check:", d)
        assert d["ok"] is False and d.get("error")

    def test_restore(self, s):
        b = STATE["tn_before"]
        d = s.put(f"{BASE_URL}/api/testnet/config", json={"mode": "off", "env": b["env"], "leverage": b["leverage"], "strategies": b["strategies"]}).json()
        assert d["mode"] == "off" and d["env"] == b["env"]


class TestSelfToggles:
    def test_toggles(self, s):
        st = s.get(f"{BASE_URL}/api/self/toggles").json()
        STATE["self_before"] = st
        app = [x for x in st["recs"] if x["applicable"]]
        assert app
        k = app[0]["key"]
        on = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": k, "on": True}).json()
        assert next(x for x in on["recs"] if x["key"] == k)["on"] is True
        off = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": k, "on": False}).json()
        assert next(x for x in off["recs"] if x["key"] == k)["on"] is False
        assert off["target"] == st["target"] and off["skip"] == st["skip"]
        bad = s.post(f"{BASE_URL}/api/self/toggles/rec", json={"key": "rec:nope", "on": True})
        assert bad.status_code == 400

    def test_all(self, s):
        st = STATE["self_before"]
        a = s.post(f"{BASE_URL}/api/self/toggles/all", json={"on": True}).json()
        assert a["all_on"] is True
        print("all on target:", a["target"])
        b = s.post(f"{BASE_URL}/api/self/toggles/all", json={"on": False}).json()
        assert b["all_on"] is False
        assert b["target"] == st["target"], (b["target"], st["target"])

    def test_leak(self, s):
        a = s.post(f"{BASE_URL}/api/self/toggles/leak", json={"dim": "Пара", "value": "TEST_PAIR", "on": False}).json()
        assert "Пара|TEST_PAIR" in " ".join(a["skip_keys"]) or {"dim": "Пара", "value": "TEST_PAIR"} in a["skip"]
        b = s.post(f"{BASE_URL}/api/self/toggles/leak", json={"dim": "Пара", "value": "TEST_PAIR", "on": True}).json()
        assert {"dim": "Пара", "value": "TEST_PAIR"} not in b["skip"]
        assert s.post(f"{BASE_URL}/api/self/toggles/leak", json={"on": True}).status_code == 400

    def test_post_tp(self, s):
        d = s.get(f"{BASE_URL}/api/self/post-tp")
        assert d.status_code == 200
        before = d.json()
        print("post-tp keys:", list(before.keys()))
        r = s.post(f"{BASE_URL}/api/self/post-tp/apply", json={"on": True})
        assert r.status_code == 200, r.text
        print("apply on:", str(r.json())[:300])
        r2 = s.post(f"{BASE_URL}/api/self/post-tp/apply", json={"on": False})
        assert r2.status_code == 200, r2.text
