"""Odds of an open position from the history of its self-analysis group: asset type × entry strategy × size of the entry imbalance
(H4 FVG of the setup bar in ATR). From the group's closed trades that passed the position's current state (went at least as far in
profit / in loss): chance to reach the take, chance to reach the early exit point (centre of the zone where trades turned back), the
cancel point (90 % of winners never went deeper against them) and the instrument's false imbalances (reversed to the stop before
+0.3R). The forecast is walk-forward tested on the whole history: each trade is forecast only from trades closed before its setup —
the share of correct forecasts is the second number («верность прогноза»). Early exit point = the fixed exit that gave the group's
trades (in the same state) the best average result: a trade that reached it books it, the others keep their real result."""
import asyncio
import math
from bisect import bisect_left
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

import grid
import heavy
from analysis import atr
from core import db, now_iso
from tenant import PerUser

V = 4
FLOOR, MIN_N, MIN_COND, MIN_INST, CAP = 0.3, 15, 10, 10, 0.95
STATES = (-0.5, 0.0, 0.5, 1.0)
IMB_RU = {"s": "малый", "m": "средний", "l": "крупный", "-": "—"}
KIND_RU = {"forex": "Форекс", "metals": "Металлы", "commodities": "Товары", "indices": "Индексы", "stocks": "Акции", "crypto": "Крипто"}
H4 = grid.H4
KD, ST, IB, MFE, MAE, TP, WIN, BASE, T_IN, T_END, RR, RES, OPP, OPPX = range(14)
STEP = 0.1
_job = PerUser({"task": None, "stage": "", "error": None})
_mem = PerUser({"at": None, "m": None})


def imb_bucket(x):
    return "-" if x is None else "s" if x < 0.5 else "m" if x < 1.0 else "l"


def entry_imbalance(bars, setup_t, direction):
    """Size of the H4 FVG formed by the setup bar (gap between bar i-2 and the setup bar) in ATR(14); None when there is none."""
    ts = [b["t"] for b in bars]
    s = bisect_left(ts, setup_t)
    if s >= len(bars) or ts[s] != setup_t or s < 2:
        return None
    bar, b2 = bars[s], bars[s - 2]
    gap = bar["l"] - b2["h"] if direction == "long" else b2["l"] - bar["h"]
    a = atr(bars[max(0, s - 15):s + 1])
    return round(gap / a, 3) if gap > 0 and a else None


def ref_imbalance(bars, setup_t, direction):
    """The entry imbalance for «stronger opposite» checks: the setup bar's FVG, else the last FVG in the trade direction within 6 bars before it."""
    ib = entry_imbalance(bars, setup_t, direction)
    if ib or not setup_t:
        return ib
    s = bisect_left([b["t"] for b in bars], setup_t)
    own = [x[2] for x in fvgs(bars, max(0, s - 7), direction == "long", min(s + 1, len(bars))) if x[1] > 0]
    return own[-1] if own else None


def fvgs(bars, i, lg, j=None):
    """H4 FVGs completed in bars i+1…j−1 (default: to the end): (index, +1 with / −1 against the position, size in ATR(14))."""
    out = []
    for k in range(max(i + 1, 2), len(bars) if j is None else j):
        up, dn = bars[k]["l"] - bars[k - 2]["h"], bars[k - 2]["l"] - bars[k]["h"]
        gap, sg = (up, 1) if up > 0 else (dn, -1) if dn > 0 else (0, 0)
        if sg:
            a = atr(bars[max(0, k - 15):k + 1])
            out.append((k, sg if lg else -sg, round(gap / a, 3) if a else 0.0))
    return out


def keys(kd, st, ib):
    return (f"g|{kd}|{st}|{ib}", f"k|{kd}|{st}", f"s|{st}")


