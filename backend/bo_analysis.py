"""Breakout self-analysis: leaks by slice + filter packages (what-if on closed trades, walk-forward check) with apply/rollback."""
from collections import defaultdict
from datetime import datetime, timezone
from core import db, new_id, now_iso, PHASE_NAMES, MIN_SAMPLE
from stats import metrics
import breakout as bo

TRAIN = 0.7
LEAK_MIN = 15
DEFAULT_FILTERS = {"kinds": ["continuation", "false_break"], "agree_only": False, "min_rr": 2.0, "phases_off": [], "beyond_only": False, "beyond_pairs": None, "vision_only": False, "vision_pairs": []}
KIND_RU = {"continuation": "Продолжение", "false_break": "Ложный пробой"}
WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def filters(cfg):
    return {**DEFAULT_FILTERS, **cfg.get("filters", {})}


def agree(e):
    return bool(e.get("fvg")) and (e["fvg"]["dir"] == "bull") == (e["direction"] == "up")


def beyond(e):
    """First H4 FVG lies entirely beyond the broken W fractal, in the break direction (bear below a low / bull above a high)."""
    z = e.get("fvg")
    if not z:
        return False
    return z["dir"] == "bear" and z["top"] < e["level"] if e["side"] == "down" else z["dir"] == "bull" and z["bottom"] > e["level"]


def passes(e, f, muted=(), stage="trade"):
    if e["symbol"] in muted or e["kind"] not in f["kinds"] or (e.get("phase") or {}).get("phase") in f["phases_off"]:
        return False
    if stage == "break":
        return True
    tr = e.get("trade") or {}
    if f["agree_only"] and not agree(e):
        return False
    if f.get("beyond_only") and e.get("fvg") and not beyond(e) and (f.get("beyond_pairs") is None or e["symbol"] in f["beyond_pairs"]):
        return False
    if f.get("vision_only") and e["symbol"] in (f.get("vision_pairs") or []) and (e.get("vision") or {}).get("agree") is False:
        return False
    return not tr.get("rr") or tr["rr"] >= f["min_rr"]


def _closed(evs):
    return sorted([e for e in bo.dedupe(evs) if (e.get("trade") or {}).get("status") in bo.CLOSED], key=lambda e: e["bar_t"])


def _dims(e):
    tr = e["trade"]
    rr = tr["rr"]
    return [("Тип пробоя", KIND_RU[e["kind"]]), ("Фаза", PHASE_NAMES.get(e["phase"]["phase"], e["phase"]["phase"])),
            ("Пробой", "вверх" if e["side"] == "up" else "вниз"), ("H4 FVG", "по сценарию" if agree(e) else "против сценария"),
            ("R:R", "2–3" if rr < 3 else "3–4" if rr < 4 else "4+"), ("Стоп", tr["sl_label"]),
            ("День недели", WD[datetime.fromtimestamp(e["bar_t"], timezone.utc).weekday()]), ("Инструмент", e["name"])]


def _score(trades, f, muted):
    return metrics([e["trade"]["result_r"] for e in trades if passes(e, f, muted)])


def _split(trades):
    k = int(len(trades) * TRAIN)
    return trades[:k], trades[k:]


def _candidates(f, muted, train):
    out = []
    for k in ("continuation", "false_break"):
        if f["kinds"] != [k]:
            out.append(("kinds", [k], f"Только «{KIND_RU[k]}»", None))
    if not f["agree_only"]:
        out.append(("agree_only", True, "Только H4 FVG по сценарию", None))
    if not f.get("beyond_only"):
        out.append(("beyond_only", True, "Только FVG целиком за уровнем пробоя", None))
    for rr in (2.5, 3.0, 4.0):
        if rr > f["min_rr"]:
            out.append(("min_rr", rr, f"Мин. R:R сделки {rr}", None))
    by_ph = defaultdict(list)
    by_sym = defaultdict(list)
    for e in train:
        if passes(e, f, muted):
            by_ph[e["phase"]["phase"]].append(e["trade"]["result_r"])
            by_sym[e["symbol"]].append(e["trade"]["result_r"])
    for ph, rs in by_ph.items():
        m = metrics(rs)
        if m["n"] >= 10 and m["expectancy"] < 0 and ph not in f["phases_off"]:
            out.append(("phases_off", f["phases_off"] + [ph], f"Без фазы «{PHASE_NAMES.get(ph, ph)}»", None))
    bad = [s for s, rs in by_sym.items() if metrics(rs)["n"] >= 10 and metrics(rs)["expectancy"] < 0 and s not in muted]
    if bad:
        out.append(("muted", None, f"Отключить {len(bad)} убыточных инструментов", bad))
    return out


