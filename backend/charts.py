import io
from bisect import bisect_left
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import mplfinance as mpf  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from core import PHASE_NAMES, STRATEGY_NAMES  # noqa: E402
from cbrates import align  # noqa: E402
from bankrates import align_bank  # noqa: E402

BG = "#dbdbdb"
FG = "#131722"
UP, DOWN = "#089981", "#F23645"
COL = {"w": "#eab308", "d": "#f97316", "h4": "#3b82f6", "frac": "#a855f7"}
STYLE = mpf.make_mpf_style(
    base_mpf_style="yahoo", facecolor=BG, figcolor=BG, edgecolor="#D1D4DC", gridstyle="",
    marketcolors=mpf.make_marketcolors(up="#ffffff", down="#000000", wick="#000000", edge="#000000"),
    rc={"axes.labelcolor": "#434651", "xtick.color": "#434651", "ytick.color": "#434651", "font.size": 9},
)


def _df(c):
    return pd.DataFrame(
        {"Open": [x["o"] for x in c], "High": [x["h"] for x in c], "Low": [x["l"] for x in c], "Close": [x["c"] for x in c]},
        index=pd.to_datetime([x["t"] for x in c], unit="s"),
    )


def _zones(ax, zones, times, color, label, alpha=0.2):
    n = len(times)
    y0, y1 = ax.get_ylim()
    for z in zones:
        if z["top"] < y0 or z["bottom"] > y1:
            continue
        x0 = max(bisect_left(times, z["t"]), 0) - 0.5
        ax.add_patch(Rectangle((x0, z["bottom"]), n - x0, z["top"] - z["bottom"], facecolor=color, alpha=alpha,
                               edgecolor=color, linewidth=0.6))
        ax.text(n - 0.5, (z["top"] + z["bottom"]) / 2, f" {label}", color=color, fontsize=7, va="center", clip_on=True)


CB_COLOR = "#2563eb"


def _cb_values(ctx, times):
    vals = align(ctx.get("cb"), times)
    return vals if any(v is not None for v in vals) else []


def _cb_plot(ax, ctx, vals):
    if not vals:
        return
    xs = [i for i, v in enumerate(vals) if v is not None]
    ax.plot(xs, [vals[i] for i in xs], color=CB_COLOR, linewidth=3, solid_capstyle="round", zorder=4)
    ax.text(0.99, 0.03, f"Курс ЦБ ({ctx['cb']['label']}): {vals[xs[-1]]:.5g}", transform=ax.transAxes, ha="right",
            color=CB_COLOR, fontsize=9, fontweight="bold", bbox={"facecolor": BG, "edgecolor": CB_COLOR, "pad": 2})


BANK_COLOR = "#0891b2"


def _bank_values(ctx, times):
    vals = align_bank(ctx.get("bank"), times)
    return vals if any(v is not None for v in vals) else []


def _bank_plot(ax, ctx, vals):
    if not vals:
        return
    xs = [i for i, v in enumerate(vals) if v is not None]
    if len(xs) == 1:
        xs = [max(xs[0] - 3, 0)] + xs
    for idx, lw, ls in ((1, 3, (0, (4, 3))), (2, 3, (0, (4, 3))), (3, 1.2, "-")):
        ys = [vals[i][idx] if vals[i] else vals[xs[-1]][idx] for i in xs]
        ax.plot(xs, ys, color=BANK_COLOR, linewidth=lw, linestyle=ls, zorder=4)
    b, s_, m = vals[xs[-1]][1:4]
    ax.text(0.99, 0.10, f"Банки ({', '.join(ctx['bank']['banks'])}): пок. {b:.5g} · ср. {m:.5g} · прод. {s_:.5g}",
            transform=ax.transAxes, ha="right", color=BANK_COLOR, fontsize=9, bbox={"facecolor": BG, "edgecolor": BANK_COLOR, "pad": 2})


def _bank_levels(vals):
    return [x for v in vals if v for x in (v[1], v[2])]


