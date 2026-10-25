# Multi-tenant: AI assistant sessions isolated per user (1 LLM call) — iteration 34
import json
import os
import uuid

import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for line in open("/app/frontend/.env"):
        if line.startswith("REACT_APP_BACKEND_URL"):
            BASE_URL = line.split("=", 1)[1].strip().strip('"').rstrip("/")
API = f"{BASE_URL}/api"


def test_assistant_sessions_isolated():
    u = requests.Session()
    email = f"qa.ai.{uuid.uuid4().hex[:6]}@example.com"
    assert u.post(f"{API}/auth/register", json={"email": email, "password": "qapass123"}).status_code == 200
    open("/tmp/qa_created_users.txt", "a").write(email + "\n")
    r = u.post(f"{API}/assistant/chat", json={"text": "Что такое FVG? Ответь одним предложением.", "page": "/"}, stream=True, timeout=120)
    assert r.status_code == 200
    sid, text = None, ""
    ev = None
    for line in r.iter_lines(decode_unicode=True):
        if line.startswith("event:"):
            ev = line[6:].strip()
        elif line.startswith("data:"):
            d = json.loads(line[5:])
            if ev == "session":
                sid = d["session_id"]
            elif ev == "error":
                raise AssertionError(d)
            elif "t" in d:
                text += d["t"]
            ev = None if ev != "done" else ev
    print("answer:", text[:200])
    assert sid and len(text) > 10
    mine = u.get(f"{API}/assistant/sessions").json()
    assert any((s.get("id") or s.get("session_id")) == sid for s in mine)
    a = requests.Session()
    a.post(f"{API}/auth/login", json={"email": "kftn777@gmail.com", "password": "Fvg-djAsnjlSIrtm"})
    theirs = a.get(f"{API}/assistant/sessions").json()
    assert not any((s.get("id") or s.get("session_id")) == sid for s in theirs)
    h = a.get(f"{API}/assistant/sessions/{sid}")
    print("admin fetch user sid:", h.status_code, str(h.text)[:150])
    assert h.status_code == 404 or not (h.json().get("messages") if isinstance(h.json(), dict) else h.json())
