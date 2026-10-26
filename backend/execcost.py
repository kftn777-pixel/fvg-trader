"""Execution realism for backtests (engine + breakout history): the broker's min lot (trade skipped when the risk lot is smaller)
and costs = spread + slippage + commission − swap. Slippage = 0.8 × ATR(14) × √(delay / bar length): expected adverse move during
the execution delay on market entries and stop / market exits; limit entries and take-profits fill at their price.
Commission per lot (round turn) comes from the account's MT5 deal history, else the user's number; swap from the broker spec,
charged at each server-midnight rollover on trading days (×3 on the triple-swap weekday)."""
import math
import statistics
from bisect import bisect_right
from analysis import atr
from core import db, get_settings, save_settings, pip_size
import instruments
import mt5map

DEFAULT = {"enabled": True, "deposit": 10000.0, "risk_pct": 1.0, "delay_s": 10, "broker_only": False, "commission": 0.0, "swap": True}
MAD = 0.8
H4 = 14400
STOP_EXITS = ("sl", "timeout", "rule_exit")


async def config():
    return {**DEFAULT, **((await get_settings()).get("exec_costs") or {})}


async def save(patch):
    c = {**(await config()), **patch}
    await save_settings({"exec_costs": c})
    return c


def slip(atr_v, delay_s, tf_sec=H4):
    return MAD * atr_v * math.sqrt(max(delay_s, 0) / tf_sec)


def _spec(d):
    sp = d.get("spreads") or []
    return {"broker": d["_id"], "spread": statistics.median(sp) * (d.get("point") or 0) if sp else 0, "tick_value": d.get("tick_value") or 0,
            "tick_size": d.get("tick_size") or 0, "vol_min": d.get("vol_min") or 0, "vol_step": d.get("vol_step") or 0, "point": d.get("point") or 0,
            "comm_lot": d.get("comm_lot") if (d.get("comm_vol") or 0) > 0 else None, "swap_mode": d.get("swap_mode") or 0,
            "swap_long": d.get("swap_long") or 0, "swap_short": d.get("swap_short") or 0, "swap3": d.get("swap3", 3)}


async def context(syms):
    import mt5feed
    c = await config()
    specs = {}
    for sym in syms:
        b = await mt5map.resolve(sym)
        d = b and await db.mt5_symbols.find_one({"_id": b}, {"desc": 0, "path": 0, "batch": 0})
        specs[sym] = _spec(d) if d else None
    return {"cfg": c, "specs": specs, "off": (await mt5feed.ea()).get("off") or 0}


