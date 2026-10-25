"""Autotrade Telegram alerts for the active executor (MT5 EA or Bybit API): daily stop hit, no connection > 5 min, connection restored.
One message per incident; state in ea_state._id='alerts'."""
import asyncio
import logging
from datetime import datetime, timezone
import autotrade as at
from core import db, now_iso

log = logging.getLogger(__name__)
OFFLINE = 300
NAME = {"mt5": "советник MT5", "bybit": "API Bybit"}


def _age(iso):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds() if iso else None


def _msk(iso):
    return datetime.fromisoformat(iso).astimezone(at.MSK).strftime("%d.%m %H:%M МСК")


def _money(x):
    return f"{x or 0:,.2f}".replace(",", " ")


async def _watch(c, ex):
    """Connection matters while autotrading is on or the executor still manages live orders."""
    own = {"bybit": True} if ex == "bybit" else {"bybit": {"$ne": True}}
    return c["enabled"] or bool(await db.ea_orders.count_documents({"status": {"$in": ["sent", "placed", "filled"]}, "foreign": {"$ne": True}, **own}))


async def messages():
    """Returns (texts, state patch, alerts enabled). Incidents are tracked even when alerts are off, so enabling them later sends nothing stale."""
    c = await at.config()
    ex = c["executor"]
    st = await db.ea_state.find_one({"_id": "bybit" if ex == "bybit" else "ea"}, {"_id": 0}) or {}
    al = await db.ea_state.find_one({"_id": "alerts"}, {"_id": 0}) or {}
    other = "mt5" if ex == "bybit" else "bybit"
    out, upd = [], ({f"off_{other}": None} if al.get(f"off_{other}") else {})
    name, age, key = NAME[ex], _age(st.get("at")), f"off_{ex}"
    if age is not None and age > OFFLINE and not al.get(key) and await _watch(c, ex):
        err = f"\nПоследняя ошибка: {st['error']}" if st.get("error") else ""
        where = "на Bybit" if ex == "bybit" else "у брокера"
        out.append(f"🔌 <b>Автоторговля: нет связи — {name}</b>\nПоследняя связь {int(age // 60)} мин назад ({_msk(st['at'])}).{err}\n"
                   f"Новые ордера не ставятся; открытые позиции защищены своими SL/TP {where}.")
        upd[key] = now_iso()
    elif al.get(key) and age is not None and age <= OFFLINE:
        out.append(f"✅ <b>Автоторговля: связь восстановлена — {name}</b>\nСвязи не было ≈{max(1, int(_age(al[key]) // 60) + OFFLINE // 60)} мин.")
        upd[key] = None
    day, dkey = datetime.now(at.MSK).strftime("%Y-%m-%d"), f"dd_{ex}"
    if st.get("dd_halt") and al.get(dkey) != day:
        start = f"баланс на начало дня {_money(st['day_start'])} · " if st.get("day_start") else ""
        out.append(f"🛑 <b>Дневной стоп {c['daily_loss_pct']}% достигнут — {name}</b>\n{start}средства {_money(st.get('equity'))} {st.get('currency', '')}\n"
                   "Новые входы заблокированы до завтра (МСК); открытые позиции остаются со своими SL/TP.")
        upd[dkey] = day
    return out, upd, c.get("alerts", True)


async def check():
    from trades import notify
    out, upd, on = await messages()
    for t in out if on else []:
        await notify(t)
    if upd:
        await db.ea_state.update_one({"_id": "alerts"}, {"$set": upd}, upsert=True)
    return out


async def loop():
    import tenant
    while True:
        try:
            await tenant.each(check)
        except Exception:  # noqa: BLE001
            log.exception("autotrade alerts failed")
        await asyncio.sleep(60)
