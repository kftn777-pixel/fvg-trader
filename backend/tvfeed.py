"""Candles from TradingView's public chart websocket (unofficial, anonymous session)."""
import asyncio
import json
import random
import re
import string
import time
import websockets

WS = "wss://data.tradingview.com/socket.io/websocket"
TF = {"H1": ("60", 3600), "H4": ("240", 14400), "D": ("1D", 86400), "W": ("1W", 604800)}
DEADLINE = 40


def _msg(f, p):
    s = json.dumps({"m": f, "p": p}, separators=(",", ":"))
    return f"~m~{len(s)}~m~{s}"


async def fetch_tv(symbol, gran, count, exchange="OANDA", forming=False):
    tf, sec = TF[gran]
    cs = "cs_" + "".join(random.choices(string.ascii_lowercase, k=12))
    ticker = symbol if ":" in symbol else f"{exchange}:{symbol}"
    async with websockets.connect(WS, origin="https://www.tradingview.com",
                                  additional_headers={"User-Agent": "Mozilla/5.0"}, open_timeout=10) as ws:
        for m in (_msg("set_auth_token", ["unauthorized_user_token"]), _msg("chart_create_session", [cs, ""]),
                  _msg("resolve_symbol", [cs, "sds_sym_1", '={"symbol":"%s","adjustment":"splits"}' % ticker]),
                  _msg("create_series", [cs, "sds_1", "s1", "sds_sym_1", tf, count + 1, ""])):
            await ws.send(m)
        buf, deadline = "", time.time() + DEADLINE
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError(f"TradingView: нет ответа по {ticker} за {DEADLINE} с")
            r = await asyncio.wait_for(ws.recv(), min(15, left))
            for h in re.findall(r"~h~\d+", r):
                await ws.send(f"~m~{len(h)}~m~{h}")
            buf += r
            if "symbol_error" in r:
                raise ValueError(f"TradingView: символ {ticker} не найден")
            err = re.search(r'"m":"(critical_error|series_error|protocol_error)","p":\[(.*?)\]', r)
            if err:
                raise ValueError(f"TradingView {err.group(1)} по {ticker}: {err.group(2)[:120]}")
            if "series_completed" in r:
                break
    m = re.search(r'"s":\[(.*?)\],"ns"', buf)
    if not m:
        raise ValueError("TradingView: пустой ответ")
    now = time.time()
    bars = [b["v"] for b in json.loads("[" + m.group(1) + "]")]
    # only closed bars: drop the forming one
    out = [{"t": int(v[0]), "o": v[1], "h": v[2], "l": v[3], "c": v[4]} for v in bars if forming or v[0] + sec <= now]
    return out[-count:]


_live = {}


async def live_bar(symbol, gran, exchange="OANDA"):
    """Current forming bar (real time), cached 15 s."""
    k = (symbol, gran, exchange)
    hit = _live.get(k)
    if hit and hit[0] + 15 > time.time():
        return hit[1]
    bars = await fetch_tv(symbol, gran, 2, exchange, forming=True)
    bar = bars[-1] if bars else None
    _live[k] = (time.time(), bar)
    return bar
