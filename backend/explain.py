"""«Описание»: the system explains itself — every strategy with the parameters in force, what is switched on over the engine, live stats and
what is in work now; and each trade's entry and exit from the rules and its own data (no AI), with an H4 chart window."""
import time
from collections import defaultdict
from datetime import datetime, timezone

from analysis import atr
from core import db, get_settings, pip_size, now_iso, PHASE_NAMES
from engine import engine_params, H4
from stats import metrics
import explain_rules as R

ENGINE_ST = ("S1", "S2", "S3", "R-A", "R-C")
LIVE = ("pending", "open")


def _d(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%d.%m.%Y %H:%M") if ts else "—"


def _px(x, sym=None):
    return "—" if x is None else f"{x:.{5 if abs(x) < 10 else 3 if abs(x) < 1000 else 2}f}"


def _dist(risk, sym):
    from tagdrill import kind_of
    return f"{risk / pip_size(sym):.1f} п." if kind_of(sym) == "forex" else f"{_px(risk)} в цене"


def _phase(ph, bias):
    b = {"up": "вверх", "down": "вниз"}.get(bias)
    name = PHASE_NAMES.get(ph, ph)
    return f"{name} {b}" if ph == "trend" and b else f"{name} (основной тренд {b})" if b else name


def _kind_out(t):
    o = t.get("outcome") or t.get("status")
    return "be" if o == "sl" and t.get("be") and abs(t.get("result_r") or 0) < 0.3 else o or "other"


def _curve(rs, n=80):
    eq, pts = 0.0, []
    for r in rs:
        eq += r
        pts.append(round(eq, 2))
    step = max(1, len(pts) // n)
    return [{"i": i, "r": v} for i, v in enumerate(pts[::step] + pts[-1:])] if pts else []


def _block(rows, key):
    rs = [x["r"] for x in rows]
    m = metrics(rs) if rs else None
    out = defaultdict(int)
    for x in rows:
        out[x["o"]] += 1
    last = max(rows, key=lambda x: x["t"]) if rows else None
    return {"m": m and {k: m[k] for k in ("n", "winrate", "total_r", "avg_r", "pf")}, "outcomes": dict(out), "curve": _curve(rs),
            "example": last and {"kind": key, "id": last["id"]}}


async def _stats():
    """Per strategy, as in «Статистика» with «Как в автоторговле» (taken trades, grid / W target / «По графику» R); BO — W breakout history."""
    import atsim
    sim = await atsim.run()
    excl, over = set(sim["excluded_main"]), {**sim["grid_r"], **sim["guard_r"]}
    by = defaultdict(list)
    async for t in db.trades.find({"source": "backtest", "status": "closed", "result_r": {"$ne": None}},
                                  {"_id": 0, "id": 1, "strategy": 1, "result_r": 1, "outcome": 1, "be": 1, "closed_time": 1}):
        if t["id"] not in excl:
            by[t["strategy"]].append({"id": t["id"], "r": over.get(t["id"], t["result_r"]), "o": _kind_out(t), "t": t.get("closed_time") or ""})
    for x in by.values():
        x.sort(key=lambda r: r["t"])
    out = {st: _block(by.get(st, []), "main") for st in ENGINE_ST}
    bo = []
    async for e in db.breakouts.find({"backfill": True, "trade.result_r": {"$ne": None}}, {"_id": 0, "id": 1, "trade.result_r": 1, "trade.status": 1, "trade.exit_t": 1}):
        bo.append({"id": e["id"], "r": e["trade"]["result_r"], "o": e["trade"].get("status"), "t": str(e["trade"].get("exit_t") or 0).zfill(12)})
    bo.sort(key=lambda r: r["t"])
    out["BO"] = _block(bo, "bo")
    return out


async def _active():
    rows = []
    async for t in db.trades.find({"source": "live", "status": {"$in": list(LIVE)}}, {"_id": 0, "id": 1, "symbol": 1, "strategy": 1, "direction": 1, "status": 1,
                                                                                    "entry": 1, "sl": 1, "tp": 1, "rr": 1, "phase": 1, "setup_time": 1}):
        rows.append({**t, "kind": "main", "name": R.name(t["strategy"])})
    async for e in db.breakouts.find({"backfill": {"$ne": True}, "trade.status": {"$in": list(LIVE)}}, {"_id": 0, "id": 1, "symbol": 1, "name": 1, "trade": 1, "phase": 1}):
        tr = e["trade"]
        rows.append({"id": e["id"], "kind": "bo", "symbol": e.get("name") or e["symbol"], "strategy": "BO", "name": R.name("BO"), "direction": tr.get("direction"),
                     "status": tr.get("status"), "entry": tr.get("entry"), "sl": tr.get("sl"), "tp": tr.get("tp"), "rr": tr.get("rr"),
                     "phase": (e.get("phase") or {}).get("phase"), "setup_time": _iso(tr.get("order_t"))})
    return sorted(rows, key=lambda r: r.get("setup_time") or "", reverse=True)


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


def _ov(key, title, on, text):
    return {"key": key, "title": title, "on": bool(on), "text": text}


async def _overlays(s, P):
    import atsim
    import autotrade
    import chartgrid
    import grid
    import puremode
    ac = await autotrade.config()
    g, cg, mg = grid.params(ac), chartgrid.params(ac), await atsim.margin_cfg()
    vm = s.get("vision_main") or {}
    stops = len(P.get("stop") or {}) + len(P.get("stop_pair") or {})
    cap = {k: v for k, v in (P.get("range_tp_cap") or {}).items() if v}
    return [
        _ov("pure", "«Чистый движок»", (await puremode.state())["on"], "всё созданное поверх движка и пробоев выключено — торговля как при первом запуске"),
        _ov("blocked", "Отключённые связки и пары", P["blocked"] or s.get("disabled_pairs"),
            f"{len(P['blocked'])} связок пара × стратегия и {len(s.get('disabled_pairs') or [])} пар не торгуются (убыточны по истории)"),
        _ov("stops", "Свои стопы и трейлинг", stops, f"для {stops} стратегий/связок стоп расширен или включён трейлинг"),
        _ov("cap", "Потолок тейка боковиков", cap, ", ".join(f"{k} ≤ {v:g}R" for k, v in cap.items()) or "тейк — противоположная граница"),
        _ov("grid", "Сетка закрытия", ac.get("grid"), f"первая часть {g['first_pct']:g}% на {g['first_at']:g}% пути до тейка, остаток до {g['far']:g}%"
            + (", затем безубыток" if g["be"] else "") + (f", трейлинг {g['trail_r']:g}R" if g["trail"] else "")
            + (f"; только на {len(ac.get('grid_keys') or [])} связках" if ac.get("grid_rec") else "")),
        _ov("wtp", "Цель — W фрактал", ac.get("wtp"), "тейк переносится на ближайший недельный фрактал для " + ", ".join(ac.get("wtp_strats") or [])),
        _ov("cgrid", "Торговать по графику", ac.get("cgrid"), f"{cg['levels']} частей в зоне разворота по истории"
            + ("; только связки с плюсом на обеих половинах" if cg["only_gain"] else "") + ("; безубыток после первой части" if cg["be"] else "")),
        _ov("guard", "Защита от Margin Call", mg.get("on") and mg.get("guard"), f"запас до Margin Call не ниже {mg.get('guard_pct', 0):g}%, режим «{mg.get('guard_mode')}»"),
        _ov("vision", "Фото-фильтр ИИ", vm.get("on") or s.get("bt_vision"), f"режим «{vm.get('mode', '—')}», {len(vm.get('pairs') or [])} инструментов"
            + ("; в бэктесте отсекает слабые сигналы" if s.get("bt_vision") else "")),
        _ov("auto", "Автоторговля", ac.get("enabled"), f"{ac['executor'].upper()}: риск {ac['risk_pct']:g}% на сделку, до {ac['max_open']} открытых, дневной стоп {ac['daily_loss_pct']:g}%"
            + ("; одна сделка на пару" if ac.get("one_per_pair") else "") + ("; полный автомат" if ac.get("full_auto") else "; с подтверждением")),
    ]


async def system():
    import breakout as bo
    s = await get_settings()
    P = engine_params(s)
    rules, common = R.engine_rules(P, s.get("limit_cancel_bars"))
    cfg = await bo.config()
    st = await _stats()
    blocked = defaultdict(int)
    for k in P["blocked"]:
        blocked[k.split("|")[-1]] += 1
    out = [{"key": k, "name": R.name(k), **rules[k], "on": P["enabled"].get(k, True), "blocked": blocked[k], "stats": st[k]} for k in ENGINE_ST]
    out.append({"key": "BO", "name": R.name("BO"), **R.bo_rules(cfg, bo.entry_params(cfg)), "on": bool(cfg.get("enabled")), "blocked": len(cfg.get("muted") or []),
                "stats": st["BO"]})
    return {"strategies": out, "common": common, "phases": [{"key": k, "name": PHASE_NAMES[k], "why": R.PHASE_WHY[k],
                                                             "strategies": [x["key"] for x in out if x["phase"] == k]} for k in ("trend", "correction", "range")],
            "overlays": await _overlays(s, P), "active": await _active(), "at": now_iso()}


async def _window(sym, t0, t1):
    import grid
    bars = await grid._bars(sym, t0 - 60 * H4)
    if not bars or bars[0]["t"] > t0:
        return None
    i0 = max(0, next((i for i, b in enumerate(bars) if b["t"] >= t0), len(bars)) - 40)
    i1 = min(len(bars), next((i for i, b in enumerate(bars) if b["t"] >= t1), len(bars) - 1) + 16)
    return bars[i0:i1][-260:], bars


def _at(bars, t):
    return next((i for i, b in enumerate(bars) if b["t"] >= t), None)


def _setup_bar(t):
    return int(t.get("setup_bar") or 0) // 1000 or int(datetime.fromisoformat(t["setup_time"]).timestamp())


def _times(t):
    ev = {e.get("event"): e.get("time") for e in t.get("events") or []}
    ts = lambda x: int(datetime.fromisoformat(x).timestamp()) if isinstance(x, str) else x  # noqa: E731
    fill = t.get("fill_t") or ts(ev.get("fill"))
    close = t.get("close_t") or (ts(t["closed_time"]) if t.get("closed_time") else None)
    return fill, close


async def _main(t):
    s = await get_settings()
    P = engine_params(s)
    rules, common = R.engine_rules(P, s.get("limit_cancel_bars"))
    sym, st, lg = t["symbol"], t["strategy"], t["direction"] == "long"
    r = rules.get(st) or {"idea": "", "stop": [], "take": [], "entry": []}
    t0 = _setup_bar(t)
    fill, close = _times(t)
    win = await _window(sym, t0, close or fill or t0)
    bars, full = win if win else ([], [])
    i = _at(full, t0) if full else None
    a = atr(full[: i + 1]) if i else None
    e, sl0, tp = t["entry"], t.get("sl_initial") or t["sl"], t["tp"]
    risk = abs(e - sl0)
    rr = abs(tp - e) / risk if risk else 0
    ph = t.get("phase") or "undefined"
    chk = [f"{'✓' if v else '✗'} {k}" for k, v in (t.get("checklist") or {}).items()]
    take = [f"Тейк {_px(tp, sym)} — R:R 1:{rr:.2f}."]
    if t.get("target_type") == "fractal":
        take.append("Цель — ближайший неснятый недельный фрактал.")
    if t.get("tight"):
        take.append("Недельный фрактал ближе 2R — взят фиксированный 1:2.")
    if t.get("tp_capped"):
        take.append(f"Тейк ограничен потолком {t['tp_capped']:g}R для этой стратегии.")
    take += r["take"]
    secs = [
        {"key": "context", "title": "Рынок", "items": [f"Фаза недельного графика: {_phase(ph, t.get('phase_bias'))}.", R.PHASE_WHY.get(ph, "")]},
        {"key": "why", "title": f"Почему {R.name(st)}", "items": [r["idea"], *r["entry"]]},
        {"key": "check", "title": "Чек-лист условий на свече сигнала", "items": chk or ["условия записаны движком без чек-листа"]},
        {"key": "entry", "title": "Вход", "items": [f"{'Покупка' if lg else 'Продажа'} {'по рынку' if t.get('order_type') == 'market' else 'лимиткой'} по {_px(e, sym)}.",
                                                     f"Сигнал на закрытии свечи H4 {_d(t0 + H4)} UTC.",
                                                     ("Исполнение по рынку на закрытии сигнальной свечи." if fill and fill <= t0 + H4 else
                                                      f"Исполнение на свече H4 {_d(fill)} UTC." if fill else "Ордер не исполнился.")]},
        {"key": "stop", "title": "Стоп", "items": [f"Стоп {_px(sl0, sym)} — {_dist(risk, sym)} от входа" + (f" ({risk / a:.2f}×ATR H4)." if a else "."), *r["stop"]]
         + ([f"Стоп перенесён в безубыток: цена прошла {P['be_at_r']:g}R в плюс."] if t.get("be") else [])},
        {"key": "take", "title": "Тейк", "items": take},
        {"key": "exit", "title": "Выход", "items": _exit_main(t, sym, fill, close)},
        {"key": "rules", "title": "Общие правила сопровождения", "items": common},
    ]
    secs += await _overlay_secs(t)
    chart = _chart_main(t, bars, full, i, lg, e, sl0, tp) if bars else None
    return {"title": f"{sym} · {R.name(st)}", "direction": t["direction"], "summary": _summary(t.get("outcome"), t.get("be"), t.get("result_r")), "sections": secs,
            "chart": chart, "no_chart": None if bars else "свечи H4 этого периода недоступны"}


def _exit_main(t, sym, fill, close):
    o = t.get("outcome") or t.get("status")
    out = [f"Закрыта {R.OUTCOME_RU.get(_kind_out(t), o)} по {_px(t.get('exit_price'), sym)}." if t.get("status") == "closed" else f"Сделка ещё в работе: {t.get('status')}."]
    if fill and close:
        out.append(f"В сделке {(close - fill) / 86400:.1f} дн. ({int((close - fill) // H4)} свечей H4).")
    if t.get("result_r") is not None:
        c = (t.get("cost") or {}).get("cost_r")
        out.append(f"Результат {t['result_r']:+.2f}R" + (f" (издержки брокера {c:.2f}R)." if c else "."))
    an = t.get("analysis") or {}
    if an.get("mfe") is not None:
        out.append(f"Максимальный ход цены в плюс до выхода — {an['mfe']:.2f}R.")
    for e in t.get("events") or []:
        if e.get("event") in ("cancel", "gap_skip", "manual_close") and e.get("reason"):
            out.append(f"Причина: {e['reason']}.")
    return out


async def _overlay_secs(t):
    import atsim
    sim = await atsim.run()
    out = []
    ov = {**sim["grid_r"], **sim["guard_r"]}.get(t["id"])
    if ov is not None and t.get("result_r") is not None and abs(ov - t["result_r"]) > 1e-6:
        out.append(f"В «как в автоторговле» результат с сеткой / целью W / «По графику» / защитой маржи: {ov:+.2f}R вместо {t['result_r']:+.2f}R.")
    if t["id"] in set(sim["excluded_main"]):
        out.append("Автоторговля эту сделку не взяла бы (лимиты, отключённая связка или защита маржи).")
    cg = t.get("cgrid") or {}
    if cg.get("lv"):
        out.append(f"«По графику»: части на {', '.join(f'+{x:g}R' for x in cg['lv'])} (зона разворота {cg['zone'][0]:g}–{cg['zone'][1]:g}R) → {cg['r']:+.2f}R.")
    o = await db.ea_orders.find_one({"ref": t["id"]}, {"_id": 0, "oid": 1, "status": 1, "grid_levels": 1, "tp": 1, "lots": 1, "profit": 1, "bybit": 1})
    if o:
        out.append(f"У брокера ({'Bybit' if o.get('bybit') else 'MT5'}): ордер {o['oid']}, статус {o['status']}" + (f", лот {o['lots']:g}" if o.get("lots") else "")
                   + (f", прибыль {o['profit']:+.2f} $" if o.get("profit") is not None else "") + (f", частей сетки {len(o['grid_levels']) + 1}" if o.get("grid_levels") else "") + ".")
    return [{"key": "auto", "title": "Автоторговля и модули поверх движка", "items": out}] if out else []


def _bar(b):
    return {"t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"]}


def _chart_main(t, bars, full, i, lg, e, sl0, tp):
    lines = [{"price": e, "color": "#3b82f6", "label": "вход"}, {"price": sl0, "color": "#ef4444", "label": "стоп"}, {"price": tp, "color": "#10b981", "label": "тейк"}]
    boxes, marks = [], []
    t0 = _setup_bar(t)
    if t["strategy"] in ("R-A", "R-C") and t.get("range_key"):
        hi, lo = (float(x) for x in t["range_key"].split("|"))
        boxes.append({"t0": bars[0]["t"], "t1": t0, "top": hi, "bottom": lo, "color": "#a3a3a3", "label": "диапазон H4"})
    elif i is not None and i >= 2:
        b, b2 = full[i], full[i - 2]
        top, bot = (b["l"], b2["h"]) if lg else (b2["l"], b["h"])
        if top > bot:
            boxes.append({"t0": b2["t"], "t1": b["t"] + 6 * H4, "top": top, "bottom": bot, "color": "#eab308", "label": "H4 FVG"})
    fill, close = _times(t)
    marks.append({"t": t0, "pos": "above" if lg else "below", "color": "#eab308", "text": "сигнал"})
    if fill:
        marks.append({"t": fill, "pos": "below" if lg else "above", "color": "#3b82f6", "text": "вход"})
    if close and t.get("status") == "closed":
        marks.append({"t": close, "pos": "above" if lg else "below", "color": "#10b981" if (t.get("result_r") or 0) > 0 else "#ef4444",
                      "text": f"выход {t.get('result_r', 0):+.2f}R"})
    if t.get("exit_price") is not None and t.get("be"):
        lines.append({"price": e, "color": "#a3a3a3", "label": "безубыток"})
    cg = t.get("cgrid") or {}
    for k, x in enumerate(cg.get("lv") or []):
        lines.append({"price": e + (1 if lg else -1) * x * abs(e - sl0), "color": "#f59e0b", "label": f"по графику {k + 1}", "dash": True})
    return {"bars": [_bar(b) for b in bars], "lines": lines, "boxes": boxes, "marks": sorted(marks, key=lambda m: m["t"])}


def _summary(out, be, r):
    if r is None:
        return "Сделка ещё в работе."
    o = "в безубыток" if out == "sl" and be and abs(r) < 0.3 else R.OUTCOME_RU.get(out, out or "")
    return f"Закрыта {o}: {r:+.2f}R."


async def _bo(e):
    import breakout as bo
    from bo_analysis import KIND_RU
    tr, sym = e.get("trade") or {}, e["symbol"]
    lg = tr.get("direction") == "long"
    cfg = await bo.config()
    rules = R.bo_rules(cfg, bo.entry_params(cfg))
    t0 = tr.get("order_t") or e.get("bar_t")
    t1 = tr.get("exit_t") or t0
    win = await _window(sym, e.get("bar_t") or t0, t1)
    bars, full = win if win else ([], [])
    risk = abs((tr.get("entry") or 0) - (tr.get("sl") or 0))
    i = _at(full, t0) if full and t0 else None
    a = atr(full[: i + 1]) if i else None
    z = e.get("fvg") or {}
    ph = (e.get("phase") or {}).get("phase") or "undefined"
    an = e.get("analysis") or {}
    exit_ = [f"Закрыта {R.OUTCOME_RU.get(tr.get('status'), tr.get('status'))}: {tr['result_r']:+.2f}R." if tr.get("result_r") is not None else f"Статус: {tr.get('status')}."]
    if tr.get("entry_t") and tr.get("exit_t"):
        exit_.append(f"В сделке {(tr['exit_t'] - tr['entry_t']) / 86400:.1f} дн. ({int((tr['exit_t'] - tr['entry_t']) // H4)} свечей H4).")
    if an.get("mfe") is not None:
        exit_.append(f"Максимальный ход цены в плюс — {an['mfe']:.2f}R.")
    secs = [
        {"key": "context", "title": "Рынок", "items": [f"Фаза недельного графика: {_phase(ph, (e.get('phase') or {}).get('bias'))}.", R.PHASE_WHY.get(ph, "")]},
        {"key": "why", "title": "Почему пробой", "items": [f"Свеча H4 {_d(e.get('bar_t'))} UTC пробила {'нижний' if e.get('side') == 'down' else 'верхний'} недельный фрактал {_px(e.get('level'), sym)}.",
                                                           f"Сценарий: {KIND_RU.get(e.get('kind'), e.get('kind'))} — {e.get('why') or ''}.",
                                                           *rules["entry"]]},
        {"key": "entry", "title": "Вход", "items": [f"{'Покупка' if lg else 'Продажа'} {'по рынку' if tr.get('mode') == 'market' else 'лимиткой'} по {_px(tr.get('entry'), sym)}, {_d(tr.get('entry_t'))} UTC.",
                                                     f"H4 FVG {_px(z.get('bottom'), sym)}–{_px(z.get('top'), sym)}, подтверждён {_d(z.get('confirmed_t'))} UTC." if z else "FVG не найден."]},
        {"key": "stop", "title": "Стоп", "items": [f"Стоп {_px(tr.get('sl'), sym)} ({tr.get('sl_label') or 'H4 фрактал'}) — {_dist(risk, sym)}" + (f" ({risk / a:.2f}×ATR H4)." if a else "."), *rules["stop"]]},
        {"key": "take", "title": "Тейк", "items": [f"Тейк {_px(tr.get('tp'), sym)} ({tr.get('tp_label') or 'цель'}) — R:R 1:{(tr.get('rr') or 0):.2f}.", *rules["take"]]},
        {"key": "exit", "title": "Выход", "items": exit_},
        {"key": "filters", "title": "Фильтры пробоев сейчас", "items": rules["filters"]},
    ]
    chart = None
    if bars:
        lines = [{"price": tr.get("entry"), "color": "#3b82f6", "label": "вход"}, {"price": tr.get("sl"), "color": "#ef4444", "label": "стоп"},
                 {"price": tr.get("tp"), "color": "#10b981", "label": "тейк"}, {"price": e.get("level"), "color": "#a855f7", "label": "W фрактал", "dash": True}]
        boxes = [{"t0": z["t"] - 2 * H4, "t1": (z.get("confirmed_t") or z["t"]) + 6 * H4, "top": z["top"], "bottom": z["bottom"], "color": "#eab308", "label": "H4 FVG"}] if z.get("t") else []
        marks = [m for m in ({"t": e.get("bar_t"), "pos": "above" if e.get("side") == "up" else "below", "color": "#a855f7", "text": "пробой"},
                             {"t": tr.get("entry_t"), "pos": "below" if lg else "above", "color": "#3b82f6", "text": "вход"},
                             {"t": tr.get("exit_t"), "pos": "above" if lg else "below", "color": "#10b981" if (tr.get("result_r") or 0) > 0 else "#ef4444",
                              "text": f"выход {(tr.get('result_r') or 0):+.2f}R"}) if m["t"]]
        chart = {"bars": [_bar(b) for b in bars], "lines": [x for x in lines if x["price"] is not None], "boxes": boxes, "marks": sorted(marks, key=lambda m: m["t"])}
    return {"title": f"{e.get('name') or sym} · {R.name('BO')}", "direction": tr.get("direction"), "summary": _summary(tr.get("status"), False, tr.get("result_r")),
            "sections": secs, "chart": chart, "no_chart": None if bars else "свечи H4 этого периода недоступны"}


async def trade(kind, tid):
    t0 = time.time()
    if kind == "bo":
        e = await db.breakouts.find_one({"id": tid}, {"_id": 0, "charts": 0})
        if not e:
            raise LookupError("пробой не найден")
        if (e.get("trade") or {}).get("entry") is None:
            raise LookupError("по этому пробою сделки не было")
        out = await _bo(e)
    else:
        t = await db.trades.find_one({"id": tid}, {"_id": 0, "grid": 0})
        if not t:
            raise LookupError("сделка не найдена")
        out = await _main(t)
    return {**out, "secs": round(time.time() - t0, 2)}
