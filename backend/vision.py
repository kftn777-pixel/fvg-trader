"""Picture-based entry filter: trains vision_cnn on H4+W snapshots before entry (main strategies / W breakouts),
reports out-of-sample accuracy and R effect per pair, tags events and filters entries when the direction disagrees."""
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

log = logging.getLogger("vision")
KINDS = {"main": "Основные стратегии", "bo": "Пробои W-фрактала"}
TRAIN = 0.7
STEP = 4
EPOCHS = 6
CONF = 0.6
MIN_PAIR = 5
H4_BARS = 5000
_state = {"running": False, "kind": None, "stage": ""}
_models = {}


def _k(h4, t):
    return bisect_right(h4, t, key=lambda c: c["t"]) - 1


async def _samples(kind):
    if kind == "main":
        ts = await db.trades.find({"source": {"$in": ["backtest", "live"]}, "status": "closed", "result_r": {"$ne": None}},
                                  {"_id": 0, "id": 1, "symbol": 1, "setup_time": 1, "direction": 1, "result_r": 1}).to_list(200000)
        return [{"id": t["id"], "symbol": t["symbol"], "t": int(datetime.fromisoformat(t["setup_time"]).timestamp()),
                 "dir": 1 if t["direction"] == "long" else -1, "r": t["result_r"]} for t in ts if t.get("setup_time")]
    import breakout as bo
    import bo_analysis as boa
    cfg = await bo.config()
    f = {**boa.filters(cfg), "vision_only": False}
    evs = await db.breakouts.find({"fvg": {"$ne": None}, "trade": {"$ne": None}}, {"_id": 0, "analysis": 0}).to_list(100000)
    ok = {e["id"] for e in bo.dedupe(evs) if (e.get("trade") or {}).get("status") in bo.CLOSED and boa.passes(e, f, cfg["muted"])}
    return [{"id": e["id"], "symbol": e["symbol"], "t": e["fvg"]["confirmed_t"], "dir": 1 if e["trade"]["direction"] == "long" else -1,
             "r": e["trade"]["result_r"] if e["id"] in ok else None} for e in evs if e.get("fvg") and e["trade"].get("direction")]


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
        if k < 0 or h4[k]["t"] != s["t"] and s["t"] - h4[k]["t"] > 14400:
            continue
        img = cnn.snapshot(h4, w, k)
        if img is None:
            continue
        imgs.append(img)
        rows.append({**s, "y": cnn.label(h4, k)})
    return (np.stack(imgs) if imgs else np.zeros((0, 2, cnn.H, cnn.W), np.int8)), rows


def _market(data):
    """Every STEP-th H4 bar of every instrument with a label (direction-independent market snapshots)."""
    pts = sorted((h4[k]["t"], sym, k, y) for sym, (h4, w) in data.items() for k in range(cnn.N_H4, len(h4) - 1, STEP)
                 if (y := cnn.label(h4, k)) is not None)
    X = np.empty((len(pts), 2, cnn.H, cnn.W), np.int8)
    Y, T, j = np.empty(len(pts), np.int8), np.empty(len(pts), np.int64), 0
    for t, sym, k, y in pts:
        img = cnn.snapshot(data[sym][0], data[sym][1], k)
        if img is not None:
            X[j], Y[j], T[j] = img, y, t
            j += 1
    return X[:j], Y[:j], T[:j]


