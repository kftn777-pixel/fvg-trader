"""«Авто» for the take-profit grid: picks levels, step, breakeven / trailing, the R:R threshold, the pair × strategy combos and their
trailing distance for the maximum total R of the backtest trades the app takes (engine + W breakouts, after its filters).
Losers that went 30–80 % of the way to the take before the stop seed the candidate first levels. Every trade is replayed on its H4
bars exactly like grid.sim, vectorised over all trades. With «Проверка на новых данных» the choice is made on the first half."""
import asyncio
import logging
import time
from datetime import datetime, timezone
import numpy as np
from core import db, now_iso
from tenant import PerUser
import grid

log = logging.getLogger(__name__)
_job = PerUser({"task": None, "stage": ""})
RANGE = ("R-A", "R-C")
PCTS = [20, 30, 40, 50, 60, 70, 80, 90, 100]
STEPS = [1, 2, 3, 4, 6, 8]
FARS = [100, 110, 120, 150, 200, 250, 300]


def _path(tr, bars, ts):
    from bisect import bisect_left
    e, sl, tp, lg = tr["entry"], tr["sl"], tr["tp"], tr["dir"] == "long"
    risk = abs((e or 0) - (sl or 0))
    if not (risk and tp and tr.get("fill") and tr.get("end")):
        return None
    i, j = bisect_left(ts, tr["fill"]), bisect_left(ts, tr["end"])
    if i >= len(bars) or j >= len(bars) or ts[i] > tr["fill"] + grid.H4 or j < i:
        return None
    end = min(len(bars) - 1, j + grid.HORIZON) if tr["outcome"] == "tp" else j
    seg = bars[i:end + 1]
    h, lo, c = (np.array([b[k] for b in seg], dtype=np.float64) for k in ("h", "l", "c"))
    sg = 1 if lg else -1
    H, L = ((h - e) / risk, (lo - e) / risk) if lg else ((e - lo) / risk, (e - h) / risk)
    ex = tr["exit_price"] if tr["exit_price"] is not None else e
    return {"H": H, "L": L, "C": (c - e) / risk * sg, "j": j - i, "tp": tr["outcome"] == "tp", "ex": (ex - e) / risk * sg,
            "rr": abs(tp - e) / risk, "rg": tr["r_gross"]}


def _pack(items):
    """items: [(meta, path)] → arrays sorted by path length (longest first) so the trades still running at bar n are a prefix."""
    items.sort(key=lambda it: -len(it[1]["H"]))
    ln = np.array([len(p["H"]) for _, p in items])
    off = np.concatenate([[0], np.cumsum(ln)[:-1]]).astype(np.int64)
    cat = lambda k: np.concatenate([p[k] for _, p in items])  # noqa: E731
    col = lambda k, dt=np.float64: np.array([p[k] for _, p in items], dtype=dt)  # noqa: E731
    mx = int(ln.max())
    cnt = np.array([(ln > n).sum() for n in range(mx)])
    return {"H": cat("H"), "L": cat("L"), "C": cat("C"), "off": off, "ln": ln, "cnt": cnt, "j": col("j", np.int64), "tp": col("tp", bool),
            "ex": col("ex"), "rr": col("rr"), "rg": col("rg"), "meta": [m for m, _ in items], "T": len(items)}


