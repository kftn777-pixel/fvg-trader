"""Charts the built-in Telegram assistant attaches to its answers; each spec becomes a PNG:
price — real candles of any instrument (platform code like EURUSD / US500 or a TradingView ticker like BINANCE:BTCUSDT) with levels, zones, FVG and notes;
stats — the user's R curve and $ balance exactly as «Статистика» with «Как в автоторговле»;
line / area / bar / hbar / scatter / pie — any diagram from numbers. Labels are spread apart by charts.declutter."""
import asyncio
from bisect import bisect_left
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import mplfinance as mpf  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

import charts  # noqa: E402
from core import db  # noqa: E402

BG, FG, GRID = "#ffffff", "#131722", "#e5e7eb"
PAL = ["#2962FF", "#089981", "#F23645", "#f59e0b", "#9c27b0", "#f97316", "#0ea5e9", "#64748b"]
TF = {"H4": "H4", "4H": "H4", "240": "H4", "D": "D", "D1": "D", "1D": "D", "W": "W", "W1": "W", "1W": "W"}


def _ax(w=12, h=6.6):
    fig, ax = plt.subplots(figsize=(w, h), dpi=110)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)
    ax.tick_params(colors=FG, labelsize=10)
    for s in ax.spines.values():
        s.set_color("#d1d5db")
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    return fig, ax


def _title(ax, s, default=""):
    ax.set_title(str(s.get("title") or default)[:90], color=FG, fontsize=13, loc="left", pad=12, fontweight="bold")


def _note(ax, x, y, text, col="#131722"):
    ax.annotate(str(text)[:40], (x, y), xytext=(x, y), ha="center", va="bottom", fontsize=9, color="#ffffff", fontweight="bold",
                bbox={"facecolor": col, "edgecolor": "none", "pad": 2.5, "alpha": 0.92}, arrowprops={"arrowstyle": "-|>", "color": col, "lw": 1}, zorder=9)


