# MT5 tester report upload/compare + H4 FVG threshold comparison API tests
import os
import pathlib
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
FIX = pathlib.Path(__file__).parent / "fixtures" / "mt5_sample.htm"


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def uploaded(s):
    created = []

    def up(**kw):
        with open(FIX, "rb") as fh:
            r = s.post(f"{BASE_URL}/mt5/reports", files={"file": ("TEST_mt5.htm", fh, "text/html")}, data=kw, timeout=60)
        if r.status_code == 200:
            created.append(r.json()["id"])
        return r
    yield up
    for rid in created:
        s.delete(f"{BASE_URL}/mt5/reports/{rid}")


# --- upload / parse ---
class TestMt5Upload:
    def test_upload_autodetect(self, uploaded):
        r = uploaded()
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["mt5_symbol"] == "EURGBP" and d["app_symbol"] == "EURGBP"
        assert d["trades"] == 8 and isinstance(d["id"], str)
        assert d["summary"]["n"] == 8
        assert "_id" not in d

    def test_upload_with_symbol(self, uploaded):
        r = uploaded(app_symbol="EURUSD")
        assert r.status_code == 200
        assert r.json()["app_symbol"] == "EURUSD"

    def test_upload_utf16(self, s):
        raw = FIX.read_bytes()
        try:
            txt = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8")
        except UnicodeDecodeError:
            pytest.skip("fixture not decodable")
        u16 = txt.encode("utf-16")
        r = s.post(f"{BASE_URL}/mt5/reports", files={"file": ("TEST_u16.htm", u16, "text/html")})
        assert r.status_code == 200, r.text
        assert r.json()["trades"] == 8
        s.delete(f"{BASE_URL}/mt5/reports/{r.json()['id']}")
        u8 = txt.encode("utf-8")
        r = s.post(f"{BASE_URL}/mt5/reports", files={"file": ("TEST_u8.htm", u8, "text/html")})
        assert r.status_code == 200, r.text
        assert r.json()["trades"] == 8
        s.delete(f"{BASE_URL}/mt5/reports/{r.json()['id']}")

    def test_upload_invalid(self, s):
        r = s.post(f"{BASE_URL}/mt5/reports", files={"file": ("TEST_bad.htm", b"<html><body>hello</body></html>", "text/html")})
        assert r.status_code == 400
        assert "сделок" in r.json()["detail"]

    def test_upload_binary_garbage(self, s):
        r = s.post(f"{BASE_URL}/mt5/reports", files={"file": ("TEST_bin.htm", os.urandom(2000), "text/html")})
        assert r.status_code == 400, r.text

    def test_upload_ru_headers(self, s):
        html = """<html><body><table>
<tr><td>Ордера</td></tr>
<tr><td>Время открытия</td><td>Ордер</td><td>Символ</td><td>Тип</td><td>Объем</td><td>Цена</td><td>S / L</td><td>T / P</td><td>Время</td><td>Состояние</td><td>Комментарий</td></tr>
<tr><td>2024.01.02 10:00:00</td><td>2</td><td>EURGBP</td><td>buy</td><td>0.1</td><td>0.86000</td><td>0.85800</td><td>0.86400</td><td>2024.01.02 10:00:00</td><td>filled</td><td></td></tr>
<tr><td>Сделки</td></tr>
<tr><td>Время</td><td>Сделка</td><td>Символ</td><td>Тип</td><td>Направление</td><td>Объем</td><td>Цена</td><td>Ордер</td><td>Комиссия</td><td>Своп</td><td>Прибыль</td><td>Баланс</td><td>Комментарий</td></tr>
<tr><td>2024.01.02 10:00:00</td><td>2</td><td>EURGBP</td><td>buy</td><td>in</td><td>0.1</td><td>0.86000</td><td>2</td><td>0</td><td>0</td><td>0</td><td>10000</td><td></td></tr>
<tr><td>2024.01.03 10:00:00</td><td>3</td><td>EURGBP</td><td>sell</td><td>out</td><td>0.1</td><td>0.86400</td><td>3</td><td>0</td><td>0</td><td>40</td><td>10040</td><td>tp</td></tr>
</table></body></html>"""
        r = s.post(f"{BASE_URL}/mt5/reports", files={"file": ("TEST_ru.htm", html.encode("utf-8"), "text/html")})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["trades"] == 1 and d["summary"]["total_r"] == 2.0
        s.delete(f"{BASE_URL}/mt5/reports/{d['id']}")