def optimize(trades, f0, muted0, allow_mute=True):
    train, test = _split(trades)
    f, muted, steps = dict(f0), list(muted0), []
    best = _score(train, f, muted)
    for _ in range(6):
        pick = None
        for key, val, label, add in _candidates(f, muted, train):
            if key == "muted" and not allow_mute:
                continue
            nf, nm = ({**f, key: val}, muted) if key != "muted" else (f, sorted(set(muted) | set(add)))
            sc = _score(train, nf, nm)
            if sc["n"] >= MIN_SAMPLE and sc["total_r"] > best["total_r"] + 1 and (not pick or sc["total_r"] > pick[0]["total_r"]):
                pick = (sc, nf, nm, label)
        if not pick:
            break
        best, f, muted = pick[0], pick[1], pick[2]
        steps.append(pick[3])
    return {"filters": f, "muted": muted, "steps": steps, "split_t": test[0]["bar_t"] if test else None,
            "base": {"train": _score(train, f0, muted0), "test": _score(test, f0, muted0)},
            "cand": {"train": _score(train, f, muted), "test": _score(test, f, muted)}}


def _leaks(trades):
    g = defaultdict(list)
    for e in trades:
        for d in _dims(e):
            g[d].append(e["trade"]["result_r"])
    rows = [{"dim": k[0], "value": k[1], **metrics(v)} for k, v in g.items() if len(v) >= LEAK_MIN]
    return (sorted([r for r in rows if r["expectancy"] < 0], key=lambda r: r["total_r"])[:12],
            sorted([r for r in rows if r["expectancy"] > 0], key=lambda r: -r["total_r"])[:12])


def _recs(trades, f, muted):
    base = _score(trades, f, muted)
    train, test = _split(trades)
    tb = _score(test, f, muted)
    out = []
    for key, val, label, add in _candidates(f, muted, train):
        nf, nm = ({**f, key: val}, muted) if key != "muted" else (f, sorted(set(muted) | set(add)))
        sc = _score(trades, nf, nm)
        d = round(sc["total_r"] - base["total_r"], 2)
        if sc["n"] >= MIN_SAMPLE and d > 0:
            tc = _score(test, nf, nm)
            ok = tc["total_r"] > tb["total_r"]
            out.append({"text": f"{label}: вся история {base['total_r']:+.1f}R → {sc['total_r']:+.1f}R ({d:+.1f}R), сделок {base['n']} → {sc['n']}, PF {base['pf']} → {sc['pf']}"
                                f" · последние 30%: {tb['total_r']:+.1f}R → {tc['total_r']:+.1f}R {'✓ подтверждается' if ok else '✗ не подтверждается'}",
                        "delta": d, "oos_ok": ok, "severity": "high" if ok and d >= 10 else "mid"})
    return sorted(out, key=lambda r: -r["delta"])[:8]


TAGS = {"clean_win": "Чистая прибыль", "early_tp": "После тейка цена прошла ещё ≥1R", "stop_hunt": "Стоп сняли — затем цена дошла до тейка",
        "near_miss": "Почти дошла до тейка (≥80%), потом стоп", "instant_loss": "Сразу против (MFE < 0.3R)",
        "plain_loss": "Обычный стоп", "timeout": "Закрыта по времени"}
