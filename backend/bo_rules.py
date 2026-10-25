"""Two-FVG rules after a W-fractal breakout: 2nd H4 FVG while the 1st-FVG trade is open -> keep / close / reverse (per-pair),
plus per-pair selection for the 'FVG beyond the broken level' filter."""
import asyncio
import logging
from collections import defaultdict
from core import db, new_id, now_iso
from stats import metrics
from analysis import atr
import breakout as bo
import bo_analysis as boa
import bo_dfvg
from tenant import PerUser

log = logging.getLogger("bo_rules")
SECOND_BARS = 30
MIN_PAIR = 3
MIN_PAIR_BEYOND = 5
CLOSED = ("tp", "sl", "timeout")
ACTIONS = {"switch": "закрыть и войти по 2-му FVG", "exit": "закрыть сделку по 1-му (не держать)"}
_state = PerUser({"running": False, "done": 0, "total": 0})


def _catalog():
    out = {}
    for k in (1.5, 2.0, 3.0):
        out[f"rev_{k:g}"] = {"label": f"2-й FVG против позиции и ≥{k:g}× первого", "action": "switch", "group": "reverse",
                             "cond": (lambda k: lambda f: not f["same"] and f["ratio"] >= k)(k)}
    groups = {"size": (("bigger", "больше 1-го", lambda f: f["ratio"] > 1), ("smaller", "меньше 1-го", lambda f: f["ratio"] <= 1)),
              "beyond": (("yes", "целиком за уровнем пробоя", lambda f: f["beyond2"]), ("no", "не за уровнем пробоя", lambda f: not f["beyond2"])),
              "agree": (("yes", "по сценарию", lambda f: f["agree2"]), ("no", "против сценария", lambda f: not f["agree2"]))}
    for dk, dl, dc in (("same", "в ту же сторону", lambda f: f["same"]), ("opp", "в обратную сторону", lambda f: not f["same"])):
        for g, vals in groups.items():
            for vk, vl, vc in vals:
                for act in ACTIONS:
                    out[f"{dk}_{g}_{vk}_{act}"] = {"label": f"2-й FVG {dl}, {vl}", "action": act, "group": "combo",
                                                   "cond": (lambda dc, vc: lambda f: dc(f) and vc(f))(dc, vc)}
    return out


CATALOG = _catalog()


def active(cfg, sym):
    rs = cfg.get("rules") or {}
    on = [(rid, r) for rid, r in rs.items() if r.get("on") and (rid in CATALOG or rid == bo_dfvg.RID) and sym in (r.get("pairs") or [])]
    return [rid for rid, r in sorted(on, key=lambda x: -(x[1].get("score") or 0))]


def second_fvg(h4, ev, E, base):
    z1 = ev["fvg"]
    k0 = bo._i(h4, max(z1["confirmed_t"], base["entry_t"]))
    end = min(len(h4), bo._i(h4, z1["confirmed_t"]) + SECOND_BARS + 1)
    if base.get("exit_t"):
        end = min(end, bo._i(h4, base["exit_t"]))
    for i in range(k0 + 1, end):
        a, b = h4[i - 2], h4[i]
        m = E["fvg_min_atr"] * atr(h4[max(0, i - 15): i + 1])
        if b["l"] > a["h"] and b["l"] - a["h"] >= m:
            return {"dir": "bull", "top": b["l"], "bottom": a["h"], "t": a["t"], "confirmed_t": b["t"]}
        if b["h"] < a["l"] and a["l"] - b["h"] >= m:
            return {"dir": "bear", "top": a["l"], "bottom": b["h"], "t": a["t"], "confirmed_t": b["t"]}
    return None


def features(ev, z2):
    z1 = ev["fvg"]
    s1 = z1["top"] - z1["bottom"]
    return {"same": z1["dir"] == z2["dir"], "ratio": round((z2["top"] - z2["bottom"]) / s1, 2) if s1 > 0 else 99,
            "beyond2": boa.beyond({**ev, "fvg": z2}), "agree2": (z2["dir"] == "bull") == (ev["direction"] == "up")}


def outcomes(ev, h4, d, w, E, base, z2):
    k2 = bo._i(h4, z2["confirmed_t"])
    px = h4[k2]["c"]
    risk = abs(base["entry"] - base["sl"])
    exit_r = round((px - base["entry"]) / risk * (1 if base["direction"] == "long" else -1), 2)
    tr2 = bo.build_trade(h4, d, w, ev, z2, E)
    if tr2.get("rr") and tr2["status"] in ("open", "pending"):
        tr2 = bo.walk_trade(h4, tr2)
    return px, exit_r, tr2


