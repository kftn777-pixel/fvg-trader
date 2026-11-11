"""«Прогноз»: day / week outlook for the key pairs (open positions first, then the most traded) — volatility, expected range, bias, key levels,
news, the advisor on open positions — without external AI. The bias comes from six simple predictors checked walk-forward on the pair's own
D1 / W1 history (the best one with ≥ 52% hits is used, «learning» anew every day); the forecasts are stored, checked after the period ends
(direction, range, trades of the period) and the record lowers the confidence on pairs where the forecasts kept failing."""
import logging
import os
from datetime import datetime, timedelta, timezone

from core import db, now_iso
from tenant import PerUser

log = logging.getLogger("forecast")
KEY_N, LOOK, MIN_SIG, MIN_ACC = 10, 250, 60, 0.52
DEFAULT = ("EURUSD", "XAUUSD", "US500", "GBPUSD", "USDJPY", "NAS100", "BTCUSD", "USOIL")
GRAN = {"day": ("D", 86400, 400), "week": ("W", 604800, 220)}
_job = PerUser({"busy": False})
PREVIEW = "preview.emergentagent.com" in os.environ.get("APP_URL", "")


def _msk():
    import autotrade as at
    return datetime.now(at.MSK)


def _ema(xs, n):
    k, e, out = 2 / (n + 1), xs[0], []
    for x in xs:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def _atr(b, i, n=14):
    xs = [max(b[j]["h"], b[j - 1]["c"]) - min(b[j]["l"], b[j - 1]["c"]) for j in range(max(1, i - n + 1), i + 1)]
    return sum(xs) / len(xs) if xs else 0


def _predictors(b):
    """name → f(i) ∈ {−1, 0, +1}: the expected direction of bar i+1 from bars ≤ i."""
    c = [x["c"] for x in b]
    e20 = _ema(c, 20)

    def trend(i):
        return 1 if c[i] > e20[i] else -1

    def momentum(i):
        return 1 if c[i] > c[i - 1] else -1 if c[i] < c[i - 1] else 0

    def revert(i):
        a = _atr(b, i)
        return (-1 if c[i] > c[i - 1] else 1) if a and abs(c[i] - c[i - 1]) > 1.2 * a else 0

    def magnet(i):
        hi, lo = max(x["h"] for x in b[i - 19:i + 1]), min(x["l"] for x in b[i - 19:i + 1])
        pos = (c[i] - lo) / (hi - lo) if hi > lo else 0.5
        return -1 if pos > 0.8 else 1 if pos < 0.2 else 0

    def breakout(i):
        hi, lo = max(x["h"] for x in b[i - 20:i]), min(x["l"] for x in b[i - 20:i])
        return 1 if c[i] > hi else -1 if c[i] < lo else 0

    def imbalances(i):
        s = 0
        for k in range(i - 4, i + 1):
            s += (b[k]["l"] > b[k - 2]["h"]) - (b[k - 2]["l"] > b[k]["h"])
        return 1 if s >= 2 else -1 if s <= -2 else 0
    return {"Тренд (EMA20)": trend, "Импульс прошлого бара": momentum, "Возврат после большого бара": revert,
            "Возврат от края диапазона": magnet, "Пробой 20 баров": breakout, "Серия имбалансов": imbalances}


def learn(b):
    """Walk-forward hit rate of each predictor on the last LOOK bars (flat bars < 0.1 ATR ignored) → (best name, its acc, n, all)."""
    pr, res = _predictors(b), {}
    start = max(25, len(b) - 1 - LOOK)
    for name, f in pr.items():
        hit = n = 0
        for i in range(start, len(b) - 1):
            s = f(i)
            mv = b[i + 1]["c"] - b[i]["c"]
            if not s or abs(mv) < 0.1 * _atr(b, i):
                continue
            n += 1
            hit += (mv > 0) == (s > 0)
        res[name] = (hit / n if n else 0, n)
    best = max((k for k in res if res[k][1] >= MIN_SIG), key=lambda k: res[k][0], default=None)
    return best, res


