# Autotrade (Bybit MT5 EA bridge) v2 API + EA text protocol tests. DB state snapshot/restored via conftest.at_snapshot
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RESET = {"enabled": False, "full_auto": False, "max_open": 5, "risk_pct": 0.5, "daily_loss_pct": 3}
V2 = {"account": "555", "balance": 10000, "equity": 10010, "ver": 2, "mode": "demo", "algo": 1, "cur": "USD", "server": "Bybit-Demo"}


def state():
    return requests.get(f"{API}/autotrade/state", timeout=30).json()


def order(oid):
    return next(x for x in state()["orders"] if x["oid"] == oid)


def cfg(**kw):
    r = requests.put(f"{API}/autotrade/config", json=kw, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def poll(token, open_ord="", open_pos="", **kw):
    """EA v2 sends pending orders (open_ord) and positions (open_pos) separately."""
    return requests.get(f"{API}/ea/poll", params={"token": token, **V2, "open_ord": open_ord, "open_pos": open_pos, **kw}, timeout=30)


def report(token, **kw):
    return requests.post(f"{API}/ea/report", data={"token": token, **kw}, timeout=30)


def mk_order(sym="EURUSD"):
    return requests.post(f"{API}/autotrade/test", json={"symbol": sym}, timeout=60)


@pytest.fixture(scope="module")
def token(at_snapshot, mdb):
    # start from a clean bridge (snapshot restores everything afterwards)
    mdb.ea_orders.delete_many({})
    mdb.ea_commands.delete_many({})
    mdb.ea_state.delete_many({})
    yield state()["config"]["token"]


@pytest.fixture(autouse=True)
def clean(token, mdb):
    requests.post(f"{API}/autotrade/halt", json={"on": False}, timeout=30)
    cfg(**RESET)
    mdb.ea_orders.delete_many({})
    mdb.ea_commands.delete_many({})
    yield


# --- state/config ---
class TestConfig:
    def test_state_shape_v2(self, token):
        poll(token)
        s = state()
        assert s["config"]["enabled"] is False and isinstance(s["config"]["token"], str)
        assert s["ea"]["mode"] == "demo" and s["ea"]["currency"] == "USD" and s["ea"]["outdated"] is False and s["ea"]["online"] is True
        assert [c["key"] for c in s["checklist"]] == ["online", "demo", "placed", "removed", "semi"]
        assert all({"key", "label", "ok"} <= c.keys() for c in s["checklist"])
        assert s["checklist"][0]["ok"] and s["checklist"][1]["ok"] and not s["checklist"][2]["ok"]
        assert s["ready"] is False and isinstance(s["errors"], list)

    def test_outdated_and_real(self, token):
        poll(token, ver=1, mode="real")
        s = state()
        assert s["ea"]["outdated"] is True and s["ea"]["mode"] == "real"
        assert next(c for c in s["checklist"] if c["key"] == "demo")["ok"] is False
        poll(token)

    def test_config_validation_and_daily_flag(self, token):
        r = requests.put(f"{API}/autotrade/config", json={"risk_pct": 10}, timeout=30)
        assert r.status_code == 422
        assert cfg(daily_summary=False)["daily_summary"] is False
        assert state()["config"]["daily_summary"] is False
        assert cfg(daily_summary=True)["daily_summary"] is True


# --- test orders ---
class TestTestOrder:
    def test_works_when_disabled_and_delivered(self, token):
        r = mk_order()
        assert r.status_code == 200, r.text
        o = r.json()
        assert o["status"] == "queued" and o["sl"] < o["entry"] < o["tp"] and o["digits"] == 5
        p = poll(token).text
        assert any(l.startswith(f"ORDER|{o['oid']}|EURUSD|long|limit") for l in p.splitlines()), p
        assert order(o["oid"])["status"] == "sent"

    def test_unknown_symbol_422(self, token):
        r = mk_order("ZZZFAKE")
        assert r.status_code == 422
        assert "не найден" in r.json()["detail"]

    def test_halted_422(self, token):
        requests.post(f"{API}/autotrade/halt", json={"on": True}, timeout=30)
        assert mk_order().status_code == 422

    def test_max_open_422(self, token):
        cfg(max_open=1)
        assert mk_order().status_code == 200
        r = mk_order()
        assert r.status_code == 422 and "Макс" in r.json()["detail"]

    def test_non_test_queued_not_delivered_when_disabled(self, token, mdb):
        mdb.ea_orders.insert_one({"id": "TEST_m1", "oid": "TESTm1", "source": "main", "ref": "TEST_r", "app_symbol": "EURUSD", "symbol": "EURUSD",
                                  "direction": "long", "type": "limit", "entry": 1.1, "sl": 1.09, "tp": 1.12, "be_at": 0, "status": "queued",
                                  "created_at": "2099-01-01T00:00:00+00:00", "events": []})
        assert "TESTm1" not in poll(token).text
        cfg(enabled=True)
        assert "ORDER|TESTm1|" in poll(token).text

    def test_stale_test_order_cancelled(self, token, mdb):
        mdb.ea_orders.insert_one({"id": "TEST_s1", "oid": "TESTs1", "source": "test", "ref": "x", "app_symbol": "EURUSD", "symbol": "EURUSD",
                                  "direction": "long", "type": "limit", "entry": 1.1, "sl": 1.09, "tp": 1.12, "status": "queued",
                                  "created_at": "2020-01-01T00:00:00+00:00", "events": []})
        assert "TESTs1" not in poll(token).text
        assert order("TESTs1")["status"] == "cancelled"


# --- EA reports ---
class TestReports:
    def _sent(self, token, sym="EURUSD"):
        o = mk_order(sym).json()
        poll(token)
        return o

    def test_rejected_human_text(self, token):
        o = self._sent(token)
        report(token, oid=o["oid"], status="rejected", note="retcode_10019 No money")
        x = order(o["oid"])
        assert x["status"] == "rejected"
        assert x["events"][-1]["note"] == "недостаточно средств (маржи) (код 10019, No money)"
        assert any(e["text"] == x["events"][-1]["note"] for e in state()["errors"])

    @pytest.mark.parametrize("note,frag", [("unknown_symbol_XYZ", "символ XYZ не найден"), ("lot_too_small", "лот меньше"), ("algo_off", "Алготорговля")])
    def test_explain_notes(self, token, note, frag):
        o = self._sent(token)
        report(token, oid=o["oid"], status="rejected", note=note)
        assert frag in order(o["oid"])["events"][-1]["note"]

    def test_cancel_cmd_done_checklist(self, token):
        o = self._sent(token)
        assert report(token, oid=o["oid"], status="placed", ticket="777", price=o["entry"], lots="0.1").text == "OK"
        assert order(o["oid"])["status"] == "placed"
        requests.post(f"{API}/autotrade/cancel/{o['oid']}", timeout=30)
        p = poll(token, o["oid"] + ",").text
        cmd = [l for l in p.splitlines() if l.startswith("CMD|") and l.endswith(f"|{o['oid']}|close")]
        assert cmd, p
        report(token, oid=cmd[0].split("|")[1], status="cmd_done", note="close")
        x = order(o["oid"])
        assert x.get("cmd_done") is True
        st = {c["key"]: c["ok"] for c in state()["checklist"]}
        assert st["placed"] and st["removed"] and st["semi"] is False
        assert state()["ready"] is True

    def test_placed_limit_still_pending_stays_placed(self, token):
        """A limit still pending in the terminal (open_ord) must not become 'filled'."""
        o = self._sent(token)
        report(token, oid=o["oid"], status="placed", ticket="1", price=o["entry"])
        poll(token, o["oid"] + ",")
        assert order(o["oid"])["status"] == "placed"

    def test_placed_in_positions_becomes_filled(self, token):
        o = self._sent(token)
        report(token, oid=o["oid"], status="placed", ticket="1", price=o["entry"])
        poll(token, open_pos=o["oid"] + ",")
        assert order(o["oid"])["status"] == "filled"

    def test_v1_open_oids_compat(self, token):
        o = self._sent(token)
        report(token, oid=o["oid"], status="placed", ticket="1", price=o["entry"])
        requests.get(f"{API}/ea/poll", params={"token": token, "open_oids": o["oid"] + ","}, timeout=30)
        assert order(o["oid"])["status"] == "filled"

    def test_placed_missing_becomes_cancelled(self, token):
        o = self._sent(token)
        report(token, oid=o["oid"], status="placed", ticket="1", price=o["entry"])
        poll(token, "")
        assert order(o["oid"])["status"] == "cancelled"

    def test_filled_missing_becomes_closed(self, token):
        o = self._sent(token)
        report(token, oid=o["oid"], status="filled", ticket="1", price=o["entry"])
        poll(token, "")
        assert order(o["oid"])["status"] == "closed"

    def test_closed_profit_r_idempotent(self, token):
        o = self._sent(token)
        report(token, oid=o["oid"], status="filled", ticket="999", price=o["entry"], lots="0.2")
        ex = o["entry"] + (o["entry"] - o["sl"]) * 2
        body = dict(oid=o["oid"], status="closed", ticket="999", price=ex, lots="0.2", profit="123.45", open=o["entry"], reason="tp", deal="5001")
        report(token, **body)
        report(token, **body)
        x = order(o["oid"])
        assert x["status"] == "closed" and x["profit"] == 123.45 and x["close_reason"] == "tp"
        assert abs(x["r"] - 2.0) < 0.02

    def test_halt_closeall(self, token):
        a, b = self._sent(token), self._sent(token)
        report(token, oid=a["oid"], status="placed", ticket="1", price=a["entry"])
        report(token, oid=b["oid"], status="filled", ticket="2", price=b["entry"])
        requests.post(f"{API}/autotrade/halt", json={"on": True}, timeout=30)
        p = poll(token, open_ord=f"{a['oid']},", open_pos=f"{b['oid']},").text
        assert p.splitlines()[0].endswith("|1")
        cmd = [l for l in p.splitlines() if l.endswith("|*|closeall")]
        assert cmd, p
        report(token, oid=cmd[0].split("|")[1], status="cmd_done", note="closeall")
        xa, xb = order(a["oid"]), order(b["oid"])
        assert xa["status"] == "cancelled" and xa["events"][-1]["note"].startswith("Стоп всё")
        assert xb["status"] == "closed" and xb["events"][-1]["note"].startswith("Стоп всё")

    def test_bad_token_403(self, token):
        assert poll("bad").status_code == 403
        assert report("bad", oid="x", status="placed").status_code == 403


# --- daily summary (no Telegram send here) ---
class TestDaily:
    def test_daily_null_when_disabled_no_orders(self, token):
        assert requests.get(f"{API}/autotrade/daily", timeout=30).json()["text"] is None

    def test_daily_text_enabled(self, token, mdb):
        cfg(enabled=True)
        t = requests.get(f"{API}/autotrade/daily", timeout=30).json()["text"]
        assert t and "Автоторговля" in t and "Сделок не было" in t


# --- MQL5 download ---
class TestEA:
    def test_ea_source_bom(self, token):
        r = requests.get(f"{API}/autotrade/ea.mq5", params={"url": "https://example.com"}, timeout=30)
        assert r.status_code == 200 and r.content[:3] == b"\xef\xbb\xbf"
        t = r.content.decode("utf-8-sig")
        assert "https://example.com" in t and token in t
        assert "{{URL}}" not in t and "{{TOKEN}}" not in t and "{{HOST}}" not in t