CF = {"actual": "Факт", "wide_sl": "Стоп шире ×1.5", "fixed2": "Тейк 2R", "fixed3": "Тейк 3R", "next_zone": "Следующий D/W FVG"}


def _tags(trades):
    g = defaultdict(list)
    for e in trades:
        if e.get("analysis"):
            g[e["analysis"]["tag"]].append(e["trade"]["result_r"])
    return {k: {"label": v, **metrics(g.get(k, []))} for k, v in TAGS.items()}


def _cf(trades, f, muted):
    _, test = _split(trades)
    rows = [e for e in trades if e.get("analysis") and passes(e, f, muted)]
    test = [e for e in test if e.get("analysis") and passes(e, f, muted)]
    out = {}
    for k in CF:
        a = [e["analysis"]["cf"][k] for e in rows if e["analysis"]["cf"].get(k) is not None]
        b = [e["analysis"]["cf"][k] for e in test if e["analysis"]["cf"].get(k) is not None]
        out[k] = {"label": CF[k], "all": metrics(a), "test": metrics(b)}
    return out


def _cf_recs(cf):
    act, recs = cf["actual"], []
    for k, v in cf.items():
        if k == "actual" or v["all"]["n"] < MIN_SAMPLE:
            continue
        d, dt = v["all"]["total_r"] - act["all"]["total_r"], v["test"]["total_r"] - act["test"]["total_r"]
        if d > 3:
            ok = dt > 0
            recs.append({"text": f"{v['label']}: вся история {act['all']['total_r']:+.1f}R → {v['all']['total_r']:+.1f}R, последние 30%: "
                                 f"{act['test']['total_r']:+.1f}R → {v['test']['total_r']:+.1f}R {'✓ подтверждается' if ok else '✗ не подтверждается'}"
                                 " (меняет построение сделки)", "delta": round(d, 2), "oos_ok": ok, "severity": "high" if ok else "mid"})
    return recs


async def _load():
    cfg = await bo.config()
    evs = await db.breakouts.find({}, {"_id": 0}).to_list(100000)
    return cfg, _closed(evs)


async def analysis():
    cfg, trades = await _load()
    f, muted = filters(cfg), cfg["muted"]
    active = [e for e in trades if passes(e, f, muted)]
    leaks, edges = _leaks(active)
    cf = _cf(trades, f, muted)
    return {"tags": _tags(active), "cf": cf, "recommendations_cf": _cf_recs(cf),"at": now_iso(), "filters": f, "muted": muted, "total": _score(trades, f, muted), "all": _score(trades, DEFAULT_FILTERS, []),
            "leaks": leaks, "edges": edges, "recommendations": _recs(trades, f, muted), "leak_min": LEAK_MIN, "min_sample": MIN_SAMPLE}


def _fmt(key, v):
    if key == "kinds":
        return ", ".join(KIND_RU[k] for k in v)
    if key == "phases_off":
        return ", ".join(PHASE_NAMES.get(p, p) for p in v) or "—"
    if key in ("agree_only", "beyond_only"):
        return "да" if v else "нет"
    return v


LABELS = {"kinds": "Типы пробоя", "agree_only": "Только FVG по сценарию", "beyond_only": "FVG за уровнем пробоя", "min_rr": "Мин. R:R", "phases_off": "Исключённые фазы"}


