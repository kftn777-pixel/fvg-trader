"""Backend tests for position context menu actions (iter 10).

Covers DELETE /api/trades/{id}, 404 for unknown, PNG /api/trades/{id}/chart/h4,
and (at most once) POST /api/trades/{id}/notify-levels since Telegram is live.
"""
import os
import pytest
import requests
from pathlib import Path


def _load_env():
    env = Path("/app/frontend/.env")
    for line in env.read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip().rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL missing")


BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", _load_env()).rstrip("/")


@pytest.fixture(scope="session")
def client():
    s = requests.Session()
    s.headers["Content-Type"] = "application/json"
    return s


def test_chart_trades_has_seeds(client):
    r = client.get(f"{BASE_URL}/api/chart-trades/USDJPY", timeout=30)
    assert r.status_code == 200
    ids = {t["id"] for t in r.json()}
    assert {"seed-1", "seed-2", "seed-3"}.issubset(ids), ids


def test_h4_chart_png_for_seed3(client):
    r = client.get(f"{BASE_URL}/api/trades/seed-3/chart/h4", timeout=60)
    assert r.status_code == 200
    assert r.headers.get("content-type", "").startswith("image/png")
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(r.content) > 2000


def test_notify_levels_seed3_once(client):
    # Called at most once per handoff — Telegram is live.
    r = client.post(f"{BASE_URL}/api/trades/seed-3/notify-levels", timeout=60)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("ok") is True or body.get("status") in ("ok", "sent")


def test_delete_unknown_404(client):
    r = client.delete(f"{BASE_URL}/api/trades/does-not-exist-xyz", timeout=30)
    assert r.status_code == 404


# NOTE: we intentionally DO NOT delete seed-2 here — frontend playwright
# flow will exercise DELETE /api/trades/seed-2 via menu-delete.
