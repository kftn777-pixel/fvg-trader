# Range take-profit cap (tpcap.py + engine.setup): selection rule, engine effect, API validation.
import asyncio
import os
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
import tpcap  # noqa: E402
from engine import engine_params  # noqa: E402

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


def m(total, n=100):
    return {"total_r": total, "n": n}


def rows(base, *caps):
    return [{"cap": None, "label": "off", "train": m(base[0]), "test": m(base[1])}] + \
        [{"cap": c, "label": f"{c}R", "train": m(tr), "test": m(te)} for c, tr, te in caps]


def test_pick_keeps_off_when_cap_loses():
    cap, why = tpcap.pick(rows((500, 200), (2.0, 120, 100), (5.0, 300, 170)))
    assert cap is None and "на обучении" in why and "выключено" in why


def test_pick_needs_test_confirmation():
    cap, why = tpcap.pick(rows((100, 50), (2.0, 150, 40)))
    assert cap is None and "на проверке" in why


def test_pick_applies_winner():
    cap, why = tpcap.pick(rows((100, 50), (2.0, 150, 60), (3.0, 140, 90)))
    assert cap == 2.0 and "лучше" in why


def test_engine_caps_range_targets():
    from candles import get_candles
    from backtest import simulate
    from core import get_settings

    async def go():
        s = await get_settings()
        P0 = engine_params(s)
        h4, d, w = (await get_candles("EURUSD", "H4", 3000))[0], (await get_candles("EURUSD", "D", 1000))[0], (await get_candles("EURUSD", "W", 600))[0]
        en = {st: st in ("R-A", "R-C") for st in P0["enabled"]}
        free = simulate("EURUSD", h4, d, w, {**P0, "enabled": en, "range_tp_cap": {}}, s["limit_cancel_bars"])
        capped = simulate("EURUSD", h4, d, w, {**P0, "enabled": en, "range_tp_cap": {"R-A": 2.0}}, s["limit_cancel_bars"])
        return free, capped
    free, capped = asyncio.run(go())
    ra = [t for t in capped if t["strategy"] == "R-A"]
    assert any(t["rr"] > 2.01 for t in free if t["strategy"] == "R-A")
    assert ra and all(t["rr"] <= 2.0 + 1e-6 for t in ra) and max(t["result_r"] for t in ra) <= 2.0 + 1e-6
    assert any(t["rr"] > 2.01 for t in capped if t["strategy"] == "R-C"), "R-C is capped separately"


def test_api_validation():
    for body in ({"strategy": "S1", "cap": 2}, {"strategy": "R-A", "cap": 0.5}, {"strategy": "R-C", "cap": 11}):
        assert requests.put(f"{API}/tpcap", json=body, timeout=15).status_code == 422
    g = requests.get(f"{API}/tpcap", timeout=15).json()
    assert set(g["current"]) == {"R-A", "R-C"} and g["caps"] == [1.5, 2.0, 2.5, 3.0, 4.0, 5.0]
