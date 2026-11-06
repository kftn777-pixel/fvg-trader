"""Автонастройщик: hypotheses → backtest check → keep the better → next, until nothing improves. Tunes autotrade rules (risk, limits,
one trade per pair / reversal, signal sources), the take-profit grid, the W fractal target, which pair × strategy combos trade and,
optionally, engine strategy parameters (each such hypothesis is a full in-memory backtest). Every hypothesis is chosen on the first half
of the backtest and must not get worse on the second half. Seven results: best by R, four blends between R and balanced (R weight 80/60/40/20%), balanced (both grow), best by profit."""
import asyncio
import logging
import math
import time
import numpy as np
from core import db, get_settings, now_iso, save_settings
from tenant import PerUser
import atsim
import grid
import gridopt
import wtarget

log = logging.getLogger(__name__)
_job = PerUser({"task": None, "stage": "", "stop": False})
AT_KEYS = ("risk_pct", "max_open", "daily_loss_pct", "one_per_pair", "pair_mode", "sources", "grid", "grid_rec", "grid_cfg", "grid_keys",
           "trail_map", "wtp", "wtp_strats")
ENGINE_DIMS = {"sl_buf_atr": [0.05, 0.1, 0.15, 0.2, 0.3], "be_at_r": [0.5, 0.75, 1.0, 1.5, 2.0, 99.0], "min_fvg_atr": [0.05, 0.1, 0.2, 0.3],
               "dev_atr": [0.1, 0.15, 0.2, 0.3], "arm_bars": [20, 30, 40], "range_len": [20, 30, 40]}
VARIANTS = {"r": "Лучший по R", "r80": "R + баланс (R 80%)", "r60": "R + баланс (R 60%)", "r40": "R + баланс (R 40%)", "r20": "R + баланс (R 20%)",
            "bal": "Сбалансированный", "usd": "Лучший по прибыли"}
R_WEIGHT = {"r80": 0.8, "r60": 0.6, "r40": 0.4, "r20": 0.2}
LOGMAX = 300


class DS:
    """Signals + H4 paths (original take and W-fractal take) for fast what-if replays."""

    def __init__(self, sigs, paths, wpaths):
        self.sigs = sigs
        n = len(sigs)
        self.base = np.array([x["r"] for x in sigs], dtype=float)
        self.t0 = np.array([x["t0"] for x in sigs], dtype=float)
        self.mid = float(np.median(self.t0)) if n else 0
        self.h1 = self.t0 < self.mid
        self.ck = [x["ckey"] for x in sigs]
        self.strat = [x["kind"] if x["src"] == "main" else "BO" for x in sigs]
        self.P, self.ip = self._pack(paths, n)
        self.W, self.iw = self._pack(wpaths, n)
        self.rw = np.array([x.get("rw", np.nan) for x in sigs], dtype=float)
        self.tpw = [x.get("tpw") for x in sigs]
        self._sim = {}

    @staticmethod
    def _pack(paths, n):
        idx = np.full(n, -1, dtype=np.int64)
        if not paths:
            return None, idx
        P = gridopt._pack([({"i": i}, p) for i, p in paths])
        for row, m in enumerate(P["meta"]):
            idx[m["i"]] = row
        return P, idx

    def sim(self, which, g, trail):
        key = (which, grid.sig(g), trail)
        if key not in self._sim:
            P = self.P if which == "p" else self.W
            self._sim[key] = gridopt.simulate(P, grid.plan(g), g["be"], trail) if P else None
        return self._sim[key]

    def rvec(self, c):
        """Per-signal net R under autotrade config c (W target, then the grid)."""
        r = self.base.copy()
        usew = np.array([bool(c.get("wtp")) and s in (c.get("wtp_strats") or wtarget.STRATS) for s in self.strat]) & ~np.isnan(self.rw)
        r[usew] = self.rw[usew]
        if not c.get("grid"):
            return r, usew
        g = grid.params(c)
        keys, tmap = set(c.get("grid_keys") or []), c.get("trail_map") or {}
        for i, x in enumerate(self.sigs):
            if c.get("grid_rec") and x["ckey"] not in keys or not grid.scope_ok(g, x["ckey"]):
                continue
            tp = self.tpw[i] if usew[i] else x["tp"]
            if not grid.rr_ok(g, grid.rr(x["entry"], x["sl"], tp)):
                continue
            tv = float(tmap.get(x["ckey"], g["trail_r"])) if g["trail"] else 0.0
            arr, row = (self.sim("w", g, tv), self.iw[i]) if usew[i] else (self.sim("p", g, tv), self.ip[i])
            if row >= 0 and arr is not None:
                r[i] = arr[row] + x["r0b"]
        return r, usew


