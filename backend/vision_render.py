"""Detailed 224x224 RGB 'screenshot' before entry: H4 (top, 56 bars) + W (bottom, 32 weeks) with FVG boxes,
unswept fractal lines and the trade's TP/SL. Shorts are rendered price-mirrored so every trade looks like a long."""
from bisect import bisect_right
from PIL import Image, ImageDraw

S = 224
H4_N, W_N = 56, 32
TOP, GAP = 150, 4
BG, BULL, BEAR = (14, 14, 16), (16, 185, 129), (239, 68, 68)
FVG_UP, FVG_DN = (24, 52, 92), (78, 28, 32)
FR_HI, FR_LO = (59, 130, 246), (217, 119, 6)
TP_C, SL_C = (52, 211, 153), (248, 113, 113)


def _mirror(bars):
    return [{"t": b["t"], "o": -b["o"], "h": -b["l"], "l": -b["h"], "c": -b["c"]} for b in bars]


def _fvgs(bars):
    n = len(bars)
    rng = sum(b["h"] - b["l"] for b in bars) / max(n, 1)
    out = []
    for i in range(2, n):
        a, b = bars[i - 2], bars[i]
        if b["l"] > a["h"] and b["l"] - a["h"] > 0.1 * rng:
            top, bot, s = b["l"], a["h"], 1
        elif b["h"] < a["l"] and a["l"] - b["h"] > 0.1 * rng:
            top, bot, s = a["l"], b["h"], -1
        else:
            continue
        end = next((j for j in range(i + 1, n) if (bars[j]["l"] <= bot if s > 0 else bars[j]["h"] >= top)), n)
        out.append((i - 1, end, top, bot, s))
    return out


def _fractals(bars):
    n, out = len(bars), []
    for i in range(2, n - 2):
        nb = [bars[j] for j in (i - 2, i - 1, i + 1, i + 2)]
        if bars[i]["h"] > max(x["h"] for x in nb):
            p = bars[i]["h"]
            out.append((i, next((j for j in range(i + 3, n) if bars[j]["h"] > p), n), p, 1))
        if bars[i]["l"] < min(x["l"] for x in nb):
            p = bars[i]["l"]
            out.append((i, next((j for j in range(i + 3, n) if bars[j]["l"] < p), n), p, -1))
    return out


def _panel(dr, bars, y0, h, px, body, levels=(), frac=True):
    hi = max([b["h"] for b in bars] + list(levels))
    lo = min([b["l"] for b in bars] + list(levels))
    pad = (hi - lo) * 0.04 or 1e-9
    hi, lo = hi + pad, lo - pad
    y = lambda p: y0 + (hi - p) / (hi - lo) * (h - 1)  # noqa: E731
    off = S - len(bars) * px
    x = lambda i: off + i * px  # noqa: E731
    for i0, end, top, bot, s in _fvgs(bars):
        dr.rectangle([x(i0), y(top), min(S - 1, x(end) - 1), y(bot)], fill=FVG_UP if s > 0 else FVG_DN)
    if frac:
        for i, end, p, s in _fractals(bars):
            dr.line([x(i), y(p), min(S - 1, x(end)), y(p)], fill=FR_HI if s > 0 else FR_LO, width=1)
    for i, b in enumerate(bars):
        c = BULL if b["c"] >= b["o"] else BEAR
        cx = x(i) + body // 2
        dr.line([cx, y(b["h"]), cx, y(b["l"])], fill=c, width=1)
        t, bt = sorted((y(b["o"]), y(b["c"])))
        dr.rectangle([x(i), t, x(i) + body - 1, max(bt, t + 1)], fill=c)
    return y


def render(h4, w, k, levels=None, d=1):
    """PIL image or None. levels=(tp, sl)."""
    if k < H4_N:
        return None
    t = h4[k]["t"]
    j = bisect_right(w, t + 14400 - 7 * 86400, key=lambda b: b["t"])
    wk = w[max(0, j - W_N): j]
    if len(wk) < W_N // 2:
        return None
    bars = h4[k - H4_N + 1: k + 1]
    lv = [x for x in (levels or ()) if x]
    if d == -1:
        bars, wk, lv = _mirror(bars), _mirror(wk), [-x for x in lv]
    rng = max(b["h"] for b in bars) - min(b["l"] for b in bars)
    lv = [x for x in lv if min(b["l"] for b in bars) - 3 * rng < x < max(b["h"] for b in bars) + 3 * rng]
    img = Image.new("RGB", (S, S), BG)
    dr = ImageDraw.Draw(img)
    y = _panel(dr, bars, 0, TOP, 4, 3, lv)
    if len(lv) == 2:
        dr.line([0, y(lv[0]), S - 1, y(lv[0])], fill=TP_C, width=2)
        dr.line([0, y(lv[1]), S - 1, y(lv[1])], fill=SL_C, width=2)
    dr.line([0, TOP + GAP // 2, S - 1, TOP + GAP // 2], fill=(50, 50, 55), width=1)
    _panel(dr, wk, TOP + GAP, S - TOP - GAP, 7, 5, frac=False)
    return img
