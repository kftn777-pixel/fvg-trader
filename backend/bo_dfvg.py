"""Rule 'D FVG on the way to target': if a D FVG lies within 1/3 of the path to TP, wait until price enters it and closes
an H4 body beyond its far edge (enter at market, SL re-placed behind nearest H4 fractal, TP unchanged, R:R >= 2);
a body close back beyond the near edge (or no exit within WAIT bars) cancels the trade."""
from analysis import fvgs, atr
import breakout as bo
from engine import H4

WAIT = 30
SHARE = 1 / 3
RID = "dfvg"
LABEL = "Дневной FVG на пути к цели (ближе 1/3)"
STATUS = {"dfvg_wait": "ждёт выхода из D FVG", "dfvg_cancel": "отменена (D FVG)", "dfvg_low_rr": "отменена (R:R < 2 после D FVG)",
          "dfvg_expired": "отменена (нет выхода из D FVG)"}


def zone(h4, d, tr):
    long_ = tr["direction"] == "long"
    k = bo._i(h4, tr["order_t"])
    e, tp = tr["entry"], tr["tp"]
    path = abs(tp - e)
    zs = fvgs(bo._closed(d, h4[k]["t"] + H4, 86400))
    if long_:
        c = [z for z in zs if z["top"] > e and z["top"] < tp and max(z["bottom"] - e, 0) < path * SHARE]
        return min(c, key=lambda z: z["bottom"]) if c else None
    c = [z for z in zs if z["bottom"] < e and z["bottom"] > tp and max(e - z["top"], 0) < path * SHARE]
    return max(c, key=lambda z: z["top"]) if c else None


def _enter(h4, ev, base, j, z, E):
    long_ = base["direction"] == "long"
    sg = 1 if long_ else -1
    entry = h4[j]["c"]
    sl, has_frac = bo.stop_level(h4, ev, j, entry, long_)
    buf = E["sl_buffer_atr"] * atr(h4[max(0, j - 15): j + 1]) if E["sl_buffer_atr"] else 0
    risk = abs(entry - sl) * E.get("sl_mult", 1.0) + buf
    tr = {**base, "entry": entry, "entry_t": h4[j]["t"], "order_t": h4[j]["t"], "mode": "market", "status": "open", "result_r": None,
          "exit_t": None, "sl_label": ("H4 фрактал" if has_frac else "экстремум после пробоя") + " (после выхода из D FVG)"}
    tr.pop("sl_final", None)
    rr = round(abs(base["tp"] - entry) / risk, 2) if risk > 0 else 0
    if (entry - sl) * sg <= 0 or (base["tp"] - entry) * sg <= 0 or rr < bo.MIN_RR:
        return {**tr, "status": "dfvg_low_rr", "entry_t": None, "sl": entry - sg * risk, "rr": rr or None}
    return bo.walk_trade(h4, {**tr, "sl": entry - sg * risk, "rr": rr})


def effective(ev, h4, d, w, E):
    base = ev.get("trade") or {}
    if not base.get("rr") or not base.get("order_t") or not ev.get("fvg"):
        return None
    z = zone(h4, d, base)
    if not z:
        return None
    long_ = base["direction"] == "long"
    k = bo._i(h4, base["order_t"])
    info = {"zone": {"top": z["top"], "bottom": z["bottom"], "t": z["t"]}, "signal_t": base["order_t"], "signal_entry": base["entry"],
            "signal_sl": base["sl"], "touched_t": None}
    inside = z["bottom"] <= h4[k]["c"] <= z["top"]
    if inside:
        info["touched_t"] = h4[k]["t"]
    wait = {**base, "status": "dfvg_wait", "entry_t": None, "result_r": None, "exit_t": None, "dfvg": info}
    for j in range(k + 1, min(len(h4), k + 1 + WAIT)):
        b = h4[j]
        if not info["touched_t"]:
            if (b["l"] <= base["sl"]) if long_ else (b["h"] >= base["sl"]):
                return {**wait, "status": "dfvg_cancel", "exit_t": b["t"], "dfvg": {**info, "why": "стоп сигнала до захода в D FVG"}}
            if (b["h"] >= z["bottom"]) if long_ else (b["l"] <= z["top"]):
                info["touched_t"] = b["t"]
            else:
                continue
        far = (b["c"] > z["top"]) if long_ else (b["c"] < z["bottom"])
        near = (b["c"] < z["bottom"]) if long_ else (b["c"] > z["top"])
        if far:
            return {**_enter(h4, ev, base, j, z, E), "dfvg": {**info, "exit_t": b["t"]}}
        if near:
            return {**wait, "status": "dfvg_cancel", "exit_t": b["t"], "dfvg": {**info, "why": "закрепление телом обратно за ближним краем"}}
    if len(h4) - k - 1 >= WAIT:
        return {**wait, "status": "dfvg_expired", "exit_t": h4[k + WAIT]["t"], "dfvg": {**info, "why": f"нет выхода за {WAIT} свечей H4"}}
    return wait