def effective(ev, h4, d, w, E, rules):
    base = ev.get("trade") or {}
    if not rules or not base.get("entry_t") or base["status"] not in ("open",) + CLOSED or not ev.get("fvg"):
        return None
    z2 = second_fvg(h4, ev, E, base)
    if not z2:
        return None
    f = features(ev, z2)
    rid = next((r for r in rules if CATALOG[r]["cond"](f)), None)
    if not rid:
        return None
    px, exit_r, tr2 = outcomes(ev, h4, d, w, E, base, z2)
    rule = {"id": rid, "label": CATALOG[rid]["label"], "action": CATALOG[rid]["action"], "z2": z2, "features": f,
            "exit_t": z2["confirmed_t"], "exit_price": px, "exit_r": exit_r}
    eff = {**base, "status": "rule_exit", "result_r": exit_r, "exit_t": z2["confirmed_t"], "rule": rule}
    if rule["action"] == "switch" and tr2.get("rr"):
        rule["trade2"] = tr2
        if tr2["status"] in CLOSED:
            eff.update(status=tr2["status"], result_r=round(exit_r + tr2["result_r"], 2), exit_t=tr2["exit_t"])
        elif tr2["status"] in ("open", "pending"):
            eff.update(status="open", result_r=None, exit_t=None)
    return eff


def _events_rows(h4, d, w, evs, E):
    rows = []
    for ev in evs:
        base = ev.get("base") or ev.get("trade") or {}
        if base.get("status") not in CLOSED or not base.get("entry_t") or not ev.get("fvg"):
            continue
        r = {"id": ev["id"], "symbol": ev["symbol"], "bar_t": ev["bar_t"], "keep": base["result_r"], "z2": None, "dv": None}
        dv = bo_dfvg.effective({**ev, "trade": base}, h4, d, w, E)
        if dv and dv["status"] != "dfvg_wait" and (dv["status"] in CLOSED or dv["status"] in bo_dfvg.STATUS):
            r["dv"] = {"st": dv["status"], "r": dv["result_r"] if dv["status"] in CLOSED else 0.0}
        z2 = second_fvg(h4, ev, E, base)
        if z2:
            _, exit_r, tr2 = outcomes(ev, h4, d, w, E, base, z2)
            r2 = tr2["result_r"] if tr2.get("rr") and tr2["status"] in CLOSED else 0
            r.update(z2=True, f=features(ev, z2), exit=exit_r, switch=round(exit_r + r2, 2))
        rows.append(r)
    return rows


def _delta(rows):
    return round(sum(r["d"] for r in rows), 2)


def _pairs(rows, min_n):
    by = defaultdict(list)
    for r in rows:
        by[r["symbol"]].append(r)
    return {s: {"n": len(v), "delta": _delta(v)} for s, v in by.items()}, [s for s, v in by.items() if len(v) >= min_n and _delta(v) > 0]


def _rule_report(rows_all, split, cond, action, min_n):
    m = [{**r, "d": r[action] - r["keep"]} for r in rows_all if r.get("z2") and cond(r["f"])]
    tr = [r for r in m if r["bar_t"] < split]
    te = [r for r in m if r["bar_t"] >= split]
    per, sel = _pairs(m, min_n)
    _, sel_tr = _pairs(tr, min_n)
    te_sel = [r for r in te if r["symbol"] in sel_tr]
    return {"n": len(m), "delta_all": _delta(m), "delta_train": _delta(tr), "delta_test": _delta(te),
            "keep_r": round(sum(r["keep"] for r in m), 2), "action_r": round(sum(r[action] for r in m), 2),
            "pairs": sorted(sel), "per_pair": per, "test_selected": {"n": len(te_sel), "delta": _delta(te_sel), "pairs": sorted(sel_tr)},
            "confirmed": len(te_sel) >= 3 and _delta(te_sel) > 0}


def _dfvg_report(rows, split):
    m = [{"symbol": r["symbol"], "bar_t": r["bar_t"], "keep": r["keep"], "with": r["dv"]["r"], "st": r["dv"]["st"],
          "d": round(r["dv"]["r"] - r["keep"], 2)} for r in rows if r.get("dv")]
    by = defaultdict(list)
    for r in m:
        by[r["symbol"]].append(r)
    per = {s: {"n": len(v), "delta": _delta(v), "entered": sum(1 for x in v if x["st"] in CLOSED), "cancelled": sum(1 for x in v if x["st"] not in CLOSED),
               "without": metrics([x["keep"] for x in v]), "with": metrics([x["with"] for x in v if x["st"] in CLOSED])} for s, v in by.items()}
    sel = [s for s, v in by.items() if len(v) >= MIN_PAIR and _delta(v) > 0]
    _, sel_tr = _pairs([r for r in m if r["bar_t"] < split], MIN_PAIR)
    te_sel = [r for r in m if r["bar_t"] >= split and r["symbol"] in sel_tr]
    return {"n": len(m), "events": len(rows), "entered": sum(1 for x in m if x["st"] in CLOSED), "cancelled": sum(1 for x in m if x["st"] not in CLOSED),
            "without": metrics([x["keep"] for x in m]), "with": metrics([x["with"] for x in m if x["st"] in CLOSED]),
            "delta_all": _delta(m), "delta_selected": _delta([r for r in m if r["symbol"] in sel]), "pairs": sorted(sel), "per_pair": per,
            "test_selected": {"pairs": sorted(sel_tr), "n": len(te_sel), "delta": _delta(te_sel)}, "confirmed": len(te_sel) >= 3 and _delta(te_sel) > 0}


