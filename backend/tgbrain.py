"""Built-in Telegram assistant without any external AI: answers from the platform's own data and knowledge base, with charts.
Recognises intents by keywords (statistics, strategies, pairs, positions, orders, signals, instrument prices, platform questions)."""
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

import help_kb
from assistant import UI
from core import STRATEGY_NAMES, db
from stats import metrics

STOP = {"что", "как", "где", "это", "такое", "почему", "зачем", "когда", "какой", "какая", "какие", "можно", "нужно", "если", "или", "для",
        "при", "мне", "мой", "моя", "мои", "меня", "есть", "нет", "все", "всё", "the", "and", "покажи", "расскажи", "объясни", "сейчас", "только"}
MENU = ("Я встроенный помощник FVG Trader — отвечаю по данным платформы, без внешнего ИИ. Примеры вопросов:\n"
        "• <b>статистика</b> / <b>баланс</b> / <b>статистика форварда</b>\n• <b>по стратегиям</b> · <b>лучшие пары</b>\n"
        "• <b>открытые позиции</b> · <b>ордера автоторговли</b> · <b>сигналы за неделю</b>\n"
        "• <b>EURUSD</b>, <b>золото</b>, <b>биткоин</b> — цена, уровни FVG и график\n• <b>прогноз на день</b> · <b>прогноз по золоту на неделю</b>\n"
        "• <b>что ты выучил</b> · <b>запомни: …</b> — память системы\n• любые вопросы о платформе: <b>что такое FVG</b>, <b>где включить автоторговлю</b>")
INTENTS = [
    ("remember", r"^(запомни|запомнить|учти)\b"),
    ("menu", r"^(меню|помощь|help|start|привет|что (ты )?умеешь)\b"),
    ("memory", r"что ты (знаешь|выучил|запомнил|понял)|чему (ты )?(научил|выучил)|памят|уроки"),
    ("forecast", r"прогноз|что будет|куда пойд|чего ждать|что ждать|ожида"),
    ("strategies", r"по стратеги|стратеги[июя]\b.*(лучш|худш|результ|статист)|(лучш|худш|результ|статист).*стратеги"),
    ("pairs", r"по пар|по инструмент|(лучш|худш|топ)\w* (пар|инструмент)"),
    ("stats", r"статистик|результат|баланс|кривая|капитал|доходн|прибыл|убыт|просадк|винрейт|эквити|итог|матожид"),
    ("positions", r"открыт\w* (позиц|сделк)|позици|лимитк|лимитн\w* ордер"),
    ("orders", r"ордер|автоторг|пропущ|советник|bybit|байбит|mt5|мт5"),
    ("signals", r"сигнал"),
]


def _stem(w):
    return w[:5] if len(w) > 5 else w


def _tokens(text):
    return [_stem(w) for w in re.findall(r"[a-zа-яё0-9]+", text.lower().replace("ё", "е")) if (len(w) > 2 or re.fullmatch(r"[a-z]+", w)) and w not in STOP]


def _docs():
    out = [("faq", q, a) for _, q, a in help_kb.FAQ]
    sec = ""
    for line in help_kb.PRINCIPLES.splitlines():
        line = line.strip()
        if line.startswith("## "):
            sec = line[3:]
        elif line and not line.startswith("#"):
            out.append(("kb", sec, line.lstrip("- ")))
    out += [("ui", page, " | ".join(labels)) for page, labels in UI.items()]
    return out


DOCS = _docs()
DOC_TOK = [Counter(_tokens(f"{t} {t} {b}")) for _, t, b in DOCS]
TITLE_TOK = [set(_tokens(t)) for _, t, _ in DOCS]
DF = Counter(w for c in DOC_TOK for w in c)
IDF = {w: math.log(len(DOCS) / n) + 1 for w, n in DF.items()}
HOWTO = r"^(где|как (включить|выключить|настроить|подключить|отключить|поменять|изменить|добавить|убрать)|что такое|что значит|зачем)\b"


