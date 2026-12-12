"""«Результаты → MT5 и ручные»: the MT5 account's real trades (profit, R, close reason, pairs, strategies, hours, execution vs the journal),
hand closes vs what the signal would have done on its own (stop / take / breakeven replay on H4 after the close), signals skipped by the
risk limits with their journal result, and rule-based advice ranked by the gain it names (R and account money)."""
import logging
import time
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException

import tenant
from core import db, get_settings, now_iso
from stats import metrics
from tenant import PerUser

log = logging.getLogger("mt5review")
MSK = ZoneInfo("Europe/Moscow")
WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
REASON_RU = {"tp": "тейк", "sl": "стоп", "manual": "вручную", "so": "стоп-аут", "expert": "командой приложения", "": "без отчёта"}
SKIP_RU = {"max_open": "лимит открытых сделок", "margin_guard": "защита маржи", "pair_busy": "по паре уже есть сделка",
           "not_at_broker": "нет символа у брокера", "disabled": "автоторговля выключена", "halted": "«Стоп всё»", "source_off": "источник выключен"}
RISK_SKIPS = ("max_open", "margin_guard", "pair_busy")
MIN_N, TTL, MAX_BARS = 5, 600, 2000
_mem = PerUser({"at": 0, "d": None})


def _ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() if iso else None


