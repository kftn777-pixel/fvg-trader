"""Free advisor (no AI): 4 h scenarios and advice from structure, momentum, the instrument's own history and the economic calendar."""
import math
from datetime import datetime, timedelta, timezone

DIR_RU = {"long": "лонг", "short": "шорт"}


def _clip(x, a=-1.0, b=1.0):
    return max(a, min(b, x))


def news_soon(f, hours, imp=("high",)):
    lim = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()
    return [e for e in f["calendar"]["upcoming"] if e["at"] <= lim and e["imp"] in imp]


def _msk(iso):
    return (datetime.fromisoformat(iso.replace("Z", "+00:00")) + timedelta(hours=3)).strftime("%H:%M")


def _score(f):
    m, why = f["market"], []
    s = 0.45 * _clip(m["mom_24h_atr"] / 2)
    if abs(m["mom_24h_atr"]) >= 0.5:
        why.append(f"импульс за 24 ч {m['mom_24h_atr']:+} ATR")
    b = {"up": 1, "down": -1}.get(m["bias_w"], 0)
    s += 0.35 * b
    if b:
        why.append(f"неделя: {'рост' if b > 0 else 'снижение'} ({m['phase_w']})")
    s += 0.3 * _clip(m["d_slope_10d_atr"] / 3)
    for z in f["levels"]["inside_fvg"]:
        s += 0.2 if z["dir"] == "bull" else -0.2
        why.append(f"цена в {'бычьем' if z['dir'] == 'bull' else 'медвежьем'} {z['tf']} FVG")
    cont = f["history"].get("continuation_4h_pct")
    if cont is not None and abs(m["mom_24h_atr"]) > 0.5:
        s += 0.4 * (cont - 50) / 50 * (1 if m["mom_24h_atr"] > 0 else -1)
        why.append(f"в истории импульс продолжался в {cont}% случаев")
    return s, why


def _levels(f, side):
    lv, ps = f["levels"], f["positions"]
    if side == "up":
        return [lv["h4_fractal_up"], lv["w_fractal_up"]] + [z["bottom"] for z in lv["fvg_above"]] + \
            [x["tp"] for x in ps if x["direction"] == "long"] + [x["sl"] for x in ps if x["direction"] == "short"]
    return [lv["h4_fractal_down"], lv["w_fractal_down"]] + [z["top"] for z in lv["fvg_below"]] + \
        [x["tp"] for x in ps if x["direction"] == "short"] + [x["sl"] for x in ps if x["direction"] == "long"]


def _near(f, side, lo, hi):
    p = f["price"]
    xs = [x for x in _levels(f, side) if x and lo <= abs(x - p) <= hi and (x > p if side == "up" else x < p)]
    return (min(xs) if side == "up" else max(xs)) if xs else None


def _probs(s, f):
    pu = 1 / (1 + math.exp(-2.2 * s))
    vr = f["market"]["vol_ratio"] or 1
    flat = _clip(0.32 - 0.2 * (vr - 1) - (0.12 if news_soon(f, 4) else 0), 0.1, 0.45)
    up, down = round((1 - flat) * pu * 100), round((1 - flat) * (1 - pu) * 100)
    return up, down, 100 - up - down


def scenarios(f):
    p, a, dg = f["price"], f["market"]["atr_h4"] or f["price"] * 0.002, f["digits"]
    s, why = _score(f)
    up, down, flat = _probs(s, f)
    rd = lambda x: round(x, dg)  # noqa: E731
    tu = _near(f, "up", 0.5 * a, 2.5 * a) or p + a
    td = _near(f, "down", 0.5 * a, 2.5 * a) or p - a
    iu = _near(f, "down", 0.3 * a, 1.5 * a) or p - 0.7 * a
    idn = _near(f, "up", 0.3 * a, 1.5 * a) or p + 0.7 * a
    out = [{"name": f"Рост к {rd(tu)}", "dir": "up", "prob": up, "target": rd(tu), "invalid": rd(iu), "text": f"пока цена выше {rd(iu)}"},
           {"name": f"Снижение к {rd(td)}", "dir": "down", "prob": down, "target": rd(td), "invalid": rd(idn), "text": f"пока цена ниже {rd(idn)}"},
           {"name": f"Боковик {rd(p - 0.5 * a)}–{rd(p + 0.5 * a)}", "dir": "flat", "prob": flat, "target": None, "invalid": None, "text": "без выхода за ±0.5 ATR H4"}]
    return sorted(out, key=lambda x: -x["prob"]), why


def _advice(f, main):
    pos = f["positions"][0]
    r, d = pos["r_now"] or 0, pos["direction"]
    opp = main["dir"] in ("up", "down") and (main["dir"] == "up") != (d == "long")
    against = opp and main["prob"] >= 45
    hist = f["history"].get(next((k for k in f["history"] if k.startswith("strategy_")), "pair_all"), {})
    soon = news_soon(f, 2)
    lv = f["levels"]["h4_fractal_down" if d == "long" else "h4_fractal_up"]
    tight = lv if lv and pos["sl"] and ((d == "long" and pos["sl"] < lv < f["price"]) or (d == "short" and f["price"] < lv < pos["sl"])) else None
    if soon and r >= 0.5:
        return "partial", f"Зафиксировать часть до новости «{soon[0]['title']}» ({soon[0]['ccy']}, {_msk(soon[0]['at'])} МСК): прибыль {r:+}R"
    if against and r < 0 and (hist.get("expectancy") or 0) < 0 and hist.get("n", 0) >= 10:
        return "close", f"Рассмотреть выход: главный сценарий против позиции ({main['prob']}%), у связки отрицательное матожидание {hist['expectancy']}R"
    if r >= 1 and not pos["be_moved"]:
        return "be", f"Перенести стоп в безубыток ({pos['entry']}): прибыль уже {r:+}R"
    if against and tight:
        return "tighten", f"Ужать стоп за H4 фрактал {round(tight, f['digits'])}: сценарий против позиции {main['prob']}%"
    if against:
        return "hold", f"Держать {DIR_RU[d]} со стопом {pos['sl']}: сценарий против позиции {main['prob']}%, но уровня, чтобы ужать стоп, рядом нет"
    if opp:
        return "hold", f"Держать {DIR_RU[d]}: перевес против позиции слабый ({main['prob']}%), стоп {pos['sl']} не трогать"
    if main["dir"] == "flat":
        return "hold", f"Держать {DIR_RU[d]}: вероятнее боковик ({main['prob']}%), цель {pos['tp']} остаётся"
    return "hold", f"Держать {DIR_RU[d]}: главный сценарий в пользу позиции ({main['prob']}%), цель {pos['tp']}"


def forecast(f):
    sc, why = scenarios(f)
    adv, txt = _advice(f, sc[0])
    soon = news_soon(f, 6, ("high", "medium"))
    note = "; ".join(f"{e['title']} ({e['ccy']}, {_msk(e['at'])} МСК{', высокая' if e['imp'] == 'high' else ''})" for e in soon[:3])
    return {"symbol": f["symbol"], "advice": adv, "advice_text": txt, "why": "; ".join(why) or "явного перевеса нет", "news_note": note, "scenarios": sc}