def _fvg_levels(b, price):
    """Nearest unfilled D/W FVG above and below the price: (lo, hi) zones."""
    up, dn = None, None
    for k in range(len(b) - 1, max(2, len(b) - 120), -1):
        if b[k]["l"] > b[k - 2]["h"]:
            z = (b[k - 2]["h"], b[k]["l"])
            if min(x["l"] for x in b[k + 1:]) > z[0] if k + 1 < len(b) else True:
                if z[1] < price and not dn:
                    dn = z
        elif b[k - 2]["l"] > b[k]["h"]:
            z = (b[k]["h"], b[k - 2]["l"])
            if max(x["h"] for x in b[k + 1:]) < z[1] if k + 1 < len(b) else True:
                if z[0] > price and not up:
                    up = z
        if up and dn:
            break
    return up, dn


async def key_pairs(open_rows):
    from collections import Counter
    since = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    cnt = Counter()
    async for t in db.trades.find({"source": {"$in": ["live", "manual"]}, "created_at": {"$gte": since}}, {"symbol": 1}):
        cnt[t["symbol"]] += 1
    async for o in db.ea_orders.find({"created_at": {"$gte": since}, "source": {"$ne": "test"}}, {"app_symbol": 1}):
        cnt[o.get("app_symbol")] += 2
    opened = list(dict.fromkeys(r["symbol"] for r in open_rows))
    freq = [s for s, _ in cnt.most_common() if s and s not in opened]
    rest = [s for s in DEFAULT if s not in opened and s not in freq]
    return opened, (opened + freq + rest)[:max(KEY_N, len(opened))], dict(cnt)


async def _record(sym, horizon):
    """This pair's evaluated forecasts: (hits, n) of direction over the last 30."""
    docs = await db.forecasts.find({"horizon": horizon, "eval": {"$exists": True}}, {"_id": 0, "items": 1}).sort("date", -1).limit(30).to_list(30)
    xs = [it["eval"]["dir_hit"] for d in docs for it in d["items"] if it["symbol"] == sym and it.get("eval") and it["eval"].get("dir_hit") is not None]
    return sum(xs), len(xs)


async def pair_view(sym, horizon, news_all, positions, cnt, pending=()):
    import advisor_news as news
    from candles import get_candles
    gran, sec, n = GRAN[horizon]
    bars, _ = await get_candles(sym, gran, n)
    now = datetime.now(timezone.utc).timestamp()
    b = [x for x in bars if x["t"] + sec <= now]
    if len(b) < 60:
        return None
    price = (await get_candles(sym, "H4", 5))[0][-1]["c"]
    best, res = learn(b)
    acc, nsig = res[best] if best else (0.5, 0)
    s = _predictors(b)[best](len(b) - 1) if best and acc >= MIN_ACC else 0
    p = round(100 * acc) if s else 50
    hits, nrec = await _record(sym, horizon)
    note = None
    if nrec >= 10 and hits / nrec < 0.45 and s:
        p = round(50 + (p - 50) * 0.5)
        note = f"Прогнозы по паре чаще ошибались ({hits} верных из {nrec}) — уверенность снижена"
    a14, a5 = _atr(b, len(b) - 1), _atr(b, len(b) - 1, 5)
    vr = a5 / a14 if a14 else 1
    tz = _msk()
    end = tz.replace(hour=23, minute=59, second=59) + timedelta(days=0 if horizon == "day" else 6 - tz.weekday())
    evs = [e for e in await news.calendar(sym) if e["imp"] in ("high", "medium")
           and tz <= datetime.fromisoformat(e["at"].replace("Z", "+00:00")) <= end] if news_all else []
    hi_news = any(e["imp"] == "high" for e in evs)
    width = a14 * max(0.7, min(1.5, vr)) * (1.15 if hi_news else 1)
    skew = 0.15 * s
    rng = [price - width * (0.5 - skew), price + width * (0.5 + skew)]
    vol = "бурный" if vr > 1.25 or hi_news else "спокойный" if vr < 0.8 else "обычный"
    up, dn = _fvg_levels(b, price)
    prev = b[-1]
    pos = [{"strategy": r["strategy"], "direction": r["direction"], "float_r": r.get("float_r"), "verdict": ((r.get("rank") or {}).get("verdict") or {}).get("label"),
            "score": ((r.get("rank") or {}).get("verdict") or {}).get("score"), "rev_now": ((r.get("rank") or {}).get("rev_now") or {}).get("p"),
            "p_tp": (r.get("odds") or {}).get("p_tp")} for r in positions if r["symbol"] == sym]
    lim = [{"strategy": r["strategy"], "direction": r["direction"], "entry": r["entry"], "sl": r.get("sl"), "tp": r.get("tp"),
            "p_tp": (r.get("odds") or {}).get("p_tp"), "in_range": rng[0] <= r["entry"] <= rng[1],
            "dist_atr": round(abs(r["entry"] - price) / a14, 2) if a14 else None} for r in pending if r["symbol"] == sym and r.get("entry")]
    return {"symbol": sym, "price": price, "ref": price, "bias": "up" if s > 0 else "down" if s < 0 else "flat", "p": p, "predictor": best if s else None,
            "pred_acc": round(100 * acc) if best else None, "pred_n": nsig, "learned": {k: [round(100 * v[0]), v[1]] for k, v in res.items()},
            "range": [rng[0], rng[1]], "width": width, "atr": a14, "vol": vol, "vol_ratio": round(vr, 2),
            "levels": {"fvg_up": up, "fvg_dn": dn, "prev_h": prev["h"], "prev_l": prev["l"]},
            "news": [{"at": e["at"], "title": e["title"], "ccy": e["ccy"], "imp": e["imp"]} for e in evs[:6]],
            "positions": pos, "limits": lim, "traded": cnt.get(sym, 0), "record": [hits, nrec], "note": note}


