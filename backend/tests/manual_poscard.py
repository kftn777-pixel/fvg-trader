"""Manual end-to-end check of the Telegram position cards on the test user (nothing is sent: Telegram is stubbed).
Creates a fake open MT5 position, builds the card, runs every button and the reversal, then removes everything it created."""
import asyncio
import time
from datetime import datetime, timedelta, timezone

import autotrade as at
import poscard
import posodds
import telegram_client as tg
import tenant
import trades
from candles import get_candles
from core import db, new_id, now_iso

SENT = []
OID = "pctest0001"


async def _send(chat, text, reply_to=None, markup=None):
    SENT.append(("send", text, markup))
    return 777


async def _edit(chat, mid, text, markup=None):
    SENT.append(("edit", text, markup))


async def _ans(cb_id, text):
    SENT.append(("answer", text, None))


async def _chat():
    return 123


def _done_cmds():
    return db.ea_commands.update_many({"oid": OID, "status": "new"}, {"$set": {"status": "done"}})


async def main():
    tg.send_text, tg.edit_text, tg.answer_callback, trades._chat = _send, _edit, _ans, _chat
    u = await db.raw.users.find_one({"email": "trader.test1@example.com"}, {"_id": 0, "password_hash": 0})
    with tenant.as_user(u):
        old_ea = await db.ea_state.find_one({"_id": "ea"})
        old_at = await at.config()
        tid = new_id()
        try:
            await posodds._run()
            h4 = sorted((await get_candles("EURUSD", "H4", 300))[0], key=lambda b: b["t"])
            a = sum(b["h"] - b["l"] for b in h4[-15:]) / 15
            price = h4[-1]["c"]
            entry, sl, tp = round(price - 0.4 * a, 5), round(price - 1.4 * a, 5), round(price + 1.6 * a, 5)
            await db.trades.insert_one({"id": tid, "symbol": "EURUSD", "strategy": "S2", "direction": "long", "entry": entry, "sl": sl, "tp": tp, "source": "live",
                                        "status": "open", "setup_bar": h4[-6]["t"] * 1000, "setup_time": now_iso(), "created_at": now_iso(), "events": []})
            filled = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
            await db.ea_orders.insert_one({"id": new_id(), "oid": OID, "source": "main", "ref": tid, "app_symbol": "EURUSD", "symbol": "EURUSD", "name": "EURUSD",
                                           "direction": "long", "type": "limit", "entry": entry, "sl": sl, "tp": tp, "digits": 5, "status": "filled", "lots": 0.6,
                                           "fill_price": entry, "float_pnl": 24.0, "kind": "S2", "created_at": filled,
                                           "events": [{"at": filled, "status": "filled", "note": "test"}]})
            await db.ea_state.update_one({"_id": "ea"}, {"$set": {"ver": 10}}, upsert=True)
            o = await db.ea_orders.find_one({"oid": OID}, {"_id": 0})
            c = await poscard.build(o)
            print(poscard.text(c))
            kb = poscard.keyboard(c, "https://example.com")
            print([[b["text"] for b in r] for r in kb["inline_keyboard"]])
            assert c["odds"] and c["odds"].get("p_tp") is not None, c["odds"]
            await poscard.tick_user(force=True)
            assert any(k == "send" for k, _, _ in SENT), SENT
            print("card sent ok, alerts:", [t[:80] for k, t, _ in SENT if k == "send"][1:])
            o = await db.ea_orders.find_one({"oid": OID}, {"_id": 0})
            assert o["pc"]["msg"]["id"] == 777

            msg, c = await poscard.act(OID, "early_on")
            o = await db.ea_orders.find_one({"oid": OID}, {"_id": 0})
            cmds = [x["action"] for x in await db.ea_commands.find({"oid": OID}).to_list(20)]
            print("early_on:", msg, o["grid_levels"], o["grid_cum"], cmds)
            assert o["grid"] and len(o["grid_levels"]) == len(c["early_px"]) - 1 and o["pc"]["early"] is True and cmds[-1].startswith("tp:")
            line = at.grid_line(o, 10)
            print("GRID2 line:", line)
            await _done_cmds()
            msg, c = await poscard.act(OID, "early_off")
            o = await db.ea_orders.find_one({"oid": OID}, {"_id": 0})
            print("early_off:", msg, o.get("grid"), o.get("tp"), o["pc"]["early"])
            assert o["pc"]["early"] is False and abs(o["tp"] - tp) < 1e-9
            await _done_cmds()
            if c["cancel_px"]:
                msg, c = await poscard.act(OID, "cancel_on")
                print("cancel_on:", msg)
                await _done_cmds()
                await at._cmd_done((await db.ea_commands.find_one({"oid": OID, "action": {"$regex": "^sl:"}}, sort=[("at", -1)]))["id"], f"sl ok {c['cancel_px']}")
                msg, c = await poscard.act(OID, "cancel_off")
                print("cancel_off:", msg, [x["action"] for x in await db.ea_commands.find({"oid": OID}).to_list(20)][-1])
                await _done_cmds()
            else:
                print("no cancel point for this group")
            msg, c = await poscard.act(OID, "lock")
            print("lock:", msg)
            await _done_cmds()
            SENT.clear()
            await poscard.on_callback({"id": "cb1", "data": f"p:lock:{OID}"})
            print("callback answer:", [t for k, t, _ in SENT if k == "answer"])
            await db.ea_orders.update_one({"oid": OID}, {"$set": {"pc.rev": {"dir": "short", "entry": price, "sl": round(price + a, 5), "tp": round(price - 2 * a, 5),
                                                                             "rr": 2.0, "bar": int(time.time()) - 3600, "k": 2.4, "at": now_iso()}}})
            msg, c = await poscard.act(OID, "rev_ask")
            assert c["state"]["rev_ask"] is True
            print("rev_ask keyboard:", [[b["text"] for b in r] for r in poscard.keyboard(c, "https://x")["inline_keyboard"]])
            try:
                await poscard.act(OID, "rev")
                print("rev with autotrade off: no error?!")
            except poscard.px.ActError as e:
                print("rev with autotrade off ->", e)
            await at.save({"enabled": True})
            msg, c = await poscard.act(OID, "rev")
            new = await db.ea_orders.find_one({"oid": {"$ne": OID}, "ref": {"$ne": tid}, "status": "queued", "direction": "short"}, sort=[("created_at", -1)])
            print("rev:", msg, "| new order:", new and (new["direction"], new["type"], new["entry"], new["sl"], new["tp"], new["after"]),
                  "| close cmd:", [x["action"] for x in await db.ea_commands.find({"oid": OID, "status": "new"}).to_list(5)])
            assert new and new["after"] == [OID]
            await db.ea_orders.update_one({"oid": OID}, {"$set": {"status": "closed", "r": 0.4, "profit": 24.0}})
            SENT.clear()
            await poscard._finals()
            print("final:", [(k, t[-60:]) for k, t, _ in SENT])
            print("ALL OK")
        finally:
            rev = await db.trades.find({"reverse_of": OID}, {"id": 1}).to_list(5)
            await db.ea_orders.delete_many({"$or": [{"oid": OID}, {"ref": {"$in": [r["id"] for r in rev]}}]})
            await db.trades.delete_many({"id": {"$in": [tid] + [r["id"] for r in rev]}})
            await db.ea_commands.delete_many({"oid": OID})
            if old_ea:
                await db.ea_state.replace_one({"_id": "ea"}, old_ea)
            await at.save({"enabled": old_at["enabled"]})


asyncio.run(main())