def simulate(P, st, be, trail):
    """Gross R of every packed trade with this grid — the same rules as grid.sim."""
    T = P["T"]
    f, w = np.array([x for x, _ in st]), np.array([y for _, y in st])
    S = len(st)
    lv = P["rr"][:, None] * f[None, :]
    hit, done = np.zeros(T, bool), np.zeros(T, bool)
    k, real, left = np.zeros(T, np.int64), np.zeros(T), np.ones(T)
    stop, res = np.full(T, -1.0), P["rg"].astype(np.float64).copy()
    for n in range(len(P["cnt"])):
        c = int(P["cnt"][n])
        if not c:
            break
        o = P["off"][:c] + n
        H, L, C = P["H"][o], P["L"][o], P["C"][o]
        hh, dd, kk, rl, lf, sp, rs = hit[:c], done[:c], k[:c], real[:c], left[:c], stop[:c], res[:c]
        jj, tpo, ex, lvc = P["j"][:c], P["tp"][:c], P["ex"][:c], lv[:c]
        m = hh & ~dd & (L <= sp)
        rs[m] = rl[m] + lf[m] * sp[m]
        dd |= m
        newh = ~hh & ~dd & (n <= jj) & ~(L <= -1) & (H >= lvc[:, 0]) & ~((n == jj) & ~tpo & (L <= ex))
        hh |= newh
        act = hh & ~dd
        for s in range(S):
            m2 = act & (kk == s) & (H >= lvc[:, s])
            rl[m2] += w[s] * lvc[m2, s]
            lf[m2] -= w[s]
            kk[m2] += 1
        fin = act & (kk == S)
        rs[fin] = rl[fin]
        dd |= fin
        m3 = hh & ~dd & (n == jj) & ~tpo
        rs[m3] = rl[m3] + lf[m3] * ex[m3]
        dd |= m3
        act = hh & ~dd
        if be:
            sp[act] = np.maximum(sp[act], 0.0)
        if trail:
            sp[act] = np.maximum(sp[act], H[act] - trail)
        last = (P["ln"][:c] == n + 1) & hh & ~dd
        rs[last] = rl[last] + lf[last] * C[last]
        dd |= last
    return res


class Ctx:
    """Trades in scope + helpers for the objective: base R, cost adjustment, grid eligibility, combo index, R:R, halves."""

    def __init__(self, P, sigs_by, range_only, oos):
        meta = P["meta"]
        self.P = P
        xs = [sigs_by[m["id"]] for m in meta]
        self.base = np.array([x["r"] for x in xs])
        self.adj = np.array([x["r"] for x in xs]) - P["rg"]
        self.keys = sorted({x["ckey"] for x in xs})
        ki = {k: i for i, k in enumerate(self.keys)}
        self.ci = np.array([ki[x["ckey"]] for x in xs], dtype=np.int64)
        self.rr = P["rr"]
        self.elig = np.array([(not range_only) or x["ckey"].split("|")[1] in RANGE for x in xs])
        t0 = self.t0 = np.array([x["t0"] for x in xs])
        self.mid = float(np.median(t0)) if len(t0) else 0
        self.h1 = t0 < self.mid if oos else np.ones(len(xs), bool)
        self.h2 = ~self.h1 if oos else np.zeros(len(xs), bool)
        qs = np.quantile(self.rr, [0.2, 0.35, 0.5, 0.65, 0.8]) if len(xs) else []
        self.rr_cands = [None] + sorted({round(float(q), 1) for q in qs} | {1.5, 2.0, 2.1, 2.5, 3.0, 4.0, 5.0})

    def net(self, gross):
        return gross + self.adj

    def best(self, gains, mask):
        """gains: {variant: per-trade gain}; per R:R threshold pick per combo its best variant (combo kept only when > 0)."""
        out = None
        for thr in self.rr_cands:
            e = self.elig & mask & ((self.rr < thr) if thr else True)
            per = {v: np.bincount(self.ci, weights=np.where(e, g, 0.0), minlength=len(self.keys)) for v, g in gains.items()}
            vs = list(per)
            stack = np.vstack([per[v] for v in vs])
            bi = stack.argmax(axis=0)
            bv = stack[bi, np.arange(len(self.keys))]
            tot = float(bv[bv > 0].sum())
            if out is None or tot > out["gain"] + 1e-9:
                out = {"gain": tot, "thr": thr, "pick": {self.keys[i]: vs[bi[i]] for i in range(len(self.keys)) if bv[i] > 0}}
        return out


def _gain(ctx, g, trail):
    return ctx.net(simulate(ctx.P, grid.plan(g), g["be"], trail)) - ctx.base


def _score(ctx, g, trail):
    return ctx.best({"x": _gain(ctx, g, trail)}, ctx.h1)["gain"]


def _losers(ctx):
    """Trades that went to the stop after 30–80 % of the way to the take: how far they got before turning."""
    P, out = ctx.P, []
    for t in range(P["T"]):
        if ctx.base[t] >= 0 or P["tp"][t]:
            continue
        o, j = P["off"][t], int(P["j"][t])
        mfe = float(P["H"][o:o + j + 1].max()) / P["rr"][t] if P["rr"][t] else 0
        out.append(mfe)
    a = np.array(out)
    band = a[(a >= 0.3) & (a <= 0.8)]
    hist = [{"from": round(x * 100), "n": int(((band >= x) & (band < x + 0.05 + (1e-9 if x >= 0.75 else 0))).sum())} for x in np.arange(0.3, 0.8, 0.05)]
    q = [int(round(float(np.quantile(band, p)) * 20) * 5) for p in (0.25, 0.5, 0.75)] if len(band) else []
    return {"losers": int(len(a)), "band": int(len(band)), "share": round(len(band) / len(a) * 100, 1) if len(a) else 0, "hist": hist, "q": q}


