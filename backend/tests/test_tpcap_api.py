# TP-cap API (GET/PUT /api/tpcap) + PUT /api/settings engine merge regression. Restores range_tp_cap at the end.
import os
import requests
import pytest
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


@pytest.fixture(scope="module", autouse=True)
def restore():
    # expected baseline is both off; run with -p no:xdist (tests share DB state)
    yield
    for st in ("R-A", "R-C"):
        requests.put(f"{API}/tpcap", json={"strategy": st, "cap": None}, timeout=15)


def _eng():
    return requests.get(f"{API}/settings", timeout=15).json()["engine"]


class TestTpCapGet:
    def test_overview_shape(self):
        d = requests.get(f"{API}/tpcap", timeout=15).json()
        assert set(d["status"]) >= {"running", "done", "total", "stage"}
        assert d["caps"] == [1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
        assert set(d["current"]) == {"R-A", "R-C"}
        last = d["last"]
        assert last and "at" in last and "split_time" in last and last["pairs"] > 0
        for st in ("R-A", "R-C"):
            s = last["strategies"][st]
            assert len(s["rows"]) == 7 and s["rows"][0]["cap"] is None
            for r in s["rows"]:
                assert set(r) >= {"cap", "label", "all", "train", "test", "max_dd", "streak"}
            assert "chosen" in s and "before" in s and "why" in s


class TestTpCapPut:
    def test_set_ra_only(self):
        r = requests.put(f"{API}/tpcap", json={"strategy": "R-A", "cap": 2.5}, timeout=15)
        assert r.status_code == 200 and r.json()["current"]["R-A"] == 2.5
        assert r.json()["current"]["R-C"] is None
        e = _eng()
        assert e["range_tp_cap"]["R-A"] == 2.5 and e["range_tp_cap"]["R-C"] is None
        assert len(e["blocked"]) == 97

    def test_set_rc_independent(self):
        r = requests.put(f"{API}/tpcap", json={"strategy": "R-C", "cap": 4}, timeout=15)
        assert r.json()["current"] == {"R-A": 2.5, "R-C": 4.0}

    def test_off(self):
        r = requests.put(f"{API}/tpcap", json={"strategy": "R-A", "cap": None}, timeout=15)
        assert r.json()["current"] == {"R-A": None, "R-C": 4.0}
        requests.put(f"{API}/tpcap", json={"strategy": "R-C", "cap": None}, timeout=15)
        assert requests.get(f"{API}/tpcap", timeout=15).json()["current"] == {"R-A": None, "R-C": None}

    @pytest.mark.parametrize("body", [{"strategy": "S1", "cap": 2}, {"strategy": "R-A", "cap": 0.5},
                                      {"strategy": "R-C", "cap": 11}, {"strategy": "R-A", "cap": "x"}, {"cap": 2}])
    def test_invalid(self, body):
        assert requests.put(f"{API}/tpcap", json=body, timeout=15).status_code == 422

    def test_boundaries(self):
        for c in (1, 10):
            r = requests.put(f"{API}/tpcap", json={"strategy": "R-A", "cap": c}, timeout=15)
            assert r.status_code == 200 and r.json()["current"]["R-A"] == c
        requests.put(f"{API}/tpcap", json={"strategy": "R-A", "cap": None}, timeout=15)


class TestSettingsEngineMerge:
    def test_partial_engine_patch_keeps_keys(self):
        requests.put(f"{API}/tpcap", json={"strategy": "R-C", "cap": 3}, timeout=15)
        e0 = _eng()
        r = requests.put(f"{API}/settings", json={"engine": {"arm_bars": e0["arm_bars"]}}, timeout=15)
        assert r.status_code == 200
        e1 = _eng()
        assert e1["range_tp_cap"] == {"R-A": None, "R-C": 3.0}
        assert len(e1["blocked"]) == len(e0["blocked"]) == 97
        assert e1["enabled"] == e0["enabled"] and e1["be_at_r"] == e0["be_at_r"]
        requests.put(f"{API}/tpcap", json={"strategy": "R-C", "cap": None}, timeout=15)
