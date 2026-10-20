# Data sync between installs: key, remote manifest/data, remote-check guards, file export/preview/apply/restore (merge, never delete)
import copy
import gzip
import io
import os
import pytest
import requests
from bson import json_util, ObjectId

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def snap(mdb, at_snapshot):
    s = mdb.settings.find_one({"_id": "main"})
    counts = {c: mdb[c].count_documents({}) for c in ("trades", "breakouts", "ea_orders")}
    log_ids = {d["_id"] for d in mdb.sync_log.find({}, {"_id": 1})}
    yield {"settings": s, "counts": counts}
    # cleanup: logs/blobs created by tests, key off, settings exact
    mdb.sync_log.delete_many({"_id": {"$nin": list(log_ids)}})
    mdb.sync_blobs.delete_many({})
    mdb.trades.delete_many({"key": {"$regex": "^TEST_SYNC"}})
    mdb.settings.replace_one({"_id": "main"}, {**s, "sync_key": ""})


def key_on():
    return requests.post(f"{API}/sync/key", timeout=30).json()["key"]


class TestKey:
    def test_key_create_delete(self, snap):
        k = key_on()
        assert isinstance(k, str) and len(k) > 20
        k2 = key_on()
        assert k2 != k
        assert requests.delete(f"{API}/sync/key", timeout=30).json()["key"] == ""

    def test_manifest_auth(self, snap):
        assert requests.get(f"{API}/sync/remote/manifest", timeout=30).status_code == 403
        k = key_on()
        assert requests.get(f"{API}/sync/remote/manifest", headers={"X-Sync-Key": "wrong"}, timeout=30).status_code == 403
        r = requests.get(f"{API}/sync/remote/manifest", headers={"X-Sync-Key": k}, timeout=60)
        assert r.status_code == 200
        m = r.json()
        assert [s["key"] for s in m["sections"]] == ["settings", "trades", "breakouts", "rules", "vision", "autotrade"]
        for s in m["sections"]:
            assert {"n", "unit", "size", "parts"} <= s.keys()
            assert all({"col", "n", "pages"} <= p.keys() for p in s["parts"])
        assert m["install_id"] and "trades" in m["fingerprint"]
        tr = next(s for s in m["sections"] if s["key"] == "trades")
        assert tr["parts"][0]["pages"] == -(-tr["n"] // 1000)

    def test_remote_data(self, snap):
        k = key_on()
        h = {"X-Sync-Key": k}
        r = requests.get(f"{API}/sync/remote/data", params={"col": "trades", "page": 0}, headers=h, timeout=120)
        assert r.status_code == 200 and r.headers.get("X-Install-Id")
        raw = r.content
        docs = json_util.loads((gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode())
        assert isinstance(docs, list) and 0 < len(docs) <= 1000
        vr = requests.get(f"{API}/sync/remote/data", params={"col": "vision_models", "page": 0}, headers=h, timeout=120)
        assert vr.status_code == 200
        raw = vr.content
        assert len(json_util.loads((gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode())) <= 4
        assert requests.get(f"{API}/sync/remote/data", params={"col": "users"}, headers=h, timeout=30).status_code == 400
        assert requests.get(f"{API}/sync/remote/data", params={"col": "trades"}, timeout=30).status_code == 403


class TestRemoteGuards:
    def test_self_url(self, snap):
        k = key_on()
        r = requests.post(f"{API}/sync/remote-check", json={"url": BASE_URL, "key": k}, timeout=60)
        assert r.status_code == 400 and "это адрес этой же установки" in r.json()["detail"]
        r = requests.post(f"{API}/sync/pull", json={"url": BASE_URL, "key": k, "col": "trades", "page": 0}, timeout=60)
        assert r.status_code == 400 and "этой же установки" in r.json()["detail"]

    def test_wrong_key(self, snap):
        key_on()
        r = requests.post(f"{API}/sync/remote-check", json={"url": BASE_URL, "key": "nope"}, timeout=60)
        assert r.status_code == 400 and "ключ" in r.json()["detail"]

    def test_unreachable(self, snap):
        r = requests.post(f"{API}/sync/remote-check", json={"url": "https://no-such-host-fvg-xyz.invalid", "key": "x"}, timeout=60)
        assert r.status_code == 400 and "не удалось подключиться" in r.json()["detail"]


def unpack(raw):
    return json_util.loads((gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode())


def upload(bundle):
    raw = gzip.compress(json_util.dumps(bundle).encode())
    return requests.post(f"{API}/sync/preview", files={"file": ("b.json.gz", io.BytesIO(raw), "application/gzip")}, timeout=120)


class TestFile:
    def test_export_apply_restore(self, snap, mdb):
        r = requests.get(f"{API}/sync/export", params={"sections": "trades,autotrade,settings"}, timeout=180)
        assert r.status_code == 200
        b = unpack(r.content)
        assert b["version"] == 2 and sorted(b["sections"]) == ["autotrade", "settings", "trades"]
        assert set(b["parts"]) == {"@settings", "trades", "@autotrade", "ea_orders"}
        at = b["parts"]["@autotrade"][0]
        assert not {"token", "enabled", "full_auto", "halted"} & set(at)
        st = b["parts"]["@settings"][0]
        assert not {"sync_key", "install_id", "telegram", "oanda", "autotrade"} & set(st)
        assert len(b["parts"]["trades"]) == mdb.trades.count_documents({"source": {"$nin": ["live", "demo"]}})
        # modify bundle
        base = b["parts"]["trades"][0]
        new = []
        for i in range(2):
            t = copy.deepcopy(base)
            t.update({"_id": ObjectId(), "id": f"TEST_SYNC_id{i}", "key": f"TEST_SYNC_key{i}"})
            new.append(t)
        dupkey = copy.deepcopy(b["parts"]["trades"][1])
        dupkey.update({"_id": ObjectId(), "user_note": "TEST_SYNC_note"})
        b["parts"]["trades"] += new + [dupkey]
        foreign = {"_id": ObjectId(), "id": "TEST_SYNC_fo", "oid": "TESTSYNCfo", "source": "main", "ref": "TEST_SYNC_ref", "app_symbol": "EURUSD",
                   "symbol": "EURUSD", "direction": "long", "type": "limit", "entry": 1.1, "sl": 1.09, "tp": 1.12, "be_at": 0, "status": "queued",
                   "created_at": "2099-01-01T00:00:00+00:00", "events": []}
        b["parts"]["ea_orders"].append(foreign)
        old_lcb = st.get("limit_cancel_bars")
        st["limit_cancel_bars"] = (old_lcb or 5) + 7
        at["token"] = "HACKED"
        at["enabled"] = True
        open_before = requests.get(f"{API}/autotrade/state", timeout=30).json()["open"]
        tok = snap["settings"]["autotrade"]["token"]
        # preview
        pv = upload(b)
        assert pv.status_code == 200, pv.text
        secs = {s["key"]: s for s in pv.json()["sections"]}
        assert secs["trades"]["new"] in (2, 3)  # bundle has original + key-dup of same DB doc
        assert secs["settings"]["unit"] == "параметров"
        # apply
        ap = requests.post(f"{API}/sync/apply", json={"sections": ["trades", "autotrade", "settings"]}, timeout=180)
        assert ap.status_code == 200, ap.text
        tot = ap.json()["totals"]
        assert tot["trades"]["added"] == 2 and tot["trades"]["updated"] >= 1, tot
        assert tot["settings"]["updated"] == 1
        assert tot["autotrade"]["added"] == 1, tot
        assert mdb.trades.count_documents({}) == snap["counts"]["trades"] + 2
        assert mdb.trades.find_one({"key": dupkey["key"]})["user_note"] == "TEST_SYNC_note"
        s2 = mdb.settings.find_one({"_id": "main"})
        assert s2["limit_cancel_bars"] == st["limit_cancel_bars"]
        assert s2["autotrade"]["token"] == tok and s2["autotrade"]["enabled"] == snap["settings"]["autotrade"]["enabled"]
        fo = mdb.ea_orders.find_one({"oid": "TESTSYNCfo"})
        assert fo["foreign"] is True and fo["status"] == "synced"
        assert requests.get(f"{API}/autotrade/state", timeout=30).json()["open"] == open_before
        # restore
        rs = requests.post(f"{API}/sync/restore", timeout=180)
        assert rs.status_code == 200, rs.text
        assert mdb.trades.count_documents({}) == snap["counts"]["trades"]
        assert mdb.ea_orders.count_documents({}) == snap["counts"]["ea_orders"]
        assert mdb.ea_orders.find_one({"oid": "TESTSYNCfo"}) is None
        assert mdb.settings.find_one({"_id": "main"}).get("limit_cancel_bars") == snap["settings"].get("limit_cancel_bars")
        assert mdb.trades.find_one({"key": dupkey["key"]}).get("user_note") == mdb.trades.find_one({"key": dupkey["key"]}).get("user_note")
        log = requests.get(f"{API}/sync/status", timeout=30).json()["log"]
        assert log[0]["action"] == "restore" and log[1]["action"] == "import"

    def test_legacy_v1_preview(self, snap, mdb):
        b = {"version": 1, "at": "2025-01-01", "settings": {"limit_cancel_bars": 3, "vision_thr": 0.5}, "trades": [], "breakouts": [],
             "collections": {"improvements": []}}
        r = upload(b)
        assert r.status_code == 200, r.text
        assert [s["key"] for s in r.json()["sections"]] == ["settings", "trades", "breakouts", "rules", "vision"]
        mdb.sync_blobs.delete_many({"kind": "pending"})

    def test_bad_file_and_empty_sections(self, snap):
        r = requests.post(f"{API}/sync/preview", files={"file": ("x", io.BytesIO(b"garbage"), "application/gzip")}, timeout=30)
        assert r.status_code == 400
        assert requests.get(f"{API}/sync/export", params={"sections": "nope"}, timeout=30).status_code == 400
