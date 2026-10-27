# Presets («Наборы настроек» / релизы) API tests — iteration 41 (test user only)
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
EMAIL, PWD = "trader.test1@example.com", "test12345"
BASE_NAME = "База"


@pytest.fixture(scope="module")
def s():
    ss = requests.Session()
    r = ss.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PWD})
    if r.status_code != 200:
        pytest.skip("login failed")
    yield ss
    # teardown: apply База, delete TEST_ releases
    items = ss.get(f"{BASE_URL}/api/presets").json()["items"]
    base = next((p for p in items if p["name"] == BASE_NAME), None)
    if base:
        ss.post(f"{BASE_URL}/api/presets/{base['id']}/apply", timeout=60)
    for p in items:
        if p["name"] != BASE_NAME:
            ss.delete(f"{BASE_URL}/api/presets/{p['id']}")


def items(s):
    return s.get(f"{BASE_URL}/api/presets").json()["items"]


def base(s):
    return next(p for p in items(s) if p["name"] == BASE_NAME)


def at_state(s):
    return s.get(f"{BASE_URL}/api/autotrade/state").json()


ST = {}


# auth / guests
@pytest.mark.parametrize("method,path", [("post", "/api/presets"), ("patch", "/api/presets/x"), ("post", "/api/presets/x/apply"),
                                         ("post", "/api/presets/x/overwrite"), ("delete", "/api/presets/x")])
def test_guest_writes_401(method, path):
    r = getattr(requests, method)(f"{BASE_URL}{path}", json={"name": "g"})
    assert r.status_code == 401, r.text


def test_list_structure_and_base_active(s):
    its = items(s)
    b = next(p for p in its if p["name"] == BASE_NAME)
    for k in ("id", "name", "created_at", "updated_at", "applied_at", "metrics", "diff_prev", "prev_name", "n_vs_current", "active"):
        assert k in b
    assert b["active"] is True and b["n_vs_current"] == 0
    assert "engine" in b["metrics"]


def test_unknown_id_404(s):
    for r in (s.patch(f"{BASE_URL}/api/presets/nope", json={"name": "x"}), s.post(f"{BASE_URL}/api/presets/nope/apply"),
              s.post(f"{BASE_URL}/api/presets/nope/overwrite"), s.delete(f"{BASE_URL}/api/presets/nope"),
              s.get(f"{BASE_URL}/api/presets/compare", params={"a": "nope", "b": "current"})):
        assert r.status_code == 404, r.text
        assert "релиз не найден" in r.json()["detail"]


def test_bad_action_422(s):
    assert s.post(f"{BASE_URL}/api/presets/{base(s)['id']}/foo").status_code in (404, 422)


def test_change_and_create_second(s):
    r = s.put(f"{BASE_URL}/api/settings", json={"engine": {"sl_buf_atr": 0.2}})
    assert r.status_code == 200, r.text
    r = s.put(f"{BASE_URL}/api/autotrade/config", json={"max_open": 7})
    assert r.status_code == 200, r.text
    b = base(s)
    assert b["active"] is False and b["n_vs_current"] == 2, b
    r = s.post(f"{BASE_URL}/api/presets", json={"name": "  TEST_wide  "}, timeout=90)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["name"] == "TEST_wide" and "settings" not in d and d["metrics"]["engine"]["n"] >= 0
    ST["p2"] = d["id"]
    its = items(s)
    assert its[0]["id"] == d["id"] and its[0]["active"] is True
    assert its[0]["prev_name"] == BASE_NAME
    keys = {x["key"]: x for x in its[0]["diff_prev"]}
    assert keys["engine.sl_buf_atr"]["from"] == 0.1 and keys["engine.sl_buf_atr"]["to"] == 0.2
    assert keys["autotrade.max_open"]["from"] == 5 and keys["autotrade.max_open"]["to"] == 7
    assert keys["engine.sl_buf_atr"]["label"].startswith("Буфер стопа")


def test_auto_name_and_trim(s):
    r = s.post(f"{BASE_URL}/api/presets", json={"name": "   "}, timeout=90)
    assert r.status_code == 200
    assert r.json()["name"].startswith("Релиз от ")
    ST["p3"] = r.json()["id"]
    r = s.post(f"{BASE_URL}/api/presets", json={"name": "TEST_" + "x" * 100}, timeout=90)
    assert r.status_code == 200 and len(r.json()["name"]) == 60
    ST["p4"] = r.json()["id"]