class Store:
    """Growing columns of one group (mfe, mae, tp, win) for vectorised counts."""
    __slots__ = ("mfe", "mae", "tp", "win", "res", "n")

    def __init__(self):
        self.mfe, self.mae, self.tp, self.win, self.res, self.n = np.zeros(64), np.zeros(64), np.zeros(64, bool), np.zeros(64, bool), np.zeros(64), 0

    def add(self, r):
        if self.n == len(self.mfe):
            for a in self.__slots__[:5]:
                setattr(self, a, np.concatenate([getattr(self, a), np.zeros_like(getattr(self, a))]))
        self.mfe[self.n], self.mae[self.n], self.tp[self.n], self.win[self.n], self.res[self.n] = r[MFE], r[MAE], r[TP], r[WIN], r[RES]
        self.n += 1

    def cols(self):
        n = self.n
        return self.mfe[:n], self.mae[:n], self.tp[:n], self.win[:n], self.res[:n]


def best_exit(mfe, res, r_now, rr):
    """(exit R, average R with it, average R holding to the take): the fixed exit above r_now with the best average result."""
    hold = float(res.mean())
    hi = CAP * rr if rr else 4.0
    xs = np.arange(max(FLOOR, math.ceil((r_now + STEP) / STEP) * STEP), hi + 1e-9, STEP)
    if not len(xs) or not len(mfe):
        return None, None, hold
    ev = np.where(mfe[None, :] >= xs[:, None], xs[:, None], res[None, :]).mean(axis=1)
    k = int(np.argmax(ev))
    return (float(xs[k]), float(ev[k]), hold) if ev[k] > hold + 0.02 else (None, None, hold)


def forecast(st, r_now, rr, f_inst=None):
    """Odds from one group store in the state r_now (R now), planned R:R rr; f_inst = false-imbalance share of the instrument."""
    mfe, mae, tp, win, res = st.cols()
    cond = mfe >= r_now if r_now >= 0.1 else mae >= -r_now if r_now <= -0.1 else np.ones(len(mfe), bool)
    used = int(cond.sum())
    whole = used < MIN_COND
    if whole:
        cond, used = np.ones(len(mfe), bool), len(mfe)
    ex, ev_ex, ev_hold = best_exit(mfe[cond], res[cond], r_now, rr)
    p_tp = float(tp[cond].mean()) if used else None
    p_ex = float((mfe[cond] >= ex).mean()) if used and ex is not None else None
    false_g = float(((mfe < FLOOR) & ~win).mean()) if len(mfe) else 0.0
    k = 1.0
    if f_inst is not None and r_now < FLOOR and false_g < 0.95:
        k = (1 - f_inst) / (1 - false_g)
    clip = lambda p: None if p is None else min(0.98, max(0.02, p * k))  # noqa: E731
    wm = mae[win]
    cancel = float(np.quantile(wm, 0.9)) if len(wm) >= MIN_COND else None
    return {"p_tp": clip(p_tp), "p_ex": clip(p_ex), "exit_r": None if ex is None else round(ex, 2), "ev_exit": None if ev_ex is None else round(ev_ex, 3),
            "ev_hold": round(ev_hold, 3),
            "cancel_r": round(cancel, 2) if cancel is not None and cancel < 0.95 else None, "n": len(mfe), "n_cond": used, "whole": whole,
            "false_g": round(false_g, 3), "k_false": round(k, 3)}


def _pick(stores, kd, st, ib):
    for lvl, k in zip(("g", "k", "s"), keys(kd, st, ib)):
        s = stores.get(k)
        if s and s.n >= MIN_N:
            return lvl, k, s
    return None, None, None


def _inst_false(inst, base):
    s = inst.get(base)
    if not s or s.n < MIN_INST:
        return None, s.n if s else 0
    mfe, _, _, win, _ = s.cols()
    return float(((mfe < FLOOR) & ~win).mean()), s.n


def _passed(r, s):
    return s == 0 or (s > 0 and r[MFE] >= s) or (s < 0 and r[MAE] >= -s)


