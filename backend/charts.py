import io
from bisect import bisect_left
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import mplfinance as mpf  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from matplotlib.text import Annotation  # noqa: E402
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


def _tvk(c):
    """Bars that came from TradingView while the source is MT5 get a blue shade."""
    m = ["#60a5fa" if x.get("src") == "tv" else None for x in c]
    return {"marketcolor_overrides": m} if any(m) else {}


def _df(c):
    return pd.DataFrame(
        {"Open": [x["o"] for x in c], "High": [x["h"] for x in c], "Low": [x["l"] for x in c], "Close": [x["c"] for x in c]},
        index=pd.to_datetime([x["t"] for x in c], unit="s"),
    )


def _zones(ax, zones, times, color, label, alpha=0.2, left=False):
    n = len(times)
    y0, y1 = ax.get_ylim()
    for z in zones:
        if z["top"] < y0 or z["bottom"] > y1:
            continue
        x0 = max(bisect_left(times, z["t"]), 0) - 0.5
        ax.add_patch(Rectangle((x0, z["bottom"]), n - x0, z["top"] - z["bottom"], facecolor=color, alpha=alpha,
                               edgecolor=color, linewidth=0.6))
        ax.text(max(x0, ax.get_xlim()[0]) + 0.5 if left else n - 0.5, (z["top"] + z["bottom"]) / 2, f" {label}", color=color, fontsize=7,
                va="center", clip_on=True, fontweight="bold" if left else "normal", bbox={"facecolor": BG, "alpha": 0.75, "edgecolor": "none", "pad": 0.8})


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
    left = xe > len(times) * 0.65
    dx, ha = (-2, "right") if left else (2, "left")
    for price, d, col, name in ((tr["sl"], risk, POS_STOP, "Стоп"), (tr["tp"], reward, POS_TGT, "Цель")):
        up = price > tr["entry"]
        ax.annotate(f"{name}: {d:.5g} ({d / tr['entry'] * 100:.3f}%) {d / pip:.1f}", (xe, price), xytext=(dx, 3 if up else -3), ha=ha,
                    textcoords="offset points", va="bottom" if up else "top", fontsize=8, color="white", zorder=8,
                    bbox={"facecolor": col, "edgecolor": "none", "pad": 1.5})
    ax.annotate(f"Соотношение риск/прибыль: {reward / risk:.2f}", (xe, tr["entry"]), xytext=(dx, -3), textcoords="offset points", ha=ha,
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
    declutter(fig)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def _box(t, r, pad=3):
    b = t.get_window_extent(r)
    return (b.x0 - pad, b.y0 - pad, b.x1 + pad, b.y1 + pad)


def _hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _shift(ax, t, dy):
    if isinstance(t, Annotation) and t.anncoords in ("offset points", "offset pixels"):
        x, y = t.xyann
        t.xyann = (x, y + (dy * 72 / ax.figure.dpi if t.anncoords == "offset points" else dy))
        return
    if isinstance(t, Annotation):
        x, y = t.xyann
    else:
        x, y = t.get_position()
    px, py = ax.transData.transform((x, y))
    ny = ax.transData.inverted().transform((px, py + dy))[1]
    if isinstance(t, Annotation):
        t.xyann = (x, ny)
    else:
        t.set_position((x, ny))


def declutter(fig):
    """Moves overlapping labels apart vertically so none covers another or a fixed corner box; annotation arrows keep pointing at their spot."""
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    for ax in fig.axes:
        texts = [t for t in ax.texts if t.get_visible() and t.get_text().strip()]
        items = [t for t in texts if t.get_transform() is not ax.transAxes]
        placed = [_box(t, r) for t in texts if t.get_transform() is ax.transAxes]
        if not items or len(items) + len(placed) < 2:
            continue
        ab = ax.get_window_extent(r)
        for t in sorted(items, key=lambda t: 0 if isinstance(t, Annotation) else 1):
            x0, y0 = t.get_position()
            for _ in range(30):
                bb = _box(t, r)
                hit = next((p for p in placed if _hit(bb, p)), None)
                if not hit:
                    break
                up = (bb[1] + bb[3]) / 2 >= (hit[1] + hit[3]) / 2
                dy = (hit[3] - bb[1] + 1) if up else -(bb[3] - hit[1] + 1)
                if (bb[3] + dy > ab.y1) if dy > 0 else (bb[1] + dy < ab.y0):
                    dy = -(bb[3] - hit[1] + 1) if dy > 0 else (hit[3] - bb[1] + 1)
                _shift(ax, t, dy)
            placed.append(_box(t, r))
            _leader(ax, t, x0, y0)


def _leader(ax, t, x0, y0):
    """Thin line from a moved label back to the spot it describes."""
    if isinstance(t, Annotation):
        if t.arrow_patch is None and abs(t.xyann[1] - y0) > (4 if t.anncoords in ("offset points", "offset pixels") else 0):
            ax.annotate("", xy=t.xy, xytext=t.xyann, textcoords=t.anncoords, zorder=t.get_zorder() - 0.1,
                        arrowprops={"arrowstyle": "-", "color": "#787B86", "lw": 0.7, "alpha": 0.8, "shrinkA": 0, "shrinkB": 0})
        return
    if t.get_transform() != ax.transData:
        return
    x1, y1 = t.get_position()
    if abs(ax.transData.transform((x1, y1))[1] - ax.transData.transform((x0, y0))[1]) > 4:
        ax.annotate("", xy=(x0, y0), xytext=(x1, y1), zorder=t.get_zorder() - 0.1,
                    arrowprops={"arrowstyle": "-", "color": t.get_color(), "lw": 0.7, "alpha": 0.8, "shrinkA": 0, "shrinkB": 0})


def _hline(ax, n, price, color, text, ls="--", right=False):
    ax.axhline(price, color=color, linestyle=ls, linewidth=1)
    ax.text(n * 0.82 if right else 0, price, f"{text} {price:.5g}", color=color, fontsize=8, va="top" if right else "bottom",
            ha="right" if right else "left", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})