def _thin_ticks(ax, labels):
    n = len(labels)
    step = max(1, -(-n // 14))
    ax.set_xticks(range(0, n, step))
    ax.set_xticklabels([str(labels[i])[:14] for i in range(0, n, step)], rotation=30 if n > 6 else 0, ha="right" if n > 6 else "center")


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _series(s):
    ser = s.get("series") or ([{"name": s.get("ylabel") or "", "values": s["y"]}] if s.get("y") else [])
    return [{"name": str(x.get("name") or "")[:30], "values": [_num(v) for v in x.get("values") or []]} for x in ser[:8]]


def diagram(s):
    kind = s.get("type", "line")
    x = list(s.get("x") or [])
    ser = _series(s)
    if not ser:
        raise ValueError("в диаграмме нет данных")
    if kind == "pie":
        vals = [v or 0 for v in ser[0]["values"]]
        fig, ax = plt.subplots(figsize=(10, 7), dpi=110)
        fig.patch.set_facecolor(BG)
        wedges, _ = ax.pie(vals, colors=(PAL * 4)[:len(vals)], startangle=90, counterclock=False, wedgeprops={"edgecolor": BG, "linewidth": 1.5})
        tot = sum(vals) or 1
        ax.legend(wedges, [f"{str(lbl)[:28]} — {v / tot * 100:.1f}%" for lbl, v in zip(x, vals)], loc="center left", bbox_to_anchor=(1, 0.5), frameon=False, fontsize=10)
        ax.axis("equal")
        _title(ax, s)
        return charts._png(fig)
    fig, ax = _ax()
    cat = any(_num(v) is None for v in x) or kind in ("bar", "hbar")
    pos = list(range(len(x))) if cat else [_num(v) for v in x]
    nser = len(ser)
    for k, sr in enumerate(ser):
        col = PAL[k % len(PAL)]
        ys = sr["values"][:len(pos)]
        if kind in ("bar", "hbar"):
            wdt = 0.8 / nser
            px = [p - 0.4 + wdt * (k + 0.5) for p in pos[:len(ys)]]
            vals = [v or 0 for v in ys]
            bars = (ax.barh if kind == "hbar" else ax.bar)(px, vals, wdt * 0.92, color=col, label=sr["name"] or None)
            if len(vals) * nser <= 16:
                ax.bar_label(bars, labels=[f"{v:,.4g}".replace(",", " ") for v in vals], padding=3, fontsize=9, color=FG)
                ax.margins(**{"x" if kind == "hbar" else "y": 0.12})
        elif kind == "scatter":
            ax.scatter(pos[:len(ys)], ys, color=col, s=36, label=sr["name"] or None, zorder=3)
        else:
            ax.plot(pos[:len(ys)], ys, color=col, linewidth=2.2, label=sr["name"] or None, marker="o" if len(ys) <= 24 else None, markersize=4)
            if kind == "area":
                ax.fill_between(pos[:len(ys)], [v or 0 for v in ys], color=col, alpha=0.15)
    if cat:
        if kind == "hbar":
            ax.set_yticks(pos)
            ax.set_yticklabels([str(v)[:28] for v in x])
            ax.invert_yaxis()
        else:
            _thin_ticks(ax, x)
    ax.set_xlabel(str(s.get("xlabel") or "")[:40], color=FG)
    ax.set_ylabel(str(s.get("ylabel") or "")[:40], color=FG)
    idx = {str(v): i for i, v in enumerate(x)}
    for n in (s.get("notes") or [])[:8]:
        nx = idx.get(str(n.get("x")), _num(n.get("x"))) if cat else _num(n.get("x"))
        if nx is not None and _num(n.get("y")) is not None:
            _note(ax, nx, _num(n["y"]), n.get("text", ""))
    if nser > 1:
        ax.legend(loc="upper left", bbox_to_anchor=(0, -0.14 if not cat or kind == "hbar" else -0.2), ncol=min(nser, 4), frameon=False, fontsize=10)
    _title(ax, s)
    return charts._png(fig)


def _ts(v):
    try:
        return int(datetime.fromisoformat(str(v)[:10]).replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return None


def _price_png(sym, tf, view, hist, s):
    from analysis import fvgs
    n = len(view)
    times = [x["t"] for x in view]
    levels = [(lv.get("price"), str(lv.get("label") or "")[:28]) for lv in (s.get("levels") or [])[:8] if _num(lv.get("price")) is not None]
    zones = [z for z in (s.get("zones") or [])[:6] if _num(z.get("from")) is not None and _num(z.get("to")) is not None]
    lo, hi = min(x["l"] for x in view), max(x["h"] for x in view)
    span0 = hi - lo
    keep = lambda p: lo - span0 * 0.6 <= p <= hi + span0 * 0.6  # noqa: E731
    levels = [(float(p), lbl) for p, lbl in levels if keep(float(p))]
    zones = [z for z in zones if keep(float(z["from"])) and keep(float(z["to"]))]
    ys = [lo, hi] + [p for p, _ in levels] + [float(z[k]) for z in zones for k in ("from", "to")]
    fig, axes = mpf.plot(charts._df(view), type="candle", style=charts.STYLE, returnfig=True, xrotation=0, ylabel="", figsize=(14, 7.4),
                         datetime_format="%d.%m.%y" if tf != "H4" else "%d.%m %H:%M", update_width_config={"candle_linewidth": 0.8, "candle_width": 0.7})
    ax = axes[0]
    pad = (max(ys) - min(ys)) * 0.08
    ax.set_ylim(min(ys) - pad, max(ys) + pad)
    ax.set_xlim(-1, n + 0.5)
    ax.grid(True, axis="y", color="#c7c7c7", linewidth=0.5, zorder=0)
    if s.get("fvg", True):
        charts._zones(ax, [z for z in fvgs(hist) if z["t"] >= times[0] - 86400 * 400], times, charts.COL["h4" if tf == "H4" else "d" if tf == "D" else "w"], f"{tf} FVG", 0.14, True)
    for k, z in enumerate(zones):
        a, b = sorted((float(z["from"]), float(z["to"])))
        col = PAL[(k + 3) % len(PAL)]
        ax.add_patch(Rectangle((-0.5, a), n, b - a, facecolor=col, alpha=0.16, edgecolor=col, linewidth=0.8, zorder=1))
        ax.text(1, (a + b) / 2, f" {str(z.get('label') or '')[:28]}", color=col, fontsize=9, fontweight="bold", va="center", zorder=5,
                bbox={"facecolor": BG, "alpha": 0.75, "edgecolor": "none", "pad": 1})
    for k, (p, lbl) in enumerate(levels):
        charts._rlabel(ax, n, p, PAL[k % len(PAL)], lbl)
    for nt in (s.get("notes") or [])[:6]:
        t, p = _ts(nt.get("t")), _num(nt.get("price"))
        if t and p is not None and times[0] <= t <= times[-1] + 86400 * 7:
            _note(ax, max(bisect_left(times, t + 1) - 1, 0), p, nt.get("text", ""), "#9c27b0")
    last = view[-1]
    ax.set_title(f"{charts_name(sym)} · {tf} · последняя цена {last['c']:.5g}" + (f" · {str(s['title'])[:60]}" if s.get("title") else ""), color=FG, loc="left", fontsize=12)
    return charts._png(fig)


def charts_name(sym):
    import instruments
    return f"{instruments.NAMES[sym]} ({sym})" if sym in instruments.NAMES else sym


async def price(s):
    from candles import get_candles
    sym = str(s.get("symbol") or "").strip().upper().replace(" ", "")
    if not sym:
        raise ValueError("не указан инструмент")
    tf = TF.get(str(s.get("tf") or "D").upper(), "D")
    n = max(20, min(int(_num(s.get("bars")) or 120), 300))
    hist, _ = await get_candles(sym, tf, max(n, 300))
    if not hist:
        raise ValueError(f"нет свечей {sym}")
    return await asyncio.to_thread(_price_png, sym, tf, hist[-n:], hist, s)


def _stats_png(rows, sim, s, src):
    show = s.get("show") or "both"
    panes = (["r"] if show == "r" or not sim else ["balance"] if show == "balance" else ["r", "balance"])
    fig, axs = plt.subplots(len(panes), 1, figsize=(12, 4.2 * len(panes) + 0.6), dpi=110, squeeze=False)
    fig.patch.set_facecolor(BG)
    lbl = {"all": "Все", "backtest": "Бэктест", "live": "Форвард"}[src]
    for ax, p in zip(axs[:, 0], panes):
        ax.set_facecolor(BG)
        ax.grid(True, color=GRID, linewidth=0.7)
        ax.tick_params(colors=FG, labelsize=9)
        if p == "r":
            eq, peak, xs, ys, dd = 0.0, 0.0, [], [], []
            for t in rows:
                eq += t["result_r"]
                peak = max(peak, eq)
                xs.append(datetime.fromisoformat((t.get("closed_time") or t["setup_time"])[:19]))
                ys.append(eq)
                dd.append(eq - peak)
            ax.plot(xs, ys, color="#089981", linewidth=1.8)
            ax.fill_between(xs, ys, [y - d for y, d in zip(ys, dd)], color="#F23645", alpha=0.12)
            ax.set_ylabel("R", color=FG)
            ax.set_title(f"Кривая капитала · {lbl} · как в автоторговле · {len(rows)} сделок · {ys[-1]:+.1f}R · макс. просадка {-min(dd):.1f}R",
                         color=FG, fontsize=11, loc="left")
        else:
            xs = [datetime.fromisoformat(q["t"][:19]) for q in sim["curve"]]
            ys = [q["bal"] for q in sim["curve"]]
            ax.plot(xs, ys, color="#2962FF", linewidth=1.8)
            if ys and min(ys) > 0 and max(ys) / min(ys) > 50:
                ax.set_yscale("log")
            ax.set_ylabel("$", color=FG)
            ax.set_title(f"Баланс со сложным процентом · депозит {sim['deposit']:,.0f} $ → {sim['final']:,.0f} $ · просадка {sim['max_dd_pct']}%".replace(",", " "),
                         color=FG, fontsize=11, loc="left")
    if s.get("title"):
        fig.suptitle(str(s["title"])[:90], x=0.01, ha="left", fontsize=13, fontweight="bold", color=FG)
    fig.tight_layout()
    return charts._png(fig)


async def stats(s):
    import atsim
    src = s.get("source") if s.get("source") in ("all", "backtest", "live") else "all"
    q = {"status": "closed", "result_r": {"$ne": None}, "source": src if src != "all" else {"$ne": "manual"}}
    rows = await atsim.as_view(await db.trades.find(q, {"_id": 0, "id": 1, "source": 1, "result_r": 1, "closed_time": 1, "setup_time": 1}).to_list(200000), src, True)
    rows.sort(key=lambda t: t.get("closed_time") or t["setup_time"])
    if not rows:
        raise ValueError("сделок для статистики пока нет")
    sim = await atsim.run() if src != "live" and s.get("show") != "r" else None
    return await asyncio.to_thread(_stats_png, rows, sim, s, src)


async def render(s):
    """PNG bytes for one chart spec."""
    kind = s.get("type")
    if kind == "price":
        return await price(s)
    if kind == "stats":
        return await stats(s)
    return await asyncio.to_thread(diagram, s)
