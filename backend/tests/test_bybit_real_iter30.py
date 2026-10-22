# Iter30 in-process: real-account gate edge cases (legacy keys, real_ok reset, confirm in ACTIVE, app_exit/halt/switch cancel confirm,
# set_env cleanup, callbacks, oldest-first) + at_alerts per-executor logic. Bybit V5 is faked; Telegram notify is monkeypatched.
import asyncio
from datetime import datetime, timedelta, timezone
import pytest
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
import autotrade as at  # noqa: E402
import bybit_exec as bx  # noqa: E402
import at_alerts  # noqa: E402
from core import db, new_id, save_settings  # noqa: E402
from test_bybit_exec import fake, F  # noqa: E402  (shared fake Bybit)

LOOP = asyncio.new_event_loop()
SENT = []


def run(coro):
    return LOOP.run_until_complete(coro)


async def order(oid):
    return await db.ea_orders.find_one({"oid": oid}, {"_id": 0})


async def fake_notify(text, reply_to=None, markup=None):
    SENT.append((text, markup))
    return 555


@pytest.fixture(scope="module", autouse=True)
def sim(at_snapshot, mdb):
    import trades
    s = mdb.settings.find_one({"_id": "main"}) or {}
    had, val = "bybit" in s, s.get("bybit")
    orig, orig_n = bx.call, trades.notify
    bx.call, trades.notify = fake, fake_notify
    bx._spec.update(at=0, map={})
    for c in ("ea_orders", "ea_commands", "ea_state"):
        mdb[c].delete_many({})
    mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})
    run(at.save({"executor": "bybit", "enabled": True, "halted": False, "risk_pct": 0.5, "max_open": 5, "alerts": False, "one_per_pair": False}))
    yield
    bx.call, trades.notify = orig, orig_n
    if had:
        mdb.settings.update_one({"_id": "main"}, {"$set": {"bybit": val}})
    else:
        mdb.settings.update_one({"_id": "main"}, {"$unset": {"bybit": ""}})


def clear_orders():
    run(db.ea_orders.delete_many({}))
    F["pos"].clear()
    F["orders"].clear()


class TestKeys:
    def test_legacy_top_level_key_is_demo(self):
        run(save_settings({"bybit": {"env": "demo", "proxy": "http://u:p@1.2.3.4:8888", "key": "LEGACYKEY1234", "secret": "LS"}}))
        c = run(bx.config())
        assert c["key"] == "LEGACYKEY1234" and c["secret"] == "LS" and c["keys"]["demo"]["key"] == "LEGACYKEY1234"
        p = bx.public(c)
        assert p["key"] == "…1234" and p["has_secret"] is True and p["keys"]["real"] == {"key": "", "has_secret": False}
        assert "LS" not in str(p) and "secret" not in p

    def test_save_migrates_and_real_key_resets_real_ok(self):
        run(bx.save({"real_ok": True}))
        run(bx.save({"key": "DEMO2", "secret": "DS2"}))  # demo key change keeps real_ok
        assert run(bx.config())["real_ok"] is True
        run(bx.save({"key": "REALKEY9999", "secret": "RS", "key_env": "real"}))
        c = run(bx.config())
        assert c["real_ok"] is False and c["keys"]["real"]["key"] == "REALKEY9999" and c["key"] == "DEMO2"
        raw = run(db.settings.find_one({"_id": "main"}))["bybit"]
        assert "key" not in raw and "secret" not in raw and set(raw["keys"]) == {"demo", "real"}