def _metrics(rep, dep):
    rs = [x["r"] for x in rep["taken"]]
    return {"r": round(float(sum(rs)), 2), "n": len(rs), "final": round(rep["final"], 2), "dd": round(rep["max_dd"] * 100, 2),
            "lp": round(math.log(max(rep["final"], 1e-9) / dep), 4)}


class Eval:
    def __init__(self, ds, base_c, dep, price, mg):
        self.ds, self.base_c, self.dep, self.price, self.mg = ds, base_c, dep, price, mg
        self.n = 0

    def __call__(self, c, off):
        self.n += 1
        r, usew = self.ds.rvec(c)
        sigs = []
        for i, x in enumerate(self.ds.sigs):
            pre = x["pre0"] or ("engine_off" if x["ckey"] in off else None)
            sigs.append({**x, "r": float(r[i]), "pre": pre, **({"tp": self.ds.tpw[i]} if usew[i] else {})})
        h1 = [s for s, m in zip(sigs, self.ds.h1) if m]
        h2 = [s for s, m in zip(sigs, self.ds.h1) if not m]
        out = {}
        for k, xs in (("h1", h1), ("h2", h2)):
            out[k] = _metrics(atsim.replay(xs, c, self.dep, self.price, self.mg), self.dep) if xs else {"r": 0, "n": 0, "final": self.dep, "dd": 0, "lp": 0}
        out["r_vec"] = r
        return out


def _obj(kind, m, ref):
    if kind == "r":
        return m["r"]
    if kind == "usd":
        return m["lp"]
    rn = m["r"] / max(abs(ref["r"]), 1.0)
    bal = min(rn, m["lp"] / max(abs(ref["lp"]), 0.05))
    w = R_WEIGHT.get(kind, 0.0)
    return w * rn + (1 - w) * bal


def _hyps(c, off, ev_last, ds):
    """Hypotheses around the incumbent: (label, fn(c, off) → (c2, off2)) — applied to the incumbent at test time."""
    out = []

    def add(lbl, **kw):
        out.append((lbl, lambda c, o, kw=kw: ({**c, **kw}, o)))

    def addg(lbl, **kw):
        out.append((lbl, lambda c, o, kw=kw: ({**c, "grid": True, "grid_cfg": {**grid.params(c), **kw}}, o)))
    for v in [0.25, 0.5, 0.75, 1.0, 1.5, 2.0]:
        add(f"риск {v}%", risk_pct=v)
    for v in [2, 3, 4, 5, 6, 8, 10, 15]:
        add(f"лимит сделок {v}", max_open=v)
    for v in [1, 2, 3, 4, 5, 8, 100]:
        add(f"дневной стоп {v}%" if v < 100 else "без дневного стопа", daily_loss_pct=v)
    add("несколько сделок на пару", one_per_pair=False)
    add("одна сделка на пару, блок", one_per_pair=True, pair_mode="block")
    add("одна сделка на пару, разворот", one_per_pair=True, pair_mode="reverse")
    for lbl, sv in (("только движок", {"main": True, "bo": False}), ("только пробои W", {"main": False, "bo": True}), ("движок + пробои", {"main": True, "bo": True})):
        add(lbl, sources=sv)
    add("без W цели", wtp=False)
    for st in wtarget.STRATS:
        def flip(c, o, st=st):
            cur = set(c.get("wtp_strats") or wtarget.STRATS) if c.get("wtp") else set()
            nxt = cur ^ {st}
            return ({**c, "wtp": bool(nxt), "wtp_strats": sorted(nxt or cur)}, o)
        out.append((f"W цель: переключить {st}", flip))
    add("без сетки", grid=False)
    for k, vals in (("first_at", [35, 50, 70, 80]), ("first_pct", [30, 50, 70, 100]), ("steps", [1, 2, 4]), ("far", [100, 120, 150, 200])):
        for v in vals:
            addg(f"сетка: {k} {v}", **{k: (v if k == "steps" else float(v))})
    addg("сетка: с безубытком", be=True)
    addg("сетка: без безубытка", be=False)
    for v in [0.5, 1.0, 2.0]:
        out.append((f"сетка: трейлинг {v}R", lambda c, o, v=v: ({**c, "grid": True, "grid_cfg": {**grid.params(c), "trail": True, "trail_r": v}, "trail_map": {}}, o)))
    addg("сетка: без трейлинга", trail=False)
    for v in [2.0, 3.0, 5.0]:
        addg(f"сетка: R:R < {v}", rr_on=True, rr_max=v)
    addg("сетка: любой R:R", rr_on=False)
    addg("сетка: только боковые", range_only=True)
    addg("сетка: все стратегии", range_only=False)
    if ev_last is not None and c.get("grid"):
        nog, _ = ds.rvec({**c, "grid": False})
        gain = {}
        for i, k in enumerate(ds.ck):
            if ds.h1[i]:
                gain[k] = gain.get(k, 0) + ev_last["r_vec"][i] - nog[i]
        keys = sorted(k for k, v in gain.items() if v > 0)
        if keys:
            add(f"сетка только на связках с плюсом ({len(keys)})", grid_rec=True, grid_keys=keys)
        add("сетка на всех связках", grid_rec=False)
    if ev_last is not None:
        tot = {}
        for i, k in enumerate(ds.ck):
            if ds.h1[i]:
                tot[k] = tot.get(k, 0) + ev_last["r_vec"][i]
        for thr in (0, -2, -5):
            bad = {k for k, v in tot.items() if v < thr}
            if bad - off:
                out.append((f"отключить связки с R < {thr}", lambda c, o, bad=bad: (c, o | bad)))
        if off:
            out.append(("включить все связки", lambda c, o: (c, set())))
    return out