def _dg(x):
    return 2 if x >= 100 else 4 if x >= 1 else 5


def _fmt(x):
    return f"{x:.{_dg(x)}f}"


ARROW = {"up": "⬆️", "down": "⬇️", "flat": "↔️"}
DIR_RU = {"up": "вверх", "down": "вниз", "flat": "без смещения"}
BIAS_TXT = {"up": "Перевес у покупателей", "down": "Перевес у продавцов", "flat": "Явного перевеса нет, вероятна работа внутри диапазона"}
VOL_TXT = {"бурный": "волатильность выше нормы, возможны резкие движения", "спокойный": "волатильность ниже нормы, ход ограничен",
           "обычный": "волатильность в норме"}
VOL_F = {"бурный": "высокая", "обычный": "обычная", "спокойный": "низкая"}
SIDE = {"long": "лонг", "short": "шорт"}
VERD = {"hold": "держать", "close": "закрыть"}


def _t(iso):
    return f"{datetime.fromisoformat(iso).astimezone(_msk().tzinfo):%d.%m %H:%M}"


def _lim_txt(lm, when):
    if lm["in_range"]:
        return "вход в пределах ожидаемого диапазона — исполнение вероятно"
    return f"вход за ожидаемым диапазоном ({lm['dist_atr']} ATR от цены) — исполнение {when} маловероятно"


