"""Strategy-tester DSL: a JSON spec of ready blocks (indicators, candle patterns, fractals, FVG, sessions, stops / targets in R or ATR) →
signals on closed bars (higher timeframes only from bars already closed — no lookahead) → simulated trades. One position per symbol;
stop and take in the same bar → the stop (conservative); spread is charged in R."""
import json
import math

import numpy as np

TF_SEC = {"H1": 3600, "H4": 14400, "D1": 86400, "W1": 604800}
SRC = {"close", "open", "high", "low", "ema", "sma", "rsi", "atr", "highest", "lowest", "bb_upper", "bb_lower", "bb_mid", "macd", "macd_signal",
       "macd_hist", "stoch_k", "stoch_d", "adx", "body", "range", "value"}
PATTERNS = {"bull_fvg", "bear_fvg", "bull_engulfing", "bear_engulfing", "pin_bull", "pin_bear", "inside_bar", "outside_bar", "candle_bull",
            "candle_bear", "fractal_break_up", "fractal_break_down", "breakout_up", "breakout_down"}
OPS = {">", "<", ">=", "<=", "crosses_above", "crosses_below"}
STOPS = {"atr", "swing", "fractal", "pct"}
TARGETS = {"rr", "atr", "swing", "none"}
MAX_TRADES = 20000


class SpecError(ValueError):
    pass


# ---------- indicators ----------
def _ema(x, n):
    out, a, v = np.full(len(x), np.nan), 2 / (n + 1), np.nan
    for i, xi in enumerate(x):
        if math.isnan(xi):
            continue
        v = xi if math.isnan(v) else a * xi + (1 - a) * v
        out[i] = v
    out[: n - 1] = np.nan
    return out


def _sma(x, n):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def _rma(x, n):
    out, v = np.full(len(x), np.nan), np.nan
    for i, xi in enumerate(x):
        if i < n - 1 or math.isnan(xi):
            continue
        v = np.nanmean(x[i - n + 1: i + 1]) if math.isnan(v) else (v * (n - 1) + xi) / n
        out[i] = v
    return out


def _tr(h, l, c):
    pc = np.concatenate([[c[0]], c[:-1]])
    return np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))


def _roll(x, n, f):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        w = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = f(w, axis=1)
    return out