def _search(ev, kind, c, off, ref, budget, stage, logs):
    cur = ev(c, off)
    best = (_obj(kind, cur["h1"], ref), _obj(kind, cur["h2"], ref))
    for rnd in range(3):
        improved = False
        for lbl, fn in _hyps(c, off, cur, ev.ds):
            if _job["stop"] or time.time() > budget:
                return c, off, cur
            c2, off2 = fn(c, off)
            if c2 == c and off2 == off:
                continue
            stage(f"{VARIANTS[kind]}: круг {rnd + 1}, гипотеза «{lbl}»")
            e = ev(c2, off2)
            o1, o2 = _obj(kind, e["h1"], ref), _obj(kind, e["h2"], ref)
            ok = o1 > best[0] + 1e-6 and o2 >= best[1] - abs(best[1]) * 0.05 - 1e-9
            _job["tested"] = len(logs) + 1
            logs.append({"v": kind, "h": lbl, "r1": e["h1"]["r"], "r2": e["h2"]["r"], "f1": e["h1"]["final"], "f2": e["h2"]["final"], "ok": ok})
            if ok:
                c, off, cur, best, improved = c2, off2, e, (o1, o2), True
        if not improved:
            break
    return c, off, cur


async def _price_mg(sigs):
    mg = await atsim.margin_cfg()
    return (await atsim._prices(sigs) if mg["on"] else None), mg


async def _paths(sigs, stage, levels_P):
    """H4 paths for the grid replay (original take) and the W-target transform (own replay) per signal."""
    by = {}
    for i, x in enumerate(sigs):
        by.setdefault(x["symbol"], []).append(i)
    paths, wpaths, n = [], [], 0
    for sym, ids in by.items():
        n += 1
        stage(f"свечи и пути сделок: {n} из {len(by)}")
        bars = await grid._bars(sym, min(sigs[i]["tr"]["fill"] or time.time() for i in ids))
        ts = [b["t"] for b in bars]
        lv = await grid.levels_for(sym, levels_P)
        for i in ids:
            x = sigs[i]
            tr = x.pop("tr")
            x["r0b"] = x["r"] - tr["r_gross"]
            p = gridopt._path(tr, bars, ts)
            if p is not None:
                paths.append((i, p))
            t2 = grid.wt_of(tr, bars, lv)
            if t2:
                x["rw"], x["tpw"] = t2["r_gross"] + x["r0b"], t2["tp"]
                pw = gridopt._path(t2, bars, ts)
                if pw is not None:
                    wpaths.append((i, pw))
    return paths, wpaths