def test_rename(s):
    r = s.patch(f"{BASE_URL}/api/presets/{ST['p3']}", json={"name": " TEST_renamed "})
    assert r.status_code == 200 and r.json()["name"] == "TEST_renamed"
    assert next(p for p in items(s) if p["id"] == ST["p3"])["name"] == "TEST_renamed"


def test_compare(s):
    b = base(s)
    r = s.get(f"{BASE_URL}/api/presets/compare", params={"a": b["id"], "b": "current"}, timeout=60)
    assert r.status_code == 200
    d = r.json()
    assert d["b"]["name"] == "Текущие настройки" and d["a"]["name"] == BASE_NAME
    assert {x["key"] for x in d["diff"]} == {"engine.sl_buf_atr", "autotrade.max_open"}
    r = s.get(f"{BASE_URL}/api/presets/compare", params={"a": ST["p2"], "b": "current"}, timeout=60)
    assert r.json()["diff"] == []


def test_apply_base_restores_and_keeps_enabled(s):
    before = at_state(s)
    b = base(s)
    r = s.post(f"{BASE_URL}/api/presets/{b['id']}/apply", timeout=60)
    assert r.status_code == 200
    assert r.json()["changed"] == 2 and r.json()["name"] == BASE_NAME
    st = s.get(f"{BASE_URL}/api/settings").json()
    assert st["engine"]["sl_buf_atr"] == 0.1
    assert st["autotrade"]["max_open"] == 5
    after = at_state(s)
    cfg_b, cfg_a = before.get("config", before), after.get("config", after)
    for k in ("enabled", "executor"):
        if k in cfg_b:
            assert cfg_a.get(k) == cfg_b.get(k), k
    its = items(s)
    assert next(p for p in its if p["id"] == b["id"])["active"] is True
    assert next(p for p in its if p["id"] == b["id"])["applied_at"]
    p2 = next(p for p in its if p["id"] == ST["p2"])
    assert p2["active"] is False and p2["n_vs_current"] == 2


def test_apply_p2_then_overwrite(s):
    r = s.post(f"{BASE_URL}/api/presets/{ST['p2']}/apply", timeout=60)
    assert r.status_code == 200 and r.json()["changed"] == 2
    assert s.get(f"{BASE_URL}/api/settings").json()["engine"]["sl_buf_atr"] == 0.2
    s.put(f"{BASE_URL}/api/settings", json={"engine": {"be_at_r": 1.5}})
    r = s.post(f"{BASE_URL}/api/presets/{ST['p2']}/overwrite", timeout=90)
    assert r.status_code == 200 and r.json()["updated_at"]
    p2 = next(p for p in items(s) if p["id"] == ST["p2"])
    assert p2["active"] is True and p2["updated_at"]
    assert any(x["key"] == "engine.be_at_r" for x in p2["diff_prev"])


def test_isolation_other_user(s):
    o = requests.Session()
    em = f"test_iso_{uuid.uuid4().hex[:8]}@example.com"
    r = o.post(f"{BASE_URL}/api/auth/register", json={"email": em, "password": "test12345", "name": "TEST iso"})
    assert r.status_code in (200, 201), r.text
    assert o.get(f"{BASE_URL}/api/presets").json()["items"] == []
    assert o.post(f"{BASE_URL}/api/presets/{ST['p2']}/apply").status_code == 404
    assert o.delete(f"{BASE_URL}/api/presets/{ST['p2']}").status_code == 404


def test_delete_and_restore(s):
    b = base(s)
    assert s.post(f"{BASE_URL}/api/presets/{b['id']}/apply", timeout=60).status_code == 200
    for k in ("p2", "p3", "p4"):
        assert s.delete(f"{BASE_URL}/api/presets/{ST[k]}").status_code == 200
    its = items(s)
    assert [p["name"] for p in its] == [BASE_NAME] and its[0]["active"] is True
    st = s.get(f"{BASE_URL}/api/settings").json()
    assert st["engine"]["sl_buf_atr"] == 0.1 and st["engine"]["be_at_r"] == 1.0 and st["autotrade"]["max_open"] == 5
