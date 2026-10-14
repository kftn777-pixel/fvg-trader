"""Tests for new features: cron daily-report, telegram webhook update, daily preview/send."""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else "https://fvg-signal-desk.preview.emergentagent.com"
CRON_SECRET = "99DSXOV140jvxhei6NiSKFhXT4QOb5aY1AntPO8_PUE"
TG_SECRET = "c677958c173a506b3f101fb1ac92207e"


@pytest.fixture
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


# ---------------- Cron daily-report ----------------

class TestCronDailyReport:
    def test_missing_auth(self, client):
        r = client.post(f"{BASE_URL}/api/cron/daily-report", json={})
        assert r.status_code == 401

    def test_wrong_auth(self, client):
        r = client.post(f"{BASE_URL}/api/cron/daily-report", json={},
                        headers={"Authorization": "Bearer wrong"})
        assert r.status_code == 401

    def test_accepted_and_duplicate(self, client):
        wid = f"test-{uuid.uuid4()}"
        headers = {"Authorization": f"Bearer {CRON_SECRET}", "X-Webhook-Id": wid}
        r1 = client.post(f"{BASE_URL}/api/cron/daily-report", json={}, headers=headers)
        assert r1.status_code == 200
        assert r1.json()["status"] == "accepted"
        r2 = client.post(f"{BASE_URL}/api/cron/daily-report", json={}, headers=headers)
        assert r2.status_code == 200
        assert r2.json()["status"] == "duplicate"

    def test_invalid_json(self, client):
        r = requests.post(f"{BASE_URL}/api/cron/daily-report",
                          data="not-json",
                          headers={"Authorization": f"Bearer {CRON_SECRET}", "Content-Type": "application/json"})
        assert r.status_code == 400


# ---------------- Daily report preview / send ----------------

class TestDailyReport:
    def test_preview(self, client):
        r = client.get(f"{BASE_URL}/api/report/daily/preview")
        assert r.status_code == 200
        data = r.json()
        assert "text" in data
        assert "Сводка дня" in data["text"]
        assert "Итог дня" in data["text"]
        assert "Открытые сделки" in data["text"]
        assert "Риск по валютам" in data["text"]
        for k in ("total_r", "closed", "active", "exposure"):
            assert k in data

    def test_send_without_chat(self, client):
        r = client.post(f"{BASE_URL}/api/report/daily/send")
        assert r.status_code == 200
        data = r.json()
        assert data["sent"] is False


# ---------------- Telegram update webhook ----------------

class TestTelegramUpdate:
    def test_missing_secret(self, client):
        r = client.post(f"{BASE_URL}/api/telegram/update", json={})
        assert r.status_code == 401

    def test_wrong_secret(self, client):
        r = client.post(f"{BASE_URL}/api/telegram/update", json={},
                        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"})
        assert r.status_code == 401

    def _create_demo_trade(self, client):
        r = client.post(f"{BASE_URL}/api/demo/signal", json={"symbol": "EURUSD", "strategy": "S1"})
        assert r.status_code == 200
        return r.json()["trade_id"]

    def test_callback_took(self, client):
        tid = self._create_demo_trade(client)
        import time
        payload = {
            "update_id": 123456,
            "callback_query": {
                "id": "cbid-test-1",
                "data": f"d:took:{tid}",
                "from": {"id": 999000111, "first_name": "Tester"},
                "message": {
                    "message_id": 1,
                    "chat": {"id": 999000111, "type": "private", "first_name": "Tester", "username": "tester_fake"},
                },
            },
        }
        r = client.post(f"{BASE_URL}/api/telegram/update", json=payload,
                        headers={"X-Telegram-Bot-Api-Secret-Token": TG_SECRET})
        assert r.status_code == 200
        assert r.json()["ok"] is True
        time.sleep(2)  # background task
        t = client.get(f"{BASE_URL}/api/trades/{tid}").json()
        assert t["user_decision"] == "took"
        assert t.get("decided_via") == "telegram"

    def test_callback_skipped_and_chat_stored(self, client):
        tid = self._create_demo_trade(client)
        import time
        payload = {
            "update_id": 123457,
            "callback_query": {
                "id": "cbid-test-2",
                "data": f"d:skipped:{tid}",
                "from": {"id": 999000111, "first_name": "Tester"},
                "message": {
                    "message_id": 2,
                    "chat": {"id": 999000111, "type": "private", "first_name": "Tester", "username": "tester_fake"},
                },
            },
        }
        r = client.post(f"{BASE_URL}/api/telegram/update", json=payload,
                        headers={"X-Telegram-Bot-Api-Secret-Token": TG_SECRET})
        assert r.status_code == 200
        time.sleep(2)
        t = client.get(f"{BASE_URL}/api/trades/{tid}").json()
        assert t["user_decision"] == "skipped"

        # chat should be stored and visible via detect-chat
        d = client.get(f"{BASE_URL}/api/telegram/detect-chat").json()
        ids = [c["id"] for c in d.get("chats", [])]
        assert 999000111 in ids


# ---------------- Telegram webhook info / set ----------------

class TestTelegramWebhook:
    def test_webhook_info(self, client):
        r = client.get(f"{BASE_URL}/api/telegram/webhook-info")
        assert r.status_code == 200
        data = r.json()
        assert "url" in data
        assert "pending" in data

    def test_set_webhook_non_https(self, client):
        r = client.post(f"{BASE_URL}/api/telegram/set-webhook", json={"base_url": "http://example.com"})
        assert r.status_code == 422


# ---------------- Regression: demo signal still works ----------------

class TestRegression:
    def test_demo_signal(self, client):
        r = client.post(f"{BASE_URL}/api/demo/signal", json={"symbol": "EURUSD", "strategy": "S2"})
        assert r.status_code == 200
        assert "trade_id" in r.json()

    def test_trades_list(self, client):
        r = client.get(f"{BASE_URL}/api/trades")
        assert r.status_code == 200
        assert isinstance(r.json(), list)