def _fix(x, s, P):
    off_pairs = set(s.get("disabled_pairs") or [])
    if x["src"] == "main":
        x["pre0"] = "engine_off" if x["symbol"] in off_pairs or not P["enabled"].get(x["kind"], True) else ("vision" if x["pre"] == "vision" else None)
    else:
        x["pre0"] = x["pre"]
    return x


async def _dataset_db(stage):
    s = await get_settings()
    P = atsim.engine_params(s)
    sigs = await atsim.signals()
    ids = [x["id"] for x in sigs if x["src"] == "main"]
    proj = {"_id": 0, "id": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "fill_t": 1, "close_t": 1, "outcome": 1, "exit_price": 1,
            "result_r": 1, "cost": 1, "setup_bar": 1, "be": 1}
    main = {t["id"]: t async for t in db.trades.find({"id": {"$in": ids}}, proj)}
    bos = {e["id"]: e["trade"] async for e in db.breakouts.find({"id": {"$in": [x["id"] for x in sigs if x["src"] == "bo"]}}, {"_id": 0, "id": 1, "trade": 1})}
    out = []
    for x in sigs:
        d = main.get(x["id"]) if x["src"] == "main" else bos.get(x["id"])
        if d is None:
            continue
        x = _fix({k: v for k, v in x.items() if k not in ("gt", "ghit", "wt")}, s, P)
        x["tr"] = grid._main_tr(d) if x["src"] == "main" else grid._bo_tr(d)
        out.append(x)
    paths, wpaths = await _paths(out, stage, P)
    blocked = {grid.ckey(x["base"], x["kind"]) for x in out if x["src"] == "main" and f"{x['symbol']}|{x['kind']}" in set(P.get("blocked") or [])}
    muted = set((await atsim.bo.config()).get("muted") or [])
    return DS(out, paths, wpaths), blocked, {x["ckey"]: (x["src"], x["symbol"]) for x in out}, muted


async def _dataset_engine(P, bo_sigs, stage):
    """Main-engine signals of a full in-memory backtest with engine params P (nothing is written) + the existing W breakout signals."""
    import backtest
    import execcost
    from candles import get_candles
    s = await get_settings()
    pairs = await execcost.filter_broker(s["pairs"])
    ctx = {**await execcost.context(pairs), "cfg": await execcost.config()}
    out = []
    for k, sym in enumerate(pairs):
        if _job["stop"]:
            return None
        stage(f"бэктест движка с новыми параметрами: {k + 1} из {len(pairs)} ({sym})")
        try:
            h4, _ = await get_candles(sym, "H4", 3000)
            d, _ = await get_candles(sym, "D", 1000)
            w, _ = await get_candles(sym, "W", 600)
            docs = await asyncio.to_thread(backtest.simulate, sym, h4, d, w, P, s["limit_cancel_bars"])
            if ctx["cfg"]["enabled"]:
                docs, _ = execcost.engine_docs(docs, h4, ctx)
        except Exception as e:  # noqa: BLE001
            log.warning("tuner bt %s: %s", sym, e)
            continue
        for t in docs:
            t0 = atsim._ts(t["setup_time"]) + atsim.H4
            base = atsim.at._base(sym)
            x = {"src": "main", "id": t["id"], "symbol": sym, "kind": t["strategy"], "dir": t["direction"], "t0": t0,
                 "t1": max(atsim._ts(t["closed_time"]) + atsim.H4, t0), "r": t["result_r"], "pre": None, "entry": t["entry"], "sl": t["sl"], "tp": t["tp"],
                 "fill": t.get("fill_t"), "phase": t.get("phase"), "base": base, "ckey": grid.ckey(base, t["strategy"]), "rr": grid.rr(t["entry"], t["sl"], t["tp"])}
            x = _fix(x, s, P)
            x["tr"] = grid._main_tr(t)
            out.append(x)
    paths, wpaths = await _paths(out, stage, P)
    n = len(out)
    shift = lambda ps: [(i + n, p) for i, p in ps]  # noqa: E731
    return DS(out + bo_sigs["sigs"], paths + shift(bo_sigs["paths"]), wpaths + shift(bo_sigs["wpaths"]))


