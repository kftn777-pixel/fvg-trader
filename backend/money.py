"""Per-trade money for the journal: broker amounts where the trade was executed (MT5 / Bybit), the broker-like backtest model where it ran,
else R × risk. Risk is fixed (backtest deposit × autotrade risk %) or, with «$ с ростом баланса», risk % of the balance at entry:
backtest trades — the «Как в автоторговле» balance, live trades — the MT5 account balance (else the start deposit grown by closed live trades).
Stop/take = money at SL / TP for the lot, commission = per-lot round turn × lot."""
import math
from bisect import bisect_left
import atsim
import autotrade as at
import bybit_exec
import execcost
from core import db, get_settings, save_settings

FILLED = ("filled", "closed")
LIVE_Q = {"source": "live", "status": "closed", "result_r": {"$ne": None}}


def _val(sp):
    return sp["tick_value"] / sp["tick_size"] if sp and sp["tick_size"] > 0 and sp["tick_value"] > 0 else None


def _levels(lots, unit, entry, sl, tp):
    if not (lots and unit and entry):
        return None, None
    return (-round(abs(entry - sl) * unit * lots, 2) if sl else None), (round(abs(tp - entry) * unit * lots, 2) if tp else None)


def _comm(sp, ex, lots):
    per = sp["comm_lot"] if sp and sp.get("comm_lot") is not None else ex["commission"]
    return -round(per * lots, 2) if lots else None


def _broker(t, o, sp, ex, lev):
    bb = bool(o.get("bybit"))
    lots = o["lots"]
    sl_usd, tp_usd = _levels(lots, 1.0 if bb else _val(sp), o.get("fill_price") or o.get("entry"), o.get("sl"), o.get("tp"))
    closed = o.get("status") == "closed" and o.get("profit") is not None
    return {"usd": o["profit"] if closed else None, "usd_src": ("bybit" if bb else "mt5") if closed else "open", "lots": lots,
            "sl_usd": sl_usd, "tp_usd": tp_usd, "comm_usd": None if bb else _comm(sp, ex, lots), "lev": lev["bybit"] if bb else lev["mt5"]}


def _sim(t, sp, ex, lev, k, f):
    """Broker-like backtest money; with balance growth the lot is scaled by risk at entry ÷ simulation risk."""
    entry, sl, tp = t.get("entry"), t.get("sl"), t.get("tp")
    lots, pnl, comm = k["lots"], k["pnl"], k.get("comm_money")
    if f != 1 and lots and sp and sp["vol_step"] > 0:
        new = math.floor(lots * f / sp["vol_step"] + 1e-9) * sp["vol_step"]
        q = new / lots
        lots, pnl, comm = round(new, 4), round(pnl * q, 2), comm and comm * q
    sl_usd, tp_usd = _levels(lots, _val(sp), entry, sl, tp)
    return {"usd": pnl, "usd_src": "sim", "lots": lots, "sl_usd": sl_usd, "tp_usd": tp_usd,
            "comm_usd": -round(comm, 2) if comm else _comm(sp, ex, lots), "lev": lev["default"]}


def _model(t, sp, risk_usd, ex, lev, sim_risk):
    entry, sl, tp, r = t.get("entry"), t.get("sl"), t.get("tp"), t.get("result_r")
    k, risk, val = t.get("cost") or {}, abs((t.get("entry") or 0) - (t.get("sl") or 0)), _val(sp)
    if "pnl" in k:
        return _sim(t, sp, ex, lev, k, risk_usd / sim_risk if sim_risk else 1)
    lots = math.floor(risk_usd / (risk * val) / sp["vol_step"] + 1e-9) * sp["vol_step"] if val and risk and sp["vol_step"] > 0 else None
    return {"usd": round(r * risk_usd, 2) if r is not None else None, "usd_src": "calc", "lots": round(lots, 4) if lots is not None else None,
            "sl_usd": -round(risk_usd, 2), "tp_usd": round(risk_usd * abs(tp - entry) / risk, 2) if risk and tp and entry else None,
            "comm_usd": _comm(sp, ex, lots) if lots else None, "lev": lev["default"]}


