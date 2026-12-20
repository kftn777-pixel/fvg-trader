"""Virtual test strategies — calculation only, no orders. «Зеркальная»: every closed engine / breakout history signal mirrored:
same entry time and price, opposite direction; stop beyond the nearest opposite H4 fractal + buf% ATR; take = tp_mult × stop.
Best stop: per instrument, the fractal buffer (% ATR) that maximizes money at the autotrade risk %. Portfolio replay, risk %,
limits and broker execution costs are the same as for the base strategy («как в автоторговле»)."""
import asyncio
import logging
from bisect import bisect_right
from datetime import datetime, timezone
from analysis import atr, fractals
from candles import get_candles
from core import db, get_settings, now_iso, pip_size, save_settings
import atsim
import autotrade as at
import execcost
import instruments
from stats import compute, metrics
from tenant import PerUser

log = logging.getLogger("vstrat")
H4 = 14400
GRID = [0, 10, 20, 30, 40, 50, 60, 80, 100]
MAX_BARS = 300
DEFAULT = {"buf_pct": 20, "tp_mult": 2.0}
_task = PerUser({"running": False, "stage": ""})


async def config():
    return {**DEFAULT, **((await get_settings()).get("vstrat") or {})}


async def save(patch):
    c = {**(await config()), **patch}
    await save_settings({"vstrat": c})
    return c


def _prep(x, h4, ts):
    """Mirror geometry independent of the buffer: entry, direction, nearest opposite fractal, ATR, walk start."""
    fill = x.get("fill") or x["t0"]
    i = bisect_right(ts, fill) - 1
    if i < 20 or i + 2 >= len(h4) or not x.get("entry"):
        return None
    d = 1 if x["dir"] == "short" else -1
    e = x["entry"]
    highs, lows = fractals(h4[max(0, i - 80): i + 1], 2)
    fr = [f for f in (lows if d == 1 else highs) if (f["price"] < e if d == 1 else f["price"] > e)]
    a = atr(h4[max(0, i - 15): i + 1])
    base_risk = abs(e - (x.get("sl") or e))
    level = fr[-1]["price"] if fr else (e - d * base_risk if base_risk else None)
    return level is not None and a > 0 and {"d": d, "e": e, "level": level, "atr": a, "start": i + 1}


def _walk(h4, g, buf_pct, tp_mult):
    d, e = g["d"], g["e"]
    sl = g["level"] - d * buf_pct / 100 * g["atr"]
    risk = (e - sl) * d
    if risk <= 0:
        return None
    tp = e + d * tp_mult * risk
    for b in h4[g["start"]: g["start"] + MAX_BARS]:
        if (b["l"] <= sl) if d == 1 else (b["h"] >= sl):
            return {"sl": sl, "tp": tp, "r": -1.0, "status": "sl", "t1": b["t"] + H4}
        if (b["h"] >= tp) if d == 1 else (b["l"] <= tp):
            return {"sl": sl, "tp": tp, "r": float(tp_mult), "status": "tp", "t1": b["t"] + H4}
    seg = h4[g["start"]: g["start"] + MAX_BARS]
    if len(seg) < MAX_BARS:
        return None
    return {"sl": sl, "tp": tp, "r": round((seg[-1]["c"] - e) * d / risk, 3), "status": "timeout", "t1": seg[-1]["t"] + H4}


def _net(ctx, x, g, w, h4):
    base = instruments.BYBIT.get(x["symbol"], x["symbol"])
    if not ctx["cfg"]["enabled"]:
        return w["r"]
    k = execcost.cost(ctx, x["symbol"], g["e"], w["sl"], w["r"], True, w["status"] != "tp", g["atr"], 1.2 * pip_size(base),
                      g["d"] == 1, h4[g["start"]]["t"], w["t1"])
    return None if not k or k.get("skip") else k["r"]


def _build(sigs, bars, ctx, tp_mult, grid):
    """-> per symbol: list of (signal, {buf: (r_net, t1, stop_atr)})."""
    out = {}
    for x in sigs:
        h4 = bars.get(x["symbol"]) or []
        g = h4 and _prep(x, h4, [b["t"] for b in h4])
        if not g:
            continue
        var = {}
        for buf in grid:
            w = _walk(h4, g, buf, tp_mult)
            r = w and _net(ctx, x, g, w, h4)
            if r is not None:
                var[buf] = (r, w["t1"], round(abs(g["e"] - w["sl"]) / g["atr"], 2))
        if var:
            out.setdefault(x["symbol"], []).append((x, var))
    return out


