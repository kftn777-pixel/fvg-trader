"""Drill-down of one self-analysis diagnosis: instrument types and strategies inside it, R per type × strategy, and
population-wide advice checked on the later half of history — which type × strategy to close earlier and where to raise the stake."""
from collections import defaultdict

import instruments
from core import MIN_SAMPLE, STRATEGY_NAMES, db
from selfanalysis import SOURCES, TAGS
from stats import metrics

KIND = {"forex": "Форекс", "metals": "Металлы", "commodities": "Товары", "indices": "Индексы", "stocks": "Акции", "crypto": "Крипто"}
CRYPTO = ("BTC", "ETH", "SOL", "XRP", "LTC", "ADA", "DOGE", "BNB")
LEVELS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)
PARTS = (1.0, 0.5)
EDGES = [0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4, 5]


def kind_of(sym):
    b = sym.split(":")[-1].upper()
    if b.startswith(("XAU", "XAG", "XPT", "XPD")):
        return "metals"
    if b.startswith(CRYPTO):
        return "crypto"
    g = instruments.group(sym)
    return g if g in KIND else "forex"


def _share(rows, key, base):
    n, nb = len(rows), len(base)
    by, byb = defaultdict(list), defaultdict(int)
    for t in rows:
        by[key(t)].append(t["result_r"])
    for t in base:
        byb[key(t)] += 1
    out = []
    for k, rs in by.items():
        sh, shb = len(rs) / n, byb[k] / nb if nb else 0
        out.append({"key": k, "n": len(rs), "pct": round(sh * 100, 1), "pct_all": round(shb * 100, 1), "lift": round(sh / shb, 2) if shb else None,
                    "total_r": round(sum(rs), 2), "avg_r": round(sum(rs) / len(rs), 2)})
    return sorted(out, key=lambda x: -x["n"])


def _gain(ts, k, part):
    return sum(((k if part == 1 else part * k + (1 - part) * t["result_r"]) - t["result_r"]) for t in ts if (t["mfe"] or 0) >= k)


def _early(ts):
    """Best «close part / all at +kR» picked on the first half, kept only if it also gains on the second half."""
    h = len(ts) // 2
    a, b = ts[:h], ts[h:]
    k, part = max(((k, p) for k in LEVELS for p in PARTS), key=lambda x: _gain(a, *x))
    ga, gb = _gain(a, k, part), _gain(b, k, part)
    if ga <= 0 or gb <= 0:
        return None
    return {"level": k, "part": part, "gain_r": round(ga + gb, 1), "gain_oos": round(gb, 1), "per_trade": round((ga + gb) / len(ts), 3)}


def _stake(ts, e_all):
    h = len(ts) // 2
    ea, eb, e = (metrics([t["result_r"] for t in x])["expectancy"] for x in (ts[:h], ts[h:], ts))
    floor = max(e_all * 1.3, e_all + 0.1) if e_all > 0 else 0.2
    if ea <= 0 or eb <= 0 or e < floor:
        return None
    ratio = e / e_all if e_all > 0 else 2
    return {"mult": 2.0 if ratio >= 2 else 1.5 if ratio >= 1.5 else 1.25, "expectancy": e, "exp_first": ea, "exp_oos": eb, "exp_all": e_all}


def _advice(base, in_tag):
    by = defaultdict(list)
    for t in base:
        by[(t["kind"], t["strategy"])].append(t)
    e_all = metrics([t["result_r"] for t in base])["expectancy"]
    early, stake = [], []
    for (k, s), ts in by.items():
        if len(ts) < MIN_SAMPLE or not in_tag.get((k, s)):
            continue
        ts.sort(key=lambda t: t.get("setup_time") or "")
        common = {"kind": k, "kind_name": KIND[k], "strategy": s, "strategy_name": STRATEGY_NAMES.get(s, s), "n": len(ts), "n_in_tag": in_tag[(k, s)]}
        if (x := _early(ts)):
            early.append({**common, **x})
        if (x := _stake(ts, e_all)):
            stake.append({**common, **x})
    return sorted(early, key=lambda x: -x["gain_r"])[:8], sorted(stake, key=lambda x: -x["expectancy"])[:8]


