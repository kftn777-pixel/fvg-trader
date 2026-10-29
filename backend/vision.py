"""Picture-based entry filter. Shared numpy CNN: pretrained on every STEP-th H4 bar of all instruments (+1 ATR before -1 ATR),
then fine-tuned on backtest trades (picture mirrored so every trade looks like a long, TP/SL drawn) to predict TP before SL.
Reports out-of-sample effect per pair, tags live signals, blocks only confident 'stop' predictions, tracks forward accuracy."""
import asyncio
import logging
from bisect import bisect_right
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
import io
import numpy as np
from bson import Binary
from core import db, new_id, now_iso, get_settings, save_settings
from candles import get_candles
from stats import metrics
import vision_cnn as cnn
from tenant import PerUser

log = logging.getLogger("vision")
KINDS = {"main": "Основные стратегии", "bo": "Пробои W-фрактала"}
TRAIN = 0.7
STEP = 4
PRE_EPOCHS = 4
FT_EPOCHS = 8
CONF = 0.6
MIN_PAIR = 5
H4_BARS = 5000
ARCHS = {"cnn": "Лёгкая CNN (numpy)", "resnet": "ResNet-18"}
_state = PerUser({"running": False, "kind": None, "stage": ""})
_models = PerUser({})
_bt = PerUser({"running": False, "stage": ""})


def _k(h4, t):
    return bisect_right(h4, t, key=lambda c: c["t"]) - 1


async def _samples(kind):
    if kind == "main":
        ts = await db.trades.find({"source": {"$in": ["backtest", "live"]}, "status": "closed", "result_r": {"$ne": None}},
                                  {"_id": 0, "id": 1, "symbol": 1, "setup_time": 1, "direction": 1, "result_r": 1, "tp": 1, "sl": 1}).to_list(200000)
        return [{"id": t["id"], "symbol": t["symbol"], "t": int(datetime.fromisoformat(t["setup_time"]).timestamp()), "dir": 1 if t["direction"] == "long" else -1,
                 "r": t["result_r"], "tp": t.get("tp"), "sl": t.get("sl"), "rep": True} for t in ts if t.get("setup_time")]
    import breakout as bo
    import bo_analysis as boa
    cfg = await bo.config()
    f = {**boa.filters(cfg), "vision_only": False}
    evs = [e for e in bo.dedupe(await db.breakouts.find({"fvg": {"$ne": None}, "trade.status": {"$in": list(bo.CLOSED)}}, {"_id": 0, "analysis": 0}).to_list(100000))]
    return [{"id": e["id"], "symbol": e["symbol"], "t": e["fvg"]["confirmed_t"], "dir": 1 if e["trade"]["direction"] == "long" else -1,
             "r": e["trade"]["result_r"], "tp": e["trade"].get("tp"), "sl": (e["trade"].get("dfvg") or {}).get("signal_sl") or e["trade"].get("sl"),
             "rep": boa.passes(e, f, cfg["muted"])} for e in evs if e["trade"].get("result_r") is not None]


async def _candles(syms):
    out = {}
    for s in syms:
        try:
            out[s] = ((await get_candles(s, "H4", H4_BARS))[0], (await get_candles(s, "W", 600))[0])
        except Exception as e:  # noqa: BLE001
            log.warning("vision candles %s: %s", s, e)
    return out


def _dataset(samples, data):
    imgs, rows = [], []
    for s in sorted(samples, key=lambda x: x["t"]):
        if s["symbol"] not in data:
            continue
        h4, w = data[s["symbol"]]
        k = _k(h4, s["t"])
        if k < 0 or s["t"] - h4[k]["t"] > 14400:
            continue
        img = cnn.snapshot(h4, w, k, (s["tp"], s["sl"]), s["dir"])
        if img is not None:
            imgs.append(img)
            rows.append({**s, "y": 1 if s["r"] > 0 else 0})
    return (np.stack(imgs) if imgs else np.zeros((0, cnn.C, cnn.H, cnn.W), np.int8)), rows


def _market(data):
    """Every STEP-th H4 bar of every instrument with a direction label (no trade levels)."""
    pts = sorted((h4[k]["t"], sym, k, y) for sym, (h4, w) in data.items() for k in range(cnn.N_H4, len(h4) - 1, STEP)
                 if (y := cnn.label(h4, k)) is not None)
    X = np.empty((len(pts), cnn.C, cnn.H, cnn.W), np.int8)
    Y, T, j = np.empty(len(pts), np.int8), np.empty(len(pts), np.int64), 0
    for t, sym, k, y in pts:
        img = cnn.snapshot(data[sym][0], data[sym][1], k)
        if img is not None:
            X[j], Y[j], T[j] = img, y, t
            j += 1
    return X[:j], Y[:j], T[:j]


