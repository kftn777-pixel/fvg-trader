"""App instrument -> symbol of the user's MT5 broker: «Свои названия символов» first, then name aliases (EURUSD.m, US500.cash, #AAPL…)."""
import re
import time
import instruments
import tenant
from core import db

FIAT = {"USD", "EUR", "GBP", "JPY", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK", "DKK", "PLN", "HUF", "CZK", "TRY", "ZAR", "MXN", "SGD",
        "HKD", "CNH", "RUB", "ILS", "THB", "INR", "KRW", "BRL", "CLP", "TWD", "IDR", "PHP", "MYR", "XAU", "XAG", "XPT", "XPD", "RON", "KES"}
ALIASES = {
    "XAUUSD": ["XAUUSD", "GOLD"], "XAGUSD": ["XAGUSD", "SILVER"], "XPTUSD": ["XPTUSD", "PLATINUM"], "XPDUSD": ["XPDUSD", "PALLADIUM"],
    "US500": ["US500", "SPX500", "SP500", "USA500", "SPX", "US500ROLL", "SPXUSD"], "NAS100": ["NAS100", "USTEC", "US100", "NDX100", "NQ100", "NASDAQ100", "USTECH", "NDX"],
    "US30": ["US30", "DJ30", "WS30", "DOW30", "USA30", "DJI30", "DJI"], "US2000": ["US2000", "RUSSELL2000", "RUS2000", "RTY", "US2K"],
    "GER40": ["GER40", "DE40", "DAX40", "GER30", "DE30", "GERMANY40", "DAX"], "UK100": ["UK100", "FTSE100", "FTSE", "GB100"],
    "JP225": ["JP225", "JPN225", "NIKKEI225", "JAP225", "NI225", "JP225Y"], "HK50": ["HK50", "HSI", "HK33", "HONGKONG50", "HSI50"],
    "FRA40": ["FRA40", "F40", "FR40", "CAC40", "FRANCE40"], "EU50": ["EU50", "EUSTX50", "STOXX50", "EUSTOXX50", "ESTX50", "EURO50"],
    "AUS200": ["AUS200", "AU200", "ASX200", "AUSTRALIA200"], "CHINA50": ["CHINA50", "CN50", "CHINAA50", "CHN50", "A50"],
    "USOIL": ["USOIL", "WTI", "XTIUSD", "USOUSD", "WTIUSD", "CRUDE", "USCRUDE", "XTI", "CL"], "UKOIL": ["UKOIL", "BRENT", "XBRUSD", "UKOUSD", "BRENTUSD", "XBR", "BRN"],
    "NGAS": ["NGAS", "NATGAS", "XNGUSD", "NATURALGAS", "NG"], "COPPER": ["COPPER", "XCUUSD", "COPPERUSD", "HG"],
}
SUFFIX = ("CASH", "ROLL", "SPOT", "ECN", "PRO", "RAW", "STD", "MICRO", "MINI", "ZERO", "PLUS", "VIP")
STOCK_PATH = ("stock", "share", "equit")
_cache = {}


def base(app_sym):
    if app_sym.startswith("MT5:"):
        return app_sym
    return instruments.BYBIT.get(app_sym) or app_sym.split(":")[-1].upper()


def is_fx(name):
    return len(name) == 6 and name[:3] in FIAT and name[3:] in FIAT


def aliases(app_sym):
    b = base(app_sym)
    if b.startswith("MT5:"):
        return []
    out = ALIASES.get(b, [b])
    return out + [b[:-1]] if b.endswith("USDT") else out


def keys(name):
    n = re.sub(r"^[^A-Za-z0-9]+", "", name)
    out = []
    for x in (n, re.sub(r"[a-z]+$", "", n)):
        u = re.split(r"[.\-_ +!#]", x.upper())[0]
        out.append(u)
        out += [u[: -len(s)] for s in SUFFIX if u.endswith(s) and len(u) > len(s) + 2]
    return list(dict.fromkeys(k for k in out if k))


def invalidate():
    _cache.pop(tenant.slug(), None)


async def _index():
    k = tenant.slug()
    hit = _cache.get(k)
    if hit and hit[0] > time.time() - 30:
        return hit[1]
    from core import get_settings
    idx, names = {}, {}
    bad = {d["_id"] async for d in db.mt5_scale.find({"ok": False}, {"_id": 1})}
    async for d in db.mt5_symbols.find({}, {"_id": 1, "trade_mode": 1, "path": 1}):
        names[d["_id"]] = d
        if d["_id"] in bad:
            continue
        for key in keys(d["_id"]):
            idx.setdefault(key, []).append(d)
    ov = ((await get_settings()).get("autotrade") or {}).get("symbol_map") or {}
    _cache[k] = (time.time(), (idx, names, ov))
    return idx, names, ov


async def known():
    return bool((await _index())[1])


async def resolve(app_sym):
    idx, names, ov = await _index()
    if not names:
        return None
    if app_sym.startswith("MT5:"):
        return app_sym[4:] if app_sym[4:] in names else None
    b = base(app_sym)
    if ov.get(b):
        return ov[b]
    best = None
    no_stock = b in ALIASES or is_fx(b)
    for i, a in enumerate(aliases(app_sym)):
        for d in idx.get(a, []):
            if no_stock and any(w in (d.get("path") or "").lower() for w in STOCK_PATH):
                continue
            sc = (i, d["_id"].upper() != a, d.get("trade_mode", 4) != 4, len(d["_id"]), d["_id"])
            if best is None or sc < best:
                best = sc
    return best[-1] if best else None


async def app_id(name):
    """Id under which a broker symbol joins the app: plain FX pair, existing instrument, or MT5:<name>."""
    ks = keys(name)
    for k in ks:
        if is_fx(k) and await resolve(k) == name:
            return k
    for k in ks:
        for b in [b for b, al in ALIASES.items() if k in al] + ([k] if k in instruments.TV else []):
            if await resolve(b) == name:
                return b
    return f"MT5:{name}"