def _text(kinds, strats, tag):
    out = []
    for lst, names, what in ((kinds, KIND, "тип"), (strats, STRATEGY_NAMES, "стратегия")):
        top = max((x for x in lst if x["n"] >= 10 and x["lift"]), key=lambda x: x["lift"], default=None)
        if top and top["lift"] >= 1.2:
            out.append(f"Чаще обычного здесь {what} «{names.get(top['key'], top['key'])}»: {top['pct']}% сделок группы против {top['pct_all']}% в среднем (×{top['lift']}).")
    return out


def _mfe_hist(rows):
    """Trades by how far they went in profit (MFE, in R of risk); each bucket split by strategy and by asset type."""
    out = [{"lo": lo, "hi": hi, "label": f"{lo:g}–{hi:g}R" if hi else f"{lo:g}R+", "n": 0, "by_strategy": defaultdict(int), "by_kind": defaultdict(int)}
           for lo, hi in zip(EDGES, EDGES[1:] + [None])]
    xs = [t for t in rows if t["mfe"] is not None]
    for t in xs:
        b = out[max(i for i, e in enumerate(EDGES) if t["mfe"] >= e or i == 0)]
        b["n"] += 1
        b["by_strategy"][t["strategy"]] += 1
        b["by_kind"][t["kind"]] += 1
    while out and not out[-1]["n"]:
        out.pop()
    for b in out:
        b["pct"] = round(b["n"] / len(xs) * 100, 1) if xs else 0
        b["by_strategy"] = [{"key": k, "name": STRATEGY_NAMES.get(k, k), "n": v, "pct": round(v / b["n"] * 100)} for k, v in sorted(b["by_strategy"].items(), key=lambda x: -x[1])]
        b["by_kind"] = [{"key": k, "name": KIND[k], "n": v, "pct": round(v / b["n"] * 100)} for k, v in sorted(b["by_kind"].items(), key=lambda x: -x[1])]
    return {"buckets": out, "n": len(xs), "missing": len(rows) - len(xs)}


async def drill(tag, source="all"):
    q = {"status": "closed", "result_r": {"$ne": None}, "source": {"$in": SOURCES[source]}, "analysis.tag": {"$exists": True}}
    base = await db.trades.find(q, {"_id": 0, "symbol": 1, "strategy": 1, "result_r": 1, "setup_time": 1, "analysis.tag": 1, "analysis.mfe": 1}).to_list(60000)
    for t in base:
        t["kind"], t["mfe"], t["tag"] = kind_of(t["symbol"]), t["analysis"].get("mfe"), t["analysis"]["tag"]
    rows = [t for t in base if t["tag"] == tag]
    kinds = _share(rows, lambda t: t["kind"], base)
    strats = _share(rows, lambda t: t["strategy"], base)
    cells = defaultdict(list)
    for t in rows:
        cells[(t["kind"], t["strategy"])].append(t["result_r"])
    order = [x["key"] for x in strats]
    chart = [{"kind": k["key"], "name": KIND[k["key"]], "n": k["n"],
              **{s: round(sum(cells[(k["key"], s)]), 2) for s in order if cells.get((k["key"], s))},
              **{f"n_{s}": len(cells[(k["key"], s)]) for s in order if cells.get((k["key"], s))}} for k in kinds]
    early, stake = _advice(base, {k: len(v) for k, v in cells.items()})
    return {"tag": tag, "label": TAGS.get(tag, tag), "source": source, "n": len(rows), "n_all": len(base), "total": metrics([t["result_r"] for t in rows]),
            "kinds": [{**x, "name": KIND[x["key"]]} for x in kinds], "strategies": [{**x, "name": STRATEGY_NAMES.get(x["key"], x["key"])} for x in strats],
            "chart": chart, "chart_keys": [{"key": s, "name": STRATEGY_NAMES.get(s, s)} for s in order], "mfe_hist": _mfe_hist(rows),
            "insights": _text(kinds, strats, tag), "close_earlier": early, "raise_stake": stake, "min_sample": MIN_SAMPLE, "levels": LEVELS}