def render_h4(ctx, trade=None, trades=None):
    view = ctx["h4"][-120:]
    times = [x["t"] for x in view]
    lo, hi = min(x["l"] for x in view), max(x["h"] for x in view)
    fig, axes = mpf.plot(_df(view), **_tvk(view), type="candle", style=STYLE, returnfig=True, figsize=(12, 6.4),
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
    fig, axes = mpf.plot(_df(view), **_tvk(view), type="candle", style=STYLE, returnfig=True, figsize=(12, 6.4),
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


BO_EXIT = {"tp": "TP", "sl": "SL", "timeout": "ТАЙМАУТ", "open": "ОТКРЫТА", "pending": "ЛИМИТ ЖДЁТ", "no_fill": "НЕ ИСПОЛНЕНА", "rule": "ПО ПРАВИЛУ", "rule_exit": "ПО ПРАВИЛУ"}


def _merge(bars, k):
    out = []
    for i in range(0, len(bars), k):
        g = bars[i:i + k]
        out.append({"t": g[0]["t"], "o": g[0]["o"], "h": max(x["h"] for x in g), "l": min(x["l"] for x in g), "c": g[-1]["c"]})
    return out


def _dt(t):
    return pd.Timestamp(t, unit="s").strftime("%d.%m.%y %H:%M")


def _info_cols(info):
    half = (len(info) + 1) // 2
    left, right = info[:half], info[half:]
    wd = max(len(x) for x in left) + 4
    return "\n".join(left[i].ljust(wd) + (right[i] if i < len(right) else "") for i in range(half))


def _vmark(ax, x, y, col, text, up_side, span, placed):
    """Vertical marker + label; label position avoids the axes edges and earlier labels in `placed`."""
    ax.axvline(x, color=col, linestyle=(0, (2, 3)), linewidth=1, alpha=0.8, zorder=2)
    y0, y1 = ax.get_ylim()
    x0, x1 = ax.get_xlim()
    near = max((x1 - x0) * 0.09, 6)
    opts = [(s_, m) for m in (1, 1.9, 2.8, 3.7) for s_ in (up_side, not up_side)]

    def fits(s_, m):
        ty = y + span * 0.09 * m * (1 if s_ else -1)
        inside = (ty + span * 0.11 < y1) if s_ else (ty - span * 0.11 > y0)
        mid = ty + span * 0.05 * (1 if s_ else -1)
        return inside and not any(abs(px - x) < near and abs(py - mid) < span * 0.12 for px, py in placed)
    side, m = next((o for o in opts if fits(*o)), opts[0])
    ty = y + span * 0.09 * m * (1 if side else -1)
    placed.append((x, ty + span * 0.05 * (1 if side else -1)))
    ha = "right" if x > x0 + (x1 - x0) * 0.88 else "left" if x < x0 + (x1 - x0) * 0.08 else "center"
    ax.annotate(text, (x, y), xytext=(x, ty), ha=ha, va="bottom" if side else "top", fontsize=8.5, fontweight="bold",
                color="#ffffff", bbox={"facecolor": col, "edgecolor": "none", "pad": 2.5, "alpha": 0.95},
                arrowprops={"arrowstyle": "-|>", "color": col, "lw": 1.2}, zorder=9)
    return side


def _rlabel(ax, n, price, col, text):
    ax.axhline(price, color=col, linestyle="-", linewidth=0.9, alpha=0.7, zorder=2)
    ax.text(n - 1, price, f"{text} {price:.5g}", color="#ffffff", fontsize=8, va="center", ha="right",
            bbox={"facecolor": col, "edgecolor": "none", "pad": 1.5}, zorder=9)


def _bo_exit_price(tr, view, xe):
    risk = abs(tr["entry"] - tr["sl"])
    if tr["status"] == "tp":
        return tr["tp"]
    if tr["status"] == "sl":
        return tr["sl"]
    if tr["status"] == "timeout" and tr.get("result_r") is not None:
        return tr["entry"] + tr["result_r"] * risk * (1 if tr["direction"] == "long" else -1)
    return view[min(xe, len(view) - 1)]["c"]


def _bo_trade(ax, times, view, n, tr, span, placed, e_pref, tag, ec):
    lg = tr["direction"] == "long"
    xi = _xi(times, tr["entry_t"])
    xe = _xi(times, tr["exit_t"]) if tr.get("exit_t") else n - 1
    ye = tr["exit_px"] if tr.get("exit_px") is not None else _bo_exit_price(tr, view, xe)
    wd = max(xe - xi, 1)
    ax.add_patch(Rectangle((xi, min(tr["entry"], tr["tp"])), wd, abs(tr["tp"] - tr["entry"]), facecolor=UP, alpha=0.16, linewidth=0, zorder=1))
    ax.add_patch(Rectangle((xi, min(tr["entry"], tr["sl"])), wd, abs(tr["sl"] - tr["entry"]), facecolor=DOWN, alpha=0.16, linewidth=0, zorder=1))
    _rlabel(ax, n, tr["tp"], UP, f"TP{tag} · {tr.get('tp_label', '')}")
    _rlabel(ax, n, tr["entry"], ec, f"Вход{tag}")
    _rlabel(ax, n, tr["sl"], DOWN, f"SL{tag} · {tr['sl_label']}")
    ax.plot([xi], [tr["entry"]], marker="^" if lg else "v", color=ec, markersize=13, markeredgecolor="#ffffff", zorder=8)
    etext = f"ВХОД{tag} {'LONG' if lg else 'SHORT'}\n{_dt(tr['entry_t'])}\n{tr['entry']:.5g}"
    r = tr.get("result_r")
    rc = UP if (r or 0) > 0 else DOWN if (r or 0) < 0 else "#787B86"
    ax.plot([xi, xe], [tr["entry"], ye], color=rc, linestyle=":", linewidth=1.6, zorder=6)
    st = BO_EXIT.get(tr["status"], tr["status"])
    ax.plot([xe], [ye], marker="X", color=rc, markersize=12, markeredgecolor="#ffffff", zorder=8)
    et = _dt(tr["exit_t"]) if tr.get("exit_t") else "сейчас"
    if r is None:
        rt = f"{(ye - tr['entry']) / abs(tr['entry'] - tr['sl']) * (1 if lg else -1):+.2f}R (плав.)"
    else:
        rt = f"{r:+.2f}R"
    if xe - xi < 1:
        _vmark(ax, xi, tr["entry"], rc, f"{etext}\nВЫХОД{tag} {st} {rt} @ {ye:.5g}", e_pref, span, placed)
    else:
        _vmark(ax, xi, tr["entry"], ec, etext, e_pref, span, placed)
        _vmark(ax, xe, ye, rc, f"ВЫХОД{tag} {st} {rt}\n{et}\n{ye:.5g}", ye >= tr["entry"], span, placed)
    return [f"Вход{tag} {'LONG' if lg else 'SHORT'}: {_dt(tr['entry_t'])} @ {tr['entry']:.5g}",
            f"SL {tr['sl']:.5g} · TP {tr['tp']:.5g} · R:R {tr['rr']:.2f}",
            f"Выход{tag} {st}: {et} @ {ye:.5g} · {rt}"]


def render_breakout(sym, name, h4, d, w, ev, fvg=None, hd=False, mt5=None):
    from analysis import fvgs
    tr = ev.get("trade") if fvg else None
    tr = tr if tr and tr.get("tp") else None
    ts = [x["t"] for x in h4]
    ib = bisect_left(ts, ev["bar_t"])
    last = (tr or {}).get("exit_t") or (tr and ts[-1]) or (fvg or {}).get("confirmed_t") or ev["bar_t"]
    if mt5 and mt5.get("found"):
        last = max(last, mt5.get("exit_t") or mt5["entry_t"])
    start, end = max(0, ib - 15), min(len(h4), bisect_left(ts, last) + 11)
    view = h4[start:end]
    k = 1 if len(view) <= 200 else 2 if len(view) <= 400 else 3 if len(view) <= 600 else 6
    tf = {1: "H4", 2: "H8", 3: "H12", 6: "D"}[k]
    view = _merge(view, k) if k > 1 else view
    t_end = h4[end - 1]["t"] + 14400
    w = [x for x in w if x["t"] + 604800 <= t_end]
    d = [x for x in d if x["t"] + 86400 <= t_end]
    times = [x["t"] for x in view]
    n = len(view)
    levels = [min(x["l"] for x in view), max(x["h"] for x in view), ev["level"]]
    if tr:
        levels += [tr["entry"], tr["sl"], tr["tp"]]
        t2 = (tr.get("rule") or {}).get("trade2")
        if t2 and t2.get("entry_t"):
            levels += [t2["sl"], t2["tp"]]
    elif ev.get("target"):
        levels.append(ev["target"]["price"])
    if mt5 and mt5.get("found"):
        levels += [v for v in (mt5.get("sl"), mt5.get("tp"), mt5["entry"]) if v]
    fig, axes = mpf.plot(_df(view), **_tvk(view), type="candle", style=STYLE, returnfig=True, xrotation=0, ylabel="", datetime_format="%d.%m %H:%M",
                         figsize=(min(max(n * 0.1, 13), 22), 8.6) if hd else (min(max(n * 0.075, 12), 16), 6.6),
                         update_width_config={"candle_linewidth": 0.8, "candle_width": 0.7})
    ax = axes[0]
    lo, hi = min(levels), max(levels)
    pad = (hi - lo) * 0.12
    ax.set_ylim(lo - pad, hi + pad)
    span = hi - lo + 2 * pad
    ax.set_xlim(-1, n + 0.5)
    ax.grid(True, axis="y", color="#c7c7c7", linewidth=0.5, zorder=0)
    _zones(ax, fvgs(w), times, COL["w"], "W FVG", 0.1, True)
    _zones(ax, fvgs(d), times, COL["d"], "D FVG", 0.12, True)
    up = ev["side"] == "up"
    ax.axhline(ev["level"], color=COL["frac"], linestyle="-", linewidth=1.3, zorder=3)
    ax.text(0, ev["level"], f" W фрактал {'↑' if up else '↓'} {ev['level']:.5g}", color=COL["frac"], fontsize=8, va="bottom",
            bbox={"facecolor": BG, "edgecolor": "none", "pad": 1}, zorder=4)
    bi = _xi(times, ev["bar_t"])
    by = ev["level"]
    ax.plot([bi], [by], marker="D", color=COL["frac"], markersize=9, markeredgecolor="#ffffff", zorder=8)
    placed = []
    b_side = _vmark(ax, bi, by, COL["frac"], f"ПРОБОЙ\n{_dt(ev['bar_t'])}\n{ev['level']:.5g}", up, span, placed)
    info = [f"Пробой: {_dt(ev['bar_t'])} @ {ev['level']:.5g}"]
    if fvg:
        from bo_analysis import beyond
        info.append(f"FVG {fvg['bottom']:.5g}–{fvg['top']:.5g}: {'целиком за уровнем ✓' if beyond({**ev, 'fvg': fvg}) else 'не за уровнем ✗'}")
    if not tr and ev.get("target"):
        t = ev["target"]
        ax.axhline(t["price"], color=UP, linestyle="--", linewidth=1, zorder=2)
        ax.text(0, t["price"], f" Цель · {t['label']} {t['price']:.5g}", color=UP, fontsize=8, va="bottom", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})
    if tr and not tr.get("entry_t"):
        _rlabel(ax, n, tr["tp"], UP, f"TP · {tr.get('tp_label', '')}")
        _rlabel(ax, n, tr["entry"], "#2962FF", "Лимит")
        _rlabel(ax, n, tr["sl"], DOWN, f"SL · {tr['sl_label']}")
        info.append(f"Лимит {tr['entry']:.5g} · {'не исполнен' if tr['status'] == 'no_fill' else 'ждёт исполнения'}")
        tr = None
    if tr:
        ru = tr.get("rule")
        e_pref = not b_side if abs(_xi(times, tr["entry_t"]) - bi) < 12 else tr["direction"] != "long"
        if ru:
            t1 = {**tr, "status": "rule", "exit_t": ru["exit_t"], "result_r": ru["exit_r"], "exit_px": ru["exit_price"]}
            info += _bo_trade(ax, times, view, n, t1, span, placed, e_pref, "", "#2962FF")
            for z, lbl, c in ((fvg, "1-й FVG", "#2962FF"), (ru["z2"], "2-й FVG", "#9c27b0")):
                x0 = _xi(times, z["t"])
                ax.add_patch(Rectangle((x0 - 0.4, z["bottom"]), 3.8, z["top"] - z["bottom"], facecolor=c, alpha=0.28, edgecolor=c, linewidth=1, zorder=4))
                ax.text(x0 + 3.5, z["top"], lbl, color=c, fontsize=8, fontweight="bold", va="bottom", zorder=9)
            info.append(f"Правило: {ru['label']} → {('перезаход' if ru['features']['same'] else 'переворот') if ru['action'] == 'switch' else 'выход'} ({ru['exit_r']:+.2f}R)")
            t2 = ru.get("trade2")
            if t2 and t2.get("entry_t"):
                info += _bo_trade(ax, times, view, n, t2, span, placed, t2["direction"] == "long", " 2", "#9c27b0")
            info.append(f"Итог с правилом: {tr['result_r']:+.2f}R" if tr.get("result_r") is not None else "Итог: сделка 2 открыта")
        else:
            info += _bo_trade(ax, times, view, n, tr, span, placed, e_pref, "", "#2962FF")
    if mt5 and mt5.get("found"):
        mc = "#f97316"
        for key, lbl in (("sl", "MT5 SL"), ("tp", "MT5 TP")):
            if mt5.get(key):
                ax.axhline(mt5[key], color=mc, linestyle=(0, (4, 3)), linewidth=1, zorder=3)
                ax.text(n * 0.5, mt5[key], f"{lbl} {mt5[key]:.5g}", color=mc, fontsize=8, va="bottom", bbox={"facecolor": BG, "edgecolor": "none", "pad": 1})
        if mt5["entry_t"] >= times[0]:
            xm = _xi(times, mt5["entry_t"])
            ax.plot([xm], [mt5["entry"]], marker="o", color=mc, markersize=9, markeredgecolor="#000000", zorder=9)
            ax.annotate("ВХОД MT5", (xm, mt5["entry"]), xytext=(xm + 2, mt5["entry"]), fontsize=8, fontweight="bold", color="#ffffff", va="center",
                        bbox={"facecolor": mc, "edgecolor": "none", "pad": 2}, zorder=9)
            info.append(f"MT5 вход: {_dt(mt5['entry_t'])} @ {mt5['entry']:.5g}")
        if mt5.get("exit_t") and mt5["exit_t"] >= times[0]:
            xx = _xi(times, mt5["exit_t"])
            ax.plot([xx], [mt5["exit"]], marker="X", color=mc, markersize=11, markeredgecolor="#000000", zorder=9)
            mr = f" {mt5['r']:+.2f}R" if mt5.get("r") is not None else ""
            ax.annotate(f"выход MT5{mr}", (xx, mt5["exit"]), xytext=(xx + 2, mt5["exit"]), fontsize=8, color=mc, va="center",
                        bbox={"facecolor": BG, "edgecolor": mc, "pad": 1}, zorder=9)
            info.append(f"MT5 выход: {_dt(mt5['exit_t'])} @ {mt5['exit']:.5g}{mr}")
    ax.text(0.0, -0.09, _info_cols(info), transform=ax.transAxes,
            va="top", ha="left", fontsize=8.5, color=FG, family="monospace", bbox={"facecolor": "#ffffff", "edgecolor": "#9ca3af", "pad": 4}, zorder=10)
    ph = ev["phase"]
    bias = " ↑" if ph.get("bias") == "up" else " ↓" if ph.get("bias") == "down" else ""
    ax.set_title(f"{name} ({sym.split(':')[-1]}) · {tf} · пробой W фрактала · фаза {PHASE_NAMES.get(ph['phase'], ph['phase'])}{bias} · сценарий {ev['arrow']}",
                 color=FG, loc="left", fontsize=11)
    return _png(fig, 200 if hd else 110)


def render_trade(name, h4, d, w, tv, hd=False):
    """Engine-strategy trade: signal, entry (fill), exit, TP/SL zones, nearby W/D FVG, info box."""
    from analysis import fvgs
    ts = [x["t"] for x in h4]
    i0 = bisect_left(ts, tv["setup_t"])
    last = tv["exit_t"] or ts[-1]
    start, end = max(0, i0 - 15), min(len(h4), bisect_left(ts, last) + 11)
    view = h4[start:end]
    k = 1 if len(view) <= 200 else 2 if len(view) <= 400 else 3 if len(view) <= 600 else 6
    tf = {1: "H4", 2: "H8", 3: "H12", 6: "D"}[k]
    view = _merge(view, k) if k > 1 else view
    t_end = h4[end - 1]["t"] + 14400
    w = [x for x in w if x["t"] + 604800 <= t_end]
    d = [x for x in d if x["t"] + 86400 <= t_end]
    times = [x["t"] for x in view]
    n = len(view)
    levels = [min(x["l"] for x in view), max(x["h"] for x in view), tv["entry"], tv["sl"], tv["tp"]] + ([tv["exit"]] if tv["exit"] is not None else [])
    fig, axes = mpf.plot(_df(view), **_tvk(view), type="candle", style=STYLE, returnfig=True, xrotation=0, ylabel="", datetime_format="%d.%m %H:%M",
                         figsize=(min(max(n * 0.1, 13), 22), 8.6) if hd else (min(max(n * 0.075, 12), 16), 6.6),
                         update_width_config={"candle_linewidth": 0.8, "candle_width": 0.7})
    ax = axes[0]
    lo, hi = min(levels), max(levels)
    pad = (hi - lo) * 0.12
    ax.set_ylim(lo - pad, hi + pad)
    span = hi - lo + 2 * pad
    ax.set_xlim(-1, n + 0.5)
    ax.grid(True, axis="y", color="#c7c7c7", linewidth=0.5, zorder=0)
    _zones(ax, fvgs(w), times, COL["w"], "W FVG", 0.1, True)
    _zones(ax, fvgs(d), times, COL["d"], "D FVG", 0.12, True)
    lg = tv["direction"] == "long"
    xs = _xi(times, tv["setup_t"])
    placed = []
    s_side = _vmark(ax, xs, tv["entry"], COL["frac"], f"СИГНАЛ {tv['strategy']}\n{_dt(tv['setup_t'])}", lg, span, placed)
    _rlabel(ax, n, tv["tp"], UP, "TP")
    _rlabel(ax, n, tv["entry"], "#2962FF", "Вход")
    _rlabel(ax, n, tv["sl"], DOWN, "SL")
    if abs(tv["sl_final"] - tv["sl"]) > 1e-12:
        ax.axhline(tv["sl_final"], color=DOWN, linestyle=(0, (4, 3)), linewidth=1, zorder=3)
        ax.text(0, tv["sl_final"], f" стоп перенесён → {tv['sl_final']:.5g}", color=DOWN, fontsize=8, va="bottom",
                bbox={"facecolor": BG, "edgecolor": "none", "pad": 1}, zorder=4)
    info = [f"Сигнал {tv['strategy']}: {_dt(tv['setup_t'])} · {'рынок' if tv['order_type'] == 'market' else 'лимит'} {tv['entry']:.5g}",
            f"SL {tv['sl']:.5g} · TP {tv['tp']:.5g} · R:R {abs(tv['tp'] - tv['entry']) / abs(tv['entry'] - tv['sl']):.2f}"]
    if tv["entry_t"]:
        xi = _xi(times, tv["entry_t"])
        xe = _xi(times, tv["exit_t"]) if tv["exit_t"] else n - 1
        ye = tv["exit"] if tv["exit"] is not None else view[-1]["c"]
        wd = max(xe - xi, 1)
        ax.add_patch(Rectangle((xi, min(tv["entry"], tv["tp"])), wd, abs(tv["tp"] - tv["entry"]), facecolor=UP, alpha=0.16, linewidth=0, zorder=1))
        ax.add_patch(Rectangle((xi, min(tv["entry"], tv["sl"])), wd, abs(tv["sl"] - tv["entry"]), facecolor=DOWN, alpha=0.16, linewidth=0, zorder=1))
        ax.plot([xi], [tv["entry"]], marker="^" if lg else "v", color="#2962FF", markersize=13, markeredgecolor="#ffffff", zorder=8)
        close = abs(xi - xs) < 12
        r = tv["r"]
        same = xe - xi < 1
        rc = UP if (r or 0) > 0.05 else DOWN if (r or 0) < -0.05 else "#787B86"
        ax.plot([xi, xe], [tv["entry"], ye], color=rc, linestyle=":", linewidth=1.6, zorder=6)
        ax.plot([xe], [ye], marker="X", color=rc, markersize=12, markeredgecolor="#ffffff", zorder=8)
        rt = f"{r:+.2f}R" if r is not None else "—"
        et = _dt(tv["exit_t"]) if tv["exit_t"] else "сейчас"
        etext = f"ВХОД {'LONG' if lg else 'SHORT'}\n{_dt(tv['entry_t'])}\n{tv['entry']:.5g}"
        if same:
            _vmark(ax, xi, tv["entry"], rc, f"{etext}\nВЫХОД {tv['outcome']} {rt} @ {ye:.5g}", not s_side if close else not lg, span, placed)
        else:
            _vmark(ax, xi, tv["entry"], "#2962FF", etext, not s_side if close else not lg, span, placed)
            _vmark(ax, xe, ye, rc, f"ВЫХОД {tv['outcome']} {rt}\n{et}\n{ye:.5g}", ye >= tv["entry"], span, placed)
        info += [f"Вход: {_dt(tv['entry_t'])} @ {tv['entry']:.5g}", f"Выход {tv['outcome']}: {et} @ {ye:.5g} · {rt}"]
    else:
        info.append("Лимитный ордер не исполнен")
    ax.text(0.0, -0.09, _info_cols(info), transform=ax.transAxes,
            va="top", ha="left", fontsize=8.5, color=FG, family="monospace", bbox={"facecolor": "#ffffff", "edgecolor": "#9ca3af", "pad": 4}, zorder=10)
    ax.set_title(f"{name} · {tf} · {STRATEGY_NAMES.get(tv['strategy'], tv['strategy'])} · {'LONG' if lg else 'SHORT'}", color=FG, loc="left", fontsize=11)
    return _png(fig, 200 if hd else 110)