def _last_frac(ctx, kind):
    arr, near = (ctx.get("w_lows"), ctx["frac_down"]) if kind == "low" else (ctx.get("w_highs"), ctx["frac_up"])
    f = arr[-1] if arr else None
    if not f or (near and f["price"] == near["price"]):
        return None
    return {**f, "kind": kind}


def _last_low(ctx):
    return [f for f in (_last_frac(ctx, "low"), _last_frac(ctx, "high")) if f]


def _last_low_label(f):
    return f"Посл. W фрактал {'↓' if f['kind'] == 'low' else '↑'}" + (" (снят)" if f["swept"] else "")


def _ts(iso):
    return int(pd.Timestamp(iso).timestamp()) if iso else None


def _xi(times, t):
    return max(bisect_left(times, t + 1) - 1, 0)


POS_STOP, POS_TGT = "#6d84cc", "#9b9b9b"


def _pos_labels(ax, tr, times):
    te = _ts(tr.get("setup_time"))
    if te is None or te < times[0]:
        return
    xe = _xi(times, te)
    risk, reward = abs(tr["entry"] - tr["sl"]), abs(tr["tp"] - tr["entry"])
    if not risk:
        return
    sym = tr.get("symbol", "")
    pip = 0.1 if sym.startswith("XAU") else 0.01 if sym.endswith("JPY") else 0.0001
    for price, d, col, name in ((tr["sl"], risk, POS_STOP, "Стоп"), (tr["tp"], reward, POS_TGT, "Цель")):
        up = price > tr["entry"]
        ax.annotate(f"{name}: {d:.5g} ({d / tr['entry'] * 100:.3f}%) {d / pip:.1f}", (xe, price), xytext=(2, 3 if up else -3),
                    textcoords="offset points", va="bottom" if up else "top", fontsize=8, color="white", zorder=8,
                    bbox={"facecolor": col, "edgecolor": "none", "pad": 1.5})
    ax.annotate(f"Соотношение риск/прибыль: {reward / risk:.2f}", (xe, tr["entry"]), xytext=(2, -3), textcoords="offset points",
                va="top", fontsize=8, color="white", zorder=8, bbox={"facecolor": "#787B86", "edgecolor": "none", "pad": 1.5})


def _mark_trades(ax, trades, times):
    """TradingView-style: position boxes (TP green / SL red), entry arrow, exit cross, dotted link."""
    if not trades or not times:
        return
    t0, n = times[0], len(times)
    for tr in trades:
        te, tx = _ts(tr.get("setup_time")), _ts(tr.get("closed_time"))
        if te is None or (tx or te) < t0 or te > times[-1] + (times[1] - times[0] if n > 1 else 0):
            continue
        long_ = tr["direction"] == "long"
        xe = _xi(times, te) if te >= t0 else -0.5
        xx = _xi(times, tx) if tx else n - 1
        if tr.get("source") != "backtest" and tr.get("sl") != tr.get("entry"):
            w = max(xx - xe, 1)
            ax.add_patch(Rectangle((xe, min(tr["entry"], tr["tp"])), w, abs(tr["tp"] - tr["entry"]), facecolor=POS_TGT, alpha=0.6, linewidth=0, zorder=1))
            ax.add_patch(Rectangle((xe, min(tr["entry"], tr["sl"])), w, abs(tr["sl"] - tr["entry"]), facecolor=POS_STOP, alpha=0.43, linewidth=0, zorder=1))
        col = UP if long_ else DOWN
        if te >= t0:
            ax.scatter(xe, tr["entry"], marker="^" if long_ else "v", color=col, s=70, zorder=6, edgecolors="white", linewidths=0.6)
            ax.annotate(f"{tr['strategy']} {'L' if long_ else 'S'}", (xe, tr["entry"]), xytext=(0, -14 if long_ else 10),
                        textcoords="offset points", ha="center", fontsize=7, color=col, fontweight="bold", zorder=7)
        exit_p = tr.get("exit_price") or (tr["tp"] if tr.get("source") == "backtest" else None)
        if tx and exit_p is not None and tr.get("status") == "closed":
            r = tr.get("result_r") or 0
            rc = UP if r > 0 else DOWN if r < 0 else "#787B86"
            ax.plot([xe, xx], [tr["entry"], exit_p], color=rc, linestyle=":", linewidth=1.2, zorder=5)
            ax.scatter(xx, exit_p, marker="X", color=rc, s=55, zorder=6, edgecolors="white", linewidths=0.6)
            ax.annotate(f"{r:+.1f}R", (xx, exit_p), xytext=(4, 4), textcoords="offset points", fontsize=7, color=rc, fontweight="bold", zorder=7)