def _variant(rows, pick):
    """Mirror signals for atsim.replay with the buffer chosen by pick(symbol)."""
    sigs = []
    for sym, items in rows.items():
        buf = pick(sym)
        for x, var in items:
            if buf in var:
                r, t1, _ = var[buf]
                sigs.append({**x, "id": f"m{x['id']}", "dir": "long" if x["dir"] == "short" else "short", "r": r, "t1": max(t1, x["t0"])})
    return sigs


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def _summary(name, sigs, c, dep, risk_money, pairs):
    """Card numbers + full statistics report (same shape as /api/stats) over the trades the autotrade rules would take."""
    if not sigs:
        return {"name": name, "metrics": metrics([]), "final": dep, "return_pct": 0, "max_dd_pct": 0, "curve": [], "taken": 0, "signals": 0}, None
    r = atsim.replay(sigs, c, dep)
    trades = [{"id": x["id"], "symbol": x["symbol"], "strategy": x["kind"] if x["src"] == "main" else "BO", "direction": x["dir"], "phase": x.get("phase"),
               "setup_time": _iso(x["t0"]), "closed_time": _iso(x["t1"]), "result_r": x["r"], "status": "closed", "source": "backtest"} for x in r["taken"]]
    rep = compute(trades, lambda t: t["result_r"] * risk_money)
    syms = {t["symbol"] for t in trades}
    rep |= {"pairs": [p for p in pairs if p in syms] + sorted(syms - set(pairs)), "usd_basis": {"risk_usd": round(risk_money, 2)},
            "usd_growth": round(r["final"] - dep, 2), "deposit": dep}
    return {"name": name, "metrics": metrics([x["r"] for x in r["taken"]]), "final": round(r["final"], 2), "return_pct": round((r["final"] / dep - 1) * 100, 2),
            "max_dd_pct": round(r["max_dd"] * 100, 2), "curve": atsim._thin(r["curve"]), "taken": len(r["taken"]), "signals": len(sigs)}, rep


async def run():
    _task.update(running=True, stage="сигналы основной стратегии")
    try:
        vc, c, dep = await config(), await at.config(), await atsim.deposit()
        base = [x for x in await atsim.signals() if x.get("r") is not None]
        syms = sorted({x["symbol"] for x in base})
        bars = {}
        for n, s in enumerate(syms):
            _task["stage"] = f"свечи H4 {n + 1}/{len(syms)}"
            try:
                bars[s] = (await get_candles(s, "H4", 3000))[0]
            except Exception as e:  # noqa: BLE001
                log.warning("vstrat %s: %s", s, e)
        _task["stage"] = "зеркальные сделки"
        ctx = await execcost.context(syms)
        risk_money = dep * c["risk_pct"] / 100
        grid = sorted(set(GRID) | {vc["buf_pct"]})
        rows = await asyncio.to_thread(_build, base, bars, ctx, vc["tp_mult"], grid)
        best, per = {}, []
        for sym, items in rows.items():
            money = {b: sum(v[b][0] for x, v in items if b in v and not x.get("pre")) * risk_money for b in grid}
            live = [k for k in grid if any(k in v for x, v in items if not x.get("pre"))]
            b = max(live, key=lambda k: (round(money[k], 6), -abs(k - vc["buf_pct"]))) if live else None
            best[sym] = b
            fixed = [v[vc["buf_pct"]] for x, v in items if vc["buf_pct"] in v and not x.get("pre")]
            top = [v[b] for x, v in items if b in v and not x.get("pre")]
            per.append({"symbol": sym, "trades": sum(1 for x, _ in items if not x.get("pre")), "best_buf": b, "best_money": round(money[b], 2) if b is not None else 0, "fixed_money": round(money.get(vc["buf_pct"], 0), 2),
                        "avg_stop_atr": round(sum(x[2] for x in top) / len(top), 2) if top else None,
                        "fixed_r": round(sum(x[0] for x in fixed), 2), "best_r": round(sum(x[0] for x in top), 2), "grid": {str(k): round(v, 2) for k, v in money.items()}})
        per.sort(key=lambda p: (p["best_buf"] is None, -p["best_money"]))
        lbl = f"тейк {vc['tp_mult']:g}× стоп"
        pairs = (await get_settings())["pairs"]
        variants = [("Основная", base), (f"Зеркальная · стоп за фракталом +{vc['buf_pct']:g}% ATR · {lbl}", _variant(rows, lambda s: vc["buf_pct"])),
                    (f"Зеркальная · лучший стоп по инструментам · {lbl}", _variant(rows, lambda s: best.get(s)))]
        _task["stage"] = "отчёты по тестовым стратегиям"
        done = [_summary(n, sg, c, dep, risk_money, pairs) for n, sg in variants]
        res = {"at": now_iso(), "cfg": vc, "deposit": dep, "risk_pct": c["risk_pct"], "costs": ctx["cfg"]["enabled"],
               "strategies": [x for x, _ in done], "per_symbol": per}
        for i, (x, rep) in enumerate(done[1:], 1):
            await db.vstrat.replace_one({"_id": f"report:{i}"}, {"_id": f"report:{i}", "name": x["name"], "at": res["at"], **(rep or {})}, upsert=True)
        await db.vstrat.replace_one({"_id": "last"}, {"_id": "last", **res}, upsert=True)
    except Exception as e:  # noqa: BLE001
        log.exception("vstrat")
        await db.vstrat.update_one({"_id": "last"}, {"$set": {"error": str(e), "at": now_iso()}}, upsert=True)
    finally:
        _task.update(running=False, stage="")


async def status():
    return {**dict(_task), "cfg": await config(), "result": await db.vstrat.find_one({"_id": "last"}, {"_id": 0})}


async def report(i):
    return await db.vstrat.find_one({"_id": f"report:{i}"}, {"_id": 0})