def _bo_part(ds):
    idx = [i for i, x in enumerate(ds.sigs) if x["src"] == "bo"]
    pos = {i: j for j, i in enumerate(idx)}

    def take(P, ix):
        return [(pos[m["i"]], {k: (P[k][P["off"][r]:P["off"][r] + P["ln"][r]] if k in ("H", "L", "C") else P[k][r]) for k in ("H", "L", "C", "j", "tp", "ex", "rr", "rg")})
                for r, m in enumerate(P["meta"]) if m["i"] in pos] if P else []
    return {"sigs": [ds.sigs[i] for i in idx], "paths": take(ds.P, ds.ip), "wpaths": take(ds.W, ds.iw)}


def _changes(c0, c, off0, off, eng0, eng):
    out = []
    for k in AT_KEYS:
        if c0.get(k) != c.get(k) and k not in ("grid_keys", "trail_map"):
            out.append({"k": k, "from": c0.get(k), "to": c.get(k)})
    if set(c0.get("grid_keys") or []) != set(c.get("grid_keys") or []):
        out.append({"k": "grid_keys", "from": len(c0.get("grid_keys") or []), "to": len(c.get("grid_keys") or [])})
    if off0 != off:
        out.append({"k": "off", "from": len(off0), "to": len(off), "added": sorted(off - off0)[:60], "removed": sorted(off0 - off)[:60]})
    for k in ENGINE_DIMS:
        if eng0.get(k) != eng.get(k):
            out.append({"k": f"engine.{k}", "from": eng0.get(k), "to": eng.get(k)})
    return out


async def _run(engine):
    import autotrade
    t_start = time.time()
    stage = lambda s: _job.__setitem__("stage", s)  # noqa: E731
    logs = []
    await db.tuner.update_one({"_id": "last"}, {"$set": {"started": now_iso(), "engine": engine, "running": True, "error": None, "stopped": False}}, upsert=True)
    try:
        c0 = {k: v for k, v in (await autotrade.config()).items() if k in AT_KEYS}
        c0["grid_cfg"] = grid.params(c0)
        ds, off0, cmap, muted = await _dataset_db(stage)
        dep = await atsim.deposit()
        price, mg = await _price_mg(ds.sigs)
        ev = Eval(ds, c0, dep, price, mg)
        base = ev(c0, off0)
        ref = base["h1"]
        P0 = atsim.engine_params(await get_settings())
        eng0 = {k: P0[k] for k in ENGINE_DIMS}
        res = {}
        for kind in VARIANTS:
            c, off, cur = await asyncio.to_thread(_search, ev, kind, dict(c0), set(off0), ref, time.time() + (300 if kind in R_WEIGHT else 420), stage, logs)
            res[kind] = {"c": c, "off": off, "m": cur, "eng": dict(eng0)}
            await _save_progress(logs, res, base, ds, c0, off0, eng0, cmap, muted, t_start, True)
        if engine and not _job["stop"]:
            bo_part = _bo_part(ds)
            cb, offb, eng = res["bal"]["c"], res["bal"]["off"], dict(eng0)
            best = (_obj("bal", res["bal"]["m"]["h1"], ref), _obj("bal", res["bal"]["m"]["h2"], ref))
            best_ds = None
            for k, vals in ENGINE_DIMS.items():
                cur_i = vals.index(eng[k]) if eng[k] in vals else 0
                for v in {vals[max(cur_i - 1, 0)], vals[min(cur_i + 1, len(vals) - 1)]} - {eng[k]}:
                    if _job["stop"]:
                        break
                    P = {**P0, **eng, k: v}
                    d2 = await _dataset_engine(P, bo_part, stage)
                    if d2 is None:
                        break
                    e = await asyncio.to_thread(Eval(d2, cb, dep, price, mg), cb, offb)
                    o1, o2 = _obj("bal", e["h1"], ref), _obj("bal", e["h2"], ref)
                    ok = o1 > best[0] + 1e-6 and o2 >= best[1] - abs(best[1]) * 0.05
                    logs.append({"v": "engine", "h": f"движок: {k} {v}", "r1": e["h1"]["r"], "r2": e["h2"]["r"], "f1": e["h1"]["final"], "f2": e["h2"]["final"], "ok": ok})
                    if ok:
                        eng[k], best, best_ds = v, (o1, o2), d2
                    await _save_progress(logs, res, base, ds, c0, off0, eng0, cmap, muted, t_start, True)
            if best_ds is not None:
                ev2 = Eval(best_ds, c0, dep, price, mg)
                for kind in VARIANTS:
                    c, off, cur = await asyncio.to_thread(_search, ev2, kind, dict(res[kind]["c"]), set(res[kind]["off"]), ref, time.time() + (400 if kind in R_WEIGHT else 600), stage, logs)
                    if _obj(kind, cur["h1"], ref) >= _obj(kind, res[kind]["m"]["h1"], ref):
                        res[kind] = {"c": c, "off": off, "m": cur, "eng": dict(eng)}
        await _save_progress(logs, res, base, ds, c0, off0, eng0, cmap, muted, t_start, False)
    except Exception as e:  # noqa: BLE001
        log.exception("tuner")
        await db.tuner.update_one({"_id": "last"}, {"$set": {"error": str(e), "running": False, "finished": now_iso()}})
    finally:
        _job["stage"] = ""


