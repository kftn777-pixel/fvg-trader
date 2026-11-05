"""News for the advisor: TradingView economic calendar and free RSS headlines (Investing.com, Google News). Shared 20-min cache."""
import asyncio
import html
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger("advisor_news")
TTL = 1200
UA = {"User-Agent": "Mozilla/5.0"}
CAL_URL = "https://economic-calendar.tradingview.com/events"
COUNTRY = {"USD": "US", "EUR": "EU,DE,FR,IT", "GBP": "GB", "JPY": "JP", "CHF": "CH", "AUD": "AU", "NZD": "NZ", "CAD": "CA", "CNY": "CN"}
RSS = ["https://www.investing.com/rss/news_1.rss", "https://www.investing.com/rss/news_11.rss", "https://www.investing.com/rss/news_14.rss"]
WORDS = {"USD": ["dollar", "fed ", "fomc", "powell", "treasur", "u.s.", "payroll", "us cpi"], "EUR": ["euro", "ecb", "lagarde", "eurozone", "german"],
         "GBP": ["sterling", "pound", "boe", "bank of england", "uk "], "JPY": ["yen", "boj", "bank of japan", "japan"],
         "CHF": ["franc", "snb", "swiss"], "AUD": ["aussie", "rba", "australia"], "NZD": ["kiwi", "rbnz", "new zealand"],
         "CAD": ["loonie", "canad", "boc "], "XAU": ["gold", "bullion"], "XAG": ["silver"], "OIL": ["oil", "crude", "opec", "brent", "wti"]}
IDX = {"US": "USD", "SPX": "USD", "NAS": "USD", "DJ": "USD", "DE": "EUR", "GER": "EUR", "EU": "EUR", "FR": "EUR", "UK": "GBP", "JP": "JPY", "AUS": "AUD", "HK": "CNY", "CN": "CNY"}
FX = set(COUNTRY) | {"XAU", "XAG"}
_cache = {}


def ccys(sym):
    """Currencies whose news move the instrument (metals and oil follow USD)."""
    base = sym.split(":")[-1].upper().replace("/", "")
    if len(base) == 6 and base[:3] in FX and base[3:] in FX:
        return list(dict.fromkeys(["USD" if x in ("XAU", "XAG") else x for x in (base[:3], base[3:])]))
    for k, v in IDX.items():
        if base.startswith(k):
            return [v]
    return ["USD"]


def topics(sym):
    base = sym.split(":")[-1].upper()
    out = ccys(sym)
    out += [k for k in ("XAU", "XAG") if base.startswith(k)]
    out += ["OIL"] if any(w in base for w in ("OIL", "WTI", "BRENT", "BCO")) else []
    return out


async def _cached(key, fn):
    hit = _cache.get(key)
    if hit and hit[0] + TTL > time.time():
        return hit[1]
    try:
        val = await fn()
    except Exception as e:  # noqa: BLE001
        log.warning("news %s: %s", key, e)
        return hit[1] if hit else []
    _cache[key] = (time.time(), val)
    return val


async def _calendar_all():
    now = datetime.now(timezone.utc)
    params = {"from": (now - timedelta(hours=14)).strftime("%Y-%m-%dT%H:00:00.000Z"), "to": (now + timedelta(hours=30)).strftime("%Y-%m-%dT%H:00:00.000Z"),
              "countries": ",".join(COUNTRY.values())}
    async with httpx.AsyncClient(timeout=15, headers={**UA, "Origin": "https://www.tradingview.com"}) as cl:
        r = await cl.get(CAL_URL, params=params)
    r.raise_for_status()
    out = []
    for e in r.json().get("result") or []:
        if (e.get("importance") or -1) < 0 or e.get("currency") not in COUNTRY:
            continue
        out.append({"title": e.get("title"), "ccy": e["currency"], "at": e["date"], "imp": "high" if e["importance"] >= 1 else "medium",
                    "actual": e.get("actual"), "forecast": e.get("forecast"), "previous": e.get("previous"), "unit": e.get("unit") or ""})
    return sorted(out, key=lambda x: x["at"])


async def calendar(sym):
    want = set(ccys(sym))
    return [e for e in await _cached("cal", _calendar_all) if e["ccy"] in want]


def _items(xml):
    out = []
    for it in re.findall(r"<item>(.*?)</item>", xml, re.S):
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", it, re.S)
        if not t or not d:
            continue
        raw = d.group(1).strip()
        try:
            at = parsedate_to_datetime(raw) if "," in raw else datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        title = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1))).strip()
        out.append({"title": title, "at": at.astimezone(timezone.utc).isoformat()})
    return out


async def _get(url):
    async with httpx.AsyncClient(timeout=15, headers=UA, follow_redirects=True) as cl:
        r = await cl.get(url)
    r.raise_for_status()
    return r.text


async def _rss_all():
    texts = await asyncio.gather(*(_get(u) for u in RSS), return_exceptions=True)
    return [x for t in texts if isinstance(t, str) for x in _items(t)]


async def _google(q):
    return _items(await _get(f"https://news.google.com/rss/search?q={q}+when:1d&hl=en-US&gl=US&ceid=US:en"))[:15]


def _query(sym):
    base = sym.split(":")[-1].upper()
    return f"%22{base[:3]}/{base[3:]}%22+OR+{base}" if len(base) == 6 and base.isalpha() else base


async def headlines(sym, n=6):
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    words = [w for k in topics(sym) for w in WORDS.get(k, [])]
    rss = [x for x in await _cached("rss", _rss_all) if any(w in x["title"].lower() for w in words)]
    goog = [x for x in await _cached(f"g:{sym}", lambda: _google(_query(sym))) if not re.search(r"tradingview|chart image", x["title"], re.I)]
    seen, out = set(), []
    for x in sorted(rss + goog, key=lambda x: x["at"], reverse=True):
        k = x["title"][:60].lower()
        if x["at"] >= since and k not in seen:
            seen.add(k)
            out.append(x)
    return out[:n]