class TestRealGate:
    def test_set_env_cancels_confirm_and_unsets_state(self):
        clear_orders()
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": "2026-01-01T00:00:00+00:00", "balance": 1, "equity": 1, "available": 1, "account": "x",
                                                                  "mode": "demo", "day": "d", "day_start": 1, "dd_halt": True, "margin_set": "cross",
                                                                  "margin_error": "", "error": "keep"}}, upsert=True))
        c = run(bx.set_env("real", " Реальный "))
        assert c["env"] == "real" and c["real_ok"] is False
        st = run(db.ea_state.find_one({"_id": "bybit"}, {"_id": 0}))
        assert set(st) == {"error"}, st

    def test_oldest_queued_gets_confirm(self):
        clear_orders()
        SENT.clear()
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        b = run(at._enqueue("main", new_id(), "EURUSD", "EURUSD", "long", "market", 1.1, 1.09, 1.12, 0, "auto"))
        # make b the OLDEST by created_at while a is inserted first
        run(db.ea_orders.update_one({"oid": b["oid"]}, {"$set": {"created_at": "2020-01-01T00:00:00+00:00"}}))
        run(bx.tick())
        sa, sb = run(order(a["oid"]))["status"], run(order(b["oid"]))["status"]
        assert (sa, sb) == ("queued", "confirm"), f"oldest order should be asked first, got a={sa} b={sb}"

    def test_confirm_counts_in_active_dedup_and_max_open(self):
        clear_orders()
        ref = new_id()
        a = run(at._enqueue("main", ref, "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "confirm"
        assert run(at._enqueue("main", ref, "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto")) is None
        run(at.save({"max_open": 1}))
        assert run(at._enqueue("main", new_id(), "EURUSD", "EURUSD", "long", "market", 1.1, 1.09, 1.12, 0, "auto")) is None
        run(at.save({"max_open": 5}))
        st = run(at.state())
        assert st["open"] == 1 and any(s["key"] == "demo" and s["label"] == "Реальный счёт: первый ордер подтверждён" and s["ok"] is False
                                       for s in st["checklist"])

    def test_confirm_unknown_or_not_confirm_none(self):
        assert run(bx.confirm("nope000000", True)) is None
        q = run(at._enqueue("main", new_id(), "AAPL", "AAPL", "long", "market", 230, 225, 240, 0, "auto"))
        assert run(bx.confirm(q["oid"], True)) is None and run(bx.config())["real_ok"] is False

    def test_app_exit_cancels_confirm(self):
        o = run(db.ea_orders.find_one({"status": "confirm"}, {"_id": 0}))
        run(at.app_exit(o["source"], o["ref"], "cancel", "лимитка истекла"))
        assert run(order(o["oid"]))["status"] == "cancelled" and run(db.ea_commands.count_documents({"oid": o["oid"]})) == 0

    def test_halt_cancels_confirm(self):
        clear_orders()
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "confirm"
        run(at.halt(True))
        assert run(order(a["oid"]))["status"] == "cancelled"
        run(at.halt(False))
        run(db.ea_commands.delete_many({}))

    def test_drop_confirm_on_executor_switch(self):
        clear_orders()
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "confirm"
        run(at.drop_confirm("bybit"))  # same executor -> untouched
        assert run(order(a["oid"]))["status"] == "confirm"
        run(at.drop_confirm("mt5"))
        assert run(order(a["oid"]))["status"] == "cancelled"

    def test_callback_already_handled_and_dispatch(self, monkeypatch):
        import telegram_client as tg
        import trades
        ans = []

        async def answer(cid, text, *a, **k):
            ans.append(text)

        async def edit(*a, **k):
            ans.append("edit")
        monkeypatch.setattr(tg, "answer_callback", answer)
        monkeypatch.setattr(tg, "edit_markup", edit)
        run(trades.handle_tg_update({"callback_query": {"id": "9", "data": "x:no:deadbeef00", "message": {"chat": {"id": 1}, "message_id": 2}}}))
        assert ans and ans[0] == "Ордер уже обработан"
        clear_orders()
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        ans.clear()
        run(trades.handle_tg_update({"callback_query": {"id": "10", "data": f"x:no:{a['oid']}", "message": {"chat": {"id": 1}, "message_id": 2}}}))
        assert run(order(a["oid"]))["status"] == "cancelled" and ans == ["Отклонено", "edit"] and run(bx.config())["real_ok"] is False

    def test_dd_halt_rejects_instead_of_asking(self):
        clear_orders()
        SENT.clear()
        run(at.save({"daily_loss_pct": 3.0}))
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"day": datetime.now(at.MSK).strftime("%Y-%m-%d"), "day_start": 20000}}))
        a = run(at._enqueue("main", new_id(), "XAUUSD", "XAUUSD", "long", "market", 2400, 2380, 2440, 0, "auto"))
        run(bx.tick())
        assert run(order(a["oid"]))["status"] == "rejected" and SENT == []
        run(db.ea_state.update_one({"_id": "bybit"}, {"$unset": {"day_start": ""}}))
        clear_orders()
        run(bx.set_env("demo"))


class TestAlertsExtra:
    def test_mt5_uses_ea_state_and_watch(self):
        run(at.save({"executor": "mt5", "enabled": False, "alerts": False}))
        run(db.ea_state.delete_one({"_id": "alerts"}))
        old = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        run(db.ea_state.update_one({"_id": "ea"}, {"$set": {"at": old}}, upsert=True))
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": old}}, upsert=True))
        assert run(at_alerts.messages())[0] == []  # disabled and no live mt5 orders
        run(at.save({"enabled": True}))
        out, upd, on = run(at_alerts.messages())
        assert len(out) == 1 and "советник MT5" in out[0] and "off_mt5" in upd and on is False

    def test_check_sends_once_only_when_enabled(self):
        SENT.clear()
        run(db.ea_state.delete_one({"_id": "alerts"}))
        run(at_alerts.check())  # alerts off: tracked, not sent
        assert SENT == [] and run(db.ea_state.find_one({"_id": "alerts"}))["off_mt5"]
        run(at.save({"alerts": True}))
        run(at_alerts.check())
        assert SENT == []  # incident already tracked -> nothing stale
        run(db.ea_state.update_one({"_id": "ea"}, {"$set": {"at": datetime.now(timezone.utc).isoformat()}}))
        run(at_alerts.check())
        assert len(SENT) == 1 and "связь восстановлена — советник MT5" in SENT[0][0]
        run(at_alerts.check())
        assert len(SENT) == 1

    def test_switch_clears_other_incident(self):
        run(db.ea_state.update_one({"_id": "alerts"}, {"$set": {"off_mt5": "2026-01-01T00:00:00+00:00"}}))
        run(at.save({"executor": "bybit", "alerts": False}))
        run(db.ea_state.update_one({"_id": "bybit"}, {"$set": {"at": datetime.now(timezone.utc).isoformat()}}))
        out, upd, _ = run(at_alerts.messages())
        assert out == [] and upd == {"off_mt5": None}
        run(db.ea_state.delete_one({"_id": "alerts"}))