def walk(rows):
    """Walk-forward test: hit rate of the forecasts «дойдёт до тейка» / «дойдёт до раннего выхода» (≥ 50 % = yes) per group and state."""
    stores, inst = defaultdict(Store), defaultdict(Store)
    acc = defaultdict(lambda: [0, 0, 0, 0])
    order = sorted(range(len(rows)), key=lambda i: rows[i][T_IN])
    closes = sorted(range(len(rows)), key=lambda i: rows[i][T_END])
    p = 0
    for i in order:
        r = rows[i]
        while p < len(closes) and rows[closes[p]][T_END] < r[T_IN]:
            c = rows[closes[p]]
            for k in keys(c[KD], c[ST], c[IB]):
                stores[k].add(c)
            inst[c[BASE]].add(c)
            p += 1
        lvl, key, st = _pick(stores, r[KD], r[ST], r[IB])
        if not st:
            continue
        f_inst, _ = _inst_false(inst, r[BASE])
        for s in STATES:
            if not _passed(r, s):
                continue
            f = forecast(st, s, r[RR], f_inst)
            for kk in (f"{key}|{s:g}", f"all|{s:g}", f"inst|{r[BASE]}"):
                a = acc[kk]
                if f["p_tp"] is not None:
                    a[0] += (f["p_tp"] >= 0.5) == bool(r[TP])
                    a[1] += 1
                if f["p_ex"] is not None:
                    a[2] += (f["p_ex"] >= 0.5) == (r[MFE] >= f["exit_r"])
                    a[3] += 1
    return dict(acc)


def _feat(items, bars):
    ts = [b["t"] for b in bars]
    out = []
    for it in items:
        e, sl, lg = it["entry"], it["sl"], it["dir"] == "long"
        risk = abs((e or 0) - (sl or 0))
        if not (risk and it.get("fill") and it.get("end") and bars):
            continue
        i, j = bisect_left(ts, it["fill"]), min(bisect_left(ts, it["end"]), len(bars) - 1)
        if i >= len(bars) or ts[i] > it["fill"] + H4 or j < i:
            continue
        win = bars[i:j + 1]
        mfe = max(((b["h"] - e) if lg else (e - b["l"])) for b in win) / risk
        mae = max(((e - b["l"]) if lg else (b["h"] - e)) for b in win) / risk
        ib = entry_imbalance(bars, it["setup"], it["dir"]) if it.get("setup") else None
        opps = [x[2] for x in fvgs(bars, i, lg, j) if x[1] < 0]
        ref = ref_imbalance(bars, it["setup"], it["dir"]) if it.get("setup") else None
        opp, oppx = bool(opps), (round(max(opps) / ref, 3) if opps and ref else None)
        out.append([it["kd"], it["st"], imb_bucket(ib), round(max(mfe, 0), 3), round(max(mae, 0), 3), bool(it["tp"]), it["r"] > 0.05,
                    it["base"], it["t_in"], it["end"], round(abs(it["tp_px"] - e) / risk, 3) if it.get("tp_px") else None, round(it["r"], 3), opp, oppx])
    return out


async def _items():
    import autotrade as at
    from tagdrill import kind_of
    out = []
    q = {"status": "closed", "result_r": {"$ne": None}, "source": {"$in": ["backtest", "live"]}}
    async for x in db.trades.find(q, {"_id": 0, "symbol": 1, "strategy": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "fill_t": 1, "close_t": 1,
                                      "outcome": 1, "result_r": 1, "setup_bar": 1, "closed_time": 1, "rr": 1, "source": 1, "order_type": 1}):
        setup = int(x.get("setup_bar") or 0) // 1000
        end = x.get("close_t") or (int(datetime.fromisoformat(x["closed_time"]).timestamp()) if x.get("closed_time") else None)
        rr = x.get("rr") or grid.rr(x["entry"], x["sl"], x["tp"]) or 0
        tp = x.get("outcome") == "tp" if x.get("outcome") else x["result_r"] >= 0.9 * rr > 0
        out.append({"sym": x["symbol"], "kd": kind_of(x["symbol"]), "st": x["strategy"], "base": at._base(x["symbol"]), "dir": x["direction"], "entry": x["entry"],
                    "sl": x["sl"], "tp_px": x["tp"], "fill": x.get("fill_t") or (setup + H4 if setup else None), "end": end, "setup": setup or None,
                    "t_in": setup + H4 if setup else (x.get("fill_t") or 0), "tp": tp, "r": x["result_r"]})
    async for e in db.breakouts.find({"backfill": True, "trade.result_r": {"$ne": None}}, {"_id": 0, "symbol": 1, "trade": 1}):
        tr = grid._bo_tr(e["trade"])
        out.append({"sym": e["symbol"], "kd": kind_of(e["symbol"]), "st": "BO", "base": at._base(e["symbol"]), "dir": tr["dir"], "entry": tr["entry"],
                    "sl": tr["sl"], "tp_px": tr["tp"], "fill": tr["fill"], "end": tr["end"], "setup": None, "t_in": tr["t_setup"] or tr["fill"] or 0,
                    "tp": tr["outcome"] == "tp", "r": tr["r_gross"]})
    return [it for it in out if it["fill"] and it["end"]]