# --- list / compare / remap / delete ---
class TestMt5Crud:
    def test_list_no_trades(self, s, uploaded):
        rid = uploaded().json()["id"]
        r = s.get(f"{BASE_URL}/mt5/reports")
        assert r.status_code == 200
        it = next(x for x in r.json() if x["id"] == rid)
        assert "trades" not in it and "_id" not in it

    def test_compare(self, s, uploaded):
        rid = uploaded().json()["id"]
        r = s.get(f"{BASE_URL}/mt5/reports/{rid}/compare")
        assert r.status_code == 200, r.text
        c = r.json()
        for k in ("matched", "mt5_only", "app_only", "same_outcome", "match_rate", "mt5", "app", "rows", "report"):
            assert k in c
        assert c["matched"] + c["mt5_only"] == 8
        assert len(c["rows"]) == 8 + c["app_only"]
        assert c["mt5"]["n"] == 8
        for row in c["rows"]:
            assert row["match"] in ("both", "mt5_only", "app_only")
            if row["match"] == "both":
                assert "offset_h" in row and abs(row["offset_h"]) <= 10
        print("compare:", c["matched"], c["mt5_only"], c["app_only"], c["same_outcome"], c["match_rate"],
              [r.get("offset_h") for r in c["rows"]])

    def test_compare_404(self, s):
        assert s.get(f"{BASE_URL}/mt5/reports/nope/compare").status_code == 404

    def test_remap(self, s, uploaded):
        rid = uploaded().json()["id"]
        r = s.patch(f"{BASE_URL}/mt5/reports/{rid}", params={"app_symbol": "GBPUSD"})
        assert r.status_code == 200
        c = s.get(f"{BASE_URL}/mt5/reports/{rid}/compare").json()
        assert c["report"]["app_symbol"] == "GBPUSD"
        assert s.patch(f"{BASE_URL}/mt5/reports/nope", params={"app_symbol": "X"}).status_code == 404

    def test_delete(self, s, uploaded):
        rid = uploaded().json()["id"]
        assert s.delete(f"{BASE_URL}/mt5/reports/{rid}").status_code == 200
        assert s.get(f"{BASE_URL}/mt5/reports/{rid}/compare").status_code == 404
        assert all(x["id"] != rid for x in s.get(f"{BASE_URL}/mt5/reports").json())


# --- thresholds ---
class TestThresholds:
    def test_get(self, s):
        r = s.get(f"{BASE_URL}/breakouts/thresholds")
        assert r.status_code == 200
        d = r.json()
        assert [x["mult"] for x in d["rows"]] == [0, 0.1, 0.2, 0.3, 0.5]
        for x in d["rows"]:
            for k in ("events", "fvg", "all", "active", "active_test"):
                assert k in x
            assert x["fvg"] <= x["events"]
        assert "current" in d and "muted" in d and "bars" in d and "_id" not in d
        fv = [x["fvg"] for x in d["rows"]]
        assert fv == sorted(fv, reverse=True), "fvg count should not grow with threshold"


# --- config fvg_min_atr validation + EA ---
class TestFvgConfig:
    def test_validation_and_ea(self, s):
        orig = s.get(f"{BASE_URL}/breakouts/config").json()["fvg_min_atr"]
        try:
            assert s.put(f"{BASE_URL}/breakouts/config", json={"fvg_min_atr": -0.1}).status_code == 422
            assert s.put(f"{BASE_URL}/breakouts/config", json={"fvg_min_atr": 2.5}).status_code == 422
            r = s.put(f"{BASE_URL}/breakouts/config", json={"fvg_min_atr": 0.2})
            assert r.status_code == 200 and r.json()["fvg_min_atr"] == 0.2
            assert s.get(f"{BASE_URL}/breakouts/config").json()["fvg_min_atr"] == 0.2
            ea = s.get(f"{BASE_URL}/breakouts/mt5").text
            line = next(l for l in ea.splitlines() if "InpFvgMinAtr" in l and "input" in l)
            assert "0.20" in line, line
        finally:
            s.put(f"{BASE_URL}/breakouts/config", json={"fvg_min_atr": 0.3})
        assert s.get(f"{BASE_URL}/breakouts/config").json()["fvg_min_atr"] == 0.3
        ea = s.get(f"{BASE_URL}/breakouts/mt5").text
        assert "= 0.30;" in next(l for l in ea.splitlines() if "InpFvgMinAtr" in l and "input" in l)
        assert orig == 0.3