def texts(it, horizon):
    """(brief, strict): numbers + 1–2 business phrases, and the detailed list."""
    d, lv = _fmt, it["levels"]
    when = "сегодня" if horizon == "day" else "на этой неделе"
    lo, hi = it["range"]
    brief = (f"{ARROW[it['bias']]} <b>{it['symbol']}</b>: {DIR_RU[it['bias']]} {it['p']}% · диапазон {d(lo)} — {d(hi)} · волатильность ×{it['vol_ratio']}. "
             f"{BIAS_TXT[it['bias']]}; {VOL_TXT[it['vol']]}.")
    if it["news"]:
        e = it["news"][0]
        brief += f" Важное событие: {_t(e['at'])} — «{e['title']}» ({e['ccy']})."
    for p in it["positions"]:
        brief += (f" Позиция {p['strategy']} {SIDE.get(p['direction'], p['direction'])}" + (f" {p['float_r']:+.2f}R" if p.get("float_r") is not None else "")
                  + f": совет — {VERD.get(p['verdict'], 'по плану')}" + (f", разворот {p['rev_now']}%" if p.get("rev_now") else "") + ".")
    for lm in it.get("limits") or []:
        brief += f" Лимит {lm['strategy']} {SIDE.get(lm['direction'], lm['direction'])} по {d(lm['entry'])}: {_lim_txt(lm, when)}."
    strict = [f"Смещение {when}: {DIR_RU[it['bias']]} · {it['p']}%"
              + (f" (предиктор «{it['predictor']}», верен в {it['pred_acc']}% из {it['pred_n']})" if it["predictor"] else ""),
              f"Ожидаемый диапазон: {d(lo)} — {d(hi)} (ATR {d(it['atr'])}, волатильность {VOL_F[it['vol']]} ×{it['vol_ratio']})",
              f"Уровни: прошлый бар {d(lv['prev_l'])} / {d(lv['prev_h'])}"
              + (f"; FVG сверху {d(lv['fvg_up'][0])}–{d(lv['fvg_up'][1])}" if lv["fvg_up"] else "")
              + (f"; FVG снизу {d(lv['fvg_dn'][0])}–{d(lv['fvg_dn'][1])}" if lv["fvg_dn"] else "")]
    if it["news"]:
        strict.append("Новости: " + "; ".join(f"{_t(e['at'])} {e['ccy']} {e['title']}" for e in it["news"][:3]))
    for p in it["positions"]:
        side = SIDE.get(p["direction"], p["direction"])
        strict.append(f"Позиция {p['strategy']} {side}: {p['float_r']:+.2f}R · совет {VERD.get(p['verdict'], 'по плану')} ({p['score']:+d})"
                      if p.get("score") is not None and p.get("float_r") is not None else f"Позиция {p['strategy']} {side}")
    for lm in it.get("limits") or []:
        strict.append(f"Лимит {lm['strategy']} {SIDE.get(lm['direction'], lm['direction'])}: вход {d(lm['entry'])}"
                      + (f" · SL {d(lm['sl'])}" if lm.get("sl") else "") + (f" · TP {d(lm['tp'])}" if lm.get("tp") else "")
                      + (f" · до входа {lm['dist_atr']} ATR" if lm.get("dist_atr") is not None else "")
                      + f" · {'в диапазоне' if lm['in_range'] else 'вне диапазона'}" + (f" · тейк {lm['p_tp']}%" if lm.get("p_tp") is not None else ""))
    if it["note"]:
        strict.append(it["note"])
    return brief, strict


def summary(items, scope):
    ups, dns = sum(i["bias"] == "up" for i in items), sum(i["bias"] == "down" for i in items)
    flat = len(items) - ups - dns
    storm = [i["symbol"] for i in items if i["vol"] == "бурный"]
    nnews = len({(e["at"], e["title"]) for i in items for e in i["news"] if e["imp"] == "high"})
    no, nl = sum(bool(i.get("open")) for i in items), sum(bool(i.get("limit")) for i in items)
    head = (f"Пар в прогнозе: {len(items)} — с открытыми позициями {no}, с лимитными ордерами {nl}. " if scope == "positions"
            else "Открытых позиций и лимитных ордеров нет — прогноз по основным парам. ")
    brief = (head + f"Смещение: вверх {ups}, вниз {dns}, без смещения {flat}. "
             + (f"Повышенная волатильность: {', '.join(storm)}. " if storm else "Повышенной волатильности не ожидается. ")
             + (f"Важных новостей: {nnews} — в эти часы возможны резкие движения." if nnews else "Важных новостей нет."))
    strict = (f"Охват: {'позиции и лимиты' if scope == 'positions' else 'основные пары'} ({len(items)}); смещение: вверх {ups}, вниз {dns}, "
              f"без смещения {flat}; высокая волатильность: {', '.join(storm) or 'нет'}; важных новостей: {nnews}.")
    return {"ups": ups, "downs": dns, "storm": storm, "high_news": nnews, "bright": brief, "strict": strict}


def render(doc):
    """Re-renders the texts of a stored forecast (older docs get the current wording)."""
    if not doc:
        return doc
    scope = doc.get("scope") or ("positions" if doc.get("open") else "all")
    if scope == "positions":
        doc["items"] = [i for i in doc["items"] if i.get("open") or i.get("limit")]
    for it in doc["items"]:
        it["bright"], it["strict"] = texts(it, doc["horizon"])
    doc["scope"], doc["summary"] = scope, summary(doc["items"], scope)
    return doc


async def _book():
    """Open positions and live limit orders."""
    import positions as pos
    out = []
    for f in (pos.open_positions, pos.pending_positions):
        try:
            out.append((await f(True))["rows"])
        except Exception as e:  # noqa: BLE001
            log.warning("forecast %s: %s", f.__name__, e)
            out.append([])
    return out


