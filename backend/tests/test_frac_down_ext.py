"""Tests for frac_down_ext (nearest unswept W low fractal beyond 52w window)."""
import os
import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")


@pytest.fixture(scope="module")
def eurusd_payloads():
    out = {}
    for tf in ("H4", "D", "W"):
        r = requests.get(f"{BASE_URL}/api/chart-data/EURUSD", params={"tf": tf}, timeout=30)
        assert r.status_code == 200, r.text
        out[tf] = r.json()
    return out


def test_eurusd_frac_down_null_but_ext_present(eurusd_payloads):
    for tf, p in eurusd_payloads.items():
        assert p["frac_down"] is None, f"{tf}: expected frac_down null"
        assert p.get("frac_down_ext") is not None, f"{tf}: expected frac_down_ext"
        ext = p["frac_down_ext"]
        assert "price" in ext and "t" in ext
        assert isinstance(ext["price"], (int, float))
        assert isinstance(ext["t"], int)


def test_eurusd_ext_below_current_price(eurusd_payloads):
    p = eurusd_payloads["H4"]
    last = p["candles"][-1]["close"]
    assert p["frac_down_ext"]["price"] < last


def test_eurusd_ext_older_than_52_weeks(eurusd_payloads):
    import time
    cutoff = time.time() - 52 * 7 * 86400
    for tf, p in eurusd_payloads.items():
        assert p["frac_down_ext"]["t"] < cutoff, f"{tf}: ext.t should be older than 52w"


def test_eurusd_w_candles_count_80(eurusd_payloads):
    assert len(eurusd_payloads["W"]["candles"]) == 80


def test_eurusd_last_low_still_present(eurusd_payloads):
    for tf, p in eurusd_payloads.items():
        assert p.get("last_low") is not None
        assert "price" in p["last_low"]
        assert "swept" in p["last_low"]


def test_usdjpy_ext_null_when_frac_down_present():
    r = requests.get(f"{BASE_URL}/api/chart-data/USDJPY", params={"tf": "W"}, timeout=30)
    assert r.status_code == 200
    p = r.json()
    if p["frac_down"] is not None:
        assert p.get("frac_down_ext") is None, "ext should be null when frac_down exists"


def test_phase_shape(eurusd_payloads):
    p = eurusd_payloads["W"]
    assert "phase" in p and "phase" in p["phase"] and "bias" in p["phase"]


def test_fvg_shape(eurusd_payloads):
    p = eurusd_payloads["W"]
    assert "w" in p["fvg"] and isinstance(p["fvg"]["w"], list)


def test_png_h4_and_w1_for_existing_eurusd_trade():
    tr = requests.get(f"{BASE_URL}/api/trades", params={"symbol": "EURUSD", "limit": 50}, timeout=30).json()
    if not tr:
        pytest.skip("no existing EURUSD trades")
    tid = tr[0]["id"]
    for tf in ("h4", "w1"):
        r = requests.get(f"{BASE_URL}/api/trades/{tid}/chart/{tf}", timeout=60)
        assert r.status_code == 200, f"{tf}: {r.status_code} {r.text[:200]}"
        assert r.headers.get("content-type", "").startswith("image/png")
        assert len(r.content) > 1000
