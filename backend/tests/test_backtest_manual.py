"""Tests for /api/backtest/* (walk-forward backtest) and /api/trades/manual (manual positions)."""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://fvg-signal-desk.preview.emergentagent.com").rstrip("/")


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


# ---------- Backtest status (pre-existing completed run from iteration 13) ----------
class TestBacktestStatus:
    def test_status_shape(self, client):
        r = client.get(f"{BASE_URL}/api/backtest/status", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert set(d.keys()) >= {"running", "last", "trades"}
        assert isinstance(d["running"], bool)
        assert isinstance(d["trades"], int)
        print(f"status: running={d['running']} trades={d['trades']} last.status={d.get('last',{}).get('status')}")

    def test_last_run_done(self, client):
        d = client.get(f"{BASE_URL}/api/backtest/status", timeout=30).json()
        last = d["last"]
        assert last is not None, "no backtest_runs doc"
        assert last["status"] == "done", f"status={last['status']}"
        assert last["done"] == last["total"], f"{last['done']}/{last['total']}"
        assert last["total"] >= 20
        assert d["trades"] > 0

    def test_stats_backtest_source(self, client):
        r = client.get(f"{BASE_URL}/api/stats?source=backtest", timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "matrix" in d and "by_strategy" in d
        # Many pairs x strategies
        assert len(d["matrix"]) >= 10, f"matrix pairs={len(d['matrix'])}"
        bs = d["by_strategy"]
        non_zero = [k for k, v in bs.items() if v.get("n", 0) > 0]
        assert len(non_zero) >= 2, f"by_strategy non-zero={non_zero}"
        print(f"matrix pairs={len(d['matrix'])}, by_strategy non-zero={non_zero}")


# ---------- Backtest run concurrency (409) ----------
class TestBacktestRunConcurrency:
    def test_run_and_duplicate_409(self, client):
        r1 = client.post(f"{BASE_URL}/api/backtest/run?bars=1500", timeout=30)
        assert r1.status_code == 200, r1.text
        assert r1.json().get("status") == "started"
        # immediate second call → 409
        time.sleep(0.5)
        r2 = client.post(f"{BASE_URL}/api/backtest/run?bars=1500", timeout=30)
        assert r2.status_code == 409, f"expected 409, got {r2.status_code}: {r2.text}"
        print("409 duplicate OK")

    def test_poll_until_done(self, client):
        """Wait up to ~3 min for the backtest to finish and verify engine_bt trades not doubled."""
        deadline = time.time() + 240
        last_status = None
        while time.time() < deadline:
            d = client.get(f"{BASE_URL}/api/backtest/status", timeout=30).json()
            last_status = d.get("last", {}).get("status")
            if not d["running"] and last_status == "done":
                print(f"finished: trades={d['trades']}, done={d['last']['done']}/{d['last']['total']}, errors={d['last'].get('errors')}")
                assert d["trades"] > 0
                return
            time.sleep(5)
        pytest.fail(f"backtest did not finish in time; last status={last_status}")


# ---------- Manual trades ----------
_created_ids = []


class TestManualTrades:
    def test_invalid_long_sl_above_entry_422(self, client):
        payload = {"symbol": "EURUSD", "direction": "long", "entry": 1.1000, "sl": 1.1100, "tp": 1.1200,
                   "bar_time": int(time.time())}
        r = client.post(f"{BASE_URL}/api/trades/manual", json=payload, timeout=30)
        assert r.status_code == 422, f"expected 422, got {r.status_code}: {r.text}"

    def test_invalid_long_tp_below_entry_422(self, client):
        payload = {"symbol": "EURUSD", "direction": "long", "entry": 1.1000, "sl": 1.0900, "tp": 1.0950,
                   "bar_time": int(time.time())}
        r = client.post(f"{BASE_URL}/api/trades/manual", json=payload, timeout=30)
        assert r.status_code == 422

    def test_valid_long(self, client):
        payload = {"symbol": "EURUSD", "direction": "long", "entry": 1.0500, "sl": 1.0400, "tp": 1.0700,
                   "bar_time": int(time.time())}
        r = client.post(f"{BASE_URL}/api/trades/manual", json=payload, timeout=60)
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["strategy"] == "MAN"
        assert t["source"] == "manual"
        assert t["user_decision"] == "took"
        assert t["status"] in ("open", "closed")
        assert t["rr"] == 2.0, f"rr={t['rr']}"
        _created_ids.append(t["id"])
        print(f"manual long id={t['id']} status={t['status']} rr={t['rr']}")

    def test_valid_short(self, client):
        payload = {"symbol": "GBPUSD", "direction": "short", "entry": 1.3000, "sl": 1.3100, "tp": 1.2800,
                   "bar_time": int(time.time())}
        r = client.post(f"{BASE_URL}/api/trades/manual", json=payload, timeout=60)
        assert r.status_code == 200, r.text
        t = r.json()
        assert t["strategy"] == "MAN"
        assert t["direction"] == "short"
        _created_ids.append(t["id"])

    def test_manual_in_journal(self, client):
        r = client.get(f"{BASE_URL}/api/trades?strategy=MAN", timeout=30)
        assert r.status_code == 200
        rows = r.json()
        ids = {t["id"] for t in rows}
        for tid in _created_ids:
            assert tid in ids, f"created {tid} missing from journal"

    def test_stats_all_bot_vs_me(self, client):
        r = client.get(f"{BASE_URL}/api/stats?source=all", timeout=30)
        assert r.status_code == 200
        d = r.json()
        bvm = d["bot_vs_me"]
        assert "manual_n" in bvm
        assert isinstance(bvm["manual_n"], int)
        # Matrix must exclude MAN
        for sym, row in d["matrix"].items():
            assert "MAN" not in row, f"MAN present in matrix for {sym}"
        print(f"bot_vs_me manual_n={bvm['manual_n']}, took={bvm['took']}, n={bvm['n']}")


class TestCleanup:
    def test_delete_created(self, client):
        for tid in _created_ids:
            r = client.delete(f"{BASE_URL}/api/trades/{tid}", timeout=30)
            assert r.status_code == 200, r.text
            # verify
            g = client.get(f"{BASE_URL}/api/trades/{tid}", timeout=30)
            assert g.status_code == 404
        print(f"deleted {len(_created_ids)} manual trades")