def optimise(ctx, cur, stage):
    lstat = _losers(ctx)
    fas = sorted({30, 40, 50, 60, 70, 80, 90, 100} | {min(100, max(20, x)) for x in lstat["q"]} | {max(20, x - 5) for x in lstat["q"]})
    g = {k: cur[k] for k in ("first_pct", "first_at", "steps", "far", "be")}
    trail = cur["trail_r"] if cur["trail"] else 0.0
    best = _score(ctx, g, trail)
    for rnd in range(4):
        stage(f"подбор уровней: круг {rnd + 1}")
        before = best
        dims = [("first_at", fas), ("first_pct", PCTS), ("steps", STEPS), ("far", FARS), ("be", [True, False]), ("trail", [0.0, *grid.TRAILS])]
        for dim, cands in dims:
            for v in cands:
                gg, tr = ({**g, dim: v}, trail) if dim != "trail" else (g, v)
                if gg["far"] < gg["first_at"]:
                    continue
                s = _score(ctx, gg, tr)
                if s > best + 1e-6:
                    best, g, trail = s, gg, tr
        if best <= before + 1e-6:
            break
    stage("подбор трейлинга по связкам и порога R:R")
    gains = {v: _gain(ctx, g, v) for v in [0.0, *grid.TRAILS]}
    pick = ctx.best(gains, ctx.h1)
    return g, trail, pick, gains, lstat


def _eval(ctx, gains, pick, mask):
    """R over `mask` trades with this choice (combos + their trailing + R:R threshold)."""
    e = ctx.elig & mask & ((ctx.rr < pick["thr"]) if pick["thr"] else True)
    tot = ctx.base[mask].sum()
    for k, v in pick["pick"].items():
        sel = e & (ctx.ci == ctx.keys.index(k))
        tot += gains[v][sel].sum()
    return float(tot)


def _current(ctx, c):
    """R of the user's current settings (same replay)."""
    g = grid.params(c)
    if not c.get("grid"):
        return float(ctx.base.sum()), float(ctx.base[ctx.h2].sum())
    tmap, keys = c.get("trail_map") or {}, set(c.get("grid_keys") or [])
    vals = {float(tmap.get(k, g["trail_r"])) if g["trail"] else 0.0 for k in ctx.keys}
    gains = {v: _gain(ctx, g, v) for v in vals}
    e = np.array([grid.rr_ok(g, r) for r in ctx.rr]) & np.array([(not g.get("range_only")) or ctx.keys[i].split("|")[1] in RANGE for i in ctx.ci])
    r = ctx.base.copy()
    for i, k in enumerate(ctx.keys):
        if c.get("grid_rec") and k not in keys:
            continue
        v = float(tmap.get(k, g["trail_r"])) if g["trail"] else 0.0
        sel = e & (ctx.ci == i)
        r[sel] += gains[v][sel]
    return float(r.sum()), float(r[ctx.h2].sum())


