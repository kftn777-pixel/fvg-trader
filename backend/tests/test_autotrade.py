# Autotrade (Bybit MT5 EA bridge) API + EA text protocol tests
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RESET = {"enabled": False, "full_auto": False, "max_open": 5, "risk_pct": 0.5, "daily_loss_pct": 3}


def state():
    return requests.get(f"{API}/autotrade/state", timeout=30).json()


def cfg(**kw):
    r = requests.put(f"{API}/autotrade/config", json=kw, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def poll(token, open_oids=None):
    p = {"token": token, "account": "1", "balance": 1000, "equity": 1000}
    if open_oids is not None:
        p["open_oids"] = open_oids
    r = requests.get(f"{API}/ea/poll", params=p, timeout=30)
    return r


def report(token, **kw):
    return requests.post(f"{API}/ea/report", data={"token": token, **kw}, timeout=30)


def drain(token, live=""):
    """Flush pending orders/commands and close anything active."""
    poll(token, live)


@pytest.fixture(scope="module")
def token():
    s = state()
    yield s["config"]["token"]
    requests.post(f"{API}/autotrade/halt", json={"on": False}, timeout=30)
    cfg(**RESET)


@pytest.fixture(autouse=True)
def clean(token):
    # close/flush any active orders from prior tests
    requests.post(f"{API}/autotrade/halt", json={"on": False}, timeout=30)
    cfg(**RESET)
    for o in state()["orders"]:
        if o["status"] in ("queued", "sent", "placed", "filled") and o.get("oid"):
            requests.post(f"{API}/autotrade/cancel/{o['oid']}", timeout=30)
            if o["status"] == "sent":  # simulated EA acks so it stops counting as active
                report(token, oid=o["oid"], status="cancelled")
    drain(token)
    yield


# --- state/config ---
class TestConfig:
    def test_state_shape(self, token):
        s = state()
        c = s["config"]
        assert c["enabled"] is False and c["full_auto"] is False
        assert c["risk_pct"] == 0.5 and c["max_open"] == 5 and c["daily_loss_pct"] == 3
        assert isinstance(c["token"], str) and len(c["token"]) > 10
        assert "online" in s["ea"] and isinstance(s["orders"], list) and isinstance(s["open"], int)

    def test_config_persist_and_validation(self, token):
        cfg(enabled=True, risk_pct=1.0)
        s = state()["config"]
        assert s["enabled"] is True and s["risk_pct"] == 1.0
        r = requests.put(f"{API}/autotrade/config", json={"risk_pct": 10}, timeout=30)
        assert r.status_code == 422
        assert state()["config"]["risk_pct"] == 1.0


# --- test order + EA protocol ---
class TestProtocol:
    def test_test_order_disabled_422(self, token):
        r = requests.post(f"{API}/autotrade/test", json={"symbol": "EURUSD"}, timeout=60)
        assert r.status_code == 422

    def test_full_lifecycle(self, token):
        cfg(enabled=True)
        r = requests.post(f"{API}/autotrade/test", json={"symbol": "EURUSD"}, timeout=60)
        assert r.status_code == 200, r.text
        o = r.json()
        oid = o["oid"]
        assert o["direction"] == "long" and o["type"] == "limit" and o["status"] == "queued"
        assert o["sl"] < o["entry"] < o["tp"]
        # bad token
        assert poll("bad").status_code == 403
        # poll -> CFG + ORDER
        p = poll(token)
        assert p.status_code == 200
        lines = p.text.strip().split("\n")
        assert lines[0] == "CFG|0.5|5|3.0|0", lines[0]
        order_lines = [l for l in lines if l.startswith("ORDER|")]
        assert any(l.split("|")[1] == oid for l in order_lines)
        ol = [l for l in order_lines if l.split("|")[1] == oid][0].split("|")
        assert ol[2] == "EURUSD" and ol[3] == "long" and ol[4] == "limit"
        assert abs(float(ol[5]) - o["entry"]) / o["entry"] < 1e-6
        so = [x for x in state()["orders"] if x["oid"] == oid][0]
        assert so["status"] == "sent"
        # second poll: ORDER not resent
        assert oid not in poll(token).text
        # report placed
        rr = report(token, oid=oid, status="placed", ticket="123", price=str(o["entry"]), lots="0.05")
        assert rr.status_code == 200 and rr.text == "OK"
        so = [x for x in state()["orders"] if x["oid"] == oid][0]
        assert so["status"] == "placed" and so["ticket"] == "123" and so["lots"] == 0.05
        assert report("bad", oid=oid, status="placed").status_code == 403
        # poll with open_oids -> filled
        poll(token, oid)
        so = [x for x in state()["orders"] if x["oid"] == oid][0]
        assert so["status"] == "filled"
        # cancel -> CMD close
        assert requests.post(f"{API}/autotrade/cancel/{oid}", timeout=30).status_code == 200
        p = poll(token, oid).text
        cmd = [l for l in p.split("\n") if l.startswith("CMD|") and l.endswith(f"|{oid}|close")]
        assert cmd, p
        cmdid = cmd[0].split("|")[1]
        assert report(token, oid=cmdid, status="cmd_done").text == "OK"
        # poll without open_oids -> closed
        poll(token, "")
        so = [x for x in state()["orders"] if x["oid"] == oid][0]
        assert so["status"] == "closed"

    def test_cancel_unknown_404(self, token):
        assert requests.post(f"{API}/autotrade/cancel/nonexistent", timeout=30).status_code == 404


# --- halt ---
class TestHalt:
    def test_halt_and_resume(self, token):
        cfg(enabled=True)
        r = requests.post(f"{API}/autotrade/halt", json={"on": True}, timeout=30)
        assert r.status_code == 200 and r.json()["halted"] is True
        p = poll(token).text
        assert p.split("\n")[0].endswith("|1")
        assert any(l.startswith("CMD|") and l.endswith("|*|closeall") for l in p.split("\n"))
        # test order while halted -> 422
        assert requests.post(f"{API}/autotrade/test", json={"symbol": "EURUSD"}, timeout=60).status_code == 422
        r = requests.post(f"{API}/autotrade/halt", json={"on": False}, timeout=30)
        assert r.json()["halted"] is False
        assert poll(token).text.split("\n")[0].endswith("|0")

    def test_halt_blocks_order_lines(self, token):
        cfg(enabled=True)
        o = requests.post(f"{API}/autotrade/test", json={"symbol": "EURUSD"}, timeout=60).json()
        requests.post(f"{API}/autotrade/halt", json={"on": True}, timeout=30)
        p = poll(token).text
        assert "ORDER|" not in p
        so = [x for x in state()["orders"] if x["oid"] == o["oid"]][0]
        assert so["status"] == "cancelled"


# --- max_open ---
class TestMaxOpen:
    def test_max_open_limit(self, token):
        cfg(enabled=True, max_open=1)
        r1 = requests.post(f"{API}/autotrade/test", json={"symbol": "EURUSD"}, timeout=60)
        assert r1.status_code == 200
        r2 = requests.post(f"{API}/autotrade/test", json={"symbol": "EURUSD"}, timeout=60)
        assert r2.status_code == 422
        assert state()["open"] == 1


# --- MQL5 download ---
class TestEA:
    def test_ea_source(self, token):
        r = requests.get(f"{API}/autotrade/ea.mq5", params={"url": "https://example.com"}, timeout=30)
        assert r.status_code == 200
        t = r.text
        assert "InpUrl" in t and "InpToken" in t
        assert "https://example.com" in t and token in t
        assert "{{URL}}" not in t and "{{TOKEN}}" not in t and "{{HOST}}" not in t


# --- decision hook ---
class TestHooks:
    def test_took_queues_main(self, token):
        trades = requests.get(f"{API}/trades", timeout=60).json()
        cand = [t for t in trades if t.get("status") in ("pending", "open") and t.get("sl") and t.get("tp")]
        if not cand:
            pytest.skip("no pending/open trade")
        t = cand[0]
        orig = {"user_decision": t.get("user_decision"), "user_note": t.get("user_note")}
        cfg(enabled=True)
        try:
            r = requests.patch(f"{API}/trades/{t['id']}/decision", json={"user_decision": "took"}, timeout=30)
            assert r.status_code == 200, r.text
            o = [x for x in state()["orders"] if x.get("source") == "main" and x.get("ref") == t["id"]]
            assert o, "main order not queued"
            assert o[0]["type"] == ("limit" if t["status"] == "pending" else "market")
            assert o[0]["direction"] == t["direction"]
        finally:
            body = {k: v for k, v in orig.items() if v is not None} or {"user_decision": None}
            requests.patch(f"{API}/trades/{t['id']}/decision", json=body, timeout=30)
