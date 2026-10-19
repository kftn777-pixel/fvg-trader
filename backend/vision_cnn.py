"""Tiny numpy CNN that sees two 'screenshots' before entry (H4 + W candles) and predicts whether price goes up
(+1 ATR before -1 ATR within 30 H4 bars). Used as an optional entry filter: enter only if trade direction agrees."""
import numpy as np

H, W = 40, 64
N_H4, N_W = 64, 32
HORIZON = 30


def _atr(c, n=14):
    tr = [max(b["h"] - b["l"], abs(b["h"] - a["c"]), abs(b["l"] - a["c"])) for a, b in zip(c[:-1], c[1:])][-n:]
    return sum(tr) / len(tr) if tr else 0


def _draw(bars, px):
    img = np.zeros((H, W), np.int8)
    hi, lo = max(b["h"] for b in bars), min(b["l"] for b in bars)
    span = (hi - lo) or 1e-9
    row = lambda p: int(round((hi - p) / span * (H - 1)))  # noqa: E731
    off = W - len(bars) * px
    for i, b in enumerate(bars):
        s = 1 if b["c"] >= b["o"] else -1
        r0, r1 = row(b["h"]), row(b["l"])
        b0, b1 = sorted((row(b["o"]), row(b["c"])))
        for x in range(off + i * px, off + i * px + px):
            img[r0: r1 + 1, x] = s
            img[b0: b1 + 1, x] = 2 * s
    return img


def snapshot(h4, w, k):
    """2xHxW int8 image of the last N_H4 H4 bars up to index k and last N_W weeks closed before that bar."""
    if k < N_H4:
        return None
    t = h4[k]["t"]
    wk = [b for b in w if b["t"] + 7 * 86400 <= t + 14400][-N_W:]
    if len(wk) < N_W // 2:
        return None
    return np.stack([_draw(h4[k - N_H4 + 1: k + 1], 1), _draw(wk, W // N_W)[:, :W]])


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
    return {"c1": he(18, (18, 8)), "b1": np.zeros(8, np.float32), "c2": he(72, (72, 16)), "b2": np.zeros(16, np.float32),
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


def backward(p, y, t, c, l2):
    k1, a1, mk1, hw1, m1, k2, a2, mk2, hw2, m2, f, h = c
    n = len(t)
    dz = ((y - t) / n)[:, None].astype(np.float32)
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
    g["c1"], g["b1"] = k1.reshape(-1, 18).T @ dz1.reshape(-1, 8), dz1.sum((0, 1, 2))
    for k in ("c1", "c2", "d1", "d2"):
        g[k] = g[k] + l2 * p[k]
    return g


def _x(imgs):
    return np.ascontiguousarray(imgs.astype(np.float32) / 2)


def augment(x, y):
    """Mirror price vertically: flipped image + inverted candle colours = opposite direction."""
    return np.concatenate([x, -x[:, :, ::-1, :]]), np.concatenate([y, 1 - y])


def predict(p, imgs, bs=256):
    return np.concatenate([forward(p, _x(imgs[i: i + bs])) for i in range(0, len(imgs), bs)]) if len(imgs) else np.zeros(0)


def _loss(p, x, y):
    q = np.clip(predict(p, x), 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)))


def train(imgs, ys, epochs=14, bs=64, lr=1e-3, l2=1e-4, seed=7, log=None, aug=True, idx=None):
    """Adam + early stopping on the last 15% (by time) of the training set (idx = time-ordered rows to use)."""
    idx = np.arange(len(imgs)) if idx is None else idx
    nv = max(1, int(len(idx) * 0.15))
    xv, yv = imgs[idx[-nv:]], ys[idx[-nv:]].astype(np.float32)
    if aug:
        xt, yt = augment(imgs[idx[:-nv]], ys[idx[:-nv]].astype(np.float32))
        sel = np.arange(len(xt))
    else:
        xt, yt, sel = imgs, ys.astype(np.float32), idx[:-nv]
    p = init(seed)
    m = {k: np.zeros_like(v) for k, v in p.items()}
    v2 = {k: np.zeros_like(v) for k, v in p.items()}
    g0 = np.random.default_rng(seed)
    best, best_p, step, hist = 1e9, {k: v.copy() for k, v in p.items()}, 0, []
    for ep in range(epochs):
        order = sel[g0.permutation(len(sel))]
        if not aug:
            flip = g0.random(len(order)) < 0.5
        for i in range(0, len(order), bs):
            b = order[i: i + bs]
            xb, yb = _x(xt[b]), yt[b]
            if not aug:
                f = flip[i: i + bs]
                xb[f] = -xb[f][:, :, ::-1, :]
                yb = np.where(f, 1 - yb, yb)
            y, c = forward(p, np.ascontiguousarray(xb), cache=True)
            g = backward(p, y, yb, c, l2)
            step += 1
            for k in p:
                m[k] = 0.9 * m[k] + 0.1 * g[k]
                v2[k] = 0.999 * v2[k] + 0.001 * g[k] ** 2
                p[k] -= (lr * (m[k] / (1 - 0.9 ** step)) / (np.sqrt(v2[k] / (1 - 0.999 ** step)) + 1e-8)).astype(np.float32)
        vl = _loss(p, xv, yv)
        acc = float(np.mean((predict(p, xv) >= 0.5) == (yv >= 0.5)))
        hist.append({"epoch": ep + 1, "val_loss": round(vl, 4), "val_acc": round(acc * 100, 1)})
        if log:
            log(ep + 1, epochs)
        if vl < best:
            best, best_p = vl, {k: v.copy() for k, v in p.items()}
    return best_p, hist


def pack(p):
    return {k: {"shape": list(v.shape), "data": v.astype(np.float32).tobytes()} for k, v in p.items()}


def unpack(d):
    return {k: np.frombuffer(v["data"], np.float32).reshape(v["shape"]).copy() for k, v in d.items()}
