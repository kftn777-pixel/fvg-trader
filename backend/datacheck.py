"""Price sanity: a trade whose entry is far from the market (TradingView) at its setup bar was built on wrong candles — usually a broker
symbol of another instrument (e.g. alias NG → a stock) or a mix of two price sources. Such setups are refused at creation and old ones
are taken out of the journal/stats (status data_error); their MT5 / Bybit orders are cancelled."""
import logging
import time
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

from core import db, get_settings, now_iso

log = logging.getLogger("datacheck")
TOL = 0.15
H4 = 14400
_tv = {}


async def tv_bars(sym, n=1500):
    """TradingView H4 regardless of the candle source (cached 10 min); [] for broker-only instruments."""
    from candles import _remote
    if sym.startswith("MT5:"):
        return []
    hit = _tv.get(sym)
    if hit and time.time() - hit[0] < 600 and len(hit[1]) >= min(n, 300):
        return hit[1]
    try:
        bars, _ = await _remote(await get_settings(), "tradingview", sym, "H4", n, False)
    except Exception as e:  # noqa: BLE001
        log.info("tv %s: %s", sym, e)
        bars = []
    bars = sorted(bars, key=lambda b: b["t"])
    _tv[sym] = (time.time(), bars)
    return bars


def deviation(bars, t, price):
    """Share by which price lies outside the H4 range of bars t−3…t+3 (0 = inside); None without data."""
    ts = [b["t"] for b in bars]
    i = bisect_right(ts, t) - 1
    if i < 0 or (t - ts[i]) > 7 * 86400:
        return None
    w = bars[max(0, i - 3):i + 4]
    lo, hi = min(b["l"] for b in w), max(b["h"] for b in w)
    return max(lo - price, price - hi, 0) / ((lo + hi) / 2) if lo > 0 else None


async def entry_ok(sym, setup_t, entry):
    """(ok, note) for a new setup."""
    d = deviation(await tv_bars(sym, 300), setup_t, entry)
    if d is None or d <= TOL:
        return True, None
    return False, f"ошибка данных: вход {entry:g} на {round(100 * d)}% за пределами цены рынка (TradingView) — свечи брокера не того инструмента"


async def audit(fix=True, days=180):
    """Whole live history: trades whose entry does not match the market at the setup bar."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    q = {"source": {"$in": ["live", "backtest"]}, "status": {"$in": ["pending", "open", "closed"]}, "created_at": {"$gte": since}}
    by = {}
    async for t in db.trades.find(q, {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "entry": 1, "setup_bar": 1, "status": 1, "created_at": 1}):
        by.setdefault(t["symbol"], []).append(t)
    bad = []
    for sym, ts in by.items():
        bars = await tv_bars(sym)
        for t in ts:
            d = deviation(bars, int(t.get("setup_bar") or 0) // 1000, t.get("entry") or 0) if bars and t.get("entry") else None
            if d is not None and d > TOL:
                bad.append({**t, "dev": round(d, 3)})
    if fix:
        import autotrade
        for t in bad:
            note = f"ошибка данных: вход {t['entry']:g} на {round(100 * t['dev'])}% вне цены рынка в момент сетапа"
            await db.trades.update_one({"id": t["id"]}, {"$set": {"status": "data_error", "data_error": {"was": t["status"], "dev": t["dev"], "at": now_iso()},
                                                                  "skip_reason": note}})
            if t["status"] in ("pending", "open"):
                await autotrade.app_exit("main", t["id"], "close" if t["status"] == "open" else "cancel", note)
    return bad


async def run_all():
    import tenant

    async def one():
        await db.trades.update_many({"outcome": "manual", "result_r": None, "manual_r": {"$ne": None}}, [{"$set": {"result_r": "$manual_r"}}])
        bad = await audit()
        if bad:
            log.warning("data errors fixed: %s", [(b["symbol"], b["strategy"], b["entry"], b["dev"]) for b in bad])
    await tenant.each(one)