def _near_levels(zone_sets, price):
    """Edges of the nearest live zone above and below price for each timeframe — always kept in frame."""
    out = []
    for zs in zone_sets:
        above = [z for z in zs if z["bottom"] > price]
        below = [z for z in zs if z["top"] < price]
        inside = [z for z in zs if z["bottom"] <= price <= z["top"]]
        for z in ([min(above, key=lambda z: z["bottom"])] if above else []) + ([max(below, key=lambda z: z["top"])] if below else []) + inside:
            out += [z["bottom"], z["top"]]
    return out


def _png(fig, dpi=110):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=BG, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _hline(ax, n, price, color, text, ls="--", right=False):
    ax.axhline(price, color=color, linestyle=ls, linewidth=1)
    ax.text(n * 0.82 if right else 0, price, f"{text} {price:.5g}", color=color, fontsize=8, va="top" if right else "bottom",
            ha="right" if right else "left", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})


def render_h4(ctx, trade=None, trades=None):
    view = ctx["h4"][-120:]
    times = [x["t"] for x in view]
    lo, hi = min(x["l"] for x in view), max(x["h"] for x in view)
    fig, axes = mpf.plot(_df(view), type="candle", style=STYLE, returnfig=True, figsize=(12, 6.4),
                         datetime_format="%d.%m", xrotation=0, ylabel="")
    ax = axes[0]
    cbv = _cb_values(ctx, times)
    bkv = _bank_values(ctx, times)
    levels = [lo, hi] + [v for v in cbv + _bank_levels(bkv) if v is not None and lo - (hi - lo) < v < hi + (hi - lo)]
    rng = hi - lo
    for f, name in ((ctx["frac_up"], "W фрактал ↑"), (ctx["frac_down"], "W фрактал ↓")):
        if f and lo - rng * 1.5 < f["price"] < hi + rng * 1.5:
            _hline(ax, len(view), f["price"], COL["frac"], name, ":")
            levels.append(f["price"])
    ext = ctx.get("frac_down_ext")
    if ext and lo - rng * 1.5 < ext["price"] < hi + rng * 1.5:
        _hline(ax, len(view), ext["price"], COL["frac"], "Ближ. неснятый W фрактал ↓ (p2, >52 нед.)", ":")
        levels.append(ext["price"])
    for ll in _last_low(ctx):
        if lo - rng * 1.5 < ll["price"] < hi + rng * 1.5:
            _hline(ax, len(view), ll["price"], COL["frac"], _last_low_label(ll), "--")
            levels.append(ll["price"])
    if trade:
        _hline(ax, len(view), trade["entry"], FG, "Вход", "-")
        _hline(ax, len(view), trade["sl"], DOWN, "Стоп", "-")
        _hline(ax, len(view), trade["tp"], UP, "Тейк", "-")
        levels += [trade["entry"], trade["sl"], trade["tp"]]
        ax.text(0.99, 0.97, f"R:R 1:{trade.get('rr', 0):.2f}", transform=ax.transAxes, ha="right", va="top",
                color=FG, fontsize=11, bbox={"facecolor": "#ffffff", "edgecolor": "#D1D4DC"})
    levels += _near_levels([ctx["fvg_w"], ctx["fvg_d"]], view[-1]["c"])
    pad = (max(levels) - min(levels)) * 0.05
    ax.set_ylim(min(levels) - pad, max(levels) + pad)
    _cb_plot(ax, ctx, cbv)
    _bank_plot(ax, ctx, bkv)
    _zones(ax, ctx["fvg_w"], times, COL["w"], "W FVG", 0.16)
    _zones(ax, ctx["fvg_d"], times, COL["d"], "D FVG", 0.2)
    _zones(ax, [z for z in ctx["fvg_h4"] if z["t"] >= times[0]], times, COL["h4"], "H4 FVG", 0.25)
    _mark_trades(ax, trades, times)
    if trade:
        _pos_labels(ax, {**trade, "symbol": ctx["symbol"]}, times)
    title = f"{ctx['symbol']} · H4"
    if trade:
        title += f" · {STRATEGY_NAMES.get(trade['strategy'], trade['strategy'])} · {trade['direction'].upper()}"
    if ctx["source"] == "demo":
        title += "   [DEMO DATA]"
    ax.set_title(title, color=FG, loc="left", fontsize=11)
    return _png(fig)


