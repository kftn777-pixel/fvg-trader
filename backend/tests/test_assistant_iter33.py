# AI assistant (FAQ, SSE chat, multi-turn, sessions CRUD) — iteration 33
import json
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
STATE = {}


def sse(text, sid=None, page="/stats"):
    t0 = time.time()
    r = requests.post(f"{BASE_URL}/api/assistant/chat", json={"text": text, "session_id": sid, "page": page}, stream=True, timeout=180)
    assert r.status_code == 200
    assert "text/event-stream" in r.headers.get("content-type", "")
    events, first_chunk_at = [], None
    for block in r.iter_lines(decode_unicode=False, delimiter=b"\n\n"):
        block = block.decode("utf-8")
        if not block.strip():
            continue
        ev, data = "message", ""
        for line in block.split("\n"):
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if ev == "message" and first_chunk_at is None:
            first_chunk_at = time.time() - t0
        events.append((ev, json.loads(data) if data else {}))
    answer = "".join(d.get("t", "") for e, d in events if e == "message")
    return events, answer, first_chunk_at, time.time() - t0


# FAQ
def test_faq():
    r = requests.get(f"{BASE_URL}/api/assistant/faq")
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d["sections"], list) and d["sections"]
    assert d["items"]
    ids = set()
    for it in d["items"]:
        assert {"id", "section", "q", "a"} <= set(it)
        assert it["section"] in d["sections"]
        ids.add(it["id"])
    assert len(ids) == len(d["items"]), "FAQ ids not unique"
    print(f"FAQ sections={len(d['sections'])} items={len(d['items'])}")


# Validation
def test_chat_empty_text_422():
    r = requests.post(f"{BASE_URL}/api/assistant/chat", json={"text": ""})
    assert r.status_code == 422


# SSE stream first turn
def test_chat_stream_first():
    events, ans, ttfc, total = sse("TEST_ Что такое R в этой платформе? Ответь кратко, 2-3 предложения.")
    print(f"TTFC={ttfc} total={total} chunks={sum(1 for e,_ in events if e=='message')}")
    print(ans[:600])
    assert events[0][0] == "session" and events[0][1]["session_id"]
    assert events[-1][0] == "done"
    assert not any(e == "error" for e, _ in events), [d for e, d in events if e == "error"]
    assert len(ans) > 30
    assert any("а" <= c <= "я" for c in ans.lower()), "Answer not in Russian"
    STATE["sid"] = events[0][1]["session_id"]


# Multi-turn context
def test_chat_multi_turn():
    sid = STATE.get("sid") or pytest.skip("no sid")
    events, ans, _, total = sse("А как это пересчитать в деньги? Кратко.", sid=sid)
    print(f"total={total}\n{ans[:800]}")
    assert events[0][1]["session_id"] == sid
    assert events[-1][0] == "done"
    low = ans.lower()
    assert "риск" in low or "r" in low


# Sessions list/history
def test_sessions_and_history():
    sid = STATE.get("sid") or pytest.skip("no sid")
    r = requests.get(f"{BASE_URL}/api/assistant/sessions")
    assert r.status_code == 200
    s = next((x for x in r.json() if x["id"] == sid), None)
    assert s and s["title"].startswith("TEST_") and s["updated_at"]
    assert "_id" not in s
    h = requests.get(f"{BASE_URL}/api/assistant/sessions/{sid}").json()
    assert [m["role"] for m in h] == ["user", "assistant", "user", "assistant"]
    assert all("_id" not in m for m in h)


# Delete
def test_delete_session():
    sid = STATE.get("sid") or pytest.skip("no sid")
    r = requests.delete(f"{BASE_URL}/api/assistant/sessions/{sid}")
    assert r.status_code == 200 and r.json()["ok"]
    assert requests.get(f"{BASE_URL}/api/assistant/sessions/{sid}").json() == []
    assert all(x["id"] != sid for x in requests.get(f"{BASE_URL}/api/assistant/sessions").json())


# Unknown session history -> empty list
def test_unknown_session():
    r = requests.get(f"{BASE_URL}/api/assistant/sessions/nonexistent-xyz")
    assert r.status_code == 200 and r.json() == []