async def _run():
    try:
        _job.update(stage="загрузка сделок", error=None)
        items = await _items()
        by = defaultdict(list)
        for it in items:
            by[it["sym"]].append(it)
        rows = []
        for n, (sym, xs) in enumerate(by.items()):
            _job["stage"] = f"ход сделок и имбалансы · {sym.split(':')[-1]} ({n + 1}/{len(by)})"
            bars = await grid._bars(sym, min(x["fill"] for x in xs))
            rows += await asyncio.to_thread(_feat, xs, bars)
        _job["stage"] = "проверка прогнозов на истории (без заглядывания вперёд)"
        with heavy.pool(1) as pool:
            acc = await asyncio.get_running_loop().run_in_executor(pool, walk, rows)
        await db.posodds.replace_one({"_id": "model"}, {"v": V, "at": now_iso(), "n": len(rows), "rows": rows, "acc": acc}, upsert=True)
        _mem.update(at=None, m=None)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001
        _job["error"] = str(e)
        raise
    finally:
        _job["stage"] = ""


async def ensure(force=False, max_age_h=24):
    """Rebuild in the background when missing, outdated or older than max_age_h."""
    if _job["task"] and not _job["task"].done():
        return False
    m = await db.posodds.find_one({"_id": "model"}, {"v": 1, "at": 1})
    fresh = m and m.get("v") == V and (datetime.now(timezone.utc) - datetime.fromisoformat(m["at"])).total_seconds() < max_age_h * 3600
    if fresh and not force:
        return False
    _job["task"] = asyncio.create_task(_run())
    return True


def job():
    busy = bool(_job["task"] and not _job["task"].done())
    return {"running": busy, "stage": _job["stage"] if busy else "", "error": _job["error"]}


async def model():
    """Group stores of the whole history (cached until the model is rebuilt)."""
    m = await db.posodds.find_one({"_id": "model"}, {"at": 1})
    if not m:
        return None
    if _mem["at"] != m["at"]:
        doc = await db.posodds.find_one({"_id": "model"}, {"_id": 0})
        stores, inst, rev, rv = defaultdict(Store), defaultdict(Store), defaultdict(lambda: [0, 0]), defaultdict(list)
        for r in doc["rows"]:
            for k in keys(r[KD], r[ST], r[IB]):
                stores[k].add(r)
            inst[r[BASE]].add(r)
            if len(r) > OPP and r[OPP]:
                rev[r[BASE]][0] += 1
                rev[r[BASE]][1] += r[RES] <= 0
                x = r[OPPX] if len(r) > OPPX and r[OPPX] is not None else -1.0
                for k in (f"inst|{r[BASE]}", f"{r[KD]}|{r[ST]}", r[KD], "all"):
                    rv[k].append((r[MFE], r[MAE], r[RES], x))
        _mem.update(at=m["at"], m={"stores": stores, "inst": inst, "acc": doc["acc"], "n": doc["n"], "at": doc["at"], "rev": dict(rev), "rv": {k: np.array(v, float) for k, v in rv.items()}})
    return _mem["m"]


