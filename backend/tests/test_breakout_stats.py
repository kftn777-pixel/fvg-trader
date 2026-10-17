# Breakout stats / trade-simulation / rebuild / FVG chart tests (iteration 16)
import os
import time
import urllib.parse
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
S = requests.Session()
AGG_KEYS = ("n", "fvg", "scen_n", "scen_hit", "scen_fail", "scen_rate", "trades", "tp", "sl", "tp_rate", "open", "r")


def q(i):
    return urllib.parse.quote(i, safe="")


@pytest.fixture(scope="module")
def events():
    r = S.get(f"{BASE_URL}/api/breakouts", params={"limit": 500}, timeout=60)
    assert r.status_code == 200
    return r.json()


def _check_agg(a):
    for k in AGG_KEYS:
        assert k in a, k
    assert a["tp"] + a["sl"] <= a["trades"]
    assert a["scen_hit"] + a["scen_fail"] <= a["scen_n"]
    assert a["fvg"] <= a["n"]
    hf = a["scen_hit"] + a["scen_fail"]
    if hf:
        assert abs(a["scen_rate"] - round(a["scen_hit"] / hf * 100, 1)) < 0.11
    if a["trades"]:
        assert abs(a["tp_rate"] - round(a["tp"] / a["trades"] * 100, 1)) < 0.11
    assert isinstance(a["r"], dict) and "total_r" in a["r"]


# Stats endpoint
class TestStats:
    @pytest.mark.parametrize("src", ["all", "history", "live"])
    def test_stats_structure(self, src):
        r = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": src}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("total", "by_kind", "entered", "by_symbol", "since"):
            assert k in d
        _check_agg(d["total"])
        _check_agg(d["entered"])
        for k in ("continuation", "false_break"):
            _check_agg(d["by_kind"][k])
        assert d["by_kind"]["continuation"]["n"] + d["by_kind"]["false_break"]["n"] == d["total"]["n"]
        assert sum(x["n"] for x in d["by_symbol"]) == d["total"]["n"]
        assert sum(x["trades"] for x in d["by_symbol"]) == d["total"]["trades"]
        for row in d["by_symbol"]:
            assert "symbol" in row and "name" in row
            _check_agg(row)
        ns = [x["n"] for x in d["by_symbol"]]
        assert ns == sorted(ns, reverse=True)
        print(src, d["total"]["n"], d["total"]["trades"], d["total"]["tp_rate"], d["total"]["scen_rate"], d["total"]["r"])

    def test_all_eq_history_plus_live(self):
        a = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "all"}).json()["total"]
        h = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "history"}).json()["total"]
        lv = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "live"}).json()["total"]
        assert a["n"] == h["n"] + lv["n"]
        assert a["trades"] == h["trades"] + lv["trades"]
        assert h["n"] > 100

    def test_invalid_source(self):
        r = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "zzz"}, timeout=30)
        assert r.status_code == 422


# Trade simulation fields on events
class TestTrades:
    def test_trade_geometry(self, events):
        trs = [e for e in events if e.get("trade")]
        assert trs, "no trades"
        bad = []
        for e in trs:
            t = e["trade"]
            for k in ("direction", "entry", "sl", "sl_label", "tp", "rr", "status", "result_r"):
                assert k in t, (e["id"], k)
            assert t["status"] in ("open", "tp", "sl", "timeout", "no_target", "no_stop")
            assert e.get("fvg"), e["id"]
            assert t["direction"] == ("long" if e["fvg"]["dir"] == "bull" else "short")
            if t["rr"]:
                assert "tp_label" in t and t["tp_label"] in ("W FVG", "D FVG")
                ok = t["sl"] < t["entry"] < t["tp"] if t["direction"] == "long" else t["tp"] < t["entry"] < t["sl"]
                if not ok:
                    bad.append(e["id"])
                exp = round(abs(t["tp"] - t["entry"]) / abs(t["entry"] - t["sl"]), 2)
                assert abs(exp - t["rr"]) < 0.011, e["id"]
            if t["status"] == "sl":
                assert t["result_r"] == -1.0
            if t["status"] == "tp":
                assert t["result_r"] == t["rr"]
            if t["status"] in ("tp", "sl", "timeout"):
                assert t["exit_t"] and t["exit_t"] > t["entry_t"]
                assert t["entry_t"] >= e["fvg"]["confirmed_t"]
            if t["status"] == "open":
                assert t["result_r"] is None
        assert not bad, bad
        print("trades:", len(trs), {s: sum(1 for e in trs if e["trade"]["status"] == s) for s in ("open", "tp", "sl", "timeout", "no_target", "no_stop")})

    def test_scen_fields(self, events):
        for e in events:
            sc = e.get("scen")
            assert sc is not None, e["id"]
            assert "r" in sc and "result" in sc
            assert sc["result"] in (None, "hit", "fail", "none")
            assert sc["r"] > 0

    def test_fvg_after_breakout(self, events):
        for e in events:
            if e.get("fvg"):
                assert e["fvg"]["confirmed_t"] > e["bar_t"]
                assert e["fvg"]["bottom"] < e["fvg"]["top"]
                assert e["status"] == "confirmed"


# FVG chart with trade lines
class TestChart:
    def test_fvg_chart_png(self, events):
        e = next((x for x in events if (x.get("trade") or {}).get("rr")), None)
        assert e
        r = S.get(f"{BASE_URL}/api/breakouts/{q(e['id'])}/chart.png", params={"stage": "fvg"}, timeout=120)
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"
        with open("/app/backend/tests/bo_fvg.png", "wb") as f:
            f.write(r.content)
        print("chart id:", e["id"], e["trade"])

    def test_fvg_chart_latest(self, events):
        e = next((x for x in events if (x.get("trade") or {}).get("rr") and x["trade"]["status"] == "open"), None) \
            or next((x for x in events if (x.get("trade") or {}).get("rr")), None)
        r = S.get(f"{BASE_URL}/api/breakouts/{q(e['id'])}/chart.png", params={"stage": "fvg"}, timeout=120)
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
        with open("/app/backend/tests/bo_fvg2.png", "wb") as f:
            f.write(r.content)
        print("chart2 id:", e["id"], e["trade"])


# Rebuild (run once, ~90s)
class TestRebuild:
    def test_rebuild_409_progress(self):
        before = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "history"}).json()["total"]
        r = S.post(f"{BASE_URL}/api/breakouts/rebuild", params={"bars": 1500}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "started"
        r2 = S.post(f"{BASE_URL}/api/breakouts/rebuild", params={"bars": 1500}, timeout=30)
        assert r2.status_code == 409
        st = S.get(f"{BASE_URL}/api/breakouts/status").json()
        assert st["rebuilding"] is True and "rb_done" in st and "rb_total" in st
        seen = []
        for _ in range(100):
            st = S.get(f"{BASE_URL}/api/breakouts/status").json()
            seen.append(st.get("rb_done"))
            if not st["rebuilding"]:
                break
            time.sleep(3)
        assert st["rebuilding"] is False
        assert st["rb_done"] == st["rb_total"] == 48
        after = S.get(f"{BASE_URL}/api/breakouts/stats", params={"source": "history"}).json()["total"]
        print("before", before["n"], before["trades"], "after", after["n"], after["trades"], "progress", seen[:5], seen[-3:])
        assert after["n"] > 100

    def test_rebuild_bars_validation(self):
        r = S.post(f"{BASE_URL}/api/breakouts/rebuild", params={"bars": 50}, timeout=30)
        assert r.status_code == 422