async def _build(stage, c):
    import atsim
    sigs = [x for x in await atsim.signals() if x["pre"] is None]
    atsim._apply_wtp(sigs, c)
    by_id = {x["id"]: x for x in sigs}
    main_ids = [x["id"] for x in sigs if x["src"] == "main"]
    bo_ids = [x["id"] for x in sigs if x["src"] == "bo"]
    main = await db.trades.find({"id": {"$in": main_ids}}, {"_id": 0, "id": 1, "symbol": 1, "direction": 1, "entry": 1, "sl": 1, "tp": 1, "fill_t": 1,
                                                             "close_t": 1, "outcome": 1, "exit_price": 1, "result_r": 1, "cost": 1,
                                                             "setup_bar": 1, "be": 1}).to_list(None)
    bos = await db.breakouts.find({"id": {"$in": bo_ids}}, {"_id": 0, "id": 1, "symbol": 1, "trade": 1}).to_list(None)
    per = {}
    for t in main:
        per.setdefault(t["symbol"], []).append(({"id": t["id"]}, grid._main_tr(t)))
    for e in bos:
        per.setdefault(e["symbol"], []).append(({"id": e["id"]}, grid._bo_tr(e["trade"])))
    items, n = [], 0
    P = await grid._engine_p() if c.get("wtp") else None
    for sym, trs in per.items():
        n += 1
        stage(f"свечи и пути сделок: {n} из {len(per)}")
        t0 = min(tr["fill"] or time.time() for _, tr in trs)
        bars = await grid._bars(sym, t0)
        ts = [b["t"] for b in bars]
        lv = await grid.levels_for(sym, P) if P and any("r_tp0" in by_id[m["id"]] for m, _ in trs) else None
        for m, tr in trs:
            if lv and "r_tp0" in by_id[m["id"]]:
                tr = grid.wt_of(tr, bars, lv) or tr
            p = _path(tr, bars, ts)
            if p is not None:
                items.append((m, p))
    return (_pack(items) if items else None), by_id


async def _run(apply):
    import autotrade
    stage = lambda s: _job.__setitem__("stage", s)  # noqa: E731
    t_start = time.time()
    try:
        for _ in range(120):
            if not grid.job()["running"]:
                break
            stage("жду окончания пересчёта сделок по свечам")
            await asyncio.sleep(3)
        c = await autotrade.config()
        g0 = grid.params(c)
        P, by_id = await _build(stage, c)
        if not P:
            raise RuntimeError("нет сделок бэктеста со свечами")
        ctx = Ctx(P, by_id, g0.get("range_only"), bool(c.get("grid_oos")))
        g, trail, pick, gains, lstat = await asyncio.to_thread(optimise, ctx, g0, stage)
        cur_all, cur_h2 = await asyncio.to_thread(_current, ctx, c)
        allm = np.ones(P["T"], bool)
        auto_r = _eval(ctx, gains, pick, ctx.h1)
        res = {"at": now_iso(), "secs": round(time.time() - t_start, 1), "trades": int(P["T"]), "trades1": int(ctx.h1.sum()), "oos": bool(c.get("grid_oos")),
               "mid": datetime.fromtimestamp(ctx.mid, timezone.utc).isoformat() if ctx.mid else None,
               "base_r": round(float(ctx.base[ctx.h1].sum()), 2), "auto_r": round(auto_r, 2), "cur_r": round(cur_all if not c.get("grid_oos") else cur_all - cur_h2, 2),
               "base_all_r": round(float(ctx.base.sum()), 2), "auto_all_r": round(_eval(ctx, gains, pick, allm), 2), "cur_all_r": round(cur_all, 2),
               "cfg": {**g0, "first_pct": float(g["first_pct"]), "first_at": float(g["first_at"]), "steps": int(g["steps"]), "far": float(g["far"]),
                       "be": bool(g["be"]), "trail": any(pick["pick"].values()), "trail_r": float(trail) if trail else float(g0["trail_r"]),
                       "rr_on": pick["thr"] is not None, "rr_max": float(pick["thr"] or g0["rr_max"])},
               "keys": sorted(pick["pick"]), "trail_map": {k: float(v) for k, v in pick["pick"].items()}, "losers": lstat,
               "data_sig": await data_sig(), "applied": False}
        if c.get("grid_oos"):
            res.update(base2_r=round(float(ctx.base[ctx.h2].sum()), 2), auto2_r=round(_eval(ctx, gains, pick, ctx.h2), 2), cur2_r=round(cur_h2, 2))
        res["ideas"] = await asyncio.to_thread(_ideas, ctx, c, g0, pick, gains, res)
        res["error"] = None
        if apply:
            await _apply(res)
        await db.grid_auto.replace_one({"_id": "last"}, {"_id": "last", **res}, upsert=True)
    except Exception as e:  # noqa: BLE001
        log.exception("grid auto")
        await db.grid_auto.update_one({"_id": "last"}, {"$set": {"error": str(e), "at": now_iso(), "data_sig": await data_sig()}}, upsert=True)
    finally:
        _job["stage"] = ""