async def build(horizon):
    rows, pend = await _book()
    opened = list(dict.fromkeys(r["symbol"] for r in rows))
    limited = list(dict.fromkeys(r["symbol"] for r in pend))
    _, keys, cnt = await key_pairs([])
    syms = list(dict.fromkeys(opened + limited))
    scope = "positions" if syms else "all"
    items = []
    for s in syms or keys:
        try:
            it = await pair_view(s, horizon, True, rows, cnt, pend)
        except Exception as e:  # noqa: BLE001
            log.warning("forecast %s %s: %s", horizon, s, e)
            continue
        if it:
            it["open"], it["limit"] = s in opened, s in limited
            items.append(it)
    tz = _msk()
    date = tz.date().isoformat() if horizon == "day" else (tz.date() - timedelta(days=tz.weekday())).isoformat()
    doc = render({"_id": f"{horizon}:{date}", "horizon": horizon, "date": date, "at": now_iso(), "items": items, "scope": scope,
                  "open": opened, "limits": limited})
    old = await db.forecasts.find_one({"_id": doc["_id"]}, {"eval": 1})
    if old and old.get("eval"):
        return old
    await db.forecasts.replace_one({"_id": doc["_id"]}, doc, upsert=True)
    return doc


async def evaluate():
    """Checks every forecast whose period has ended: direction vs the close, actual range vs the expected one, trades of the period."""
    from candles import get_candles
    tz = _msk()
    async for d in db.forecasts.find({"eval": {"$exists": False}}, {"_id": 1, "horizon": 1, "date": 1, "items": 1}):
        gran, sec, _ = GRAN[d["horizon"]]
        start = datetime.fromisoformat(d["date"]).replace(tzinfo=tz.tzinfo)
        end = start + timedelta(days=1 if d["horizon"] == "day" else 7)
        if tz < end + timedelta(hours=1):
            continue
        hits = n = rng_hits = 0
        for it in d["items"]:
            bars, _ = await get_candles(it["symbol"], "H4", 300)
            w = [b for b in bars if start.timestamp() <= b["t"] < end.timestamp()]
            if not w:
                continue
            close, hi, lo = w[-1]["c"], max(b["h"] for b in w), min(b["l"] for b in w)
            mv = close - it["ref"]
            dir_hit = None if it["bias"] == "flat" or abs(mv) < 0.1 * it["atr"] else (mv > 0) == (it["bias"] == "up")
            ratio = (hi - lo) / it["width"] if it["width"] else None
            rng_hit = ratio is not None and 0.7 <= ratio <= 1.3
            tr = await db.trades.find({"symbol": it["symbol"], "source": "live", "status": "closed", "result_r": {"$ne": None},
                                       "closed_time": {"$gte": start.isoformat(), "$lt": end.isoformat()}}, {"_id": 0, "direction": 1, "result_r": 1}).to_list(100)
            want = {"up": "long", "down": "short"}.get(it["bias"])
            it["eval"] = {"close": close, "hi": hi, "lo": lo, "dir_hit": dir_hit, "range_ratio": round(ratio, 2) if ratio else None, "range_hit": rng_hit,
                          "with_r": round(sum(t["result_r"] for t in tr if want and t["direction"] == want), 2),
                          "against_r": round(sum(t["result_r"] for t in tr if want and t["direction"] != want), 2),
                          "trades": len(tr)}
            if dir_hit is not None:
                n += 1
                hits += dir_hit
            rng_hits += rng_hit
        await db.forecasts.update_one({"_id": d["_id"]}, {"$set": {"items": d["items"], "eval": {"at": now_iso(), "dir_hits": hits, "dir_n": n, "range_hits": rng_hits,
                                                                                                "n": len(d["items"])}}})