def render_w1(ctx, trades=None):
    view = ctx["w"][-60:]
    times = [x["t"] for x in view]
    fig, axes = mpf.plot(_df(view), type="candle", style=STYLE, returnfig=True, figsize=(12, 6.4),
                         datetime_format="%m.%y", xrotation=0, ylabel="")
    ax = axes[0]
    lo, hi = min(x["l"] for x in view), max(x["h"] for x in view)
    cbv = _cb_values(ctx, times)
    bkv = _bank_values(ctx, times)
    ll = _last_low(ctx)
    levels = [lo, hi] + [f["price"] for f in (ctx["frac_up"], ctx["frac_down"], *ll) if f] + [v for v in cbv if v is not None] + _bank_levels(bkv)
    pad = (max(levels) - min(levels)) * 0.04
    ax.set_ylim(min(levels) - pad, max(levels) + pad)
    _cb_plot(ax, ctx, cbv)
    _bank_plot(ax, ctx, bkv)
    _zones(ax, ctx["fvg_w"], times, COL["w"], "W FVG", 0.2)
    off = len(ctx["w"]) - len(view)
    for f in ctx["w_highs"]:
        if f["i"] >= off:
            ax.scatter(f["i"] - off, f["price"] * 1.001, marker="v", color=COL["frac"], s=28, alpha=0.4 if f["swept"] else 1)
    for f in ctx["w_lows"]:
        if f["i"] >= off:
            ax.scatter(f["i"] - off, f["price"] * 0.999, marker="^", color=COL["frac"], s=28, alpha=0.4 if f["swept"] else 1)
    for f, name in ((ctx["frac_up"], "Ближ. W фрактал ↑"), (ctx["frac_down"], "Ближ. W фрактал ↓")):
        if f:
            _hline(ax, len(view), f["price"], COL["frac"], name, ":")
    for f in ll:
        _hline(ax, len(view), f["price"], COL["frac"], _last_low_label(f), "--")
    ext = ctx.get("frac_down_ext")
    if ext:
        _hline(ax, len(view), ext["price"], COL["frac"], "Ближ. неснятый W фрактал ↓ (p2, >52 нед.)", ":")
        levels.append(ext["price"])
        ax.set_ylim(min(ax.get_ylim()[0], ext["price"] - pad), ax.get_ylim()[1])
    _mark_trades(ax, trades, times)
    ph = ctx["phase"]
    arrow = {"up": " ↑", "down": " ↓"}.get(ph["bias"], "")
    ax.text(0.01, 0.97, f"Фаза: {PHASE_NAMES[ph['phase']]}{arrow}", transform=ax.transAxes, va="top", color=FG,
            fontsize=12, bbox={"facecolor": "#ffffff", "edgecolor": COL["frac"]})
    title = f"{ctx['symbol']} · W1" + ("   [DEMO DATA]" if ctx["source"] == "demo" else "")
    ax.set_title(title, color=FG, loc="left", fontsize=11)
    return _png(fig)