async def compound_on():
    return bool((await get_settings()).get("usd_compound", True))


async def set_compound(on):
    await save_settings({"usd_compound": bool(on)})


async def _live(pct):
    """Live balance at time: start (MT5 balance now, else backtest deposit) × growth of closed live trades (R × risk % each)."""
    rows = sorted([(t.get("closed_time") or t["setup_time"], t["result_r"]) for t in
                   await db.trades.find(LIVE_Q, {"_id": 0, "closed_time": 1, "setup_time": 1, "result_r": 1}).to_list(None)])
    ts, gs, g = [], [], 1.0
    for when, r in rows:
        g *= max(0.0, 1 + r * pct / 100)
        ts.append(when)
        gs.append(g)
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "balance": 1}) or {}
    src = "mt5" if ea.get("balance") else "paper"
    scale = ea["balance"] / g if src == "mt5" and g > 0 else await atsim.deposit()

    def bal(iso):
        i = bisect_left(ts, iso or "")
        return scale * (gs[i - 1] if i else 1.0)
    return bal, {"src": src, "now": round(scale * g, 2), "start": round(scale, 2), "trades": len(rows)}


async def basis():
    c = await at.config()
    _, live = await _live(c["risk_pct"])
    return {"on": await compound_on(), "risk_pct": c["risk_pct"], "deposit": await atsim.deposit(), "live": live}


async def risk_fn(c):
    """(trade → risk $, basis label). Fixed risk unless «$ с ростом баланса» is on."""
    if not await compound_on():
        fixed = await atsim.deposit() * c["risk_pct"] / 100
        return (lambda t: fixed), "fixed"
    bt, (live, info) = await atsim.risk_at(), await _live(c["risk_pct"])
    return (lambda t: bt(t) if t.get("source") == "backtest" else live(t.get("setup_time")) * c["risk_pct"] / 100), info["src"]


async def current_risk():
    """Risk $ of the next trade (fixed, or risk % of the live balance now)."""
    c = await at.config()
    if not await compound_on():
        return await atsim.deposit() * c["risk_pct"] / 100
    return (await _live(c["risk_pct"]))[1]["now"] * c["risk_pct"] / 100


async def enrich(trades):
    if not trades:
        return trades
    c, ex = await at.config(), await execcost.config()
    risk_of, kind = await risk_fn(c)
    sim_risk = ex["deposit"] * ex["risk_pct"] / 100
    specs = (await execcost.context(sorted({t["symbol"] for t in trades})))["specs"]
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "leverage": 1}) or {}
    mt5 = f"1:{ea['leverage']}" if ea.get("leverage") else None
    bb = f"{(await bybit_exec.config()).get('leverage')}x"
    lev = {"mt5": mt5, "bybit": bb, "default": bb if c.get("executor") == "bybit" else mt5}
    orders = {}
    async for o in db.ea_orders.find({"ref": {"$in": [t["id"] for t in trades]}, "source": {"$in": ["main", "bo"]}, "lots": {"$gt": 0}}, {"_id": 0, "events": 0}).sort("created_at", 1):
        if o["status"] in FILLED or o["ref"] not in orders:
            orders[o["ref"]] = o
    for t in trades:
        o, sp, risk = orders.get(t["id"]), specs.get(t["symbol"]), risk_of(t)
        m = _broker(t, o, sp, ex, lev) if o and o["status"] in FILLED else _model(t, sp, risk, ex, lev, sim_risk)
        if m["usd"] is None and m["usd_src"] == "open" and t.get("result_r") is not None:
            m = {**_model(t, sp, risk, ex, lev, sim_risk), **{k: v for k, v in m.items() if k not in ("usd", "usd_src")}}
        t["money"] = {**m, "risk_usd": round(risk, 2), "basis": "fixed" if kind == "fixed" else ("bt" if t.get("source") == "backtest" else kind)}
    return trades
