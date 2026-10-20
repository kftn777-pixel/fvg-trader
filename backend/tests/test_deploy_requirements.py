# Regression: deploy-safe requirements (torch via direct CPU wheel URLs) + vision endpoints still work
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
REQ = "/app/backend/requirements.txt"


def _lines():
    with open(REQ) as f:
        return [l.strip() for l in f if l.strip()]


# Requirements file structure
def test_no_index_url_lines():
    assert not any(re.match(r"^-{1,2}(extra-)?index-url", l, re.I) or l.startswith("-i ") for l in _lines())


def test_torch_direct_urls_with_markers():
    lines = _lines()
    for pkg, ver in (("torch", "2.14.1"), ("torchvision", "0.29.1")):
        for arch in ("x86_64", "aarch64"):
            exp = (f'{pkg} @ https://download.pytorch.org/whl/cpu/{pkg}-{ver}%2Bcpu-cp311-cp311-'
                   f'manylinux_2_28_{arch}.whl ; platform_machine == "{arch}"')
            assert exp in lines, exp
    assert not any(re.match(r"^torch(vision)?==", l) for l in lines)


@pytest.mark.parametrize("pkg,ver", [("torch", "2.14.1"), ("torchvision", "0.29.1")])
def test_x86_wheel_reachable(pkg, ver):
    url = f"https://download.pytorch.org/whl/cpu/{pkg}-{ver}%2Bcpu-cp311-cp311-manylinux_2_28_x86_64.whl"
    r = requests.head(url, allow_redirects=True, timeout=30)
    assert r.status_code == 200
    assert int(r.headers.get("content-length", 0)) > 1_000_000


# Backend runtime
def test_api_health():
    r = requests.get(f"{BASE_URL}/api/health", timeout=20)
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_vision_state():
    r = requests.get(f"{BASE_URL}/api/vision/state", timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["arch"] == "resnet"
    assert d["main"]["levels"]["mode"] == "mark"


def test_vision_example_png():
    r = requests.get(f"{BASE_URL}/api/vision/example/main/0", params={"arch": "resnet"}, timeout=60)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/png")
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"