async def _apply(res):
    import autotrade
    await autotrade.save({"grid_cfg": res["cfg"], "grid_keys": res["keys"], "trail_map": res["trail_map"], "grid_rec": True})
    res["applied"] = True
    await grid.ensure()


def _ideas(ctx, c, g0, pick, gains, res):
    """Extra changes the auto mode does not make by itself — shown with «Внедрить» (the user decides)."""
    out = []
    if not c.get("grid") and res["auto_all_r"] > res["base_all_r"]:
        out.append({"id": "grid_on", "title": "Включить сетку закрытия", "gain_r": round(res["auto_all_r"] - res["base_all_r"], 2),
                    "text": "Сетка сейчас выключена — с подобранными настройками бэктест прибавляет R.", "patch": {"grid": True}})
    if not res["oos"]:
        h1 = ctx.t0 < ctx.mid
        p1 = ctx.best(gains, h1)
        g1 = _eval(ctx, gains, p1, h1) - float(ctx.base[h1].sum())
        g2 = _eval(ctx, gains, p1, ~h1) - float(ctx.base[~h1].sum())
        if g1 > 0 and g2 < g1 * 0.4:
            out.append({"id": "oos", "title": "Включить «Проверку на новых данных»", "gain_r": round(g2, 2), "gain_label": "на второй половине",
                        "text": f"Настройки, подобранные по первой половине бэктеста, на второй дали {g2:+.1f}R против {g1:+.1f}R на первой — "
                                "подбор по всему бэктесту похож на подгонку. С проверкой «Авто» выбирает по первой половине.", "patch": {"grid_oos": True}})
    if g0.get("range_only"):
        wide = Ctx.__new__(Ctx)
        wide.__dict__.update(ctx.__dict__)
        wide.elig = np.ones(ctx.P["T"], bool)
        d = wide.best(gains, ctx.h1)["gain"] - pick["gain"]
        if d > 0.5:
            out.append({"id": "all_strats", "title": "Сетка на всех стратегиях, а не только на боковых", "gain_r": round(float(d), 2),
                        "text": "С этими же уровнями сетка на S1–S3 и пробоях W добавила бы R.", "patch": {"grid_cfg": {**res["cfg"], "range_only": False}}})
    few = [k for k in pick["pick"] if int((ctx.ci == ctx.keys.index(k)).sum()) < 5]
    if few:
        out.append({"id": "few", "title": f"Убрать сетку со связок, где меньше 5 сделок ({len(few)})", "gain_r": None,
                    "text": "На таких связках прибавка может быть случайной — меньше подгонки, но итог в R по бэктесту станет меньше.",
                    "patch": {"grid_keys": [k for k in res["keys"] if k not in few]}})
    return out


async def data_sig():
    a = await db.trades.count_documents({"source": "backtest", "origin": "engine_bt", "status": "closed"})
    b = await db.breakouts.count_documents({"backfill": True, "trade.result_r": {"$ne": None}})
    last = await db.backtest_runs.find_one({"status": "done"}, {"_id": 0, "finished": 1}, sort=[("finished", -1)])
    return f"{a}:{b}:{(last or {}).get('finished')}"


def running():
    return bool(_job["task"] and not _job["task"].done())


def start(apply=True):
    if not running():
        _job["stage"] = "подготовка"
        _job["task"] = asyncio.create_task(_run(apply))
    return running()


async def maybe_auto(c):
    """Auto mode: re-pick after every new backtest (data signature changed)."""
    if not c.get("grid_auto") or running():
        return
    last = await db.grid_auto.find_one({"_id": "last"}, {"data_sig": 1, "error": 1}) or {}
    if last.get("data_sig") != await data_sig():
        start(True)


async def state():
    last = await db.grid_auto.find_one({"_id": "last"}, {"_id": 0})
    return {"running": running(), "stage": _job["stage"], "last": last}


async def accept(idea_id):
    import autotrade
    last = await db.grid_auto.find_one({"_id": "last"}, {"_id": 0}) or {}
    idea = next((i for i in last.get("ideas") or [] if i["id"] == idea_id), None)
    if not idea:
        return None
    patch = dict(idea["patch"])
    if "grid_keys" in patch:
        patch["grid_rec"] = True
    await autotrade.save(patch)
    await db.grid_auto.update_one({"_id": "last"}, {"$pull": {"ideas": {"id": idea_id}}})
    return idea