def search(text, k=3):
    q = set(_tokens(text))
    if not q:
        return []
    sc = [(sum(IDF.get(w, 0) * (1 + math.log(c[w])) for w in q if w in c) / (1 + 0.15 * math.log(1 + sum(c.values())))
           * (1 + 2 * len(q & TITLE_TOK[i]) / len(q | TITLE_TOK[i])), i) for i, c in enumerate(DOC_TOK)]
    sc = sorted((s, i) for s, i in sc if s > 0)[::-1][:k]
    return [(s, DOCS[i]) for s, i in sc]


def knowledge(text):
    hits = search(text)
    if not hits or hits[0][0] < 3:
        return None
    where = bool(re.search(r"\bгде\b|найти|какая кнопк|какой страниц", text.lower()))
    out, pages = [], []
    for s, (kind, title, body) in hits:
        if s < hits[0][0] * 0.55:
            continue
        if kind == "ui":
            pages.append(title)
        elif kind == "faq":
            out.append(f"<b>{_e(title)}</b>\n{_e(body)}")
        else:
            out.append(f"<b>{_e(title)}</b>: {_e(body)}")
    if pages and (where or not out):
        out.append("Это в приложении на странице: " + ", ".join(f"<b>{_e(p)}</b>" for p in pages[:2]) + ".")
    return "\n\n".join(out[:3]) or None