def _job(samples_by_kind, data):
    """Separate process: market snapshots -> time split -> train shared CNN -> predictions for trade samples of each kind."""
    X, Y, T = _market(data)
    if len(X) < 500:
        return None
    split = int(T[int(len(T) * TRAIN)])
    tr = T < split - cnn.HORIZON * 14400
    params, hist = cnn.train(X, Y, epochs=EPOCHS, bs=128, aug=False, idx=np.where(tr)[0])
    te = ~(T < split)
    pt = cnn.predict(params, X[te])
    yt = Y[te]
    conf = np.abs(pt - 0.5) > CONF - 0.5
    market = {"n": int(te.sum()), "acc": round(float(np.mean((pt >= 0.5) == (yt == 1))) * 100, 1),
              "base": round(float(max(yt.mean(), 1 - yt.mean())) * 100, 1), "n_conf": int(conf.sum()),
              "acc_conf": round(float(np.mean((pt[conf] >= 0.5) == (yt[conf] == 1))) * 100, 1) if conf.any() else 0}
    out = {}
    for kind, samples in samples_by_kind.items():
        imgs, rows = _dataset(samples, data)
        p = cnn.predict(params, imgs)
        ti = [i for i, r in enumerate(rows) if r["t"] >= split]
        ex = ti[:: max(1, len(ti) // 8)][:8]
        examples = [{"img": Binary(imgs[i].tobytes()), "symbol": rows[i]["symbol"], "t": rows[i]["t"], "y": rows[i]["y"], "p": round(float(p[i]), 3)} for i in ex]
        out[kind] = ([float(x) for x in p], rows, examples)
    return cnn.pack(params), hist, split, int(tr.sum()), market, out


def _report(rows, p, split):
    te = [(r, q) for r, q in zip(rows, p) if r["t"] >= split]
    lab = [(r, q) for r, q in te if r["y"] is not None]
    acc = round(sum((q >= 0.5) == (r["y"] == 1) for r, q in lab) / len(lab) * 100, 1) if lab else 0
    up = sum(r["y"] for r, _ in lab)
    base = round(max(up, len(lab) - up) / len(lab) * 100, 1) if lab else 0
    trd = [(r, not _block(q, r["dir"])) for r, q in te if r["r"] is not None]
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
    return {"acc_test": acc, "base_test": base, "n_test_labeled": len(lab), "n_test_trades": len(trd),
            "n_checked": sum(1 for r, q in te if r["r"] is not None and abs(q - 0.5) > CONF - 0.5),
            "without": m(allv), "with": k(allv), "delta_all": round(k(allv)["total_r"] - m(allv)["total_r"], 2),
            "delta_selected": round(k(sel)["total_r"] - m(sel)["total_r"], 2), "pairs": pairs, "confirm": confirm, "per_pair": per}


async def train(kind=None, trigger="manual"):
    """Trains one shared market model and writes a report per kind (main strategies / breakouts)."""
    if _state["running"]:
        return None
    _state.update(running=True, kind="all", stage="сбор сделок")
    try:
        import breakout as bo
        samples = {k: await _samples(k) for k in KINDS}
        syms = sorted(set((await bo.config())["symbols"]) | {s["symbol"] for v in samples.values() for s in v})
        _state["stage"] = f"свечи ({len(syms)} инструментов)"
        data = await _candles(syms)
        _state["stage"] = f"снимки каждой {STEP}-й свечи H4 и обучение сети (10–20 мин)"
        with ProcessPoolExecutor(max_workers=1) as pool:
            res = await asyncio.get_running_loop().run_in_executor(pool, _job, samples, data)
        if not res:
            return None
        params, hist, split, n_train, market, out = res
        at = now_iso()
        for k, (p, rows, examples) in out.items():
            doc = {"id": new_id(), "kind": k, "at": at, "trigger": trigger, "n": len(rows), "n_train": n_train, "market": market, "conf": CONF,
                   "split_t": split, "hist": hist, "examples": examples, "params": params, **_report(rows, p, split)}
            await db.vision_models.insert_one(dict(doc))
            _models[k] = (doc["id"], cnn.unpack(params))
            if k == "bo":
                _state["stage"] = "разметка пробоев"
                await _tag_bo(rows, p, doc["id"], split)
            cfg = await config(k)
            if cfg["on"] and trigger == "cron":
                await set_config(k, pairs=doc["pairs"])
        return True
    except Exception:  # noqa: BLE001
        log.exception("vision train failed")
        return None
    finally:
        _state.update(running=False, kind=None, stage="")


async def _tag_bo(rows, p, mid, split):
    for r, q in zip(rows, p):
        await db.breakouts.update_one({"id": r["id"]}, {"$set": {"vision": _tag(q, r["dir"], mid, r["t"], r["t"] >= split)}})


def _block(q, d):
    return abs(q - 0.5) > CONF - 0.5 and (q >= 0.5) != (d == 1)


def _tag(q, d, mid, t, oos=True):
    return {"p": round(float(q), 3), "agree": bool((q >= 0.5) == (d == 1)), "confident": bool(abs(q - 0.5) > CONF - 0.5),
            "block": bool(_block(q, d)), "model": mid, "t": t, "oos": oos}


def png(img):
    from PIL import Image
    pal = {-2: (239, 68, 68), -1: (127, 50, 50), 0: (14, 14, 14), 1: (40, 110, 80), 2: (16, 185, 129)}
    rgb = np.zeros((cnn.H, cnn.W * 2 + 4, 3), np.uint8)
    rgb[:, cnn.W: cnn.W + 4] = (60, 60, 60)
    for v, c in pal.items():
        rgb[:, : cnn.W][img[0] == v] = c
        rgb[:, cnn.W + 4:][img[1] == v] = c
    buf = io.BytesIO()
    Image.fromarray(rgb).resize(((cnn.W * 2 + 4) * 6, cnn.H * 6), Image.NEAREST).save(buf, "PNG")
    return buf.getvalue()


def snap_png(h4, w, t):
    k = _k(h4, t)
    img = cnn.snapshot(h4, w, k) if k >= 0 else None
    return png(img) if img is not None else None


def text(v):
    if not v:
        return ""
    head = f"🧠 Фото-модель: {'↑ рост' if v['p'] >= 0.5 else '↓ падение'} {round(max(v['p'], 1 - v['p']) * 100)}%"
    if not v["confident"]:
        return head + f" · уверенность ≤{round(CONF * 100)}% — не учитывается"
    return head + (" · ✅ совпадает со сделкой" if v["agree"] else " · ⚠️ против сделки")


async def model(kind):
    if kind not in _models:
        doc = await db.vision_models.find_one({"kind": kind}, {"_id": 0, "id": 1, "params": 1}, sort=[("at", -1)])
        _models[kind] = (doc["id"], cnn.unpack(doc["params"])) if doc else (None, None)
    return _models[kind]


async def predict_at(kind, h4, w, t):
    mid, prm = await model(kind)
    k = _k(h4, t)
    img = cnn.snapshot(h4, w, k) if mid and k >= 0 else None
    if img is None:
        return None, None
    return mid, float(cnn.predict(prm, img[None])[0])


async def tag_event(ev, h4, w):
    z, tr = ev.get("fvg"), ev.get("trade") or {}
    if not z or not tr.get("direction"):
        return
    v = ev.get("vision") or {}
    mid, _ = await model("bo")
    if not mid or (v.get("model") == mid and v.get("t") == z["confirmed_t"]):
        return
    mid, q = await predict_at("bo", h4, w, z["confirmed_t"])
    if q is not None:
        ev["vision"] = _tag(q, 1 if tr["direction"] == "long" else -1, mid, z["confirmed_t"])


async def check_main(sym, setup_ms, direction):
    """(allowed, info) for a live main-strategy setup."""
    cfg = await config("main")
    try:
        h4, _ = await get_candles(sym, "H4", 200)
        w, _ = await get_candles(sym, "W", 60)
    except Exception:  # noqa: BLE001
        return True, None
    mid, q = await predict_at("main", h4, w, int(setup_ms) // 1000)
    if q is None:
        return True, None
    info = _tag(q, 1 if direction == "long" else -1, mid, int(setup_ms) // 1000)
    return not (cfg["on"] and sym in cfg["pairs"] and info["block"]), info


async def snap_for(sym, t):
    try:
        h4, _ = await get_candles(sym, "H4", 200)
        w, _ = await get_candles(sym, "W", 60)
    except Exception:  # noqa: BLE001
        return None
    return await asyncio.to_thread(snap_png, h4, w, t)


async def config(kind):
    if kind == "main":
        s = await get_settings()
        return {"on": False, "pairs": [], **(s.get("vision_main") or {})}
    import breakout as bo
    import bo_analysis as boa
    f = boa.filters(await bo.config())
    return {"on": bool(f.get("vision_only")), "pairs": f.get("vision_pairs") or []}


async def set_config(kind, on=None, pairs=None):
    cur = await config(kind)
    if on and pairs is None and not cur["pairs"]:
        last = await db.vision_models.find_one({"kind": kind}, {"pairs": 1}, sort=[("at", -1)])
        pairs = (last or {}).get("pairs") or []
    new = {**cur, **({"on": on} if on is not None else {}), **({"pairs": pairs} if pairs is not None else {})}
    if kind == "main":
        await save_settings({"vision_main": new})
    else:
        import breakout as bo
        import bo_analysis as boa
        f = boa.filters(await bo.config())
        await bo.save_config({"filters": {**f, "vision_only": new["on"], "vision_pairs": new["pairs"]}},
                             reason=f"фото-фильтр: {'вкл' if new['on'] else 'выкл'} · пар {len(new['pairs'])}")
    return new


async def state():
    out = {"status": dict(_state), "kinds": KINDS}
    for k in KINDS:
        out[k] = {"config": await config(k), "model": await db.vision_models.find_one(
            {"kind": k}, {"_id": 0, "params": 0, "examples.img": 0}, sort=[("at", -1)])}
    return out


async def example_png(kind, i):
    doc = await db.vision_models.find_one({"kind": kind}, {"examples": 1}, sort=[("at", -1)])
    ex = (doc or {}).get("examples") or []
    if not 0 <= i < len(ex):
        return None
    return png(np.frombuffer(ex[i]["img"], np.int8).reshape(2, cnn.H, cnn.W))
