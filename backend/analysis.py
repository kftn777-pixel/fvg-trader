"""Closed-bar market structure: Williams fractals, FVG with partial mitigation, phase."""


def fractals(c, p=2):
    highs, lows = [], []
    for i in range(p, len(c) - p):
        h, lo = c[i]["h"], c[i]["l"]
        if all(h > c[j]["h"] for j in range(i - p, i)) and all(h >= c[j]["h"] for j in range(i + 1, i + p + 1)):
            highs.append({"i": i, "t": c[i]["t"], "price": h, "swept": any(c[j]["h"] > h for j in range(i + p + 1, len(c)))})
        if all(lo < c[j]["l"] for j in range(i - p, i)) and all(lo <= c[j]["l"] for j in range(i + 1, i + p + 1)):
            lows.append({"i": i, "t": c[i]["t"], "price": lo, "swept": any(c[j]["l"] < lo for j in range(i + p + 1, len(c)))})
    return highs, lows


def fvgs(c, min_size=0.0):
    """Returns live (not fully mitigated) FVGs with remaining zone."""
    live = []
    for i in range(2, len(c)):
        a, b = c[i - 2], c[i]
        if b["l"] > a["h"] and b["l"] - a["h"] > min_size:
            z = {"dir": "bull", "top": b["l"], "bottom": a["h"]}
        elif b["h"] < a["l"] and a["l"] - b["h"] > min_size:
            z = {"dir": "bear", "top": a["l"], "bottom": b["h"]}
        else:
            continue
        z.update({"t": a["t"], "i": i - 1, "orig_top": z["top"], "orig_bottom": z["bottom"]})
        filled = False
        for j in range(i + 1, len(c)):
            if z["dir"] == "bull":
                if c[j]["l"] <= z["bottom"]:
                    filled = True
                    break
                z["top"] = min(z["top"], c[j]["l"])
            else:
                if c[j]["h"] >= z["top"]:
                    filled = True
                    break
                z["bottom"] = max(z["bottom"], c[j]["h"])
        if not filled:
            z["partial"] = z["top"] != z["orig_top"] or z["bottom"] != z["orig_bottom"]
            live.append(z)
    return live


def atr(c, n=14):
    if len(c) < n + 1:
        return (c[-1]["h"] - c[-1]["l"]) if c else 0
    trs = [max(c[i]["h"] - c[i]["l"], abs(c[i]["h"] - c[i - 1]["c"]), abs(c[i]["l"] - c[i - 1]["c"])) for i in range(len(c) - n, len(c))]
    return sum(trs) / n


def nearest_w_fractals(w, price, lookback=52):
    highs, lows = fractals(w)
    start = len(w) - lookback
    ups = [f for f in highs if f["i"] >= start and not f["swept"] and f["price"] > price]
    downs = [f for f in lows if f["i"] >= start and not f["swept"] and f["price"] < price]
    up = min(ups, key=lambda f: f["price"]) if ups else None
    down = max(downs, key=lambda f: f["price"]) if downs else None
    return up, down, highs, lows


def market_phase(w):
    if len(w) < 20:
        return {"phase": "undefined", "bias": None}
    highs, lows = fractals(w)
    n = len(w)
    hs = [f for f in highs if f["i"] >= n - 13]
    ls = [f for f in lows if f["i"] >= n - 13]
    live = fvgs(w)
    bull_fvg = any(z["dir"] == "bull" for z in live)
    bear_fvg = any(z["dir"] == "bear" for z in live)
    up = len(hs) >= 2 and len(ls) >= 2 and hs[-1]["price"] > hs[-2]["price"] and ls[-1]["price"] > ls[-2]["price"]
    down = len(hs) >= 2 and len(ls) >= 2 and hs[-1]["price"] < hs[-2]["price"] and ls[-1]["price"] < ls[-2]["price"]
    if up:
        if ls[-1]["swept"] and bull_fvg:
            return {"phase": "correction", "bias": "up"}
        if bull_fvg:
            return {"phase": "trend", "bias": "up"}
    if down:
        if hs[-1]["swept"] and bear_fvg:
            return {"phase": "correction", "bias": "down"}
        if bear_fvg:
            return {"phase": "trend", "bias": "down"}
    struct_h = max(highs[-3:], key=lambda f: f["price"]) if highs else None
    struct_l = min(lows[-3:], key=lambda f: f["price"]) if lows else None
    if struct_h and struct_l and not struct_h["swept"] and not struct_l["swept"]:
        return {"phase": "range", "bias": None}
    return {"phase": "undefined", "bias": None}
