"""Tiny numpy CNN over H4/W snapshots with FVG & fractal zones: pretrained on market moves (+1 ATR before -1 ATR),
fine-tuned on trades (long-normalized) to predict TP before SL."""
from bisect import bisect_right
import numpy as np

H, W = 32, 64
C = 3
N_H4, N_W = 64, 32
HORIZON = 30
SCALE = 3.0


def _atr(c, n=14):
    tr = [max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])) for a, b in zip(c[:-1], c[1:])][-n:]
    return sum(tr) / len(tr) if tr else 0


def _rower(hi, lo):
    span = (hi - lo) or 1e-9
    return lambda p: min(H - 1, max(0, int(round((hi - p) / span * (H - 1)))))


def _candles(img, bars, px, row):
    off = W - len(bars) * px
    for i, b in enumerate(bars):
        s = 1 if b["c"] >= b["o"] else -1
        x = off + i * px
        img[row(b["h"]): row(b["l"]) + 1, x: x + px] = 2 * s
        b0, b1 = sorted((row(b["o"]), row(b["c"])))
        img[b0: b1 + 1, x: x + px] = 3 * s


def _zones(img, bars, px, row, frac=True):
    """Live FVG boxes (bull +1 / bear -1, until fully filled) and fractal lines (high +2 / low -2, until swept)."""
    n, off = len(bars), W - len(bars) * px
    rng = sum(b["h"] - b["l"] for b in bars) / n
    for i in range(2, n):
        a, b = bars[i - 2], bars[i]
        if b["l"] > a["h"] and b["l"] - a["h"] > 0.1 * rng:
            top, bot, s = b["l"], a["h"], 1
        elif b["h"] < a["l"] and a["l"] - b["h"] > 0.1 * rng:
            top, bot, s = a["l"], b["h"], -1
        else:
            continue
        end = next((j for j in range(i + 1, n) if (bars[j]["l"] <= bot if s > 0 else bars[j]["h"] >= top)), n)
        seg = img[row(top): row(bot) + 1, off + (i - 1) * px: off + end * px]
        seg[seg == 0] = s
    if not frac:
        return
    for i in range(2, n - 2):
        m = bars[i]
        for key, s, hit in (("h", 2, lambda x, p: x["h"] > p), ("l", -2, lambda x, p: x["l"] < p)):
            nb = [bars[j][key] for j in (i - 2, i - 1, i + 1, i + 2)]
            if (m[key] > max(nb)) if s > 0 else (m[key] < min(nb)):
                end = next((j for j in range(i + 3, n) if hit(bars[j], m[key])), n)
                img[row(m[key]), off + i * px: off + end * px] = s


