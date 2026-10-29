"""Per-trade money for the journal: broker amounts where the trade was executed (MT5 / Bybit), the broker-like backtest model where it ran,
else R × fixed risk (backtest deposit × autotrade risk %). Stop/take = money at SL / TP for the lot, commission = per-lot round turn × lot."""
import math
import atsim
import autotrade as at
import bybit_exec
import execcost
from core import db

FILLED = ("filled", "closed")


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


def _model(t, sp, risk_usd, ex, lev):
    entry, sl, tp, r = t.get("entry"), t.get("sl"), t.get("tp"), t.get("result_r")
    k, risk, val = t.get("cost") or {}, abs((t.get("entry") or 0) - (t.get("sl") or 0)), _val(sp)
    if "pnl" in k:
        sl_usd, tp_usd = _levels(k["lots"], val, entry, sl, tp)
        return {"usd": k["pnl"], "usd_src": "sim", "lots": k["lots"], "sl_usd": sl_usd, "tp_usd": tp_usd,
                "comm_usd": -k["comm_money"] if k.get("comm_money") else _comm(sp, ex, k["lots"]), "lev": lev["default"]}
    lots = math.floor(risk_usd / (risk * val) / sp["vol_step"] + 1e-9) * sp["vol_step"] if val and risk and sp["vol_step"] > 0 else None
    return {"usd": round(r * risk_usd, 2) if r is not None else None, "usd_src": "calc", "lots": round(lots, 4) if lots is not None else None,
            "sl_usd": -round(risk_usd, 2), "tp_usd": round(risk_usd * abs(tp - entry) / risk, 2) if risk and tp and entry else None,
            "comm_usd": _comm(sp, ex, lots) if lots else None, "lev": lev["default"]}


async def enrich(trades):
    if not trades:
        return trades
    c, ex = await at.config(), await execcost.config()
    risk_usd = await atsim.deposit() * c["risk_pct"] / 100
    specs = (await execcost.context(sorted({t["symbol"] for t in trades})))["specs"]
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "leverage": 1}) or {}
    mt5 = f"1:{ea['leverage']}" if ea.get("leverage") else None
    bb = f"{(await bybit_exec.config()).get('leverage')}x"
    lev = {"mt5": mt5, "bybit": bb, "default": bb if c.get("executor") == "bybit" else mt5}
    orders = {}
    async for o in db.ea_orders.find({"ref": {"$in": [t["id"] for t in trades]}, "source": "main", "lots": {"$gt": 0}}, {"_id": 0, "events": 0}).sort("created_at", 1):
        if o["status"] in FILLED or o["ref"] not in orders:
            orders[o["ref"]] = o
    for t in trades:
        o, sp = orders.get(t["id"]), specs.get(t["symbol"])
        m = _broker(t, o, sp, ex, lev) if o and o["status"] in FILLED else _model(t, sp, risk_usd, ex, lev)
        if m["usd"] is None and m["usd_src"] == "open" and t.get("result_r") is not None:
            m = {**_model(t, sp, risk_usd, ex, lev), **{k: v for k, v in m.items() if k not in ("usd", "usd_src")}}
        t["money"] = m
    return trades
