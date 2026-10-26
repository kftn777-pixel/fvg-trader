"""Simulates the MT5 bridge EA v3 (symbol list + candle feed) against the preview API. Usage: python sim_mt5_ea.py <ea_token> [rounds] [drop_last]"""
import asyncio
import os
import sys
import time
import httpx
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
API = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
OFF = 10800
SYMS = [("EURUSD.m", "Euro vs US Dollar", "Forex\\Majors", 5, 0.00001, 0.01, 0.01, 1.0, 1.0, 0.00001, 14),
        ("GBPUSD.m", "Pound vs US Dollar", "Forex\\Majors", 5, 0.00001, 0.01, 0.01, 1.0, 1.0, 0.00001, 16),
        ("USDTRY.m", "US Dollar vs Lira", "Forex\\Exotic", 5, 0.00001, 0.01, 0.01, 0.03, 0.00001, 0.00001, 900),
        ("US500.cash", "S&P 500 Cash", "Indices\\US", 2, 0.01, 1.0, 1.0, 0.01, 0.01, 0.01, 50),
        ("GOLD", "Gold Spot", "Metals", 2, 0.01, 0.01, 0.01, 1.0, 0.01, 0.01, 25),
        ("#AAPL", "Apple Inc", "Stocks\\US", 2, 0.01, 1.0, 1.0, 0.01, 0.01, 0.01, 5),
        ("BTCUSD", "Bitcoin", "Crypto", 2, 0.01, 0.01, 0.01, 0.01, 0.01, 0.01, 3000),
        ("GER40Cash", "DAX", "Indices\\EU", 2, 0.01, 0.1, 0.1, 0.01, 0.01, 0.01, 100)]


def sym_body():
    return "".join(f"{n}|{d}|{p}|{dg}|{pt}|{vmin}|{vstep}|100|100000|{tv}|{ts}|{sp}|4|USD|EUR|1|-6.5|2.1|3\n" for n, d, p, dg, pt, vmin, vstep, tv, _x, ts, sp in SYMS)


async def tv_bars(app, tf):
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    tvk = {"EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "US500": "OANDA:SPX500USD", "XAUUSD": "XAUUSD"}.get(app, app)
    d = await db.candle_cache.find_one({"_id": f"tradingview:{tvk}:{tf}"})
    return (d or {}).get("candles") or []


COMM = {"EURUSD.m": 7.0, "GBPUSD.m": 7.0}
APP = {"EURUSD.m": "EURUSD", "GBPUSD.m": "GBPUSD", "US500.cash": "US500", "GOLD": "XAUUSD"}


async def main(tok, rounds=3, drop=0):
    async with httpx.AsyncClient(timeout=60) as c:
        for i in range(rounds):
            r = await c.get(f"{API}/api/ea/poll", params={"token": tok, "account": "5551", "balance": 2500, "equity": 2500, "ver": 3, "off": OFF,
                                                          "mode": "demo", "algo": 1, "cur": "USD", "server": "TestBroker-Demo", "company": "TestBroker Ltd"})
            print("poll", r.status_code, r.text.strip().replace("\n", " ¶ ")[:600])
            lines = r.text.splitlines()
            body = ""
            for ln in lines:
                f = ln.split("|")
                if f[0] == "NEED":
                    sym, tf, frm, cnt = f[1], f[2], int(f[3]), int(f[4])
                    bars = await tv_bars(APP.get(sym, sym), tf)
                    if drop:
                        bars = bars[:-drop]
                    if frm:
                        bars = [b for b in bars if b["t"] + OFF >= frm]
                    else:
                        bars = bars[-cnt:]
                    if not bars:
                        body += f"E|{sym}|{tf}|copy_error_4401\n"
                        continue
                    sp = next(x for x in SYMS if x[0] == sym)
                    body += f"P|{sym}|{sp[7]}|{sp[9]}|{sp[5]}|{sp[6]}|100|{sp[10]}|{sp[4]}|{sp[3]}|1|-6.5|2.1|3|{COMM.get(sym, -1)}|{5 if sym in COMM else 0}\nS|{sym}|{tf}|{len(bars)}\n"
                    body += "".join(f"{b['t'] + OFF},{b['o']},{b['h']},{b['l']},{b['c']}\n" for b in bars)
            if body:
                r2 = await c.post(f"{API}/api/ea/candles", params={"token": tok, "off": OFF}, content=body.encode(), headers={"Content-Type": "text/plain"})
                print("candles", r2.status_code, r2.text.strip(), len(body))
            if any(ln.startswith("SYMS") for ln in lines):
                r3 = await c.post(f"{API}/api/ea/symbols", params={"token": tok, "reset": 1, "last": 1}, content=sym_body().encode(), headers={"Content-Type": "text/plain"})
                print("symbols", r3.status_code, r3.text.strip())
            time.sleep(1)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 3, int(sys.argv[3]) if len(sys.argv) > 3 else 0))