async def report():
    """Accuracy of the stored forecasts: per horizon, per pair, per predictor, calibration and the trades of the period."""
    from collections import defaultdict
    out = {}
    for h in GRAN:
        docs = await db.forecasts.find({"horizon": h, "eval": {"$exists": True}}, {"_id": 0}).sort("date", -1).limit(120).to_list(120)
        tot, by_p, by_pr, cal = [0, 0, 0, 0], defaultdict(lambda: [0, 0, 0, 0]), defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
        wr, ar, last = 0.0, 0.0, []
        for d in docs:
            for it in d["items"]:
                e = it.get("eval")
                if not e:
                    continue
                tot[2] += 1
                tot[3] += e["range_hit"]
                by_p[it["symbol"]][2] += 1
                by_p[it["symbol"]][3] += e["range_hit"]
                wr += e["with_r"]
                ar += e["against_r"]
                if e["dir_hit"] is None:
                    continue
                tot[0] += e["dir_hit"]
                tot[1] += 1
                by_p[it["symbol"]][0] += e["dir_hit"]
                by_p[it["symbol"]][1] += 1
                if it.get("predictor"):
                    by_pr[it["predictor"]][0] += e["dir_hit"]
                    by_pr[it["predictor"]][1] += 1
                b = "50–55%" if it["p"] < 55 else "55–60%" if it["p"] < 60 else "60%+"
                cal[b][0] += e["dir_hit"]
                cal[b][1] += 1
            last.append({"date": d["date"], **(d.get("eval") or {})})
        pc = lambda a, b: round(100 * a / b) if b else None  # noqa: E731
        out[h] = {"n_forecasts": len(docs), "dir": pc(tot[0], tot[1]), "dir_n": tot[1], "range": pc(tot[3], tot[2]), "range_n": tot[2],
                  "with_r": round(wr, 2), "against_r": round(ar, 2),
                  "by_pair": sorted([{"symbol": k, "dir": pc(v[0], v[1]), "dir_n": v[1], "range": pc(v[3], v[2]), "n": v[2]} for k, v in by_p.items()], key=lambda x: -(x["dir"] or 0)),
                  "by_predictor": sorted([{"name": k, "dir": pc(*v), "n": v[1]} for k, v in by_pr.items()], key=lambda x: -(x["dir"] or 0)),
                  "calibration": [{"bucket": k, "dir": pc(*cal[k]), "n": cal[k][1]} for k in ("50–55%", "55–60%", "60%+")],
                  "last": last[:20]}
    return out


TG_MAX = 14


def tg_text(doc, rep):
    doc = render(doc)
    head = f"📊 <b>Прогноз на {'день' if doc['horizon'] == 'day' else 'неделю'}</b> · {datetime.fromisoformat(doc['date']):%d.%m}"
    lines = [head, doc["summary"]["bright"], ""]
    its = sorted(doc["items"], key=lambda x: (not x.get("open"), not x.get("limit"), -x["traded"]))
    for it in its[:TG_MAX]:
        lines.append(("📌 " if it.get("open") else "⏳ " if it.get("limit") else "") + it["bright"])
    if len(its) > TG_MAX:
        lines.append(f"…и ещё {len(its) - TG_MAX} — на странице «Прогноз».")
    r = rep.get(doc["horizon"]) or {}
    if r.get("dir_n"):
        lines.append(f"\n<i>Точность прогнозов: направление {r['dir']}% ({r['dir_n']}), диапазон {r['range']}% ({r['range_n']}). Подробно — на странице «Прогноз».</i>")
    return "\n".join(lines)


async def run(horizons=("day",), send=True):
    if _job["busy"]:
        return None
    _job["busy"] = True
    try:
        await evaluate()
        docs = [await build(h) for h in horizons]
        if send and not PREVIEW:
            import trades
            rep = await report()
            for d in docs:
                await trades.notify(tg_text(d, rep))
        return docs
    finally:
        _job["busy"] = False


async def on_tick():
    """From the 15-min engine cron: the day forecast at 07:30 MSK (Monday — also the week), once per day; retried next tick if it did not run."""
    tz = _msk()
    if (tz.hour, tz.minute) < (7, 30) or tz.weekday() >= 5:
        return
    day = tz.date().isoformat()
    st = await db.forecast_state.find_one({"_id": "sent"}) or {}
    if st.get("day") == day:
        return
    week = (tz.date() - timedelta(days=tz.weekday())).isoformat()
    need_week = tz.weekday() == 0 or not await db.forecasts.find_one({"_id": f"week:{week}"}, {"_id": 1})
    if await run(("day", "week") if need_week else ("day",)):
        await db.forecast_state.replace_one({"_id": "sent"}, {"_id": "sent", "day": day, "at": now_iso()}, upsert=True)
