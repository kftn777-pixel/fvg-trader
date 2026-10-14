"""Tests for PATCH /api/trades/{id}/levels (TradingView-style drag of SL/TP)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://fvg-signal-desk.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def seed3_initial():
    r = requests.get(f"{API}/trades/seed-3")
    assert r.status_code == 200, r.text
    return r.json()


def test_seed3_is_open_short(seed3_initial):
    assert seed3_initial["status"] == "open"
    assert seed3_initial["direction"] == "short"
    assert seed3_initial["entry"] == 158.4
    # sl_initial already recorded from prior iterations – should remain across edits
    assert "sl_initial" in seed3_initial


def test_short_sl_below_entry_rejected():
    # short requires sl > entry; 158.0 < 158.4 => 422
    r = requests.patch(f"{API}/trades/seed-3/levels", json={"sl": 158.0})
    assert r.status_code == 422
    assert "стоп" in r.json().get("detail", "").lower()


def test_short_tp_above_entry_rejected():
    # short requires tp < entry; 158.9 > 158.4 => 422
    r = requests.patch(f"{API}/trades/seed-3/levels", json={"tp": 158.9})
    assert r.status_code == 422
    assert "тейк" in r.json().get("detail", "").lower()


def test_short_valid_sl_update_recalculates_rr_and_preserves_sl_initial(seed3_initial):
    original_sl_initial = seed3_initial["sl_initial"]
    original_tp = seed3_initial["tp"]
    r = requests.patch(f"{API}/trades/seed-3/levels", json={"sl": 159.3})
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["sl"] == 159.3
    # sl_initial MUST remain the first original stop
    assert updated["sl_initial"] == original_sl_initial
    # rr recalculated
    expected_rr = round(abs(original_tp - 158.4) / abs(158.4 - 159.3), 3)
    assert updated["rr"] == expected_rr
    # last event should be levels_changed
    assert updated["events"][-1]["event"] == "levels_changed"
    assert updated["events"][-1]["sl"] == 159.3

    # GET verifies persistence
    g = requests.get(f"{API}/trades/seed-3").json()
    assert g["sl"] == 159.3
    assert g["sl_initial"] == original_sl_initial
    assert g["rr"] == expected_rr


def test_closed_trade_cannot_change_levels():
    r = requests.patch(f"{API}/trades/seed-1/levels", json={"sl": 1.0})
    assert r.status_code == 422
    assert "откры" in r.json().get("detail", "").lower() or "лимит" in r.json().get("detail", "").lower()


def test_unknown_trade_404():
    r = requests.patch(f"{API}/trades/does-not-exist-xyz/levels", json={"sl": 1.0})
    assert r.status_code == 404
