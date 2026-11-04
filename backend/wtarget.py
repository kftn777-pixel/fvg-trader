"""«Цель — W фрактал»: the take of the chosen strategies moves to the nearest unswept W fractal in the trade direction (as S3 finds it:
fractals of the last 150 closed W bars, within the W lookback). No such fractal or it is closer than 1R → the old take stays.
Backtest: the trade is replayed on its H4 bars with the new take — closer: exits there if reached before the original exit (stop first
inside a bar); farther: only trades that hit the old take continue (stop = breakeven when the engine had moved it, else the stop)."""
from bisect import bisect_left
import numpy as np
from analysis import fractals

W1 = 604800
STRATS = ["S1", "S2", "S3", "R-A", "R-C", "BO"]
MIN_R = 1.0


class Levels:
    """W fractals of one symbol, queried by time (only bars closed by then; swept status inside the window)."""

    def __init__(self, wbars, P):
        self.p, self.lb = P["frac_period"], P["lookback_w"]
        self.b = sorted(wbars, key=lambda x: x["t"])
        self.t = [x["t"] for x in self.b]
        self.h = np.array([x["h"] for x in self.b] or [0.0])
        self.lo = np.array([x["l"] for x in self.b] or [0.0])
        hi, lw = fractals(self.b, self.p)
        self.hi, self.lw = hi, lw

    def at(self, t_end, entry, direction):
        k = bisect_left(self.t, t_end - W1 + 1) - 1
        if k < 2 * self.p:
            return None
        s = max(k - 149, 0)
        lo_i = max(s + self.p, k + 1 - self.lb)
        best = None
        for f in (self.hi if direction == "long" else self.lw):
            i = f["i"]
            if i < lo_i or i > k - self.p:
                continue
            seg = slice(i + self.p + 1, k + 1)
            if direction == "long":
                if f["price"] > entry and not (seg.start <= k and self.h[seg].max() > f["price"]):
                    best = f["price"] if best is None else min(best, f["price"])
            elif f["price"] < entry and not (seg.start <= k and self.lo[seg].min() < f["price"]):
                best = f["price"] if best is None else max(best, f["price"])
        return best


def valid(w, entry, sl, direction):
    risk = abs(entry - sl)
    return w is not None and risk > 0 and (w - entry) * (1 if direction == "long" else -1) / risk >= MIN_R


def on_for(c, strategy):
    return bool(c.get("wtp")) and strategy in (c.get("wtp_strats") or STRATS)


def transform(tr, bars, w, stop_after):
    """The trade with take `w`: new end / outcome / exit price / gross R (same shape as grid._main_tr)."""
    e, sl, tp, lg = tr["entry"], tr["sl"], tr["tp"], tr["dir"] == "long"
    risk = abs(e - sl)
    if not (risk and tp and tr.get("fill") and tr.get("end")) or tp == e:
        return None
    ts = [b["t"] for b in bars]
    i, j = bisect_left(ts, tr["fill"]), bisect_left(ts, tr["end"])
    if i >= len(bars) or j >= len(bars) or ts[i] > tr["fill"] + 14400:
        return None
    sg = 1 if lg else -1
    R = lambda px: round((px - e) / risk * sg, 3)  # noqa: E731
    up = (lambda b, x: b["h"] >= x) if lg else (lambda b, x: b["l"] <= x)
    dn = (lambda b, x: b["l"] <= x) if lg else (lambda b, x: b["h"] >= x)
    out = {**tr, "tp": w}
    if (w - e) * sg < (tp - e) * sg:
        for n in range(i, j + 1):
            b = bars[n]
            if dn(b, sl) or not up(b, w) or (n == j and tr["outcome"] != "tp" and dn(b, tr["exit_price"])):
                continue
            return {**out, "end": b["t"], "outcome": "tp", "exit_price": w, "r_gross": R(w)}
        return out
    if tr["outcome"] != "tp":
        return out
    end = min(len(bars) - 1, j + 300)
    for n in range(j, end + 1):
        b = bars[n]
        if n > j and dn(b, stop_after):
            return {**out, "end": b["t"], "outcome": "sl", "exit_price": stop_after, "r_gross": R(stop_after)}
        if up(b, w):
            return {**out, "end": b["t"], "outcome": "tp", "exit_price": w, "r_gross": R(w)}
    return {**out, "end": bars[end]["t"], "outcome": "timeout", "exit_price": bars[end]["c"], "r_gross": R(bars[end]["c"])}


async def live_level(sym, entry, sl, direction, now):
    """Nearest unswept W fractal for a live order (None → keep the take)."""
    from candles import get_candles
    from core import get_settings
    from engine import engine_params
    try:
        wb = (await get_candles(sym, "W", 200))[0]
    except Exception:  # noqa: BLE001
        return None
    w = Levels(wb, engine_params(await get_settings())).at(now, entry, direction)
    return w if valid(w, entry, sl, direction) else None