def snapshot(h4, w, k, levels=None, d=1):
    """CxHxW int8: [H4 candles, W candles over W FVGs, H4 FVG/fractal zones + trade TP(+3)/SL(-3)].
    d=-1 mirrors the picture so every trade looks like a long."""
    if k < N_H4:
        return None
    t = h4[k]["t"]
    j = bisect_right(w, t + 14400 - 7 * 86400, key=lambda b: b["t"])
    wk = w[max(0, j - N_W): j]
    if len(wk) < N_W // 2:
        return None
    bars = h4[k - N_H4 + 1: k + 1]
    hi, lo = max(b["h"] for b in bars), min(b["l"] for b in bars)
    lv = [x for x in (levels or ()) if x and lo - 3 * (hi - lo) < x < hi + 3 * (hi - lo)]
    hi, lo = max([hi] + lv), min([lo] + lv)
    img = np.zeros((C, H, W), np.int8)
    row = _rower(hi, lo)
    _candles(img[0], bars, 1, row)
    _zones(img[2], bars, 1, row)
    roww = _rower(max(b["h"] for b in wk), min(b["l"] for b in wk))
    _zones(img[1], wk, W // N_W, roww, frac=False)
    _candles(img[1], wk, W // N_W, roww)
    if d == -1:
        img = np.ascontiguousarray(-img[:, ::-1, :])
    if levels and len(lv) == 2:
        for val, s in zip(levels, (3, -3)):
            r = row(val)
            img[2, H - 1 - r if d == -1 else r, :] = s
    return img


def label(h4, k):
    a = _atr(h4[max(0, k - 15): k + 1])
    if not a or k + 1 >= len(h4):
        return None
    c = h4[k]["c"]
    for b in h4[k + 1: k + 1 + HORIZON]:
        up, dn = b["h"] >= c + a, b["l"] <= c - a
        if up and dn:
            return None
        if up:
            return 1
        if dn:
            return 0
    return None


def _cols(x):
    n, c, h, w = x.shape
    s = x.strides
    v = np.lib.stride_tricks.as_strided(x, (n, h - 2, w - 2, c, 3, 3), (s[0], s[2], s[3], s[1], s[2], s[3]))
    return v.reshape(n, h - 2, w - 2, c * 9)


def _pool(x):
    n, c, h, w = x.shape
    x = x[:, :, : h // 2 * 2, : w // 2 * 2]
    r = x.reshape(n, c, h // 2, 2, w // 2, 2)
    m = r.max(axis=(3, 5))
    return m, (r == m[:, :, :, None, :, None]), (h, w)


def _unpool(dm, mask, hw):
    n, c, h2, w2 = dm.shape
    d = (mask * dm[:, :, :, None, :, None]).reshape(n, c, h2 * 2, w2 * 2)
    out = np.zeros((n, c) + hw, np.float32)
    out[:, :, : h2 * 2, : w2 * 2] = d
    return out


def init(seed=7):
    g = np.random.default_rng(seed)
    he = lambda fan, shape: (g.standard_normal(shape) * np.sqrt(2 / fan)).astype(np.float32)  # noqa: E731
    h1, w1 = (H - 2) // 2, (W - 2) // 2
    h2, w2 = (h1 - 2) // 2, (w1 - 2) // 2
    flat = 16 * h2 * w2
    return {"c1": he(C * 9, (C * 9, 8)), "b1": np.zeros(8, np.float32), "c2": he(72, (72, 16)), "b2": np.zeros(16, np.float32),
            "d1": he(flat, (flat, 32)), "e1": np.zeros(32, np.float32), "d2": he(32, (32, 1)) * 0.5, "e2": np.zeros(1, np.float32)}


def forward(p, x, cache=False):
    n = len(x)
    k1 = _cols(x)
    a1 = np.maximum(k1 @ p["c1"] + p["b1"], 0).transpose(0, 3, 1, 2)
    m1, mk1, hw1 = _pool(a1)
    m1 = np.ascontiguousarray(m1)
    k2 = _cols(m1)
    a2 = np.maximum(k2 @ p["c2"] + p["b2"], 0).transpose(0, 3, 1, 2)
    m2, mk2, hw2 = _pool(a2)
    f = m2.reshape(n, -1)
    h = np.maximum(f @ p["d1"] + p["e1"], 0)
    z = (h @ p["d2"] + p["e2"])[:, 0]
    y = 1 / (1 + np.exp(-np.clip(z, -30, 30)))
    if not cache:
        return y
    return y, (k1, a1, mk1, hw1, m1, k2, a2, mk2, hw2, m2, f, h)


def backward(p, y, t, c, l2, wt=None):
    k1, a1, mk1, hw1, m1, k2, a2, mk2, hw2, m2, f, h = c
    n = len(t)
    dz = ((y - t) * (1 if wt is None else wt) / n)[:, None].astype(np.float32)
    g = {"d2": h.T @ dz, "e2": dz.sum(0)}
    dh = (dz @ p["d2"].T) * (h > 0)
    g["d1"], g["e1"] = f.T @ dh, dh.sum(0)
    dm2 = (dh @ p["d1"].T).reshape(m2.shape)
    da2 = _unpool(dm2, mk2, hw2) * (a2 > 0)
    dz2 = da2.transpose(0, 2, 3, 1)
    g["c2"], g["b2"] = k2.reshape(-1, 72).T @ dz2.reshape(-1, 16), dz2.sum((0, 1, 2))
    dk2 = (dz2 @ p["c2"].T).reshape(dz2.shape[:3] + (8, 3, 3))
    dm1 = np.zeros(m1.shape, np.float32)
    ho, wo = dz2.shape[1], dz2.shape[2]
    for i in range(3):
        for j in range(3):
            dm1[:, :, i: i + ho, j: j + wo] += dk2[:, :, :, :, i, j].transpose(0, 3, 1, 2)
    da1 = _unpool(dm1, mk1, hw1) * (a1 > 0)
    dz1 = da1.transpose(0, 2, 3, 1)
    g["c1"], g["b1"] = k1.reshape(-1, k1.shape[-1]).T @ dz1.reshape(-1, 8), dz1.sum((0, 1, 2))
    for k in ("c1", "c2", "d1", "d2"):
        g[k] = g[k] + l2 * p[k]
    return g


def _x(imgs):
    return np.ascontiguousarray(imgs.astype(np.float32) / SCALE)


def predict(p, imgs, bs=256):
    return np.concatenate([forward(p, _x(imgs[i: i + bs])) for i in range(0, len(imgs), bs)]) if len(imgs) else np.zeros(0)


def _loss(p, x, y, cw=(1.0, 1.0)):
    q = np.clip(predict(p, x), 1e-6, 1 - 1e-6)
    return float(-np.mean(cw[1] * y * np.log(q) + cw[0] * (1 - y) * np.log(1 - q)))


def train(imgs, ys, idx, epochs=6, bs=128, lr=1e-3, l2=1e-4, seed=7, flip=True, p0=None, balance=False):
    """Adam on rows idx (time-ordered); early stopping on the last 15% of them. flip: random price mirror with inverted label.
    balance: class weights so p=0.5 means 'average odds' even for rare wins."""
    nv = max(1, int(len(idx) * 0.15))
    sel, xv, yv = idx[:-nv], imgs[idx[-nv:]], ys[idx[-nv:]].astype(np.float32)
    yt = ys.astype(np.float32)
    pos = float(yt[sel].mean()) if balance else 0.5
    cw = (0.5 / (1 - pos), 0.5 / pos) if 0 < pos < 1 else (1.0, 1.0)
    p = {k: v.copy() for k, v in p0.items()} if p0 else init(seed)
    m = {k: np.zeros_like(v) for k, v in p.items()}
    v2 = {k: np.zeros_like(v) for k, v in p.items()}
    g0 = np.random.default_rng(seed)
    best, best_p, step, hist = _loss(p, xv, yv, cw), {k: v.copy() for k, v in p.items()}, 0, []
    for ep in range(epochs):
        order = sel[g0.permutation(len(sel))]
        fl = g0.random(len(order)) < (0.5 if flip else 0)
        for i in range(0, len(order), bs):
            b = order[i: i + bs]
            xb, yb, f = _x(imgs[b]), yt[b], fl[i: i + bs]
            if f.any():
                xb[f] = -xb[f][:, :, ::-1, :]
                yb = np.where(f, 1 - yb, yb)
            y, c = forward(p, np.ascontiguousarray(xb), cache=True)
            g = backward(p, y, yb, c, l2, np.where(yb >= 0.5, cw[1], cw[0]))
            step += 1
            for k in p:
                m[k] = 0.9 * m[k] + 0.1 * g[k]
                v2[k] = 0.999 * v2[k] + 0.001 * g[k] ** 2
                p[k] -= (lr * (m[k] / (1 - 0.9 ** step)) / (np.sqrt(v2[k] / (1 - 0.999 ** step)) + 1e-8)).astype(np.float32)
        vl = _loss(p, xv, yv, cw)
        pv = predict(p, xv) >= 0.5
        ba = np.mean([np.mean(pv[yv == c] == c) for c in (0, 1) if (yv == c).any()])
        hist.append({"epoch": ep + 1, "val_loss": round(vl, 4), "val_acc": round(float(ba) * 100, 1)})
        if vl < best:
            best, best_p = vl, {k: v.copy() for k, v in p.items()}
    return best_p, hist


def pack(p):
    return {k: {"shape": list(v.shape), "data": v.astype(np.float32).tobytes()} for k, v in p.items()}


def unpack(d):
    return {k: np.frombuffer(v["data"], np.float32).reshape(v["shape"]).copy() for k, v in d.items()}