def _pub(m):
    return {k: m[k] for k in ("h1", "h2")} | {"all": {"r": round(m["h1"]["r"] + m["h2"]["r"], 2)}}


async def _save_progress(logs, res, base, ds, c0, off0, eng0, cmap, muted, t_start, running):
    vs = [{"id": k, "title": VARIANTS[k], "cfg": v["c"], "off": sorted(v["off"]), "engine": v["eng"], "m": _pub(v["m"]),
           "changes": _changes(c0, v["c"], off0, v["off"], eng0, v["eng"])} for k, v in res.items()]
    await db.tuner.update_one({"_id": "last"}, {"$set": {
        "running": running, "secs": round(time.time() - t_start), "base": _pub(base), "variants": vs, "log": logs[-LOGMAX:], "tested": len(logs),
        "mid": atsim._iso(ds.mid) if ds.mid else None, "stopped": bool(_job["stop"]), "done_variants": list(res), "cmap": {k: list(v) for k, v in cmap.items()}, "muted0": sorted(muted),
        **({"finished": now_iso()} if not running else {})}})


def running():
    return bool(_job["task"] and not _job["task"].done())


def start(engine=False):
    if not running():
        _job.update(stop=False, stage="подготовка", tested=0)
        _job["task"] = asyncio.create_task(_run(engine))
    return running()


def stop():
    _job["stop"] = True


async def state():
    d = await db.tuner.find_one({"_id": "last"}, {"_id": 0, "cmap": 0}) or {}
    live = running()
    return {**d, "running": live, "stage": _job["stage"], "tested": _job.get("tested", 0) if live else d.get("tested", 0),
            "interrupted": bool(d.get("running")) and not live}


async def apply(vid):
    """Writes the chosen variant: autotrade rules, grid, W target, engine combos (blocked) / W breakout instruments (muted), engine params."""
    import autotrade
    import breakout as bo
    d = await db.tuner.find_one({"_id": "last"}) or {}
    v = next((x for x in d.get("variants") or [] if x["id"] == vid), None)
    if not v:
        return None
    await autotrade.save({**v["cfg"], "grid_auto": False})
    cmap, off = d.get("cmap") or {}, set(v["off"])
    s = await get_settings()
    eng = {**s.get("engine", {})}
    blocked = [b for b in eng.get("blocked") or [] if grid.ckey(atsim.at._base(b.split("|")[0]), b.split("|")[1]) not in cmap]
    blocked += [f"{cmap[k][1]}|{k.split('|')[1]}" for k in off if k in cmap and cmap[k][0] == "main"]
    eng["blocked"] = sorted(set(blocked))
    changed = any(eng.get(k, atsim.engine_params(s)[k]) != v["engine"][k] for k in ENGINE_DIMS)
    eng.update(v["engine"])
    await save_settings({"engine": eng})
    bo_off = {cmap[k][1] for k in off if k in cmap and cmap[k][0] == "bo"}
    muted = set(d.get("muted0") or []) | bo_off
    await bo.save_config({"muted": sorted(muted)}, "автонастройщик")
    atsim._cache["key"] = None
    if changed:
        import backtest
        if not backtest.running():
            asyncio.create_task(backtest.run())
    return {"applied": vid, "engine_changed": changed}