async def run(trigger="manual"):
    if _state["running"]:
        return None
    _state.update(running=True, done=0, total=0)
    try:
        cfg = await bo.config()
        E, f, muted = bo.entry_params(cfg), {**boa.filters(cfg), "beyond_only": False}, cfg["muted"]
        evs = [e for e in boa._closed([{**e, "trade": e.get("base") or e.get("trade")} for e in
                                       await db.breakouts.find({}, {"_id": 0}).to_list(100000)]) if boa.passes(e, f, muted)]
        by = defaultdict(list)
        for e in evs:
            by[e["symbol"]].append(e)
        _state["total"] = len(by)
        rows = []
        for sym, sevs in by.items():
            try:
                h4, d, w = await bo._candles(sym, 3100)
                rows += await asyncio.to_thread(_events_rows, h4, d, w, sevs, E)
            except Exception as e:  # noqa: BLE001
                log.warning("rules %s: %s", sym, e)
            _state["done"] += 1
        split = evs[int(len(evs) * boa.TRAIN)]["bar_t"] if evs else 0
        rules = {}
        for rid, c in CATALOG.items():
            rules[rid] = {"label": c["label"], "action": c["action"], "action_label": ACTIONS[c["action"]], "group": c["group"],
                          **_rule_report(rows, split, c["cond"], c["action"], MIN_PAIR)}
        beyond_rows = [{"symbol": e["symbol"], "bar_t": e["bar_t"], "d": 0 if boa.beyond(e) else -e["trade"]["result_r"]} for e in evs]
        per, sel = _pairs(beyond_rows, MIN_PAIR_BEYOND)
        _, sel_tr = _pairs([r for r in beyond_rows if r["bar_t"] < split], MIN_PAIR_BEYOND)
        te_sel = [r for r in beyond_rows if r["bar_t"] >= split and r["symbol"] in sel_tr]
        rs = lambda xs: metrics([e["trade"]["result_r"] for e in xs])  # noqa: E731
        bpp = {s: {**v, "without": rs([e for e in by[s]]), "with": rs([e for e in by[s] if boa.beyond(e)])} for s, v in per.items()}
        beyond = {"pairs": sorted(sel), "per_pair": bpp, "test_selected": {"pairs": sorted(sel_tr), "n": len(te_sel), "delta": _delta(te_sel)},
                  "delta_selected": _delta([r for r in beyond_rows if r["symbol"] in sel]), "delta_all_pairs": _delta(beyond_rows)}
        dfvg = _dfvg_report(rows, split)
        rev = sorted((r for r in CATALOG if r.startswith("rev_")), key=lambda r: rules[r]["delta_train"], reverse=True)[0]
        doc = {"id": new_id(), "at": now_iso(), "trigger": trigger, "events": len(rows), "with_second": sum(1 for r in rows if r.get("z2")),
               "split_time": split, "rules": rules, "beyond": beyond, "dfvg": dfvg, "best_reverse": rev, "names": {s: bo.label(s) for s in by}}
        await db.bo_rules_runs.insert_one(dict(doc))
        doc.pop("_id", None)
        return doc
    except Exception:  # noqa: BLE001
        log.exception("rules analysis failed")
        return None
    finally:
        _state["running"] = False


async def last():
    return await db.bo_rules_runs.find_one({}, {"_id": 0}, sort=[("at", -1)])


async def set_rule(rid, on=None, pairs=None):
    cfg = await bo.config()
    if rid == "beyond":
        f = boa.filters(cfg)
        lr = await last()
        if pairs is None and on and f.get("beyond_pairs") is None and lr:
            pairs = lr["beyond"]["pairs"]
        nf = {**f, **({"beyond_only": on} if on is not None else {}), **({"beyond_pairs": pairs} if pairs is not None else {})}
        return await bo.save_config({"filters": nf}, reason=f"правило «FVG за уровнем пробоя»: {'вкл' if nf['beyond_only'] else 'выкл'} · пар {len(nf.get('beyond_pairs') or [])}")
    if rid not in CATALOG and rid != bo_dfvg.RID:
        return None
    rs = dict(cfg.get("rules") or {})
    cur = dict(rs.get(rid) or {"on": False, "pairs": []})
    lr = await last()
    rep = (lr.get("dfvg") if rid == bo_dfvg.RID else lr["rules"].get(rid)) if lr else None
    if pairs is None and on and not cur["pairs"]:
        cur["pairs"] = rep["pairs"] if rep else []
    if rep:
        cur["score"] = rep["delta_all"]
    if on is not None:
        cur["on"] = on
    if pairs is not None:
        cur["pairs"] = pairs
    rs[rid] = cur
    return await bo.save_config({"rules": rs}, reason=f"правило «{bo_dfvg.LABEL if rid == bo_dfvg.RID else CATALOG[rid]['label'] + ' → ' + ACTIONS[CATALOG[rid]['action']]}»: {'вкл' if cur['on'] else 'выкл'} · пар {len(cur['pairs'])}")


def status():
    return dict(_state)