def render_breakout(sym, name, h4, d, w, ev, fvg=None, hd=False, mt5=None):
    from analysis import fvgs, fractals
    tr0 = ev.get("trade") if fvg else None
    focus = (tr0 or {}).get("exit_t") or (fvg or {}).get("confirmed_t") or ev["bar_t"]
    end = min(len(h4), bisect_left([x["t"] for x in h4], focus) + 25)
    start = max(0, min(end - 120, bisect_left([x["t"] for x in h4], ev["bar_t"]) - 20))
    h4 = h4[:end]
    t_end = h4[-1]["t"] + 14400
    w = [x for x in w if x["t"] + 604800 <= t_end]
    d = [x for x in d if x["t"] + 86400 <= t_end]
    view = h4[max(start, end - 200):]
    times = [x["t"] for x in view]
    lo, hi = min(x["l"] for x in view), max(x["h"] for x in view)
    rng = hi - lo
    fig, axes = mpf.plot(_df(view), type="candle", style=STYLE, returnfig=True, figsize=(16, 8.4) if hd else (12, 6.4),
                         datetime_format="%d.%m", xrotation=0, ylabel="")
    ax = axes[0]
    up = ev["side"] == "up"
    levels = [lo, hi, ev["level"]]
    highs, lows = fractals(w, 2)
    cur = [b for b in h4 if b["t"] >= w[-1]["t"] + 604800]
    live_h = [f for f in highs if not f["swept"] and not any(b["h"] > f["price"] for b in cur)]
    live_l = [f for f in lows if not f["swept"] and not any(b["l"] < f["price"] for b in cur)]
    for f, nm in [(f, "W фрактал ↑") for f in live_h] + [(f, "W фрактал ↓") for f in live_l]:
        if f["t"] != ev["frac_t"] and lo - rng * 0.6 < f["price"] < hi + rng * 0.6:
            _hline(ax, len(view), f["price"], COL["frac"], nm, ":")
            levels.append(f["price"])
    _hline(ax, len(view), ev["level"], COL["frac"], f"W фрактал p2 {'↑' if up else '↓'} пробит", "-")
    t = ev.get("target")
    if t and not fvg and lo - rng * 1.5 < t["price"] < hi + rng * 1.5:
        _hline(ax, len(view), t["price"], UP, f"Цель · {t['label']}", "--")
        levels.append(t["price"])
    tr = ev.get("trade") if fvg else None
    if tr and tr.get("tp"):
        _hline(ax, len(view), tr["entry"], FG, f"Вход {tr['direction'].upper()}", "-", right=True)
        _hline(ax, len(view), tr["sl"], DOWN, f"Стоп · {tr['sl_label']}", "-", right=True)
        _hline(ax, len(view), tr["tp"], UP, f"Тейк · {tr.get('tp_label', '')}", "-", right=True)
        levels += [tr["entry"], tr["sl"], tr["tp"]]
    fw, fd = fvgs(w), fvgs(d)
    levels += _near_levels([fw, fd], view[-1]["c"])
    pad = (max(levels) - min(levels)) * 0.05
    ax.set_ylim(min(levels) - pad, max(levels) + pad)
    _zones(ax, fw, times, COL["w"], "W FVG", 0.16)
    _zones(ax, fd, times, COL["d"], "D FVG", 0.2)
    bi = _xi(times, ev["bar_t"])
    if ev["bar_t"] >= times[0]:
        y = ev["bar"]["h"] if up else ev["bar"]["l"]
        span = ax.get_ylim()[1] - ax.get_ylim()[0]
        ax.plot([bi], [y], marker="D", color=COL["frac"], markersize=9, markeredgecolor="#ffffff", zorder=7)
        ax.annotate("ПРОБОЙ", (bi, y), xytext=(bi, y + (span * 0.07 if up else -span * 0.07)), ha="center", fontsize=9, fontweight="bold",
                    color="#ffffff", bbox={"facecolor": COL["frac"], "edgecolor": "none", "pad": 2}, arrowprops={"arrowstyle": "-", "color": COL["frac"]}, zorder=7)
    if tr and tr.get("entry_t") and tr["entry_t"] >= times[0]:
        xi, lg = _xi(times, tr["entry_t"]), tr["direction"] == "long"
        span = ax.get_ylim()[1] - ax.get_ylim()[0]
        col = UP if lg else DOWN
        ax.plot([xi], [tr["entry"]], marker="^" if lg else "v", color=col, markersize=12, markeredgecolor="#000000", zorder=7)
        ax.annotate(f"ВХОД {'LONG' if lg else 'SHORT'}", (xi, tr["entry"]), xytext=(xi, tr["entry"] + (-span * 0.08 if lg else span * 0.08)), ha="center",
                    fontsize=9, fontweight="bold", color="#ffffff", bbox={"facecolor": col, "edgecolor": "none", "pad": 2},
                    arrowprops={"arrowstyle": "-", "color": col}, zorder=7)
    if tr and tr.get("exit_t") and tr["exit_t"] >= times[0]:
        xe = _xi(times, tr["exit_t"])
        ye = tr["tp"] if tr["status"] == "tp" else tr["sl"] if tr["status"] == "sl" else view[min(xe, len(view) - 1)]["c"]
        col = UP if (tr.get("result_r") or 0) > 0 else DOWN
        ax.plot([xe], [ye], marker="X", color=col, markersize=10, zorder=6)
        ax.annotate(f"выход {tr['result_r']:+.2f}R", (xe, ye), xytext=(xe - 2, ye), ha="right", va="center", fontsize=8, color=col,
                    bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})
    if mt5 and mt5.get("found"):
        mc = "#f97316"
        if mt5.get("sl"):
            ax.axhline(mt5["sl"], color=mc, linestyle=(0, (4, 3)), linewidth=1)
            ax.text(len(view) * 0.5, mt5["sl"], f"MT5 стоп {mt5['sl']:.5g}", color=mc, fontsize=8, va="bottom", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})
        if mt5.get("tp"):
            ax.axhline(mt5["tp"], color=mc, linestyle=(0, (4, 3)), linewidth=1)
            ax.text(len(view) * 0.5, mt5["tp"], f"MT5 тейк {mt5['tp']:.5g}", color=mc, fontsize=8, va="bottom", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})
        if mt5["entry_t"] >= times[0]:
            xm = _xi(times, mt5["entry_t"])
            ax.plot([xm], [mt5["entry"]], marker="o", color=mc, markersize=9, markeredgecolor="#000000", zorder=8)
            ax.annotate("ВХОД MT5", (xm, mt5["entry"]), xytext=(xm + 3, mt5["entry"]), fontsize=8, fontweight="bold", color="#ffffff", va="center",
                        bbox={"facecolor": mc, "edgecolor": "none", "pad": 2}, zorder=8)
        if mt5.get("exit_t") and mt5["exit_t"] >= times[0]:
            xx = _xi(times, mt5["exit_t"])
            ax.plot([xx], [mt5["exit"]], marker="X", color=mc, markersize=10, markeredgecolor="#000000", zorder=8)
            ax.annotate(f"выход MT5 {mt5['r']:+.2f}R" if mt5.get("r") is not None else "выход MT5", (xx, mt5["exit"]), xytext=(xx + 3, mt5["exit"]),
                        fontsize=8, color=mc, va="center", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1}, zorder=8)
    ph = ev["phase"]
    bias = " ↑" if ph.get("bias") == "up" else " ↓" if ph.get("bias") == "down" else ""
    ax.set_title(f"{name} ({sym.split(':')[-1]}) · H4 · пробой W фрактала · фаза {PHASE_NAMES.get(ph['phase'], ph['phase'])}{bias} · сценарий {ev['arrow']}",
                 color=FG, loc="left", fontsize=11)
    return _png(fig, 220 if hd else 110)