def _msk(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(MSK)


def _row(key, xs):
    m = metrics([x["r"] for x in xs if x["r"] is not None])
    return {"key": key, "n": len(xs), "profit": round(sum(x["profit"] for x in xs), 2), "r": m["total_r"], "winrate": m["winrate"],
            "avg_r": m["expectancy"], "pf": m["pf"]}


def _group(xs, f, order=None):
    g = defaultdict(list)
    for x in xs:
        g[f(x)].append(x)
    rows = [_row(k, v) for k, v in g.items()]
    return sorted(rows, key=(lambda r: order.index(r["key"]) if r["key"] in order else 99) if order else (lambda r: r["profit"]))


def _entered(o):
    ev = next((e["at"] for e in o.get("events") or [] if e.get("status") == "filled"), None)
    return ev or o.get("sent_at") and datetime.fromtimestamp(o["sent_at"], timezone.utc).isoformat() or o["created_at"]


async def _broker():
    """Closed MT5 positions of app signals (Bybit and foreign positions excluded)."""
    out = []
    q = {"status": "closed", "bybit": {"$ne": True}, "foreign": {"$ne": True}, "source": {"$in": ["main", "bo"]}}
    async for o in db.ea_orders.find(q, {"_id": 0}):
        out.append({"oid": o["oid"], "ref": o.get("ref"), "source": o["source"], "symbol": o.get("symbol") or o.get("app_symbol"), "app_symbol": o.get("app_symbol"),
                    "strategy": o.get("kind") or ("BO" if o["source"] == "bo" else "—"), "direction": o.get("direction"), "profit": float(o.get("profit") or 0),
                    "r": o.get("r"), "reason": o.get("close_reason") or "", "entered": _entered(o), "closed": o.get("closed_at") or o["created_at"],
                    "entry": o.get("entry"), "fill": o.get("fill_price"), "sl": o.get("sl")})
    return sorted(out, key=lambda x: x["closed"])


def _slip(x):
    risk = abs((x["entry"] or 0) - (x["sl"] or 0))
    if not risk or not x["fill"] or not x["entry"]:
        return None
    return ((x["entry"] - x["fill"]) if x["direction"] == "long" else (x["fill"] - x["entry"])) / risk


def _replay(t, bars, ts, be_r):
    """What the signal would have done after the hand close: stop / take (both in one bar → stop) with the breakeven move; open → mark to market."""
    lg = t["direction"] == "long"
    e, tp = t["entry"], t["tp"]
    sl0 = t.get("sl_initial") or t["sl"]
    risk = abs(e - sl0)
    sl = t["sl"]
    j = bisect_right(ts, _ts(t["closed_time"]))
    if not risk or not bars:
        return None
    for b in bars[j:]:
        hi, lo = (b["h"], b["l"]) if lg else (-b["l"], -b["h"])
        s, p, en = (sl, tp, e) if lg else (-sl, -tp, -e)
        if lo <= s:
            r = (s - en) / risk
            return {"r": round(r, 2), "outcome": "be" if abs(r) < 0.05 else "sl", "t": b["t"]}
        if hi >= p:
            return {"r": round((p - en) / risk, 2), "outcome": "tp", "t": b["t"]}
        if be_r and hi - en >= be_r * risk and (sl - e) * (1 if lg else -1) < 0:
            sl = e
    last = bars[-1]["c"] if bars else None
    return last and {"r": round(((last - e) if lg else (e - last)) / risk, 2), "outcome": "open", "t": None}


async def _manual(be_r):
    """Journal trades closed by hand (in the app or in the terminal) with the auto replay; resolved replays are stored on the trade."""
    from candles import get_candles
    rows = await db.trades.find({"outcome": "manual", "status": "closed", "source": "live", "entry": {"$ne": None}, "tp": {"$ne": None},
                                 "closed_time": {"$ne": None}},
                                {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "entry": 1, "sl": 1, "sl_initial": 1, "tp": 1,
                                 "closed_time": 1, "manual_r": 1, "result_r": 1, "broker_close": 1, "auto_shadow": 1}).to_list(2000)
    by = defaultdict(list)
    for t in rows:
        if not (t.get("auto_shadow") or {}).get("outcome") in ("tp", "sl", "be"):
            by[t["symbol"]].append(t)
    for sym, ts_ in by.items():
        age = time.time() - min(_ts(t["closed_time"]) for t in ts_)
        try:
            bars, _ = await get_candles(sym, "H4", int(min(MAX_BARS, age / 14400 + 60)))
        except Exception as e:  # noqa: BLE001
            log.warning("mt5review candles %s: %s", sym, e)
            continue
        tsv = [b["t"] for b in bars]
        for t in ts_:
            sh = _replay(t, bars, tsv, be_r)
            if sh:
                t["auto_shadow"] = sh
                if sh["outcome"] != "open":
                    await db.trades.update_one({"id": t["id"]}, {"$set": {"auto_shadow": sh}})
    out = []
    for t in rows:
        sh = t.get("auto_shadow")
        r = t.get("manual_r") if t.get("manual_r") is not None else t.get("result_r")
        if r is None:
            continue
        out.append({"id": t["id"], "symbol": t["symbol"].split(":")[-1], "strategy": t.get("strategy") or "—", "direction": t["direction"],
                    "closed": t["closed_time"], "manual_r": round(r, 2), "auto_r": sh and sh["r"], "auto": sh and sh["outcome"],
                    "where": "MT5" if t.get("broker_close") else "приложение", "delta": round(r - sh["r"], 2) if sh else None})
    return sorted(out, key=lambda x: x["closed"], reverse=True)


async def _skipped():
    """Signals the risk limits kept off the account, with how their journal trade ended."""
    out = []
    async for o in db.ea_orders.find({"status": "skipped", "reason": {"$in": list(RISK_SKIPS)}, "source": "main"}, {"_id": 0, "ref": 1, "reason": 1, "app_symbol": 1}):
        t = await db.trades.find_one({"id": o["ref"]}, {"_id": 0, "status": 1, "result_r": 1, "strategy": 1})
        out.append({"reason": o["reason"], "symbol": (o.get("app_symbol") or "").split(":")[-1], "strategy": (t or {}).get("strategy"),
                    "r": (t or {}).get("result_r") if (t or {}).get("status") == "closed" else None})
    return out


def _r_usd(rows):
    """Account money per 1R from the real trades (median |profit / R|)."""
    k = sorted(abs(x["profit"] / x["r"]) for x in rows if x["r"] and abs(x["r"]) >= 0.3 and x["profit"])
    return round(k[len(k) // 2], 2) if k else None


def _pl(n, one, few, many):
    k = n % 100
    w = many if 11 <= k <= 14 else one if n % 10 == 1 else few if 2 <= n % 10 <= 4 else many
    return f"{n} {w}"


def _advice(d, r_usd):
    adv = []
    usd = (lambda r: round(r * r_usd, 2) if r_usd else None)
    add = lambda kind, gain, text: adv.append({"kind": kind, "gain_r": round(gain, 2), "gain_usd": usd(gain), "text": text})  # noqa: E731
    cur = d["account"]["currency"]
    man = [x for x in d["manual"]["rows"] if x["auto"] in ("tp", "sl", "be")]
    if len(man) >= 3:
        early = [x for x in man if x["auto"] == "tp" and x["delta"] < 0]
        panic = [x for x in early if x["manual_r"] < 0]
        greedy = [x for x in early if x["manual_r"] >= 0]
        saved = [x for x in man if x["auto"] in ("sl", "be") and x["delta"] > 0]
        for grp, kind, head, tail in ((panic, "panic", ("сделка закрыта", "сделки закрыты", "сделок закрыто"), "в минусе, а потом дошли до тейка сами"
                                       " — не закрывайте в просадке, пока цена не дошла до стопа"),
                                      (greedy, "greedy", ("сделка закрыта", "сделки закрыты", "сделок закрыто"), "с небольшой прибылью раньше тейка"
                                       " — вместо закрытия переводите стоп в безубыток и держите до цели")):
            lost = -sum(x["delta"] for x in grp)
            if len(grp) >= 2 and lost >= 0.5:
                worst = _top(grp, "symbol")
                net = -d["manual"].get("delta", 0) if isinstance(d["manual"].get("delta"), (int, float)) else None
                note = f"; с учётом удачных ручных закрытий итог {-net:+.1f}R, суммы не складывайте" if net is not None and net < lost - 0.5 else ""
                add(kind, lost, f"{_pl(len(grp), *head)} {tail} (недополучено {lost:.1f}R{note}){f'; чаще всего {worst}' if worst else ''}.")
        good = sum(x["delta"] for x in saved)
        if len(saved) >= 2 and good >= 0.5:
            add("manual_ok", 0, f"{_pl(len(saved), 'ручное закрытие', 'ручных закрытия', 'ручных закрытий')} сберегли {good:.1f}R — сигнал ушёл бы в стоп "
                "или безубыток. Эти выходы полезны: закрывайте по тем же признакам.")
    for sl in ("symbol", "strategy", "hour", "weekday", "direction"):
        for r in d["by"][sl]:
            if r["n"] >= MIN_N and r["profit"] < 0 and r["r"] <= -1:
                what = {"symbol": f"пару {r['key']}", "strategy": f"стратегию {r['key']}", "hour": f"входы в {r['key']} МСК",
                        "weekday": f"входы в {r['key']}", "direction": f"{'лонги' if r['key'] == 'long' else 'шорты'}"}[sl]
                add(sl, -r["r"], f"Отключить для MT5 {what}: {_pl(r['n'], 'сделка', 'сделки', 'сделок')}, {r['profit']:+.2f} {cur} на счёте ({r['r']:+.1f}R, винрейт {r['winrate']}%).")
    ex = d["execution"]
    if ex["div_n"] >= MIN_N and ex["div_avg"] is not None and ex["div_avg"] < -0.1:
        add("execution", -ex["div_avg"] * ex["div_n"], f"У брокера сделки в среднем на {-ex['div_avg']:.2f}R хуже, чем в журнале ({ex['div_n']} сделок) — спред, "
            f"проскальзывание или другая цена у брокера{'; больше всего на ' + ex['worst'] if ex.get('worst') else ''}. Проверьте спред и символы во вкладке инструментов.")
    if d["by_reason"] and any(r["key"] == "стоп-аут" for r in d["by_reason"]):
        so = next(r for r in d["by_reason"] if r["key"] == "стоп-аут")
        add("stopout", -min(so["r"], 0), f"{_pl(so['n'], 'стоп-аут', 'стоп-аута', 'стоп-аутов')} ({so['profit']:+.2f} {cur}) у брокера — снизьте риск на сделку или лимит открытых сделок.")
    by = {b["reason"]: b for b in d["skipped"]["by"]}
    lim = [by[k] for k in ("max_open", "margin_guard") if k in by]
    n, r = sum(b["n"] for b in lim), sum(b["r"] for b in lim)
    if n >= MIN_N and r > 1:
        add("skipped", r, f"Лимит открытых сделок и защита маржи не пустили на счёт {_pl(n, 'сигнал', 'сигнала', 'сигналов')}, по журналу они дали {r:+.1f}R — "
            "поднимите «Максимум открытых сделок», если запас маржи позволяет.")
    pb = by.get("pair_busy")
    if pb and pb["n"] >= MIN_N and pb["r"] > 1:
        add("pair_busy", pb["r"], f"{_pl(pb['n'], 'сигнал пропущен', 'сигнала пропущены', 'сигналов пропущены')}, потому что по паре уже была сделка "
            f"(по журналу {pb['r']:+.1f}R) — включите «Разворот», чтобы противоположный сигнал закрывал текущую сделку и открывал новую.")
    for e in ex["rejects"][:2]:
        if e["n"] >= 3:
            add("reject", 0, f"Брокер {_pl(e['n'], 'раз', 'раза', 'раз')} отклонил ордер: «{e['text']}» — исправьте причину, иначе сигналы теряются.")
    return sorted(adv, key=lambda a: -a["gain_r"])


def _top(xs, k):
    c = defaultdict(int)
    for x in xs:
        c[x[k]] += 1
    best = sorted(c.items(), key=lambda kv: -kv[1])[:3]
    return ", ".join(f"{s} ({n})" for s, n in best if n >= 2)


async def build(fresh=False):
    m = _mem
    if not fresh and m["d"] and time.time() - m["at"] < TTL:
        return m["d"]
    from engine import engine_params
    P = engine_params(await get_settings())
    be_r = P.get("be_at_r") if P.get("be_on", True) else None
    br = await _broker()
    ea = await db.ea_state.find_one({"_id": "ea"}, {"_id": 0, "balance": 1, "equity": 1, "account": 1, "server": 1, "company": 1, "currency": 1,
                                                    "trade_mode": 1, "at": 1}) or {}
    tot = _row("all", br)
    bal = ea.get("balance")
    start = (bal - tot["profit"]) if bal else None
    fills = [s for s in (_slip(x) for x in br) if s is not None]
    linked = {}
    for x in br:
        if x["source"] == "main" and x["ref"] and x["r"] is not None and x["reason"] in ("tp", "sl"):
            t = await db.trades.find_one({"id": x["ref"], "status": "closed"}, {"_id": 0, "result_r": 1, "outcome": 1})
            if t and t.get("result_r") is not None and t.get("outcome") != "manual":
                linked[x["oid"]] = (x, x["r"] - t["result_r"])
    dsym = defaultdict(list)
    for x, dv in linked.values():
        dsym[x["symbol"]].append(dv)
    worst = min(dsym.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[0] if dsym else None
    rej = defaultdict(int)
    async for o in db.ea_orders.find({"status": "rejected", "bybit": {"$ne": True}}, {"_id": 0, "events": {"$slice": -1}}):
        rej[(o.get("events") or [{}])[-1].get("note", "")[:120]] += 1
    skipped = await _skipped()
    sk_closed = [s["r"] for s in skipped if s["r"] is not None]
    man = await _manual(be_r)
    res = [x for x in man if x["auto"] in ("tp", "sl", "be")]
    d = {
        "at": now_iso(), "has_mt5": bool(br) or bool(ea),
        "account": {"balance": bal, "equity": ea.get("equity"), "account": ea.get("account"), "server": ea.get("server") or ea.get("company"),
                    "currency": ea.get("currency") or "USD", "online_at": ea.get("at"), "start": round(start, 2) if start else None,
                    "growth_pct": round(100 * tot["profit"] / start, 2) if start else None},
        "total": tot,
        "by_reason": [{**r, "key": REASON_RU.get(r["key"], r["key"])} for r in _group(br, lambda x: x["reason"], ["tp", "sl", "manual", "expert", "so", ""])],
        "by": {"symbol": _group(br, lambda x: x["symbol"]), "strategy": _group(br, lambda x: x["strategy"]),
               "hour": _group(br, lambda x: f"{_msk(x['entered']).hour // 4 * 4:02d}–{_msk(x['entered']).hour // 4 * 4 + 4:02d}",
                              [f"{h:02d}–{h + 4:02d}" for h in range(0, 24, 4)]),
               "weekday": _group(br, lambda x: WD[_msk(x["entered"]).weekday()], WD), "direction": _group(br, lambda x: x["direction"], ["long", "short"])},
        "execution": {"fills": len(fills), "slip_avg": round(sum(fills) / len(fills), 3) if fills else None,
                      "div_n": len(linked), "div_avg": round(sum(v for _, v in linked.values()) / len(linked), 3) if linked else None, "worst": worst,
                      "rejects": [{"text": k, "n": v} for k, v in sorted(rej.items(), key=lambda kv: -kv[1])[:5]]},
        "manual": {"n": len(man), "resolved": len(res), "manual_r": round(sum(x["manual_r"] for x in res), 2), "auto_r": round(sum(x["auto_r"] for x in res), 2),
                   "delta": round(sum(x["delta"] for x in res), 2), "early_tp": sum(1 for x in res if x["auto"] == "tp" and x["delta"] < 0),
                   "saved_sl": sum(1 for x in res if x["auto"] in ("sl", "be") and x["delta"] > 0), "in_mt5": sum(1 for x in man if x["where"] == "MT5"),
                   "rows": man[:200]},
        "skipped": {"n": len(skipped), "closed": len(sk_closed), "r": round(sum(sk_closed), 2),
                    "by": [{"reason": k, "key": SKIP_RU.get(k, k), "n": sum(1 for s in skipped if s["reason"] == k),
                            "r": round(sum(s["r"] for s in skipped if s["reason"] == k and s["r"] is not None), 2)} for k in RISK_SKIPS
                           if any(s["reason"] == k for s in skipped)]},
    }
    d["r_usd"] = _r_usd(br)
    d["advice"] = _advice(d, d["r_usd"])
    m.update(at=time.time(), d=d)
    return d


router = APIRouter(prefix="/api/results")


@router.get("/mt5")
async def mt5_review(fresh: bool = False):
    if (tenant.me() or {}).get("guest"):
        raise HTTPException(403, "Разбор счёта MT5 доступен только в своём кабинете — войдите")
    return await build(fresh)