async def propose(trigger="manual"):
    cfg, trades = await _load()
    f0, m0 = filters(cfg), cfg["muted"]
    res = optimize(trades, f0, m0)
    if not res["cand"]["test"]["total_r"] > res["base"]["test"]["total_r"]:
        res = optimize(trades, f0, m0, allow_mute=False)
    changes = [{"key": k, "label": LABELS[k], "from": _fmt(k, f0[k]), "to": _fmt(k, res["filters"][k])} for k in LABELS if res["filters"][k] != f0[k]]
    added = [x for x in res["muted"] if x not in m0]
    b, c = res["base"]["test"], res["cand"]["test"]
    empty = not changes and not added
    passed = c["n"] >= MIN_SAMPLE and c["total_r"] > b["total_r"]
    pkg = {"id": new_id(), "created_at": now_iso(), "trigger": trigger, "changes": changes, "steps": res["steps"],
           "blocked_added": added, "blocked_removed": [], "metrics": {"base": res["base"], "cand": res["cand"]},
           "split_time": datetime.fromtimestamp(res["split_t"], timezone.utc).isoformat() if res["split_t"] else None,
           "evals": len(res["steps"]), "params_after": {"filters": res["filters"], "muted": res["muted"]},
           "status": "rejected_auto" if empty or not passed else "proposed",
           "reason": "улучшений не найдено" if empty else (None if passed else "не прошёл проверку на последних 30% истории")}
    if pkg["status"] == "proposed":
        await db.bo_packages.update_many({"status": "proposed", "kind": {"$ne": "entry"}}, {"$set": {"status": "expired", "reason": "заменён более новым предложением"}})
    await db.bo_packages.insert_one(dict(pkg))
    pkg.pop("_id", None)
    return pkg


def _kind(pkg):
    return {"kind": "entry"} if pkg.get("kind") == "entry" else {"kind": {"$ne": "entry"}}


def _keys(pkg):
    return ["entry"] if pkg.get("kind") == "entry" else ["filters", "muted"]


async def apply(pid, auto=False):
    pkg = await db.bo_packages.find_one({"id": pid}, {"_id": 0})
    if not pkg or pkg["status"] not in ("proposed", "rolled_back"):
        return None
    before = bo.snapshot(await bo.config())
    what = "входа" if pkg.get("kind") == "entry" else "фильтров"
    await bo.save_config(pkg["params_after"], reason=f"{'авто-применён' if auto else 'применён'} пакет {what}: {'; '.join(pkg.get('steps') or [])}")
    await db.bo_packages.update_many({"status": "applied", **_kind(pkg)}, {"$set": {"status": "superseded"}})
    await db.bo_packages.update_one({"id": pid}, {"$set": {"status": "applied", "applied_at": now_iso(), "params_before": before, "auto": auto}})
    return await db.bo_packages.find_one({"id": pid}, {"_id": 0})


async def rollback(pid):
    pkg = await db.bo_packages.find_one({"id": pid}, {"_id": 0})
    if not pkg or pkg["status"] not in ("applied", "superseded") or not pkg.get("applied_at"):
        return None
    pb = pkg["params_before"]
    await bo.save_config({k: pb[k] for k in _keys(pkg) if k in pb}, reason=f"откат пакета {'входа' if pkg.get('kind') == 'entry' else 'фильтров'} от {pkg['applied_at'][:10]}")
    at = now_iso()
    await db.bo_packages.update_many({"status": {"$in": ["applied", "superseded"]}, "applied_at": {"$gte": pkg["applied_at"]}, **_kind(pkg)},
                                     {"$set": {"status": "rolled_back", "rolled_back_at": at}})
    prev = await db.bo_packages.find_one({"status": "superseded", "applied_at": {"$lt": pkg["applied_at"]}, **_kind(pkg)}, sort=[("applied_at", -1)])
    if prev:
        await db.bo_packages.update_one({"id": prev["id"]}, {"$set": {"status": "applied"}})
    return await db.bo_packages.find_one({"id": pid}, {"_id": 0})


async def reject(pid):
    r = await db.bo_packages.update_one({"id": pid, "status": "proposed"}, {"$set": {"status": "rejected"}})
    return r.modified_count == 1


def _similar(ev, trades):
    tr = ev["trade"]
    with_bias = (ev["phase"].get("bias") == "up") == (tr["direction"] == "long") if ev["phase"].get("bias") else None
    def same(e):
        b = e["phase"].get("bias")
        wb = (b == "up") == (e["trade"]["direction"] == "long") if b else None
        return e["id"] != ev["id"] and e["kind"] == ev["kind"] and agree(e) == agree(ev) and wb == with_bias
    return metrics([e["trade"]["result_r"] for e in trades if same(e)]), with_bias


