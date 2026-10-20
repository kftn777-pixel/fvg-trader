"""ResNet-18 (ImageNet-pretrained) fine-tuned on detailed trade screenshots: P(TP before SL).
Training: PyTorch CPU from TORCH_DIR (preview only, kept out of requirements). Inference everywhere: ONNX Runtime."""
import json
import os
import sys
from pathlib import Path
import numpy as np

DIR = Path(__file__).parent / "models"
BASE = DIR / "resnet18_imagenet.pth"
OUT = DIR / "vision_resnet18.onnx"
META = DIR / "vision_resnet18.json"
TORCH_DIR = "/root/torchlib"
PROGRESS = Path("/tmp/vision_resnet_progress.json")
MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32), np.array([0.229, 0.224, 0.225], np.float32)
EPOCHS, BS = 3, 32
_net = None


def _torch():
    if TORCH_DIR not in sys.path:
        sys.path.insert(0, TORCH_DIR)
    import torch
    return torch


def trainable():
    try:
        _torch()
        return True
    except Exception:  # noqa: BLE001
        return False


def _build(pretrained=True):
    torch = _torch()
    from torchvision.models import resnet18
    m = resnet18(weights=None)
    if pretrained:
        m.load_state_dict(torch.load(BASE, map_location="cpu"))
    m.fc = torch.nn.Linear(512, 1)
    return m


def _array(imgs):
    a = (np.stack([np.asarray(i, np.float32) / 255 for i in imgs]) - MEAN) / STD
    return np.ascontiguousarray(a.transpose(0, 3, 1, 2), np.float32)


def _tensor(imgs):
    return _torch().from_numpy(_array(imgs))


def _progress(**kw):
    PROGRESS.write_text(json.dumps(kw, ensure_ascii=False))


def progress():
    try:
        return json.loads(PROGRESS.read_text())
    except Exception:  # noqa: BLE001
        return None


def predict_imgs(net, imgs, bs=64):
    if hasattr(net, "run"):
        return np.concatenate([1 / (1 + np.exp(-net.run(None, {"x": _array(imgs[i: i + bs])})[0][:, 0])) for i in range(0, len(imgs), bs)]) if imgs else np.zeros(0)
    torch = _torch()
    out = []
    net.eval()
    with torch.no_grad():
        for i in range(0, len(imgs), bs):
            out.append(torch.sigmoid(net(_tensor(imgs[i: i + bs]))[:, 0]).numpy())
    return np.concatenate(out) if out else np.zeros(0)


def train(render_fn, n, ys, tr_idx, seed=7):
    """render_fn(i) -> PIL image of sample i. Trains on tr_idx (time-ordered, last 15% = validation). Returns (net, hist)."""
    torch = _torch()
    torch.manual_seed(seed)
    torch.set_num_threads(os.cpu_count() or 2)
    net = _build()
    for name, p in net.named_parameters():
        p.requires_grad = not name.startswith(("conv1", "bn1", "layer1"))
    nv = max(1, int(len(tr_idx) * 0.15))
    fit, val = tr_idx[:-nv], tr_idx[-nv:]
    y = torch.tensor(ys, dtype=torch.float32)
    pos = float(y[fit].mean())
    lossf = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor((1 - pos) / max(pos, 1e-3)))
    opt = torch.optim.AdamW([{"params": [p for n_, p in net.named_parameters() if p.requires_grad and not n_.startswith("fc")], "lr": 2e-4},
                             {"params": net.fc.parameters(), "lr": 1e-3}], weight_decay=1e-4)
    vimgs = [render_fn(i) for i in val]
    rng = np.random.default_rng(seed)
    best, best_state, hist = 1e9, None, []
    steps = EPOCHS * ((len(fit) + BS - 1) // BS)
    done = 0
    for ep in range(EPOCHS):
        net.train()
        for m in net.modules():
            if isinstance(m, torch.nn.BatchNorm2d) and not any(p.requires_grad for p in m.parameters()):
                m.eval()
        order = fit[rng.permutation(len(fit))]
        for i in range(0, len(order), BS):
            b = order[i: i + BS]
            x = _tensor([render_fn(j) for j in b])
            loss = lossf(net(x)[:, 0], y[b])
            opt.zero_grad()
            loss.backward()
            opt.step()
            done += 1
            if done % 10 == 0:
                _progress(stage="обучение ResNet-18", epoch=ep + 1, epochs=EPOCHS, pct=round(done / steps * 100))
        pv = predict_imgs(net, vimgs)
        yv = ys[val]
        with torch.no_grad():
            vl = float(lossf(torch.logit(torch.tensor(np.clip(pv, 1e-6, 1 - 1e-6))), torch.tensor(yv, dtype=torch.float32)))
        ba = np.mean([np.mean((pv[yv == c] >= 0.5) == c) for c in (0, 1) if (yv == c).any()])
        hist.append({"epoch": ep + 1, "val_loss": round(vl, 4), "val_acc": round(float(ba) * 100, 1)})
        if vl < best:
            best, best_state = vl, {k: v.clone() for k, v in net.state_dict().items()}
    net.load_state_dict(best_state)
    return net, hist


def save(net, mid):
    torch = _torch()
    DIR.mkdir(exist_ok=True)
    net.eval()
    torch.onnx.export(net, torch.randn(1, 3, 224, 224), str(OUT), input_names=["x"], output_names=["y"],
                      dynamic_axes={"x": {0: "b"}, "y": {0: "b"}}, opset_version=17, dynamo=False)
    META.write_text(json.dumps({"id": mid}))


def load():
    """(model_id, onnx session) from disk, cached."""
    global _net
    if _net is None:
        if not OUT.exists():
            return None, None
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        _net = (json.loads(META.read_text())["id"], ort.InferenceSession(str(OUT), so, providers=["CPUExecutionProvider"]))
    return _net


def reset():
    global _net
    _net = None
