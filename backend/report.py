import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from core import STRATEGY_NAMES, db, get_settings
from trades import exposure, notify, fmt

MSK = ZoneInfo("Europe/Moscow")
log = logging.getLogger(__name__)


async def build_daily_report():
    s = await get_settings()
    now = datetime.now(MSK)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
    base = {"source": {"$ne": "backtest"}}
    active = await db.trades.find({**base, "status": {"$in": ["open", "pending"]}}, {"_id": 0}).sort("setup_time", 1).to_list(200)
    closed = await db.trades.find({**base, "status": "closed", "closed_time": {"$gte": day_start}}, {"_id": 0}).to_list(500)
    new_cnt = await db.trades.count_documents({**base, "setup_time": {"$gte": day_start}})
    skipped = await db.trades.count_documents({**base, "status": "skipped_risk", "setup_time": {"$gte": day_start}})
    exp = await exposure()
    total = round(sum(t["result_r"] for t in closed if t.get("result_r") is not None), 2)
    wins = sum(1 for t in closed if (t.get("result_r") or 0) > 0.05)
    be = sum(1 for t in closed if abs(t.get("result_r") or 0) <= 0.05)

    lines = [f"<b>📊 Сводка дня · {now:%d.%m.%Y}</b>", ""]
    lines.append(f"<b>Итог дня: {total:+.2f}R</b> · закрыто {len(closed)} (в плюс {wins}, в минус {len(closed) - wins - be}, БУ {be})")
    lines.append(f"Новых сигналов: {new_cnt} · пропущено по риску: {skipped}")
    if s["paused"]:
        lines.append("⛔ Аварийная пауза включена")
    for t in closed:
        if t.get("result_r") is None:
            if t.get("manual_r") is not None:
                lines.append(f"  ✋ {t['symbol']} {STRATEGY_NAMES.get(t['strategy'], t['strategy'])} {t['manual_r']:+.2f}R (вручную)")
            continue
        lines.append(f"  {'✓' if t['result_r'] > 0 else '✗'} {t['symbol']} {STRATEGY_NAMES.get(t['strategy'], t['strategy'])} {t['result_r']:+.2f}R")
    lines += ["", f"<b>Открытые сделки ({len(active)}):</b>"]
    if not active:
        lines.append("  нет")
    for t in active:
        st = "в позиции" if t["status"] == "open" else "лимит"
        be = " · БУ" if t.get("be") else ""
        lines.append(f"  {t['symbol']} {STRATEGY_NAMES.get(t['strategy'], t['strategy'])} {t['direction'].upper()} @ {fmt(t['entry'], t['symbol'])} · {st}{be}")
    lines += ["", f"<b>Риск по валютам (лимит {s['risk_limit_pct']}%):</b>"]
    if not exp:
        lines.append("  нет открытого риска")
    for cur, v in sorted(exp.items(), key=lambda x: -x[1]):
        bar = "█" * min(int(v / s["risk_limit_pct"] * 10), 10)
        lines.append(f"  <code>{cur} {bar:<10} {v}%</code>{' ⚠' if v >= s['risk_limit_pct'] else ''}")
    return "\n".join(lines), {"total_r": total, "closed": len(closed), "active": len(active), "exposure": exp}


async def send_daily_report(run_id=None):
    text, data = await build_daily_report()
    mid = await notify(text)
    await db.reports.update_one({"run_id": run_id or f"manual-{datetime.now(timezone.utc).isoformat()}"},
                                {"$set": {"sent_at": datetime.now(timezone.utc).isoformat(), "message_id": mid, **data}}, upsert=True)
    if run_id:
        import autotrade
        try:
            await autotrade.send_daily()
        except Exception:  # noqa: BLE001
            log.exception("autotrade daily summary failed")
    return text, mid