def entry_note(ev, trades, f=None):
    """Short rationale for the trade direction with pros/cons, similar-setup history and verdict."""
    tr = ev.get("trade") or {}
    if not tr.get("rr"):
        return None
    f = f or DEFAULT_FILTERS
    lg = tr["direction"] == "long"
    d = "LONG" if lg else "SHORT"
    z = ev["fvg"]
    pros, cons = [], []
    lines = [f"{d}, потому что первый H4 FVG после пробоя — {'бычий' if lg else 'медвежий'} ({bo.fp(z['bottom'])}–{bo.fp(z['top'])}): сделка открывается только в сторону этого имбаланса."]
    back = (ev["side"] == "up") != lg
    lines.append(f"Пробит W фрактал {'↑' if ev['side'] == 'up' else '↓'} {bo.fp(ev['level'])}; {'вход против пробоя — ставка на возврат (ложный пробой)' if back else 'вход по направлению пробоя — ставка на продолжение'}.")
    (pros if agree(ev) else cons).append(f"FVG {'совпадает' if agree(ev) else 'не совпадает'} со сценарием «{KIND_RU[ev['kind']]} {ev['arrow']}»")
    (pros if beyond(ev) else cons).append(f"FVG {'целиком' if beyond(ev) else 'не целиком'} {'ниже' if ev['side'] == 'down' else 'выше'} пробитого уровня {bo.fp(ev['level'])}"
                                          + ("" if beyond(ev) or (z["dir"] == "bear") == (ev["side"] == "down") else " (FVG против пробоя)"))
    sim, wb = _similar(ev, trades)
    ph = PHASE_NAMES.get(ev["phase"]["phase"], ev["phase"]["phase"])
    if wb is None:
        cons.append(f"фаза «{ph}» без направления")
    else:
        (pros if wb else cons).append(f"{'по направлению' if wb else 'против направления'} фазы «{ph} {'↑' if ev['phase']['bias'] == 'up' else '↓'}»")
    (pros if tr["rr"] >= 2 else cons).append(f"R:R 1:{tr['rr']} {'≥' if tr['rr'] >= 2 else '<'} 2")
    if ev["phase"]["phase"] in f["phases_off"] or ev["phase"]["phase"] == "range":
        cons.append("боковик — по истории слабее")
    risk = abs(tr["entry"] - tr["sl"])
    lines.append(f"Стоп {bo.fp(tr['sl'])} за {tr['sl_label']} (риск {bo.fp(risk)}), тейк {bo.fp(tr['tp'])} — {tr['tp_label']}.")
    if sim["n"]:
        lines.append(f"Похожие сделки (тот же тип, FVG {'по сценарию' if agree(ev) else 'против сценария'}, {'по фазе' if wb else 'против фазы' if wb is not None else 'фаза без направления'}): "
                     f"{sim['n']} шт · винрейт {sim['winrate']}% · {sim['total_r']:+.1f}R · PF {sim['pf']}")
        (pros if sim["expectancy"] > 0 and sim["n"] >= 10 else cons if sim["n"] >= 10 else []).append(
            f"похожие сделки {'в плюсе' if sim['expectancy'] > 0 else 'в минусе'}")
    score = len(pros) - len(cons)
    verdict = "сильный" if score >= 2 else "средний" if score >= 0 else "слабый"
    return {"direction": d, "lines": lines, "pros": pros, "cons": cons, "similar": sim, "verdict": verdict}


async def entry_note_for(ev):
    cfg, trades = await _load()
    return entry_note(ev, trades, filters(cfg))


def note_text(n):
    if not n:
        return ""
    out = [f"<b>Анализ входа {n['direction']}</b> · вход <b>{n['verdict']}</b>"] + n["lines"]
    out += [f"➕ {p}" for p in n["pros"]] + [f"➖ {c}" for c in n["cons"]]
    return "\n".join(out)