def _job(samples_by_kind, data):
    """Separate process: pretrain on market snapshots -> fine-tune on trades before split -> predictions for all trades."""
    X, Y, T = _market(data)
    if len(X) < 500:
        return None
    split = int(T[int(len(T) * TRAIN)])
    pre, hist_pre = cnn.train(X, Y, np.where(T < split - cnn.HORIZON * 14400)[0], epochs=PRE_EPOCHS)
    te = T >= split
    pt, yt = cnn.predict(pre, X[te]), Y[te]
    market = {"n": int(te.sum()), "acc": round(float(np.mean((pt >= 0.5) == (yt == 1))) * 100, 1),
              "base": round(float(max(yt.mean(), 1 - yt.mean())) * 100, 1), "n_train": int((T < split).sum())}
    del X, Y, T
    allrows, allimgs = [], []
    for kind, samples in samples_by_kind.items():
        imgs, rows = _dataset(samples, data)
        allimgs.append(imgs)
        allrows += [{**r, "kind": kind} for r in rows]
    order = sorted(range(len(allrows)), key=lambda i: allrows[i]["t"])
    imgs = np.concatenate(allimgs)[order]
    rows = [allrows[i] for i in order]
    ys = np.array([r["y"] for r in rows], np.int8)
    tr = np.array([i for i, r in enumerate(rows) if r["t"] < split - 30 * 14400])
    if len(tr) < 200:
        return None
    params, hist = cnn.train(imgs, ys, tr, epochs=FT_EPOCHS, bs=64, lr=3e-4, flip=False, p0=pre, balance=True)
    p = cnn.predict(params, imgs)
    out = {}
    for kind in samples_by_kind:
        ki = [i for i, r in enumerate(rows) if r["kind"] == kind]
        ti = [i for i in ki if rows[i]["t"] >= split]
        ex = ti[:: max(1, len(ti) // 8)][:8]
        examples = [{"img": Binary(imgs[i].tobytes()), "symbol": rows[i]["symbol"], "t": rows[i]["t"], "y": rows[i]["y"], "dir": rows[i]["dir"],
                     "p": round(float(p[i]), 3)} for i in ex]
        out[kind] = ([float(p[i]) for i in ki], [rows[i] for i in ki], examples, sum(1 for i in tr if rows[i]["kind"] == kind))
    return cnn.pack(params), {"pre": hist_pre, "ft": hist}, split, market, out


def _block(q):
    return q < 1 - CONF


def _bacc(xs):
    """Balanced accuracy (mean of hit-rates on TP and on SL trades) — 50% = no skill even for rare wins."""
    hs = [np.mean([(q >= 0.5) == (c == 1) for r, q in xs if r["y"] == c]) for c in (0, 1) if any(r["y"] == c for r, _ in xs)]
    return round(float(np.mean(hs)) * 100, 1) if hs else 0


SCAN = (0, 5, 10, 15, 20, 25, 30, 40, 50)


def _scan(te):
    """Block the lowest X% of P(TP) on the test set: R effect for each X (plus both halves of the test, for honesty)."""
    qs = sorted(q for _, q in te)
    trd = [(r, q) for r, q in te if r["rep"]]
    half = len(trd) // 2
    out = []
    for pct in SCAN:
        thr = qs[min(len(qs) - 1, int(len(qs) * pct / 100))] if pct and qs else -1.0
        keep = [(r["r"], q >= thr) for r, q in trd]
        allr, kr = [x for x, _ in keep], [x for x, a in keep if a]
        d = lambda xs: round(sum(x for x, a in xs if a) - sum(x for x, _ in xs), 2)  # noqa: E731
        out.append({"pct": pct, "thr": round(float(thr), 4), "blocked": len(allr) - len(kr), "without": round(sum(allr), 2), "with": round(sum(kr), 2),
                    "delta": d(keep), "exp_without": round(sum(allr) / len(allr), 3) if allr else 0, "exp_with": round(sum(kr) / len(kr), 3) if kr else 0,
                    "tp_kept": round(sum(1 for r, q in trd if q >= thr and r["y"]) / max(1, len(kr)) * 100, 1),
                    "h1": d(keep[:half]), "h2": d(keep[half:])})
    ok = [x for x in out if 0 < x["pct"] <= 30 and x["delta"] > 0]
    rec = max(ok, key=lambda x: x["delta"]) if ok else None
    s_thr = qs[int(len(qs) * 0.8)] if qs else 1.0
    st = [r for r, q in trd if q >= s_thr]
    rest = [r for r, q in trd if q < s_thr]
    f = lambda xs: {"n": len(xs), "tp_rate": round(sum(r["y"] for r in xs) / len(xs) * 100, 1) if xs else 0,  # noqa: E731
                    "exp": round(sum(r["r"] for r in xs) / len(xs), 3) if xs else 0, "total": round(sum(r["r"] for r in xs), 2)}
    return {"scan": out, "rec_pct": rec["pct"] if rec else None, "rec_thr": rec["thr"] if rec else None,
            "strong": {"thr": round(float(s_thr), 4), "p_median": round(float(qs[len(qs) // 2]), 4) if qs else 0.5, "top": f(st), "rest": f(rest)}}


def _report(rows, p, split):
    te = [(r, q) for r, q in zip(rows, p) if r["t"] >= split]
    acc, base = _bacc(te), 50.0
    cf = [(r, q) for r, q in te if abs(q - 0.5) > CONF - 0.5]
    acc_conf = _bacc(cf)
    wr = round(sum(r["y"] for r, _ in te) / len(te) * 100, 1) if te else 0
    lo = [r["y"] for r, q in te if _block(q)]
    hi = [r["y"] for r, q in te if not _block(q)]
    trd = [(r, not _block(q)) for r, q in te if r["rep"]]
    by = {}
    for r, ag in trd:
        by.setdefault(r["symbol"], []).append((r["r"], ag))
    m = lambda xs: metrics([x for x, _ in xs])  # noqa: E731
    k = lambda xs: metrics([x for x, a in xs if a])  # noqa: E731
    per = {s: {"n": len(v), "kept": sum(1 for _, a in v if a), "without": m(v), "with": k(v),
               "delta": round(k(v)["total_r"] - m(v)["total_r"], 2)} for s, v in by.items()}
    pairs = sorted(s for s, v in per.items() if v["n"] >= MIN_PAIR and v["delta"] > 0)
    h1 = {}
    for r, ag in trd[: len(trd) // 2]:
        h1.setdefault(r["symbol"], []).append((r["r"], ag))
    p1 = {s for s, v in h1.items() if len(v) >= 3 and k(v)["total_r"] > m(v)["total_r"]}
    h2 = [(r["r"], ag) for r, ag in trd[len(trd) // 2:] if r["symbol"] in p1]
    confirm = {"pairs": len(p1), "n": len(h2), "delta": round(k(h2)["total_r"] - m(h2)["total_r"], 2)}
    allv = [(r["r"], ag) for r, ag in trd]
    sel = [(r["r"], ag) for r, ag in trd if r["symbol"] in pairs]
    return {**_scan(te), "acc_test": acc, "base_test": base, "acc_conf": acc_conf, "tp_rate": wr,
            "tp_rate_blocked": round(sum(lo) / len(lo) * 100, 1) if lo else None, "tp_rate_kept": round(sum(hi) / len(hi) * 100, 1) if hi else None, "n_conf": len(cf), "n_test_labeled": len(te), "n_test_trades": len(trd),
            "n_checked": sum(1 for _, ag in trd if not ag),
            "without": m(allv), "with": k(allv), "delta_all": round(k(allv)["total_r"] - m(allv)["total_r"], 2),
            "delta_selected": round(k(sel)["total_r"] - m(sel)["total_r"], 2), "pairs": pairs, "confirm": confirm, "per_pair": per}


async def train(kind=None, trigger="manual"):
    """Trains the shared model and writes a report per kind (main strategies / breakouts)."""
    if _state["running"]:
        return None
    _state.update(running=True, kind="all", stage="сбор сделок")
    try:
        import breakout as bo
        samples = {k: await _samples(k) for k in KINDS}
        syms = sorted(set((await bo.config())["symbols"]) | {s["symbol"] for v in samples.values() for s in v})
        _state["stage"] = f"свечи ({len(syms)} инструментов)"
        data = await _candles(syms)
        _state["stage"] = f"снимки с зонами FVG/фракталов, предобучение на каждой {STEP}-й свече H4 и дообучение на сделках (10–20 мин)"
        with ProcessPoolExecutor(max_workers=1) as pool:
            res = await asyncio.get_running_loop().run_in_executor(pool, _job, samples, data)
        if not res:
            return None
        params, hist, split, market, out = res
        at = now_iso()
        for k, (p, rows, examples, n_ft) in out.items():
            doc = {"id": new_id(), "kind": k, "arch": "cnn", "at": at, "trigger": trigger, "version": 2, "target": "tp_before_sl", "n": len(rows), "n_train": n_ft,
                   "market": market, "conf": CONF, "split_t": split, "hist": hist["ft"], "hist_pre": hist["pre"], "examples": examples, "params": params,
                   **_report(rows, p, split)}
            await db.vision_models.insert_one(dict(doc))
            _models[k] = (doc["id"], cnn.unpack(params))
            old = await db.vision_models.find({"kind": k, "arch": {"$ne": "resnet"}}, {"_id": 1}).sort("at", -1).skip(3).to_list(100)
            if old:
                await db.vision_models.delete_many({"_id": {"$in": [o["_id"] for o in old]}})
            if k == "bo" and await arch() == "cnn":
                _state["stage"] = "разметка пробоев"
                await _tag_bo(rows, p, doc["id"], split)
            cfg = await config(k)
            if cfg["on"] and trigger == "cron":
                await set_config(k, pairs=doc["pairs"])
        if (await get_settings()).get("bt_vision") and await arch() == "cnn":
            _state["stage"] = "фото-анализ сделок бэктеста"
            await tag_backtest()
        return True
    except Exception:  # noqa: BLE001
        log.exception("vision train failed")
        return None
    finally:
        _state.update(running=False, kind=None, stage="")


async def _tag_bo(rows, p, mid, split):
    for r, q in zip(rows, p):
        await db.breakouts.update_one({"id": r["id"]}, {"$set": {"vision": _tag(q, mid, r["t"], r["t"] >= split)}})


def _tag(q, mid, t, oos=True, lv=None):
    lv = lv or {"thr": 1 - CONF, "strong": 2.0, "mode": "block", "median": 0.5}
    return {"p": round(float(q), 3), "agree": bool(q >= 0.5), "confident": bool(abs(q - 0.5) > CONF - 0.5),
            "block": bool(lv["mode"] == "block" and q < lv["thr"]), "strong": bool(q >= lv["strong"]), "thr": lv["thr"], "median": lv["median"],
            "mode": lv["mode"], "model": mid, "t": t, "oos": oos, "target": "tp_before_sl"}


async def levels(kind):
    """Active thresholds: block below thr (chosen by user or recommended ≤30% cut), mark 'strong' at the top-20% P(TP)."""
    a, s = await arch(), await get_settings()
    q = {"kind": kind, "arch": "resnet"} if a == "resnet" else {"kind": kind, "arch": {"$ne": "resnet"}}
    doc = await db.vision_models.find_one(q, {"rec_thr": 1, "strong": 1, "scan": 1}, sort=[("at", -1)]) or {}
    thr = ((s.get("vision_thr") or {}).get(a) or {}).get(kind)
    st = doc.get("strong") or {}
    dflt = doc["rec_thr"] if doc.get("rec_thr") is not None else (-1.0 if doc.get("scan") else 1 - CONF)
    return {"thr": thr if thr is not None else dflt,
            "strong": st.get("thr", 2.0), "median": st.get("p_median", 0.5), "mode": (await config(kind)).get("mode", "block")}


def png(img):
    from PIL import Image
    cand = {-3: (239, 68, 68), -2: (127, 50, 50), 2: (40, 110, 80), 3: (16, 185, 129)}
    zone = {-3: (248, 113, 113), -2: (217, 119, 6), -1: (60, 30, 30), 1: (25, 50, 80), 2: (59, 130, 246), 3: (52, 211, 153)}
    wz = {-1: (60, 30, 30), 1: (25, 50, 80)}
    h4 = np.zeros((cnn.H, cnn.W, 3), np.uint8)
    for v, c in zone.items():
        h4[img[2] == v] = c
    for v, c in cand.items():
        h4[img[0] == v] = c
    wk = np.zeros((cnn.H, cnn.W, 3), np.uint8)
    for v, c in {**wz, **cand}.items():
        wk[img[1] == v] = c
    rgb = np.concatenate([h4, np.full((cnn.H, 2, 3), 60, np.uint8), wk], axis=1)
    buf = io.BytesIO()
    Image.fromarray(rgb).resize((rgb.shape[1] * 6, cnn.H * 6), Image.NEAREST).save(buf, "PNG")
    return buf.getvalue()


def _levels(tr):
    return (tr.get("tp"), tr.get("sl")), 1 if tr.get("direction") == "long" else -1


def snap_png(h4, w, t, tr, hd=False):
    k = _k(h4, t)
    lv, d = _levels(tr)
    if hd:
        import vision_render as R
        img = R.render(h4, w, k, lv, d) if k >= 0 else None
        if img is None:
            return None
        buf = io.BytesIO()
        img.resize((448, 448)).save(buf, "PNG")
        return buf.getvalue()
    img = cnn.snapshot(h4, w, k, lv, d) if k >= 0 else None
    return png(img) if img is not None else None


def text(v):
    if not v or v.get("target") != "tp_before_sl":
        return ""
    head = f"🧠 Фото-модель: тейк раньше стопа — {round(v['p'] * 100)}%"
    if "strong" not in v:
        return head
    if v["strong"]:
        return f"💪 <b>Сильный сетап</b> · {head[2:]} (обычно ≈{round(v['median'] * 100)}%)"
    if v["p"] < v["thr"]:
        return head + (" · ⚠️ ниже порога — фильтр не пускает" if v["mode"] == "block" else " · ⚠️ ниже обычного")
    return head + " · обычный сетап"


async def arch():
    return (await get_settings()).get("vision_arch") or "cnn"


async def model(kind):
    if await arch() == "resnet":
        import vision_resnet as vr
        return await asyncio.to_thread(vr.load)
    if kind not in _models:
        doc = await db.vision_models.find_one({"kind": kind, "version": 2, "arch": {"$ne": "resnet"}}, {"_id": 0, "id": 1, "params": 1}, sort=[("at", -1)])
        _models[kind] = (doc["id"], cnn.unpack(doc["params"])) if doc else (None, None)
    return _models[kind]


async def predict_at(kind, h4, w, t, tr):
    mid, prm = await model(kind)
    k = _k(h4, t)
    lv, d = _levels(tr)
    if mid and await arch() == "resnet":
        import vision_render as R
        import vision_resnet as vr
        img = R.render(h4, w, k, lv, d) if k >= 0 else None
        return (mid, float((await asyncio.to_thread(vr.predict_imgs, prm, [img]))[0])) if img else (None, None)
    img = cnn.snapshot(h4, w, k, lv, d) if mid and k >= 0 else None
    if img is None:
        return None, None
    return mid, float(cnn.predict(prm, img[None])[0])


async def tag_event(ev, h4, w):
    z, tr = ev.get("fvg"), ev.get("trade") or {}
    if not z or not tr.get("direction") or not tr.get("tp"):
        return
    v = ev.get("vision") or {}
    mid, _ = await model("bo")
    lv = await levels("bo")
    if not mid or (v.get("model") == mid and v.get("t") == z["confirmed_t"] and v.get("thr") == lv["thr"] and v.get("mode") == lv["mode"]):
        return
    sl = (tr.get("dfvg") or {}).get("signal_sl") or tr["sl"]
    mid, q = await predict_at("bo", h4, w, z["confirmed_t"], {**tr, "sl": sl})
    if q is not None:
        ev["vision"] = _tag(q, mid, z["confirmed_t"], True, await levels("bo"))


async def check_main(sym, setup_ms, tr):
    """(allowed, info) for a live main-strategy setup."""
    cfg = await config("main")
    try:
        h4, _ = await get_candles(sym, "H4", 200)
        w, _ = await get_candles(sym, "W", 60)
    except Exception:  # noqa: BLE001
        return True, None
    t = int(setup_ms) // 1000
    mid, q = await predict_at("main", h4, w, t, tr)
    if q is None:
        return True, None
    info = _tag(q, mid, t, True, await levels("main"))
    return not (cfg["on"] and cfg.get("mode", "block") == "block" and sym in cfg["pairs"] and info["block"]), info


async def snap_for(sym, t, tr):
    try:
        h4, _ = await get_candles(sym, "H4", 200)
        w, _ = await get_candles(sym, "W", 60)
    except Exception:  # noqa: BLE001
        return None
    return await asyncio.to_thread(snap_png, h4, w, t, tr, await arch() == "resnet")


async def forward():
    """Live (non-backtest) predictions vs actual results."""
    rows = []
    async for t in db.trades.find({"source": "live", "vision.target": "tp_before_sl"}, {"_id": 0, "status": 1, "result_r": 1, "vision": 1, "symbol": 1}):
        rows.append(("main", t["vision"], t.get("result_r") if t["status"] == "closed" else None, t["status"] == "skipped_vision"))
    import breakout as bo
    async for e in db.breakouts.find({"backfill": {"$ne": True}, "vision.target": "tp_before_sl"}, {"_id": 0, "trade": 1, "vision": 1}):
        tr = e.get("trade") or {}
        rows.append(("bo", e["vision"], tr.get("result_r") if tr.get("status") in bo.CLOSED else None, False))
    out = {}
    for k in KINDS:
        rs = [x for x in rows if x[0] == k]
        done = [(v, r) for _, v, r, _ in rs if r is not None]
        hit = sum(1 for v, r in done if (v["p"] >= 0.5) == (r > 0))
        cf = [(v, r) for v, r in done if v["confident"]]
        out[k] = {"n": len(rs), "closed": len(done), "hit": hit, "acc": round(hit / len(done) * 100, 1) if done else 0,
                  "conf": len(cf), "conf_hit": sum(1 for v, r in cf if (v["p"] >= 0.5) == (r > 0)),
                  "blocked": sum(1 for _, v, _, s in rs if s or v.get("block")),
                  "saved_r": round(-sum(r for v, r in done if v.get("block")), 2)}
    return out


async def forward_text():
    f = await forward()
    lines = ["🧠 <b>Фото-модель · форвард</b> (живые сигналы)"]
    for k, name in KINDS.items():
        x = f[k]
        if not x["n"]:
            lines.append(f"• {name}: живых прогнозов пока нет")
            continue
        lines.append(f"• {name}: {x['n']} прогнозов, закрыто {x['closed']} · совпало <b>{x['hit']}</b> ({x['acc']}%)"
                     f" · уверенных {x['conf']}, из них верно {x['conf_hit']} · «ждёт стоп» {x['blocked']}")
    return "\n".join(lines)


async def set_thr(kind, thr):
    a, s = await arch(), await get_settings()
    vt = dict(s.get("vision_thr") or {})
    vt[a] = {**(vt.get(a) or {}), kind: thr}
    await save_settings({"vision_thr": vt})
    if kind == "bo":
        asyncio.create_task(_retag_all())
    return await levels(kind)


async def set_arch(a):
    await save_settings({"vision_arch": a})
    _models.clear()
    asyncio.create_task(_retag_all())
    return a


async def _retag_all():
    import breakout as bo
    syms = await db.breakouts.distinct("symbol", {"fvg": {"$ne": None}, "trade": {"$ne": None}})
    for s in syms:
        try:
            h4, d, w = await bo._candles(s, 5000, 10, 600)
        except Exception:  # noqa: BLE001
            continue
        async for ev in db.breakouts.find({"symbol": s, "fvg": {"$ne": None}, "trade": {"$ne": None}}, {"_id": 1, "fvg": 1, "trade": 1, "vision": 1}):
            await tag_event(ev, h4, w)
            if ev.get("vision"):
                await db.breakouts.update_one({"_id": ev["_id"]}, {"$set": {"vision": ev["vision"]}})


def _job_resnet(samples_by_kind, data, mid, retrain=True):
    """Separate process: detailed screenshots of trades -> fine-tune ResNet-18 on the first 70% (by time) -> predictions for all."""
    import vision_render as R
    import vision_resnet as vr
    vr._progress(stage="подготовка снимков")
    rows = []
    for kind, samples in samples_by_kind.items():
        for s in samples:
            if s["symbol"] not in data:
                continue
            h4, w = data[s["symbol"]]
            k = _k(h4, s["t"])
            if k < R.H4_N or s["t"] - h4[k]["t"] > 14400:
                continue
            rows.append({**s, "k": k, "kind": kind, "y": 1 if s["r"] > 0 else 0})
    rows.sort(key=lambda r: r["t"])
    rf = lambda i: R.render(*data[rows[i]["symbol"]], rows[i]["k"], (rows[i]["tp"], rows[i]["sl"]), rows[i]["dir"])  # noqa: E731
    ok = [i for i in range(len(rows)) if rf(i) is not None]
    rows = [rows[i] for i in ok]
    if len(rows) < 300:
        return None
    split = int(rows[int(len(rows) * TRAIN)]["t"])
    ys = np.array([r["y"] for r in rows], np.int64)
    tr = np.array([i for i, r in enumerate(rows) if r["t"] < split - 30 * 14400])
    if retrain:
        net, hist = vr.train(rf, len(rows), ys, tr)
    else:
        mid, net = vr.load()
        hist = None
    vr._progress(stage="прогноз по всем сделкам")
    p = np.concatenate([vr.predict_imgs(net, [rf(j) for j in range(i, min(i + 64, len(rows)))]) for i in range(0, len(rows), 64)])
    if retrain:
        vr.save(net, mid)
    out = {}
    for kind in samples_by_kind:
        ki = [i for i, r in enumerate(rows) if r["kind"] == kind]
        ti = [i for i in ki if rows[i]["t"] >= split]
        ex = []
        for i in ti[:: max(1, len(ti) // 8)][:8]:
            buf = io.BytesIO()
            rf(i).resize((448, 448)).save(buf, "PNG")
            ex.append({"png": Binary(buf.getvalue()), "symbol": rows[i]["symbol"], "t": rows[i]["t"], "y": rows[i]["y"], "dir": rows[i]["dir"], "p": round(float(p[i]), 3)})
        out[kind] = ([float(p[i]) for i in ki], [{k2: v for k2, v in rows[i].items() if k2 != "k"} for i in ki], ex, sum(1 for i in tr if rows[i]["kind"] == kind))
    vr._progress(stage="")
    return hist, split, out, mid


async def train_resnet(trigger="manual", retrain=True):
    if _state["running"]:
        return None
    _state.update(running=True, kind="resnet", stage="сбор сделок")
    try:
        import breakout as bo
        import vision_resnet as vr
        samples = {k: await _samples(k) for k in KINDS}
        syms = sorted({s["symbol"] for v in samples.values() for s in v})
        _state["stage"] = f"свечи ({len(syms)} инструментов)"
        data = await _candles(syms)
        _state["stage"] = "снимки 224×224 и обучение ResNet-18 (20–40 мин)" if retrain else "пересчёт прогнозов ResNet-18 (≈5–10 мин)"
        mid = new_id()
        with ProcessPoolExecutor(max_workers=1) as pool:
            res = await asyncio.get_running_loop().run_in_executor(pool, _job_resnet, samples, data, mid, retrain)
        if not res:
            return None
        hist, split, out, mid = res
        if hist is None:
            prev = await db.vision_models.find_one({"arch": "resnet"}, {"hist": 1}, sort=[("at", -1)]) or {}
            hist, trigger = prev.get("hist") or [], "rescore"
        vr.reset()
        at = now_iso()
        for k, (p, rows, examples, n_ft) in out.items():
            doc = {"id": new_id(), "net_id": mid, "kind": k, "arch": "resnet", "at": at, "trigger": trigger, "version": 2, "target": "tp_before_sl",
                   "n": len(rows), "n_train": n_ft, "conf": CONF, "split_t": split, "hist": hist, "examples": examples, **_report(rows, p, split)}
            await db.vision_models.insert_one(dict(doc))
            old = await db.vision_models.find({"kind": k, "arch": "resnet"}, {"_id": 1}).sort("at", -1).skip(3).to_list(100)
            if old:
                await db.vision_models.delete_many({"_id": {"$in": [o["_id"] for o in old]}})
        if await arch() == "resnet":
            _state["stage"] = "разметка пробоев"
            await _retag_all()
            if (await get_settings()).get("bt_vision"):
                _state["stage"] = "фото-анализ сделок бэктеста"
                await tag_backtest()
        return True
    except Exception:  # noqa: BLE001
        log.exception("resnet train failed")
        return None
    finally:
        _state.update(running=False, kind=None, stage="")


async def config(kind):
    if kind == "main":
        s = await get_settings()
        return {"on": False, "pairs": [], "mode": "block", **(s.get("vision_main") or {})}
    import breakout as bo
    import bo_analysis as boa
    f = boa.filters(await bo.config())
    return {"on": bool(f.get("vision_only")), "pairs": f.get("vision_pairs") or [], "mode": f.get("vision_mode") or "block"}


async def set_config(kind, on=None, pairs=None, mode=None):
    cur = await config(kind)
    if on and pairs is None and not cur["pairs"]:
        last = await db.vision_models.find_one({"kind": kind}, {"pairs": 1}, sort=[("at", -1)])
        pairs = (last or {}).get("pairs") or []
    new = {**cur, **({"on": on} if on is not None else {}), **({"pairs": pairs} if pairs is not None else {}), **({"mode": mode} if mode else {})}
    if kind == "main":
        await save_settings({"vision_main": new})
    else:
        import breakout as bo
        import bo_analysis as boa
        f = boa.filters(await bo.config())
        await bo.save_config({"filters": {**f, "vision_only": new["on"], "vision_pairs": new["pairs"], "vision_mode": new["mode"]}},
                             reason=f"фото-фильтр: {'вкл' if new['on'] else 'выкл'} · пар {len(new['pairs'])}")
    return new


async def state():
    import vision_resnet as vr
    a = await arch()
    st = dict(_state)
    if st["running"] and st.get("kind") == "resnet":
        pr = vr.progress()
        if pr and pr.get("stage"):
            st["stage"] = f"{pr['stage']} · эпоха {pr.get('epoch', '-')}/{pr.get('epochs', '-')} · {pr.get('pct', 0)}%" if pr.get("epoch") else pr["stage"]
    out = {"status": st, "kinds": KINDS, "archs": ARCHS, "arch": a, "forward": await forward(), "resnet_file": vr.OUT.exists(),
           "resnet_trainable": await asyncio.to_thread(vr.trainable)}
    for k in KINDS:
        ms = {x: await db.vision_models.find_one({"kind": k, "arch": x} if x == "resnet" else {"kind": k, "arch": {"$ne": "resnet"}},
                                                {"_id": 0, "params": 0, "examples.img": 0, "examples.png": 0}, sort=[("at", -1)]) for x in ARCHS}
        out[k] = {"config": await config(k), "models": ms, "model": ms[a] or ms["cnn"], "levels": await levels(k)}
    return out


async def example_png(kind, i, a=None):
    a = a or await arch()
    q = {"kind": kind, "arch": "resnet"} if a == "resnet" else {"kind": kind, "arch": {"$ne": "resnet"}}
    doc = await db.vision_models.find_one(q, {"examples": 1, "version": 1, "arch": 1}, sort=[("at", -1)])
    ex = (doc or {}).get("examples") or []
    if not 0 <= i < len(ex) or doc.get("version") != 2:
        return None
    if doc.get("arch") == "resnet":
        return bytes(ex[i]["png"])
    return png(np.frombuffer(ex[i]["img"], np.int8).reshape(cnn.C, cnn.H, cnn.W))


def _job_tag(rows, data, a, params):
    """Separate process: P(TP before SL) for backtest trades with the current model, same picture as in training; streamed in batches."""
    if a == "resnet":
        import vision_render as R
        import vision_resnet as vr
        _, net = vr.load()
        make, pred, bs = R.render, (lambda imgs: vr.predict_imgs(net, imgs)), 64
    else:
        make, pred, bs = cnn.snapshot, (lambda imgs: cnn.predict(params, np.stack(imgs))), 256
    out, batch = {}, []

    def flush():
        if batch:
            for (i, _), q in zip(batch, pred([b for _, b in batch])):
                out[i] = float(q)
            batch.clear()
    for r in rows:
        h4, w = data.get(r["symbol"], (None, None))
        if not h4:
            continue
        k = _k(h4, r["t"])
        if k < 0 or r["t"] - h4[k]["t"] > 14400:
            continue
        img = make(h4, w, k, (r["tp"], r["sl"]), r["dir"])
        if img is not None:
            batch.append((r["id"], img))
            if len(batch) >= bs:
                flush()
    flush()
    return out


async def _doc(kind):
    q = {"kind": kind, "arch": "resnet"} if await arch() == "resnet" else {"kind": kind, "arch": {"$ne": "resnet"}}
    return await db.vision_models.find_one(q, {"_id": 0, "id": 1, "split_t": 1, "at": 1}, sort=[("at", -1)])


async def tag_backtest():
    """Scores every engine backtest trade not yet scored by the current main model (stored as trade.vision)."""
    if _bt["running"]:
        return
    _bt.update(running=True, stage="сбор сделок")
    try:
        doc = await _doc("main")
        mid, prm = await model("main")
        if not doc or not mid:
            return
        a = await arch()
        ts = await db.trades.find({"origin": "engine_bt", "vision.model": {"$ne": mid}},
                                  {"_id": 0, "id": 1, "symbol": 1, "setup_time": 1, "direction": 1, "tp": 1, "sl": 1}).to_list(200000)
        rows = [{"id": t["id"], "symbol": t["symbol"], "t": int(datetime.fromisoformat(t["setup_time"]).timestamp()),
                 "dir": 1 if t["direction"] == "long" else -1, "tp": t.get("tp"), "sl": t.get("sl")} for t in ts if t.get("setup_time")]
        if not rows:
            return
        syms = sorted({r["symbol"] for r in rows})
        _bt["stage"] = f"свечи для фото-анализа ({len(syms)} инструментов)"
        data = await _candles(syms)
        _bt["stage"] = f"фото-анализ ИИ: {len(rows)} сделок ({ARCHS[a]}, ≈{max(1, len(rows) // (1500 if a == 'resnet' else 20000))} мин)"
        with ProcessPoolExecutor(max_workers=1) as pool:
            ps = await asyncio.get_running_loop().run_in_executor(pool, _job_tag, rows, data, a, None if a == "resnet" else prm)
        lv, split = await levels("main"), doc.get("split_t") or 0
        from pymongo import UpdateOne
        ops = [UpdateOne({"id": r["id"]}, {"$set": {"vision": _tag(ps[r["id"]], mid, r["t"], r["t"] >= split, lv)}}) for r in rows if r["id"] in ps]
        for i in range(0, len(ops), 1000):
            await db.trades.bulk_write(ops[i:i + 1000], ordered=False)
    except Exception:  # noqa: BLE001
        log.exception("backtest vision tagging failed")
    finally:
        _bt.update(running=False, stage="")


async def bt_filter():
    """Photo filter in backtest results: None when off, else {thr, pairs} — a trade is cut when its P(TP) < thr (pairs empty = all pairs)."""
    if not (await get_settings()).get("bt_vision"):
        return None
    return {"thr": (await levels("main"))["thr"], "pairs": (await config("main"))["pairs"]}


def _cut_q(f):
    return {"origin": "engine_bt", "vision.p": {"$lt": f["thr"]}, **({"symbol": {"$in": f["pairs"]}} if f["pairs"] else {})}


async def bt_cut_ids():
    f = await bt_filter()
    if not f:
        return set()
    return {t["id"] async for t in db.trades.find(_cut_q(f), {"_id": 0, "id": 1})}


async def bt_status():
    s, a, doc = await get_settings(), await arch(), await _doc("main")
    lv, cfg = await levels("main"), await config("main")
    f = {"thr": lv["thr"], "pairs": cfg["pairs"]}
    base = {"origin": "engine_bt", "status": "closed"}
    split = (doc or {}).get("split_t") or 0
    return {"on": bool(s.get("bt_vision")), "arch": a, "arch_ru": ARCHS[a], "has_model": bool(doc), "model_at": (doc or {}).get("at"),
            "thr": lv["thr"], "median": lv["median"], "pairs": cfg["pairs"], "split_t": split,
            "total": await db.trades.count_documents(base), "tagged": await db.trades.count_documents({**base, "vision.p": {"$exists": True}}),
            "cut": await db.trades.count_documents({**base, **_cut_q(f)}),
            "in_sample": await db.trades.count_documents({**base, "vision.p": {"$exists": True}, "vision.oos": False}),
            "running": _bt["running"], "stage": _bt["stage"]}


async def set_bt(on):
    await save_settings({"bt_vision": bool(on)})
    return await bt_status()
