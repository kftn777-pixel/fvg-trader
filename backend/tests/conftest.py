# Shared fixtures: DB snapshot/restore of autotrade state (user's working DB must be left untouched)
import os
import pytest
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")


@pytest.fixture(scope="session")
def mdb():
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def at_snapshot(mdb):
    """Snapshot ea_* collections + settings.autotrade; restore exactly afterwards."""
    snap = {c: list(mdb[c].find({})) for c in ("ea_orders", "ea_commands", "ea_state")}
    cfg = (mdb.settings.find_one({"_id": "main"}) or {}).get("autotrade")
    yield
    for c, docs in snap.items():
        mdb[c].delete_many({})
        if docs:
            mdb[c].insert_many(docs)
    mdb.settings.update_one({"_id": "main"}, {"$set": {"autotrade": cfg}})


@pytest.fixture(autouse=True)
def _no_telegram(monkeypatch):
    """In-process tests must never message the user's Telegram (executor/alerts call trades.notify)."""
    import trades

    async def quiet(text, reply_to=None, markup=None):
        return None
    if getattr(trades.notify, "__module__", "") == "trades":
        monkeypatch.setattr(trades, "notify", quiet)