def _e(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def intent(text):
    low = text.lower().strip()
    for name, pat in INTENTS:
        if re.search(pat, low):
            return name
    return None


def _src(text):
    low = text.lower()
    return "live" if re.search(r"форвард|живы|реальн|live", low) else "backtest" if "бэктест" in low or "backtest" in low else "all"


async def _closed(src, sym=None):
    import atsim
    q = {"status": "closed", "result_r": {"$ne": None}, "source": src if src != "all" else {"$ne": "manual"}}
    if sym:
        q["symbol"] = sym
    rows = await atsim.as_view(await db.trades.find(q, {"_id": 0, "id": 1, "source": 1, "symbol": 1, "strategy": 1, "result_r": 1, "closed_time": 1,
                                                        "setup_time": 1}).to_list(200000), src, True)
    return sorted(rows, key=lambda t: t.get("closed_time") or t["setup_time"])


SRC_RU = {"all": "все сделки", "backtest": "бэктест", "live": "форвард (живые сигналы)"}


def _mline(m):
    return (f"Сделок: <b>{m['n']}</b> · винрейт <b>{m['winrate']}%</b> · матожидание <b>{m['expectancy']:+}R</b> · PF <b>{m['pf']}</b> · "
            f"итог <b>{m['total_r']:+}R</b>" + (" · <i>мало данных</i>" if m["low_sample"] else ""))


async def stats_answer(text, syms):
    src = _src(text)
    sym = syms[0] if syms and ":" not in syms[0] else None
    rows = await _closed(src, sym)
    if not rows:
        return f"Закрытых сделок ({SRC_RU[src]}{', ' + sym if sym else ''}) пока нет.", []
    m = metrics([t["result_r"] for t in rows])
    by = Counter(t["source"] for t in rows)
    mix = f"\nИз них: бэктест {by['backtest']}, форвард {by['live']}" + (f", демо {by['demo']}" if by["demo"] else "") if src == "all" else ""
    head = f"<b>Статистика · {SRC_RU[src]}{' · ' + sym if sym else ''}</b> (как в автоторговле)\n{_mline(m)}{mix}"
    if sym:
        eq, xs, ys = 0.0, [], []
        for t in rows:
            eq += t["result_r"]
            xs.append((t.get("closed_time") or t["setup_time"])[:10])
            ys.append(round(eq, 2))
        return head, [{"type": "area", "title": f"Кривая капитала {sym}, R", "x": xs, "series": [{"name": "R", "values": ys}], "ylabel": "R"}]
    import atsim
    if src != "live":
        a = await atsim.run()
        head += (f"\nБаланс бэктеста «как в автоторговле» со сложным процентом: {a['deposit']:,.0f} $ → <b>{a['final']:,.0f} $</b> ({a['return_pct']:+}%) · макс. просадка {a['max_dd_pct']}%"
                 ).replace(",", " ")
    return head, [{"type": "stats", "source": src, "show": "both" if src != "live" else "r", "title": f"Ваши результаты · {SRC_RU[src]}"}]


async def group_answer(text, key):
    src = _src(text)
    rows = await _closed(src)
    if not rows:
        return f"Закрытых сделок ({SRC_RU[src]}) пока нет.", []
    g = defaultdict(list)
    for t in rows:
        g[t.get(key) or "—"].append(t["result_r"])
    ms = sorted(((k, metrics(v)) for k, v in g.items()), key=lambda x: -x[1]["total_r"])
    name = (lambda k: STRATEGY_NAMES.get(k, k)) if key == "strategy" else str
    top = ms if key == "strategy" or len(ms) <= 16 else ms[:8] + [("…", None)] + ms[-8:]
    lines = [f"• <b>{_e(name(k))}</b>: {m['n']} сд. · винрейт {m['winrate']}% · {m['total_r']:+}R" if m else "• …" for k, m in top]
    title = "по стратегиям" if key == "strategy" else "по инструментам"
    chart_rows = [(k, m) for k, m in top if m]
    spec = {"type": "hbar", "title": f"Итог в R {title} · {SRC_RU[src]}", "x": [str(name(k))[:24] for k, _ in chart_rows],
            "series": [{"name": "итог, R", "values": [m["total_r"] for _, m in chart_rows]}], "xlabel": "R"}
    return f"<b>Результаты {title} · {SRC_RU[src]}</b>\n" + "\n".join(lines), [spec]


async def positions_answer():
    rows = await db.trades.find({"source": "live", "status": {"$in": ["open", "pending"]}},
                                {"_id": 0, "symbol": 1, "strategy": 1, "direction": 1, "status": 1, "entry": 1, "sl": 1, "tp": 1}).sort("created_at", -1).to_list(30)
    if not rows:
        return "Открытых позиций и лимитных ордеров сейчас нет.", []
    lines = [f"• <b>{t['symbol']}</b> {t['strategy']} {'лонг' if t['direction'] == 'long' else 'шорт'} · {'открыта' if t['status'] == 'open' else 'лимит'} · "
             f"вход {t['entry']:.5g}, стоп {t['sl']:.5g}, тейк {t['tp']:.5g}" for t in rows]
    return f"<b>Открыто и лимитов: {len(rows)}</b>\n" + "\n".join(lines), []


async def orders_answer():
    import autotrade as at
    c = await at.config()
    rows = []
    async for o in db.ea_orders.find({}, {"_id": 0, "symbol": 1, "status": 1, "direction": 1, "created_at": 1, "reason": 1, "source": 1,
                                         "events": {"$slice": -1}}).sort("created_at", -1).limit(10):
        note = (o.get("events") or [{}])[-1].get("note") or o.get("reason") or ""
        rows.append(f"• {o.get('created_at', '')[:16].replace('T', ' ')} <b>{o.get('symbol')}</b> {o.get('direction') or ''} · {o.get('status')}"
                    + (f" — {_e(str(note)[:120])}" if note else ""))
    head = (f"<b>Автоторговля</b>: {'включена' if c.get('enabled') else 'выключена'}"
            f"{' · полный автомат' if c.get('full_auto') else ''} · исполнитель {c.get('executor') or '—'} · риск {c.get('risk_pct')}% · "
            f"до {c.get('max_open')} открытых" + (" · <b>остановлена дневным стопом</b>" if c.get("halted") else ""))
    return head + ("\n\nПоследние ордера:\n" + "\n".join(rows) if rows else "\n\nОрдеров пока не было."), []


async def signals_answer():
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    rows = await db.trades.find({"source": "live", "created_at": {"$gte": since}}, {"_id": 0, "symbol": 1, "strategy": 1, "status": 1, "result_r": 1,
                                                                                    "direction": 1, "created_at": 1}).sort("created_at", -1).to_list(20)
    if not rows:
        return "За последние 7 дней новых сигналов не было. Сетапы оцениваются на закрытии каждой свечи H4.", []
    lines = [f"• {t['created_at'][:10]} <b>{t['symbol']}</b> {t['strategy']} {'лонг' if t.get('direction') == 'long' else 'шорт'} · {t['status']}"
             + (f" · {t['result_r']:+.1f}R" if t.get("result_r") is not None else "") for t in rows]
    return f"<b>Сигналы за 7 дней: {len(rows)}</b>\n" + "\n".join(lines), []


async def market_answer(syms):
    import marketctx
    parts = [x for x in [await marketctx._one(s) for s in syms] if x]
    text = "\n\n".join(f"• {_e(p)}" for p in parts) + "\n\nНа графиках — дневные свечи и незакрытые D FVG."
    return text, [{"type": "price", "symbol": s, "tf": "D", "bars": 120, "fvg": True} for s in syms]


async def forecast_answer(text, syms):
    import forecast
    h = "week" if re.search(r"недел", text.lower()) else "day"
    tz = forecast._msk()
    date = tz.date().isoformat() if h == "day" else (tz.date() - timedelta(days=tz.weekday())).isoformat()
    doc = forecast.render(await db.forecasts.find_one({"_id": f"{h}:{date}"})) or await forecast.build(h)
    items = {i["symbol"]: i for i in doc["items"]}
    if syms:
        out = []
        for s in syms:
            it = items.get(s) or await forecast.pair_view(s, h, True, [], {})
            if it and "bright" not in it:
                it["bright"], it["strict"] = forecast.texts(it, h)
            out.append(f"{it['bright']}\n" + "\n".join(f"• {_e(x)}" for x in it["strict"]) if it else f"По {s} данных для прогноза нет.")
        return f"📊 <b>Прогноз на {'день' if h == 'day' else 'неделю'}</b>\n\n" + "\n\n".join(out), []
    rep = await forecast.report()
    return forecast.tg_text(doc, rep), []


async def memory_answer():
    rows = await db.memory.find({}, {"_id": 0, "kind": 1, "text": 1}).to_list(300)
    order = {"user": 0, "ai": 1, "auto": 2}
    rows.sort(key=lambda r: order.get(r["kind"], 3))
    if not rows:
        return "Память пока пуста: уроки появятся после первого разбора (08:00 и 20:00 МСК). Скажите «запомни: …», чтобы добавить своё указание.", []
    label = {"user": "ваше указание", "ai": "урок", "auto": "из данных"}
    return "<b>Что я знаю о вашей торговле</b>\n" + "\n".join(f"• {_e(r['text'])} <i>({label[r['kind']]})</i>" for r in rows[:12]), []


async def answer(text):
    """(html text, chart specs) for one Telegram question."""
    import marketctx
    import memory
    syms = await marketctx.symbols(text)
    it = intent(text)
    if it == "remember":
        doc = await memory.remember(re.sub(r"^(запомни|запомнить|учти)\b[\s:,—-]*", "", text.strip(), flags=re.I), "telegram")
        return f"Запомнил: «{_e(doc['text'])}». Учту в разборах и ответах; удалить можно на странице «Память».", []
    if it == "menu":
        return MENU, []
    if it == "memory":
        return await memory_answer()
    if it == "forecast":
        return await forecast_answer(text, syms)
    if re.search(HOWTO, text.lower().strip()) and (kb := knowledge(text)):
        return kb, []
    if it == "strategies":
        return await group_answer(text, "strategy")
    if it == "pairs":
        return await group_answer(text, "symbol")
    if it == "stats":
        return await stats_answer(text, syms)
    if it == "positions":
        return await positions_answer()
    if it == "orders":
        return await orders_answer()
    if it == "signals" and not syms:
        return await signals_answer()
    kb = knowledge(text)
    mem = await memory.find(text, 3, syms)
    tail = ("\n\n<b>Из памяти системы</b>\n" + "\n".join(f"• {_e(m['text'])}" for m in mem)) if mem else ""
    if syms and not (kb and re.search(r"что такое|как работает|зачем", text.lower())):
        body, specs = await market_answer(syms)
        return body + tail, specs
    if kb:
        return kb + tail, []
    if mem:
        return tail.strip(), []
    return "Я отвечаю только на вопросы о трейдинге и системе FVG Trader — по её справке, вашим данным и памяти системы.\n\n" + MENU, []