REV_MIN = 30
REV_LVL = {"inst": "по паре", "ks": "по типу и стратегии", "k": "по типу инструмента", "all": "по всем сделкам"}


async def rev_now(kd, st, base, strong, r_now):
    """Reversal probability now: trades with an opposite H4 FVG after the entry (stronger than the entry imbalance or not, as now) that reached
    the current state (r_now ≥ 0 — MFE, below — MAE) and still closed ≤ 0. Most specific level with ≥ 30 such trades."""
    m = await model()
    if not m:
        return None
    for lvl, k in (("inst", f"inst|{base}"), ("ks", f"{kd}|{st}"), ("k", kd), ("all", "all")):
        a = m["rv"].get(k)
        if a is None or not len(a):
            continue
        msk = (a[:, 3] >= 1) if strong else (a[:, 3] < 1)
        msk &= (a[:, 0] >= r_now) if r_now >= 0 else (a[:, 1] >= -r_now)
        n = int(msk.sum())
        if n >= REV_MIN:
            return {"p": round(100 * float((a[msk, 2] <= 0).mean())), "n": n, "level": REV_LVL[lvl], "strong": bool(strong)}
    return None


async def inst_stats():
    """Per instrument: reversal after the first opposite H4 FVG (share of such trades closed ≤ 0) and the hit rate of the take forecasts."""
    m = await model()
    if not m:
        return {}
    out = {}
    for b in set(m["inst"]) | set(m["rev"]):
        n_o, n_r = m["rev"].get(b, (0, 0))
        a = m["acc"].get(f"inst|{b}") or [0, 0, 0, 0]
        st = m["inst"].get(b)
        out[b] = {"rev_pct": round(100 * n_r / n_o) if n_o >= MIN_INST else None, "rev_n": n_o,
                  "loss_pct": round(100 * float((st.cols()[4] <= 0).mean())) if st and st.n else None,
                  "acc_tp": round(100 * a[0] / a[1]) if a[1] >= 20 else None, "acc_n": a[1]}
    return out


def _acc(acc, key, s):
    a, src = acc.get(f"{key}|{s:g}"), "group"
    if not a or a[1] < 20:
        a, src = acc.get(f"all|{s:g}") or [0, 0, 0, 0], "all"
    pct = lambda ok, n: round(100 * ok / n) if n else None  # noqa: E731
    return {"tp": pct(a[0], a[1]), "tp_n": a[1], "ex": pct(a[2], a[3]), "ex_n": a[3], "src": src}


async def odds(kd, st, ib_val, base, r_now, rr):
    """Card numbers for an open position; None while the model is not built."""
    m = await model()
    if not m:
        return None
    ib = imb_bucket(ib_val)
    lvl, key, store = _pick(m["stores"], kd, st, ib)
    if not store:
        return {"group": None, "kd": kd, "st": st, "ib": ib}
    f_inst, n_inst = _inst_false(m["inst"], base)
    f = forecast(store, r_now, rr, f_inst)
    s = min(STATES, key=lambda x: abs(x - r_now))
    mi = m["inst"].get(base)
    n_false = int(((mi.cols()[0] < FLOOR) & ~mi.cols()[3]).sum()) if mi else 0
    return {**f, "group": lvl, "key": key, "kd": kd, "st": st, "ib": ib, "ib_val": ib_val, "acc": _acc(m["acc"], key, s), "state": s,
            "inst_false": None if f_inst is None else round(f_inst, 3), "inst_false_n": n_false, "inst_n": n_inst, "model_at": m["at"]}


def group_ru(o):
    from core import STRATEGY_NAMES
    parts = [KIND_RU.get(o["kd"], o["kd"]), STRATEGY_NAMES.get(o["st"], o["st"])]
    if o.get("group") == "g" and o.get("ib") != "-":
        parts.append(f"имбаланс {IMB_RU[o['ib']]}")
    return " · ".join(parts)
