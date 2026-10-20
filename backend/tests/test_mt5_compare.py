# MT5 report reconciliation: closed/open/pending/cancelled groups, outside-period counts (report id from /tmp/mt5id)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def rid():
    if not os.path.exists("/tmp/mt5id"):
        pytest.skip("no uploaded report")
    return open("/tmp/mt5id").read().strip()


def test_compare_groups(rid):
    r = requests.get(f"{API}/mt5/reports/{rid}/compare", timeout=60)
    assert r.status_code == 200, r.text
    c = r.json()
    assert len(c["period"]) == 2 and c["period"][0] < c["period"][1]
    assert c["period_from"] in ("report", "trades")
    assert c["closed"] == {"mt5": 8, "app": 3, "matched": c["closed"]["matched"]}
    assert set(c["groups"]) == {"open", "pending", "cancelled"} and c["groups"]["open"] == 1
    assert c["outside"]["before"] == 10 and c["outside"]["after"] == 0
    assert c["app"]["n"] == 3 if "n" in c["app"] else True
    assert all("group" in row["app"] for row in c["rows"] if row["app"])
    assert c["app_only"] == sum(1 for row in c["rows"] if row["match"] == "app_only" and row["app"]["group"] == "closed")


def test_compare_404():
    assert requests.get(f"{API}/mt5/reports/nonexistent/compare", timeout=30).status_code == 404