def _rsi(c, n):
    d = np.diff(c, prepend=c[0])
    up, dn = _rma(np.maximum(d, 0), n), _rma(np.maximum(-d, 0), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(dn == 0, 100.0, 100 - 100 / (1 + up / dn))


def _adx(h, l, c, n):
    up, dn = np.diff(h, prepend=h[0]), -np.diff(l, prepend=l[0])
    pdm, mdm = np.where((up > dn) & (up > 0), up, 0.0), np.where((dn > up) & (dn > 0), dn, 0.0)
    atr = _rma(_tr(h, l, c), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi, mdi = 100 * _rma(pdm, n) / atr, 100 * _rma(mdm, n) / atr
        dx = 100 * abs(pdi - mdi) / (pdi + mdi)
    return _rma(np.nan_to_num(dx), n)


def _fractal_levels(h, l, p):
    """Last confirmed fractal high / low known at each bar (a fractal at j is confirmed at j + p)."""
    n = len(h)
    hi, lo = np.full(n, np.nan), np.full(n, np.nan)
    ch = cl = np.nan
    for i in range(n):
        j = i - p
        if j - p >= 0:
            if h[j] == max(h[j - p: j + p + 1]):
                ch = h[j]
            if l[j] == min(l[j - p: j + p + 1]):
                cl = l[j]
        hi[i], lo[i] = ch, cl
    return hi, lo


class Series:
    """Bars of one timeframe as arrays + cached indicators."""
    def __init__(self, bars, tf):
        self.tf, self.n = tf, len(bars)
        self.t = np.array([b["t"] for b in bars], dtype=np.int64)
        self.o, self.h, self.l, self.c = (np.array([b[k] for b in bars], dtype=float) for k in "ohlc")
        self._m = {}

    def get(self, key, fn):
        if key not in self._m:
            self._m[key] = fn()
        return self._m[key]

    def atr(self, n=14):
        return self.get(("atr", n), lambda: _rma(_tr(self.h, self.l, self.c), n))

    def ind(self, op):
        s, n = op["src"], int(op.get("period") or 14)
        if s in ("close", "open", "high", "low"):
            return {"close": self.c, "open": self.o, "high": self.h, "low": self.l}[s]
        k = (s, n, op.get("dev"), op.get("fast"), op.get("slow"), op.get("signal"))
        f = {
            "ema": lambda: _ema(self.c, n), "sma": lambda: _sma(self.c, n), "rsi": lambda: _rsi(self.c, n), "atr": lambda: self.atr(n),
            "highest": lambda: _roll(self.h, n, np.max), "lowest": lambda: _roll(self.l, n, np.min),
            "bb_mid": lambda: _sma(self.c, n), "bb_upper": lambda: _sma(self.c, n) + float(op.get("dev") or 2) * _roll(self.c, n, np.std),
            "bb_lower": lambda: _sma(self.c, n) - float(op.get("dev") or 2) * _roll(self.c, n, np.std),
            "macd": lambda: self._macd(op)[0], "macd_signal": lambda: self._macd(op)[1], "macd_hist": lambda: self._macd(op)[0] - self._macd(op)[1],
            "stoch_k": lambda: self._stoch(n)[0], "stoch_d": lambda: self._stoch(n)[1], "adx": lambda: _adx(self.h, self.l, self.c, n),
            "body": lambda: abs(self.c - self.o), "range": lambda: self.h - self.l,
        }[s]
        return self.get(k, f)

    def _macd(self, op):
        fa, sl, sg = int(op.get("fast") or 12), int(op.get("slow") or 26), int(op.get("signal") or 9)

        def calc():
            m = _ema(self.c, fa) - _ema(self.c, sl)
            return m, _ema(np.nan_to_num(m), sg)
        return self.get(("macd", fa, sl, sg), calc)

    def _stoch(self, n):
        def calc():
            hh, ll = _roll(self.h, n, np.max), _roll(self.l, n, np.min)
            with np.errstate(divide="ignore", invalid="ignore"):
                k = 100 * (self.c - ll) / (hh - ll)
            return k, _sma(np.nan_to_num(k, nan=50.0), 3)
        return self.get(("stoch", n), calc)

    def pattern(self, p):
        name, h, l, c, o = p["pattern"], self.h, self.l, self.c, self.o
        prev = lambda x: np.concatenate([[np.nan], x[:-1]])  # noqa: E731
        prev2 = lambda x: np.concatenate([[np.nan, np.nan], x[:-2]])  # noqa: E731
        body, rng = abs(c - o), h - l
        with np.errstate(invalid="ignore"):
            if name in ("bull_fvg", "bear_fvg"):
                m = float(p.get("min_atr") or 0) * self.atr()
                return (l > prev2(h)) & (l - prev2(h) >= m) if name == "bull_fvg" else (h < prev2(l)) & (prev2(l) - h >= m)
            if name == "bull_engulfing":
                return (c > o) & (prev(c) < prev(o)) & (c >= prev(o)) & (o <= prev(c))
            if name == "bear_engulfing":
                return (c < o) & (prev(c) > prev(o)) & (c <= prev(o)) & (o >= prev(c))
            if name == "pin_bull":
                lw = np.minimum(o, c) - l
                return (lw >= 2 * body) & (lw >= 0.6 * rng) & (rng > 0)
            if name == "pin_bear":
                uw = h - np.maximum(o, c)
                return (uw >= 2 * body) & (uw >= 0.6 * rng) & (rng > 0)
            if name == "inside_bar":
                return (h < prev(h)) & (l > prev(l))
            if name == "outside_bar":
                return (h > prev(h)) & (l < prev(l))
            if name == "candle_bull":
                return c > o
            if name == "candle_bear":
                return c < o
            if name in ("fractal_break_up", "fractal_break_down"):
                hi, lo = self.get(("frac", int(p.get("period") or 2)), lambda: _fractal_levels(h, l, int(p.get("period") or 2)))
                return (c > prev(hi)) & (prev(c) <= prev(hi)) if name == "fractal_break_up" else (c < prev(lo)) & (prev(c) >= prev(lo))
            n = int(p.get("period") or 20)
            if name == "breakout_up":
                return c > prev(_roll(h, n, np.max))
            if name == "breakout_down":
                return c < prev(_roll(l, n, np.min))
        raise SpecError(f"неизвестный паттерн {name}")


# ---------- spec ----------
def _check_op(x, where):
    if not isinstance(x, dict) or x.get("src") not in SRC:
        raise SpecError(f"{where}: нужен источник из {sorted(SRC)}")
    if x["src"] == "value" and not isinstance(x.get("value"), (int, float)):
        raise SpecError(f"{where}: для src=value нужно число value")
    if x.get("tf") and x["tf"] not in ("D1", "W1", "H4"):
        raise SpecError(f"{where}: tf только H4, D1 или W1")


def _check_cond(c, where):
    if not isinstance(c, dict):
        raise SpecError(f"{where}: условие должно быть объектом")
    if "pattern" in c:
        if c["pattern"] not in PATTERNS:
            raise SpecError(f"{where}: паттерн {c['pattern']} не поддерживается")
        return
    if c.get("op") not in OPS:
        raise SpecError(f"{where}: оператор из {sorted(OPS)}")
    _check_op(c.get("a"), f"{where}.a")
    _check_op(c.get("b"), f"{where}.b")


def validate(spec):
    if not isinstance(spec, dict):
        raise SpecError("стратегия должна быть объектом JSON")
    s = {"name": str(spec.get("name") or "Стратегия")[:60], "summary": str(spec.get("summary") or "")[:600],
         "timeframe": spec.get("timeframe") or "H4", "sides": spec.get("sides") or "both",
         "long": spec.get("long") or [], "short": spec.get("short") or [], "exit_long": spec.get("exit_long") or [],
         "exit_short": spec.get("exit_short") or [], "entry": spec.get("entry") or {"type": "market"},
         "stop": spec.get("stop") or {"type": "atr", "mult": 1.5}, "target": spec.get("target") or {"type": "rr", "value": 2},
         "max_bars": int(spec.get("max_bars") or 0), "breakeven_r": float(spec.get("breakeven_r") or 0), "trail_atr": float(spec.get("trail_atr") or 0),
         "hours_utc": spec.get("hours_utc") or [0, 24], "weekdays": spec.get("weekdays") or [0, 1, 2, 3, 4, 5, 6]}
    if s["timeframe"] not in ("H1", "H4", "D1"):
        raise SpecError("timeframe: H1, H4 или D1")
    if s["sides"] not in ("long", "short", "both"):
        raise SpecError("sides: long, short или both")
    if s["sides"] in ("long", "both") and not s["long"] or s["sides"] in ("short", "both") and not s["short"]:
        raise SpecError("нет условий входа для выбранного направления")
    for k in ("long", "short", "exit_long", "exit_short"):
        if not isinstance(s[k], list):
            raise SpecError(f"{k}: нужен список условий")
        for i, c in enumerate(s[k]):
            _check_cond(c, f"{k}[{i}]")
    if s["entry"].get("type") not in ("market", "limit"):
        raise SpecError("entry.type: market или limit")
    if s["entry"]["type"] == "limit" and s["entry"].get("at"):
        _check_op(s["entry"]["at"], "entry.at")
    if s["stop"].get("type") not in STOPS:
        raise SpecError(f"stop.type из {sorted(STOPS)}")
    if s["target"].get("type") not in TARGETS:
        raise SpecError(f"target.type из {sorted(TARGETS)}")
    h = s["hours_utc"]
    if not (isinstance(h, list) and len(h) == 2 and 0 <= h[0] <= 24 and 0 <= h[1] <= 24):
        raise SpecError("hours_utc: [от, до] в часах UTC")
    return s


# ---------- evaluation ----------
class Ctx:
    """One symbol: base series + higher timeframes mapped to the base bars (last bar closed before the base bar closes)."""
    def __init__(self, base, htf):
        self.b, self.htf, self._map = base, htf, {}
        self.close_t = base.t + TF_SEC[base.tf]

    def _idx(self, tf):
        if tf not in self._map:
            s = self.htf[tf]
            self._map[tf] = np.searchsorted(s.t + TF_SEC[tf], self.close_t, side="right") - 1
        return self._map[tf]

    def _on(self, tf, arr, shift):
        if not tf or tf == self.b.tf:
            return np.concatenate([np.full(shift, np.nan if arr.dtype != bool else False), arr[: len(arr) - shift]]) if shift else arr
        if tf not in self.htf:
            raise SpecError(f"нет данных таймфрейма {tf}")
        j = self._idx(tf) - shift
        ok = j >= 0
        out = np.where(ok, arr[np.clip(j, 0, None)], np.nan if arr.dtype != bool else False)
        return out.astype(bool) if arr.dtype == bool else out

    def operand(self, op):
        if op["src"] == "value":
            return np.full(self.b.n, float(op["value"]))
        s = self.b if not op.get("tf") or op["tf"] == self.b.tf else self.htf.get(op["tf"])
        if s is None:
            raise SpecError(f"нет данных таймфрейма {op['tf']}")
        v = self._on(op.get("tf"), s.ind(op), int(op.get("shift") or 0)) * float(op.get("mult") or 1)
        return v + float(op.get("plus_atr") or 0) * self.b.atr()

    def cond(self, c):
        if "pattern" in c:
            s = self.b if not c.get("tf") or c["tf"] == self.b.tf else self.htf.get(c["tf"])
            if s is None:
                raise SpecError(f"нет данных таймфрейма {c['tf']}")
            return np.nan_to_num(self._on(c.get("tf"), np.asarray(s.pattern(c), dtype=bool), int(c.get("shift") or 0))).astype(bool)
        a, b = self.operand(c["a"]), self.operand(c["b"])
        with np.errstate(invalid="ignore"):
            if c["op"] in (">", "<", ">=", "<="):
                return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[c["op"]]
            pa, pb = np.concatenate([[np.nan], a[:-1]]), np.concatenate([[np.nan], b[:-1]])
            return (a > b) & (pa <= pb) if c["op"] == "crosses_above" else (a < b) & (pa >= pb)

    def all_of(self, conds):
        m = np.ones(self.b.n, dtype=bool)
        for c in conds:
            m &= self.cond(c)
        return m


def _stop(spec, ctx, i, d, e):
    st, b, a = spec["stop"], ctx.b, ctx.b.atr()[i]
    if math.isnan(a):
        return None
    buf = float(st.get("buffer_atr") or 0) * a
    if st["type"] == "atr":
        return e - d * float(st.get("mult") or 1.5) * a
    if st["type"] == "pct":
        return e * (1 - d * float(st.get("value") or 1) / 100)
    if st["type"] == "swing":
        n = int(st.get("lookback") or 10)
        lo = max(0, i - n + 1)
        return (b.l[lo: i + 1].min() - buf) if d == 1 else (b.h[lo: i + 1].max() + buf)
    hi, lo = b.get(("frac", int(st.get("period") or 2)), lambda: _fractal_levels(b.h, b.l, int(st.get("period") or 2)))
    v = lo[i] if d == 1 else hi[i]
    return None if math.isnan(v) else v - d * buf


def _target(spec, ctx, i, d, e, risk):
    tg, b = spec["target"], ctx.b
    if tg["type"] == "none":
        return None
    if tg["type"] == "rr":
        return e + d * float(tg.get("value") or 2) * risk
    if tg["type"] == "atr":
        return e + d * float(tg.get("mult") or 3) * b.atr()[i]
    n = int(tg.get("lookback") or 20)
    lv = b.h[max(0, i - n + 1): i + 1].max() if d == 1 else b.l[max(0, i - n + 1): i + 1].min()
    return lv if (lv - e) * d > 0.5 * risk else e + d * float(tg.get("fallback_rr") or 2) * risk


def signals(spec, ctx, start_t):
    b = ctx.b
    hours = np.array([(t // 3600) % 24 for t in b.t])
    wd = np.array([((t // 86400) + 3) % 7 for t in b.t])
    h0, h1 = spec["hours_utc"]
    hmask = (hours >= h0) & (hours < h1) if h0 < h1 else (hours >= h0) | (hours < h1)
    ok = hmask & np.isin(wd, spec["weekdays"]) & (b.t >= start_t)
    lg = ctx.all_of(spec["long"]) & ok if spec["sides"] in ("long", "both") else np.zeros(b.n, bool)
    sh = ctx.all_of(spec["short"]) & ok if spec["sides"] in ("short", "both") else np.zeros(b.n, bool)
    xl = ctx.all_of(spec["exit_long"]) if spec["exit_long"] else np.zeros(b.n, bool)
    xs = ctx.all_of(spec["exit_short"]) if spec["exit_short"] else np.zeros(b.n, bool)
    return lg & ~sh, sh & ~lg, xl, xs


def simulate(spec, ctx, start_t, spread=0.0, upto=None):
    """Trades of one symbol. Market — at the signal bar close; limit — from the next bar for entry.expire_bars bars."""
    b = ctx.b
    lg, sh, xl, xs = signals(spec, ctx, start_t)
    ent, out, i, n = spec["entry"], [], 0, b.n if upto is None else upto
    lim_at = ctx.operand(ent["at"]) if ent["type"] == "limit" and ent.get("at") else None
    while i < n - 1 and len(out) < MAX_TRADES:
        if not (lg[i] or sh[i]):
            i += 1
            continue
        d = 1 if lg[i] else -1
        a = b.atr()[i]
        e, fill = b.c[i], i
        if ent["type"] == "limit":
            e = lim_at[i] if lim_at is not None else b.c[i] - d * float(ent.get("offset_atr") or 0.5) * a
            if math.isnan(e):
                i += 1
                continue
            fill = next((j for j in range(i + 1, min(n, i + 1 + int(ent.get("expire_bars") or 5))) if (b.l[j] <= e if d == 1 else b.h[j] >= e)), None)
            if fill is None:
                i += 1
                continue
        sl = _stop(spec, ctx, i, d, e)
        if sl is None or (e - sl) * d <= 0:
            i += 1
            continue
        risk = abs(e - sl)
        tp = _target(spec, ctx, i, d, e, risk)
        tr = _walk(spec, ctx, fill, d, e, sl, tp, risk, xl if d == 1 else xs, n, limit_bar=ent["type"] == "limit")
        tr.update(signal_t=int(b.t[i]), entry_t=int(b.t[fill]) + (TF_SEC[b.tf] if ent["type"] == "market" else 0), direction="long" if d == 1 else "short",
                  entry=float(e), sl=float(sl), tp=None if tp is None else float(tp), rr=None if tp is None else round(float(abs(tp - e) / risk), 2), bars=int(tr["bars"]))
        tr["r"] = round(float(tr["r_gross"] - spread / risk), 3)
        tr["r_gross"] = float(tr["r_gross"])
        out.append(tr)
        i = max(tr["exit_i"], i) + 1
    return out


def _walk(spec, ctx, fill, d, e, sl, tp, risk, xmask, n, limit_bar):
    b, be_r, trail, mx = ctx.b, spec["breakeven_r"], spec["trail_atr"], spec["max_bars"]
    cur, be, best = sl, False, e
    j0 = fill if limit_bar else fill + 1
    for j in range(j0, n):
        hi, lo = b.h[j], b.l[j]
        if (lo <= cur) if d == 1 else (hi >= cur):
            return {"exit_i": j, "exit_t": int(b.t[j]), "exit": float(cur), "outcome": "be" if be and abs(cur - e) < 1e-12 else "sl",
                    "r_gross": (cur - e) * d / risk, "bars": j - fill}
        if tp is not None and ((hi >= tp) if d == 1 else (lo <= tp)) and not (limit_bar and j == fill):
            return {"exit_i": j, "exit_t": int(b.t[j]), "exit": float(tp), "outcome": "tp", "r_gross": (tp - e) * d / risk, "bars": j - fill}
        if xmask[j] or (mx and j - fill >= mx):
            return {"exit_i": j, "exit_t": int(b.t[j]) + TF_SEC[b.tf], "exit": float(b.c[j]), "outcome": "exit" if xmask[j] else "time",
                    "r_gross": (b.c[j] - e) * d / risk, "bars": j - fill}
        best = max(best, hi) if d == 1 else min(best, lo)
        if be_r and not be and (best - e) * d >= be_r * risk:
            cur, be = (max(cur, e) if d == 1 else min(cur, e)), True
        if trail:
            a = b.atr()[j]
            if not math.isnan(a):
                cur = max(cur, b.c[j] - trail * a) if d == 1 else min(cur, b.c[j] + trail * a)
    j = n - 1
    return {"exit_i": j, "exit_t": int(b.t[j]) + TF_SEC[b.tf], "exit": float(b.c[j]), "outcome": "open", "r_gross": (b.c[j] - e) * d / risk, "bars": j - fill}


def htf_needed(spec):
    out = set()
    for k in ("long", "short", "exit_long", "exit_short"):
        for c in spec[k]:
            out |= {x.get("tf") for x in (c, c.get("a") or {}, c.get("b") or {}) if isinstance(x, dict) and x.get("tf")}
    if spec["entry"].get("at", {}).get("tf"):
        out.add(spec["entry"]["at"]["tf"])
    return {x for x in out if x != spec["timeframe"]}


def key(spec):
    return json.dumps(spec, sort_keys=True, ensure_ascii=False)
