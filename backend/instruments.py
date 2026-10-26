"""Bybit CFD groups (indices / stocks / commodities). Main engine ids = Bybit MT5 names, breakout ids = TradingView tickers."""

GROUPS = {
    "indices": {"name": "Индексы", "items": {
        "US500": ("OANDA:SPX500USD", "S&P 500", 1.0), "NAS100": ("OANDA:NAS100USD", "Nasdaq 100", 2.0),
        "US30": ("OANDA:US30USD", "Dow Jones 30", 5.0), "US2000": ("OANDA:US2000USD", "Russell 2000", 0.5),
        "GER40": ("OANDA:DE30EUR", "DAX 40", 2.0), "UK100": ("OANDA:UK100GBP", "FTSE 100", 1.0),
        "JP225": ("OANDA:JP225USD", "Nikkei 225", 10.0), "HK50": ("OANDA:HK33HKD", "Hang Seng", 5.0),
        "FRA40": ("OANDA:FR40EUR", "CAC 40", 1.0), "EU50": ("OANDA:EU50EUR", "Euro Stoxx 50", 1.0),
        "AUS200": ("OANDA:AU200AUD", "ASX 200", 1.0), "CHINA50": ("OANDA:CN50USD", "China A50", 2.0)}},
    "stocks": {"name": "Акции США", "items": {s: (f"{ex}:{s}", n, 0.02) for s, ex, n in (
        ("AAPL", "NASDAQ", "Apple"), ("TSLA", "NASDAQ", "Tesla"), ("NVDA", "NASDAQ", "NVIDIA"), ("AMZN", "NASDAQ", "Amazon"),
        ("MSFT", "NASDAQ", "Microsoft"), ("GOOGL", "NASDAQ", "Alphabet"), ("META", "NASDAQ", "Meta"), ("NFLX", "NASDAQ", "Netflix"),
        ("AMD", "NASDAQ", "AMD"), ("COIN", "NASDAQ", "Coinbase"), ("INTC", "NASDAQ", "Intel"), ("PYPL", "NASDAQ", "PayPal"),
        ("PLTR", "NASDAQ", "Palantir"), ("MSTR", "NASDAQ", "MicroStrategy"), ("BABA", "NYSE", "Alibaba"), ("JPM", "NYSE", "JPMorgan"),
        ("V", "NYSE", "Visa"), ("MA", "NYSE", "Mastercard"), ("DIS", "NYSE", "Disney"), ("UBER", "NYSE", "Uber"))}},
    "commodities": {"name": "Товары", "items": {
        "USOIL": ("OANDA:WTICOUSD", "Нефть WTI", 0.03), "UKOIL": ("OANDA:BCOUSD", "Нефть Brent", 0.03),
        "NGAS": ("OANDA:NATGASUSD", "Природный газ", 0.003), "XAGUSD": ("OANDA:XAGUSD", "Серебро", 0.02),
        "COPPER": ("OANDA:XCUUSD", "Медь", 0.002), "XPTUSD": ("OANDA:XPTUSD", "Платина", 0.5), "XPDUSD": ("OANDA:XPDUSD", "Палладий", 0.5)}},
}
TV = {b: v[0] for g in GROUPS.values() for b, v in g["items"].items()}
BYBIT = {v[0]: b for b, v in ((b, v) for g in GROUPS.values() for b, v in g["items"].items())}
NAMES = {b: v[1] for g in GROUPS.values() for b, v in g["items"].items()}
PIP = {b: v[2] for g in GROUPS.values() for b, v in g["items"].items()}
GROUP_OF = {b: k for k, g in GROUPS.items() for b in g["items"]} | {v[0]: k for k, g in GROUPS.items() for v in g["items"].values()}
MAIN_DEFAULT = {"indices": False, "stocks": False, "commodities": False}
BO_DEFAULT = {"indices": True, "stocks": False, "commodities": True}
EXTRA = {}


def tv(sym):
    return sym if ":" in sym else TV.get(sym, sym)


def main_syms(groups):
    return [b for k, g in GROUPS.items() if groups.get(k) for b in g["items"]]


def bo_syms(groups):
    return [v[0] for k, g in GROUPS.items() if groups.get(k) for v in g["items"].values()]


def group(sym):
    return GROUP_OF.get(sym) or EXTRA.get(sym, {}).get("group") or "forex"


def public():
    return {k: {"name": g["name"], "items": [{"symbol": b, "tv": v[0], "name": v[1]} for b, v in g["items"].items()]} for k, g in GROUPS.items()}