def nights(t0, t1, off, swap3=3):
    """Rollovers held: server-midnight crossings whose ending day is Mon–Fri; ×3 on the triple-swap day (MT5: 0=Sunday … 3=Wednesday)."""
    if not t0 or not t1 or t1 <= t0:
        return 0
    triple, n = (int(swap3) - 1) % 7, 0
    for d in range(int((t0 + off) // 86400), int((t1 + off) // 86400)):
        wd = (d + 3) % 7
        if wd < 5:
            n += 3 if wd == triple else 1
    return n


def swap_money(sp, long, price):
    """Swap per lot per night in account currency (positive = credit)."""
    v, m = sp["swap_long"] if long else sp["swap_short"], sp["swap_mode"]
    if not v or not sp["tick_size"]:
        return 0.0
    if m == 1:
        return v * sp["point"] / sp["tick_size"] * sp["tick_value"]
    if m in (2, 3, 4, 9):
        return v
    if m in (5, 6):
        return price / sp["tick_size"] * sp["tick_value"] * v / 100 / 360
    return 0.0


async def filter_broker(syms):
    """broker_only: keeps instruments the connected MT5 broker has. Raises if the broker list is unknown."""
    if not (await config())["broker_only"]:
        return syms
    if not await mt5map.known():
        raise ValueError("включено «только символы брокера», но список символов MT5 ещё не получен — запустите советник FVG_MT5_Bridge")
    return [s for s in syms if await mt5map.resolve(s)]


def atr_at(h4, t):
    i = bisect_right(h4, t, key=lambda c: c["t"])
    return atr(h4[max(0, i - 16): i])


def cost(ctx, sym, entry, sl, r_gross, market_in, stop_out, atr_v, fallback_spread, long=True, t_in=None, t_out=None):
    c, sp = ctx["cfg"], ctx["specs"].get(sym)
    risk = abs(entry - sl)
    if risk <= 0:
        return None
    spread = (sp and sp["spread"]) or fallback_spread
    s = slip(atr_v, c["delay_s"])
    px = spread + (s if market_in else 0) + (s if stop_out else 0)
    out = {"spread": round(spread, 8), "slip": round(s, 8), "cost_r": round(px / risk, 3), "r_gross": r_gross, "r": round(r_gross - px / risk, 3),
           "broker": sp and sp["broker"]}
    if sp and sp["tick_value"] > 0 and sp["tick_size"] > 0 and sp["vol_step"] > 0:
        per_lot = risk / sp["tick_size"] * sp["tick_value"]
        lots = math.floor(c["deposit"] * c["risk_pct"] / 100 / per_lot / sp["vol_step"] + 1e-9) * sp["vol_step"]
        comm = sp["comm_lot"] if sp["comm_lot"] is not None else c["commission"]
        n = nights(t_in, t_out, ctx.get("off") or 0, sp["swap3"]) if c["swap"] else 0
        sw = swap_money(sp, long, entry) * n
        out.update(lots=round(lots, 4), vol_min=sp["vol_min"], comm_lot=round(comm, 4), comm_src="mt5" if sp["comm_lot"] is not None else "manual",
                   comm_r=round(comm / per_lot, 4), nights=n, swap_r=round(sw / per_lot, 4) + 0.0, r=round(out["r"] - comm / per_lot + sw / per_lot, 3))
        if lots < sp["vol_min"] - 1e-12:
            out["skip"] = True
        else:
            out.update(pnl=round(out["r"] * lots * per_lot, 2), comm_money=round(comm * lots, 2), swap_money=round(sw * lots, 2) + 0.0)
    return out


def engine_docs(docs, h4, ctx):
    """Engine backtest trades -> (kept with net R, number skipped by min lot)."""
    kept, skipped = [], 0
    for d in docs:
        k = cost(ctx, d["symbol"], d["entry"], d["sl"], d["result_r"], d["order_type"] == "market", d.get("outcome") == "sl",
                 atr_at(h4, int(d["setup_bar"]) // 1000), d.get("spread") or 0, d["direction"] == "long",
                 d.get("fill_t") or int(d["setup_bar"]) // 1000, d.get("close_t"))
        if not k:
            kept.append(d)
            continue
        if k.get("skip"):
            skipped += 1
            continue
        d.update(result_r=k["r"], cost=k)
        kept.append(d)
    return kept, skipped


def bo_event(ev, h4, ctx):
    """History (backfill) breakout trade: net R; status no_lot when the broker's min lot is above the risk lot."""
    tr = ev.get("trade")
    if not ctx["cfg"]["enabled"] or not ev.get("backfill") or not tr:
        return
    g = tr.get("gross") or ({"status": tr["status"], "result_r": tr["result_r"]} if tr.get("status") in ("tp",) + STOP_EXITS and tr.get("result_r") is not None else None)
    if not g:
        return
    base = instruments.BYBIT.get(ev["symbol"], ev["symbol"])
    k = cost(ctx, ev["symbol"], tr["entry"], tr["sl"], g["result_r"], tr.get("mode", "market") == "market", g["status"] in STOP_EXITS,
             atr_at(h4, tr.get("entry_t") or tr.get("order_t") or ev["bar_t"]), 1.2 * pip_size(base), tr["direction"] == "long",
             tr.get("entry_t") or tr.get("order_t"), tr.get("exit_t"))
    if not k:
        return
    tr.update(gross=g, cost=k, result_r=None if k.get("skip") else k["r"], status="no_lot" if k.get("skip") else g["status"])


def summary(items):
    """items: cost dicts of executed trades."""
    ks = [k for k in items if k]
    pnl = [k["pnl"] for k in ks if "pnl" in k]
    avg = lambda f: round(sum(k.get(f) or 0 for k in ks) / len(ks), 4) if ks else 0  # noqa: E731
    tot = lambda f: round(sum(k.get(f) or 0 for k in ks), 2)  # noqa: E731
    return {"n": len(ks), "avg_cost_r": round(sum(k["cost_r"] for k in ks) / len(ks), 3) if ks else 0, "avg_comm_r": avg("comm_r"), "avg_swap_r": avg("swap_r"),
            "comm_money": tot("comm_money"), "swap_money": tot("swap_money"), "comm_mt5": sum(1 for k in ks if k.get("comm_src") == "mt5"),
            "pnl": round(sum(pnl), 2) if pnl else None, "with_broker": sum(1 for k in ks if k.get("broker"))}
