"""Seed fake MT5 history for the «MT5 и ручные» review (owner tenant, preview only). `--clean` removes it. All docs carry seed_mt5review."""
import asyncio
import random
import sys
from datetime import datetime, timedelta, timezone

from core import db

TAG = {"seed_mt5review": True}
SYMS = [("OANDA:EURUSD", "EURUSD", 1.08), ("OANDA:XAUUSD", "XAUUSD", 2300.0), ("OANDA:GBPUSD", "GBPUSD", 1.27), ("OANDA:US500", "US500", 5200.0),
        ("OANDA:USDJPY", "USDJPY", 151.0)]


async def clean():
    for c in (db.ea_orders, db.trades):
        await c.delete_many(TAG)
    await db.ea_state.delete_one({"_id": "ea", **TAG})


async def seed():
    await clean()
    rnd = random.Random(7)
    now = datetime.now(timezone.utc)
    for i in range(60):
        app, sym, px = SYMS[i % len(SYMS)]
        t0 = now - timedelta(days=90 - i, hours=rnd.randint(0, 23))
        lg = rnd.random() < 0.55
        risk = px * 0.004
        reason = rnd.choices(["tp", "sl", "manual", "expert", "so"], [30, 35, 25, 8, 2])[0]
        r = {"tp": 2.0, "sl": -1.0, "so": -1.6, "manual": round(rnd.uniform(-0.8, 1.2), 2), "expert": round(rnd.uniform(-0.5, 0.8), 2)}[reason]
        if sym == "GBPUSD" and reason == "tp":
            r = 1.6
        entry = px
        sl = entry - risk if lg else entry + risk
        fill = entry + (rnd.uniform(-0.05, 0.12) * risk) * (-1 if lg else 1)
        exitp = fill + r * risk * (1 if lg else -1)
        ref = f"seedmt5-{i}"
        await db.ea_orders.insert_one({**TAG, "id": ref, "oid": f"s{i}", "source": "main", "ref": ref, "app_symbol": app, "symbol": sym, "kind": ["S1", "S2", "S3"][i % 3],
                                       "direction": "long" if lg else "short", "type": "market", "entry": entry, "sl": sl, "tp": entry + 2 * risk * (1 if lg else -1),
                                       "status": "closed", "fill_price": fill, "exit_price": exitp, "r": r, "profit": round(r * 50, 2), "close_reason": reason,
                                       "created_at": t0.isoformat(), "closed_at": (t0 + timedelta(hours=30)).isoformat(),
                                       "events": [{"at": t0.isoformat(), "status": "filled", "note": "seed"}]})
        jr = {"tp": 2.0, "sl": -1.0}.get(reason, r)
        await db.trades.insert_one({**TAG, "id": ref, "key": f"seedmt5|{i}", "source": "live", "status": "closed", "symbol": app, "strategy": ["S1", "S2", "S3"][i % 3],
                                    "direction": "long" if lg else "short", "entry": entry, "sl": sl, "tp": entry + 2 * risk * (1 if lg else -1),
                                    "result_r": jr, "outcome": reason if reason in ("tp", "sl") else "manual", "setup_time": t0.isoformat(),
                                    "closed_time": (t0 + timedelta(hours=30)).isoformat(), "events": []})
    # hand closes on real EURUSD prices so the auto replay has candles
    from candles import get_candles
    bars, _ = await get_candles("OANDA:EURUSD", "H4", 400)
    for k in range(8):
        b = bars[-300 + k * 30]
        e = b["c"]
        lg = k % 2 == 0
        risk = e * 0.003
        await db.trades.insert_one({**TAG, "id": f"seedman-{k}", "key": f"seedman|{k}", "source": "live", "status": "closed", "symbol": "OANDA:EURUSD", "strategy": "S1",
                                    "direction": "long" if lg else "short", "entry": e, "sl": e - risk if lg else e + risk, "tp": e + 2 * risk if lg else e - 2 * risk,
                                    "outcome": "manual", "manual": True, "manual_r": round(0.3 - 0.2 * k, 2), "result_r": round(0.3 - 0.2 * k, 2),
                                    "broker_close": "manual" if k % 3 == 0 else None, "setup_time": datetime.fromtimestamp(b["t"] - 86400, timezone.utc).isoformat(),
                                    "closed_time": datetime.fromtimestamp(b["t"], timezone.utc).isoformat(), "events": []})
    for k in range(7):
        ref = f"seedskip-{k}"
        await db.trades.insert_one({**TAG, "id": ref, "key": f"seedskip|{k}", "source": "live", "status": "closed", "symbol": "OANDA:XAUUSD", "strategy": "S2",
                                    "direction": "long", "entry": 1, "sl": 0.9, "tp": 1.2, "result_r": [2.0, -1.0, 2.0, 2.0, -1.0, 2.0, 0.5][k], "outcome": "tp",
                                    "setup_time": now.isoformat(), "closed_time": now.isoformat(), "events": []})
        await db.ea_orders.insert_one({**TAG, "id": ref, "oid": "", "source": "main", "ref": ref, "app_symbol": "OANDA:XAUUSD", "symbol": "XAUUSD", "status": "skipped",
                                       "reason": ["max_open", "margin_guard", "pair_busy"][k % 3], "created_at": now.isoformat(), "events": []})
    for k in range(3):
        await db.ea_orders.insert_one({**TAG, "id": f"seedrej-{k}", "oid": f"r{k}", "source": "main", "ref": "x", "app_symbol": "OANDA:US500", "symbol": "US500",
                                       "status": "rejected", "created_at": now.isoformat(), "events": [{"at": now.isoformat(), "status": "rejected", "note": "рынок закрыт"}]})
    if not await db.ea_state.find_one({"_id": "ea"}):
        await db.ea_state.insert_one({"_id": "ea", **TAG, "balance": 10650.0, "equity": 10720.5, "account": "5012345", "server": "Demo-Server",
                                      "currency": "USD", "at": now.isoformat()})
    print("seeded")


asyncio.run(clean() if "--clean" in sys.argv else seed())
