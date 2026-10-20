# Regression: deploy-safe requirements (no torch; ONNX Runtime inference) + vision endpoints still work
import os
import re
import subprocess
import sys
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
REQ = "/app/backend/requirements.txt"
VENV_PY = "/root/.venv/bin/python"


def _lines():
    with open(REQ) as f:
        return [l.strip() for l in f if l.strip()]


# Requirements file structure
def test_no_index_url_lines():
    assert not any(re.match(r"^-{1,2}(extra-)?index-url", l, re.I) or l.startswith("-i ") for l in _lines())


def test_no_torch_in_requirements():
    assert not any(re.match(r"^torch", l, re.I) for l in _lines())
    assert not any("pytorch.org" in l or "+cpu" in l for l in _lines())


def test_onnxruntime_pinned():
    assert "onnxruntime==1.31.0" in _lines()


# venv (what pip freeze would capture)
def test_venv_has_no_torch():
    out = subprocess.run([VENV_PY, "-m", "pip", "list", "--format=freeze"], capture_output=True, text=True, timeout=120).stdout
    names = {l.split("==")[0].lower() for l in out.splitlines()}
    assert "torch" not in names and "torchvision" not in names
    assert "onnxruntime" in names


# ONNX inference works without torch being importable/imported
def test_onnx_load_predict_no_torch():
    code = (
        "import sys; sys.path.insert(0,'/app/backend'); import vision_resnet as vr; from PIL import Image;"
        "mid, s = vr.load(); assert type(s).__name__=='InferenceSession', type(s);"
        "p = vr.predict_imgs(s, [Image.new('RGB',(224,224),(120,30,200))]*3); assert p.shape==(3,) and ((p>=0)&(p<=1)).all();"
        "assert 'torch' not in sys.modules; print('OK', mid, p.tolist())"
    )
    r = subprocess.run([VENV_PY, "-c", code], capture_output=True, text=True, timeout=120, cwd="/app/backend")
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("OK")


# Backend runtime
def test_health():
    assert requests.get(f"{BASE_URL}/api/health", timeout=20).status_code == 200


def test_vision_state():
    r = requests.get(f"{BASE_URL}/api/vision/state", timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["arch"] == "resnet"
    assert d["resnet_file"] is True
    assert d["resnet_trainable"] is True
    assert d["main"]["levels"]["mode"] == "mark"


def test_vision_example_png():
    r = requests.get(f"{BASE_URL}/api/vision/example/main/0", params={"arch": "resnet"}, timeout=60)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/png")
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
