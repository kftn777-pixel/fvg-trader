"""«РЫНОК СЕЙЧАС» for the Telegram assistant: instruments named in the question (codes, TradingView tickers, common Russian names)
get a short factual summary from real daily candles, so the AI talks about current prices instead of guessing."""
import asyncio
import re

import instruments
from analysis import fvgs
from candles import get_candles
from core import get_settings

ALIAS = {r"золот\w*|gold": "XAUUSD", r"серебр\w*|silver": "XAGUSD", r"нефт\w*|wti": "USOIL", r"брент\w*|brent": "UKOIL",
         r"биткоин\w*|bitcoin|btc": "BINANCE:BTCUSDT", r"эфир\w*|ethereum|eth": "BINANCE:ETHUSDT", r"s&p\s?500|spx|эс-энд-пи": "US500",
         r"насдак\w*|nasdaq": "NAS100", r"доу-?джонс\w*|dow jones": "US30", r"dax|дакс\w*": "GER40", r"индекс\w* доллара|dxy": "TVC:DXY",
         r"евро|eur/usd": "EURUSD", r"фунт\w*": "GBPUSD", r"йен\w*|иен[аыу]\b": "USDJPY", r"франк\w*": "USDCHF"}
TICKER = re.compile(r"\b[A-Z]{2,10}:[A-Z0-9.!]{2,20}\b")
MAX = 3


async def _codes():
    s = await get_settings()
    return {c for c in set(instruments.NAMES) | set(s.get("pairs") or []) | {"XAUUSD"} if len(c) >= 3}


async def symbols(text):
    found = TICKER.findall(text.upper())
    up = re.sub(r"[^A-Z0-9]", " ", text.upper())
    tails = {t.split(":")[1] for t in found}
    found += [c for c in sorted(await _codes(), key=len, reverse=True) if c not in tails and re.search(rf"\b{c}\b", up)]
    low = text.lower()
    found += [sym for pat, sym in ALIAS.items() if re.search(rf"(?<!\w)(?:{pat})", low)]
    return list(dict.fromkeys(found))[:MAX]


def _pct(a, b):
    return f"{(a / b - 1) * 100:+.1f}%" if b else "—"


def summary(sym, c):
    last = c[-1]["c"]
    cl = [x["c"] for x in c]
    sma = lambda n: sum(cl[-n:]) / n if len(cl) >= n else None  # noqa: E731
    tr = [max(x["h"], p["c"]) - min(x["l"], p["c"]) for p, x in zip(c[-15:-1], c[-14:])]
    yr = c[-252:]
    z = fvgs(c)
    above = min((f for f in z if f["bottom"] > last), key=lambda f: f["bottom"], default=None)
    below = max((f for f in z if f["top"] < last), key=lambda f: f["top"], default=None)
    from datetime import datetime, timezone
    d = datetime.fromtimestamp(c[-1]["t"], timezone.utc).strftime("%d.%m.%Y")
    parts = [f"{instruments.NAMES.get(sym, sym)} ({sym}), дневки по {d}: закрытие {last:.5g}",
             f"изменение: неделя {_pct(last, cl[-6] if len(cl) > 5 else 0)}, месяц {_pct(last, cl[-22] if len(cl) > 21 else 0)}, 3 мес {_pct(last, cl[-64] if len(cl) > 63 else 0)}, год {_pct(last, cl[-253] if len(cl) > 252 else cl[0])}",
             f"52 нед.: макс {max(x['h'] for x in yr):.5g}, мин {min(x['l'] for x in yr):.5g}"]
    if sma(50):
        parts.append(f"SMA50 {sma(50):.5g}" + (f", SMA200 {sma(200):.5g}" if sma(200) else ""))
    if tr:
        parts.append(f"ATR14 {sum(tr) / len(tr):.5g}")
    if above:
        parts.append(f"ближайший незакрытый D FVG выше {above['bottom']:.5g}–{above['top']:.5g}")
    if below:
        parts.append(f"ближайший незакрытый D FVG ниже {below['bottom']:.5g}–{below['top']:.5g}")
    return "; ".join(parts)


async def _one(sym):
    try:
        c, _ = await asyncio.wait_for(get_candles(sym, "D", 300), 12)
        return summary(sym, c) if len(c) > 20 else None
    except Exception:  # noqa: BLE001
        return f"{sym}: свечи сейчас недоступны"


async def context(text):
    syms = await symbols(text)
    if not syms:
        return ""
    return "\n".join(x for x in await asyncio.gather(*(_one(s) for s in syms)) if x)
